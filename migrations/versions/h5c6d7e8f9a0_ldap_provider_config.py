"""SSO LDAP provider configuration (2.8.0): connection fields for the
implemented LDAP client — server URL, base DN, service bind DN, username
attribute, starttls preference. The bind password stays in the secret
store (secret_ref); nothing secret is ever stored inline.

Revision ID: h5c6d7e8f9a0
Revises: g4b5c6d7e8f9
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "h5c6d7e8f9a0"
down_revision = "g4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sso_providers", sa.Column(
        "ldap_server_url", sa.String(512), nullable=False, server_default=""))
    op.add_column("sso_providers", sa.Column(
        "ldap_base_dn", sa.String(512), nullable=False, server_default=""))
    op.add_column("sso_providers", sa.Column(
        "ldap_bind_dn", sa.String(512), nullable=False, server_default=""))
    op.add_column("sso_providers", sa.Column(
        "ldap_user_attr", sa.String(64), nullable=False,
        server_default="sAMAccountName"))
    op.add_column("sso_providers", sa.Column(
        "ldap_starttls", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("sso_providers", "ldap_starttls")
    op.drop_column("sso_providers", "ldap_user_attr")
    op.drop_column("sso_providers", "ldap_bind_dn")
    op.drop_column("sso_providers", "ldap_base_dn")
    op.drop_column("sso_providers", "ldap_server_url")
