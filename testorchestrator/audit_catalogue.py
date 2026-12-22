"""Fixed audit-event catalogue and legacy-event classification.

Delta-3 audit rows carry ``event_code`` from this finite catalogue. The
historical free-form event key is retained only as legacy/filtering metadata;
new authorization, reason and export logic must use the canonical code.
Object-specific meaning belongs in the structured object type/id fields rather
than in an unbounded event-name vocabulary.
"""

from __future__ import annotations

import re

# Stable canonical event codes. They are constants because the same code is
# referenced by the catalogue, the mandatory-reason baseline, classifiers and
# migration-sensitive callers; string duplication would make drift easy.
AUDIT_EVENT_USER_CREATED = "user.created"
AUDIT_EVENT_USER_CHANGED = "user.changed"
AUDIT_EVENT_USER_DEACTIVATED = "user.deactivated"
AUDIT_EVENT_USER_DELETED = "user.deleted"
AUDIT_EVENT_USER_ROLE_CHANGED = "user.role_changed"
AUDIT_EVENT_USER_MEMBERSHIP_CHANGED = "user.membership_changed"
AUDIT_EVENT_USER_PSEUDONYMISED = "user.pseudonymised"
AUDIT_EVENT_SETTINGS_MODULE_SWITCHED = "settings.module_switched"
AUDIT_EVENT_SETTINGS_CHANGED = "settings.changed"
AUDIT_EVENT_SETTINGS_SECRET_CHANGED = "settings.secret_changed"
AUDIT_EVENT_SETTINGS_STORAGE_CHANGED = "settings.storage_changed"
AUDIT_EVENT_SETTINGS_RETENTION_CHANGED = "settings.retention_changed"
AUDIT_EVENT_TM_OBJECT_DELETED = "tm.object_deleted"
AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED = "tm.object_status_changed"
AUDIT_EVENT_TM_BASELINE_DELETED = "tm.baseline_deleted"
AUDIT_EVENT_TM_ATTACHMENT_DELETED = "tm.attachment_deleted"
AUDIT_EVENT_RESULT_CORRECTED = "result.corrected"
AUDIT_EVENT_RESULT_DELETED = "result.deleted"
AUDIT_EVENT_SYSTEM_RETENTION_SWEPT = "system.retention_swept"
AUDIT_EVENT_SYSTEM_STORAGE_MIGRATED = "system.storage_migrated"
AUDIT_EVENT_SYSTEM_OPERATION = "system.operation"
AUDIT_EVENT_SECURITY_ADMIN_OVERRIDE = "security.admin_override"


# code -> human documentation. This dictionary is deliberately explicit:
# adding an audited behaviour means choosing or deliberately extending one of
# these stable codes, never inventing one at a call site.
AUDIT_EVENT_CATALOGUE: dict[str, str] = {
    # Authentication (GX-AUD-07)
    "auth.signin.success": "interactive or SSO sign-in succeeded",
    "auth.signin.failure": "interactive or SSO sign-in failed",
    "auth.lockout": "sign-in was refused by lockout or rate limiting",
    "auth.signout": "user signed out",
    "auth.session_timeout": "session expired or timed out",
    "auth.password_changed": "password or bootstrap password changed",
    "auth.sso_linked": "SSO identity linked",
    "auth.sso_unlinked": "SSO identity unlinked",
    # Users and access
    AUDIT_EVENT_USER_CREATED: "user account created",
    AUDIT_EVENT_USER_CHANGED: "user account or profile changed",
    AUDIT_EVENT_USER_DEACTIVATED: "user account deactivated",
    AUDIT_EVENT_USER_DELETED: "user account without audit footprint hard-deleted",
    AUDIT_EVENT_USER_ROLE_CHANGED: "user role changed",
    AUDIT_EVENT_USER_MEMBERSHIP_CHANGED: "project or module membership changed",
    "user.api_token_created": "API token created",
    "user.api_token_revoked": "API token revoked",
    AUDIT_EVENT_USER_PSEUDONYMISED: "audit identity pseudonymised for lawful erasure",
    # Settings and configuration
    AUDIT_EVENT_SETTINGS_MODULE_SWITCHED: "module switched on or off",
    AUDIT_EVENT_SETTINGS_CHANGED: "configuration or settings changed",
    AUDIT_EVENT_SETTINGS_SECRET_CHANGED: "secret metadata or value changed without storing the secret",
    AUDIT_EVENT_SETTINGS_STORAGE_CHANGED: "storage or destination configuration changed",
    AUDIT_EVENT_SETTINGS_RETENTION_CHANGED: "retention configuration changed",
    # Test-management object lifecycle. The object type/id fields carry the
    # concrete object; these codes stay stable even when new object types appear.
    "tm.object_created": "test-management object created",
    "tm.object_changed": "test-management object edited or otherwise changed",
    AUDIT_EVENT_TM_OBJECT_DELETED: "test-management object deleted",
    AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED: "workflow or lifecycle status changed",
    "tm.version_created": "immutable object version created",
    "tm.version_locked": "immutable object version locked",
    "tm.version_adopted": "newer object version adopted",
    "tm.object_copied": "test-management object copied",
    "tm.object_imported": "test-management object imported",
    "tm.object_exported": "test-management object exported",
    "tm.relation_changed": "object relation created or removed",
    "tm.link_changed": "external object link created, changed or removed",
    "tm.baseline_created": "baseline created",
    AUDIT_EVENT_TM_BASELINE_DELETED: "baseline deleted",
    "tm.attachment_uploaded": "attachment uploaded",
    AUDIT_EVENT_TM_ATTACHMENT_DELETED: "attachment deleted",
    # Results
    "result.recorded": "execution result recorded",
    AUDIT_EVENT_RESULT_CORRECTED: "execution result corrected",
    AUDIT_EVENT_RESULT_DELETED: "execution result deleted",
    "result.imported": "execution result imported",
    # System operations
    "system.backup_created": "backup created or validated",
    "system.backup_restored": "backup restore attempted or applied",
    AUDIT_EVENT_SYSTEM_RETENTION_SWEPT: "retention sweep or removal action performed",
    AUDIT_EVENT_SYSTEM_STORAGE_MIGRATED: "storage migration performed",
    AUDIT_EVENT_SYSTEM_OPERATION: "other audited system operation",
    # Audit-system operations
    "audit.configuration_changed": "audit configuration changed",
    "audit.integrity_verified": "audit integrity verification performed",
    "audit.sealed": "audit seal written",
    "audit.chain_started": "audit integrity chain starting record",
    "audit.clock_anomaly": "server clock moved backwards or audit time was clamped",
    "audit.reviewed": "audit review performed",
    "audit.review_created": "audit review scope created",
    "audit.exception_flagged": "audit exception flagged",
    "audit.exception_resolved": "audit exception resolved",
    "audit.exported": "audit trail exported",
    "audit.alarm_acknowledged": "audit or log alarm acknowledged",
    "audit.signature_applied": "electronic-signature event recorded",
    "audit.signature_failed": "electronic-signature attempt refused or failed",
    "audit.trail_read": "audit trail read",
    "audit.operational_log_read": "operational log read",
    "audit.signed_printout_read": "signed-record printout read",
    # Validation-support evidence operations (GX-VAL)
    "validation.installation_verified": "installed package files verified against the release manifest",
    "validation.configuration_baseline_exported": "configuration baseline exported",
    "validation.configuration_baseline_compared": "configuration baseline compared with current configuration",
    "validation.periodic_review_generated": "periodic validation review report generated",
    "validation.restore_report_created": "restore evidence report created",
    # Security-sensitive explicit override escape hatch. Ordinary feature work
    # must use a more specific catalogue entry.
    AUDIT_EVENT_SECURITY_ADMIN_OVERRIDE: "administrator override performed",
}

AUDIT_EVENT_CODES = frozenset(AUDIT_EVENT_CATALOGUE)

# Operational-log event codes share this catalogue module with the audit
# catalogue so both machine-consumed event vocabularies remain stable and
# reviewable in one place. These codes classify technical events; they are
# deliberately separate from the business/security audit-event codes above.
OPERATIONAL_EVENT_CATALOGUE: dict[str, str] = {
    "operational.event": "ordinary operational event",
    "operational.warning": "operational warning",
    "operational.failure": "operational operation failed",
    "operational.critical": "critical operational alarm",
    "operational.auth_event": "authentication subsystem operational event",
    "operational.config_event": "configuration subsystem operational event",
    "operational.storage_event": "storage subsystem operational event",
    "operational.audit_system_event": "audit-system operational event",
    "operational.clock_anomaly": "server-clock anomaly detected",
    "operational.chain_started": "operational-log hash chain starting record",
    "operational.sealed": "operational-log hash chain seal written",
    "operational.integrity_verified": "operational-log integrity verification completed",
    "operational.integrity_failure": "integrity verification failed",
    "operational.retention_started": "operational-log retention archive started",
    "operational.retention_completed": "operational-log retention removal completed",
    "operational.retention_failed": "operational-log retention or archive failed",
    "operational.legal_hold_changed": "operational-log legal hold changed",
    "operational.output_delivery_failed": "structured log output delivery failed",
    "operational.output_delivery_recovered": "structured log output delivery recovered",
}
OPERATIONAL_EVENT_CODES = frozenset(OPERATIONAL_EVENT_CATALOGUE)

# Severity guidance is part of the validation-pack catalogue contract. It is
# guidance rather than a hard validation rule because a subsystem may escalate
# an otherwise ordinary event when its operational impact is worse.
OPERATIONAL_EVENT_SEVERITY_GUIDANCE = {
    "operational.event": "info",
    "operational.warning": "warning",
    "operational.failure": "error",
    "operational.critical": "critical",
    "operational.auth_event": "info",
    "operational.config_event": "info",
    "operational.storage_event": "info",
    "operational.audit_system_event": "info",
    "operational.clock_anomaly": "critical",
    "operational.chain_started": "info",
    "operational.sealed": "info",
    "operational.integrity_verified": "info",
    "operational.integrity_failure": "critical",
    "operational.retention_started": "info",
    "operational.retention_completed": "info",
    "operational.retention_failed": "critical",
    "operational.legal_hold_changed": "warning",
    "operational.output_delivery_failed": "error",
    "operational.output_delivery_recovered": "info",
}


def valid_operational_event_code(code: str) -> bool:
    return (code or "").strip() in OPERATIONAL_EVENT_CODES


# Catalogue codes for which GX-AUD-03 makes a free-text reason mandatory.
# Administrators may add further codes in Settings; none of these can be removed.
BASE_MANDATORY_REASON_CODES = frozenset({
    AUDIT_EVENT_TM_OBJECT_DELETED,
    AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED,
    AUDIT_EVENT_TM_BASELINE_DELETED,
    AUDIT_EVENT_TM_ATTACHMENT_DELETED,
    AUDIT_EVENT_RESULT_CORRECTED,
    AUDIT_EVENT_RESULT_DELETED,
    AUDIT_EVENT_USER_ROLE_CHANGED,
    AUDIT_EVENT_USER_MEMBERSHIP_CHANGED,
    AUDIT_EVENT_USER_DELETED,
    AUDIT_EVENT_USER_DEACTIVATED,
    AUDIT_EVENT_SETTINGS_MODULE_SWITCHED,
    AUDIT_EVENT_SETTINGS_CHANGED,
    AUDIT_EVENT_SETTINGS_SECRET_CHANGED,
    AUDIT_EVENT_SETTINGS_STORAGE_CHANGED,
    AUDIT_EVENT_SETTINGS_RETENTION_CHANGED,
    AUDIT_EVENT_SYSTEM_RETENTION_SWEPT,
    "audit.configuration_changed",
    AUDIT_EVENT_USER_PSEUDONYMISED,
    AUDIT_EVENT_SECURITY_ADMIN_OVERRIDE,
})

MIN_AUDIT_REASON_LENGTH = 10

_TOKEN_RE = re.compile(r"[._\-\s]+")


def _tokens(event_key: str) -> list[str]:
    return [part for part in _TOKEN_RE.split((event_key or "").lower()) if part]


def classify_object_type(event_key: str) -> str:
    """Best-effort structured object type for a historical event key."""
    parts = _tokens(event_key)
    if not parts:
        return ""
    if parts and parts[0] == "api" or (len(parts) > 1 and parts[0] == "tm" and parts[1] == "api"):
        parts = parts[1:]
    if parts and parts[0] == "tm":
        parts = parts[1:]
    ordered = (
        ("requirement_specification", ("requirement", "specification")),
        ("requirement_group", ("requirement", "group")),
        ("requirement_source", ("requirement", "source")),
        ("case_relation", ("case", "relation")),
        ("test_case", ("case",)),
        ("test_case", ("spec",)),
        ("test_suite", ("suite",)),
        ("test_plan", ("plan",)),
        ("build", ("build",)),
        ("milestone", ("milestone",)),
        ("platform", ("platform",)),
        ("keyword", ("keyword",)),
        ("custom_field", ("cf",)),
        ("custom_field", ("custom", "field")),
        ("inventory_item", ("inventory",)),
        ("attachment", ("attachment",)),
        ("baseline", ("baseline",)),
        ("requirement", ("requirement",)),
        ("project", ("project",)),
        ("execution_result", ("execution",)),
        ("api_token", ("token",)),
        ("user", ("user",)),
        ("secret", ("secret",)),
        ("storage", ("storage", "artifact")),
        ("report", ("report",)),
        ("schedule", ("schedule",)),
        ("runner", ("runner",)),
        ("runtime", ("runtime",)),
    )
    for object_type, needles in ordered:
        if all(needle in parts for needle in needles):
            return object_type
    return ""


def _canonical_read_export(key: str) -> str:
    if key == "page.audit":
        return "audit.trail_read"
    if key.startswith("logs.export"):
        return "audit.exported"
    if key in {"log.view", "page.logs"}:
        return "audit.operational_log_read"
    return ""


def _canonical_authentication(key: str, parts: list[str]) -> str:
    if key in {"login.success", "login.saml_success", "login.ldap_success"}:
        return "auth.signin.success"
    if key == "login.failure" or key.endswith("auth.denied"):
        return "auth.signin.failure"
    if key == "login.rate_limited" or "lockout" in key:
        return "auth.lockout"
    if key == "logout":
        return "auth.signout"
    if "timeout" in key and "session" in key:
        return "auth.session_timeout"
    if key.startswith("password."):
        return "auth.password_changed"
    if "sso" in parts and "unlink" in parts:
        return "auth.sso_unlinked"
    if "sso" in parts and "link" in parts:
        return "auth.sso_linked"
    return ""


def _has_any(parts: list[str], *words: str) -> bool:
    return any(word in parts for word in words)


def _canonical_retention_settings(parts: list[str]) -> str:
    if "retention" not in parts:
        return ""
    if _has_any(parts, "policy", "settings", "updated"):
        return AUDIT_EVENT_SETTINGS_RETENTION_CHANGED
    if _has_any(parts, "sweep", "pruned"):
        return AUDIT_EVENT_SYSTEM_RETENTION_SWEPT
    return ""


def _canonical_storage_settings(parts: list[str]) -> str:
    storage_like = "storage" in parts or ("artifact" in parts and "store" in parts)
    if not storage_like:
        return ""
    if _has_any(parts, "migration", "migrated"):
        return AUDIT_EVENT_SYSTEM_STORAGE_MIGRATED
    if "artifact" in parts and "store" in parts:
        # Store administration changes are configuration; probes, downloads,
        # retries and transfer outcomes are operations rather than a change
        # to the configured destination itself.
        if _has_any(parts, "created", "edited", "deleted", "retired", "toggled"):
            return AUDIT_EVENT_SETTINGS_STORAGE_CHANGED
        return ""
    if _has_any(parts, "settings", "configuration", "config", "updated", "saved"):
        return AUDIT_EVENT_SETTINGS_STORAGE_CHANGED
    return ""


def _uses_configuration_vocabulary(key: str, parts: list[str]) -> bool:
    return (_has_any(parts, "settings", "config", "configuration")
            or key.startswith(("network.", "database.", "capture_policy.")))


def _canonical_settings(key: str, parts: list[str]) -> str:
    if key.startswith("module.") and _has_any(parts, "toggled", "switch"):
        return AUDIT_EVENT_SETTINGS_MODULE_SWITCHED
    retention_code = _canonical_retention_settings(parts)
    if retention_code:
        return retention_code
    if _has_any(parts, "secret", "credential"):
        return AUDIT_EVENT_SETTINGS_SECRET_CHANGED
    storage_code = _canonical_storage_settings(parts)
    if storage_code:
        return storage_code
    if _uses_configuration_vocabulary(key, parts):
        return AUDIT_EVENT_SETTINGS_CHANGED
    return ""


def _canonical_api_token(parts: list[str]) -> str:
    if "token" not in parts:
        return ""
    if _has_any(parts, "created", "issued"):
        return "user.api_token_created"
    if _has_any(parts, "revoked", "deleted"):
        return "user.api_token_revoked"
    return ""


_DIRECT_USER_EVENT_CODES = {
    AUDIT_EVENT_USER_CREATED: AUDIT_EVENT_USER_CREATED,
    AUDIT_EVENT_USER_DEACTIVATED: AUDIT_EVENT_USER_DEACTIVATED,
    AUDIT_EVENT_USER_DELETED: AUDIT_EVENT_USER_DELETED,
}
_MEMBERSHIP_EVENT_KEYS = frozenset({
    "user.project_access", "tm.member.added", "tm.member.removed",
    "tm.member.plan_access",
})


def _canonical_user_access(key: str, parts: list[str]) -> str:
    token_code = _canonical_api_token(parts)
    if token_code:
        return token_code
    direct_code = _DIRECT_USER_EVENT_CODES.get(key)
    if direct_code:
        return direct_code
    if "directory_import" in key:
        return AUDIT_EVENT_USER_CHANGED
    if key in _MEMBERSHIP_EVENT_KEYS:
        return AUDIT_EVENT_USER_MEMBERSHIP_CHANGED
    if key == "tm.member.role" or ("role" in parts and "user" in parts):
        return AUDIT_EVENT_USER_ROLE_CHANGED
    if key.startswith(("user.", "tm.member.")):
        return AUDIT_EVENT_USER_CHANGED
    if "pseudonym" in key:
        return AUDIT_EVENT_USER_PSEUDONYMISED
    return ""


def _canonical_backup(key: str, parts: list[str]) -> str:
    if not key.startswith("backup."):
        return ""
    return "system.backup_restored" if "restore" in parts else "system.backup_created"


def _canonical_result(parts: list[str]) -> str:
    if not ("execution" in parts or "result" in parts or "results" in parts):
        return ""
    if "corrected" in parts:
        return AUDIT_EVENT_RESULT_CORRECTED
    if "deleted" in parts or "delete" in parts:
        return AUDIT_EVENT_RESULT_DELETED
    if "import" in parts or "ingest" in parts:
        return "result.imported"
    if "recorded" in parts or "received" in parts or "accepted" in parts or "bulk" in parts:
        return "result.recorded"
    return ""


def _canonical_versioned_object(parts: list[str]) -> str:
    if "version" not in parts:
        return ""
    if "adoption" in parts:
        return "tm.version_adopted"
    if "created" in parts or "create" in parts:
        return "tm.version_created"
    if "locked" in parts or "lock" in parts or "approved" in parts:
        return "tm.version_locked"
    return ""


def _canonical_object_transfer(parts: list[str]) -> str:
    if "copied" in parts or "copy" in parts:
        return "tm.object_copied"
    if "import" in parts or "imported" in parts or "ingest" in parts:
        return "tm.object_imported"
    if "export" in parts or "exported" in parts or "download" in parts or "downloaded" in parts:
        return "tm.object_exported"
    return ""


def _canonical_object_status_or_delete(parts: list[str]) -> str:
    status_words = (
        "activate", "activated", "deactivate", "deactivated",
        "reactivate", "reactivated", "complete", "completed",
        "archive", "archived", "reopen", "reopened", "close", "closed",
        "toggle", "toggled")
    if ("transition" in parts or "status" in parts or "approved" in parts
            or any(word in parts for word in status_words)):
        return AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED
    if "deleted" in parts or "removed" in parts or "retired" in parts:
        return AUDIT_EVENT_TM_OBJECT_DELETED
    return ""


def _canonical_object_relationship(parts: list[str]) -> str:
    if "relation" in parts:
        return "tm.relation_changed"
    if ("link" in parts or "linked" in parts or "unlinked" in parts
            or "bound" in parts or "unbound" in parts):
        return "tm.link_changed"
    return ""


def _canonical_object_write(parts: list[str]) -> str:
    if "created" in parts or "registered" in parts or "provisioned" in parts:
        return "tm.object_created"
    change_words = ("edited", "updated", "saved", "renamed", "merged",
                    "moved", "toggled", "configured")
    if any(word in parts for word in change_words):
        return "tm.object_changed"
    return ""


def canonical_event_code(event_key: str) -> str:
    """Map any legacy free-form event key onto the fixed catalogue.

    The mapper is intentionally conservative: unknown operations retain full
    detail in the legacy key and structured detail fields while using the
    stable ``system.operation`` code rather than fabricating a new catalogue
    member at runtime.
    """
    key = (event_key or "").strip().lower()
    parts = _tokens(key)
    if not key:
        return AUDIT_EVENT_SYSTEM_OPERATION
    if key in AUDIT_EVENT_CODES:
        return key

    classifiers = (
        lambda: _canonical_read_export(key),
        lambda: _canonical_authentication(key, parts),
        lambda: _canonical_settings(key, parts),
        lambda: _canonical_user_access(key, parts),
        lambda: AUDIT_EVENT_SECURITY_ADMIN_OVERRIDE
                if "dependency" in parts and "override" in parts else "",
        lambda: _canonical_backup(key, parts),
        lambda: AUDIT_EVENT_TM_BASELINE_DELETED
                if "baseline" in parts and "deleted" in parts else "",
        lambda: "tm.baseline_created"
                if "baseline" in parts and "created" in parts else "",
        lambda: _canonical_attachment(parts),
        lambda: _canonical_result(parts),
        lambda: _canonical_versioned_object(parts),
        lambda: _canonical_object_transfer(parts),
        lambda: _canonical_object_status_or_delete(parts),
        lambda: _canonical_object_relationship(parts),
        lambda: _canonical_object_write(parts),
    )
    for classifier in classifiers:
        code = classifier()
        if code:
            return code
    if "storage" in parts and "migration" in parts:
        return AUDIT_EVENT_SYSTEM_STORAGE_MIGRATED
    return AUDIT_EVENT_SYSTEM_OPERATION


def _canonical_attachment(parts: list[str]) -> str:
    if "attachment" not in parts and "attachments" not in parts:
        return ""
    if "deleted" in parts or "pruned" in parts:
        return AUDIT_EVENT_TM_ATTACHMENT_DELETED
    if "uploaded" in parts or "created" in parts:
        return "tm.attachment_uploaded"
    return ""

def valid_catalogue_code(code: str) -> bool:
    return (code or "").strip() in AUDIT_EVENT_CODES


def reason_is_valid(reason: str | None) -> bool:
    return bool(reason and len(reason.strip()) >= MIN_AUDIT_REASON_LENGTH)


def catalogue_rows() -> list[dict]:
    """Documented catalogue rows for UI, REST and the future validation pack.

    ``mandatory_reason`` is the effective policy (fixed baseline plus
    administrator additions); the base/custom flags make the non-reducible
    provenance explicit.
    """
    try:
        from .models import AuditReasonPolicy
        custom = {row.event_code for row in AuditReasonPolicy.query.all()}
    except Exception:
        custom = set()
    rows = []
    for code in sorted(AUDIT_EVENT_CATALOGUE):
        base = code in BASE_MANDATORY_REASON_CODES
        added = code in custom
        rows.append({
            "code": code,
            "log_type": "audit",
            "category": code.split(".", 1)[0],
            "description": AUDIT_EVENT_CATALOGUE[code],
            "severity_guidance": "",
            "mandatory_reason": base or added,
            "base_mandatory": base,
            "custom_mandatory": added,
            "effective_mandatory": base or added,
        })
    for code in sorted(OPERATIONAL_EVENT_CATALOGUE):
        rows.append({
            "code": code,
            "log_type": "operational",
            "category": code.split(".", 1)[0],
            "description": OPERATIONAL_EVENT_CATALOGUE[code],
            "severity_guidance": OPERATIONAL_EVENT_SEVERITY_GUIDANCE.get(code, "info"),
            "mandatory_reason": False,
            "base_mandatory": False,
            "custom_mandatory": False,
            "effective_mandatory": False,
        })
    return rows
