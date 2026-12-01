"""ci integrations — project-scoped CI connections

Revision ID: i6c7d8e9f0a1
Revises: h5c6d7e8f9a0
Create Date: 2026-05-25

Project → Settings → CI Integrations: named, project-bound ingestion
connections for the eight supported CI systems. Each integration owns
exactly one ingest-scope API token locked to the integration's project;
revoking/deleting the integration revokes the credential. The token
value is never stored — only its SHA-256 inside api_tokens.
"""
import sqlalchemy as sa
from alembic import op

revision = "i6c7d8e9f0a1"
down_revision = "h5c6d7e8f9a0"
branch_labels = None
depends_on = None

SYSTEMS = ("jenkins", "azure-devops", "github-actions", "gitlab-ci",
           "circleci", "teamcity", "bitbucket-pipelines", "harness")


def upgrade():
    op.create_table(
        "ci_integrations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), nullable=False, index=True),
        sa.Column("system", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("token_id", sa.String(32), nullable=False),
        sa.Column("target_suite_id", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_receipt_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("last_job", sa.String(256), nullable=False,
                  server_default=""),
        sa.Column("last_build", sa.String(128), nullable=False,
                  server_default=""),
        sa.Column("last_verdict", sa.String(32), nullable=False,
                  server_default=""),
        sa.UniqueConstraint("project_id", "system", "name",
                            name="uq_ci_integration_name"),
    )


def downgrade():
    op.drop_table("ci_integrations")
