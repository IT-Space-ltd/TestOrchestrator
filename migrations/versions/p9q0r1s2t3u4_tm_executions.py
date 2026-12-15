"""Test Management manual executions (spec §7.10)

Revision ID: p9q0r1s2t3u4
Revises: m3n4o5p6q7r8
Create Date: 2026-12-16

Additive only: tm_executions + tm_execution_steps.
"""
from alembic import op
import sqlalchemy as sa

revision = "p9q0r1s2t3u4"
down_revision = "m3n4o5p6q7r8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_executions" not in existing:
        op.create_table(
            "tm_executions",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("plan_id", sa.String(32),
                      sa.ForeignKey("tm_plans.id"), nullable=False),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("build_id", sa.String(32),
                      sa.ForeignKey("tm_builds.id"), nullable=False),
            sa.Column("platform_id", sa.String(32),
                      sa.ForeignKey("tm_platforms.id"), nullable=True),
            sa.Column("case_version_id", sa.String(32),
                      sa.ForeignKey("tm_test_case_versions.id"),
                      nullable=False),
            sa.Column("status",
                      sa.Enum("passed", "failed", "blocked", "skipped",
                              name="tmresultstatus"), nullable=False),
            sa.Column("origin", sa.Enum("manual", "automated",
                                        name="tmresultorigin"),
                      nullable=False, server_default="manual"),
            sa.Column("executor", sa.String(64), nullable=False),
            sa.Column("executed_at", sa.DateTime, nullable=False),
            sa.Column("duration_seconds", sa.Integer, nullable=True),
            sa.Column("notes", sa.Text, nullable=False, server_default=""),
            sa.Column("corrections", sa.Integer, nullable=False,
                      server_default="0"),
        )
        op.create_index("ix_tm_executions_plan_id", "tm_executions",
                        ["plan_id"])
        op.create_index("ix_tm_executions_case_id", "tm_executions",
                        ["case_id"])
        op.create_index("ix_tm_executions_build_id", "tm_executions",
                        ["build_id"])
        op.create_index("ix_tm_executions_platform_id", "tm_executions",
                        ["platform_id"])
    if "tm_execution_steps" not in existing:
        op.create_table(
            "tm_execution_steps",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("execution_id", sa.String(32),
                      sa.ForeignKey("tm_executions.id"), nullable=False),
            sa.Column("position", sa.Integer, nullable=False,
                      server_default="0"),
            sa.Column("status",
                      sa.Enum("passed", "failed", "blocked", "skipped",
                              name="tmresultstatus"), nullable=True),
            sa.Column("actual", sa.Text, nullable=False, server_default=""),
        )
        op.create_index("ix_tm_execution_steps_execution_id",
                        "tm_execution_steps", ["execution_id"])


def downgrade() -> None:
    op.drop_table("tm_execution_steps")
    op.drop_table("tm_executions")
