"""SSO foundation (2.8.0): external_identities linkage table

Revision ID: b2c3d4e5f6a7
Revises: z8a9b0c1d2e3
Create Date: 2026-11-30

Additive only. UNIQUE(issuer, subject) is the account-linkage key —
never email. Downgrade drops the table; SSO-linked accounts revert to
local-only (their local rows are untouched).
"""
from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f6a7"
down_revision = "z8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "external_identities",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"),
                  nullable=False),
        sa.Column("issuer", sa.String(512), nullable=False),
        sa.Column("subject", sa.String(512), nullable=False),
        sa.Column("email", sa.String(256), nullable=False, server_default=""),
        sa.Column("display_name", sa.String(256), nullable=False,
                  server_default=""),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("issuer", "subject",
                            name="uq_external_identities_issuer_subject"),
    )


def downgrade():
    op.drop_table("external_identities")
