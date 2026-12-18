"""Code repository connection and per-version script-link models (Delta2 CTR).

Repository credentials stay in the platform credential store. Arktos Firn
repository bindings are referenced by id as a reuse source rather than copied
into TM-owned secret material; script links themselves are immutable-version
content metadata and contain no credentials.
"""

from ..extensions import db
from .models import new_id, utcnow

ALL_DELETE_ORPHAN = "all, delete-orphan"

REPO_GITHUB = "github"
REPO_GITLAB = "gitlab"
REPO_BITBUCKET = "bitbucket"
REPO_GENERIC = "generic_git"
REPOSITORY_TYPES = (REPO_GITHUB, REPO_GITLAB, REPO_BITBUCKET, REPO_GENERIC)
REPOSITORY_TYPE_LABELS = {
    REPO_GITHUB: "GitHub",
    REPO_GITLAB: "GitLab",
    REPO_BITBUCKET: "Bitbucket",
    REPO_GENERIC: "Generic Git web URL",
}

REF_BRANCH = "branch"
REF_TAG = "tag"
REF_COMMIT = "commit"
REF_TYPES = (REF_BRANCH, REF_TAG, REF_COMMIT)

CHECK_UNKNOWN = "unknown"
CHECK_PRESENT = "present"
CHECK_MISSING = "missing"
CHECK_ERROR = "error"
CHECK_STATES = (CHECK_UNKNOWN, CHECK_PRESENT, CHECK_MISSING, CHECK_ERROR)


class TMRepositoryConnection(db.Model):
    """CTR-01 administrator-defined reusable repository connection.

    ``firn_binding_id`` is a deliberate soft reference to Arktos Firn's
    GitBinding. It reuses that binding's URL/default ref/credential reference
    when the corresponding local override is blank, while preserving the
    module boundary rule that TM does not own Firn rows.
    """

    __tablename__ = "tm_repository_connections"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    name = db.Column(db.String(128), nullable=False, unique=True)
    repository_type = db.Column(db.String(32), nullable=False,
                                default=REPO_GENERIC)
    repository_url = db.Column(db.String(1024), nullable=False, default="")
    default_ref = db.Column(db.String(255), nullable=False, default="")
    credential_ref = db.Column(db.String(128), nullable=False, default="")
    firn_binding_id = db.Column(db.String(32), nullable=True, index=True)
    file_url_template = db.Column(db.String(1024), nullable=False, default="")
    tls_verify = db.Column(db.Boolean, nullable=False, default=True)
    allow_private_network = db.Column(db.Boolean, nullable=False, default=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    project_bindings = db.relationship(
        "TMRepositoryProjectBinding", backref="connection", lazy="select",
        cascade=ALL_DELETE_ORPHAN)

    @property
    def type_label(self) -> str:
        return REPOSITORY_TYPE_LABELS.get(self.repository_type,
                                          self.repository_type)


class TMRepositoryProjectBinding(db.Model):
    """CTR-02 project-level permission to use one repository connection."""

    __tablename__ = "tm_repository_project_bindings"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    connection_id = db.Column(
        db.String(32), db.ForeignKey("tm_repository_connections.id"),
        nullable=False, index=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    project = db.relationship("TMProject", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("project_id", "connection_id",
                            name="uq_tm_repo_project_connection"),
    )


class TMCaseScriptLink(db.Model):
    """CTR-03/04 one script link owned by one exact test-case version."""

    __tablename__ = "tm_case_script_links"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    version_id = db.Column(
        db.String(32), db.ForeignKey("tm_test_case_versions.id"),
        nullable=False, index=True)
    connection_id = db.Column(
        db.String(32), db.ForeignKey("tm_repository_connections.id"),
        nullable=False, index=True)
    path = db.Column(db.String(512), nullable=False)
    ref_type = db.Column(db.String(16), nullable=False, default=REF_BRANCH)
    ref_value = db.Column(db.String(255), nullable=False)
    # CTR-05 provenance through the existing Link Bridge. The object-link
    # row is a TM-owned FK; the discovered-item id remains a soft cross-module
    # reference because Firn inventory is independently owned.
    automation_link_id = db.Column(
        db.String(32), db.ForeignKey("tm_object_links.id"), nullable=True,
        index=True)
    discovered_item_id = db.Column(db.String(32), nullable=False, default="")
    last_check_state = db.Column(db.String(16), nullable=False,
                                 default=CHECK_UNKNOWN)
    last_check_message = db.Column(db.String(255), nullable=False, default="")
    last_checked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    version = db.relationship(
        "TMTestCaseVersion", backref=db.backref(
            "script_links", cascade=ALL_DELETE_ORPHAN, lazy="select"))
    connection = db.relationship("TMRepositoryConnection", lazy="joined")
    automation_link = db.relationship("TMObjectLink", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("version_id", "connection_id", "path",
                            "ref_type", "ref_value",
                            name="uq_tm_case_script_link_version_target"),
    )
