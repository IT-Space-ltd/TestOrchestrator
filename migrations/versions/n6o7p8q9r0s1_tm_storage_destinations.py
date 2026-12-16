"""TM attachment/generated-document storage destinations (delta D19)

Revision ID: n6o7p8q9r0s1
Revises: m5n6o7p8q9r0
Create Date: 2026-12-16

Additive only: records the destination holding each TM file and introduces
resumable storage-migration job/report tables. Existing files are the
product-data-directory local baseline, so the additive server default
``local`` preserves their current location semantics without rewriting data.
"""
from alembic import op
import sqlalchemy as sa

revision = "n6o7p8q9r0s1"
down_revision = "m5n6o7p8q9r0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    bind = op.get_bind()
    inspector = _inspect(bind)
    existing = set(inspector.get_table_names())

    if "tm_attachments" in existing:
        cols = {c["name"] for c in inspector.get_columns("tm_attachments")}
        if "storage_destination" not in cols:
            op.add_column(
                "tm_attachments",
                sa.Column("storage_destination", sa.String(64), nullable=False,
                          server_default="local"))
        indexes = {ix["name"] for ix in inspector.get_indexes("tm_attachments")}
        if "ix_tm_attachments_storage_destination" not in indexes:
            op.create_index("ix_tm_attachments_storage_destination",
                            "tm_attachments", ["storage_destination"])

    if "tm_generated_documents" in existing:
        cols = {c["name"] for c in inspector.get_columns("tm_generated_documents")}
        if "storage_destination" not in cols:
            op.add_column(
                "tm_generated_documents",
                sa.Column("storage_destination", sa.String(64), nullable=False,
                          server_default="local"))
        if "file_deleted" not in cols:
            op.add_column(
                "tm_generated_documents",
                sa.Column("file_deleted", sa.Boolean(), nullable=False,
                          server_default=sa.false()))
        indexes = {ix["name"] for ix in inspector.get_indexes("tm_generated_documents")}
        if "ix_tm_generated_documents_storage_destination" not in indexes:
            op.create_index("ix_tm_generated_documents_storage_destination",
                            "tm_generated_documents", ["storage_destination"])

    if "tm_storage_migrations" not in existing:
        op.create_table(
            "tm_storage_migrations",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("from_destination", sa.String(64), nullable=False,
                      server_default="*"),
            sa.Column("to_destination", sa.String(64), nullable=False),
            sa.Column("status", sa.String(24), nullable=False,
                      server_default="queued"),
            sa.Column("include_attachments", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("include_documents", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("remove_after_verification", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("total_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("moved_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("verified_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("failed_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("skipped_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("resume_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("report_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("started_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("started_by_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_tm_storage_migrations_status",
                        "tm_storage_migrations", ["status"])
        op.create_index("ix_tm_storage_migrations_started_by_id",
                        "tm_storage_migrations", ["started_by_id"])

    if "tm_storage_deletions" not in existing:
        op.create_table(
            "tm_storage_deletions",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("object_kind", sa.String(16), nullable=False),
            sa.Column("object_id", sa.String(32), nullable=False),
            sa.Column("project_id", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("filename", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("storage_destination", sa.String(64), nullable=False,
                      server_default="local"),
            sa.Column("storage_path", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("status", sa.String(16), nullable=False,
                      server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("object_kind", "object_id",
                                name="uq_tm_storage_deletion_object"),
        )
        op.create_index("ix_tm_storage_deletions_project_id",
                        "tm_storage_deletions", ["project_id"])
        op.create_index("ix_tm_storage_deletions_status",
                        "tm_storage_deletions", ["status"])

    if "tm_storage_migration_items" not in existing:
        op.create_table(
            "tm_storage_migration_items",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("migration_id", sa.String(32),
                      sa.ForeignKey("tm_storage_migrations.id"), nullable=False),
            sa.Column("object_kind", sa.String(16), nullable=False),
            sa.Column("object_id", sa.String(32), nullable=False),
            sa.Column("project_id", sa.String(32), nullable=False,
                      server_default=""),
            sa.Column("filename", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("source_destination", sa.String(64), nullable=False,
                      server_default="local"),
            sa.Column("target_destination", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("source_key", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("target_key", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("checksum_sha256", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("size_bytes", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("status", sa.String(24), nullable=False,
                      server_default="pending"),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("cleanup_pending", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("migration_id", "object_kind", "object_id",
                                name="uq_tm_storage_migration_object"),
        )
        op.create_index("ix_tm_storage_migration_items_migration_id",
                        "tm_storage_migration_items", ["migration_id"])
        op.create_index("ix_tm_storage_migration_items_project_id",
                        "tm_storage_migration_items", ["project_id"])
        op.create_index("ix_tm_storage_migration_items_status",
                        "tm_storage_migration_items", ["status"])


def downgrade() -> None:
    op.drop_table("tm_storage_migration_items")
    op.drop_table("tm_storage_deletions")
    op.drop_table("tm_storage_migrations")
    op.drop_index("ix_tm_generated_documents_storage_destination",
                  table_name="tm_generated_documents")
    op.drop_column("tm_generated_documents", "file_deleted")
    op.drop_column("tm_generated_documents", "storage_destination")
    op.drop_index("ix_tm_attachments_storage_destination",
                  table_name="tm_attachments")
    op.drop_column("tm_attachments", "storage_destination")
