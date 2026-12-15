"""Copy engine persistence (delta D1).

Copy runs are operation reports as much as job rows: even the immediate
phase-1 operations keep their selected options, counts, mapping table and
per-item notes so the result remains auditable after the wizard closes.
"""

from ..extensions import db
from .models import new_id, utcnow


class TMCopyRun(db.Model):
    """D1 CopyRun — one preview-confirmed copy operation."""

    __tablename__ = "tm_copy_runs"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    source_project_id = db.Column(
        db.String(32), db.ForeignKey("tm_projects.id"), nullable=False,
        index=True)
    target_project_id = db.Column(
        db.String(32), db.ForeignKey("tm_projects.id"), nullable=False,
        index=True)
    content_mode = db.Column(db.String(32), nullable=False,
                             default="specification")
    options_json = db.Column(db.Text, nullable=False, default="{}")
    status = db.Column(db.String(16), nullable=False, default="queued")
    counts_json = db.Column(db.Text, nullable=False, default="{}")
    error = db.Column(db.Text, nullable=False, default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_by_id = db.Column(db.Integer, nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # CPY-23/53: queued background execution metadata. ``payload_json``
    # stores only the confirmed selection and options (never secrets); the
    # worker rebuilds the dry-run plan before the atomic execution.
    payload_json = db.Column(db.Text, nullable=False, default="")
    progress_total = db.Column(db.Integer, nullable=False, default=0)
    progress_done = db.Column(db.Integer, nullable=False, default=0)
    progress_message = db.Column(db.String(255), nullable=False, default="")
    cancel_requested = db.Column(db.Boolean, nullable=False, default=False)

    items = db.relationship(
        "TMCopyItem", backref="copy_run", cascade="all, delete-orphan",
        order_by="TMCopyItem.position", lazy="select")

    def counts(self) -> dict:
        import json
        try:
            return json.loads(self.counts_json or "{}")
        except (TypeError, ValueError):
            return {}

    def options(self) -> dict:
        import json
        try:
            return json.loads(self.options_json or "{}")
        except (TypeError, ValueError):
            return {}

    def payload(self) -> dict:
        import json
        try:
            return json.loads(self.payload_json or "{}")
        except (TypeError, ValueError):
            return {}


class TMCopyItem(db.Model):
    """D1 CopyItem — one object or dependency outcome in a copy report."""

    __tablename__ = "tm_copy_items"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    copy_run_id = db.Column(
        db.String(32), db.ForeignKey("tm_copy_runs.id"), nullable=False,
        index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    object_type = db.Column(db.String(32), nullable=False, index=True)
    source_identifier = db.Column(db.String(64), nullable=False, default="")
    source_object_id = db.Column(db.String(32), nullable=False, default="")
    new_identifier = db.Column(db.String(64), nullable=False, default="")
    new_object_id = db.Column(db.String(32), nullable=False, default="")
    outcome = db.Column(db.String(16), nullable=False, index=True)
    note = db.Column(db.Text, nullable=False, default="")

    __table_args__ = (
        db.CheckConstraint(
            "outcome IN ('copied', 'reused', 'skipped', 'dropped')",
            name="ck_tm_copy_item_outcome"),
    )
