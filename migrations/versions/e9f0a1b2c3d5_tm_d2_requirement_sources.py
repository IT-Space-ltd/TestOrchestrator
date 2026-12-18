"""TM delta2 ERS: external requirement sources

Revision ID: e9f0a1b2c3d5
Revises: d8e9f0a1b2c4
Create Date: 2026-12-18

Additive only: administrator-managed requirement source connections,
specification bindings, durable per-item source references and preview/apply
synchronization run logs. Existing requirements are unchanged until a manager
explicitly binds a source and confirms synchronization.
"""
from alembic import op
import sqlalchemy as sa

revision = "e9f0a1b2c3d5"
down_revision = "d8e9f0a1b2c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    inspector = _inspect(op.get_bind())
    existing = set(inspector.get_table_names())

    if "tm_requirement_source_connections" not in existing:
        op.create_table(
            "tm_requirement_source_connections",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("source_type", sa.String(32), nullable=False,
                      server_default="generic_rest"),
            sa.Column("base_url", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("credential_ref", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("list_url_template", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("field_mapping_json", sa.Text(), nullable=False,
                      server_default="{}"),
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
            sa.UniqueConstraint("name", name="uq_tm_req_source_connections_name"),
        )

    if "tm_requirement_source_bindings" not in existing:
        op.create_table(
            "tm_requirement_source_bindings",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("specification_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_specifications.id"), nullable=False),
            sa.Column("connection_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_source_connections.id"), nullable=False),
            sa.Column("query", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("field_mapping_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("active", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("preview_required", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("unattended", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("schedule_interval_minutes", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("source_revision", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_tm_requirement_source_bindings_project_id",
                        "tm_requirement_source_bindings", ["project_id"])
        op.create_index("ix_tm_requirement_source_bindings_specification_id",
                        "tm_requirement_source_bindings", ["specification_id"])
        op.create_index("ix_tm_requirement_source_bindings_connection_id",
                        "tm_requirement_source_bindings", ["connection_id"])

    if "tm_requirement_sync_runs" not in existing:
        op.create_table(
            "tm_requirement_sync_runs",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("binding_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_source_bindings.id"), nullable=False),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("specification_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_specifications.id"), nullable=False),
            sa.Column("trigger", sa.String(16), nullable=False,
                      server_default="manual"),
            sa.Column("binding_source_revision", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("status", sa.String(16), nullable=False,
                      server_default="preview"),
            sa.Column("counts_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("confirmed_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_tm_requirement_sync_runs_binding_id",
                        "tm_requirement_sync_runs", ["binding_id"])
        op.create_index("ix_tm_requirement_sync_runs_project_id",
                        "tm_requirement_sync_runs", ["project_id"])
        op.create_index("ix_tm_requirement_sync_runs_specification_id",
                        "tm_requirement_sync_runs", ["specification_id"])
        op.create_index("ix_tm_requirement_sync_runs_status",
                        "tm_requirement_sync_runs", ["status"])

    if "tm_requirement_source_items" not in existing:
        op.create_table(
            "tm_requirement_source_items",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("binding_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_source_bindings.id"), nullable=False),
            sa.Column("requirement_id", sa.String(32),
                      sa.ForeignKey("tm_requirements.id"), nullable=False),
            sa.Column("external_id", sa.String(255), nullable=False),
            sa.Column("external_url", sa.String(1024), nullable=False,
                      server_default=""),
            sa.Column("fingerprint", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("last_sync_run_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_sync_runs.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("binding_id", "external_id",
                                name="uq_tm_req_source_item_binding_external"),
            sa.UniqueConstraint("requirement_id",
                                name="uq_tm_req_source_item_requirement"),
        )
        op.create_index("ix_tm_requirement_source_items_binding_id",
                        "tm_requirement_source_items", ["binding_id"])
        op.create_index("ix_tm_requirement_source_items_requirement_id",
                        "tm_requirement_source_items", ["requirement_id"])
        op.create_index("ix_tm_requirement_source_items_last_sync_run_id",
                        "tm_requirement_source_items", ["last_sync_run_id"])

    if "tm_requirement_sync_items" not in existing:
        op.create_table(
            "tm_requirement_sync_items",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("run_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_sync_runs.id"), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("external_id", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("title", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("outcome", sa.String(16), nullable=False),
            sa.Column("message", sa.Text(), nullable=False, server_default=""),
            sa.Column("payload_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("requirement_id", sa.String(32),
                      sa.ForeignKey("tm_requirements.id"), nullable=True),
        )
        op.create_index("ix_tm_requirement_sync_items_run_id",
                        "tm_requirement_sync_items", ["run_id"])
        op.create_index("ix_tm_requirement_sync_items_outcome",
                        "tm_requirement_sync_items", ["outcome"])
        op.create_index("ix_tm_requirement_sync_items_requirement_id",
                        "tm_requirement_sync_items", ["requirement_id"])


def downgrade() -> None:
    op.drop_index("ix_tm_requirement_sync_items_requirement_id",
                  table_name="tm_requirement_sync_items")
    op.drop_index("ix_tm_requirement_sync_items_outcome",
                  table_name="tm_requirement_sync_items")
    op.drop_index("ix_tm_requirement_sync_items_run_id",
                  table_name="tm_requirement_sync_items")
    op.drop_table("tm_requirement_sync_items")
    op.drop_index("ix_tm_requirement_source_items_last_sync_run_id",
                  table_name="tm_requirement_source_items")
    op.drop_index("ix_tm_requirement_source_items_requirement_id",
                  table_name="tm_requirement_source_items")
    op.drop_index("ix_tm_requirement_source_items_binding_id",
                  table_name="tm_requirement_source_items")
    op.drop_table("tm_requirement_source_items")
    op.drop_index("ix_tm_requirement_sync_runs_status",
                  table_name="tm_requirement_sync_runs")
    op.drop_index("ix_tm_requirement_sync_runs_specification_id",
                  table_name="tm_requirement_sync_runs")
    op.drop_index("ix_tm_requirement_sync_runs_project_id",
                  table_name="tm_requirement_sync_runs")
    op.drop_index("ix_tm_requirement_sync_runs_binding_id",
                  table_name="tm_requirement_sync_runs")
    op.drop_table("tm_requirement_sync_runs")
    op.drop_index("ix_tm_requirement_source_bindings_connection_id",
                  table_name="tm_requirement_source_bindings")
    op.drop_index("ix_tm_requirement_source_bindings_specification_id",
                  table_name="tm_requirement_source_bindings")
    op.drop_index("ix_tm_requirement_source_bindings_project_id",
                  table_name="tm_requirement_source_bindings")
    op.drop_table("tm_requirement_source_bindings")
    op.drop_table("tm_requirement_source_connections")
