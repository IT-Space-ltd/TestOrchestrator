"""Issue tracker adapter service (main spec §7.13).

Version 1 implements the two mandated adapter types behind a small Python
plugin registry: link-only and generic REST. Additional tracker-specific
adapters can be registered without changing routes or models.

Outbound tracker calls are deliberately bounded and never occur while a
result is being recorded. Link rows are stored first; lookup/create/sync
failure is persisted as a warning state and written to the operational log
so an outage does not block manual execution (ISS-06).
"""

import json
import re
from datetime import datetime, timezone
from urllib.parse import quote, urljoin, urlparse

import requests
from flask import current_app, url_for

from ..extensions import db
from ..logs import emit, redact
from ..secrets_store import SecretError, read_secret
from .issue_models import (SYNC_FAILED, SYNC_NOT_REQUIRED, SYNC_SYNCED,
                           TRACKER_LINK_ONLY, TRACKER_REST, TMIssueLink,
                           TMIssueTrackerConnection)

TIMEOUT = (3.0, 8.0)
MAX_EXTERNAL_ID = 255


class TrackerConfigError(ValueError):
    """Invalid administrator adapter configuration."""


class TrackerSyncError(RuntimeError):
    """Remote tracker unavailable or returned unusable data."""


class TrackerUnsupported(RuntimeError):
    """Operation is not supported by the selected adapter type."""


class _FormatMap(dict):
    def __missing__(self, _key):
        return ""


def _clean_text(value, limit=512) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "",
                  str(value or "")).strip()[:limit]


def normalize_external_id(value: str) -> str:
    """Validate the user-entered tracker key/id (ISS-03)."""
    external_id = _clean_text(value, MAX_EXTERNAL_ID + 1)
    if not external_id:
        raise ValueError("Issue ID is required.")
    if len(external_id) > MAX_EXTERNAL_ID:
        raise ValueError("Issue ID is too long.")
    if any(ch in external_id for ch in "\r\n{}"):
        raise ValueError("Issue ID contains unsupported characters.")
    return external_id


def validate_http_url(value: str, *, label="URL") -> str:
    value = (value or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise TrackerConfigError(f"{label} must be an absolute http(s) URL.")
    if parsed.username or parsed.password:
        raise TrackerConfigError(
            f"{label} must not embed credentials — use a credential reference.")
    if len(value) > 1024:
        raise TrackerConfigError(f"{label} is too long.")
    return value


def validate_url_pattern(value: str, *, label="URL pattern",
                         require_issue_id=False, allow_blank=True) -> str:
    value = (value or "").strip()
    if not value:
        if allow_blank:
            return ""
        raise TrackerConfigError(f"{label} is required.")
    if len(value) > 1024 or any(ch in value for ch in "\r\n\x00"):
        raise TrackerConfigError(f"{label} is invalid.")
    if require_issue_id and "{issue_id}" not in value:
        raise TrackerConfigError(f"{label} must contain {{issue_id}}.")
    parsed = urlparse(value)
    if parsed.scheme and parsed.scheme not in ("http", "https"):
        raise TrackerConfigError(f"{label} must use http(s) when absolute.")
    if parsed.username or parsed.password:
        raise TrackerConfigError(
            f"{label} must not embed credentials — use a credential reference.")
    return value


def validate_mapping_json(raw: str) -> str:
    """Validate and canonicalise the generic REST field-mapping JSON."""
    raw = (raw or "").strip() or "{}"
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise TrackerConfigError("Field mapping must be valid JSON.") from exc
    if not isinstance(value, dict):
        raise TrackerConfigError("Field mapping must be a JSON object.")
    for section in ("create", "response"):
        if section in value and not isinstance(value[section], dict):
            raise TrackerConfigError(
                f"Field mapping section '{section}' must be an object.")
    return json.dumps(value, sort_keys=True)


def _render_text(template: str, context: dict) -> str:
    values = _FormatMap({key: str(value) for key, value in context.items()})
    try:
        return str(template or "").format_map(values)
    except (KeyError, IndexError, ValueError) as exc:
        raise TrackerConfigError(
            "A field-mapping template is malformed.") from exc


def _render_data(value, context: dict):
    if isinstance(value, str):
        return _render_text(value, context)
    if isinstance(value, list):
        return [_render_data(item, context) for item in value]
    if isinstance(value, dict):
        return {str(key): _render_data(item, context)
                for key, item in value.items()}
    return value


def _render_url(connection, template: str, context: dict) -> str:
    encoded = {key: quote(str(value), safe="")
               for key, value in context.items()}
    try:
        rendered = str(template or "").format_map(_FormatMap(encoded))
    except (KeyError, IndexError, ValueError) as exc:
        raise TrackerConfigError("A tracker URL pattern is malformed.") from exc
    if not rendered:
        return ""
    if urlparse(rendered).scheme:
        url = rendered
    else:
        base = validate_http_url(connection.base_url, label="Base URL")
        url = urljoin(base.rstrip("/") + "/", rendered.lstrip("/"))
    return validate_http_url(url, label="Rendered tracker URL")


def _extract(data, dotted: str):
    cursor = data
    for part in (dotted or "").split("."):
        if not part:
            continue
        if isinstance(cursor, dict):
            cursor = cursor.get(part)
        elif isinstance(cursor, list) and part.isdigit():
            index = int(part)
            cursor = cursor[index] if index < len(cursor) else None
        else:
            return None
    return cursor


def _json_response(resp) -> dict:
    if not getattr(resp, "content", b""):
        return {}
    try:
        value = resp.json()
    except ValueError as exc:
        raise TrackerSyncError("tracker returned non-JSON data") from exc
    if not isinstance(value, dict):
        raise TrackerSyncError("tracker returned an unsupported JSON shape")
    return value


def _credential_kwargs(connection) -> dict:
    """Resolve the named credential for one outbound call.

    Convention for the generic adapter: ``user:password`` is sent as HTTP
    Basic authentication; any other value is sent as a bearer token. The
    value itself is never copied into settings, audit, logs, or exceptions.
    """
    ref = (connection.credential_ref or "").strip()
    if not ref:
        return {"headers": {}, "auth": None}
    try:
        secret = read_secret(current_app._get_current_object(), ref)
    except SecretError as exc:
        raise TrackerSyncError(str(exc)) from exc
    if ":" in secret:
        username, password = secret.split(":", 1)
        return {"headers": {}, "auth": (username, password)}
    return {"headers": {"Authorization": f"Bearer {secret}"}, "auth": None}


def _request(connection, method: str, url: str, *, payload=None) -> dict:
    kwargs = _credential_kwargs(connection)
    headers = {"Accept": "application/json", **kwargs["headers"]}
    try:
        resp = requests.request(method, url, json=payload, headers=headers,
                                auth=kwargs["auth"], timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise TrackerSyncError(
            f"tracker request failed: {exc.__class__.__name__}") from exc
    if resp.status_code < 200 or resp.status_code >= 300:
        raise TrackerSyncError(f"tracker answered HTTP {resp.status_code}")
    return _json_response(resp)


class BaseIssueTrackerAdapter:
    """Adapter contract exposed for future Python plugins (ISS-05)."""

    supports_create = False
    supports_lookup = False

    def issue_url(self, connection, external_id: str, _data: dict = None) -> str:
        template = connection.issue_url_template or "{issue_id}"
        return _render_url(connection, template, {"issue_id": external_id})

    def lookup(self, connection, external_id: str) -> dict:
        raise TrackerUnsupported("This tracker connection is link-only.")

    def create(self, connection, context: dict) -> dict:
        raise TrackerUnsupported("This tracker type cannot create issues.")


class LinkOnlyAdapter(BaseIssueTrackerAdapter):
    """ISS-05 link-only mode: builds browser URLs from the configured pattern."""


class GenericRestAdapter(BaseIssueTrackerAdapter):
    """Template-configured webhook/REST adapter (ISS-05)."""

    supports_create = True
    supports_lookup = True

    def _mapping(self, connection) -> dict:
        return connection.field_mapping()

    def _response_mapping(self, connection) -> dict:
        configured = self._mapping(connection).get("response") or {}
        return {
            "external_id": configured.get("external_id", "key"),
            "summary": configured.get("summary", "fields.summary"),
            "status": configured.get("status", "fields.status.name"),
            "url": configured.get("url", ""),
        }

    def _map_response(self, connection, data: dict, fallback_id: str) -> dict:
        mapping = self._response_mapping(connection)
        external_id = _clean_text(
            _extract(data, mapping["external_id"]) or fallback_id,
            MAX_EXTERNAL_ID)
        result = {
            "external_id": external_id,
            "summary": _clean_text(_extract(data, mapping["summary"]) or ""),
            "status": _clean_text(_extract(data, mapping["status"]) or "", 128),
        }
        raw_url = _extract(data, mapping["url"]) if mapping.get("url") else None
        if raw_url:
            try:
                result["url"] = validate_http_url(str(raw_url),
                                                  label="Tracker issue URL")
            except TrackerConfigError:
                result["url"] = ""
        return result

    def issue_url(self, connection, external_id: str, data: dict = None) -> str:
        data = data or {}
        if data.get("url"):
            return data["url"]
        if not connection.issue_url_template:
            return ""
        return super().issue_url(connection, external_id, data)

    def lookup(self, connection, external_id: str) -> dict:
        if not connection.lookup_url_template:
            raise TrackerUnsupported("No lookup URL pattern is configured.")
        url = _render_url(connection, connection.lookup_url_template,
                          {"issue_id": external_id})
        data = _request(connection, "GET", url)
        result = self._map_response(connection, data, external_id)
        result["url"] = self.issue_url(connection, result["external_id"], result)
        return result

    def create(self, connection, context: dict) -> dict:
        if not connection.create_url_template:
            raise TrackerUnsupported("No create URL pattern is configured.")
        configured = self._mapping(connection).get("create") or {
            "summary": "{summary}", "description": "{description}"}
        payload = _render_data(configured, context)
        url = _render_url(connection, connection.create_url_template, context)
        data = _request(connection, "POST", url, payload=payload)
        result = self._map_response(connection, data, "")
        if not result["external_id"]:
            raise TrackerSyncError("tracker response did not identify the new issue")
        result["url"] = self.issue_url(connection, result["external_id"], result)
        return result


_ADAPTERS = {
    TRACKER_LINK_ONLY: LinkOnlyAdapter,
    TRACKER_REST: GenericRestAdapter,
}


def register_tracker_adapter(tracker_type: str, adapter_class) -> None:
    """ISS-05 plugin hook for future concrete tracker types."""
    if not tracker_type or not issubclass(adapter_class, BaseIssueTrackerAdapter):
        raise ValueError("adapter registration requires a BaseIssueTrackerAdapter subclass")
    _ADAPTERS[tracker_type] = adapter_class


def adapter_for(connection) -> BaseIssueTrackerAdapter:
    cls = _ADAPTERS.get(connection.tracker_type)
    if cls is None:
        raise TrackerConfigError("Unknown issue tracker type.")
    return cls()


def utcnow():
    return datetime.now(timezone.utc)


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
    """Prefill data mandated by ISS-03: case title, steps, actual result,
    build, platform and a back-link to the execution context."""
    from .models import TMTestCaseVersion
    if version is None:
        version = db.session.get(TMTestCaseVersion, execution.case_version_id)
    steps = _issue_step_lines(version)
    actual_result = _issue_actual_result(execution)
    back_link = url_for("tm.execute_view", project_id=project.id,
                        plan_id=plan.id, build=build.id,
                        platform=execution.platform_id or "", _external=True)
    default_description = _issue_default_description(
        plan, build, execution, case, version, steps,
        actual_result, back_link)
    default_summary = (f"{case.identifier}: {version.title if version else case.identifier}"
                       f" — {execution.status.value}")
    context = {
        "project_code": project.code,
        "project_name": project.name,
        "case_identifier": case.identifier,
        "case_title": version.title if version else "",
        "case_summary": version.summary if version else "",
        "steps_text": "\n".join(steps),
        "actual_result": actual_result,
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


def _issue_default_description(plan, build, execution, case,
                               version, steps, actual_result, back_link):
    return "\n".join(part for part in [
        f"{execution.status.value.upper()} execution of {case.identifier}: "
        f"{version.title if version else ''}",
        f"Plan: {plan.identifier} — {plan.name}",
        f"Build: {build.name}",
        f"Platform: {_platform_name(execution) or '(none)'}",
        "",
        "Steps:",
        "\n".join(steps) or "(no steps)",
        "",
        "Actual result:",
        actual_result or "(no actual-result notes)",
        "",
        f"Back-link: {back_link}",
    ] if part != "")


def create_remote_issue(connection, context: dict) -> dict:
    return adapter_for(connection).create(connection, context)


def lookup_remote_issue(connection, external_id: str) -> dict:
    return adapter_for(connection).lookup(connection, external_id)


def _sync_failure(link: TMIssueLink, message: str) -> None:
    link.sync_state = SYNC_FAILED
    link.sync_error = redact(message)[:512]
    link.last_sync_at = utcnow()
    db.session.commit()
    emit("tm.issue_tracker",
         f"Issue sync failed for {link.external_id}: {link.sync_error}",
         severity="warning", category="system", project_id=link.project_id,
         execution_id=link.execution_id)


def sync_issue_link(link: TMIssueLink) -> bool:
    """Best-effort display-metadata sync for one stored link.

    Returns True on success/adapter-not-needed. Failures are persisted and
    logged instead of raised into the execution workflow (ISS-06). Every
    retry increments the attempt counter; failure rows are visible in the
    operational log with project/execution correlation but no credentials.
    """
    connection = link.connection or db.session.get(
        TMIssueTrackerConnection, link.connection_id)
    if connection is None or not connection.active:
        _sync_failure(link, "the assigned tracker connection is inactive or missing")
        return False
    adapter = adapter_for(connection)
    if connection.tracker_type == TRACKER_LINK_ONLY \
            or not connection.lookup_url_template:
        try:
            link.url = adapter.issue_url(connection, link.external_id)
        except ValueError as exc:
            link.sync_attempts += 1
            _sync_failure(link, str(exc))
            return False
        link.sync_state = SYNC_NOT_REQUIRED
        link.sync_error = ""
        link.last_sync_at = utcnow()
        db.session.commit()
        return True

    link.sync_attempts += 1
    try:
        data = adapter.lookup(connection, link.external_id)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        _sync_failure(link, str(exc))
        return False
    link.external_id = data.get("external_id") or link.external_id
    link.summary = data.get("summary", "")[:512]
    link.status = data.get("status", "")[:128]
    try:
        fallback_url = adapter.issue_url(connection, link.external_id)
    except ValueError:
        fallback_url = ""
    link.url = data.get("url") or fallback_url
    link.sync_state = SYNC_SYNCED
    link.sync_error = ""
    link.last_sync_at = utcnow()
    db.session.commit()
    if link.sync_attempts > 1:
        emit("tm.issue_tracker",
             f"Issue sync retry succeeded for {link.external_id} "
             f"after {link.sync_attempts} attempts",
             severity="info", category="system", project_id=link.project_id,
             execution_id=link.execution_id)
    return True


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
    from .models import TMProject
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
