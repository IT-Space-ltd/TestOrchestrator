"""Link Bridge data model (main spec §8/§11).

Cross-workspace references deliberately have no hard foreign keys into
Test Orchestrator tables: either module can be switched off, archived or
retained independently. Object references are typed IDs interpreted by
``link_svc`` through the documented service interface.
"""

import json

from ..extensions import db
from .models import new_id, utcnow

ALL_DELETE_ORPHAN = "all, delete-orphan"

LINK_ACTIVE = "active"
LINK_BROKEN = "broken"
LINK_DETACHED = "detached"
LINK_STATES = (LINK_ACTIVE, LINK_BROKEN, LINK_DETACHED)

LINK_KINDS = ("release", "plan", "case", "suite", "execution")

LINK_SETTING_DEFAULTS = {
    "link_releases": True,
    "link_plans": True,
    "link_cases": True,
    "link_executions": True,
    "run_automated": False,
    "release_mode": "manual",
    "plan_mode": "manual",
    "case_mode": "manual",
    "execution_mode": "manual",
    "result_precedence": "automated",
    "user_mapping": "system_actor",
    "verdict_rule": "all_must_pass",
    "error_status": "blocked",
    "copy_key_artifacts": False,
    "project_every_attempt": False,
    "manual_threshold": 100,
    "automated_threshold": 100,
}


class TMProjectLink(db.Model):
    """Optional reversible one-to-one project bridge (LNK-10).

    Detached rows are history. Uniqueness of the ACTIVE sides is backed
    by nullable active-key columns: portable databases allow multiple
    NULLs while rejecting two active claims for the same project.
    """

    __tablename__ = "tm_project_links"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    tm_project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                              nullable=False, index=True)
    # No FK into TO by design (spec §11 integrity rules).
    to_project_id = db.Column(db.String(32), nullable=False, index=True)
    # Portable one-active-project uniqueness: NULL keys are repeatable,
    # while an active row claims both sides atomically at the database
    # level rather than relying only on request-time validation.
    active_tm_key = db.Column(db.String(32), nullable=True, unique=True)
    active_to_key = db.Column(db.String(32), nullable=True, unique=True)
    state = db.Column(db.String(16), nullable=False, default=LINK_ACTIVE,
                      index=True)
    settings_json = db.Column(db.Text, nullable=False, default="{}")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)
    detached_by = db.Column(db.String(64), nullable=False, default="")
    detached_at = db.Column(db.DateTime(timezone=True), nullable=True)

    tm_project = db.relationship(
        "TMProject",
        backref=db.backref("project_links", cascade=ALL_DELETE_ORPHAN))
    object_links = db.relationship(
        "TMObjectLink", backref="project_link", lazy="select",
        cascade=ALL_DELETE_ORPHAN)
    events = db.relationship(
        "TMLinkEvent", backref="project_link", lazy="select",
        cascade=ALL_DELETE_ORPHAN,
        order_by="TMLinkEvent.created_at")

    def settings(self) -> dict:
        try:
            raw = json.loads(self.settings_json or "{}")
        except ValueError:
            raw = {}
        merged = dict(LINK_SETTING_DEFAULTS)
        merged.update({k: v for k, v in raw.items()
                       if k in LINK_SETTING_DEFAULTS})
        return merged

    def set_settings(self, values: dict) -> None:
        merged = dict(LINK_SETTING_DEFAULTS)
        merged.update({k: v for k, v in values.items()
                       if k in LINK_SETTING_DEFAULTS})
        self.settings_json = json.dumps(merged, sort_keys=True)


class TMObjectLink(db.Model):
    """One typed object reference pair inside an active project bridge."""

    __tablename__ = "tm_object_links"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_link_id = db.Column(
        db.String(32), db.ForeignKey("tm_project_links.id"),
        nullable=False, index=True)
    kind = db.Column(db.String(16), nullable=False, index=True)
    tm_object_type = db.Column(db.String(32), nullable=False)
    tm_object_id = db.Column(db.String(32), nullable=False, index=True)
    to_object_type = db.Column(db.String(32), nullable=False)
    to_object_id = db.Column(db.String(32), nullable=False, index=True)
    state = db.Column(db.String(16), nullable=False, default=LINK_ACTIVE,
                      index=True)
    reason = db.Column(db.String(255), nullable=False, default="")
    ignored = db.Column(db.Boolean, nullable=False, default=False)
    last_verified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)
    detached_by = db.Column(db.String(64), nullable=False, default="")
    detached_at = db.Column(db.DateTime(timezone=True), nullable=True)


class TMLinkEvent(db.Model):
    """Append-only per-link history (LNK-02/LNK-64)."""

    __tablename__ = "tm_link_events"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_link_id = db.Column(
        db.String(32), db.ForeignKey("tm_project_links.id"),
        nullable=False, index=True)
    object_link_id = db.Column(
        db.String(32), db.ForeignKey("tm_object_links.id"), nullable=True,
        index=True)
    event = db.Column(db.String(32), nullable=False, index=True)
    actor = db.Column(db.String(64), nullable=False, default="")
    detail = db.Column(db.String(512), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, index=True)
