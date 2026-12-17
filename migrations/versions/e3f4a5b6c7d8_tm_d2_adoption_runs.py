"""TM delta2 VER-25 durable adoption run records

Revision ID: e3f4a5b6c7d8
Revises: d1e2f3a4b5c6
Create Date: 2026-12-17

Additive only: introduces append-only adoption-run and adoption-run-entry
tables. The global audit event remains the operation marker, but its 256
character detail cannot reliably contain every changed entry in large plans;
the run identifier in that event now joins to a complete durable per-entry
list. Existing plans, entries, versions, executions and audits are unchanged.
"""
from alembic import op
import sqlalchemy as sa

revision = "e3f4a5b6c7d8"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tm_adoption_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        # Audit lifecycle references, deliberately not hard foreign keys.
        sa.Column("project_id", sa.String(32), nullable=False),
        sa.Column("plan_id", sa.String(32), nullable=False),
        sa.Column("plan_identifier", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("actor", sa.String(64), nullable=False, server_default=""),
        sa.Column("source", sa.String(16), nullable=False,
                  server_default="browser"),
        sa.Column("entry_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tm_adoption_runs_project_id", "tm_adoption_runs",
                    ["project_id"])
    op.create_index("ix_tm_adoption_runs_plan_id", "tm_adoption_runs",
                    ["plan_id"])
    op.create_index("ix_tm_adoption_runs_source", "tm_adoption_runs",
                    ["source"])
    op.create_index("ix_tm_adoption_runs_created_at", "tm_adoption_runs",
                    ["created_at"])

    op.create_table(
        "tm_adoption_run_entries",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("adoption_run_id", sa.String(32),
                  sa.ForeignKey("tm_adoption_runs.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False,
                  server_default="0"),
        # Audit lifecycle references, deliberately not hard foreign keys.
        sa.Column("plan_entry_id", sa.String(32), nullable=False),
        sa.Column("case_id", sa.String(32), nullable=False),
        sa.Column("case_identifier", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("from_version_id", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("from_version", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("to_version_id", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("to_version", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("comparison_url", sa.String(512), nullable=False,
                  server_default=""),
        sa.UniqueConstraint("adoption_run_id", "position",
                            name="uq_tm_adoption_run_entry_position"),
    )
    op.create_index("ix_tm_adoption_run_entries_adoption_run_id",
                    "tm_adoption_run_entries", ["adoption_run_id"])
    op.create_index("ix_tm_adoption_run_entries_plan_entry_id",
                    "tm_adoption_run_entries", ["plan_entry_id"])
    op.create_index("ix_tm_adoption_run_entries_case_id",
                    "tm_adoption_run_entries", ["case_id"])


def downgrade() -> None:
    op.drop_index("ix_tm_adoption_run_entries_case_id",
                  table_name="tm_adoption_run_entries")
    op.drop_index("ix_tm_adoption_run_entries_plan_entry_id",
                  table_name="tm_adoption_run_entries")
    op.drop_index("ix_tm_adoption_run_entries_adoption_run_id",
                  table_name="tm_adoption_run_entries")
    op.drop_table("tm_adoption_run_entries")
    op.drop_index("ix_tm_adoption_runs_created_at",
                  table_name="tm_adoption_runs")
    op.drop_index("ix_tm_adoption_runs_source", table_name="tm_adoption_runs")
    op.drop_index("ix_tm_adoption_runs_plan_id", table_name="tm_adoption_runs")
    op.drop_index("ix_tm_adoption_runs_project_id",
                  table_name="tm_adoption_runs")
    op.drop_table("tm_adoption_runs")
