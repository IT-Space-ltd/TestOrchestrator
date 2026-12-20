"""Advanced-dashboard aggregation — metric queries kept separate from
chart presentation (charts.py builds figures from these rows).

Counting policy: docs/analytics-counting.md. Terms:
- logical run  = retry-chain head, role in ("", "parent"); resolved to
  its final TERMINAL attempt for outcome metrics.
- attempt      = one Execution row (retries are separate rows).
- unit         = role="unit" shard child — never a logical run itself.
- test case    = one TestResult row.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median

from .execution import (Execution, ExecutionState, Outcome, Project,
                        Suite, TestResult)

NO_SUITE = '(no suite)'
UNSET = '(unset)'

TERMINAL = {ExecutionState.COMPLETED, ExecutionState.FAILED,
            ExecutionState.CANCELED}
LOGICAL_ROLES = ("", "parent")          # unit children excluded
DISPATCH_ROLES = ("", "unit")           # parents own no process

# disclosed bounds — never silently truncate
MAX_COMPARISON_PROJECTS = 30
MAX_HISTORY_RUNS = 20
MAX_HISTORY_CASES = 40
MAX_BOX_SUITES = 12
MAX_ENV_SUITES = 12
MAX_ENV_ENVS = 8
MAX_PERIOD_DAYS = 365
MAX_REGRESSION_SUITES = 12
MAX_REGRESSION_EXECS = 10     # contributing-execution links per side
MIN_REGRESSION_SAMPLES = 3    # below this a regression row is "insufficient"
EVIDENCE_STALE_DAYS = 7       # documented freshness threshold
MAX_FRESHNESS_SUITES = 12
MAX_FRESHNESS_ENVS = 8


def _empty_first_final_day(day):
    return {"day": day, "total": 0, "first_passed": 0,
            "final_passed": 0, "retried": 0, "excluded": 0}


def _first_final_row(by_day, day):
    return by_day.setdefault(day, _empty_first_final_day(day))


def _count_first_final_run(r, row):
    head = r["head"]
    row["total"] += 1
    if head.outcome == Outcome.PASSED:
        row["first_passed"] += 1
    if r["final"] and r["final"].outcome == Outcome.PASSED:
        row["final_passed"] += 1
    row["retried"] += 1 if r["retries"] else 0


def _first_final_rows(runs: list, since, tz=None) -> list:
    """First-attempt vs final pass-rate cohort (Group A/B shared).

    One row per first-attempt finish day — in the viewer's local
    calendar (`tz`, default UTC): total logical runs, first passed,
    final resolved passed, retried. Head must be terminal."""
    by_day: dict[str, dict] = {}
    for r in runs:
        head = r["head"]
        if head.state not in TERMINAL or not head.finished_at:
            # Excluded: first attempt never terminated — no finish day
            # exists, so attribute the exclusion to the submission day
            # (disclosed in the counting doc).
            if head.created_at and _aw(head.created_at) >= since:
                _first_final_row(by_day, _day(head.created_at, tz))[
                    "excluded"] += 1
            continue
        if _aw(head.finished_at) < since:
            continue
        _count_first_final_run(
            r, _first_final_row(by_day, _day(head.finished_at, tz)))
    return [by_day[k] for k in sorted(by_day)]


def _aw(dt):
    """SQLite returns tz-naive datetimes — normalize to aware UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _day(dt, tz=None) -> str:
    """Local calendar-day key — UTC when tz is None (callers pass the
    viewer's zone; buckets group by the user's local day)."""
    aware = _aw(dt)
    if tz is not None:
        aware = aware.astimezone(tz)
    return aware.date().isoformat()


def _attempt(e: Execution) -> int:
    return int(e.snapshot().get("attempt") or 1)


def _retry_of(e: Execution) -> str:
    return e.snapshot().get("retry_of") or ""


def head_id(ex: Execution, by_id: dict) -> str:
    """Walk retry_of links to the chain head (cycle-guarded). When the
    head itself is outside the queried set, its id still keys the chain
    consistently so members group together."""
    seen, cur = set(), ex
    while True:
        rid = _retry_of(cur)
        if not rid:
            return cur.id
        if rid in seen:
            return cur.id
        if rid not in by_id:
            return rid
        seen.add(cur.id)
        cur = by_id[rid]


def resolve_logical_runs(executions: list) -> list:
    """Group executions into retry chains; return one entry per logical
    run: {head, members, final} where final = highest-attempt terminal
    member (None if the chain has no terminal member)."""
    by_id = {e.id: e for e in executions}
    chains: dict[str, list] = {}
    for e in executions:
        if e.role not in LOGICAL_ROLES:
            continue
        h = head_id(e, by_id)
        chains.setdefault(h, []).append(e)
    runs = []
    for members in chains.values():
        members.sort(key=_attempt)
        terminal = [m for m in members if m.state in TERMINAL]
        runs.append({
            "head": members[0],
            "members": members,
            "final": terminal[-1] if terminal else None,
            "retries": max(0, len(members) - 1),
        })
    return runs


def _visible_executions(user, _days: int):
    """Executions in the user's visible projects (same scope as the
    Executions list — project_allowed, never post-filtered)."""
    from .execution import Project as _P
    ids = [p.id for p in _P.query.all() if user.project_allowed(p.id)]
    if not ids:
        return []
    return Execution.query.filter(Execution.project_id.in_(ids)).all()


# ---------------------------------------------------------------- main


def _project_outcome_rows(runs, projects, since):
    per_project: dict[str, dict] = {}
    for run in runs:
        final = run["final"]
        if not final or not final.finished_at or \
                _aw(final.finished_at) < since:
            continue
        project = projects.get(final.project_id)
        if project is None:
            continue
        row = per_project.setdefault(
            project.id, {"project": project.name, "project_id": project.id,
                         "passed": 0, "failed": 0, "incomplete": 0,
                         "none": 0})
        key = (final.outcome.value
               if final.outcome.value in row else "none")
        row[key] += 1
    rows = sorted(
        per_project.values(),
        key=lambda row: (-(row["passed"] + row["failed"] +
                           row["incomplete"] + row["none"]),
                         row["project"]))
    return (rows[:MAX_COMPARISON_PROJECTS],
            len(rows) > MAX_COMPARISON_PROJECTS)


def _append_nonnegative_duration(samples, day, started, created):
    duration = (_aw(started) - _aw(created)).total_seconds()
    if duration >= 0:
        samples.setdefault(day, []).append(duration)


def _collect_execution_timing(execution, since, tz,
                              wait_samples, turnaround_samples):
    if execution.role not in DISPATCH_ROLES or not execution.created_at:
        return
    if _aw(execution.created_at) < since:
        return
    day = _day(execution.created_at, tz)
    if execution.started_at:
        _append_nonnegative_duration(wait_samples, day,
                                     execution.started_at,
                                     execution.created_at)
    if execution.finished_at:
        _append_nonnegative_duration(turnaround_samples, day,
                                     execution.finished_at,
                                     execution.created_at)

def _timing_samples(executions, since, tz):
    wait_samples: dict[str, list] = {}
    turnaround_samples: dict[str, list] = {}
    for execution in executions:
        _collect_execution_timing(execution, since, tz,
                                  wait_samples, turnaround_samples)
    return wait_samples, turnaround_samples


def _timing_stats(samples):
    rows = []
    for day in sorted(samples):
        values = sorted(samples[day])
        p95 = values[min(len(values) - 1,
                         int(0.95 * (len(values) - 1) + 0.5))]
        rows.append({"day": day, "n": len(values),
                     "median": round(median(values), 1),
                     "p95": round(p95, 1)})
    return rows


def _activity_rows(runs, since, tz):
    submitted, started = [], []
    for run in runs:
        head = run["head"]
        if head.created_at and _aw(head.created_at) >= since:
            instant = _aw(head.created_at)
            if tz is not None:
                instant = instant.astimezone(tz)
            submitted.append({"dow": instant.weekday(),
                              "hour": instant.hour,
                              "exec_id": (run["final"] or head).id})
        first_start = min((_aw(member.started_at)
                           for member in run["members"]
                           if member.started_at), default=None)
        if first_start and first_start >= since:
            local = first_start.astimezone(tz) if tz is not None \
                else first_start
            started.append({"dow": local.weekday(), "hour": local.hour,
                            "exec_id": (run["final"] or head).id})
    return submitted, started


def _activity_matrix(rows):
    cells = {}
    for row in rows:
        key = (row["dow"], row["hour"])
        cells[key] = cells.get(key, 0) + 1
    return [{"dow": dow, "hour": hour, "count": count}
            for (dow, hour), count in sorted(cells.items())]


def _analytics_timezone_name(tz):
    return (getattr(tz, "key", None)
            or ("UTC" if tz is None else str(tz)))


def main_analytics(user, days: int, tz=None) -> dict:
    """Group-A advanced analytics for the Main Dashboard."""
    days = max(1, min(int(days or 30), MAX_PERIOD_DAYS))
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    executions = _visible_executions(user, days)
    projects = {project.id: project for project in Project.query.all()
                if user.project_allowed(project.id)}
    runs = resolve_logical_runs(executions)
    comparison_rows, comparison_truncated = _project_outcome_rows(
        runs, projects, since)
    first_final = _first_final_rows(runs, since, tz)
    wait_samples, turnaround_samples = _timing_samples(
        executions, since, tz)
    activity_submitted, activity_started = _activity_rows(runs, since, tz)
    from . import usertz
    return {
        "generated_at": now.isoformat(),
        "generated_at_local": usertz.fmt_instant(now, tz or usertz.UTC),
        "timezone": _analytics_timezone_name(tz),
        "period_days": days,
        "project_outcomes": comparison_rows,
        "project_outcomes_truncated": comparison_truncated,
        "first_final": first_final,
        "queue_wait": _timing_stats(wait_samples),
        "turnaround": _timing_stats(turnaround_samples),
        "activity_submitted": _activity_matrix(activity_submitted),
        "activity_started": _activity_matrix(activity_started),
    }


# ------------------------------------------------------------- project


def _project_execution_query(project_id, suite, state,
                             source_ref, environment):
    q = Execution.query.filter_by(project_id=project_id)
    if suite:
        q = q.filter_by(suite_id=suite)
    if state:
        q = q.filter_by(state=state)
    if source_ref:
        q = q.filter(Execution.source_ref.is_(None)
                     if source_ref == "__none__" else
                     Execution.source_ref == source_ref)
    if environment:
        q = q.filter(Execution.environment.is_(None)
                     if environment == "__none__" else
                     Execution.environment == environment)
    return q


def _finished_in_range(e, since, until):
    if e.state not in TERMINAL or not e.finished_at:
        return False
    finished = _aw(e.finished_at)
    if since is not None and finished < since:
        return False
    return until is None or finished < until


def _project_executions_range(project_id: str, since, until,
                              suite: str = "", state: str = "",
                              source_ref: str = "",
                              environment: str = ""):
    """Terminal executions finished in [since, until) for a project
    under the page's filters. `since=None`/`until=None` = unbounded
    on that side."""
    q = _project_execution_query(project_id, suite, state,
                                 source_ref, environment)
    return [e for e in q.all()
            if _finished_in_range(e, since, until)]


def _project_executions(project_id: str, days: int, suite: str = "",
                        state: str = "", source_ref: str = "",
                        environment: str = ""):
    """Terminal-in-window executions for a project under the page's
    filters (mirrors project_dashboard.summary scoping)."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    return _project_executions_range(project_id, since, None,
                                     suite, state, source_ref,
                                     environment)


def _history_heatmap(exes, suite_names, suite, tz):
    runs_cols = exes[-MAX_HISTORY_RUNS:]
    case_ids: list[str] = []
    cells: dict[tuple, dict] = {}
    for execution in runs_cols:
        suite_name = suite_names.get(execution.suite_id, NO_SUITE)
        for result in execution.results:
            ident = result.case_ref or result.case_name
            if not suite:
                ident = f"{suite_name}:{ident}"
            if ident not in case_ids:
                case_ids.append(ident)
            cells[(ident, execution.id)] = {
                "status": result.status.value,
                "duration": round(result.duration_s, 2),
                "case": result.case_name,
            }
    cases_truncated = len(case_ids) > MAX_HISTORY_CASES
    case_ids = case_ids[-MAX_HISTORY_CASES:]
    cells = {key: value for key, value in cells.items()
             if key[0] in set(case_ids)}
    run_meta = [{"id": execution.id,
                 "label": _day(execution.finished_at, tz) + " · "
                          + execution.id[:8],
                 "attempt": _attempt(execution),
                 "sha": (execution.source_sha or "")[:8],
                 "env": execution.environment or UNSET,
                 "finished": _aw(execution.finished_at).isoformat()}
                for execution in runs_cols]
    return {"cases": case_ids, "runs": run_meta,
            "cells": {f"{key[0]}|{key[1]}": value
                      for key, value in cells.items()},
            "cases_truncated": cases_truncated,
            "runs_truncated": len(exes) > MAX_HISTORY_RUNS}


def _suite_duration_distribution(runs, suite_names):
    durations_by_suite: dict[str, dict] = {}
    for run in runs:
        final = run["final"]
        if not final or not final.started_at or not final.finished_at:
            continue
        seconds = (_aw(final.finished_at) -
                   _aw(final.started_at)).total_seconds()
        if seconds < 0:
            continue
        name = suite_names.get(final.suite_id, NO_SUITE)
        row = durations_by_suite.setdefault(
            name, {"suite": name, "durations": [],
                   "executions": [], "points": []})
        row["durations"].append(round(seconds, 1))
        row["executions"].append(final.id)
        row["points"].append({"duration": round(seconds, 1),
                              "execution_id": final.id})
    rows = sorted(durations_by_suite.values(),
                  key=lambda row: (-len(row["durations"]), row["suite"]))
    return rows[:MAX_BOX_SUITES], len(rows) > MAX_BOX_SUITES


def _empty_env_cell(suite_name, env, final):
    return {"suite": suite_name, "env": env,
            "suite_id": final.suite_id or "",
            "project_id": final.project_id,
            "runs": 0, "runs_passed": 0,
            "case_passed": 0, "case_total": 0, "durations": [],
            "executions": []}


def _accumulate_env_cell(cell, final):
    cell["runs"] += 1
    cell["executions"].append(final.id)
    if final.outcome == Outcome.PASSED:
        cell["runs_passed"] += 1
    for result in final.results:
        if result.status.value in ("passed", "failed", "error"):
            cell["case_total"] += 1
            cell["case_passed"] += result.status.value == "passed"
    if final.started_at and final.finished_at:
        seconds = (_aw(final.finished_at) -
                   _aw(final.started_at)).total_seconds()
        if seconds >= 0:
            cell["durations"].append(seconds)


def _env_cell_output(cell):
    durations = sorted(cell["durations"])
    return {
        "suite": cell["suite"], "env": cell["env"],
        "suite_id": cell["suite_id"], "project_id": cell["project_id"],
        "runs": cell["runs"], "runs_passed": cell["runs_passed"],
        "run_pass_rate": (round(100 * cell["runs_passed"] /
                                cell["runs"], 1)
                          if cell["runs"] else None),
        "case_pass_rate": (round(100 * cell["case_passed"] /
                                 cell["case_total"], 1)
                           if cell["case_total"] else None),
        "case_total": cell["case_total"],
        "median_duration": (round(median(durations), 1)
                            if durations else None),
        "executions": cell["executions"],
    }


def _environment_matrix(runs, suite_names):
    matrix: dict[tuple, dict] = {}
    for run in runs:
        final = run["final"]
        if not final:
            continue
        suite_name = suite_names.get(final.suite_id, NO_SUITE)
        env = final.environment or UNSET
        cell = matrix.setdefault(
            (suite_name, env), _empty_env_cell(suite_name, env, final))
        _accumulate_env_cell(cell, final)
    suites_sorted = sorted({key[0] for key in matrix})
    envs_sorted = sorted({key[1] for key in matrix})
    trunc_suites = len(suites_sorted) > MAX_ENV_SUITES
    trunc_envs = len(envs_sorted) > MAX_ENV_ENVS
    suites_sorted = suites_sorted[:MAX_ENV_SUITES]
    envs_sorted = envs_sorted[:MAX_ENV_ENVS]
    cells = [_env_cell_output(cell) for cell in matrix.values()
             if cell["suite"] in suites_sorted and
             cell["env"] in envs_sorted]
    return cells, suites_sorted, envs_sorted, trunc_suites, trunc_envs


def _wall_seconds(run):
    final = run["final"]
    if not final or not final.started_at or not final.finished_at:
        return None
    seconds = (_aw(final.finished_at) -
               _aw(final.started_at)).total_seconds()
    return seconds if seconds >= 0 else None


def _runs_by_suite(runs, suite_names):
    out: dict[str, dict] = {}
    for run in runs:
        seconds = _wall_seconds(run)
        if seconds is None:
            continue
        final = run["final"]
        name = suite_names.get(final.suite_id, NO_SUITE)
        row = out.setdefault(name, {"secs": [], "execs": []})
        row["secs"].append(seconds)
        row["execs"].append(final.id)
    return out


def _regression_row(name, current, baseline):
    current_n = len(current["secs"]) if current else 0
    baseline_n = len(baseline["secs"]) if baseline else 0
    current_med = median(current["secs"]) if current else None
    baseline_med = median(baseline["secs"]) if baseline else None
    delta_s = (round(current_med - baseline_med, 1)
               if current_med is not None and baseline_med is not None
               else None)
    delta_pct = (round(100 * (current_med - baseline_med) /
                       baseline_med, 1)
                 if delta_s is not None and baseline_med else None)
    return {
        "suite": name,
        "current_median_s": (round(current_med, 1)
                             if current_med is not None else None),
        "baseline_median_s": (round(baseline_med, 1)
                              if baseline_med is not None else None),
        "current_n": current_n, "baseline_n": baseline_n,
        "delta_s": delta_s, "delta_pct": delta_pct,
        "insufficient": current_n < MIN_REGRESSION_SAMPLES or
                        baseline_n < MIN_REGRESSION_SAMPLES,
        "current_executions": (current["execs"][:MAX_REGRESSION_EXECS]
                               if current else []),
        "baseline_executions": (baseline["execs"][:MAX_REGRESSION_EXECS]
                                if baseline else []),
    }


def _duration_regression(project_id, since, days, suite, state, source_ref,
                         environment, suite_names):
    union_executions = _project_executions_range(
        project_id, since - timedelta(days=days), None,
        suite, state, source_ref, environment)
    union_runs = resolve_logical_runs(union_executions)
    baseline_low = since - timedelta(days=days)
    baseline_runs = [run for run in union_runs
                     if run["final"] and baseline_low <=
                     _aw(run["final"].finished_at) < since]
    current_runs = [run for run in union_runs
                    if run["final"] and
                    _aw(run["final"].finished_at) >= since]
    current_by = _runs_by_suite(current_runs, suite_names)
    baseline_by = _runs_by_suite(baseline_runs, suite_names)
    rows = [_regression_row(name, current_by.get(name),
                            baseline_by.get(name))
            for name in sorted(set(current_by) | set(baseline_by))]
    truncated = len(rows) > MAX_REGRESSION_SUITES
    rows.sort(key=lambda row: (row["delta_s"] is None,
                               -(row["delta_s"] or 0), row["suite"]))
    return rows[:MAX_REGRESSION_SUITES], truncated


def _latest_freshness_combos(all_executions, suite_names):
    combos: dict[tuple, dict] = {}
    for run in resolve_logical_runs(all_executions):
        usable = [member for member in run["members"]
                  if member.state in TERMINAL and member.finished_at
                  and len(member.results) > 0]
        if not usable:
            continue
        latest = usable[-1]
        key = (suite_names.get(latest.suite_id, NO_SUITE),
               latest.environment or UNSET)
        current = combos.get(key)
        if current is None or _aw(latest.finished_at) > current["at"]:
            combos[key] = {"at": _aw(latest.finished_at),
                           "exec": latest}
    return combos


def _freshness_row_never(suite_name, env):
    return {"suite": suite_name, "env": env, "state": "never",
            "last_execution_id": None, "last_finished_at": None,
            "outcome": None, "age_s": None, "beyond_window": False}


def _freshness_row(combo, suite_name, env, now, since, tz, usertz):
    age = (now - combo["at"]).total_seconds()
    return {
        "suite": suite_name, "env": env,
        "state": ("fresh" if age <= EVIDENCE_STALE_DAYS * 86400
                  else "stale"),
        "last_execution_id": combo["exec"].id,
        "last_finished_at": combo["at"].isoformat(),
        "last_finished_at_local": usertz.fmt_instant(combo["at"],
                                                     tz or usertz.UTC),
        "last_finished_at_display": usertz.fmt_instant(
            combo["at"], tz or usertz.UTC),
        "outcome": combo["exec"].outcome.value,
        "age_s": round(age),
        "beyond_window": combo["at"] < since,
    }


def _evidence_freshness(project_id, suite, source_ref, environment,
                        suite_names, now, since, tz, usertz):
    all_executions = _project_executions_range(
        project_id, None, None, suite, "", source_ref, environment)
    combos = _latest_freshness_combos(all_executions, suite_names)
    suites = sorted({suite_row.name for suite_row in
                     Suite.query.filter_by(project_id=project_id).all()
                     if not suite or suite_row.id == suite})
    if any(execution.suite_id is None for execution in all_executions) \
            and not suite:
        suites.append(NO_SUITE)
    envs = sorted({execution.environment or UNSET
                   for execution in all_executions})
    trunc_suites = len(suites) > MAX_FRESHNESS_SUITES
    trunc_envs = len(envs) > MAX_FRESHNESS_ENVS
    suites = suites[:MAX_FRESHNESS_SUITES]
    envs = envs[:MAX_FRESHNESS_ENVS]
    rows = []
    for suite_name in suites:
        for env in envs:
            combo = combos.get((suite_name, env))
            rows.append(_freshness_row_never(suite_name, env)
                        if combo is None else
                        _freshness_row(combo, suite_name, env, now,
                                       since, tz, usertz))
    rows.sort(key=lambda row: (row["age_s"] is None,
                               -(row["age_s"] or 0), row["suite"]))
    return rows, suites, envs, trunc_suites, trunc_envs


def project_analytics(project_id: str, days: int, suite: str = "",
                      state: str = "", source_ref: str = "",
                      environment: str = "", tz=None) -> dict:
    """Group-A advanced analytics for the Project Dashboard."""
    days = max(1, min(int(days or 30), MAX_PERIOD_DAYS))
    from . import usertz
    executions = _project_executions(project_id, days, suite, state,
                                     source_ref, environment)
    executions.sort(key=lambda execution: execution.finished_at)
    suite_names = {suite_row.id: suite_row.name
                   for suite_row in Suite.query.all()}
    history = _history_heatmap(executions, suite_names, suite, tz)
    runs = resolve_logical_runs(executions)
    duration_rows, duration_truncated = _suite_duration_distribution(
        runs, suite_names)
    env_cells, env_suites, env_envs, env_trunc_s, env_trunc_e = \
        _environment_matrix(runs, suite_names)
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    first_final = _first_final_rows(runs, since, tz)
    regression_rows, regression_truncated = _duration_regression(
        project_id, since, days, suite, state, source_ref, environment,
        suite_names)
    fresh_rows, fresh_suites, fresh_envs, fresh_trunc_s, fresh_trunc_e = \
        _evidence_freshness(project_id, suite, source_ref, environment,
                            suite_names, now, since, tz, usertz)
    tz_local = tz or usertz.UTC
    return {
        "generated_at": now.isoformat(),
        "generated_at_local": usertz.fmt_instant(now, tz_local),
        "timezone": _analytics_timezone_name(tz),
        "period_days": days,
        "history": history,
        "suite_durations": duration_rows,
        "suite_durations_truncated": duration_truncated,
        "env_cells": env_cells,
        "env_suites": env_suites,
        "env_envs": env_envs,
        "env_truncated_suites": env_trunc_s,
        "env_truncated_envs": env_trunc_e,
        "first_final": first_final,
        "duration_regression": regression_rows,
        "duration_regression_truncated": regression_truncated,
        "regression_baseline": {
            "from": _day(since - timedelta(days=days), tz),
            "to": _day(since, tz),
            "current_from": _day(since, tz),
            "current_to": _day(now, tz),
        },
        "evidence_freshness": fresh_rows,
        "freshness_suites": fresh_suites,
        "freshness_envs": fresh_envs,
        "freshness_threshold_days": EVIDENCE_STALE_DAYS,
        "freshness_truncated_suites": fresh_trunc_s,
        "freshness_truncated_envs": fresh_trunc_e,
    }
