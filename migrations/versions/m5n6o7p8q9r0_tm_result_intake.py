"""TM automated result intake projection ledger

Revision ID: m5n6o7p8q9r0
Revises: l3m4n5o6p7q8
Create Date: 2026-12-16

Additive only: adds automation provenance columns to TM executions and
creates durable result-intake run/item tables. Cross-workspace execution
and result identifiers intentionally remain typed references without hard
foreign keys so either module can be switched off or retained independently.
"""
from alembic import op
import sqlalchemy as sa

revision = "m5n6o7p8q9r0"
down_revision = "l3m4n5o6p7q8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    bind = op.get_bind()
    inspector = _inspect(bind)
    existing = set(inspector.get_table_names())

    if "tm_executions" in existing:
        cols = {c["name"] for c in inspector.get_columns("tm_executions")}
        if "automation_key" not in cols:
            op.add_column(
                "tm_executions",
                sa.Column("automation_key", sa.String(96), nullable=True))
        if "automation_json" not in cols:
            op.add_column(
                "tm_executions",
                sa.Column("automation_json", sa.Text(), nullable=False,
                          server_default="{}"))
        indexes = {ix["name"] for ix in inspector.get_indexes("tm_executions")}
        if "ix_tm_executions_automation_key" not in indexes:
            op.create_index("ix_tm_executions_automation_key",
                            "tm_executions", ["automation_key"])

    if "tm_result_intake_runs" not in existing:
        op.create_table(
            "tm_result_intake_runs",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_link_id", sa.String(32),
                      sa.ForeignKey("tm_project_links.id"), nullable=False),
            sa.Column("to_execution_id", sa.String(32), nullable=False),
            sa.Column("tm_plan_id", sa.String(32),
                      sa.ForeignKey("tm_plans.id"), nullable=True),
            sa.Column("tm_build_id", sa.String(32),
                      sa.ForeignKey("tm_builds.id"), nullable=True),
            sa.Column("mode", sa.String(16), nullable=False,
                      server_default="manual"),
            sa.Column("status", sa.String(16), nullable=False,
                      server_default="running"),
            sa.Column("actor", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("projected_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("updated_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("skipped_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("unmapped_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("error_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_tm_result_intake_runs_project_link_id",
                        "tm_result_intake_runs", ["project_link_id"])
        op.create_index("ix_tm_result_intake_runs_to_execution_id",
                        "tm_result_intake_runs", ["to_execution_id"])
        op.create_index("ix_tm_result_intake_runs_tm_plan_id",
                        "tm_result_intake_runs", ["tm_plan_id"])
        op.create_index("ix_tm_result_intake_runs_tm_build_id",
                        "tm_result_intake_runs", ["tm_build_id"])
        op.create_index("ix_tm_result_intake_runs_mode",
                        "tm_result_intake_runs", ["mode"])
        op.create_index("ix_tm_result_intake_runs_status",
                        "tm_result_intake_runs", ["status"])
        op.create_index("ix_tm_result_intake_runs_created_at",
                        "tm_result_intake_runs", ["created_at"])

    if "tm_result_intake_items" not in existing:
        op.create_table(
            "tm_result_intake_items",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("run_id", sa.String(32),
                      sa.ForeignKey("tm_result_intake_runs.id"), nullable=False),
            sa.Column("project_link_id", sa.String(32), nullable=False),
            sa.Column("to_execution_id", sa.String(32), nullable=False),
            sa.Column("to_result_id", sa.String(32), nullable=False),
            sa.Column("discovered_item_id", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("tm_case_id", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("tm_execution_id", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("action", sa.String(16), nullable=False,
                      server_default="skipped"),
            sa.Column("message", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("payload_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "project_link_id", "to_execution_id", "to_result_id",
                "tm_case_id", name="uq_tm_intake_result_case"),
        )
        op.create_index("ix_tm_result_intake_items_run_id",
                        "tm_result_intake_items", ["run_id"])
        op.create_index("ix_tm_result_intake_items_project_link_id",
                        "tm_result_intake_items", ["project_link_id"])
        op.create_index("ix_tm_result_intake_items_to_execution_id",
                        "tm_result_intake_items", ["to_execution_id"])
        op.create_index("ix_tm_result_intake_items_to_result_id",
                        "tm_result_intake_items", ["to_result_id"])
        op.create_index("ix_tm_result_intake_items_discovered_item_id",
                        "tm_result_intake_items", ["discovered_item_id"])
        op.create_index("ix_tm_result_intake_items_tm_case_id",
                        "tm_result_intake_items", ["tm_case_id"])
        op.create_index("ix_tm_result_intake_items_tm_execution_id",
                        "tm_result_intake_items", ["tm_execution_id"])
        op.create_index("ix_tm_result_intake_items_action",
                        "tm_result_intake_items", ["action"])


def downgrade() -> None:
    op.drop_table("tm_result_intake_items")
    op.drop_table("tm_result_intake_runs")
    op.drop_index("ix_tm_executions_automation_key", table_name="tm_executions")
    op.drop_column("tm_executions", "automation_json")
    op.drop_column("tm_executions", "automation_key")
