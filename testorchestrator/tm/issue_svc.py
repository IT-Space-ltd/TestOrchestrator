"""Issue tracker integration service (main spec §7.13, Delta2 ITG).

Adapter implementations live behind the existing Python registry. Native
vendor adapters share the same bounded HTTP/security layer as the generic
adapter; tracker failures are stored as link warnings and operational events
so an outage never blocks manual execution (ISS-06/ITG-05).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import has_request_context, url_for
from flask_login import current_user

from ..extensions import db
from ..logs import emit, redact
from ..models import record_audit
from .issue_adapter_base import (BaseIssueTrackerAdapter, CAPABILITY_KEYS,
                                 CAPABILITY_LABELS, GenericRestAdapter,
                                 LinkOnlyAdapter, TrackerConfigError,
                                 TrackerRateLimitError, TrackerSyncError,
                                 TrackerUnsupported, normalize_external_id,
                                 validate_http_url, validate_mapping_json,
                                 validate_url_pattern)
from .issue_models import (SYNC_FAILED, SYNC_NOT_REQUIRED,
                           SYNC_SYNCED, TRACKER_BUGZILLA, TRACKER_GITHUB,
                           TRACKER_GITLAB, TRACKER_JIRA_CLOUD,
                           TRACKER_JIRA_DC, TRACKER_LINK_ONLY,
                           TRACKER_MANTIS, TRACKER_REDMINE, TRACKER_REST,
                           TRACKER_YOUTRACK, TRACKER_TYPE_LABELS, TMIssueLink,
                           TMIssueTrackerConnection,
                           TMIssueTrackerProjectMapping)
from .issue_native import (BugzillaAdapter, GitHubIssuesAdapter,
                           GitLabIssuesAdapter, JiraCloudAdapter,
                           JiraDataCenterAdapter, MantisAdapter,
                           RedmineAdapter, YouTrackAdapter)
from .models import TMProject, tm_setting

ISSUE_TRACKER_LOG_COMPONENT = "tm.issue_tracker"

__all__ = [
    "BaseIssueTrackerAdapter", "TrackerConfigError", "TrackerSyncError",
    "TrackerUnsupported", "TrackerRateLimitError", "normalize_external_id",
    "validate_http_url", "validate_mapping_json", "validate_url_pattern",
    "register_tracker_adapter", "adapter_for", "adapter_capabilities",
    "issue_mapping_for_project", "test_tracker_connection",
    "test_tracker_mapping", "list_tracker_projects",
    "list_tracker_issue_types", "build_issue_url", "issue_context",
    "create_remote_issue", "lookup_remote_issue", "sync_issue_link",
    "process_issue_sync", "issue_sync_cache_seconds",
    "issue_execution_plan_visible", "issue_link_visible",
    "issue_display_rows", "issue_text", "utcnow",
]


def utcnow():
    return datetime.now(timezone.utc)


def _aware(value):
    if value is not None and getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class ExtensionTrackerAdapter(BaseIssueTrackerAdapter):
    """Fault-isolating proxy for a PLG tracker adapter instance."""

    _no_fallback = object()

    def __init__(self, extension_key, adapter_class):
        self.extension_key = extension_key
        self.adapter_class = adapter_class
        self.inner = None
        self.supports_create = bool(getattr(adapter_class, "supports_create", False))
        self.supports_lookup = bool(getattr(adapter_class, "supports_lookup", False))

    def _call(self, operation, *args, fallback=_no_fallback, **kwargs):
        from .extension_svc import invoke_extension

        def _operation():
            # Constructor faults are extension faults too: instantiating the
            # adapter inside the invocation boundary keeps Settings, execution
            # and scheduler pages alive while recording the fault.
            if self.inner is None:
                self.inner = self.adapter_class()
            return getattr(self.inner, operation)(*args, **kwargs)

        ok, result = invoke_extension(
            self.extension_key, f"issue tracker adapter {operation}",
            _operation,
            propagate_exceptions=(TrackerConfigError, TrackerSyncError,
                                  TrackerUnsupported))
        if not ok:
            if fallback is not self._no_fallback:
                return fallback
            raise TrackerSyncError(
                "extension issue tracker adapter is unavailable; details are shown in Settings → Extensions")
        return result

    def capability_map(self, connection=None):
        return self._call(
            "capability_map", connection,
            fallback=dict.fromkeys(CAPABILITY_KEYS, False))

    def create_configured(self, connection, project=None):
        return self._call("create_configured", connection, project,
                          fallback=False)

    def issue_url(self, connection, external_id, data=None, project=None):
        return self._call("issue_url", connection, external_id, data, project)

    def lookup(self, connection, external_id, project=None):
        return self._call("lookup", connection, external_id, project=project)

    def create(self, connection, context):
        return self._call("create", connection, context)

    def test_connection(self, connection, mapping=None):
        return self._call("test_connection", connection, mapping)

    def test_mapping(self, connection, mapping):
        return self._call("test_mapping", connection, mapping)

    def list_projects(self, connection):
        return self._call("list_projects", connection)

    def list_issue_types(self, connection, tracker_project=""):
        return self._call("list_issue_types", connection, tracker_project)


class UnavailableExtensionTrackerAdapter(BaseIssueTrackerAdapter):
    """Safe placeholder for a persisted extension tracker type whose package
    is disabled, incompatible or uninstalled.

    Existing connections and issue links must never make core pages or the
    scheduler fail merely because an administrator disabled the contributing
    extension. Capabilities are therefore all false; operations that need the
    remote adapter raise a configuration error through the normal tracker
    error-handling paths instead of an unknown-type exception escaping.
    """

    @staticmethod
    def _unavailable(connection):
        return TrackerConfigError(
            f"The extension providing tracker type '{connection.tracker_type}' is not enabled.")

    def issue_url(self, connection, external_id, data=None, project=None):
        raise self._unavailable(connection)

    def lookup(self, connection, external_id, project=None):
        raise self._unavailable(connection)

    def create(self, connection, context):
        raise self._unavailable(connection)

    def test_connection(self, connection, mapping=None):
        raise self._unavailable(connection)

    def list_projects(self, connection):
        raise self._unavailable(connection)

    def list_issue_types(self, connection, tracker_project=""):
        raise self._unavailable(connection)


def extension_tracker_types() -> dict:
    """Enabled PLG tracker adapter contributions keyed by tracker type."""
    try:
        from .extension_svc import extension_contributions
        return extension_contributions("tracker_adapters")
    except Exception:
        return {}


def tracker_type_choices() -> list[tuple[str, str]]:
    rows = list(TRACKER_TYPE_LABELS.items())
    rows.extend((key, row["label"])
                for key, row in sorted(extension_tracker_types().items()))
    return sorted(rows)


_ADAPTERS = {
    TRACKER_LINK_ONLY: LinkOnlyAdapter,
    TRACKER_REST: GenericRestAdapter,
    TRACKER_JIRA_CLOUD: JiraCloudAdapter,
    TRACKER_JIRA_DC: JiraDataCenterAdapter,
    TRACKER_GITHUB: GitHubIssuesAdapter,
    TRACKER_GITLAB: GitLabIssuesAdapter,
    TRACKER_REDMINE: RedmineAdapter,
    TRACKER_MANTIS: MantisAdapter,
    TRACKER_BUGZILLA: BugzillaAdapter,
    TRACKER_YOUTRACK: YouTrackAdapter,
}


def register_tracker_adapter(tracker_type: str, adapter_class) -> None:
    """ISS-05/PLG adapter registration hook."""
    if not tracker_type or not issubclass(adapter_class, BaseIssueTrackerAdapter):
        raise ValueError("adapter registration requires a BaseIssueTrackerAdapter subclass")
    _ADAPTERS[tracker_type] = adapter_class


def adapter_for(connection) -> BaseIssueTrackerAdapter:
    cls = _ADAPTERS.get(connection.tracker_type)
    if cls is not None:
        return cls()
    contribution = extension_tracker_types().get(connection.tracker_type)
    if contribution is not None:
        return ExtensionTrackerAdapter(
            contribution["extension"], contribution["adapter_class"])
    if str(connection.tracker_type or "").startswith("ext_"):
        return UnavailableExtensionTrackerAdapter()
    raise TrackerConfigError("Unknown issue tracker type.")


def adapter_capabilities(connection) -> list[dict]:
    """Ordered ITG-02 capability disclosure rows for UI/API consumers."""
    values = adapter_for(connection).capability_map(connection)
    return [{"key": key, "label": CAPABILITY_LABELS[key],
             "supported": bool(values.get(key))}
            for key in CAPABILITY_KEYS]


def issue_mapping_for_project(project, connection=None):
    """Return the current per-project mapping only when it belongs to the
    connection currently assigned to the project."""
    if project is None:
        return None
    connection_id = (connection.id if connection is not None else
                     getattr(project, "issue_tracker_connection_id", None))
    if not connection_id:
        return None
    return TMIssueTrackerProjectMapping.query.filter_by(
        project_id=project.id, connection_id=connection_id).first()


def _actor_name() -> str:
    try:
        if has_request_context() and current_user.is_authenticated:
            return current_user.username
    except Exception:
        pass
    return "system"


def _audit_adapter_call(connection, action: str, success: bool,
                        detail: str = "", *, operational=True,
                        commit=True) -> None:
    """ITG-07 connection-level audit + operational record.

    Details deliberately contain only the connection/action/outcome and a
    redacted exception class or short status — never payload fields,
    credentials, issue text or URLs with query material.
    """
    outcome = "succeeded" if success else "failed"
    safe_detail = redact(detail)[:160]
    record_audit(_actor_name(), "tm.issue_tracker.adapter_call",
                 f"{connection.name}: {action} {outcome}"
                 + (f" — {safe_detail}" if safe_detail else ""),
                 commit=commit)
    if operational:
        emit(ISSUE_TRACKER_LOG_COMPONENT,
             f"Adapter call {action} {outcome} on connection {connection.name}"
             + (f": {safe_detail}" if safe_detail else ""),
             severity="info" if success else "warning", category="system")


def test_tracker_connection(connection) -> dict:
    """Run the adapter's connection-level test with ITG-07 accounting."""
    try:
        result = adapter_for(connection).test_connection(connection)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _audit_adapter_call(connection, "connection-test", False,
                            exc.__class__.__name__)
        raise
    _audit_adapter_call(connection, "connection-test", True,
                        result.get("message", ""))
    return result


def test_tracker_mapping(connection, mapping) -> dict:
    """Run the adapter's per-project mapping test before a mapping is saved."""
    try:
        result = adapter_for(connection).test_mapping(connection, mapping)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _audit_adapter_call(connection, "mapping-test", False,
                            exc.__class__.__name__)
        raise
    _audit_adapter_call(connection, "mapping-test", True,
                        result.get("message", ""))
    return result


def list_tracker_projects(connection) -> list[dict]:
    try:
        rows = adapter_for(connection).list_projects(connection)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _audit_adapter_call(connection, "list-projects", False,
                            exc.__class__.__name__)
        raise
    _audit_adapter_call(connection, "list-projects", True,
                        f"{len(rows)} projects")
    return rows


def list_tracker_issue_types(connection, tracker_project="") -> list[dict]:
    try:
        rows = adapter_for(connection).list_issue_types(
            connection, tracker_project)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _audit_adapter_call(connection, "list-issue-types", False,
                            exc.__class__.__name__)
        raise
    _audit_adapter_call(connection, "list-issue-types", True,
                        f"{len(rows)} issue types")
    return rows


def build_issue_url(connection, external_id: str) -> str:
    return adapter_for(connection).issue_url(connection, external_id)


def _platform_name(execution) -> str:
    if not execution.platform_id:
        return ""
    from .models import TMPlatform
    platform = db.session.get(TMPlatform, execution.platform_id)
    return platform.name if platform is not None else ""


def issue_context(project, plan, build, execution, case, version=None,
                  *, summary="", description="") -> dict:
    """Prefill data mandated by ITG-03/ISS-03.

    The editable payload carries case identifier and version, steps, actual
    result, build, platform and a back-link. The current per-project native
    mapping is included for adapter payload construction but is never
    rendered as secret material.
    """
    from .models import TMTestCaseVersion
    if version is None:
        version = db.session.get(TMTestCaseVersion, execution.case_version_id)
    steps = _issue_step_lines(version)
    actual_result = _issue_actual_result(execution)
    failed_step = _failed_step_detail(version, execution)
    back_link = url_for("tm.execute_view", project_id=project.id,
                        plan_id=plan.id, build=build.id,
                        platform=execution.platform_id or "", case=case.id,
                        _external=True)
    default_description = _issue_default_description(
        plan, build, execution, case, version, steps,
        actual_result, failed_step, back_link)
    default_summary = (f"{case.identifier}: {version.title if version else case.identifier}"
                       f" — {execution.status.value}")
    mapping = issue_mapping_for_project(project)
    context = {
        "project_code": project.code,
        "project_name": project.name,
        "case_identifier": case.identifier,
        "case_version": version.version if version is not None else "",
        "case_title": version.title if version else "",
        "case_summary": version.summary if version else "",
        "steps_text": "\n".join(steps),
        "actual_result": actual_result,
        "failed_step_position": failed_step.get("position", ""),
        "failed_step_action": failed_step.get("action", ""),
        "failed_step_expected": failed_step.get("expected", ""),
        "failed_step_actual": failed_step.get("actual", ""),
        "notes": execution.notes,
        "status": execution.status.value,
        "executor": execution.executor,
        "executed_at": execution.executed_at.isoformat(sep=" ")
        if execution.executed_at else "",
        "plan_identifier": plan.identifier,
        "plan_name": plan.name,
        "build_name": build.name,
        "platform_name": _platform_name(execution),
        "execution_id": execution.id,
        "back_link": back_link,
        "summary": summary or default_summary[:512],
        "description": description or default_description,
        "issue_mapping": mapping,
        "tracker_project": mapping.tracker_project if mapping else "",
        "issue_type": mapping.issue_type if mapping else "",
    }
    return context


def _issue_step_lines(version):
    if version is None:
        return []
    return [f"{index}. {step.action}"
            + (f" — expected: {step.expected}" if step.expected else "")
            for index, step in enumerate(version.steps, 1)]


def _issue_actual_result(execution) -> str:
    actual_parts = []
    if execution.notes:
        actual_parts.append(f"Execution notes: {execution.notes}")
    for step in execution.step_results:
        if step.actual:
            actual_parts.append(f"Step {step.position + 1}: {step.actual}")
    return "\n".join(actual_parts)


def _failed_step_detail(version, execution) -> dict:
    """Identify the first failed/blocked step and join it to the immutable
    case-version step text so the issue contains expected and actual data."""
    for result in execution.step_results:
        status = getattr(result.status, "value", result.status)
        if status not in ("failed", "blocked"):
            continue
        step = None
        if version is not None and 0 <= result.position < len(version.steps):
            step = version.steps[result.position]
        return {
            "position": result.position + 1,
            "action": step.action if step is not None else "",
            "expected": step.expected if step is not None else "",
            "actual": result.actual or "",
        }
    return {}


def _issue_default_description(plan, build, execution, case,
                               version, steps, actual_result, failed_step,
                               back_link):
    failed_lines = []
    if failed_step:
        failed_lines = [
            "",
            "Failed step:",
            f"{failed_step['position']}. {failed_step['action']}",
            f"Expected: {failed_step['expected'] or '(none recorded)'}",
            f"Actual: {failed_step['actual'] or '(none recorded)'}",
        ]
    return "\n".join(part for part in [
        f"{execution.status.value.upper()} execution of {case.identifier}: "
        f"{version.title if version else ''}"
        + (f" (version {version.version})" if version is not None else ""),
        f"Plan: {plan.identifier} — {plan.name}",
        f"Build: {build.name}",
        f"Platform: {_platform_name(execution) or '(none)'}",
        "",
        "Steps:",
        "\n".join(steps) or "(no steps)",
        *failed_lines,
        "",
        "Actual result:",
        actual_result or "(no actual-result notes)",
        "",
        f"Back-link: {back_link}",
    ] if part != "")


def create_remote_issue(connection, context: dict) -> dict:
    adapter = adapter_for(connection)
    try:
        result = adapter.create(connection, context)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _audit_adapter_call(connection, "create-issue", False,
                            exc.__class__.__name__)
        raise
    _audit_adapter_call(connection, "create-issue", True,
                        result.get("external_id", ""))
    return result


def lookup_remote_issue(connection, external_id: str, project=None) -> dict:
    adapter = adapter_for(connection)
    try:
        result = adapter.lookup(connection, external_id, project=project)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _audit_adapter_call(connection, "lookup-issue", False,
                            exc.__class__.__name__)
        raise
    _audit_adapter_call(connection, "lookup-issue", True,
                        result.get("external_id", external_id))
    return result


def issue_sync_cache_seconds() -> int:
    """Configurable status-lookup cache period used by the scheduler."""
    try:
        value = int(tm_setting("issue.sync_cache_seconds", "300"))
    except (TypeError, ValueError):
        value = 300
    return min(86400, max(30, value))


def _sync_backoff_seconds(attempts: int, retry_after=None) -> int:
    if retry_after:
        return min(3600, max(30, int(retry_after)))
    base = max(60, issue_sync_cache_seconds())
    exponent = min(max(attempts, 1) - 1, 5)
    return min(3600, base * (2 ** exponent))


def _set_next_sync(link: TMIssueLink, now, seconds: int) -> None:
    link.next_sync_at = now + timedelta(seconds=seconds)


def _sync_failure(link: TMIssueLink, message: str, retry_after=None,
                  *, commit=True) -> None:
    now = utcnow()
    link.sync_state = SYNC_FAILED
    link.sync_error = redact(message)[:512]
    link.last_sync_at = now
    _set_next_sync(link, now, _sync_backoff_seconds(
        link.sync_attempts, retry_after))
    if commit:
        db.session.commit()
        emit(ISSUE_TRACKER_LOG_COMPONENT,
             f"Issue sync failed for {link.external_id}: {link.sync_error}",
             severity="warning", category="system", project_id=link.project_id,
             execution_id=link.execution_id)


def _link_only_sync(link: TMIssueLink, adapter, connection, *,
                    commit=True) -> bool:
    try:
        project = db.session.get(TMProject, link.project_id)
        link.url = adapter.issue_url(connection, link.external_id,
                                     project=project)
    except ValueError as exc:
        link.sync_attempts += 1
        _sync_failure(link, str(exc), commit=commit)
        return False
    link.sync_state = SYNC_NOT_REQUIRED
    link.sync_error = ""
    link.last_sync_at = utcnow()
    link.next_sync_at = None
    if commit:
        db.session.commit()
    return True


def _lookup_cache_fresh(link: TMIssueLink) -> bool:
    if link.sync_state != SYNC_SYNCED or link.last_sync_at is None:
        return False
    age = (utcnow() - _aware(link.last_sync_at)).total_seconds()
    return age < issue_sync_cache_seconds()


def _apply_lookup_result(link: TMIssueLink, adapter, connection,
                         data: dict) -> None:
    project = db.session.get(TMProject, link.project_id)
    link.external_id = data.get("external_id") or link.external_id
    link.summary = data.get("summary", "")[:512]
    link.status = data.get("status", "")[:128]
    link.resolved = bool(data.get("resolved"))
    try:
        fallback_url = adapter.issue_url(connection, link.external_id,
                                         project=project)
    except ValueError:
        fallback_url = ""
    link.url = (data.get("url") or fallback_url)[:1024]
    now = utcnow()
    link.sync_state = SYNC_SYNCED
    link.sync_error = ""
    link.last_sync_at = now
    _set_next_sync(link, now, issue_sync_cache_seconds())


def _use_fresh_lookup_cache(link: TMIssueLink, *, commit=True) -> bool:
    cache_until = _aware(link.last_sync_at) + timedelta(
        seconds=issue_sync_cache_seconds())
    if _aware(link.next_sync_at) != cache_until:
        link.next_sync_at = cache_until
        if commit:
            db.session.commit()
    return True


def _lookup_sync_failure(link: TMIssueLink, connection, exc,
                         *, commit=True) -> bool:
    retry_after = (exc.retry_after
                   if isinstance(exc, TrackerRateLimitError) else None)
    _audit_adapter_call(connection, "status-sync", False,
                        exc.__class__.__name__, operational=False,
                        commit=commit)
    _sync_failure(link, str(exc), retry_after, commit=commit)
    return False


def _complete_lookup_sync(link: TMIssueLink, connection, *,
                          commit=True) -> bool:
    if commit:
        db.session.commit()
    _audit_adapter_call(connection, "status-sync", True, link.external_id,
                        operational=False, commit=commit)
    message = (f"Issue sync retry succeeded for {link.external_id} "
               f"after {link.sync_attempts} attempts"
               if link.sync_attempts > 1 else
               f"Issue sync succeeded for {link.external_id}")
    if commit:
        emit(ISSUE_TRACKER_LOG_COMPONENT, message, severity="info",
             category="system", project_id=link.project_id,
             execution_id=link.execution_id)
    return True


def sync_issue_link(link: TMIssueLink, *, force=True, commit=True) -> bool:
    """Best-effort display-metadata sync for one stored link.

    Failures are persisted and logged instead of raised into the execution
    workflow (ISS-06). ``force`` is the manual-retry behavior; the scheduler
    passes ``False`` so the configurable lookup cache is respected.
    """
    connection = link.connection or db.session.get(
        TMIssueTrackerConnection, link.connection_id)
    if connection is None or not connection.active:
        _sync_failure(link, "the assigned tracker connection is inactive or missing",
                      commit=commit)
        return False
    adapter = adapter_for(connection)
    capabilities = adapter.capability_map(connection)
    if not capabilities.get("issue_lookup"):
        return _link_only_sync(link, adapter, connection, commit=commit)
    if not force and _lookup_cache_fresh(link):
        return _use_fresh_lookup_cache(link, commit=commit)

    project = db.session.get(TMProject, link.project_id)
    link.sync_attempts += 1
    try:
        data = adapter.lookup(connection, link.external_id, project=project)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        return _lookup_sync_failure(link, connection, exc, commit=commit)
    _apply_lookup_result(link, adapter, connection, data)
    return _complete_lookup_sync(link, connection, commit=commit)


def _sync_candidate(link: TMIssueLink, now) -> bool:
    if link.sync_state == SYNC_NOT_REQUIRED:
        return False
    if link.next_sync_at is None:
        return True
    return _aware(link.next_sync_at) <= now


def process_issue_sync(limit=20) -> int:
    """ITG-05 bounded scheduler sweep for due issue status lookups."""
    now = utcnow()
    processed = 0
    base = TMIssueLink.query.filter(
        TMIssueLink.sync_state != SYNC_NOT_REQUIRED)
    unscheduled = base.filter(TMIssueLink.next_sync_at.is_(None)
                              ).limit(limit).all()
    due = base.filter(TMIssueLink.next_sync_at <= now).order_by(
        TMIssueLink.next_sync_at.asc()).limit(limit).all()
    rows = list({row.id: row for row in unscheduled + due}.values())
    for link in rows:
        if processed >= limit:
            break
        connection = link.connection or db.session.get(
            TMIssueTrackerConnection, link.connection_id)
        if connection is None or not connection.active or \
                not _sync_candidate(link, now):
            continue
        sync_issue_link(link, force=False)
        processed += 1
    return processed


def issue_execution_plan_visible(user, project, execution):
    """Return the execution plan when issue metadata for that execution is
    visible to the user, else None.

    Link rows are execution-provenanced, so ACC-30 plan restrictions and
    ACC-32 assigned-only Tester visibility apply even when the link is
    rendered from a case-level or report surface. ACC-31 decides whether the
    user is effectively a Tester in that plan.
    """
    from .models import TMPlan, TMPlanEntry, plan_visible_to, role_in_plan
    from .permissions import role_in_project
    if execution is None or project is None:
        return None
    plan = db.session.get(TMPlan, execution.plan_id)
    if plan is None or plan.project_id != project.id \
            or not plan_visible_to(user, plan):
        return None
    project_role = role_in_project(user, project.id)
    if not project.opt_tester_assigned_only \
            or role_in_plan(user, plan, project_role) != "tester":
        return plan
    entry = TMPlanEntry.query.filter_by(
        plan_id=execution.plan_id, case_id=execution.case_id).first()
    if entry is None:
        return None
    from .assign_models import assignment_for
    assignment = assignment_for(entry.id, execution.build_id,
                                execution.platform_id)
    if assignment is None or assignment.user_id != user.id:
        return None
    return plan


def issue_link_visible(user, link) -> bool:
    """Visibility predicate for one execution-provenanced issue link."""
    from .exec_models import TMExecution
    execution = link.execution or db.session.get(
        TMExecution, link.execution_id)
    project = db.session.get(TMProject, link.project_id)
    return issue_execution_plan_visible(
        user, project, execution) is not None


def issue_display_rows(links):
    """Sorted unique display rows for report/export rendering."""
    seen = set()
    rows = []
    for link in sorted(links, key=lambda row: (row.external_id.lower(), row.id)):
        key = (link.connection_id, link.external_id.lower())
        if key in seen:
            continue
        seen.add(key)
        rows.append(link)
    return rows


def issue_text(links) -> str:
    """Compact semicolon-separated linked-issue text for tabular reports."""
    return "; ".join(
        link.external_id
        + (f" ({link.status})" if link.status else "")
        + (f" — {link.summary}" if link.summary else "")
        for link in issue_display_rows(links))
