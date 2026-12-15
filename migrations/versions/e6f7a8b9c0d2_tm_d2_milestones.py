"""TM delta1 D2: milestones on test plans

Revision ID: e6f7a8b9c0d2
Revises: d5e6f7a8b9c1
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "e6f7a8b9c0d2"
down_revision = "d5e6f7a8b9c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tm_milestones",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("plan_id", sa.String(32), sa.ForeignKey("tm_plans.id"),
                  nullable=False, index=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("target_date", sa.String(10), nullable=False,
                  server_default=""),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("goal_basis", sa.String(16), nullable=False,
                  server_default="executed"),
        sa.Column("goal_overall", sa.Integer, nullable=True),
        sa.Column("goal_high", sa.Integer, nullable=True),
        sa.Column("goal_medium", sa.Integer, nullable=True),
        sa.Column("goal_low", sa.Integer, nullable=True),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
    )


def downgrade() -> None:
    op.drop_table("tm_milestones")
