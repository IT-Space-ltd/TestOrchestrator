"""TM report filter presets (REP-22/REP-34)

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
Create Date: 2026-12-16

Additive only: introduces project-scoped named report filter presets.
No existing rows or tables are rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "f0a1b2c3d4e5"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_report_filters" not in existing:
        op.create_table(
            "tm_report_filters",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("report_kind", sa.String(64), nullable=False,
                      server_default="query_metrics"),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("filters_json", sa.Text(), nullable=False,
                      server_default="{}") ,
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("project_id", "report_kind", "name",
                                name="uq_tm_report_filter_project_kind_name"),
        )
        op.create_index("ix_tm_report_filters_project_id",
                        "tm_report_filters", ["project_id"])


def downgrade() -> None:
    op.drop_table("tm_report_filters")
