"""Shared browser/API two-phase XML import session service (XCH-04)."""

from __future__ import annotations

import json
import time

from ..extensions import db
from .models import utcnow
from .signatures import prepare_signature
from .xml_format import XMLExchangeError, format_of_root
from .xml_import import (compress_payload, decompress_payload,
                         execute_xml_import, normalize_policy,
                         normalize_unmatched_policy, parse_uploaded_exchange,
                         preview_xml_import)
from .xml_models import (SESSION_APPLIED, SESSION_EXPIRED, SESSION_FAILED,
                         SESSION_PREVIEW, XML_SESSION_TTL,
                         TMXMLImportSession)


def error_details(exc):
    details = {"line": exc.line, "element": exc.element}
    if exc.errors:
        details["schema_errors"] = exc.errors
    return {key: value for key, value in details.items() if value not in (None, "")}


def session_json(row, *, detail=False):
    data = {"id": row.id, "project_id": row.project_id,
            "mapping_profile_id": row.mapping_profile_id,
            "filename": row.filename, "payload_kind": row.payload_kind,
            "format_kind": row.format_kind, "policy": row.policy,
            "unmatched_policy": row.unmatched_policy,
            "status": row.status, "error": row.error,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None}
    if detail:
        try:
            data["preview"] = json.loads(row.preview_json or "{}")
        except json.JSONDecodeError:
            data["preview"] = {}
        try:
            data["report"] = json.loads(row.report_json) if row.report_json else None
        except json.JSONDecodeError:
            data["report"] = None
    return data


def _profile_for_project(project, mapping_profile):
    if mapping_profile is not None and mapping_profile.project_id != project.id:
        raise XMLExchangeError("mapping profile does not belong to this project")
    return mapping_profile


def create_import_session(project, payload, filename, actor, policy,
                          unmatched_policy, mapping_profile=None):
    """Validate and stage one upload without mutating project content."""
    policy = normalize_policy(policy)
    unmatched_policy = normalize_unmatched_policy(unmatched_policy)
    mapping_profile = _profile_for_project(project, mapping_profile)
    uploaded, root, _xml_bytes = parse_uploaded_exchange(
        payload, filename, mapping_profile=mapping_profile)
    preview = preview_xml_import(project, root, policy=policy,
                                 unmatched_policy=unmatched_policy)
    stored_payload = uploaded.original_bytes
    payload_kind = uploaded.payload_kind
    if mapping_profile is not None:
        # A confirm must apply exactly the previewed transformation, not a
        # later edit or deletion of the reusable mapping profile. Canonical
        # foreign input therefore snapshots the transformed XML; canonical zip
        # uploads keep their archive bytes for attachment resolution.
        stored_payload = _xml_bytes
        payload_kind = "xml"
    row = TMXMLImportSession(
        project_id=project.id,
        mapping_profile_id=mapping_profile.id if mapping_profile else None,
        filename=(filename or "exchange.xml")[:255],
        payload_kind=payload_kind,
        payload_blob=compress_payload(stored_payload),
        format_kind=format_of_root(root) or "project",
        policy=policy, unmatched_policy=unmatched_policy,
        preview_json=json.dumps(preview, sort_keys=True),
        status=SESSION_PREVIEW,
        created_by=getattr(actor, "username", str(actor)),
        expires_at=utcnow() + XML_SESSION_TTL)
    db.session.add(row)
    db.session.flush()
    return row, preview


def _aware(value):
    from datetime import timezone
    if value is not None and getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _clear_payload(row) -> None:
    row.payload_blob = b""


XML_PAYLOAD_PRUNE_INTERVAL_S = 300.0
_last_xml_payload_prune_monotonic = None


def prune_xml_import_session_payloads(limit: int = 50) -> int:
    """Expire abandoned previews and clear terminal upload payloads."""
    now = utcnow()
    rows = TMXMLImportSession.query.filter(
        TMXMLImportSession.payload_blob != b"",
        db.or_(
            db.and_(TMXMLImportSession.status == SESSION_PREVIEW,
                    TMXMLImportSession.expires_at <= now),
            TMXMLImportSession.status.in_(
                (SESSION_APPLIED, SESSION_FAILED, SESSION_EXPIRED)))).order_by(
        TMXMLImportSession.created_at).limit(limit).all()
    for row in rows:
        if row.status == SESSION_PREVIEW:
            row.status = SESSION_EXPIRED
            row.error = "the XML import preview expired before confirmation"
            row.completed_at = now
        _clear_payload(row)
    if rows:
        db.session.commit()
    return len(rows)


def prune_xml_import_session_payloads_periodically() -> int:
    """Throttle the janitorial scan so the two-second dispatch tick does
    not continually scan import-session rows after they are already clean."""
    global _last_xml_payload_prune_monotonic
    now_monotonic = time.monotonic()
    if (_last_xml_payload_prune_monotonic is not None
            and now_monotonic - _last_xml_payload_prune_monotonic
            < XML_PAYLOAD_PRUNE_INTERVAL_S):
        return 0
    _last_xml_payload_prune_monotonic = now_monotonic
    return prune_xml_import_session_payloads()


def confirm_import_session(row, actor):
    """Apply a staged session once; caller owns commit/rollback.

    On any exception the caller must roll back the project-content transaction.
    The row can then be marked failed with ``mark_import_session_failed`` in a
    separate transaction without compromising atomicity.
    """
    if row.status == SESSION_EXPIRED:
        raise XMLExchangeError("the XML import preview has expired")
    if row.status != SESSION_PREVIEW:
        raise XMLExchangeError("the XML import preview was already completed")
    if _aware(row.expires_at) <= utcnow():
        row.status = SESSION_EXPIRED
        row.error = "the XML import preview expired before confirmation"
        _clear_payload(row)
        db.session.flush()
        raise XMLExchangeError(row.error)
    payload = decompress_payload(row.payload_blob)
    _uploaded, root, _xml_bytes = parse_uploaded_exchange(
        payload, row.filename)
    signature_auth = None
    result_container = root.find("execution-results")
    if result_container is not None and result_container.find("result") is not None:
        signature_auth = prepare_signature(
            actor, row.project, "result_recording",
            object_type="xml_import_session", object_id=row.id)
    created_execution_ids = []
    report = execute_xml_import(
        row.project, root,
        payload if row.payload_kind == "zip" else None,
        actor, policy=row.policy, unmatched_policy=row.unmatched_policy,
        created_execution_ids=created_execution_ids,
        signature_auth=signature_auth)
    row._extension_created_execution_ids = list(created_execution_ids)
    row.status = SESSION_APPLIED
    row.report_json = json.dumps(report, sort_keys=True)
    row.error = ""
    row.completed_at = utcnow()
    _clear_payload(row)
    db.session.flush()
    return report


def mark_import_session_failed(session_id, message):
    """Record confirmation failure after the atomic content rollback."""
    row = db.session.get(TMXMLImportSession, session_id)
    if row is not None and row.status == SESSION_PREVIEW:
        row.status = SESSION_FAILED
        row.error = str(message)[:4000]
        row.completed_at = utcnow()
        _clear_payload(row)
        db.session.flush()
    return row


def notify_imported_results(row, actor_username=None):
    """Fire PLG after-result observers after the atomic import commit."""
    from .exec_models import TMExecution
    from .extension_svc import notify_after_result
    for execution_id in getattr(row, "_extension_created_execution_ids", []):
        execution = db.session.get(TMExecution, execution_id)
        if execution is not None:
            notify_after_result(execution, actor_username=actor_username)
