"""KRE organization-assigned online licensing

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-12-10

Additive only. Existing runtimes keep an empty organization ID,
preserving the pre-change KRE invocation exactly.
"""
from alembic import op
import sqlalchemy as sa

revision = "d3e4f5a6b7c8"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    cols = {c["name"] for c in
            _inspect(op.get_bind()).get_columns("runtime_connections")}
    if "license_org_id" not in cols:
        with op.batch_alter_table("runtime_connections") as batch:
            batch.add_column(sa.Column(
                "license_org_id", sa.String(32), nullable=False,
                server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("runtime_connections") as batch:
        batch.drop_column("license_org_id")
