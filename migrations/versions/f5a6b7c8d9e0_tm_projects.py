"""Test Management projects and membership (spec §7.1, §7.2)

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-15

Additive only — two new tables, no change to existing data:
tm_projects (with per-type identifier sequences, ID-01) and
tm_project_members (project-specific role overrides, ACC-01).
"""
from alembic import op
import sqlalchemy as sa

revision = "f5a6b7c8d9e0"
down_revision = "e4f5a6b7c8d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_projects" not in existing:
        op.create_table(
            "tm_projects",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("code", sa.String(16), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False,
                      server_default=""),
            sa.Column("status", sa.Enum("active", "on_hold", "closed",
                                        "archived", name="tmprojectstatus"),
                      nullable=False, server_default="active"),
            sa.Column("visibility", sa.Enum("private", "internal",
                                            name="tmvisibility"),
                      nullable=False, server_default="private"),
            sa.Column("owner", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("start_date", sa.Date(), nullable=True),
            sa.Column("end_date", sa.Date(), nullable=True),
            sa.Column("tc_seq", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("req_seq", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("plan_seq", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
        )
        op.create_index("ix_tm_projects_code", "tm_projects", ["code"])
    if "tm_project_members" not in existing:
        op.create_table(
            "tm_project_members",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("user_id", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("project_role", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("added_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("added_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("project_id", "user_id",
                                name="uq_tm_member_project_user"),
        )
        op.create_index("ix_tm_project_members_project_id",
                        "tm_project_members", ["project_id"])
        op.create_index("ix_tm_project_members_user_id",
                        "tm_project_members", ["user_id"])


def downgrade() -> None:
    op.drop_table("tm_project_members")
    op.drop_table("tm_projects")
