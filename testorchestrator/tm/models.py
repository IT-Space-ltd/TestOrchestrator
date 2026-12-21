"""Test Management data model (spec §11).

Conceptual entities mapped to the product's conventions. Every TM table
is prefixed ``tm_`` and is created by normal migrations (ARC-04/INF-07).
No TM table holds a hard foreign key into TO tables and vice versa — all
cross-workspace references will go through object links (spec §11
integrity rules), so either module can be switched off or archived
independently.
"""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import validates

from ..extensions import db
from .rich_text import sanitize_markdown_source

ALL_DELETE_ORPHAN = "all, delete-orphan"
TM_PROJECTS_ID_FK = "tm_projects.id"
USERS_ID_FK = "users.id"
TM_COPY_RUNS_ID_FK = "tm_copy_runs.id"
TM_KEYWORDS_ID_FK = "tm_keywords.id"
TM_TEST_CASES_ID_FK = "tm_test_cases.id"
TM_TEST_CASE_VERSIONS_ID_FK = "tm_test_case_versions.id"
TM_REQUIREMENTS_ID_FK = "tm_requirements.id"
TM_PLANS_ID_FK = "tm_plans.id"
RELATED_TO_LABEL = "related to"
DEPENDS_ON_LABEL = "depends on"


def tm_enum_values(enum_cls):
    """Persist the public lowercase values of TM string enums.

    The migration schema, browser forms, XML exchange and REST API all use
    the enum members' values (``functional``), not Python's member names
    (``FUNCTIONAL``). SQLAlchemy needs this explicit values callable;
    otherwise it silently stores and hydrates the incompatible uppercase
    member names.
    """
    return [member.value for member in enum_cls]


def tm_enum(enum_cls):
    """SQLAlchemy enum type using TM's canonical value storage."""
    return db.Enum(enum_cls, values_callable=tm_enum_values)


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow():
    return datetime.now(timezone.utc)


def utcnow_naive():
    """UTC server-clock value for legacy timezone-naive columns."""
    return utcnow().replace(tzinfo=None)


class TMProjectStatus(str, enum.Enum):
    """PRJ-03 — Closed is read-only, Archived is hidden by default and
    restorable."""
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    CLOSED = "closed"
    ARCHIVED = "archived"

    @property
    def label(self) -> str:
        return {
            "active": "Active",
            "on_hold": "On hold",
            "closed": "Closed",
            "archived": "Archived",
        }[self.value]


class TMVisibility(str, enum.Enum):
    """ACC-05 — Private: members only; Internal: any user with Test
    Management access may see the project in read-only mode."""
    PRIVATE = "private"
    INTERNAL = "internal"


class TMProject(db.Model):
    """A project living in the Test Management workspace (§7.1.1). May
    exist with no connection to Test Orchestrator at all — linking is
    optional, explicit and reversible (P4)."""

    __tablename__ = "tm_projects"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    # Short code — unique, used as the prefix for human-readable
    # identifiers (SHOP-TC-0042, ID-01). Format rules are a system
    # setting (§9); validated at write time, never silently altered.
    code = db.Column(db.String(16), nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    status = db.Column(tm_enum(TMProjectStatus), nullable=False,
                       default=TMProjectStatus.ACTIVE)
    visibility = db.Column(tm_enum(TMVisibility), nullable=False,
                           default=TMVisibility.PRIVATE)
    owner = db.Column(db.String(64), nullable=False, default="")
    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)
    # Identifier sequences (ID-01): monotonically increasing per object
    # type, never reused after deletion.
    tc_seq = db.Column(db.Integer, nullable=False, default=0)
    req_seq = db.Column(db.Integer, nullable=False, default=0)
    plan_seq = db.Column(db.Integer, nullable=False, default=0)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    # OPT-01 (delta): per-project feature switches. They only show or
    # hide areas — no data is ever deleted by switching one off.
    opt_requirements = db.Column(db.Boolean, nullable=False, default=True)
    opt_prioritization = db.Column(db.Boolean, nullable=False, default=True)
    opt_automation = db.Column(db.Boolean, nullable=False, default=True)
    opt_platforms = db.Column(db.Boolean, nullable=False, default=True)
    opt_custom_fields = db.Column(db.Boolean, nullable=False, default=True)
    opt_assignments = db.Column(db.Boolean, nullable=False, default=True)
    opt_issue_tracker = db.Column(db.Boolean, nullable=False, default=True)
    opt_inventory = db.Column(db.Boolean, nullable=False, default=True)
    # ISS-02: at most one administrator-configured tracker connection per
    # project. Nullable because the integration and the project option are
    # both optional; the connection row owns the adapter configuration.
    issue_tracker_connection_id = db.Column(
        db.String(32), db.ForeignKey("tm_issue_tracker_connections.id"),
        nullable=True, index=True)
    # ACC-32: when on, Testers see only plan entries assigned to them
    opt_tester_assigned_only = db.Column(db.Boolean, nullable=False,
                                         default=False)
    # WFL/VER (Delta 2): review policy is project-scoped. The legacy
    # module-wide review.require_approved setting remains an installation
    # override so upgraded installations keep their previous behaviour.
    opt_review_required = db.Column(db.Boolean, nullable=False,
                                    default=False)
    # WFL-02 (Delta 2): when on, the author of the current version may not
    # approve that version; another Manager or Admin must perform approval.
    opt_author_approval_disallowed = db.Column(
        db.Boolean, nullable=False, default=False)
    # REL-06 (Delta 2): when on, a case result is blocked while any direct
    # depends-on case is not Passed in the same build and platform. The
    # default remains warning-only for upgraded installations.
    opt_enforce_dependencies = db.Column(
        db.Boolean, nullable=False, default=False)
    # BSL-03 (Delta 2): create an immutable plan baseline automatically
    # when a build is closed or the plan is completed.
    opt_auto_baselines = db.Column(
        db.Boolean, nullable=False, default=False)
    # GX-SIG-04: electronic signatures are opt-in per signable action,
    # except audit review completion/exception resolution whose mandatory
    # signature enforcement is independent of these record-workflow options.
    opt_sign_case_approval = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_requirement_approval = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_plan_approval = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_plan_completion = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_build_closure = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_baseline_creation = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_result_recording = db.Column(
        db.Boolean, nullable=False, default=False)
    opt_sign_result_correction = db.Column(
        db.Boolean, nullable=False, default=False)
    # GX-REV-08: off by default; when enabled a build cannot close until
    # audit entries in its plan/build object scope are covered by completed
    # signed reviews. When off the count remains informational only.
    opt_require_audit_review_before_build_close = db.Column(
        db.Boolean, nullable=False, default=False)

    members = db.relationship("TMProjectMember", backref="project",
                              cascade=ALL_DELETE_ORPHAN, lazy="select")

    @validates("description")
    def _sanitize_project_markdown(self, _key, value):
        return sanitize_markdown_source(value)

    @property
    def is_readonly(self) -> bool:
        return self.status in (TMProjectStatus.CLOSED,
                               TMProjectStatus.ARCHIVED)

    def next_identifier(self, kind: str) -> str:
        """Allocate the next human-readable identifier (ID-01):
        PROJECTCODE-TYPE-NUMBER, zero-padded, never reused. ``kind`` is
        one of TC/REQ/PLAN. Must be called inside the transaction that
        creates the object so a rollback never burns a number."""
        col = {"TC": "tc_seq", "REQ": "req_seq", "PLAN": "plan_seq"}[kind]
        value = getattr(self, col) + 1
        setattr(self, col, value)
        return f"{self.code}-{kind}-{value:04d}"


class TMProjectMember(db.Model):
    """Project membership (ACC-01/04): the user's default TM role applies
    unless a project-specific role is set — a user may therefore hold
    different roles in different projects."""

    __tablename__ = "tm_project_members"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                        nullable=False, index=True)
    # Empty = the user's default TM role applies.
    project_role = db.Column(db.String(32), nullable=False, default="")
    # ACC-30: "all" (default) or "selected" — in the latter case only
    # plans listed in tm_member_plans are visible to this member
    plan_access = db.Column(db.String(16), nullable=False, default="all")
    added_by = db.Column(db.String(64), nullable=False, default="")
    added_at = db.Column(db.DateTime(timezone=True), nullable=False,
                         default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("project_id", "user_id",
                            name="uq_tm_member_project_user"),
    )


class TMSuite(db.Model):
    """Specification tree node (SPEC-01/02): nestable to unlimited depth
    (UI-tested to 10), ordered within its parent."""

    __tablename__ = "tm_suites"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    parent_id = db.Column(db.String(32), db.ForeignKey("tm_suites.id"),
                          nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    # SPEC-41 (delta): long-form details beyond the short description;
    # included in the specification document
    details = db.Column(db.Text, nullable=False, default="")
    order = db.Column(db.Integer, nullable=False, default=0)
    # CPY-31 origin reference (delta D1): immutable provenance for copied
    # objects. Suites have no human-readable ID-01 identifier, so their
    # stable source identifier is the source suite's internal id.
    origin_project_code = db.Column(db.String(16), nullable=True)
    origin_identifier = db.Column(db.String(64), nullable=True)
    origin_version = db.Column(db.Integer, nullable=True)
    origin_copied_at = db.Column(db.DateTime(timezone=True), nullable=True)
    origin_copied_by = db.Column(db.String(64), nullable=True)
    origin_copy_run_id = db.Column(
        db.String(32), db.ForeignKey(TM_COPY_RUNS_ID_FK), nullable=True,
        index=True)

    @validates("description", "details")
    def _sanitize_suite_markdown(self, _key, value):
        return sanitize_markdown_source(value)


class TMMainStatus(str, enum.Enum):
    """Test case status (§7.3.2). The controlled review workflow
    (REV-01) arrives with the depth phase; the values already exist so
    no re-labelling is ever needed."""
    DRAFT = "draft"
    READY_FOR_REVIEW = "ready_for_review"
    IN_REVIEW = "in_review"
    REWORK = "rework"
    APPROVED = "approved"
    OBSOLETE = "obsolete"
    FUTURE = "future"

    @property
    def label(self) -> str:
        return {
            "draft": "Draft", "ready_for_review": "Ready for review",
            "in_review": "In review", "rework": "Rework",
            "approved": "Approved", "obsolete": "Obsolete",
            "future": "Future",
        }[self.value]


class TMExecutionType(str, enum.Enum):
    MANUAL = "manual"
    AUTOMATED = "automated"
    BOTH = "both"

    @property
    def label(self) -> str:
        return {"manual": "Manual", "automated": "Automated",
                "both": "Both"}[self.value]


class TMImportance(str, enum.Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def label(self) -> str:
        return {"high": "High", "medium": "Medium", "low": "Low"}[self.value]


class TMTestCase(db.Model):
    """A described test (§7.3.2): identifier immutable, current content
    lives in versions (VER-01)."""

    __tablename__ = "tm_test_cases"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    suite_id = db.Column(db.String(32), db.ForeignKey("tm_suites.id"),
                         nullable=True, index=True)
    identifier = db.Column(db.String(32), nullable=False, index=True)
    execution_type = db.Column(tm_enum(TMExecutionType), nullable=False,
                               default=TMExecutionType.MANUAL)
    importance = db.Column(tm_enum(TMImportance), nullable=False,
                           default=TMImportance.MEDIUM)
    status = db.Column(tm_enum(TMMainStatus), nullable=False,
                       default=TMMainStatus.DRAFT)
    owner = db.Column(db.String(64), nullable=False, default="")
    estimated_minutes = db.Column(db.Integer, nullable=True)
    order = db.Column(db.Integer, nullable=False, default=0)
    current_version = db.Column(db.Integer, nullable=False, default=1)
    version_seq = db.Column(db.Integer, nullable=False, default=1)
    # Automation coverage (LNK-27): excluded from the coverage
    # denominator when flagged, with a mandatory reason.
    not_automatable = db.Column(db.Boolean, nullable=False, default=False)
    not_automatable_reason = db.Column(db.String(255), nullable=False,
                                       default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    # CPY-31 origin reference: source project/code identifier/version plus
    # copy provenance. Never user-editable; no live synchronisation exists.
    origin_project_code = db.Column(db.String(16), nullable=True)
    origin_identifier = db.Column(db.String(64), nullable=True)
    origin_version = db.Column(db.Integer, nullable=True)
    origin_copied_at = db.Column(db.DateTime(timezone=True), nullable=True)
    origin_copied_by = db.Column(db.String(64), nullable=True)
    origin_copy_run_id = db.Column(
        db.String(32), db.ForeignKey(TM_COPY_RUNS_ID_FK), nullable=True,
        index=True)

    versions = db.relationship(
        "TMTestCaseVersion", backref="case", lazy="select",
        cascade=ALL_DELETE_ORPHAN,
        order_by="TMTestCaseVersion.version")

    __table_args__ = (
        db.UniqueConstraint("project_id", "identifier",
                            name="uq_tm_case_project_identifier"),
    )

    def version_row(self, number: int | None = None):
        want = self.current_version if number is None else number
        for v in self.versions:
            if v.version == want:
                return v
        return None

    @validates("current_version")
    def _sync_case_version_seq(self, _key, value):
        if value and (self.version_seq or 0) < value:
            self.version_seq = value
        return value


class TMCaseRelationType(str, enum.Enum):
    """REL-01 typed test-case relations. Rows are stored once in the
    forward direction and rendered with their inverse at the other end."""

    RELATED_TO = "related_to"
    DEPENDS_ON = "depends_on"
    BLOCKS = "blocks"
    DUPLICATE_OF = "duplicate_of"

    @property
    def label(self):
        return self.forward_label

    @property
    def forward_label(self):
        return {"related_to": RELATED_TO_LABEL,
                "depends_on": DEPENDS_ON_LABEL,
                "blocks": "blocks",
                "duplicate_of": "duplicate of"}[self.value]

    @property
    def inverse_label(self):
        return {"related_to": RELATED_TO_LABEL,
                "depends_on": "required by",
                "blocks": "blocked by",
                "duplicate_of": "has duplicate"}[self.value]


class TMTestCaseRelation(db.Model):
    """REL-02/04: a typed relation between two cases in one project.

    Relations belong to cases rather than versions. One row represents both
    directions; ``case`` sees the forward label and ``related_case`` sees
    the inverse label.
    """

    __tablename__ = "tm_test_case_relations"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    case_id = db.Column(db.String(32), db.ForeignKey(TM_TEST_CASES_ID_FK),
                        nullable=False, index=True)
    related_case_id = db.Column(
        db.String(32), db.ForeignKey(TM_TEST_CASES_ID_FK),
        nullable=False, index=True)
    relation_type = db.Column(
        tm_enum(TMCaseRelationType),
        nullable=False)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    case = db.relationship(
        "TMTestCase", foreign_keys=[case_id], lazy="joined")
    related_case = db.relationship(
        "TMTestCase", foreign_keys=[related_case_id], lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("case_id", "related_case_id", "relation_type",
                            name="uq_tm_case_relation_typed_pair"),
        db.CheckConstraint("case_id <> related_case_id",
                           name="ck_tm_case_relation_not_self"),
    )


class TMTestCaseVersion(db.Model):
    """One immutable version of a test case (VER-01/02/05): executions
    reference the version that was run and are never rewritten."""

    __tablename__ = "tm_test_case_versions"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    case_id = db.Column(db.String(32), db.ForeignKey(TM_TEST_CASES_ID_FK),
                        nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), nullable=False)
    summary = db.Column(db.Text, nullable=False, default="")
    preconditions = db.Column(db.Text, nullable=False, default="")
    # SPEC-40 (delta): postconditions / cleanup, versioned like all content
    postconditions = db.Column(db.Text, nullable=False, default="")
    execution_type = db.Column(tm_enum(TMExecutionType), nullable=False,
                               default=TMExecutionType.MANUAL)
    importance = db.Column(tm_enum(TMImportance), nullable=False,
                           default=TMImportance.MEDIUM)
    author = db.Column(db.String(64), nullable=False, default="")
    change_note = db.Column(db.String(512), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    steps = db.relationship("TMStep", backref="version_row",
                            cascade=ALL_DELETE_ORPHAN, lazy="select",
                            order_by="TMStep.order")
    keyword_links = db.relationship(
        "TMCaseVersionKeyword", backref="version_row",
        cascade=ALL_DELETE_ORPHAN, lazy="select")

    __table_args__ = (
        db.UniqueConstraint("case_id", "version",
                            name="uq_tm_caseversion_case_version"),
    )

    @validates("summary", "preconditions", "postconditions")
    def _sanitize_case_version_markdown(self, _key, value):
        return sanitize_markdown_source(value)


class TMStep(db.Model):
    """Ordered step with action and expected result (§7.3.2)."""

    __tablename__ = "tm_steps"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    version_id = db.Column(db.String(32),
                           db.ForeignKey(TM_TEST_CASE_VERSIONS_ID_FK),
                           nullable=False, index=True)
    order = db.Column(db.Integer, nullable=False, default=0)
    action = db.Column(db.Text, nullable=False, default="")
    expected = db.Column(db.Text, nullable=False, default="")

    @validates("action", "expected")
    def _sanitize_step_markdown(self, _key, value):
        return sanitize_markdown_source(value)


class TMKeyword(db.Model):
    """Keywords are defined per project (KW-01): name unique, optional
    description. Renaming follows all uses; deleting shows usage."""

    __tablename__ = "tm_keywords"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.String(512), nullable=False, default="")

    __table_args__ = (
        db.UniqueConstraint("project_id", "name",
                            name="uq_tm_keyword_project_name"),
    )


class TMCaseVersionKeyword(db.Model):
    """Many-to-many between keywords and test case versions (KWV-01)."""

    __tablename__ = "tm_case_version_keywords"

    keyword_id = db.Column(db.String(32), db.ForeignKey(TM_KEYWORDS_ID_FK),
                           primary_key=True)
    version_id = db.Column(
        db.String(32), db.ForeignKey(TM_TEST_CASE_VERSIONS_ID_FK),
        primary_key=True, index=True)


class TMRequirementKeyword(db.Model):
    """Many-to-many between keywords and requirements (KW-02)."""

    __tablename__ = "tm_requirement_keywords"

    keyword_id = db.Column(db.String(32), db.ForeignKey(TM_KEYWORDS_ID_FK),
                           primary_key=True)
    requirement_id = db.Column(
        db.String(32), db.ForeignKey(TM_REQUIREMENTS_ID_FK),
        primary_key=True, index=True)


class TMPlatform(db.Model):
    """PLAT-01: platforms are defined per project."""

    __tablename__ = "tm_platforms"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.String(512), nullable=False, default="")
    active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.UniqueConstraint("project_id", "name",
                            name="uq_tm_platform_project_name"),
    )


class TMInventoryItem(db.Model):
    """INV-01: a test environment item owned by one project."""

    __tablename__ = "tm_inventory_items"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    address = db.Column(db.String(255), nullable=False, default="")
    purpose = db.Column(db.String(255), nullable=False, default="")
    hardware = db.Column(db.String(512), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    owner_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    owner = db.relationship("User", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("project_id", "name",
                            name="uq_tm_inventory_project_name"),
    )


class TMPlanStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    COMPLETED = "completed"
    ARCHIVED = "archived"

    @property
    def label(self):
        return self.value.capitalize()


class TMPlan(db.Model):
    """PLAN-01: a test plan belongs to one project."""

    __tablename__ = "tm_plans"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    identifier = db.Column(db.String(32), nullable=False, unique=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    status = db.Column(tm_enum(TMPlanStatus), nullable=False,
                       default=TMPlanStatus.DRAFT)
    planned_start = db.Column(db.String(10), nullable=False, default="")
    planned_end = db.Column(db.String(10), nullable=False, default="")
    owner = db.Column(db.String(64), nullable=False, default="")
    # VER-26: opt-in approval-time adoption of newer eligible versions.
    auto_adopt_newer_versions = db.Column(db.Boolean, nullable=False,
                                          default=False)
    created_by = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False,
                           default=utcnow_naive)
    # CPY-31 origin reference for plan copies (phase 3 uses these columns).
    origin_project_code = db.Column(db.String(16), nullable=True)
    origin_identifier = db.Column(db.String(64), nullable=True)
    origin_version = db.Column(db.Integer, nullable=True)
    origin_copied_at = db.Column(db.DateTime(timezone=True), nullable=True)
    origin_copied_by = db.Column(db.String(64), nullable=True)
    origin_copy_run_id = db.Column(
        db.String(32), db.ForeignKey(TM_COPY_RUNS_ID_FK), nullable=True,
        index=True)

    entries = db.relationship("TMPlanEntry", backref="plan",
                              order_by="TMPlanEntry.position",
                              cascade=ALL_DELETE_ORPHAN)
    builds = db.relationship("TMBuild", backref="plan",
                             cascade=ALL_DELETE_ORPHAN)
    milestones = db.relationship("TMMilestone", backref="plan",
                                 cascade=ALL_DELETE_ORPHAN)
    platforms = db.relationship(
        "TMPlatform", secondary="tm_plan_platforms", lazy="joined")

    @validates("description")
    def _sanitize_plan_markdown(self, _key, value):
        return sanitize_markdown_source(value)

    @property
    def is_readonly(self):
        return self.status in (TMPlanStatus.COMPLETED, TMPlanStatus.ARCHIVED)


class TMPlanPlatform(db.Model):
    """PLAT-02: zero or more platforms per plan."""

    __tablename__ = "tm_plan_platforms"

    plan_id = db.Column(db.String(32), db.ForeignKey(TM_PLANS_ID_FK),
                        primary_key=True)
    platform_id = db.Column(db.String(32), db.ForeignKey("tm_platforms.id"),
                            primary_key=True, index=True)


class TMPlanEntry(db.Model):
    """PLAN-02/03: a case pinned into a plan at a fixed version."""

    __tablename__ = "tm_plan_entries"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    plan_id = db.Column(db.String(32), db.ForeignKey(TM_PLANS_ID_FK),
                        nullable=False, index=True)
    case_id = db.Column(db.String(32), db.ForeignKey(TM_TEST_CASES_ID_FK),
                        nullable=False, index=True)
    pinned_version_id = db.Column(
        db.String(32), db.ForeignKey(TM_TEST_CASE_VERSIONS_ID_FK),
        nullable=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    urgency = db.Column(db.String(16), nullable=False, default="")
    detached = db.Column(db.Boolean, nullable=False, default=False)

    __table_args__ = (
        db.UniqueConstraint("plan_id", "case_id",
                            name="uq_tm_plan_entry_case"),
    )


class TMBuildState(str, enum.Enum):
    OPEN = "open"
    CLOSED = "closed"

    @property
    def label(self):
        return self.value.capitalize()


class TMBuild(db.Model):
    """BLD-01: a build belongs to one plan."""

    __tablename__ = "tm_builds"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    plan_id = db.Column(db.String(32), db.ForeignKey(TM_PLANS_ID_FK),
                        nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    release_date = db.Column(db.String(10), nullable=False, default="")
    state = db.Column(tm_enum(TMBuildState), nullable=False,
                      default=TMBuildState.OPEN)
    product_version = db.Column(db.String(128), nullable=False, default="")
    carry_forward = db.Column(db.Boolean, nullable=False, default=False)
    # BLD-02 (Delta 2): independent of state; inactive hides from execution
    # pickers and latest-build defaults but keeps all data. Reports include
    # inactive builds unless explicitly filtered out.
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_by = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False,
                           default=utcnow_naive)

    __table_args__ = (
        db.UniqueConstraint("plan_id", "name",
                            name="uq_tm_build_plan_name"),
    )

    @validates("description")
    def _sanitize_build_markdown(self, _key, value):
        return sanitize_markdown_source(value)


class TMRequirementSpecificationType(str, enum.Enum):
    FUNCTIONAL = "functional"
    NON_FUNCTIONAL = "non_functional"
    CONSTRAINT = "constraint"
    INTERFACE = "interface"
    OTHER = "other"

    @property
    def label(self):
        return {"functional": "Functional",
                "non_functional": "Non-functional",
                "constraint": "Constraint", "interface": "Interface",
                "other": "Other"}[self.value]


class TMRequirementSpecificationStatus(str, enum.Enum):
    """Lifecycle of a requirement specification document (REQ-01)."""

    DRAFT = "draft"
    VALID = "valid"
    IMPLEMENTED = "implemented"
    OBSOLETE = "obsolete"

    @property
    def label(self):
        return {"draft": "Draft", "valid": "Valid",
                "implemented": "Implemented",
                "obsolete": "Obsolete"}[self.value]


class TMRequirementSpecification(db.Model):
    """REQ-01 (delta D8): the document-like top level of the requirement
    tree. Groups and requirements always live inside one specification;
    projects that do not need several use an automatically created
    default specification."""

    __tablename__ = "tm_requirement_specifications"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    scope = db.Column(db.Text, nullable=False, default="")
    acceptance_criteria = db.Column(db.Text, nullable=False, default="",
                                   server_default="")
    type = db.Column(tm_enum(TMRequirementSpecificationType),
                     nullable=False,
                     default=TMRequirementSpecificationType.FUNCTIONAL)
    status = db.Column(tm_enum(TMRequirementSpecificationStatus),
                       nullable=False,
                       default=TMRequirementSpecificationStatus.DRAFT)
    order = db.Column(db.Integer, nullable=False, default=0)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    # CPY-31 origin reference for requirement-specification copies.
    origin_project_code = db.Column(db.String(16), nullable=True)
    origin_identifier = db.Column(db.String(64), nullable=True)
    origin_version = db.Column(db.Integer, nullable=True)
    origin_copied_at = db.Column(db.DateTime(timezone=True), nullable=True)
    origin_copied_by = db.Column(db.String(64), nullable=True)
    origin_copy_run_id = db.Column(
        db.String(32), db.ForeignKey(TM_COPY_RUNS_ID_FK), nullable=True,
        index=True)

    groups = db.relationship(
        "TMRequirementGroup", backref="specification", lazy="select",
        primaryjoin="TMRequirementSpecification.id == "
                    "TMRequirementGroup.specification_id")
    requirements = db.relationship(
        "TMRequirement", backref="specification", lazy="select",
        primaryjoin="TMRequirementSpecification.id == "
                    "TMRequirement.specification_id")

    @validates("scope", "acceptance_criteria")
    def _sanitize_requirement_spec_markdown(self, _key, value):
        return sanitize_markdown_source(value)


class TMRequirementType(str, enum.Enum):
    FUNCTIONAL = "functional"
    NON_FUNCTIONAL = "non_functional"
    CONSTRAINT = "constraint"
    INTERFACE = "interface"
    OTHER = "other"

    @property
    def label(self):
        return {"functional": "Functional",
                "non_functional": "Non-functional",
                "constraint": "Constraint", "interface": "Interface",
                "other": "Other"}[self.value]


class TMRequirementStatus(str, enum.Enum):
    DRAFT = "draft"
    VALID = "valid"
    IMPLEMENTED = "implemented"
    NOT_TESTABLE = "not_testable"
    OBSOLETE = "obsolete"

    @property
    def label(self):
        return {"draft": "Draft", "valid": "Valid",
                "implemented": "Implemented",
                "not_testable": "Not testable",
                "obsolete": "Obsolete"}[self.value]


class TMRequirementGroup(db.Model):
    """REQ-01: containers in the requirement tree."""

    __tablename__ = "tm_requirement_groups"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    specification_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_specifications.id"),
        nullable=True, index=True)
    parent_id = db.Column(db.String(32),
                          db.ForeignKey("tm_requirement_groups.id"),
                          nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    order = db.Column(db.Integer, nullable=False, default=0)
    # CPY-31 origin reference. Groups have no human-readable identifier,
    # so the stable source identifier is the source group's internal id.
    origin_project_code = db.Column(db.String(16), nullable=True)
    origin_identifier = db.Column(db.String(64), nullable=True)
    origin_version = db.Column(db.Integer, nullable=True)
    origin_copied_at = db.Column(db.DateTime(timezone=True), nullable=True)
    origin_copied_by = db.Column(db.String(64), nullable=True)
    origin_copy_run_id = db.Column(
        db.String(32), db.ForeignKey(TM_COPY_RUNS_ID_FK), nullable=True,
        index=True)


class TMRequirement(db.Model):
    """REQ-02: identifier immutable; content versioned (REQ-03)."""

    __tablename__ = "tm_requirements"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    specification_id = db.Column(
        db.String(32), db.ForeignKey("tm_requirement_specifications.id"),
        nullable=True, index=True)
    group_id = db.Column(db.String(32),
                         db.ForeignKey("tm_requirement_groups.id"),
                         nullable=True, index=True)
    identifier = db.Column(db.String(32), nullable=False, unique=True)
    type = db.Column(tm_enum(TMRequirementType), nullable=False,
                     default=TMRequirementType.FUNCTIONAL)
    status = db.Column(tm_enum(TMRequirementStatus), nullable=False,
                       default=TMRequirementStatus.DRAFT)
    priority = db.Column(db.String(16), nullable=False, default="medium")
    owner = db.Column(db.String(64), nullable=False, default="")
    external_ref = db.Column(db.String(512), nullable=False, default="")
    current_version = db.Column(db.Integer, nullable=False, default=1)
    version_seq = db.Column(db.Integer, nullable=False, default=1)
    # REQ tree ordering is preserved by copies (CPY-72). Existing rows use
    # the additive migration default until ordering UI arrives.
    order = db.Column(db.Integer, nullable=False, default=0)
    created_by = db.Column(db.String(64), nullable=False, default="")
    # CPY-31 origin reference for requirement copies.
    origin_project_code = db.Column(db.String(16), nullable=True)
    origin_identifier = db.Column(db.String(64), nullable=True)
    origin_version = db.Column(db.Integer, nullable=True)
    origin_copied_at = db.Column(db.DateTime(timezone=True), nullable=True)
    origin_copied_by = db.Column(db.String(64), nullable=True)
    origin_copy_run_id = db.Column(
        db.String(32), db.ForeignKey(TM_COPY_RUNS_ID_FK), nullable=True,
        index=True)

    def version_row(self, number=None):
        want = self.current_version if number is None else number
        return TMRequirementVersion.query.filter_by(
            requirement_id=self.id, version=want).first()

    @validates("current_version")
    def _sync_requirement_version_seq(self, _key, value):
        if value and (self.version_seq or 0) < value:
            self.version_seq = value
        return value


class TMRequirementVersion(db.Model):
    __tablename__ = "tm_requirement_versions"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    requirement_id = db.Column(db.String(32),
                               db.ForeignKey(TM_REQUIREMENTS_ID_FK),
                               nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    author = db.Column(db.String(64), nullable=False, default="")
    change_note = db.Column(db.String(512), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("requirement_id", "version",
                            name="uq_tm_reqversion_req_version"),
    )

    @validates("description")
    def _sanitize_requirement_version_markdown(self, _key, value):
        return sanitize_markdown_source(value)


class TMRequirementRelationType(str, enum.Enum):
    """REQ-11 typed relations. Direction matters for the first three;
    RELATED and DUPLICATE are symmetric."""

    PARENT_CHILD = "parent_child"
    DEPENDS_ON = "depends_on"
    BLOCKS = "blocks"
    RELATED = "related"
    DUPLICATE = "duplicate"

    @property
    def label(self):
        return {"parent_child": "parent/child",
                "depends_on": DEPENDS_ON_LABEL, "blocks": "blocks",
                "related": "related", "duplicate": "duplicate"}[self.value]

    @property
    def forward_label(self):
        return {"parent_child": "parent of",
                "depends_on": DEPENDS_ON_LABEL, "blocks": "blocks",
                "related": RELATED_TO_LABEL, "duplicate": "duplicates"}[self.value]

    @property
    def inverse_label(self):
        return {"parent_child": "child of",
                "depends_on": "depended on by", "blocks": "blocked by",
                "related": RELATED_TO_LABEL, "duplicate": "duplicates"}[self.value]


class TMRequirementRelation(db.Model):
    """REQ-11: a typed relation between two requirements in the same
    project. It is stored once and rendered from both endpoints."""

    __tablename__ = "tm_requirement_relations"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    requirement_id = db.Column(
        db.String(32), db.ForeignKey(TM_REQUIREMENTS_ID_FK),
        nullable=False, index=True)
    related_requirement_id = db.Column(
        db.String(32), db.ForeignKey(TM_REQUIREMENTS_ID_FK),
        nullable=False, index=True)
    relation_type = db.Column(tm_enum(TMRequirementRelationType),
                              nullable=False)
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    requirement = db.relationship(
        "TMRequirement", foreign_keys=[requirement_id], lazy="joined")
    related_requirement = db.relationship(
        "TMRequirement", foreign_keys=[related_requirement_id],
        lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("requirement_id", "related_requirement_id",
                            "relation_type",
                            name="uq_tm_req_relation_typed_pair"),
        db.CheckConstraint("requirement_id <> related_requirement_id",
                           name="ck_tm_req_relation_not_self"),
    )


class TMReqCaseLink(db.Model):
    """REQ-04/REQ-12: many-to-many traceability between requirements and
    cases, pinned to the requirement revision covered at link time."""

    __tablename__ = "tm_req_case_links"

    requirement_id = db.Column(db.String(32),
                               db.ForeignKey(TM_REQUIREMENTS_ID_FK),
                               primary_key=True)
    case_id = db.Column(db.String(32), db.ForeignKey(TM_TEST_CASES_ID_FK),
                        primary_key=True, index=True)
    requirement_version = db.Column(db.Integer, nullable=False, default=1)


class TMModuleSetting(db.Model):
    """Module-level settings for TM (REV-01/03 and future toggles)."""

    __tablename__ = "tm_module_settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="")


def tm_setting(key, default=""):
    row = db.session.get(TMModuleSetting, key)
    return row.value if row is not None else default


def tm_set_setting(key, value):
    row = db.session.get(TMModuleSetting, key)
    if row is None:
        row = TMModuleSetting(key=key, value=value)
        db.session.add(row)
    else:
        row.value = value


class TMReviewComment(db.Model):
    """REV-02: review comments stored with the case version."""

    __tablename__ = "tm_review_comments"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    case_id = db.Column(db.String(32), db.ForeignKey(TM_TEST_CASES_ID_FK),
                        nullable=False, index=True)
    version_id = db.Column(
        db.String(32), db.ForeignKey(TM_TEST_CASE_VERSIONS_ID_FK),
        nullable=False)
    author = db.Column(db.String(64), nullable=False)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)


class TMCustomField(db.Model):
    """CF-01: system-level custom field definition. Type changes are
    blocked once values exist (CF-05) — retire and create new instead."""

    __tablename__ = "tm_custom_fields"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    name = db.Column(db.String(64), nullable=False, unique=True)
    label = db.Column(db.String(128), nullable=False)
    type = db.Column(db.String(16), nullable=False)  # CF-02 types
    applies_to = db.Column(db.String(255), nullable=False, default="case")
    required = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    default_value = db.Column(db.String(512), nullable=False, default="")
    options = db.Column(db.Text, nullable=False, default="")  # JSON list
    retired = db.Column(db.Boolean, nullable=False, default=False)
    # CF-01 (delta): validation — optional regex pattern, length limits
    # for text types, min/max for numbers (numeric compare) and dates
    # (ISO lexical compare)
    validation_pattern = db.Column(db.String(512), nullable=False,
                                   default="")
    min_length = db.Column(db.Integer, nullable=True)
    max_length = db.Column(db.Integer, nullable=True)
    min_value = db.Column(db.String(64), nullable=False, default="")
    max_value = db.Column(db.String(64), nullable=False, default="")
    # CF-01 (delta): visibility flags
    show_in_spec = db.Column(db.Boolean, nullable=False, default=True)
    show_in_execution = db.Column(db.Boolean, nullable=False, default=True)
    editable_in_execution = db.Column(db.Boolean, nullable=False,
                                      default=False)


CF_TYPES = ["text", "multiline", "number", "decimal", "date", "checkbox",
            "select", "multiselect", "email", "url"]
CF_OBJECTS = ["suite", "case", "requirement", "plan", "build", "execution"]


class TMCustomFieldProject(db.Model):
    """CF-04: per-project enablement."""

    __tablename__ = "tm_custom_field_projects"

    field_id = db.Column(db.String(32), db.ForeignKey("tm_custom_fields.id"),
                         primary_key=True)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           primary_key=True)


class TMCustomFieldValue(db.Model):
    """A field value on an object (case/suite/requirement/plan/build/
    execution)."""

    __tablename__ = "tm_custom_field_values"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    field_id = db.Column(db.String(32), db.ForeignKey("tm_custom_fields.id"),
                         nullable=False, index=True)
    object_type = db.Column(db.String(16), nullable=False)
    object_id = db.Column(db.String(32), nullable=False, index=True)
    value = db.Column(db.Text, nullable=False, default="")

    __table_args__ = (
        db.UniqueConstraint("field_id", "object_type", "object_id",
                            name="uq_tm_cf_value"),
    )


class TMSearchFilter(db.Model):
    """SRC-03: a saved advanced case-search filter.

    Personal rows are visible only to their owner. Shared rows are anchored
    to one project and visible to users who pass that project's sight gate;
    loading a filter never widens result visibility because the criteria are
    re-evaluated against the current user's accessible projects each time.
    """

    __tablename__ = "tm_search_filters"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    name = db.Column(db.String(128), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                        nullable=False, index=True)
    created_by = db.Column(db.String(64), nullable=False, default="")
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=True, index=True)
    shared = db.Column(db.Boolean, nullable=False, default=False)
    criteria_json = db.Column(db.Text, nullable=False, default="{}")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    def criteria(self):
        import json as _json
        try:
            value = _json.loads(self.criteria_json or "{}")
        except (ValueError, TypeError):
            return {}
        return value if isinstance(value, dict) else {}


class TMReportFilter(db.Model):
    """REP-22/REP-34: a named, project-scoped report filter preset.

    Presets store only whitelisted filter criteria — never result data — so
    loading one always re-computes against current permission-scoped data.
    They are visible to users who can view the project report. Creation,
    update and deletion follow the plan-configuration capability (Admin or
    Test Manager) because presets are shared project configuration.
    """

    __tablename__ = "tm_report_filters"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=False, index=True)
    report_kind = db.Column(db.String(64), nullable=False,
                            default="query_metrics")
    name = db.Column(db.String(128), nullable=False)
    filters_json = db.Column(db.Text, nullable=False, default="{}")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("project_id", "report_kind", "name",
                            name="uq_tm_report_filter_project_kind_name"),
    )

    def filters(self):
        import json as _json
        try:
            value = _json.loads(self.filters_json or "{}")
        except (ValueError, TypeError):
            return {}
        return value if isinstance(value, dict) else {}


# OPT-01 keys in display order, with their labels
PROJECT_OPTIONS = [
    ("opt_requirements", "Requirements"),
    ("opt_prioritization", "Prioritization"),
    ("opt_automation", "Automation support"),
    ("opt_platforms", "Platforms"),
    ("opt_custom_fields", "Custom fields"),
    ("opt_assignments", "Assignments"),
    ("opt_issue_tracker", "Issue tracker"),
    ("opt_inventory", "Inventory"),
    ("opt_review_required", "Review required before planning"),
    ("opt_author_approval_disallowed",
     "Authors may not approve their own version"),
    ("opt_enforce_dependencies", "Enforce test case dependencies"),
    ("opt_auto_baselines", "Automatic baselines on build close or plan completion"),
    ("opt_sign_case_approval", "Require signature for test case approval"),
    ("opt_sign_requirement_approval", "Require signature for requirement approval"),
    ("opt_sign_plan_approval", "Require signature for test plan approval"),
    ("opt_sign_plan_completion", "Require signature for test plan completion"),
    ("opt_sign_build_closure", "Require signature for build closure"),
    ("opt_sign_baseline_creation", "Require signature for baseline creation"),
    ("opt_sign_result_recording", "Require signature for result recording"),
    ("opt_sign_result_correction", "Require signature for result correction"),
    ("opt_require_audit_review_before_build_close",
     "Require completed audit review before build closure"),
]

# OPT-02: administrator defaults for newly created projects
OPTION_DEFAULTS = {
    "opt_requirements": True, "opt_prioritization": False,
    "opt_automation": False, "opt_platforms": False,
    "opt_custom_fields": False, "opt_assignments": True,
    "opt_issue_tracker": False, "opt_inventory": False,
    "opt_review_required": False,
    "opt_author_approval_disallowed": False,
    "opt_enforce_dependencies": False,
    "opt_auto_baselines": False,
    "opt_sign_case_approval": False,
    "opt_sign_requirement_approval": False,
    "opt_sign_plan_approval": False,
    "opt_sign_plan_completion": False,
    "opt_sign_build_closure": False,
    "opt_sign_baseline_creation": False,
    "opt_sign_result_recording": False,
    "opt_sign_result_correction": False,
    "opt_require_audit_review_before_build_close": False,
}


def option_defaults():
    """Admin-configured defaults for new projects (OPT-02)."""
    import json as _json
    raw = tm_setting("project.option_defaults", "")
    if raw:
        try:
            stored = _json.loads(raw)
            return {k: bool(stored.get(k, v))
                    for k, v in OPTION_DEFAULTS.items()}
        except ValueError:
            pass
    return dict(OPTION_DEFAULTS)


def priority_class_limits():
    """PRI-02: administrator-configurable class limits. Result range is
    1..9; High = high_min..9, Medium = medium_min..(high_min-1)."""
    import json as _json
    raw = tm_setting("priority.class_limits", "")
    high_min, medium_min = 6, 3
    if raw:
        try:
            stored = _json.loads(raw)
            high_min = int(stored.get("high_min", 6))
            medium_min = int(stored.get("medium_min", 3))
        except (ValueError, TypeError):
            pass
    return high_min, medium_min


_WEIGHT = {"low": 1, "medium": 2, "high": 3}


def priority_of(case, entry):
    """PRI-02: importance weight x urgency weight -> (value, class).
    Returns None when prioritization is off or data is missing. Class
    boundaries follow the administrator's limits; changing them
    recalculates displayed priorities without touching stored data."""
    imp = getattr(getattr(case, "importance", None), "value", "")
    urg = (getattr(entry, "urgency", "") or "medium").lower()
    if imp not in _WEIGHT or urg not in _WEIGHT:
        return None
    value = _WEIGHT[imp] * _WEIGHT[urg]
    high_min, medium_min = priority_class_limits()
    if value >= high_min:
        cls = "high"
    elif value >= medium_min:
        cls = "medium"
    else:
        cls = "low"
    return value, cls


class TMMemberPlan(db.Model):
    """ACC-30/31: rows exist for members with plan_access="selected";
    role_override (empty = none) overrides the project role in this
    one plan."""

    __tablename__ = "tm_member_plans"

    member_id = db.Column(db.Integer,
                          db.ForeignKey("tm_project_members.id"),
                          primary_key=True)
    plan_id = db.Column(db.String(32), db.ForeignKey(TM_PLANS_ID_FK),
                        primary_key=True)
    role_override = db.Column(db.String(32), nullable=False, default="")


def origin_reference_text(obj) -> str:
    """CPY-31 read-only provenance line, or empty for native objects."""
    code = getattr(obj, "origin_project_code", None)
    identifier = getattr(obj, "origin_identifier", None)
    if not code or not identifier:
        return ""
    version = getattr(obj, "origin_version", None)
    copied_at = getattr(obj, "origin_copied_at", None)
    copied_by = getattr(obj, "origin_copied_by", None) or "unknown user"
    date = copied_at.date().isoformat() if copied_at is not None else "unknown date"
    ver = f", version {version}" if version is not None else ""
    shown = identifier if identifier.startswith(f"{code}-") else f"{code}-{identifier}"
    return f"Copied from {shown}{ver}, on {date} by {copied_by}"


def member_for(user, project_id):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return TMProjectMember.query.filter_by(
        project_id=project_id, user_id=user.id).first()


def plan_visible_to(user, plan) -> bool:
    """ACC-30: a member restricted to selected plans cannot see others
    in any list, search, report or API result. Admins and non-members
    are unaffected here (non-members are rejected earlier)."""
    if getattr(user, "is_admin", False):
        return True
    member = member_for(user, plan.project_id)
    if member is None or member.plan_access != "selected":
        return True
    return TMMemberPlan.query.filter_by(
        member_id=member.id, plan_id=plan.id).first() is not None


def role_in_plan(user, plan, project_role):
    """ACC-31: the effective role in a plan — plan override wins over
    the project role."""
    if getattr(user, "is_admin", False):
        return "admin"
    member = member_for(user, plan.project_id)
    if member is not None:
        row = TMMemberPlan.query.filter_by(
            member_id=member.id, plan_id=plan.id).first()
        if row is not None and row.role_override:
            return row.role_override
    return project_role


class TMMilestone(db.Model):
    """MIL-01/02/03: a milestone on a test plan with percentage goals."""

    __tablename__ = "tm_milestones"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    plan_id = db.Column(db.String(32), db.ForeignKey(TM_PLANS_ID_FK),
                        nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    target_date = db.Column(db.String(10), nullable=False, default="")
    description = db.Column(db.Text, nullable=False, default="")
    goal_basis = db.Column(db.String(16), nullable=False,
                           default="executed")
    goal_overall = db.Column(db.Integer, nullable=True)
    goal_high = db.Column(db.Integer, nullable=True)
    goal_medium = db.Column(db.Integer, nullable=True)
    goal_low = db.Column(db.Integer, nullable=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    created_by = db.Column(db.String(64), nullable=False, default="")

    @validates("description")
    def _sanitize_milestone_markdown(self, _key, value):
        return sanitize_markdown_source(value)


def milestone_state(plan, milestone, completions, today=None):
    """MIL-04: compute a milestone's state with the numbers behind it.

    completions: {scope: (done, total)} where scope is "overall" or a
    priority class, counted per the milestone's goal basis.
    Returns (state, details) — state in reached/on_track/at_risk/missed.
    Linear projection compares the elapsed fraction of the span from the
    plan's creation to the target date with the completion fraction of
    the least-complete unmet goal."""
    from datetime import date as _date, datetime as _dt
    today = _milestone_today(today, _date, _dt)
    goals = _milestone_goals(milestone)
    details, unmet, exact = _milestone_goal_progress(goals, completions)
    if not unmet:
        return "reached", details
    target = _milestone_target_date(milestone.target_date, _date, _dt)
    if target is not None and target < today:
        return "missed", details
    if target is None:
        return "on_track", details
    start = _milestone_start_date(plan, today, _date, _dt)
    span = max((target - start).days, 1)
    elapsed = max((today - start).days, 0)
    needed_fraction = min(elapsed / span, 1.0)
    worst = min(exact[scope] / details[scope]["goal"]
                for scope in unmet if details[scope]["goal"] > 0)
    if worst + 1e-9 >= needed_fraction or elapsed == 0:
        return "on_track", details
    return "at_risk", details


def _milestone_today(today, date_type, datetime_type):
    today = today or date_type.today()
    if isinstance(today, datetime_type):
        return today.date()
    return today


def _milestone_goals(milestone):
    goals = {}
    overall_goal = getattr(milestone, "goal_overall", None)
    if overall_goal is not None:
        goals["overall"] = overall_goal
    for level in ("high", "medium", "low"):
        goal = getattr(milestone, f"goal_{level}")
        if goal is not None:
            goals[level] = goal
    if not goals:
        goals["overall"] = 100
    return goals


def _milestone_goal_progress(goals, completions):
    details = {}
    unmet = []
    exact = {}
    for scope, goal in goals.items():
        done, total = completions.get(scope, (0, 0))
        exact_pct = 100 * done / total if total else 100.0
        exact[scope] = exact_pct
        details[scope] = {"done": done, "total": total,
                          "pct": round(exact_pct), "goal": goal}
        if exact_pct < goal:
            unmet.append(scope)
    return details, unmet, exact


def _milestone_target_date(raw_target, date_type, datetime_type):
    if isinstance(raw_target, datetime_type):
        return raw_target.date()
    if isinstance(raw_target, date_type):
        return raw_target
    try:
        return datetime_type.strptime(raw_target, "%Y-%m-%d").date() \
            if raw_target else None
    except (TypeError, ValueError):
        return None


def _milestone_start_date(plan, today, date_type, datetime_type):
    created = getattr(plan, "created_at", None)
    if isinstance(created, datetime_type):
        return created.date()
    if isinstance(created, date_type):
        return created
    return today
