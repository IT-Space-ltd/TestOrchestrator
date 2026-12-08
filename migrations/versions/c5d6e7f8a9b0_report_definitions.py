"""Reusable report definitions.

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-11-28 20:05:00.000000

Additive owner-required shape: private-by-default or shared-with-all-
signed-in-users report definitions, with JSON stored as portable text. Existing
private saved filter sets are copied into private definitions and left in their
legacy table as the pre-migration backup copy.
"""
from alembic import op
import sqlalchemy as sa
import json
import uuid
from datetime import datetime, timezone


revision = "c5d6e7f8a9b0"
down_revision = "b4c5d6e7f8a9"
branch_labels = None
depends_on = None


def _now():
    return datetime.now(timezone.utc)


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
        sa.Column("config_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_username", "name",
                            name="uq_report_definitions_owner_name"),
    )
    op.create_index("ix_report_definitions_owner_username",
                    "report_definitions", ["owner_username"])
    op.create_index("ix_report_definitions_scope",
                    "report_definitions", ["scope"])

    # Fold the earlier private filter-set slice into the durable definition
    # model without deleting the source rows. Filter sets had no report type;
    # execution-summary is the honest default because they were filter-only.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("saved_report_filters"):
        rows = bind.execute(sa.text(
            "SELECT username, name, filters_json, created_at, updated_at "
            "FROM saved_report_filters")).mappings()
        now = _now()
        for row in rows:
            try:
                filters = json.loads(row["filters_json"] or "{}")
                if not isinstance(filters, dict):
                    filters = {}
            except (TypeError, ValueError):
                filters = {}
            config = {"report_type": "execution-summary", "filters": filters}
            created = row["created_at"] or now
            updated = row["updated_at"] or created
            bind.execute(sa.text(
                "INSERT INTO report_definitions "
                "(id, name, description, report_type, scope, owner_username, "
                " config_json, created_at, updated_at) VALUES "
                "(:id, :name, :description, :report_type, :scope, "
                " :owner_username, :config_json, :created_at, :updated_at)"),
                {"id": uuid.uuid4().hex,
                 "name": row["name"],
                 "description": "Migrated private saved filter set",
                 "report_type": "execution-summary",
                 "scope": "private",
                 "owner_username": row["username"],
                 "config_json": json.dumps(config, sort_keys=True),
                 "created_at": created,
                 "updated_at": updated})


def downgrade():
    op.drop_index("ix_report_definitions_scope",
                  table_name="report_definitions")
    op.drop_index("ix_report_definitions_owner_username",
                  table_name="report_definitions")
    op.drop_table("report_definitions")
