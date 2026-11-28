"""Reusable report definitions.

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-11-28 20:05:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "c5d6e7f8a9b0"
down_revision = "b4c5d6e7f8a9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_definitions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("report_type", sa.String(length=40), nullable=False,
                  server_default="execution-summary"),
        sa.Column("scope", sa.String(length=16), nullable=False,
                  server_default="private"),
        sa.Column("owner_username", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=32),
                  sa.ForeignKey("projects.id"), nullable=True),
        sa.Column("config_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_username", "name",
                            name="uq_report_definitions_owner_name"),
    )
    op.create_index("ix_report_definitions_owner_username",
                    "report_definitions", ["owner_username"])
    op.create_index("ix_report_definitions_project_id",
                    "report_definitions", ["project_id"])


def downgrade():
    op.drop_index("ix_report_definitions_project_id",
                  table_name="report_definitions")
    op.drop_index("ix_report_definitions_owner_username",
                  table_name="report_definitions")
    op.drop_table("report_definitions")
