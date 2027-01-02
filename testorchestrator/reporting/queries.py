"""Scoped reporting queries.

The initial Reports-menu slices intentionally reuse the execution schema,
analytics logical-run semantics and project scoping rules without adding export
dependencies. Every caller gets a query already restricted to projects the user
may see; client-supplied project filters are intersected with that
authorization scope, never trusted.
"""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_

from ..analytics import (LOGICAL_ROLES, TERMINAL, _aw, _day,
                         resolve_logical_runs)
from ..dbcompat import datetime_bound, json_text
from ..extensions import db
from ..execution import (DiscoveredItem, Execution, Plan, Project, Release,
                         ReleaseItem, Runner, RuntimeConnection, Schedule, Suite,
                         TestResult)
from ..models import AuditEvent
from ..repo_paths import (canonical_repo_path,
                          repo_path_spellings)

MAX_REPORT_ROWS = 5000
MAX_CASE_ROWS = 500
FLAKY_MIN_EXECUTED_RUNS = 3
UNKNOWN_TRIGGER_DISCLOSURE = (
    "unknown trigger origin is an explicit honest bucket for rows created "
    "before durable trigger attribution or otherwise unattributable; it is "
    "not treated as manual")
TAG_SNAPSHOT_DISCLOSURE = (
    "tag filters match immutable execution-snapshot tags only; legacy "
    "repository-target rows without a tag snapshot are disclosed and do not "
    "match tag filters")


def _bounded_days(value):
    try:
        days = int(value or 30)
    except (TypeError, ValueError):
        days = 30
    return max(1, min(days, 365))


def _window_bounds(filters, tz=None):
    """(since, until, days, custom) for report time windows.

    Rolling windows keep `until=None` so existing behaviour is unchanged. A
    custom range requires both local calendar dates, overrides the rolling
    preset, uses the viewer's zone for day boundaries, and is capped at 366
    days so logical-run resolution stays bounded. Invalid/incomplete input
    falls back to the rolling preset rather than raising or silently producing
    an empty report.
    """
    days = _bounded_days(filters.get("days"))
    now = datetime.now(timezone.utc)
    day_from = (filters.get("from_date") or "").strip()
    day_to = (filters.get("to_date") or "").strip()
    if day_from and day_to:
        try:
            from .. import usertz as _utz
            lo, hi = _utz.local_day_bounds(day_from, day_to, tz or _utz.UTC)
        except (TypeError, ValueError):
            lo = hi = None
        if lo is not None and hi is not None and lo < hi and \
                hi - lo <= timedelta(days=366):
            span_days = max(1, int((hi - lo).total_seconds() + 86399) // 86400)
            return lo, hi, span_days, True
    return now - timedelta(days=days), None, days, False


def _filter_snapshot(filters):
    return {k: str(filters.get(k, ""))[:256] for k in sorted(filters)
            if str(filters.get(k, "")).strip()}


def visible_project_ids(user):
    return [p.id for p in Project.query.all() if user.project_allowed(p.id)]


def _framework_sql_parts():
    fw = json_text(Execution.snapshot_json, "source_target", "framework")
    st_binding = json_text(Execution.snapshot_json, "source_target", "binding_id")
    st_kind = json_text(Execution.snapshot_json, "source_target", "kind")
    st_path = json_text(Execution.snapshot_json, "source_target", "path")
    st_identified = or_(st_binding != "", st_kind != "", st_path != "")
    snap_suite = json_text(Execution.snapshot_json, "suite_id")
    targetish = or_(Execution.suite_id.isnot(None), st_identified,
                    snap_suite != "")
    return fw, targetish


def _tag_filter_values(raw):
    """Comma/semicolon separated report tag filter, capped and normalized."""
    values = []
    for part in str(raw or "").replace(";", ",").split(","):
        tag = part.strip().lower()[:64]
        if tag and tag not in values:
            values.append(tag)
        if len(values) >= 8:
            break
    return values


def _like_literal(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snapshot_tag_tokens(snapshot_tags):
    return [part.strip().lower()
            for part in str(snapshot_tags or "").replace(";", ",").split(",")
            if part.strip()]


def collection_key_encode(binding_id, path):
    """Opaque durable collection filter key: binding + immutable path."""
    import base64
    path = canonical_repo_path(path)
    encoded = base64.urlsafe_b64encode(path.encode()).decode().rstrip("=")
    return f"{binding_id}.{encoded}"


def collection_key_decode(value):
    import base64
    try:
        binding, encoded = str(value or "").split(".", 1)
        encoded += "=" * (-len(encoded) % 4)
        path = base64.urlsafe_b64decode(encoded.encode()).decode()
    except ValueError:
        return "", ""
    if not binding or not path or len(path) > 512:
        return "", ""
    return binding, canonical_repo_path(path)


def _collection_matches_snapshot(st, collection_key):
    binding, path = collection_key_decode(collection_key)
    return bool(binding and path and
                (st.get("binding_id") or "") == binding and
                (st.get("kind") or "") == "collection" and
                canonical_repo_path(st.get("path") or "") == path)


def _framework_matches_sql(framework):
    fw, targetish = _framework_sql_parts()
    if framework == "unknown":
        return and_(fw == "", ~targetish)
    if framework == "katalon":
        return or_(fw == "katalon", and_(fw == "", targetish))
    return fw == framework


def _snapshot_framework(ex):
    snap = ex.snapshot()
    st = snap.get("source_target") or {}
    framework = st.get("framework") or ""
    if framework:
        return framework
    if (st.get("binding_id") or st.get("kind") or st.get("path")
            or ex.suite_id or snap.get("suite_id")):
        return "katalon"
    return "unknown"


def _apply_execution_field_filters(q, filters):
    for field in ("state", "outcome", "suite_id", "runner_id", "runtime_id",
                  "schedule_id", "release_id"):
        value = (filters.get(field) or "").strip()
        if value:
            q = q.filter(getattr(Execution, field) == value)
    return q


def _apply_identity_filters(q, filters):
    plan_id = (filters.get("plan_id") or "").strip()
    if plan_id:
        q = q.filter(json_text(Execution.snapshot_json, "plan_id") == plan_id)
    created_by = (filters.get("user") or "").strip()
    if created_by:
        q = q.filter(Execution.created_by == created_by)
    source_sha = (filters.get("source_sha") or "").strip()
    if source_sha:
        q = q.filter(Execution.source_sha == source_sha)
    return q


def _filter_optional_column(q, column, value):
    if value == "__none__":
        return q.filter(column.is_(None))
    if value:
        return q.filter(column == value)
    return q


def _apply_source_filters(q, filters):
    q = _filter_optional_column(
        q, Execution.environment, (filters.get("environment") or "").strip())
    q = _filter_optional_column(
        q, Execution.source_ref, (filters.get("source_ref") or "").strip())
    framework = (filters.get("framework") or "").strip()
    if framework:
        q = q.filter(_framework_matches_sql(framework))
    framework_project_id = (filters.get("framework_project_id") or "").strip()
    if framework_project_id:
        q = q.filter(json_text(
            Execution.snapshot_json,
            "source_target", "framework_project_id") == framework_project_id)
    return q


def _apply_collection_filter(q, filters):
    collection_key = (filters.get("collection_key") or "").strip()
    if not collection_key:
        return q
    binding, path = collection_key_decode(collection_key)
    if not (binding and path):
        return q.filter(Execution.id == "")
    return q.filter(
        json_text(Execution.snapshot_json,
                  "source_target", "binding_id") == binding,
        json_text(Execution.snapshot_json,
                  "source_target", "kind") == "collection",
        json_text(Execution.snapshot_json,
                  "source_target", "path").in_(repo_path_spellings(path)))


def _apply_tag_filters(q, filters):
    tags = _tag_filter_values(filters.get("tags"))
    if not tags:
        return q
    # Match whole inventory-tag tokens without trusting mutable inventory
    # rows. Snapshot tags use comma/semicolon separators depending on the
    # source framework, so normalize semicolons and wrap token boundaries.
    normalized = func.lower(func.replace(func.replace(func.coalesce(
        json_text(Execution.snapshot_json,
                  "source_target", "tags", coalesce_empty=False), ""),
        ";", ","), ", ", ","))
    wrapped = func.concat(",", normalized, ",")
    for tag in tags:
        q = q.filter(wrapped.like("%," + _like_literal(tag) + ",%",
                                  escape="\\"))
    return q


def scoped_executions(user, filters, windowed=True, tz=None):
    """Execution query pre-scoped to the user's visible projects.

    `windowed=False` is for logical-run reports: retry chains must be
    resolved before their final attempt is assigned to the time window.
    """
    ids = visible_project_ids(user)
    q = Execution.query.filter(Execution.project_id.in_(ids or [""]))
    project_id = (filters.get("project_id") or "").strip()
    if project_id:
        q = q.filter(Execution.project_id == (project_id if project_id in ids else ""))
    since, until, days, _custom = _window_bounds(filters, tz)
    if windowed:
        # datetime_bound: SQLite stores naive UTC while PostgreSQL
        # timestamptz binds/compares aware values; the window bounds are
        # aware UTC and must reach each dialect in its native shape.
        q = q.filter(Execution.created_at.isnot(None),
                     Execution.created_at >= datetime_bound(since))
        if until is not None:
            q = q.filter(Execution.created_at < datetime_bound(until))
    q = _apply_execution_field_filters(q, filters)
    q = _apply_identity_filters(q, filters)
    q = _apply_source_filters(q, filters)
    q = _apply_collection_filter(q, filters)
    trigger = (filters.get("trigger") or "").strip().lower()
    if trigger in ("manual", "schedule", "api", "unknown"):
        q = q.filter(Execution.trigger_origin == trigger)
    return _apply_tag_filters(q, filters), days


def tag_snapshot_state(ex):
    """present|missing|not-applicable for immutable source-target tag capture."""
    st = ex.snapshot().get("source_target") or {}
    if not (st.get("binding_id") or st.get("kind") or st.get("path")):
        return "not-applicable"
    return "present" if "tags" in st else "missing"


def _matches_direct_fields(final, filters):
    for field in ("state", "outcome", "suite_id", "runner_id", "runtime_id",
                  "schedule_id", "release_id"):
        expected = (filters.get(field) or "").strip()
        if expected and _enum_value(getattr(final, field)) != expected:
            return False
    return True


def _matches_optional_value(actual, expected):
    if expected == "__none__":
        return actual is None
    return not expected or actual == expected


def _matches_source_identity(final, filters):
    plan_id = (filters.get("plan_id") or "").strip()
    if plan_id and (final.snapshot().get("plan_id") or "") != plan_id:
        return False
    if not _matches_optional_value(
            final.environment, (filters.get("environment") or "").strip()):
        return False
    created_by = (filters.get("user") or "").strip()
    if created_by and final.created_by != created_by:
        return False
    source_sha = (filters.get("source_sha") or "").strip()
    if source_sha and final.source_sha != source_sha:
        return False
    return _matches_optional_value(
        final.source_ref, (filters.get("source_ref") or "").strip())


def _matches_source_target(final, filters):
    st = final.snapshot().get("source_target") or {}
    framework = (filters.get("framework") or "").strip()
    if framework and _snapshot_framework(final) != framework:
        return False
    framework_project_id = (filters.get("framework_project_id") or "").strip()
    if framework_project_id and \
            (st.get("framework_project_id") or "") != framework_project_id:
        return False
    collection_key = (filters.get("collection_key") or "").strip()
    if collection_key and not _collection_matches_snapshot(st, collection_key):
        return False
    return True


def _matches_trigger_and_tags(final, filters):
    trigger = (filters.get("trigger") or "").strip().lower()
    if trigger in ("manual", "schedule", "api", "unknown") and \
            (final.trigger_origin or "unknown") != trigger:
        return False
    wanted_tags = _tag_filter_values(filters.get("tags"))
    if not wanted_tags:
        return True
    st = final.snapshot().get("source_target") or {}
    actual_tags = set(_snapshot_tag_tokens(st.get("tags")))
    return all(tag in actual_tags for tag in wanted_tags)


def _final_matches_filters(final, filters):
    return (_matches_direct_fields(final, filters)
            and _matches_source_identity(final, filters)
            and _matches_source_target(final, filters)
            and _matches_trigger_and_tags(final, filters))









def _enum_value(value):
    return getattr(value, "value", str(value or ""))




def _zone_name(tz):
    return getattr(tz, "key", None) or getattr(tz, "zone", None) \
        or str(tz or "UTC")


def _report_tz(report):
    from .. import usertz
    return usertz.coerce_zone(report.get("timezone") or "UTC")


def _report_instant_display(value, report):
    """Local instant with zone name, plus UTC once for non-UTC zones.

    Report CSV schemas are stable, so the additive local columns cannot
    always be repositioned directly beside their pre-existing UTC columns.
    Carrying the mandated dual form in the local column keeps the exported
    human-facing representation self-contained while the separate UTC and
    zone columns remain canonical machine-readable values.
    """
    if not value:
        return ""
    from .. import usertz
    return usertz.fmt_instant(value, _report_tz(report))


def _report_generated_display(report):
    """Dual printout/header form for the export generation instant."""
    if not report.get("generated_at"):
        return ""
    from .. import usertz
    return usertz.fmt_instant(report.get("generated_at"), _report_tz(report))


def _select_logical_runs(user, filters, tz=None):
    """Bounded terminal logical runs shared by logical-run report types."""
    base = {"project_id": filters.get("project_id", ""),
            "days": filters.get("days", "30"),
            "from_date": filters.get("from_date", ""),
            "to_date": filters.get("to_date", "")}
    q, _base_days = scoped_executions(user, base, windowed=False, tz=tz)
    since, until, days, _custom = _window_bounds(filters, tz)
    # Do NOT SQL-bound the upper edge before retry resolution: a retry after
    # a custom range still proves that an in-range head is not the logical
    # run's final attempt. The final attempt is range-checked below instead.
    execution_q = q.filter(Execution.role.in_(LOGICAL_ROLES),
                           Execution.state.in_(tuple(TERMINAL)),
                           Execution.finished_at.isnot(None),
                           Execution.finished_at >= datetime_bound(since))
    executions = execution_q.all()
    runs = resolve_logical_runs(executions)
    selected = []
    for run in runs:
        final = run["final"]
        if not final or not final.finished_at:
            continue
        finished = _aw(final.finished_at)
        if finished < since or (until is not None and finished >= until):
            continue
        if not _final_matches_filters(final, filters):
            continue
        selected.append((run, final))
    selected.sort(key=lambda item: _aw(item[1].finished_at), reverse=True)
    total = len(selected)
    selected = selected[:MAX_REPORT_ROWS]
    bounded_count = len(selected)
    selected.reverse()
    return {"selected": selected, "days": days, "since": since,
            "until": until, "total": total,
            "bounded_count": bounded_count}


def _logical_result_sources(selected):
    """Map final attempts plus authorized partition units to result rows."""
    parent_ids = [final.id for _run, final in selected if final.role == "parent"]
    parent_projects = {final.id: final.project_id
                       for _run, final in selected if final.role == "parent"}
    units_by_parent = {}
    if parent_ids:
        for unit in Execution.query.filter(Execution.parent_id.in_(parent_ids)).all():
            if unit.project_id == parent_projects.get(unit.parent_id):
                units_by_parent.setdefault(unit.parent_id, []).append(unit)
    result_execution_ids = set()
    sources_by_final = {}
    for _run, final in selected:
        sources = [final] + units_by_parent.get(final.id, [])
        sources_by_final[final.id] = sources
        result_execution_ids.update(e.id for e in sources)
    return sources_by_final, result_execution_ids


def _result_status_counts(result_execution_ids):
    result_counts = {}
    if result_execution_ids:
        result_rows = (TestResult.query
                       .with_entities(TestResult.execution_id,
                                      TestResult.status,
                                      func.count(TestResult.id))
                       .filter(TestResult.execution_id.in_(result_execution_ids))
                       .group_by(TestResult.execution_id, TestResult.status)
                       .all())
        for execution_id, status, count in result_rows:
            result_counts.setdefault(execution_id, {})[_enum_value(status)] = count
    return result_counts



_ROLLUP_FILTER_KEYS = {"project_id", "days", "from_date", "to_date",
                       "framework", "tz"}


def _rollup_compatible(filters):
    """Whether every active filter dimension is one the per-run rollup
    table reproduces exactly. Any other non-empty filter falls back to
    the live chain-resolution path — never approximated."""
    for key, value in (filters or {}).items():
        if key in _ROLLUP_FILTER_KEYS:
            continue
        if isinstance(value, (list, tuple)):
            if any(str(v).strip() for v in value):
                return False
        elif str(value or "").strip():
            return False
    return True


def _trend_from_rollup(user, filters, tz=None):
    """Trend input rows from report_run_rollups with exact live parity.

    Rows are keyed by resolved logical run with the final attempt's
    finished instant, so viewer-local day bucketing, window bounds,
    ordering, capping and truncation semantics are identical to the live
    path — only the chain-resolution scan is skipped."""
    from ..models import ReportRunRollup
    since, until, days, _custom = _window_bounds(filters, tz)
    ids = visible_project_ids(user)
    q = ReportRunRollup.query.filter(
        ReportRunRollup.project_id.in_(ids or [""]))
    project_id = (filters.get("project_id") or "").strip()
    if project_id:
        q = q.filter(ReportRunRollup.project_id ==
                     (project_id if project_id in ids else ""))
    framework = (filters.get("framework") or "").strip()
    if framework:
        q = q.filter(ReportRunRollup.framework == framework)
    # SQL-side window bound (indexed) so the rollup actually reduces the
    # scan; the Python re-check below keeps exact viewer-window semantics.
    q = q.filter(ReportRunRollup.finished_at >= datetime_bound(since))
    if until is not None:
        q = q.filter(ReportRunRollup.finished_at < datetime_bound(until))
    rows = []
    for r in q.all():
        fin = _aw(r.finished_at)
        if fin < since or (until is not None and fin >= until):
            continue
        rows.append(r)
    rows.sort(key=lambda r: _aw(r.finished_at), reverse=True)
    total = len(rows)
    rows = rows[:MAX_REPORT_ROWS]
    rows.reverse()
    selected = []
    for r in rows:
        selected.append({
            "day_instant": _aw(r.finished_at), "outcome": r.outcome,
            "duration_s": r.duration_s,
            "case_passed": r.case_passed, "case_failed": r.case_failed,
            "case_error": r.case_error, "case_skipped": r.case_skipped})
    return {"selected": selected, "days": days, "total": total,
            "bounded_count": len(rows)}


def _trend_rows_from_inputs(inputs, days, total, bounded_count, filters,
                            tz=None):
    """Shared aggregation for live and rollup trend inputs. Each input is
    a mapping with day_instant/outcome/duration_s/case_* — the shape both
    sources produce after resolution."""
    zone_name = _zone_name(tz)
    by_day = {}
    duration_points = []
    for item in inputs:
        d = _day(item["day_instant"], tz) if not isinstance(
            item["day_instant"], str) else item["day_instant"]
        row = by_day.setdefault(d, {
            "day": d, "logical_runs": 0, "passed_runs": 0,
            "failed_runs": 0, "incomplete_runs": 0, "none_runs": 0,
            "case_passed": 0, "case_failed": 0, "case_error": 0,
            "case_skipped": 0, "durations": []})
        row["logical_runs"] += 1
        oc = item["outcome"] or "none"
        row[{"passed": "passed_runs", "failed": "failed_runs",
             "incomplete": "incomplete_runs"}.get(oc, "none_runs")] += 1
        for st in ("passed", "failed", "error", "skipped"):
            row["case_" + st] += item["case_" + st]
        if item["duration_s"] is not None:
            row["durations"].append(item["duration_s"])
            duration_points.append({"day": d,
                                    "seconds": round(item["duration_s"], 2)})
    trend_rows, outcome_rows, pass_rows = [], [], []
    for d in sorted(by_day):
        r = by_day[d]
        denom = r["case_passed"] + r["case_failed"] + r["case_error"]
        durations = r.pop("durations")
        r["case_pass_rate"] = round(100 * r["case_passed"] / denom, 1) if denom else None
        r["avg_duration_s"] = round(sum(durations) / len(durations), 1) if durations else None
        trend_rows.append(r)
        outcome_rows.append({"day": d, "passed": r["passed_runs"],
                             "failed": r["failed_runs"],
                             "incomplete": r["incomplete_runs"],
                             "none": r["none_runs"]})
        pass_rows.append({"day": d, "passed": r["case_passed"],
                          "failed": r["case_failed"], "error": r["case_error"],
                          "skipped": r["case_skipped"]})
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": zone_name,
        "days": days, "rows": trend_rows, "total": total,
        "truncated": total > bounded_count, "max_rows": MAX_REPORT_ROWS,
        "outcome_trend": outcome_rows, "pass_rate": pass_rows,
        "durations": duration_points,
        "counting": "logical runs; final resolved attempt; case pass-rate excludes skipped",
    }

def _trend_input_item(final, sources_by_final, result_counts):
    item = {"day_instant": _aw(final.finished_at),
            "outcome": _enum_value(final.outcome) or "none",
            "duration_s": None,
            "case_passed": 0, "case_failed": 0,
            "case_error": 0, "case_skipped": 0}
    for source in sources_by_final[final.id]:
        counts = result_counts.get(source.id, {})
        for st in ("passed", "failed", "error", "skipped"):
            item["case_" + st] += counts.get(st, 0)
    if final.started_at and final.finished_at:
        secs = (_aw(final.finished_at) - _aw(final.started_at)).total_seconds()
        if secs >= 0:
            item["duration_s"] = secs
    return item


def trend_report(user, filters, tz=None):
    """Pass-rate/duration trends using logical-run semantics.

    Retry chains are resolved before metadata filters so retries cannot
    inflate counts. The source set is terminal logical-role attempts in the
    rolling window ending now: an older missing chain head cannot change the
    final resolved attempt, because any later terminal retry would also be
    inside that window. A run belongs to the day its final resolved terminal
    attempt finished; case pass rates use that attempt's parsed results (plus
    unit-child results for partitioned parents), with skipped cases excluded
    from the denominator. Output is bounded to MAX_REPORT_ROWS logical runs
    and truncation is disclosed.
    """
    if _rollup_compatible(filters):
        # Completeness invariant: the rollup is derived data and the
        # background tick can lag, so a read must either be fully current
        # or fall back to live chain resolution — never silently miss
        # executions finished since the watermark.
        from .rollup import ensure_rollup_current
        if ensure_rollup_current():
            rolled = _trend_from_rollup(user, filters, tz=tz)
            return _trend_rows_from_inputs(
                rolled["selected"], rolled["days"], rolled["total"],
                rolled["bounded_count"], filters, tz=tz)
    selection = _select_logical_runs(user, filters, tz=tz)
    selected = selection["selected"]
    days = selection["days"]
    total = selection["total"]
    bounded_count = selection["bounded_count"]
    sources_by_final, result_execution_ids = _logical_result_sources(selected)
    result_counts = _result_status_counts(result_execution_ids)

    inputs = [_trend_input_item(final, sources_by_final, result_counts)
              for _run, final in selected]
    return _trend_rows_from_inputs(inputs, days, total, bounded_count,
                                   filters, tz=tz)


def _case_run_status(counts):
    for status in ("error", "failed", "passed", "skipped"):
        if counts.get(status):
            return status
    return "skipped"


def _display_case(case_ref, case_name, classname):
    if classname and case_name:
        return f"{classname}.{case_name}"
    return case_name or case_ref or classname or "(unnamed case)"


def _failure_selection(user, filters, tz):
    selection = _select_logical_runs(user, filters, tz=tz)
    selected = selection["selected"]
    sources_by_final, result_execution_ids = _logical_result_sources(selected)
    finals_by_id = {final.id: final for _run, final in selected}
    source_to_final = {source.id: final_id
                       for final_id, sources in sources_by_final.items()
                       for source in sources}
    project_ids = {final.project_id for _run, final in selected}
    projects = {}
    if project_ids:
        projects = {p.id: p.name for p in Project.query.filter(
            Project.id.in_(project_ids)).all()}
    return (selection, result_execution_ids, finals_by_id,
            source_to_final, projects)


def _failure_grouped_rows(result_execution_ids):
    if not result_execution_ids:
        return []
    return (TestResult.query
            .with_entities(TestResult.execution_id,
                           TestResult.case_ref,
                           TestResult.case_name,
                           TestResult.classname,
                           TestResult.status,
                           func.count(TestResult.id))
            .filter(TestResult.execution_id.in_(result_execution_ids))
            .group_by(TestResult.execution_id,
                      TestResult.case_ref,
                      TestResult.case_name,
                      TestResult.classname,
                      TestResult.status)
            .yield_per(1000))


def _failure_case_metadata(key, final, projects, suite, case_ref,
                           case_name, classname):
    return {
        "_key": key,
        "project_id": final.project_id,
        "project": projects.get(final.project_id, final.project_id),
        "suite": suite,
        "case_ref": case_ref or "",
        "case_name": case_name or "",
        "classname": classname or "",
        "display_case": _display_case(case_ref or "", case_name or "",
                                      classname or ""),
    }


def _count_failure_rows(grouped_rows, source_to_final, finals_by_id,
                        projects):
    case_run_counts = {}
    case_meta = {}
    for execution_id, case_ref, case_name, classname, status, count in grouped_rows:
        final_id = source_to_final.get(execution_id)
        final = finals_by_id.get(final_id)
        if final is None:
            continue
        suite = final.snapshot().get("suite_name") or "(no suite)"
        key = (final.project_id, suite, case_ref or "",
               case_name or "", classname or "")
        case_meta.setdefault(key, _failure_case_metadata(
            key, final, projects, suite, case_ref, case_name, classname))
        st = _enum_value(status)
        counts = case_run_counts.setdefault((final_id, key), {})
        counts[st] = counts.get(st, 0) + count
    return case_run_counts, case_meta


def _failure_run_stats(case_run_counts, case_meta):
    stats = {}
    for (final_id, key), counts in case_run_counts.items():
        status = _case_run_status(counts)
        row = stats.setdefault(key, dict(case_meta[key], runs=0, passed=0,
                                         failed=0, error=0, skipped=0))
        row["runs"] += 1
        row[status] += 1
    return stats


def _case_sort(row):
    return (row["project"].lower(), row["suite"].lower(),
            row["display_case"].lower())


def _finalize_failure_row(row):
    executed = row["passed"] + row["failed"] + row["error"]
    failures = row["failed"] + row["error"]
    row["executed_runs"] = executed
    row["failure_count"] = failures
    row["failure_rate"] = round(100 * failures / executed, 1) if executed else None
    row["instability_score"] = (round(200 * min(row["passed"], failures) / executed, 1)
                                if executed else 0.0)
    row["flaky_candidate"] = (executed >= FLAKY_MIN_EXECUTED_RUNS
                              and row["passed"] > 0 and failures > 0)
    return row


def _rank_failure_rows(rows):
    top_all = [r for r in rows if r["failure_count"]]
    top_all.sort(key=lambda r: (-r["failure_count"], -(r["failure_rate"] or 0),
                                *_case_sort(r)))
    flaky_all = [r for r in rows if r["flaky_candidate"]]
    flaky_all.sort(key=lambda r: (-r["instability_score"], -r["executed_runs"],
                                  *_case_sort(r)))
    top_rows = top_all[:MAX_CASE_ROWS]
    flaky_rows = flaky_all[:MAX_CASE_ROWS]
    for rank, row in enumerate(top_rows, 1):
        row["top_failing_rank"] = rank
    for rank, row in enumerate(flaky_rows, 1):
        row["flaky_rank"] = rank
    for row in rows:
        row.setdefault("top_failing_rank", None)
        row.setdefault("flaky_rank", None)
    return top_all, flaky_all, top_rows, flaky_rows


def failure_report(user, filters, tz=None):
    """Top-failing and flaky test-case report over terminal logical runs.

    A test case contributes at most one status per logical run. Multiple
    iterations/rows in that run collapse by severity: error, failed, passed,
    then skipped. Flaky candidate heuristic: at least FLAKY_MIN_EXECUTED_RUNS
    executed logical runs (passed+failed+error, skips excluded), with at least
    one passed and one failed/error run. Instability is
    2*min(passed, failed+error)/executed, so perfectly balanced alternation
    approaches 100 while a rare one-off failure approaches zero.
    """
    (selection, result_execution_ids, finals_by_id,
     source_to_final, projects) = _failure_selection(
         user, filters, tz)
    grouped_rows = _failure_grouped_rows(result_execution_ids)
    case_run_counts, case_meta = _count_failure_rows(
        grouped_rows, source_to_final, finals_by_id, projects)
    stats = _failure_run_stats(case_run_counts, case_meta)
    rows = [_finalize_failure_row(row) for row in stats.values()]
    top_all, flaky_all, top_rows, flaky_rows = _rank_failure_rows(rows)

    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz),
        "days": selection["days"], "rows": top_rows,
        "top_failing": top_rows, "flaky": flaky_rows,
        "total": selection["total"],
        "truncated": selection["total"] > selection["bounded_count"],
        "max_rows": MAX_REPORT_ROWS,
        "total_cases": len(rows),
        "failing_cases": len(top_all), "flaky_cases": len(flaky_all),
        "cases_truncated": len(top_all) > len(top_rows) or len(flaky_all) > len(flaky_rows),
        "max_case_rows": MAX_CASE_ROWS,
        "chart_rows": [{"case": r["display_case"][:80],
                        "count": r["failure_count"]} for r in top_rows[:10]],
        "counting": "logical runs; one status per case per run; skips excluded from executed denominator",
        "flaky_heuristic": (f"executed logical runs >= {FLAKY_MIN_EXECUTED_RUNS}, at least one pass "
                            "and one failure/error; instability=2*min(pass,fail)/executed"),
    }


def failure_csv(report):
    """Case-row CSV for the top-failing/flaky report."""
    import csv
    import io
    import json
    out = io.StringIO()
    fields = ["project", "suite", "case", "case_ref", "case_name", "classname",
              "logical_runs", "executed_runs", "passed", "failed", "error",
              "skipped", "failure_count", "failure_rate", "instability_score",
              "flaky_candidate", "top_failing_rank", "flaky_rank", "tz",
              "generated_at_utc", "report_type", "total_cases", "truncated",
              "max_case_rows", "filters_json", "generated_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = json.dumps(report.get("filters", {}), sort_keys=True)
    combined = {}
    for row in report["top_failing"] + report["flaky"]:
        combined[row["_key"]] = row
    rows = sorted(combined.values(),
                  key=lambda r: (r["top_failing_rank"] is None,
                                 r["top_failing_rank"] or 10**9,
                                 r["flaky_rank"] or 10**9))
    for r in rows:
        w.writerow({
            "project": _csv_safe(r["project"]),
            "suite": _csv_safe(r["suite"]),
            "case": _csv_safe(r["display_case"]),
            "case_ref": _csv_safe(r["case_ref"]),
            "case_name": _csv_safe(r["case_name"]),
            "classname": _csv_safe(r["classname"]),
            "logical_runs": r["runs"],
            "executed_runs": r["executed_runs"],
            "passed": r["passed"], "failed": r["failed"],
            "error": r["error"], "skipped": r["skipped"],
            "failure_count": r["failure_count"],
            "failure_rate": r["failure_rate"],
            "instability_score": r["instability_score"],
            "flaky_candidate": "true" if r["flaky_candidate"] else "false",
            "top_failing_rank": r["top_failing_rank"] or "",
            "flaky_rank": r["flaky_rank"] or "",
            "tz": report["timezone"],
            "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "failures",
            "total_cases": report["total_cases"],
            "truncated": "true" if report["cases_truncated"] or report["truncated"] else "false",
            "max_case_rows": report["max_case_rows"],
            "filters_json": filters_json,
        })
    return out.getvalue()


def _failure_evidence_counts(final, sources_by_final, result_counts):
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for source in sources_by_final.get(final.id, [final]):
        source_counts = result_counts.get(source.id, {})
        for st in counts:
            counts[st] += source_counts.get(st, 0)
    return counts


def _failure_kind(final, sources_by_final, result_counts):
    kind = (final.error_kind or "").strip()
    outcome = _enum_value(final.outcome)
    counts = _failure_evidence_counts(final, sources_by_final, result_counts)
    has_test_failure = bool(counts["failed"] or counts["error"])
    if not kind and outcome == "failed" and has_test_failure:
        kind = "test failure"
    elif not kind and outcome != "passed":
        kind = "uncategorized"
    if not kind or outcome == "passed":
        return ""
    return kind


def _accumulate_failure_kind(by_kind, kind, final):
    row = by_kind.setdefault(kind, {
        "kind": kind, "logical_runs": 0, "projects": set(),
        "latest_finished": None, "example_execution_id": ""})
    row["logical_runs"] += 1
    row["projects"].add(final.project_id)
    if (row["latest_finished"] is None
            or _aw(final.finished_at) > _aw(row["latest_finished"])):
        row["latest_finished"] = final.finished_at
        row["example_execution_id"] = final.id


def failure_analysis_report(user, filters, tz=None):
    """Failure-kind breakdown over non-passed terminal logical runs.

    Explicit `error_kind` values win. Otherwise a failed logical run with
    failed/error parsed case evidence is classified as a test failure;
    non-passed runs with neither evidence nor a recorded kind stay honestly
    uncategorized instead of being folded into test failure.
    """
    selection = _select_logical_runs(user, filters, tz=tz)
    selected = selection["selected"]
    sources_by_final, result_execution_ids = _logical_result_sources(selected)
    result_counts = _result_status_counts(result_execution_ids)
    by_kind = {}
    analyzed = 0
    for _run, final in selected:
        kind = _failure_kind(final, sources_by_final, result_counts)
        if not kind:
            continue
        analyzed += 1
        _accumulate_failure_kind(by_kind, kind, final)
    order = {"test failure": 0, "license": 1, "config": 2,
             "infrastructure": 3, "execution": 4, "uncategorized": 5}
    rows = list(by_kind.values())
    rows.sort(key=lambda r: (-r["logical_runs"], order.get(r["kind"], 90),
                             r["kind"]))
    for row in rows:
        row["project_count"] = len(row.pop("projects"))
        row["share_pct"] = (round(100 * row["logical_runs"] / analyzed, 1)
                            if analyzed else None)
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz),
        "days": selection["days"], "rows": rows,
        "total": selection["total"], "analyzed_failures": analyzed,
        "truncated": selection["total"] > selection["bounded_count"],
        "max_rows": MAX_REPORT_ROWS,
        "counting": "logical runs; passed runs excluded; explicit error_kind wins; test failure requires failed/error case evidence",
    }


def failure_analysis_csv(report):
    """Failure-kind rows for the failure-analysis report."""
    import csv
    import io
    import json
    out = io.StringIO()
    fields = ["kind", "logical_runs", "share_pct", "project_count",
              "latest_finished_at_utc", "example_execution_id", "tz",
              "generated_at_utc", "report_type", "analyzed_failures",
              "total_logical_runs", "truncated", "max_rows", "filters_json",
              "generated_at_local", "latest_finished_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = json.dumps(report.get("filters", {}), sort_keys=True)
    for r in report["rows"]:
        w.writerow({
            "kind": _csv_safe(r["kind"]),
            "logical_runs": r["logical_runs"],
            "share_pct": r["share_pct"],
            "project_count": r["project_count"],
            "latest_finished_at_utc": _aw(r["latest_finished"]).isoformat()
                                      if r["latest_finished"] else "",
            "latest_finished_at_local": _report_instant_display(
                r["latest_finished"], report),
            "example_execution_id": r["example_execution_id"],
            "tz": report["timezone"],
            "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "failure-analysis",
            "analyzed_failures": report["analyzed_failures"],
            "total_logical_runs": report["total"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"],
            "filters_json": filters_json,
        })
    return out.getvalue()


def _scope_allows(scope_json, visible_ids):
    """Empty scope is a wildcard; malformed scope data fails closed."""
    if not visible_ids:
        return False
    try:
        raw_scope = json.loads(scope_json or "[]")
    except (TypeError, ValueError):
        return False
    if not isinstance(raw_scope, list):
        return False
    allowed = set(raw_scope)
    return not allowed or bool(allowed.intersection(visible_ids))


def _traceability_release_items(ids, project_id):
    query = (db.session.query(ReleaseItem, Release)
             .join(Release, ReleaseItem.release_id == Release.id)
             .filter(Release.project_id.in_(ids or [""])))
    if project_id:
        query = query.filter(Release.project_id ==
                             (project_id if project_id in ids else ""))
    return query.count(), (query.order_by(Release.name, ReleaseItem.path)
                           .limit(MAX_REPORT_ROWS).all())


def _traceability_candidates(ids, item_rows):
    source_ids = [item.source_item_id for item, _release in item_rows
                  if item.source_item_id]
    direct_items = {item.id: item for item in DiscoveredItem.query.filter(
        DiscoveredItem.id.in_(source_ids or [""])).all()}
    unresolved_pairs = {(item.kind, canonical_repo_path(item.path))
                        for item, _release in item_rows
                        if item.source_item_id not in direct_items}
    candidates_by_pair = {}
    if unresolved_pairs:
        paths = [path for _kind, path in unresolved_pairs]
        kinds = [kind for kind, _path in unresolved_pairs]
        path_spellings = sorted({
            spelling for path in paths
            for spelling in repo_path_spellings(path)})
        candidates = DiscoveredItem.query.filter(
            DiscoveredItem.project_id.in_(ids or [""]),
            DiscoveredItem.kind.in_(kinds),
            DiscoveredItem.path.in_(path_spellings)).all()
        for candidate in candidates:
            pair = (candidate.kind, canonical_repo_path(candidate.path))
            if pair in unresolved_pairs:
                candidates_by_pair.setdefault(pair, []).append(candidate)
    return direct_items, candidates_by_pair


def _traceability_evidence(selected, sources_by_final):
    evidence = {}
    for _run, final in selected:
        target = final.snapshot().get("source_target") or {}
        key = (final.project_id, target.get("binding_id") or "",
               target.get("kind") or "",
               canonical_repo_path(target.get("path") or ""))
        if all(key):
            evidence.setdefault(key, []).append(
                (final, sources_by_final.get(final.id, [])))
    return evidence


def _traceability_link(item, direct, candidates):
    if direct is not None:
        return {"binding_id": direct.binding_id,
                "name": direct.name or item.path,
                "framework": direct.framework or "katalon",
                "link_state": "linked"}
    if candidates:
        bindings = {candidate.binding_id for candidate in candidates}
        if len(bindings) == 1:
            candidate = candidates[0]
            return {"binding_id": candidate.binding_id,
                    "name": candidate.name or item.path,
                    "framework": candidate.framework or "katalon",
                    "link_state": "inferred"}
        return {"binding_id": "", "name": item.path, "framework": "",
                "link_state": "ambiguous"}
    return {"binding_id": "", "name": item.path, "framework": "",
            "link_state": "unresolved"}


def _traceability_match_stats(matches, result_counts):
    stats = {"passed": 0, "failed": 0, "incomplete": 0, "none": 0,
             "case_passed": 0, "case_failed": 0, "case_error": 0,
             "case_skipped": 0, "latest": None,
             "duration_total": 0.0, "duration_count": 0}
    for final, sources in matches:
        outcome = _enum_value(final.outcome) or "none"
        stats[outcome if outcome in stats else "none"] += 1
        if stats["latest"] is None or \
                _aw(final.finished_at) > _aw(stats["latest"].finished_at):
            stats["latest"] = final
        if final.started_at and final.finished_at:
            stats["duration_total"] += max(
                0.0, (_aw(final.finished_at) -
                      _aw(final.started_at)).total_seconds())
            stats["duration_count"] += 1
        for source in sources:
            counts = result_counts.get(source.id, {})
            stats["case_passed"] += counts.get("passed", 0)
            stats["case_failed"] += counts.get("failed", 0)
            stats["case_error"] += counts.get("error", 0)
            stats["case_skipped"] += counts.get("skipped", 0)
    return stats


def _traceability_coverage(count, latest_outcome):
    if not count:
        return "no evidence"
    return {"passed": "passing", "failed": "failing",
            "incomplete": "incomplete"}.get(latest_outcome, "no outcome")


def _traceability_row(item, release, link, matches, result_counts):
    stats = _traceability_match_stats(matches, result_counts)
    count = len(matches)
    latest = stats["latest"]
    latest_outcome = (_enum_value(latest.outcome) or "none") if latest else ""
    coverage = _traceability_coverage(count, latest_outcome)
    denominator = (stats["case_passed"] + stats["case_failed"] +
                   stats["case_error"])
    row = {
        "release_id": release.id, "release": release.name,
        "release_status": release.status, "project_id": release.project_id,
        "kind": item.kind, "path": item.path, "name": link["name"],
        "framework": link["framework"], "link_state": link["link_state"],
        "runs": count, "passed": stats["passed"],
        "failed": stats["failed"], "incomplete": stats["incomplete"],
        "none": stats["none"],
        "run_pass_rate": round(100 * stats["passed"] / count, 1)
        if count else None,
        "case_passed": stats["case_passed"],
        "case_failed": stats["case_failed"],
        "case_error": stats["case_error"],
        "case_skipped": stats["case_skipped"],
        "case_pass_rate": round(100 * stats["case_passed"] /
                                denominator, 1) if denominator else None,
        "avg_duration_s": round(stats["duration_total"] /
                                stats["duration_count"], 1)
        if stats["duration_count"] else None,
        "latest_finished_at": latest.finished_at if latest else None,
        "latest_outcome": latest_outcome,
        "coverage": coverage,
    }
    return row, coverage


def _traceability_rows(item_rows, direct_items, candidates_by_pair,
                       evidence, result_counts):
    rows, status_counts = [], {}
    for item, release in item_rows:
        item_path = canonical_repo_path(item.path)
        pair = (item.kind, item_path)
        link = _traceability_link(item, direct_items.get(item.source_item_id),
                                  candidates_by_pair.get(pair, []))
        key = (release.project_id, link["binding_id"], item.kind, item_path)
        matches = evidence.get(key, []) if link["binding_id"] else []
        row, coverage = _traceability_row(item, release, link, matches,
                                          result_counts)
        rows.append(row)
        status_counts[coverage] = status_counts.get(coverage, 0) + 1
    return rows, status_counts


def traceability_report(user, filters, tz=None):
    """Release-to-repository-target traceability and execution evidence."""
    ids = visible_project_ids(user)
    days = _bounded_days(filters.get("days"))
    project_id = (filters.get("project_id") or "").strip()
    total_items, item_rows = _traceability_release_items(ids, project_id)
    direct_items, candidates_by_pair = _traceability_candidates(ids, item_rows)
    selection = _select_logical_runs(user, filters, tz=tz)
    selected = selection["selected"]
    sources_by_final, result_ids = _logical_result_sources(selected)
    result_counts = _result_status_counts(result_ids)
    evidence = _traceability_evidence(selected, sources_by_final)
    rows, status_counts = _traceability_rows(
        item_rows, direct_items, candidates_by_pair, evidence, result_counts)
    projects = {project.id: project.name for project in
                Project.query.filter(Project.id.in_(ids or [""])).all()}
    for row in rows:
        row["project"] = projects.get(row["project_id"], row["project_id"])
    rank = {"failing": 0, "no evidence": 1, "incomplete": 2,
            "no outcome": 3, "passing": 4}
    rows.sort(key=lambda row: (rank.get(row["coverage"], 5), -row["runs"],
                               row["release"].lower(), row["path"]))
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters), "timezone": _zone_name(tz),
        "days": days, "rows": rows, "total": total_items,
        "evidence_runs": sum(row["runs"] for row in rows),
        "status_counts": status_counts,
        "rows_truncated": total_items > len(item_rows),
        "runs_truncated": selection["total"] > selection["bounded_count"],
        "truncated": (total_items > len(item_rows)
                      or selection["total"] > selection["bounded_count"]),
        "max_rows": MAX_REPORT_ROWS,
        "counting": "release items matched exactly by project+binding+kind+path to terminal logical-run source targets; retries count once; ambiguous same-path bindings are never conflated; no requirement/issue-link model exists yet",
    }


def traceability_csv(report):
    """CSV rows for release traceability."""
    import csv
    import io
    import json as _json
    out = io.StringIO()
    fields = ["release", "release_status", "project", "kind", "path", "name",
              "framework", "link_state", "coverage", "logical_runs",
              "passed", "failed", "incomplete", "none", "run_pass_rate",
              "case_passed", "case_failed", "case_error", "case_skipped",
              "case_pass_rate", "avg_duration_s", "latest_finished_at_utc",
              "latest_outcome", "tz", "generated_at_utc", "report_type",
              "total_release_items", "evidence_runs", "truncated",
              "max_rows", "filters_json", "generated_at_local",
              "latest_finished_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = _json.dumps(report.get("filters", {}), sort_keys=True)
    for r in report["rows"]:
        w.writerow({
            "release": _csv_safe(r["release"]),
            "release_status": r["release_status"],
            "project": _csv_safe(r.get("project", "")),
            "kind": r["kind"], "path": _csv_safe(r["path"]),
            "name": _csv_safe(r["name"]), "framework": r["framework"],
            "link_state": r["link_state"], "coverage": r["coverage"],
            "logical_runs": r["runs"], "passed": r["passed"],
            "failed": r["failed"], "incomplete": r["incomplete"],
            "none": r["none"], "run_pass_rate": r["run_pass_rate"],
            "case_passed": r["case_passed"],
            "case_failed": r["case_failed"],
            "case_error": r["case_error"],
            "case_skipped": r["case_skipped"],
            "case_pass_rate": r["case_pass_rate"],
            "avg_duration_s": r["avg_duration_s"],
            "latest_finished_at_utc": (_aw(r["latest_finished_at"]).isoformat()
                                       if r["latest_finished_at"] else ""),
            "latest_finished_at_local": _report_instant_display(
                r["latest_finished_at"], report),
            "latest_outcome": r["latest_outcome"], "tz": report["timezone"],
            "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "traceability",
            "total_release_items": report["total"],
            "evidence_runs": report["evidence_runs"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"], "filters_json": filters_json,
        })
    return out.getvalue()


def audit_compliance_report(_user, filters, tz=None):
    """Admin-only audit/compliance summary and bounded event rows.

    Event-type aggregates are computed in SQL over the full selected window;
    the detailed rows are separately capped at MAX_REPORT_ROWS and truncation
    is disclosed. Audit details were redacted before persistence by the audit
    writer. This report is global system evidence and must only be exposed to
    Admin users by the route layer.
    """
    since, until, days, _custom = _window_bounds(filters, tz)
    q = AuditEvent.query.filter(
        AuditEvent.occurred_at >= datetime_bound(since))
    if until is not None:
        q = q.filter(AuditEvent.occurred_at < datetime_bound(until))
    event_filter = (filters.get("event") or "").strip()
    username_filter = (filters.get("username") or "").strip()
    if event_filter:
        q = q.filter(AuditEvent.event == event_filter)
    if username_filter:
        q = q.filter(AuditEvent.username == username_filter)
    total = q.count()
    rows = (q.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
            .limit(MAX_REPORT_ROWS).all())
    aggregates = []
    agg_rows = (q.with_entities(
        AuditEvent.event,
        func.count(AuditEvent.id),
        func.count(func.distinct(AuditEvent.username)),
        func.min(AuditEvent.occurred_at),
        func.max(AuditEvent.occurred_at))
        .group_by(AuditEvent.event)
        .order_by(func.count(AuditEvent.id).desc(), AuditEvent.event)
        .all())
    for event, count, users, first, last in agg_rows:
        aggregates.append({"event": event, "count": count,
                           "user_count": users,
                           "first_at": first, "last_at": last})
    distinct_users = (q.with_entities(func.count(func.distinct(AuditEvent.username)))
                      .scalar() or 0)
    export_count = (q.filter(AuditEvent.event.like("%export%")).count())
    detail_rows = [{
        "id": row.id, "occurred_at": row.occurred_at,
        "username": row.username, "event": row.event,
        "detail": row.detail,
    } for row in rows]
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz), "days": days,
        "rows": detail_rows, "aggregates": aggregates,
        "total": total, "distinct_users": distinct_users,
        "event_type_count": len(aggregates), "export_count": export_count,
        "truncated": total > len(detail_rows), "max_rows": MAX_REPORT_ROWS,
        "counting": "admin-only global audit events in the selected window; event aggregates cover the full window while detail rows are capped and truncation is disclosed",
    }


def audit_compliance_csv(report):
    """Detailed audit-event CSV rows plus report metadata."""
    import csv
    import io
    import json as _json
    out = io.StringIO()
    fields = ["audit_id", "occurred_at_utc", "username", "event", "detail",
              "tz", "generated_at_utc", "report_type", "total_events",
              "truncated", "max_rows", "filters_json", "generated_at_local",
              "occurred_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = _json.dumps(report.get("filters", {}), sort_keys=True)
    for r in report["rows"]:
        w.writerow({
            "audit_id": r["id"],
            "occurred_at_utc": _aw(r["occurred_at"]).isoformat(),
            "occurred_at_local": _report_instant_display(
                r["occurred_at"], report),
            "username": _csv_safe(r["username"]),
            "event": _csv_safe(r["event"]),
            "detail": _csv_safe(r["detail"]),
            "tz": report["timezone"], "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "audit-compliance",
            "total_events": report["total"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"], "filters_json": filters_json,
        })
    return out.getvalue()


def _framework_row():
    return {
        "framework": "", "runs": 0, "passed": 0,
        "failed": 0, "incomplete": 0, "none": 0,
        "run_pass_rate": None, "case_passed": 0,
        "case_failed": 0, "case_error": 0, "case_skipped": 0,
        "case_pass_rate": None, "duration_total": 0.0,
        "duration_count": 0, "avg_duration_s": None,
        "projects": set(), "project_count": 0,
    }


def _framework_attribution(snap, final):
    st = snap.get("source_target") or {}
    if st.get("framework"):
        return st["framework"]
    if st or final.suite_id or snap.get("suite_id"):
        return "katalon"
    return "unknown"


def _accumulate_framework_run(row, final, sources_by_final, result_counts):
    row["runs"] += 1
    row["projects"].add(final.project_id)
    outcome = _enum_value(final.outcome) or "none"
    row[{"passed": "passed", "failed": "failed",
         "incomplete": "incomplete"}.get(outcome, "none")] += 1
    if final.started_at and final.finished_at:
        row["duration_total"] += max(
            0.0, (_aw(final.finished_at)
                  - _aw(final.started_at)).total_seconds())
        row["duration_count"] += 1
    for source in sources_by_final.get(final.id, []):
        counts = result_counts.get(source.id, {})
        row["case_passed"] += counts.get("passed", 0)
        row["case_failed"] += counts.get("failed", 0)
        row["case_error"] += counts.get("error", 0)
        row["case_skipped"] += counts.get("skipped", 0)


def _finalize_framework_row(row):
    if row["runs"]:
        row["run_pass_rate"] = round(
            100 * row["passed"] / row["runs"], 1)
    denom = row["case_passed"] + row["case_failed"] + row["case_error"]
    if denom:
        row["case_pass_rate"] = round(100 * row["case_passed"] / denom, 1)
    if row["duration_count"]:
        row["avg_duration_s"] = round(
            row["duration_total"] / row["duration_count"], 1)
    row["project_count"] = len(row["projects"])
    row["projects"] = sorted(row["projects"])
    row.pop("duration_total", None)
    row.pop("duration_count", None)
    return row


def framework_comparison_report(user, filters, tz=None):
    """Compare outcome/case/duration metrics by attributed test framework.

    Framework attribution comes from the immutable repository source target;
    app-side and legacy KRE suites are Katalon. Native collection operations
    are inventory maintenance, not test executions, and are excluded with a
    disclosed count. Ambiguous legacy rows remain in an explicit unknown
    bucket rather than being guessed into a framework.
    """
    selection = _select_logical_runs(user, filters, tz=tz)
    selected = selection["selected"]
    sources_by_final, result_ids = _logical_result_sources(selected)
    result_counts = _result_status_counts(result_ids)
    rows = {}
    excluded_collection_ops = 0

    for _run, final in selected:
        snap = final.snapshot()
        rc = snap.get("run_config") or {}
        if rc.get("native_collect"):
            excluded_collection_ops += 1
            continue
        framework = _framework_attribution(snap, final)
        row = rows.get(framework)
        if row is None:
            row = rows[framework] = _framework_row()
            row["framework"] = framework
        _accumulate_framework_run(
            row, final, sources_by_final, result_counts)

    out = [_finalize_framework_row(row) for row in rows.values()]
    out.sort(key=lambda r: (-r["runs"], r["framework"]))
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz), "days": selection["days"],
        "rows": out, "total": sum(r["runs"] for r in out),
        "excluded_collection_ops": excluded_collection_ops,
        "truncated": selection["total"] > selection["bounded_count"],
        "max_rows": MAX_REPORT_ROWS,
        "counting": "terminal logical runs by immutable framework attribution; retries count once; case pass-rate excludes skipped; native collection operations are excluded and disclosed; ambiguous legacy rows remain unknown",
    }


def framework_comparison_csv(report):
    """CSV rows for framework comparison."""
    import csv
    import io
    import json as _json
    out = io.StringIO()
    fields = ["framework", "logical_runs", "passed", "failed", "incomplete",
              "none", "run_pass_rate", "case_passed", "case_failed",
              "case_error", "case_skipped", "case_pass_rate",
              "avg_duration_s", "project_count", "tz", "generated_at_utc",
              "report_type", "total_logical_runs", "excluded_collection_ops",
              "truncated", "max_rows", "filters_json", "generated_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = _json.dumps(report.get("filters", {}), sort_keys=True)
    for r in report["rows"]:
        w.writerow({
            "framework": _csv_safe(r["framework"]),
            "logical_runs": r["runs"], "passed": r["passed"],
            "failed": r["failed"], "incomplete": r["incomplete"],
            "none": r["none"], "run_pass_rate": r["run_pass_rate"],
            "case_passed": r["case_passed"],
            "case_failed": r["case_failed"],
            "case_error": r["case_error"],
            "case_skipped": r["case_skipped"],
            "case_pass_rate": r["case_pass_rate"],
            "avg_duration_s": r["avg_duration_s"],
            "project_count": r["project_count"],
            "tz": report["timezone"], "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "framework-comparison",
            "total_logical_runs": report["total"],
            "excluded_collection_ops": report["excluded_collection_ops"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"], "filters_json": filters_json,
        })
    return out.getvalue()


def _target_result_row(key, target_type, name, project_id, path="", ref=""):
    return {"key": key, "target_type": target_type, "name": name,
            "project_id": project_id, "path": path, "source_ref": ref,
            "runs": 0, "passed": 0, "failed": 0, "incomplete": 0,
            "none": 0, "success_rate": None, "duration_total": 0.0,
            "duration_count": 0, "avg_duration_s": None,
            "last_finished_at": None, "latest_outcome": ""}


def _target_identity(final, plans, suites):
    snap = final.snapshot()
    st = snap.get("source_target") or {}
    plan_id = snap.get("plan_id") or ""
    if plan_id:
        return (("plan", plan_id), "plan", plans.get(plan_id, plan_id),
                "", "")
    if final.suite_id:
        return (("suite", final.suite_id), "suite",
                suites.get(final.suite_id,
                           snap.get("suite_name") or final.suite_id),
                "", "")
    if st.get("kind") in ("suite", "collection"):
        target_path = canonical_repo_path(st.get("path") or "")
        return ((st.get("kind"), st.get("binding_id") or "", target_path),
                st.get("kind"),
                st.get("name") or target_path or "repository target",
                target_path, final.source_ref or "")
    return None


def _accumulate_target_run(row, final):
    row["runs"] += 1
    outcome = _enum_value(final.outcome) or "none"
    row[{"passed": "passed", "failed": "failed",
         "incomplete": "incomplete"}.get(outcome, "none")] += 1
    if final.started_at and final.finished_at:
        duration = max(0.0, (_aw(final.finished_at)
                             - _aw(final.started_at)).total_seconds())
        row["duration_total"] += duration
        row["duration_count"] += 1
    if (row["last_finished_at"] is None
            or _aw(final.finished_at) > _aw(row["last_finished_at"])):
        row["last_finished_at"] = final.finished_at
        row["latest_outcome"] = outcome


def _finalize_target_rows(rows, ids):
    projects = {p.id: p.name for p in Project.query.filter(Project.id.in_(ids or [""])).all()}
    out = []
    for row in rows.values():
        row["project"] = projects.get(row["project_id"], row["project_id"])
        if row["runs"]:
            row["success_rate"] = round(100 * row["passed"] / row["runs"], 1)
        if row["duration_count"]:
            row["avg_duration_s"] = round(
                row["duration_total"] / row["duration_count"], 1)
        row.pop("duration_total", None)
        row.pop("duration_count", None)
        out.append(row)
    out.sort(key=lambda r: (r["success_rate"] if r["success_rate"] is not None else 101,
                            -r["runs"], r["target_type"], r["name"].lower()))
    return out


def target_results_report(user, filters, tz=None):
    """Results grouped by plan, app-side suite, repository suite/collection.

    Rows aggregate member terminal logical runs for the target definition. In
    particular, plan rows count member suite executions; they are not yet a
    whole-plan-run rollup. Repository target identity is binding+kind+path
    from the immutable source_target snapshot, so inventory replacement does
    not split history.
    """
    selection = _select_logical_runs(user, filters, tz=tz)
    ids = visible_project_ids(user)
    plans = {p.id: p.name for p in Plan.query.filter(Plan.project_id.in_(ids or [""])).all()}
    suites = {s.id: s.name for s in Suite.query.filter(Suite.project_id.in_(ids or [""])).all()}
    rows = {}
    omitted = 0

    for _run, final in selection["selected"]:
        ident = _target_identity(final, plans, suites)
        if ident is None:
            omitted += 1
            continue
        key, target_type, name, path, ref = ident
        row = rows.get(key)
        if row is None:
            row = rows[key] = _target_result_row(
                key, target_type, name, final.project_id, path, ref)
        elif ref and row["source_ref"] != ref:
            row["source_ref"] = "multiple"
        _accumulate_target_run(row, final)

    out = _finalize_target_rows(rows, ids)
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz), "days": selection["days"],
        "rows": out, "total": sum(r["runs"] for r in out),
        "total_targets": len(out), "omitted_logical_runs": omitted,
        "truncated": selection["total"] > selection["bounded_count"],
        "max_rows": MAX_REPORT_ROWS,
        "counting": "terminal logical runs grouped by immutable target identity; plan rows aggregate member suite executions (not whole-plan-run rollups); direct test/case targets are omitted and disclosed",
    }


def target_results_csv(report):
    """CSV rows for the plan/suite/collection target report."""
    import csv
    import io
    import json as _json
    out = io.StringIO()
    fields = ["target_type", "target", "project", "path", "source_ref",
              "logical_runs", "passed", "failed", "incomplete", "none",
              "member_pass_rate", "avg_duration_s", "last_finished_at_utc",
              "latest_outcome", "tz", "generated_at_utc", "report_type",
              "total_targets", "total_logical_runs", "omitted_logical_runs",
              "truncated", "max_rows", "filters_json", "generated_at_local",
              "last_finished_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = _json.dumps(report.get("filters", {}), sort_keys=True)
    for r in report["rows"]:
        w.writerow({
            "target_type": r["target_type"],
            "target": _csv_safe(r["name"]),
            "project": _csv_safe(r.get("project", "")),
            "path": _csv_safe(r.get("path", "")),
            "source_ref": _csv_safe(r.get("source_ref", "")),
            "logical_runs": r["runs"], "passed": r["passed"],
            "failed": r["failed"], "incomplete": r["incomplete"],
            "none": r["none"], "member_pass_rate": r["success_rate"],
            "avg_duration_s": r["avg_duration_s"],
            "last_finished_at_utc": (_aw(r["last_finished_at"]).isoformat()
                                     if r["last_finished_at"] else ""),
            "last_finished_at_local": _report_instant_display(
                r["last_finished_at"], report),
            "latest_outcome": r["latest_outcome"],
            "tz": report["timezone"],
            "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "target-results",
            "total_targets": report["total_targets"],
            "total_logical_runs": report["total"],
            "omitted_logical_runs": report["omitted_logical_runs"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"], "filters_json": filters_json,
        })
    return out.getvalue()


def _runner_capacity(runner):
    return max(1, min(runner.max_slots or 1,
                      runner.license_slots or runner.max_slots or 1))


def _utilization_runner_row(runner):
    return {
        "runner_id": runner.id, "name": runner.name,
        "target_type": runner.target_type, "os_arch": runner.os_arch,
        "enabled": runner.enabled, "draining": runner.draining,
        "health": runner.health, "capacity": _runner_capacity(runner),
        "attempts": 0, "passed": 0, "failed": 0, "incomplete": 0,
        "none": 0, "busy_seconds": 0.0, "utilization_pct": 0.0,
        "pass_rate": None, "last_finished_at": None,
    }


def _utilization_runtime_row(runtime, all_runners):
    runner = all_runners.get(runtime.runner_id)
    runner_capacity = _runner_capacity(runner) if runner is not None else 1
    capacity = max(1, min(runtime.concurrency or 1, runner_capacity))
    return {
        "runtime_id": runtime.id, "name": runtime.name,
        "runtime_kind": runtime.runtime_kind,
        "runner_id": runtime.runner_id,
        "runner": runner.name if runner else "",
        "enabled": runtime.enabled, "capacity": capacity,
        "attempts": 0, "passed": 0, "failed": 0, "incomplete": 0,
        "none": 0, "busy_seconds": 0.0, "utilization_pct": 0.0,
        "pass_rate": None, "last_finished_at": None,
    }


def _visible_utilization_rows(all_runners, all_runtimes, visible_ids):
    runner_rows = {}
    runtime_rows = {}
    for runner in all_runners.values():
        if _scope_allows(runner.allowed_projects, visible_ids):
            runner_rows[runner.id] = _utilization_runner_row(runner)
    for runtime in all_runtimes.values():
        if (runtime.runner_id in runner_rows
                and _scope_allows(runtime.allowed_projects, visible_ids)):
            runtime_rows[runtime.id] = _utilization_runtime_row(
                runtime, all_runners)
    return runner_rows, runtime_rows


def _utilization_row_for_execution(rows, resource_id, all_resources, make_row):
    row = rows.get(resource_id)
    if row is None and resource_id in all_resources:
        row = rows[resource_id] = make_row(all_resources[resource_id])
    return row


def _accumulate_utilization_row(row, execution, busy, bucket):
    row["attempts"] += 1
    row[bucket] += 1
    row["busy_seconds"] += busy
    if (row["last_finished_at"] is None
            or _aw(execution.finished_at) > _aw(row["last_finished_at"])):
        row["last_finished_at"] = execution.finished_at


def _accumulate_utilization(attempts, runner_rows, runtime_rows,
                            all_runners, all_runtimes, since, window_end):
    unassigned_attempts = 0
    for execution in attempts:
        start = max(_aw(execution.started_at), since)
        end = min(_aw(execution.finished_at), window_end)
        busy = max(0.0, (end - start).total_seconds())
        outcome = _enum_value(execution.outcome) or "none"
        bucket = {"passed": "passed", "failed": "failed",
                  "incomplete": "incomplete"}.get(outcome, "none")
        if not execution.runner_id and not execution.runtime_id:
            unassigned_attempts += 1
        if execution.runner_id:
            row = _utilization_row_for_execution(
                runner_rows, execution.runner_id, all_runners,
                _utilization_runner_row)
            if row is not None:
                _accumulate_utilization_row(row, execution, busy, bucket)
        if execution.runtime_id:
            row = _utilization_row_for_execution(
                runtime_rows, execution.runtime_id, all_runtimes,
                lambda runtime: _utilization_runtime_row(runtime,
                                                         all_runners))
            if row is not None:
                _accumulate_utilization_row(row, execution, busy, bucket)
    return unassigned_attempts


def _finish_utilization_rows(rows, window_seconds):
    out = list(rows.values())
    for row in out:
        row["busy_seconds"] = round(row["busy_seconds"], 1)
        row["utilization_pct"] = round(
            100 * row["busy_seconds"] / (window_seconds * row["capacity"]), 2)
        if row["attempts"]:
            row["pass_rate"] = round(100 * row["passed"] /
                                     row["attempts"], 1)
    out.sort(key=lambda row: (-row["utilization_pct"], -row["attempts"],
                              row["name"].lower()))
    return out


def utilization_report(user, filters, tz=None):
    """Attempt-level runner/runtime utilization in the rolling window."""
    query, _base_days = scoped_executions(user, filters, windowed=False,
                                          tz=tz)
    now = datetime.now(timezone.utc)
    since, custom_until, days, _custom = _window_bounds(filters, tz)
    window_end = custom_until or now
    query = query.filter(Execution.state.in_(tuple(TERMINAL)),
                         Execution.started_at.isnot(None),
                         Execution.finished_at.isnot(None),
                         Execution.finished_at >= datetime_bound(since),
                         Execution.started_at < datetime_bound(window_end))
    total = query.count()
    attempts = (query.order_by(Execution.finished_at.desc())
                .limit(MAX_REPORT_ROWS).all())
    visible_ids = set(visible_project_ids(user))
    all_runners = {runner.id: runner for runner in Runner.query.all()}
    all_runtimes = {runtime.id: runtime
                    for runtime in RuntimeConnection.query.all()}
    runner_rows, runtime_rows = _visible_utilization_rows(
        all_runners, all_runtimes, visible_ids)
    window_seconds = max(1.0, (window_end - since).total_seconds())
    unassigned = _accumulate_utilization(
        attempts, runner_rows, runtime_rows, all_runners, all_runtimes,
        since, window_end)
    runner_out = _finish_utilization_rows(runner_rows, window_seconds)
    runtime_out = _finish_utilization_rows(runtime_rows, window_seconds)
    return {
        "generated_at": now, "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz), "days": days,
        "runner_rows": runner_out, "runtime_rows": runtime_out,
        "rows": runner_out, "total": total,
        "analyzed_attempts": len(attempts),
        "unassigned_attempts": unassigned,
        "truncated": total > len(attempts), "max_rows": MAX_REPORT_ROWS,
        "counting": "terminal execution attempts (retries/units included because they consume capacity); busy time clipped to the report window; zero-use visible runners/runtimes remain visible",
    }


def utilization_csv(report):
    """Combined runner/runtime CSV for the utilization report."""
    import csv
    import io
    import json as _json
    out = io.StringIO()
    fields = ["resource_type", "resource_id", "name", "runner", "kind",
              "enabled", "capacity", "attempts", "passed", "failed",
              "incomplete", "none", "pass_rate", "busy_seconds",
              "utilization_pct", "last_finished_at_utc", "tz",
              "generated_at_utc", "report_type", "total_attempts",
              "analyzed_attempts", "unassigned_attempts", "truncated",
              "max_rows", "filters_json", "generated_at_local",
              "last_finished_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = _json.dumps(report.get("filters", {}), sort_keys=True)
    def write_resource(resource_type, r):
        w.writerow({
            "resource_type": resource_type,
            "resource_id": r.get("runner_id" if resource_type == "runner"
                                 else "runtime_id"),
            "name": _csv_safe(r["name"]),
            "runner": _csv_safe(r.get("runner", "")),
            "kind": r.get("target_type") or r.get("runtime_kind", ""),
            "enabled": "true" if r["enabled"] else "false",
            "capacity": r["capacity"], "attempts": r["attempts"],
            "passed": r["passed"], "failed": r["failed"],
            "incomplete": r["incomplete"], "none": r["none"],
            "pass_rate": r["pass_rate"],
            "busy_seconds": r["busy_seconds"],
            "utilization_pct": r["utilization_pct"],
            "last_finished_at_utc": (_aw(r["last_finished_at"]).isoformat()
                                     if r["last_finished_at"] else ""),
            "last_finished_at_local": _report_instant_display(
                r["last_finished_at"], report),
            "tz": report["timezone"],
            "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "utilization",
            "total_attempts": report["total"],
            "analyzed_attempts": report["analyzed_attempts"],
            "unassigned_attempts": report["unassigned_attempts"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"], "filters_json": filters_json,
        })
    for row in report["runner_rows"]:
        write_resource("runner", row)
    for row in report["runtime_rows"]:
        write_resource("runtime", row)
    return out.getvalue()


def _schedule_rows(user, filters):
    ids = visible_project_ids(user)
    sq = Schedule.query.filter(Schedule.project_id.in_(ids or [""]))
    project_id = (filters.get("project_id") or "").strip()
    if project_id:
        sq = sq.filter(Schedule.project_id == (project_id if project_id in ids else ""))
    schedules = sq.all()
    projects = {p.id: p.name for p in Project.query.filter(Project.id.in_(ids or [""])).all()} \
        if ids else {}
    rows = {}
    for sched in schedules:
        rows[sched.id] = {
            "schedule_id": sched.id, "name": sched.name,
            "project_id": sched.project_id,
            "project": projects.get(sched.project_id, sched.project_id),
            "target_type": sched.target_type, "kind": sched.kind,
            "enabled": sched.enabled, "runs": 0, "passed": 0,
            "failed": 0, "incomplete": 0, "none": 0,
            "success_rate": None, "fire_failures": 0,
            "misfire_skips": 0, "overlap_skips": 0,
            "target_unavailable": 0, "last_run_at": sched.last_run_at,
            "next_run_at": sched.next_run_at, "latest_outcome": "",
        }
    return rows


def _accumulate_schedule_runs(rows, selected):
    analyzed_runs = 0
    latest_by_schedule = {}
    for _run, final in selected:
        row = rows.get(final.schedule_id)
        if row is None:
            continue
        analyzed_runs += 1
        row["runs"] += 1
        oc = _enum_value(final.outcome) or "none"
        row[{"passed": "passed", "failed": "failed",
             "incomplete": "incomplete"}.get(oc, "none")] += 1
        prior = latest_by_schedule.get(final.schedule_id)
        if prior is None or _aw(final.finished_at) > _aw(prior.finished_at):
            latest_by_schedule[final.schedule_id] = final
    for sid, final in latest_by_schedule.items():
        rows[sid]["latest_outcome"] = _enum_value(final.outcome) or "none"
    return analyzed_runs


def _schedule_audit_events(rows, selection, since):
    event_map = {"schedule.fire_failed": "fire_failures",
                 "schedule.misfire_skipped": "misfire_skips",
                 "schedule.overlap_skipped": "overlap_skips",
                 "schedule.target_unavailable": "target_unavailable"}
    schedule_ids = set(rows)
    if not schedule_ids:
        return
    # IDs are fixed-width uuid4 hex values; matching the first 32 detail
    # characters covers both exact IDs and "id: detail" audit payloads
    # while keeping the audit query scoped to visible schedules.
    event_q = (AuditEvent.query
               .filter(AuditEvent.occurred_at >= datetime_bound(since),
                       AuditEvent.event.in_(tuple(event_map)),
                       func.substr(AuditEvent.detail, 1, 32)
                       .in_(tuple(schedule_ids))))
    if selection.get("until") is not None:
        event_q = event_q.filter(
            AuditEvent.occurred_at < datetime_bound(selection["until"]))
    for event in event_q.all():
        detail_schedule = (event.detail or "").split(":", 1)[0]
        row = rows.get(detail_schedule)
        if row is not None:
            row[event_map[event.event]] += 1


def _finalize_schedule_rows(rows):
    out = list(rows.values())
    for row in out:
        if row["runs"]:
            row["success_rate"] = round(100 * row["passed"] / row["runs"], 1)
    out.sort(key=lambda r: (r["success_rate"] is None,
                            r["success_rate"] if r["success_rate"] is not None else 0,
                            -(r["fire_failures"] + r["misfire_skips"]
                              + r["overlap_skips"] + r["target_unavailable"]),
                            -r["runs"], r["name"].lower()))
    return out


def schedule_reliability_report(user, filters, tz=None):
    """Schedule reliability over terminal logical runs and fire audit events.

    Run reliability uses final resolved logical-run outcomes. Misfire,
    overlap, target-unavailable and fire-failure counts come from the audited
    scheduler events in the same rolling window. Schedules with zero matching
    runs remain visible so silent schedules are not hidden.
    """
    selection = _select_logical_runs(user, filters, tz=tz)
    rows = _schedule_rows(user, filters)
    analyzed_runs = _accumulate_schedule_runs(rows, selection["selected"])
    _schedule_audit_events(rows, selection, selection["since"])
    out = _finalize_schedule_rows(rows)
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz),
        "days": selection["days"], "rows": out, "total": analyzed_runs,
        "total_schedules": len(out),
        "truncated": selection["total"] > selection["bounded_count"],
        "max_rows": MAX_REPORT_ROWS,
        "counting": "terminal logical runs per schedule; audit fire events in the same window; zero-run schedules remain visible",
    }


def schedule_reliability_csv(report):
    """Schedule-row CSV for the schedule reliability report."""
    import csv
    import io
    import json
    out = io.StringIO()
    fields = ["schedule_id", "schedule", "project", "target_type", "kind",
              "enabled", "logical_runs", "passed", "failed", "incomplete",
              "none", "success_rate", "fire_failures", "misfire_skips",
              "overlap_skips", "target_unavailable", "last_run_at_utc",
              "next_run_at_utc", "latest_outcome", "tz", "generated_at_utc",
              "report_type", "total_schedules", "total_logical_runs",
              "truncated", "max_rows", "filters_json", "generated_at_local",
              "last_run_at_local", "next_run_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    filters_json = json.dumps(report.get("filters", {}), sort_keys=True)
    def iso(dt):
        return _aw(dt).isoformat() if dt else ""
    for r in report["rows"]:
        w.writerow({
            "schedule_id": r["schedule_id"],
            "schedule": _csv_safe(r["name"]),
            "project": _csv_safe(r["project"]),
            "target_type": r["target_type"], "kind": r["kind"],
            "enabled": "true" if r["enabled"] else "false",
            "logical_runs": r["runs"], "passed": r["passed"],
            "failed": r["failed"], "incomplete": r["incomplete"],
            "none": r["none"], "success_rate": r["success_rate"],
            "fire_failures": r["fire_failures"],
            "misfire_skips": r["misfire_skips"],
            "overlap_skips": r["overlap_skips"],
            "target_unavailable": r["target_unavailable"],
            "last_run_at_utc": iso(r["last_run_at"]),
            "last_run_at_local": _report_instant_display(
                r["last_run_at"], report),
            "next_run_at_utc": iso(r["next_run_at"]),
            "next_run_at_local": _report_instant_display(
                r["next_run_at"], report),
            "latest_outcome": r["latest_outcome"],
            "tz": report["timezone"], "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "schedule-reliability",
            "total_schedules": report["total_schedules"],
            "total_logical_runs": report["total"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"],
            "filters_json": filters_json,
        })
    return out.getvalue()


def trend_csv(report):
    """Daily-row CSV for the pass-rate/duration trend report."""
    import csv
    import io
    out = io.StringIO()
    fields = ["day", "logical_runs", "passed_runs", "failed_runs",
              "incomplete_runs", "none_runs", "case_passed", "case_failed",
              "case_error", "case_skipped", "case_pass_rate",
              "avg_duration_s", "tz", "generated_at_utc", "report_type",
              "total_logical_runs", "truncated", "max_rows", "filters_json",
              "generated_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    generated = report["generated_at"].isoformat()
    import json
    filters_json = json.dumps(report.get("filters", {}), sort_keys=True)
    for r in report["rows"]:
        w.writerow({"day": r["day"], "logical_runs": r["logical_runs"],
                    "passed_runs": r["passed_runs"],
                    "failed_runs": r["failed_runs"],
                    "incomplete_runs": r["incomplete_runs"],
                    "none_runs": r["none_runs"],
                    "case_passed": r["case_passed"],
                    "case_failed": r["case_failed"],
                    "case_error": r["case_error"],
                    "case_skipped": r["case_skipped"],
                    "case_pass_rate": r["case_pass_rate"],
                    "avg_duration_s": r["avg_duration_s"],
                    "tz": report["timezone"],
                    "generated_at_utc": generated,
                    "generated_at_local": _report_generated_display(report),
                    "report_type": "trends",
                    "total_logical_runs": report["total"],
                    "truncated": "true" if report["truncated"] else "false",
                    "max_rows": report["max_rows"],
                    "filters_json": filters_json})
    return out.getvalue()


def execution_summary(user, filters, tz=None):
    """Rows and aggregate cards for the execution-summary report."""
    q, days = scoped_executions(user, filters, tz=tz)
    total = q.count()
    rows = (q.order_by(Execution.created_at.desc())
             .limit(MAX_REPORT_ROWS).all())
    outcome_rows = (q.with_entities(Execution.outcome, func.count(Execution.id))
                    .group_by(Execution.outcome).all())
    state_rows = (q.with_entities(Execution.state, func.count(Execution.id))
                  .group_by(Execution.state).all())
    duration_sum = 0.0
    duration_count = 0
    timestamp_rows = (q.filter(Execution.started_at.isnot(None),
                               Execution.finished_at.isnot(None))
                      .with_entities(Execution.started_at,
                                     Execution.finished_at)
                      .yield_per(1000))
    for started_at, finished_at in timestamp_rows:
        secs = (_aw(finished_at) - _aw(started_at)).total_seconds()
        if secs >= 0:
            duration_sum += secs
            duration_count += 1
    avg_duration = duration_sum / duration_count if duration_count else None
    st_binding = json_text(Execution.snapshot_json, "source_target", "binding_id")
    st_kind = json_text(Execution.snapshot_json, "source_target", "kind")
    st_path = json_text(Execution.snapshot_json, "source_target", "path")
    repo_target = or_(st_binding != "", st_kind != "", st_path != "")
    tag_json = json_text(Execution.snapshot_json,
                         "source_target", "tags", coalesce_empty=False)
    unknown_trigger_count = q.filter(
        Execution.trigger_origin == "unknown").count()
    missing_tag_snapshot_count = q.filter(repo_target,
                                          tag_json.is_(None)).count()
    return {
        "generated_at": datetime.now(timezone.utc),
        "filters": _filter_snapshot(filters),
        "timezone": _zone_name(tz),
        "days": days,
        "rows": rows,
        "total": total,
        "truncated": total > len(rows),
        "max_rows": MAX_REPORT_ROWS,
        "outcomes": {_enum_value(k): n for k, n in outcome_rows},
        "states": {_enum_value(k): n for k, n in state_rows},
        "avg_duration_s": (round(float(avg_duration), 1)
                           if avg_duration is not None else None),
        "unknown_trigger_count": unknown_trigger_count,
        "missing_tag_snapshot_count": missing_tag_snapshot_count,
        "trigger_origin_disclosure": UNKNOWN_TRIGGER_DISCLOSURE,
        "tag_snapshot_disclosure": TAG_SNAPSHOT_DISCLOSURE,
    }


def _csv_safe(value):
    """Prevent spreadsheet-formula execution in CSV consumers."""
    text = str(value or "")
    return "\'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def execution_csv(report):
    """Stable raw-data CSV contract for the execution-summary report."""
    import csv
    import io
    out = io.StringIO()
    fields = ["execution_id", "project_id", "suite_id", "state", "outcome",
              "created_at_utc", "started_at_utc", "finished_at_utc",
              "created_by", "runner_id", "schedule_id", "source_ref",
              "source_sha", "environment", "error_kind", "trigger_origin",
              "tag_snapshot_state", "trigger_origin_disclosure",
              "tag_snapshot_disclosure", "tz",
              "generated_at_utc", "report_type", "total_executions",
              "truncated", "max_rows", "filters_json", "generated_at_local",
              "created_at_local", "started_at_local", "finished_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    def iso(dt):
        return _aw(dt).isoformat() if dt else ""
    import json
    generated = report["generated_at"].isoformat()
    filters_json = json.dumps(report.get("filters", {}), sort_keys=True)
    for e in report["rows"]:
        w.writerow({
            "execution_id": e.id, "project_id": e.project_id,
            "suite_id": e.suite_id or "",
            "state": getattr(e.state, "value", str(e.state)),
            "outcome": getattr(e.outcome, "value", str(e.outcome)),
            "created_at_utc": iso(e.created_at),
            "created_at_local": _report_instant_display(e.created_at, report),
            "started_at_utc": iso(e.started_at),
            "started_at_local": _report_instant_display(e.started_at, report),
            "finished_at_utc": iso(e.finished_at),
            "finished_at_local": _report_instant_display(e.finished_at, report),
            "created_by": _csv_safe(e.created_by), "runner_id": e.runner_id or "",
            "schedule_id": e.schedule_id or "",
            "source_ref": _csv_safe(e.source_ref),
            "source_sha": e.source_sha or "",
            "environment": _csv_safe(e.environment),
            "error_kind": _csv_safe(e.error_kind),
            "trigger_origin": e.trigger_origin or "unknown",
            "tag_snapshot_state": tag_snapshot_state(e),
            "trigger_origin_disclosure": UNKNOWN_TRIGGER_DISCLOSURE,
            "tag_snapshot_disclosure": TAG_SNAPSHOT_DISCLOSURE,
            "tz": report["timezone"],
            "generated_at_utc": generated,
            "generated_at_local": _report_generated_display(report),
            "report_type": "execution-summary",
            "total_executions": report["total"],
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"],
            "filters_json": filters_json,
        })
    return out.getvalue()

_COMPARISON_METRICS = (
    ("logical_runs", "Logical runs"),
    ("passed_runs", "Passed runs"),
    ("failed_runs", "Failed runs"),
    ("incomplete_runs", "Incomplete runs"),
    ("none_runs", "No-outcome runs"),
    ("run_pass_rate", "Run pass rate %"),
    ("case_passed", "Passed cases"),
    ("case_failed", "Failed cases"),
    ("case_error", "Error cases"),
    ("case_skipped", "Skipped cases"),
    ("case_pass_rate", "Case pass rate %"),
    ("avg_duration_s", "Average duration s"),
    ("median_duration_s", "Median duration s"),
)


def _comparison_outcomes_and_durations(pairs):
    counts = dict.fromkeys(("passed", "failed", "incomplete", "none"), 0)
    durations = []
    for _run, final in pairs:
        outcome = _enum_value(final.outcome) or "none"
        counts[outcome if outcome in counts else "none"] += 1
        if final.started_at and final.finished_at:
            secs = (_aw(final.finished_at) - _aw(final.started_at)).total_seconds()
            if secs >= 0:
                durations.append(secs)
    return counts, durations


def _comparison_case_counts(ids):
    case_counts = dict.fromkeys(("passed", "failed", "error", "skipped"), 0)
    for pos in range(0, len(ids), 500):
        chunk = ids[pos:pos + 500]
        rows = (TestResult.query.filter(TestResult.execution_id.in_(chunk))
                .with_entities(TestResult.status, func.count(TestResult.id))
                .group_by(TestResult.status).all())
        for status, count in rows:
            case_counts[_enum_value(status)] = case_counts.get(
                _enum_value(status), 0) + count
    return case_counts


def _comparison_side(user, filters, tz=None):
    selected = _select_logical_runs(user, filters, tz=tz)
    pairs = selected["selected"]
    ids = [final.id for _run, final in pairs]
    counts, durations = _comparison_outcomes_and_durations(pairs)
    case_counts = _comparison_case_counts(ids)
    executed = counts["passed"] + counts["failed"]
    case_executed = sum(case_counts[key] for key in ("passed", "failed", "error"))
    import statistics
    metrics = {
        "logical_runs": len(pairs),
        "passed_runs": counts["passed"],
        "failed_runs": counts["failed"],
        "incomplete_runs": counts["incomplete"],
        "none_runs": counts["none"],
        "run_pass_rate": round(counts["passed"] * 100.0 / executed, 1)
            if executed else None,
        "case_passed": case_counts["passed"],
        "case_failed": case_counts["failed"],
        "case_error": case_counts["error"],
        "case_skipped": case_counts["skipped"],
        "case_pass_rate": round(case_counts["passed"] * 100.0 / case_executed, 1)
            if case_executed else None,
        "avg_duration_s": round(sum(durations) / len(durations), 1)
            if durations else None,
        "median_duration_s": round(statistics.median(durations), 1)
            if durations else None,
    }
    return metrics, selected


def comparison_report(user, filters_a, filters_b, tz=None):
    """Side-by-side metrics for two independently filtered logical-run sets."""
    a, sel_a = _comparison_side(user, filters_a, tz=tz)
    b, sel_b = _comparison_side(user, filters_b, tz=tz)
    rows = []
    for key, label in _COMPARISON_METRICS:
        av = a.get(key)
        bv = b.get(key)
        delta = round(bv - av, 1) if av is not None and bv is not None else None
        rows.append({"key": key, "label": label, "a": av, "b": bv,
                     "delta": delta})
    return {
        "generated_at": datetime.now(timezone.utc),
        "timezone": _zone_name(tz),
        "rows": rows,
        "total": max(a["logical_runs"], b["logical_runs"]),
        "truncated": sel_a["total"] > sel_a["bounded_count"] or
            sel_b["total"] > sel_b["bounded_count"],
        "max_rows": MAX_REPORT_ROWS,
        "filters": {"a": _filter_snapshot(filters_a),
                    "b": _filter_snapshot(filters_b)},
        "side_a": a, "side_b": b,
        "counting": "Terminal logical runs resolved to their final attempt; pass rates use passed / (passed + failed) for runs and passed / (passed + failed + error) for cases, skipped cases excluded.",
    }


def comparison_csv(report):
    import csv
    import io
    import json
    out = io.StringIO()
    fields = ["metric", "set_a", "set_b", "delta_b_minus_a", "tz",
              "generated_at_utc", "report_type", "truncated", "max_rows",
              "filters_a_json", "filters_b_json", "generated_at_local"]
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()
    for row in report["rows"]:
        w.writerow({
            "metric": row["key"], "set_a": row["a"], "set_b": row["b"],
            "delta_b_minus_a": row["delta"], "tz": report["timezone"],
            "generated_at_utc": report["generated_at"].isoformat(),
            "generated_at_local": _report_generated_display(report),
            "report_type": "comparison",
            "truncated": "true" if report["truncated"] else "false",
            "max_rows": report["max_rows"],
            "filters_a_json": json.dumps(report["filters"]["a"], sort_keys=True),
            "filters_b_json": json.dumps(report["filters"]["b"], sort_keys=True)})
    return out.getvalue()
