"""TM attachments baseline

Revision ID: a1b2c3d4e5f7
Revises: g0h1i2j3k4l5
Create Date: 2026-12-15

Additive only: creates the polymorphic attachment metadata table used by
the local instance-directory attachment store. File bytes intentionally
stay outside the database and outside the web root.
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f7"
down_revision = "g0h1i2j3k4l5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tm_attachments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("tm_projects.id"),
                  nullable=False),
        sa.Column("object_type", sa.String(32), nullable=False),
        sa.Column("object_id", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("checksum_sha256", sa.String(64), nullable=False),
        sa.Column("storage_path", sa.String(512), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("uploaded_by", sa.String(64), nullable=False),
        sa.Column("uploaded_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("file_state", sa.String(16), nullable=False,
                  server_default="stored"),
        sa.Column("pruned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("prune_reason", sa.String(128), nullable=False,
                  server_default=""),
        sa.UniqueConstraint("storage_path", name="uq_tm_attachments_storage_path"),
    )
    op.create_index("ix_tm_attachments_project_id", "tm_attachments",
                    ["project_id"])
    op.create_index("ix_tm_attachments_object_type", "tm_attachments",
                    ["object_type"])
    op.create_index("ix_tm_attachments_object_id", "tm_attachments",
                    ["object_id"])
    op.create_index("ix_tm_attachments_uploaded_by_id", "tm_attachments",
                    ["uploaded_by_id"])
    op.create_index("ix_tm_attachments_object", "tm_attachments",
                    ["object_type", "object_id"])


def downgrade() -> None:
    op.drop_table("tm_attachments")
