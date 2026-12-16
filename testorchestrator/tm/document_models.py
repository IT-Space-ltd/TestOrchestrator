"""Generated document metadata and local baseline storage (delta D12)."""

import json

from ..extensions import db
from .models import new_id, utcnow


class TMGeneratedDocument(db.Model):
    """One synchronous or worker-generated document/report artifact."""

    __tablename__ = "tm_generated_documents"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    plan_id = db.Column(db.String(32), db.ForeignKey("tm_plans.id"),
                        nullable=True, index=True)
    kind = db.Column(db.String(48), nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    format = db.Column(db.String(16), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="queued",
                       index=True)
    filename = db.Column(db.String(255), nullable=False, default="")
    content_type = db.Column(db.String(128), nullable=False, default="")
    size_bytes = db.Column(db.Integer, nullable=True)
    checksum_sha256 = db.Column(db.String(64), nullable=False, default="")
    storage_path = db.Column(db.String(512), nullable=True, unique=True)
    storage_destination = db.Column(
        db.String(64), nullable=False, default="local", server_default="local",
        index=True)
    # One-shot downloads keep their key/checksum metadata for audit and
    # migration reporting even after the byte object is removed; this flag
    # distinguishes intentional removal from a missing file.
    file_deleted = db.Column(db.Boolean, nullable=False, default=False,
                             server_default=db.false())
    options_json = db.Column(db.Text, nullable=False, default="{}")
    keep_file = db.Column(db.Boolean, nullable=False, default=False)
    error = db.Column(db.Text, nullable=False, default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_by_id = db.Column(db.Integer, nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)
    downloaded_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def payload(self) -> dict:
        try:
            value = json.loads(self.options_json or "{}")
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}
