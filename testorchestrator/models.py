"""Database models."""

import enum
import uuid
from datetime import datetime, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask_login import UserMixin

from .extensions import db

_ph = PasswordHasher()  # Argon2id with library default parameters.


class Role(str, enum.Enum):
    """Authenticated human roles (spec v1.7: all four may open About)."""

    ADMIN = "admin"
    TEST_MANAGER = "test_manager"
    TESTER = "tester"
    PO = "po"

    @property
    def label(self) -> str:
        return {
            Role.ADMIN: "Admin",
            Role.TEST_MANAGER: "Test Manager",
            Role.TESTER: "Tester",
            Role.PO: "PO",
        }[self]


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    display_name = db.Column(db.String(128), nullable=False, default="")
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.Enum(Role), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    # v1.8: bootstrap Admin is provisioned with must_change_password=True;
    # the flag gates every request until a strong password is set (BOOT02).
    must_change_password = db.Column(
        db.Boolean, nullable=False, default=False
    )
    # Bumped on Admin reset/deactivate — sessions carrying an older version
    # are invalidated at load time (reset revokes sessions).
    session_version = db.Column(db.Integer, nullable=False, default=1)
    # Explicit project membership (§16): JSON list of project IDs.
    # Administrators reach every project through the role — this list
    # is ignored for them. Every other role starts with NO projects
    # (empty list) and sees only explicitly assigned ones; membership
    # never grants capabilities beyond the role itself.
    allowed_projects = db.Column(db.Text, nullable=False, default="[]")
    # IANA display zone ("Europe/Budapest"), never a fixed offset —
    # instants stay UTC; this only affects rendering. Existing users
    # migrate to "UTC" (identical to prior behaviour).
    timezone = db.Column(db.String(64), nullable=False, default="UTC",
                         server_default="UTC")
    # Test Management workspace fields (spec §7.2.2). tm_access defaults
    # off for existing users, to_access on (unchanged behaviour); the
    # Admin role implies access to both workspaces regardless of the
    # flags. tm_role holds the TM default role value
    # (test_manager/test_designer/tester/viewer) — empty means "derive":
    # system Admin/Test Manager map to the TM Test Manager role.
    tm_access = db.Column(db.Boolean, nullable=False, default=False,
                          server_default="0")
    to_access = db.Column(db.Boolean, nullable=False, default=True,
                          server_default="1")
    tm_role = db.Column(db.String(32), nullable=False, default="",
                        server_default="")
    default_workspace = db.Column(db.String(16), nullable=False, default="",
                                  server_default="")
    last_workspace = db.Column(db.String(16), nullable=False, default="",
                               server_default="")
    notify_assignments = db.Column(db.String(16), nullable=False,
                                   default="in-app", server_default="in-app")
    # MON-04: opt-in automatic watching of TM objects this user creates
    # or owns. Off by default; the in-app feed never produces outbound mail.
    tm_auto_watch = db.Column(db.Boolean, nullable=False, default=False,
                              server_default="0")
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def set_password(self, password: str) -> None:
        self.password_hash = _ph.hash(password)

    def check_password(self, password: str) -> bool:
        try:
            return _ph.verify(self.password_hash, password)
        except VerifyMismatchError:
            return False

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    def project_allowed(self, project_id: str) -> bool:
        if self.role == Role.ADMIN:
            return True
        import json as _json
        allowed = _json.loads(self.allowed_projects or "[]")
        return project_id in allowed

    def assigned_project_ids(self) -> list:
        import json as _json
        try:
            return list(_json.loads(self.allowed_projects or "[]"))
        except ValueError:
            return []

    def set_assigned_projects(self, project_ids) -> None:
        import json as _json
        self.allowed_projects = _json.dumps(
            sorted({str(p) for p in project_ids if p}))


class AuditEvent(db.Model):
    """Minimal page-access/security audit seam.

    v1.7 requires that About never leaks audit/changelog/admin data to
    non-admin roles; audit details themselves remain an Admin concern.
    """

    __tablename__ = "audit_events"

    id = db.Column(db.Integer, primary_key=True)
    occurred_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    username = db.Column(db.String(64), nullable=False)
    event = db.Column(db.String(64), nullable=False)
    detail = db.Column(db.String(256), nullable=False, default="")


def record_audit(username: str, event: str, detail: str = "") -> None:
    # Secrets are redacted before persistence — local rows, CSV exports
    # and the optional structured output all share the same redaction.
    from .audit import plain_audit_detail
    from .logs import redact
    row = AuditEvent(
        username=username, event=event,
        detail=redact(plain_audit_detail(username, event, detail))[:256])
    db.session.add(row)
    db.session.commit()
    # Optional structured output — fail-open, never weakens the DB row.
    try:
        from . import log_output, logschema
        log_output.publish(logschema.audit_event(row))
    except Exception:
        pass


class SavedReportFilter(db.Model):
    """Per-user saved Reports-menu filter set.

    Values are server-side whitelisted report filter keys only; ownership is
    enforced on every apply/delete. Sharing/project ownership is a later
    saved-report-definition slice because it is an authorization surface.
    """

    __tablename__ = "saved_report_filters"
    __table_args__ = (db.UniqueConstraint(
        "username", "name", name="uq_saved_report_filters_user_name"),)

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    username = db.Column(db.String(64), nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    filters_json = db.Column(db.Text, nullable=False, default="{}")
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc))

    def filters(self) -> dict:
        import json
        try:
            return json.loads(self.filters_json or "{}")
        except (TypeError, ValueError):
            return {}

class ReportDefinition(db.Model):
    """Reusable Reports-menu definition.

    ``scope`` is private (owner only) or shared (all signed-in users; never
    anonymous). Configuration remains whitelisted/validated at the
    application boundary because this object is an authorization surface.
    """

    __tablename__ = "report_definitions"
    __table_args__ = (db.UniqueConstraint(
        "owner_username", "name", name="uq_report_definitions_owner_name"),)

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    report_type = db.Column(db.String(40), nullable=False,
                            default="execution-summary")
    scope = db.Column(db.String(16), nullable=False, default="private",
                      index=True)
    owner_username = db.Column(db.String(64), nullable=False, index=True)
    config_json = db.Column(db.Text, nullable=False, default="{}")
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc))

    def config(self) -> dict:
        import json
        try:
            return json.loads(self.config_json or "{}")
        except (TypeError, ValueError):
            return {}

class ReportShareLink(db.Model):
    """Expiring signed-in-user share grant for one report definition.

    Only the token hash is persisted. Links are not anonymous: recipients must
    authenticate, and report project scoping is evaluated for that viewer.
    """

    __tablename__ = "report_share_links"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    definition_id = db.Column(db.String(32), db.ForeignKey("report_definitions.id"),
                              nullable=False, index=True)
    owner_username = db.Column(db.String(64), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    revoked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    last_accessed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    access_count = db.Column(db.Integer, nullable=False, default=0)

    definition = db.relationship("ReportDefinition")

class ReportSchedule(db.Model):
    """Durable scheduled generation of a saved report definition."""

    __tablename__ = "report_schedules"
    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    definition_id = db.Column(db.String(32), db.ForeignKey("report_definitions.id"),
                              nullable=False, index=True)
    owner_username = db.Column(db.String(64), nullable=False, index=True)
    interval_minutes = db.Column(db.Integer, nullable=False)
    next_run_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    format = db.Column(db.String(8), nullable=False, default="csv")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))

    definition = db.relationship("ReportDefinition")


class ReportRun(db.Model):
    """Generated downloadable output for one report schedule firing."""

    __tablename__ = "report_runs"
    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    schedule_id = db.Column(db.String(32), db.ForeignKey("report_schedules.id"),
                            nullable=False, index=True)
    definition_id = db.Column(db.String(32), nullable=False, index=True)
    owner_username = db.Column(db.String(64), nullable=False, index=True)
    status = db.Column(db.String(16), nullable=False, default="running")
    file_path = db.Column(db.Text, nullable=False, default="")
    row_count = db.Column(db.Integer, nullable=False, default=0)
    error_text = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)


class ReportRunRollup(db.Model):
    """One row per resolved logical run, refreshed incrementally by the
    worker tick. Derived data only — the execution/result tables remain
    authoritative, and a row is recomputed whenever any member of its
    retry chain changes. Day/timezone bucketing intentionally happens at
    query time so viewer-local calendars stay exact; this table removes
    the chain-resolution scan, not the reporting semantics."""

    __tablename__ = "report_run_rollups"
    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    head_id = db.Column(db.String(32), nullable=False, unique=True,
                        index=True)
    project_id = db.Column(db.String(32), nullable=False, index=True)
    framework = db.Column(db.String(20), nullable=False, default="unknown",
                          index=True)
    final_execution_id = db.Column(db.String(32), nullable=False)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=False)
    outcome = db.Column(db.String(16), nullable=False, default="none")
    duration_s = db.Column(db.Float, nullable=True)
    case_passed = db.Column(db.Integer, nullable=False, default=0)
    case_failed = db.Column(db.Integer, nullable=False, default=0)
    case_error = db.Column(db.Integer, nullable=False, default=0)
    case_skipped = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
