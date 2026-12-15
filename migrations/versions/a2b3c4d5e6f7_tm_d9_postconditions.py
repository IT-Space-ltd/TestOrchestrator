"""TM delta1 D9: case postconditions + suite details (SPEC-40/41)

Revision ID: a2b3c4d5e6f7
Revises: z1a2b3c4d5e6
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "a2b3c4d5e6f7"
down_revision = "z1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tm_test_case_versions") as batch:
        batch.add_column(sa.Column("postconditions", sa.Text(),
                                   nullable=False, server_default=""))
    with op.batch_alter_table("tm_suites") as batch:
        batch.add_column(sa.Column("details", sa.Text(),
                                   nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("tm_suites") as batch:
        batch.drop_column("details")
    with op.batch_alter_table("tm_test_case_versions") as batch:
        batch.drop_column("postconditions")
