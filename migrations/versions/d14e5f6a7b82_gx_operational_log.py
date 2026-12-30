"""Delta-3 enriched operational log, retention and forwarding state

Revision ID: d14e5f6a7b82
Revises: c03d4e5f6a71
Create Date: 2026-12-21

Additive operational-log enrichment: stable sequence numbers, product
instance/version identity, event/outcome fields, per-category hash-chain
columns, retention policies, verified-archive evidence, legal hold and the
store-and-forward output buffer. Existing rows are backfilled in id order;
their bytes are not rewritten beyond the new metadata/hash columns.
"""
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from alembic import op
import sqlalchemy as sa

from testorchestrator.config import BASE_DIR
from testorchestrator.logs import (CHAINED_CATEGORIES, CHAIN_START_EVENT_CODE,
                                   ZERO_HASH, chain_start_content,
                                   compute_record_hash, infer_event_code,
                                   infer_outcome, sha256_text)
from testorchestrator.release import load_release_metadata

revision = "d14e5f6a7b82"
down_revision = "c03d4e5f6a71"
branch_labels = None
depends_on = None

OPERATIONAL_CATEGORIES = ("system", "dispatch", "execution", "report",
                          "worker", "auth", "config", "storage", "audit-system")
POLICY_CATEGORIES = OPERATIONAL_CATEGORIES + ("audit-trail",)
SECURITY_CATEGORIES = {"auth", "config", "storage", "audit-system"}


def _add_operational_columns():
    with op.batch_alter_table("operational_logs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("sequence_no", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column(
            "instance_id", sa.String(length=64), nullable=False, server_default=""))
        batch_op.add_column(sa.Column(
            "product_version", sa.String(length=64), nullable=False, server_default=""))
        batch_op.add_column(sa.Column(
            "event_code", sa.String(length=96), nullable=False,
            server_default="operational.event"))
        batch_op.add_column(sa.Column(
            "outcome", sa.String(length=16), nullable=False, server_default="success"))
        batch_op.add_column(sa.Column("actor_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column(
            "message_truncated", sa.Boolean(), nullable=False,
            server_default=sa.false()))
        batch_op.add_column(sa.Column(
            "message_full_hash", sa.String(length=64), nullable=False,
            server_default=""))
        batch_op.add_column(sa.Column(
            "previous_hash", sa.String(length=64), nullable=False, server_default=""))
        batch_op.add_column(sa.Column(
            "record_hash", sa.String(length=64), nullable=False, server_default=""))
        batch_op.create_foreign_key(
            "fk_operational_logs_actor_user_id", "users",
            ["actor_user_id"], ["id"])
    if op.get_bind().dialect.name.startswith("postgres"):
        op.alter_column("operational_logs", "message",
                        type_=sa.String(length=4000),
                        existing_type=sa.String(length=512))
    for columns, unique in (
            (["sequence_no"], True), (["instance_id"], False),
            (["event_code"], False), (["outcome"], False),
            (["actor_user_id"], False), (["record_hash"], False),
            (["category"], False)):
        name = "ix_operational_logs_" + "_".join(columns)
        op.create_index(name, "operational_logs", columns, unique=unique)


def _create_state_tables():
    op.create_table(
        "operational_log_sequence_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("next_sequence", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "operational_log_retention_policies",
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=True),
        sa.Column("floor_days", sa.Integer(), nullable=False),
        sa.Column("reviewed", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_by_key", sa.String(length=64), nullable=False),
        sa.Column("review_reason", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("category"),
    )
    op.create_table(
        "operational_log_archives",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("format_version", sa.String(length=64), nullable=False),
        sa.Column("first_sequence", sa.Integer(), nullable=True),
        sa.Column("last_sequence", sa.Integer(), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("first_occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_chain_hash", sa.String(length=64), nullable=False),
        sa.Column("last_chain_hash", sa.String(length=64), nullable=False),
        sa.Column("data_path", sa.String(length=1024), nullable=False),
        sa.Column("manifest_path", sa.String(length=1024), nullable=False),
        sa.Column("data_sha256", sa.String(length=64), nullable=False),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("verification_error", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in (
            ("ix_operational_log_archives_created_at", ["created_at"]),
            ("ix_operational_log_archives_category", ["category"]),
            ("ix_operational_log_archives_first_sequence", ["first_sequence"]),
            ("ix_operational_log_archives_last_sequence", ["last_sequence"]),
            ("ix_operational_log_archives_status", ["status"])):
        op.create_index(name, "operational_log_archives", columns)
    op.create_table(
        "operational_log_legal_hold",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_by_key", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "operational_log_output_buffer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.String(length=96), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", name="uq_operational_log_output_event"),
    )
    for name, columns in (
            ("ix_operational_log_output_buffer_event_id", ["event_id"]),
            ("ix_operational_log_output_buffer_created_at", ["created_at"]),
            ("ix_operational_log_output_buffer_next_retry_at", ["next_retry_at"])):
        op.create_index(name, "operational_log_output_buffer", columns)
    op.create_table(
        "operational_log_output_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_sink", sa.String(length=32), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def _setting(connection, key: str):
    raw = connection.execute(sa.text(
        "SELECT value FROM settings WHERE key = :key"), {"key": key}).scalar()
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def _put_setting_if_absent(connection, key: str, value) -> None:
    exists = connection.execute(sa.text(
        "SELECT 1 FROM settings WHERE key = :key"), {"key": key}).scalar()
    if not exists:
        connection.execute(sa.text(
            "INSERT INTO settings (key, value) VALUES (:key, :value)"),
            {"key": key, "value": json.dumps(value)})


def _release_version() -> str:
    try:
        return str(load_release_metadata(BASE_DIR).get("version") or "dev")[:64]
    except Exception:
        return "dev"


def _row_namespace(row, sequence: int, instance_id: str, version: str):
    severity = row["severity"] or "info"
    category = row["category"] or "system"
    details = row["details"] or ""
    message = row["message"] or ""
    code = infer_event_code(category, severity, row["source"] or "portal",
                            details)
    return SimpleNamespace(
        sequence_no=sequence, occurred_at=row["occurred_at"],
        severity=severity, component=row["component"] or "",
        category=category, project_id=row["project_id"] or "",
        execution_id=row["execution_id"] or "",
        worker_id=row["worker_id"] or "",
        correlation_id=row["correlation_id"] or "",
        source=row["source"] or "portal", instance_id=instance_id,
        product_version=version, event_code=code,
        outcome=infer_outcome(severity, message), actor_user_id=None,
        message=message, message_truncated=False,
        message_full_hash=sha256_text(message), details=details,
        previous_hash="")


def _backfill_operational_rows(connection, instance_id: str) -> list:
    """Enrich pre-existing rows without fabricating chain membership.

    GX-MIG-02 treats operational rows like audit rows: pre-chain content is
    preserved and sealed by a new starting record. In particular the migration
    must not invent sequence numbers or hashes for rows emitted before those
    concepts existed; exports and the UI use their stable database id with a
    visible legacy marker instead.
    """
    rows = connection.execute(sa.text(
        "SELECT id, occurred_at, severity, component, category, project_id, "
        "execution_id, worker_id, correlation_id, source, message, details "
        "FROM operational_logs ORDER BY id")).mappings().all()
    version = _release_version()
    for row in rows:
        enriched = _row_namespace(row, None, instance_id, version)
        connection.execute(sa.text("""
            UPDATE operational_logs SET
                instance_id = :instance_id,
                product_version = :product_version,
                event_code = :event_code,
                outcome = :outcome,
                message_truncated = :message_truncated,
                message_full_hash = :message_full_hash,
                previous_hash = '',
                record_hash = ''
            WHERE id = :id
        """), {
            "instance_id": instance_id,
            "product_version": version, "event_code": enriched.event_code,
            "outcome": enriched.outcome, "message_truncated": False,
            "message_full_hash": enriched.message_full_hash,
            "id": row["id"]})
    return rows


def _insert_operational_chain_starts(connection, rows, instance_id: str) -> int:
    """Insert documented starts for every security chain and legacy critical chain.

    Security categories are chained whether or not an upgrade has legacy rows,
    so a fresh install and a post-upgrade empty category both receive their
    documented head here. Ordinary categories receive one at migration only
    when pre-chain critical entries make that critical-entry chain pre-existing;
    otherwise the runtime creates it before the first later critical entry.
    """
    version = _release_version()
    affected = {}
    for row in rows:
        category = row["category"] or "system"
        if category in CHAINED_CATEGORIES or (row["severity"] or "") == "critical":
            affected.setdefault(category, []).append(SimpleNamespace(**dict(row)))
    categories = sorted(set(CHAINED_CATEGORIES) | set(affected))
    sequence = 1
    inserted = 0
    when = datetime.now(timezone.utc)
    for category in categories:
        legacy_rows = affected.get(category, [])
        detail, details, legacy_hash = chain_start_content(
            category, legacy_rows,
            bootstrap_reason="migration-bootstrap")
        row = SimpleNamespace(
            sequence_no=sequence, occurred_at=when, severity="info",
            component="operational-log", category=category, project_id="",
            execution_id="", worker_id="", correlation_id="", source="system",
            instance_id=instance_id, product_version=version,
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
            "instance_id": instance_id, "product_version": version,
            "message_truncated": False,
            "message_full_hash": row.message_full_hash,
            "previous_hash": ZERO_HASH, "record_hash": record_hash,
        })
        sequence += 1
        inserted += 1
    return inserted


def _seed_retention_policies(connection, upgrade_existing: bool, legacy_days: int):
    now = datetime.now(timezone.utc)
    for category in POLICY_CATEGORIES:
        if category == "audit-trail":
            retention = None
            floor = 0
        elif upgrade_existing:
            retention = legacy_days
            floor = 365 if category in SECURITY_CATEGORIES else 30
        else:
            retention = 365
            floor = 365 if category in SECURITY_CATEGORIES else 30
        connection.execute(sa.text("""
            INSERT INTO operational_log_retention_policies (
                category, retention_days, floor_days, reviewed, updated_at,
                updated_by_user_id, updated_by_key, review_reason
            ) VALUES (
                :category, :retention_days, :floor_days, :reviewed, :updated_at,
                NULL, 'system', ''
            )
        """), {
            "category": category, "retention_days": retention,
            "floor_days": floor, "reviewed": not upgrade_existing,
            "updated_at": now})


def upgrade():
    _add_operational_columns()
    _create_state_tables()
    connection = op.get_bind()
    instance_id = str(uuid.uuid4().hex)
    _put_setting_if_absent(connection, "operational_log_instance_id", instance_id)
    _put_setting_if_absent(connection, "operational_log_archive_path", "")
    instance_id = str(_setting(connection, "operational_log_instance_id") or instance_id)
    rows = _backfill_operational_rows(connection, instance_id)
    chain_starts = _insert_operational_chain_starts(connection, rows, instance_id)
    connection.execute(sa.text(
        "INSERT INTO operational_log_sequence_state (id, next_sequence) "
        "VALUES (1, :next_sequence)"), {"next_sequence": chain_starts + 1})
    legacy_days = int(_setting(connection, "logs_retention_days") or 30)
    user_count = 0
    try:
        user_count = int(connection.execute(sa.text(
            "SELECT COUNT(*) FROM users")).scalar() or 0)
    except sa.exc.SQLAlchemyError:
        user_count = 0
    upgrade_existing = bool(rows or user_count or
                            _setting(connection, "logs_retention_days") is not None)
    _seed_retention_policies(connection, upgrade_existing, legacy_days)
    connection.execute(sa.text("""
        INSERT INTO operational_log_legal_hold (
            id, enabled, updated_at, updated_by_user_id, updated_by_key, reason
        ) VALUES (1, :enabled, :updated_at, NULL, 'system', '')
    """), {"enabled": False, "updated_at": datetime.now(timezone.utc)})
    connection.execute(sa.text("""
        INSERT INTO operational_log_output_state (
            id, last_success_at, last_success_sink, last_error, updated_at
        ) VALUES (1, NULL, '', '', :updated_at)
    """), {"updated_at": datetime.now(timezone.utc)})


def downgrade():
    op.drop_table("operational_log_output_state")
    op.drop_index("ix_operational_log_output_buffer_next_retry_at",
                  table_name="operational_log_output_buffer")
    op.drop_index("ix_operational_log_output_buffer_created_at",
                  table_name="operational_log_output_buffer")
    op.drop_index("ix_operational_log_output_buffer_event_id",
                  table_name="operational_log_output_buffer")
    op.drop_table("operational_log_output_buffer")
    op.drop_table("operational_log_legal_hold")
    for name in ("ix_operational_log_archives_status",
                 "ix_operational_log_archives_last_sequence",
                 "ix_operational_log_archives_first_sequence",
                 "ix_operational_log_archives_category",
                 "ix_operational_log_archives_created_at"):
        op.drop_index(name, table_name="operational_log_archives")
    op.drop_table("operational_log_archives")
    op.drop_table("operational_log_retention_policies")
    op.drop_table("operational_log_sequence_state")
    for name in ("ix_operational_logs_category", "ix_operational_logs_record_hash",
                 "ix_operational_logs_actor_user_id", "ix_operational_logs_outcome",
                 "ix_operational_logs_event_code", "ix_operational_logs_instance_id",
                 "ix_operational_logs_sequence_no"):
        op.drop_index(name, table_name="operational_logs")
    with op.batch_alter_table("operational_logs", schema=None) as batch_op:
        batch_op.drop_constraint("fk_operational_logs_actor_user_id",
                                 type_="foreignkey")
        for column in ("record_hash", "previous_hash", "message_full_hash",
                       "message_truncated", "actor_user_id", "outcome", "event_code",
                       "product_version", "instance_id", "sequence_no"):
            batch_op.drop_column(column)
