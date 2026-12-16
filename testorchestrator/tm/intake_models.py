"""Automated result-intake projection ledger (main spec §8.6).

The Test Orchestrator execution remains the authority for automated
results (SYN-04). These rows are the durable projection/intake log: they
make publication idempotent, expose unmapped results, and preserve the
exact TO result identity without copying evidence payloads into TM.
"""

import json

from ..extensions import db
from .models import new_id, utcnow


class TMResultIntakeRun(db.Model):
    """One manual or automatic projection run (LNK-49)."""

    __tablename__ = "tm_result_intake_runs"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_link_id = db.Column(
        db.String(32), db.ForeignKey("tm_project_links.id"),
        nullable=False, index=True)
    # Deliberately no hard cross-module foreign key (spec §11 integrity
    # rules); the TO execution can be retained independently.
    to_execution_id = db.Column(db.String(32), nullable=False, index=True)
    tm_plan_id = db.Column(db.String(32), db.ForeignKey("tm_plans.id"),
                           nullable=True, index=True)
    tm_build_id = db.Column(db.String(32), db.ForeignKey("tm_builds.id"),
                            nullable=True, index=True)
    mode = db.Column(db.String(16), nullable=False, default="manual",
                     index=True)  # manual|automatic
    status = db.Column(db.String(16), nullable=False, default="running",
                       index=True)  # running|completed|failed
    actor = db.Column(db.String(64), nullable=False, default="")
    projected_count = db.Column(db.Integer, nullable=False, default=0)
    updated_count = db.Column(db.Integer, nullable=False, default=0)
    skipped_count = db.Column(db.Integer, nullable=False, default=0)
    unmapped_count = db.Column(db.Integer, nullable=False, default=0)
    error_count = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)

    project_link = db.relationship("TMProjectLink")
    plan = db.relationship("TMPlan")
    build = db.relationship("TMBuild")
    items = db.relationship(
        "TMResultIntakeItem", backref="run", lazy="select",
        cascade="all, delete-orphan", order_by="TMResultIntakeItem.created_at")


class TMResultIntakeItem(db.Model):
    """Per-result/per-case projection outcome.

    ``tm_case_id`` is an empty string for unmapped rows so the portable
    uniqueness constraint really prevents duplicate projections (SQL NULLs
    would not compare equal). The tuple is the LNK-40 result link.
    """

    __tablename__ = "tm_result_intake_items"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    run_id = db.Column(
        db.String(32), db.ForeignKey("tm_result_intake_runs.id"),
        nullable=False, index=True)
    project_link_id = db.Column(db.String(32), nullable=False, index=True)
    to_execution_id = db.Column(db.String(32), nullable=False, index=True)
    to_result_id = db.Column(db.String(32), nullable=False, index=True)
    discovered_item_id = db.Column(db.String(32), nullable=False, default="",
                                   index=True)
    tm_case_id = db.Column(db.String(32), nullable=False, default="",
                           index=True)
    tm_execution_id = db.Column(db.String(32), nullable=False, default="",
                                index=True)
    action = db.Column(db.String(16), nullable=False, default="skipped",
                       index=True)  # projected|updated|skipped|unmapped|error
    message = db.Column(db.String(512), nullable=False, default="")
    payload_json = db.Column(db.Text, nullable=False, default="{}")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint(
            "project_link_id", "to_execution_id", "to_result_id",
            "tm_case_id", name="uq_tm_intake_result_case"),
    )

    def payload(self) -> dict:
        try:
            return json.loads(self.payload_json or "{}")
        except ValueError:
            return {}
