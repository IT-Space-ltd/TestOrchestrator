"""Delta-3 audit-record foundation.

This module owns the structured write path for installation-wide audit
records. ``models.record_audit`` remains the compatibility facade for the
large existing call-site inventory; new or migrated code should call
``write_audit_record`` inside the transaction that performs the business
change and let the normal transaction owner commit both together.

The compatibility-call migration is deliberately classified rather than a
blanket keyword fill. Ordinary ORM object mutations are correlated by the
unit-of-work listener in this module: object type, stable primary key,
project lineage and scalar old/new values are captured from the same pending
transaction even when older code flushed once to obtain an id. Versioned,
aggregate, direct-SQL, filesystem and external-service operations remain
responsible for explicit structured context because an ORM snapshot cannot
honestly infer their target or before-image. Reads, authentication outcomes
and purely systemic events may use generic correlation when there is no
mutated object whose fields could form a before/after record.
"""

from __future__ import annotations

import enum
import hashlib
import json
import re
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import cast

from flask import g, has_request_context, session
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy import inspect as sqlalchemy_inspect
from sqlalchemy import text

from .audit_catalogue import (BASE_MANDATORY_REASON_CODES,
                              MIN_AUDIT_REASON_LENGTH,
                              canonical_event_code, classify_object_type,
                              reason_is_valid, valid_catalogue_code)
from .extensions import db
from .logschema import redact_details, redact_text, redact_value
from .models import (AuditActorIdentity, AuditEvent, AuditEventValue,
                     AuditReasonPolicy, AuditSequenceState, User)

INLINE_VALUE_LIMIT = 4000
AUDIT_WRITE_ALARM = "audit_write_failure"
OUTCOMES = frozenset({"success", "denied", "failed"})
SOURCES = frozenset({"ui", "api", "import", "worker", "scheduler", "system"})


@dataclass(frozen=True)
class AuditRecordSpec:
    """Optional structured inputs for one audit-record write."""

    actor_user: object = None
    event_code: str | None = None
    object_type: str | None = None
    object_id: str | None = None
    project_id: str | None = None
    outcome: str | None = None
    source: str | None = None
    request_id: str | None = None
    session_id: str | None = None
    token_id: str | None = None
    reason: str | None = None
    changes: object = None
    content_reference: str = ""
    content_hash: str = ""
    enforce_reason: bool = False


class AuditError(Exception):
    """Base audit-foundation failure."""


class AuditReasonRequired(AuditError):
    """The action belongs to the mandatory-reason catalogue."""

    def __init__(self, event_code: str):
        super().__init__(
            "A reason of at least 10 characters is mandatory for this action.")
        self.event_code = event_code


class AuditWriteError(AuditError):
    """The audit record itself could not be written."""


_TM_IDENTIFIER_RE = re.compile(
    r"\b[A-Z0-9][A-Z0-9_-]{0,14}-(?:TC|REQ|PLAN)-\d{1,8}\b")
_HEX32_RE = re.compile(r"\b[0-9a-fA-F]{32}\b")
_REASON_MARKER_RE = re.compile(r"(?:^|;)\s*reason\s*:\s*([^;]+)", re.I)


def utcnow():
    return datetime.now(timezone.utc)


def mandatory_reason_codes() -> frozenset[str]:
    """Fixed GX-AUD-03 baseline plus administrator-added catalogue codes."""
    try:
        extra = {row.event_code for row in AuditReasonPolicy.query.all()}
    except Exception:
        # pre-migration databases and fresh setup can hit this path before
        # the additive table exists; the non-negotiable baseline still applies.
        extra = set()
    return frozenset(BASE_MANDATORY_REASON_CODES | extra)


def reason_required(event_code: str) -> bool:
    return event_code in mandatory_reason_codes()


def require_valid_reason(event_code: str, reason: str | None) -> str:
    cleaned = (reason or "").strip()
    if reason_required(event_code) and not reason_is_valid(cleaned):
        raise AuditReasonRequired(event_code)
    return redact_text(cleaned)



def submitted_reason() -> str:
    """Reason supplied by the active UI/API request, when one exists."""
    if not has_request_context():
        return ""
    from flask import request
    data = request.get_json(silent=True) if request.is_json else None
    if isinstance(data, dict) and data.get("reason") is not None:
        return str(data.get("reason") or "")
    return str(request.values.get("reason") or "")


def require_submitted_reason(event_code: str) -> str:
    """Validate the mandatory GX-AUD-03 reason supplied with this request."""
    return require_valid_reason(event_code, submitted_reason())

def extract_embedded_reason(detail: str) -> str:
    """Compatibility extraction for pre-existing reason-bearing detail text."""
    match = _REASON_MARKER_RE.search(detail or "")
    return match.group(1).strip() if match else ""


def _json_safe(value):
    if isinstance(value, enum.Enum):
        return value.value
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _value_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(_json_safe(value), ensure_ascii=False, sort_keys=True,
                      default=str)


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _redacted_change_value(field: str, value):
    if isinstance(value, enum.Enum):
        value = value.value
    redacted = redact_value(field, value)
    if isinstance(redacted, str):
        redacted = redact_text(redacted)
    return _json_safe(redacted)


def _pack_change_side(row: AuditEvent, field: str, side: str, value) -> dict:
    """Return the row-resident representation and queue oversize full text."""
    value = _redacted_change_value(field, value)
    text_value = _value_text(value)
    digest = _sha256_text(text_value)
    packed = {"hash": digest}
    if len(text_value) <= INLINE_VALUE_LIMIT:
        packed["inline"] = True
        packed["value"] = value
    else:
        packed["inline"] = False
        linked = AuditEventValue(
            id=uuid.uuid4().hex, audit_event=row,
            field_name=field[:128], value_side=side,
            value_hash=digest, value_text=text_value)
        db.session.add(linked)
        packed["value_id"] = linked.id
    return packed


def _mapping_change_entry(field, pair):
    if isinstance(pair, dict):
        return field, pair.get("old"), pair.get("new")
    if isinstance(pair, (list, tuple)) and len(pair) == 2:
        return field, pair[0], pair[1]
    return None


def _list_change_entry(item):
    if isinstance(item, dict) and item.get("field"):
        return item.get("field"), item.get("old"), item.get("new")
    return None


def _change_entries(changes) -> list[tuple]:
    """Normalize both accepted changed-field input shapes."""
    if isinstance(changes, dict):
        candidates = (_mapping_change_entry(field, pair)
                      for field, pair in changes.items())
    elif isinstance(changes, (list, tuple)):
        candidates = (_list_change_entry(item) for item in changes)
    else:
        candidates = ()
    return [entry for entry in candidates if entry is not None]


def _structured_change_field(row: AuditEvent, entry: tuple) -> dict | None:
    field, old, new = entry
    field_name = str(field or "").strip()
    if not field_name:
        return None
    return {
        "field": field_name,
        "old": _pack_change_side(row, field_name, "old", old),
        "new": _pack_change_side(row, field_name, "new", new),
    }


def _normalise_changes(row: AuditEvent, changes) -> str:
    """Build the structured changed-fields payload without truncation.

    Accepted input shapes are ``{field: (old, new)}``,
    ``{field: {"old": old, "new": new}}`` or a list of dictionaries with
    ``field``/``old``/``new`` keys. Values are redacted before persistence.
    Small values are inline JSON; oversize full text goes to the linked table
    and the parent row stores only its SHA-256 hash and link id.
    """
    if not changes:
        return "{}"
    structured = (_structured_change_field(row, entry)
                  for entry in _change_entries(changes))
    fields = [field for field in structured if field is not None]
    return json.dumps({"fields": fields}, ensure_ascii=False,
                      separators=(",", ":"), default=str)


def snapshot_object_fields(obj, fields) -> dict:
    return {field: getattr(obj, field, None) for field in fields}


def changed_object_fields(obj, before: dict, fields=None) -> dict:
    keys = list(fields) if fields is not None else list(before)
    changes = {}
    for field in keys:
        old = before.get(field)
        new = getattr(obj, field, None)
        if not _values_equal(old, new):
            changes[field] = {"old": old, "new": new}
    return changes


def created_object_fields(obj, fields) -> dict:
    return {field: {"old": None, "new": getattr(obj, field, None)}
            for field in fields
            if getattr(obj, field, None) is not None}


def expanded_changes(row: AuditEvent) -> list[dict]:
    """Read a row's structured changes with linked oversize values reattached."""
    try:
        payload = json.loads(row.changes_json or "{}")
    except ValueError:
        return []
    linked = {value.id: value for value in row.oversize_values}
    fields = []
    for item in payload.get("fields", []):
        expanded = {"field": item.get("field", "")}
        for side in ("old", "new"):
            packed = dict(item.get(side) or {})
            if packed.get("inline"):
                expanded[side] = packed.get("value")
            else:
                value_row = linked.get(packed.get("value_id"))
                expanded[side] = value_row.value_text if value_row else None
            expanded[f"{side}_hash"] = packed.get("hash", "")
            expanded[f"{side}_oversize"] = not bool(packed.get("inline"))
        fields.append(expanded)
    return fields


def _ensure_sequence_row() -> None:
    bind = db.session.get_bind()
    dialect = bind.dialect.name if bind else ""
    if dialect == "sqlite":
        db.session.execute(text(
            "INSERT OR IGNORE INTO audit_sequence_state (id, next_sequence) "
            "VALUES (1, 1)"))
    elif dialect.startswith("postgres"):
        db.session.execute(text(
            "INSERT INTO audit_sequence_state (id, next_sequence) VALUES (1, 1) "
            "ON CONFLICT (id) DO NOTHING"))
    elif db.session.get(AuditSequenceState, 1) is None:
        db.session.add(AuditSequenceState(id=1, next_sequence=1))
        db.session.flush()


def allocate_sequence() -> int:
    """Allocate the next gap-free number inside the caller's transaction.

    The counter is incremented with one atomic UPDATE before it is read.
    PostgreSQL holds the row write lock until the surrounding commit; SQLite
    serializes writers database-wide. A waiting writer therefore reads the
    committed successor value rather than computing from a stale snapshot,
    while a rollback rolls the increment back and cannot burn a number.
    """
    result = db.session.execute(text(
        "UPDATE audit_sequence_state SET next_sequence = next_sequence + 1 "
        "WHERE id = 1"))
    if result.rowcount == 0:
        _ensure_sequence_row()
        result = db.session.execute(text(
            "UPDATE audit_sequence_state SET next_sequence = next_sequence + 1 "
            "WHERE id = 1"))
    if result.rowcount != 1:
        raise AuditWriteError("audit sequence counter could not be allocated")
    sequence = db.session.execute(text(
        "SELECT next_sequence - 1 FROM audit_sequence_state WHERE id = 1")
    ).scalar_one()
    db.session.flush()
    return int(sequence)


def _infer_outcome(event_key: str) -> str:
    key = (event_key or "").lower()
    if "denied" in key or "blocked" in key or "rejected" in key:
        return "denied"
    if "fail" in key or "rate_limited" in key:
        return "failed"
    return "success"


def _request_id() -> str:
    if not has_request_context():
        return ""
    existing = getattr(g, "audit_request_id", "")
    if existing:
        return existing
    generated = uuid.uuid4().hex
    g.audit_request_id = generated
    return generated


def _session_id() -> str:
    if not has_request_context():
        return ""
    try:
        return str(session.get("audit_session_id") or "")
    except RuntimeError:
        return ""


def _token_id() -> str:
    if not has_request_context():
        return ""
    for attr in ("tm_api_token", "api_token"):
        token = getattr(g, attr, None)
        token_id = getattr(token, "id", "") if token is not None else ""
        if token_id:
            return str(token_id)
    return ""


def infer_source(explicit: str | None) -> str:
    if explicit in SOURCES:
        return explicit
    if has_request_context():
        return "api" if _token_id() else "ui"
    thread = threading.current_thread().name.lower()
    if "sched" in thread:
        return "scheduler"
    if "worker" in thread or "dispatch" in thread:
        return "worker"
    return "system"


def _infer_object_id(detail: str) -> str:
    text_value = detail or ""
    match = _TM_IDENTIFIER_RE.search(text_value)
    if match:
        return match.group(0)
    match = _HEX32_RE.search(text_value)
    if match:
        return match.group(0)
    return ""


def _infer_project_id(detail: str) -> str:
    text_value = (detail or "").strip()
    if not text_value:
        return ""
    candidates = []
    identifier = _TM_IDENTIFIER_RE.search(text_value)
    if identifier:
        candidates.append(identifier.group(0).split("-", 1)[0])
    prefix = re.match(r"^([A-Z0-9][A-Z0-9_-]{1,15})[:\s]", text_value)
    if prefix:
        candidates.append(prefix.group(1))
    if not candidates:
        return ""
    try:
        from .tm.models import TMProject
        for code in candidates:
            row = TMProject.query.filter_by(code=code).first()
            if row is not None:
                return str(row.id)
    except Exception:
        return ""
    return ""


_AUDIT_TRACK_SNAPSHOTS = "delta3_audit_object_snapshots"
_AUDIT_TRACK_COUNTER = "delta3_audit_object_snapshot_counter"
_AUDIT_TRACKING_INSTALLED = False
_AUDIT_INTERNAL_TABLES = frozenset({
    "audit_events", "audit_event_values", "audit_actor_identities",
    "audit_reason_policies", "audit_sequence_state", "audit_seals",
    "audit_integrity_runs", "audit_archive_delete_permits",
    "audit_archive_delete_permit_rows", "operational_logs",
    "operational_log_archives",
    # Validation rows are immutable evidence objects whose explicit audit
    # events carry stable references/hashes. They must not be re-serialized as
    # ordinary ORM business-object changes (baseline/report payloads can be
    # large and duplicating them would not add evidence).
    "validation_installation_checks", "validation_configuration_baselines",
    "validation_configuration_comparisons", "validation_periodic_reports",
    "validation_restore_reports",
})
_PROJECT_TABLES = frozenset({"projects", "tm_projects"})

_OBJECT_TYPE_BY_TABLE = {
    "users": "user",
    "settings": "setting",
    "saved_report_filters": "report_filter",
    "report_definitions": "report_definition",
    "report_share_links": "report_share_link",
    "report_schedules": "report_schedule",
    "report_runs": "report_run",
    "projects": "project",
    "git_bindings": "git_binding",
    "suites": "suite",
    "suite_entries": "suite_entry",
    "plans": "plan",
    "collections": "collection",
    "collection_entries": "collection_entry",
    "plan_entries": "plan_entry",
    "releases": "release",
    "release_items": "release_item",
    "schedules": "schedule",
    "runners": "runner",
    "runtime_connections": "runtime_connection",
    "executions": "execution",
    "resource_reservations": "resource_reservation",
    "test_results": "execution_result",
    "artifacts": "artifact",
    "artifact_stores": "artifact_store",
    "outbox_events": "outbox_event",
    "secret_refs": "secret",
    "submit_tokens": "submit_token",
    "api_tokens": "api_token",
    "ci_integrations": "ci_integration",
    "webhook_endpoints": "webhook_endpoint",
    "discovered_items": "discovered_item",
    "framework_projects": "framework_project",
    "import_sessions": "import_session",
    "import_candidates": "import_candidate",
    "import_locks": "import_lock",
    "authoring_drafts": "authoring_draft",
    "external_identities": "external_identity",
    "sso_providers": "sso_provider",
    "tm_projects": "project",
    "tm_project_members": "project_membership",
    "tm_member_plans": "project_membership_plan",
    "tm_suites": "test_suite",
    "tm_test_cases": "test_case",
    "tm_test_case_relations": "test_case_relation",
    "tm_test_case_versions": "test_case_version",
    "tm_steps": "test_case_step",
    "tm_keywords": "keyword",
    "tm_case_version_keywords": "case_version_keyword",
    "tm_requirement_keywords": "requirement_keyword",
    "tm_platforms": "platform",
    "tm_inventory_items": "inventory_item",
    "tm_plans": "test_plan",
    "tm_plan_platforms": "test_plan_platform",
    "tm_plan_entries": "test_plan_entry",
    "tm_builds": "build",
    "tm_milestones": "milestone",
    "tm_requirement_specifications": "requirement_specification",
    "tm_requirement_groups": "requirement_group",
    "tm_requirements": "requirement",
    "tm_requirement_versions": "requirement_version",
    "tm_requirement_relations": "requirement_relation",
    "tm_req_case_links": "requirement_case_link",
    "tm_module_settings": "tm_module_setting",
    "tm_review_comments": "review_comment",
    "tm_custom_fields": "custom_field",
    "tm_custom_field_projects": "custom_field_project",
    "tm_custom_field_values": "custom_field_value",
    "tm_search_filters": "search_filter",
    "tm_report_filters": "report_filter",
    "tm_adoption_runs": "adoption_run",
    "tm_adoption_run_entries": "adoption_run_entry",
    "tm_api_tokens": "api_token",
    "tm_assignments": "assignment",
    "tm_attachments": "attachment",
    "tm_baselines": "baseline",
    "tm_baseline_versions": "baseline_version",
    "tm_copy_runs": "copy_run",
    "tm_copy_items": "copy_item",
    "tm_generated_documents": "generated_document",
    "tm_requirement_source_connections": "requirement_source_connection",
    "tm_requirement_source_bindings": "requirement_source_binding",
    "tm_requirement_source_items": "requirement_source_item",
    "tm_requirement_sync_runs": "requirement_source_sync_run",
    "tm_requirement_sync_items": "requirement_source_sync_item",
    "tm_executions": "execution_result",
    "tm_execution_steps": "execution_step_result",
    "tm_execution_sequence": "execution_sequence",
    "tm_extensions": "extension",
    "tm_result_intake_runs": "result_intake_run",
    "tm_result_intake_items": "result_intake_item",
    "tm_issue_tracker_connections": "issue_tracker_connection",
    "tm_issue_tracker_project_mappings": "issue_tracker_project_mapping",
    "tm_issue_links": "issue_link",
    "tm_project_links": "project_link",
    "tm_object_links": "object_link",
    "tm_link_events": "link_event",
    "tm_repository_connections": "repository_connection",
    "tm_repository_project_bindings": "repository_project_binding",
    "tm_case_script_links": "case_script_link",
    "tm_storage_migrations": "storage_migration",
    "tm_storage_migration_items": "storage_migration_item",
    "tm_storage_deletions": "storage_deletion",
    "tm_text_templates": "text_template",
    "tm_watches": "watch",
    "tm_watch_feed_entries": "watch_feed_entry",
    "tm_xml_mapping_profiles": "xml_mapping_profile",
    "tm_xml_import_sessions": "xml_import_session",
}


def _object_table(obj) -> str:
    try:
        return sqlalchemy_inspect(obj).mapper.local_table.name
    except Exception:
        return ""


def _auditable_session_object(obj) -> bool:
    table = _object_table(obj)
    return bool(table) and table not in _AUDIT_INTERNAL_TABLES


def _singular_table_name(table: str) -> str:
    name = table.removeprefix("tm_")
    if name.endswith("ies"):
        return name[:-3] + "y"
    if name.endswith("ses"):
        return name[:-2]
    if name.endswith("s") and not name.endswith("ss"):
        return name[:-1]
    return name


def _model_object_type(obj) -> str:
    table = _object_table(obj)
    return _OBJECT_TYPE_BY_TABLE.get(table) or _singular_table_name(table)


def _safe_attr(obj, key):
    try:
        return getattr(obj, key, None)
    except Exception:
        return None


def _history_old_value(history):
    if history.deleted:
        return history.deleted[0]
    if history.unchanged:
        return history.unchanged[0]
    return None


def _history_pair(obj, key):
    history = sqlalchemy_inspect(obj).attrs[key].history
    if not history.has_changes():
        return None
    old = _history_old_value(history)
    new = (history.added[-1] if history.added else _safe_attr(obj, key))
    return {"old": old, "new": new}


def _mapper_for_object(obj):
    try:
        return sqlalchemy_inspect(obj).mapper
    except Exception:
        return None


def _primary_key_column(attr):
    if not attr.columns:
        return None
    column = attr.columns[0]
    if not column.primary_key:
        return None
    return column


def _state_field_pair(obj, key: str, state: str):
    if state == "new":
        return {"old": None, "new": _safe_attr(obj, key)}
    if state == "deleted":
        return {"old": _safe_attr(obj, key), "new": None}
    return _history_pair(obj, key)


def _capture_column_state(obj, attr, state: str):
    key = attr.key
    primary_column = _primary_key_column(attr)
    primary_value = _safe_attr(obj, key)
    try:
        pair = _state_field_pair(obj, key, state)
    except Exception:
        return key, primary_column is not None, primary_value, None, True
    return key, primary_column is not None, primary_value, pair, False


def _capture_object_fields(mapper, obj, state: str):
    fields = {}
    errors = []
    primary_keys = {}
    for attr in mapper.column_attrs:
        key, is_primary, primary_value, pair, failed = _capture_column_state(
            obj, attr, state)
        if is_primary:
            primary_keys[key] = primary_value
        if failed:
            errors.append(key)
        elif pair is not None:
            fields[key] = pair
    return fields, errors, primary_keys


def _new_tracked_entry(obj, mapper, state: str, primary_keys: dict,
                       counter: int) -> dict:
    return {
        "object": obj,
        "table": mapper.local_table.name,
        "object_type": _model_object_type(obj),
        "state": state,
        "fields": {},
        "errors": [],
        "primary_keys": primary_keys,
        "order": counter,
    }


def _merge_tracked_field(entry: dict, field: str, pair: dict, state: str,
                         prior_state: str) -> None:
    previous = entry["fields"].get(field)
    if previous is None:
        entry["fields"][field] = dict(pair)
        return
    if prior_state == "new":
        previous["old"] = None
        previous["new"] = pair.get("new")
        return
    previous["new"] = None if state == "deleted" else pair.get("new")


def _merge_tracked_fields(entry: dict, fields: dict, state: str,
                          prior_state: str) -> None:
    for field, pair in fields.items():
        _merge_tracked_field(entry, field, pair, state, prior_state)


def _merge_primary_keys(entry: dict, primary_keys: dict) -> None:
    for field, value in primary_keys.items():
        if value is not None:
            entry["primary_keys"][field] = value


def _merge_capture_errors(entry: dict, errors: list) -> None:
    for field in errors:
        if field not in entry["errors"]:
            entry["errors"].append(field)


def _capture_object_state(session, obj, state: str) -> None:
    if not _auditable_session_object(obj):
        return
    mapper = _mapper_for_object(obj)
    if mapper is None:
        return
    fields, errors, primary_keys = _capture_object_fields(mapper, obj, state)
    snapshots = session.info.setdefault(_AUDIT_TRACK_SNAPSHOTS, {})
    counter = int(session.info.get(_AUDIT_TRACK_COUNTER, 0)) + 1
    session.info[_AUDIT_TRACK_COUNTER] = counter
    key = id(obj)
    entry = snapshots.get(key)
    if entry is None:
        entry = _new_tracked_entry(obj, mapper, state, primary_keys, counter)
        snapshots[key] = entry
    prior_state = entry["state"]
    if state == "deleted" or prior_state != "new":
        entry["state"] = state
    _merge_tracked_fields(entry, fields, state, prior_state)
    _merge_primary_keys(entry, primary_keys)
    _merge_capture_errors(entry, errors)
    entry["order"] = counter


def _capture_session_changes(session) -> None:
    for state, objects in (("new", session.new),
                           ("dirty", session.dirty),
                           ("deleted", session.deleted)):
        for obj in tuple(objects):
            _capture_object_state(session, obj, state)


def _capture_before_flush(session, _flush_context, _instances) -> None:
    _capture_session_changes(session)


def _clear_tracked_session_changes(session, *_args) -> None:
    session.info.pop(_AUDIT_TRACK_SNAPSHOTS, None)
    session.info.pop(_AUDIT_TRACK_COUNTER, None)


def install_audit_change_tracking() -> None:
    """Install the process-wide ORM unit-of-work snapshot listener once."""
    global _AUDIT_TRACKING_INSTALLED
    if _AUDIT_TRACKING_INSTALLED:
        return
    sqlalchemy_event.listen(db.session, "before_flush", _capture_before_flush)
    sqlalchemy_event.listen(db.session, "after_commit", _clear_tracked_session_changes)
    sqlalchemy_event.listen(db.session, "after_rollback", _clear_tracked_session_changes)
    _AUDIT_TRACKING_INSTALLED = True


def _word_tokens(value: str) -> set[str]:
    return {part for part in re.split(r"[._\-\s]+", (value or "").lower())
            if part}


def _identifier_values(obj) -> list[str]:
    values = []
    for key in ("id", "identifier", "human_identifier", "code", "key",
                "username", "name", "title"):
        value = _safe_attr(obj, key)
        if value not in (None, ""):
            values.append(str(value))
    return values


def _entry_primary_key(entry: dict) -> str:
    obj = entry.get("object")
    try:
        columns = sqlalchemy_inspect(obj).mapper.primary_key
    except Exception:
        columns = []
    values = []
    for column in columns:
        key = column.key or column.name
        value = _safe_attr(obj, key)
        if value in (None, ""):
            value = entry.get("primary_keys", {}).get(key)
        if value in (None, ""):
            return ""
        values.append(str(value))
    if values:
        return ":".join(values)
    for key in ("id", "identifier", "human_identifier"):
        value = _safe_attr(obj, key)
        if value not in (None, ""):
            return str(value)
    return ""


def _event_state_score(event_tokens: set[str], state: str) -> int:
    created = {"created", "registered", "provisioned", "generated", "added",
               "uploaded", "imported", "copied", "queued", "saved"}
    deleted = {"deleted", "removed", "pruned", "purged"}
    changed = {"updated", "edited", "changed", "moved", "renamed", "merged",
               "transition", "status", "corrected", "revoked", "cancelled",
               "canceled", "activated", "deactivated", "enabled", "disabled"}
    if state == "new" and event_tokens & created:
        return 4
    if state == "deleted" and event_tokens & deleted:
        return 4
    if state == "dirty" and event_tokens & (created | deleted | changed):
        return 3
    return 0


def _tracked_object_score(entry: dict, event: str, detail: str,
                          spec: AuditRecordSpec, event_object_type: str) -> int:
    object_type = entry.get("object_type", "")
    table = entry.get("table", "")
    event_tokens = _word_tokens(event)
    target_tokens = (_word_tokens(object_type) | _word_tokens(table)
                     | _word_tokens(type(entry.get("object")).__name__))
    score = 0
    if spec.object_type and spec.object_type == object_type:
        score += 12
    if event_object_type and event_object_type == object_type:
        score += 10
    overlap = event_tokens & target_tokens
    score += min(6, 2 * len(overlap))
    score += _event_state_score(event_tokens, entry.get("state", ""))
    detail_text = detail or ""
    identifier_hits = 0
    primary_key = _entry_primary_key(entry)
    if primary_key and primary_key in detail_text:
        identifier_hits += 2
    for value in _identifier_values(entry.get("object")):
        if len(value) >= 3 and value in detail_text:
            identifier_hits += 1
    score += min(6, 3 * identifier_hits)
    if spec.project_id:
        project_id = _project_id_for_object(entry.get("object"))
        if project_id and str(spec.project_id) == project_id:
            score += 5
    return score


def _project_probe_row(table, column, value):
    try:
        return db.session.execute(
            table.select().where(column == value).limit(1)).mappings().first()
    except Exception:
        return None


def _direct_project_value(row) -> str:
    for direct in ("project_id", "source_project_id", "target_project_id"):
        direct_value = row.get(direct)
        if direct_value not in (None, ""):
            return str(direct_value)
    return ""


def _foreign_key_parents(child_column):
    for foreign_key in child_column.foreign_keys:
        parent_column = foreign_key.column
        yield parent_column.table, parent_column


def _row_column_fk_candidates(table, child_column, child_value):
    for parent_table, parent_column in _foreign_key_parents(child_column):
        if parent_table is table:
            continue
        yield parent_table, parent_column, child_value


def _row_foreign_key_candidates(table, row):
    for child_column in table.columns:
        child_value = row.get(child_column.name)
        if child_value in (None, ""):
            continue
        yield from _row_column_fk_candidates(table, child_column, child_value)


def _project_id_from_row_foreign_keys(table, row, depth: int, seen: set) -> str:
    for parent_table, parent_column, child_value in _row_foreign_key_candidates(
            table, row):
        found = _tracked_project_row(
            parent_table, parent_column, child_value, depth + 1, seen)
        if found:
            return found
    return ""


def _tracked_project_row(table, column, value, depth: int, seen: set) -> str:
    if value in (None, "") or depth > 5:
        return ""
    key = (table.name, str(column), str(value))
    if key in seen:
        return ""
    seen.add(key)
    if table.name in _PROJECT_TABLES:
        return str(value)
    row = _project_probe_row(table, column, value)
    if row is None:
        return ""
    direct_value = _direct_project_value(row)
    if direct_value:
        return direct_value
    return _project_id_from_row_foreign_keys(table, row, depth, seen)


def _direct_object_project_id(obj) -> str:
    for direct in ("project_id", "source_project_id", "target_project_id"):
        value = _safe_attr(obj, direct)
        if value not in (None, ""):
            return str(value)
    return ""


def _mapper_and_table(obj):
    try:
        mapper = sqlalchemy_inspect(obj).mapper
        return mapper, mapper.local_table
    except Exception:
        return None, None


def _single_primary_id(mapper, obj) -> str:
    try:
        if len(mapper.primary_key) != 1:
            return ""
        return str(_safe_attr(obj, mapper.primary_key[0].key) or "")
    except Exception:
        return ""


def _object_fk_candidates(obj, table):
    for column in table.columns:
        value = _safe_attr(obj, column.key or column.name)
        if value in (None, ""):
            continue
        for foreign_key in column.foreign_keys:
            parent_column = foreign_key.column
            yield parent_column.table, parent_column, value


def _project_id_from_object_foreign_keys(obj, table) -> str:
    for parent_table, parent_column, value in _object_fk_candidates(obj, table):
        found = _tracked_project_row(parent_table, parent_column, value, 0, set())
        if found:
            return found
    return ""


def _safe_related_object(obj, relationship: str):
    try:
        return getattr(obj, relationship, None)
    except Exception:
        return None


def _related_project_objects(obj):
    for relationship in ("project", "tm_project", "case", "test_case",
                         "requirement", "plan", "suite", "execution",
                         "copy_run", "run", "binding"):
        related = _safe_related_object(obj, relationship)
        if related is not None and related is not obj:
            yield related


def _project_id_from_relationships(obj, depth: int, seen: set) -> str:
    for related in _related_project_objects(obj):
        found = _project_id_for_object(related, depth + 1, seen)
        if found:
            return found
    return ""


def _project_id_for_object(obj, depth: int = 0, seen: set | None = None) -> str:
    if obj is None or depth > 4:
        return ""
    if seen is None:
        seen = set()
    if id(obj) in seen:
        return ""
    seen.add(id(obj))
    direct_value = _direct_object_project_id(obj)
    if direct_value:
        return direct_value
    mapper, table = _mapper_and_table(obj)
    if mapper is None:
        return ""
    primary_id = _single_primary_id(mapper, obj)
    if table.name in _PROJECT_TABLES:
        return primary_id
    foreign_key_project = _project_id_from_object_foreign_keys(obj, table)
    if foreign_key_project:
        return foreign_key_project
    return _project_id_from_relationships(obj, depth, seen)


def _values_equal(old, new) -> bool:
    try:
        return bool(old == new)
    except Exception:
        return False


def _object_primary_key_fields(obj) -> set:
    try:
        mapper = sqlalchemy_inspect(obj).mapper
        return {attr.key for attr in mapper.column_attrs
                if attr.columns and attr.columns[0].primary_key}
    except Exception:
        return set()


def _tracked_field_change(entry: dict, obj, field: str, pair: dict,
                          primary_keys: set):
    if field in primary_keys:
        return None
    old = pair.get("old")
    new = pair.get("new")
    if entry.get("state") == "new" and new is None:
        new = _safe_attr(obj, field)
    if old is None and new is None:
        return None
    if _values_equal(old, new):
        return None
    return {"old": old, "new": new}


def _presence_change(state: str) -> dict:
    if state not in {"new", "deleted"}:
        return {}
    created = state == "new"
    return {"presence": {"old": not created, "new": created}}


def _tracked_object_changes(entry: dict) -> dict:
    if entry.get("errors"):
        raise AuditWriteError(
            "Action refused because the audit record could not capture every "
            "changed field.")
    obj = entry.get("object")
    primary_keys = _object_primary_key_fields(obj)
    changes = {}
    for field, pair in (entry.get("fields") or {}).items():
        change = _tracked_field_change(entry, obj, field, pair, primary_keys)
        if change is not None:
            changes[field] = change
    if not changes:
        changes.update(_presence_change(entry.get("state", "")))
    return changes


def _select_tracked_object(event: str, detail: str,
                           spec: AuditRecordSpec) -> dict | None:
    try:
        _capture_session_changes(db.session)
        snapshots = dict(db.session.info.get(_AUDIT_TRACK_SNAPSHOTS, {}))
    except Exception:
        return None
    entries = list(snapshots.values())
    if not entries:
        return None
    if len(entries) == 1:
        return entries[0]
    event_object_type = classify_object_type(event)
    scored = [(_tracked_object_score(entry, event, detail, spec,
                                     event_object_type), entry)
              for entry in entries]
    scored.sort(key=lambda item: (item[0], item[1].get("order", 0)),
                reverse=True)
    best_score, best = scored[0]
    if len(scored) > 1 and best_score == scored[1][0] and best_score < 8:
        return None
    return best if best_score >= 3 else None


def _apply_tracked_object_context(event: str, detail: str,
                                  spec: AuditRecordSpec) -> AuditRecordSpec:
    entry = _select_tracked_object(event, detail, spec)
    if entry is None:
        return spec
    if spec.object_type and spec.object_type != entry.get("object_type", ""):
        # A direct-SQL or otherwise explicitly classified target must never
        # inherit changed fields from an unrelated ORM row that happens to be
        # pending in the same transaction.
        return spec
    event_object_type = classify_object_type(event)
    if spec.object_type:
        object_type = spec.object_type
    elif event_object_type == entry.get("object_type", ""):
        object_type = event_object_type
    else:
        object_type = entry.get("object_type", event_object_type)
    object_id = spec.object_id or _entry_primary_key(entry)
    project_id = spec.project_id or _project_id_for_object(entry.get("object"))
    changes = (spec.changes if spec.changes is not None
               else _tracked_object_changes(entry))
    return cast(AuditRecordSpec, replace(
        spec, object_type=object_type, object_id=object_id,
        project_id=project_id, changes=changes))


def _request_token_owner(username: str):
    """Individual owner behind generic legacy ``api`` actor labels."""
    if not has_request_context():
        return None
    if username != "api" and not (username or "").startswith("api:"):
        return None
    for attr in ("api_token_owner", "tm_api_user"):
        owner = getattr(g, attr, None)
        if owner is not None:
            return owner
    return None


def _actor_user(username: str, actor_user=None) -> User | None:
    if actor_user is not None:
        return actor_user
    token_owner = _request_token_owner(username)
    if username == "api" or (username or "").startswith("api:"):
        return token_owner
    if not username:
        return None
    try:
        return User.query.filter_by(username=username).first()
    except Exception:
        return None


def validate_event_code(code: str) -> str:
    if not valid_catalogue_code(code):
        raise ValueError(f"unknown audit event catalogue code: {code}")
    return code


def _limited_or_value(value, default, limit: int) -> str:
    selected = default if value is None else value
    return str(selected or "")[:limit]


def _limited_or_system(value) -> str:
    return str(value or "system")[:64]


def _limited_or_factory(value, fallback_factory, limit: int) -> str:
    selected = fallback_factory() if value is None else value
    return str(selected or "")[:limit]


def _resolve_reason_text(code: str, detail: str, spec: AuditRecordSpec) -> str:
    reason_text = (spec.reason if spec.reason is not None
                   else extract_embedded_reason(detail))
    if not reason_text:
        reason_text = submitted_reason()
    if spec.enforce_reason:
        return require_valid_reason(code, reason_text)
    return redact_text((reason_text or "").strip())


def _validated_outcome(event: str, outcome: str | None) -> str:
    outcome_value = (outcome or _infer_outcome(event)).strip().lower()
    if outcome_value not in OUTCOMES:
        raise ValueError(f"audit outcome must be one of {sorted(OUTCOMES)}")
    return outcome_value


def _new_audit_event(username: str, event: str, detail: str,
                     spec: AuditRecordSpec, code: str, reason_text: str,
                     outcome_value: str, source_value: str, user: User | None,
                     sequence: int, full_detail: str,
                     occurred_at) -> AuditEvent:
    return AuditEvent(
        occurred_at=occurred_at,
        username=_limited_or_value(username, "", 64),
        event=_limited_or_value(event, "", 64),
        detail=full_detail[:256], detail_full=full_detail,
        sequence_no=sequence,
        actor_user_id=getattr(user, "id", None),
        actor_key=_limited_or_system(username),
        event_code=code,
        object_type=_limited_or_factory(
            spec.object_type, lambda: classify_object_type(event), 64),
        object_id=_limited_or_factory(
            spec.object_id, lambda: _infer_object_id(detail), 128),
        project_id=_limited_or_factory(
            spec.project_id, lambda: _infer_project_id(detail), 64),
        outcome=outcome_value,
        source=source_value,
        request_id=_limited_or_factory(spec.request_id, _request_id, 64),
        session_id=_limited_or_factory(spec.session_id, _session_id, 64),
        token_id=_limited_or_factory(spec.token_id, _token_id, 64),
        reason=reason_text,
        content_reference=_limited_or_value(spec.content_reference, "", 256),
        content_hash=_limited_or_value(spec.content_hash, "", 64),
        is_legacy=False,
    )


def _add_actor_identity(row: AuditEvent, username: str,
                        user: User | None) -> None:
    display_name = (getattr(user, "display_name", None)
                    or getattr(user, "username", None)
                    or (username or "system"))
    identity = AuditActorIdentity(
        audit_event=row,
        user_id=getattr(user, "id", None),
        actor_key=_limited_or_system(username),
        username=_limited_or_value(
            getattr(user, "username", None), username or "system", 64),
        display_name=str(display_name)[:128])
    db.session.add(identity)


def _apply_chain_hash(row: AuditEvent) -> None:
    """Link and hash one complete record before its first INSERT flush."""
    from .audit_integrity import compute_record_hash, previous_hash_for
    with db.session.no_autoflush:
        previous = previous_hash_for(int(row.sequence_no))
    if not previous:
        raise AuditWriteError("audit chain starting record is missing")
    row.previous_hash = previous
    row.record_hash = compute_record_hash(row, previous)


def _queue_clock_anomaly(sequence: int, occurred_at, actual_now,
                         last_recorded) -> None:
    """Insert the GX-INT-09 anomaly record before the triggering event."""
    from .audit_integrity import CLOCK_ANOMALY_EVENT_CODE, canonical_json
    from .logs import OperationalLog, write_emitting_row
    detail = (f"Server clock moved backwards during audit writing; server time "
              f"{actual_now.isoformat()} was earlier than the last recorded audit "
              f"timestamp {last_recorded.isoformat()}. Sequence order remains authoritative.")
    row = AuditEvent(
        occurred_at=occurred_at, username="system",
        event=CLOCK_ANOMALY_EVENT_CODE, detail=detail[:256],
        detail_full=detail, sequence_no=sequence, actor_user_id=None,
        actor_key="system", event_code=CLOCK_ANOMALY_EVENT_CODE,
        object_type="audit_clock", object_id="server-clock", project_id="",
        outcome="failed", source="system", request_id=_request_id(),
        session_id=_session_id(), token_id=_token_id(), reason="",
        changes_json=canonical_json({
            "server_clock_utc": actual_now.isoformat(),
            "last_recorded_utc": last_recorded.isoformat(),
            "sequence_order": "authoritative"}),
        content_reference="", content_hash="", is_legacy=False)
    row.identity = AuditActorIdentity(
        user_id=None, actor_key="system", username="system",
        display_name="System")
    _apply_chain_hash(row)
    db.session.add(row)
    write_emitting_row(OperationalLog(
        occurred_at=occurred_at, component="audit-trail", severity="critical",
        category="audit-system", source="audit-system", message=detail,
        details="clock_anomaly", correlation_id=row.request_id,
        outcome="failed"))
    db.session.flush()  # the anomaly becomes the ordinary row's chain predecessor


def _monotonic_audit_time() -> tuple[object, bool, object, object | None]:
    """Return (write timestamp, backwards-clock flag, actual now, last time).

    Equal clock ticks are valid contemporaneous evidence, especially on
    platforms with coarse timer granularity. Only a strictly earlier server
    clock is a backwards-clock anomaly; ties are ordered by the authoritative
    audit sequence rather than by fabricating a later wall-clock instant.
    """
    from .audit_integrity import latest_chain_occurred_at
    actual = utcnow()
    last = latest_chain_occurred_at()
    if last is not None and actual < last:
        return last + timedelta(microseconds=1), True, actual, last
    return actual, False, actual, last


def _write_audit_record(username: str, event: str, detail: str = "", *,
                        spec: AuditRecordSpec) -> AuditEvent:
    """Write one structured hash-chained row in the current transaction.

    This function flushes but never commits. The caller's business change and
    this row therefore share the caller's transaction boundary. Set
    ``enforce_reason`` for actions governed by GX-AUD-03; existing
    compatibility call sites are progressively migrated to that strict path.
    """
    from .audit import plain_audit_detail
    from .audit_integrity import ensure_chain_start
    from .logs import redact

    install_audit_change_tracking()
    _capture_session_changes(db.session)
    code = validate_event_code(
        (spec.event_code or canonical_event_code(event)).strip())
    reason_text = _resolve_reason_text(code, detail, spec)
    outcome_value = _validated_outcome(event, spec.outcome)
    source_value = infer_source(spec.source)
    user = _actor_user(username, spec.actor_user)

    # Allocation takes the sequence-row lock before the chain-start probe.
    # That serialization is load-bearing: exactly one first writer can create
    # the documented starting record, and no allocated ordinary sequence is
    # burned while competing writers wait.
    sequence = allocate_sequence()
    from .audit_integrity import chain_start
    start_preexisted = chain_start() is not None
    start_row = ensure_chain_start()
    occurred_at, clock_backwards, actual_now, last_recorded = _monotonic_audit_time()
    if clock_backwards and not start_preexisted and start_row is not None:
        # The migration/bootstrap starting record is created by this very
        # first write. Ordering it one microsecond earlier is chain formatting,
        # not a server-clock anomaly alarm.
        occurred_at = start_row.occurred_at + timedelta(microseconds=1)
        clock_backwards = False
    if clock_backwards and code != "audit.clock_anomaly":
        _queue_clock_anomaly(sequence, occurred_at, actual_now, last_recorded)
        sequence = allocate_sequence()
        occurred_at = last_recorded + timedelta(microseconds=2)

    spec = _apply_tracked_object_context(event, detail, spec)
    full_detail = redact(plain_audit_detail(username, event, detail))
    row = _new_audit_event(
        username, event, detail, spec, code, reason_text, outcome_value,
        source_value, user, sequence, full_detail, occurred_at)
    row.changes_json = _normalise_changes(row, spec.changes)
    _apply_chain_hash(row)
    db.session.add(row)
    _add_actor_identity(row, username, user)
    db.session.flush()
    return row


def write_audit_record(username: str, event: str, detail: str = "", **kwargs) -> AuditEvent:
    """Fail-closed public audit writer used by product mutations.

    Any construction/persistence failure rolls back the caller's transaction
    (therefore the business change too), raises the early alarm condition and
    rethrows a clear refusal. ``AuditReasonRequired`` remains a validation
    refusal rather than an audit-system failure alarm.
    """
    try:
        return _write_audit_record(
            username, event, detail, spec=AuditRecordSpec(**kwargs))
    except AuditReasonRequired:
        raise
    except Exception as exc:
        db.session.rollback()
        audit_write_failed(None, exc)
        if isinstance(exc, AuditWriteError):
            raise
        raise AuditWriteError(
            "Action refused because the audit record could not be written.") from exc


def audit_write_failed(row: AuditEvent | None, exc: Exception) -> None:
    """Raise the audit-write alarm after the refused action rolled back."""
    message = ("Audit write failed; the action was refused and rolled back: "
               f"{type(exc).__name__}")
    try:
        from .alarms import raise_condition
        raise_condition(AUDIT_WRITE_ALARM, message,
                        source_key="audit_write",
                        details=getattr(row, "request_id", "") or "")
        return
    except Exception:
        db.session.rollback()
    try:
        from .logs import emit
        emit("audit-trail", message, severity="critical", category="config",
             correlation_id=getattr(row, "request_id", "") or "",
             details=AUDIT_WRITE_ALARM, source="audit-system")
    except Exception:
        pass


def user_has_audit_footprint(user_id: int) -> bool:
    """Whether any audit entry is attributable to the user, including legacy rows.

    GX-MIG preserves legacy rows unchanged, so their blank stable-actor column
    cannot be backfilled. The compatibility username projection and identity
    snapshots therefore remain part of the deletion-protection footprint test.
    """
    user = db.session.get(User, user_id)
    if user is None:
        return False
    return AuditEvent.query.filter(
        db.or_(AuditEvent.actor_user_id == user_id,
               AuditEvent.username == user.username,
               AuditEvent.actor_key == user.username)
    ).first() is not None or AuditActorIdentity.query.filter_by(
        user_id=user_id).first() is not None


def pseudonymise_audit_identity(user: User, *, actor_username: str,
                                reason: str) -> int:
    """Pseudonymise identity snapshots for ``user`` inside this transaction.

    Audit rows and future hash-chain content are untouched. The account is
    deactivated because hard deletion is forbidden once a footprint exists.
    Returns the number of identity snapshots updated.
    """
    code = "user.pseudonymised"
    reason_text = require_valid_reason(code, reason)
    marker = f"erased-user-{user.id}"
    rows = AuditActorIdentity.query.filter_by(user_id=user.id).all()
    for row in rows:
        row.username = marker[:64]
        row.display_name = f"Pseudonymised user {user.id}"[:128]
        row.actor_key = marker[:64]
        row.pseudonymised = True
    user.is_active = False
    user.session_version += 1
    write_audit_record(
        actor_username, "user.pseudonymised",
        f"user id {user.id} pseudonymised", actor_user=None,
        object_type="user", object_id=str(user.id), reason=reason_text,
        enforce_reason=True)
    return len(rows)
