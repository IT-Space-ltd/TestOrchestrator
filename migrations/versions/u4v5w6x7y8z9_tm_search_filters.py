"""TM search filter presets (SRC-03)

Revision ID: u4v5w6x7y8z9
Revises: t2u3v4w5x6y7
Create Date: 2026-12-16

Additive only: introduces personal and project-shared saved advanced
case-search filters. No existing rows or tables are rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "u4v5w6x7y8z9"
down_revision = "t2u3v4w5x6y7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_search_filters" not in existing:
        op.create_table(
            "tm_search_filters",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("user_id", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=True),
            sa.Column("shared", sa.Boolean(), nullable=False,
                      server_default="0"),
            sa.Column("criteria_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
        )
        op.create_index("ix_tm_search_filters_user_id",
                        "tm_search_filters", ["user_id"])
        op.create_index("ix_tm_search_filters_project_id",
                        "tm_search_filters", ["project_id"])


def downgrade() -> None:
    op.drop_table("tm_search_filters")
