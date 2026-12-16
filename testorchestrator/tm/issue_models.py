"""Issue tracker integration data model (main spec §7.13).

The integration deliberately stores references and display metadata only:
credentials stay in the platform credential store and remote tracker state
is re-resolved through the adapter. Link rows are local, permission-scoped
metadata on immutable execution records; they never alter result history.
"""

import json

from ..extensions import db
from .models import new_id, utcnow

TRACKER_LINK_ONLY = "link_only"
TRACKER_REST = "rest"
TRACKER_TYPES = (TRACKER_LINK_ONLY, TRACKER_REST)

SYNC_NOT_REQUIRED = "not_required"
SYNC_PENDING = "pending"
SYNC_SYNCED = "synced"
SYNC_FAILED = "failed"


class TMIssueTrackerConnection(db.Model):
    """ISS-01 administrator-configured external tracker connection.

    ``credential_ref`` is only the name of a credential in the existing
    protected credential store (SEC-05). Adapter URL/field templates are
    configuration, not secret material.
    """

    __tablename__ = "tm_issue_tracker_connections"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    name = db.Column(db.String(128), nullable=False)
    tracker_type = db.Column(db.String(32), nullable=False,
                             default=TRACKER_LINK_ONLY)
    base_url = db.Column(db.String(1024), nullable=False, default="")
    credential_ref = db.Column(db.String(128), nullable=False, default="")
    # Browser/display URL for one issue. ``{issue_id}`` is required for
    # link-only trackers and used as the fallback for REST lookup results.
    issue_url_template = db.Column(db.String(1024), nullable=False,
                                   default="")
    # Generic REST adapter endpoint patterns (relative to base_url unless
    # absolute). Lookup must contain ``{issue_id}``.
    lookup_url_template = db.Column(db.String(1024), nullable=False,
                                    default="")
    create_url_template = db.Column(db.String(1024), nullable=False,
                                    default="")
    # JSON object: {"create": {remote field: template},
    #               "response": {"external_id": "key", ...}}
    field_mapping_json = db.Column(db.Text, nullable=False, default="{}")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("name",
                            name="uq_tm_issue_tracker_connections_name"),
    )

    def field_mapping(self) -> dict:
        try:
            value = json.loads(self.field_mapping_json or "{}")
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    @property
    def type_label(self) -> str:
        return "Link only" if self.tracker_type == TRACKER_LINK_ONLY \
            else "Generic REST"


class TMIssueLink(db.Model):
    """One external issue linked from one failed/blocked execution.

    The execution id anchors provenance; the denormalised case id makes
    case-level and report queries indexed and avoids inferring ownership
    through mutable plan entries. Remote summary/status are display cache
    fields updated by explicit or initial sync attempts.
    """

    __tablename__ = "tm_issue_links"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    connection_id = db.Column(
        db.String(32), db.ForeignKey("tm_issue_tracker_connections.id"),
        nullable=False, index=True)
    execution_id = db.Column(db.String(32), db.ForeignKey("tm_executions.id"),
                             nullable=False, index=True)
    case_id = db.Column(db.String(32), db.ForeignKey("tm_test_cases.id"),
                        nullable=False, index=True)
    external_id = db.Column(db.String(255), nullable=False)
    url = db.Column(db.String(1024), nullable=False, default="")
    summary = db.Column(db.String(512), nullable=False, default="")
    status = db.Column(db.String(128), nullable=False, default="")
    sync_state = db.Column(db.String(32), nullable=False,
                           default=SYNC_PENDING)
    sync_error = db.Column(db.String(512), nullable=False, default="")
    sync_attempts = db.Column(db.Integer, nullable=False, default=0)
    last_sync_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    connection = db.relationship("TMIssueTrackerConnection", lazy="joined")
    execution = db.relationship("TMExecution", lazy="joined")
    case = db.relationship("TMTestCase", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("execution_id", "connection_id", "external_id",
                            name="uq_tm_issue_link_execution_external"),
    )

    @property
    def display_label(self) -> str:
        parts = [self.external_id]
        if self.summary:
            parts.append(self.summary)
        return " — ".join(parts)

    @property
    def sync_label(self) -> str:
        return {
            SYNC_NOT_REQUIRED: "link only",
            SYNC_PENDING: "not synced",
            SYNC_SYNCED: "synced",
            SYNC_FAILED: "sync failed",
        }.get(self.sync_state, self.sync_state)


def active_connection_for_project(project):
    """ISS-02/OPT-01: the single active connection assigned to a project,
    or None when the feature/assignment is disabled."""
    if not getattr(project, "opt_issue_tracker", False):
        return None
    connection_id = getattr(project, "issue_tracker_connection_id", None)
    if not connection_id:
        return None
    connection = db.session.get(TMIssueTrackerConnection, connection_id)
    if connection is None or not connection.active:
        return None
    return connection
