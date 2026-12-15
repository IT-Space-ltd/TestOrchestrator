"""TM delta1 D5: plan-level access + tester-assigned-only option

Revision ID: d5e6f7a8b9c1
Revises: c4d5e6f7a8c0
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "d5e6f7a8b9c1"
down_revision = "c4d5e6f7a8c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tm_project_members") as batch:
        batch.add_column(sa.Column("plan_access", sa.String(16),
                                   nullable=False, server_default="all"))
    with op.batch_alter_table("tm_projects") as batch:
        batch.add_column(sa.Column("opt_tester_assigned_only", sa.Boolean(),
                                   nullable=False, server_default="0"))
    op.create_table(
        "tm_member_plans",
        sa.Column("member_id", sa.Integer,
                  sa.ForeignKey("tm_project_members.id"), primary_key=True),
        sa.Column("plan_id", sa.String(32),
                  sa.ForeignKey("tm_plans.id"), primary_key=True),
        # ACC-31: null = project role applies in this plan
        sa.Column("role_override", sa.String(32), nullable=False,
                  server_default=""),
    )


def downgrade() -> None:
    op.drop_table("tm_member_plans")
    with op.batch_alter_table("tm_projects") as batch:
        batch.drop_column("opt_tester_assigned_only")
    with op.batch_alter_table("tm_project_members") as batch:
        batch.drop_column("plan_access")
