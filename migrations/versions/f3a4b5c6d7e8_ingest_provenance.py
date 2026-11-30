"""CI ingestion (2.8.0): executions.provenance_json — the CI-neutral
provenance envelope (system/job/build_number/attempt/url/vcs/extra).
Additive only.

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "f3a4b5c6d7e8"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("executions", sa.Column(
        "provenance_json", sa.Text(), nullable=False, server_default=""))


def downgrade():
    op.drop_column("executions", "provenance_json")
