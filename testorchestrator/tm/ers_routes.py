"""External requirement source administration, binding and sync routes."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from ..execution import SecretRef
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .ers_models import (RUN_FAILED, RUN_PREVIEW,
                         SOURCE_TYPE_LABELS, SOURCE_TYPES,
                         TMRequirementSourceBinding,
                         TMRequirementSourceConnection,
                         TMRequirementSyncRun)
from .ers_svc import (READONLY_PROJECT_MESSAGE, RequirementSourceError,
                      apply_connection_values, apply_sync_run, connection_shape,
                      create_sync_preview,
                      reset_binding_previews_for_source_change, schedule_next,
                      requirement_source_type_choices, sync_preview_stale,
                      test_source_connection, validate_binding_values,
                      validate_connection_payload)
from .issue_adapter_base import TrackerConfigError, TrackerSyncError
from .models import TMRequirementSpecification
from .permissions import can
from .req_routes import _get_req_project_or_404

REQUIREMENT_SOURCE_SETTINGS_ENDPOINT = "tm.requirement_source_settings"
REQUIREMENT_SOURCE_BINDINGS_ENDPOINT = "tm.requirement_source_bindings"
REQUIREMENT_SOURCE_RUN_ENDPOINT = "tm.requirement_source_run"
CONNECTIONS_BIND_PERMISSION = "connections.bind"


def _connection_define_or_403():
    if not can(current_user, None, "connections.define"):
        abort(403)


def _secret_names():
    return [row.name for row in SecretRef.query.order_by(SecretRef.name).all()]


def _posted_connection():
    return db.session.get(TMRequirementSourceConnection,
                          request.form.get("connection_id") or "")


def _form_connection_payload(existing=None):
    raw = {
        "name": request.form.get("name") or "",
        "source_type": request.form.get("source_type") or "",
        "base_url": request.form.get("base_url") or "",
        "credential_ref": request.form.get("credential_ref") or "",
        "list_url_template": request.form.get("list_url_template") or "",
        "field_mapping_json": request.form.get("field_mapping_json") or "{}",
        "tls_verify": request.form.get("tls_verify") == "1",
        "allow_private_network": request.form.get("allow_private_network") == "1",
        "active": request.form.get("active") == "1",
    }
    return validate_connection_payload(raw, existing=existing)


def _connection_snapshot(row):
    keys = ("name", "source_type", "base_url", "credential_ref",
            "list_url_template", "field_mapping_json", "tls_verify",
            "allow_private_network", "active")
    return {key: getattr(row, key) for key in keys}


def _require_connection_reason():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        return require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None


def _connection_changes(before, after):
    return {key: {"old": before.get(key), "new": after.get(key)}
            for key in sorted(set(before) | set(after))
            if before.get(key) != after.get(key)}


def _toggle_connection(existing, reason):
    before = existing.active
    existing.active = not existing.active
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username,
        "tm.requirement_source.connection_toggled",
        f"{existing.name}: {before} -> {existing.active}",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="requirement_source_connection",
        object_id=existing.id, reason=reason,
        changes={"active": {"old": before, "new": existing.active}},
        enforce_reason=True)
    db.session.commit()
    state = "activated" if existing.active else "deactivated"
    flash(f"Requirement source {existing.name} {state}.", "info")


def _test_connection(existing):
    try:
        result = test_source_connection(existing)
        flash(result.get("message") or "Connection test succeeded.", "info")
    except (TrackerConfigError, TrackerSyncError) as exc:
        flash(f"Connection test failed: {exc}", "error")


def _posted_connection_values(existing):
    try:
        return _form_connection_payload(existing)
    except RequirementSourceError as exc:
        flash(exc.message, "error")
        return None


def _persist_connection(action, existing, values, reason):
    preview_resets = 0
    if action == "create":
        row = TMRequirementSourceConnection(created_by=current_user.username)
        before = _connection_snapshot(row)
        apply_connection_values(row, values)
        db.session.add(row)
        db.session.flush()
        event = "tm.requirement_source.connection_created"
    elif action == "update":
        row = existing
        before = _connection_snapshot(row)
        before_shape = connection_shape(row)
        apply_connection_values(row, values)
        preview_resets = reset_binding_previews_for_source_change(row, before_shape)
        event = "tm.requirement_source.connection_updated"
    else:
        return
    detail = row.name
    if preview_resets:
        detail += f"; source shape changed, {preview_resets} binding(s) require preview"
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, event, detail,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="requirement_source_connection", object_id=row.id,
        reason=reason,
        changes=_connection_changes(before, _connection_snapshot(row)),
        enforce_reason=True)
    db.session.commit()
    flash(f"Requirement source connection {row.name} saved.", "info")


def _save_connection(action):
    existing = _posted_connection()
    if action in {"update", "toggle", "test"} and existing is None:
        flash("Choose an existing requirement source connection.", "error")
        return
    reason = None
    if action in {"create", "update", "toggle"}:
        reason = _require_connection_reason()
        if reason is None:
            return
    if action == "toggle":
        _toggle_connection(existing, reason)
        return
    if action == "test":
        _test_connection(existing)
        return
    values = _posted_connection_values(existing)
    if values is not None:
        _persist_connection(action, existing, values, reason)


@tm_bp.route("/settings/requirement-sources", methods=["GET", "POST"])
@login_required
def requirement_source_settings():
    """ERS-01 administrator management of requirement source connections."""
    _connection_define_or_403()
    if request.method == "POST":
        _save_connection(request.form.get("action") or "")
        return redirect(url_for(REQUIREMENT_SOURCE_SETTINGS_ENDPOINT))
    connections = TMRequirementSourceConnection.query.order_by(
        TMRequirementSourceConnection.name).all()
    counts = {
        row.connection_id: count for row, count in db.session.query(
            TMRequirementSourceBinding.connection_id,
            func.count(TMRequirementSourceBinding.id)).group_by(
            TMRequirementSourceBinding.connection_id).all()
    }
    return render_template(
        "tm/requirement_source_settings.html", connections=connections,
        secret_names=_secret_names(), source_types=requirement_source_type_choices(),
        binding_counts=counts)


def _spec_or_404(project, spec_id):
    spec = db.session.get(TMRequirementSpecification, spec_id or "")
    if spec is None or spec.project_id != project.id:
        abort(404)
    return spec


def _binding_or_404(project, binding_id):
    row = db.session.get(TMRequirementSourceBinding, binding_id or "")
    if row is None or row.project_id != project.id:
        abort(404)
    return row


def _form_bool(name):
    if name not in request.form:
        return False
    return request.form.get(name) == "1"


def _binding_payload(existing=None):
    raw = {
        "connection_id": request.form.get("connection_id") or "",
        "query": request.form.get("query") or "",
        "field_mapping_json": request.form.get("field_mapping_json") or "{}",
        "active": _form_bool("active"),
        "unattended": _form_bool("unattended"),
        "schedule_interval_minutes": request.form.get("schedule_interval_minutes") or 0,
    }
    return validate_binding_values(raw, existing=existing)


def _create_binding(project, spec):
    try:
        values = _binding_payload()
    except RequirementSourceError as exc:
        flash(exc.message, "error")
        return
    row = TMRequirementSourceBinding(
        project_id=project.id, specification_id=spec.id,
        connection_id=values["connection"].id, source_query=values["query"],
        field_mapping_json=values["field_mapping_json"],
        active=values["active"],
        schedule_interval_minutes=values["schedule_interval_minutes"],
        created_by=current_user.username)
    schedule_next(row)
    db.session.add(row)
    record_audit(current_user.username, "tm.requirement_source.binding_created",
                 f"{project.code}/{spec.title}: {values['connection'].name}")
    flash("Requirement source binding created. The first synchronization "
          "requires preview confirmation.", "info")


def _update_binding(project, spec):
    row = _binding_or_404(project, request.form.get("binding_id"))
    if row.specification_id != spec.id:
        abort(404)
    try:
        values = _binding_payload(existing=row)
    except RequirementSourceError as exc:
        flash(exc.message, "error")
        return
    source_changed = (row.connection_id != values["connection"].id or
                      row.source_query != values["query"] or
                      row.field_mapping_json != values["field_mapping_json"])
    row.connection_id = values["connection"].id
    row.source_query = values["query"]
    row.field_mapping_json = values["field_mapping_json"]
    row.active = values["active"]
    if not row.preview_required:
        row.unattended = bool(values.get("unattended"))
    row.schedule_interval_minutes = values["schedule_interval_minutes"]
    if source_changed:
        # A different remote result shape is a new first run for ERS-03.
        row.preview_required = True
        row.unattended = False
        row.source_revision = int(row.source_revision or 0) + 1
    schedule_next(row)
    record_audit(current_user.username, "tm.requirement_source.binding_updated",
                 f"{project.code}/{spec.title}: {values['connection'].name}"
                 + (" (source query/mapping changed; preview required)" if source_changed else ""))
    flash("Requirement source binding updated.", "info")


@tm_bp.route("/projects/<project_id>/requirements/specifications/<spec_id>/sources",
             methods=["GET", "POST"])
@login_required
def requirement_source_bindings(project_id, spec_id):
    """ERS-02 Manager binding of sources to one requirement specification."""
    project = _get_req_project_or_404(project_id)
    spec = _spec_or_404(project, spec_id)
    if not can(current_user, project, CONNECTIONS_BIND_PERMISSION):
        abort(403)
    if project.is_readonly and request.method == "POST":
        flash(READONLY_PROJECT_MESSAGE, "error")
        return redirect(url_for("tm.req_spec_detail", project_id=project.id,
                                spec_id=spec.id))
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create":
            _create_binding(project, spec)
        elif action == "update":
            _update_binding(project, spec)
        return redirect(url_for(REQUIREMENT_SOURCE_BINDINGS_ENDPOINT,
                                project_id=project.id, spec_id=spec.id))
    bindings = TMRequirementSourceBinding.query.filter_by(
        specification_id=spec.id).order_by(
        TMRequirementSourceBinding.created_at).all()
    runs_by_binding = {
        row.id: TMRequirementSyncRun.query.filter_by(binding_id=row.id)
        .order_by(TMRequirementSyncRun.created_at.desc()).limit(8).all()
        for row in bindings
    }
    bound_connection_ids = {row.connection_id for row in bindings}
    all_connections = TMRequirementSourceConnection.query.order_by(
        TMRequirementSourceConnection.name).all()
    connections = [row for row in all_connections
                   if row.active or row.id in bound_connection_ids]
    active_connections = [row for row in all_connections if row.active]
    return render_template(
        "tm/requirement_source_bindings.html", project=project, spec=spec,
        bindings=bindings, connections=connections,
        active_connections=active_connections,
        total_connection_count=len(all_connections),
        can_define_connections=can(
            current_user, None, "connections.define"),
        runs_by_binding=runs_by_binding)


@tm_bp.route("/projects/<project_id>/requirements/source-bindings/<binding_id>/sync",
             methods=["POST"])
@login_required
def requirement_source_sync(project_id, binding_id):
    """ERS-03 start an on-demand synchronization preview or unattended run."""
    project = _get_req_project_or_404(project_id)
    binding = _binding_or_404(project, binding_id)
    if not can(current_user, project, CONNECTIONS_BIND_PERMISSION):
        abort(403)
    if project.is_readonly:
        flash(READONLY_PROJECT_MESSAGE, "error")
        return redirect(url_for(REQUIREMENT_SOURCE_BINDINGS_ENDPOINT,
                                project_id=project.id,
                                spec_id=binding.specification_id))
    try:
        run = create_sync_preview(binding, trigger="manual",
                                  actor=current_user.username, commit=False)
        record_audit(current_user.username, "tm.requirement_source.sync_started",
                     f"{binding.connection.name} -> {binding.specification.title}: run {run.id[:8]}")
        if run.status == RUN_PREVIEW and binding.unattended and not binding.preview_required:
            apply_sync_run(
                run, actor=current_user.username,
                reason="Unattended synchronization authorized by binding confirmation")
            flash("Requirement synchronization completed unattended because "
                  "the binding allows it.", "info")
        elif run.status == RUN_FAILED:
            flash(f"Requirement synchronization failed before preview: {run.error}", "error")
        else:
            flash("Synchronization preview created. Review every create, "
                  "change, obsolete and unchanged item before confirming.", "info")
    except RequirementSourceError as exc:
        flash(exc.message, "error")
        return redirect(url_for(REQUIREMENT_SOURCE_BINDINGS_ENDPOINT,
                                project_id=project.id,
                                spec_id=binding.specification_id))
    return redirect(url_for(REQUIREMENT_SOURCE_RUN_ENDPOINT,
                            project_id=project.id, run_id=run.id))


def _run_or_404(project, run_id):
    row = db.session.get(TMRequirementSyncRun, run_id or "")
    if row is None or row.project_id != project.id:
        abort(404)
    return row


@tm_bp.route("/projects/<project_id>/requirements/source-runs/<run_id>")
@login_required
def requirement_source_run(project_id, run_id):
    """ERS-06 synchronization preview/log with per-item outcomes."""
    project = _get_req_project_or_404(project_id)
    run = _run_or_404(project, run_id)
    stale = sync_preview_stale(run)
    return render_template(
        "tm/requirement_source_run.html", project=project, run=run,
        binding=run.binding, preview_stale=stale,
        can_confirm=(can(current_user, project, CONNECTIONS_BIND_PERMISSION)
                     and run.status == RUN_PREVIEW
                     and not project.is_readonly and not stale))


@tm_bp.route("/projects/<project_id>/requirements/source-runs/<run_id>/confirm",
             methods=["POST"])
@login_required
def requirement_source_run_confirm(project_id, run_id):
    """ERS-03/04 confirm and atomically apply a previewed one-way sync."""
    project = _get_req_project_or_404(project_id)
    run = _run_or_404(project, run_id)
    if not can(current_user, project, CONNECTIONS_BIND_PERMISSION):
        abort(403)
    if project.is_readonly:
        flash(READONLY_PROJECT_MESSAGE, "error")
        return redirect(url_for(REQUIREMENT_SOURCE_RUN_ENDPOINT,
                                project_id=project.id, run_id=run.id))
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_TM_OBJECT_STATUS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(REQUIREMENT_SOURCE_RUN_ENDPOINT,
                                project_id=project.id, run_id=run.id))
    try:
        apply_sync_run(run, actor=current_user.username,
                       choose_unattended=request.form.get("unattended") == "1",
                       reason=reason)
        flash("Requirement synchronization applied.", "info")
    except RequirementSourceError as exc:
        flash(exc.message, "error")
    return redirect(url_for(REQUIREMENT_SOURCE_RUN_ENDPOINT,
                            project_id=project.id, run_id=run.id))
