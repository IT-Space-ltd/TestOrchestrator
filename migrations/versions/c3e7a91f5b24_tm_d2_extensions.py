"""TM delta2 PLG: extension lifecycle registry

Revision ID: c3e7a91f5b24
Revises: e18fb0597f3c
Create Date: 2026-12-18

Additive only: one extension metadata/health table. Extension code is not
stored in the database; rows record administrator enablement intent,
compatibility, fault count and audit-visible state for server-installed
Python packages. No existing rows or tables are altered.
"""
from alembic import op
import sqlalchemy as sa

revision = "c3e7a91f5b24"
down_revision = "e18fb0597f3c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_extensions" in existing:
        return
    op.create_table(
        "tm_extensions",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("distribution_name", sa.String(160), nullable=False,
                  server_default=""),
        sa.Column("display_name", sa.String(160), nullable=False,
                  server_default=""),
        sa.Column("version", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("author", sa.String(255), nullable=False,
                  server_default=""),
        sa.Column("compatible_versions", sa.String(255), nullable=False,
                  server_default=""),
        sa.Column("capabilities_json", sa.Text(), nullable=False,
                  server_default="[]"),
        sa.Column("settings_schema_json", sa.Text(), nullable=False,
                  server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False,
                  server_default=sa.true()),
        sa.Column("state", sa.String(32), nullable=False,
                  server_default="disabled"),
        sa.Column("incompatibility_reason", sa.String(512), nullable=False,
                  server_default=""),
        sa.Column("last_error", sa.String(1024), nullable=False,
                  server_default=""),
        sa.Column("failure_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("signature_state", sa.String(64), nullable=False,
                  server_default="unsigned"),
        sa.Column("installed", sa.Boolean(), nullable=False,
                  server_default=sa.true()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tm_extensions_state", "tm_extensions", ["state"])
    op.create_index("ix_tm_extensions_installed", "tm_extensions",
                    ["installed"])


def downgrade() -> None:
    op.drop_table("tm_extensions")
