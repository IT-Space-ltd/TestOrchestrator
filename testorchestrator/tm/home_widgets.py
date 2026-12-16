"""REP-41 optional Home-page widget aggregation.

The widgets are deliberately read-only projections of existing assignment,
plan-visibility and latest-effective execution semantics; they do not introduce
a second permission model or persisted user preference.
"""

from datetime import date

from .dashboard import _build_metrics
from .exec_models import TMResultStatus
from .models import TMPlan, TMPlanStatus, plan_visible_to, tm_setting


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
        "open_rows": open_rows[:5],
        "more_open": max(0, len(open_rows) - 5),
    }


def _latest_plan_build(plan):
    builds = sorted(plan.builds,
                    key=lambda build: (build.created_at, build.name,
                                       build.id))
    active = [build for build in builds if build.active]
    if active:
        return active[-1]
    if builds:
        return builds[-1]
    return None


def plan_widget_context(user, projects) -> list:
    """Latest-build progress rows for active plans visible in the user's
    home-page project set."""
    rows = []
    for project in projects:
        plans = TMPlan.query.filter_by(project_id=project.id).order_by(
            TMPlan.identifier).all()
        for plan in plans:
            if plan.status != TMPlanStatus.ACTIVE \
                    or not plan_visible_to(user, plan):
                continue
            build = _latest_plan_build(plan)
            metrics = _build_metrics(plan, build)
            not_run = max(0, metrics["total"] - metrics["executed"])
            rows.append({
                "project": project,
                "plan": plan,
                "build": build,
                "not_run": not_run,
                **metrics,
            })
    rows.sort(key=lambda row: (row["plan"].planned_end or "9999-12-31",
                               row["plan"].identifier))
    return rows
