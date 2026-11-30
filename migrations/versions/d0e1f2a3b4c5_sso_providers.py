"""SSO (2.8.0): sso_providers configuration table

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-11-30

Additive only. Secrets never inline — secret_ref names the encrypted
secret-store entry.
"""
from alembic import op
import sqlalchemy as sa

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sso_providers",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("type", sa.String(8), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False,
                  server_default=sa.false()),
        sa.Column("issuer", sa.String(512), nullable=False,
                  server_default=""),
        sa.Column("client_id", sa.String(256), nullable=False,
                  server_default=""),
        sa.Column("secret_ref", sa.String(128), nullable=False,
                  server_default=""),
        sa.Column("preset", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("mapping_json", sa.Text, nullable=False,
                  server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("type IN ('oidc','ldap','saml')",
                           name="ck_sso_providers_type"),
    )


def downgrade():
    op.drop_table("sso_providers")
