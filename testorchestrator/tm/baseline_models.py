"""Delta2 BSL baseline metadata and exact-version membership."""

from ..extensions import db
from .models import TM_PLANS_ID_FK, TM_PROJECTS_ID_FK, new_id, utcnow
from .versioning import (register_case_baseline_checker,
                         register_requirement_baseline_checker)

BASELINE_KIND_PLAN = "plan"
BASELINE_KIND_SPECIFICATION = "specification"
BASELINE_KINDS = {BASELINE_KIND_PLAN, BASELINE_KIND_SPECIFICATION}
BASELINE_OBJECT_CASE_VERSION = "case_version"
BASELINE_OBJECT_REQUIREMENT_VERSION = "requirement_version"
BASELINE_STORAGE_DATABASE = "database"
BASELINE_STORAGE_OBJECT = "object"


class TMBaseline(db.Model):
    """One immutable, checksummed plan or specification snapshot.

    The payload itself is gzip-compressed canonical JSON. It can either be
    embedded in ``payload_blob`` (the primary-database default) or stored as
    one object through the existing storage-destination backends. There are
    deliberately no update routes or mutable payload fields exposed by the
    service; metadata corrections are intentionally impossible as well
    because a baseline is a historical record.
    """

    __tablename__ = "tm_baselines"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    plan_id = db.Column(db.String(32), db.ForeignKey(TM_PLANS_ID_FK),
                        nullable=True, index=True)
    kind = db.Column(db.String(24), nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    creator = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    automatic = db.Column(db.Boolean, nullable=False, default=False)
    auto_trigger = db.Column(db.String(32), nullable=False, default="")
    storage_mode = db.Column(db.String(16), nullable=False,
                             default=BASELINE_STORAGE_DATABASE)
    storage_destination = db.Column(db.String(64), nullable=False, default="")
    storage_path = db.Column(db.String(512), nullable=False, default="")
    payload_blob = db.Column(db.LargeBinary, nullable=True)
    payload_format = db.Column(db.String(32), nullable=False,
                               default="gzip-json-v1")
    checksum_sha256 = db.Column(db.String(64), nullable=False, default="")
    size_bytes = db.Column(db.Integer, nullable=False, default=0)

    plan = db.relationship("TMPlan", lazy="joined")
    versions = db.relationship(
        "TMBaselineVersion", backref="baseline", lazy="select",
        cascade="all, delete-orphan")


class TMBaselineVersion(db.Model):
    """Exact version-membership index used by the central VER lock hooks."""

    __tablename__ = "tm_baseline_versions"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    baseline_id = db.Column(db.String(32), db.ForeignKey("tm_baselines.id"),
                            nullable=False, index=True)
    object_type = db.Column(db.String(32), nullable=False)
    object_id = db.Column(db.String(32), nullable=False)
    object_identifier = db.Column(db.String(64), nullable=False, default="")
    object_number = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        db.UniqueConstraint("baseline_id", "object_type", "object_id",
                            name="uq_tm_baseline_version_object"),
        db.Index("ix_tm_baseline_versions_object", "object_type", "object_id"),
    )


def _case_version_membership(version) -> bool:
    return db.session.query(TMBaselineVersion.id).filter_by(
        object_type=BASELINE_OBJECT_CASE_VERSION,
        object_id=version.id).first() is not None


def _requirement_version_membership(version) -> bool:
    return db.session.query(TMBaselineVersion.id).filter_by(
        object_type=BASELINE_OBJECT_REQUIREMENT_VERSION,
        object_id=version.id).first() is not None


register_case_baseline_checker(_case_version_membership)
register_requirement_baseline_checker(_requirement_version_membership)
