"""Shared code-repository validation, URL and existence-check services."""

from __future__ import annotations

import re
from types import SimpleNamespace
from urllib.parse import quote, urlparse

import requests
from ..execution import DiscoveredItem, GitBinding, SecretRef
from ..extensions import db
from ..logs import emit as emit_operational
from .issue_adapter_base import (TIMEOUT, TrackerConfigError,
                                 TrackerSyncError, _credential_kwargs,
                                 assert_url_target_allowed,
                                 validate_http_url)
from .link_models import LINK_ACTIVE, LINK_DETACHED, TMObjectLink, TMProjectLink
from .models import TMExecutionType
from .repo_models import (CHECK_ERROR, CHECK_MISSING, CHECK_PRESENT,
                          CHECK_UNKNOWN, REF_BRANCH, REF_COMMIT, REF_TYPES,
                          REPOSITORY_TYPES, TMCaseScriptLink,
                          TMRepositoryConnection,
                          TMRepositoryProjectBinding)


class RepositoryError(ValueError):
    """Invalid repository connection or script-link input."""

    def __init__(self, message, details=None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


def firn_binding(connection):
    if not connection or not connection.firn_binding_id:
        return None
    return db.session.get(GitBinding, connection.firn_binding_id)


def effective_connection_values(connection) -> dict:
    """Resolve reusable Firn binding values with local overrides winning."""
    binding = firn_binding(connection)
    return {
        "repository_url": ((connection.repository_url or "").strip() or
                           (binding.url if binding else "")).strip(),
        "default_ref": ((connection.default_ref or "").strip() or
                        (binding.ref if binding else "")).strip() or "main",
        "credential_ref": ((connection.credential_ref or "").strip() or
                           (binding.credential_ref if binding else "")).strip(),
        "binding": binding,
    }


def normalized_repository_url(url: str) -> str:
    """Return a canonical web URL; clone URLs ending in .git are web-normalized."""
    value = validate_http_url(url, label="Repository URL").rstrip("/")
    parsed = urlparse(value)
    path = parsed.path
    if path.endswith(".git"):
        path = path[:-4]
        value = parsed._replace(path=path).geturl().rstrip("/")
    return value


def _connection_payload_values(data) -> dict:
    return {
        "name": str(data.get("name") or "").strip()[:128],
        "repository_type": str(data.get("repository_type") or "").strip(),
        "repository_url": str(data.get("repository_url") or "").strip()[:1024],
        "default_ref": str(data.get("default_ref") or "").strip()[:255],
        "credential_ref": str(data.get("credential_ref") or "").strip()[:128],
        "firn_binding_id": str(data.get("firn_binding_id") or "").strip() or None,
        "file_url_template": str(data.get("file_url_template") or "").strip()[:1024],
        "tls_verify": bool(data.get("tls_verify", True)),
        "allow_private_network": bool(data.get("allow_private_network")),
        "active": bool(data.get("active", True)),
    }


def _validate_connection_identity(values, existing, errors) -> None:
    if not values["name"]:
        errors.append("Connection name is required.")
    if values["repository_type"] not in REPOSITORY_TYPES:
        errors.append("Choose a supported repository type.")
    query = TMRepositoryConnection.query.filter_by(name=values["name"])
    if existing is not None:
        query = query.filter(TMRepositoryConnection.id != existing.id)
    if values["name"] and query.first() is not None:
        errors.append("A repository connection with this name already exists.")


def _validate_connection_references(values, errors):
    if values["credential_ref"] and SecretRef.query.filter_by(
            name=values["credential_ref"]).first() is None:
        errors.append("Credential reference must name an existing credential — "
                      "store the value under System → Credentials first.")
    binding = None
    if values["firn_binding_id"]:
        binding = db.session.get(GitBinding, values["firn_binding_id"])
        if binding is None:
            errors.append("Choose an existing Arktos Firn repository binding.")
    if values["file_url_template"] and any(
            ch in values["file_url_template"] for ch in "\r\n\x00"):
        errors.append("File URL template contains unsupported characters.")
    return binding


def _validate_effective_repository_url(values, binding, errors) -> None:
    candidate = TMRepositoryConnection(
        repository_url=values["repository_url"],
        default_ref=values["default_ref"],
        credential_ref=values["credential_ref"],
        firn_binding_id=values["firn_binding_id"])
    effective = effective_connection_values(candidate)
    try:
        values["effective_repository_url"] = normalized_repository_url(
            effective["repository_url"])
    except TrackerConfigError as exc:
        errors.append(str(exc) + (" Provide the repository web URL when the "
                                  "reused Arktos Firn binding uses a local or SSH URL."
                                  if binding else ""))


def validate_connection_payload(data, *, existing=None) -> dict:
    """Validate non-secret administrator connection input."""
    values = _connection_payload_values(data)
    errors = []
    _validate_connection_identity(values, existing, errors)
    binding = _validate_connection_references(values, errors)
    _validate_effective_repository_url(values, binding, errors)
    if errors:
        raise RepositoryError("invalid repository connection",
                              {"errors": errors})
    return values


def apply_connection_values(connection, values: dict) -> None:
    for key in ("name", "repository_type", "repository_url", "default_ref",
                "credential_ref", "firn_binding_id", "file_url_template",
                "tls_verify", "allow_private_network", "active"):
        setattr(connection, key, values[key])


def bound_connections(project):
    return TMRepositoryConnection.query.join(
        TMRepositoryProjectBinding,
        TMRepositoryProjectBinding.connection_id == TMRepositoryConnection.id
    ).filter(TMRepositoryProjectBinding.project_id == project.id).order_by(
        TMRepositoryConnection.name).all()


def project_binding(project, connection_id):
    return TMRepositoryProjectBinding.query.filter_by(
        project_id=project.id, connection_id=connection_id or "").first()


def validate_script_path(raw) -> str:
    path = str(raw or "").strip().replace("\\", "/")
    if not path:
        raise RepositoryError("Script path is required.")
    if len(path) > 512 or any(ord(ch) < 32 for ch in path):
        raise RepositoryError("Script path is invalid.")
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if path.startswith("/") or not parts or any(part == ".." for part in parts):
        raise RepositoryError("Script path must be a repository-relative path.")
    return "/".join(parts)


def validate_ref(ref_type, ref_value) -> tuple[str, str]:
    ref_type = str(ref_type or REF_BRANCH).strip()
    ref_value = str(ref_value or "").strip()
    if ref_type not in REF_TYPES:
        raise RepositoryError("Choose branch, tag or commit for the script reference.")
    if not ref_value or len(ref_value) > 255 or \
            any(ch in ref_value for ch in "\r\n\x00 "):
        raise RepositoryError("Branch, tag or commit is invalid.")
    if ref_type == REF_COMMIT and not re.fullmatch(r"[0-9a-fA-F]{7,64}", ref_value):
        raise RepositoryError("Commit references must be a 7–64 character hexadecimal SHA.")
    return ref_type, ref_value


def _template_bad(value: str) -> bool:
    return any(ch in value for ch in "\r\n\x00")


def script_file_url(connection, path: str, ref_type: str, ref_value: str) -> str:
    """Build the browser URL for one file without exposing credentials."""
    path = validate_script_path(path)
    ref_type, ref_value = validate_ref(ref_type, ref_value)
    effective = effective_connection_values(connection)
    base = normalized_repository_url(effective["repository_url"])
    qpath = quote(path, safe="/")
    qref = quote(ref_value, safe="/")
    template = (connection.file_url_template or "").strip()
    if template:
        try:
            url = template.format(repository_url=base, path=qpath, ref=qref,
                                  ref_type=ref_type)
        except (KeyError, IndexError, ValueError) as exc:
            raise RepositoryError("File URL template is malformed.") from exc
    elif connection.repository_type == "gitlab":
        url = f"{base}/-/blob/{qref}/{qpath}"
    elif connection.repository_type == "bitbucket":
        url = f"{base}/src/{qref}/{qpath}"
    else:
        url = f"{base}/blob/{qref}/{qpath}"
    try:
        return validate_http_url(url, label="Script file URL")
    except TrackerConfigError as exc:
        raise RepositoryError(str(exc)) from exc


def _outbound_connection(connection):
    effective = effective_connection_values(connection)
    return SimpleNamespace(
        tracker_type=connection.repository_type,
        credential_ref=effective["credential_ref"],
        base_url=effective["repository_url"],
        tls_verify=connection.tls_verify,
        allow_private_network=connection.allow_private_network)


def _repo_credential_kwargs(connection) -> dict:
    """Resolve credentials through the shared ITG-06 primitive.

    The adapter-shaped namespace exposes only the credential reference, never
    secret material; plaintext exists solely inside the outbound auth/header
    arguments for the bounded request and is not logged or persisted.
    """
    return _credential_kwargs(_outbound_connection(connection))


def _bounded_repo_request(connection, method: str, url: str):
    validate_http_url(url, label="Repository request URL")
    assert_url_target_allowed(_outbound_connection(connection), url)
    kwargs = _repo_credential_kwargs(connection)
    headers = {"Accept": "text/html,application/json;q=0.9,*/*;q=0.1",
               "User-Agent": "Arktos-Cryosphere-RepositoryLink/2.9",
               **kwargs["headers"]}
    try:
        return requests.request(
            method, url, headers=headers, auth=kwargs["auth"],
            timeout=TIMEOUT, allow_redirects=False,
            verify=bool(connection.tls_verify))
    except requests.RequestException as exc:
        raise TrackerSyncError(
            f"repository request failed: {exc.__class__.__name__}") from exc


def _check_url_exists(connection, url: str) -> tuple[str, str]:
    """Bounded existence probe. A 404 is missing; auth/server failures are errors."""
    try:
        resp = _bounded_repo_request(connection, "HEAD", url)
        if getattr(resp, "status_code", 0) in (405, 501):
            resp = _bounded_repo_request(connection, "GET", url)
    except TrackerSyncError as exc:
        return CHECK_ERROR, str(exc)[:255]
    except TrackerConfigError as exc:
        return CHECK_ERROR, str(exc)[:255]
    status = getattr(resp, "status_code", 0)
    if 200 <= status < 300:
        return CHECK_PRESENT, "path exists"
    if status == 404:
        return CHECK_MISSING, "repository answered 404"
    if status in (401, 403):
        return CHECK_ERROR, f"repository answered HTTP {status}; check credentials and access"
    if 300 <= status < 400:
        return CHECK_ERROR, "repository tried to redirect the existence check"
    return CHECK_ERROR, f"repository answered HTTP {status}"


def check_script_link(link) -> tuple[str, str]:
    """Perform and persist the optional CTR-03 existence check."""
    connection = link.connection
    if connection is None:
        state, message = CHECK_ERROR, "repository connection no longer exists"
    else:
        try:
            url = script_file_url(connection, link.path, link.ref_type,
                                  link.ref_value)
        except RepositoryError as exc:
            state, message = CHECK_ERROR, exc.message[:255]
        else:
            state, message = _check_url_exists(connection, url)
    link.last_check_state = state
    link.last_check_message = message[:255]
    from .models import utcnow
    link.last_checked_at = utcnow()
    return state, message


def emit_script_link_check(link, state: str) -> None:
    """Write the operational-log projection after the caller's audit commit."""
    connection = link.connection
    emit_operational(
        "tm.repository",
        f"script-link existence check connection={connection.name if connection else 'missing'} outcome={state}",
        severity="info" if state in (CHECK_PRESENT, CHECK_MISSING) else "warning",
        category="integration", project_id=link.project_id)


def test_connection(connection) -> tuple[bool, str]:
    """Lightweight connection test against the repository web root."""
    try:
        base = normalized_repository_url(
            effective_connection_values(connection)["repository_url"])
    except (TrackerConfigError, RepositoryError) as exc:
        return False, str(exc)
    state, message = _check_url_exists(connection, base)
    if state == CHECK_PRESENT:
        return True, "Repository is reachable"
    return False, message


def automation_choices(project, case) -> list[dict]:
    """CTR-05 active case automation links backed by Firn discovered items."""
    rows = TMObjectLink.query.join(
        TMProjectLink, TMObjectLink.project_link_id == TMProjectLink.id).filter(
        TMProjectLink.tm_project_id == project.id,
        TMProjectLink.state == LINK_ACTIVE,
        TMObjectLink.kind == "case",
        TMObjectLink.tm_object_type == "case",
        TMObjectLink.tm_object_id == case.id,
        TMObjectLink.to_object_type == "discovered_item",
        TMObjectLink.state != LINK_DETACHED).order_by(
        TMObjectLink.created_at).all()
    choices = []
    for link in rows:
        item = db.session.get(DiscoveredItem, link.to_object_id)
        if item is None or not item.selectable:
            continue
        binding = db.session.get(GitBinding, item.binding_id)
        choices.append({"link": link, "item": item, "binding": binding})
    return choices


def _automation_match(project, case, automation_id):
    return next((row for row in automation_choices(project, case)
                 if row["link"].id == automation_id), None)


def _default_connection_for_binding(project, binding, values) -> None:
    if binding is None or values.get("connection_id"):
        return
    for connection in bound_connections(project):
        if connection.firn_binding_id == binding.id:
            values["connection_id"] = connection.id
            break


def _validate_automation_connection_binding(values, binding) -> None:
    if binding is None:
        return
    values.setdefault("firn_binding_id", binding.id)
    connection = db.session.get(TMRepositoryConnection,
                                values.get("connection_id") or "")
    if connection is not None and connection.firn_binding_id and \
            connection.firn_binding_id != binding.id:
        raise RepositoryError(
            "The selected repository connection reuses a different Arktos Firn binding.")


def _automation_defaults(project, case, version, values) -> None:
    automation_id = str(values.get("automation_link_id") or "").strip()
    if not automation_id:
        return
    if version.execution_type not in (TMExecutionType.AUTOMATED, TMExecutionType.BOTH):
        raise RepositoryError(
            "Firn-discovered script references require an automated or hybrid case.")
    match = _automation_match(project, case, automation_id)
    if match is None:
        raise RepositoryError(
            "Choose an active Arktos Firn discovered-item link for this case.")
    item, binding = match["item"], match["binding"]
    _default_connection_for_binding(project, binding, values)
    values["path"] = values.get("path") or item.path
    values["automation_link_id"] = automation_id
    values["discovered_item_id"] = item.id
    _validate_automation_connection_binding(values, binding)


def validate_script_link_payload(project, case, version, data) -> dict:
    values = {
        "connection_id": str(data.get("connection_id") or "").strip(),
        "path": str(data.get("path") or "").strip(),
        "ref_type": str(data.get("ref_type") or REF_BRANCH).strip(),
        "ref_value": str(data.get("ref_value") or "").strip(),
        "automation_link_id": str(data.get("automation_link_id") or "").strip(),
        "discovered_item_id": "",
    }
    _automation_defaults(project, case, version, values)
    connection = db.session.get(TMRepositoryConnection,
                                values["connection_id"] or "")
    if connection is None or not connection.active:
        raise RepositoryError("Choose an active repository connection.")
    if project_binding(project, connection.id) is None:
        raise RepositoryError("That repository connection is not bound to this project.")
    try:
        values["path"] = validate_script_path(values["path"])
        values["ref_type"], values["ref_value"] = validate_ref(
            values["ref_type"], values["ref_value"] or
            effective_connection_values(connection)["default_ref"])
        script_file_url(connection, values["path"], values["ref_type"],
                        values["ref_value"])
    except RepositoryError:
        raise
    except Exception as exc:
        raise RepositoryError(str(exc)) from exc
    values["connection"] = connection
    return values


def _script_link_key_parts(connection_id, path, ref_type, ref_value,
                           automation_link_id="", discovered_item_id=""):
    return (connection_id or "", path or "", ref_type or "", ref_value or "",
            automation_link_id or "", discovered_item_id or "")


def _payload_key(values):
    return _script_link_key_parts(
        values["connection_id"], values["path"], values["ref_type"],
        values["ref_value"], values.get("automation_link_id"),
        values.get("discovered_item_id"))


def _row_key(row):
    return _script_link_key_parts(
        row.connection_id, row.path, row.ref_type, row.ref_value,
        row.automation_link_id, row.discovered_item_id)


def _new_script_link_row(project, version, values, actor):
    row = TMCaseScriptLink(
        project_id=project.id, version=version,
        connection_id=values["connection_id"], path=values["path"],
        ref_type=values["ref_type"], ref_value=values["ref_value"],
        automation_link_id=values.get("automation_link_id") or None,
        discovered_item_id=values.get("discovered_item_id") or "",
        created_by=actor)
    db.session.add(row)
    db.session.flush()
    return row


def _duplicate_script_link(version, values):
    return TMCaseScriptLink.query.filter_by(
        version_id=version.id, connection_id=values["connection_id"],
        path=values["path"], ref_type=values["ref_type"],
        ref_value=values["ref_value"]).first()


def _script_link_edit_target(project, case, version, actor, change_note=""):
    """Apply VER-02 copy-on-edit semantics to versioned script-link content."""
    from ..settings import get as get_setting
    from .workflow import content_copy_required
    always_version = bool(get_setting("tm_always_version", False))
    if not content_copy_required(case, version, always_version,
                                 project=project):
        return version, False
    note = (change_note or "").strip()
    if not note:
        raise RepositoryError(
            "A change note is required because this version's content is locked "
            "or covered by the project's versioning workflow.")
    from .versioning import (copy_case_version,
                             initial_status_for_copied_case_version)
    target = copy_case_version(case, version, actor, note)
    case.status = initial_status_for_copied_case_version(project)
    return target, True


def create_script_link_with_version(project, case, version, data, actor,
                                    change_note=""):
    """Create one link, copying the source version first when VER-02 requires it."""
    values = validate_script_link_payload(project, case, version, data)
    if _duplicate_script_link(version, values) is not None:
        raise RepositoryError("This script link already exists on the version.")
    target, copied = _script_link_edit_target(
        project, case, version, actor, change_note)
    if copied and _duplicate_script_link(target, values) is not None:
        raise RepositoryError("This script link already exists on the version.")
    return _new_script_link_row(project, target, values, actor), target, copied


def create_script_link(project, case, version, data, actor) -> TMCaseScriptLink:
    return create_script_link_with_version(
        project, case, version, data, actor)[0]


def prepare_script_link_replacement(project, case, version, payloads):
    if payloads is None:
        return None
    if not isinstance(payloads, list):
        raise RepositoryError("script_links must be a list")
    prepared = []
    seen = set()
    for item in payloads:
        if not isinstance(item, dict):
            raise RepositoryError("each script link must be an object")
        values = validate_script_link_payload(project, case, version, item)
        # The unique database constraint intentionally excludes automation
        # provenance; the exchange/API replacement set does the same.
        unique_key = (values["connection_id"], values["path"],
                      values["ref_type"], values["ref_value"])
        if unique_key in seen:
            raise RepositoryError("duplicate script links are not allowed")
        seen.add(unique_key)
        prepared.append(values)
    return prepared


def _replacement_is_unchanged(version, prepared):
    current = sorted(_row_key(row) for row in version.script_links)
    desired = sorted(_payload_key(values) for values in prepared)
    return current == desired


def replace_script_links_with_version(project, case, version, payloads, actor,
                                      change_note=""):
    """Atomically replace one version's set, honouring VER-02 copy-on-edit."""
    prepared = prepare_script_link_replacement(
        project, case, version, payloads)
    if prepared is None:
        return list(version.script_links), version, False
    if _replacement_is_unchanged(version, prepared):
        return list(version.script_links), version, False
    target, copied = _script_link_edit_target(
        project, case, version, actor, change_note)
    for row in target.script_links[:]:
        db.session.delete(row)
    db.session.flush()
    rows = [_new_script_link_row(project, target, values, actor)
            for values in prepared]
    return rows, target, copied


def replace_script_links(project, case, version, payloads, actor) -> list:
    """Backward-compatible row-only wrapper used by import/version copy flows."""
    rows, _target, _copied = replace_script_links_with_version(
        project, case, version, payloads, actor)
    return rows


def delete_script_link_with_version(project, case, version, link, actor,
                                    change_note=""):
    """Delete one link, copying first when the source version is locked."""
    target, copied = _script_link_edit_target(
        project, case, version, actor, change_note)
    if copied:
        key = _row_key(link)
        match = next((row for row in target.script_links
                      if _row_key(row) == key), None)
        if match is None:
            raise RepositoryError(
                "The copied version does not contain this script link.")
        link = match
    db.session.delete(link)
    db.session.flush()
    return target, copied


def copy_script_links(source_version, target_version, *,
                      preserve_automation=True, project_id=None,
                      automation_link_map=None) -> None:
    """CTR-04: every new version starts with its source version's links.

    ``automation_link_map`` maps a source TM object-link id to
    ``(target_object_link_id, discovered_item_id)`` when the copy wizard
    explicitly carries that link-layer object. Without an explicit target
    object link, cross-project copies keep the repository/path/ref content
    but do not retain a reference to the source case's automation link.
    """
    automation_link_map = automation_link_map or {}
    for row in source_version.script_links:
        mapped_automation = automation_link_map.get(
            row.automation_link_id, (None, ""))
        automation_id = row.automation_link_id if preserve_automation             else mapped_automation[0]
        discovered_id = row.discovered_item_id if preserve_automation             else mapped_automation[1]
        db.session.add(TMCaseScriptLink(
            project_id=project_id or row.project_id, version=target_version,
            connection_id=row.connection_id, path=row.path,
            ref_type=row.ref_type, ref_value=row.ref_value,
            automation_link_id=automation_id,
            discovered_item_id=discovered_id or "",
            last_check_state=row.last_check_state,
            last_check_message=row.last_check_message,
            last_checked_at=row.last_checked_at,
            created_by=row.created_by, created_at=row.created_at))
    db.session.flush()


def script_link_url(row) -> str:
    try:
        if row.connection is None:
            return ""
        return script_file_url(row.connection, row.path, row.ref_type,
                               row.ref_value)
    except ValueError:
        return ""


def script_link_json(row) -> dict:
    from .api_routes import iso
    connection = row.connection
    return {
        "id": row.id, "project_id": row.project_id,
        "version_id": row.version_id,
        "version": row.version.version if row.version is not None else None,
        "connection_id": row.connection_id,
        "connection_name": connection.name if connection else "",
        "repository_type": connection.repository_type if connection else "",
        "path": row.path, "ref_type": row.ref_type,
        "ref_value": row.ref_value, "url": script_link_url(row),
        "automation_link_id": row.automation_link_id,
        "discovered_item_id": row.discovered_item_id,
        "last_check": {
            "state": row.last_check_state or CHECK_UNKNOWN,
            "message": row.last_check_message,
            "checked_at": iso(row.last_checked_at),
        },
        "created_by": row.created_by, "created_at": iso(row.created_at),
    }


def script_link_display_rows(version) -> list[dict]:
    return [{"link": row, "url": script_link_url(row)}
            for row in sorted(version.script_links,
                              key=lambda item: (item.connection.name if item.connection else "",
                                                item.path, item.ref_value))]


def parse_script_links_cell(text):
    """CSV interchange parser: JSON array in the script_links cell."""
    import json
    raw = (text or "").strip()
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise RepositoryError("script_links must be a JSON array") from exc
    if not isinstance(value, list):
        raise RepositoryError("script_links must be a JSON array")
    return value


def script_links_export_cell(version, project=None) -> str:
    """Serialize links by connection name for project CSV interchange."""
    import json
    rows = []
    for link in (version.script_links if version else []):
        connection = link.connection
        rows.append({"connection": connection.name if connection else "",
                     "path": link.path, "ref_type": link.ref_type,
                     "ref_value": link.ref_value})
    return json.dumps(rows, separators=(",", ":"), sort_keys=True) if rows else ""


def payloads_with_connection_ids(project, rows):
    """Resolve CSV connection names into ids for one project's bound connections."""
    out = []
    for row in rows:
        if not isinstance(row, dict):
            raise RepositoryError("each script link must be an object")
        item = dict(row)
        name = str(item.pop("connection", "") or item.pop("connection_name", "") or "").strip()
        if name and not item.get("connection_id"):
            matches = [c for c in bound_connections(project) if c.name == name]
            if len(matches) != 1:
                raise RepositoryError(
                    f"script-link repository connection '{name}' is not bound exactly once")
            item["connection_id"] = matches[0].id
        out.append(item)
    return out
