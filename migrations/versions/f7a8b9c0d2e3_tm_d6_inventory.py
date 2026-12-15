"""TM delta1 D6: test environment inventory

Revision ID: f7a8b9c0d2e3
Revises: e6f7a8b9c0d2
Create Date: 2026-12-15

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "f7a8b9c0d2e3"
down_revision = "e6f7a8b9c0d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tm_inventory_items",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("tm_projects.id"),
                  nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("address", sa.String(255), nullable=False, server_default=""),
        sa.Column("purpose", sa.String(255), nullable=False, server_default=""),
        sa.Column("hardware", sa.String(512), nullable=False, server_default=""),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("owner_user_id", sa.Integer, sa.ForeignKey("users.id"),
                  nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name",
                            name="uq_tm_inventory_project_name"),
    )
    op.create_index("ix_tm_inventory_items_project_id",
                    "tm_inventory_items", ["project_id"])
    op.create_index("ix_tm_inventory_items_owner_user_id",
                    "tm_inventory_items", ["owner_user_id"])
    with op.batch_alter_table("tm_executions") as batch:
        batch.add_column(sa.Column("inventory_item_id", sa.String(32),
                                   nullable=True))
        batch.create_foreign_key("fk_tm_executions_inventory_item",
                                 "tm_inventory_items",
                                 ["inventory_item_id"], ["id"])
        batch.create_index("ix_tm_executions_inventory_item_id",
                           ["inventory_item_id"])


def downgrade() -> None:
    with op.batch_alter_table("tm_executions") as batch:
        batch.drop_constraint("fk_tm_executions_inventory_item",
                              type_="foreignkey")
        batch.drop_index("ix_tm_executions_inventory_item_id")
        batch.drop_column("inventory_item_id")
    op.drop_table("tm_inventory_items")
