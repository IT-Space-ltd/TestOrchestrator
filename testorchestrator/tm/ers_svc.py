"""External requirement source adapters and synchronization engine.

The service implements ERS as a one-way projection: remote items are fetched
through bounded ITG-06 HTTP calls, normalized into a small mapped payload,
previewed, and only then applied to Drumlin requirements. Local ownership of
links, keywords, custom fields, owner and manual notes is never rewritten.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlparse

from flask import g, has_app_context, has_request_context
from flask_login import current_user

from ..execution import SecretRef
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..logs import emit, redact
from ..models import record_audit
from .ers_models import (OUTCOME_CHANGE, OUTCOME_CREATE, OUTCOME_ERROR,
                         OUTCOME_OBSOLETE, OUTCOME_UNCHANGED, RUN_COMPLETED,
                         RUN_FAILED, RUN_PREVIEW, SOURCE_GENERIC_REST,
                         SOURCE_GITHUB, SOURCE_GITLAB, SOURCE_JIRA,
                         SOURCE_REDMINE, SOURCE_TYPES,
                         TMRequirementSourceBinding,
                         TMRequirementSourceConnection,
                         TMRequirementSourceItem, TMRequirementSyncItem,
                         TMRequirementSyncRun)
from .issue_adapter_base import (TrackerConfigError, TrackerSyncError,
                                 _extract, _render_url, _request_data,
                                 assert_url_target_allowed,
                                 validate_http_url, validate_mapping_json,
                                 validate_url_pattern)
from .models import (TMRequirement, TMRequirementStatus, TMRequirementType,
                     TMRequirementVersion, utcnow)
from .versioning import allocate_next_requirement_version

ERS_LOG_COMPONENT = "tm.requirement_sources"
READONLY_PROJECT_MESSAGE = "Closed and archived projects are read-only."
MAX_REMOTE_ITEMS = 500
MAX_ERROR_TEXT = 1000


class RequirementSourceError(RuntimeError):
    """Validation or synchronization failure safe to show without secrets."""

    def __init__(self, message, details=None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


def aware(value):
    if value is not None and getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def actor_name() -> str:
    if has_request_context() and current_user.is_authenticated:
        return current_user.username
    if has_app_context():
        api_user = getattr(g, "tm_api_user", None)
        if api_user is not None:
            return api_user.username
    return "system"


def _validate_name_unique(name, existing=None):
    query = TMRequirementSourceConnection.query.filter_by(name=name)
    if existing is not None:
        query = query.filter(TMRequirementSourceConnection.id != existing.id)
    if query.first() is not None:
        raise RequirementSourceError(
            "A requirement source connection with this name already exists.")


def _url_has_credential_query(value: str) -> bool:
    try:
        query = urlparse(value or "").query
    except ValueError:
        return False
    for key, _value in parse_qsl(query, keep_blank_values=True):
        lowered = key.lower().replace("-", "_")
        if any(part in lowered for part in (
                "password", "secret", "token", "api_key", "apikey",
                "authorization", "credential")):
            return True
    return False


def _connection_payload_values(data: dict) -> dict:
    return {
        "name": str(data.get("name") or "").strip()[:128],
        "source_type": str(data.get("source_type") or "").strip(),
        "base_url": str(data.get("base_url") or "").strip()[:1024],
        "credential_ref": str(data.get("credential_ref") or "").strip()[:128],
        "list_url_template": str(data.get("list_url_template") or "").strip()[:1024],
        "field_mapping_json": str(data.get("field_mapping_json") or "{}"),
        "tls_verify": bool(data.get("tls_verify", True)),
        "allow_private_network": bool(data.get("allow_private_network", False)),
        "active": bool(data.get("active", True)),
    }


def _validate_connection_basics(values: dict) -> None:
    if not values["name"]:
        raise RequirementSourceError("Connection name is required.")
    if not requirement_source_type_valid(values["source_type"]):
        raise RequirementSourceError("Choose a supported requirement source type.")


def _validate_connection_formats(values: dict) -> None:
    try:
        values["base_url"] = validate_http_url(
            values["base_url"], label="Base URL")
        values["list_url_template"] = validate_url_pattern(
            values["list_url_template"], label="List URL template")
        values["field_mapping_json"] = validate_mapping_json(
            values["field_mapping_json"])
    except TrackerConfigError as exc:
        raise RequirementSourceError(str(exc)) from exc


def _validate_connection_url_credentials(values: dict) -> None:
    if _url_has_credential_query(values["base_url"]) or \
            _url_has_credential_query(values["list_url_template"]):
        raise RequirementSourceError(
            "URLs must not contain credential, token or password query fields; "
            "use a credential reference instead.")


def _validate_generic_connection(values: dict) -> None:
    if values["source_type"] == SOURCE_GENERIC_REST and \
            not values["list_url_template"]:
        raise RequirementSourceError(
            "Generic REST sources need a list URL template. Use {query} "
            "where the encoded query belongs.")


def _validate_connection_credential_ref(values: dict) -> None:
    if values["credential_ref"] and SecretRef.query.filter_by(
            name=values["credential_ref"]).first() is None:
        raise RequirementSourceError(
            "Credential reference must name an existing credential — store "
            "the value under System → Credentials first.")


def _validate_connection_target(values: dict) -> None:
    if not values["allow_private_network"]:
        try:
            probe = SimpleNamespace(
                base_url=values["base_url"], allow_private_network=False)
            assert_url_target_allowed(probe, values["base_url"])
        except TrackerConfigError as exc:
            raise RequirementSourceError(str(exc)) from exc


def validate_connection_payload(data: dict, existing=None) -> dict:
    """Validate non-secret administrator connection configuration."""
    values = _connection_payload_values(data)
    _validate_connection_basics(values)
    _validate_connection_formats(values)
    _validate_connection_url_credentials(values)
    _validate_generic_connection(values)
    _validate_connection_credential_ref(values)
    _validate_name_unique(values["name"], existing)
    _validate_connection_target(values)
    return values


SOURCE_SHAPE_FIELDS = (
    "source_type", "base_url", "credential_ref", "list_url_template",
    "field_mapping_json")


def connection_shape(connection) -> tuple:
    """Remote-result-defining connection fields for preview invalidation."""
    return tuple(getattr(connection, key) for key in SOURCE_SHAPE_FIELDS)


def reset_binding_previews_for_source_change(connection, before_shape) -> int:
    """A materially different source is a new first run for its bindings."""
    if before_shape == connection_shape(connection):
        return 0
    rows = TMRequirementSourceBinding.query.filter_by(
        connection_id=connection.id).all()
    for binding in rows:
        binding.preview_required = True
        binding.unattended = False
        binding.source_revision = int(binding.source_revision or 0) + 1
    return len(rows)


def apply_connection_values(row, values: dict) -> None:
    for key, value in values.items():
        setattr(row, key, value)


def validate_binding_values(form: dict, existing=None) -> dict:
    """Validate manager-controlled binding fields shared by UI and API."""
    values = {
        "connection_id": str(form.get("connection_id") or "").strip(),
        "query": str(form.get("query") or "").strip()[:1024],
        "field_mapping_json": str(form.get("field_mapping_json") or "{}"),
        "active": bool(form.get("active", True)),
        "unattended": bool(form.get("unattended", False)),
        "schedule_interval_minutes": form.get("schedule_interval_minutes", 0) or 0,
    }
    if existing is not None and not values["connection_id"]:
        values["connection_id"] = existing.connection_id
    if not values["query"]:
        raise RequirementSourceError(
            "A source query is required — use the source's project, filter or label syntax.")
    try:
        values["field_mapping_json"] = validate_mapping_json(
            values["field_mapping_json"])
    except TrackerConfigError as exc:
        raise RequirementSourceError(str(exc)) from exc
    try:
        values["schedule_interval_minutes"] = int(
            values["schedule_interval_minutes"])
    except (TypeError, ValueError) as exc:
        raise RequirementSourceError(
            "Schedule interval must be a whole number of minutes.") from exc
    if not 0 <= values["schedule_interval_minutes"] <= 10080:
        raise RequirementSourceError(
            "Schedule interval must be between 0 and 10080 minutes.")
    connection = db.session.get(TMRequirementSourceConnection,
                                values["connection_id"])
    if connection is None:
        raise RequirementSourceError("Choose an existing requirement source connection.")
    if not connection.active and (
            existing is None or connection.id != existing.connection_id):
        raise RequirementSourceError("Inactive requirement source connections cannot be bound.")
    values["connection"] = connection
    return values


def schedule_next(binding, now=None) -> None:
    now = now or utcnow()
    minutes = int(binding.schedule_interval_minutes or 0)
    binding.next_sync_at = now + timedelta(minutes=minutes) if minutes else None


def source_link_for_requirement(requirement_id):
    return TMRequirementSourceItem.query.filter_by(
        requirement_id=requirement_id or "").first()


def _audit_source_call(connection, action: str, success: bool,
                       detail: str = "") -> None:
    outcome = "succeeded" if success else "failed"
    safe_detail = redact(detail)[:160]
    record_audit(actor_name(), "tm.requirement_source.adapter_call",
                 f"{connection.name}: {action} {outcome}"
                 + (f" — {safe_detail}" if safe_detail else ""))
    emit(ERS_LOG_COMPONENT,
         f"Requirement source call {action} {outcome} on {connection.name}"
         + (f": {safe_detail}" if safe_detail else ""),
         severity="info" if success else "warning", category="system")


def _endpoint(connection, path: str) -> str:
    base = validate_http_url(connection.base_url, label="Base URL")
    return validate_http_url(urljoin(base.rstrip("/") + "/", path.lstrip("/")),
                             label="Requirement source request URL")


def _plain_text(value) -> str:
    """Extract human text from plain strings or simple rich-text JSON.

    Jira Cloud can return Atlassian Document Format. Structural type/version
    metadata is not requirement text, so only explicit text values and list
    children are joined.
    """
    if isinstance(value, dict):
        parts = []
        if isinstance(value.get("text"), str):
            parts.append(value["text"])
        for key in ("content", "description"):
            child = value.get(key)
            if isinstance(child, (dict, list)):
                parts.append(_plain_text(child))
        return " ".join(part for part in parts if part).strip()
    if isinstance(value, list):
        parts = [_plain_text(child) for child in value]
        return "\n".join(part for part in parts if part).strip()
    return str(value or "")


def _query_value(binding, *names, default=""):
    raw = (binding.source_query or "").strip()
    data = {}
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except ValueError:
            data = {}
    for name in names:
        value = str(data.get(name) or "").strip()
        if value:
            return value
    return default or raw


def _query_parts(binding):
    raw = (binding.source_query or "").strip()
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                project = str(data.get("project") or data.get("repo") or "").strip()
                labels = str(data.get("labels") or data.get("label") or "").strip()
                return project, labels, str(data.get("filter") or "").strip()
        except ValueError:
            pass
    pieces = raw.split(None, 1)
    return pieces[0] if pieces else "", pieces[1] if len(pieces) > 1 else "", ""


def _item(external_id="", title="", description="", status="", priority="",
          type_name="", url="", closed=False) -> dict:
    return {
        "external_id": str(external_id or "").strip()[:255],
        "title": str(title or "").strip()[:255],
        "description": str(description or ""),
        "status": str(status or "").strip()[:128],
        "priority": str(priority or "").strip()[:64],
        "type": str(type_name or "").strip()[:128],
        "url": str(url or "")[:1024],
        "closed": bool(closed),
    }


def _label_value(labels, prefix):
    for label in labels or []:
        text = label.get("name") if isinstance(label, dict) else label
        text = str(text or "")
        if text.lower().startswith(prefix.lower()):
            return text.split(":", 1)[-1].strip() if ":" in text else text
    return ""


def _name_or_value(value):
    if isinstance(value, dict):
        return value.get("name")
    return value


def _jira_jql(binding) -> str:
    jql = _query_value(binding, "jql", "filter", "project")
    if " " not in jql and "=" not in jql:
        jql = f"project = {jql}"
    return jql


def _jira_page(connection, jql: str, start: int):
    params = urlencode({
        "jql": jql, "startAt": start, "maxResults": 100,
        "fields": "summary,description,status,priority,issuetype,resolution",
    })
    data = _request_data(connection, "GET", _endpoint(
        connection, "/rest/api/2/search?" + params))
    if not isinstance(data, dict):
        raise TrackerSyncError("Jira returned an unsupported search shape")
    issues = data.get("issues") or []
    if not isinstance(issues, list):
        raise TrackerSyncError("Jira returned an unsupported issue list")
    return issues


def _jira_item(connection, raw) -> dict:
    if not isinstance(raw, dict):
        raise TrackerSyncError("Jira returned an unsupported issue entry")
    fields = raw.get("fields") or {}
    status = fields.get("status") or {}
    category = status.get("statusCategory") or {}
    resolution = fields.get("resolution")
    key = raw.get("key") or raw.get("id") or ""
    return _item(
        key, fields.get("summary"), _plain_text(fields.get("description")),
        status.get("name"), _name_or_value(fields.get("priority")),
        _name_or_value(fields.get("issuetype")),
        _endpoint(connection, "/browse/" + quote(str(key), safe="")),
        bool(resolution) or str(category.get("key") or "").lower() == "done")


def _fetch_jira(connection, binding) -> list[dict]:
    jql = _jira_jql(binding)
    rows = []
    start = 0
    while len(rows) < MAX_REMOTE_ITEMS:
        issues = _jira_page(connection, jql, start)
        rows.extend(_jira_item(connection, raw) for raw in issues)
        start += len(issues)
        if len(issues) < 100 or len(rows) >= MAX_REMOTE_ITEMS:
            break
        if start >= MAX_REMOTE_ITEMS:
            raise TrackerSyncError(
                "Jira result scan reached the safety ceiling; narrow the query")
    return rows[:MAX_REMOTE_ITEMS]


def _remote_issue_page(connection, path: str, source_name: str):
    data = _request_data(connection, "GET", _endpoint(connection, path))
    if not isinstance(data, list):
        raise TrackerSyncError(f"{source_name} returned an unsupported issue list")
    return data


def _append_remote_items(rows, data, parse_item) -> None:
    for raw in data:
        item = parse_item(raw)
        if item is not None:
            rows.append(item)


def _remote_page_has_more(data, rows) -> bool:
    return len(data) == 100 and len(rows) < MAX_REMOTE_ITEMS


def _paged_remote_items(connection, path_for_page, parse_item, source_name: str):
    rows = []
    for page in range(1, 6):
        data = _remote_issue_page(connection, path_for_page(page), source_name)
        _append_remote_items(rows, data, parse_item)
        if not _remote_page_has_more(data, rows):
            break
        if page == 5:
            raise TrackerSyncError(
                f"{source_name} result scan reached the safety ceiling; narrow the query")
    return rows[:MAX_REMOTE_ITEMS]


def _github_item(raw):
    if not isinstance(raw, dict):
        raise TrackerSyncError("GitHub returned an unsupported issue entry")
    if raw.get("pull_request"):
        return None
    number = raw.get("number") or raw.get("id") or ""
    labels_raw = raw.get("labels") or []
    return _item(
        f"#{number}", raw.get("title"), raw.get("body"),
        raw.get("state"), _label_value(labels_raw, "priority"),
        _label_value(labels_raw, "type"), raw.get("html_url"),
        raw.get("state") == "closed")


def _github_path(parts, labels: str, page: int) -> str:
    params = {"state": "all", "per_page": 100, "page": page}
    if labels:
        params["labels"] = labels
    return ("/repos/" + "/".join(quote(part, safe="") for part in parts)
            + "/issues?" + urlencode(params))


def _fetch_github(connection, binding) -> list[dict]:
    repo, labels, _filter = _query_parts(binding)
    parts = repo.split("/")
    if len(parts) != 2 or not all(parts):
        raise TrackerConfigError(
            "GitHub requirement source query must be owner/repository, "
            "optionally followed by labels.")
    return _paged_remote_items(
        connection, lambda page: _github_path(parts, labels, page),
        _github_item, "GitHub")


def _gitlab_item(raw):
    if not isinstance(raw, dict):
        raise TrackerSyncError("GitLab returned an unsupported issue entry")
    iid = raw.get("iid") or raw.get("id") or ""
    return _item(
        f"#{iid}", raw.get("title"), raw.get("description"),
        raw.get("state"), _label_value(raw.get("labels"), "priority"),
        _label_value(raw.get("labels"), "type"), raw.get("web_url"),
        raw.get("state") == "closed")


def _gitlab_path(encoded_project: str, labels: str, page: int) -> str:
    params = {"state": "all", "per_page": 100, "page": page}
    if labels:
        params["labels"] = labels
    return f"/api/v4/projects/{encoded_project}/issues?" + urlencode(params)


def _fetch_gitlab(connection, binding) -> list[dict]:
    project, labels, _filter = _query_parts(binding)
    if not project:
        raise TrackerConfigError(
            "GitLab requirement source query must name the project path or numeric id.")
    encoded_project = quote(project, safe="")
    return _paged_remote_items(
        connection, lambda page: _gitlab_path(encoded_project, labels, page),
        _gitlab_item, "GitLab")


def _redmine_page(connection, project: str, offset: int):
    params = urlencode({
        "project_id": project, "status_id": "*", "limit": 100,
        "offset": offset,
    })
    data = _request_data(connection, "GET", _endpoint(
        connection, "/issues.json?" + params))
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        raise TrackerSyncError("Redmine returned an unsupported issue list")
    return data["issues"]


def _redmine_closed(status) -> bool:
    return bool(status.get("is_closed")) or str(
        status.get("name") or "").lower() in {
            "closed", "resolved", "done", "rejected"}


def _redmine_item(connection, raw) -> dict:
    if not isinstance(raw, dict):
        raise TrackerSyncError("Redmine returned an unsupported issue entry")
    status = raw.get("status") or {}
    return _item(
        str(raw.get("id") or ""), raw.get("subject"), raw.get("description"),
        status.get("name"), _name_or_value(raw.get("priority")),
        _name_or_value(raw.get("tracker")),
        _endpoint(connection, "/issues/" + str(raw.get("id") or "")),
        _redmine_closed(status))


def _fetch_redmine(connection, binding) -> list[dict]:
    project, _labels, _filter = _query_parts(binding)
    if not project:
        raise TrackerConfigError(
            "Redmine requirement source query must name the project identifier.")
    rows = []
    offset = 0
    while len(rows) < MAX_REMOTE_ITEMS:
        issues = _redmine_page(connection, project, offset)
        rows.extend(_redmine_item(connection, raw) for raw in issues)
        offset += len(issues)
        if len(issues) < 100:
            break
        if offset >= MAX_REMOTE_ITEMS:
            raise TrackerSyncError(
                "Redmine result scan reached the safety ceiling; narrow the query")
    return rows[:MAX_REMOTE_ITEMS]


def _merge_profile(connection, binding) -> dict:
    merged = dict(connection.field_mapping())
    for key, value in binding.field_mapping().items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def extension_requirement_sources() -> dict:
    """Enabled PLG requirement-source adapter contributions."""
    try:
        from .extension_svc import extension_contributions
        return extension_contributions("requirement_sources")
    except Exception:
        return {}


def requirement_source_type_choices() -> list[tuple[str, str]]:
    from .ers_models import SOURCE_TYPE_LABELS
    rows = list(SOURCE_TYPE_LABELS.items())
    rows.extend((key, row["label"])
                for key, row in sorted(extension_requirement_sources().items()))
    return sorted(rows)


def requirement_source_type_valid(source_type) -> bool:
    return (source_type in SOURCE_TYPES or
            source_type in extension_requirement_sources())


def _extension_connection_payload(connection) -> dict:
    return {
        "id": connection.id, "name": connection.name,
        "source_type": connection.source_type, "base_url": connection.base_url,
        "credential_ref": connection.credential_ref,
        "list_url_template": connection.list_url_template,
        "field_mapping": connection.field_mapping(),
        "tls_verify": connection.tls_verify,
        "allow_private_network": connection.allow_private_network,
    }


def _extension_binding_payload(binding) -> dict:
    return {
        "id": binding.id if binding is not None else "",
        "query": binding.source_query if binding is not None else "",
        "field_mapping": binding.field_mapping() if binding is not None else {},
    }


def _fetch_extension_source(contribution, connection, binding) -> list[dict]:
    """Invoke a PLG requirement adapter with DTOs and fault isolation."""
    from .extension_svc import invoke_extension, service_for
    key = contribution["extension"]
    service = service_for(key, actor_username=actor_name())

    def _call():
        rows = contribution["adapter"].fetch_items(
            service, _extension_connection_payload(connection),
            _extension_binding_payload(binding))
        if not isinstance(rows, list):
            raise TrackerSyncError("extension requirement source did not return a list")
        normalized = []
        for row in rows:
            if not isinstance(row, dict):
                raise TrackerSyncError("extension requirement source returned a non-object item")
            normalized.append(_item(
                row.get("identifier"), row.get("title"),
                row.get("description"), row.get("status"),
                row.get("priority"), row.get("type"), row.get("url"),
                _truthy(row.get("closed"))))
        return normalized

    ok, rows = invoke_extension(
        key, "requirement source fetch", _call,
        propagate_exceptions=(TrackerConfigError, TrackerSyncError))
    if not ok:
        raise TrackerSyncError(
            "extension requirement source adapter is unavailable; details are shown in Settings → Extensions")
    return rows


def _test_extension_source(contribution, connection) -> dict:
    from .extension_svc import invoke_extension, service_for
    key = contribution["extension"]
    service = service_for(key, actor_username=actor_name())

    def _call():
        result = contribution["adapter"].test_connection(
            service, _extension_connection_payload(connection))
        return dict(result or {"ok": True})

    ok, result = invoke_extension(
        key, "requirement source connection test", _call,
        propagate_exceptions=(TrackerConfigError, TrackerSyncError))
    if not ok:
        raise TrackerSyncError(
            "extension requirement source adapter is unavailable; details are shown in Settings → Extensions")
    result.setdefault("ok", True)
    result.setdefault("message", "Connection test succeeded.")
    return result


def _profile_path(profile, name, default=""):
    fields = profile.get("fields") if isinstance(profile.get("fields"), dict) else {}
    return str(fields.get(name) or profile.get(name) or default or name)


def _fetch_generic(connection, binding) -> list[dict]:
    profile = _merge_profile(connection, binding)
    context = {"query": binding.source_query or ""}
    if binding.source_query.strip().startswith("{"):
        try:
            context.update({key: value for key, value in json.loads(binding.source_query).items()
                            if not isinstance(value, (dict, list))})
        except ValueError:
            pass
    url = _render_url(connection, connection.list_url_template, context)
    data = _request_data(connection, "GET", url)
    items_path = str(profile.get("items_path") or "items")
    rows = _extract(data, items_path)
    if rows is None and isinstance(data, list):
        rows = data
    if not isinstance(rows, list):
        raise TrackerSyncError("generic REST source did not return an item list")
    if len(rows) >= MAX_REMOTE_ITEMS:
        raise TrackerSyncError(
            f"requirement source returned at least {MAX_REMOTE_ITEMS} items; "
            "narrow the query instead of treating a truncated result as complete")
    normalized = []
    for raw in rows:
        if not isinstance(raw, dict):
            raise TrackerSyncError("generic REST source returned an unsupported item entry")
        closed_value = _extract(raw, _profile_path(profile, "closed", "closed"))
        normalized.append(_item(
            _extract(raw, _profile_path(profile, "identifier", "id")),
            _extract(raw, _profile_path(profile, "title", "title")),
            _extract(raw, _profile_path(profile, "description", "description")),
            _extract(raw, _profile_path(profile, "status", "status")),
            _extract(raw, _profile_path(profile, "priority", "priority")),
            _extract(raw, _profile_path(profile, "type", "type")),
            _extract(raw, _profile_path(profile, "url", "url")),
            _truthy(closed_value)))
    return normalized


def fetch_remote_items(connection, binding) -> list[dict]:
    """Fetch and normalize remote items through the bounded ITG-06 layer."""
    fetchers = {
        SOURCE_JIRA: _fetch_jira,
        SOURCE_GITHUB: _fetch_github,
        SOURCE_GITLAB: _fetch_gitlab,
        SOURCE_REDMINE: _fetch_redmine,
        SOURCE_GENERIC_REST: _fetch_generic,
    }
    fetcher = fetchers.get(connection.source_type)
    contribution = (extension_requirement_sources().get(connection.source_type)
                    if fetcher is None else None)
    if fetcher is None and contribution is None:
        raise TrackerConfigError("Unknown requirement source type.")
    try:
        rows = (_fetch_extension_source(contribution, connection, binding)
                if contribution is not None else fetcher(connection, binding))
        if len(rows) >= MAX_REMOTE_ITEMS:
            raise TrackerSyncError(
                f"requirement source returned at least {MAX_REMOTE_ITEMS} items; "
                "narrow the query instead of treating a truncated result as complete")
    except (TrackerConfigError, TrackerSyncError) as exc:
        _audit_source_call(connection, "list-requirements", False,
                           exc.__class__.__name__)
        raise
    _audit_source_call(connection, "list-requirements", True,
                       f"{len(rows)} items")
    return rows


def test_source_connection(connection) -> dict:
    """Bounded connection-level probe used by admin UI/API."""
    paths = {
        SOURCE_JIRA: "/rest/api/2/myself",
        SOURCE_GITHUB: "/user",
        SOURCE_GITLAB: "/api/v4/user",
        SOURCE_REDMINE: "/users/current.json",
    }
    contribution = extension_requirement_sources().get(connection.source_type)
    try:
        if contribution is not None:
            result = _test_extension_source(contribution, connection)
            _audit_source_call(connection, "connection-test", True, "reachable")
            return result
        if connection.source_type == SOURCE_GENERIC_REST:
            url = _render_url(connection, connection.list_url_template,
                              {"query": ""})
            _request_data(connection, "GET", url)
        else:
            _request_data(connection, "GET", _endpoint(
                connection, paths[connection.source_type]))
    except (TrackerConfigError, TrackerSyncError) as exc:
        _audit_source_call(connection, "connection-test", False,
                           exc.__class__.__name__)
        raise
    _audit_source_call(connection, "connection-test", True, "reachable")
    return {"ok": True, "message": "Connection test succeeded."}


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {
            "1", "true", "yes", "closed", "done", "resolved"}
    return bool(value)


def _mapped_profile_value(profile, key: str, raw: str) -> str:
    custom = profile.get(key) if isinstance(profile.get(key), dict) else {}
    if raw in custom:
        return str(custom.get(raw) or "").strip().lower()
    for candidate, value in custom.items():
        if str(candidate).strip().lower() == raw:
            return str(value or "").strip().lower()
    return ""


def _type_from_external(value: str, profile) -> TMRequirementType:
    raw = (value or "").strip().lower()
    mapped = _mapped_profile_value(profile, "type_values", raw)
    candidates = [mapped, raw]
    for candidate in candidates:
        normalized = candidate.replace("-", "_").replace(" ", "_")
        if normalized in {row.value for row in TMRequirementType}:
            return TMRequirementType(normalized)
    if any(word in raw for word in ("interface", "api")):
        return TMRequirementType.INTERFACE
    if any(word in raw for word in ("constraint", "limit")):
        return TMRequirementType.CONSTRAINT
    if any(word in raw for word in ("performance", "security", "usability",
                                    "non-functional", "nonfunctional")):
        return TMRequirementType.NON_FUNCTIONAL
    if any(word in raw for word in ("story", "feature", "requirement", "task")):
        return TMRequirementType.FUNCTIONAL
    return TMRequirementType.OTHER


def _priority_from_external(value: str, profile) -> str:
    raw = (value or "").strip().lower()
    mapped = _mapped_profile_value(profile, "priority_values", raw)
    candidate = (mapped or raw).replace("-", "_").replace(" ", "_")
    synonyms = {
        "blocker": "critical", "urgent": "critical", "highest": "critical",
        "critical": "critical", "major": "high", "high": "high",
        "normal": "medium", "medium": "medium", "moderate": "medium",
        "minor": "low", "low": "low", "lowest": "low", "trivial": "low",
    }
    return synonyms.get(candidate, candidate if candidate in {
        "low", "medium", "high", "critical"} else "medium")


def _closed_status(status: str, profile) -> bool:
    configured = profile.get("closed_statuses")
    if not isinstance(configured, list):
        configured = ["closed", "done", "resolved", "rejected"]
    return (status or "").strip().lower() in {
        str(row).strip().lower() for row in configured}


def _local_status(item: dict, profile) -> TMRequirementStatus:
    raw = (item.get("status") or "").strip().lower()
    mapped = _mapped_profile_value(profile, "status_values", raw).replace(
        "-", "_").replace(" ", "_")
    if item.get("closed") or _closed_status(raw, profile):
        return TMRequirementStatus.OBSOLETE
    if mapped in {row.value for row in TMRequirementStatus}:
        return TMRequirementStatus(mapped)
    return TMRequirementStatus.VALID


def normalize_for_binding(item: dict, binding) -> dict:
    profile = _merge_profile(binding.connection, binding)
    normalized = dict(item)
    normalized["priority_external"] = item.get("priority") or ""
    normalized["priority"] = _priority_from_external(item.get("priority"), profile)
    normalized["type_local"] = _type_from_external(item.get("type"), profile).value
    normalized["status_local"] = _local_status(item, profile).value
    normalized["closed"] = bool(item.get("closed")) or \
        normalized["status_local"] == TMRequirementStatus.OBSOLETE.value
    fingerprint_material = {
        key: normalized.get(key) for key in (
            "external_id", "title", "description", "status", "priority",
            "type", "type_local", "status_local", "closed", "url")
    }
    normalized["fingerprint"] = hashlib.sha256(json.dumps(
        fingerprint_material, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return normalized


def _changed_fields(requirement, version, item: dict) -> list[str]:
    changed = []
    if version is None or (version.title or "") != (item.get("title") or ""):
        changed.append("title")
    if version is None or (version.description or "") != (item.get("description") or ""):
        changed.append("description")
    if requirement.priority != (item.get("priority") or "")[:16]:
        changed.append("priority")
    if requirement.type.value != item.get("type_local"):
        changed.append("type")
    if requirement.status.value != item.get("status_local"):
        changed.append("status")
    return changed


def _counts(rows) -> dict:
    counts = dict.fromkeys((
        OUTCOME_CREATE, OUTCOME_CHANGE, OUTCOME_OBSOLETE,
        OUTCOME_UNCHANGED, OUTCOME_ERROR), 0)
    for row in rows:
        counts[row["outcome"]] = counts.get(row["outcome"], 0) + 1
    counts["total"] = len(rows)
    return counts


def _counts_from_items(items) -> dict:
    counts = dict.fromkeys((
        OUTCOME_CREATE, OUTCOME_CHANGE, OUTCOME_OBSOLETE,
        OUTCOME_UNCHANGED, OUTCOME_ERROR), 0)
    for item in items:
        counts[item.outcome] = counts.get(item.outcome, 0) + 1
    counts["total"] = len(items)
    return counts


def _invalid_item_reason(item: dict) -> str:
    if not item.get("external_id"):
        return "remote item has no mapped identifier"
    if not item.get("title"):
        return "remote item has no mapped title"
    if item.get("url"):
        try:
            validate_http_url(item["url"], label="Remote item URL")
        except TrackerConfigError as exc:
            return str(exc)
    return ""


def _outcome_for_remote_item(item: dict, link, reason: str):
    """Classify one normalized remote item without mutating local data."""
    if reason:
        return OUTCOME_ERROR, reason, None
    if link is None:
        return OUTCOME_CREATE, "new remote requirement", None
    requirement = db.session.get(TMRequirement, link.requirement_id)
    if requirement is None:
        return OUTCOME_ERROR, "linked requirement is missing", link.requirement_id
    if item.get("closed") and requirement.status != TMRequirementStatus.OBSOLETE:
        item["changed_fields"] = _changed_fields(
            requirement, requirement.version_row(), item)
        return OUTCOME_OBSOLETE, "closed in the external source", requirement.id
    changed = _changed_fields(requirement, requirement.version_row(), item)
    if link.fingerprint == item["fingerprint"] and not changed:
        return OUTCOME_UNCHANGED, "unchanged", requirement.id
    item["changed_fields"] = changed
    return OUTCOME_CHANGE, "changed fields: " + ", ".join(
        changed or ["mapped content"]), requirement.id


def _missing_link_outcome(link):
    requirement = db.session.get(TMRequirement, link.requirement_id)
    if requirement is None:
        return requirement, OUTCOME_ERROR, "linked requirement is missing"
    if requirement.status == TMRequirementStatus.OBSOLETE:
        return requirement, OUTCOME_UNCHANGED, "already obsolete"
    return requirement, OUTCOME_OBSOLETE, "removed from the external source result"


def _missing_link_item(link, requirement, position: int) -> dict:
    version = requirement.version_row() if requirement is not None else None
    item = _item(link.external_id, version.title if version else "",
                 url=link.external_url, closed=True)
    item.update({
        "position": position, "fingerprint": link.fingerprint,
        "status_local": TMRequirementStatus.OBSOLETE.value,
        "type_local": requirement.type.value if requirement else "other",
        "removed": True})
    return item


def _preview_remote_row(raw, binding, position: int, seen: set,
                        by_external: dict) -> dict:
    item = normalize_for_binding(raw, binding)
    item["position"] = position
    reason = _invalid_item_reason(item)
    if item["external_id"] in seen:
        reason = "duplicate mapped identifier in the remote result"
    seen.add(item["external_id"])
    outcome, message, requirement_id = _outcome_for_remote_item(
        item, by_external.get(item["external_id"]), reason)
    return {"item": item, "outcome": outcome, "message": message,
            "requirement_id": requirement_id, "position": position}


def _preview_missing_link_row(link, position: int) -> dict:
    requirement, outcome, message = _missing_link_outcome(link)
    item = _missing_link_item(link, requirement, position)
    return {"item": item, "outcome": outcome, "message": message,
            "requirement_id": link.requirement_id, "position": position}


def _preview_rows(binding, remote_items) -> list[dict]:
    links = TMRequirementSourceItem.query.filter_by(binding_id=binding.id).all()
    by_external = {row.external_id: row for row in links}
    seen = set()
    rows = []
    position = 0
    for raw in remote_items:
        position += 1
        rows.append(_preview_remote_row(
            raw, binding, position, seen, by_external))
    remote_ids = {row["item"]["external_id"] for row in rows
                  if row["item"].get("external_id")}
    for link in links:
        if link.external_id in remote_ids:
            continue
        position += 1
        rows.append(_preview_missing_link_row(link, position))
    return rows


def _new_run(binding, trigger: str, actor: str) -> TMRequirementSyncRun:
    now = utcnow()
    run = TMRequirementSyncRun(
        binding_id=binding.id, project_id=binding.project_id,
        specification_id=binding.specification_id, trigger=trigger[:16],
        binding_source_revision=int(binding.source_revision or 0),
        status=RUN_PREVIEW, created_by=actor, started_at=now)
    db.session.add(run)
    db.session.flush()
    return run


def create_sync_preview(binding, trigger="manual", actor=None,
                        *, commit: bool = True) -> TMRequirementSyncRun:
    """Fetch one source snapshot and store its preview run, even on failure."""
    actor = actor or actor_name()
    if not binding.active or not binding.connection or not binding.connection.active:
        raise RequirementSourceError("The requirement source binding or connection is inactive.")
    if binding.project is not None and binding.project.is_readonly:
        raise RequirementSourceError(READONLY_PROJECT_MESSAGE)
    if binding.project is not None and not binding.project.opt_requirements:
        raise RequirementSourceError("Requirements are disabled for this project.")
    try:
        remote = fetch_remote_items(binding.connection, binding)
    except (TrackerConfigError, TrackerSyncError, RequirementSourceError) as exc:
        run = _new_run(binding, trigger, actor)
        run.status = RUN_FAILED
        run.error = redact(str(exc))[:MAX_ERROR_TEXT]
        run.counts_json = json.dumps({"total": 0, OUTCOME_ERROR: 1}, sort_keys=True)
        run.finished_at = utcnow()
        if commit:
            db.session.commit()
        return run

    run = _new_run(binding, trigger, actor)
    rows = _preview_rows(binding, remote)
    for row in rows:
        item = row["item"]
        db.session.add(TMRequirementSyncItem(
            run_id=run.id, position=row["position"],
            external_id=item.get("external_id", ""),
            title=item.get("title", ""), outcome=row["outcome"],
            message=row["message"], payload_json=json.dumps(item, sort_keys=True),
            requirement_id=row.get("requirement_id")))
    run.counts_json = json.dumps(_counts(rows), sort_keys=True)
    run.status = RUN_PREVIEW
    if commit:
        db.session.commit()
    return run


def _create_requirement(binding, item: dict, actor: str):
    project = binding.project
    requirement = TMRequirement(
        project_id=binding.project_id, specification_id=binding.specification_id,
        identifier=project.next_identifier("REQ"),
        type=TMRequirementType(item.get("type_local") or "other"),
        status=TMRequirementStatus(item.get("status_local") or "valid"),
        priority=(item.get("priority") or "medium")[:16], owner="",
        external_ref="", created_by=actor)
    db.session.add(requirement)
    db.session.flush()
    db.session.add(TMRequirementVersion(
        requirement_id=requirement.id, version=1,
        title=(item.get("title") or "")[:255],
        description=item.get("description") or "", author=actor,
        change_note=f"created from external source {binding.connection.name}"[:512]))
    return requirement


def _apply_create(binding, row, actor, audits):
    item = row.payload()
    requirement = _create_requirement(binding, item, actor)
    link = TMRequirementSourceItem(
        binding_id=binding.id, requirement_id=requirement.id,
        external_id=item["external_id"], external_url=item.get("url", ""),
        fingerprint=item.get("fingerprint", ""), last_sync_run_id=row.run_id)
    db.session.add(link)
    db.session.flush()
    row.requirement_id = requirement.id
    row.message = f"created {requirement.identifier}"
    audits.append({
        "actor": actor, "event": "tm.requirement_source.requirement_created",
        "detail": f"{requirement.identifier} <- {binding.connection.name} {item['external_id']}",
        "event_code": "tm.object_created", "object_type": "requirement",
        "object_id": requirement.id, "project_id": binding.project_id,
        "changes": {
            "status": {"old": "", "new": str(requirement.status)},
            "type": {"old": "", "new": str(requirement.type)},
            "priority": {"old": "", "new": requirement.priority},
        },
    })


def _add_source_version(binding, requirement, item: dict, actor: str,
                        action: str) -> int:
    previous = requirement.version_row()
    number = allocate_next_requirement_version(requirement)
    changed = item.get("changed_fields") or _changed_fields(
        requirement, previous, item)
    note = (f"{action} from {binding.connection.name}: changed "
            + ", ".join(changed or ["mapped content"]))
    db.session.add(TMRequirementVersion(
        requirement_id=requirement.id, version=number,
        title=(item.get("title") or "")[:255],
        description=item.get("description") or "", author=actor,
        change_note=note[:512]))
    return number


def _linked_requirement_for_apply(binding, row, item):
    link = TMRequirementSourceItem.query.filter_by(
        binding_id=binding.id, external_id=item["external_id"]).first()
    requirement = db.session.get(TMRequirement, row.requirement_id) if row.requirement_id else None
    if requirement is None and link is not None:
        requirement = db.session.get(TMRequirement, link.requirement_id)
    if link is None and requirement is not None:
        link = source_link_for_requirement(requirement.id)
    return link, requirement


def _missing_apply_link(row) -> bool:
    row.outcome = OUTCOME_ERROR
    row.message = "linked requirement is missing during apply"
    return True


def _apply_change(binding, row, actor, audits):
    item = row.payload()
    link, requirement = _linked_requirement_for_apply(binding, row, item)
    if requirement is None or link is None:
        _missing_apply_link(row)
        return
    before = {
        "status": str(requirement.status),
        "type": str(requirement.type),
        "priority": requirement.priority,
        "current_version": requirement.current_version,
    }
    number = _add_source_version(
        binding, requirement, item, actor, "synchronized")
    requirement.type = TMRequirementType(item.get("type_local") or "other")
    requirement.status = TMRequirementStatus(item.get("status_local") or "valid")
    requirement.priority = (item.get("priority") or "")[:16]
    link.external_url = item.get("url", "")
    link.fingerprint = item.get("fingerprint", "")
    link.last_sync_run_id = row.run_id
    row.requirement_id = requirement.id
    row.message = f"created {requirement.identifier} v{number}"
    detail = (f"{requirement.identifier} v{number} <- "
              f"{binding.connection.name} {item['external_id']}")
    after = {
        "status": str(requirement.status),
        "type": str(requirement.type),
        "priority": requirement.priority,
        "current_version": requirement.current_version,
    }
    audits.append({
        "actor": actor, "event": "tm.requirement_source.requirement_versioned",
        "detail": detail,
        "event_code": (audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED
                       if before["status"] != after["status"]
                       else "tm.version_created"),
        "object_type": "requirement", "object_id": requirement.id,
        "project_id": binding.project_id,
        "changes": {key: {"old": before[key], "new": after[key]}
                    for key in before if before[key] != after[key]},
        "content_reference": f"requirement-version/{requirement.id}/{number}",
    })


def _version_closed_item(binding, requirement, link, item, actor):
    fingerprint = item.get("fingerprint", link.fingerprint if link else "")
    if link is None or item.get("removed") or link.fingerprint == fingerprint:
        return None
    number = _add_source_version(
        binding, requirement, item, actor, "closed")
    requirement.type = TMRequirementType(item.get("type_local") or "other")
    requirement.priority = (item.get("priority") or "")[:16]
    return number


def _update_link_after_obsolete(link, item, row):
    if link is None:
        return
    link.fingerprint = item.get("fingerprint", link.fingerprint)
    if item.get("url"):
        link.external_url = item["url"]
    link.last_sync_run_id = row.run_id


def _apply_obsolete(binding, row, actor, audits):
    item = row.payload()
    link, requirement = _linked_requirement_for_apply(binding, row, item)
    if requirement is None or link is None:
        _missing_apply_link(row)
        return
    before_status = str(requirement.status)
    version_number = _version_closed_item(
        binding, requirement, link, item, actor)
    requirement.status = TMRequirementStatus.OBSOLETE
    _update_link_after_obsolete(link, item, row)
    row.requirement_id = requirement.id
    row.message = f"marked {requirement.identifier} obsolete; the requirement was not deleted"
    if version_number is not None:
        row.message += f" after creating v{version_number}"
    audits.append({
        "actor": actor, "event": "tm.requirement_source.requirement_obsolete",
        "detail": f"{requirement.identifier} <- {binding.connection.name} {item['external_id']}",
        "event_code": audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED, "object_type": "requirement",
        "object_id": requirement.id, "project_id": binding.project_id,
        "changes": {"status": {"old": before_status,
                               "new": str(requirement.status)}},
        "content_reference": (f"requirement-version/{requirement.id}/{version_number}"
                              if version_number is not None else ""),
    })


def sync_preview_stale(run) -> bool:
    """Whether binding source semantics changed after the snapshot."""
    binding = run.binding
    return binding is None or int(run.binding_source_revision or 0) != int(
        binding.source_revision or 0)


def apply_sync_run(run, actor=None, choose_unattended=False,
                   reason=None) -> TMRequirementSyncRun:
    """Apply one stored preview atomically and complete its durable log."""
    if run.status != RUN_PREVIEW:
        raise RequirementSourceError("Only a preview synchronization run can be confirmed.")
    actor = actor or actor_name()
    binding = run.binding
    if binding is None:
        raise RequirementSourceError("The synchronization binding no longer exists.")
    if sync_preview_stale(run):
        raise RequirementSourceError(
            "The binding or connection changed after this preview; run synchronization again.")
    from ..audit_foundation import require_valid_reason, write_audit_record
    reason_text = require_valid_reason(audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED, reason)
    audits = []
    try:
        for row in run.items:
            if row.outcome == OUTCOME_CREATE:
                _apply_create(binding, row, actor, audits)
            elif row.outcome == OUTCOME_CHANGE:
                _apply_change(binding, row, actor, audits)
            elif row.outcome == OUTCOME_OBSOLETE:
                _apply_obsolete(binding, row, actor, audits)
        now = utcnow()
        run.counts_json = json.dumps(_counts_from_items(run.items), sort_keys=True)
        run.status = RUN_COMPLETED
        run.finished_at = now
        run.confirmed_by = actor
        run.confirmed_at = now
        binding.last_sync_at = now
        binding.preview_required = False
        if choose_unattended:
            binding.unattended = True
        schedule_next(binding, now)
        for audit in audits:
            write_audit_record(
                audit.pop("actor"), audit.pop("event"), audit.pop("detail"),
                reason=reason_text, enforce_reason=True, **audit)
        completion_detail = (
            f"{binding.connection.name} -> {binding.specification.title}: "
            + ", ".join(f"{key}={value}" for key, value in sorted(run.counts().items())))
        if choose_unattended:
            completion_detail += "; unattended synchronization enabled"
        write_audit_record(
            actor, "tm.requirement_source.sync_completed", completion_detail,
            event_code="tm.object_imported", object_type="requirement_sync_run",
            object_id=run.id, project_id=run.project_id, reason=reason_text,
            changes={"status": {"old": RUN_PREVIEW, "new": RUN_COMPLETED}},
            enforce_reason=True)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        failed = db.session.get(TMRequirementSyncRun, run.id)
        failed.status = RUN_FAILED
        failed.error = redact(str(exc))[:MAX_ERROR_TEXT]
        failed.finished_at = utcnow()
        db.session.commit()
        raise RequirementSourceError(
            "The synchronization preview could not be applied atomically; "
            "no partial changes were kept.") from exc
    return run


def delete_requirement_source_state(*, project_id=None, specification_id=None) -> None:
    """Remove binding and synchronization state before its owner is deleted."""
    binding_query = TMRequirementSourceBinding.query
    run_query = TMRequirementSyncRun.query
    if project_id is not None:
        binding_query = binding_query.filter_by(project_id=project_id)
        run_query = run_query.filter_by(project_id=project_id)
    if specification_id is not None:
        binding_query = binding_query.filter_by(specification_id=specification_id)
        run_query = run_query.filter_by(specification_id=specification_id)
    binding_ids = [row[0] for row in binding_query.with_entities(
        TMRequirementSourceBinding.id).all()]
    run_ids = [row[0] for row in run_query.with_entities(
        TMRequirementSyncRun.id).all()]
    if run_ids:
        TMRequirementSyncItem.query.filter(
            TMRequirementSyncItem.run_id.in_(run_ids)).delete(
            synchronize_session=False)
    if binding_ids:
        TMRequirementSourceItem.query.filter(
            TMRequirementSourceItem.binding_id.in_(binding_ids)).delete(
            synchronize_session=False)
    if run_ids:
        TMRequirementSyncRun.query.filter(
            TMRequirementSyncRun.id.in_(run_ids)).delete(
            synchronize_session=False)
    if binding_ids:
        TMRequirementSourceBinding.query.filter(
            TMRequirementSourceBinding.id.in_(binding_ids)).delete(
            synchronize_session=False)


def process_requirement_source_sync(limit=2) -> int:
    """Scheduler entry point for due unattended bindings (ERS-03)."""
    from .. import modules
    if not modules.is_enabled(modules.MODULE_TM):
        return 0
    now = utcnow()
    rows = TMRequirementSourceBinding.query.filter(
        TMRequirementSourceBinding.active.is_(True),
        TMRequirementSourceBinding.unattended.is_(True),
        TMRequirementSourceBinding.preview_required.is_(False),
        TMRequirementSourceBinding.schedule_interval_minutes > 0,
        TMRequirementSourceBinding.next_sync_at.isnot(None),
        TMRequirementSourceBinding.next_sync_at <= now).order_by(
        TMRequirementSourceBinding.next_sync_at).limit(limit).all()
    processed = 0
    for binding in rows:
        if binding.project is not None and (
                binding.project.is_readonly or not binding.project.opt_requirements):
            schedule_next(binding, now)
            db.session.commit()
            continue
        try:
            run = create_sync_preview(binding, trigger="schedule", actor="system")
            if run.status == RUN_PREVIEW:
                apply_sync_run(
                    run, actor="system",
                    reason="Unattended synchronization authorized by binding confirmation")
            elif run.status == RUN_FAILED:
                # A remote outage must not spin every worker tick on the same
                # overdue row. Keep the failed run log and retry at the next
                # configured interval.
                schedule_next(binding, utcnow())
                db.session.commit()
            processed += 1
        except Exception as exc:
            db.session.rollback()
            emit(ERS_LOG_COMPONENT,
                 f"Scheduled requirement synchronization failed: {redact(str(exc))}",
                 severity="warning", category="system",
                 project_id=binding.project_id)
            schedule_next(binding, utcnow())
            db.session.commit()
    return processed
