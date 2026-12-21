"""Backfill documented operational-log chain starts

Revision ID: c81d0e1f2a3b
Revises: f26b7c8d9e04
Create Date: 2026-12-21

Data-only additive repair for databases that ran the intermediate pre-fix
operational-chain implementation. That implementation could write an ordinary
category-chain head with the zero hash instead of first writing the documented
``operational.chain_started`` record. The migration preserves every event's
content and sequence number, inserts a low-order documented starting record,
and re-links only the contiguous defective chain segment's hash metadata. The
starting record's canonical details name the exact repair. Security-category
chains that never started (fresh/no-legacy categories under the intermediate
migration) receive a positive-sequence starting record before any later entry.
"""
from datetime import datetime, timezone
from types import SimpleNamespace

from alembic import op
import sqlalchemy as sa

from testorchestrator.config import BASE_DIR
from testorchestrator.logs import (CHAINED_CATEGORIES, CHAIN_START_EVENT_CODE,
                                   ZERO_HASH, chain_start_content,
                                   compute_record_hash, sha256_text)
from testorchestrator.release import load_release_metadata

revision = "c81d0e1f2a3b"
down_revision = "f26b7c8d9e04"
branch_labels = None
depends_on = None

CHAIN_COLUMNS = (
    "id", "occurred_at", "severity", "component", "category", "project_id",
    "execution_id", "worker_id", "correlation_id", "source", "message",
    "details", "sequence_no", "instance_id", "product_version", "event_code",
    "outcome", "actor_user_id", "message_truncated", "message_full_hash",
    "previous_hash", "record_hash",
)
LEGACY_COLUMNS = (
    "id", "occurred_at", "severity", "component", "category", "project_id",
    "execution_id", "worker_id", "correlation_id", "source", "message",
    "details",
)


def _release_version() -> str:
    try:
        return str(load_release_metadata(BASE_DIR).get("version") or "dev")[:64]
    except Exception:
        return "dev"


def _setting(connection, key: str):
    raw = connection.execute(sa.text(
        "SELECT value FROM settings WHERE key = :key"), {"key": key}).scalar()
    if raw is None:
        return None
    import json
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def _select_rows(connection, columns=CHAIN_COLUMNS, where="", order="id"):
    column_sql = ", ".join(columns)
    sql = f"SELECT {column_sql} FROM operational_logs"
    if where:
        sql += " WHERE " + where
    if order:
        sql += " ORDER BY " + order
    return connection.execute(sa.text(sql)).mappings().all()


def _namespace(row, previous_hash=None):
    data = {key: row[key] for key in CHAIN_COLUMNS if key in row}
    if previous_hash is not None:
        data["previous_hash"] = previous_hash
    return SimpleNamespace(**data)


def _legacy_rows_for_category(connection, category: str):
    where = ("category = :category AND sequence_no IS NULL "
             "AND record_hash = ''")
    if category not in CHAINED_CATEGORIES:
        where += " AND severity = 'critical'"
    column_sql = ", ".join(LEGACY_COLUMNS)
    rows = connection.execute(sa.text(
        f"SELECT {column_sql} FROM operational_logs WHERE {where} "
        "ORDER BY id"), {"category": category}).mappings().all()
    return [SimpleNamespace(**dict(row)) for row in rows]


def _insert_chain_start(connection, category: str, sequence: int, *,
                        legacy_rows, instance_id: str, product_version: str,
                        bootstrap_reason: str, detail_suffix: str = "",
                        extra_details: dict | None = None) -> str:
    when = datetime.now(timezone.utc)
    detail, details, _legacy_hash = chain_start_content(
        category, legacy_rows, bootstrap_reason=bootstrap_reason,
        detail_suffix=detail_suffix, extra_details=extra_details)
    row = SimpleNamespace(
        sequence_no=sequence, occurred_at=when, severity="info",
        component="operational-log", category=category, project_id="",
        execution_id="", worker_id="", correlation_id="", source="system",
        instance_id=instance_id, product_version=product_version,
        event_code=CHAIN_START_EVENT_CODE, outcome="success",
        actor_user_id=None, message=detail, message_truncated=False,
        message_full_hash=sha256_text(detail), details=details,
        previous_hash=ZERO_HASH)
    record_hash = compute_record_hash(row, ZERO_HASH)
    connection.execute(sa.text("""
        INSERT INTO operational_logs (
            occurred_at, severity, component, category, project_id,
            execution_id, worker_id, correlation_id, source, message,
            details, sequence_no, instance_id, product_version, event_code,
            outcome, actor_user_id, message_truncated, message_full_hash,
            previous_hash, record_hash
        ) VALUES (
            :occurred_at, 'info', 'operational-log', :category, NULL, NULL,
            NULL, NULL, 'system', :message, :details, :sequence_no,
            :instance_id, :product_version, 'operational.chain_started',
            'success', NULL, :message_truncated, :message_full_hash,
            :previous_hash, :record_hash
        )
    """), {
        "occurred_at": when, "category": category, "message": detail,
        "details": details, "sequence_no": sequence,
        "instance_id": instance_id, "product_version": product_version,
        "message_truncated": False,
        "message_full_hash": row.message_full_hash,
        "previous_hash": ZERO_HASH, "record_hash": record_hash,
    })
    return record_hash


def _relink_plan(rows):
    """Contiguous defective segment that originally followed the ZERO head."""
    plan = []
    for row in rows:
        if not plan:
            if row["event_code"] == CHAIN_START_EVENT_CODE:
                break
            plan.append(row)
            continue
        if row["event_code"] == CHAIN_START_EVENT_CODE:
            break
        if row["previous_hash"] != plan[-1]["record_hash"]:
            break
        plan.append(row)
    return plan


def _repair_zero_link_chain_heads(connection, *, instance_id: str,
                                  product_version: str) -> dict:
    """Repair pre-fix ZERO-link heads without altering event content.

    Backfill starts use the contiguous negative/zero sequence space immediately
    below the existing minimum positive sequence. This preserves the sequence
    numbers already emitted for business events while ordering each documented
    head before the defective chain it repairs. The treatment is explicitly
    recorded in the starting record; it is not represented as a fresh chain.
    """
    rows = _select_rows(
        connection,
        where="sequence_no IS NOT NULL AND record_hash != ''",
        order="category, sequence_no")
    by_category = {}
    for row in rows:
        by_category.setdefault(row["category"] or "system", []).append(row)

    start_categories = {
        category for category, category_rows in by_category.items()
        if any(row["event_code"] == CHAIN_START_EVENT_CODE
               for row in category_rows)
    }
    archived_categories = {
        row[0] for row in connection.execute(sa.text(
            "SELECT DISTINCT category FROM operational_log_archives "
            "WHERE status = 'verified'"))
    }

    repair_categories = []
    for category, category_rows in sorted(by_category.items()):
        if category in start_categories:
            continue
        first = category_rows[0]
        if (first["previous_hash"] or "") == ZERO_HASH:
            repair_categories.append(category)

    stats = {"relinked_categories": {}, "missing_security_starts": [],
             "repair_start_sequences": {}}
    count = len(repair_categories)
    if count:
        minimum = connection.execute(sa.text(
            "SELECT MIN(sequence_no) FROM operational_logs "
            "WHERE sequence_no IS NOT NULL")).scalar()
        base = int(minimum if minimum is not None else 1) - count
        for index, category in enumerate(sorted(repair_categories)):
            sequence = base + index
            category_rows = by_category[category]
            plan = _relink_plan(category_rows)
            legacy_rows = _legacy_rows_for_category(connection, category)
            detail_suffix = (
                f"Migration backfill re-linked {len(plan)} sequence-bearing "
                "row(s) whose chain head incorrectly used the zero hash; "
                "their event content and sequence numbers are unchanged.")
            start_hash = _insert_chain_start(
                connection, category, sequence, legacy_rows=legacy_rows,
                instance_id=instance_id, product_version=product_version,
                bootstrap_reason="zero-link-head-backfill",
                detail_suffix=detail_suffix,
                extra_details={
                    "migration_treatment": "zero-link-head-backfill",
                    "relinked_head_sequence": int(plan[0]["sequence_no"]) if plan else None,
                    "relinked_record_count": len(plan),
                })
            previous_hash = start_hash
            relinked = 0
            for row in plan:
                namespace = _namespace(row, previous_hash=previous_hash)
                new_hash = compute_record_hash(namespace, previous_hash)
                connection.execute(sa.text("""
                    UPDATE operational_logs
                    SET previous_hash = :previous_hash, record_hash = :record_hash
                    WHERE id = :id
                """), {"previous_hash": previous_hash, "record_hash": new_hash,
                       "id": row["id"]})
                previous_hash = new_hash
                relinked += 1
            stats["relinked_categories"][category] = relinked
            stats["repair_start_sequences"][category] = sequence

    # Security categories with no chain rows at all also lacked a starting
    # record in the intermediate migration. Since there is no existing chain
    # ordering to repair, these starts can use the ordinary positive allocator.
    missing = []
    chained_categories = set(by_category)
    for category in sorted(CHAINED_CATEGORIES):
        if (category not in start_categories and
                category not in repair_categories and
                category not in archived_categories and
                category not in chained_categories):
            missing.append(category)
    if missing:
        next_sequence = connection.execute(sa.text(
            "SELECT next_sequence FROM operational_log_sequence_state "
            "WHERE id = 1")).scalar()
        if next_sequence is None:
            maximum = connection.execute(sa.text(
                "SELECT MAX(sequence_no) FROM operational_logs")).scalar()
            next_sequence = int(maximum or 0) + 1
            connection.execute(sa.text(
                "INSERT INTO operational_log_sequence_state (id, next_sequence) "
                "VALUES (1, :next_sequence)"),
                {"next_sequence": next_sequence})
        next_sequence = int(next_sequence)
        for category in missing:
            legacy_rows = _legacy_rows_for_category(connection, category)
            _insert_chain_start(
                connection, category, next_sequence, legacy_rows=legacy_rows,
                instance_id=instance_id, product_version=product_version,
                bootstrap_reason="missing-chain-start-backfill",
                detail_suffix=(
                    "Migration backfill added the missing documented head "
                    "before the first later chained entry."),
                extra_details={
                    "migration_treatment": "missing-chain-start-backfill",
                })
            stats["missing_security_starts"].append(category)
            next_sequence += 1
        connection.execute(sa.text(
            "UPDATE operational_log_sequence_state SET next_sequence = :next "
            "WHERE id = 1"), {"next": next_sequence})
    return stats


def upgrade():
    connection = op.get_bind()
    instance_id = str(_setting(connection, "operational_log_instance_id") or "")
    _repair_zero_link_chain_heads(
        connection, instance_id=instance_id, product_version=_release_version())


def downgrade():
    # Reversing the repair would recreate known-invalid chain evidence. The
    # migration is data-only and intentionally irreversible, like an integrity
    # correction note; original event content and sequence numbers were kept.
    pass
