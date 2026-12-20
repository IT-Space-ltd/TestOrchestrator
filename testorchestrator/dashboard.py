"""Dashboard aggregation — pure query helpers shared by the page and
the live-update JSON endpoint.

Metric definitions (all counts over real stored rows only):
- projects_total: projects visible to the requesting user
  (current_user.project_allowed — same scope as the Projects page).
- executions_active: state in ACTIVE_STATES (queued..cancel_requested);
  "active" means not yet terminal — it says nothing about test results.
- outcomes_last_days: terminal executions finishing in the period,
  split by Outcome (passed/failed/other). Each execution *attempt* is
  one row — a rerun/retry is a separate attempt, so denominators count
  attempts, not original suites.
- runners_available: enabled and not draining (dispatch-eligible);
  health is reported separately (health == "ok" counts as healthy).
- schedules_upcoming: enabled schedules with a future next_run_at.
- project rows: latest finished execution's outcome/time, active+queued
  counts, pass rate = passed / terminal attempts in the period
  (attempts, not original runs), earliest upcoming schedule run.
- charts: per-day terminal execution counts for the last 14 days.
"""

from __future__ import annotations

from datetime import timedelta

from .execution import (Execution, ExecutionState, Outcome, Project,
                        Runner, Schedule)
from .execution import utcnow

ACTIVE_STATES = (
    ExecutionState.QUEUED, ExecutionState.DISPATCHED,
    ExecutionState.PREPARING, ExecutionState.RUNNING,
    ExecutionState.COLLECTING, ExecutionState.NORMALIZING,
    ExecutionState.PUBLISHING, ExecutionState.FINALIZING,
    ExecutionState.CANCEL_REQUESTED,
)
TERMINAL_STATES = (
    ExecutionState.COMPLETED, ExecutionState.FAILED,
    ExecutionState.CANCELED,
)
DEFAULT_PERIOD_DAYS = 14
MAX_DASHBOARD_PROJECTS = 50   # labelled preview; full list is /projects


def _day_key(dt, tz=None) -> str:
    """Local calendar-day key for the viewer (tz=None → UTC)."""
    if not dt:
        return ""
    from .usertz import _aware_utc
    aware = _aware_utc(dt)
    if tz is not None:
        aware = aware.astimezone(tz)
    return aware.strftime("%Y-%m-%d")


def _aware(dt):
    """SQLite stores naive datetimes — normalize to compare with utcnow."""
    return dt.replace(tzinfo=None) if dt else None


def _project_dashboard_row(project, executions, schedules, since, tz, usertz):
    terminal = [execution for execution in executions
                if execution.state in TERMINAL_STATES
                and execution.finished_at]
    terminal.sort(key=lambda execution: execution.finished_at,
                  reverse=True)
    terminal_period = [execution for execution in terminal
                       if _aware(execution.finished_at) >= since]
    passed = sum(1 for execution in terminal_period
                 if execution.outcome == Outcome.PASSED)
    active = [execution for execution in executions
              if execution.state in ACTIVE_STATES]
    next_schedule = schedules.get(project.id)
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "latest_finished_at":
            terminal[0].finished_at.isoformat() if terminal else None,
        "latest_finished_at_local":
            usertz.fmt_instant(terminal[0].finished_at, tz, seconds=False)
            if terminal else None,
        "latest_outcome": terminal[0].outcome.value if terminal else None,
        "active": len(active),
        "queued": sum(1 for execution in active
                      if execution.state == ExecutionState.QUEUED),
        "pass_rate": (round(100 * passed / len(terminal_period))
                      if terminal_period else None),
        "pass_total": len(terminal_period),
        "next_run_at": (next_schedule[0].next_run_at.isoformat()
                        if next_schedule else None),
        "next_run_at_local":
            (usertz.fmt_instant(next_schedule[0].next_run_at, tz,
                                seconds=False) if next_schedule else None),
    }


def _dashboard_project_rows(projects, executions, upcoming, since, tz,
                            usertz):
    by_project = {}
    for execution in executions:
        by_project.setdefault(execution.project_id, []).append(execution)
    schedules_by_project = {}
    for schedule in upcoming:
        schedules_by_project.setdefault(schedule.project_id,
                                        []).append(schedule)
    return [_project_dashboard_row(
        project, by_project.get(project.id, []), schedules_by_project,
        since, tz, usertz) for project in projects]


def _dashboard_daily_series(terminal_period, period_days, now, tz):
    days = [(_day_key(now - timedelta(days=period_days - 1 - index), tz),
             0, 0, 0) for index in range(period_days)]
    indexes = {day[0]: index for index, day in enumerate(days)}
    for execution in terminal_period:
        key = _day_key(execution.finished_at, tz)
        if key in indexes:
            index = indexes[key]
            days[index] = (
                key,
                days[index][1] + (execution.outcome == Outcome.PASSED),
                days[index][2] + (execution.outcome == Outcome.FAILED),
                days[index][3] + 1)
    return [{"day": day, "passed": passed, "failed": failed,
             "total": total} for day, passed, failed, total in days]


def _dashboard_duration_series(terminal_period, tz):
    durations = {}
    for execution in terminal_period:
        if execution.started_at and execution.finished_at:
            key = _day_key(execution.finished_at, tz)
            seconds = (execution.finished_at -
                       execution.started_at).total_seconds()
            durations.setdefault(key, []).append(seconds)
    return [{"day": key, "seconds": round(sum(values) / len(values), 1)}
            for key, values in sorted(durations.items())]


def _dashboard_top_failing(terminal_period):
    from .execution import TestResult
    failures = {}
    ids = [execution.id for execution in terminal_period]
    if ids:
        for result in (TestResult.query
                       .filter(TestResult.execution_id.in_(ids),
                               TestResult.status.in_(["failed", "error"]))):
            failures[result.case_ref] = failures.get(result.case_ref, 0) + 1
    return sorted(({"case": case, "count": count}
                   for case, count in failures.items()),
                  key=lambda row: -row["count"])[:8]


def _recent_execution_row(execution, tz, usertz):
    return {
        "id": execution.id,
        "suite": execution.snapshot().get("suite_name", "") or
                 execution.suite_id,
        "project_id": execution.project_id,
        "state": execution.state.value,
        "outcome": execution.outcome.value,
        "created_at": execution.created_at.isoformat()
                      if execution.created_at else None,
        "created_at_local": usertz.fmt_instant(execution.created_at, tz,
                                               seconds=False),
        "finished_at": execution.finished_at.isoformat()
                       if execution.finished_at else None,
        "finished_at_local": usertz.fmt_instant(execution.finished_at, tz,
                                                seconds=False),
    }


def _dashboard_metrics(projects, active, terminal_period, runners,
                       runners_available, runners_healthy, upcoming,
                       tz, usertz):
    passed = sum(1 for execution in terminal_period
                 if execution.outcome == Outcome.PASSED)
    failed = sum(1 for execution in terminal_period
                 if execution.outcome == Outcome.FAILED)
    return {
        "projects_total": len(projects),
        "executions_active": len(active),
        "executions_queued": sum(
            1 for execution in active
            if execution.state == ExecutionState.QUEUED),
        "passed_period": passed,
        "failed_period": failed,
        "other_period": len(terminal_period) - passed - failed,
        "terminal_period": len(terminal_period),
        "runners_available": len(runners_available),
        "runners_total": len(runners),
        "runners_healthy": len(runners_healthy),
        "schedules_upcoming": len(upcoming),
        "next_schedule_at": (upcoming[0].next_run_at.isoformat()
                             if upcoming else None),
        "next_schedule_at_local":
            (usertz.fmt_instant(upcoming[0].next_run_at, tz)
             if upcoming else None),
    }


def snapshot(user, period_days: int = DEFAULT_PERIOD_DAYS) -> dict:
    from . import usertz
    tz = usertz.user_zone(user)
    now = utcnow()
    since = _aware(now - timedelta(days=period_days))
    now_aware = _aware(now)
    projects = [project for project in
                Project.query.order_by(Project.name).all()
                if user.project_allowed(project.id)]
    project_ids = {project.id for project in projects}
    executions = (Execution.query.filter(
        Execution.project_id.in_(project_ids)).all()
        if project_ids else [])
    terminal_period = [execution for execution in executions
                       if execution.state in TERMINAL_STATES
                       and execution.finished_at
                       and _aware(execution.finished_at) >= since]
    active = [execution for execution in executions
              if execution.state in ACTIVE_STATES]
    runners = Runner.query.all()
    runners_available = [runner for runner in runners
                         if runner.enabled and not runner.draining]
    runners_healthy = [runner for runner in runners_available
                       if runner.health == "ok"]
    schedules = Schedule.query.filter_by(enabled=True).all()
    upcoming = [schedule for schedule in schedules
                if schedule.next_run_at and
                _aware(schedule.next_run_at) > now_aware
                and schedule.project_id in project_ids]
    upcoming.sort(key=lambda schedule: schedule.next_run_at)
    rows = _dashboard_project_rows(projects, executions, upcoming, since,
                                   tz, usertz)
    recent = sorted(
        executions,
        key=lambda execution: (execution.finished_at or
                               execution.started_at or
                               execution.created_at),
        reverse=True)[:10]
    return {
        "generated_at": now.isoformat(),
        "generated_at_local": usertz.fmt_instant(now, tz),
        "timezone": getattr(tz, "key", str(tz)),
        "period_days": period_days,
        "metrics": _dashboard_metrics(
            projects, active, terminal_period, runners, runners_available,
            runners_healthy, upcoming, tz, usertz),
        "projects": rows[:MAX_DASHBOARD_PROJECTS],
        "projects_total_rows": len(rows),
        "projects_capped": len(rows) > MAX_DASHBOARD_PROJECTS,
        "recent": [_recent_execution_row(execution, tz, usertz)
                   for execution in recent],
        "series": _dashboard_daily_series(terminal_period, period_days,
                                          now, tz),
        "duration_series": _dashboard_duration_series(terminal_period, tz),
        "top_failing": _dashboard_top_failing(terminal_period),
    }
