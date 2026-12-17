"""TM delta2 VER adoption: per-plan automatic adoption option

Revision ID: d1e2f3a4b5c6
Revises: c0d1e2f3a4b5
Create Date: 2026-12-18

Additive only: adds the per-plan VER-26 "adopt newer versions
automatically" switch with a false server default. Existing plans therefore
keep their pinned versions exactly as before until a user deliberately
enables the option or performs the preview-confirm adoption action. No
existing rows are rewritten. Closed-build freeze, earlier-result flags and
readiness re-test figures are application-level derivations over immutable
execution records and require no destructive data migration.
"""
from alembic import op
import sqlalchemy as sa

revision = "d1e2f3a4b5c6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    columns = {row["name"] for row in _inspect(op.get_bind()).get_columns(
        "tm_plans")}
    if "auto_adopt_newer_versions" not in columns:
        with op.batch_alter_table("tm_plans") as batch:
            batch.add_column(sa.Column(
                "auto_adopt_newer_versions", sa.Boolean(),
                nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("tm_plans") as batch:
        batch.drop_column("auto_adopt_newer_versions")
