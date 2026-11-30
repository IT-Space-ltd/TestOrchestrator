"""Product-defined collections (2.8.0 slice 1)

Revision ID: a1b2c3d4e5f6
Revises: z8a9b0c1d2e3
Create Date: 2026-11-30

Additive only — no existing table or column is reinterpreted, so
existing suites/plans/schedules/reports are untouched. Downgrade drops
the two new tables; collections created post-upgrade are lost on
downgrade (documented in the manual, same honesty pattern as report
definitions).
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "z8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "collections",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32),
                  sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("run_mode", sa.String(16), nullable=False,
                  server_default="sequential"),
        sa.Column("content_hash", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
    )
    op.create_table(
        "collection_entries",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("collection_id", sa.String(32),
                  sa.ForeignKey("collections.id"), nullable=False),
        sa.Column("order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("suite_id", sa.String(32),
                  sa.ForeignKey("suites.id"), nullable=True),
        sa.Column("repo_item_id", sa.String(32),
                  sa.ForeignKey("discovered_items.id"), nullable=True),
        sa.Column("config_json", sa.Text, nullable=False,
                  server_default="{}"),
        sa.Column("enabled", sa.Boolean, nullable=False,
                  server_default=sa.true()),
        sa.CheckConstraint(
            "(suite_id IS NOT NULL AND repo_item_id IS NULL) OR "
            "(suite_id IS NULL AND repo_item_id IS NOT NULL)",
            name="ck_collection_entries_exactly_one_target"),
    )


def downgrade():
    op.drop_table("collection_entries")
    op.drop_table("collections")
