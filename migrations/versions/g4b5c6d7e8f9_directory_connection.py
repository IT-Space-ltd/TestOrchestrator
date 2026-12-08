"""SSO directory/provisioning connection (2.8.0): sso_providers gains the
directory-connection columns — separate from the login connection. A
working OIDC login does NOT imply a searchable directory; discovery uses
its own protocol credentials (SCIM 2.0 bearer token in this slice).
Additive only.

Revision ID: g4b5c6d7e8f9
Revises: f3a4b5c6d7e8
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "g4b5c6d7e8f9"
down_revision = "f3a4b5c6d7e8"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sso_providers", sa.Column(
        "directory_type", sa.String(16), nullable=False, server_default=""))
    op.add_column("sso_providers", sa.Column(
        "directory_url", sa.String(512), nullable=False, server_default=""))
    op.add_column("sso_providers", sa.Column(
        "directory_secret_ref", sa.String(128), nullable=False, server_default=""))
    op.add_column("sso_providers", sa.Column(
        "directory_subject_attr", sa.String(64), nullable=False,
        server_default="externalId"))


def downgrade():
    op.drop_column("sso_providers", "directory_subject_attr")
    op.drop_column("sso_providers", "directory_secret_ref")
    op.drop_column("sso_providers", "directory_url")
    op.drop_column("sso_providers", "directory_type")
