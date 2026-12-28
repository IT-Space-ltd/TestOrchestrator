"""Queueing, storage and delivery for generated TM documents."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path

from flask import current_app, redirect, send_file, url_for
import io

from ..extensions import db
from ..logs import emit as emit_operational
from ..storage import portable_object_key
from ..models import User, record_audit
from .document_builders import (build_report_content,
                                build_requirement_specification_content,
                                build_test_specification_content)
from .document_exports import (OUTPUT_FORMATS, build_document_output,
                               document_branding, document_filename)
from .document_models import TMGeneratedDocument
from .models import TMPlan, TMProject, TMRequirementSpecification, tm_setting, utcnow
from .storage_svc import (PURPOSE_DOCUMENT, TMStorageError,
                          TMStorageObjectMissing, configured_destination,
                          delete_object, non_guessable_key, open_object,
                          put_file, record_storage_failure)
from .permissions import can_view_project


def document_background_threshold() -> int:
    try:
        return max(1, int(tm_setting("document.background_threshold", "200") or 200))
    except (TypeError, ValueError):
        return 200


def keep_generated_documents() -> bool:
    return (tm_setting("document.keep_generated", "0") or "0") == "1"


def generated_document_root() -> Path:
    return Path(current_app.instance_path).resolve() / "tm_generated_documents"


def generated_document_path(document) -> Path:
    if (getattr(document, "storage_destination", "local") or "local") != "local":
        raise ValueError("document bytes are not on the local default destination")
    root = generated_document_root().resolve()
    path = (root / portable_object_key(document.storage_path)).resolve()
    if path != root and root not in path.parents:
        raise ValueError("stored document path escapes root")
    return path


def validate_format(fmt) -> str:
    fmt = (fmt or "").strip()
    if fmt not in OUTPUT_FORMATS:
        raise ValueError("unknown output format")
    return fmt


def _capture_timezone(payload, user):
    from .. import usertz
    payload.setdefault("timezone", usertz.zone_name(user))


def _apply_content_timezone(content, user, payload):
    from .. import usertz
    content = dict(content)
    content.setdefault("timezone", payload.get("timezone") or
                       usertz.zone_name(user))
    return content


def _store_bytes(document: TMGeneratedDocument, payload: bytes) -> None:
    root = generated_document_root()
    root.mkdir(parents=True, exist_ok=True)
    relative = non_guessable_key(document.project_id, document.id)
    tmp = root / f".document-{secrets.token_hex(8)}"
    try:
        with open(tmp, "wb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, 0o600)
        destination = configured_destination(PURPOSE_DOCUMENT)
        stored_ref = put_file(tmp, relative, destination, PURPOSE_DOCUMENT)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    document.storage_path = stored_ref
    document.storage_destination = destination
    document.file_deleted = False
    document.size_bytes = len(payload)
    document.checksum_sha256 = hashlib.sha256(payload).hexdigest()


def _new_document(user, project, kind, title, fmt, payload, status="queued"):
    document = TMGeneratedDocument(
        project_id=project.id, plan_id=payload.get("plan_id"), kind=kind,
        title=title[:255], format=fmt, status=status,
        options_json=json.dumps(payload, sort_keys=True),
        keep_file=keep_generated_documents(),
        created_by=user.username, created_by_id=getattr(user, "id", None))
    db.session.add(document)
    db.session.flush()
    return document


def queue_document_job(user, project, kind, title, fmt, payload) -> TMGeneratedDocument:
    payload = dict(payload)
    payload.update({"kind": kind, "format": fmt,
                    "user_id": getattr(user, "id", None)})
    _capture_timezone(payload, user)
    document = _new_document(user, project, kind, title, fmt, payload,
                             status="queued")
    record_audit(user.username, "tm.document.queued",
                 f"{project.code}: {title} [{fmt}]")
    return document


def store_completed_document(user, project, kind, title, fmt, payload,
                             data: bytes, *, commit: bool = True) -> TMGeneratedDocument:
    payload = dict(payload)
    payload.update({"kind": kind, "format": fmt,
                    "user_id": getattr(user, "id", None)})
    _capture_timezone(payload, user)
    document = _new_document(user, project, kind, title, fmt, payload,
                             status="completed")
    document.filename = document_filename(
        {"title": title, "filename_stem": payload.get("filename_stem")}, fmt)
    document.content_type = OUTPUT_FORMATS[fmt][1]
    document.started_at = utcnow()
    document.finished_at = utcnow()
    _store_bytes(document, data)
    if commit:
        db.session.commit()
    return document


def safe_document_response(data: bytes, filename: str, content_type: str):
    response = send_file(io.BytesIO(data), mimetype=content_type,
                         as_attachment=True, download_name=filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    if content_type == "text/html":
        response.headers["Content-Security-Policy"] = \
            "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
    return response


def deliver_document(user, project, kind, title, fmt, payload, content,
                     plan=None, allow_background=True, persist=True):
    fmt = validate_format(fmt)
    payload = dict(payload)
    if plan is not None:
        payload["plan_id"] = plan.id
    if content.get("filename_stem"):
        payload["filename_stem"] = content["filename_stem"]
    estimate = int(content.get("estimated_rows") or 0)
    if allow_background and estimate > document_background_threshold():
        document = queue_document_job(user, project, kind, title, fmt, payload)
        return redirect(url_for("tm.generated_document_detail",
                                project_id=project.id,
                                document_id=document.id))
    content = _apply_content_timezone(content, user, payload)
    data = build_document_output(content, fmt, document_branding())
    if persist:
        if keep_generated_documents():
            store_completed_document(user, project, kind, title, fmt,
                                     payload, data, commit=False)
        record_audit(user.username, "tm.document.exported",
                     f"{project.code}: {title} [{fmt}] rows={estimate}")
    return safe_document_response(data, document_filename(content, fmt),
                                  OUTPUT_FORMATS[fmt][1])


def _validate_payload_objects(payload):
    user = db.session.get(User, payload.get("user_id") or 0)
    project = db.session.get(TMProject, payload.get("project_id") or "")
    if user is None or project is None or not can_view_project(user, project):
        raise ValueError("document owner no longer has project access")
    return user, project


def _build_report_content_for_payload(user, project, payload):
    from .models import plan_visible_to
    from .report_routes import (REPORTS, compute_report,
                                extension_report_contributions,
                                report_label)
    plan = db.session.get(TMPlan, payload.get("plan_id") or "")
    report_kind = payload.get("report_kind") or ""
    known_report = report_kind in REPORTS or \
        report_kind in extension_report_contributions()
    if plan is None or plan.project_id != project.id \
            or not known_report \
            or not plan_visible_to(user, plan):
        raise ValueError("report plan no longer exists or is not visible")
    args = payload.get("args") or {}
    data = compute_report(project, plan, report_kind, args, user=user)
    content = build_report_content(project, plan, report_kind,
                                   report_label(report_kind), data, args)
    content = _apply_content_timezone(content, user, payload)
    return project, plan, content, content["title"]


def build_content_for_payload(payload):
    user, project = _validate_payload_objects(payload)
    kind = payload.get("kind")
    if kind == "test_specification":
        content = build_test_specification_content(
            project, payload.get("selection") or {},
            payload.get("options") or {})
        content = _apply_content_timezone(content, user, payload)
        return project, None, content, content["title"]
    if kind == "requirement_specification":
        spec = db.session.get(TMRequirementSpecification,
                              payload.get("specification_id") or "")
        if spec is None or spec.project_id != project.id:
            raise ValueError("requirement specification no longer exists")
        content = build_requirement_specification_content(project, spec)
        content = _apply_content_timezone(content, user, payload)
        return project, None, content, content["title"]
    if kind == "report":
        return _build_report_content_for_payload(user, project, payload)
    raise ValueError("unknown generated document kind")


def _process_document_candidate(candidate) -> bool:
    """Claim and process one queued document; false when the claim race lost."""
    claimed = db.session.query(TMGeneratedDocument).filter(
        TMGeneratedDocument.id == candidate.id,
        TMGeneratedDocument.status == "queued").update({
            "status": "running", "started_at": utcnow(),
        }, synchronize_session=False)
    db.session.commit()
    if not claimed:
        return False
    document = db.session.get(TMGeneratedDocument, candidate.id)
    try:
        payload = document.payload()
        _project, _plan, content, title = build_content_for_payload(payload)
        fmt = validate_format(document.format)
        data = build_document_output(content, fmt, document_branding())
        document.title = title[:255]
        document.filename = document_filename(content, fmt)
        document.content_type = OUTPUT_FORMATS[fmt][1]
        document.status = "completed"
        document.error = ""
        document.finished_at = utcnow()
        _store_bytes(document, data)
        record_audit(document.created_by, "tm.document.generated",
                     f"{document.project_id}: {document.title} [{fmt}]")
    except Exception as exc:
        db.session.rollback()
        if isinstance(exc, TMStorageError):
            record_storage_failure(
                "generate", configured_destination(PURPOSE_DOCUMENT),
                PURPOSE_DOCUMENT, exc)
        try:
            if document is not None and document.storage_path:
                remove_generated_file(document)
        except Exception:
            pass
        failed = db.session.get(TMGeneratedDocument, candidate.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:4000]
            failed.finished_at = utcnow()
            db.session.commit()
        emit_operational(
            "tm.documents", f"generated document job failed: {exc}",
            severity="error", category="system",
            project_id=candidate.project_id)
    return True


def process_document_jobs(limit: int = 1) -> int:
    from .. import modules
    if not modules.is_enabled(modules.MODULE_TM):
        return 0
    processed = 0
    candidates = TMGeneratedDocument.query.filter_by(status="queued").order_by(
        TMGeneratedDocument.created_at).limit(limit).all()
    for candidate in candidates:
        if _process_document_candidate(candidate):
            processed += 1
    return processed


def read_generated_document(document: TMGeneratedDocument) -> bytes:
    stream = open_object(document, PURPOSE_DOCUMENT)
    try:
        return stream.read()
    finally:
        try:
            stream.close()
        except Exception:
            pass


def remove_generated_file(document: TMGeneratedDocument, *, report_failure: bool = True) -> bool:
    """Best-effort generated-file deletion with honest operational logging.
    Returns True when the object is gone (or already absent); False means
    the destination rejected/failed deletion and a later cleanup pass must
    retry. The caller decides whether to clear the metadata reference."""
    try:
        delete_object(document, PURPOSE_DOCUMENT)
        return True
    except TMStorageObjectMissing:
        return True
    except (OSError, ValueError, TMStorageError) as exc:
        document._storage_delete_error = exc
        if report_failure:
            record_storage_failure(
                "generated-file-delete",
                getattr(document, "storage_destination", "local"),
                PURPOSE_DOCUMENT, exc)
        return False
