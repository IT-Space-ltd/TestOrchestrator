"""TM delta2 XCH: XML exchange profiles and import sessions

Revision ID: e18fb0597f3c
Revises: f0a1b2c3d4e6
Create Date: 2026-12-18

Additive only: XML mapping-profile and preview/session-report tables, plus
the PostgreSQL result-origin enum label required for imported execution
history. No existing rows are rewritten. SQLite stores SQLAlchemy enums as
strings and needs no enum alteration; PostgreSQL receives the additional
label with ALTER TYPE ... ADD VALUE, an additive enum extension.
"""
from alembic import op
import sqlalchemy as sa

revision = "e18fb0597f3c"
down_revision = "f0a1b2c3d4e6"
branch_labels = None
depends_on = None


def _create_mapping_profiles(existing):
    if "tm_xml_mapping_profiles" in existing:
        return
    op.create_table(
        "tm_xml_mapping_profiles",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32),
                  sa.ForeignKey("tm_projects.id"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False,
                  server_default="cases"),
        sa.Column("item_element", sa.String(512), nullable=False),
        sa.Column("mapping_json", sa.Text(), nullable=False,
                  server_default="{}"),
        sa.Column("description", sa.Text(), nullable=False,
                  server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name",
                            name="uq_tm_xml_mapping_project_name"),
    )
    op.create_index("ix_tm_xml_mapping_profiles_project_id",
                    "tm_xml_mapping_profiles", ["project_id"])


def _create_import_sessions(existing):
    if "tm_xml_import_sessions" in existing:
        return
    op.create_table(
        "tm_xml_import_sessions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32),
                  sa.ForeignKey("tm_projects.id"), nullable=False),
        sa.Column("mapping_profile_id", sa.String(32),
                  sa.ForeignKey("tm_xml_mapping_profiles.id"), nullable=True),
        sa.Column("filename", sa.String(255), nullable=False,
                  server_default=""),
        sa.Column("payload_kind", sa.String(16), nullable=False,
                  server_default="xml"),
        sa.Column("payload_blob", sa.LargeBinary(), nullable=False),
        sa.Column("format_kind", sa.String(32), nullable=False,
                  server_default="project"),
        sa.Column("policy", sa.String(32), nullable=False,
                  server_default="rename"),
        sa.Column("unmatched_policy", sa.String(16), nullable=False,
                  server_default="report"),
        sa.Column("preview_json", sa.Text(), nullable=False,
                  server_default="{}"),
        sa.Column("report_json", sa.Text(), nullable=False,
                  server_default=""),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="preview"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tm_xml_import_sessions_project_id",
                    "tm_xml_import_sessions", ["project_id"])
    op.create_index("ix_tm_xml_import_sessions_mapping_profile_id",
                    "tm_xml_import_sessions", ["mapping_profile_id"])
    op.create_index("ix_tm_xml_import_sessions_status",
                    "tm_xml_import_sessions", ["status"])
    op.create_index("ix_tm_xml_import_sessions_project_created",
                    "tm_xml_import_sessions", ["project_id", "created_at"])


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    _create_mapping_profiles(existing)
    _create_import_sessions(existing)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE tmresultorigin ADD VALUE IF NOT EXISTS 'import'")


def downgrade() -> None:
    op.drop_table("tm_xml_import_sessions")
    op.drop_table("tm_xml_mapping_profiles")
    # PostgreSQL enum labels cannot be dropped transactionally; the additive
    # label is harmless to downgraded application versions because no rows
    # using it exist before the XML import feature is used.
