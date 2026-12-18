"""Native issue tracker adapters (Delta2 ITG-01).

The implementations use each vendor's documented REST shape but are tested
with in-process HTTP fakes; no live third-party tracker is required by the
test suite. Missing vendor features stay capability-degraded instead of
being emulated locally.
"""

from __future__ import annotations

from abc import abstractmethod
from urllib.parse import quote, urljoin
from .issue_adapter_base import (BaseIssueTrackerAdapter, MAX_EXTERNAL_ID,
                                 TrackerConfigError, TrackerSyncError,
                                 TrackerUnsupported,
                                 _clean_text, _render_data, _request,
                                 _request_data, validate_http_url)
from .issue_models import TMIssueTrackerProjectMapping

ISSUES_PATH = "/issues/"


def _endpoint(connection, path: str) -> str:
    base = validate_http_url(connection.base_url, label="Base URL")
    return validate_http_url(
        urljoin(base.rstrip("/") + "/", path.lstrip("/")),
        label="Tracker request URL")


def _mapping_for_project(connection, project):
    if project is None:
        return None
    return TMIssueTrackerProjectMapping.query.filter_by(
        project_id=project.id, connection_id=connection.id).first()


def _context_mapping(connection, context=None, project=None):
    context = context or {}
    mapping = context.get("issue_mapping")
    if mapping is not None:
        return mapping
    return _mapping_for_project(connection, project)


def _tracker_project(connection, context=None, project=None) -> str:
    mapping = _context_mapping(connection, context, project)
    value = (getattr(mapping, "tracker_project", "") or
             (context or {}).get("tracker_project") or "").strip()
    if not value:
        raise TrackerUnsupported(
            "Configure the tracker project in the project's issue tracker "
            "mapping before using this native adapter.")
    return value


def _issue_type(connection, context=None, project=None) -> str:
    mapping = _context_mapping(connection, context, project)
    return (getattr(mapping, "issue_type", "") or
            (context or {}).get("issue_type") or "").strip()


def _field_mapping(connection, context=None, project=None) -> dict:
    mapping = _context_mapping(connection, context, project)
    if mapping is None:
        return {}
    configured = mapping.field_mapping()
    fields = configured.get("fields")
    return fields if isinstance(fields, dict) else {}


def _merge_custom_fields(payload: dict, connection, context: dict,
                         project=None, *, root="") -> dict:
    custom = _render_data(_field_mapping(connection, context, project), context)
    if not isinstance(custom, dict):
        return payload
    target = payload.setdefault(root, {}) if root else payload
    target.update(custom)
    return payload


def _issue_type_listed(rows: list[dict], wanted: str) -> bool:
    return any(str(row.get("key")) == str(wanted) or row.get("name") == wanted
               for row in rows)


def _adf_document(text: str) -> dict:
    content = []
    for line in str(text or "").splitlines() or [""]:
        paragraph = {"type": "paragraph", "content": []}
        if line:
            paragraph["content"].append({"type": "text", "text": line})
        content.append(paragraph)
    return {"type": "doc", "version": 1, "content": content}


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _name(value) -> str:
    value = _first(value)
    if isinstance(value, dict):
        return _clean_text(value.get("name") or value.get("label") or
                           value.get("localizedName") or "")
    return _clean_text(value or "")


def _base_result(external_id: str, summary="", status="",
                 resolved=False, url="") -> dict:
    return {
        "external_id": _clean_text(external_id, MAX_EXTERNAL_ID),
        "summary": _clean_text(summary),
        "status": _clean_text(status, 128),
        "resolved": bool(resolved),
        "url": (url or "")[:1024],
    }


class NativeRestAdapter(BaseIssueTrackerAdapter):
    """Shared conveniences for project-mapped native REST adapters."""

    supports_create = True
    supports_lookup = True
    capabilities = {
        "connection_test": True, "issue_lookup": True, "issue_create": True,
        "status_sync": True,
    }

    def _create_configuration_complete(self, connection, project=None) -> bool:
        mapping = _context_mapping(connection, project=project)
        return bool(mapping is not None and mapping.tracker_project)

    def issue_url(self, connection, external_id: str, data: dict = None,
                  project=None) -> str:
        data = data or {}
        if data.get("url"):
            return data["url"]
        if connection.issue_url_template:
            return super().issue_url(connection, external_id, data, project)
        return self.default_issue_url(connection, external_id, project)

    @abstractmethod
    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        raise NotImplementedError

    def result(self, connection, external_id: str, summary="",
               status="", resolved=False, url="", project=None) -> dict:
        value = _base_result(external_id, summary, status, resolved, url)
        value["url"] = self.issue_url(
            connection, value["external_id"], value, project)
        return value


class JiraAdapter(NativeRestAdapter):
    capabilities = {**NativeRestAdapter.capabilities,
                    "list_projects": True, "list_issue_types": True}
    api_root = "/rest/api/2"

    def _api(self, connection, path: str) -> str:
        return _endpoint(connection, self.api_root.rstrip("/") + "/" + path.lstrip("/"))

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        return _endpoint(connection, "/browse/" + quote(external_id, safe=""))

    def lookup(self, connection, external_id: str, project=None) -> dict:
        data = _request(connection, "GET", self._api(
            connection, "issue/" + quote(external_id, safe="")))
        fields = data.get("fields") or {}
        return self.result(
            connection, data.get("key") or external_id,
            fields.get("summary") or "", _name(fields.get("status")),
            bool(fields.get("resolution")), project=project)

    def create(self, connection, context: dict) -> dict:
        fields = {
            "project": {"key": _tracker_project(connection, context)},
            "issuetype": {"name": _issue_type(connection, context) or "Task"},
            "summary": context["summary"],
            "description": context["description"],
        }
        payload = {"fields": fields}
        _merge_custom_fields(payload, connection, context, root="fields")
        data = _request(connection, "POST", self._api(connection, "issue"),
                        payload=payload)
        external_id = data.get("key") or ""
        if not external_id:
            raise TrackerSyncError("Jira response did not identify the new issue")
        return self.result(connection, external_id, context["summary"])

    def list_projects(self, connection) -> list[dict]:
        data = _request_data(connection, "GET", self._api(connection, "project"))
        rows = data if isinstance(data, list) else []
        return [{"key": row.get("key") or row.get("id"), "name": row.get("name") or ""}
                for row in rows if isinstance(row, dict)]

    def list_issue_types(self, connection, tracker_project="") -> list[dict]:
        data = _request_data(connection, "GET", self._api(connection, "issuetype"))
        rows = data if isinstance(data, list) else []
        return [{"key": row.get("name") or row.get("id"), "name": row.get("name") or ""}
                for row in rows if isinstance(row, dict) and not row.get("subtask")]

    def test_connection(self, connection, mapping=None) -> dict:
        data = _request(connection, "GET", self._api(connection, "myself"))
        return {"ok": True,
                "message": "Connected as " + (data.get("displayName") or data.get("name") or "the configured user")}

    def test_mapping(self, connection, mapping) -> dict:
        key = (mapping.tracker_project or "").strip()
        data = _request(connection, "GET", self._api(
            connection, "project/" + quote(key, safe="")))
        issue_type = (mapping.issue_type or "").strip()
        if issue_type and not _issue_type_listed(
                self.list_issue_types(connection, key), issue_type):
            raise TrackerSyncError(
                "the configured Jira issue type was not returned by the API")
        return {"ok": True,
                "message": f"Tracker project {data.get('key') or key} is reachable",
                "project": data.get("name") or key}


class JiraCloudAdapter(JiraAdapter):
    """Jira Cloud REST v3 adapter.

    Cloud requires Atlassian Document Format for rich text on create; lookup
    metadata uses the same issue shape as v2 for the fields consumed here.
    """

    api_root = "/rest/api/3"

    def create(self, connection, context: dict) -> dict:
        fields = {
            "project": {"key": _tracker_project(connection, context)},
            "issuetype": {"name": _issue_type(connection, context) or "Task"},
            "summary": context["summary"],
            "description": _adf_document(context["description"]),
        }
        payload = {"fields": fields}
        _merge_custom_fields(payload, connection, context, root="fields")
        data = _request(connection, "POST", self._api(connection, "issue"),
                        payload=payload)
        external_id = data.get("key") or ""
        if not external_id:
            raise TrackerSyncError("Jira response did not identify the new issue")
        return self.result(connection, external_id, context["summary"])


class JiraDataCenterAdapter(JiraAdapter):
    """Jira Data Center uses the documented /rest/api/2 endpoints."""


class GitHubIssuesAdapter(NativeRestAdapter):
    def _repo(self, connection, context=None, project=None) -> str:
        repo = _tracker_project(connection, context, project)
        parts = repo.split("/")
        if len(parts) != 2 or not all(parts) or any(
                ch in repo for ch in "\r\n\x00?"):
            raise TrackerUnsupported(
                "GitHub tracker project must be in owner/repository form.")
        return repo

    def _repo_path(self, connection, context=None, project=None) -> str:
        return "/repos/" + "/".join(
            quote(part, safe="")
            for part in self._repo(connection, context, project).split("/"))

    def _number(self, external_id: str) -> str:
        return str(external_id or "").lstrip("#")

    def _web_base(self, connection) -> str:
        base = connection.base_url.rstrip("/")
        if base == "https://api.github.com":
            return "https://github.com"
        if base.endswith("/api/v3"):
            return base[:-len("/api/v3")]
        return base

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        try:
            repo = self._repo(connection, project=project)
        except TrackerUnsupported:
            return ""
        return (self._web_base(connection) + "/" +
                "/".join(quote(part, safe="") for part in repo.split("/")) +
                ISSUES_PATH + quote(self._number(external_id), safe=""))

    def lookup(self, connection, external_id: str, project=None) -> dict:
        path = self._repo_path(connection, project=project) + ISSUES_PATH + \
            quote(self._number(external_id), safe="")
        data = _request(connection, "GET", _endpoint(connection, path))
        return self.result(
            connection, str(data.get("number") or self._number(external_id)),
            data.get("title") or "", data.get("state") or "",
            data.get("state") == "closed", data.get("html_url") or "",
            project)

    def create(self, connection, context: dict) -> dict:
        payload = {"title": context["summary"], "body": context["description"]}
        issue_type = _issue_type(connection, context)
        if issue_type:
            payload["type"] = issue_type
        _merge_custom_fields(payload, connection, context)
        path = self._repo_path(connection, context) + "/issues"
        data = _request(connection, "POST", _endpoint(connection, path),
                        payload=payload)
        number = data.get("number")
        if number is None:
            raise TrackerSyncError("GitHub response did not identify the new issue")
        return self.result(connection, str(number), data.get("title") or context["summary"],
                           data.get("state") or "", data.get("state") == "closed",
                           data.get("html_url") or "")

    def test_connection(self, connection, mapping=None) -> dict:
        data = _request(connection, "GET", _endpoint(connection, "/rate_limit"))
        limit = ((data.get("resources") or {}).get("core") or {}).get("limit")
        return {"ok": True, "message": f"GitHub API reachable (rate limit {limit or 'unknown'})"}

    def test_mapping(self, connection, mapping) -> dict:
        repo = self._repo(connection, {"issue_mapping": mapping})
        data = _request(connection, "GET", _endpoint(
            connection, self._repo_path(connection, {"issue_mapping": mapping})))
        return {"ok": True,
                "message": f"Repository {data.get('full_name') or repo} is reachable",
                "project": data.get("full_name") or repo}


class GitLabIssuesAdapter(NativeRestAdapter):
    capabilities = {**NativeRestAdapter.capabilities, "list_projects": True}

    def _project_path(self, connection, context=None, project=None) -> str:
        project_ref = quote(_tracker_project(connection, context, project), safe="")
        return "/api/v4/projects/" + project_ref

    def _iid(self, external_id: str) -> str:
        return str(external_id or "").lstrip("#")

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        try:
            project_ref = _tracker_project(connection, project=project)
        except TrackerUnsupported:
            return ""
        return (connection.base_url.rstrip("/") + "/" +
                project_ref.strip("/") + "/-/issues/" +
                quote(self._iid(external_id), safe=""))

    def lookup(self, connection, external_id: str, project=None) -> dict:
        path = self._project_path(connection, project=project) + ISSUES_PATH + \
            quote(self._iid(external_id), safe="")
        data = _request(connection, "GET", _endpoint(connection, path))
        return self.result(
            connection, str(data.get("iid") or self._iid(external_id)),
            data.get("title") or "", data.get("state") or "",
            data.get("state") == "closed", data.get("web_url") or "",
            project)

    def create(self, connection, context: dict) -> dict:
        payload = {"title": context["summary"], "description": context["description"]}
        issue_type = _issue_type(connection, context)
        if issue_type:
            payload["issue_type"] = issue_type
        _merge_custom_fields(payload, connection, context)
        data = _request(connection, "POST",
                        _endpoint(connection, self._project_path(connection, context) + "/issues"),
                        payload=payload)
        if data.get("iid") is None:
            raise TrackerSyncError("GitLab response did not identify the new issue")
        return self.result(connection, str(data["iid"]),
                           data.get("title") or context["summary"], data.get("state") or "",
                           data.get("state") == "closed", data.get("web_url") or "")

    def list_projects(self, connection) -> list[dict]:
        data = _request_data(connection, "GET",
                             _endpoint(connection, "/api/v4/projects?simple=true&per_page=100"))
        rows = data if isinstance(data, list) else []
        return [{"key": row.get("path_with_namespace") or row.get("id"),
                 "name": row.get("name_with_namespace") or row.get("name") or ""}
                for row in rows if isinstance(row, dict)]

    def test_connection(self, connection, mapping=None) -> dict:
        data = _request(connection, "GET", _endpoint(connection, "/api/v4/version"))
        return {"ok": True, "message": "GitLab API reachable (version " + str(data.get("version") or "unknown") + ")"}

    def test_mapping(self, connection, mapping) -> dict:
        data = _request(connection, "GET", _endpoint(
            connection, self._project_path(connection, {"issue_mapping": mapping})))
        name = data.get("path_with_namespace") or data.get("name") or mapping.tracker_project
        return {"ok": True, "message": f"GitLab project {name} is reachable", "project": name}


class RedmineAdapter(NativeRestAdapter):
    capabilities = {**NativeRestAdapter.capabilities,
                    "list_projects": True, "list_issue_types": True}

    def _number(self, external_id: str) -> str:
        return str(external_id or "").lstrip("#")

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        return _endpoint(connection, ISSUES_PATH + quote(self._number(external_id), safe=""))

    def lookup(self, connection, external_id: str, project=None) -> dict:
        data = _request(connection, "GET", _endpoint(
            connection, ISSUES_PATH + quote(self._number(external_id), safe="") + ".json"))
        issue = data.get("issue") or {}
        status = issue.get("status") or {}
        return self.result(connection, str(issue.get("id") or self._number(external_id)),
                           issue.get("subject") or "", _name(status),
                           bool(issue.get("is_closed")) or bool(status.get("is_closed")),
                           project=project)

    def create(self, connection, context: dict) -> dict:
        issue = {"project_id": _tracker_project(connection, context),
                 "subject": context["summary"],
                 "description": context["description"]}
        issue_type = _issue_type(connection, context)
        if issue_type:
            if not issue_type.isdigit():
                raise TrackerConfigError(
                    "Redmine issue type mappings must use the numeric tracker id.")
            issue["tracker_id"] = int(issue_type)
        payload = {"issue": issue}
        _merge_custom_fields(payload, connection, context, root="issue")
        data = _request(connection, "POST", _endpoint(connection, "/issues.json"), payload=payload)
        created = data.get("issue") or {}
        if created.get("id") is None:
            raise TrackerSyncError("Redmine response did not identify the new issue")
        return self.result(connection, str(created["id"]),
                           created.get("subject") or context["summary"],
                           _name(created.get("status")), bool(created.get("is_closed")))

    def list_projects(self, connection) -> list[dict]:
        data = _request(connection, "GET", _endpoint(connection, "/projects.json?limit=100"))
        return [{"key": row.get("identifier") or row.get("id"), "name": row.get("name") or ""}
                for row in data.get("projects") or [] if isinstance(row, dict)]

    def list_issue_types(self, connection, tracker_project="") -> list[dict]:
        data = _request(connection, "GET", _endpoint(connection, "/trackers.json"))
        return [{"key": row.get("id"), "name": row.get("name") or ""}
                for row in data.get("trackers") or [] if isinstance(row, dict)]

    def test_connection(self, connection, mapping=None) -> dict:
        _request(connection, "GET", _endpoint(connection, "/projects.json?limit=1"))
        return {"ok": True, "message": "Redmine API reachable"}

    def test_mapping(self, connection, mapping) -> dict:
        key = quote((mapping.tracker_project or "").strip(), safe="")
        issue_type = (mapping.issue_type or "").strip()
        if issue_type and not issue_type.isdigit():
            raise TrackerConfigError(
                "Redmine issue type mappings must use the numeric tracker id.")
        data = _request(connection, "GET", _endpoint(connection, f"/projects/{key}.json"))
        if issue_type and not _issue_type_listed(
                self.list_issue_types(connection, key), issue_type):
            raise TrackerSyncError(
                "the configured Redmine tracker id was not returned by the API")
        project = data.get("project") or {}
        name = project.get("name") or mapping.tracker_project
        return {"ok": True, "message": f"Redmine project {name} is reachable", "project": name}


class MantisAdapter(NativeRestAdapter):
    capabilities = {**NativeRestAdapter.capabilities, "list_projects": True}

    def _api(self, connection, path: str) -> str:
        return _endpoint(connection, "/api/rest/" + path.lstrip("/"))

    def _number(self, external_id: str) -> str:
        return str(external_id or "").lstrip("#")

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        return _endpoint(connection, "/view.php?id=" + quote(self._number(external_id), safe=""))

    def lookup(self, connection, external_id: str, project=None) -> dict:
        data = _request(connection, "GET", self._api(
            connection, "issues/" + quote(self._number(external_id), safe="")))
        issue = data.get("issue") or _first(data.get("issues")) or {}
        resolution = _name(issue.get("resolution")).lower()
        return self.result(connection, str(issue.get("id") or self._number(external_id)),
                           issue.get("summary") or "", _name(issue.get("status")),
                           bool(resolution and resolution != "open"), project=project)

    def create(self, connection, context: dict) -> dict:
        project_ref = _tracker_project(connection, context)
        project_key = {"id": int(project_ref)} if project_ref.isdigit() else {"name": project_ref}
        payload = {"summary": context["summary"], "description": context["description"],
                   "project": project_key,
                   "category": {"name": _issue_type(connection, context) or "General"}}
        _merge_custom_fields(payload, connection, context)
        data = _request(connection, "POST", self._api(connection, "issues"), payload=payload)
        issue = data.get("issue") or {}
        if issue.get("id") is None:
            raise TrackerSyncError("MantisBT response did not identify the new issue")
        return self.result(connection, str(issue["id"]), issue.get("summary") or context["summary"],
                           _name(issue.get("status")), False)

    def list_projects(self, connection) -> list[dict]:
        data = _request_data(connection, "GET", self._api(connection, "projects"))
        rows = data.get("projects") if isinstance(data, dict) else data
        rows = rows if isinstance(rows, list) else []
        return [{"key": row.get("id") or row.get("name"), "name": row.get("name") or ""}
                for row in rows if isinstance(row, dict)]

    def test_connection(self, connection, mapping=None) -> dict:
        self.list_projects(connection)
        return {"ok": True, "message": "MantisBT REST API reachable"}

    def test_mapping(self, connection, mapping) -> dict:
        wanted = str(mapping.tracker_project or "")
        matches = [row for row in self.list_projects(connection)
                   if str(row.get("key")) == wanted or row.get("name") == wanted]
        if not matches:
            raise TrackerSyncError("the configured MantisBT project was not returned by the API")
        return {"ok": True, "message": f"MantisBT project {matches[0]['name']} is reachable",
                "project": matches[0]["name"]}


class BugzillaAdapter(NativeRestAdapter):
    def _number(self, external_id: str) -> str:
        return str(external_id or "").lstrip("#")

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        return _endpoint(connection, "/show_bug.cgi?id=" + quote(self._number(external_id), safe=""))

    def lookup(self, connection, external_id: str, project=None) -> dict:
        data = _request(connection, "GET", _endpoint(
            connection, "/rest/bug/" + quote(self._number(external_id), safe="")))
        bug = _first(data.get("bugs")) or {}
        status = bug.get("status") or ""
        return self.result(connection, str(bug.get("id") or self._number(external_id)),
                           bug.get("summary") or "", status,
                           bool(bug.get("resolution")) or str(status).upper() in
                           {"RESOLVED", "VERIFIED", "CLOSED"}, project=project)

    def create(self, connection, context: dict) -> dict:
        payload = {"product": _tracker_project(connection, context),
                   "component": _issue_type(connection, context) or "General",
                   "summary": context["summary"], "description": context["description"],
                   "version": "unspecified", "op_sys": "All", "platform": "All"}
        _merge_custom_fields(payload, connection, context)
        data = _request(connection, "POST", _endpoint(connection, "/rest/bug"), payload=payload)
        if data.get("id") is None:
            raise TrackerSyncError("Bugzilla response did not identify the new issue")
        return self.result(connection, str(data["id"]), context["summary"])

    def test_connection(self, connection, mapping=None) -> dict:
        data = _request(connection, "GET", _endpoint(connection, "/rest/version"))
        return {"ok": True, "message": "Bugzilla API reachable (version " + str(data.get("version") or "unknown") + ")"}

    def test_mapping(self, connection, mapping) -> dict:
        product = quote((mapping.tracker_project or "").strip(), safe="")
        data = _request(connection, "GET", _endpoint(connection, "/rest/product/" + product))
        rows = data.get("products") or []
        name = rows[0].get("name") if rows and isinstance(rows[0], dict) else mapping.tracker_project
        return {"ok": True, "message": f"Bugzilla product {name} is reachable", "project": name}


class YouTrackAdapter(NativeRestAdapter):
    capabilities = {**NativeRestAdapter.capabilities, "list_projects": True}
    issue_fields = "id,idReadable,summary,customFields(name,value(name,localizedName,isResolved))"

    def default_issue_url(self, connection, external_id: str, project=None) -> str:
        return _endpoint(connection, "/issue/" + quote(external_id, safe=""))

    def _state(self, data: dict) -> tuple[str, bool]:
        for field in data.get("customFields") or []:
            if str(field.get("name") or "").lower() != "state":
                continue
            value = _first(field.get("value")) or {}
            name = _name(value)
            resolved = bool(value.get("isResolved")) or name.lower() in {
                "resolved", "fixed", "done", "closed", "verified"}
            return name, resolved
        return "", False

    def lookup(self, connection, external_id: str, project=None) -> dict:
        path = "/api/issues/" + quote(external_id, safe="") + "?fields=" + quote(self.issue_fields, safe=",()")
        data = _request(connection, "GET", _endpoint(connection, path))
        status, resolved = self._state(data)
        return self.result(connection, data.get("idReadable") or data.get("id") or external_id,
                           data.get("summary") or "", status, resolved, project=project)

    def create(self, connection, context: dict) -> dict:
        payload = {"project": {"id": _tracker_project(connection, context)},
                   "summary": context["summary"], "description": context["description"]}
        _merge_custom_fields(payload, connection, context)
        data = _request(connection, "POST",
                        _endpoint(connection, "/api/issues?fields=id,idReadable,summary"),
                        payload=payload)
        external_id = data.get("idReadable") or data.get("id")
        if not external_id:
            raise TrackerSyncError("YouTrack response did not identify the new issue")
        return self.result(connection, external_id, data.get("summary") or context["summary"])

    def list_projects(self, connection) -> list[dict]:
        data = _request_data(connection, "GET", _endpoint(
            connection, "/api/admin/projects?fields=id,name,shortName&$top=100"))
        rows = data if isinstance(data, list) else []
        return [{"key": row.get("id") or row.get("shortName"), "name": row.get("name") or "",
                 "shortName": row.get("shortName") or ""}
                for row in rows if isinstance(row, dict)]

    def test_connection(self, connection, mapping=None) -> dict:
        data = _request(connection, "GET", _endpoint(connection, "/api/users/me?fields=login"))
        return {"ok": True, "message": "Connected as " + (data.get("login") or "the configured user")}

    def test_mapping(self, connection, mapping) -> dict:
        key = quote((mapping.tracker_project or "").strip(), safe="")
        data = _request(connection, "GET", _endpoint(
            connection, f"/api/admin/projects/{key}?fields=id,name,shortName"))
        name = data.get("name") or data.get("shortName") or mapping.tracker_project
        return {"ok": True, "message": f"YouTrack project {name} is reachable", "project": name}
