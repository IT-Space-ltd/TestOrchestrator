"""TM copy engine core

Revision ID: c7d8e9f0a1b2
Revises: a1b2c3d4e5f7
Create Date: 2026-12-15

Additive only: introduces copy-run/report tables and nullable origin-reference
columns. Existing specification, requirement and plan rows keep NULL origins,
which correctly means native rather than copied content.
"""
from alembic import op
import sqlalchemy as sa

revision = "c7d8e9f0a1b2"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


def _origin_columns(table):
    fk_name = f"fk_{table}_origin_copy_run"
    with op.batch_alter_table(table) as batch:
        batch.add_column(sa.Column("origin_project_code", sa.String(16),
                                   nullable=True))
        batch.add_column(sa.Column("origin_identifier", sa.String(64),
                                   nullable=True))
        batch.add_column(sa.Column("origin_version", sa.Integer(),
                                   nullable=True))
        batch.add_column(sa.Column("origin_copied_at",
                                   sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("origin_copied_by", sa.String(64),
                                   nullable=True))
        batch.add_column(sa.Column("origin_copy_run_id", sa.String(32),
                                   nullable=True))
        batch.create_foreign_key(fk_name, "tm_copy_runs",
                                 ["origin_copy_run_id"], ["id"])
        batch.create_index(f"ix_{table}_origin_copy_run_id",
                           ["origin_copy_run_id"])
        batch.create_index(f"ix_{table}_origin_lookup",
                           ["origin_project_code", "origin_identifier"])


def upgrade() -> None:
    op.create_table(
        "tm_copy_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("source_project_id", sa.String(32),
                  sa.ForeignKey("tm_projects.id"), nullable=False),
        sa.Column("target_project_id", sa.String(32),
                  sa.ForeignKey("tm_projects.id"), nullable=False),
        sa.Column("content_mode", sa.String(32), nullable=False,
                  server_default="specification"),
        sa.Column("options_json", sa.Text(), nullable=False,
                  server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="queued"),
        sa.Column("counts_json", sa.Text(), nullable=False,
                  server_default="{}"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tm_copy_runs_source_project_id", "tm_copy_runs",
                    ["source_project_id"])
    op.create_index("ix_tm_copy_runs_target_project_id", "tm_copy_runs",
                    ["target_project_id"])
    op.create_index("ix_tm_copy_runs_created_by_id", "tm_copy_runs",
                    ["created_by_id"])

    op.create_table(
        "tm_copy_items",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("copy_run_id", sa.String(32),
                  sa.ForeignKey("tm_copy_runs.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("object_type", sa.String(32), nullable=False),
        sa.Column("source_identifier", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("source_object_id", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("new_identifier", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("new_object_id", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint(
            "outcome IN ('copied', 'reused', 'skipped', 'dropped')",
            name="ck_tm_copy_item_outcome"),
    )
    op.create_index("ix_tm_copy_items_copy_run_id", "tm_copy_items",
                    ["copy_run_id"])
    op.create_index("ix_tm_copy_items_object_type", "tm_copy_items",
                    ["object_type"])
    op.create_index("ix_tm_copy_items_outcome", "tm_copy_items", ["outcome"])

    for table in ("tm_suites", "tm_test_cases", "tm_plans",
                  "tm_requirement_specifications", "tm_requirements"):
        _origin_columns(table)


def downgrade() -> None:
    for table in ("tm_requirements", "tm_requirement_specifications",
                  "tm_plans", "tm_test_cases", "tm_suites"):
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_origin_lookup")
            batch.drop_index(f"ix_{table}_origin_copy_run_id")
            batch.drop_constraint(f"fk_{table}_origin_copy_run",
                                  type_="foreignkey")
            for column in ("origin_copy_run_id", "origin_copied_by",
                           "origin_copied_at", "origin_version",
                           "origin_identifier", "origin_project_code"):
                batch.drop_column(column)
    op.drop_table("tm_copy_items")
    op.drop_table("tm_copy_runs")
