"""Platforms (§7.7), test plans (§7.8) and builds (§7.9)."""

from dataclasses import dataclass

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .milestones import (milestone_chip_rows, milestone_rows,
                         ordered_builds, selected_build)
from .models import (TMBuild, TMBuildState, TMCaseVersionKeyword, TMKeyword,
                     TMMilestone, TMPlan, TMPlanEntry, TMPlanPlatform,
                     TMPlanStatus, TMPlatform, TMSuite, TMTestCase,
                     TMTestCaseVersion)
from .permissions import (MATRIX, can, can_any_active_project,
                         can_in_plan, role_in_project)
from .routes import _get_project_or_404
from .signatures import (SignatureAuthenticationError,
                         automatic_baseline_signature_auth,
                         build_content_hash, object_has_signature,
                         plan_content_hash, prepare_signature,
                         sign_baseline_creation, sign_object,
                         signature_comment)
from .template_svc import default_content
from .version_adoption import (entry_adoption_state, newest_eligible_version,
                               outdated_count, plan_health_rows)
from .workflow import can_add_case_to_plan

PLANS_EDIT_PERMISSION = "plans.edit"
TM_PLAN_DETAIL_ENDPOINT = "tm.plan_detail"
NOT_RUN_STATUS = "not run"


def _editable(project, capability):
    return can(current_user, project, capability) and not project.is_readonly


def _baseline_write_errors():
    """Exception types a failing automatic baseline write may raise."""
    from .baseline_svc import BaselineError
    from .storage_svc import TMStorageError
    return (BaselineError, TMStorageError)


# ---------- platforms (PLAT-01) ----------


def _create_platform(project):
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Platform name is required.", "error")
    elif TMPlatform.query.filter_by(project_id=project.id,
                                    name=name).first():
        flash("A platform with this name already exists.", "error")
    else:
        db.session.add(TMPlatform(
            project_id=project.id, name=name[:128],
            description=(request.form.get("description") or "")
            .strip()[:512]))
        record_audit(current_user.username, "tm.platform.created",
                     f"{project.code}: {name}")
        flash(f"Platform {name} created.", "info")


def _rename_platform(plat):
    before = plat.name
    plat.name = (request.form.get("name") or "").strip()[:128] \
        or plat.name
    plat.description = (
        request.form.get("description") or "").strip()[:512]
    record_audit(current_user.username, "tm.platform.renamed",
                 f"{before} -> {plat.name}")
    flash("Platform updated.", "info")


def _toggle_platform(project, plat):
    plat.active = not plat.active
    record_audit(current_user.username, "tm.platform.toggled",
                 f"{project.code}: {plat.name} -> "
                 f"{'active' if plat.active else 'inactive'}")
    flash(f"Platform {plat.name} "
          f"{'reactivated' if plat.active else 'deactivated'}.",
          "info")


def _delete_platform(plat):
    used = TMPlanPlatform.query.filter_by(platform_id=plat.id).count()
    if used:
        # PLAT-04: may be deactivated instead of deleted when in use
        flash("Platform is used in plans — it cannot be deleted; "
              "deactivate it instead.", "error")
        return
    db.session.delete(plat)
    record_audit(current_user.username, "tm.platform.deleted", plat.name)
    flash("Platform deleted.", "info")


def _apply_platform_action(project, action, plat):
    if action == "create":
        _create_platform(project)
    elif action == "rename" and plat is not None:
        _rename_platform(plat)
    elif action == "toggle" and plat is not None:
        _toggle_platform(project, plat)
    elif action == "delete" and plat is not None:
        _delete_platform(plat)


@tm_bp.route("/projects/<project_id>/platforms", methods=["GET", "POST"])
@login_required
def platforms(project_id):
    project = _get_project_or_404(project_id)
    if not project.opt_platforms:
        abort(404)  # OPT-03: option off hides the area
    editable = _editable(project, "platforms.manage")
    if request.method == "POST":
        if not editable:
            abort(403)
        action = request.form.get("action")
        pid = request.form.get("platform_id")
        plat = db.session.get(TMPlatform, pid) if pid else None
        if plat is not None and plat.project_id != project.id:
            abort(404)
        _apply_platform_action(project, action, plat)
        return redirect(url_for("tm.platforms", project_id=project.id))
    rows = [{"plat": p, "uses": TMPlanPlatform.query.filter_by(
        platform_id=p.id).count()}
        for p in TMPlatform.query.filter_by(project_id=project.id)
        .order_by(TMPlatform.name).all()]
    return render_template("tm/platforms.html", project=project, rows=rows,
                           editable=editable)


# ---------- plans (PLAN-01..07) ----------


@tm_bp.route("/projects/<project_id>/plans")
@login_required
def plans(project_id):
    project = _get_project_or_404(project_id)
    rows = TMPlan.query.filter_by(project_id=project.id).order_by(
        TMPlan.created_at.desc()).all()
    # ACC-30: restricted members never see other plans in any list
    from .models import plan_visible_to
    rows = [p for p in rows if plan_visible_to(current_user, p)]
    chips = {c["plan"].id: c
             for c in milestone_chip_rows(project, rows)}
    summaries = []
    for plan in rows:
        active = [e for e in plan.entries if not e.detached]
        summaries.append({"plan": plan, "cases": len(active),
                          "newer_count": outdated_count(plan, project),
                          "milestone_chip": chips.get(plan.id)})
    return render_template(
        "tm/plans.html", project=project, summaries=summaries,
        editable=_editable(project, PLANS_EDIT_PERMISSION),
        copy_available=can_any_active_project(current_user, PLANS_EDIT_PERMISSION),
        copy_history_available=can(current_user, project, "copy.history"))


@tm_bp.route("/projects/<project_id>/plans/new", methods=["GET", "POST"])
@login_required
def plan_new(project_id):
    project = _get_project_or_404(project_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        if not name:
            flash("Plan name is required.", "error")
        else:
            plan = TMPlan(
                project_id=project.id,
                identifier=project.next_identifier("PLAN"),
                name=name[:255],
                description=(request.form.get("description") or "").strip(),
                planned_start=(request.form.get("planned_start") or "")
                .strip()[:10],
                planned_end=(request.form.get("planned_end") or "")
                .strip()[:10],
                owner=(request.form.get("owner") or "").strip()[:64],
                auto_adopt_newer_versions=(
                    request.form.get("auto_adopt_newer_versions") == "1"),
                created_by=current_user.username)
            db.session.add(plan)
            db.session.flush()
            for plat_id in request.form.getlist("platform_ids"):
                db.session.add(TMPlanPlatform(plan_id=plan.id,
                                              platform_id=plat_id))
            record_audit(current_user.username, "tm.plan.created",
                         plan.identifier)
            from .extension_svc import notify_after_save
            notify_after_save("plan", project.id, plan.id,
                              actor_username=current_user.username,
                              summary=f"created {plan.identifier}")
            flash(f"Test plan {plan.identifier} created.", "info")
            return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                                    plan_id=plan.id))
    all_platforms = TMPlatform.query.filter_by(
        project_id=project.id, active=True).order_by(TMPlatform.name).all()
    return render_template("tm/plan_form.html", project=project, plan=None,
                           include_tiptap=True, all_platforms=all_platforms,
                           template_defaults={
                               "plan_description": default_content(
                                   current_user, project, "plan_description")})


def _get_plan_or_404(project, plan_id) -> TMPlan:
    plan = db.session.get(TMPlan, plan_id)
    if plan is None or plan.project_id != project.id:
        abort(404)
    # ACC-30: members restricted to selected plans cannot see others —
    # indistinguishable from non-existence, like private projects
    from .models import plan_visible_to
    if not plan_visible_to(current_user, plan):
        abort(404)
    return plan


def plan_progress(plan) -> dict:
    """PLAN-07/RES-03 per-plan current-build progress counts."""
    entries = [e for e in plan.entries if not e.detached]
    try:
        from .exec_models import result_counts_for_build
    except ImportError:
        counts = {NOT_RUN_STATUS: len(entries), "passed": 0, "failed": 0,
                  "blocked": 0, "skipped": 0}
        return {"counts": counts, "total": len(entries)}
    from .milestones import latest_active_build
    build = latest_active_build(plan)
    result_counts = result_counts_for_build(
        plan, build.id if build else None, entries=entries)
    counts = {key: result_counts[key] for key in
              (NOT_RUN_STATUS, "passed", "failed", "blocked", "skipped")}
    return {"counts": counts, "total": result_counts["total"]}


@tm_bp.route("/projects/<project_id>/plans/<plan_id>")
@login_required
def plan_detail(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    entries = []
    for e in plan.entries:
        if e.detached:
            continue
        case = db.session.get(TMTestCase, e.case_id)
        # PRI-02/03: calculated priority per entry when the option is on
        prio = None
        if project.opt_prioritization and case is not None:
            from .models import priority_of
            prio = priority_of(case, e)
        adoption = entry_adoption_state(e, project)
        pinned_version = adoption["pinned_version"]
        entries.append({"entry": e, "case": case, "priority": prio,
                        "version": pinned_version,
                        "pinned_version": pinned_version,
                        "newest_version": adoption["newest_version"],
                        "latest_version": adoption["latest_version"],
                        "adoption": adoption})
    build_id = request.args.get("build") or None
    milestone_build = selected_build(plan, build_id)
    build_rows = ordered_builds(plan)
    active_ids = {b.id for b in build_rows if b.active}
    milestone_builds = [b for b in build_rows if b.active]
    if milestone_build is not None and milestone_build.id not in active_ids:
        milestone_builds.append(milestone_build)
    from .attachment_routes import attachment_map, attachment_rows
    from .link_svc import automation_trigger_state, object_panel_tm
    from .models import origin_reference_text
    from .extension_svc import render_extension_panels
    extension_panels = render_extension_panels(
        "plan", project,
        {"object_type": "plan", "project_id": project.id,
         "plan_id": plan.id, "identifier": plan.identifier},
        current_user)
    from .signatures import signatures_for_object, signatures_for_objects
    from ..audit_review import build_unreviewed_count, plan_unreviewed_count
    plan_signatures = signatures_for_object("plan", plan.id)
    build_signature_map = signatures_for_objects(
        "build", [build.id for build in build_rows])
    plan_audit_unreviewed = plan_unreviewed_count(plan)
    build_audit_unreviewed = {
        build.id: build_unreviewed_count(build) for build in build_rows}
    return render_template(
        "tm/plan_detail.html", project=project, plan=plan,
        include_tiptap=True,
        extension_panels=extension_panels,
        link_panel=object_panel_tm(current_user, project, "plan", plan.id),
        automation_trigger=automation_trigger_state(
            current_user, project, plan),
        entries=entries, progress=plan_progress(plan),
        health_rows=plan_health_rows(plan, project),
        adoption_count=outdated_count(plan, project),
        builds=build_rows, plan_origin=origin_reference_text(plan),
        plan_audit_unreviewed=plan_audit_unreviewed,
        build_audit_unreviewed=build_audit_unreviewed,
        plan_signatures=plan_signatures,
        build_signature_map=build_signature_map,
        copy_available=can_any_active_project(current_user, PLANS_EDIT_PERMISSION),
        plan_attachments=attachment_rows(current_user, project,
                                         "plan", plan.id),
        build_attachment_map=attachment_map(
            current_user, project, "build", [b.id for b in build_rows]),
        milestones=milestone_rows(project, plan, milestone_build),
        milestone_build=milestone_build,
        milestone_builds=milestone_builds,
        editable=_editable(project, PLANS_EDIT_PERMISSION)
        and not plan.is_readonly,
        adopt_editable=can_in_plan(
            current_user, project, plan, "plans.adopt_versions")
        and not project.is_readonly and not plan.is_readonly,
        milestones_editable=_milestone_editable(project, plan),
        manager=role_in_project(current_user, project.id)
        in ("admin", "test_manager"),
        template_defaults={
            "build_description": default_content(
                current_user, project, "build_description")})


def _milestone_editable(project, plan):
    if not can(current_user, project, "view"):
        return False
    from .models import role_in_plan
    base_role = role_in_project(current_user, project.id)
    effective_role = role_in_plan(current_user, plan, base_role)
    return effective_role in MATRIX.get("milestones.manage", set()) \
        and not project.is_readonly and not plan.is_readonly


def _valid_iso_date(raw):
    import re
    from datetime import datetime as _dt
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw or ""):
        return False
    try:
        _dt.strptime(raw, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _parse_percentage(form, field):
    """Parse one optional percentage goal, defaulting to 100."""
    raw = (form.get(field) or "").strip()
    if raw == "":
        return 100, None
    try:
        value = int(raw)
    except ValueError:
        return None, f"{field.replace('goal_', '').replace('_', ' ')} " \
            "goal must be a whole number."
    if not 0 <= value <= 100:
        return None, f"{field.replace('goal_', '').replace('_', ' ')} " \
            "goal must be between 0 and 100."
    return value, None


def _milestone_goal_values(project, form, errors):
    goals = {}
    fields = ("goal_high", "goal_medium", "goal_low") \
        if project.opt_prioritization else ("goal_overall",)
    for field in fields:
        value, error = _parse_percentage(form, field)
        if error:
            errors.append(error)
        goals[field] = value
    if project.opt_prioritization:
        goals["goal_overall"] = None
    else:
        for field in ("goal_high", "goal_medium", "goal_low"):
            goals[field] = None
    return goals


def _parse_milestone_form(project, form):
    errors = []
    name = (form.get("name") or "").strip()
    if not name:
        errors.append("Milestone name is required.")
    target_date = (form.get("target_date") or "").strip()
    if not target_date:
        errors.append("Target date is required.")
    elif not _valid_iso_date(target_date):
        errors.append("Target date must be an ISO date (YYYY-MM-DD).")
    basis = (form.get("goal_basis") or "executed").strip()
    if basis not in ("executed", "passed"):
        errors.append("Goal basis must be executed or passed.")
    goals = _milestone_goal_values(project, form, errors)
    values = {
        "name": name[:255],
        "target_date": target_date[:10],
        "description": (form.get("description") or "").strip(),
        "goal_basis": basis,
        **goals,
    }
    return values, errors


def _milestone_or_404(plan, milestone_id):
    milestone = db.session.get(TMMilestone, milestone_id)
    if milestone is None or milestone.plan_id != plan.id:
        abort(404)
    return milestone


def _milestones_redirect(project, plan):
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id, _anchor="milestones"))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/milestones/new",
             methods=["POST"])
@login_required
def milestone_new(project_id, plan_id):
    """MIL-01/02/03: create a plan milestone; Test Manager and above."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _milestone_editable(project, plan):
        abort(403)
    values, errors = _parse_milestone_form(project, request.form)
    if errors:
        for error in errors:
            flash(error, "error")
        return _milestones_redirect(project, plan)
    top = max([m.position for m in TMMilestone.query.filter_by(
        plan_id=plan.id).all()] or [0])
    milestone = TMMilestone(plan_id=plan.id, position=top + 1,
                            created_by=current_user.username, **values)
    db.session.add(milestone)
    record_audit(current_user.username, "tm.milestone.created",
                 f"{plan.identifier}: {milestone.name}")
    flash(f"Milestone {milestone.name} created.", "info")
    return _milestones_redirect(project, plan)


@tm_bp.route(
    "/projects/<project_id>/plans/<plan_id>/milestones/<milestone_id>/edit",
    methods=["POST"])
@login_required
def milestone_edit(project_id, plan_id, milestone_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _milestone_editable(project, plan):
        abort(403)
    milestone = _milestone_or_404(plan, milestone_id)
    values, errors = _parse_milestone_form(project, request.form)
    if errors:
        for error in errors:
            flash(error, "error")
        return _milestones_redirect(project, plan)
    changed = []
    for key, value in values.items():
        if getattr(milestone, key) != value:
            changed.append(key)
            setattr(milestone, key, value)
    record_audit(current_user.username, "tm.milestone.updated",
                 f"{plan.identifier}: {milestone.name} "
                 f"({', '.join(changed) if changed else 'no changes'})")
    flash(f"Milestone {milestone.name} updated.", "info")
    return _milestones_redirect(project, plan)


@tm_bp.route(
    "/projects/<project_id>/plans/<plan_id>/milestones/<milestone_id>/delete",
    methods=["POST"])
@login_required
def milestone_delete(project_id, plan_id, milestone_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _milestone_editable(project, plan):
        abort(403)
    milestone = _milestone_or_404(plan, milestone_id)
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "tm.object_deleted", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return _milestones_redirect(project, plan)
    name = milestone.name
    db.session.delete(milestone)
    write_audit_record(
        current_user.username, "tm.milestone.deleted",
        f"{plan.identifier}: {name}", actor_user=current_user,
        object_type="milestone", object_id=milestone_id,
        project_id=project.id, reason=reason,
        changes={"milestone": {"old": name, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Milestone {name} deleted.", "info")
    return _milestones_redirect(project, plan)


def _update_plan_from_form(project, plan):
    """Apply plan fields and platform membership changes from the edit form."""
    if _signed_plan_content_locked(plan):
        return _signed_plan_content_response(project, plan)
    plan.name = (request.form.get("name") or "").strip()[:255] \
        or plan.name
    plan.description = (request.form.get("description") or "").strip()
    plan.planned_start = (request.form.get("planned_start") or "") \
        .strip()[:10]
    plan.planned_end = (request.form.get("planned_end") or "") \
        .strip()[:10]
    plan.owner = (request.form.get("owner") or "").strip()[:64]
    plan.auto_adopt_newer_versions = (
        request.form.get("auto_adopt_newer_versions") == "1")
    # PLAT-04: adding platforms later is fine; removal is blocked when
    # executions exist (none can exist in a draft pipeline yet — the
    # execution guard activates with the execution commit).
    existing = {platform.id for platform in plan.platforms}
    wanted = set(request.form.getlist("platform_ids"))
    for pid in wanted - existing:
        db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=pid))
    for row in TMPlanPlatform.query.filter_by(plan_id=plan.id).all():
        if row.platform_id not in wanted:
            if _platform_has_executions(row.platform_id, plan.id):
                flash("A platform with executions cannot be removed — "
                      "deactivate it instead.", "error")
                db.session.rollback()
                return redirect(url_for(
                    TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                    plan_id=plan.id))
            db.session.delete(row)
    record_audit(current_user.username, "tm.plan.edited",
                 plan.identifier)
    from .extension_svc import notify_after_save
    notify_after_save("plan", project.id, plan.id,
                      actor_username=current_user.username,
                      summary=f"saved {plan.identifier}")
    flash("Plan updated.", "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/edit",
             methods=["GET", "POST"])
@login_required
def plan_edit(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    if request.method == "POST":
        return _update_plan_from_form(project, plan)
    all_platforms = TMPlatform.query.filter_by(
        project_id=project.id).order_by(TMPlatform.name).all()
    return render_template("tm/plan_form.html", project=project, plan=plan,
                           include_tiptap=True,
                           all_platforms=all_platforms, template_defaults={})


def _platform_has_executions(platform_id, plan_id) -> bool:
    try:
        from .exec_models import platform_has_executions
        return platform_has_executions(platform_id, plan_id)
    except ImportError:
        return False


SIGNABLE_OBJECT_TYPES = {
    "plan_approval": "test_plan",
    "plan_completion": "test_plan",
    "build_closure": "build",
}


def _signed_plan_content_response(project, plan):
    flash("This test plan has electronic signatures. Its signed content is "
          "immutable; lifecycle state transitions remain available, and a "
          "copy may be edited as a new unsigned draft.", "error")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT,
                            project_id=project.id, plan_id=plan.id))


def _signed_plan_content_locked(plan) -> bool:
    return object_has_signature("plan", plan.id)


def _plan_signature_action(action):
    return {"activate": "plan_approval",
            "complete": "plan_completion"}.get(action)


def _sign_plan_state(project, plan, action, auth):
    if auth is None:
        return None
    return sign_object(
        current_user, auth, action=action, object_type="plan",
        object_id=plan.id, object_version=plan.status.value,
        object_identifier=plan.identifier,
        content_hash=plan_content_hash(plan), project_id=project.id,
        comment=signature_comment(),
        content_reference=f"tm.test_plan/{plan.id}/{plan.status.value}")


def _prepare_signature_or_redirect(project, action, plan, *,
                                   object_type="", object_id=""):
    try:
        return prepare_signature(
            current_user, project, action,
            object_type=object_type or SIGNABLE_OBJECT_TYPES.get(action, ""),
            object_id=object_id), None
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return None, redirect(url_for(
            TM_PLAN_DETAIL_ENDPOINT, project_id=project.id, plan_id=plan.id))


def _sign_build_closure(project, build, auth):
    if auth is None:
        return None
    return sign_object(
        current_user, auth, action="build_closure", object_type="build",
        object_id=build.id, object_version=build.state.value,
        object_identifier=build.name,
        content_hash=build_content_hash(build), project_id=project.id,
        comment=signature_comment(),
        content_reference=f"tm.build/{build.id}/{build.state.value}")


def _plan_detail_redirect(project, plan):
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT,
                            project_id=project.id, plan_id=plan.id))


def _plan_transition_request(project):
    action = request.form.get("action")
    transitions = {
        "activate": (TMPlanStatus.DRAFT, TMPlanStatus.ACTIVE),
        "complete": (TMPlanStatus.ACTIVE, TMPlanStatus.COMPLETED),
        "archive": (TMPlanStatus.COMPLETED, TMPlanStatus.ARCHIVED),
        "reopen": ((TMPlanStatus.COMPLETED, TMPlanStatus.ARCHIVED),
                   TMPlanStatus.ACTIVE),
    }
    if action not in transitions:
        abort(400)
    if action == "reopen" and role_in_project(
            current_user, project.id) not in ("admin", "test_manager"):
        abort(403)
    src, dst = transitions[action]
    return action, src, dst


def _apply_valid_plan_transition(project, plan, action, dst):
    from ..audit_foundation import (AuditReasonRequired,
                                    require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "tm.object_status_changed", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return _plan_detail_redirect(project, plan)
    signature_action = _plan_signature_action(action)
    signature_auth = None
    if signature_action:
        signature_auth, response = _prepare_signature_or_redirect(
            project, signature_action, plan,
            object_type="test_plan", object_id=plan.id)
        if response is not None:
            return response
    baseline_signature_auth = None
    if action == "complete":
        try:
            baseline_signature_auth = automatic_baseline_signature_auth(
                current_user, project, signature_auth,
                object_type="test_plan", object_id=plan.id)
        except SignatureAuthenticationError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return _plan_detail_redirect(project, plan)
    old = plan.status
    plan.status = dst
    baseline = None
    try:
        if action == "complete":
            from .baseline_svc import automatic_plan_baseline
            baseline = automatic_plan_baseline(
                current_user, plan, "plan_completion")
            if baseline is not None:
                sign_baseline_creation(
                    current_user, baseline_signature_auth, project, baseline,
                    comment=signature_comment())
        if signature_action:
            _sign_plan_state(project, plan, signature_action,
                             signature_auth)
        write_audit_record(
            current_user.username, f"tm.plan.{action}",
            f"{plan.identifier}: {old.value} -> {dst.value}",
            actor_user=current_user, object_type="test_plan",
            object_id=plan.id, project_id=project.id, reason=reason,
            changes={"status": {"old": old.value, "new": dst.value}},
            enforce_reason=True)
        if baseline is not None:
            write_audit_record(
                current_user.username, "tm.baseline.created",
                f"{project.code}: automatic plan baseline {baseline.name}",
                actor_user=current_user, object_type="baseline",
                object_id=baseline.id, project_id=project.id)
        db.session.commit()
    except _baseline_write_errors() as exc:
        db.session.rollback()
        flash(f"Plan {dst.label.lower()} was not applied because the "
              f"automatic baseline could not be written: {exc}", "error")
        return _plan_detail_redirect(project, plan)
    flash(f"Plan {dst.label.lower()}.", "info")
    return _plan_detail_redirect(project, plan)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/state",
             methods=["POST"])
@login_required
def plan_state(project_id, plan_id):
    """PLAN-06: closing makes the plan read-only; reopening requires
    Test Manager rights and is audited."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not can(current_user, project, PLANS_EDIT_PERMISSION):
        abort(403)
    action, src, dst = _plan_transition_request(project)
    valid = plan.status in src if isinstance(src, tuple) \
        else plan.status == src
    if not valid:
        flash(f"Cannot {action} a plan in state {plan.status.label}.",
              "error")
        return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT,
                                project_id=project.id, plan_id=plan.id))
    return _apply_valid_plan_transition(project, plan, action, dst)


# ---------- plan entries (PLAN-02/03/04) ----------


def _cases_in_suite(suite_id, acc):
    for c in TMTestCase.query.filter_by(suite_id=suite_id).all():
        acc.append(c)
    for sub in TMSuite.query.filter_by(parent_id=suite_id).all():
        _cases_in_suite(sub.id, acc)


PLAN_ENTRY_FILTER_KEYS = ("q", "status", "importance", "keyword",
                          "cf_field", "cf_value")
PLAN_ENTRY_STATE_ADDABLE = "addable"
PLAN_ENTRY_STATE_PLANNED = "planned"
PLAN_ENTRY_STATE_UNAVAILABLE = "unavailable"


@dataclass
class _PlanEntryCaseState:
    case: TMTestCase
    version: TMTestCaseVersion | None
    state: str


@dataclass
class _PlanEntrySelection:
    rows: list[dict]
    cases: list[TMTestCase]
    case_states: dict[str, _PlanEntryCaseState]
    total_case_count: int
    matching_count: int
    planned_matching_count: int
    unavailable_matching_count: int
    filter_active: bool
    filter_values_present: bool


@dataclass
class _PlanEntryEmptyState:
    kind: str
    title: str
    body: str
    clear_filters: bool


def _plan_entry_filters(values):
    return {key: (values.get(key) or "").strip()
            for key in PLAN_ENTRY_FILTER_KEYS}


def _case_matches_plan_entry_filters(case, version, filters):
    q = filters.get("q", "").lower()
    if q and q not in case.identifier.lower() \
            and (version is None or q not in version.title.lower()):
        return False
    status_f = filters.get("status", "")
    if status_f and case.status.value != status_f:
        return False
    importance_f = filters.get("importance", "")
    if importance_f and case.importance.value != importance_f:
        return False
    kw_f = filters.get("keyword", "")
    if kw_f and (version is None or not TMCaseVersionKeyword.query.filter_by(
            keyword_id=kw_f, version_id=version.id).first()):
        return False
    return True


def _plan_entry_filter_active(filters) -> bool:
    """Whether posted criteria actually narrow the candidate set."""
    return any(filters.get(key) for key in
               ("q", "status", "importance", "keyword", "cf_value"))


def _plan_entry_filter_values_present(filters) -> bool:
    return any(filters.get(key) for key in PLAN_ENTRY_FILTER_KEYS)


def _plan_entry_case_selection(project, plan, filters):
    """Classify filter-matching cases as addable, planned or unavailable.

    The visible rows and suite bulk-add predicate both come only from the
    addable subset, preserving the existing rule that a filtered suite cannot
    pull in hidden cases. The other two classifications are retained for the
    empty-state and suite annotations so a legitimately empty result can say
    why it is empty instead of looking like a broken filter.
    """
    all_cases = TMTestCase.query.filter_by(project_id=project.id).all()
    cases = list(all_cases)
    if filters.get("cf_value"):
        from .cf_routes import filter_cases_by_custom_field
        cases = filter_cases_by_custom_field(
            cases, project, filters.get("cf_field", ""),
            filters.get("cf_value", ""))
    planned_ids = {entry.case_id for entry in plan.entries if not entry.detached}
    rows = []
    case_states = {}
    for case in cases:
        version = newest_eligible_version(case, project)
        if not _case_matches_plan_entry_filters(case, version, filters):
            continue
        state = PLAN_ENTRY_STATE_UNAVAILABLE
        if case.id in planned_ids:
            state = PLAN_ENTRY_STATE_PLANNED
        elif version is not None and can_add_case_to_plan(case, project=project):
            state = PLAN_ENTRY_STATE_ADDABLE
            rows.append({"case": case, "version": version})
        case_states[case.id] = _PlanEntryCaseState(
            case=case, version=version, state=state)
    planned_count = sum(1 for item in case_states.values()
                        if item.state == PLAN_ENTRY_STATE_PLANNED)
    unavailable_count = sum(1 for item in case_states.values()
                            if item.state == PLAN_ENTRY_STATE_UNAVAILABLE)
    return _PlanEntrySelection(
        rows=rows,
        cases=all_cases,
        case_states=case_states,
        total_case_count=len(all_cases),
        matching_count=len(case_states),
        planned_matching_count=planned_count,
        unavailable_matching_count=unavailable_count,
        filter_active=_plan_entry_filter_active(filters),
        filter_values_present=_plan_entry_filter_values_present(filters))


def _suite_descendant_ids(root_id, children):
    """Return root plus descendant suite ids, protected against bad cycles."""
    found = []
    seen = set()
    stack = [root_id]
    while stack:
        suite_id = stack.pop()
        if suite_id in seen:
            continue
        seen.add(suite_id)
        found.append(suite_id)
        stack.extend(children.get(suite_id, ()))
    return found


def _suite_picker_indexes(suites, selection):
    """Index the hierarchy, project cases and filtered states by suite."""
    children = {}
    all_cases_by_suite = {}
    states_by_suite = {}
    for suite in suites:
        children.setdefault(suite.parent_id, []).append(suite.id)
    for case in selection.cases:
        all_cases_by_suite.setdefault(case.suite_id, []).append(case)
    for item in selection.case_states.values():
        states_by_suite.setdefault(item.case.suite_id, []).append(item)
    return children, all_cases_by_suite, states_by_suite


def _suite_subtree_states(subtree_ids, states_by_suite):
    states = []
    for suite_id in subtree_ids:
        states.extend(states_by_suite.get(suite_id, ()))
    return states


def _plan_entry_state_counts(states):
    counts = {
        PLAN_ENTRY_STATE_ADDABLE: 0,
        PLAN_ENTRY_STATE_PLANNED: 0,
        PLAN_ENTRY_STATE_UNAVAILABLE: 0,
    }
    for item in states:
        counts[item.state] += 1
    return counts


def _suite_disabled_reason(total_case_count, states, planned_count):
    if total_case_count == 0:
        return "This suite has no test cases."
    if not states:
        return "No cases in this suite match the current filters."
    if planned_count == len(states):
        return "All matching cases are already in the plan."
    if planned_count:
        return ("Remaining matching cases are already in the plan or "
                "are not currently eligible for planning.")
    return "Matching cases are not currently eligible for planning."


def _addable_case_label(addable_count):
    if not addable_count:
        return "Nothing addable"
    plural = "s" if addable_count != 1 else ""
    return f"{addable_count} case{plural} addable"


def _planned_case_label(planned_count):
    if not planned_count:
        return ""
    return f"{planned_count} already in plan"


def _plan_entry_suite_row(suite, children, all_cases_by_suite,
                          states_by_suite):
    subtree_ids = _suite_descendant_ids(suite.id, children)
    total_case_count = sum(len(all_cases_by_suite.get(suite_id, ()))
                           for suite_id in subtree_ids)
    states = _suite_subtree_states(subtree_ids, states_by_suite)
    counts = _plan_entry_state_counts(states)
    addable_count = counts[PLAN_ENTRY_STATE_ADDABLE]
    planned_count = counts[PLAN_ENTRY_STATE_PLANNED]
    enabled = addable_count > 0
    if enabled:
        reason = ""
    else:
        reason = _suite_disabled_reason(
            total_case_count, states, planned_count)
    return {
        "suite": suite,
        "enabled": enabled,
        "addable_count": addable_count,
        "planned_count": planned_count,
        "unavailable_count": counts[PLAN_ENTRY_STATE_UNAVAILABLE],
        "reason": reason,
        "addable_label": _addable_case_label(addable_count),
        "planned_label": _planned_case_label(planned_count),
    }


def _plan_entry_suite_rows(suites, selection):
    """Per-suite remaining-addable counts for the current filter result."""
    children, all_cases_by_suite, states_by_suite = _suite_picker_indexes(
        suites, selection)
    return [
        _plan_entry_suite_row(suite, children, all_cases_by_suite,
                              states_by_suite)
        for suite in suites
    ]


def _plan_entry_empty_state(selection):
    """Explain an empty add-case result at the point of selection."""
    if selection.rows:
        return None
    clear_filters = selection.filter_values_present
    if selection.total_case_count == 0:
        return _PlanEntryEmptyState(
            kind="no-cases",
            title="No test cases in this project yet",
            body=("Create test cases in the specification tree before "
                  "adding them to a plan."),
            clear_filters=clear_filters)
    if selection.filter_active and selection.matching_count == 0:
        return _PlanEntryEmptyState(
            kind="filter-no-match",
            title="No test cases match the current filters",
            body=("Nothing in this project matches the active filter "
                  "combination. Adjust the filters or clear them to see "
                  "cases that can be added."),
            clear_filters=clear_filters)
    if (selection.matching_count
            and selection.planned_matching_count == selection.matching_count):
        if selection.filter_active:
            body = ("The active filters match only cases that are already "
                    "plan entries, so there is nothing left to add. Adjust "
                    "or clear the filters to look for other cases.")
        else:
            body = ("Every case that can be selected from this project is "
                    "already a plan entry, so there is nothing left to add.")
        return _PlanEntryEmptyState(
            kind="already-in-plan",
            title="Everything matching is already in this plan",
            body=body,
            clear_filters=clear_filters)
    if selection.unavailable_matching_count:
        return _PlanEntryEmptyState(
            kind="unavailable",
            title="No matching cases can be added right now",
            body=("Matching cases exist, but their workflow state or "
                  "available versions make them ineligible for planning. "
                  "Cases already in the plan are hidden from this list."),
            clear_filters=clear_filters)
    return _PlanEntryEmptyState(
        kind="no-addable-cases",
        title="No cases available to add",
        body=("There are no remaining cases available for this plan "
              "under the current selection."),
        clear_filters=clear_filters)


def _chosen_plan_entry_cases(project, filtered_ids):
    """Resolve posted suite/case ids to in-project filtered case rows."""
    chosen = []
    for suite_id in request.form.getlist("suite_ids"):
        suite = db.session.get(TMSuite, suite_id)
        if suite is not None and suite.project_id == project.id:
            suite_cases = []
            _cases_in_suite(suite_id, suite_cases)
            chosen.extend(case for case in suite_cases
                          if case.id in filtered_ids)
    for case_id in request.form.getlist("case_ids"):
        case = db.session.get(TMTestCase, case_id)
        if case is not None and case.project_id == project.id \
            and case.id in filtered_ids:
            chosen.append(case)
    return chosen


def _dependency_offer_row(project, dependency, chosen_ids, planned_ids,
                          required_by):
    if dependency.id in chosen_ids or dependency.id in planned_ids:
        return None
    if not can_add_case_to_plan(dependency, project=project):
        return None
    version = newest_eligible_version(dependency, project)
    if version is None:
        return None
    return {"case": dependency, "version": version,
            "required_by": sorted(required_by)}


def _dependency_add_offers(project, plan, chosen):
    """REL-07 direct depends-on cases offered once during plan addition.

    Already selected or already planned cases are not offered. Ineligible or
    obsolete dependencies are not force-added through the back door; the user
    can inspect them on the case relation list instead.
    """
    from .relation_svc import outgoing_dependencies
    chosen_ids = {case.id for case in chosen}
    planned_ids = {entry.case_id for entry in plan.entries if not entry.detached}
    dependencies = {}
    required_by = {}
    for case in chosen:
        for relation in outgoing_dependencies(case.id):
            dependency = relation.related_case
            if dependency is None:
                continue
            dependencies[dependency.id] = dependency
            required_by.setdefault(dependency.id, set()).add(case.identifier)
    offers = []
    for dependency_id, dependency in dependencies.items():
        row = _dependency_offer_row(
            project, dependency, chosen_ids, planned_ids,
            required_by.get(dependency_id, set()))
        if row is not None:
            offers.append(row)
    return sorted(offers, key=lambda row: row["case"].identifier)


def _confirmed_dependency_cases(project, offered_ids):
    """Resolve individually selected dependency offers from the confirm step."""
    allowed = set(offered_ids)
    rows = []
    for case_id in request.form.getlist("dependency_case_ids"):
        if case_id not in allowed:
            continue
        case = db.session.get(TMTestCase, case_id)
        if case is not None and case.project_id == project.id:
            rows.append(case)
    return rows


def _add_selected_plan_entries(project, plan, chosen, urgency) -> int:
    """Append unique eligible cases with pinned versions; return count."""
    seen, added = set(), 0
    have = {entry.case_id for entry in plan.entries if not entry.detached}
    top = max([entry.position for entry in plan.entries] or [0])
    for case in chosen:
        if case.id in seen or case.id in have:
            continue
        seen.add(case.id)
        if not can_add_case_to_plan(case, project=project):
            continue  # WFL-04/05 state eligibility, checked again server-side
        version = newest_eligible_version(case, project)
        if version is None:
            continue
        top += 1
        db.session.add(TMPlanEntry(
            plan_id=plan.id, case_id=case.id, pinned_version_id=version.id,
            position=top, urgency=urgency))
        added += 1
    return added


def _plan_entry_picker_context(project):
    suites = TMSuite.query.filter_by(project_id=project.id).all()
    keywords = TMKeyword.query.filter_by(project_id=project.id) \
        .order_by(TMKeyword.name).all()
    from .cf_routes import fields_for
    case_fields = fields_for(project.id, "case") \
        if project.opt_custom_fields else []
    return {"suites": suites, "keywords": keywords,
            "case_fields": case_fields}


def _render_plan_entry_picker(project, plan, selection, args,
                              dependency_offers=None, confirm_case_ids=None):
    context = _plan_entry_picker_context(project)
    return render_template(
        "tm/plan_entries_add.html", project=project, plan=plan,
        rows=selection.rows,
        suite_rows=_plan_entry_suite_rows(context["suites"], selection),
        empty_state=_plan_entry_empty_state(selection),
        filters_present=selection.filter_values_present,
        args=args, dependency_offers=dependency_offers,
        confirm_case_ids=confirm_case_ids or [], **context)


def _plan_entries_add_post(project, plan):
    if _signed_plan_content_locked(plan):
        return _signed_plan_content_response(project, plan)
    filters = _plan_entry_filters(request.form)
    selection = _plan_entry_case_selection(project, plan, filters)
    filtered_ids = {row["case"].id for row in selection.rows}
    chosen = _chosen_plan_entry_cases(project, filtered_ids)
    urgency = (request.form.get("urgency") or "").strip()[:16]
    dependency_offers = _dependency_add_offers(project, plan, chosen)
    confirmed = request.form.get("dependencies_confirmed") == "1"
    if dependency_offers and not confirmed:
        return _render_plan_entry_picker(
            project, plan, selection, request.form,
            dependency_offers=dependency_offers,
            confirm_case_ids=[case.id for case in chosen])
    if confirmed:
        chosen.extend(_confirmed_dependency_cases(
            project, request.form.getlist("offered_dependency_case_ids")))
    added = _add_selected_plan_entries(project, plan, chosen, urgency)
    record_audit(current_user.username, "tm.plan.entries_added",
                 f"{plan.identifier}: +{added}")
    flash(f"{added} case{'s' if added != 1 else ''} added to the plan.",
          "info" if added else "error")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


def _plan_entries_add_selection(project, plan):
    filters = _plan_entry_filters(request.args)
    selection = _plan_entry_case_selection(project, plan, filters)
    return _render_plan_entry_picker(
        project, plan, selection, request.args, dependency_offers=None)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/entries/add",
             methods=["GET", "POST"])
@login_required
def plan_entries_add(project_id, plan_id):
    """PLAN-02: select suites or cases with keyword/status/importance
    filters; adding a suite adds all (filtered) cases beneath it.
    Versions are pinned at addition time (VER-04)."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    if request.method == "POST":
        return _plan_entries_add_post(project, plan)
    return _plan_entries_add_selection(project, plan)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/entries/<entry_id>/urgency",
             methods=["POST"])
@login_required
def plan_entry_urgency(project_id, plan_id, entry_id):
    """PRI-04: urgency is set per entry (default Medium); bulk setting
    happens through multi-selection in the entries table."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    if not project.opt_prioritization:
        abort(404)  # PRI-05: hidden when the option is off
    entry = db.session.get(TMPlanEntry, entry_id)
    if entry is None or entry.plan_id != plan.id:
        abort(404)
    urg = (request.form.get("urgency") or "").lower()
    if urg not in ("low", "medium", "high"):
        abort(400)
    if _signed_plan_content_locked(plan):
        return _signed_plan_content_response(project, plan)
    entry.urgency = urg
    db.session.commit()
    flash(f"Urgency set to {urg}.", "info")
    return redirect(request.form.get("next") or
                    url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/urgency-bulk",
             methods=["POST"])
@login_required
def plan_urgency_bulk(project_id, plan_id):
    """PRI-04: bulk-set urgency for a selection of entries."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    if not project.opt_prioritization:
        abort(404)
    urg = (request.form.get("urgency") or "").lower()
    if urg not in ("low", "medium", "high"):
        abort(400)
    if _signed_plan_content_locked(plan):
        return _signed_plan_content_response(project, plan)
    ids = set(request.form.getlist("entry_ids"))
    count = 0
    for e in plan.entries:
        if e.id in ids and not e.detached:
            e.urgency = urg
            count += 1
    record_audit(current_user.username, "tm.plan.urgency_bulk",
                 f"{plan.identifier}: {count} -> {urg}")
    flash(f"Urgency set to {urg} for {count} entries.", "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/entries/<entry_id>/remove",
             methods=["POST"])
@login_required
def plan_entry_remove(project_id, plan_id, entry_id):
    """PLAN-04: removal is blocked when executions exist, unless a
    privileged user chooses remove-and-keep-history-as-detached."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    entry = db.session.get(TMPlanEntry, entry_id)
    if entry is None or entry.plan_id != plan.id:
        abort(404)
    if _signed_plan_content_locked(plan):
        return _signed_plan_content_response(project, plan)
    has_exec = _entry_has_executions(entry)
    if has_exec:
        if request.form.get("detach") == "1" and role_in_project(
                current_user, project.id) in ("admin", "test_manager"):
            entry.detached = True
            record_audit(current_user.username,
                         "tm.plan.entry_detached",
                         f"{plan.identifier}: entry {entry.id}")
            flash("Entry removed; execution history kept as detached.",
                  "info")
        else:
            flash("This case has executions — removal requires the "
                  "keep-history choice and Test Manager rights.", "error")
    else:
        db.session.delete(entry)
        record_audit(current_user.username,
                     "tm.plan.entry_removed",
                     f"{plan.identifier}: entry {entry.id}")
        flash("Case removed from the plan.", "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


def _entry_has_executions(entry) -> bool:
    try:
        from .exec_models import entry_has_executions
        return entry_has_executions(entry)
    except ImportError:
        return False


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/entries/<entry_id>/move",
             methods=["POST"])
@login_required
def plan_entry_move(project_id, plan_id, entry_id):
    """PLAN-03: entries are user-reorderable by swapping positions."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    entry = db.session.get(TMPlanEntry, entry_id)
    if entry is None or entry.plan_id != plan.id:
        abort(404)
    if _signed_plan_content_locked(plan):
        return _signed_plan_content_response(project, plan)
    direction = request.form.get("direction")
    ordered = [e for e in plan.entries if not e.detached]
    idx = next((i for i, e in enumerate(ordered) if e.id == entry.id),
               None)
    if idx is not None:
        swap = idx - 1 if direction == "up" else idx + 1
        if 0 <= swap < len(ordered):
            ordered[idx].position, ordered[swap].position = (
                ordered[swap].position, ordered[idx].position)
            db.session.commit()
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


# ---------- plan copy (PLAN-05) ----------


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/copy",
             methods=["POST"])
@login_required
def plan_copy(project_id, plan_id):
    """PLAN-05: copy with cases / cases+builds / cases+builds+assignments.
    Results are never copied."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    mode = request.form.get("mode") or "cases"
    if mode not in ("cases", "cases_builds", "full"):
        abort(400)
    new_plan = TMPlan(
        project_id=project.id,
        identifier=project.next_identifier("PLAN"),
        name=f"{plan.name} (copy)"[:255], description=plan.description,
        status=TMPlanStatus.DRAFT, planned_start=plan.planned_start,
        planned_end=plan.planned_end, owner=plan.owner,
        auto_adopt_newer_versions=plan.auto_adopt_newer_versions,
        created_by=current_user.username)
    db.session.add(new_plan)
    db.session.flush()
    for row in TMPlanPlatform.query.filter_by(plan_id=plan.id).all():
        db.session.add(TMPlanPlatform(plan_id=new_plan.id,
                                      platform_id=row.platform_id))
    id_map = {}
    for e in plan.entries:
        if e.detached:
            continue
        clone = TMPlanEntry(plan_id=new_plan.id, case_id=e.case_id,
                            pinned_version_id=e.pinned_version_id,
                            position=e.position, urgency=e.urgency)
        db.session.add(clone)
        db.session.flush()
        id_map[e.id] = clone.id
    for milestone in TMMilestone.query.filter_by(plan_id=plan.id).order_by(
            TMMilestone.position).all():
        db.session.add(TMMilestone(
            plan_id=new_plan.id, name=milestone.name,
            target_date=milestone.target_date,
            description=milestone.description,
            goal_basis=milestone.goal_basis,
            goal_overall=milestone.goal_overall,
            goal_high=milestone.goal_high,
            goal_medium=milestone.goal_medium,
            goal_low=milestone.goal_low,
            position=milestone.position,
            created_by=current_user.username))
    if mode in ("cases_builds", "full"):
        for b in plan.builds:
            db.session.add(TMBuild(
                plan_id=new_plan.id, name=b.name, description=b.description,
                release_date=b.release_date, state=TMBuildState.OPEN,
                product_version=b.product_version,
                created_by=current_user.username))
    if mode == "full":
        try:
            from .exec_models import copy_assignments
            copy_assignments(plan.id, id_map)
        except ImportError:
            pass  # assignments land with the execution commit
    record_audit(current_user.username, "tm.plan.copied",
                 f"{plan.identifier} -> {new_plan.identifier} ({mode})")
    flash(f"Plan copied as {new_plan.identifier} — results are never "
          "copied.", "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=new_plan.id))


# ---------- builds (BLD-01/02/03) ----------


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/builds/new",
             methods=["POST"])
@login_required
def build_new(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _editable(project, PLANS_EDIT_PERMISSION):
        abort(403)
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Build name is required.", "error")
    elif TMBuild.query.filter_by(plan_id=plan.id, name=name).first():
        flash("A build with this name already exists in this plan.",
              "error")
    else:
        carry = request.form.get("carry_forward") == "1"
        # BLD-03: carry-forward is only meaningful with a previous build
        if carry and not plan.builds:
            carry = False
        db.session.add(TMBuild(
            plan_id=plan.id, name=name[:255],
            description=(request.form.get("description") or "").strip(),
            release_date=(request.form.get("release_date") or "")
            .strip()[:10],
            product_version=(request.form.get("product_version") or "")
            .strip()[:128],
            carry_forward=carry, created_by=current_user.username))
        record_audit(current_user.username, "tm.build.created",
                     f"{plan.identifier}: {name}"
                     f"{' (carry-forward)' if carry else ''}")
        flash(f"Build {name} created.", "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))


def _validated_build_action(project, plan, build):
    action = request.form.get("action")
    valid_close = action == "close" and build.state == TMBuildState.OPEN
    valid_reopen = action == "reopen" and build.state == TMBuildState.CLOSED
    if not (valid_close or valid_reopen):
        flash(f"Cannot {action} a build in state {build.state.label}.",
              "error")
        return action, False, _plan_detail_redirect(project, plan)
    if valid_reopen and role_in_project(current_user, project.id) not in \
            ("admin", "test_manager"):
        abort(403)
    return action, valid_close, None


def _close_build_with_baseline(project, plan, build):
    build.state = TMBuildState.CLOSED
    try:
        from .baseline_svc import automatic_plan_baseline
        return automatic_plan_baseline(
            current_user, plan, "build_close"), None
    except _baseline_write_errors() as exc:
        db.session.rollback()
        flash(f"Build close was not applied because the automatic "
              f"baseline could not be written: {exc}", "error")
        return None, _plan_detail_redirect(project, plan)


def _build_transition_reason(project, plan):
    from ..audit_foundation import AuditReasonRequired, require_valid_reason
    try:
        return require_valid_reason(
            "tm.object_status_changed", request.form.get("reason")), None
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None, _plan_detail_redirect(project, plan)


def _prepare_build_close_signatures(project, plan, build):
    from ..audit_review import build_close_review_blocker
    blocker = build_close_review_blocker(build)
    if blocker:
        flash(blocker + ".", "error")
        return None, None, _plan_detail_redirect(project, plan)
    signature_auth, response = _prepare_signature_or_redirect(
        project, "build_closure", plan,
        object_type="build", object_id=build.id)
    if response is not None:
        return None, None, response
    try:
        baseline_signature_auth = automatic_baseline_signature_auth(
            current_user, project, signature_auth,
            object_type="build", object_id=build.id)
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return None, None, _plan_detail_redirect(project, plan)
    return signature_auth, baseline_signature_auth, None


def _close_build_state(project, plan, build, baseline_signature_auth):
    baseline, response = _close_build_with_baseline(project, plan, build)
    if response is not None:
        return None, response
    if baseline is not None:
        sign_baseline_creation(
            current_user, baseline_signature_auth, project, baseline,
            comment=signature_comment())
    return baseline, None


def _write_build_transition_records(project, plan, build, action, before,
                                    after, reason, baseline):
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, f"tm.build.{action}",
        f"{plan.identifier}: {build.name} state "
        f"{before.value} -> {after.value}", actor_user=current_user,
        object_type="build", object_id=build.id, project_id=project.id,
        reason=reason,
        changes={"state": {"old": before.value, "new": after.value}},
        enforce_reason=True)
    if baseline is not None:
        write_audit_record(
            current_user.username, "tm.baseline.created",
            f"{project.code}: automatic plan baseline {baseline.name}",
            actor_user=current_user, object_type="baseline",
            object_id=baseline.id, project_id=project.id)


def _apply_valid_build_transition(project, plan, build, action, valid_close):
    reason, response = _build_transition_reason(project, plan)
    if response is not None:
        return response
    signature_auth = None
    baseline_signature_auth = None
    if valid_close:
        signature_auth, baseline_signature_auth, response = (
            _prepare_build_close_signatures(project, plan, build))
        if response is not None:
            return response
    before = build.state
    baseline = None
    if valid_close:
        baseline, response = _close_build_state(
            project, plan, build, baseline_signature_auth)
        if response is not None:
            return response
    else:
        build.state = TMBuildState.OPEN
    after = build.state
    if valid_close:
        _sign_build_closure(project, build, signature_auth)
    _write_build_transition_records(
        project, plan, build, action, before, after, reason, baseline)
    db.session.commit()
    flash(f"Build {build.state.label.lower()}.", "info")
    return _plan_detail_redirect(project, plan)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/builds/<build_id>/state",
             methods=["POST"])
@login_required
def build_state(project_id, plan_id, build_id):
    """BLD-02: closing locks results; reopening requires Test Manager."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    build = db.session.get(TMBuild, build_id)
    if build is None or build.plan_id != plan.id:
        abort(404)
    if not can(current_user, project, PLANS_EDIT_PERMISSION):
        abort(403)
    action, valid_close, response = _validated_build_action(
        project, plan, build)
    if response is not None:
        return response
    return _apply_valid_build_transition(
        project, plan, build, action, valid_close)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/builds/<build_id>/active",
             methods=["POST"])
@login_required
def build_active(project_id, plan_id, build_id):
    """BLD-02/05: Active controls picker and latest-build visibility
    independently of Open/Closed; every flag change is audited."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    build = db.session.get(TMBuild, build_id)
    if build is None or build.plan_id != plan.id:
        abort(404)
    if not can(current_user, project, PLANS_EDIT_PERMISSION):
        abort(403)
    if object_has_signature("build", build.id):
        flash("This build has electronic signatures. Its signed content is "
              "immutable; lifecycle state transitions remain available.",
              "error")
        return _plan_detail_redirect(project, plan)
    before = build.active
    build.active = not build.active
    record_audit(current_user.username,
                 "tm.build." + ("activated" if build.active else "deactivated"),
                 f"{plan.identifier}: {build.name} active "
                 f"{before} -> {build.active}")
    flash(f"Build {'activated' if build.active else 'deactivated'}."
          + ("" if build.active else " Hidden from execution pickers and"
             " latest-build defaults; all data is kept and reports still"
             " include it unless filtered out."), "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT, project_id=project.id,
                            plan_id=plan.id))
