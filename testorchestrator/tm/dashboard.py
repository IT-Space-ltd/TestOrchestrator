"""Project dashboard aggregate helpers (PRJ-10 / UIX-12)."""

from collections import Counter
from datetime import datetime

from ..extensions import db
from .exec_models import (NOT_RUN_STATUS, TMExecution, TMResultStatus,
                          execution_order_clause, result_counts_for_build)
from .milestones import latest_active_build
from .models import (TMBuild, TMBuildState, TMMainStatus, TMPlanStatus,
                     TMReqCaseLink, TMRequirement, TMRequirementStatus,
                     TMTestCase, TMTestCaseVersion)


def metrics_from_result_counts(result_counts):
    """Shared progress/pass-rate projection of canonical result counts."""
    total = result_counts["total"]
    executed = total - result_counts[NOT_RUN_STATUS]
    scored = sum(result_counts[status.value] for status in TMResultStatus
                 if status != TMResultStatus.SKIPPED)
    pass_rate = round(100 * result_counts[TMResultStatus.PASSED.value] / scored) \
        if scored else None
    progress = round(100 * executed / total) if total else 0
    return {"total": total, "executed": executed,
            "passed": result_counts[TMResultStatus.PASSED.value],
            "blocked": result_counts[TMResultStatus.BLOCKED.value],
            "failed": result_counts[TMResultStatus.FAILED.value],
            "skipped": result_counts[TMResultStatus.SKIPPED.value],
            "not_run": result_counts[NOT_RUN_STATUS],
            "progress": progress, "pass_rate": pass_rate}


def _build_metrics(plan, build, entries=None):
    """Latest-effective progress and pass-rate metrics for one build."""
    if build is None:
        return metrics_from_result_counts({
            "total": 0, NOT_RUN_STATUS: 0, "passed": 0, "failed": 0,
            "blocked": 0, "skipped": 0})
    return metrics_from_result_counts(
        result_counts_for_build(plan, build.id, entries=entries))


def _build_sort_key(build):
    return (build.created_at or datetime.min, build.name or "", build.id)


def requirement_coverage_summary(project):
    """REQ-05 coverage headline without materialising every coverage row."""
    requirements = TMRequirement.query.filter_by(project_id=project.id).all()
    linked_ids = {row.requirement_id for row in TMReqCaseLink.query.join(
        TMRequirement,
        TMReqCaseLink.requirement_id == TMRequirement.id).filter(
        TMRequirement.project_id == project.id).all()}
    testable = [req for req in requirements
                if req.status != TMRequirementStatus.NOT_TESTABLE]
    covered = sum(1 for req in testable if req.id in linked_ids)
    total = len(testable)
    percent = round(100 * covered / total) if total else None
    return {"covered": covered, "total": total, "percent": percent,
            "not_testable": len(requirements) - total,
            "uncovered": total - covered}


def _build_trend_rows(plan, builds):
    """Recent build rows with at least one effective execution."""
    rows = []
    for build in reversed(builds[-8:]):
        build_metrics = _build_metrics(plan, build)
        if build_metrics["executed"]:
            rows.append({
                "plan": plan,
                "build": build,
                "label": f"{plan.identifier} · {build.name}",
                **build_metrics,
            })
    return rows


def _plan_and_build_rows(plans):
    """Per-plan latest metrics plus the bounded pass-trend build rows."""
    plan_rows = []
    build_rows = []
    open_build_count = 0
    latest_active_build_key = None
    latest_active_metrics = {"pass_rate": None}
    for plan in plans:
        builds = sorted(plan.builds, key=_build_sort_key)
        open_builds = [build for build in builds
                       if build.state == TMBuildState.OPEN and build.active]
        open_build_count += len(open_builds)
        latest_build = latest_active_build(plan)
        metrics = _build_metrics(plan, latest_build)
        if plan.status == TMPlanStatus.ACTIVE and latest_build is not None:
            key = _build_sort_key(latest_build)
            if latest_active_build_key is None or key > latest_active_build_key:
                latest_active_build_key = key
                latest_active_metrics = metrics
        plan_rows.append({
            "plan": plan,
            "build": latest_build,
            "open_builds": len(open_builds),
            **metrics,
        })
        build_rows.extend(_build_trend_rows(plan, builds))
    build_rows.sort(key=lambda row: _build_sort_key(row["build"]),
                    reverse=True)
    return (plan_rows, build_rows[:10], open_build_count,
            latest_active_metrics["pass_rate"])


def _latest_execution_rows(plans, cases):
    """Latest execution cards resolved against in-project dimension rows."""
    plan_ids = [plan.id for plan in plans]
    execution_rows = []
    if plan_ids:
        execution_rows = TMExecution.query.filter(
            TMExecution.plan_id.in_(plan_ids)).order_by(
            *execution_order_clause(descending=True)).limit(6).all()
    case_map = {case.id: case for case in cases}
    version_ids = [row.case_version_id for row in execution_rows]
    version_map = {row.id: row for row in TMTestCaseVersion.query.filter(
        TMTestCaseVersion.id.in_(version_ids)).all()} if version_ids else {}
    plan_map = {plan.id: plan for plan in plans}
    build_map = {build.id: build for plan in plans for build in plan.builds}
    return [{
        "execution": row,
        "case": case_map.get(row.case_id),
        "version": version_map.get(row.case_version_id),
        "plan": plan_map.get(row.plan_id),
        "build": build_map.get(row.build_id),
    } for row in execution_rows]


def project_dashboard_context(project, plans, milestone_chips):
    """Compute the PRJ-10 dashboard data for the visible plans.

    The dashboard intentionally uses latest-effective execution semantics
    rather than raw historical rows. Aggregates are bounded to active plan
    data and the latest executions list is database-limited, keeping the
    page useful on larger projects without introducing a second counting
    implementation.
    """
    cases = TMTestCase.query.filter_by(project_id=project.id).all()
    status_counts = Counter(case.status.value for case in cases)
    approved_count = sum(1 for case in cases
                         if case.status == TMMainStatus.APPROVED)

    active_plans = [plan for plan in plans
                    if plan.status == TMPlanStatus.ACTIVE]
    (plan_rows, build_rows, open_build_count,
     latest_pass_rate) = _plan_and_build_rows(plans)
    latest_executions = _latest_execution_rows(plans, cases)

    milestone_states = Counter(
        chip["current"]["state"] for chip in milestone_chips
        if chip.get("current") is not None)
    coverage = requirement_coverage_summary(project)
    return {
        "case_total": len(cases),
        "approved_count": approved_count,
        "case_status_counts": status_counts,
        "active_plan_count": len(active_plans),
        "open_build_count": open_build_count,
        "open_blocker_count": sum(
            row["blocked"] for row in plan_rows
            if row["plan"].status == TMPlanStatus.ACTIVE),
        "latest_pass_rate": latest_pass_rate,
        "coverage": coverage,
        "plan_rows": plan_rows,
        "pass_trend": build_rows,
        "latest_executions": latest_executions,
        "milestone_states": milestone_states,
    }
