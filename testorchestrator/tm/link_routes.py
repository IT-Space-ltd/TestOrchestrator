"""Link Bridge management routes (main spec §8, phase 1)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..execution import Project
from ..extensions import db
from ..logs import emit
from ..models import record_audit
from ..modules import effective_to_access
from . import tm_bp
from .link_models import (LINK_ACTIVE, LINK_BROKEN, LINK_DETACHED,
                          TMObjectLink, TMLinkEvent, TMProjectLink)
from .link_svc import (LinkError, active_project_link_for_tm,
                       check_project_link_health, create_object_link,
                       create_project_link, detach_object_link,
                       detach_project_link, detached_object_rows,
                       latest_project_link_for_tm,
                       link_area_enabled, object_rows, tm_object_choices,
                       to_object_choices,
                       trigger_linked_plan_automation, unlinked_case_views,
                       update_project_link_settings,
                       user_can_access_to_project, verify_object_link)
from .models import TMPlan, plan_visible_to
from .permissions import can, can_in_plan
from .routes import _get_project_or_404

LINKS_MANAGE_PERMISSION = "links.manage"
TM_PROJECT_LINKS_ENDPOINT = "tm.project_links"

OBJECT_KINDS = ("release", "plan", "case", "suite")
KIND_LABELS = {"release": "Release / build", "plan": "Test plan",
               "case": "Test case automation", "suite": "Suite / structure"}


def _editable(project):
    return can(current_user, project, LINKS_MANAGE_PERMISSION) \
        and not project.is_readonly


def _link_or_404(project):
    link = active_project_link_for_tm(project.id)
    if link is None:
        abort(404)
    return link


def _available_to_projects(user):
    if not effective_to_access(user):
        return []
    linked_to_ids = {row.to_project_id for row in
                     TMProjectLink.query.filter_by(state=LINK_ACTIVE).all()}
    rows = []
    for project in Project.query.order_by(Project.name).all():
        if not user.project_allowed(project.id) or project.id in linked_to_ids:
            continue
        rows.append(project)
    return rows


def _object_link_or_404(project_link, object_link_id):
    link = db.session.get(TMObjectLink, object_link_id or "")
    if link is None or link.project_link_id != project_link.id:
        abort(404)
    return link


def _emit_link_change(message: str, *, severity: str = "info",
                      to_project_id: str | None = None) -> None:
    """LNK-06: every link mutation is in Operational log as well as Audit."""
    emit("tm-links", message, severity=severity, category="system",
         project_id=to_project_id)


@tm_bp.route("/projects/<project_id>/links")
@login_required
def project_links(project_id):
    """Project bridge, object links, settings and history (LNK-60/61/64)."""
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)  # STA-02/OPT-03: dormant areas are not visible
    active = active_project_link_for_tm(project.id)
    latest = active or latest_project_link_for_tm(project.id)
    rows = (object_rows(current_user, active, include_detached=False)
            if active else [])
    history_rows = detached_object_rows(current_user, latest) if latest else []
    choices = {}
    if active and user_can_access_to_project(current_user,
                                             active.to_project_id):
        choices = {kind: {"tm": tm_object_choices(project, kind),
                          "to": to_object_choices(active.to_project_id, kind)}
                   for kind in OBJECT_KINDS}
    events = []
    if latest:
        events = TMLinkEvent.query.filter_by(project_link_id=latest.id).order_by(
            TMLinkEvent.created_at.desc()).limit(80).all()
    broken = sum(1 for row in rows if row["link"].state == LINK_BROKEN and not row["link"].ignored)
    to_project = db.session.get(Project, active.to_project_id) if active else None
    to_project_visible = bool(
        active and user_can_access_to_project(current_user,
                                              active.to_project_id))
    return render_template(
        "tm/project_links.html", project=project, link=active,
        to_project=to_project if to_project_visible else None,
        to_project_visible=to_project_visible,
        latest_link=latest, rows=rows, history_rows=history_rows,
        unlinked=(unlinked_case_views(current_user, active)
                  if active else None),
        choices=choices, events=events,
        kind_labels=KIND_LABELS, editable=_editable(project),
        can_manage=can(current_user, project, LINKS_MANAGE_PERMISSION),
        to_projects=_available_to_projects(current_user),
        broken_count=broken)


def _create_project_link_branch(project):
    """Create or restore the project-level link for the save form."""
    try:
        link, restored, restored_count = create_project_link(
            current_user, project, request.form.get("to_project_id"),
            restore_detached=request.form.get("restore_detached") == "1")
        record_audit(current_user.username, "tm.link.project.created",
                     f"{project.code} -> TO {link.to_project_id[:8]}")
    except LinkError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))
    except IntegrityError:
        # The active-key unique constraints are the concurrency
        # backstop for the one-to-one project rule (LNK-10).
        db.session.rollback()
        flash("One of these projects is already linked.", "error")
        return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))
    _emit_link_change(
        f"Project link created for {project.code}"
        + (f"; {restored_count} object links resumed" if restored else ""),
        to_project_id=link.to_project_id)
    if restored:
        flash(f"Project link restored; {restored_count} object links resumed.",
              "info")
    else:
        flash("Project link created.", "info")
    return None


def _unlink_project_link_branch(project):
    """Confirm and detach the project-level link plus object links."""
    link = _link_or_404(project)
    if project.is_readonly:
        abort(403)
    active_count = sum(1 for obj in link.object_links
                       if obj.state != LINK_DETACHED)
    if (request.form.get("confirm_count") or "").strip() != str(active_count):
        flash(f"Type {active_count} to confirm detaching the object links.",
              "error")
        return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))
    try:
        count = detach_project_link(current_user, link)
        record_audit(current_user.username, "tm.link.project.detached",
                     f"{project.code}: {count} object links detached")
    except LinkError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))
    _emit_link_change(
        f"Project link detached for {project.code}; {count} object links detached",
        severity="warning", to_project_id=link.to_project_id)
    flash(f"Project unlinked; {count} object links are detached history.",
          "info")
    return None


def _save_project_link_settings_branch(project):
    """Persist bridge synchronization settings for an existing link."""
    link = _link_or_404(project)
    if project.is_readonly or not user_can_access_to_project(
            current_user, link.to_project_id):
        abort(403)
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason("settings.changed")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None
    before = dict(link.settings())
    update_project_link_settings(link, request.form,
                                 actor=current_user.username)
    after = link.settings()
    write_audit_record(
        current_user.username, "tm.link.project.settings", project.code,
        event_code="settings.changed", object_type="project_link",
        object_id=link.id, project_id=project.id, reason=reason,
        changes={key: {"old": before.get(key), "new": after.get(key)}
                 for key in sorted(set(before) | set(after))
                 if before.get(key) != after.get(key)},
        enforce_reason=True)
    db.session.commit()
    _emit_link_change(f"Link settings updated for {project.code}",
                      to_project_id=link.to_project_id)
    flash("Link settings saved.", "info")
    return None


@tm_bp.route("/projects/<project_id>/links/project", methods=["POST"])
@login_required
def project_link_save(project_id):
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)
    if not can(current_user, project, LINKS_MANAGE_PERMISSION):
        abort(403)
    action = request.form.get("action")
    branch = None
    if action == "create":
        branch = _create_project_link_branch(project)
    elif action == "unlink":
        branch = _unlink_project_link_branch(project)
    elif action == "settings":
        branch = _save_project_link_settings_branch(project)
    else:
        abort(400)
    if branch is not None:
        return branch
    return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/run-automation",
             methods=["POST"])
@login_required
def plan_run_automation(project_id, plan_id):
    """LNK-50: trigger the linked Firn plan from a Drumlin plan."""
    project = _get_project_or_404(project_id)
    plan = db.session.get(TMPlan, plan_id or "")
    if plan is None or plan.project_id != project.id or \
            not plan_visible_to(current_user, plan):
        abort(404)
    if not can_in_plan(current_user, project, plan, "execute"):
        abort(403)
    try:
        _, executions, state = trigger_linked_plan_automation(
            current_user, project, plan)
    except LinkError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("tm.plan_detail", project_id=project.id,
                                plan_id=plan.id))
    first = executions[0]
    record_audit(
        current_user.username, "execution.queued",
        f"{project.code} {plan.identifier} triggered linked Firn plan "
        f"{state.to_plan.name}; {len(executions)} execution(s) queued",
        object_type="execution", object_id=first.id,
        project_id=project.id, changes={})
    _emit_link_change(
        f"Automated plan triggered from {project.code} {plan.identifier}; "
        f"{len(executions)} execution(s) queued",
        to_project_id=state.project_link.to_project_id)
    flash(f"Queued {len(executions)} automated execution(s) through Arktos Firn. "
          "Results are published through the project link result intake flow.", "info")
    return redirect(url_for("tm.plan_detail", project_id=project.id,
                            plan_id=plan.id))


@tm_bp.route("/projects/<project_id>/links/objects", methods=["POST"])
@login_required
def object_link_create(project_id):
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)
    if not _editable(project):
        abort(403)
    link = _link_or_404(project)
    try:
        obj = create_object_link(
            current_user, link, request.form.get("kind"),
            request.form.get("tm_ref"), request.form.get("to_ref"))
        record_audit(current_user.username, "tm.link.object.created",
                     f"{project.code}: {obj.kind} {obj.id[:8]}",
                     object_type="object_link", object_id=obj.id,
                     project_id=project.id)
    except LinkError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))
    _emit_link_change(f"Object link created in {project.code}: {obj.kind}",
                      to_project_id=link.to_project_id)
    flash("Object link created.", "info")
    return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))


@tm_bp.route("/projects/<project_id>/links/objects/<object_link_id>/detach",
             methods=["POST"])
@login_required
def object_link_detach(project_id, object_link_id):
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)
    if not _editable(project):
        abort(403)
    project_link = _link_or_404(project)
    obj = _object_link_or_404(project_link, object_link_id)
    detach_object_link(current_user, obj)
    record_audit(current_user.username, "tm.link.object.detached",
                 f"{project.code}: {obj.kind} {obj.id[:8]}",
                 object_type="object_link", object_id=obj.id,
                 project_id=project.id)
    _emit_link_change(f"Object link detached in {project.code}: {obj.kind}",
                      severity="warning",
                      to_project_id=project_link.to_project_id)
    flash("Object link detached; the objects themselves are unchanged.", "info")
    return redirect(url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))


@tm_bp.route("/projects/<project_id>/links/check", methods=["POST"])
@login_required
def project_link_check(project_id):
    """Manual Link-health verification (SYN-03)."""
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)
    if not can(current_user, project, LINKS_MANAGE_PERMISSION):
        abort(403)
    link = _link_or_404(project)
    counts = check_project_link_health(link, actor=current_user.username)
    record_audit(current_user.username, "tm.link.health.checked",
                 f"{project.code}: {counts['broken']} broken of {counts['checked']}")
    emit("tm-links",
         f"Link health check for {project.code}: {counts['active']} active, "
         f"{counts['broken']} broken, {counts['detached']} detached",
         severity="warning" if counts["broken"] else "info",
         project_id=link.to_project_id)
    flash(f"Link health checked: {counts['active']} active, "
          f"{counts['broken']} broken.", "info")
    return redirect(request.form.get("next") or
                    url_for(TM_PROJECT_LINKS_ENDPOINT, project_id=project.id))


def _apply_link_health_action(project, obj, action) -> bool:
    """Apply one idempotent bulk-health action; return whether it changed."""
    if action == "ignore" and obj.state == LINK_BROKEN:
        obj.ignored = True
        return True
    if action == "unignore":
        obj.ignored = False
        return True
    if action == "reverify":
        verify_object_link(obj, actor=current_user.username)
        return True
    if action == "unlink" and not project.is_readonly:
        detach_object_link(current_user, obj, reason="unlinked from link health")
        return True
    return False


@tm_bp.route("/projects/<project_id>/links/health", methods=["GET", "POST"])
@login_required
def link_health(project_id):
    """Per-project Link health view with bulk repair actions (LNK-62)."""
    project = _get_project_or_404(project_id)
    if not link_area_enabled(project):
        abort(404)
    link = _link_or_404(project)
    if request.method == "POST":
        if not can(current_user, project, LINKS_MANAGE_PERMISSION):
            abort(403)
        action = request.form.get("bulk_action")
        if action not in {"ignore", "unignore", "reverify", "unlink"}:
            abort(400)
        ids = request.form.getlist("object_link_ids")
        changed = 0
        for object_link_id in ids:
            obj = _object_link_or_404(link, object_link_id)
            changed += 1 if _apply_link_health_action(project, obj, action) else 0
        record_audit(current_user.username, f"tm.link.health.{action or 'unknown'}",
                     f"{project.code}: {changed} links")
        _emit_link_change(
            f"Link health bulk {action or 'unknown'} for {project.code}: {changed} links",
            to_project_id=link.to_project_id)
        flash(f"{changed} link(s) updated.", "info")
        return redirect(url_for("tm.link_health", project_id=project.id))
    rows = object_rows(current_user, link)
    broken_rows = [row for row in rows if row["link"].state == LINK_BROKEN]
    detached_rows = [row for row in rows if row["link"].state == LINK_DETACHED]
    return render_template("tm/link_health.html", project=project, link=link,
                           broken_rows=broken_rows,
                           detached_rows=detached_rows,
                           active_count=sum(1 for row in rows
                                            if row["link"].state == LINK_ACTIVE),
                           unignored_broken_count=sum(
                               1 for row in broken_rows if not row["link"].ignored),
                           editable=can(current_user, project, LINKS_MANAGE_PERMISSION))
