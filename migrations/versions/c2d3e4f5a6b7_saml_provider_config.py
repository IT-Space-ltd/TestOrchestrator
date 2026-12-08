"""SAML (2.8.0 S4): sso_providers SAML connection configuration

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-12-03

Additive only. The IdP signing certificate is PUBLIC key material —
inline storage is correct for non-secret configuration; no secret_ref
needed for it (unlike client credentials).
"""
from alembic import op
import sqlalchemy as sa

revision = "c2d3e4f5a6b7"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("sso_providers") as batch:
        batch.add_column(sa.Column("saml_idp_sso_url", sa.String(512),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("saml_idp_cert_pem", sa.Text(),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("saml_sp_entity_id", sa.String(512),
                                   nullable=False, server_default=""))


def downgrade():
    with op.batch_alter_table("sso_providers") as batch:
        batch.drop_column("saml_sp_entity_id")
        batch.drop_column("saml_idp_cert_pem")
        batch.drop_column("saml_idp_sso_url")
