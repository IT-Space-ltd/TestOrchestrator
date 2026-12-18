"""Durable TM storage migration jobs (delta D19 STO-05)."""

import json

from ..extensions import db
from .models import new_id, utcnow


class TMStorageMigration(db.Model):
    __tablename__ = "tm_storage_migrations"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    # ``*`` means every non-target source; specific values are ArtifactStore
    # ids or the ``local`` product-data-directory pseudo-destination.
    from_destination = db.Column(db.String(64), nullable=False, default="*")
    to_destination = db.Column(db.String(64), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="queued",
                       index=True)
    include_attachments = db.Column(db.Boolean, nullable=False, default=True)
    include_documents = db.Column(db.Boolean, nullable=False, default=False)
    include_baselines = db.Column(db.Boolean, nullable=False, default=False)
    remove_after_verification = db.Column(db.Boolean, nullable=False,
                                          default=False)
    total_count = db.Column(db.Integer, nullable=False, default=0)
    moved_count = db.Column(db.Integer, nullable=False, default=0)
    verified_count = db.Column(db.Integer, nullable=False, default=0)
    failed_count = db.Column(db.Integer, nullable=False, default=0)
    skipped_count = db.Column(db.Integer, nullable=False, default=0)
    resume_count = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=False, default="")
    report_json = db.Column(db.Text, nullable=False, default="{}")
    started_by = db.Column(db.String(64), nullable=False, default="")
    started_by_id = db.Column(db.Integer, nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)
    heartbeat_at = db.Column(db.DateTime(timezone=True), nullable=True)

    items = db.relationship(
        "TMStorageMigrationItem", backref="migration", lazy="select",
        cascade="all, delete-orphan", order_by="TMStorageMigrationItem.created_at")

    def report(self) -> dict:
        try:
            value = json.loads(self.report_json or "{}")
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}


class TMStorageMigrationItem(db.Model):
    __tablename__ = "tm_storage_migration_items"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    migration_id = db.Column(
        db.String(32), db.ForeignKey("tm_storage_migrations.id"),
        nullable=False, index=True)
    object_kind = db.Column(db.String(16), nullable=False)  # attachment|document
    object_id = db.Column(db.String(32), nullable=False)
    project_id = db.Column(db.String(32), nullable=False, default="", index=True)
    filename = db.Column(db.String(255), nullable=False, default="")
    source_destination = db.Column(db.String(64), nullable=False, default="local")
    target_destination = db.Column(db.String(64), nullable=False, default="")
    source_key = db.Column(db.String(512), nullable=False, default="")
    target_key = db.Column(db.String(512), nullable=False, default="")
    checksum_sha256 = db.Column(db.String(64), nullable=False, default="")
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(24), nullable=False, default="pending", index=True)
    error = db.Column(db.Text, nullable=False, default="")
    cleanup_pending = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("migration_id", "object_kind", "object_id",
                            name="uq_tm_storage_migration_object"),
    )


class TMStorageDeletion(db.Model):
    """Durable byte-deletion request (STO-09). The row is written in the
    same transaction that removes or tombstones file metadata, so a crash
    cannot strand the location information needed for retry."""

    __tablename__ = "tm_storage_deletions"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    object_kind = db.Column(db.String(16), nullable=False)  # attachment|document
    object_id = db.Column(db.String(32), nullable=False)
    project_id = db.Column(db.String(32), nullable=False, default="", index=True)
    filename = db.Column(db.String(255), nullable=False, default="")
    storage_destination = db.Column(db.String(64), nullable=False,
                                    default="local")
    storage_path = db.Column(db.String(512), nullable=False, default="")
    status = db.Column(db.String(16), nullable=False, default="pending",
                       index=True)  # pending|completed|failed
    attempts = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        db.UniqueConstraint("object_kind", "object_id",
                            name="uq_tm_storage_deletion_object"),
    )
