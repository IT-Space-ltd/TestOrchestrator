"""Test Management assignments (spec §7.11)

Revision ID: u5v6w7x8y9z0
Revises: p9q0r1s2t3u4
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "u5v6w7x8y9z0"
down_revision = "p9q0r1s2t3u4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_assignments" not in existing:
        op.create_table(
            "tm_assignments",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("entry_id", sa.String(32),
                      sa.ForeignKey("tm_plan_entries.id"), nullable=False),
            sa.Column("build_id", sa.String(32),
                      sa.ForeignKey("tm_builds.id"), nullable=False),
            sa.Column("platform_id", sa.String(32),
                      sa.ForeignKey("tm_platforms.id"), nullable=True),
            sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"),
                      nullable=False),
            sa.Column("due_date", sa.String(10), nullable=False,
                      server_default=""),
            sa.Column("assigned_by", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=False),
            sa.UniqueConstraint("entry_id", "build_id", "platform_id",
                                name="uq_tm_assignment_combo"),
        )
        op.create_index("ix_tm_assignments_entry_id", "tm_assignments",
                        ["entry_id"])
        op.create_index("ix_tm_assignments_build_id", "tm_assignments",
                        ["build_id"])
        op.create_index("ix_tm_assignments_user_id", "tm_assignments",
                        ["user_id"])


def downgrade() -> None:
    op.drop_table("tm_assignments")
