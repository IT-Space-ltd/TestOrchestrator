"""Audit-chain integrity, sealing and verification (Delta-3 GX-INT).

The canonicalisation in this module is part of the persisted evidence format:
field names, UTC timestamp rendering, JSON separators and ordering semantics
must never change without a versioned migration of the chain format. Display
names are deliberately absent; stable user/object/sequence identifiers and the
authoritative event content form the hash input.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text

from .audit_archive_format import (AUDIT_ARCHIVE_FORMAT,
                                   audit_archive_namespace)
from .extensions import db
from .logs import OperationalLogArchive
from .models import (AuditActorIdentity, AuditEvent, AuditIntegrityRun,
                     AuditSeal)

ZERO_HASH = "0" * 64
CHAIN_START_EVENT_CODE = "audit.chain_started"
CLOCK_ANOMALY_EVENT_CODE = "audit.clock_anomaly"
CHAIN_OBJECT_TYPE = "audit_chain"
EXTERNAL_NOT_CONFIGURED = "not_configured"
EXTERNAL_WRITTEN = "written"
EXTERNAL_FAILED = "failed"
MISSING_RECORD_FAILURE = "missing record"
CHANGED_CONTENT_FAILURE = "changed content"
AUDIT_MIGRATION_REFERENCE_ROWS = 5_000_000
AUDIT_MIGRATION_MAINTENANCE_WINDOW_MINUTES = 15
AUDIT_MIGRATION_MAINTENANCE_MESSAGE = (
    "Database migration maintenance: plan a 15-minute window for the "
    "validated 5,000,000-audit-row reference migration. Writes are suspended "
    "while the migration runs; larger or slower installations should rehearse "
    "on a copy before upgrading.")


@dataclass(frozen=True)
class ChainEvaluation:
    status: str
    first_failing_sequence: int | None = None
    failure_nature: str = ""
    failure_message: str = ""
    checked_count: int = 0
    last_sequence: int | None = None
    last_hash: str = ""
    seal_count: int = 0
    external_status: str = EXTERNAL_NOT_CONFIGURED


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonical_datetime(value) -> str:
    """Canonical UTC instant rendering used inside hashes."""
    if isinstance(value, str):
        text_value = value.strip()
        if text_value.endswith("Z"):
            text_value = text_value[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(text_value)
        except ValueError:
            # SQLite can return legacy values in shapes from old migrations.
            # Keep the exact string visible rather than silently substituting
            # a different instant; canonical JSON still has deterministic form.
            return value
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_changes(raw: str):
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return raw or ""


def audit_content_payload(row: AuditEvent) -> dict:
    """Canonical content input for one chained audit record.

    ``actor_user_id`` is the stable individual id; ``actor_key`` is retained
    only for non-user/system actors. The separate identity snapshot's display
    name is deliberately not hashed (GX-INT-02), allowing lawful-erasure
    pseudonymisation without changing the historical evidence content.
    """
    return {
        "sequence_no": row.sequence_no,
        "occurred_at": canonical_datetime(row.occurred_at),
        "actor_user_id": row.actor_user_id,
        "actor_key": row.actor_key or "",
        "event_code": row.event_code or "",
        "object_type": row.object_type or "",
        "object_id": row.object_id or "",
        "project_id": row.project_id or "",
        "outcome": row.outcome or "",
        "source": row.source or "",
        "request_id": row.request_id or "",
        "session_id": row.session_id or "",
        "token_id": row.token_id or "",
        "reason": row.reason or "",
        "changes": _canonical_changes(row.changes_json),
        "content_reference": row.content_reference or "",
        "content_hash": row.content_hash or "",
        "detail_full": row.detail_full or row.detail or "",
        "legacy_pre_chain": bool(row.is_legacy),
    }


def compute_record_hash(row: AuditEvent, previous_hash: str | None = None) -> str:
    previous = (row.previous_hash if previous_hash is None else previous_hash) or ""
    return sha256_text(canonical_json({
        "format": "audit-record-sha256-v1",
        "previous_hash": previous,
        "content": audit_content_payload(row),
    }))


def _legacy_entry(row: AuditEvent) -> dict:
    return {
        "id": row.id,
        "occurred_at": canonical_datetime(row.occurred_at),
        "username": row.username or "",
        "event": row.event or "",
        "detail": row.detail or "",
        "detail_full": row.detail_full or row.detail or "",
    }


def legacy_range_hash_and_count(rows) -> tuple[str, int]:
    """Hash a legacy range incrementally without materialising canonical JSON.

    The concatenated chunks are byte-for-byte the canonical JSON document
    historically produced in one string. Incremental hashing is load-bearing
    for upgrade rehearsals with millions of pre-chain rows: the evidence
    format stays unchanged while memory use remains bounded.
    """
    digest = hashlib.sha256()
    digest.update(
        b'{"format":"audit-legacy-range-sha256-v1","legacy_records":[')
    count = 0
    for row in rows:
        if count:
            digest.update(b",")
        digest.update(canonical_json(_legacy_entry(row)).encode("utf-8"))
        count += 1
    digest.update(b"]}")
    return digest.hexdigest(), count


def legacy_range_hash(rows) -> str:
    return legacy_range_hash_and_count(rows)[0]


def chain_start():
    """Return the chain start from live rows or verified archive evidence."""
    live = (AuditEvent.query
            .filter_by(event_code=CHAIN_START_EVENT_CODE)
            .order_by(AuditEvent.sequence_no.asc(), AuditEvent.id.asc())
            .first())
    if live is not None:
        return live
    candidates = [row for row in audit_evidence_rows()
                  if (row.event_code or "") == CHAIN_START_EVENT_CODE]
    if not candidates:
        return None
    return min(candidates,
               key=lambda row: (row.sequence_no is None,
                                row.sequence_no or 0, int(row.id)))


def pre_chain_rows(start: AuditEvent) -> list[AuditEvent]:
    query = AuditEvent.query.filter(AuditEvent.id != start.id)
    if start.sequence_no is None:
        return []
    rows = query.filter(
        db.or_(AuditEvent.sequence_no.is_(None),
               AuditEvent.sequence_no < start.sequence_no)
    ).order_by(AuditEvent.id.asc()).all()
    return rows


def _next_start_sequence() -> int:
    row_count = AuditEvent.query.count()
    if row_count == 0:
        return 0
    highest = db.session.query(db.func.max(AuditEvent.sequence_no)).scalar()
    return int(highest or 0) + 1


def new_chain_start_row(occurred_at: datetime | None = None) -> AuditEvent:
    """Construct the documented migration/bootstrap starting record.

    The record seals the complete pre-chain range by content hash. On a fresh
    schema it is sequence 0; on a database that already used T78 sequence
    numbers before chaining existed it starts after that legacy range.
    """
    sequence = _next_start_sequence()
    if sequence == 0:
        legacy_hash, prior_count = legacy_range_hash_and_count(())
    else:
        prior_rows = AuditEvent.query.order_by(
            AuditEvent.id.asc()).yield_per(1000)
        legacy_hash, prior_count = legacy_range_hash_and_count(prior_rows)
    when = occurred_at or utcnow()
    detail = (f"Audit integrity chain started; {prior_count} legacy "
              f"pre-chain record(s) sealed with SHA-256 {legacy_hash}.")
    changes = {
        "legacy_record_count": prior_count,
        "legacy_range_sha256": legacy_hash,
        "chain_format": "audit-record-sha256-v1",
    }
    row = AuditEvent(
        occurred_at=when,
        username="system",
        event=CHAIN_START_EVENT_CODE,
        detail=detail[:256],
        detail_full=detail,
        sequence_no=sequence,
        actor_user_id=None,
        actor_key="system",
        event_code=CHAIN_START_EVENT_CODE,
        object_type=CHAIN_OBJECT_TYPE,
        object_id="chain-start",
        project_id="",
        outcome="success",
        source="system",
        request_id="",
        session_id="",
        token_id="",
        reason="",
        changes_json=canonical_json(changes),
        content_reference="legacy-pre-chain",
        content_hash=legacy_hash,
        is_legacy=False,
        previous_hash=ZERO_HASH,
    )
    row.record_hash = compute_record_hash(row)
    row.identity = AuditActorIdentity(
        user_id=None, actor_key="system", username="system",
        display_name="System")
    return row


def ensure_chain_start(occurred_at: datetime | None = None) -> AuditEvent:
    """Return the starting record, creating it inside this transaction if needed.

    Callers that write ordinary records invoke this only after allocating their
    own sequence number. The sequence-counter row lock serializes the first
    writer race, so two concurrent first writers cannot both create sequence 0.
    """
    existing = chain_start()
    if existing is not None:
        return existing
    row = new_chain_start_row(occurred_at)
    db.session.add(row)
    db.session.flush()
    return row


def previous_hash_for(sequence: int) -> str:
    row = (AuditEvent.query
           .filter(AuditEvent.sequence_no.isnot(None),
                   AuditEvent.sequence_no < sequence,
                   AuditEvent.record_hash != "")
           .order_by(AuditEvent.sequence_no.desc())
           .first())
    if row is not None:
        return row.record_hash
    # Archive-first retention can remove the immediate live predecessor. The
    # immutable verified archive row is database evidence of the chain tip it
    # retained; full file reconstruction is separately enforced by integrity
    # verification before any further removal.
    archive = (OperationalLogArchive.query
               .filter(OperationalLogArchive.category == "audit-trail",
                       OperationalLogArchive.status == "verified",
                       OperationalLogArchive.last_sequence.isnot(None),
                       OperationalLogArchive.last_sequence < sequence,
                       OperationalLogArchive.last_chain_hash != "")
               .order_by(OperationalLogArchive.last_sequence.desc(),
                         OperationalLogArchive.created_at.desc())
               .first())
    if archive is not None and int(archive.last_sequence) == int(sequence) - 1:
        return archive.last_chain_hash
    return ""


def chain_tip():
    start = chain_start()
    if start is None or start.sequence_no is None:
        return None
    live = (AuditEvent.query
            .filter(AuditEvent.sequence_no >= start.sequence_no)
            .order_by(AuditEvent.sequence_no.desc())
            .first())
    if live is not None:
        return live
    rows = [row for row in audit_evidence_rows()
            if row.sequence_no is not None and
            int(row.sequence_no) >= int(start.sequence_no)]
    if not rows:
        return None
    return max(rows, key=lambda row: (int(row.sequence_no), int(row.id)))


def chain_rows(start: AuditEvent | None = None) -> list[AuditEvent]:
    start = start or chain_start()
    if start is None or start.sequence_no is None:
        return []
    return (AuditEvent.query
            .filter(AuditEvent.sequence_no >= start.sequence_no)
            .order_by(AuditEvent.sequence_no.asc())
            .all())


def latest_chain_occurred_at() -> datetime | None:
    start = chain_start()
    if start is None or start.sequence_no is None:
        return None
    value = db.session.query(db.func.max(AuditEvent.occurred_at)).filter(
        AuditEvent.sequence_no >= start.sequence_no).scalar()
    archive_value = db.session.query(
        db.func.max(OperationalLogArchive.last_occurred_at)).filter(
        OperationalLogArchive.category == "audit-trail",
        OperationalLogArchive.status == "verified").scalar()
    if archive_value is not None and (value is None or archive_value > value):
        value = archive_value
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def external_anchor_path() -> str:
    try:
        from . import settings as settings_mod
        return str(settings_mod.get("audit_seal_external_path", "") or "").strip()
    except Exception:
        return ""


def external_anchor_status() -> dict:
    path = external_anchor_path()
    latest = AuditSeal.query.order_by(AuditSeal.id.desc()).first()
    if not path:
        return {"configured": False, "status": EXTERNAL_NOT_CONFIGURED,
                "message": "external anchoring not configured",
                "path": "", "latest_seal": latest}
    if latest is not None and latest.external_status == EXTERNAL_FAILED:
        return {"configured": True, "status": EXTERNAL_FAILED,
                "message": latest.external_error or "external seal write failed",
                "path": path, "latest_seal": latest}
    return {"configured": True, "status": "configured",
            "message": "external anchoring configured",
            "path": path, "latest_seal": latest}


def seal_payload(seal_type: str, last_sequence: int, last_hash: str,
                 record_count: int, sealed_at: datetime,
                 external_status: str, external_reference: str,
                 created_by_user_id, created_by_key: str) -> dict:
    return {
        "format": "audit-seal-sha256-v1",
        "seal_type": seal_type,
        "last_sequence": last_sequence,
        "last_hash": last_hash,
        "record_count": record_count,
        "sealed_at": canonical_datetime(sealed_at),
        "external_status": external_status,
        "external_reference": external_reference,
        "created_by_user_id": created_by_user_id,
        "created_by_key": created_by_key or "system",
    }


def compute_seal_hash(payload: dict) -> str:
    return sha256_text(canonical_json(payload))


def _write_file_anchor(path_text: str, payload: dict) -> tuple[str, str, str]:
    """Append one canonical seal line; return (status, reference, error)."""
    if not path_text:
        return EXTERNAL_NOT_CONFIGURED, "", ""
    try:
        path = Path(path_text)
        if not path.is_absolute():
            raise ValueError("the external seal path must be absolute")
        path.parent.mkdir(parents=True, exist_ok=True)
        line = canonical_json(payload) + "\n"
        with open(path, "a", encoding="utf-8", newline="") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return EXTERNAL_WRITTEN, f"file:{path}", ""
    except Exception as exc:
        return EXTERNAL_FAILED, f"file:{path_text}", str(exc)[:500]


def create_audit_seal(*, seal_type: str = "on_demand", actor_user=None,
                      actor_key: str = "system", commit: bool = False) -> AuditSeal:
    """Write one database seal plus its configured external anchor.

    The seal covers the chain tip as it exists before the corresponding
    ``audit.sealed`` event; that event is itself part of the subsequent chain.
    """
    from .audit_foundation import write_audit_record

    ensure_chain_start()
    tip = chain_tip()
    if tip is None or tip.sequence_no is None:
        raise ValueError("audit chain has no records to seal")
    start = chain_start()
    count = int(tip.sequence_no - start.sequence_no + 1)
    sealed_at = utcnow()

    # The external line and database row carry the same canonical payload.
    # Optimistically hash the successful file representation, append exactly
    # that payload, and only if the write fails recompute the terminal failed
    # database representation. A failed external write therefore leaves no
    # misleading successful anchor behind.
    path_text = external_anchor_path()
    if path_text:
        reference = f"file:{path_text}"
        final = seal_payload(
            seal_type, int(tip.sequence_no), tip.record_hash, count, sealed_at,
            EXTERNAL_WRITTEN, reference, getattr(actor_user, "id", None), actor_key)
        digest = compute_seal_hash(final)
        status, written_reference, error = _write_file_anchor(
            path_text, dict(final, seal_hash=digest))
        if status == EXTERNAL_FAILED:
            final = seal_payload(
                seal_type, int(tip.sequence_no), tip.record_hash, count, sealed_at,
                EXTERNAL_FAILED, "", getattr(actor_user, "id", None), actor_key)
            digest = compute_seal_hash(final)
            reference = ""
        else:
            reference = written_reference
    else:
        status, reference, error = EXTERNAL_NOT_CONFIGURED, "", ""
        final = seal_payload(
            seal_type, int(tip.sequence_no), tip.record_hash, count, sealed_at,
            status, reference, getattr(actor_user, "id", None), actor_key)
        digest = compute_seal_hash(final)

    row = AuditSeal(
        seal_type=seal_type[:16], last_sequence=int(tip.sequence_no),
        last_hash=tip.record_hash, record_count=count, sealed_at=sealed_at,
        external_status=status,
        external_reference=reference if status == EXTERNAL_WRITTEN else "",
        external_error=error, seal_hash=digest,
        created_by_user_id=getattr(actor_user, "id", None),
        created_by_key=(actor_key or "system")[:64])
    db.session.add(row)
    outcome = "failed" if status == EXTERNAL_FAILED else "success"
    write_audit_record(
        actor_key or "system", "audit.sealed",
        f"{seal_type} seal through sequence {tip.sequence_no}: {status}",
        actor_user=actor_user, object_type=CHAIN_OBJECT_TYPE,
        object_id=f"seal:{digest}", outcome=outcome,
        changes={"last_sequence": {"old": None, "new": int(tip.sequence_no)},
                 "external_status": {"old": None, "new": status}},
        content_reference=reference, content_hash=digest)
    # Seal failure rows are immutable evidence evaluated by the alarm centre.
    # Do not emit the alarm inside this function: the caller owns the seal
    # transaction, while alarm notification currently uses logs.emit's commit.
    if commit:
        db.session.commit()
    return row


def _raise_integrity_alarm(condition: str, message: str,
                           source_key: str | None = None) -> None:
    """Raise an audit-integrity condition in the system alarm centre."""
    if source_key is None:
        source_key = {
            "audit_write_failure": "audit_write",
            "integrity_failure": "audit_chain",
            "seal_failure": "audit_chain",
        }.get(condition, condition)
    try:
        from .alarms import raise_condition
        raise_condition(condition, message, source_key=source_key)
        return
    except Exception:
        db.session.rollback()
    try:
        from .logs import emit
        emit("audit-trail", message, severity="critical", category="audit-system",
             details=condition, source="audit-system")
    except Exception:
        try:
            from .logs import emit
            emit("audit-trail", message, severity="critical", category="config",
                 details=condition, source="audit-system")
        except Exception:
            pass


class AuditArchiveEvidenceError(Exception):
    """Verified-archive audit evidence cannot be reconstructed."""

    def __init__(self, sequence: int | None, nature: str, message: str):
        super().__init__(message)
        self.sequence = sequence
        self.nature = nature
        self.message = message


def _archive_error(archive: OperationalLogArchive, nature: str,
                   message: str) -> AuditArchiveEvidenceError:
    sequence = archive.last_sequence or archive.first_sequence or 0
    return AuditArchiveEvidenceError(
        sequence, nature, f"audit archive {archive.id}: {message}")


def _read_verified_audit_archive(archive: OperationalLogArchive) -> list:
    """Read/check one open audit archive and return hash-input namespaces."""
    try:
        manifest = json.loads(Path(archive.manifest_path).read_text(
            encoding="utf-8"))
        row_hashes = manifest.get("row_sha256")
        if not isinstance(row_hashes, list):
            raise ValueError("manifest does not contain row checksums")
        from .op_log_retention import verify_archive_files
        verify_archive_files(
            Path(archive.data_path), Path(archive.manifest_path),
            int(archive.row_count), archive.first_sequence,
            archive.last_sequence, archive.data_sha256,
            archive.manifest_sha256, row_hashes,
            expected_format=AUDIT_ARCHIVE_FORMAT)
        lines = Path(archive.data_path).read_bytes().splitlines()
        payloads = [json.loads(line.decode("utf-8")) for line in lines]
    except Exception as exc:
        nature = (MISSING_RECORD_FAILURE if isinstance(exc, OSError) or
                  "read-back failed" in str(exc) else CHANGED_CONTENT_FAILURE)
        raise _archive_error(
            archive, nature,
            f"archive evidence cannot be read or verified: {exc}") from exc
    ids = [int(payload.get("id")) for payload in payloads]
    if ",".join(str(value) for value in ids) != (archive.row_ids_csv or ""):
        raise _archive_error(
            archive, CHANGED_CONTENT_FAILURE,
            "archive row identity list does not match database evidence")
    if (manifest.get("format_version") != AUDIT_ARCHIVE_FORMAT or
            manifest.get("row_count") != int(archive.row_count) or
            manifest.get("row_ids_csv") != archive.row_ids_csv):
        raise _archive_error(
            archive, CHANGED_CONTENT_FAILURE,
            "archive manifest content does not match database evidence")
    return [audit_archive_namespace(payload) for payload in payloads]


def _add_audit_evidence(rows_by_id: dict[int, object],
                        sequences: dict[int, str], row) -> None:
    rows_by_id[int(row.id)] = row
    if row.sequence_no is None:
        return
    sequence = int(row.sequence_no)
    existing_hash = sequences.get(sequence)
    if existing_hash is not None and existing_hash != (row.record_hash or ""):
        raise AuditArchiveEvidenceError(
            sequence, CHANGED_CONTENT_FAILURE,
            "conflicting live/archive evidence exists for one audit sequence")
    sequences[sequence] = row.record_hash or ""


def audit_evidence_rows() -> list:
    """Reconstruct audit rows from verified open archives plus live rows."""
    rows_by_id: dict[int, object] = {}
    sequences: dict[int, str] = {}
    archives = (OperationalLogArchive.query
                .filter_by(category="audit-trail", status="verified")
                .order_by(OperationalLogArchive.created_at.asc(),
                          OperationalLogArchive.id.asc())
                .all())
    for archive in archives:
        for row in _read_verified_audit_archive(archive):
            _add_audit_evidence(rows_by_id, sequences, row)
    for row in AuditEvent.query.order_by(AuditEvent.id.asc()).all():
        _add_audit_evidence(rows_by_id, sequences, row)
    return sorted(rows_by_id.values(), key=lambda row: (
        row.sequence_no is None, row.sequence_no or 0, int(row.id)))


_AUDIT_STREAM_COLUMNS = (
    "id, occurred_at, username, event, detail, detail_full, sequence_no, "
    "actor_user_id, actor_key, event_code, object_type, object_id, project_id, "
    "outcome, source, request_id, session_id, token_id, reason, changes_json, "
    "content_reference, content_hash, is_legacy, previous_hash, record_hash"
)


def _stream_audit_rows(where_sql: str, params: dict, order_sql: str):
    """Yield lightweight live audit rows with bounded result buffering."""
    connection = db.session.connection().execution_options(stream_results=True)
    result = connection.execute(text(
        f"SELECT {_AUDIT_STREAM_COLUMNS} FROM audit_events "
        f"WHERE {where_sql} ORDER BY {order_sql}"), params)
    try:
        for row in result.mappings().yield_per(1000):
            yield SimpleNamespace(**dict(row))
    finally:
        result.close()


def _stream_chain_rows(start: AuditEvent):
    return _stream_audit_rows(
        "sequence_no >= :sequence", {"sequence": int(start.sequence_no)},
        "sequence_no ASC")


def _stream_pre_chain_rows(start: AuditEvent):
    return _stream_audit_rows(
        "id != :start_id AND (sequence_no IS NULL OR sequence_no < :sequence)",
        {"start_id": int(start.id), "sequence": int(start.sequence_no)},
        "id ASC")


def _streamed_chain_link_evaluation(start: AuditEvent):
    expected_sequence = int(start.sequence_no)
    previous_hash = ZERO_HASH
    checked = 0
    last_sequence = None
    last_hash = ""
    external_state = external_anchor_status()["status"]
    for row in _stream_chain_rows(start):
        sequence = int(row.sequence_no)
        if sequence != expected_sequence:
            return ChainEvaluation(
                status="failed", first_failing_sequence=expected_sequence,
                failure_nature=MISSING_RECORD_FAILURE,
                failure_message=(f"expected sequence {expected_sequence} but found "
                                 f"sequence {sequence}"),
                checked_count=checked, external_status=external_state), checked, last_sequence, last_hash
        failure = _chain_link_failure(row, previous_hash)
        if failure is not None:
            nature, message = failure
            return ChainEvaluation(
                status="failed", first_failing_sequence=sequence,
                failure_nature=nature, failure_message=message,
                checked_count=checked, external_status=external_state), checked, last_sequence, last_hash
        previous_hash = row.record_hash
        expected_sequence += 1
        checked += 1
        last_sequence = sequence
        last_hash = row.record_hash
    return None, checked, last_sequence, last_hash


def _evaluate_live_chain_streaming() -> ChainEvaluation:
    """Bounded-memory verifier for the normal no-archive evidence shape.

    Verified-archive retention still uses the reconstruction path below. The
    common installation shape — one live audit table — no longer materialises
    millions of ORM objects merely to recompute a sequential hash chain.
    """
    start = (AuditEvent.query
             .filter_by(event_code=CHAIN_START_EVENT_CODE)
             .order_by(AuditEvent.sequence_no.asc(), AuditEvent.id.asc())
             .first())
    external_state = external_anchor_status()["status"]
    if start is None:
        return ChainEvaluation(
            status="failed", first_failing_sequence=0,
            failure_nature=MISSING_RECORD_FAILURE,
            failure_message="the documented audit chain starting record is missing",
            external_status=external_state)
    if start.sequence_no is None:
        return ChainEvaluation(
            status="failed", first_failing_sequence=0,
            failure_nature=MISSING_RECORD_FAILURE,
            failure_message="the documented audit chain starting record has no sequence",
            external_status=external_state)

    chain_failure, checked, last_sequence, last_hash = (
        _streamed_chain_link_evaluation(start))
    if chain_failure is not None:
        return chain_failure
    if checked == 0 or last_sequence is None:
        return ChainEvaluation(
            status="failed", first_failing_sequence=0,
            failure_nature=MISSING_RECORD_FAILURE,
            failure_message="the audit chain contains no records",
            external_status=external_state)

    expected_legacy_hash = legacy_range_hash(_stream_pre_chain_rows(start))
    if start.content_hash != expected_legacy_hash:
        return ChainEvaluation(
            status="failed", first_failing_sequence=int(start.sequence_no),
            failure_nature=CHANGED_CONTENT_FAILURE,
            failure_message="the starting record's legacy-range hash no longer matches",
            checked_count=checked, external_status=external_state)

    seals = AuditSeal.query.order_by(AuditSeal.id.asc()).all()
    path_text = external_anchor_path()
    external_hashes, external_error = _read_external_seal_hashes(path_text)
    for seal in seals:
        covered = (AuditEvent.query
                   .filter_by(sequence_no=int(seal.last_sequence)).first())
        failure = _seal_validation_failure(
            seal, covered, int(seal.last_sequence - start.sequence_no + 1),
            external_hashes, external_error)
        if failure:
            return ChainEvaluation(
                status="failed", first_failing_sequence=int(seal.last_sequence),
                failure_nature="seal mismatch", failure_message=failure,
                checked_count=checked, last_sequence=last_sequence,
                last_hash=last_hash, seal_count=len(seals),
                external_status=external_state)
    return ChainEvaluation(
        status="verified", checked_count=checked,
        last_sequence=last_sequence, last_hash=last_hash,
        seal_count=len(seals), external_status=external_state)


def _verified_audit_archives_exist() -> bool:
    return db.session.query(
        OperationalLogArchive.query.filter_by(
            category="audit-trail", status="verified").exists()).scalar()


def _pre_chain_evidence(rows: list, start) -> list:
    return [row for row in rows if int(row.id) != int(start.id) and (
        row.sequence_no is None or int(row.sequence_no) < int(start.sequence_no))]


def _chain_link_failure(row, previous_hash: str):
    if not row.previous_hash or not row.record_hash:
        return (CHANGED_CONTENT_FAILURE,
                "record does not carry the complete hash-chain fields")
    if row.previous_hash != previous_hash:
        return ("broken link",
                f"record previous hash {row.previous_hash} does not match "
                f"the preceding record hash {previous_hash}")
    if compute_record_hash(row) != row.record_hash:
        return (CHANGED_CONTENT_FAILURE,
                "recomputed record hash does not match the stored hash")
    return None


def _evaluate_chain_links(rows, start) -> tuple[ChainEvaluation | None, int]:
    expected_sequence = int(start.sequence_no)
    previous_hash = ZERO_HASH
    checked = 0
    for row in rows:
        sequence = int(row.sequence_no)
        if sequence != expected_sequence:
            return ChainEvaluation(
                status="failed", first_failing_sequence=expected_sequence,
                failure_nature=MISSING_RECORD_FAILURE,
                failure_message=(f"expected sequence {expected_sequence} but found "
                                 f"sequence {sequence}"),
                checked_count=checked,
                external_status=external_anchor_status()["status"]), checked
        failure = _chain_link_failure(row, previous_hash)
        if failure is None:
            previous_hash = row.record_hash
            expected_sequence += 1
            checked += 1
            continue
        nature, message = failure
        return ChainEvaluation(
            status="failed", first_failing_sequence=sequence,
            failure_nature=nature, failure_message=message,
            checked_count=checked,
            external_status=external_anchor_status()["status"]), checked
    return None, checked


def _evaluate_rows() -> tuple[ChainEvaluation | None, list, object | None]:
    try:
        evidence = audit_evidence_rows()
    except AuditArchiveEvidenceError as exc:
        return ChainEvaluation(
            status="failed", first_failing_sequence=exc.sequence,
            failure_nature=exc.nature, failure_message=exc.message,
            external_status=external_anchor_status()["status"]), [], None
    starts = [row for row in evidence
              if (row.event_code or "") == CHAIN_START_EVENT_CODE]
    if not starts:
        return ChainEvaluation(
            status="failed", first_failing_sequence=0,
            failure_nature=MISSING_RECORD_FAILURE,
            failure_message="the documented audit chain starting record is missing",
            external_status=external_anchor_status()["status"]), [], None
    start = min(starts, key=lambda row: int(row.sequence_no or 0))
    if start.sequence_no is None:
        return ChainEvaluation(
            status="failed", first_failing_sequence=0,
            failure_nature=MISSING_RECORD_FAILURE,
            failure_message="the documented audit chain starting record has no sequence",
            external_status=external_anchor_status()["status"]), [], start
    rows = sorted(
        [row for row in evidence if row.sequence_no is not None and
         int(row.sequence_no) >= int(start.sequence_no)],
        key=lambda row: int(row.sequence_no))
    chain_failure, checked = _evaluate_chain_links(rows, start)
    if chain_failure is not None:
        return chain_failure, rows, start

    # The starting record additionally seals the pre-chain migration range.
    # Archive-first retention is legitimate only when every archived legacy row
    # is reconstructed here; a direct unarchived deletion changes this hash.
    expected_legacy_hash = legacy_range_hash(_pre_chain_evidence(evidence, start))
    if start.content_hash != expected_legacy_hash:
        return ChainEvaluation(
            status="failed", first_failing_sequence=int(start.sequence_no),
            failure_nature=CHANGED_CONTENT_FAILURE,
            failure_message="the starting record's legacy-range hash no longer matches",
            checked_count=checked,
            external_status=external_anchor_status()["status"]), rows, start
    return None, rows, start


def _read_external_seal_hashes(path_text: str) -> tuple[set[str], str]:
    hashes = set()
    if not path_text:
        return hashes, ""
    try:
        path = Path(path_text)
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                digest = payload.get("seal_hash")
                if isinstance(digest, str):
                    core = {key: value for key, value in payload.items()
                            if key != "seal_hash"}
                    if compute_seal_hash(core) == digest:
                        hashes.add(digest)
        return hashes, ""
    except Exception as exc:
        return hashes, str(exc)[:500]


def _external_seal_failure(seal: AuditSeal, external_hashes: set[str],
                           external_error: str) -> str:
    if seal.external_status != EXTERNAL_WRITTEN:
        return ""
    if external_error:
        return f"external seal destination cannot be read: {external_error}"
    if seal.seal_hash not in external_hashes:
        return "the external anchor does not contain this database seal"
    return ""


def _seal_validation_failure(seal: AuditSeal, covered: AuditEvent | None,
                             expected_count: int, external_hashes: set[str],
                             external_error: str) -> str:
    if covered is None or covered.record_hash != seal.last_hash:
        return "seal tip hash does not match the recomputed chain"
    if seal.record_count != expected_count:
        return "seal record count does not match the recomputed chain"
    payload = seal_payload(
        seal.seal_type, int(seal.last_sequence), seal.last_hash,
        int(seal.record_count), seal.sealed_at, seal.external_status,
        seal.external_reference, seal.created_by_user_id,
        seal.created_by_key)
    if compute_seal_hash(payload) != seal.seal_hash:
        return "recomputed seal hash does not match the stored seal"
    return _external_seal_failure(seal, external_hashes, external_error)


def _evaluate_seals(rows: list[AuditEvent], start: AuditEvent) -> ChainEvaluation | None:
    by_sequence = {int(row.sequence_no): row for row in rows}
    seals = AuditSeal.query.order_by(AuditSeal.id.asc()).all()
    path_text = external_anchor_path()
    external_hashes, external_error = _read_external_seal_hashes(path_text)
    external_state = external_anchor_status()["status"]
    for seal in seals:
        failure = _seal_validation_failure(
            seal, by_sequence.get(int(seal.last_sequence)),
            int(seal.last_sequence - start.sequence_no + 1),
            external_hashes, external_error)
        if failure:
            return ChainEvaluation(
                status="failed", first_failing_sequence=int(seal.last_sequence),
                failure_nature="seal mismatch", failure_message=failure,
                external_status=external_state)
    return None


def evaluate_audit_chain() -> ChainEvaluation:
    """Recompute the chain and validate database/external seal evidence."""
    if not _verified_audit_archives_exist():
        return _evaluate_live_chain_streaming()
    failure, rows, start_or_none = _evaluate_rows()
    if failure is not None:
        return failure
    start = start_or_none
    if start is None or not rows:
        return ChainEvaluation(
            status="failed", first_failing_sequence=0,
            failure_nature=MISSING_RECORD_FAILURE,
            failure_message="the audit chain contains no records",
            external_status=external_anchor_status()["status"])
    seal_failure = _evaluate_seals(rows, start)
    if seal_failure is not None:
        return ChainEvaluation(
            status=seal_failure.status,
            first_failing_sequence=seal_failure.first_failing_sequence,
            failure_nature=seal_failure.failure_nature,
            failure_message=seal_failure.failure_message,
            checked_count=len(rows),
            last_sequence=int(rows[-1].sequence_no),
            last_hash=rows[-1].record_hash,
            seal_count=AuditSeal.query.count(),
            external_status=seal_failure.external_status)
    return ChainEvaluation(
        status="verified", checked_count=len(rows),
        last_sequence=int(rows[-1].sequence_no), last_hash=rows[-1].record_hash,
        seal_count=AuditSeal.query.count(),
        external_status=external_anchor_status()["status"])


_RUNNING_LOCK = threading.Lock()
_RUNNING: dict[str, dict] = {}
_FINISHED_STATE_TTL_S = 3600.0
_FINISHED_STATE_MAX = 100


def _prune_finished_running_states(now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    finished = []
    expired = []
    for key, state in _RUNNING.items():
        if state.get("status") == "running":
            continue
        finished_at = state.get("_finished_monotonic")
        if finished_at is None or now - finished_at >= _FINISHED_STATE_TTL_S:
            expired.append(key)
        else:
            finished.append((finished_at, key))
    for key in expired:
        _RUNNING.pop(key, None)
    overflow = len(finished) - _FINISHED_STATE_MAX
    if overflow > 0:
        for _finished_at, key in sorted(finished)[:overflow]:
            _RUNNING.pop(key, None)


def perform_integrity_verification(*, trigger_source: str = "manual",
                                   actor_user=None, actor_key: str = "system",
                                   run_id: str | None = None) -> AuditIntegrityRun:
    """Run verification synchronously and persist one immutable terminal report."""
    started = utcnow()
    try:
        evaluation = evaluate_audit_chain()
    except Exception as exc:
        evaluation = ChainEvaluation(
            status="error", failure_nature="verification error",
            failure_message=str(exc)[:1000],
            external_status=external_anchor_status().get("status", EXTERNAL_NOT_CONFIGURED))
    finished = utcnow()
    row = AuditIntegrityRun(
        id=run_id or uuid.uuid4().hex,
        trigger_source=trigger_source[:16], started_at=started,
        finished_at=finished, status=evaluation.status,
        first_failing_sequence=evaluation.first_failing_sequence,
        failure_nature=evaluation.failure_nature,
        failure_message=evaluation.failure_message,
        checked_count=evaluation.checked_count,
        last_sequence=evaluation.last_sequence,
        last_hash=evaluation.last_hash or "",
        seal_count=evaluation.seal_count,
        external_status=evaluation.external_status,
        created_by_user_id=getattr(actor_user, "id", None),
        created_by_key=(actor_key or "system")[:64])
    db.session.add(row)
    db.session.commit()

    detail = (f"{trigger_source} verification {evaluation.status}; "
              f"checked {evaluation.checked_count} record(s)")
    if evaluation.status != "verified":
        detail += (f"; first failing sequence "
                   f"{evaluation.first_failing_sequence}: "
                   f"{evaluation.failure_nature} — {evaluation.failure_message}")
    try:
        from .audit_foundation import write_audit_record
        write_audit_record(
            actor_key or "system", "audit.integrity", detail,
            actor_user=actor_user, event_code="audit.integrity_verified",
            object_type=CHAIN_OBJECT_TYPE,
            object_id="integrity", outcome=(
                "success" if evaluation.status == "verified" else "failed"),
            source="system", content_reference=f"verification:{row.id}",
            content_hash=evaluation.last_hash or "")
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        _raise_integrity_alarm(
            "audit_write_failure",
            "Audit verification result could not itself be audited: "
            f"{type(exc).__name__}")
    if evaluation.status != "verified":
        _raise_integrity_alarm(
            "integrity_failure",
            "Audit integrity verification failed at sequence "
            f"{evaluation.first_failing_sequence}: {evaluation.failure_nature}. "
            f"{evaluation.failure_message}")
    return row


def start_integrity_verification(app, *, trigger_source="manual",
                                 actor_user_id=None, actor_key="system") -> tuple[str, bool]:
    """Start one non-blocking verification; returns (run id, started-new)."""
    run_id = uuid.uuid4().hex
    with _RUNNING_LOCK:
        _prune_finished_running_states()
        for existing, state in _RUNNING.items():
            if state.get("status") == "running":
                return existing, False
        _RUNNING[run_id] = {"status": "running", "started_at": utcnow().isoformat()}

    def work():
        try:
            with app.app_context():
                try:
                    user = None
                    if actor_user_id:
                        from .models import User
                        user = db.session.get(User, actor_user_id)
                    perform_integrity_verification(
                        trigger_source=trigger_source, actor_user=user,
                        actor_key=actor_key, run_id=run_id)
                    status = "finished"
                finally:
                    db.session.remove()
        except Exception as exc:
            status = "error"
            with _RUNNING_LOCK:
                _RUNNING[run_id]["error"] = str(exc)[:500]
        finally:
            with _RUNNING_LOCK:
                if run_id in _RUNNING:
                    _RUNNING[run_id]["status"] = status
                    _RUNNING[run_id]["finished_at"] = utcnow().isoformat()
                    _RUNNING[run_id]["_finished_monotonic"] = time.monotonic()
                    _prune_finished_running_states()

    threading.Thread(target=work, name=f"audit-verify-{run_id[:8]}",
                     daemon=True).start()
    return run_id, True


def running_verification(run_id: str) -> dict | None:
    with _RUNNING_LOCK:
        state = _RUNNING.get(run_id)
        if state is None:
            return None
        return {key: value for key, value in state.items()
                if not key.startswith("_")}


def latest_verification() -> AuditIntegrityRun | None:
    return (AuditIntegrityRun.query
            .order_by(AuditIntegrityRun.finished_at.desc(),
                      AuditIntegrityRun.id.desc())
            .first())


def verification_json(row: AuditIntegrityRun) -> dict:
    return {
        "id": row.id,
        "trigger_source": row.trigger_source,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "status": row.status,
        "first_failing_sequence": row.first_failing_sequence,
        "failure_nature": row.failure_nature,
        "failure_message": row.failure_message,
        "checked_count": row.checked_count,
        "last_sequence": row.last_sequence,
        "last_hash": row.last_hash,
        "seal_count": row.seal_count,
        "external_status": row.external_status,
        "created_by_user_id": row.created_by_user_id,
        "created_by_key": row.created_by_key,
    }


def seal_json(row: AuditSeal) -> dict:
    return {
        "id": row.id,
        "seal_type": row.seal_type,
        "last_sequence": row.last_sequence,
        "last_hash": row.last_hash,
        "record_count": row.record_count,
        "sealed_at": row.sealed_at.isoformat() if row.sealed_at else None,
        "external_status": row.external_status,
        "external_reference": row.external_reference,
        "external_error": row.external_error,
        "seal_hash": row.seal_hash,
        "created_by_user_id": row.created_by_user_id,
        "created_by_key": row.created_by_key,
    }


def _parse_iso_datetime(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def integrity_display_status() -> dict:
    """UI variant of ``integrity_status`` with datetimes for localtime filters."""
    status = integrity_status()
    for key in ("latest_verification", "latest_seal"):
        row = status.get(key)
        if not row:
            continue
        for field in ("started_at", "finished_at", "sealed_at"):
            if field in row:
                row[field] = _parse_iso_datetime(row[field])
    return status


def integrity_status() -> dict:
    latest_run = latest_verification()
    latest_seal = AuditSeal.query.order_by(AuditSeal.id.desc()).first()
    anchor = external_anchor_status()
    return {
        "chain_started": chain_start() is not None,
        "latest_verification": verification_json(latest_run) if latest_run else None,
        "latest_seal": seal_json(latest_seal) if latest_seal else None,
        "external_anchoring": {
            "configured": bool(anchor["configured"]),
            "status": anchor["status"],
            "message": anchor["message"],
        },
    }


def _schema_versions() -> str:
    try:
        rows = db.session.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        return ",".join(sorted(str(row) for row in rows))
    except Exception:
        return ""


def process_due_audit_integrity() -> int:
    """Worker-tick scheduler for daily seals/verification and restore/upgrade hooks."""
    from . import settings as settings_mod

    actions = 0
    today = utcnow().date().isoformat()
    try:
        restore_pending = bool(settings_mod.get(
            "audit_verify_after_restore_pending", False))
        if restore_pending:
            restore_run = perform_integrity_verification(trigger_source="restore")
            try:
                from .validation_svc import update_restore_report_verification
                update_restore_report_verification(restore_run)
            except Exception:
                db.session.rollback()
                raise
            settings_mod.set("audit_verify_after_restore_pending", False)
            db.session.commit()
            actions += 1
        versions = _schema_versions()
        upgrade_pending = bool(
            versions and
            settings_mod.get("audit_integrity_schema_version", "") != versions)
        if upgrade_pending:
            perform_integrity_verification(trigger_source="upgrade")
            settings_mod.set("audit_integrity_schema_version", versions)
            db.session.commit()
            actions += 1
        if settings_mod.get("audit_last_daily_seal_date", "") != today:
            create_audit_seal(seal_type="daily", commit=True)
            settings_mod.set("audit_last_daily_seal_date", today)
            db.session.commit()
            actions += 1
        if settings_mod.get("audit_last_scheduled_verification_date", "") != today:
            perform_integrity_verification(trigger_source="scheduled")
            settings_mod.set("audit_last_scheduled_verification_date", today)
            db.session.commit()
            actions += 1
        from .op_log_integrity import process_due_operational_integrity
        actions += process_due_operational_integrity(
            run_restore=restore_pending, run_upgrade=upgrade_pending)
    except Exception:
        db.session.rollback()
        raise
    return actions


def mark_restore_for_integrity_verification() -> None:
    from . import settings as settings_mod
    settings_mod.set("audit_verify_after_restore_pending", True)
    db.session.commit()
