"""TM REST API user tokens

Revision ID: o7p8q9r0s1t2
Revises: n6o7p8q9r0s1
Create Date: 2026-12-16

Additive only: creates the Test Management self-service API token table.
No existing token or module data is changed; TM API access remains disabled
per user until that user creates an unexpired token after upgrade.
"""
from alembic import op
import sqlalchemy as sa

revision = "o7p8q9r0s1t2"
down_revision = "n6o7p8q9r0s1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    bind = op.get_bind()
    if "tm_api_tokens" in set(_inspect(bind).get_table_names()):
        return
    op.create_table(
        "tm_api_tokens",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"),
                  nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("read_only", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_tm_api_tokens_hash"),
    )
    op.create_index("ix_tm_api_tokens_user_id", "tm_api_tokens", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_tm_api_tokens_user_id", table_name="tm_api_tokens")
    op.drop_table("tm_api_tokens")
