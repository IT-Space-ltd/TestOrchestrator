"""Test Management custom fields (spec §7.6)

Revision ID: x3y4z5a6b7c8
Revises: w7x8y9z0a1b2
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "x3y4z5a6b7c8"
down_revision = "w7x8y9z0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_custom_fields" not in existing:
        op.create_table(
            "tm_custom_fields",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("name", sa.String(64), nullable=False, unique=True),
            sa.Column("label", sa.String(128), nullable=False),
            sa.Column("type", sa.String(16), nullable=False),
            sa.Column("applies_to", sa.String(255), nullable=False,
                      server_default="case"),
            sa.Column("required", sa.Boolean, nullable=False,
                      server_default=sa.text("0")),
            sa.Column("position", sa.Integer, nullable=False,
                      server_default="0"),
            sa.Column("default_value", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("options", sa.Text, nullable=False,
                      server_default=""),
            sa.Column("retired", sa.Boolean, nullable=False,
                      server_default=sa.text("0")),
        )
    if "tm_custom_field_projects" not in existing:
        op.create_table(
            "tm_custom_field_projects",
            sa.Column("field_id", sa.String(32),
                      sa.ForeignKey("tm_custom_fields.id"),
                      primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), primary_key=True),
        )
    if "tm_custom_field_values" not in existing:
        op.create_table(
            "tm_custom_field_values",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("field_id", sa.String(32),
                      sa.ForeignKey("tm_custom_fields.id"), nullable=False),
            sa.Column("object_type", sa.String(16), nullable=False),
            sa.Column("object_id", sa.String(32), nullable=False),
            sa.Column("value", sa.Text, nullable=False, server_default=""),
            sa.UniqueConstraint("field_id", "object_type", "object_id",
                                name="uq_tm_cf_value"),
        )
        op.create_index("ix_tm_custom_field_values_field_id",
                        "tm_custom_field_values", ["field_id"])
        op.create_index("ix_tm_custom_field_values_object_id",
                        "tm_custom_field_values", ["object_id"])


def downgrade() -> None:
    op.drop_table("tm_custom_field_values")
    op.drop_table("tm_custom_field_projects")
    op.drop_table("tm_custom_fields")
