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
