"""TM delta2 ITG: native issue tracker adapters

Revision ID: c7d8e9f0a1b3
Revises: d2e3f4a5b6c7
Create Date: 2026-12-17

Additive only: native-tracker security defaults, per-project tracker mappings
and status-sync scheduling metadata. Existing link-only/generic REST
connections keep their behavior; existing links remain pending/synced under
the original manual retry semantics until the scheduler refreshes them.
"""
from alembic import op
import sqlalchemy as sa

revision = "c7d8e9f0a1b3"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    bind = op.get_bind()
    inspector = _inspect(bind)
    existing = set(inspector.get_table_names())

    if "tm_issue_tracker_connections" in existing:
        cols = {c["name"] for c in inspector.get_columns(
            "tm_issue_tracker_connections")}
        with op.batch_alter_table("tm_issue_tracker_connections") as batch:
            if "tls_verify" not in cols:
                batch.add_column(sa.Column(
                    "tls_verify", sa.Boolean(), nullable=False,
                    server_default=sa.true()))
            if "allow_private_network" not in cols:
                batch.add_column(sa.Column(
                    "allow_private_network", sa.Boolean(), nullable=False,
                    server_default=sa.false()))

    inspector = _inspect(bind)
    existing = set(inspector.get_table_names())
    if "tm_issue_tracker_project_mappings" not in existing:
        op.create_table(
            "tm_issue_tracker_project_mappings",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("connection_id", sa.String(32),
                      sa.ForeignKey("tm_issue_tracker_connections.id"),
                      nullable=False),
            sa.Column("tracker_project", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("issue_type", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("field_mapping_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "project_id", name="uq_tm_issue_tracker_project_mapping"),
        )
        op.create_index("ix_tm_issue_tracker_project_mappings_project_id",
                        "tm_issue_tracker_project_mappings", ["project_id"])
        op.create_index("ix_tm_issue_tracker_project_mappings_connection_id",
                        "tm_issue_tracker_project_mappings", ["connection_id"])

    inspector = _inspect(bind)
    if "tm_issue_links" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("tm_issue_links")}
        with op.batch_alter_table("tm_issue_links") as batch:
            if "resolved" not in cols:
                batch.add_column(sa.Column(
                    "resolved", sa.Boolean(), nullable=False,
                    server_default=sa.false()))
            if "next_sync_at" not in cols:
                batch.add_column(sa.Column(
                    "next_sync_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tm_issue_links") as batch:
        batch.drop_column("next_sync_at")
        batch.drop_column("resolved")
    op.drop_index("ix_tm_issue_tracker_project_mappings_connection_id",
                  table_name="tm_issue_tracker_project_mappings")
    op.drop_index("ix_tm_issue_tracker_project_mappings_project_id",
                  table_name="tm_issue_tracker_project_mappings")
    op.drop_table("tm_issue_tracker_project_mappings")
    with op.batch_alter_table("tm_issue_tracker_connections") as batch:
        batch.drop_column("allow_private_network")
        batch.drop_column("tls_verify")
