"""Issue tracker administration and execution linking routes (§7.13)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..execution import SecretRef
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .exec_models import TMExecution, TMResultStatus
from .issue_models import (TRACKER_BUGZILLA, TRACKER_GITHUB, TRACKER_GITLAB,
                           TRACKER_JIRA_CLOUD, TRACKER_JIRA_DC,
                           TRACKER_LINK_ONLY, TRACKER_MANTIS,
                           TRACKER_REDMINE, TRACKER_REST, TRACKER_TYPES,
                           TRACKER_YOUTRACK, TMIssueLink,
                           TMIssueTrackerConnection,
                           TMIssueTrackerProjectMapping,
                           TRACKER_TYPE_LABELS,
                           active_connection_for_project)
from .issue_svc import (TrackerConfigError, TrackerSyncError,
                        TrackerUnsupported, adapter_capabilities,
                        adapter_for, build_issue_url,
                        create_remote_issue, issue_context,
                        issue_execution_plan_visible,
                        issue_mapping_for_project,
                        issue_sync_cache_seconds,
                        list_tracker_issue_types, list_tracker_projects,
                        extension_tracker_types, normalize_external_id,
                        sync_issue_link, tracker_type_choices,
                        test_tracker_connection, test_tracker_mapping,
                        validate_http_url, validate_mapping_json,
                        validate_url_pattern,
                        ISSUE_TRACKER_LOG_COMPONENT)
from .issue_adapter_base import assert_url_target_allowed
from .models import TMBuild, TMProject, TMTestCase, tm_set_setting, tm_setting
from .permissions import can, can_in_plan
from .plan_routes import _get_plan_or_404
from .routes import _get_project_or_404

ISSUES_LINK_PERMISSION = "issues.link"
ISSUE_TRACKER_SETTINGS_ENDPOINT = "tm.issue_tracker_settings"


def _emit_issue_sync_outcome(link, ok):
    from ..logs import emit
    if ok:
        if not link.sync_attempts:
            return
        message = (f"Issue sync retry succeeded for {link.external_id} "
                   f"after {link.sync_attempts} attempts"
                   if link.sync_attempts > 1 else
                   f"Issue sync succeeded for {link.external_id}")
        severity = "info"
    else:
        message = f"Issue sync failed for {link.external_id}: {link.sync_error}"
        severity = "warning"
    emit(ISSUE_TRACKER_LOG_COMPONENT, message, severity=severity,
         category="system", project_id=link.project_id,
         execution_id=link.execution_id)
NATIVE_TRACKER_TYPES = {
    TRACKER_JIRA_CLOUD, TRACKER_JIRA_DC, TRACKER_GITHUB, TRACKER_GITLAB,
    TRACKER_REDMINE, TRACKER_MANTIS, TRACKER_BUGZILLA, TRACKER_YOUTRACK,
}


def _extension_tracker_type(tracker_type):
    return extension_tracker_types().get(tracker_type)


def _tracker_type_valid(tracker_type) -> bool:
    return (tracker_type in TRACKER_TYPES or
            _extension_tracker_type(tracker_type) is not None)


def _native_tracker_type(tracker_type) -> bool:
    """Whether the type uses the per-project remote mapping screen."""
    if tracker_type in NATIVE_TRACKER_TYPES:
        return True
    row = _extension_tracker_type(tracker_type)
    if row is None:
        return False
    return bool(getattr(row["adapter_class"], "uses_project_mapping", True))


class _URLTargetProbe:
    def __init__(self, allow_private_network=False):
        self.allow_private_network = allow_private_network
        self.tls_verify = True


def _admin_or_403():
    if not getattr(current_user, "is_admin", False):
        abort(403)


def _secret_names():
    return [row.name for row in SecretRef.query.order_by(SecretRef.name).all()]


def _validate_connection_identity(values, existing, errors):
    """Validate name, type, uniqueness and credential-reference existence."""
    if not values["name"]:
        errors.append("Connection name is required.")
    if not _tracker_type_valid(values["tracker_type"]):
        errors.append("Choose a supported tracker type.")
    query = TMIssueTrackerConnection.query.filter_by(name=values["name"])
    if existing is not None:
        query = query.filter(TMIssueTrackerConnection.id != existing.id)
    if values["name"] and query.first() is not None:
        errors.append("An issue tracker connection with this name already exists.")
    if values["credential_ref"] and SecretRef.query.filter_by(
            name=values["credential_ref"]).first() is None:
        errors.append("Credential reference must name an existing credential — "
                      "store the value under System → Credentials first.")


def _validate_connection_patterns(values, errors):
    """Validate HTTP endpoint and tracker URL-template consistency."""
    base_url_valid = False
    try:
        values["base_url"] = validate_http_url(values["base_url"],
                                               label="Base URL")
        base_url_valid = True
    except TrackerConfigError as exc:
        errors.append(str(exc))
    try:
        values["issue_url_template"] = validate_url_pattern(
            values["issue_url_template"], label="Issue URL pattern",
            require_issue_id=values["tracker_type"] == TRACKER_LINK_ONLY,
            allow_blank=values["tracker_type"] != TRACKER_LINK_ONLY)
        values["lookup_url_template"] = validate_url_pattern(
            values["lookup_url_template"], label="Lookup URL pattern",
            require_issue_id=bool(values["lookup_url_template"]))
        values["create_url_template"] = validate_url_pattern(
            values["create_url_template"], label="Create URL pattern")
        values["field_mapping_json"] = validate_mapping_json(
            values["field_mapping_json"])
    except TrackerConfigError as exc:
        errors.append(str(exc))
    if values["tracker_type"] == TRACKER_REST:
        if not values["lookup_url_template"]:
            errors.append("REST connections need a lookup URL pattern containing {issue_id}.")
    if base_url_valid and not values["allow_private_network"]:
        try:
            assert_url_target_allowed(
                _URLTargetProbe(False), values["base_url"])
        except TrackerConfigError as exc:
            errors.append(str(exc))


def _validate_connection_form(form, existing=None) -> tuple[dict, list[str]]:
    """Validate non-secret connection settings. Credential values are never
    accepted here — only the name of an existing credential-store entry."""
    errors = []
    values = {
        "name": (form.get("name") or "").strip()[:128],
        "tracker_type": (form.get("tracker_type") or "").strip(),
        "base_url": (form.get("base_url") or "").strip()[:1024],
        "credential_ref": (form.get("credential_ref") or "").strip()[:128],
        "issue_url_template": (form.get("issue_url_template") or "").strip()[:1024],
        "lookup_url_template": (form.get("lookup_url_template") or "").strip()[:1024],
        "create_url_template": (form.get("create_url_template") or "").strip()[:1024],
        "field_mapping_json": (form.get("field_mapping_json") or "").strip(),
        "tls_verify": form.get("tls_verify", "1") == "1",
        "allow_private_network": form.get("allow_private_network") == "1",
    }
    _validate_connection_identity(values, existing, errors)
    _validate_connection_patterns(values, errors)
    return values, errors


def _toggle_issue_tracker_connection():
    connection = db.session.get(
        TMIssueTrackerConnection, request.form.get("connection_id"))
    if connection is None:
        abort(404)
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))
    before = connection.active
    connection.active = not connection.active
    write_audit_record(
        current_user.username, "tm.issue_tracker.toggled",
        f"{connection.name} -> {'active' if connection.active else 'inactive'}",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="issue_tracker_connection",
        object_id=connection.id, reason=reason,
        changes={"active": {"old": before, "new": connection.active}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Connection {connection.name} "
          f"{'activated' if connection.active else 'deactivated'}.", "info")
    return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))


def _test_issue_tracker_connection():
    connection = db.session.get(
        TMIssueTrackerConnection, request.form.get("connection_id"))
    if connection is None:
        abort(404)
    try:
        result = test_tracker_connection(connection)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        flash(f"Connection test failed: {exc}", "error")
    else:
        flash(result.get("message") or "Connection test succeeded.", "info")
    return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))


def _save_issue_sync_settings():
    try:
        seconds = int(request.form.get("sync_cache_seconds") or "300")
    except ValueError:
        seconds = 0
    if not 30 <= seconds <= 86400:
        flash("Lookup cache must be between 30 and 86400 seconds.", "error")
    else:
        from ..audit_foundation import (AuditReasonRequired,
                                        require_submitted_reason,
                                        write_audit_record)
        try:
            reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))
        before = tm_setting("issue.sync_cache_seconds", "300")
        tm_set_setting("issue.sync_cache_seconds", str(seconds))
        write_audit_record(
            current_user.username, "tm.issue_tracker.sync_settings",
            f"lookup cache -> {seconds} seconds",
            event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="settings",
            object_id="tm.issue_tracker.sync", reason=reason,
            changes={"sync_cache_seconds": {"old": before, "new": str(seconds)}},
            enforce_reason=True)
        db.session.commit()
        flash("Issue tracker synchronisation settings saved.", "info")
    return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))


def _issue_connection_action_row(action):
    if action == "create":
        return None
    if action != "update":
        abort(400)
    row = db.session.get(
        TMIssueTrackerConnection, request.form.get("connection_id"))
    if row is None:
        abort(404)
    return row


def _issue_connection_reason():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        return require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None


def _persist_issue_tracker_connection(existing, values, reason):
    from ..audit_foundation import write_audit_record
    before = {}
    if existing is None:
        existing = TMIssueTrackerConnection(
            created_by=current_user.username)
        db.session.add(existing)
        audit_event = "tm.issue_tracker.created"
    else:
        before = {key: getattr(existing, key) for key in values}
        audit_event = "tm.issue_tracker.updated"
    for key, value in values.items():
        setattr(existing, key, value)
    db.session.flush()
    write_audit_record(
        current_user.username, audit_event, existing.name,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="issue_tracker_connection", object_id=existing.id or "",
        reason=reason,
        changes={key: {"old": before.get(key), "new": value}
                 for key, value in values.items()},
        enforce_reason=True)
    db.session.commit()
    flash(f"Issue tracker connection {existing.name} saved.", "info")


def _save_issue_tracker_connection(action):
    """Create or update a reusable tracker connection from the posted form."""
    existing = _issue_connection_action_row(action)
    values, errors = _validate_connection_form(request.form, existing)
    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))
    reason = _issue_connection_reason()
    if reason is not None:
        _persist_issue_tracker_connection(existing, values, reason)
    return redirect(url_for(ISSUE_TRACKER_SETTINGS_ENDPOINT))


@tm_bp.route("/settings/issue-trackers", methods=["GET", "POST"])
@login_required
def issue_tracker_settings():
    """ISS-01 system administration of reusable tracker connections."""
    _admin_or_403()
    if request.method == "POST":
        action = request.form.get("action") or "create"
        if action == "toggle":
            return _toggle_issue_tracker_connection()
        if action == "test":
            return _test_issue_tracker_connection()
        if action == "sync_settings":
            return _save_issue_sync_settings()
        return _save_issue_tracker_connection(action)


    connections = TMIssueTrackerConnection.query.order_by(
        TMIssueTrackerConnection.name).all()
    assignment_counts = {
        row.id: TMProject.query.filter_by(issue_tracker_connection_id=row.id).count()
        for row in connections}
    return render_template(
        "tm/issue_tracker_settings.html", connections=connections,
        secret_names=_secret_names(), assignment_counts=assignment_counts,
        capabilities={row.id: adapter_capabilities(row) for row in connections},
        tracker_types=tracker_type_choices(),
        sync_cache_seconds=issue_sync_cache_seconds())


def _safe_return_to(value: str, project_id: str, plan_id: str = "") -> str:
    """Only same-application TM paths may be used as post-action targets."""
    value = (value or "").strip()
    if value.startswith("/tm/") and not value.startswith("//") \
            and "\r" not in value and "\n" not in value:
        return value[:1024]
    if plan_id:
        return url_for("tm.execute_view", project_id=project_id,
                       plan_id=plan_id)
    return url_for("tm.project_detail", project_id=project_id)


def _enforce_execution_issue_visibility(project, execution):
    """ACC-30/31/32 parity with the execution screen for one execution."""
    plan = issue_execution_plan_visible(current_user, project, execution)
    if plan is None:
        abort(404)
    return plan


def _active_issue_connections():
    return TMIssueTrackerConnection.query.filter_by(active=True).order_by(
        TMIssueTrackerConnection.name).all()


def _mapping_project_context(project_id, write=False):
    project = _get_project_or_404(project_id)
    if not project.opt_issue_tracker:
        abort(404)
    if not can(current_user, project, "connections.bind"):
        abort(403)
    if write and project.is_readonly:
        flash("Closed and archived projects are read-only.", "error")
        return None
    return project


def _posted_mapping_connection(project):
    connection_id = (request.form.get("connection_id") or
                     project.issue_tracker_connection_id or "").strip()
    connection = db.session.get(TMIssueTrackerConnection, connection_id)
    if connection is None or not connection.active:
        raise TrackerConfigError("Choose an active issue tracker connection.")
    return connection


def _posted_mapping_values():
    return {
        "tracker_project": (request.form.get("tracker_project") or "").strip()[:255],
        "issue_type": (request.form.get("issue_type") or "").strip()[:128],
        "field_mapping_json": validate_mapping_json(
            request.form.get("field_mapping_json") or ""),
    }


def _native_mapping_probe(project, connection, values):
    return TMIssueTrackerProjectMapping(
        project_id=project.id, connection_id=connection.id,
        tracker_project=values["tracker_project"],
        issue_type=values["issue_type"],
        field_mapping_json=values["field_mapping_json"],
        created_by=current_user.username)


def _validate_mapping_post(project, require_project=True):
    try:
        connection = _posted_mapping_connection(project)
        values = _posted_mapping_values()
    except TrackerConfigError as exc:
        flash(str(exc), "error")
        return None, None, None
    if (require_project and _native_tracker_type(connection.tracker_type)
            and not values["tracker_project"]):
        flash("Native tracker mappings require the remote tracker project/key.",
              "error")
        return connection, values, None
    return connection, values, connection


def _render_mapping_page(project, connection=None, mapping=None, probe=None,
                         tracker_projects=(), tracker_issue_types=()):
    mapping_or_probe = probe if probe is not None else mapping
    if connection is None:
        connection = active_connection_for_project(project)
    return render_template(
        "tm/issue_tracker_mapping.html", project=project,
        connection=connection, mapping=mapping_or_probe,
        connections=_active_issue_connections(),
        total_connection_count=TMIssueTrackerConnection.query.count(),
        can_define_connections=can(
            current_user, None, "connections.define"),
        capabilities=adapter_capabilities(connection) if connection else [],
        native_type=bool(connection and
                         _native_tracker_type(connection.tracker_type)),
        tracker_projects=tracker_projects,
        tracker_issue_types=tracker_issue_types)


def _load_mapping_choices(connection, values):
    """Load remote project/type choices for the mapping form (ITG-02/04).

    Choices are loaded only on explicit request so rendering the mapping form
    never depends on tracker availability.
    """
    projects, issue_types = [], []
    capabilities = adapter_capabilities(connection)
    keys = {row["key"] for row in capabilities if row.get("supported")}
    try:
        if "list_projects" in keys:
            projects = list_tracker_projects(connection)
        if "list_issue_types" in keys:
            issue_types = list_tracker_issue_types(
                connection, values.get("tracker_project") or "")
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        flash(f"Could not load tracker choices: {exc}", "error")
    return projects, issue_types


def _run_mapping_test(project, connection, values):
    probe = _native_mapping_probe(project, connection, values)
    try:
        result = test_tracker_mapping(connection, probe)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        flash(f"Tracker mapping test failed: {exc}", "error")
        return None
    flash(result.get("message") or "Tracker mapping test succeeded.", "info")
    return result


def _save_project_mapping(project, connection, values):
    native_type = _native_tracker_type(connection.tracker_type)
    connection_id = connection.id
    connection_name = connection.name
    project_id = project.id
    project_code = project.code
    before_conn = project.issue_tracker_connection_id or "none"
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return False
    if native_type and _run_mapping_test(project, connection, values) is None:
        flash("The mapping was not saved because the test call failed.", "error")
        return False
    mapping = TMIssueTrackerProjectMapping.query.filter_by(
        project_id=project_id).first()
    if mapping is None:
        mapping = TMIssueTrackerProjectMapping(
            project_id=project_id, connection_id=connection_id,
            tracker_project=values["tracker_project"],
            issue_type=values["issue_type"],
            field_mapping_json=values["field_mapping_json"],
            created_by=current_user.username)
        db.session.add(mapping)
    else:
        mapping.connection_id = connection_id
        mapping.tracker_project = values["tracker_project"]
        mapping.issue_type = values["issue_type"]
        mapping.field_mapping_json = values["field_mapping_json"]
    project.issue_tracker_connection_id = connection_id
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.issue_tracker.project_mapping",
        f"{project_code}: connection {before_conn or 'none'} -> {connection_name}; "
        "remote project set",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="project_configuration",
        object_id=project_id, project_id=project_id, reason=reason,
        changes={"issue_tracker_connection": {
            "old": before_conn or "none", "new": connection_name}},
        enforce_reason=True)
    db.session.commit()
    flash("Issue tracker project mapping saved after a successful test call."
          if native_type else
          "Issue tracker connection binding saved.", "info")
    return True


def _test_mapping_action(project, connection, values):
    if _native_tracker_type(connection.tracker_type):
        _run_mapping_test(project, connection, values)
    else:
        flash("This adapter has no per-project native mapping test; "
              "it degrades to its configured link/REST behaviour.",
              "info")


def _mapping_choices_response(project, connection, values):
    projects, issue_types = _load_mapping_choices(connection, values)
    probe = _native_mapping_probe(project, connection, values)
    return _render_mapping_page(
        project, connection=connection, probe=probe,
        tracker_projects=projects, tracker_issue_types=issue_types)


def _handle_mapping_post(project):
    action = request.form.get("action") or "save"
    connection, values, valid = _validate_mapping_post(
        project, require_project=action != "choices")
    if valid is None:
        return redirect(url_for("tm.issue_tracker_project_mapping",
                                project_id=project.id))
    if action == "choices":
        return _mapping_choices_response(project, connection, values)
    if action == "test":
        _test_mapping_action(project, connection, values)
    elif action == "save":
        _save_project_mapping(project, connection, values)
    else:
        abort(400)
    return redirect(url_for("tm.issue_tracker_project_mapping",
                            project_id=project.id))


@tm_bp.route("/projects/<project_id>/issue-tracker/mapping", methods=["GET", "POST"])
@login_required
def issue_tracker_project_mapping(project_id):
    """ITG-04 per-project remote project/type/field mapping.

    Native mappings are never saved before their adapter test call succeeds;
    link-only/generic connections keep their connection-level behaviour and
    therefore have no native remote-project mapping requirement.
    """
    project = _mapping_project_context(project_id, write=request.method == "POST")
    if project is None:
        return redirect(url_for("tm.project_settings", project_id=project_id))
    if request.method == "POST":
        return _handle_mapping_post(project)
    connection = active_connection_for_project(project)
    mapping = issue_mapping_for_project(project, connection)
    return _render_mapping_page(project, connection=connection, mapping=mapping)


def _execution_issue_context(project_id, execution_id, *, write=False):
    project = _get_project_or_404(project_id)
    if not project.opt_issue_tracker:
        abort(404)  # OPT-03: the area does not exist while the option is off
    execution = db.session.get(TMExecution, execution_id)
    if execution is None:
        abort(404)
    plan = _get_plan_or_404(project, execution.plan_id)
    case = db.session.get(TMTestCase, execution.case_id)
    build = db.session.get(TMBuild, execution.build_id)
    if case is None or case.project_id != project.id or build is None \
            or build.plan_id != plan.id:
        abort(404)
    _enforce_execution_issue_visibility(project, execution)
    if execution.status not in (TMResultStatus.FAILED, TMResultStatus.BLOCKED):
        if write:
            flash("Issues can be linked only from Failed or Blocked results.",
                  "error")
            return None
        abort(404)
    if write:
        if project.is_readonly:
            flash("Closed and archived projects are read-only.", "error")
            return None
        if not can_in_plan(current_user, project, plan, ISSUES_LINK_PERMISSION):
            abort(403)
    connection = active_connection_for_project(project)
    if connection is None:
        if write:
            flash("This project has no active issue tracker connection assigned.",
                  "error")
            return None
        abort(404)
    return project, plan, build, execution, case, connection


def _render_issue_form(project, plan, build, execution, case, connection,
                       *, return_to="", summary="", description=""):
    context = issue_context(project, plan, build, execution, case,
                            summary=summary, description=description)
    adapter = adapter_for(connection)
    mapping = issue_mapping_for_project(project, connection)
    return render_template(
        "tm/issue_link.html", project=project, plan=plan, build=build,
        execution=execution, case=case, connection=connection,
        context=context, return_to=_safe_return_to(
            return_to, project.id, plan.id),
        supports_create=adapter.create_configured(connection, project),
        capabilities=adapter_capabilities(connection),
        issue_mapping=mapping)


def _link_existing_issue(project, plan, build, execution, case, connection,
                         return_to):
    """Link an already existing tracker issue to one execution."""
    try:
        external_id = normalize_external_id(request.form.get("external_id"))
    except ValueError as exc:
        flash(str(exc), "error")
        return _render_issue_form(project, plan, build, execution, case,
                                  connection, return_to=return_to)
    duplicate = TMIssueLink.query.filter_by(
        execution_id=execution.id, connection_id=connection.id,
        external_id=external_id).first()
    if duplicate is not None:
        flash(f"Issue {external_id} is already linked to this execution.",
              "error")
        return redirect(return_to)
    try:
        url = build_issue_url(connection, external_id)
    except (TrackerConfigError, ValueError):
        url = ""
    link = TMIssueLink(
        project_id=project.id, connection_id=connection.id,
        execution_id=execution.id, case_id=case.id,
        external_id=external_id, url=url,
        summary=(request.form.get("summary") or "").strip()[:512],
        created_by=current_user.username)
    db.session.add(link)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        flash(f"Issue {external_id} is already linked to this execution.",
              "error")
        return redirect(return_to)
    ok = sync_issue_link(link, commit=False)
    record_audit(current_user.username, "tm.issue.linked",
                 f"{project.code}/{case.identifier}: {external_id}")
    _emit_issue_sync_outcome(link, ok)
    if ok:
        flash(f"Issue {external_id} linked.", "info")
    else:
        flash(f"Issue {external_id} linked, but tracker synchronisation failed. "
              "The link is stored and can be retried.", "error")
    return redirect(return_to)


def _create_issue_and_link(project, plan, build, execution, case, connection,
                           return_to):
    """Create a remote issue, then store its local execution link."""
    if not adapter_for(connection).create_configured(connection, project):
        flash("This tracker connection does not support creating issues.",
              "error")
        return _render_issue_form(project, plan, build, execution, case,
                                  connection, return_to=return_to)
    summary = (request.form.get("summary") or "").strip()[:512]
    description = (request.form.get("description") or "").strip()[:8000]
    if not summary:
        flash("A summary is required to create an issue.", "error")
        return _render_issue_form(project, plan, build, execution, case,
                                  connection, return_to=return_to,
                                  summary=summary, description=description)
    context = issue_context(project, plan, build, execution, case,
                            summary=summary, description=description)
    try:
        created = create_remote_issue(connection, context)
    except (TrackerSyncError, TrackerConfigError, TrackerUnsupported) as exc:
        flash(f"The tracker did not create the issue: {exc}. "
              "The execution result is unaffected; no local link was stored.",
              "error")
        return _render_issue_form(project, plan, build, execution, case,
                                  connection, return_to=return_to,
                                  summary=summary, description=description)
    external_id = created["external_id"]
    duplicate = TMIssueLink.query.filter_by(
        execution_id=execution.id, connection_id=connection.id,
        external_id=external_id).first()
    if duplicate is not None:
        flash(f"The tracker created {external_id}, and it is already linked "
              "to this execution.", "info")
        return redirect(return_to)
    link = TMIssueLink(
        project_id=project.id, connection_id=connection.id,
        execution_id=execution.id, case_id=case.id,
        external_id=external_id, url=created.get("url", ""),
        summary=(created.get("summary") or summary)[:512],
        status=(created.get("status") or "")[:128],
        created_by=current_user.username)
    db.session.add(link)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        flash(f"The tracker created {external_id}, and it is already linked "
              "to this execution.", "info")
        return redirect(return_to)
    ok = sync_issue_link(link, commit=False)
    record_audit(current_user.username, "tm.issue.created_linked",
                 f"{project.code}/{case.identifier}: {external_id}")
    _emit_issue_sync_outcome(link, ok)
    if ok:
        flash(f"Issue {external_id} created and linked.", "info")
    else:
        flash(f"Issue {external_id} created and linked, but follow-up "
              "synchronisation failed.", "error")
    return redirect(return_to)


@tm_bp.route("/projects/<project_id>/executions/<execution_id>/issues",
             methods=["GET", "POST"])
@login_required
def execution_issues(project_id, execution_id):
    """ISS-03/EXE-12: link an existing tracker issue or create one from a
    failed/blocked execution. Result recording itself is never in the
    outbound-call path; failures are warnings on the stored link."""
    found = _execution_issue_context(project_id, execution_id, write=True)
    if found is None:
        return redirect(url_for("tm.project_detail", project_id=project_id))
    project, plan, build, execution, case, connection = found
    return_to = _safe_return_to(
        request.values.get("return_to", ""), project.id, plan.id)

    if request.method == "GET":
        return _render_issue_form(project, plan, build, execution, case,
                                  connection, return_to=return_to)

    action = request.form.get("action") or "link"
    if action == "link":
        return _link_existing_issue(project, plan, build, execution, case,
                                    connection, return_to)
    if action != "create":
        abort(400)
    return _create_issue_and_link(project, plan, build, execution, case,
                                  connection, return_to)


def _issue_link_or_404(project, link_id):
    link = db.session.get(TMIssueLink, link_id)
    if link is None or link.project_id != project.id:
        abort(404)
    return link


@tm_bp.route("/projects/<project_id>/issues/<link_id>/retry", methods=["POST"])
@login_required
def issue_link_retry(project_id, link_id):
    """ISS-06 explicit retry after a tracker outage."""
    project = _get_project_or_404(project_id)
    if not project.opt_issue_tracker:
        abort(404)
    link = _issue_link_or_404(project, link_id)
    execution = db.session.get(TMExecution, link.execution_id)
    if execution is None:
        abort(404)
    plan = _enforce_execution_issue_visibility(project, execution)
    if project.is_readonly or not can_in_plan(
            current_user, project, plan, ISSUES_LINK_PERMISSION):
        abort(403)
    ok = sync_issue_link(link, commit=False)
    if ok:
        record_audit(current_user.username, "tm.issue.synced",
                     f"{project.code}: {link.external_id}")
        _emit_issue_sync_outcome(link, ok)
        flash(f"Issue {link.external_id} synchronised.", "info")
    else:
        record_audit(current_user.username, "tm.issue.synced",
                     f"{project.code}: {link.external_id}: {link.sync_error}",
                     outcome="failed")
        _emit_issue_sync_outcome(link, ok)
        flash(f"Issue {link.external_id} is still unavailable: {link.sync_error}",
              "error")
    return_to = _safe_return_to(request.form.get("return_to", ""), project.id)
    return redirect(return_to)


@tm_bp.route("/projects/<project_id>/issues/<link_id>/unlink", methods=["POST"])
@login_required
def issue_link_unlink(project_id, link_id):
    """Remove the local association only; the external tracker issue is never
    deleted or mutated by this action."""
    project = _get_project_or_404(project_id)
    if not project.opt_issue_tracker:
        abort(404)
    link = _issue_link_or_404(project, link_id)
    execution = db.session.get(TMExecution, link.execution_id)
    if execution is None:
        abort(404)
    plan = _enforce_execution_issue_visibility(project, execution)
    if project.is_readonly or not can_in_plan(
            current_user, project, plan, ISSUES_LINK_PERMISSION):
        abort(403)
    external_id = link.external_id
    case_identifier = link.case.identifier if link.case else ""
    db.session.delete(link)
    record_audit(current_user.username, "tm.issue.unlinked",
                 f"{project.code}/{case_identifier}: {external_id}")
    flash(f"Issue {external_id} unlinked.", "info")
    return_to = _safe_return_to(request.form.get("return_to", ""), project.id)
    return redirect(return_to)
