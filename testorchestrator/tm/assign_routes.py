"""Assignment routes (§7.11): assign/reassign/unassign, my list, workload."""

from datetime import date

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import User, record_audit
from . import tm_bp
from .assign_models import TMAssignment, assignment_for
from .exec_models import TMExecution, effective_execution
from .models import (TMBuild, TMPlan, TMPlanEntry, TMProject,
                     TMProjectStatus, TMTestCase)
from .permissions import can, can_view_project
from .plan_routes import _get_plan_or_404
from .routes import _get_project_or_404


def _assignable_users(project):
    """Project members (plus admins) with execute capability."""
    users = []
    for u in User.query.filter_by(is_active=True).all():
        if can(u, project, "execute"):
            users.append(u)
    return users


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/assign",
             methods=["POST"])
@login_required
def assign(project_id, plan_id):
    """ASG-01/05: assign or reassign entries (single or selection) to a
    user per build and platform; audited."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not can(current_user, project, "assignments.manage") \
            or plan.is_readonly or project.is_readonly:
        abort(403)
    build = db.session.get(TMBuild, request.form.get("build_id"))
    if build is None or build.plan_id != plan.id:
        abort(404)
    user = db.session.get(User, request.form.get("user_id", type=int) or 0)
    if user is None or not can(user, project, "execute"):
        flash("Choose a user with execution rights in this project.",
              "error")
        return redirect(url_for("tm.execute_view", project_id=project.id,
                                plan_id=plan.id, build=build.id))
    platform_id = request.form.get("platform_id") or None
    due = (request.form.get("due_date") or "").strip()[:10]
    count = 0
    for case_id in request.form.getlist("case_ids"):
        entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                            case_id=case_id).first()
        if entry is None or entry.detached:
            continue
        row = assignment_for(entry.id, build.id, platform_id)
        action = "reassigned" if row else "assigned"
        if row is None:
            row = TMAssignment(entry_id=entry.id, build_id=build.id,
                               platform_id=platform_id)
            db.session.add(row)
        row.user_id = user.id
        row.due_date = due
        row.assigned_by = current_user.username
        count += 1
    db.session.commit()
    if count:
        record_audit(current_user.username, f"tm.assign.{action}",
                     f"{plan.identifier}: {count} entries -> "
                     f"{user.username}")
        flash(f"{count} case{'s' if count != 1 else ''} assigned to "
              f"{user.username}.", "info")
    return redirect(url_for("tm.execute_view", project_id=project.id,
                            plan_id=plan.id, build=build.id,
                            platform=platform_id or ""))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/unassign",
             methods=["POST"])
@login_required
def unassign(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not can(current_user, project, "assignments.manage") \
            or plan.is_readonly:
        abort(403)
    row = db.session.get(TMAssignment, request.form.get("assignment_id"))
    if row is not None:
        entry = db.session.get(TMPlanEntry, row.entry_id)
        if entry is None or entry.plan_id != plan.id:
            abort(404)
        db.session.delete(row)
        db.session.commit()
        record_audit(current_user.username, "tm.assign.removed",
                     f"{plan.identifier}: entry {row.entry_id[:8]}")
        flash("Assignment removed.", "info")
    return redirect(url_for("tm.execute_view", project_id=project.id,
                            plan_id=plan.id,
                            build=request.form.get("build_id") or ""))


# ---------- my assigned executions (ASG-03) + workload (ASG-04) ----------


def my_assignments(user, plan_id=None):
    rows = []
    q = TMAssignment.query.filter_by(user_id=user.id)
    for a in q.all():
        entry = db.session.get(TMPlanEntry, a.entry_id)
        if entry is None or entry.detached:
            continue
        plan = db.session.get(TMPlan, entry.plan_id)
        if plan is None or plan.status.value in ("archived",):
            continue
        project = db.session.get(TMProject, plan.project_id)
        if project is None or project.status == TMProjectStatus.ARCHIVED \
                or not can_view_project(user, project):
            continue
        if plan_id and plan.id != plan_id:
            continue
        case = db.session.get(TMTestCase, entry.case_id)
        build = db.session.get(TMBuild, a.build_id)
        eff = effective_execution(plan.id, entry.case_id, a.build_id,
                                  a.platform_id)
        rows.append({
            "assignment": a, "entry": entry, "plan": plan, "case": case,
            "project": project, "build": build,
            "version": case.version_row() if case else None,
            "effective": eff,
            "overdue": bool(a.due_date and eff is None
                            and a.due_date < date.today().isoformat()),
        })
    rows.sort(key=lambda r: (r["assignment"].due_date or "9999",
                             r["plan"].identifier))
    return rows


@tm_bp.route("/my-executions")
@login_required
def my_executions():
    """ASG-03: the assignee's personal execution list."""
    rows = my_assignments(current_user,
                          plan_id=request.args.get("plan") or None)
    status_f = (request.args.get("status") or "").strip()
    if status_f == "not run":
        rows = [r for r in rows if r["effective"] is None]
    elif status_f:
        rows = [r for r in rows if r["effective"] is not None
                and r["effective"].status.value == status_f]
    plans = sorted({r["plan"].identifier: r["plan"].id for r in rows}
                   .items())
    return render_template("tm/my_executions.html", rows=rows, plans=plans,
                           args=request.args)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/workload")
@login_required
def workload(project_id, plan_id):
    """ASG-04: per user — assigned/completed/remaining, estimated
    remaining time when estimates exist."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    per_user = {}
    for a in TMAssignment.query.all():
        entry = db.session.get(TMPlanEntry, a.entry_id)
        if entry is None or entry.plan_id != plan.id or entry.detached:
            continue
        user = db.session.get(User, a.user_id)
        name = user.username if user else str(a.user_id)
        slot = per_user.setdefault(
            name, {"assigned": 0, "completed": 0, "remaining": 0,
                   "estimate_minutes": 0})
        slot["assigned"] += 1
        eff = effective_execution(plan.id, entry.case_id, a.build_id,
                                  a.platform_id)
        if eff is not None:
            slot["completed"] += 1
        else:
            slot["remaining"] += 1
            case = db.session.get(TMTestCase, entry.case_id)
            if case is not None and case.estimated_minutes:
                slot["estimate_minutes"] += int(case.estimated_minutes)
    rows = [{"user": k, **v} for k, v in sorted(per_user.items())]
    return render_template("tm/workload.html", project=project, plan=plan,
                           rows=rows)
