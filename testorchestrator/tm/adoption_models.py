"""Durable VER-25 plan-version adoption operation records."""

from ..extensions import db
from .models import new_id, utcnow


class TMAdoptionRun(db.Model):
    """One confirmed adoption operation against one plan.

    Project and plan object ids are deliberately stored without hard foreign
    keys: this is an append-only audit artifact and must remain readable even
    when the referenced plan later reaches the end of its lifecycle. The
    denormalised plan identifier keeps the row self-explanatory in exports and
    forensic queries.
    """

    __tablename__ = "tm_adoption_runs"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), nullable=False, index=True)
    plan_id = db.Column(db.String(32), nullable=False, index=True)
    plan_identifier = db.Column(db.String(32), nullable=False, default="")
    actor = db.Column(db.String(64), nullable=False, default="")
    # browser | api | approval (VER-26 automatic approval-time adoption)
    source = db.Column(db.String(16), nullable=False, default="browser",
                       index=True)
    entry_count = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, index=True)

    entries = db.relationship(
        "TMAdoptionRunEntry", backref="adoption_run", lazy="select",
        cascade="all, delete-orphan", order_by="TMAdoptionRunEntry.position")


class TMAdoptionRunEntry(db.Model):
    """Immutable per-entry line belonging to one VER-25 adoption run.

    Object ids are audit references, not lifecycle-coupled foreign keys. The
    denormalised identifier and version numbers are the durable list required
    by VER-25 even if the entry or case is later detached or deleted.
    """

    __tablename__ = "tm_adoption_run_entries"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    adoption_run_id = db.Column(
        db.String(32), db.ForeignKey("tm_adoption_runs.id"), nullable=False,
        index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    plan_entry_id = db.Column(db.String(32), nullable=False, index=True)
    case_id = db.Column(db.String(32), nullable=False, index=True)
    case_identifier = db.Column(db.String(64), nullable=False, default="")
    from_version_id = db.Column(db.String(32), nullable=False, default="")
    from_version = db.Column(db.Integer, nullable=False, default=0)
    to_version_id = db.Column(db.String(32), nullable=False, default="")
    to_version = db.Column(db.Integer, nullable=False, default=0)
    comparison_url = db.Column(db.String(512), nullable=False, default="")

    __table_args__ = (
        db.UniqueConstraint("adoption_run_id", "position",
                            name="uq_tm_adoption_run_entry_position"),
    )
