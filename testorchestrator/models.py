"""Database models."""

import enum
import uuid
from datetime import datetime, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask_login import UserMixin
from sqlalchemy import DDL
from sqlalchemy import event as sqlalchemy_event

from .extensions import db

_ph = PasswordHasher()  # Argon2id with library default parameters.

USERS_ID_FK = "users.id"
AUDIT_EVENTS_ID_FK = "audit_events.id"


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
    """Installation-wide audit record.

    The original ``username``/``event``/``detail`` columns remain as the
    compatibility projection consumed by pre-Delta-3 screens and exports.
    Delta-3 rows are authoritative in the structured columns below: a
    transaction-allocated gap-free sequence number, stable actor id,
    fixed-catalogue event code, object/outcome/source correlation fields,
    structured changes and a linked immutable identity snapshot. Rows
    migrated from the original schema are marked ``is_legacy`` and are
    never rewritten.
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
    # Authoritative untruncated human detail. ``detail`` remains the short
    # compatibility projection for pre-Delta-3 consumers; this text column is
    # the complete redacted record content used by current UI, exports and REST.
    detail_full = db.Column(db.Text, nullable=False, default="",
                            server_default="")

    sequence_no = db.Column(db.Integer, nullable=True, unique=True, index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    actor_key = db.Column(db.String(64), nullable=False, default="",
                          server_default="")
    event_code = db.Column(db.String(96), nullable=False, default="",
                           server_default="", index=True)
    object_type = db.Column(db.String(64), nullable=False, default="",
                            server_default="")
    object_id = db.Column(db.String(128), nullable=False, default="",
                          server_default="", index=True)
    project_id = db.Column(db.String(64), nullable=False, default="",
                           server_default="", index=True)
    outcome = db.Column(db.String(16), nullable=False, default="success",
                        server_default="success", index=True)
    source = db.Column(db.String(16), nullable=False, default="system",
                       server_default="system", index=True)
    request_id = db.Column(db.String(64), nullable=False, default="",
                           server_default="", index=True)
    session_id = db.Column(db.String(64), nullable=False, default="",
                           server_default="")
    token_id = db.Column(db.String(64), nullable=False, default="",
                         server_default="")
    reason = db.Column(db.Text, nullable=False, default="", server_default="")
    changes_json = db.Column(db.Text, nullable=False, default="{}",
                             server_default="{}")
    content_reference = db.Column(db.String(256), nullable=False, default="",
                                  server_default="")
    content_hash = db.Column(db.String(64), nullable=False, default="",
                             server_default="")
    is_legacy = db.Column(db.Boolean, nullable=False, default=False,
                          server_default="0", index=True)
    # Reserved for the Delta-3 integrity-chain row (T79). They are present
    # now so the chain design does not need another shape-changing migration.
    previous_hash = db.Column(db.String(64), nullable=False, default="",
                              server_default="")
    record_hash = db.Column(db.String(64), nullable=False, default="",
                            server_default="")

    identity = db.relationship("AuditActorIdentity", backref="audit_event",
                               cascade="all, delete-orphan",
                               uselist=False)
    oversize_values = db.relationship(
        "AuditEventValue", backref="audit_event",
        cascade="all, delete-orphan", lazy="select")

    __table_args__ = (
        db.Index("ix_audit_events_occurred_at", "occurred_at"),
        db.Index("ix_audit_events_actor_key", "actor_key"),
        db.Index("ix_audit_events_object_type_id", "object_type", "object_id"),
        db.Index("ix_audit_events_event_code_occurred", "event_code", "occurred_at"),
        db.Index("ix_audit_events_project_occurred", "project_id", "occurred_at"),
        db.Index("ix_audit_events_source_outcome_date",
                 "source", "outcome", "occurred_at"),
        db.Index("ix_audit_events_event", "event"),
        db.Index("ix_audit_events_occurred_id", "occurred_at", "id"),
        db.Index("ix_audit_events_actor_identity_id",
                 db.text("coalesce(nullif(actor_key, ''), username)"), "id"),
        db.Index("ix_audit_events_actor_identity_date_id",
                 db.text("coalesce(nullif(actor_key, ''), username)"),
                 "occurred_at", "id"),
        db.Index("ix_audit_events_event_code_id_occurred",
                 "event_code", "id", "occurred_at"),
        db.Index("ix_audit_events_object_type_id_occurred_id",
                 "object_type", "object_id", "occurred_at", "id"),
        db.Index("ix_audit_events_project_source_outcome_id",
                 "project_id", "source", "outcome", "id"),
        db.Index("ix_audit_events_request_occurred_id",
                 "request_id", "occurred_at", "id"),
    )


class AuditEventValue(db.Model):
    """Linked full-value storage for oversize changed-field values.

    The parent audit row always carries the SHA-256 hash. ``value_text`` is
    unbounded text precisely so no audited old/new value is ever truncated;
    secret-shaped input is redacted before it reaches this table.
    """

    __tablename__ = "audit_event_values"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    audit_event_id = db.Column(db.Integer, db.ForeignKey(AUDIT_EVENTS_ID_FK),
                               nullable=False, index=True)
    field_name = db.Column(db.String(128), nullable=False)
    value_side = db.Column(db.String(8), nullable=False)  # old | new
    value_hash = db.Column(db.String(64), nullable=False)
    value_text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class AuditActorIdentity(db.Model):
    """Display identity snapshot for one audit event.

    Audit rows themselves carry the stable user id. This separate table holds
    the username/display name as they were when the event was written, so a
    lawful-erasure pseudonymisation can update presentation without touching
    the audit record or the future hash chain.
    """

    __tablename__ = "audit_actor_identities"

    id = db.Column(db.Integer, primary_key=True)
    audit_event_id = db.Column(db.Integer, db.ForeignKey(AUDIT_EVENTS_ID_FK),
                               nullable=False, unique=True, index=True)
    user_id = db.Column(db.Integer, nullable=True, index=True)
    actor_key = db.Column(db.String(64), nullable=False, default="")
    username = db.Column(db.String(64), nullable=False, default="")
    display_name = db.Column(db.String(128), nullable=False, default="")
    pseudonymised = db.Column(db.Boolean, nullable=False, default=False,
                              server_default="0")


class AuditReasonPolicy(db.Model):
    """Administrator-added mandatory-reason catalogue entries.

    The fixed GX-AUD-03 baseline lives in code and is never represented here,
    so deleting a custom row can never reduce the product below the mandated
    list. Rows in this table are only additions chosen by an administrator.
    """

    __tablename__ = "audit_reason_policies"

    event_code = db.Column(db.String(96), primary_key=True)
    created_by_user_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class AuditSequenceState(db.Model):
    """Single-row counter protecting gap-free audit sequence allocation.

    Allocation atomically increments and reads this row inside the same
    transaction as the audited change. PostgreSQL therefore serializes
    allocators on the row write lock; SQLite serializes writers database-wide.
    A rollback rolls the increment back too, so failed actions cannot burn
    sequence numbers.
    """

    __tablename__ = "audit_sequence_state"

    id = db.Column(db.Integer, primary_key=True)
    next_sequence = db.Column(db.Integer, nullable=False, default=1,
                              server_default="1")


class AuditSeal(db.Model):
    """Immutable database copy of one audit-chain seal.

    A seal covers the chain exactly up to ``last_sequence``. ``seal_hash`` is
    the SHA-256 of the canonical seal content; the same canonical JSON object
    is appended to the configured external anchor when one exists.
    """

    __tablename__ = "audit_seals"

    id = db.Column(db.Integer, primary_key=True)
    seal_type = db.Column(db.String(16), nullable=False, index=True)  # daily | on_demand | migration
    last_sequence = db.Column(db.Integer, nullable=False, index=True)
    last_hash = db.Column(db.String(64), nullable=False)
    record_count = db.Column(db.Integer, nullable=False)
    sealed_at = db.Column(db.DateTime(timezone=True), nullable=False)
    external_status = db.Column(db.String(32), nullable=False,
                                default="not_configured")
    external_reference = db.Column(db.String(512), nullable=False, default="")
    external_error = db.Column(db.Text, nullable=False, default="")
    seal_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_by_user_id = db.Column(db.Integer, nullable=True, index=True)
    created_by_key = db.Column(db.String(64), nullable=False, default="system")


class AuditIntegrityRun(db.Model):
    """Immutable completed audit-chain verification report.

    Running invocations are held in process memory so this table only ever
    receives a terminal row; that keeps the database barrier simple and means
    every persisted report is immutable evidence.
    """

    __tablename__ = "audit_integrity_runs"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    trigger_source = db.Column(db.String(16), nullable=False, index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(16), nullable=False, index=True)  # verified | failed | error
    first_failing_sequence = db.Column(db.Integer, nullable=True, index=True)
    failure_nature = db.Column(db.String(32), nullable=False, default="")
    failure_message = db.Column(db.Text, nullable=False, default="")
    checked_count = db.Column(db.Integer, nullable=False, default=0)
    last_sequence = db.Column(db.Integer, nullable=True)
    last_hash = db.Column(db.String(64), nullable=False, default="")
    seal_count = db.Column(db.Integer, nullable=False, default=0)
    external_status = db.Column(db.String(32), nullable=False,
                                default="not_configured")
    created_by_user_id = db.Column(db.Integer, nullable=True)
    created_by_key = db.Column(db.String(64), nullable=False, default="system")


class AuditArchiveDeletePermit(db.Model):
    """Transaction-local authorization for one verified audit archive batch.

    Permits are inserted and removed inside the archive procedure's single
    transaction. They are control state rather than audit evidence: the
    immutable archive row and open files are the durable evidence, while these
    rows let database triggers distinguish that narrow procedure from direct
    deletion without weakening ordinary UPDATE barriers.
    """

    __tablename__ = "audit_archive_delete_permits"

    token = db.Column(db.String(32), primary_key=True)
    archive_id = db.Column(db.String(32), nullable=False, index=True)
    row_count = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class AuditArchiveDeletePermitRow(db.Model):
    """Exact audit-event ids covered by one transaction-local delete permit."""

    __tablename__ = "audit_archive_delete_permit_rows"

    token = db.Column(db.String(32), db.ForeignKey(
        "audit_archive_delete_permits.token", ondelete="CASCADE"),
        primary_key=True)
    audit_event_id = db.Column(db.Integer, primary_key=True)


class TimeDriftCheck(db.Model):
    """One server-clock comparison against the configured time source.

    These are operational measurements rather than audit records: the check
    instants are produced only by the server/remote-source exchange and users
    cannot edit them. A bounded recent history makes the health page honest
    about whether monitoring is current, drifting, or unable to reach the
    configured source.
    """

    __tablename__ = "time_drift_checks"

    id = db.Column(db.Integer, primary_key=True)
    checked_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           index=True)
    source = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(24), nullable=False, index=True)  # ok | over_threshold | error
    server_time_utc = db.Column(db.DateTime(timezone=True), nullable=True)
    source_time_utc = db.Column(db.DateTime(timezone=True), nullable=True)
    drift_seconds = db.Column(db.Float, nullable=True)
    round_trip_seconds = db.Column(db.Float, nullable=True)
    threshold_seconds = db.Column(db.Float, nullable=False, default=5.0,
                                  server_default="5")
    error = db.Column(db.Text, nullable=False, default="", server_default="")


class ElectronicSignature(db.Model):
    """Immutable electronic-signature evidence bound to exact signed content.

    The row deliberately stores the signer identity as it was at signing time
    in addition to the stable user id. ``content_hash`` is computed over the
    canonical signed object/version representation by ``signatures.py`` and is
    never copied when versioned content is copied: the object coordinates make
    the signature inseparable from the exact record it attests.
    """

    __tablename__ = "electronic_signatures"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    signer_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                               nullable=False, index=True)
    signer_username = db.Column(db.String(64), nullable=False)
    signer_printed_name = db.Column(db.String(128), nullable=False)
    signed_at = db.Column(db.DateTime(timezone=True), nullable=False,
                          default=lambda: datetime.now(timezone.utc),
                          index=True)
    meaning = db.Column(db.String(32), nullable=False, index=True)
    action = db.Column(db.String(64), nullable=False, index=True)
    comment = db.Column(db.Text, nullable=False, default="", server_default="")
    object_type = db.Column(db.String(64), nullable=False, index=True)
    object_id = db.Column(db.String(64), nullable=False, index=True)
    object_version = db.Column(db.String(32), nullable=False, default="",
                               server_default="")
    object_identifier = db.Column(db.String(128), nullable=False, default="",
                                  server_default="")
    project_id = db.Column(db.String(32), nullable=True, index=True)
    content_reference = db.Column(db.String(256), nullable=False, default="",
                                  server_default="")
    content_hash = db.Column(db.String(64), nullable=False)
    auth_method = db.Column(db.String(32), nullable=False)
    request_id = db.Column(db.String(64), nullable=False, default="",
                           server_default="")

    signer = db.relationship("User", lazy="joined")

    __table_args__ = (
        db.Index("ix_electronic_signatures_object", "object_type", "object_id"),
    )


class AuditReview(db.Model):
    """Scoped audit-review evidence (GX-REV-01..05).

    Open rows are working objects; completion freezes the scope/result and
    binds the immutable electronic-signature evidence. Coverage is recorded
    in ``audit_review_entries`` only when the signed completion transaction
    succeeds, so an entry is never marked reviewed by an unsigned review.
    Object scope identifiers are deliberately stored as strings rather than
    TM foreign keys because this installation-wide audit table must survive
    independent TM object retention/copy semantics.
    """

    __tablename__ = "audit_reviews"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    status = db.Column(db.String(16), nullable=False, default="open",
                       server_default="open", index=True)
    scope_start = db.Column(db.DateTime(timezone=True), nullable=False,
                            index=True)
    scope_end = db.Column(db.DateTime(timezone=True), nullable=False,
                          index=True)
    project_id = db.Column(db.String(64), nullable=False, default="",
                           server_default="", index=True)
    plan_id = db.Column(db.String(64), nullable=False, default="",
                        server_default="", index=True)
    build_id = db.Column(db.String(64), nullable=False, default="",
                         server_default="", index=True)
    event_category = db.Column(db.String(64), nullable=False, default="",
                               server_default="")
    critical_only = db.Column(db.Boolean, nullable=False, default=False,
                              server_default="0")
    critical_filters = db.Column(db.Text, nullable=False, default="[]",
                                 server_default="[]")
    result = db.Column(db.String(40), nullable=False, default="",
                       server_default="")
    comment = db.Column(db.Text, nullable=False, default="", server_default="")
    procedure_reference = db.Column(db.String(255), nullable=False,
                                    default="", server_default="")
    entry_count = db.Column(db.Integer, nullable=False, default=0,
                            server_default="0")
    signed_entry_count = db.Column(db.Integer, nullable=False, default=0,
                                   server_default="0")
    own_entry_count = db.Column(db.Integer, nullable=False, default=0,
                                server_default="0")
    created_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                   nullable=False, index=True)
    created_by = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    completed_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                     nullable=True, index=True)
    completed_by = db.Column(db.String(64), nullable=False, default="",
                             server_default="")
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    signature_id = db.Column(
        db.String(32), db.ForeignKey("electronic_signatures.id"),
        nullable=True, index=True)

    signature = db.relationship("ElectronicSignature", lazy="joined")


class AuditReviewEntry(db.Model):
    """Coverage linkage: one audit event has been signed off by one review.

    The audit event id is the primary key because coverage is binary. An
    overlapping later review does not need duplicate proof; the first signed
    review remains the coverage evidence. Entries generated by the signing
    reviewer are deliberately absent, which is how GX-REV-04 keeps them open
    for another authorised reviewer.
    """

    __tablename__ = "audit_review_entries"

    audit_event_id = db.Column(db.Integer, db.ForeignKey(AUDIT_EVENTS_ID_FK),
                               primary_key=True)
    review_id = db.Column(db.String(32), db.ForeignKey("audit_reviews.id"),
                          nullable=False, index=True)
    covered_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class AuditException(db.Model):
    """Exception register row for one flagged audit entry (GX-REV-06)."""

    __tablename__ = "audit_exceptions"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    audit_event_id = db.Column(db.Integer, db.ForeignKey(AUDIT_EVENTS_ID_FK),
                               nullable=False, index=True)
    review_id = db.Column(db.String(32), db.ForeignKey("audit_reviews.id"),
                          nullable=False, index=True)
    comment = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(16), nullable=False, default="open",
                       server_default="open", index=True)
    owner_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    owner_username = db.Column(db.String(64), nullable=False, default="",
                               server_default="")
    flagged_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                   nullable=False, index=True)
    flagged_by = db.Column(db.String(64), nullable=False)
    flagged_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    resolution_comment = db.Column(db.Text, nullable=False, default="",
                                   server_default="")
    resolved_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                    nullable=True, index=True)
    resolved_by = db.Column(db.String(64), nullable=False, default="",
                            server_default="")
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolution_signature_id = db.Column(
        db.String(32), db.ForeignKey("electronic_signatures.id"),
        nullable=True, index=True)

    audit_event = db.relationship("AuditEvent", lazy="joined")
    resolution_signature = db.relationship("ElectronicSignature",
                                           lazy="joined")

    __table_args__ = (
        db.Index("ix_audit_exceptions_review_event", "review_id",
                 "audit_event_id"),
    )


class SystemAlarm(db.Model):
    """Operator-visible alarm state for audit, log, time and storage conditions.

    One row is the current state of a condition/source pair rather than an
    editable evidence record. Every raise writes critical operational-log
    evidence and every acknowledgement writes an immutable audit record; this
    mutable row exists so the health page, administrator banner and re-raise
    scheduler can cheaply answer what requires attention right now.
    """

    __tablename__ = "system_alarms"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    condition = db.Column(db.String(64), nullable=False, index=True)
    source_key = db.Column(db.String(128), nullable=False, default="",
                           server_default="")
    state = db.Column(db.String(16), nullable=False, default="active",
                      server_default="active", index=True)
    message = db.Column(db.Text, nullable=False, default="", server_default="")
    details = db.Column(db.Text, nullable=False, default="", server_default="")
    first_raised_at = db.Column(db.DateTime(timezone=True), nullable=False,
                                default=lambda: datetime.now(timezone.utc))
    last_raised_at = db.Column(db.DateTime(timezone=True), nullable=False,
                               default=lambda: datetime.now(timezone.utc))
    last_detected_at = db.Column(db.DateTime(timezone=True), nullable=False,
                                 default=lambda: datetime.now(timezone.utc))
    occurrence_count = db.Column(db.Integer, nullable=False, default=1,
                                 server_default="1")
    acknowledged_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                        nullable=True, index=True)
    acknowledged_by_key = db.Column(db.String(64), nullable=False, default="",
                                    server_default="")
    acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True)
    acknowledgement_comment = db.Column(db.Text, nullable=False, default="",
                                        server_default="")
    acknowledgement_expires_at = db.Column(db.DateTime(timezone=True),
                                           nullable=True)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True,
                            index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint("condition", "source_key",
                            name="uq_system_alarms_condition_source"),
    )


class ValidationInstallationCheck(db.Model):
    """Persisted installation package-verification result.

    The result is evidence produced by one explicit verification run. It is
    never edited in product flows; a repeated verification creates a new row.
    ``details_json`` contains the complete machine-readable mismatch/missing
    file lists so the audit row can reference the evidence by hash rather than
    copying potentially large file lists into the audit event itself.
    """

    __tablename__ = "validation_installation_checks"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(16), nullable=False, index=True)  # pass | fail | error
    manifest_path = db.Column(db.String(512), nullable=False, default="",
                              server_default="")
    manifest_sha256 = db.Column(db.String(64), nullable=False, default="",
                                server_default="")
    checked_count = db.Column(db.Integer, nullable=False, default=0,
                              server_default="0")
    mismatch_count = db.Column(db.Integer, nullable=False, default=0,
                               server_default="0")
    missing_count = db.Column(db.Integer, nullable=False, default=0,
                              server_default="0")
    error = db.Column(db.Text, nullable=False, default="", server_default="")
    details_json = db.Column(db.Text, nullable=False, default="{}",
                             server_default="{}")
    actor_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    actor_key = db.Column(db.String(64), nullable=False, default="system",
                          server_default="system")
    source = db.Column(db.String(16), nullable=False, default="system",
                       server_default="system")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           index=True)


class ValidationConfigurationBaseline(db.Model):
    """Immutable exported snapshot of the product's canonical configuration."""

    __tablename__ = "validation_configuration_baselines"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    name = db.Column(db.String(128), nullable=False, default="",
                     server_default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           index=True)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                   nullable=True, index=True)
    created_by_key = db.Column(db.String(64), nullable=False, default="system",
                               server_default="system")
    product_version = db.Column(db.String(64), nullable=False, default="",
                                server_default="")
    build = db.Column(db.String(128), nullable=False, default="",
                      server_default="")
    content_hash = db.Column(db.String(64), nullable=False, index=True)
    content_json = db.Column(db.Text, nullable=False)


class ValidationConfigurationComparison(db.Model):
    """Immutable audited comparison of current configuration to a baseline."""

    __tablename__ = "validation_configuration_comparisons"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    baseline_id = db.Column(
        db.String(32),
        db.ForeignKey("validation_configuration_baselines.id"),
        nullable=True, index=True)
    baseline_name = db.Column(db.String(128), nullable=False, default="",
                              server_default="")
    baseline_hash = db.Column(db.String(64), nullable=False, default="",
                              server_default="")
    current_hash = db.Column(db.String(64), nullable=False)
    compared_at = db.Column(db.DateTime(timezone=True), nullable=False,
                            default=lambda: datetime.now(timezone.utc),
                            index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    actor_key = db.Column(db.String(64), nullable=False, default="system",
                          server_default="system")
    difference_count = db.Column(db.Integer, nullable=False, default=0,
                                 server_default="0")
    differences_json = db.Column(db.Text, nullable=False, default="[]",
                                 server_default="[]")
    report_hash = db.Column(db.String(64), nullable=False)

    baseline = db.relationship("ValidationConfigurationBaseline",
                               lazy="joined")


class ValidationPeriodicReport(db.Model):
    """Immutable generated periodic validation-review report."""

    __tablename__ = "validation_periodic_reports"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    period_start = db.Column(db.DateTime(timezone=True), nullable=False,
                             index=True)
    period_end = db.Column(db.DateTime(timezone=True), nullable=False,
                           index=True)
    generated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                             default=lambda: datetime.now(timezone.utc),
                             index=True)
    generated_by_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                                     nullable=True, index=True)
    generated_by_key = db.Column(db.String(64), nullable=False, default="system",
                                 server_default="system")
    content_json = db.Column(db.Text, nullable=False)
    content_hash = db.Column(db.String(64), nullable=False, index=True)


class ValidationRestoreReport(db.Model):
    """Restore evidence report and its post-restore verification state.

    The restore facts are fixed when the row is created. The verification
    fields intentionally form a small state machine (pending -> terminal
    verification state) because automatic chain verification is asynchronous
    by design; once terminal they are not changed by product flows.
    """

    __tablename__ = "validation_restore_reports"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    restore_audit_event_id = db.Column(db.Integer, nullable=True, index=True)
    mode = db.Column(db.String(16), nullable=False, default="",
                     server_default="")
    actor_user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                              nullable=True, index=True)
    actor_key = db.Column(db.String(64), nullable=False, default="system",
                          server_default="system")
    restored_at = db.Column(db.DateTime(timezone=True), nullable=False,
                            default=lambda: datetime.now(timezone.utc),
                            index=True)
    backup_created_at = db.Column(db.String(64), nullable=False, default="",
                                  server_default="")
    backup_app_version = db.Column(db.String(64), nullable=False, default="",
                                   server_default="")
    backup_db_revision = db.Column(db.String(128), nullable=False, default="",
                                   server_default="")
    sections_json = db.Column(db.Text, nullable=False, default="{}",
                              server_default="{}")
    skipped_json = db.Column(db.Text, nullable=False, default="[]",
                             server_default="[]")
    attention_json = db.Column(db.Text, nullable=False, default="[]",
                               server_default="[]")
    verification_run_id = db.Column(db.String(32), nullable=False, default="",
                                    server_default="", index=True)
    verification_status = db.Column(db.String(16), nullable=False,
                                    default="pending", server_default="pending",
                                    index=True)
    verification_finished_at = db.Column(db.DateTime(timezone=True),
                                         nullable=True)
    verification_message = db.Column(db.Text, nullable=False, default="",
                                     server_default="")
    status = db.Column(db.String(16), nullable=False, default="pending",
                       server_default="pending", index=True)
    content_hash = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))


def _sqlite_barrier_ddl(table_name: str, trigger_name: str,
                        operation: str, when: str = "") -> DDL:
    condition = f" WHEN {when}" if when else ""
    return DDL(
        f"CREATE TRIGGER {trigger_name} BEFORE {operation} ON {table_name}"
        f" FOR EACH ROW{condition} BEGIN"
        " SELECT RAISE(ABORT, 'audit records are immutable');"
        " END")


def _sqlite_archive_delete_permitted(id_expression: str) -> str:
    """SQLite trigger predicate for the exact verified-archive removal path."""
    return (
        "EXISTS (SELECT 1 FROM audit_archive_delete_permit_rows permit_rows "
        "JOIN audit_archive_delete_permits permits "
        "ON permits.token = permit_rows.token "
        "JOIN operational_log_archives archives "
        "ON archives.id = permits.archive_id "
        f"WHERE permit_rows.audit_event_id = {id_expression} "
        "AND archives.category = 'audit-trail' "
        "AND archives.status = 'verified' "
        "AND archives.row_count = permits.row_count "
        "AND (',' || archives.row_ids_csv || ',') LIKE "
        f"('%%,' || {id_expression} || ',%%'))")


def _install_sqlite_audit_barriers() -> None:
    immutable = (
        (AuditEvent.__table__, "audit_events"),
        (AuditEventValue.__table__, "audit_event_values"),
        (AuditSeal.__table__, "audit_seals"),
        (AuditIntegrityRun.__table__, "audit_integrity_runs"),
        (ElectronicSignature.__table__, "electronic_signatures"),
    )
    for table, table_name in immutable:
        for operation in ("UPDATE", "DELETE"):
            when = ""
            if operation == "DELETE" and table_name == "audit_events":
                when = "NOT " + _sqlite_archive_delete_permitted("OLD.id")
            elif operation == "DELETE" and table_name == "audit_event_values":
                when = "NOT " + _sqlite_archive_delete_permitted(
                    "OLD.audit_event_id")
            ddl = _sqlite_barrier_ddl(
                table_name,
                f"audit_{table_name}_no_{operation.lower()}",
                operation, when)
            sqlalchemy_event.listen(
                table, "after_create", ddl.execute_if(dialect="sqlite"))
    # Lawful-erasure pseudonymisation is the single permitted identity update:
    # only presentation columns may change. Verified-archive retention may
    # delete an identity only together with its exact parent audit event.
    sqlalchemy_event.listen(
        AuditActorIdentity.__table__, "after_create",
        _sqlite_barrier_ddl(
            "audit_actor_identities", "audit_actor_identities_no_delete",
            "DELETE",
            "NOT " + _sqlite_archive_delete_permitted(
                "OLD.audit_event_id")).execute_if(dialect="sqlite"))
    sqlalchemy_event.listen(
        AuditActorIdentity.__table__, "after_create",
        _sqlite_barrier_ddl(
            "audit_actor_identities", "audit_actor_identities_no_update",
            "UPDATE",
            "OLD.id IS NOT NEW.id OR "
            "OLD.audit_event_id IS NOT NEW.audit_event_id OR "
            "OLD.user_id IS NOT NEW.user_id").execute_if(dialect="sqlite"))
    # Review rows are mutable while open; completion is the immutable signed
    # boundary. Coverage rows are append-only evidence. Exceptions may be
    # resolved exactly once, after which their resolution evidence freezes.
    sqlite_conditional = (
        (AuditReview.__table__, "audit_reviews",
         "CREATE TRIGGER audit_reviews_no_delete BEFORE DELETE ON audit_reviews "
         "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END"),
        (AuditReview.__table__, "audit_reviews",
         "CREATE TRIGGER audit_reviews_completed_no_update BEFORE UPDATE ON audit_reviews "
         "FOR EACH ROW WHEN OLD.status = 'completed' BEGIN "
         "SELECT RAISE(ABORT, 'completed audit reviews are immutable'); END"),
        (AuditReviewEntry.__table__, "audit_review_entries",
         "CREATE TRIGGER audit_review_entries_no_update BEFORE UPDATE ON audit_review_entries "
         "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END"),
        (AuditReviewEntry.__table__, "audit_review_entries",
         "CREATE TRIGGER audit_review_entries_no_delete BEFORE DELETE ON audit_review_entries "
         "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END"),
        (AuditException.__table__, "audit_exceptions",
         "CREATE TRIGGER audit_exceptions_no_delete BEFORE DELETE ON audit_exceptions "
         "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END"),
        (AuditException.__table__, "audit_exceptions",
         "CREATE TRIGGER audit_exceptions_resolved_no_update BEFORE UPDATE ON audit_exceptions "
         "FOR EACH ROW WHEN OLD.status = 'resolved' BEGIN "
         "SELECT RAISE(ABORT, 'resolved audit exceptions are immutable'); END"),
    )
    for table, _name, statement in sqlite_conditional:
        sqlalchemy_event.listen(
            table, "after_create", DDL(statement).execute_if(dialect="sqlite"))
    validation_immutable = (
        (ValidationInstallationCheck.__table__, "validation_installation_checks"),
        (ValidationConfigurationBaseline.__table__, "validation_configuration_baselines"),
        (ValidationConfigurationComparison.__table__, "validation_configuration_comparisons"),
        (ValidationPeriodicReport.__table__, "validation_periodic_reports"),
    )
    for table, table_name in validation_immutable:
        for operation in ("UPDATE", "DELETE"):
            sqlalchemy_event.listen(
                table, "after_create",
                DDL(f"CREATE TRIGGER {table_name}_no_{operation.lower()} BEFORE {operation} "
                    f"ON {table_name} FOR EACH ROW BEGIN SELECT RAISE(ABORT, "
                    "'validation evidence is immutable'); END").execute_if(dialect="sqlite"))
    sqlalchemy_event.listen(
        ValidationRestoreReport.__table__, "after_create",
        DDL("CREATE TRIGGER validation_restore_reports_no_delete BEFORE DELETE "
            "ON validation_restore_reports FOR EACH ROW BEGIN SELECT RAISE(ABORT, "
            "'validation evidence is immutable'); END").execute_if(dialect="sqlite"))
    sqlalchemy_event.listen(
        ValidationRestoreReport.__table__, "after_create",
        DDL("CREATE TRIGGER validation_restore_reports_guarded_update BEFORE UPDATE "
            "ON validation_restore_reports FOR EACH ROW WHEN "
            "OLD.verification_status <> 'pending' OR "
            "OLD.id IS NOT NEW.id OR "
            "OLD.restore_audit_event_id IS NOT NEW.restore_audit_event_id OR "
            "OLD.mode IS NOT NEW.mode OR "
            "OLD.actor_user_id IS NOT NEW.actor_user_id OR "
            "OLD.actor_key IS NOT NEW.actor_key OR "
            "OLD.restored_at IS NOT NEW.restored_at OR "
            "OLD.backup_created_at IS NOT NEW.backup_created_at OR "
            "OLD.backup_app_version IS NOT NEW.backup_app_version OR "
            "OLD.backup_db_revision IS NOT NEW.backup_db_revision OR "
            "OLD.sections_json IS NOT NEW.sections_json OR "
            "OLD.skipped_json IS NOT NEW.skipped_json OR "
            "OLD.attention_json IS NOT NEW.attention_json OR "
            "OLD.created_at IS NOT NEW.created_at "
            "BEGIN SELECT RAISE(ABORT, 'validation evidence is immutable'); END")
        .execute_if(dialect="sqlite"))


def _install_postgres_audit_barriers() -> None:
    permit_function = DDL("""
CREATE OR REPLACE FUNCTION audit_archive_delete_permitted(event_id integer)
RETURNS boolean LANGUAGE plpgsql STABLE AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1
        FROM audit_archive_delete_permit_rows permit_rows
        JOIN audit_archive_delete_permits permits
          ON permits.token = permit_rows.token
        JOIN operational_log_archives archives
          ON archives.id = permits.archive_id
        WHERE permit_rows.audit_event_id = event_id
          AND archives.category = 'audit-trail'
          AND archives.status = 'verified'
          AND archives.row_count = permits.row_count
          AND (',' || archives.row_ids_csv || ',') LIKE
              ('%%,' || event_id::text || ',%%')
    );
END;
$$;
""").execute_if(dialect="postgresql")
    function = DDL("""
CREATE OR REPLACE FUNCTION audit_reject_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF TG_TABLE_NAME = 'audit_events'
           AND audit_archive_delete_permitted(OLD.id) THEN
            RETURN OLD;
        END IF;
        IF TG_TABLE_NAME = 'audit_event_values'
           AND audit_archive_delete_permitted(OLD.audit_event_id) THEN
            RETURN OLD;
        END IF;
    END IF;
    RAISE EXCEPTION 'audit records are immutable';
END;
$$ LANGUAGE plpgsql
""").execute_if(dialect="postgresql")
    identity_function = DDL("""
CREATE OR REPLACE FUNCTION audit_reject_identity_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF audit_archive_delete_permitted(OLD.audit_event_id) THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'audit records are immutable';
    END IF;
    IF OLD.id IS DISTINCT FROM NEW.id
       OR OLD.audit_event_id IS DISTINCT FROM NEW.audit_event_id
       OR OLD.user_id IS DISTINCT FROM NEW.user_id THEN
        RAISE EXCEPTION 'audit records are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
""").execute_if(dialect="postgresql")
    delete_batch_function = DDL("""
CREATE OR REPLACE FUNCTION audit_archive_delete_batch(
    p_token text, p_archive_id text, p_event_ids_csv text,
    p_expected_count integer
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    event_ids integer[];
    distinct_count integer;
    archive_matches integer;
    matched_events integer;
    deleted_events integer;
BEGIN
    IF p_expected_count < 1 OR p_token !~ '^[0-9a-f]{32}$' THEN
        RAISE EXCEPTION 'invalid audit archive deletion permit';
    END IF;
    IF p_event_ids_csv !~ '^[0-9]+(,[0-9]+)*$' THEN
        RAISE EXCEPTION 'invalid audit archive event-id list';
    END IF;
    event_ids := string_to_array(p_event_ids_csv, ',')::integer[];
    SELECT COUNT(DISTINCT id) INTO distinct_count
    FROM unnest(event_ids) AS id;
    IF distinct_count <> p_expected_count THEN
        RAISE EXCEPTION 'audit archive event-id count mismatch';
    END IF;
    SELECT COUNT(*) INTO archive_matches
    FROM operational_log_archives
    WHERE id = p_archive_id
      AND category = 'audit-trail'
      AND status = 'verified'
      AND row_count = p_expected_count
      AND row_ids_csv = p_event_ids_csv;
    IF archive_matches <> 1 THEN
        RAISE EXCEPTION 'verified audit archive evidence does not match deletion batch';
    END IF;
    INSERT INTO audit_archive_delete_permits (
        token, archive_id, row_count, created_at
    ) VALUES (p_token, p_archive_id, p_expected_count, now());
    INSERT INTO audit_archive_delete_permit_rows (token, audit_event_id)
    SELECT p_token, unnest(event_ids);
    SELECT COUNT(*) INTO matched_events
    FROM audit_events WHERE id = ANY(event_ids);
    IF matched_events <> p_expected_count THEN
        RAISE EXCEPTION 'audit archive batch no longer matches live audit rows';
    END IF;
    DELETE FROM audit_event_values WHERE audit_event_id = ANY(event_ids);
    DELETE FROM audit_actor_identities WHERE audit_event_id = ANY(event_ids);
    DELETE FROM audit_events WHERE id = ANY(event_ids);
    GET DIAGNOSTICS deleted_events = ROW_COUNT;
    IF deleted_events <> p_expected_count THEN
        RAISE EXCEPTION 'authorized audit archive deletion count mismatch';
    END IF;
    DELETE FROM audit_archive_delete_permit_rows WHERE token = p_token;
    DELETE FROM audit_archive_delete_permits WHERE token = p_token;
    RETURN deleted_events;
END;
$$;
REVOKE ALL ON FUNCTION audit_archive_delete_batch(text, text, text, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit_archive_delete_batch(text, text, text, integer) TO PUBLIC;
""").execute_if(dialect="postgresql")
    sqlalchemy_event.listen(
        AuditEvent.__table__, "after_create", permit_function)
    sqlalchemy_event.listen(
        AuditEvent.__table__, "after_create", delete_batch_function)
    immutable = (
        (AuditEvent.__table__, "audit_events"),
        (AuditEventValue.__table__, "audit_event_values"),
        (AuditSeal.__table__, "audit_seals"),
        (AuditIntegrityRun.__table__, "audit_integrity_runs"),
        (ElectronicSignature.__table__, "electronic_signatures"),
        (ValidationInstallationCheck.__table__, "validation_installation_checks"),
        (ValidationConfigurationBaseline.__table__, "validation_configuration_baselines"),
        (ValidationConfigurationComparison.__table__, "validation_configuration_comparisons"),
        (ValidationPeriodicReport.__table__, "validation_periodic_reports"),
    )
    for table, table_name in immutable:
        sqlalchemy_event.listen(table, "after_create", function)
        sqlalchemy_event.listen(
            table, "after_create",
            DDL(f"CREATE TRIGGER audit_{table_name}_barrier BEFORE UPDATE OR DELETE "
                f"ON {table_name} FOR EACH ROW EXECUTE FUNCTION "
                "audit_reject_mutation()").execute_if(dialect="postgresql"))
    sqlalchemy_event.listen(
        AuditActorIdentity.__table__, "after_create", identity_function)
    sqlalchemy_event.listen(
        AuditActorIdentity.__table__, "after_create",
        DDL("CREATE TRIGGER audit_actor_identities_barrier BEFORE UPDATE OR DELETE "
            "ON audit_actor_identities FOR EACH ROW EXECUTE FUNCTION "
            "audit_reject_identity_mutation()").execute_if(dialect="postgresql"))
    review_functions = DDL("""
CREATE OR REPLACE FUNCTION audit_reject_review_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit records are immutable';
END;
$$ LANGUAGE plpgsql;
CREATE OR REPLACE FUNCTION audit_reject_completed_review_update() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'completed' THEN
        RAISE EXCEPTION 'completed audit reviews are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE OR REPLACE FUNCTION audit_reject_resolved_exception_update() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'resolved' THEN
        RAISE EXCEPTION 'resolved audit exceptions are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
""").execute_if(dialect="postgresql")
    sqlalchemy_event.listen(
        AuditReview.__table__, "after_create", review_functions)
    sqlalchemy_event.listen(
        AuditReview.__table__, "after_create",
        DDL("CREATE TRIGGER audit_reviews_no_delete BEFORE DELETE ON audit_reviews "
            "FOR EACH ROW EXECUTE FUNCTION audit_reject_review_mutation()").execute_if(dialect="postgresql"))
    sqlalchemy_event.listen(
        AuditReview.__table__, "after_create",
        DDL("CREATE TRIGGER audit_reviews_completed_no_update BEFORE UPDATE ON audit_reviews "
            "FOR EACH ROW EXECUTE FUNCTION audit_reject_completed_review_update()").execute_if(dialect="postgresql"))
    sqlalchemy_event.listen(
        AuditReviewEntry.__table__, "after_create",
        DDL("CREATE TRIGGER audit_review_entries_barrier BEFORE UPDATE OR DELETE "
            "ON audit_review_entries FOR EACH ROW EXECUTE FUNCTION audit_reject_review_mutation()").execute_if(dialect="postgresql"))
    sqlalchemy_event.listen(
        AuditException.__table__, "after_create",
        DDL("CREATE TRIGGER audit_exceptions_no_delete BEFORE DELETE ON audit_exceptions "
            "FOR EACH ROW EXECUTE FUNCTION audit_reject_review_mutation()").execute_if(dialect="postgresql"))
    sqlalchemy_event.listen(
        AuditException.__table__, "after_create",
        DDL("CREATE TRIGGER audit_exceptions_resolved_no_update BEFORE UPDATE ON audit_exceptions "
            "FOR EACH ROW EXECUTE FUNCTION audit_reject_resolved_exception_update()").execute_if(dialect="postgresql"))
    validation_restore_function = DDL("""
CREATE OR REPLACE FUNCTION validation_restore_report_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'validation evidence is immutable';
    END IF;
    IF OLD.verification_status <> 'pending'
       OR NEW.id IS DISTINCT FROM OLD.id
       OR NEW.restore_audit_event_id IS DISTINCT FROM OLD.restore_audit_event_id
       OR NEW.mode IS DISTINCT FROM OLD.mode
       OR NEW.actor_user_id IS DISTINCT FROM OLD.actor_user_id
       OR NEW.actor_key IS DISTINCT FROM OLD.actor_key
       OR NEW.restored_at IS DISTINCT FROM OLD.restored_at
       OR NEW.backup_created_at IS DISTINCT FROM OLD.backup_created_at
       OR NEW.backup_app_version IS DISTINCT FROM OLD.backup_app_version
       OR NEW.backup_db_revision IS DISTINCT FROM OLD.backup_db_revision
       OR NEW.sections_json IS DISTINCT FROM OLD.sections_json
       OR NEW.skipped_json IS DISTINCT FROM OLD.skipped_json
       OR NEW.attention_json IS DISTINCT FROM OLD.attention_json
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'validation evidence is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
""").execute_if(dialect="postgresql")
    sqlalchemy_event.listen(
        ValidationRestoreReport.__table__, "after_create", validation_restore_function)
    sqlalchemy_event.listen(
        ValidationRestoreReport.__table__, "after_create",
        DDL("CREATE TRIGGER validation_restore_reports_barrier BEFORE UPDATE OR DELETE "
            "ON validation_restore_reports FOR EACH ROW EXECUTE FUNCTION "
            "validation_restore_report_mutation()").execute_if(dialect="postgresql"))
    for table in (AuditArchiveDeletePermit.__table__,
                  AuditArchiveDeletePermitRow.__table__):
        sqlalchemy_event.listen(
            table, "after_create",
            DDL(f"REVOKE INSERT, UPDATE, DELETE ON {table.name} FROM PUBLIC")
            .execute_if(dialect="postgresql"))


_install_sqlite_audit_barriers()
_install_postgres_audit_barriers()


def publish_audit_output(row: AuditEvent) -> None:
    """Best-effort structured-output projection of an already-written row."""
    try:
        from . import log_output, logschema
        log_output.publish(logschema.audit_event(row))
    except Exception:
        pass


def commit_audit_records(rows: list[AuditEvent]) -> None:
    """Commit deferred audit rows plus their business transaction, then publish.

    Commit failure is an audit-write failure for GX-ATM purposes because the
    audit row and the business change are deliberately inseparable here.
    """
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        from .audit_foundation import audit_write_failed
        audit_write_failed(rows[-1] if rows else None, exc)
        raise
    for row in rows:
        publish_audit_output(row)


def record_audit(username: str, event: str, detail: str = "", **kwargs) -> AuditEvent:
    """Compatibility entry point used by existing product code.

    It writes the rich Delta-3 record shape and commits by default, preserving
    the historical transaction ownership of existing call sites. Because the
    commit includes any already-pending model changes, call sites that audit
    before their commit automatically get the required same-transaction
    behaviour. ``commit=False`` is reserved for multi-row actions that need
    one explicit shared commit; new code should otherwise prefer
    ``audit_foundation.write_audit_record`` and leave transaction ownership
    explicit.
    """
    from flask import has_request_context
    from .audit_foundation import write_audit_record
    # HTTP mutations are the product boundary governed by GX-AUD-03. The
    # catalogue itself decides whether a reason is mandatory; compatibility
    # call sites therefore cannot accidentally bypass the refusal rule while
    # they are progressively migrated to explicit structured writes. Internal
    # non-request callers keep legacy behaviour unless they opt in explicitly
    # (background mandatory actions pass their own system reason).
    commit = kwargs.pop("commit", True)
    kwargs.setdefault("enforce_reason", has_request_context())
    row = write_audit_record(username, event, detail, **kwargs)
    if commit:
        commit_audit_records([row])
    return row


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
