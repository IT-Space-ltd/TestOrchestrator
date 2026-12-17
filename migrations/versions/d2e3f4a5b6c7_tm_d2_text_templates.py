"""TM delta2 TPL: rich text templates

Revision ID: d2e3f4a5b6c7
Revises: b6c7d8e9f0a1
Create Date: 2026-12-17

Additive only: creates the text-template table. Existing installations have no
templates after upgrade, so no field is pre-filled and no editor behaviour
changes until a user deliberately creates or copies templates. A partial
unique index enforces at most one default per target field within each
global/project/personal ownership scope on both supported backends.
"""
from alembic import op
import sqlalchemy as sa

revision = "d2e3f4a5b6c7"
down_revision = "b6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    inspector = _inspect(op.get_bind())
    if "tm_text_templates" in inspector.get_table_names():
        return
    op.create_table(
        "tm_text_templates",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("target_field", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("project_id", sa.String(32),
                  sa.ForeignKey("tm_projects.id"), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"),
                  nullable=True),
        sa.Column("scope_owner_key", sa.String(80), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("updated_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope_owner_key", "target_field", "name",
                            name="uq_tm_text_template_owner_target_name"),
        sa.CheckConstraint(
            "scope IN ('global', 'project', 'personal')",
            name="ck_tm_text_template_scope"),
        sa.CheckConstraint(
            "target_field IN ('case_summary', 'case_preconditions', "
            "'case_postconditions', 'step_action', 'step_expected', "
            "'requirement_description', 'plan_description', "
            "'build_description', 'execution_notes')",
            name="ck_tm_text_template_target_field"),
        sa.CheckConstraint(
            "(scope = 'global' AND project_id IS NULL AND user_id IS NULL) OR "
            "(scope = 'project' AND project_id IS NOT NULL AND user_id IS NULL) OR "
            "(scope = 'personal' AND project_id IS NULL AND user_id IS NOT NULL)",
            name="ck_tm_text_template_scope_owner"),
    )
    op.create_index("ix_tm_text_templates_target_field",
                    "tm_text_templates", ["target_field"])
    op.create_index("ix_tm_text_templates_scope", "tm_text_templates",
                    ["scope"])
    op.create_index("ix_tm_text_templates_project_id",
                    "tm_text_templates", ["project_id"])
    op.create_index("ix_tm_text_templates_user_id", "tm_text_templates",
                    ["user_id"])
    op.create_index("ix_tm_text_templates_scope_owner_key",
                    "tm_text_templates", ["scope_owner_key"])
    op.create_index(
        "uq_tm_text_template_single_default", "tm_text_templates",
        ["scope_owner_key", "target_field"], unique=True,
        sqlite_where=sa.text("is_default = 1"),
        postgresql_where=sa.text("is_default"))


def downgrade() -> None:
    op.drop_index("uq_tm_text_template_single_default",
                  table_name="tm_text_templates")
    op.drop_index("ix_tm_text_templates_scope_owner_key",
                  table_name="tm_text_templates")
    op.drop_index("ix_tm_text_templates_user_id",
                  table_name="tm_text_templates")
    op.drop_index("ix_tm_text_templates_project_id",
                  table_name="tm_text_templates")
    op.drop_index("ix_tm_text_templates_scope",
                  table_name="tm_text_templates")
    op.drop_index("ix_tm_text_templates_target_field",
                  table_name="tm_text_templates")
    op.drop_table("tm_text_templates")
