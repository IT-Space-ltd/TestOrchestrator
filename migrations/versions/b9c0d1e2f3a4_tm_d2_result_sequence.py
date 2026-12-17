"""TM delta2 RES: execution ordering sequence and ingestion time

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-12-17

Additive only: adds immutable ingestion time and a strictly increasing
execution sequence, backfills both for existing rows, and creates the
portable one-row sequence counter. Existing rows are backfilled in the
closest recoverable recorded-time order using their historical executed_at
value, automated attempt number and id as tie-breaks. True pre-upgrade
ingestion times were never stored and cannot be reconstructed; this proxy
preserves the pre-upgrade latest-result tie order where that order was
represented by those fields. The migration itself does not otherwise reorder
existing rows, although RES convergence can change legacy screen-specific
platform aggregates that were inconsistent before the shared definition.
Future imported/intake results keep their source executed_at but are ordered
by their immutable ingestion time and sequence, as required by RES-04.
"""
import json

from alembic import op
import sqlalchemy as sa

revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None


def _columns(table):
    from sqlalchemy import inspect as _inspect
    return {row["name"] for row in _inspect(op.get_bind()).get_columns(table)}


def _indexes(table):
    from sqlalchemy import inspect as _inspect
    return {row["name"] for row in _inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    columns = _columns("tm_executions")
    if "recorded_at" not in columns:
        with op.batch_alter_table("tm_executions") as batch:
            batch.add_column(sa.Column(
                "recorded_at", sa.DateTime(), nullable=False,
                # SQLite rejects non-constant CURRENT_TIMESTAMP defaults in
                # ALTER TABLE ADD COLUMN. The constant is only a migration
                # fallback: every row is backfilled below and application
                # writes always supply utcnow through the model default.
                server_default="1970-01-01 00:00:00"))
    if "sequence" not in columns:
        with op.batch_alter_table("tm_executions") as batch:
            batch.add_column(sa.Column("sequence", sa.Integer(),
                                       nullable=False, server_default="0"))

    rows = bind.execute(sa.text(
        "SELECT id, executed_at, automation_json FROM tm_executions")).all()

    def time_key(value):
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value or "")

    def attempt_key(payload):
        try:
            data = json.loads(payload or "{}")
            if not isinstance(data, dict):
                return 0
            return int(data.get("attempt") or 0)
        except (TypeError, ValueError):
            return 0

    rows.sort(key=lambda row: (time_key(row[1]), attempt_key(row[2]), row[0]))
    for index, row in enumerate(rows, start=1):
        bind.execute(
            sa.text("UPDATE tm_executions SET sequence = :sequence, "
                    "recorded_at = executed_at WHERE id = :id"),
            {"sequence": index, "id": row[0]})

    existing_tables = set(sa.inspect(bind).get_table_names())
    if "tm_execution_sequence" not in existing_tables:
        op.create_table(
            "tm_execution_sequence",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("value", sa.Integer(), nullable=False,
                      server_default="0"),
        )
    highest = bind.execute(sa.text(
        "SELECT COALESCE(MAX(sequence), 0) FROM tm_executions")).scalar() or 0
    present = bind.execute(sa.text(
        "SELECT COUNT(*) FROM tm_execution_sequence WHERE id = 1")).scalar()
    if present:
        bind.execute(sa.text(
            "UPDATE tm_execution_sequence SET value = :value WHERE id = 1"),
            {"value": highest})
    else:
        bind.execute(sa.text(
            "INSERT INTO tm_execution_sequence (id, value) VALUES (1, :value)"),
            {"value": highest})

    indexes = _indexes("tm_executions")
    if "ux_tm_executions_sequence" not in indexes:
        op.create_index("ux_tm_executions_sequence", "tm_executions",
                        ["sequence"], unique=True)
    if "ix_tm_executions_recorded_at" not in indexes:
        op.create_index("ix_tm_executions_recorded_at", "tm_executions",
                        ["recorded_at"])


def downgrade() -> None:
    op.drop_index("ix_tm_executions_recorded_at", table_name="tm_executions")
    op.drop_index("ux_tm_executions_sequence", table_name="tm_executions")
    op.drop_table("tm_execution_sequence")
    with op.batch_alter_table("tm_executions") as batch:
        batch.drop_column("sequence")
        batch.drop_column("recorded_at")
