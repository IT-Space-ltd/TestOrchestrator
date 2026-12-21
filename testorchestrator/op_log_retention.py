"""Operational-log retention, verified archives and legal hold.

Rows are never removed directly. Each expired per-category batch is first
written as JSON Lines with a manifest and checksums, read back from the
archive destination and verified byte-for-byte/hash-for-hash. Only then do
the database deletion and its audit-trail record share one transaction.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import current_app
from sqlalchemy import text

from . import settings as settings_mod
from .audit_archive_format import (AUDIT_ARCHIVE_FORMAT,
                                   serialize_audit_archive_row)
from .audit_catalogue import AUDIT_EVENT_SETTINGS_RETENTION_CHANGED, \
    AUDIT_EVENT_SYSTEM_RETENTION_SWEPT
from .dbcompat import datetime_bound
from .extensions import db
from .models import (AuditArchiveDeletePermit,
                       AuditArchiveDeletePermitRow, AuditEvent)
from .logs import (ARCHIVE_FORMAT, CATEGORIES, MESSAGE_LIMIT,
                   OperationalLog, OperationalLogArchive,
                   OperationalLogLegalHold, OperationalLogRetentionPolicy,
                   serialize_row)

SECURITY_FLOOR_DAYS = 365
DEFAULT_RETENTION_DAYS = 365
ORDINARY_FLOOR_DAYS = 30
SECURITY_CATEGORIES = frozenset({"auth", "config", "storage", "audit-system"})
POLICY_CATEGORIES = tuple(CATEGORIES) + ("audit-trail",)
ARCHIVE_BATCH_ROWS = 1000
MAX_BATCHES_PER_RUN = 20


class RetentionConfigError(ValueError):
    pass


class ArchiveVerificationError(RuntimeError):
    pass


def utcnow():
    return datetime.now(timezone.utc)


def configured_audit_retention_days() -> int | None:
    """Configured finite audit-trail retention; None means no automatic removal."""
    row = db.session.get(OperationalLogRetentionPolicy, "audit-trail")
    return None if row is None or row.retention_days is None else int(row.retention_days)


def floor_for_category(category: str, audit_retention_days=None) -> int:
    if category == "audit-trail":
        return 0
    floor = (SECURITY_FLOOR_DAYS if category in SECURITY_CATEGORIES
             else ORDINARY_FLOOR_DAYS)
    if category in SECURITY_CATEGORIES:
        if audit_retention_days is None:
            audit_retention_days = configured_audit_retention_days()
        if audit_retention_days is not None:
            floor = max(floor, int(audit_retention_days))
    return floor


def default_retention(category: str, *, legacy: bool = False):
    if category == "audit-trail":
        return None
    if legacy:
        try:
            return int(settings_mod.get("logs_retention_days", 30))
        except Exception:
            return 30
    return DEFAULT_RETENTION_DAYS


def default_policy(category: str, *, legacy: bool = False,
                   audit_retention_days=None) -> dict:
    return {
        "category": category,
        "retention_days": default_retention(category, legacy=legacy),
        "floor_days": floor_for_category(category, audit_retention_days),
        "reviewed": not legacy,
        "updated_at": None,
        "updated_by_key": "system",
        "review_reason": "",
    }


def _row_snapshot(row: OperationalLogRetentionPolicy) -> dict:
    return {
        "category": row.category,
        "retention_days": row.retention_days,
        "floor_days": row.floor_days,
        "reviewed": bool(row.reviewed),
        "updated_at": row.updated_at,
        "updated_by_key": row.updated_by_key or "system",
        "review_reason": row.review_reason or "",
    }


def policy_map() -> dict[str, dict]:
    rows = {row.category: _row_snapshot(row)
            for row in OperationalLogRetentionPolicy.query.all()}
    merged = {}
    audit_days = (rows.get("audit-trail") or {}).get("retention_days")
    for category in POLICY_CATEGORIES:
        merged[category] = rows.get(category) or default_policy(
            category, audit_retention_days=audit_days)
    audit_days = merged["audit-trail"]["retention_days"]
    for category in POLICY_CATEGORIES:
        # The security floor tracks the configured finite audit-trail retention.
        # ``None`` is the specified no-automatic-removal audit default and does
        # not itself impose an impossible infinite floor on operational rows.
        merged[category]["floor_days"] = floor_for_category(category, audit_days)
        merged[category]["effective_retention_days"] = effective_retention_days(
            merged[category])
    return merged


def effective_retention_days(policy: dict):
    configured = policy.get("retention_days")
    if configured is None:
        return None
    return max(int(configured), int(policy.get("floor_days") or 0))


def validate_archive_path(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if "\x00" in value or "://" in value:
        raise RetentionConfigError(
            "archive destination must be a local or mounted filesystem path")
    if len(value) > 900:
        raise RetentionConfigError("archive destination path is too long")
    return value


def archive_root() -> Path:
    configured = validate_archive_path(
        str(settings_mod.get("operational_log_archive_path", "") or ""))
    if not configured:
        return Path(current_app.instance_path) / "log-archives"
    path = Path(configured)
    if not path.is_absolute():
        path = Path(current_app.instance_path) / path
    return path


def legal_hold() -> OperationalLogLegalHold:
    row = db.session.get(OperationalLogLegalHold, 1)
    if row is None:
        row = OperationalLogLegalHold(id=1, enabled=False)
        db.session.add(row)
        db.session.flush()
    return row


def legal_hold_enabled() -> bool:
    row = db.session.get(OperationalLogLegalHold, 1)
    return bool(row and row.enabled)


def validate_reason(reason: str) -> str:
    reason_text = " ".join((reason or "").split())
    if len(reason_text) < 10:
        raise RetentionConfigError(
            "a configuration reason of at least 10 characters is required")
    return reason_text[:500]


def validate_retention_value(category: str, value, *, audit_retention_days=None):
    if value in (None, "", "never", "none", "null"):
        return None
    try:
        days = int(value)
    except (TypeError, ValueError) as exc:
        raise RetentionConfigError(
            f"retention for {category} must be a whole number of days") from exc
    if days < 1 or days > 36500:
        raise RetentionConfigError(
            f"retention for {category} must be between 1 and 36500 days")
    floor = floor_for_category(category, audit_retention_days)
    if days < floor:
        raise RetentionConfigError(
            f"retention for {category} cannot be below the {floor}-day floor")
    return days


def _policy_row(category: str) -> OperationalLogRetentionPolicy:
    row = db.session.get(OperationalLogRetentionPolicy, category)
    if row is None:
        default = default_policy(category)
        row = OperationalLogRetentionPolicy(
            category=category,
            retention_days=default["retention_days"],
            floor_days=default["floor_days"],
            reviewed=default["reviewed"])
        db.session.add(row)
        db.session.flush()
    return row


def _validated_retention_updates(values: dict, before: dict):
    updates = {}
    current_audit_days = before.get("audit-trail")
    prospective_audit_days = values.get("audit-trail", current_audit_days)
    if "audit-trail" in values:
        prospective_audit_days = validate_retention_value(
            "audit-trail", values["audit-trail"])
    for category in POLICY_CATEGORIES:
        if category not in values:
            continue
        if category == "audit-trail":
            updates[category] = prospective_audit_days
        else:
            updates[category] = validate_retention_value(
                category, values[category],
                audit_retention_days=prospective_audit_days)
    return updates, prospective_audit_days


def _validate_security_audit_floors(updates: dict, before: dict,
                                    prospective_audit_days) -> None:
    if prospective_audit_days is None:
        return
    for category in sorted(SECURITY_CATEGORIES):
        configured = updates.get(category, before.get(category))
        if configured is None or int(configured) >= int(prospective_audit_days):
            continue
        raise RetentionConfigError(
            f"retention for {category} cannot be shorter than the "
            f"configured audit-trail retention ({prospective_audit_days} days)")


def _stage_retention_policy_rows(updates: dict, prospective_audit_days,
                                 reason_text: str, actor_key: str,
                                 actor_user) -> None:
    for category in POLICY_CATEGORIES:
        row = _policy_row(category)
        if category in updates:
            row.retention_days = updates[category]
        row.floor_days = floor_for_category(category, prospective_audit_days)
        # An explicit administrator save is itself the GX-LOG-04 review of
        # the whole retention posture, including no-removal audit-trail policy.
        row.reviewed = True
        row.review_reason = reason_text
        row.updated_at = utcnow()
        row.updated_by_key = (actor_key or "system")[:64]
        row.updated_by_user_id = getattr(actor_user, "id", None)


def save_retention_configuration(values: dict, archive_path: str, *,
                                 actor_key: str, actor_user=None,
                                 reason: str, source: str = "ui") -> dict:
    """Validate and stage retention settings plus the mandatory audit row."""
    from .audit_foundation import write_audit_record
    reason_text = validate_reason(reason)
    archive_value = validate_archive_path(archive_path)
    before = {category: snapshot["retention_days"]
              for category, snapshot in policy_map().items()}
    before_archive = settings_mod.get("operational_log_archive_path", "")
    updates, prospective_audit_days = _validated_retention_updates(values, before)
    _validate_security_audit_floors(updates, before, prospective_audit_days)
    _stage_retention_policy_rows(
        updates, prospective_audit_days, reason_text, actor_key, actor_user)
    settings_mod.set("operational_log_archive_path", archive_value)
    after = dict(before, **updates)
    write_audit_record(
        actor_key, AUDIT_EVENT_SETTINGS_RETENTION_CHANGED,
        "operational-log retention configuration updated",
        object_type="settings", object_id="operational-log-retention",
        reason=reason_text, enforce_reason=True,
        actor_user=actor_user, source=source,
        changes={"retention_days": {"old": before, "new": after},
                 "archive_path": {"old": before_archive, "new": archive_value}})
    return {"retention_days": updates, "archive_path": archive_value}


def confirm_retention_review(*, actor_key: str, actor_user=None,
                             reason: str, source: str = "ui") -> None:
    """Mark upgrade-carried configuration reviewed; enforce floors explicitly."""
    from .audit_foundation import write_audit_record
    reason_text = validate_reason(reason)
    changes = {}
    audit_days = configured_audit_retention_days()
    for category in POLICY_CATEGORIES:
        row = _policy_row(category)
        floor = floor_for_category(category, audit_days)
        if row.retention_days is not None and row.retention_days < floor:
            changes[category] = {"old": row.retention_days, "new": floor}
            row.retention_days = floor
        row.floor_days = floor
        row.reviewed = True
        row.review_reason = reason_text
        row.updated_at = utcnow()
        row.updated_by_key = (actor_key or "system")[:64]
        row.updated_by_user_id = getattr(actor_user, "id", None)
    write_audit_record(
        actor_key, AUDIT_EVENT_SETTINGS_RETENTION_CHANGED,
        "operational-log retention configuration reviewed and confirmed",
        object_type="settings", object_id="operational-log-retention-review",
        reason=reason_text, enforce_reason=True,
        actor_user=actor_user, source=source,
        changes={"floor_normalisation": changes} if changes else {})


def set_legal_hold(enabled: bool, *, actor_key: str, actor_user=None,
                   reason: str, source: str = "ui") -> OperationalLogLegalHold:
    from .audit_foundation import write_audit_record
    reason_text = validate_reason(reason)
    row = legal_hold()
    old = bool(row.enabled)
    row.enabled = bool(enabled)
    row.reason = reason_text
    row.updated_at = utcnow()
    row.updated_by_key = (actor_key or "system")[:64]
    row.updated_by_user_id = getattr(actor_user, "id", None)
    write_audit_record(
        actor_key, AUDIT_EVENT_SETTINGS_RETENTION_CHANGED,
        f"operational-log legal hold {'enabled' if enabled else 'disabled'}",
        object_type="settings", object_id="operational-log-legal-hold",
        reason=reason_text, enforce_reason=True,
        actor_user=actor_user, source=source,
        changes={"enabled": {"old": old, "new": bool(enabled)}})
    return row


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_file_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                                    dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _archive_line(row: OperationalLog) -> bytes:
    payload = serialize_row(row)
    payload["archive_format"] = ARCHIVE_FORMAT
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sequence_bounds(rows: list[OperationalLog]) -> tuple[int | None, int | None]:
    sequences = [int(row.sequence_no) for row in rows
                 if row.sequence_no is not None]
    if not sequences:
        return None, None
    return min(sequences), max(sequences)


def _sequence_label(value) -> str:
    return str(value) if value is not None else "legacy"


def _target_paths(root: Path, category: str, first_sequence,
                  last_sequence, batch_id: str, when, *, file_prefix: str):
    stamp = when.strftime("%Y%m%dT%H%M%S%fZ")
    safe_category = "".join(ch if ch.isalnum() or ch in "-_" else "-"
                            for ch in category)
    base = (root / safe_category / when.strftime("%Y") / when.strftime("%m") /
            f"{file_prefix}-{stamp}-{_sequence_label(first_sequence)}-"
            f"{_sequence_label(last_sequence)}-{batch_id[:8]}")
    return (base.with_suffix(".jsonl"), base.with_suffix(".manifest.json"),
            base.with_suffix(".jsonl.sha256"),
            base.with_suffix(".manifest.json.sha256"))


def row_ids_csv(rows) -> str:
    return ",".join(str(int(row.id)) for row in rows)


def _write_open_archive(rows, category: str, lines: list[bytes], *,
                        format_version: str, file_prefix: str,
                        instance_id: str, product_version: str,
                        extra_manifest: dict | None = None) -> dict:
    if not rows:
        raise ValueError("cannot archive an empty log batch")
    when = utcnow()
    batch_id = uuid.uuid4().hex
    data = b"\n".join(lines) + b"\n"
    row_checksums = [_sha256_bytes(line) for line in lines]
    data_hash = _sha256_bytes(data)
    first_sequence, last_sequence = _sequence_bounds(rows)
    data_path, manifest_path, data_sum_path, manifest_sum_path = _target_paths(
        archive_root(), category, first_sequence, last_sequence, batch_id, when,
        file_prefix=file_prefix)
    chained = [row for row in rows if getattr(row, "record_hash", "")]
    ids_csv = row_ids_csv(rows)
    manifest = {
        "format_version": format_version,
        "archive_id": batch_id,
        "created_at": when.isoformat(),
        "instance_id": instance_id,
        "product_version": product_version,
        "category": category,
        "row_count": len(rows),
        "first_sequence": first_sequence,
        "last_sequence": last_sequence,
        "first_row_id": int(rows[0].id),
        "last_row_id": int(rows[-1].id),
        "row_ids_csv": ids_csv,
        "first_occurred_at": rows[0].occurred_at.isoformat() if rows[0].occurred_at else "",
        "last_occurred_at": rows[-1].occurred_at.isoformat() if rows[-1].occurred_at else "",
        "first_chain_hash": chained[0].record_hash if chained else "",
        "last_chain_hash": chained[-1].record_hash if chained else "",
        "data_file": data_path.name,
        "data_sha256": data_hash,
        "data_size_bytes": len(data),
        "row_sha256": row_checksums,
        "redaction": "secret-looking values redacted before persistence",
    }
    manifest.update(extra_manifest or {})
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                indent=2).encode("utf-8") + b"\n"
    manifest_hash = _sha256_bytes(manifest_bytes)
    _write_file_atomic(data_path, data)
    _write_file_atomic(manifest_path, manifest_bytes)
    _write_file_atomic(data_sum_path,
                       f"{data_hash}  {data_path.name}\n".encode("ascii"))
    _write_file_atomic(manifest_sum_path,
                       f"{manifest_hash}  {manifest_path.name}\n".encode("ascii"))
    verify_archive_files(data_path, manifest_path, len(rows),
                         first_sequence, last_sequence,
                         data_hash, manifest_hash, row_checksums,
                         expected_format=format_version)
    return {
        "id": batch_id, "data_path": str(data_path),
        "manifest_path": str(manifest_path), "data_sha256": data_hash,
        "manifest_sha256": manifest_hash,
        "first_chain_hash": manifest["first_chain_hash"],
        "last_chain_hash": manifest["last_chain_hash"],
        "first_row_id": int(rows[0].id), "last_row_id": int(rows[-1].id),
        "row_ids_csv": ids_csv,
    }


def write_verified_archive(rows: list[OperationalLog], category: str) -> dict:
    """Write an open operational JSONL archive and verify it by reading back."""
    return _write_open_archive(
        rows, category, [_archive_line(row) for row in rows],
        format_version=ARCHIVE_FORMAT, file_prefix="operational-log",
        instance_id=rows[0].instance_id or "",
        product_version=rows[0].product_version or "",
        extra_manifest={"message_limit": MESSAGE_LIMIT})


def _audit_archive_line(row: AuditEvent) -> bytes:
    return json.dumps(serialize_audit_archive_row(row), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


def write_verified_audit_archive(rows: list[AuditEvent]) -> dict:
    """Write an open audit-trail JSONL archive and verify it by reading back."""
    from .logs import operational_log_instance_id, product_version
    return _write_open_archive(
        rows, "audit-trail", [_audit_archive_line(row) for row in rows],
        format_version=AUDIT_ARCHIVE_FORMAT, file_prefix="audit-trail",
        instance_id=operational_log_instance_id(),
        product_version=product_version(),
        extra_manifest={
            "includes_identity_snapshots": True,
            "includes_oversize_change_values": True,
        })


def verify_archive_files(data_path: Path, manifest_path: Path, row_count: int,
                         first_sequence: int, last_sequence: int,
                         expected_data_hash: str, expected_manifest_hash: str,
                         expected_row_hashes: list[str],
                         expected_format: str = ARCHIVE_FORMAT) -> None:
    """Read back data, manifest and checksum sidecars; any mismatch refuses removal."""
    try:
        data = data_path.read_bytes()
        manifest_bytes = manifest_path.read_bytes()
        data_sidecar = Path(str(data_path) + ".sha256").read_text(encoding="ascii")
        manifest_sidecar = Path(str(manifest_path) + ".sha256").read_text(encoding="ascii")
    except OSError as exc:
        raise ArchiveVerificationError(f"archive read-back failed: {exc}") from exc
    if _sha256_bytes(data) != expected_data_hash:
        raise ArchiveVerificationError("archive data checksum mismatch on read-back")
    if _sha256_bytes(manifest_bytes) != expected_manifest_hash:
        raise ArchiveVerificationError("archive manifest checksum mismatch on read-back")
    if not data_sidecar.startswith(expected_data_hash + "  "):
        raise ArchiveVerificationError("archive data checksum sidecar mismatch")
    if not manifest_sidecar.startswith(expected_manifest_hash + "  "):
        raise ArchiveVerificationError("archive manifest checksum sidecar mismatch")
    lines = data.splitlines()
    if len(lines) != row_count:
        raise ArchiveVerificationError("archive row count mismatch on read-back")
    if [_sha256_bytes(line) for line in lines] != expected_row_hashes:
        raise ArchiveVerificationError("archive row checksum mismatch on read-back")
    try:
        parsed = [json.loads(line.decode("utf-8")) for line in lines]
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ArchiveVerificationError("archive JSON is unreadable on read-back") from exc
    sequences = [row.get("sequence_no") for row in parsed
                 if row.get("sequence_no") is not None]
    actual_first = min(sequences) if sequences else None
    actual_last = max(sequences) if sequences else None
    if actual_first != first_sequence or actual_last != last_sequence:
        raise ArchiveVerificationError("archive sequence range mismatch on read-back")
    if manifest.get("format_version") != expected_format or \
            manifest.get("row_count") != row_count or \
            manifest.get("data_sha256") != expected_data_hash:
        raise ArchiveVerificationError("archive manifest content mismatch on read-back")


def _lock_retention_batch() -> None:
    """Serialize concurrent archivers using the already-contended sequence row."""
    result = db.session.execute(text(
        "UPDATE operational_log_sequence_state "
        "SET next_sequence = next_sequence + 0 WHERE id = 1"))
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
        db.session.execute(text(
            "UPDATE operational_log_sequence_state "
            "SET next_sequence = next_sequence + 0 WHERE id = 1"))


def _record_archive_failure(rows, category: str, exc: Exception) -> None:
    try:
        db.session.rollback()
        first_sequence, last_sequence = _sequence_bounds(rows) if rows else (None, None)
        failure = OperationalLogArchive(
            category=category,
            format_version=(AUDIT_ARCHIVE_FORMAT if category == "audit-trail"
                            else ARCHIVE_FORMAT),
            first_sequence=first_sequence,
            last_sequence=last_sequence, row_count=len(rows),
            first_row_id=int(rows[0].id) if rows else None,
            last_row_id=int(rows[-1].id) if rows else None,
            row_ids_csv=row_ids_csv(rows) if rows else "",
            first_occurred_at=rows[0].occurred_at if rows else None,
            last_occurred_at=rows[-1].occurred_at if rows else None,
            data_path="", manifest_path="",
            data_sha256="0" * 64, manifest_sha256="0" * 64,
            status="failed", verification_error=str(exc)[:1000])
        db.session.add(failure)
        db.session.commit()
    except Exception:
        db.session.rollback()
    try:
        from .logs import emit
        subject = ("Audit-trail" if category == "audit-trail"
                   else "Operational-log")
        emit("operational-log-retention",
             f"{subject} archive or verified removal failed for category "
             f"{category}: {exc}", severity="critical", category="audit-system",
             source="worker", event_code="operational.retention_failed",
             outcome="failed")
    except Exception:
        pass
    try:
        from .alarms import raise_condition
        subject = ("Audit-trail" if category == "audit-trail"
                   else "Operational-log")
        raise_condition(
            "archive_retention_failure",
            f"{subject} archive or verified removal failed for category "
            f"{category}: {exc}",
            source_key=f"category:{category}")
    except Exception:
        db.session.rollback()


def archive_and_remove_batch(rows: list[OperationalLog], category: str,
                             *, commit: bool = True) -> OperationalLogArchive:
    """Archive, verify by read-back, audit and remove one batch atomically."""
    from .audit_foundation import write_audit_record
    if not rows:
        raise ValueError("empty operational-log retention batch")
    metadata = write_verified_archive(rows, category)
    first_sequence, last_sequence = _sequence_bounds(rows)
    archive = OperationalLogArchive(
        id=metadata["id"], category=category,
        first_sequence=first_sequence,
        last_sequence=last_sequence,
        first_row_id=metadata["first_row_id"],
        last_row_id=metadata["last_row_id"],
        row_ids_csv=metadata["row_ids_csv"],
        row_count=len(rows),
        first_occurred_at=rows[0].occurred_at,
        last_occurred_at=rows[-1].occurred_at,
        first_chain_hash=metadata["first_chain_hash"],
        last_chain_hash=metadata["last_chain_hash"],
        data_path=metadata["data_path"],
        manifest_path=metadata["manifest_path"],
        data_sha256=metadata["data_sha256"],
        manifest_sha256=metadata["manifest_sha256"],
        status="verified")
    db.session.add(archive)
    if first_sequence is None:
        legacy_ids = [int(row.id) for row in rows]
        range_text = (f"legacy pre-chain rows without sequence numbers "
                      f"(database ids {min(legacy_ids)}–{max(legacy_ids)})")
        sequence_range = None
    else:
        range_text = f"sequences {first_sequence}–{last_sequence}"
        sequence_range = [first_sequence, last_sequence]
    detail = (f"operational log category {category}: archived and removed "
              f"{len(rows)} row(s), {range_text}, archive {archive.id}")
    write_audit_record(
        "system", AUDIT_EVENT_SYSTEM_RETENTION_SWEPT, detail,
        object_type="operational_log", object_id=category,
        reason="scheduled operational-log retention policy",
        enforce_reason=True, source="worker",
        changes={
            "row_count": len(rows),
            "sequence_range": sequence_range,
            "archive_reference": archive.id,
            "archive_data_sha256": archive.data_sha256,
        })
    for row in rows:
        db.session.delete(row)
    db.session.flush()
    if commit:
        db.session.commit()
    return archive


def _lock_audit_retention_batch() -> None:
    """Serialize audit archivers on the already-contended audit sequence row."""
    result = db.session.execute(text(
        "UPDATE audit_sequence_state SET next_sequence = next_sequence + 0 "
        "WHERE id = 1"))
    if result.rowcount == 0:
        dialect = db.session.bind.dialect.name if db.session.bind else ""
        if dialect == "sqlite":
            db.session.execute(text(
                "INSERT OR IGNORE INTO audit_sequence_state "
                "(id, next_sequence) VALUES (1, 1)"))
        elif dialect.startswith("postgres"):
            db.session.execute(text(
                "INSERT INTO audit_sequence_state "
                "(id, next_sequence) VALUES (1, 1) ON CONFLICT (id) DO NOTHING"))
        db.session.execute(text(
            "UPDATE audit_sequence_state SET next_sequence = next_sequence + 0 "
            "WHERE id = 1"))


def _stage_sqlite_delete_permit(rows: list[AuditEvent],
                                archive: OperationalLogArchive) -> str:
    token = uuid.uuid4().hex
    db.session.add(AuditArchiveDeletePermit(
        token=token, archive_id=archive.id, row_count=len(rows)))
    db.session.flush()
    for row in rows:
        db.session.add(AuditArchiveDeletePermitRow(
            token=token, audit_event_id=int(row.id)))
    db.session.flush()
    return token


def _clear_delete_permit(token: str) -> None:
    """Remove one transaction-local permit after authorized deletion."""
    db.session.execute(text(
        "DELETE FROM audit_archive_delete_permit_rows WHERE token = :token"),
        {"token": token})
    db.session.execute(text(
        "DELETE FROM audit_archive_delete_permits WHERE token = :token"),
        {"token": token})
    db.session.flush()


def _delete_archived_audit_rows(rows: list[AuditEvent],
                                archive: OperationalLogArchive) -> None:
    """Delete exact rows through the database-mediated verified-archive path."""
    dialect = db.session.bind.dialect.name if db.session.bind else ""
    if dialect.startswith("postgres"):
        token = uuid.uuid4().hex
        deleted = db.session.execute(text(
            "SELECT audit_archive_delete_batch(:token, :archive_id, :ids_csv, "
            ":expected_count)"), {
                "token": token, "archive_id": archive.id,
                "ids_csv": archive.row_ids_csv,
                "expected_count": len(rows),
            }).scalar_one()
        if int(deleted) != len(rows):
            raise ArchiveVerificationError(
                "authorized audit archive deletion count mismatch")
        for row in rows:
            db.session.expunge(row)
        return
    permit_token = _stage_sqlite_delete_permit(rows, archive)
    try:
        for row in rows:
            db.session.delete(row)
        db.session.flush()
    except Exception:
        # Leave transaction rollback to the caller; the uncommitted permits vanish
        # with it, so there is no persistent deletion window.
        raise
    _clear_delete_permit(permit_token)


def archive_and_remove_audit_batch(rows: list[AuditEvent],
                                   *, commit: bool = True) -> OperationalLogArchive:
    """Archive, verify, audit and remove one audit-trail batch atomically."""
    from .audit_foundation import write_audit_record
    if not rows:
        raise ValueError("empty audit-trail retention batch")
    metadata = write_verified_audit_archive(rows)
    first_sequence, last_sequence = _sequence_bounds(rows)
    archive = OperationalLogArchive(
        id=metadata["id"], category="audit-trail",
        format_version=AUDIT_ARCHIVE_FORMAT,
        first_sequence=first_sequence,
        last_sequence=last_sequence,
        first_row_id=metadata["first_row_id"],
        last_row_id=metadata["last_row_id"],
        row_ids_csv=metadata["row_ids_csv"],
        row_count=len(rows),
        first_occurred_at=rows[0].occurred_at,
        last_occurred_at=rows[-1].occurred_at,
        first_chain_hash=metadata["first_chain_hash"],
        last_chain_hash=metadata["last_chain_hash"],
        data_path=metadata["data_path"],
        manifest_path=metadata["manifest_path"],
        data_sha256=metadata["data_sha256"],
        manifest_sha256=metadata["manifest_sha256"],
        status="verified")
    db.session.add(archive)
    if first_sequence is None:
        legacy_ids = [int(row.id) for row in rows]
        range_text = (f"legacy pre-chain rows without sequence numbers "
                      f"(database ids {min(legacy_ids)}–{max(legacy_ids)})")
        sequence_range = None
    else:
        range_text = f"sequences {first_sequence}–{last_sequence}"
        sequence_range = [first_sequence, last_sequence]
    detail = (f"audit trail: archived and removed {len(rows)} row(s), "
              f"{range_text}, archive {archive.id}")
    write_audit_record(
        "system", AUDIT_EVENT_SYSTEM_RETENTION_SWEPT, detail,
        object_type="audit_trail", object_id="audit-trail",
        reason="configured audit-trail retention policy",
        enforce_reason=True, source="worker",
        changes={
            "row_count": len(rows),
            "sequence_range": sequence_range,
            "archive_reference": archive.id,
            "archive_data_sha256": archive.data_sha256,
        })
    # The archive row and removal audit record must be flushed before the
    # trigger-mediated deletion lookup evaluates the verified archive evidence.
    db.session.flush()
    _delete_archived_audit_rows(rows, archive)
    if commit:
        db.session.commit()
    return archive


def _eligible_audit_rows(cutoff) -> list[AuditEvent]:
    return (AuditEvent.query
            .filter(AuditEvent.occurred_at < datetime_bound(cutoff))
            .order_by(AuditEvent.sequence_no.isnot(None).asc(),
                      AuditEvent.sequence_no.asc(),
                      AuditEvent.id.asc())
            .limit(ARCHIVE_BATCH_ROWS)
            .all())


def _archive_audit_candidate_batch(cutoff, *, commit: bool) -> tuple[str, int, str]:
    rows = []
    try:
        _lock_audit_retention_batch()
        rows = _eligible_audit_rows(cutoff)
        if not rows:
            db.session.rollback()
            return "empty", 0, ""
        archive_and_remove_audit_batch(rows, commit=commit)
        return "archived", len(rows), ""
    except Exception as exc:
        db.session.rollback()
        _record_archive_failure(rows, "audit-trail", exc)
        return "failed", 0, str(exc)


def _run_audit_retention(summary: dict, cutoff, *, commit: bool) -> None:
    for _batch_index in range(MAX_BATCHES_PER_RUN):
        if legal_hold_enabled():
            summary["legal_hold"] = True
            break
        outcome, row_count, error = _archive_audit_candidate_batch(
            cutoff, commit=commit)
        if outcome == "empty":
            break
        if outcome == "failed":
            summary["errors"].append(f"audit-trail: {error}")
            break
        summary["archived_rows"] += row_count
        summary["removed_rows"] += row_count
        summary["batches"] += 1
        if row_count < ARCHIVE_BATCH_ROWS:
            break


def _eligible_rows(category: str, cutoff) -> list[OperationalLog]:
    # Pre-chain legacy rows have occurred_at but no sequence number. Ordering
    # them first preserves archive/removal order for the chained suffix while
    # still allowing retention to remove legacy evidence after verification.
    return (OperationalLog.query
            .filter(OperationalLog.category == category,
                    OperationalLog.occurred_at < datetime_bound(cutoff))
            .order_by(OperationalLog.sequence_no.isnot(None).asc(),
                      OperationalLog.sequence_no.asc(),
                      OperationalLog.id.asc())
            .limit(ARCHIVE_BATCH_ROWS)
            .all())


def _archive_candidate_batch(category: str, cutoff, *, commit: bool) -> tuple[str, int, str]:
    rows = []
    try:
        _lock_retention_batch()
        rows = _eligible_rows(category, cutoff)
        if not rows:
            db.session.rollback()
            return "empty", 0, ""
        archive_and_remove_batch(rows, category, commit=commit)
        return "archived", len(rows), ""
    except Exception as exc:
        db.session.rollback()
        _record_archive_failure(rows, category, exc)
        return "failed", 0, str(exc)


def _run_category_retention(summary: dict, category: str, cutoff,
                            *, commit: bool) -> None:
    for _batch_index in range(MAX_BATCHES_PER_RUN):
        if legal_hold_enabled():
            summary["legal_hold"] = True
            break
        outcome, row_count, error = _archive_candidate_batch(
            category, cutoff, commit=commit)
        if outcome == "empty":
            break
        if outcome == "failed":
            summary["errors"].append(f"{category}: {error}")
            break
        summary["archived_rows"] += row_count
        summary["removed_rows"] += row_count
        summary["batches"] += 1
        if row_count < ARCHIVE_BATCH_ROWS:
            break


def run_retention_once(trigger: str = "scheduled", *, commit: bool = True) -> dict:
    """Run one bounded retention pass. Legal hold blocks every removal."""
    summary = {"trigger": trigger, "legal_hold": False, "archived_rows": 0,
               "removed_rows": 0, "batches": 0, "errors": [],
               "skipped_categories": []}
    if legal_hold_enabled():
        summary["legal_hold"] = True
        return summary
    policies = policy_map()
    now = utcnow()
    for category in CATEGORIES:
        days = policies[category]["effective_retention_days"]
        if days is None:
            summary["skipped_categories"].append(category)
            continue
        cutoff = now - timedelta(days=int(days))
        _run_category_retention(summary, category, cutoff, commit=commit)
    audit_days = policies["audit-trail"]["effective_retention_days"]
    if audit_days is None:
        summary["skipped_categories"].append("audit-trail")
    else:
        _run_audit_retention(
            summary, now - timedelta(days=int(audit_days)), commit=commit)
    return summary


def retention_status() -> dict:
    policies = policy_map()
    latest_archive = (OperationalLogArchive.query
                      .filter_by(status="verified")
                      .order_by(OperationalLogArchive.created_at.desc())
                      .first())
    latest_failure = (OperationalLogArchive.query
                      .filter_by(status="failed")
                      .order_by(OperationalLogArchive.created_at.desc())
                      .first())
    hold = db.session.get(OperationalLogLegalHold, 1)
    return {
        "policies": policies,
        "review_pending": any(not row["reviewed"] for row in policies.values()),
        "legal_hold_enabled": bool(hold and hold.enabled),
        "legal_hold": hold,
        "archive_root": str(archive_root()),
        "archive_path_configured": bool(settings_mod.get(
            "operational_log_archive_path", "")),
        "latest_archive": latest_archive,
        "latest_failure": latest_failure,
        "archive_count": OperationalLogArchive.query.filter_by(
            status="verified").count(),
        "failure_count": OperationalLogArchive.query.filter_by(
            status="failed").count(),
    }
