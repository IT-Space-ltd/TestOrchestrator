"""External requirement source persistence (Delta2 ERS).

Rows in this module are local synchronization state and run history only.
Remote systems remain the master for mapped requirement fields; credentials
continue to live exclusively in the platform secrets store.
"""

import json

from ..extensions import db
from .models import new_id, utcnow

SOURCE_JIRA = "jira"
SOURCE_GITHUB = "github"
SOURCE_GITLAB = "gitlab"
SOURCE_REDMINE = "redmine"
SOURCE_GENERIC_REST = "generic_rest"
SOURCE_TYPES = (
    SOURCE_JIRA, SOURCE_GITHUB, SOURCE_GITLAB, SOURCE_REDMINE,
    SOURCE_GENERIC_REST,
)
SOURCE_TYPE_LABELS = {
    SOURCE_JIRA: "Jira",
    SOURCE_GITHUB: "GitHub Issues",
    SOURCE_GITLAB: "GitLab Issues",
    SOURCE_REDMINE: "Redmine",
    SOURCE_GENERIC_REST: "Generic REST",
}

RUN_PREVIEW = "preview"
RUN_COMPLETED = "completed"
RUN_FAILED = "failed"
RUN_STATUSES = (RUN_PREVIEW, RUN_COMPLETED, RUN_FAILED)

OUTCOME_CREATE = "create"
OUTCOME_CHANGE = "change"
OUTCOME_OBSOLETE = "obsolete"
OUTCOME_UNCHANGED = "unchanged"
OUTCOME_ERROR = "error"
OUTCOMES = (
    OUTCOME_CREATE, OUTCOME_CHANGE, OUTCOME_OBSOLETE, OUTCOME_UNCHANGED,
    OUTCOME_ERROR,
)


def _json_loads(raw, default):
    try:
        return json.loads(raw or "")
    except (TypeError, ValueError):
        return default


class TMRequirementSourceConnection(db.Model):
    """ERS-01 administrator-defined external requirement source.

    ``credential_ref`` is deliberately only the name of a secrets-store
    entry. Reusing the name of an existing tracker credential is supported;
    the plaintext secret is never copied into TM rows.
    """

    __tablename__ = "tm_requirement_source_connections"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    name = db.Column(db.String(128), nullable=False, unique=True)
    source_type = db.Column(db.String(32), nullable=False,
                            default=SOURCE_GENERIC_REST)
    base_url = db.Column(db.String(1024), nullable=False, default="")
    credential_ref = db.Column(db.String(128), nullable=False, default="")
    # Generic REST connections use this template plus the JSON field-mapping
    # profile. Native types keep their documented endpoint construction.
    list_url_template = db.Column(db.String(1024), nullable=False, default="")
    field_mapping_json = db.Column(db.Text, nullable=False, default="{}")
    tls_verify = db.Column(db.Boolean, nullable=False, default=True)
    allow_private_network = db.Column(db.Boolean, nullable=False,
                                      default=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    @property
    def tracker_type(self):
        # The bounded ITG-06 HTTP credential layer keys a few vendor token
        # header names off ``tracker_type``. Requirement sources intentionally
        # reuse that security layer without duplicating credential handling.
        return self.source_type

    @property
    def type_label(self):
        if self.source_type in SOURCE_TYPE_LABELS:
            return SOURCE_TYPE_LABELS[self.source_type]
        try:
            from .ers_svc import extension_requirement_sources
            row = extension_requirement_sources().get(self.source_type)
            if row is not None:
                return row["label"]
        except Exception:
            pass
        return self.source_type

    def field_mapping(self) -> dict:
        value = _json_loads(self.field_mapping_json, {})
        return value if isinstance(value, dict) else {}


class TMRequirementSourceBinding(db.Model):
    """ERS-02 binding of one source query/mapping to one specification."""

    __tablename__ = "tm_requirement_source_bindings"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    specification_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_specifications.id"),
        nullable=False, index=True)
    connection_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_source_connections.id"),
        nullable=False, index=True)
    source_query = db.Column("query", db.String(1024), nullable=False, default="")
    field_mapping_json = db.Column(db.Text, nullable=False, default="{}")
    active = db.Column(db.Boolean, nullable=False, default=True)
    # The first synchronization of a binding is always preview/confirm. A
    # manager may opt into unattended operation only while confirming it.
    preview_required = db.Column(db.Boolean, nullable=False, default=True)
    unattended = db.Column(db.Boolean, nullable=False, default=False)
    schedule_interval_minutes = db.Column(db.Integer, nullable=False,
                                          default=0)
    # Incremented whenever connection/query/mapping semantics change. Sync
    # runs snapshot it so stale previews cannot be confirmed accidentally.
    source_revision = db.Column(db.Integer, nullable=False, default=0)
    next_sync_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_sync_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    project = db.relationship("TMProject", lazy="joined")
    specification = db.relationship("TMRequirementSpecification",
                                    lazy="joined")
    connection = db.relationship("TMRequirementSourceConnection",
                                 lazy="joined")

    def field_mapping(self) -> dict:
        value = _json_loads(self.field_mapping_json, {})
        return value if isinstance(value, dict) else {}


class TMRequirementSourceItem(db.Model):
    """ERS-05 durable source reference for one synchronized requirement."""

    __tablename__ = "tm_requirement_source_items"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    binding_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_source_bindings.id"),
        nullable=False, index=True)
    requirement_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirements.id"), nullable=False,
        index=True)
    external_id = db.Column(db.String(255), nullable=False)
    external_url = db.Column(db.String(1024), nullable=False, default="")
    fingerprint = db.Column(db.String(64), nullable=False, default="")
    last_sync_run_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_sync_runs.id"),
        nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    binding = db.relationship("TMRequirementSourceBinding", lazy="joined")
    requirement = db.relationship("TMRequirement", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("binding_id", "external_id",
                            name="uq_tm_req_source_item_binding_external"),
        db.UniqueConstraint("requirement_id",
                            name="uq_tm_req_source_item_requirement"),
    )


class TMRequirementSyncRun(db.Model):
    """ERS-06 durable synchronization run report."""

    __tablename__ = "tm_requirement_sync_runs"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    binding_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_source_bindings.id"),
        nullable=False, index=True)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    specification_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_specifications.id"),
        nullable=False, index=True)
    trigger = db.Column(db.String(16), nullable=False, default="manual")
    binding_source_revision = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(16), nullable=False, default=RUN_PREVIEW,
                       index=True)
    counts_json = db.Column(db.Text, nullable=False, default="{}")
    error = db.Column(db.Text, nullable=False, default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)
    confirmed_by = db.Column(db.String(64), nullable=False, default="")
    confirmed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    binding = db.relationship("TMRequirementSourceBinding", lazy="joined")
    items = db.relationship(
        "TMRequirementSyncItem", backref="run", lazy="select",
        cascade="all, delete-orphan", order_by="TMRequirementSyncItem.position")

    def counts(self) -> dict:
        value = _json_loads(self.counts_json, {})
        return value if isinstance(value, dict) else {}


class TMRequirementSyncItem(db.Model):
    """One per-item preview/apply outcome in an ERS-06 run log."""

    __tablename__ = "tm_requirement_sync_items"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    run_id = db.Column(db.String(32),
                       db.ForeignKey("tm_requirement_sync_runs.id"),
                       nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    external_id = db.Column(db.String(255), nullable=False, default="")
    title = db.Column(db.String(255), nullable=False, default="")
    outcome = db.Column(db.String(16), nullable=False, index=True)
    message = db.Column(db.Text, nullable=False, default="")
    payload_json = db.Column(db.Text, nullable=False, default="{}")
    requirement_id = db.Column(db.String(32),
                               db.ForeignKey("tm_requirements.id"),
                               nullable=True, index=True)

    requirement = db.relationship("TMRequirement", lazy="joined")

    def payload(self) -> dict:
        value = _json_loads(self.payload_json, {})
        return value if isinstance(value, dict) else {}
