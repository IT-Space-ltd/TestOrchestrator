"""TM delta1 D4+D3: project options + plan entry urgency backfill

Revision ID: c4d5e6f7a8c0
Revises: b3c4d5e6f7a8
Create Date: 2026-12-16

Additive only. Existing projects get every option ON so no feature
disappears on upgrade; admin-configurable defaults (OPT-02) govern
newly created projects at the application level.
"""
from alembic import op
import sqlalchemy as sa

revision = "c4d5e6f7a8c0"
down_revision = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None

OPTIONS = ("opt_requirements", "opt_prioritization", "opt_automation",
           "opt_platforms", "opt_custom_fields", "opt_assignments",
           "opt_issue_tracker", "opt_inventory")


def upgrade() -> None:
    with op.batch_alter_table("tm_projects") as batch:
        for col in OPTIONS:
            batch.add_column(sa.Column(col, sa.Boolean(), nullable=False,
                                       server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("tm_projects") as batch:
        for col in OPTIONS:
            batch.drop_column(col)
