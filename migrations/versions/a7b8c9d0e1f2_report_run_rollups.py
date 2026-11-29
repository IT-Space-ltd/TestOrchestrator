"""Per-logical-run rollup rows for report performance.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-11-29 02:10:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_run_rollups",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("head_id", sa.String(32), nullable=False),
        sa.Column("project_id", sa.String(32), nullable=False),
        sa.Column("framework", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("final_execution_id", sa.String(32), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False, server_default="none"),
        sa.Column("duration_s", sa.Float(), nullable=True),
        sa.Column("case_passed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("case_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("case_error", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("case_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_report_run_rollups_head_id", "report_run_rollups",
                    ["head_id"], unique=True)
    op.create_index("ix_report_run_rollups_project_finished",
                    "report_run_rollups", ["project_id", "finished_at"])
    op.create_index("ix_report_run_rollups_framework", "report_run_rollups",
                    ["framework"])


def downgrade():
    op.drop_index("ix_report_run_rollups_framework",
                  table_name="report_run_rollups")
    op.drop_index("ix_report_run_rollups_project_finished",
                  table_name="report_run_rollups")
    op.drop_index("ix_report_run_rollups_head_id",
                  table_name="report_run_rollups")
    op.drop_table("report_run_rollups")
