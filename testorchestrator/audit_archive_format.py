"""Open audit-trail archive row format.

The JSON-lines representation is deliberately self-contained: a reader does
not need product code or database access to inspect an archived audit event,
its immutable identity snapshot, or linked oversize change values. The field
set also preserves every input needed to recompute the audit hash chain.
"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

AUDIT_ARCHIVE_FORMAT = "audit-trail-archive/1.0"


def _canonical(value) -> str:
    from .audit_integrity import canonical_datetime
    return canonical_datetime(value)


def _or_empty(value):
    return value or ""


def _changes_json_text(value):
    return value or "{}"


def _row_oversize_values(row):
    return getattr(row, "oversize_values", []) or []


def _oversize_value_payload(value) -> dict:
    value_text = _or_empty(value.value_text)
    digest = hashlib.sha256(value_text.encode("utf-8")).hexdigest()
    if digest != _or_empty(value.value_hash):
        raise ValueError("oversize audit change value hash does not match content")
    return {
        "id": value.id,
        "field_name": _or_empty(value.field_name),
        "value_side": _or_empty(value.value_side),
        "value_hash": _or_empty(value.value_hash),
        "value_text": value_text,
        "created_at": _canonical(value.created_at),
    }


def _row_changes(row):
    try:
        return json.loads(_changes_json_text(row.changes_json))
    except ValueError as exc:
        raise ValueError("audit row with oversize values has unreadable changes") from exc


def _oversize_references(changes):
    for item in changes.get("fields", []):
        for side in ("old", "new"):
            packed = item.get(side) or {}
            if packed.get("inline"):
                continue
            yield packed


def _validate_oversize_references(changes, oversize_values: list[dict]) -> None:
    by_id = {value["id"]: value for value in oversize_values}
    references = 0
    for packed in _oversize_references(changes):
        linked = by_id.get(packed.get("value_id"))
        if linked is None or linked["value_hash"] != packed.get("hash"):
            raise ValueError(
                "audit row references an oversize value missing from the archive")
        references += 1
    if references != len(oversize_values):
        raise ValueError("not every oversize audit value is referenced by the row")


def _validated_oversize_values(row) -> list[dict]:
    """Serialize linked full values only when their hashes/references are complete."""
    oversize_values = [_oversize_value_payload(value)
                       for value in _row_oversize_values(row)]
    if not oversize_values:
        return []
    _validate_oversize_references(_row_changes(row), oversize_values)
    return oversize_values


def _detail_full(row):
    return row.detail_full or row.detail or ""


def _identity_payload(identity):
    if identity is None:
        return None
    return {
        "user_id": identity.user_id,
        "actor_key": _or_empty(identity.actor_key),
        "username": _or_empty(identity.username),
        "display_name": _or_empty(identity.display_name),
        "pseudonymised": bool(identity.pseudonymised),
    }


def serialize_audit_archive_row(row) -> dict:
    """Return the complete open-archive payload for one audit event."""
    identity = getattr(row, "identity", None)
    oversize_values = _validated_oversize_values(row)
    return {
        "archive_format": AUDIT_ARCHIVE_FORMAT,
        "id": row.id,
        "sequence_no": row.sequence_no,
        "occurred_at": _canonical(row.occurred_at),
        "username": _or_empty(row.username),
        "event": _or_empty(row.event),
        "detail": _or_empty(row.detail),
        "detail_full": _detail_full(row),
        "actor_user_id": row.actor_user_id,
        "actor_key": _or_empty(row.actor_key),
        "event_code": _or_empty(row.event_code),
        "object_type": _or_empty(row.object_type),
        "object_id": _or_empty(row.object_id),
        "project_id": _or_empty(row.project_id),
        "outcome": _or_empty(row.outcome),
        "source": _or_empty(row.source),
        "request_id": _or_empty(row.request_id),
        "session_id": _or_empty(row.session_id),
        "token_id": _or_empty(row.token_id),
        "reason": _or_empty(row.reason),
        "changes_json": _changes_json_text(row.changes_json),
        "content_reference": _or_empty(row.content_reference),
        "content_hash": _or_empty(row.content_hash),
        "is_legacy": bool(row.is_legacy),
        "previous_hash": _or_empty(row.previous_hash),
        "record_hash": _or_empty(row.record_hash),
        "identity": _identity_payload(identity),
        "oversize_values": oversize_values,
    }


def audit_archive_namespace(payload: dict) -> SimpleNamespace:
    """Reconstruct the attribute surface used by chain/legacy verification."""
    keys = (
        "id", "sequence_no", "occurred_at", "username", "event", "detail",
        "detail_full", "actor_user_id", "actor_key", "event_code",
        "object_type", "object_id", "project_id", "outcome", "source",
        "request_id", "session_id", "token_id", "reason", "changes_json",
        "content_reference", "content_hash", "is_legacy", "previous_hash",
        "record_hash",
    )
    return SimpleNamespace(**{key: payload.get(key) for key in keys})
