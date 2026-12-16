"""Issue tracker administration and execution linking routes (§7.13)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..execution import SecretRef
from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .exec_models import TMExecution, TMResultStatus
from .issue_models import (TRACKER_LINK_ONLY, TRACKER_REST, TRACKER_TYPES,
                           TMIssueLink, TMIssueTrackerConnection,
                           active_connection_for_project)
from .issue_svc import (TrackerConfigError, TrackerSyncError,
                        TrackerUnsupported, adapter_for, build_issue_url,
                        create_remote_issue, issue_context,
                        normalize_external_id, sync_issue_link,
                        issue_execution_plan_visible,
                        validate_http_url, validate_mapping_json,
                        validate_url_pattern)
from .models import TMBuild, TMProject, TMTestCase
from .permissions import can_in_plan
from .plan_routes import _get_plan_or_404
from .routes import _get_project_or_404

ISSUES_LINK_PERMISSION = "issues.link"


def _admin_or_403():
    if not getattr(current_user, "is_admin", False):
        abort(403)


def _secret_names():
    return [row.name for row in SecretRef.query.order_by(SecretRef.name).all()]


def _validate_connection_identity(values, existing, errors):
    """Validate name, type, uniqueness and credential-reference existence."""
    if not values["name"]:
        errors.append("Connection name is required.")
    if values["tracker_type"] not in TRACKER_TYPES:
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
    try:
        values["base_url"] = validate_http_url(values["base_url"],
                                               label="Base URL")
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
    }
    _validate_connection_identity(values, existing, errors)
    _validate_connection_patterns(values, errors)
    return values, errors


def _toggle_issue_tracker_connection():
    connection = db.session.get(
        TMIssueTrackerConnection, request.form.get("connection_id"))
    if connection is None:
        abort(404)
    connection.active = not connection.active
    db.session.commit()
    record_audit(current_user.username, "tm.issue_tracker.toggled",
                 f"{connection.name} -> {'active' if connection.active else 'inactive'}")
    flash(f"Connection {connection.name} "
          f"{'activated' if connection.active else 'deactivated'}.", "info")
    return redirect(url_for("tm.issue_tracker_settings"))


def _save_issue_tracker_connection(action):
    """Create or update a reusable tracker connection from the posted form."""
    existing = None
    if action == "update":
        existing = db.session.get(
            TMIssueTrackerConnection, request.form.get("connection_id"))
        if existing is None:
            abort(404)
    elif action != "create":
        abort(400)
    values, errors = _validate_connection_form(request.form, existing)
    if errors:
        for error in errors:
            flash(error, "error")
    else:
        if existing is None:
            existing = TMIssueTrackerConnection(
                created_by=current_user.username)
            db.session.add(existing)
            audit_event = "tm.issue_tracker.created"
        else:
            audit_event = "tm.issue_tracker.updated"
        for key, value in values.items():
            setattr(existing, key, value)
        db.session.commit()
        record_audit(current_user.username, audit_event, existing.name)
        flash(f"Issue tracker connection {existing.name} saved.", "info")
    return redirect(url_for("tm.issue_tracker_settings"))


@tm_bp.route("/settings/issue-trackers", methods=["GET", "POST"])
@login_required
def issue_tracker_settings():
    """ISS-01 system administration of reusable tracker connections."""
    _admin_or_403()
    if request.method == "POST":
        action = request.form.get("action") or "create"
        if action == "toggle":
            return _toggle_issue_tracker_connection()
        return _save_issue_tracker_connection(action)


    connections = TMIssueTrackerConnection.query.order_by(
        TMIssueTrackerConnection.name).all()
    assignment_counts = {
        row.id: TMProject.query.filter_by(issue_tracker_connection_id=row.id).count()
        for row in connections}
    return render_template(
        "tm/issue_tracker_settings.html", connections=connections,
        secret_names=_secret_names(), assignment_counts=assignment_counts)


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
            flash("Issues can be linked only from Failed or Blocked results (EXE-12).",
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
    return render_template(
        "tm/issue_link.html", project=project, plan=plan, build=build,
        execution=execution, case=case, connection=connection,
        context=context, return_to=_safe_return_to(
            return_to, project.id, plan.id),
        supports_create=adapter_for(connection).supports_create
        and bool(connection.create_url_template))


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
    ok = sync_issue_link(link)
    record_audit(current_user.username, "tm.issue.linked",
                 f"{project.code}/{case.identifier}: {external_id}")
    if ok:
        flash(f"Issue {external_id} linked.", "info")
    else:
        flash(f"Issue {external_id} linked, but tracker synchronisation failed. "
              "The link is stored and can be retried.", "error")
    return redirect(return_to)


def _create_issue_and_link(project, plan, build, execution, case, connection,
                           return_to):
    """Create a remote issue, then store its local execution link."""
    if not adapter_for(connection).supports_create \
            or not connection.create_url_template:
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
    ok = sync_issue_link(link)
    record_audit(current_user.username, "tm.issue.created_linked",
                 f"{project.code}/{case.identifier}: {external_id}")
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
    ok = sync_issue_link(link)
    if ok:
        record_audit(current_user.username, "tm.issue.synced",
                     f"{project.code}: {link.external_id}")
        flash(f"Issue {link.external_id} synchronised.", "info")
    else:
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
    db.session.commit()
    record_audit(current_user.username, "tm.issue.unlinked",
                 f"{project.code}/{case_identifier}: {external_id}")
    flash(f"Issue {external_id} unlinked.", "info")
    return_to = _safe_return_to(request.form.get("return_to", ""), project.id)
    return redirect(return_to)
