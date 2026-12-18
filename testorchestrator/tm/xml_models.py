"""XML exchange mapping profiles and import sessions (Delta2 XCH)."""

from datetime import timedelta

from ..extensions import db
from .models import new_id, utcnow

PROFILE_CASES = "cases"
PROFILE_REQUIREMENTS = "requirements"
PROFILE_RESULTS = "results"
PROFILE_TARGET_TYPES = (PROFILE_CASES, PROFILE_REQUIREMENTS, PROFILE_RESULTS)

SESSION_PREVIEW = "preview"
SESSION_APPLIED = "applied"
SESSION_FAILED = "failed"
SESSION_EXPIRED = "expired"
XML_SESSION_TTL = timedelta(hours=2)


class TMXMLMappingProfile(db.Model):
    """XCH-07 project-scoped foreign-XML field mapping profile.

    ``mapping_json`` is a JSON object whose keys are product field names and
    whose values are deliberately restricted element paths (not arbitrary
    XPath expressions). The service validates both shape and target type.
    """

    __tablename__ = "tm_xml_mapping_profiles"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    target_type = db.Column(db.String(32), nullable=False,
                            default=PROFILE_CASES)
    item_element = db.Column(db.String(512), nullable=False)
    mapping_json = db.Column(db.Text, nullable=False, default="{}")
    description = db.Column(db.Text, nullable=False, default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    project = db.relationship("TMProject", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("project_id", "name",
                            name="uq_tm_xml_mapping_project_name"),
    )


class TMXMLImportSession(db.Model):
    """Two-phase XML import payload plus durable per-object report.

    The uploaded XML/zip bytes are gzip-compressed in the database only for
    the short preview-confirm lifetime. A session is never executed twice;
    its terminal report remains available for auditability and downloadless
    browser/API review.
    """

    __tablename__ = "tm_xml_import_sessions"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    mapping_profile_id = db.Column(
        db.String(32), db.ForeignKey("tm_xml_mapping_profiles.id"),
        nullable=True, index=True)
    filename = db.Column(db.String(255), nullable=False, default="")
    payload_kind = db.Column(db.String(16), nullable=False, default="xml")
    payload_blob = db.Column(db.LargeBinary, nullable=False)
    format_kind = db.Column(db.String(32), nullable=False, default="project")
    policy = db.Column(db.String(32), nullable=False, default="rename")
    unmatched_policy = db.Column(db.String(16), nullable=False,
                                 default="report")
    preview_json = db.Column(db.Text, nullable=False, default="{}")
    report_json = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(16), nullable=False,
                       default=SESSION_PREVIEW, index=True)
    error = db.Column(db.Text, nullable=False, default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    project = db.relationship("TMProject", lazy="joined")
    mapping_profile = db.relationship("TMXMLMappingProfile", lazy="joined")

    __table_args__ = (
        db.Index("ix_tm_xml_import_sessions_project_created",
                 "project_id", "created_at"),
    )
