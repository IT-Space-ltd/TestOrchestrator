"""executions.collection_id — link member executions to the product
collection they were dispatched from (unified Test Tab execution
selection). Additive, nullable, indexed.

Revision ID: b1c2d3e4f5a6
Revises: caed188da092
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa

revision = "b1c2d3e4f5a6"
down_revision = "caed188da092"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("executions") as batch:
        batch.add_column(sa.Column("collection_id", sa.String(32),
                                   nullable=True))
        batch.create_foreign_key("fk_executions_collection_id",
                                 "collections",
                                 ["collection_id"], ["id"])
        batch.create_index("ix_executions_collection_id",
                           ["collection_id"])


def downgrade():
    with op.batch_alter_table("executions") as batch:
        batch.drop_constraint("fk_executions_collection_id",
                              type_="foreignkey")
        batch.drop_index("ix_executions_collection_id")
        batch.drop_column("collection_id")
