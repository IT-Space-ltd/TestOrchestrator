"""Shared issue-tracker adapter contract and bounded HTTP primitives.

This module deliberately contains no route or SQLAlchemy session logic so
native adapters, the generic adapter and future Python plugins share one
security boundary: credential-reference resolution, TLS defaults, timeouts,
private-network refusal and rate-limit detection.
"""

from __future__ import annotations

from abc import ABC
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin, urlparse

import requests
from flask import current_app

from ..secrets_store import SecretError, read_secret
from .issue_models import (TRACKER_BUGZILLA, TRACKER_GITLAB,
                           TRACKER_MANTIS, TRACKER_REDMINE)

TIMEOUT = (3.0, 8.0)
MAX_EXTERNAL_ID = 255
MAX_RETRY_AFTER_SECONDS = 3600

CAPABILITY_KEYS = (
    "connection_test", "issue_lookup", "issue_create", "list_projects",
    "list_issue_types", "status_sync",
)
CAPABILITY_LABELS = {
    "connection_test": "connection test",
    "issue_lookup": "issue lookup",
    "issue_create": "issue creation",
    "list_projects": "project listing",
    "list_issue_types": "issue type listing",
    "status_sync": "status sync",
}


class TrackerConfigError(ValueError):
    """Invalid administrator adapter configuration."""


class TrackerSyncError(RuntimeError):
    """Remote tracker unavailable or returned unusable data."""


class TrackerUnsupported(RuntimeError):
    """Operation is not supported by the selected adapter type."""


class TrackerRateLimitError(TrackerSyncError):
    """The tracker asked the client to retry after a rate-limit delay."""

    def __init__(self, message="tracker rate limit reached", retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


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
    try:
        parsed = urlparse(value)
    except ValueError as exc:
        raise TrackerConfigError(f"{label} is not a valid URL.") from exc
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise TrackerConfigError(f"{label} must be an absolute http(s) URL.")
    if parsed.username or parsed.password:
        raise TrackerConfigError(
            f"{label} must not embed credentials — use a credential reference.")
    if len(value) > 1024:
        raise TrackerConfigError(f"{label} is too long.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise TrackerConfigError(f"{label} has an invalid port.") from exc
    if port is not None and not 0 < port <= 65535:
        raise TrackerConfigError(f"{label} has an invalid port.")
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
    try:
        parsed = urlparse(value)
    except ValueError as exc:
        raise TrackerConfigError(f"{label} is not a valid URL.") from exc
    if parsed.scheme and parsed.scheme not in ("http", "https"):
        raise TrackerConfigError(f"{label} must use http(s) when absolute.")
    if parsed.username or parsed.password:
        raise TrackerConfigError(
            f"{label} must not embed credentials — use a credential reference.")
    return value


def _mapping_has_credential_key(value) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            if re.search(r"password|secret|token|api[-_]?key|authorization|credential",
                         str(key), re.IGNORECASE):
                return True
            if _mapping_has_credential_key(child):
                return True
    elif isinstance(value, list):
        return any(_mapping_has_credential_key(child) for child in value)
    return False


def validate_mapping_json(raw: str) -> str:
    """Validate and canonicalise adapter field-mapping JSON."""
    raw = (raw or "").strip() or "{}"
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise TrackerConfigError("Field mapping must be valid JSON.") from exc
    if not isinstance(value, dict):
        raise TrackerConfigError("Field mapping must be a JSON object.")
    for section in ("create", "response", "fields"):
        if section in value and not isinstance(value[section], dict):
            raise TrackerConfigError(
                f"Field mapping section '{section}' must be an object.")
    if _mapping_has_credential_key(value):
        raise TrackerConfigError(
            "Field mappings must not contain credential, token or password fields; "
            "use a credential reference instead.")
    return json.dumps(value, sort_keys=True)


def _render_text(template: str, context: dict) -> str:
    values = _FormatMap({key: str(value) for key, value in context.items()
                         if not isinstance(value, (dict, list))})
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
               for key, value in context.items()
               if not isinstance(value, (dict, list))}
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


def _json_value(resp):
    if not getattr(resp, "content", b""):
        return {}
    try:
        return resp.json()
    except ValueError as exc:
        raise TrackerSyncError("tracker returned non-JSON data") from exc



def _token_header_name(tracker_type: str) -> str:
    return {
        TRACKER_GITLAB: "PRIVATE-TOKEN",
        TRACKER_REDMINE: "X-Redmine-API-Key",
        TRACKER_BUGZILLA: "X-Bugzilla-API-Key",
    }.get(tracker_type, "")


def _credential_kwargs(connection) -> dict:
    """Resolve the named credential for one outbound call.

    ``user:password`` is sent as HTTP Basic authentication. A token-only
    value uses the vendor's documented header where one exists and Bearer
    authentication otherwise. The plaintext never enters settings, audit,
    logs, URLs or exceptions.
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
    if connection.tracker_type == TRACKER_MANTIS:
        return {"headers": {"Authorization": secret}, "auth": None}
    header = _token_header_name(connection.tracker_type)
    if header:
        return {"headers": {header: secret}, "auth": None}
    return {"headers": {"Authorization": f"Bearer {secret}"}, "auth": None}


def _literal_address(host: str):
    try:
        return ipaddress.ip_address((host or "").strip("[]"))
    except ValueError:
        return None


def _host_addresses(host: str, port: int | None) -> list:
    literal = _literal_address(host)
    if literal is not None:
        return [literal]
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    addresses = []
    for info in infos:
        try:
            candidate = ipaddress.ip_address(info[4][0])
        except (ValueError, IndexError):
            continue
        if candidate not in addresses:
            addresses.append(candidate)
    return addresses


def assert_url_target_allowed(connection, url: str) -> None:
    """ITG-06 SSRF guard for one concrete outbound URL.

    Literal and currently-resolved private, loopback and link-local targets
    are refused unless the administrator explicitly checked the per-connection
    private-network allowance. DNS resolution failure is not fabricated into
    a success; the bounded request itself still carries the normal timeout.
    """
    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise TrackerConfigError("tracker target is not a valid URL") from exc
    try:
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError as exc:
        raise TrackerConfigError("tracker target has an invalid port") from exc
    addresses = _host_addresses(host, port)
    forbidden = [ip for ip in addresses
                 if ip.is_private or ip.is_loopback or ip.is_link_local]
    if not forbidden:
        return
    try:
        base_host = (urlparse(getattr(connection, "base_url", "")).hostname or "")
    except ValueError:
        base_host = ""
    explicitly_allowed_host = (
        getattr(connection, "allow_private_network", False)
        and host.lower().rstrip(".") == base_host.lower().rstrip("."))
    if not explicitly_allowed_host:
        raise TrackerConfigError(
            "tracker target resolves to a private, loopback or link-local "
            "address; an administrator must explicitly allow this host")


def _bounded_retry_seconds(seconds) -> int:
    return max(1, min(MAX_RETRY_AFTER_SECONDS, int(seconds)))


def _parse_retry_after_header(raw) -> int | None:
    if not raw:
        return None
    try:
        return _bounded_retry_seconds(raw)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    seconds = int((when - datetime.now(timezone.utc)).total_seconds())
    return _bounded_retry_seconds(seconds) if seconds > 0 else None


def _parse_rate_limit_reset(headers) -> int | None:
    reset = headers.get("X-RateLimit-Reset") or headers.get("RateLimit-Reset")
    if not reset:
        return None
    try:
        value = int(float(reset))
    except ValueError:
        return None
    if value > 1_000_000_000:
        value = int(value - datetime.now(timezone.utc).timestamp())
    return _bounded_retry_seconds(value)


def _retry_after_value(resp) -> int | None:
    headers = getattr(resp, "headers", {}) or {}
    value = _parse_retry_after_header(headers.get("Retry-After"))
    return value if value is not None else _parse_rate_limit_reset(headers)


def _raise_for_status(resp) -> None:
    status = getattr(resp, "status_code", 0)
    headers = getattr(resp, "headers", {}) or {}
    retry_after = _retry_after_value(resp)
    rate_limited = status == 429 or (status in (401, 403) and (
        headers.get("X-RateLimit-Remaining") == "0" or retry_after is not None))
    if rate_limited:
        raise TrackerRateLimitError(retry_after=retry_after)
    if status < 200 or status >= 300:
        raise TrackerSyncError(f"tracker answered HTTP {status}")


def _tls_verify_enabled(connection) -> bool:
    value = getattr(connection, "tls_verify", True)
    return True if value is None else bool(value)


def _request_data(connection, method: str, url: str, *, payload=None):
    validate_http_url(url, label="Tracker request URL")
    assert_url_target_allowed(connection, url)
    kwargs = _credential_kwargs(connection)
    headers = {
        "Accept": "application/json",
        "User-Agent": "Arktos-Cryosphere-IssueTracker/2.9",
        **kwargs["headers"],
    }
    try:
        resp = requests.request(
            method, url, json=payload, headers=headers, auth=kwargs["auth"],
            timeout=TIMEOUT, allow_redirects=False,
            verify=_tls_verify_enabled(connection))
    except requests.RequestException as exc:
        raise TrackerSyncError(
            f"tracker request failed: {exc.__class__.__name__}") from exc
    _raise_for_status(resp)
    return _json_value(resp)


def _request(connection, method: str, url: str, *, payload=None) -> dict:
    value = _request_data(connection, method, url, payload=payload)
    if not isinstance(value, dict):
        raise TrackerSyncError("tracker returned an unsupported JSON shape")
    return value


class BaseIssueTrackerAdapter(ABC):
    """Adapter contract exposed for Python plugins (ISS-05/ITG-02)."""

    supports_create = False
    supports_lookup = False
    capabilities: dict[str, bool] = {}

    def capability_map(self, connection=None) -> dict[str, bool]:
        values = dict.fromkeys(CAPABILITY_KEYS, False)
        values.update(self.capabilities)
        values["issue_lookup"] = bool(values["issue_lookup"] and self.supports_lookup)
        values["issue_create"] = bool(values["issue_create"] and self.supports_create)
        values["status_sync"] = bool(values["status_sync"] and values["issue_lookup"])
        return self._capability_map_for_connection(connection, values)

    def _capability_map_for_connection(self, _connection,
                                       values: dict[str, bool]) -> dict[str, bool]:
        return values

    def create_configured(self, connection, project=None) -> bool:
        return bool(self.supports_create and
                    self._create_configuration_complete(connection, project))

    def _create_configuration_complete(self, _connection, _project) -> bool:
        return True

    def issue_url(self, connection, external_id: str, _data: dict = None,
                  project=None) -> str:
        template = connection.issue_url_template or "{issue_id}"
        context = self._issue_url_context(external_id, project)
        return _render_url(connection, template, context)

    def _issue_url_context(self, external_id: str, _project) -> dict:
        return {"issue_id": external_id}

    def lookup(self, connection, external_id: str, project=None) -> dict:
        raise TrackerUnsupported("This tracker connection is link-only.")

    def create(self, connection, context: dict) -> dict:
        raise TrackerUnsupported("This tracker type cannot create issues.")

    def test_connection(self, connection, mapping=None) -> dict:
        raise TrackerUnsupported(
            "This tracker type does not support a connection test.")

    def test_mapping(self, connection, mapping) -> dict:
        return self.test_connection(connection, mapping)

    def list_projects(self, connection) -> list[dict]:
        raise TrackerUnsupported("This tracker cannot list projects.")

    def list_issue_types(self, connection, tracker_project="") -> list[dict]:
        raise TrackerUnsupported("This tracker cannot list issue types.")


class LinkOnlyAdapter(BaseIssueTrackerAdapter):
    """ISS-05 link-only mode: builds browser URLs from the configured pattern."""


class GenericRestAdapter(BaseIssueTrackerAdapter):
    """Template-configured webhook/REST adapter (ISS-05)."""

    supports_create = True
    supports_lookup = True
    capabilities = {
        "issue_lookup": True, "issue_create": True, "status_sync": True,
    }

    def _capability_map_for_connection(self, connection,
                                       values: dict[str, bool]) -> dict[str, bool]:
        if connection is not None:
            values["issue_lookup"] = bool(connection.lookup_url_template)
            values["issue_create"] = bool(connection.create_url_template)
            values["status_sync"] = values["issue_lookup"]
        return values

    def _create_configuration_complete(self, connection, _project) -> bool:
        return bool(connection.create_url_template)

    def _mapping(self, connection) -> dict:
        return connection.field_mapping()

    def _response_mapping(self, connection) -> dict:
        configured = self._mapping(connection).get("response") or {}
        return {
            "external_id": configured.get("external_id", "key"),
            "summary": configured.get("summary", "fields.summary"),
            "status": configured.get("status", "fields.status.name"),
            "resolved": configured.get("resolved", ""),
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
            "resolved": bool(_extract(data, mapping["resolved"]))
            if mapping.get("resolved") else False,
        }
        raw_url = _extract(data, mapping["url"]) if mapping.get("url") else None
        if raw_url:
            try:
                result["url"] = validate_http_url(str(raw_url),
                                                  label="Tracker issue URL")
            except TrackerConfigError:
                result["url"] = ""
        return result

    def issue_url(self, connection, external_id: str, data: dict = None,
                  project=None) -> str:
        data = data or {}
        if data.get("url"):
            return data["url"]
        if not connection.issue_url_template:
            return ""
        return super().issue_url(connection, external_id, data, project)

    def lookup(self, connection, external_id: str, project=None) -> dict:
        if not connection.lookup_url_template:
            raise TrackerUnsupported("No lookup URL pattern is configured.")
        url = _render_url(connection, connection.lookup_url_template,
                          {"issue_id": external_id})
        data = _request(connection, "GET", url)
        result = self._map_response(connection, data, external_id)
        result["url"] = self.issue_url(connection, result["external_id"], result,
                                       project)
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
