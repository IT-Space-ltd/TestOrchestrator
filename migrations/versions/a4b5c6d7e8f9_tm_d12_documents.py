"""TM generated document jobs and artifacts (delta D12)

Revision ID: a4b5c6d7e8f9
Revises: f0a1b2c3d4e5
Create Date: 2026-12-16

Additive only: introduces generated document metadata used for background
creation, permission-checked download and optional retained artifacts. No
existing rows or tables are rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "a4b5c6d7e8f9"
down_revision = "f0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_generated_documents" not in existing:
        op.create_table(
            "tm_generated_documents",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("plan_id", sa.String(32),
                      sa.ForeignKey("tm_plans.id"), nullable=True),
            sa.Column("kind", sa.String(48), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("format", sa.String(16), nullable=False),
            sa.Column("status", sa.String(16), nullable=False,
                      server_default="queued"),
            sa.Column("filename", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("content_type", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("size_bytes", sa.Integer(), nullable=True),
            sa.Column("checksum_sha256", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("storage_path", sa.String(512), nullable=True),
            sa.Column("options_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("keep_file", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("error", sa.Text(), nullable=False,
                      server_default=""),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_by_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True),
                      nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True),
                      nullable=True),
            sa.Column("downloaded_at", sa.DateTime(timezone=True),
                      nullable=True),
            sa.UniqueConstraint("storage_path",
                                name="uq_tm_generated_documents_path"),
        )
        op.create_index("ix_tm_generated_documents_project_id",
                        "tm_generated_documents", ["project_id"])
        op.create_index("ix_tm_generated_documents_plan_id",
                        "tm_generated_documents", ["plan_id"])
        op.create_index("ix_tm_generated_documents_kind",
                        "tm_generated_documents", ["kind"])
        op.create_index("ix_tm_generated_documents_status",
                        "tm_generated_documents", ["status"])
        op.create_index("ix_tm_generated_documents_created_by_id",
                        "tm_generated_documents", ["created_by_id"])


def downgrade() -> None:
    op.drop_table("tm_generated_documents")
