"""TM delta2 CTR: code repository links

Revision ID: d8e9f0a1b2c4
Revises: c7d8e9f0a1b3
Create Date: 2026-12-18

Additive only: reusable repository connections, per-project bindings and
per-case-version script links. Existing cases and versions are unchanged until
a project deliberately binds a repository and adds links.
"""
from alembic import op
import sqlalchemy as sa

revision = "d8e9f0a1b2c4"
down_revision = "c7d8e9f0a1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    inspector = _inspect(op.get_bind())
    existing = set(inspector.get_table_names())

    if "tm_repository_connections" not in existing:
        op.create_table(
            "tm_repository_connections",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("repository_type", sa.String(32), nullable=False,
                      server_default="generic_git"),
            sa.Column("repository_url", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("default_ref", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("credential_ref", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("firn_binding_id", sa.String(32), nullable=True),
            sa.Column("file_url_template", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("tls_verify", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("allow_private_network", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("active", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("name", name="uq_tm_repository_connections_name"),
        )
        op.create_index("ix_tm_repository_connections_firn_binding_id",
                        "tm_repository_connections", ["firn_binding_id"])

    if "tm_repository_project_bindings" not in existing:
        op.create_table(
            "tm_repository_project_bindings",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("connection_id", sa.String(32),
                      sa.ForeignKey("tm_repository_connections.id"), nullable=False),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "connection_id",
                                name="uq_tm_repo_project_connection"),
        )
        op.create_index("ix_tm_repository_project_bindings_project_id",
                        "tm_repository_project_bindings", ["project_id"])
        op.create_index("ix_tm_repository_project_bindings_connection_id",
                        "tm_repository_project_bindings", ["connection_id"])

    if "tm_case_script_links" not in existing:
        op.create_table(
            "tm_case_script_links",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("version_id", sa.String(32),
                      sa.ForeignKey("tm_test_case_versions.id"), nullable=False),
            sa.Column("connection_id", sa.String(32),
                      sa.ForeignKey("tm_repository_connections.id"), nullable=False),
            sa.Column("path", sa.String(512), nullable=False),
            sa.Column("ref_type", sa.String(16), nullable=False,
                      server_default="branch"),
            sa.Column("ref_value", sa.String(255), nullable=False),
            sa.Column("automation_link_id", sa.String(32),
                      sa.ForeignKey("tm_object_links.id"), nullable=True),
            sa.Column("discovered_item_id", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("last_check_state", sa.String(16), nullable=False,
                      server_default="unknown"),
            sa.Column("last_check_message", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("version_id", "connection_id", "path",
                                "ref_type", "ref_value",
                                name="uq_tm_case_script_link_version_target"),
        )
        op.create_index("ix_tm_case_script_links_project_id",
                        "tm_case_script_links", ["project_id"])
        op.create_index("ix_tm_case_script_links_version_id",
                        "tm_case_script_links", ["version_id"])
        op.create_index("ix_tm_case_script_links_connection_id",
                        "tm_case_script_links", ["connection_id"])
        op.create_index("ix_tm_case_script_links_automation_link_id",
                        "tm_case_script_links", ["automation_link_id"])


def downgrade() -> None:
    op.drop_index("ix_tm_case_script_links_automation_link_id",
                  table_name="tm_case_script_links")
    op.drop_index("ix_tm_case_script_links_connection_id",
                  table_name="tm_case_script_links")
    op.drop_index("ix_tm_case_script_links_version_id",
                  table_name="tm_case_script_links")
    op.drop_index("ix_tm_case_script_links_project_id",
                  table_name="tm_case_script_links")
    op.drop_table("tm_case_script_links")
    op.drop_index("ix_tm_repository_project_bindings_connection_id",
                  table_name="tm_repository_project_bindings")
    op.drop_index("ix_tm_repository_project_bindings_project_id",
                  table_name="tm_repository_project_bindings")
    op.drop_table("tm_repository_project_bindings")
    op.drop_index("ix_tm_repository_connections_firn_binding_id",
                  table_name="tm_repository_connections")
    op.drop_table("tm_repository_connections")
