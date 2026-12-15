"""Test Management requirements (spec §7.4)

Revision ID: v1w2x3y4z5a6
Revises: u5v6w7x8y9z0
Create Date: 2026-12-16

Additive only.
"""
from alembic import op
import sqlalchemy as sa

revision = "v1w2x3y4z5a6"
down_revision = "u5v6w7x8y9z0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_requirement_groups" not in existing:
        op.create_table(
            "tm_requirement_groups",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("parent_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_groups.id"),
                      nullable=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("order", sa.Integer, nullable=False,
                      server_default="0"),
        )
        op.create_index("ix_tm_requirement_groups_project_id",
                        "tm_requirement_groups", ["project_id"])
    if "tm_requirements" not in existing:
        op.create_table(
            "tm_requirements",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("group_id", sa.String(32),
                      sa.ForeignKey("tm_requirement_groups.id"),
                      nullable=True),
            sa.Column("identifier", sa.String(32), nullable=False,
                      unique=True),
            sa.Column("type",
                      sa.Enum("functional", "non_functional", "constraint",
                              "interface", "other",
                              name="tmrequirementtype"), nullable=False,
                      server_default="functional"),
            sa.Column("status",
                      sa.Enum("draft", "valid", "implemented",
                              "not_testable", "obsolete",
                              name="tmrequirementstatus"), nullable=False,
                      server_default="draft"),
            sa.Column("priority", sa.String(16), nullable=False,
                      server_default="medium"),
            sa.Column("owner", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("external_ref", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("current_version", sa.Integer, nullable=False,
                      server_default="1"),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
        )
        op.create_index("ix_tm_requirements_project_id", "tm_requirements",
                        ["project_id"])
        op.create_index("ix_tm_requirements_group_id", "tm_requirements",
                        ["group_id"])
    if "tm_requirement_versions" not in existing:
        op.create_table(
            "tm_requirement_versions",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("requirement_id", sa.String(32),
                      sa.ForeignKey("tm_requirements.id"), nullable=False),
            sa.Column("version", sa.Integer, nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("description", sa.Text, nullable=False,
                      server_default=""),
            sa.Column("author", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("change_note", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("requirement_id", "version",
                                name="uq_tm_reqversion_req_version"),
        )
        op.create_index("ix_tm_requirement_versions_requirement_id",
                        "tm_requirement_versions", ["requirement_id"])
    if "tm_req_case_links" not in existing:
        op.create_table(
            "tm_req_case_links",
            sa.Column("requirement_id", sa.String(32),
                      sa.ForeignKey("tm_requirements.id"), primary_key=True),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), primary_key=True),
        )
        op.create_index("ix_tm_req_case_links_case_id",
                        "tm_req_case_links", ["case_id"])


def downgrade() -> None:
    op.drop_table("tm_req_case_links")
    op.drop_table("tm_requirement_versions")
    op.drop_table("tm_requirements")
    op.drop_table("tm_requirement_groups")
