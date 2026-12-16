"""TM issue tracker integration

Revision ID: t2u3v4w5x6y7
Revises: o7p8q9r0s1t2
Create Date: 2026-12-16

Additive only: creates administrator issue-tracker connection and execution
issue-link tables, and adds the nullable project connection assignment.
Existing projects have no connection assigned, so upgrading does not enable
or contact any external tracker.
"""
from alembic import op
import sqlalchemy as sa

revision = "t2u3v4w5x6y7"
down_revision = "o7p8q9r0s1t2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    bind = op.get_bind()
    inspector = _inspect(bind)
    existing = set(inspector.get_table_names())

    if "tm_issue_tracker_connections" not in existing:
        op.create_table(
            "tm_issue_tracker_connections",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("tracker_type", sa.String(32), nullable=False,
                      server_default="link_only"),
            sa.Column("base_url", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("credential_ref", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("issue_url_template", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("lookup_url_template", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("create_url_template", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("field_mapping_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("active", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("name", name="uq_tm_issue_tracker_connections_name"),
        )

    if "tm_projects" in existing:
        cols = {c["name"] for c in inspector.get_columns("tm_projects")}
        if "issue_tracker_connection_id" not in cols:
            with op.batch_alter_table("tm_projects") as batch:
                batch.add_column(sa.Column(
                    "issue_tracker_connection_id", sa.String(32),
                    nullable=True))
                batch.create_foreign_key(
                    "fk_tm_projects_issue_tracker_connection",
                    "tm_issue_tracker_connections",
                    ["issue_tracker_connection_id"], ["id"])
                batch.create_index(
                    "ix_tm_projects_issue_tracker_connection_id",
                    ["issue_tracker_connection_id"])
        else:
            indexes = {ix["name"] for ix in inspector.get_indexes("tm_projects")}
            if "ix_tm_projects_issue_tracker_connection_id" not in indexes:
                op.create_index("ix_tm_projects_issue_tracker_connection_id",
                                "tm_projects", ["issue_tracker_connection_id"])

    inspector = _inspect(bind)
    existing = set(inspector.get_table_names())
    if "tm_issue_links" not in existing:
        op.create_table(
            "tm_issue_links",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("connection_id", sa.String(32),
                      sa.ForeignKey("tm_issue_tracker_connections.id"),
                      nullable=False),
            sa.Column("execution_id", sa.String(32),
                      sa.ForeignKey("tm_executions.id"), nullable=False),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("external_id", sa.String(255), nullable=False),
            sa.Column("url", sa.String(1024), nullable=False, server_default=""),
            sa.Column("summary", sa.String(512), nullable=False, server_default=""),
            sa.Column("status", sa.String(128), nullable=False, server_default=""),
            sa.Column("sync_state", sa.String(32), nullable=False,
                      server_default="pending"),
            sa.Column("sync_error", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("sync_attempts", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("execution_id", "connection_id", "external_id",
                                name="uq_tm_issue_link_execution_external"),
        )
        op.create_index("ix_tm_issue_links_project_id", "tm_issue_links",
                        ["project_id"])
        op.create_index("ix_tm_issue_links_connection_id", "tm_issue_links",
                        ["connection_id"])
        op.create_index("ix_tm_issue_links_execution_id", "tm_issue_links",
                        ["execution_id"])
        op.create_index("ix_tm_issue_links_case_id", "tm_issue_links",
                        ["case_id"])


def downgrade() -> None:
    op.drop_index("ix_tm_issue_links_case_id", table_name="tm_issue_links")
    op.drop_index("ix_tm_issue_links_execution_id", table_name="tm_issue_links")
    op.drop_index("ix_tm_issue_links_connection_id", table_name="tm_issue_links")
    op.drop_index("ix_tm_issue_links_project_id", table_name="tm_issue_links")
    op.drop_table("tm_issue_links")
    with op.batch_alter_table("tm_projects") as batch:
        batch.drop_index("ix_tm_projects_issue_tracker_connection_id")
        batch.drop_constraint("fk_tm_projects_issue_tracker_connection",
                              type_="foreignkey")
        batch.drop_column("issue_tracker_connection_id")
    op.drop_table("tm_issue_tracker_connections")
