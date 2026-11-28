"""Expiring report share links.

Revision ID: e5f6a7b8c9d0
Revises: c5d6e7f8a9b0
Create Date: 2026-11-28 21:10:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "e5f6a7b8c9d0"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_share_links",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("definition_id", sa.String(length=32),
                  sa.ForeignKey("report_definitions.id"), nullable=False),
        sa.Column("owner_username", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("access_count", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("token_hash", name="uq_report_share_links_token_hash"),
    )
    op.create_index("ix_report_share_links_definition_id",
                    "report_share_links", ["definition_id"])
    op.create_index("ix_report_share_links_owner_username",
                    "report_share_links", ["owner_username"])


def downgrade():
    op.drop_index("ix_report_share_links_owner_username",
                  table_name="report_share_links")
    op.drop_index("ix_report_share_links_definition_id",
                  table_name="report_share_links")
    op.drop_table("report_share_links")
