"""TM delta2 BSL: immutable baselines and storage migration inclusion

Revision ID: f0a1b2c3d4e6
Revises: e9f0a1b2c3d5
Create Date: 2026-12-18

Additive only: baseline metadata/version-membership tables, the per-project
automatic-baseline switch, and a storage migration inclusion flag. No existing
rows are rewritten and all new booleans default off.
"""
from alembic import op
import sqlalchemy as sa

revision = "f0a1b2c3d4e6"
down_revision = "e9f0a1b2c3d5"
branch_labels = None
depends_on = None


def _columns(table):
    from sqlalchemy import inspect as _inspect
    return {row["name"] for row in _inspect(op.get_bind()).get_columns(table)}


def _create_baselines(existing):
    if "tm_baselines" in existing:
        return
    op.create_table(
        "tm_baselines",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("tm_projects.id"),
                  nullable=False),
        sa.Column("plan_id", sa.String(32), sa.ForeignKey("tm_plans.id"),
                  nullable=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("creator", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("automatic", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column("auto_trigger", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("storage_mode", sa.String(16), nullable=False,
                  server_default="database"),
        sa.Column("storage_destination", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("storage_path", sa.String(512), nullable=False,
                  server_default=""),
        sa.Column("payload_blob", sa.LargeBinary(), nullable=True),
        sa.Column("payload_format", sa.String(32), nullable=False,
                  server_default="gzip-json-v1"),
        sa.Column("checksum_sha256", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("size_bytes", sa.Integer(), nullable=False,
                  server_default="0"),
    )
    op.create_index("ix_tm_baselines_project_id", "tm_baselines",
                    ["project_id"])
    op.create_index("ix_tm_baselines_plan_id", "tm_baselines", ["plan_id"])
    op.create_index("ix_tm_baselines_kind", "tm_baselines", ["kind"])


def _create_baseline_versions(existing):
    if "tm_baseline_versions" in existing:
        return
    op.create_table(
        "tm_baseline_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("baseline_id", sa.String(32),
                  sa.ForeignKey("tm_baselines.id"), nullable=False),
        sa.Column("object_type", sa.String(32), nullable=False),
        sa.Column("object_id", sa.String(32), nullable=False),
        sa.Column("object_identifier", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("object_number", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.UniqueConstraint("baseline_id", "object_type", "object_id",
                            name="uq_tm_baseline_version_object"),
    )
    op.create_index("ix_tm_baseline_versions_baseline_id",
                    "tm_baseline_versions", ["baseline_id"])
    op.create_index("ix_tm_baseline_versions_object",
                    "tm_baseline_versions", ["object_type", "object_id"])


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    inspector = _inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    _create_baselines(existing)
    _create_baseline_versions(existing)

    project_columns = _columns("tm_projects")
    if "opt_auto_baselines" not in project_columns:
        with op.batch_alter_table("tm_projects") as batch:
            batch.add_column(sa.Column(
                "opt_auto_baselines", sa.Boolean(), nullable=False,
                server_default=sa.false()))

    migration_columns = _columns("tm_storage_migrations")
    if "include_baselines" not in migration_columns:
        with op.batch_alter_table("tm_storage_migrations") as batch:
            batch.add_column(sa.Column(
                "include_baselines", sa.Boolean(), nullable=False,
                server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("tm_storage_migrations") as batch:
        batch.drop_column("include_baselines")
    with op.batch_alter_table("tm_projects") as batch:
        batch.drop_column("opt_auto_baselines")
    op.drop_table("tm_baseline_versions")
    op.drop_table("tm_baselines")
