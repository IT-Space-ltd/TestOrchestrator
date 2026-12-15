"""Test Management platforms, plans, plan entries and builds (spec §7.7–7.9)

Revision ID: m3n4o5p6q7r8
Revises: k2a3b4c5d6e7
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "m3n4o5p6q7r8"
down_revision = "k2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_platforms" not in existing:
        op.create_table(
            "tm_platforms",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("description", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("active", sa.Boolean, nullable=False,
                      server_default=sa.text("1")),
            sa.UniqueConstraint("project_id", "name",
                                name="uq_tm_platform_project_name"),
        )
        op.create_index("ix_tm_platforms_project_id", "tm_platforms",
                        ["project_id"])
    if "tm_plans" not in existing:
        op.create_table(
            "tm_plans",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("identifier", sa.String(32), nullable=False,
                      unique=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text, nullable=False,
                      server_default=""),
            sa.Column("status", sa.Enum("draft", "active", "completed",
                                        "archived", name="tmplanstatus"),
                      nullable=False, server_default="draft"),
            sa.Column("planned_start", sa.String(10), nullable=False,
                      server_default=""),
            sa.Column("planned_end", sa.String(10), nullable=False,
                      server_default=""),
            sa.Column("owner", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_by", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=False),
        )
        op.create_index("ix_tm_plans_project_id", "tm_plans",
                        ["project_id"])
    if "tm_plan_platforms" not in existing:
        op.create_table(
            "tm_plan_platforms",
            sa.Column("plan_id", sa.String(32),
                      sa.ForeignKey("tm_plans.id"), primary_key=True),
            sa.Column("platform_id", sa.String(32),
                      sa.ForeignKey("tm_platforms.id"), primary_key=True),
        )
        op.create_index("ix_tm_plan_platforms_platform_id",
                        "tm_plan_platforms", ["platform_id"])
    if "tm_plan_entries" not in existing:
        op.create_table(
            "tm_plan_entries",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("plan_id", sa.String(32),
                      sa.ForeignKey("tm_plans.id"), nullable=False),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("pinned_version_id", sa.String(32),
                      sa.ForeignKey("tm_test_case_versions.id"),
                      nullable=False),
            sa.Column("position", sa.Integer, nullable=False,
                      server_default="0"),
            sa.Column("urgency", sa.String(16), nullable=False,
                      server_default=""),
            sa.Column("detached", sa.Boolean, nullable=False,
                      server_default=sa.text("0")),
            sa.UniqueConstraint("plan_id", "case_id",
                                name="uq_tm_plan_entry_case"),
        )
        op.create_index("ix_tm_plan_entries_plan_id", "tm_plan_entries",
                        ["plan_id"])
        op.create_index("ix_tm_plan_entries_case_id", "tm_plan_entries",
                        ["case_id"])
    if "tm_builds" not in existing:
        op.create_table(
            "tm_builds",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("plan_id", sa.String(32),
                      sa.ForeignKey("tm_plans.id"), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text, nullable=False,
                      server_default=""),
            sa.Column("release_date", sa.String(10), nullable=False,
                      server_default=""),
            sa.Column("state", sa.Enum("open", "closed",
                                       name="tmbuildstate"),
                      nullable=False, server_default="open"),
            sa.Column("product_version", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("carry_forward", sa.Boolean, nullable=False,
                      server_default=sa.text("0")),
            sa.Column("created_by", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=False),
            sa.UniqueConstraint("plan_id", "name",
                                name="uq_tm_build_plan_name"),
        )
        op.create_index("ix_tm_builds_plan_id", "tm_builds", ["plan_id"])


def downgrade() -> None:
    op.drop_table("tm_builds")
    op.drop_table("tm_plan_entries")
    op.drop_table("tm_plan_platforms")
    op.drop_table("tm_plans")
    op.drop_table("tm_platforms")
