"""Operational Logs — structured component events, distinct from the
Audit trail. Admin-only; sources are allowlisted (never arbitrary fs
paths); remote worker logs are NOT collected and are shown as
unavailable honestly.

Delta-3 enrichment: every row carries a stable sequence number, product
instance/version identity, a catalogue event code and an outcome. Security
categories (and critical rows in any category) are hash-chained per
category using the same canonicalisation rules as the audit chain.
"""
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from flask import current_app, g, has_request_context
from flask_login import current_user
from sqlalchemy import DDL, text
from sqlalchemy import event as sqlalchemy_event

from .extensions import db

SEVERITIES = ("debug", "info", "warning", "error", "critical")
CATEGORIES = ("system", "dispatch", "execution", "report",
              "worker", "auth", "config", "storage", "audit-system")
CHAINED_CATEGORIES = frozenset({"auth", "config", "storage", "audit-system"})
MESSAGE_LIMIT = 4000
TRUNCATION_MARKER = "… [truncated]"
OUTCOMES = frozenset({"success", "denied", "failed"})
ZERO_HASH = "0" * 64
CHAIN_START_EVENT_CODE = "operational.chain_started"
CHAIN_FORMAT = "operational-log-record-sha256-v1"
ARCHIVE_FORMAT = "operational-log-archive/1.0"
USERS_ID_FK = "users.id"


class OperationalLog(db.Model):
    __tablename__ = "operational_logs"
    id = db.Column(db.Integer, primary_key=True)
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False,
                            default=lambda: datetime.now(timezone.utc),
                            index=True)
    severity = db.Column(db.String(12), nullable=False, default="info",
                         index=True)
    component = db.Column(db.String(64), nullable=False, index=True)
    category = db.Column(db.String(32), nullable=False, default="system",
                         index=True)
    project_id = db.Column(db.String(64), index=True)
    execution_id = db.Column(db.String(64), index=True)
    worker_id = db.Column(db.String(64), index=True)
    correlation_id = db.Column(db.String(64), index=True)
    source = db.Column(db.String(64), nullable=False, default="portal")
    message = db.Column(db.String(MESSAGE_LIMIT), nullable=False)
    details = db.Column(db.Text, default="")
    sequence_no = db.Column(db.Integer, nullable=True, unique=True, index=True)
    instance_id = db.Column(db.String(64), nullable=False, default="",
                            index=True)
    product_version = db.Column(db.String(64), nullable=False, default="")
    event_code = db.Column(db.String(96), nullable=False,
                           default="operational.event", index=True)
    outcome = db.Column(db.String(16), nullable=False, default="success",
                        index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    message_truncated = db.Column(db.Boolean, nullable=False, default=False)
    message_full_hash = db.Column(db.String(64), nullable=False, default="")
    previous_hash = db.Column(db.String(64), nullable=False, default="")
    record_hash = db.Column(db.String(64), nullable=False, default="", index=True)


class OperationalLogSequenceState(db.Model):
    """Gap-free operational sequence allocator; updated in the write txn."""

    __tablename__ = "operational_log_sequence_state"

    id = db.Column(db.Integer, primary_key=True)
    next_sequence = db.Column(db.Integer, nullable=False, default=1)


class OperationalLogRetentionPolicy(db.Model):
    """Per-category retention configuration and upgrade-review state."""

    __tablename__ = "operational_log_retention_policies"

    category = db.Column(db.String(32), primary_key=True)
    retention_days = db.Column(db.Integer, nullable=True)
    floor_days = db.Column(db.Integer, nullable=False, default=30)
    reviewed = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    updated_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                   nullable=True)
    updated_by_key = db.Column(db.String(64), nullable=False, default="system")
    review_reason = db.Column(db.Text, nullable=False, default="")


class OperationalLogArchive(db.Model):
    """Verified archive-batch evidence for rows removed by retention."""

    __tablename__ = "operational_log_archives"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           index=True)
    category = db.Column(db.String(32), nullable=False, index=True)
    format_version = db.Column(db.String(64), nullable=False,
                               default=ARCHIVE_FORMAT)
    first_sequence = db.Column(db.Integer, nullable=True, index=True)
    last_sequence = db.Column(db.Integer, nullable=True, index=True)
    first_row_id = db.Column(db.Integer, nullable=True)
    last_row_id = db.Column(db.Integer, nullable=True)
    row_ids_csv = db.Column(db.Text, nullable=False, default="",
                            server_default="")
    row_count = db.Column(db.Integer, nullable=False)
    first_occurred_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_occurred_at = db.Column(db.DateTime(timezone=True), nullable=True)
    first_chain_hash = db.Column(db.String(64), nullable=False, default="")
    last_chain_hash = db.Column(db.String(64), nullable=False, default="")
    data_path = db.Column(db.String(1024), nullable=False)
    manifest_path = db.Column(db.String(1024), nullable=False)
    data_sha256 = db.Column(db.String(64), nullable=False)
    manifest_sha256 = db.Column(db.String(64), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="verified",
                       index=True)
    verification_error = db.Column(db.Text, nullable=False, default="")


class OperationalLogSeal(db.Model):
    """Immutable database copy of one operational category-chain seal.

    Operational chains are independent per category but share the global
    operational sequence space. ``record_count`` is the number of chained
    records in this category through ``last_sequence``; archived chain rows
    remain part of that count because the open archive is integrity evidence.
    """

    __tablename__ = "operational_log_seals"

    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String(32), nullable=False, index=True)
    seal_type = db.Column(db.String(16), nullable=False, index=True)
    first_sequence = db.Column(db.Integer, nullable=False)
    last_sequence = db.Column(db.Integer, nullable=False, index=True)
    last_hash = db.Column(db.String(64), nullable=False)
    record_count = db.Column(db.Integer, nullable=False)
    sealed_at = db.Column(db.DateTime(timezone=True), nullable=False)
    external_status = db.Column(db.String(32), nullable=False,
                                default="not_configured")
    external_reference = db.Column(db.String(512), nullable=False, default="")
    external_error = db.Column(db.Text, nullable=False, default="")
    seal_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_by_user_id = db.Column(db.Integer, nullable=True, index=True)
    created_by_key = db.Column(db.String(64), nullable=False, default="system")


class OperationalLogIntegrityRun(db.Model):
    """Immutable completed operational-chain verification report."""

    __tablename__ = "operational_log_integrity_runs"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    trigger_source = db.Column(db.String(16), nullable=False, index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(16), nullable=False, index=True)
    first_failing_sequence = db.Column(db.Integer, nullable=True, index=True)
    failure_nature = db.Column(db.String(32), nullable=False, default="")
    failure_message = db.Column(db.Text, nullable=False, default="")
    checked_count = db.Column(db.Integer, nullable=False, default=0)
    last_sequence = db.Column(db.Integer, nullable=True)
    last_hash = db.Column(db.String(64), nullable=False, default="")
    seal_count = db.Column(db.Integer, nullable=False, default=0)
    external_status = db.Column(db.String(32), nullable=False,
                                default="not_configured")
    created_by_user_id = db.Column(db.Integer, nullable=True)
    created_by_key = db.Column(db.String(64), nullable=False, default="system")


class OperationalLogLegalHold(db.Model):
    """Singleton legal-hold switch; while enabled no log row is removed."""

    __tablename__ = "operational_log_legal_hold"

    id = db.Column(db.Integer, primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    updated_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                   nullable=True)
    updated_by_key = db.Column(db.String(64), nullable=False, default="system")
    reason = db.Column(db.Text, nullable=False, default="")


class OperationalLogOutputBuffer(db.Model):
    """Durable store-and-forward queue for structured output events."""

    __tablename__ = "operational_log_output_buffer"

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.String(96), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           index=True)
    payload_json = db.Column(db.Text, nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    next_retry_at = db.Column(db.DateTime(timezone=True), nullable=False,
                              default=lambda: datetime.now(timezone.utc),
                              index=True)
    last_attempt_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_error = db.Column(db.Text, nullable=False, default="")


class OperationalLogOutputState(db.Model):
    """Singleton cross-process delivery state shown on the health page."""

    __tablename__ = "operational_log_output_state"

    id = db.Column(db.Integer, primary_key=True)
    last_success_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_success_sink = db.Column(db.String(32), nullable=False, default="")
    last_error = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


def _install_operational_integrity_barriers() -> None:
    """Database mutation barriers for immutable seal/verification evidence."""
    immutable = (
        (OperationalLogArchive.__table__, "operational_log_archives"),
        (OperationalLogSeal.__table__, "operational_log_seals"),
        (OperationalLogIntegrityRun.__table__, "operational_log_integrity_runs"),
    )
    for table, table_name in immutable:
        for operation in ("UPDATE", "DELETE"):
            ddl = DDL(
                f"CREATE TRIGGER {table_name}_no_{operation.lower()} "
                f"BEFORE {operation} ON {table_name} FOR EACH ROW BEGIN "
                "SELECT RAISE(ABORT, 'operational log integrity records are immutable'); "
                "END").execute_if(dialect="sqlite")
            sqlalchemy_event.listen(table, "after_create", ddl)

    function = DDL("""
CREATE OR REPLACE FUNCTION operational_log_reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'operational log integrity records are immutable';
END;
$$ LANGUAGE plpgsql
""").execute_if(dialect="postgresql")
    for table, table_name in immutable:
        sqlalchemy_event.listen(table, "after_create", function)
        sqlalchemy_event.listen(
            table, "after_create",
            DDL(f"CREATE TRIGGER {table_name}_barrier BEFORE UPDATE OR DELETE "
                f"ON {table_name} FOR EACH ROW EXECUTE FUNCTION "
                "operational_log_reject_mutation()").execute_if(dialect="postgresql"))


_install_operational_integrity_barriers()


@dataclass(frozen=True)
class OperationalChainEvaluation:
    status: str
    first_failing_sequence: int | None = None
    failure_nature: str = ""
    failure_message: str = ""
    checked_count: int = 0
    last_sequence: int | None = None
    last_hash: str = ""


def _now():
    return datetime.now(timezone.utc)


def _canonical_datetime(value) -> str:
    from .audit_integrity import canonical_datetime
    return canonical_datetime(value)


def canonical_json(value) -> str:
    from .audit_integrity import canonical_json as audit_canonical_json
    return audit_canonical_json(value)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def truncate_message(redacted: str) -> tuple[str, bool, str]:
    """Return (stored message, truncated flag, SHA-256 of the full text)."""
    full_hash = sha256_text(redacted)
    if len(redacted) <= MESSAGE_LIMIT:
        return redacted, False, full_hash
    keep = MESSAGE_LIMIT - len(TRUNCATION_MARKER)
    return redacted[:keep] + TRUNCATION_MARKER, True, full_hash


def product_version() -> str:
    try:
        return str(current_app.config.get("RELEASE_METADATA", {}).get(
            "version") or "dev")[:64]
    except RuntimeError:
        return "dev"


def operational_log_instance_id() -> str:
    """Stable product-instance identifier, generated once and persisted."""
    from . import settings as settings_mod
    value = str(settings_mod.get("operational_log_instance_id", "") or "")
    if value:
        return value[:64]
    value = (os.environ.get("TO_INSTALL_ID") or uuid.uuid4().hex)[:64]
    settings_mod.set("operational_log_instance_id", value)
    return value


def allocate_sequence() -> int:
    """Allocate the next gap-free operational sequence in this transaction."""
    result = db.session.execute(text(
        "UPDATE operational_log_sequence_state "
        "SET next_sequence = next_sequence + 1 WHERE id = 1"))
    if result.rowcount == 0:
        dialect = db.session.bind.dialect.name if db.session.bind else ""
        if dialect == "sqlite":
            db.session.execute(text(
                "INSERT OR IGNORE INTO operational_log_sequence_state "
                "(id, next_sequence) VALUES (1, 1)"))
        elif dialect.startswith("postgres"):
            db.session.execute(text(
                "INSERT INTO operational_log_sequence_state "
                "(id, next_sequence) VALUES (1, 1) ON CONFLICT (id) DO NOTHING"))
        else:
            db.session.add(OperationalLogSequenceState(id=1, next_sequence=1))
            db.session.flush()
        result = db.session.execute(text(
            "UPDATE operational_log_sequence_state "
            "SET next_sequence = next_sequence + 1 WHERE id = 1"))
    if result.rowcount != 1:
        raise RuntimeError("operational-log sequence counter could not be allocated")
    sequence = db.session.execute(text(
        "SELECT next_sequence - 1 FROM operational_log_sequence_state "
        "WHERE id = 1")).scalar_one()
    return int(sequence)


def chain_applies(category: str, severity: str, event_code: str = "") -> bool:
    return (category in CHAINED_CATEGORIES or severity == "critical" or
            event_code == CHAIN_START_EVENT_CODE)


def legacy_entry_payload(row) -> dict:
    """Canonical pre-chain operational row content sealed by migration."""
    return {
        "id": getattr(row, "id", None),
        "occurred_at": _canonical_datetime(getattr(row, "occurred_at", None)),
        "severity": getattr(row, "severity", "") or "",
        "component": getattr(row, "component", "") or "",
        "category": getattr(row, "category", "") or "",
        "project_id": getattr(row, "project_id", "") or "",
        "execution_id": getattr(row, "execution_id", "") or "",
        "worker_id": getattr(row, "worker_id", "") or "",
        "correlation_id": getattr(row, "correlation_id", "") or "",
        "source": getattr(row, "source", "") or "",
        "message": getattr(row, "message", "") or "",
        "details": getattr(row, "details", "") or "",
    }


def legacy_range_hash(rows) -> str:
    return sha256_text(canonical_json({
        "format": "operational-log-legacy-range-sha256-v1",
        "legacy_records": [legacy_entry_payload(row) for row in rows],
    }))


def chain_payload(row) -> dict:
    return {
        "sequence_no": row.sequence_no,
        "occurred_at": _canonical_datetime(row.occurred_at),
        "severity": row.severity or "",
        "component": row.component or "",
        "category": row.category or "",
        "project_id": row.project_id or "",
        "execution_id": row.execution_id or "",
        "worker_id": row.worker_id or "",
        "correlation_id": row.correlation_id or "",
        "source": row.source or "",
        "instance_id": row.instance_id or "",
        "product_version": row.product_version or "",
        "event_code": row.event_code or "",
        "outcome": row.outcome or "",
        "actor_user_id": row.actor_user_id,
        "message": row.message or "",
        "message_truncated": bool(row.message_truncated),
        "message_full_hash": row.message_full_hash or "",
        "details": row.details or "",
    }


def compute_record_hash(row, previous_hash: str | None = None) -> str:
    previous = (row.previous_hash if previous_hash is None else previous_hash) or ""
    canonical = canonical_json({
        "format": "operational-log-record-sha256-v1",
        "previous_hash": previous,
        "record": chain_payload(row),
    })
    return sha256_text(canonical)


def _previous_chained_row(category: str, sequence: int):
    with db.session.no_autoflush:
        return (OperationalLog.query
                .filter(OperationalLog.category == category,
                        OperationalLog.sequence_no < sequence,
                        OperationalLog.record_hash != "")
                .order_by(OperationalLog.sequence_no.desc())
                .first())


def _latest_archive_boundary(category: str, before_sequence: int | None = None):
    query = (OperationalLogArchive.query
             .filter(OperationalLogArchive.category == category,
                     OperationalLogArchive.status == "verified",
                     OperationalLogArchive.last_chain_hash != ""))
    if before_sequence is not None:
        query = query.filter(OperationalLogArchive.last_sequence < before_sequence)
    return (query.order_by(OperationalLogArchive.last_sequence.desc(),
                           OperationalLogArchive.created_at.desc())
            .first())


def chain_start_detail_payload(category: str, legacy_rows=(), *,
                               bootstrap_reason: str,
                               extra_details: dict | None = None) -> tuple[dict, str]:
    """Return the documented machine-readable chain-start payload."""
    rows = list(legacy_rows or [])
    legacy_hash = legacy_range_hash(rows)
    payload = {
        "category": category,
        "chain_scope": ("category" if category in CHAINED_CATEGORIES
                        else "critical-severity entries"),
        "bootstrap_reason": bootstrap_reason,
        "legacy_record_count": len(rows),
        "legacy_range_sha256": legacy_hash,
        "chain_format": CHAIN_FORMAT,
    }
    payload.update(extra_details or {})
    return payload, legacy_hash


def chain_start_content(category: str, legacy_rows=(), *, bootstrap_reason: str,
                        detail_suffix: str = "",
                        extra_details: dict | None = None) -> tuple[str, str, str]:
    """Return (human detail, canonical JSON details, legacy-range hash)."""
    payload, legacy_hash = chain_start_detail_payload(
        category, legacy_rows, bootstrap_reason=bootstrap_reason,
        extra_details=extra_details)
    detail = (f"Operational log hash chain started for category {category}; "
              f"{payload['legacy_record_count']} legacy pre-chain entries sealed "
              f"with SHA-256 {legacy_hash}.")
    if detail_suffix:
        detail += " " + detail_suffix.strip()
    return detail, canonical_json(payload), legacy_hash


def new_chain_start_row(category: str, sequence_no: int, legacy_rows=(), *,
                        occurred_at=None, bootstrap_reason: str,
                        detail_suffix: str = "",
                        extra_details: dict | None = None) -> OperationalLog:
    """Construct the documented first record of one operational category chain."""
    detail, details_json, _legacy_hash = chain_start_content(
        category, legacy_rows, bootstrap_reason=bootstrap_reason,
        detail_suffix=detail_suffix, extra_details=extra_details)
    stored_message, truncated, full_hash = truncate_message(detail)
    row = OperationalLog(
        occurred_at=occurred_at or _now(), severity="info",
        component="operational-log", category=category, project_id=None,
        execution_id=None, worker_id=None, correlation_id="", source="system",
        message=stored_message, details=details_json, sequence_no=sequence_no,
        instance_id=operational_log_instance_id(),
        product_version=product_version(),
        event_code=CHAIN_START_EVENT_CODE, outcome="success",
        actor_user_id=None, message_truncated=truncated,
        message_full_hash=full_hash, previous_hash=ZERO_HASH)
    row.record_hash = compute_record_hash(row, ZERO_HASH)
    return row


def chain_start_for_category(category: str):
    with db.session.no_autoflush:
        return (OperationalLog.query
                .filter(OperationalLog.category == category,
                        OperationalLog.event_code == CHAIN_START_EVENT_CODE)
                .order_by(OperationalLog.sequence_no.asc())
                .first())


def _first_sequence_chain_row(category: str):
    with db.session.no_autoflush:
        return (OperationalLog.query
                .filter(OperationalLog.category == category,
                        OperationalLog.sequence_no.isnot(None),
                        OperationalLog.record_hash != "")
                .order_by(OperationalLog.sequence_no.asc())
                .first())


def _legacy_chain_candidates(category: str) -> list[OperationalLog]:
    """Unsequenced rows that belong to this category's chain scope."""
    query = (OperationalLog.query
             .filter(OperationalLog.category == category,
                     OperationalLog.sequence_no.is_(None),
                     OperationalLog.record_hash == ""))
    if category not in CHAINED_CATEGORIES:
        query = query.filter(OperationalLog.severity == "critical")
    with db.session.no_autoflush:
        return query.order_by(OperationalLog.id.asc()).all()


def ensure_category_chain_start(category: str, sequence_no: int, *,
                                occurred_at=None) -> OperationalLog | None:
    """Create the documented chain head when this category chain first starts.

    The caller must already have allocated ``sequence_no``; allocation takes the
    sequence-state row lock, so concurrent first writers serialize before this
    existence probe. Verified archive evidence means the chain historically
    started and must continue from that evidence rather than starting again.
    A sequence-bearing chain without a start is defective pre-fix data owned by
    the migration backfill; runtime must not hide it by opening a second chain.
    """
    if chain_start_for_category(category) is not None:
        return None
    if _latest_archive_boundary(category) is not None:
        return None
    if _first_sequence_chain_row(category) is not None:
        return None
    row = new_chain_start_row(
        category, sequence_no, _legacy_chain_candidates(category),
        occurred_at=occurred_at,
        bootstrap_reason="runtime-first-chained-entry")
    db.session.add(row)
    db.session.flush()
    return row


def _chain_predecessor_hash(category: str, sequence: int) -> str | None:
    """Return the newest live-or-verified-archive chain tip before sequence."""
    previous = _previous_chained_row(category, sequence)
    archive = _latest_archive_boundary(category, before_sequence=sequence)
    if previous is not None and (
            archive is None or archive.last_sequence is None or
            int(previous.sequence_no) > int(archive.last_sequence)):
        return previous.record_hash
    if archive is not None:
        return archive.last_chain_hash
    if previous is not None:
        return previous.record_hash
    return None


def _sequence_with_chain_start(row: OperationalLog, first_sequence: int):
    """Assign row sequence, inserting the category chain head first if needed."""
    if not chain_applies(row.category, row.severity, row.event_code):
        return first_sequence, None
    start = ensure_category_chain_start(
        row.category, first_sequence, occurred_at=row.occurred_at)
    if start is not None:
        return allocate_sequence(), start
    return first_sequence, None


def _apply_chain_hash(row: OperationalLog) -> None:
    previous_hash = _chain_predecessor_hash(row.category, int(row.sequence_no))
    if previous_hash is None:
        raise RuntimeError(
            f"operational log category {row.category} has no documented "
            "chain starting record or verified archive boundary")
    row.previous_hash = previous_hash
    row.record_hash = compute_record_hash(row, row.previous_hash)


def infer_event_code(category: str, severity: str, source: str,
                     details: str) -> str:
    detail_key = (details or "").strip().lower()
    if detail_key == "clock_anomaly":
        return "operational.clock_anomaly"
    if detail_key == "integrity_failure":
        return "operational.integrity_failure"
    if severity == "critical":
        return "operational.critical"
    if severity == "error":
        return "operational.failure"
    if severity == "warning":
        return "operational.warning"
    if category == "auth":
        return "operational.auth_event"
    if category == "config":
        return "operational.config_event"
    if category == "storage":
        return "operational.storage_event"
    if category == "audit-system" or source == "audit-system":
        return "operational.audit_system_event"
    return "operational.event"


def infer_outcome(severity: str, message: str) -> str:
    if "denied" in (message or "").lower() or "refused" in (message or "").lower():
        return "denied"
    if severity in ("error", "critical"):
        return "failed"
    return "success"


def _request_correlation_id() -> str:
    """Return the request correlation id shared with structured audit rows."""
    if not has_request_context():
        return ""
    existing = getattr(g, "audit_request_id", "")
    if existing:
        return str(existing)
    generated = uuid.uuid4().hex
    g.audit_request_id = generated
    return generated


def _request_actor_user_id() -> int | None:
    if not has_request_context():
        return None
    try:
        if getattr(current_user, "is_authenticated", False):
            return getattr(current_user, "id", None)
    except Exception:
        pass
    try:
        user = getattr(g, "tm_api_user", None) or getattr(g, "api_token_owner", None)
        return getattr(user, "id", None)
    except Exception:
        return None


def _details_text(details) -> str:
    if details in (None, ""):
        return ""
    if isinstance(details, str):
        return redact(details)
    return redact(json.dumps(details, ensure_ascii=False, sort_keys=True,
                             default=str))


_PRUNE_EVERY = 64
_emits_since_prune = 0


def _publish_operational_events(chain_start: OperationalLog | None,
                                row: OperationalLog) -> None:
    """Publish committed events in sequence order, fail-open at the boundary."""
    # Optional structured output — fail-open at the API boundary and durable
    # through the store-and-forward buffer, never weakening the DB rows. The
    # chain-start record is published in sequence order so receivers do not
    # mistake its sequence number for a gap.
    try:
        from . import log_output, logschema
        published = ([chain_start, row] if chain_start is not None else [row])
        for item in published:
            log_output.publish(logschema.operational_event(item))
    except Exception:
        pass


def _prune_after_emit() -> None:
    """Run the amortized retention scan after every fixed batch of emits."""
    # Prune amortized — a full archive/retention scan on every emit turns
    # hot paths (worker tick, dispatch) into O(n) per log line.
    global _emits_since_prune
    _emits_since_prune += 1
    if _emits_since_prune >= _PRUNE_EVERY:
        _emits_since_prune = 0
        prune()


def emit(component: str, message: str, *, severity: str = "info",
         category: str = "system", project_id=None, execution_id=None,
         worker_id=None, correlation_id=None, details: str = "",
         source: str = "portal", event_code: str | None = None,
         outcome: str | None = None, actor_user_id: int | None = None) -> OperationalLog:
    """Append one enriched structured operational event; prune to retention."""
    from .audit_catalogue import valid_operational_event_code
    severity_value = severity if severity in SEVERITIES else "info"
    category_value = category if category in CATEGORIES else "system"
    details_value = _details_text(details)
    if event_code:
        code = event_code.strip()
        if not valid_operational_event_code(code):
            raise ValueError(f"unknown operational event catalogue code: {code}")
    else:
        code = infer_event_code(category_value, severity_value, source,
                                details_value)
    outcome_value = (outcome or infer_outcome(severity_value, str(message))).lower()
    if outcome_value not in OUTCOMES:
        raise ValueError(f"operational outcome must be one of {sorted(OUTCOMES)}")
    redacted = redact(str(message))
    stored_message, truncated, full_hash = truncate_message(redacted)
    first_sequence = allocate_sequence()
    row = OperationalLog(
        occurred_at=_now(),
        component=str(component or "")[:64],
        message=stored_message,
        severity=severity_value,
        category=category_value,
        project_id=project_id, execution_id=execution_id,
        worker_id=worker_id,
        correlation_id=correlation_id or _request_correlation_id(),
        source=str(source or "portal")[:64],
        details=details_value,
        sequence_no=None,
        instance_id=operational_log_instance_id(),
        product_version=product_version(),
        event_code=code,
        outcome=outcome_value,
        actor_user_id=(actor_user_id if actor_user_id is not None
                       else _request_actor_user_id()),
        message_truncated=truncated,
        message_full_hash=full_hash)
    row.sequence_no, chain_start = _sequence_with_chain_start(row, first_sequence)
    if chain_applies(row.category, row.severity, row.event_code):
        _apply_chain_hash(row)
    db.session.add(row)
    db.session.commit()
    _publish_operational_events(chain_start, row)
    _prune_after_emit()
    return row


def write_emitting_row(row: OperationalLog) -> OperationalLog:
    """Flush one preconstructed row with enrichment/chain fields applied.

    This exists for audit-system clock-anomaly insertion, which must share
    the caller's transaction instead of using ``emit``'s independent commit.
    """
    first_sequence = row.sequence_no
    if first_sequence is None:
        first_sequence = allocate_sequence()
    if row.occurred_at is None:
        row.occurred_at = _now()
    if not row.instance_id:
        row.instance_id = operational_log_instance_id()
    if not row.product_version:
        row.product_version = product_version()
    if not row.event_code:
        row.event_code = infer_event_code(row.category, row.severity,
                                          row.source, row.details or "")
    if not row.outcome:
        row.outcome = infer_outcome(row.severity, row.message)
    redacted = redact(row.message or "")
    row.message, row.message_truncated, row.message_full_hash = truncate_message(redacted)
    row.sequence_no, _chain_start = _sequence_with_chain_start(row, first_sequence)
    if chain_applies(row.category, row.severity, row.event_code):
        _apply_chain_hash(row)
    db.session.add(row)
    db.session.flush()
    return row


def prune() -> None:
    """Run archive-before-removal retention once (legacy entry point)."""
    from .op_log_retention import run_retention_once
    run_retention_once(trigger="amortized", commit=True)


SECRET_RE = re.compile(
    r"(?i)[\"']?(password|passwd|passphrase|secret|token|apikey|api_key"
    r"|api-key|private_key|signing_key|licen[cs]e_key|client_secret"
    r"|credential|authorization|auth_header|cookie|set-cookie"
    r"|x-api-key|bearer)[\"']?\s*[:=]\s*[\"']?\S+")

_BEARER_RE = re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{8,}")


def redact(text_value: str) -> str:
    """Redact secret-looking values in free text — applied BEFORE
    persistence (emit/record_audit) so local rows, CSV and JSON output
    share the same redaction."""
    if not text_value:
        return ""
    # Bearer first: a quote-tolerant SECRET_RE could otherwise consume
    # the "Bearer" keyword as the value of e.g. Authorization: "Bearer…"
    text_value = _BEARER_RE.sub("Bearer •••", str(text_value))
    return SECRET_RE.sub(
        lambda m: m.group(0).split(m.group(1))[0] + m.group(1) + "=•••",
        text_value)


def query(filters: dict):
    q = OperationalLog.query
    if v := filters.get("severity"):
        q = q.filter_by(severity=v)
    if v := filters.get("component"):
        q = q.filter_by(component=v)
    if v := filters.get("category"):
        q = q.filter_by(category=v)
    if v := filters.get("project_id"):
        q = q.filter_by(project_id=v)
    if v := filters.get("execution_id"):
        q = q.filter_by(execution_id=v)
    if v := filters.get("worker_id"):
        q = q.filter_by(worker_id=v)
    if v := filters.get("correlation_id"):
        q = q.filter_by(correlation_id=v)
    if v := filters.get("event_code"):
        q = q.filter_by(event_code=v)
    if v := filters.get("outcome"):
        q = q.filter_by(outcome=v)
    if v := filters.get("actor_user_id"):
        q = q.filter_by(actor_user_id=v)
    if v := filters.get("q"):
        q = q.filter(OperationalLog.message.contains(v))
    from .dbcompat import datetime_bound
    if v := filters.get("since"):
        q = q.filter(OperationalLog.occurred_at >= datetime_bound(v))
    if v := filters.get("until"):
        q = q.filter(OperationalLog.occurred_at <= datetime_bound(v))
    return q.order_by(OperationalLog.occurred_at.desc(),
                      OperationalLog.id.desc())


def operational_event_id(row: OperationalLog) -> str:
    """Stable event id shared by REST/archive serialization and output."""
    sequence_no = getattr(row, "sequence_no", None)
    if sequence_no is not None:
        return f"op-{sequence_no}"
    return f"op-legacy-{row.id}"


def serialize_row(row: OperationalLog) -> dict:
    return {
        "id": row.id,
        "event_id": operational_event_id(row),
        "sequence_no": row.sequence_no,
        "occurred_at": _canonical_datetime(row.occurred_at),
        "severity": row.severity,
        "component": row.component,
        "category": row.category,
        "project_id": row.project_id or "",
        "execution_id": row.execution_id or "",
        "worker_id": row.worker_id or "",
        "correlation_id": row.correlation_id or "",
        "request_id": row.correlation_id or "",
        "source": row.source,
        "instance_id": row.instance_id or "",
        "product_version": row.product_version or "",
        "event_code": row.event_code or "",
        "outcome": row.outcome or "",
        "actor_user_id": row.actor_user_id,
        "message": redact(row.message or ""),
        "message_truncated": bool(row.message_truncated),
        "message_full_hash": row.message_full_hash or "",
        "details": row.details or "",
        "previous_hash": row.previous_hash or "",
        "record_hash": row.record_hash or "",
    }


def _archive_boundary_hash(category: str, previous_hash: str) -> bool:
    return (OperationalLogArchive.query
            .filter_by(category=category, status="verified",
                       last_chain_hash=previous_hash)
            .first()) is not None


def evaluate_operational_chain() -> OperationalChainEvaluation:
    """Compatibility adapter for the archive-aware operational verifier."""
    from .op_log_integrity import evaluate_operational_integrity
    evaluation = evaluate_operational_integrity()
    return OperationalChainEvaluation(
        status=evaluation.status,
        first_failing_sequence=evaluation.first_failing_sequence,
        failure_nature=evaluation.failure_nature,
        failure_message=evaluation.failure_message,
        checked_count=evaluation.checked_count,
        last_sequence=evaluation.last_sequence,
        last_hash=evaluation.last_hash)
