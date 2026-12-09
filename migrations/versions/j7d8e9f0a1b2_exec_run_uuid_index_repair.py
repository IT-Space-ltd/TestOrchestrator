"""repair uq_exec_project_run_uuid partial-index predicate on PostgreSQL

Revision ID: j7d8e9f0a1b2
Revises: i6c7d8e9f0a1
Create Date: 2026-12-02

q7r8s9t0u1v2 originally created uq_exec_project_run_uuid with only
sqlite_where; the file was later corrected to add postgresql_where, but
alembic never re-runs a revision — every PostgreSQL database migrated
before the correction carries a UNIQUE index with no predicate, so PG
enforces uniqueness over empty-string run_uuids and a second CI ingestion
in one project violates it. This revision drops and recreates the index
with the correct predicate. Idempotent on PG (drop-then-create reaches
the same state whether the old index was defective or correct) and a
harmless no-op-equivalent on sqlite, where the predicate already existed.
"""
import sqlalchemy as sa
from alembic import op

RUN_UUID_NOT_EMPTY_SQL = "run_uuid != ''"

revision = "j7d8e9f0a1b2"
down_revision = "i6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index("uq_exec_project_run_uuid", "executions")
    op.create_index(
        "uq_exec_project_run_uuid", "executions",
        ["project_id", "run_uuid"], unique=True,
        sqlite_where=sa.text(RUN_UUID_NOT_EMPTY_SQL),
        postgresql_where=sa.text(RUN_UUID_NOT_EMPTY_SQL))


def downgrade():
    op.drop_index("uq_exec_project_run_uuid", "executions")
    op.create_index(
        "uq_exec_project_run_uuid", "executions",
        ["project_id", "run_uuid"], unique=True,
        sqlite_where=sa.text(RUN_UUID_NOT_EMPTY_SQL),
        postgresql_where=sa.text(RUN_UUID_NOT_EMPTY_SQL))
