"""SCIM 2.0 read-only directory client (2.8.0 SSO directory import).

Scope honesty: this client implements user SEARCH only — the discovery
half of directory connectivity. It never writes to the directory. The
bearer token comes from the encrypted secret store, never inline config.

Identity correlation: a SCIM resource id is not automatically the OIDC
login subject. The provider's directory_subject_attr names the SCIM
attribute carrying the value that matches the OIDC `sub` claim at login
(commonly externalId; Entra and other deployments differ — the admin
must confirm the mapping for their IdP, and the UI says so).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request


class ScimError(Exception):
    pass


def _http_get_json_bearer(url: str, token: str, timeout: int = 15) -> dict:
    if not url.startswith("https://") and not url.startswith("http://localhost") \
            and not url.startswith("http://127.0.0.1"):
        raise ScimError("directory URL must be https")
    req = urllib.request.Request(url, headers={
        "Accept": "application/scim+json, application/json",
        "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ScimError(
                "directory authentication failed — check the bearer token "
                "credential and its directory permissions") from exc
        raise ScimError(f"directory returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise ScimError(f"directory unreachable: {exc.reason}") from exc


def _primary_email(resource):
    primary = ""
    for email in resource.get("emails") or []:
        if email.get("primary") or not primary:
            primary = email.get("value", "")
    return primary


def _user_entry(resource, subject_attr):
    subject = (str(resource.get("id") or "") if subject_attr == "id"
               else str(resource.get(subject_attr) or resource.get("id") or ""))
    return {
        "subject": subject,
        "username": str(resource.get("userName") or ""),
        "display_name": str(resource.get("displayName") or ""),
        "email": _primary_email(resource),
        "active": bool(resource.get("active", True)),
    }


def search_users(base_url: str, token: str, query: str = "",
                 start_index: int = 1, count: int = 25,
                 subject_attr: str = "externalId",
                 _fetch=None) -> dict:
    """One page of directory users. Returns {entries, total, start_index,
    items_per_page}. Each entry: subject/username/display_name/email —
    subject is the configured login-correlation attribute, never email."""
    fetch = _fetch or _http_get_json_bearer
    base = base_url.rstrip("/")
    params = {"startIndex": str(max(1, start_index)), "count": str(count)}
    if query.strip():
        escaped = query.strip().replace('"', '\\"')
        params["filter"] = (
            f'userName co "{escaped}" or displayName co "{escaped}"')
    url = f"{base}/Users?{urllib.parse.urlencode(params)}"
    try:
        doc = fetch(url, token)
    except ScimError:
        raise
    except Exception as exc:
        raise ScimError(f"directory search failed: {exc}") from exc
    entries = [_user_entry(res, subject_attr)
               for res in doc.get("Resources", []) or []]
    return {
        "entries": entries,
        "total": int(doc.get("totalResults", len(entries)) or 0),
        "start_index": int(doc.get("startIndex", start_index) or start_index),
        "items_per_page": int(doc.get("itemsPerPage", len(entries)) or len(entries)),
    }


def test_connection(base_url: str, token: str, _fetch=None) -> dict:
    """Minimal connectivity proof: one user row, count 1. Reports exactly
    what was tested — a SCIM read, not login connectivity."""
    result = search_users(base_url, token, count=1, _fetch=_fetch)
    return {"ok": True, "total_users": result["total"],
            "tested": "SCIM 2.0 GET /Users read with the configured bearer token"}
