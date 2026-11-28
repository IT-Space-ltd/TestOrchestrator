"""Scheduled report generation.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-28 21:45:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_schedules",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("definition_id", sa.String(32), sa.ForeignKey("report_definitions.id"), nullable=False),
        sa.Column("owner_username", sa.String(64), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("format", sa.String(8), nullable=False, server_default="csv"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_report_schedules_definition_id", "report_schedules", ["definition_id"])
    op.create_index("ix_report_schedules_owner_username", "report_schedules", ["owner_username"])
    op.create_index("ix_report_schedules_next_run_at", "report_schedules", ["next_run_at"])
    op.create_table(
        "report_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("schedule_id", sa.String(32), sa.ForeignKey("report_schedules.id"), nullable=False),
        sa.Column("definition_id", sa.String(32), nullable=False),
        sa.Column("owner_username", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="running"),
        sa.Column("file_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_report_runs_schedule_id", "report_runs", ["schedule_id"])
    op.create_index("ix_report_runs_definition_id", "report_runs", ["definition_id"])
    op.create_index("ix_report_runs_owner_username", "report_runs", ["owner_username"])


def downgrade():
    for name, table in (("ix_report_runs_owner_username", "report_runs"),
                        ("ix_report_runs_definition_id", "report_runs"),
                        ("ix_report_runs_schedule_id", "report_runs")):
        op.drop_index(name, table_name=table)
    op.drop_table("report_runs")
    for name, table in (("ix_report_schedules_next_run_at", "report_schedules"),
                        ("ix_report_schedules_owner_username", "report_schedules"),
                        ("ix_report_schedules_definition_id", "report_schedules")):
        op.drop_index(name, table_name=table)
    op.drop_table("report_schedules")
