"""TM delta1: build active/inactive flag (BLD-01 delta)

Revision ID: z1a2b3c4d5e6
Revises: x3y4z5a6b7c8
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "z1a2b3c4d5e6"
down_revision = "x3y4z5a6b7c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tm_builds") as batch:
        batch.add_column(sa.Column("active", sa.Boolean(), nullable=False, server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("tm_builds") as batch:
        batch.drop_column("active")
