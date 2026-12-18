"""REP-41 optional Home-page widget and module-dashboard aggregation.

The projections here are deliberately read-only applications of existing
assignment, plan-visibility, latest-effective execution and requirement
coverage semantics. They do not introduce a second permission model, a new
result definition, or persisted user preferences.
"""

from datetime import date

from sqlalchemy import and_, func, or_

from ..extensions import db
from .assign_models import TMAssignment
from .dashboard import (_build_metrics, _build_sort_key,
                        metrics_from_result_counts)
from .exec_models import (NOT_RUN_STATUS, TMExecution, TMResultStatus,
                          effective_results_for_build, execution_order_clause,
                          execution_order_key)
from .milestones import latest_active_build
from .models import (TMBuild, TMPlan, TMPlanEntry, TMPlanStatus, TMPlatform,
                     TMProject, TMProjectMember, TMProjectStatus, TMReqCaseLink,
                     TMRequirement, TMRequirementStatus, TMTestCase,
                     TMTestCaseVersion, plan_visible_to, role_in_plan,
                     tm_setting)
from .permissions import can_view_project, role_in_project

HOME_ROW_LIMIT = 8
HOME_PROJECT_LIMIT = 12


def home_widget_settings() -> dict:
    """Administrator-controlled REP-41 widget switches."""
    return {
        "tester": (tm_setting("home.tester_metrics", "0") or "0") == "1",
        "plan": (tm_setting("home.plan_metrics", "0") or "0") == "1",
    }


def tester_widget_context(user) -> dict:
    """Open-assignment metrics for the signed-in user."""
    from .assign_routes import my_assignments
    rows = [row for row in my_assignments(user)
            if plan_visible_to(user, row["plan"])]
    platform_ids = {row["assignment"].platform_id for row in rows
                    if row["assignment"].platform_id}
    platforms = {row.id: row for row in TMPlatform.query.filter(
        TMPlatform.id.in_(platform_ids)).all()} if platform_ids else {}
    for row in rows:
        row["platform"] = platforms.get(row["assignment"].platform_id)
    open_rows = [row for row in rows if row["effective"] is None]
    completed_rows = [row for row in rows if row["effective"] is not None]
    today = date.today().isoformat()
    overdue_rows = [row for row in open_rows
                    if row["assignment"].due_date
                    and row["assignment"].due_date < today]
    status_counts = {status.value: 0 for status in TMResultStatus}
    for row in completed_rows:
        status_counts[row["effective"].status.value] += 1
    return {
        "assigned_total": len(rows),
        "open_total": len(open_rows),
        "completed_total": len(completed_rows),
        "overdue_total": len(overdue_rows),
        "status_counts": status_counts,
        "open_rows": open_rows[:6],
        "more_open": max(0, len(open_rows) - 6),
    }


def home_project_sets(user):
    """Return (member projects, all visible projects) for the home page.

    Member projects preserve HOME-01's "projects I belong to" meaning. The
    wider visible set additionally contains internal-visibility projects and
    is used only for read-only cross-project glance projections. Private
    projects remain member-only and archived projects stay hidden.
    """
    rows = TMProject.query.filter(
        TMProject.status != TMProjectStatus.ARCHIVED
    ).order_by(TMProject.name).all()
    visible = [project for project in rows if can_view_project(user, project)]
    if getattr(user, "is_admin", False):
        return visible, visible
    member_ids = {row.project_id for row in TMProjectMember.query.filter_by(
        user_id=user.id).all()}
    members = [project for project in visible if project.id in member_ids]
    return members, visible


def _visible_plan_references(user, projects, active_only=False):
    refs = []
    for project in projects:
        query = TMPlan.query.filter_by(project_id=project.id)
        if active_only:
            query = query.filter(TMPlan.status == TMPlanStatus.ACTIVE)
        else:
            query = query.filter(TMPlan.status != TMPlanStatus.ARCHIVED)
        for plan in query.order_by(TMPlan.identifier).all():
            if plan_visible_to(user, plan):
                refs.append({"project": project, "plan": plan})
    return refs


def _acc32_restricted(user, project, plan) -> bool:
    """Whether ACC-32 applies through the effective ACC-31 plan role."""
    if getattr(user, "is_admin", False) or not project.opt_tester_assigned_only:
        return False
    project_role = role_in_project(user, project.id)
    return role_in_plan(user, plan, project_role) == "tester"


def _empty_counts():
    return {NOT_RUN_STATUS: 0, "passed": 0, "failed": 0,
            "blocked": 0, "skipped": 0, "total": 0}


def _assigned_result_counts(user, plan, build):
    """Canonical counts reduced to the user's exact assigned units.

    Assignments are entry+build+platform rows. Counting those rows — rather
    than whole entries — prevents a restricted Tester from receiving aggregate
    information about execution units the ACC-32 execution screen hides.
    """
    counts = _empty_counts()
    platforms = [platform.id for platform in plan.platforms] or [None]
    assignments = TMAssignment.query.join(
        TMPlanEntry, TMAssignment.entry_id == TMPlanEntry.id).filter(
        TMPlanEntry.plan_id == plan.id,
        TMAssignment.user_id == user.id,
        TMAssignment.build_id == build.id).all()
    entries = {entry.id: entry for entry in plan.entries}
    results = effective_results_for_build(plan, build.id)
    for assignment in assignments:
        entry = entries.get(assignment.entry_id)
        if entry is None or entry.detached:
            continue
        platform_id = assignment.platform_id
        if platform_id not in platforms:
            continue
        status = results.get((entry.case_id, platform_id), NOT_RUN_STATUS)
        counts[status if status in counts else NOT_RUN_STATUS] += 1
        counts["total"] += 1
    return counts


def _metrics_for_user(user, project, plan, build):
    if build is None:
        return _build_metrics(plan, None)
    if _acc32_restricted(user, project, plan):
        return metrics_from_result_counts(
            _assigned_result_counts(user, plan, build))
    return _build_metrics(plan, build)


def visible_plan_metric_rows(user, projects):
    """Latest-active-build metrics for active plans visible to the user."""
    rows = []
    for ref in _visible_plan_references(user, projects, active_only=True):
        project = ref["project"]
        plan = ref["plan"]
        build = latest_active_build(plan)
        restricted = _acc32_restricted(user, project, plan)
        metrics = _metrics_for_user(user, project, plan, build)
        rows.append({
            "project": project,
            "plan": plan,
            "build": build,
            "scope": "assigned" if restricted else "plan",
            **metrics,
        })
    rows.sort(key=lambda row: (row["plan"].planned_end or "9999-12-31",
                               row["project"].name,
                               row["plan"].identifier))
    return rows


def plan_widget_from_metric_rows(rows, limit=HOME_ROW_LIMIT) -> dict:
    """Bounded plan-progress widget projection with an honest row count."""
    return {
        "rows": rows[:limit],
        "total": len(rows),
        "more_count": max(0, len(rows) - limit),
        "limited": len(rows) > limit,
    }


def plan_widget_context(user, projects) -> dict:
    """Latest-build progress rows for active visible plans."""
    return plan_widget_from_metric_rows(visible_plan_metric_rows(user, projects))


def _execution_dimension_rows(executions, refs):
    case_ids = {row.case_id for row in executions}
    version_ids = {row.case_version_id for row in executions}
    build_ids = {row.build_id for row in executions}
    cases = {row.id: row for row in TMTestCase.query.filter(
        TMTestCase.id.in_(case_ids)).all()} if case_ids else {}
    versions = {row.id: row for row in TMTestCaseVersion.query.filter(
        TMTestCaseVersion.id.in_(version_ids)).all()} if version_ids else {}
    builds = {row.id: row for row in TMBuild.query.filter(
        TMBuild.id.in_(build_ids)).all()} if build_ids else {}
    ref_map = {ref["plan"].id: ref for ref in refs}
    rows = []
    for execution in executions:
        ref = ref_map.get(execution.plan_id)
        if ref is None:
            continue
        rows.append({
            "execution": execution,
            "project": ref["project"],
            "plan": ref["plan"],
            "case": cases.get(execution.case_id),
            "version": versions.get(execution.case_version_id),
            "build": builds.get(execution.build_id),
        })
    return rows


def _restricted_recent_executions(user, plan_ids, limit):
    platform_match = or_(
        TMAssignment.platform_id == TMExecution.platform_id,
        and_(TMAssignment.platform_id.is_(None),
             TMExecution.platform_id.is_(None)))
    return TMExecution.query.join(
        TMPlanEntry,
        and_(TMPlanEntry.plan_id == TMExecution.plan_id,
             TMPlanEntry.case_id == TMExecution.case_id)).join(
        TMAssignment,
        and_(TMAssignment.entry_id == TMPlanEntry.id,
             TMAssignment.build_id == TMExecution.build_id,
             platform_match,
             TMAssignment.user_id == user.id)).filter(
        TMExecution.plan_id.in_(plan_ids),
        TMPlanEntry.detached.is_(False)).order_by(
        *execution_order_clause(descending=True)).limit(limit).all()


def recent_execution_context(user, projects, limit=HOME_ROW_LIMIT,
                             exclude_assigned=False):
    """Recent immutable execution rows without widening plan visibility."""
    refs = _visible_plan_references(user, projects)
    unrestricted = []
    restricted = []
    for ref in refs:
        target = restricted if _acc32_restricted(
            user, ref["project"], ref["plan"]) else unrestricted
        target.append(ref["plan"].id)
    executions = []
    if unrestricted:
        executions.extend(TMExecution.query.filter(
            TMExecution.plan_id.in_(unrestricted)).order_by(
            *execution_order_clause(descending=True)).limit(limit).all())
    if restricted:
        executions.extend(_restricted_recent_executions(
            user, restricted, limit))
    plan_ids = [ref["plan"].id for ref in refs]
    assigned_rows = []
    if exclude_assigned and plan_ids:
        assigned_rows = db.session.query(
            TMPlanEntry.plan_id, TMPlanEntry.case_id, TMAssignment.build_id,
            TMAssignment.platform_id).join(
            TMPlanEntry, TMAssignment.entry_id == TMPlanEntry.id).filter(
            TMAssignment.user_id == user.id,
            TMPlanEntry.plan_id.in_(plan_ids)).all()
    assigned_units = {(plan_id, case_id, build_id, platform_id)
                      for plan_id, case_id, build_id, platform_id
                      in assigned_rows}
    restricted_ids = set(restricted)
    executions = [row for row in executions
                  if row.plan_id in restricted_ids
                  or (row.plan_id, row.case_id, row.build_id,
                      row.platform_id) not in assigned_units]
    executions.sort(key=execution_order_key, reverse=True)
    return _execution_dimension_rows(executions[:limit], refs)


def _uncovered_requirement_query(project):
    return TMRequirement.query.outerjoin(
        TMReqCaseLink,
        TMReqCaseLink.requirement_id == TMRequirement.id).filter(
        TMRequirement.project_id == project.id,
        TMRequirement.status != TMRequirementStatus.NOT_TESTABLE,
        TMReqCaseLink.requirement_id.is_(None)).order_by(
        TMRequirement.identifier)


def uncovered_requirements_context(projects, limit=6):
    """Bounded uncovered-requirement highlight projection per visible project."""
    projects = [project for project in projects if project.opt_requirements]
    project_ids = [project.id for project in projects]
    empty = {"rows": [], "projects": [], "by_project": {},
             "total_uncovered": 0, "project_count": 0}
    if not project_ids:
        return empty

    testable_counts = dict(db.session.query(
        TMRequirement.project_id, func.count(TMRequirement.id)).filter(
        TMRequirement.project_id.in_(project_ids),
        TMRequirement.status != TMRequirementStatus.NOT_TESTABLE)
        .group_by(TMRequirement.project_id).all())
    covered_counts = dict(db.session.query(
        TMRequirement.project_id,
        func.count(func.distinct(TMReqCaseLink.requirement_id))).join(
        TMReqCaseLink,
        TMReqCaseLink.requirement_id == TMRequirement.id).filter(
        TMRequirement.project_id.in_(project_ids),
        TMRequirement.status != TMRequirementStatus.NOT_TESTABLE)
        .group_by(TMRequirement.project_id).all())

    summaries = []
    for project in projects:
        total = int(testable_counts.get(project.id, 0))
        covered = int(covered_counts.get(project.id, 0))
        uncovered = max(0, total - covered)
        percent = round(100 * covered / total) if total else None
        summaries.append({
            "project": project,
            "total": total,
            "covered": covered,
            "uncovered": uncovered,
            "percent": percent,
        })
    summaries.sort(key=lambda row: (-row["uncovered"],
                                    row["project"].name.lower()))

    rows = []
    for summary in summaries:
        if len(rows) >= limit:
            break
        if not summary["uncovered"]:
            continue
        remaining = min(2, limit - len(rows))
        for req in _uncovered_requirement_query(summary["project"]).limit(
                remaining).all():
            rows.append({
                "project": summary["project"],
                "requirement": req,
                "version": req.version_row(),
            })

    return {
        "rows": rows,
        "projects": [row for row in summaries if row["total"]][:5],
        "by_project": {row["project"].id: row for row in summaries},
        "total_uncovered": sum(row["uncovered"] for row in summaries),
        "project_count": sum(1 for row in summaries if row["uncovered"]),
    }


def project_health_context(projects, plan_metric_rows, uncovered,
                           limit=HOME_PROJECT_LIMIT) -> dict:
    """Bounded HOME-01 project cards using existing health indicators."""
    project_ids = [project.id for project in projects]
    case_counts = dict(db.session.query(
        TMTestCase.project_id, func.count(TMTestCase.id)).filter(
        TMTestCase.project_id.in_(project_ids)).group_by(
        TMTestCase.project_id).all()) if project_ids else {}
    plans_by_project = {}
    for row in plan_metric_rows:
        plans_by_project.setdefault(row["project"].id, []).append(row)

    rows = []
    for project in projects:
        plan_rows = plans_by_project.get(project.id, [])
        build_rows = [row for row in plan_rows if row["build"] is not None]
        latest = max(build_rows,
                     key=lambda row: _build_sort_key(row["build"]),
                     default=None)
        coverage = uncovered["by_project"].get(project.id, {
            "covered": 0, "total": 0, "uncovered": 0, "percent": None})
        rows.append({
            "project": project,
            "case_count": int(case_counts.get(project.id, 0)),
            "active_plan_count": len(plan_rows),
            "latest_pass_rate": latest["pass_rate"] if latest else None,
            "coverage": coverage,
        })
    return {
        "rows": rows[:limit],
        "total": len(rows),
        "more_count": max(0, len(rows) - limit),
        "limited": len(rows) > limit,
    }
