"""Manual execution screen and result recording (spec §7.10)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .exec_models import (TMExecution, TMExecutionStep, TMResultOrigin,
                          TMResultStatus, effective_execution,
                          executions_for, previous_results, within_grace)
from .models import (TMBuild, TMBuildState, TMInventoryItem, TMPlanEntry,
                     TMTestCase, TMTestCaseVersion)
from .permissions import can, role_in_project
from .plan_routes import _get_plan_or_404, plan_progress  # noqa: F401
from .routes import _get_project_or_404

STATUSES = [s.value for s in TMResultStatus]


def _exec_ctx(project, plan, build, platform_id):
    entries = []
    for e in plan.entries:
        if e.detached:
            continue
        case = db.session.get(TMTestCase, e.case_id)
        eff = effective_execution(plan.id, e.case_id, build.id, platform_id)
        prio = None
        if project.opt_prioritization and case is not None:
            from .models import priority_of
            prio = priority_of(case, e)  # PRI-03: shown in execution
        entries.append({
            "entry": e, "case": case, "priority": prio,
            "version": db.session.get(TMTestCaseVersion,
                                      e.pinned_version_id),
            "effective": eff,
            "history": executions_for(plan.id, e.case_id, build.id,
                                      platform_id)[:5],
        })
    return entries


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/execute")
@login_required
def execute_view(project_id, plan_id):
    """EXE-01: the execution view — plan entries for the chosen build and
    platform with effective-status icons and a run panel per case."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    builds = plan.builds
    # BLD-01 (delta): inactive builds are hidden from selection lists; a
    # deep link to one still works (it is appended to the selector).
    active_builds = [b for b in builds if b.active]
    # the default is the last active build — never an inactive one
    build_id = request.args.get("build") or (
        active_builds[-1].id if active_builds else "")
    sel_builds = list(active_builds)
    if build_id and all(b.id != build_id for b in sel_builds):
        extra = db.session.get(TMBuild, build_id)
        if extra is not None and extra.plan_id == plan.id:
            sel_builds.append(extra)
    build = db.session.get(TMBuild, build_id) if build_id else None
    platform_id = request.args.get("platform") or None
    platforms = plan.platforms
    entries, prev = [], {}
    if build is not None and build.plan_id == plan.id:
        entries = _exec_ctx(project, plan, build, platform_id)
        prev = previous_results(plan, build)
    # EXE-01 filters: text/status/importance
    q = (request.args.get("q") or "").strip().lower()
    status_f = (request.args.get("status") or "").strip()
    if q:
        entries = [r for r in entries if q in (
            r["case"].identifier.lower() + " " +
            (r["version"].title.lower() if r["version"] else ""))]
    if status_f == "not run":
        entries = [r for r in entries if r["effective"] is None]
    elif status_f:
        entries = [r for r in entries if r["effective"] is not None
                   and r["effective"].status.value == status_f]
    from .assign_models import assignment_for
    from .assign_routes import _assignable_users
    for r in entries:
        r["assignment"] = assignment_for(r["entry"].id, build.id,
                                         platform_id) if build else None
    # ACC-32: with the project option on, Testers see only entries
    # assigned to them; other roles are unaffected
    if project.opt_tester_assigned_only and build is not None:
        from .permissions import role_in_project as _rip
        if _rip(current_user, project.id) == "tester":
            mine = set()
            for r in entries:
                a = r.get("assignment")
                if a is not None and a.user_id == current_user.id:
                    mine.add(r["entry"].id)
            entries = [r for r in entries if r["entry"].id in mine]

    inventory_items = []
    if project.opt_inventory:
        inventory_items = TMInventoryItem.query.filter_by(
            project_id=project.id, active=True).order_by(
            TMInventoryItem.name).all()

    # CF-01/03 (delta): execution-type custom fields — shown per the
    # visibility flag, editable in the run panel when flagged
    cf_exec, cf_exec_edit = [], []
    try:
        from .cf_routes import fields_for, parse_options
        for f in fields_for(project.id, "execution"):
            if not f.show_in_execution:
                continue
            row = {"field": f, "options": parse_options(f)}
            cf_exec.append(row)
            if f.editable_in_execution:
                cf_exec_edit.append(f)
    except ImportError:
        pass
    execution_ids = [h.id for row in entries for h in row.get("history", [])]
    execution_step_ids = [
        step.id for row in entries for h in row.get("history", [])
        for step in h.step_results]
    from .attachment_routes import attachment_map
    execution_attachment_map = attachment_map(
        current_user, project, "execution", execution_ids)
    execution_step_attachment_map = attachment_map(
        current_user, project, "execution_step", execution_step_ids)
    return render_template(
        "tm/execute.html", project=project, plan=plan, builds=sel_builds,
        cf_exec=cf_exec, inventory_items=inventory_items,
        execution_attachment_map=execution_attachment_map,
        execution_step_attachment_map=execution_step_attachment_map,
        assignable=_assignable_users(project),
        can_assign=can(current_user, project, "assignments.manage")
        and not plan.is_readonly,
        build=build, platforms=platforms, platform_id=platform_id,
        entries=entries, prev=prev, statuses=STATUSES,
        can_execute=can(current_user, project, "execute")
        and not plan.is_readonly
        and build is not None and build.state == TMBuildState.OPEN,
        args=request.args)


def _inventory_from_form(project):
    """Validate the optional INV-03 run-on reference.

    Returns (item, error). Blank means no reference; inactive, foreign or
    missing items are rejected rather than silently dropped.
    """
    raw = (request.form.get("inventory_item_id") or "").strip()
    if not raw:
        return None, None
    if not project.opt_inventory:
        return None, "Inventory is disabled for this project."
    item = db.session.get(TMInventoryItem, raw)
    if item is None or item.project_id != project.id:
        return None, "Choose an inventory item from this project."
    if not item.active:
        return None, "Inactive inventory items cannot be selected for new executions."
    return item, None


def _validate_recordable(project, plan, build):
    if plan.is_readonly:
        flash("The plan is read-only.", "error")
        return False
    if build is None or build.plan_id != plan.id:
        abort(404)
    if build.state != TMBuildState.OPEN:
        flash("Only Open builds accept new executions (BLD-02).", "error")
        return False
    if not can(current_user, project, "execute"):
        abort(403)
    return True


@tm_bp.route(
    "/projects/<project_id>/plans/<plan_id>/execute/<case_id>/record",
    methods=["POST"])
@login_required
def record_result(project_id, plan_id, case_id):
    """EXE-05/07: record a result — always a new row unless it corrects
    the executor's own latest record inside the grace window (EXE-08)."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    build = db.session.get(TMBuild, request.form.get("build_id"))
    if not _validate_recordable(project, plan, build):
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id))
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                        case_id=case_id).first()
    if entry is None or entry.detached:
        abort(404)
    status = request.form.get("status")
    if status not in STATUSES:
        abort(400)
    platform_id = request.form.get("platform_id") or None
    inventory_item, inventory_error = _inventory_from_form(project)
    if inventory_error:
        flash(inventory_error, "error")
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id, build=build.id,
                                platform=platform_id or ""))
    notes = (request.form.get("notes") or "").strip()
    try:
        duration = int(request.form.get("duration") or 0) or None
    except ValueError:
        duration = None
    correct = request.form.get("correct") == "1"
    latest = effective_execution(plan.id, case_id, build.id, platform_id)
    if correct and latest is not None \
            and latest.executor == current_user.username \
            and latest.origin == TMResultOrigin.MANUAL \
            and within_grace(latest):
        # EXE-08: in-place correction, audited with old and new value
        old = latest.status.value
        latest.status = TMResultStatus(status)
        latest.notes = notes
        latest.duration_seconds = duration
        latest.corrections += 1
        db.session.commit()
        record_audit(current_user.username, "tm.execution.corrected",
                     f"{plan.identifier}/{entry.case_id[:8]}: "
                     f"{old} -> {status}")
        flash(f"Result corrected ({old} → {status}).", "info")
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id, build=build.id,
                                platform=platform_id or ""))
    if correct and latest is not None and not within_grace(latest) \
            and role_in_project(current_user, project.id) not in \
            ("admin", "test_manager"):
        flash("The correction window has passed — a new execution record "
              "is created instead.", "info")
    exe = TMExecution(
        plan_id=plan.id, case_id=case_id, build_id=build.id,
        platform_id=platform_id, case_version_id=entry.pinned_version_id,
        inventory_item_id=inventory_item.id if inventory_item else None,
        status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
        executor=current_user.username, duration_seconds=duration,
        notes=notes)
    db.session.add(exe)
    db.session.flush()
    # CF-03 (delta): execution custom fields editable during execution
    try:
        from .cf_routes import fields_for, save_values
        cf_fields = [f for f in fields_for(project.id, "execution")
                     if f.editable_in_execution]
        if cf_fields:
            err = save_values("execution", exe.id, cf_fields, request.form)
            if err:
                db.session.rollback()
                flash(err, "error")
                return redirect(url_for(
                    "tm.execute_view", project_id=project.id,
                    plan_id=plan.id, build=build.id,
                    platform=platform_id or ""))
    except ImportError:
        pass
    # EXE-04: step-level results keyed by position
    actuals = request.form.getlist("step_actual")
    for pos, st in enumerate(request.form.getlist("step_status")):
        if st in STATUSES:
            db.session.add(TMExecutionStep(
                execution_id=exe.id, position=pos,
                status=TMResultStatus(st),
                actual=actuals[pos][:2000] if pos < len(actuals) else ""))
    db.session.commit()
    record_audit(current_user.username, "tm.execution.recorded",
                 f"{plan.identifier}: {status}")
    flash(f"Result recorded: {status}.", "info")
    return redirect(url_for("tm.execute_view", project_id=project.id,
                            plan_id=plan.id, build=build.id,
                            platform=platform_id or ""))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/execute/bulk",
             methods=["POST"])
@login_required
def bulk_record(project_id, plan_id):
    """EXE-06: same result for several selected cases, mandatory note,
    one execution record per case."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    build = db.session.get(TMBuild, request.form.get("build_id"))
    if not _validate_recordable(project, plan, build):
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id))
    status = request.form.get("status")
    notes = (request.form.get("notes") or "").strip()
    if status not in STATUSES:
        abort(400)
    if not notes:
        flash("Bulk execution requires a note.", "error")
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id, build=build.id))
    platform_id = request.form.get("platform_id") or None
    inventory_item, inventory_error = _inventory_from_form(project)
    if inventory_error:
        flash(inventory_error, "error")
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id, build=build.id,
                                platform=platform_id or ""))
    count = 0
    for case_id in request.form.getlist("case_ids"):
        entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                            case_id=case_id).first()
        if entry is None or entry.detached:
            continue
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case_id, build_id=build.id,
            platform_id=platform_id,
            case_version_id=entry.pinned_version_id,
            inventory_item_id=inventory_item.id if inventory_item else None,
            status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
            executor=current_user.username, notes=notes))
        count += 1
    db.session.commit()
    record_audit(current_user.username, "tm.execution.bulk",
                 f"{plan.identifier}: {count}x {status}")
    flash(f"Bulk result recorded for {count} cases.", "info")
    return redirect(url_for("tm.execute_view", project_id=project.id,
                            plan_id=plan.id, build=build.id,
                            platform=platform_id or ""))
