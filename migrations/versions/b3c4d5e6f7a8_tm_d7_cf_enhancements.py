"""TM delta1 D7: custom field validation + visibility flags (CF-01/02)

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "b3c4d5e6f7a8"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tm_custom_fields") as batch:
        batch.add_column(sa.Column("validation_pattern", sa.String(512),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("min_length", sa.Integer(),
                                   nullable=True))
        batch.add_column(sa.Column("max_length", sa.Integer(),
                                   nullable=True))
        batch.add_column(sa.Column("min_value", sa.String(64),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("max_value", sa.String(64),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("show_in_spec", sa.Boolean(),
                                   nullable=False, server_default="1"))
        batch.add_column(sa.Column("show_in_execution", sa.Boolean(),
                                   nullable=False, server_default="1"))
        batch.add_column(sa.Column("editable_in_execution", sa.Boolean(),
                                   nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("tm_custom_fields") as batch:
        for col in ("validation_pattern", "min_length", "max_length",
                    "min_value", "max_value", "show_in_spec",
                    "show_in_execution", "editable_in_execution"):
            batch.drop_column(col)
