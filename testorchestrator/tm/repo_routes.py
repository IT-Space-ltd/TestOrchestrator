"""Code repository connection, project-binding and script-link routes."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..execution import GitBinding, SecretRef
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import TMTestCase
from .permissions import can
from .repo_models import (REPOSITORY_TYPE_LABELS,
                          TMCaseScriptLink, TMRepositoryConnection,
                          TMRepositoryProjectBinding)
from .repo_svc import (RepositoryError, apply_connection_values,
                       automation_choices, bound_connections, check_script_link,
                       create_script_link_with_version, emit_script_link_check,
                       delete_script_link_with_version,
                       script_link_display_rows, test_connection,
                       validate_connection_payload)
from .routes import _get_project_or_404
from .spec_routes import _editable

REPOSITORY_SETTINGS_ENDPOINT = "tm.repository_settings"
REPOSITORY_BINDINGS_ENDPOINT = "tm.repository_project_bindings"
CASE_DETAIL_ENDPOINT = "tm.case_detail"
SCRIPT_LINKS_FRAGMENT = "#script-links"


def _secret_names():
    return [row.name for row in SecretRef.query.order_by(SecretRef.name).all()]


def _form_bool(form, key, default=False):
    if key not in form:
        return default
    return "1" in form.getlist(key) or (form.get(key) or "").lower() in {
        "true", "yes", "on"}


def _connection_form_values(form, existing=None):
    data = {
        "name": form.get("name") or "",
        "repository_type": form.get("repository_type") or "",
        "repository_url": form.get("repository_url") or "",
        "default_ref": form.get("default_ref") or "",
        "credential_ref": form.get("credential_ref") or "",
        "firn_binding_id": form.get("firn_binding_id") or "",
        "file_url_template": form.get("file_url_template") or "",
        "tls_verify": _form_bool(form, "tls_verify"),
        "allow_private_network": _form_bool(form, "allow_private_network"),
        "active": _form_bool(form, "active", existing.active if existing else True),
    }
    return validate_connection_payload(data, existing=existing)


def _flash_repository_error(exc):
    for message in exc.details.get("errors") or [exc.message]:
        flash(message, "error")


def _settings_context():
    assignment_counts = {row.connection_id: row.count for row in db.session.query(
        TMRepositoryProjectBinding.connection_id,
        db.func.count(TMRepositoryProjectBinding.id).label("count"))
        .group_by(TMRepositoryProjectBinding.connection_id)}
    return {
        "connections": TMRepositoryConnection.query.order_by(
            TMRepositoryConnection.name).all(),
        "repository_types": sorted(REPOSITORY_TYPE_LABELS.items()),
        "secret_names": _secret_names(),
        "firn_bindings": GitBinding.query.order_by(GitBinding.name).all(),
        "assignment_counts": assignment_counts,
    }


def _posted_connection(form):
    connection_id = form.get("connection_id")
    if not connection_id:
        return None
    return db.session.get(TMRepositoryConnection, connection_id)


def _repository_connection_snapshot(row) -> dict:
    keys = ("name", "repository_type", "repository_url", "default_ref",
            "credential_ref", "firn_binding_id", "file_url_template",
            "tls_verify", "allow_private_network", "active")
    return {key: getattr(row, key) for key in keys}


def _repository_connection_changes(before, after) -> dict:
    return {key: {"old": before.get(key), "new": after.get(key)}
            for key in sorted(set(before) | set(after))
            if before.get(key) != after.get(key)}


def _require_repository_reason():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        return require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None


def _toggle_repository_connection(existing, reason) -> None:
    before = existing.active
    existing.active = not existing.active
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.repository.connection_toggled",
        f"{existing.name}: {'active' if existing.active else 'inactive'}",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="repository_connection",
        object_id=existing.id, reason=reason,
        changes={"active": {"old": before, "new": existing.active}},
        enforce_reason=True)
    db.session.commit()
    flash("Repository connection state saved.", "info")


def _test_repository_connection(existing) -> None:
    ok, message = test_connection(existing)
    record_audit(current_user.username, "tm.repository.connection_test",
                 f"{existing.name}: {'succeeded' if ok else 'failed'}")
    flash(message, "info" if ok else "error")


def _upsert_repository_connection(form, action, existing, reason) -> None:
    try:
        values = _connection_form_values(form, existing)
    except RepositoryError as exc:
        _flash_repository_error(exc)
        return
    if action == "create":
        row = TMRepositoryConnection(created_by=current_user.username)
        before = _repository_connection_snapshot(row)
        apply_connection_values(row, values)
        db.session.add(row)
        db.session.flush()
        event = "tm.repository.connection_created"
    else:
        row = existing
        before = _repository_connection_snapshot(row)
        apply_connection_values(row, values)
        event = "tm.repository.connection_updated"
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, event, row.name,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="repository_connection",
        object_id=row.id, reason=reason,
        changes=_repository_connection_changes(
            before, _repository_connection_snapshot(row)),
        enforce_reason=True)
    db.session.commit()
    flash(f"Repository connection {row.name} saved.", "info")


def _save_repository_connection(form):
    action = form.get("action")
    existing = _posted_connection(form)
    if action in {"update", "toggle", "test"} and existing is None:
        flash("Choose an existing repository connection.", "error")
        return
    if action in {"create", "update", "toggle"}:
        reason = _require_repository_reason()
        if reason is None:
            return
    else:
        reason = None
    if action == "toggle":
        _toggle_repository_connection(existing, reason)
    elif action == "test":
        _test_repository_connection(existing)
    elif action in {"create", "update"}:
        _upsert_repository_connection(form, action, existing, reason)


@tm_bp.route("/settings/repositories", methods=["GET", "POST"])
@login_required
def repository_settings():
    """CTR-01 administrator management of reusable repository connections."""
    if not can(current_user, None, "connections.define"):
        abort(403)
    if request.method == "POST":
        _save_repository_connection(request.form)
        return redirect(url_for(REPOSITORY_SETTINGS_ENDPOINT))
    return render_template("tm/repository_settings.html", **_settings_context())


def _bind_repository_connection(project, connection) -> None:
    if not connection.active:
        flash("Inactive repository connections cannot be bound.", "error")
        return
    if any(row.id == connection.id for row in bound_connections(project)):
        return
    db.session.add(TMRepositoryProjectBinding(
        project_id=project.id, connection_id=connection.id,
        created_by=current_user.username))
    record_audit(current_user.username, "tm.repository.project_bound",
                 f"{project.code}: {connection.name}")
    flash(f"Repository {connection.name} bound to the project.", "info")


def _unbind_repository_connection(project, form, connection) -> None:
    binding = db.session.get(TMRepositoryProjectBinding,
                             form.get("binding_id") or "")
    if binding is None or binding.project_id != project.id:
        abort(404)
    db.session.delete(binding)
    record_audit(current_user.username, "tm.repository.project_unbound",
                 f"{project.code}: {connection.name}")
    flash(f"Repository {connection.name} unbound. Existing versioned script links are retained as history.", "info")


def _save_project_binding(project, form) -> None:
    if project.is_readonly:
        flash("Closed and archived projects are read-only.", "error")
        return
    action = form.get("action")
    connection = db.session.get(TMRepositoryConnection,
                                form.get("connection_id") or "")
    if connection is None:
        flash("Choose an existing repository connection.", "error")
    elif action == "bind":
        _bind_repository_connection(project, connection)
    elif action == "unbind":
        _unbind_repository_connection(project, form, connection)


def _repository_binding_context(project):
    bindings = TMRepositoryProjectBinding.query.filter_by(
        project_id=project.id).order_by(
        TMRepositoryProjectBinding.created_at).all()
    bound_ids = {row.connection_id for row in bindings}
    all_connections = TMRepositoryConnection.query.order_by(
        TMRepositoryConnection.name).all()
    available = [row for row in all_connections
                 if row.active and row.id not in bound_ids]
    return {
        "project": project, "bindings": bindings, "available": available,
        "total_connection_count": len(all_connections),
        "active_connection_count": sum(
            1 for row in all_connections if row.active),
        "can_define_connections": can(
            current_user, None, "connections.define"),
    }


@tm_bp.route("/projects/<project_id>/repository-connections", methods=["GET", "POST"])
@login_required
def repository_project_bindings(project_id):
    """CTR-02 Manager binding of repository connections to one project."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "connections.bind"):
        abort(403)
    if request.method == "POST":
        _save_project_binding(project, request.form)
        return redirect(url_for(REPOSITORY_BINDINGS_ENDPOINT,
                                project_id=project.id))
    return render_template("tm/repository_bindings.html",
                           **_repository_binding_context(project))


def _case_version_or_404(project, case_id, version_number):
    case = db.session.get(TMTestCase, case_id or "")
    if case is None or case.project_id != project.id:
        abort(404)
    version = case.version_row(version_number)
    if version is None:
        abort(404)
    return case, version


def _script_link_or_404(version, link_id):
    row = db.session.get(TMCaseScriptLink, link_id or "")
    if row is None or row.version_id != version.id:
        abort(404)
    return row


@tm_bp.route("/projects/<project_id>/cases/<case_id>/versions/<int:version_number>/script-links",
             methods=["POST"])
@login_required
def case_script_link_create(project_id, case_id, version_number):
    """CTR-03 add one repository script link to an exact case version."""
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    case, version = _case_version_or_404(project, case_id, version_number)
    try:
        row, target, copied = create_script_link_with_version(
            project, case, version, request.form, current_user.username,
            request.form.get("change_note") or "")
        record_audit(current_user.username, "tm.repository.script_link_created",
                     f"{case.identifier} v{target.version}: {row.path}@{row.ref_value}")
    except RepositoryError as exc:
        db.session.rollback()
        flash(exc.message, "error")
    else:
        flash("Script link added" +
              (f" on new version {target.version}." if copied else "."), "info")
    return redirect(url_for(CASE_DETAIL_ENDPOINT, project_id=project.id,
                            case_id=case.id) + SCRIPT_LINKS_FRAGMENT)


@tm_bp.route("/projects/<project_id>/cases/<case_id>/versions/<int:version_number>/script-links/<link_id>/delete",
             methods=["POST"])
@login_required
def case_script_link_delete(project_id, case_id, version_number, link_id):
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    case, version = _case_version_or_404(project, case_id, version_number)
    row = _script_link_or_404(version, link_id)
    detail = f"{case.identifier} v{version.version}: {row.path}@{row.ref_value}"
    try:
        target, copied = delete_script_link_with_version(
            project, case, version, row, current_user.username,
            request.form.get("change_note") or "")
        record_audit(current_user.username, "tm.repository.script_link_deleted", detail)
    except RepositoryError as exc:
        db.session.rollback()
        flash(exc.message, "error")
    else:
        flash("Script link removed" +
              (f" on new version {target.version}." if copied else " from this version."),
              "info")
    return redirect(url_for(CASE_DETAIL_ENDPOINT, project_id=project.id,
                            case_id=case.id) + SCRIPT_LINKS_FRAGMENT)


@tm_bp.route("/projects/<project_id>/cases/<case_id>/versions/<int:version_number>/script-links/<link_id>/check",
             methods=["POST"])
@login_required
def case_script_link_check(project_id, case_id, version_number, link_id):
    """CTR-03 optional bounded existence check with CTR-06 target rules."""
    project = _get_project_or_404(project_id)
    if not _editable(project):
        abort(403)
    case, version = _case_version_or_404(project, case_id, version_number)
    row = _script_link_or_404(version, link_id)
    state, message = check_script_link(row)
    record_audit(current_user.username, "tm.repository.script_link_checked",
                 f"{case.identifier} v{version.version}: {row.path} -> {state}")
    emit_script_link_check(row, state)
    flash(f"Script existence check: {message}", "info" if state == "present" else "warning")
    return redirect(url_for(CASE_DETAIL_ENDPOINT, project_id=project.id,
                            case_id=case.id) + SCRIPT_LINKS_FRAGMENT)


def script_link_context(project, case, version):
    """Case-detail template context, kept small and query-local."""
    return {
        "script_link_rows": script_link_display_rows(version) if version else [],
        "repository_connections": bound_connections(project),
        "automation_script_choices": automation_choices(project, case),
    }
