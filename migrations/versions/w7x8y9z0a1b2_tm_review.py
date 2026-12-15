"""Test Management review workflow (spec §7.3.4)

Revision ID: w7x8y9z0a1b2
Revises: v1w2x3y4z5a6
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "w7x8y9z0a1b2"
down_revision = "v1w2x3y4z5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_module_settings" not in existing:
        op.create_table(
            "tm_module_settings",
            sa.Column("key", sa.String(64), primary_key=True),
            sa.Column("value", sa.Text, nullable=False,
                      server_default=""),
        )
    if "tm_review_comments" not in existing:
        op.create_table(
            "tm_review_comments",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("version_id", sa.String(32),
                      sa.ForeignKey("tm_test_case_versions.id"),
                      nullable=False),
            sa.Column("author", sa.String(64), nullable=False),
            sa.Column("text", sa.Text, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
        )
        op.create_index("ix_tm_review_comments_case_id",
                        "tm_review_comments", ["case_id"])


def downgrade() -> None:
    op.drop_table("tm_review_comments")
    op.drop_table("tm_module_settings")
