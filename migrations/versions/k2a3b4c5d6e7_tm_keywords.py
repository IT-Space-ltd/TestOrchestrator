"""Test Management keywords (spec §7.5)

Revision ID: b7c8d9e0f1a2
Revises: a6b7c8d9e0f1
Create Date: 2026-12-15

Additive only: tm_keywords (per-project, unique names) and
tm_case_keywords (many-to-many assignment, KW-02).
"""
from alembic import op
import sqlalchemy as sa

revision = "k2a3b4c5d6e7"
down_revision = "a6b7c8d9e0f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_keywords" not in existing:
        op.create_table(
            "tm_keywords",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("description", sa.String(512), nullable=False,
                      server_default=""),
            sa.UniqueConstraint("project_id", "name",
                                name="uq_tm_keyword_project_name"),
        )
        op.create_index("ix_tm_keywords_project_id", "tm_keywords",
                        ["project_id"])
    if "tm_case_keywords" not in existing:
        op.create_table(
            "tm_case_keywords",
            sa.Column("keyword_id", sa.String(32),
                      sa.ForeignKey("tm_keywords.id"), primary_key=True),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), primary_key=True),
        )
        op.create_index("ix_tm_case_keywords_case_id", "tm_case_keywords",
                        ["case_id"])


def downgrade() -> None:
    op.drop_table("tm_case_keywords")
    op.drop_table("tm_keywords")
