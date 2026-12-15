"""Test Management specification tree: suites, cases, versions, steps

Revision ID: a6b7c8d9e0f1
Revises: f5a6b7c8d9e0
Create Date: 2026-12-15

Additive only — four new tables (spec §7.3/§11): tm_suites (nested,
ordered), tm_test_cases (immutable identifier, not-automatable flag),
tm_test_case_versions (immutable content versions, VER-01), tm_steps
(ordered action/expected pairs).
"""
from alembic import op
import sqlalchemy as sa

revision = "a6b7c8d9e0f1"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_suites" not in existing:
        op.create_table(
            "tm_suites",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("parent_id", sa.String(32),
                      sa.ForeignKey("tm_suites.id"), nullable=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False,
                      server_default=""),
            sa.Column("order", sa.Integer(), nullable=False,
                      server_default="0"),
        )
        op.create_index("ix_tm_suites_project_id", "tm_suites",
                        ["project_id"])
        op.create_index("ix_tm_suites_parent_id", "tm_suites",
                        ["parent_id"])
    if "tm_test_cases" not in existing:
        op.create_table(
            "tm_test_cases",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("suite_id", sa.String(32),
                      sa.ForeignKey("tm_suites.id"), nullable=True),
            sa.Column("identifier", sa.String(32), nullable=False),
            sa.Column("execution_type",
                      sa.Enum("manual", "automated", "both",
                              name="tmexecutiontype"),
                      nullable=False, server_default="manual"),
            sa.Column("importance",
                      sa.Enum("high", "medium", "low", name="tmimportance"),
                      nullable=False, server_default="medium"),
            sa.Column("status",
                      sa.Enum("draft", "ready_for_review", "in_review",
                              "rework", "approved", "obsolete", "future",
                              name="tmmainstatus"),
                      nullable=False, server_default="draft"),
            sa.Column("owner", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("estimated_minutes", sa.Integer(), nullable=True),
            sa.Column("order", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("current_version", sa.Integer(), nullable=False,
                      server_default="1"),
            sa.Column("not_automatable", sa.Boolean(), nullable=False,
                      server_default="0"),
            sa.Column("not_automatable_reason", sa.String(255),
                      nullable=False, server_default=""),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("project_id", "identifier",
                                name="uq_tm_case_project_identifier"),
        )
        op.create_index("ix_tm_test_cases_project_id", "tm_test_cases",
                        ["project_id"])
        op.create_index("ix_tm_test_cases_suite_id", "tm_test_cases",
                        ["suite_id"])
        op.create_index("ix_tm_test_cases_identifier", "tm_test_cases",
                        ["identifier"])
    if "tm_test_case_versions" not in existing:
        op.create_table(
            "tm_test_case_versions",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False,
                      server_default=""),
            sa.Column("preconditions", sa.Text(), nullable=False,
                      server_default=""),
            sa.Column("author", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("change_note", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("case_id", "version",
                                name="uq_tm_caseversion_case_version"),
        )
        op.create_index("ix_tm_test_case_versions_case_id",
                        "tm_test_case_versions", ["case_id"])
    if "tm_steps" not in existing:
        op.create_table(
            "tm_steps",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("version_id", sa.String(32),
                      sa.ForeignKey("tm_test_case_versions.id"),
                      nullable=False),
            sa.Column("order", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("action", sa.Text(), nullable=False,
                      server_default=""),
            sa.Column("expected", sa.Text(), nullable=False,
                      server_default=""),
        )
        op.create_index("ix_tm_steps_version_id", "tm_steps",
                        ["version_id"])


def downgrade() -> None:
    op.drop_table("tm_steps")
    op.drop_table("tm_test_case_versions")
    op.drop_table("tm_test_cases")
    op.drop_table("tm_suites")
