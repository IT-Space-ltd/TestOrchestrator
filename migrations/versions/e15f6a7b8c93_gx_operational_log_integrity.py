"""Delta-3 operational-log chain seals and verification reports

Revision ID: e15f6a7b8c93
Revises: d14e5f6a7b82
Create Date: 2026-12-21

Additive integrity evidence schema for the per-category operational-log
chains. Seal and terminal verification-report rows are immutable database
evidence; SQLite/PostgreSQL triggers reject UPDATE and DELETE. Operational
log rows themselves remain removable only through the verified archive
procedure implemented by the retention engine.
"""
from alembic import op
import sqlalchemy as sa

revision = "e15f6a7b8c93"
down_revision = "d14e5f6a7b82"
branch_labels = None
depends_on = None


def _create_tables():
    op.create_table(
        "operational_log_seals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("seal_type", sa.String(length=16), nullable=False),
        sa.Column("first_sequence", sa.Integer(), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.Column("last_hash", sa.String(length=64), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("sealed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("external_status", sa.String(length=32), nullable=False),
        sa.Column("external_reference", sa.String(length=512), nullable=False,
                  server_default=""),
        sa.Column("external_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("seal_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_by_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("seal_hash", name="uq_operational_log_seals_hash"),
    )
    for name, columns in (
            ("ix_operational_log_seals_category", ["category"]),
            ("ix_operational_log_seals_seal_type", ["seal_type"]),
            ("ix_operational_log_seals_last_sequence", ["last_sequence"]),
            ("ix_operational_log_seals_seal_hash", ["seal_hash"]),
            ("ix_operational_log_seals_created_by_user_id", ["created_by_user_id"])):
        op.create_index(name, "operational_log_seals", columns)

    op.create_table(
        "operational_log_integrity_runs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("trigger_source", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("first_failing_sequence", sa.Integer(), nullable=True),
        sa.Column("failure_nature", sa.String(length=32), nullable=False,
                  server_default=""),
        sa.Column("failure_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("checked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sequence", sa.Integer(), nullable=True),
        sa.Column("last_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("seal_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("external_status", sa.String(length=32), nullable=False,
                  server_default="not_configured"),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_by_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in (
            ("ix_operational_log_integrity_runs_trigger_source", ["trigger_source"]),
            ("ix_operational_log_integrity_runs_status", ["status"]),
            ("ix_operational_log_integrity_runs_first_failing_sequence",
             ["first_failing_sequence"])):
        op.create_index(name, "operational_log_integrity_runs", columns)


def _sqlite_barriers():
    for table in ("operational_log_seals", "operational_log_integrity_runs"):
        for operation in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{operation.lower()} "
                f"BEFORE {operation} ON {table} FOR EACH ROW BEGIN "
                "SELECT RAISE(ABORT, 'operational log integrity records are immutable'); "
                "END")


def _postgres_barriers():
    op.execute("""
CREATE OR REPLACE FUNCTION operational_log_reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'operational log integrity records are immutable';
END;
$$ LANGUAGE plpgsql
""")
    for table in ("operational_log_seals", "operational_log_integrity_runs"):
        op.execute(
            f"CREATE TRIGGER {table}_barrier BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION operational_log_reject_mutation()")
        op.execute(f"REVOKE UPDATE, DELETE ON {table} FROM PUBLIC")


def upgrade():
    _create_tables()
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        _sqlite_barriers()
    elif dialect.startswith("postgres"):
        _postgres_barriers()


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for table in ("operational_log_seals", "operational_log_integrity_runs"):
            for operation in ("update", "delete"):
                op.execute(f"DROP TRIGGER IF EXISTS {table}_no_{operation}")
    elif dialect.startswith("postgres"):
        for table in ("operational_log_seals", "operational_log_integrity_runs"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_barrier ON {table}")
        op.execute("DROP FUNCTION IF EXISTS operational_log_reject_mutation()")
    for name in ("ix_operational_log_integrity_runs_first_failing_sequence",
                 "ix_operational_log_integrity_runs_status",
                 "ix_operational_log_integrity_runs_trigger_source"):
        op.drop_index(name, table_name="operational_log_integrity_runs")
    op.drop_table("operational_log_integrity_runs")
    for name in ("ix_operational_log_seals_created_by_user_id",
                 "ix_operational_log_seals_seal_hash",
                 "ix_operational_log_seals_last_sequence",
                 "ix_operational_log_seals_seal_type",
                 "ix_operational_log_seals_category"):
        op.drop_index(name, table_name="operational_log_seals")
    op.drop_table("operational_log_seals")
