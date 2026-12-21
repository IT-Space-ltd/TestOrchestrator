"""Plain-English audit detail construction.

Audit events keep their machine-readable ``event`` key for filtering. The
free-text detail column is written as a sentence for new rows; historical
rows are deliberately left untouched.
"""

from __future__ import annotations

import re

PAGE_VIEWS = {
    "audit": ("page.audit", "viewed the audit page"),
    "logs": ("page.logs", "viewed the operational log page"),
    "changelog": ("page.changelog", "viewed the changelog page"),
    "network": ("page.network", "opened network and certificate settings"),
    "users": ("page.users", "opened user administration"),
    "secrets": ("page.secrets", "opened credential administration"),
    "infrastructure": (
        "page.infrastructure", "opened infrastructure administration"),
}
_PAGE_EVENTS = dict(PAGE_VIEWS.values())

_AUTH_SENTENCES = {
    "login.success": "signed in",
    "login.saml_success": "signed in with SAML",
    "login.ldap_success": "signed in with LDAP",
    "login.failure": "failed to sign in",
    "login.rate_limited": "was rate limited while signing in",
    "logout": "signed out",
    "password.changed": "changed their password",
    "password.bootstrap_replaced": "replaced the bootstrap password",
}

_EVENT_ACTIONS = {
    "access.remote_blocked": "was blocked during a remote access attempt",
    "api.auth.denied": "was denied access to the API",
    "bootstrap.admin_provisioned": (
        "provisioned the bootstrap administrator account"),
    "execution.cancel_requested": "requested cancellation of an execution",
    "execution.reconciled_unknown": "reconciled an unknown execution result",
    "execution.result_received": "received an execution result",
    "integrations.hidden_key.rejected": "rejected a hidden integration key",
    "logs.export": "exported log rows",
    "logs.export.denied": "was refused a log export",
    "logs.export.done": "completed a log export",
    "logs.export.download": "downloaded a log export",
    "logs.export.failed": "failed a log export",
    "network.address": "updated the network address settings",
    "network.ports": "updated the network port settings",
    "release.run": "queued executions for a release",
    "services.restart_requested": "requested a service restart",
    "services.restart_result": "recorded the result of a service restart",
    "schedule.fire_failed": "failed to fire a schedule",
    "schedule.misfire_skipped": "skipped a misfired scheduled run",
    "schedule.overlap_skipped": "skipped an overlapping scheduled run",
    "schedule.run_now": "ran a schedule immediately",
    "schedule.target_unavailable": (
        "skipped a scheduled run because its target was unavailable"),
    "suite.sync_to_repo": "created a repository synchronization draft for a test suite",
    "artifacts.capture_excluded": "excluded artifacts from execution capture",
    "artifacts.store_failed": "failed to store execution artifacts",
    "artifacts.content_conflict": (
        "kept the original artifacts after a content conflict"),
    "backup.create_denied": "was denied permission to create a backup",
    "backup.create_failed": "failed to create a backup",
    "backup.restore_denied": "was denied permission to restore a backup",
    "backup.restore_failed": "failed to restore a backup",
    "backup.validate_failed": "failed to validate a backup",
    "backup.validate_ok": "validated a backup successfully",
    "cert.import_rejected": "rejected a certificate import",
    "database.postgresql_activation_staged": "staged PostgreSQL activation",
    "database.postgresql_configured": "configured PostgreSQL",
    "database.postgresql_initialized": "initialized PostgreSQL",
    "database.postgresql_migration_abandoned": (
        "abandoned the PostgreSQL migration"),
    "database.postgresql_migration_started": "started the PostgreSQL migration",
    "database.postgresql_test_failed": "failed the PostgreSQL connection test",
    "database.postgresql_test_passed": "passed the PostgreSQL connection test",
    "evidence.orphans_pruned": "pruned orphaned evidence files",
    "execution.access_blocked": "blocked access to an execution",
    "execution.collect_redriven": (
        "re-drove result collection for an interrupted execution"),
    "execution.delete_queued": "queued an execution for deletion",
    "execution.dispatch_skipped": "skipped dispatching an execution",
    "execution.publish_queued": "queued an execution report for publishing",
    "execution.queue_deadline_expired": (
        "failed a queued execution because its queue deadline expired"),
    "execution.retry_blocked": "blocked an automatic execution retry",
    "execution.retry_queued": "queued an execution retry",
    "execution.unit_run_queued": "queued a unit run",
    "execution.unknown_resolved": "resolved an unknown execution",
    "execution.buildbot_aborted_unrequested": (
        "detected an unrequested Buildbot abort"),
    "execution.buildbot_adopted": "adopted a Buildbot execution",
    "execution.buildbot_dispatched": "dispatched an execution to Buildbot",
    "execution.buildbot_retry_attempt": (
        "attempted a Buildbot retry for an execution"),
    "execution.bulk_cancel": "requested bulk cancellation of executions",
    "execution.cancel_confirmed_unlaunched": (
        "confirmed cancellation of an unlaunched execution"),
    "execution.deps_prepare": "prepared execution dependencies",
    "execution.engine_termination": (
        "detected premature engine termination for an execution"),
    "execution.interrupted_partial": (
        "recorded partial results for an interrupted execution"),
    "execution.link_release": "linked an execution to a release",
    "execution.unparsable_report": "could not parse an execution report",
    "ingest.duplicate": "rejected a duplicate result intake",
    "framework_project.native_collect": (
        "queued native inventory collection for a framework project"),
    "ingest.rate_limited": "rate limited an intake request",
    "network.applied": "applied the network configuration",
    "network.apply_failed": "failed to apply the network configuration",
    "network.rollback": "rolled back the network configuration",
    "module.to.cancel_runs": (
        "cancelled active automation executions while switching off the module"),
    "plan.stop_on_failure_cancel": (
        "cancelled an execution because stop-on-failure triggered"),
    "report.export": "exported a report",
    "report_schedule.failed": "failed to generate a scheduled report",
    "report_schedule.retention_cap_warning": (
        "paused scheduled report generation because stored reports reached their cap"),
    "results.content_conflict": (
        "kept the original results after a content conflict"),
    "retention.sweep": "ran a retention sweep",
    "runner.drain": "changed the draining state of a runner",
    "runtime.exec_validate": "validated a runtime executable for a project",
    "runtime.probe": "probed a runtime",
    "runtime.projects_set": "assigned projects to a runtime",
    "runtime.readiness": "updated runtime readiness",
    "tm.assign.assigned": "assigned test-plan entries",
    "tm.assign.reassigned": "reassigned test-plan entries",
    "tm.assign.removed": "removed test-plan entry assignments",
    "tm.inventory.deactivated": "deactivated an inventory item",
    "tm.inventory.reactivated": "reactivated an inventory item",
    "tm.link.health.ignore": "ignored broken linked objects in link health",
    "tm.link.health.reverify": "queued linked objects for verification in link health",
    "tm.link.health.unignore": "stopped ignoring broken linked objects in link health",
    "tm.link.health.unlink": "unlinked broken objects in link health",
    "tm.api.execution.dependency_override": (
        "overrode an execution dependency through the REST API"),
    "tm.api.settings.watching": (
        "updated watched-change settings through the REST API"),
    "tm.api.watch.feed_read_all": (
        "marked every watched-change feed entry as read through the REST API"),
    "tm.cf.project": "updated project enablement for a custom field",
    "tm.execution.bulk": "recorded bulk execution results",
    "tm.execution.dependency_override": "overrode an execution dependency",
    "tm.extension.auto_disabled": (
        "automatically disabled an extension after repeated failures"),
    "tm.issue.created_linked": "created and linked an issue",
    "tm.issue_tracker.adapter_call": "called an issue tracker adapter",
    "tm.link.project.settings": "updated automation-link project settings",
    "tm.plan.urgency_bulk": "bulk-updated test-plan entry urgency",
    "tm.plan.version_adoption": (
        "adopted newer test-case versions in a test plan"),
    "tm.requirement_source.adapter_call": (
        "called a requirement source adapter"),
    "tm.spec.bulk": "applied a bulk test-case operation",
    "tm.watch.feed_read": "marked a watched-change feed entry as read",
    "tm.watch.feed_read_all": "marked every watched-change feed entry as read",
    "user.directory_import": "imported users from a directory",
    "user.tm_auto_watch": "updated their automatic-watch preference",
    "user.tm_settings": "updated their Drumlin user settings",
}

_ACTION_WORDS = {
    "abandoned": "abandoned",
    "activate": "activated",
    "archive": "archived",
    "accepted": "accepted",
    "accessed": "accessed",
    "activated": "activated",
    "added": "added",
    "applied": "applied",
    "approved": "approved",
    "archived": "archived",
    "blocked": "blocked",
    "bound": "bound",
    "cancelled": "cancelled",
    "canceled": "canceled",
    "checked": "checked",
    "close": "closed",
    "closed": "closed",
    "complete": "completed",
    "completed": "completed",
    "configured": "configured",
    "confirm": "confirmed",
    "copied": "copied",
    "corrected": "corrected",
    "created": "created",
    "deactivated": "deactivated",
    "deleted": "deleted",
    "delivered": "delivered",
    "denied": "denied",
    "download": "downloaded",
    "detached": "detached",
    "disabled": "disabled",
    "discovered": "discovered",
    "downloaded": "downloaded",
    "edited": "updated",
    "enabled": "enabled",
    "excluded": "excluded",
    "executed": "executed",
    "expired": "expired",
    "exported": "exported",
    "failed": "failed",
    "fired": "fired",
    "generated": "generated",
    "import": "imported",
    "imported": "imported",
    "initialized": "initialized",
    "issued": "issued",
    "linked": "linked",
    "merged": "merged",
    "moved": "moved",
    "opened": "opened",
    "passed": "passed",
    "preview": "previewed",
    "previewed": "previewed",
    "probed": "probed",
    "provisioned": "provisioned",
    "pruned": "pruned",
    "published": "published",
    "queued": "queued",
    "read": "marked as read",
    "received": "received",
    "recorded": "recorded",
    "redriven": "redriven",
    "registered": "registered",
    "rejected": "rejected",
    "removed": "removed",
    "renamed": "renamed",
    "reopen": "reopened",
    "reopened": "reopened",
    "replaced": "replaced",
    "requested": "requested",
    "reset": "reset",
    "resolved": "resolved",
    "resumed": "resumed",
    "retired": "retired",
    "retried": "retried",
    "retry": "retried",
    "revoked": "revoked",
    "rotated": "rotated",
    "saved": "saved",
    "skipped": "skipped",
    "staged": "staged",
    "started": "started",
    "stored": "stored",
    "synced": "synchronized",
    "test": "tested",
    "tested": "tested",
    "toggle": "changed the state of",
    "toggled": "changed the state of",
    "transition": "changed the status of",
    "unbound": "unbound",
    "unlinked": "unlinked",
    "updated": "updated",
    "view": "viewed",
    "uploaded": "uploaded",
}

_OBJECT_WORDS = {
    "access": "access",
    "adapter": "adapter",
    "adoption": "adoption",
    "api": "API",
    "artifact": "artifact",
    "artifacts": "artifacts",
    "assignment": "assignment",
    "attachment": "attachment",
    "attachments": "attachments",
    "audit": "audit",
    "auth": "authentication",
    "baseline": "baseline",
    "binding": "binding",
    "build": "build",
    "case": "test case",
    "cf": "custom field",
    "ci": "CI",
    "comment": "comment",
    "connection": "connection",
    "copy": "copy",
    "credential": "credential",
    "document": "document",
    "endpoint": "endpoint",
    "entry": "entry",
    "execution": "execution",
    "export": "export",
    "extension": "extension",
    "feed": "feed",
    "field": "field",
    "filter": "filter",
    "group": "group",
    "health": "health",
    "home": "home page",
    "import": "import",
    "integration": "integration",
    "intake": "result intake",
    "inventory": "inventory",
    "issue": "issue",
    "keyword": "keyword",
    "keywords": "keywords",
    "link": "link",
    "logs": "logs",
    "member": "project member",
    "migration": "migration",
    "milestone": "milestone",
    "module": "module",
    "network": "network",
    "options": "options",
    "plan": "test plan",
    "platform": "platform",
    "project": "project",
    "relation": "relation",
    "repository": "repository",
    "requirement": "requirement",
    "result": "result",
    "review": "review",
    "script": "script",
    "search": "search",
    "secret": "credential",
    "secrets": "credentials",
    "settings": "settings",
    "source": "source",
    "spec": "specification",
    "specification": "specification",
    "status": "status",
    "storage": "storage",
    "suite": "test suite",
    "sync": "synchronization",
    "template": "text template",
    "token": "token",
    "tracker": "tracker",
    "user": "user",
    "version": "version",
    "watch": "watch",
    "watching": "watching",
    "webhook": "webhook",
    "xml": "XML",
}

_OBJECT_COMPOUNDS = {
    ("execution", "result"): "execution result",
    ("remote", "access"): "remote access",
}

_UPDATE_OBJECT_NOUNS = {
    "access", "mapping", "policy", "preference", "role", "settings",
    "status", "threshold",
}
_API_OBJECT_STARTS = {"token", "settings", "auth"}
_OPAQUE_REFERENCE_RE = re.compile(r"^[0-9a-fA-F]{32}(?:\b|:)")


def record_page_view(username: str, page: str) -> None:
    """Record one of the common administration page-view audit events."""
    event, action = PAGE_VIEWS[page]
    from .models import record_audit
    record_audit(username, event, _sentence(f"{_actor(username)} {action}"))


def plain_audit_detail(username: str, event: str, detail: str = "") -> str:
    """Return the record-time plain-English detail for an audit event.

    Object identifiers and operational specifics supplied by the call site
    remain in the sentence, so existing detail searches continue to work.
    """
    actor = _actor(username)
    text = _clean(detail)
    event_key = _clean(event).lower()
    if event_key in _PAGE_EVENTS:
        return _sentence(f"{actor} {_PAGE_EVENTS[event_key]}")
    if _already_sentence(text):
        return _sentence(text)
    if event_key in _AUTH_SENTENCES:
        return _sentence(f"{actor} {_AUTH_SENTENCES[event_key]}")
    if event_key == "user.reset" and text:
        return _sentence(f"{actor} reset the password for user {text}")
    if event_key in {"user.project_access", "user.timezone"} and text:
        return _user_change_sentence(actor, event_key, text)
    module_toggle = re.fullmatch(r"module\.([^.]+)\.toggled", event_key)
    if module_toggle and text:
        state_change = re.search(r"(?:^|\s)(off->on|on->off)$", text)
        if state_change:
            module_name = text[:state_change.start()].strip() or module_toggle.group(1)
            return _sentence(
                f"{actor} changed the state of {module_name} "
                f"({state_change.group(1)})")
    if event_key.startswith("tm.settings."):
        area = event_key.removeprefix("tm.settings.").replace("_", " ")
        return _settings_sentence(actor, area, text)
    return _generic_sentence(actor, event_key, text)


def _actor(username) -> str:
    return _clean(username) or "unknown user"


def _clean(value) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _sentence(text: str) -> str:
    text = _clean(text)
    if not text:
        return ""
    if text.endswith((".", "!", "?")):
        return text
    return text + "."


def _already_sentence(text: str) -> bool:
    return bool(text) and " " in text and text.endswith((".", "!", "?"))


def _settings_sentence(actor: str, area: str, detail: str) -> str:
    base = f"{actor} updated the {area} settings"
    if detail.lower() in {"", "updated", "saved"}:
        return _sentence(base)
    return _sentence(f"{base}: {detail}")


def _user_change_sentence(actor: str, event: str, detail: str) -> str:
    label = ("project access" if event == "user.project_access"
             else "the display time zone")
    target, separator, change = detail.partition(":")
    if not separator:
        return _sentence(f"{actor} changed {label}: {detail}")
    return _sentence(
        f"{actor} changed {label} for user {target.strip()}: "
        f"{change.strip()}")


def _generic_sentence(actor: str, event: str, detail: str) -> str:
    exact_action = _EVENT_ACTIONS.get(event)
    if exact_action is not None:
        base = f"{actor} {exact_action}"
    else:
        parts, via_api = _event_parts(event)
        action_token = parts[-1] if parts else "event"
        action = _ACTION_WORDS.get(action_token)
        object_parts = parts[:-1] if action is not None else parts
        if action_token in _UPDATE_OBJECT_NOUNS:
            action = "updated"
            object_parts = parts
        elif action is None:
            action = "recorded"
        obj = _object_phrase(object_parts)
        base = f"{actor} {action}"
        if obj:
            base += f" the {obj}"
        if via_api:
            base += " through the REST API"
    return _finish_sentence(base, detail)


def _finish_sentence(base: str, detail: str) -> str:
    if detail and _OPAQUE_REFERENCE_RE.match(detail):
        return _sentence(f"{detail} — {base}")
    if detail:
        return _sentence(f"{base}: {detail}")
    return _sentence(base)


def _event_parts(event: str) -> tuple[list[str], bool]:
    parts = [part for part in re.split(r"[._\-\s]+", event.lower()) if part]
    if parts and parts[0] == "tm":
        parts.pop(0)
    via_api = False
    if (len(parts) > 1 and parts[0] == "api"
            and parts[1] not in _API_OBJECT_STARTS):
        via_api = True
        parts.pop(0)
    return parts, via_api


def _object_phrase(parts: list[str]) -> str:
    compound = _OBJECT_COMPOUNDS.get(tuple(parts))
    if compound:
        return compound
    words = [_OBJECT_WORDS.get(part, part) for part in parts]
    return " ".join(word for word in words if word).strip()
