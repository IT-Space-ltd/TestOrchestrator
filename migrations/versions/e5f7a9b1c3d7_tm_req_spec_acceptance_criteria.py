"""Add requirement specification acceptance criteria

Revision ID: e5f7a9b1c3d7
Revises: d4f6a8b0c2e1
Create Date: 2026-12-19

Additive-only rich-text storage for requirement specification acceptance
criteria. Existing rows receive the empty optional value through the server
default; no data is rewritten or removed.
"""
from alembic import op
import sqlalchemy as sa

revision = "e5f7a9b1c3d7"
down_revision = "d4f6a8b0c2e1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("tm_requirement_specifications") as batch_op:
        batch_op.add_column(sa.Column(
            "acceptance_criteria", sa.Text(), nullable=False,
            server_default=""))


def downgrade():
    with op.batch_alter_table("tm_requirement_specifications") as batch_op:
        batch_op.drop_column("acceptance_criteria")
