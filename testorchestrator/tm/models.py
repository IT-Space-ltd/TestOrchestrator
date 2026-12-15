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

from ..extensions import db


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow():
    return datetime.now(timezone.utc)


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
    status = db.Column(db.Enum(TMProjectStatus), nullable=False,
                       default=TMProjectStatus.ACTIVE)
    visibility = db.Column(db.Enum(TMVisibility), nullable=False,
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

    members = db.relationship("TMProjectMember", backref="project",
                              cascade="all, delete-orphan", lazy="select")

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
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"),
                        nullable=False, index=True)
    # Empty = the user's default TM role applies.
    project_role = db.Column(db.String(32), nullable=False, default="")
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
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    parent_id = db.Column(db.String(32), db.ForeignKey("tm_suites.id"),
                          nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    order = db.Column(db.Integer, nullable=False, default=0)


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
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    suite_id = db.Column(db.String(32), db.ForeignKey("tm_suites.id"),
                         nullable=True, index=True)
    identifier = db.Column(db.String(32), nullable=False, index=True)
    execution_type = db.Column(db.Enum(TMExecutionType), nullable=False,
                               default=TMExecutionType.MANUAL)
    importance = db.Column(db.Enum(TMImportance), nullable=False,
                           default=TMImportance.MEDIUM)
    status = db.Column(db.Enum(TMMainStatus), nullable=False,
                       default=TMMainStatus.DRAFT)
    owner = db.Column(db.String(64), nullable=False, default="")
    estimated_minutes = db.Column(db.Integer, nullable=True)
    order = db.Column(db.Integer, nullable=False, default=0)
    current_version = db.Column(db.Integer, nullable=False, default=1)
    # Automation coverage (LNK-27): excluded from the coverage
    # denominator when flagged, with a mandatory reason.
    not_automatable = db.Column(db.Boolean, nullable=False, default=False)
    not_automatable_reason = db.Column(db.String(255), nullable=False,
                                       default="")
    created_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    versions = db.relationship(
        "TMTestCaseVersion", backref="case", lazy="select",
        cascade="all, delete-orphan",
        order_by="TMTestCaseVersion.version")

    __table_args__ = (
        db.UniqueConstraint("project_id", "identifier",
                            name="uq_tm_case_project_identifier"),
    )

    def version_row(self, number: int | None = None):
        want = number or self.current_version
        for v in self.versions:
            if v.version == want:
                return v
        return None


class TMTestCaseVersion(db.Model):
    """One immutable version of a test case (VER-01/02/05): executions
    reference the version that was run and are never rewritten."""

    __tablename__ = "tm_test_case_versions"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    case_id = db.Column(db.String(32), db.ForeignKey("tm_test_cases.id"),
                        nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), nullable=False)
    summary = db.Column(db.Text, nullable=False, default="")
    preconditions = db.Column(db.Text, nullable=False, default="")
    author = db.Column(db.String(64), nullable=False, default="")
    change_note = db.Column(db.String(512), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)

    steps = db.relationship("TMStep", backref="version_row",
                            cascade="all, delete-orphan", lazy="select",
                            order_by="TMStep.order")

    __table_args__ = (
        db.UniqueConstraint("case_id", "version",
                            name="uq_tm_caseversion_case_version"),
    )


class TMStep(db.Model):
    """Ordered step with action and expected result (§7.3.2)."""

    __tablename__ = "tm_steps"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    version_id = db.Column(db.String(32),
                           db.ForeignKey("tm_test_case_versions.id"),
                           nullable=False, index=True)
    order = db.Column(db.Integer, nullable=False, default=0)
    action = db.Column(db.Text, nullable=False, default="")
    expected = db.Column(db.Text, nullable=False, default="")


class TMKeyword(db.Model):
    """Keywords are defined per project (KW-01): name unique, optional
    description. Renaming follows all uses; deleting shows usage."""

    __tablename__ = "tm_keywords"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    project_id = db.Column(db.String(32), db.ForeignKey("tm_projects.id"),
                           nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.String(512), nullable=False, default="")

    __table_args__ = (
        db.UniqueConstraint("project_id", "name",
                            name="uq_tm_keyword_project_name"),
    )


class TMCaseKeyword(db.Model):
    """Many-to-many between keywords and test cases (KW-02)."""

    __tablename__ = "tm_case_keywords"

    keyword_id = db.Column(db.String(32), db.ForeignKey("tm_keywords.id"),
                           primary_key=True)
    case_id = db.Column(db.String(32), db.ForeignKey("tm_test_cases.id"),
                        primary_key=True, index=True)
