"""TM reports (spec §7.14): server-computed, permission-scoped,
CSV-exportable. REP-06/07/12/13 land with requirements and the link
bridge; REP-09 is the workload report."""

import json
from urllib.parse import urlencode

from flask import (Response, abort, flash, redirect, render_template,
                   request, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .assign_models import TMAssignment
from .charts import (burnup_figure, milestone_figure, status_pie_figure,
                     status_stacked_bar_figure)
from .document_builders import build_report_content
from .document_exports import OUTPUT_FORMATS, document_branding
from .document_jobs import deliver_document, validate_format
from .exec_models import (TMExecution, TMResultOrigin, _execution_time_key,
                          effective_execution)
from .models import (TMBuild, TMCaseKeyword,
                     TMInventoryItem, TMKeyword, TMPlan, TMPlanEntry,
                     TMProject, TMReportFilter, TMSuite, TMTestCase,
                     priority_of)
from .permissions import can
from .plan_routes import _get_plan_or_404
from .routes import _get_project_or_404

REPORTS = {
    "plan_status": "REP-01 Plan status",
    "case_overview": "REP-02 Test case overview",
    "failed_blocked": "REP-03 Failed / blocked cases",
    "not_run": "REP-04 Not run cases",
    "build_comparison": "REP-05 Build comparison",
    "req_coverage": "REP-06 Requirements coverage",
    "traceability": "REP-07 Traceability matrix",
    "platform_matrix": "REP-08 Platform matrix",
    "execution_history": "REP-10 Execution history",
    "automation_coverage": "REP-12 Automation coverage",
    "release_readiness": "REP-13 Release readiness",
    "metrics_top_suite": "REP-30 Metrics by top-level suite",
    "metrics_keyword": "REP-31 Metrics by keyword",
    "metrics_people": "REP-32 Metrics by tester / owner",
    "metrics_build": "REP-33 Metrics by build",
    "query_metrics": "REP-34 Query metrics",
    "full_test": "REP-35 Full test report",
    "charts": "REP-36 Charts",
    "issues_per_case": "REP-37 Issues per case",
    "milestones": "REP-38 Milestone goals",
    "time_summary": "REP-39 Time summary (estimated vs actual)",
}


def available_reports(project):
    """Report menu with project options and STA-02 applied: hidden feature
    areas expose no report entries at all."""
    rows = dict(REPORTS)
    if not project.opt_issue_tracker:
        rows.pop("issues_per_case", None)
    try:
        from .link_svc import active_project_link_for_tm, link_area_enabled
        link = active_project_link_for_tm(project.id)
        if not link_area_enabled(project) or link is None:
            rows.pop("automation_coverage", None)
            rows.pop("release_readiness", None)
        else:
            settings = link.settings()
            if not settings.get("link_cases", True):
                rows.pop("automation_coverage", None)
            if not settings.get("link_releases", True):
                rows.pop("release_readiness", None)
    except Exception:
        rows.pop("automation_coverage", None)
        rows.pop("release_readiness", None)
    return rows


def _entries_ctx(plan):
    rows = []
    for e in plan.entries:
        if e.detached:
            continue
        case = db.session.get(TMTestCase, e.case_id)
        rows.append({"entry": e, "case": case,
                     "version": case.version_row() if case else None})
    return rows


STATUSES = ("not run", "passed", "failed", "blocked", "skipped")
QUERY_FILTER_KEYS = ("keyword", "owner", "tester", "suite", "build",
                     "platform", "priority", "cf_field", "cf_value",
                     "include_inactive")
QUERY_FILTER_LIMITS = {"keyword": 64, "owner": 64, "tester": 64,
                       "suite": 64, "build": 64, "platform": 64,
                       "priority": 16, "cf_field": 64, "cf_value": 512,
                       "include_inactive": 1}


def _clean_query_filters(values):
    """Whitelist one filter mapping (form or stored JSON) and cap lengths."""
    out = {}
    for key in QUERY_FILTER_KEYS:
        raw = values.get(key)
        if raw is None:
            continue
        raw = str(raw).strip()
        if raw:
            out[key] = raw[:QUERY_FILTER_LIMITS[key]]
    return out


def _empty_counts():
    return {status: 0 for status in STATUSES}


def _metric_rows(grouped, display_labels=None):
    """Convert group-key status counts into display rows with percentages.
    Denominators are execution units: one plan entry per required platform,
    or the single implicit run when the plan has no platforms. Separate
    group keys may share a display label (suite names are not unique), so
    sorting and row identity never rely on the label alone."""
    display_labels = display_labels or {}
    rows = []

    def sort_key(key):
        label = display_labels.get(key, str(key))
        return (label.lower(), str(key))

    for key in sorted(grouped, key=sort_key):
        counts = grouped[key]
        total = sum(counts.values())
        rows.append({
            "label": display_labels.get(key, str(key)),
            "total": total, "counts": counts,
            "pcts": {status: round(100 * counts[status] / total)
                     if total else 0 for status in STATUSES},
        })
    return rows


def _metric_csv(rows, first_header="group"):
    headers = [first_header, "total"] + list(STATUSES) + [
        f"{status} %" for status in STATUSES]
    out = []
    for row in rows:
        out.append([row["label"], row["total"]]
                   + [row["counts"][status] for status in STATUSES]
                   + [row["pcts"][status] for status in STATUSES])
    return headers, out


def _suites_by_id(project_id):
    return {suite.id: suite for suite in TMSuite.query.filter_by(
        project_id=project_id).all()}


def _top_suite(case, suites_by_id):
    suite = suites_by_id.get(case.suite_id) if case is not None else None
    seen = set()
    while suite is not None and suite.parent_id \
            and suite.parent_id not in seen:
        seen.add(suite.id)
        parent = suites_by_id.get(suite.parent_id)
        if parent is None:
            break
        suite = parent
    return suite


def _keyword_map(case_ids):
    """case_id -> sorted keyword objects for report grouping/filtering."""
    if not case_ids:
        return {}
    links = TMCaseKeyword.query.filter(
        TMCaseKeyword.case_id.in_(case_ids)).all()
    keyword_ids = {link.keyword_id for link in links}
    keywords = {kw.id: kw for kw in TMKeyword.query.filter(
        TMKeyword.id.in_(keyword_ids)).all()} if keyword_ids else {}
    out = {}
    for link in links:
        kw = keywords.get(link.keyword_id)
        if kw is not None:
            out.setdefault(link.case_id, []).append(kw)
    for rows in out.values():
        rows.sort(key=lambda kw: kw.name.lower())
    return out


def _platform_units(plan, case_id, build_id, requested_platform=None):
    """Latest-result units for one case/build.

    A plan without platforms has one implicit unit. A plan with platforms
    has one unit per platform; an explicit platform filter narrows that set.
    Every unit uses the latest execution for its exact case/build/platform
    combination (EXE-07/EXE-33)."""
    valid = {platform.id: platform for platform in plan.platforms}
    if requested_platform:
        ids = [requested_platform] if requested_platform in valid else []
    else:
        ids = [platform.id for platform in plan.platforms] or [None]
    units = []
    for platform_id in ids:
        execution = effective_execution(plan.id, case_id, build_id,
                                        platform_id) if build_id else None
        units.append({
            "platform_id": platform_id,
            "platform": valid.get(platform_id),
            "execution": execution,
            "status": execution.status.value if execution else "not run",
        })
    return units


def _plan_issue_links(plan, build_ids=None, user=None):
    """Local issue links provenanced to executions of this plan, optionally
    limited to the builds visible in one report computation."""
    from .issue_models import TMIssueLink
    if build_ids is not None and not build_ids:
        return []
    query = TMIssueLink.query.join(
        TMExecution, TMIssueLink.execution_id == TMExecution.id).filter(
        TMExecution.plan_id == plan.id)
    if build_ids is not None:
        query = query.filter(TMExecution.build_id.in_(build_ids))
    rows = query.order_by(
        TMIssueLink.created_at.desc(), TMIssueLink.id.desc()).all()
    if user is not None:
        from .issue_svc import issue_link_visible
        rows = [link for link in rows if issue_link_visible(user, link)]
    return rows


def _issue_map_by_case(plan, enabled=True, build_ids=None, user=None):
    if not enabled:
        return {}
    out = {}
    for link in _plan_issue_links(plan, build_ids, user):
        out.setdefault(link.case_id, []).append(link)
    return out


def _issue_map_by_execution(plan, enabled=True, user=None):
    if not enabled:
        return {}
    out = {}
    for link in _plan_issue_links(plan, user=user):
        out.setdefault(link.execution_id, []).append(link)
    return out


def _issue_text(links):
    from .issue_svc import issue_text
    return issue_text(links)


def _suite_descendant_ids(suites_by_id, root_id):
    children = {}
    for suite in suites_by_id.values():
        if suite.parent_id:
            children.setdefault(suite.parent_id, []).append(suite.id)
    out, stack, seen = [], [root_id], set()
    while stack:
        sid = stack.pop()
        if sid in seen:
            continue
        seen.add(sid)
        out.append(sid)
        stack.extend(children.get(sid, []))
    return set(out)


def _grouped_metric_report(plan, entries, build_id, keyfunc,
                           first_header):
    grouped = {}
    display_labels = {}
    for row in entries:
        case = row["case"]
        if case is None:
            continue
        labels = keyfunc(row) or ["(ungrouped)"]
        if isinstance(labels, (str, tuple)):
            labels = [labels]
        for unit in _platform_units(plan, case.id, build_id):
            for item in labels:
                if isinstance(item, tuple):
                    key, label = item
                else:
                    key, label = item, item
                bucket = grouped.setdefault(key, _empty_counts())
                display_labels[key] = label
                bucket[unit["status"]] += 1
    rows = _metric_rows(grouped, display_labels)
    headers, csv_rows = _metric_csv(rows, first_header)
    return rows, headers, csv_rows


def _query_metrics_report(project, plan, entries, build_id, args):
    """REP-34: composable filter criteria plus counts and a result list.
    Filtering is deliberately server-side and uses the same latest-result
    rule as every other metrics report."""
    from .cf_routes import (case_custom_value_map,
                            custom_field_value_matches, fields_for)

    case_ids = [row["case"].id for row in entries if row["case"] is not None]
    keyword_map = _keyword_map(case_ids)
    suites_by_id = _suites_by_id(project.id)
    requested_platform = (args.get("platform") or "").strip()

    keyword_filter = (args.get("keyword") or "").strip()
    valid_keyword_ids = {kw.id for kw in TMKeyword.query.filter_by(
        project_id=project.id).all()}
    if keyword_filter and keyword_filter != "none" \
            and keyword_filter not in valid_keyword_ids:
        keyword_filter = "__invalid__"

    suite_filter = (args.get("suite") or "").strip()
    suite_ids = None
    if suite_filter:
        if suite_filter in suites_by_id:
            suite_ids = _suite_descendant_ids(suites_by_id, suite_filter)
        else:
            suite_ids = set()

    owner_filter = (args.get("owner") or "").strip()
    tester_filter = (args.get("tester") or "").strip()
    priority_filter = (args.get("priority") or "").strip().lower()
    cf_field_id = (args.get("cf_field") or "").strip()
    cf_value_filter = (args.get("cf_value") or "").strip()

    case_fields = fields_for(project.id, "case") \
        if project.opt_custom_fields else []
    case_field_map = {field.id: field for field in case_fields}
    cf_fields = []
    cf_invalid = False
    if cf_value_filter:
        if cf_field_id:
            cf_field = case_field_map.get(cf_field_id)
            cf_invalid = cf_field is None
            cf_fields = [cf_field] if cf_field is not None else []
        else:
            # REP-34/CF-07: a value without a field selection may match any
            # enabled case custom field, mirroring tree and search behavior.
            cf_fields = list(case_fields)
    cf_values = case_custom_value_map(
        case_ids, [field.id for field in cf_fields]) if cf_fields else {}

    rows = []
    counts = _empty_counts()
    for row in entries:
        case = row["case"]
        if case is None or cf_invalid:
            continue
        keywords = keyword_map.get(case.id, [])
        if keyword_filter == "__invalid__":
            continue
        if keyword_filter == "none" and keywords:
            continue
        if keyword_filter and keyword_filter != "none" \
                and keyword_filter not in {kw.id for kw in keywords}:
            continue
        if owner_filter and (case.owner or "") != owner_filter:
            continue
        if suite_ids is not None and case.suite_id not in suite_ids:
            continue
        prio = priority_of(case, row["entry"]) \
            if project.opt_prioritization else None
        priority_class = prio[1] if prio else ""
        priority_label = f"{prio[1]} ({prio[0]})" if prio else "—"
        if priority_filter and priority_class != priority_filter:
            continue
        if cf_value_filter:
            if cf_invalid or not cf_fields:
                continue
            values = cf_values.get(case.id, {})
            if not any(custom_field_value_matches(
                    field, values.get(field.id, field.default_value or ""),
                    cf_value_filter)
                    for field in cf_fields):
                continue

        suite = suites_by_id.get(case.suite_id)
        for unit in _platform_units(plan, case.id, build_id,
                                    requested_platform):
            execution = unit["execution"]
            tester = execution.executor if execution else ""
            if tester_filter and tester != tester_filter:
                continue
            status = unit["status"]
            counts[status] += 1
            rows.append({
                "case": case, "version": row["version"],
                "suite": suite, "owner": case.owner or "—",
                "priority": priority_label, "status": status,
                "tester": tester or "—",
                "notes": execution.notes if execution else "",
                "keywords": keywords,
                "platform": unit["platform"],
            })

    total = len(rows)
    pct = {status: round(100 * counts[status] / total) if total else 0
           for status in STATUSES}
    headers = ["identifier", "title", "suite", "owner", "priority",
               "result", "tester", "keywords", "notes"]
    csv_rows = [[
        row["case"].identifier,
        row["version"].title if row["version"] else "",
        row["suite"].name if row["suite"] else "",
        row["owner"], row["priority"], row["status"], row["tester"],
        ", ".join(kw.name for kw in row["keywords"]), row["notes"]]
        for row in rows]

    owners = sorted({row["case"].owner for row in entries
                     if row["case"] is not None and row["case"].owner},
                    key=str.lower)
    testers = sorted({executor for (executor,) in db.session.query(
        TMExecution.executor).filter_by(plan_id=plan.id).distinct()
        if executor}, key=str.lower)
    keywords = TMKeyword.query.filter_by(project_id=project.id).order_by(
        TMKeyword.name).all()
    suite_options = sorted(suites_by_id.values(),
                           key=lambda suite: suite.name.lower())
    presets = TMReportFilter.query.filter_by(
        project_id=project.id, report_kind="query_metrics").order_by(
        TMReportFilter.name).all()

    return {"query_rows": rows, "counts": counts, "pct": pct,
            "total": total, "owner_options": owners,
            "tester_options": testers, "keyword_options": keywords,
            "suite_options": suite_options,
            "platform_options": plan.platforms,
            "case_fields": case_fields, "presets": presets,
            "headers": headers, "rows": csv_rows}


def _full_test_report(plan, entries, builds, issue_enabled=True,
                      user=None):
    """REP-35: cases × builds matrix. Every cell is latest-only for the
    exact case/build/platform combination and carries its latest notes."""
    ordered_builds = sorted(builds, key=lambda build: (build.created_at,
                                                       build.id))
    build_ids = [build.id for build in ordered_builds]
    issue_map = _issue_map_by_case(plan, issue_enabled, build_ids,
                                    user=user)
    matrix = []
    csv_rows = []
    for row in entries:
        case = row["case"]
        if case is None:
            continue
        cells = []
        notes_parts = []
        csv_cells = []
        for build in ordered_builds:
            units = []
            unit_labels = []
            for unit in _platform_units(plan, case.id, build.id):
                execution = unit["execution"]
                note = execution.notes if execution else ""
                executor = execution.executor if execution else ""
                item = {"platform": unit["platform"],
                        "status": unit["status"], "notes": note,
                        "executor": executor}
                units.append(item)
                label = unit["status"]
                if unit["platform"] is not None:
                    label = f"{unit['platform'].name}: {label}"
                if note:
                    label = f"{label} — {note}"
                    notes_parts.append(f"{build.name}: {note}")
                unit_labels.append(label)
            csv_cells.append("; ".join(unit_labels))
            cells.append({"build": build, "units": units})
        case_issues = issue_map.get(case.id, [])
        matrix.append({"case": case, "version": row["version"],
                       "cells": cells, "notes": " | ".join(notes_parts),
                       "issue_links": case_issues,
                       "issues": _issue_text(case_issues)})
        csv_row = [case.identifier,
                   row["version"].title if row["version"] else ""] \
            + csv_cells + [" | ".join(notes_parts)]
        if issue_enabled:
            csv_row.append(_issue_text(case_issues))
        csv_rows.append(csv_row)
    headers = ["identifier", "title"] + [build.name for build in
                                         ordered_builds] + ["notes"]
    if issue_enabled:
        headers.append("linked issues")
    return {"full_rows": matrix, "full_builds": ordered_builds,
            "issues_enabled": issue_enabled,
            "headers": headers, "rows": csv_rows}


def _chart_export_rows(charts):
    headers = ["chart", "item", "total units", "done/executed",
               "not run", "passed", "failed", "blocked", "skipped",
               "percent", "goal percent"]
    rows = []
    for chart in charts:
        key = chart["key"]
        if key == "overall_status":
            total = sum(row[1] for row in chart["table_rows"])
            for row in chart["table_rows"]:
                counts = {status: 0 for status in STATUSES}
                counts[row[0]] = row[1]
                rows.append([chart["title"], row[0], total, "",
                             counts["not run"], counts["passed"],
                             counts["failed"], counts["blocked"],
                             counts["skipped"], row[2], ""])
        elif key in {"status_by_keyword", "status_by_tester",
                     "status_by_top_suite"}:
            for row in chart["metric_rows"]:
                executed = row["total"] - row["counts"]["not run"]
                rows.append([chart["title"], row["label"], row["total"],
                             executed, row["counts"]["not run"],
                             row["counts"]["passed"], row["counts"]["failed"],
                             row["counts"]["blocked"],
                             row["counts"]["skipped"], "", ""])
        elif key == "burnup":
            for row in chart["table_rows"]:
                rows.append([chart["title"], row[0], row[2], row[1],
                             "", "", "", "", "", row[3], ""])
        elif key == "milestones":
            for row in chart["table_rows"]:
                rows.append([chart["title"], row[0] + " · " + row[1],
                             row[3], row[2], "", "", "", "", "",
                             row[4], row[5]])
    return headers, rows


def _burnup_rows(plan, entries, build_id):
    """First-execution burn-up rows for the selected build.

    An execution unit is one case on one required platform (or the implicit
    no-platform run). Since execution records are immutable and no result
    can become Not run again, the first record's day is the point where the
    unit entered the executed cumulative series."""
    platforms = [platform.id for platform in plan.platforms] or [None]
    valid_cases = {row["case"].id for row in entries
                   if row["case"] is not None and not row["entry"].detached}
    total = len(valid_cases) * len(platforms)
    if not build_id or not total:
        return [], total
    valid_platforms = set(platforms)
    first_by_unit = {}
    executions = TMExecution.query.filter_by(
        plan_id=plan.id, build_id=build_id).all()
    executions.sort(key=lambda row: (_execution_time_key(row.executed_at),
                                     row.id))
    for execution in executions:
        platform_id = execution.platform_id if platforms != [None] else None
        if execution.case_id not in valid_cases \
                or platform_id not in valid_platforms:
            continue
        key = (execution.case_id, platform_id)
        if key not in first_by_unit:
            first_by_unit[key] = execution
    rows = []
    cumulative = 0
    current_day = None
    for execution in sorted(first_by_unit.values(),
                            key=lambda row: (_execution_time_key(row.executed_at),
                                             row.id)):
        day = execution.executed_at.date().isoformat() \
            if execution.executed_at else "unknown"
        if current_day is not None and day != current_day:
            rows.append({"day": current_day, "executed": cumulative,
                         "total": total,
                         "pct": round(100 * cumulative / total)})
        current_day = day
        cumulative += 1
    if current_day is not None:
        rows.append({"day": current_day, "executed": cumulative,
                     "total": total,
                     "pct": round(100 * cumulative / total)})
    return rows, total


def _charts_report(project, plan, entries, build_id, include_inactive=False):
    """REP-36 chart aggregation on the same latest-effective semantics as
    the tabular reports. Data tables accompany every figure so the numbers
    remain available without JavaScript or image rendering."""
    overall = _empty_counts()
    for row in entries:
        case = row["case"]
        if case is None:
            continue
        for unit in _platform_units(plan, case.id, build_id):
            overall[unit["status"]] += 1
    overall_total = sum(overall.values())
    overall_rows = [[status, overall[status],
                     round(100 * overall[status] / overall_total)
                     if overall_total else 0]
                    for status in STATUSES]

    suites_by_id = _suites_by_id(project.id)

    def top_label(row):
        suite = _top_suite(row["case"], suites_by_id)
        return ((suite.id, suite.name) if suite is not None
                else ("", "(no suite)"))

    top_rows, _headers, _csv_rows = _grouped_metric_report(
        plan, entries, build_id, top_label, "top-level suite")

    keyword_map = _keyword_map([row["case"].id for row in entries
                                if row["case"] is not None])

    def keyword_labels(row):
        keywords = keyword_map.get(row["case"].id, [])
        return [keyword.name for keyword in keywords] or ["(no keyword)"]

    keyword_rows, _headers, _csv_rows = _grouped_metric_report(
        plan, entries, build_id, keyword_labels, "keyword")

    tester_grouped = {}
    for row in entries:
        case = row["case"]
        if case is None:
            continue
        for unit in _platform_units(plan, case.id, build_id):
            execution = unit["execution"]
            tester = execution.executor if execution else "(not run)"
            tester_grouped.setdefault(tester, _empty_counts())[
                unit["status"]] += 1
    tester_rows = _metric_rows(tester_grouped)

    burn_rows, burn_total = _burnup_rows(plan, entries, build_id)
    build = db.session.get(TMBuild, build_id) if build_id else None
    from .milestones import milestone_rows
    milestone_data = milestone_rows(project, plan, build)
    milestone_flat = []
    milestone_table = []
    for item in milestone_data:
        for scope, detail in item["details"].items():
            label = f"{item['milestone'].name} · {scope}"
            milestone_flat.append({"label": label, "pct": detail["pct"],
                                   "goal": detail["goal"]})
            milestone_table.append([item["milestone"].name, scope,
                                    detail["done"], detail["total"],
                                    detail["pct"], detail["goal"]])

    def metric_table(rows):
        return [[row["label"], row["total"]]
                + [row["counts"][status] for status in STATUSES]
                for row in rows]

    metric_headers = ["group", "total"] + list(STATUSES)
    charts = [
        {"key": "overall_status", "title": "Overall status",
         "description": "Latest effective result per case and required platform in the selected build.",
         "figure": status_pie_figure(overall),
         "headers": ["status", "count", "percent"],
         "table_rows": overall_rows},
        {"key": "status_by_keyword", "title": "Status by keyword",
         "description": "Latest effective execution units grouped by keyword; cases with several keywords contribute to each keyword.",
         "figure": status_stacked_bar_figure(
             keyword_rows, "Status by keyword", "Keyword"),
         "metric_rows": keyword_rows,
         "headers": metric_headers, "table_rows": metric_table(keyword_rows)},
        {"key": "status_by_tester", "title": "Status by tester",
         "description": "Latest effective execution units grouped by the executor of the effective record; units without a result are grouped as not run.",
         "figure": status_stacked_bar_figure(
             tester_rows, "Status by tester", "Tester"),
         "metric_rows": tester_rows,
         "headers": metric_headers, "table_rows": metric_table(tester_rows)},
        {"key": "status_by_top_suite", "title": "Status by top-level suite",
         "description": "Latest effective execution units grouped by the top-level specification suite.",
         "figure": status_stacked_bar_figure(
             top_rows, "Status by top-level suite", "Top-level suite"),
         "metric_rows": top_rows,
         "headers": metric_headers, "table_rows": metric_table(top_rows)},
        {"key": "burnup", "title": "Burn-up of executed cases",
         "description": "Cumulative first execution of each case/platform unit in the selected build against the total scope.",
         "figure": burnup_figure(burn_rows, burn_total),
         "headers": ["day", "executed", "total", "percent"],
         "table_rows": [[row["day"], row["executed"], row["total"],
                         row["pct"]] for row in burn_rows]},
        {"key": "milestones", "title": "Milestone chart",
         "description": "Completion percentage and configured goal for every milestone scope in the selected build.",
         "figure": milestone_figure(milestone_flat),
         "headers": ["milestone", "scope", "done", "total",
                     "completion %", "goal %"],
         "table_rows": milestone_table},
    ]
    headers, rows = _chart_export_rows(charts)
    return {"charts": charts, "chart_keys": [chart["key"] for chart in charts],
            "selected_build_id": build_id or "",
            "chart_query": urlencode({
                "build": build_id or "",
                "include_inactive": "1" if include_inactive else ""}),
            "headers": headers, "rows": rows}


def compute_report(project, plan, kind, args, user=None):
    """REP-23: aggregation computed on the server in Python."""
    if kind in {"automation_coverage", "release_readiness"}:
        from .link_reports import (automation_coverage_report,
                                   release_readiness_report)
        from .link_svc import active_project_link_for_tm, link_area_enabled
        if not link_area_enabled(project):
            abort(404)
        project_link = active_project_link_for_tm(project.id)
        if project_link is None:
            abort(404)
        if user is None:
            user = current_user
        settings = project_link.settings()
        if kind == "automation_coverage":
            if not settings.get("link_cases", True):
                abort(404)
            return automation_coverage_report(project, project_link, user=user)
        if not settings.get("link_releases", True):
            abort(404)
        return release_readiness_report(project, project_link, user=user)

    if user is None:
        user = current_user
    entries = _entries_ctx(plan)
    builds = {b.id: b for b in plan.builds}
    include_inactive = args.get("include_inactive") == "1"
    active = [b for b in plan.builds if b.active]
    # BLD-06 (delta): inactive builds are excluded unless requested.
    if not include_inactive:
        builds = {bid: b for bid, b in builds.items() if b.active}
    default_build_id = (active[-1].id if active else
                        (plan.builds[-1].id if plan.builds else None))
    requested_build_id = args.get("build")
    # Report build filters are plan-scoped and honour BLD-06: an inactive
    # or foreign build id is never a way to read otherwise excluded data.
    build_id = requested_build_id if requested_build_id in builds \
        else default_build_id
    platforms = plan.platforms
    pids = [p.id for p in platforms] or [None]

    if kind == "charts":
        return _charts_report(project, plan, entries, build_id,
                              include_inactive=include_inactive)

    def eff(case_id, bid=None, pid=None):
        return effective_execution(plan.id, case_id, bid or build_id, pid)

    if kind == "metrics_top_suite":
        suites_by_id = _suites_by_id(project.id)

        def top_label(row):
            suite = _top_suite(row["case"], suites_by_id)
            return ((suite.id, suite.name) if suite is not None
                    else ("", "(no suite)"))

        rows, headers, csv_rows = _grouped_metric_report(
            plan, entries, build_id, top_label, "top-level suite")
        return {"metric_rows": rows, "metric_title": "Top-level suite",
                "metric_first_header": "Top-level suite",
                "headers": headers, "rows": csv_rows}

    if kind == "metrics_keyword":
        keyword_map = _keyword_map([row["case"].id for row in entries
                                    if row["case"] is not None])

        def keyword_labels(row):
            keywords = keyword_map.get(row["case"].id, [])
            return [kw.name for kw in keywords] or ["(no keyword)"]

        rows, headers, csv_rows = _grouped_metric_report(
            plan, entries, build_id, keyword_labels, "keyword")
        return {"metric_rows": rows, "metric_title": "Keyword",
                "metric_first_header": "Keyword",
                "multi_keyword_note": True,
                "headers": headers, "rows": csv_rows}

    if kind == "metrics_people":
        tester_grouped = {}
        owner_grouped = {}
        for row in entries:
            case = row["case"]
            if case is None:
                continue
            owner = case.owner or "(no owner)"
            for unit in _platform_units(plan, case.id, build_id):
                execution = unit["execution"]
                tester = execution.executor if execution else "(not run)"
                tester_grouped.setdefault(tester, _empty_counts())[
                    unit["status"]] += 1
                owner_grouped.setdefault(owner, _empty_counts())[
                    unit["status"]] += 1
        tester_rows = _metric_rows(tester_grouped)
        owner_rows = _metric_rows(owner_grouped)
        headers, tester_csv = _metric_csv(tester_rows, "group")
        _owner_headers, owner_csv = _metric_csv(owner_rows, "group")
        return {"tester_rows": tester_rows, "owner_rows": owner_rows,
                "headers": ["section"] + headers,
                "rows": [["executing tester"] + row for row in tester_csv]
                + [["case owner"] + row for row in owner_csv]}

    if kind == "metrics_build":
        ordered = sorted(builds.values(),
                         key=lambda build: (build.created_at, build.id))
        columns = []
        for build in ordered:
            counts = _empty_counts()
            total = 0
            for row in entries:
                case = row["case"]
                if case is None:
                    continue
                for unit in _platform_units(plan, case.id, build.id):
                    counts[unit["status"]] += 1
                    total += 1
            columns.append({"build": build, "counts": counts,
                            "total": total})
        status_rows = []
        for status in STATUSES:
            cells = []
            for column in columns:
                count = column["counts"][status]
                total = column["total"]
                pct = round(100 * count / total) if total else 0
                cells.append({"count": count, "total": total, "pct": pct,
                              "label": f"{count} / {total} ({pct}%)"})
            status_rows.append({"status": status, "cells": cells})
        total_cells = []
        for column in columns:
            total = column["total"]
            pct = 100 if total else 0
            total_cells.append({"count": total, "total": total, "pct": pct,
                                "label": f"{total} / {total} ({pct}%)"})
        status_rows.append({"status": "total", "cells": total_cells})
        headers = ["result"] + [column["build"].name for column in columns]
        csv_rows = [[row["status"]] + [cell["label"] for cell in
                                       row["cells"]]
                    for row in status_rows]
        return {"build_columns": columns, "build_status_rows": status_rows,
                "headers": headers, "rows": csv_rows}

    if kind == "query_metrics":
        return _query_metrics_report(project, plan, entries, build_id,
                                     args)

    if kind == "issues_per_case":
        if not project.opt_issue_tracker:
            abort(404)  # OPT-03
        from .issue_svc import issue_display_rows
        issue_map = _issue_map_by_case(plan, True, user=user)
        report_rows = []
        seen_case_ids = set()
        for row in entries:
            case = row["case"]
            if case is None:
                continue
            seen_case_ids.add(case.id)
            unique_links = issue_display_rows(issue_map.get(case.id, []))
            report_rows.append({
                "case": case, "version": row["version"],
                "issue_links": unique_links,
                "issue_count": len(unique_links),
                "issues": _issue_text(unique_links),
            })
        for case_id, links in issue_map.items():
            if case_id in seen_case_ids:
                continue
            case = db.session.get(TMTestCase, case_id)
            if case is None or case.project_id != project.id:
                continue
            unique_links = issue_display_rows(links)
            report_rows.append({
                "case": case, "version": case.version_row(),
                "issue_links": unique_links,
                "issue_count": len(unique_links),
                "issues": _issue_text(unique_links),
            })
        report_rows.sort(key=lambda row: row["case"].identifier)
        return {"issue_rows": report_rows,
                "headers": ["identifier", "title", "issue count",
                            "linked issues"],
                "rows": [[row["case"].identifier,
                          row["version"].title if row["version"] else "",
                          row["issue_count"], row["issues"]]
                         for row in report_rows]}

    if kind == "full_test":
        visible_builds = list(builds.values())
        return _full_test_report(plan, entries, visible_builds,
                                 issue_enabled=project.opt_issue_tracker,
                                 user=user)

    if kind == "plan_status":
        counts = {"not run": 0, "passed": 0, "failed": 0, "blocked": 0,
                  "skipped": 0}
        per_suite, per_tester = {}, {}
        for r in entries:
            st = "not run"
            for pid in pids:
                e = eff(r["case"].id, pid=pid)
                if e is not None:
                    st = e.status.value
                    who = e.executor
                    per_tester[who] = per_tester.get(who, {})
                    per_tester[who][st] = per_tester[who].get(st, 0) + 1
                    break
            counts[st] = counts.get(st, 0) + 1
            suite = db.session.get(TMSuite, r["case"].suite_id) \
                if r["case"].suite_id else None
            key = suite.name if suite else "(no suite)"
            per_suite.setdefault(key, {"not run": 0, "passed": 0,
                                       "failed": 0, "blocked": 0,
                                       "skipped": 0})
            per_suite[key][st] = per_suite[key].get(st, 0) + 1
        total = len(entries) or 1
        return {"counts": counts,
                "pct": {k: round(100 * v / total) for k, v in
                        counts.items()},
                "total": len(entries), "per_suite": per_suite,
                "per_tester": per_tester,
                "headers": ["suite", "not run", "passed", "failed",
                            "blocked", "skipped"],
                "rows": [[k] + [v.get(s, 0) for s in
                                ("not run", "passed", "failed", "blocked",
                                 "skipped")]
                         for k, v in sorted(per_suite.items())]}
    if kind in ("case_overview", "failed_blocked", "not_run"):
        from .issue_svc import issue_display_rows
        issue_enabled = project.opt_issue_tracker
        execution_issue_map = _issue_map_by_execution(
            plan, issue_enabled, user=user)
        rows = []
        for r in entries:
            e = eff(r["case"].id)
            st = e.status.value if e else "not run"
            if kind == "failed_blocked" and st not in ("failed", "blocked"):
                continue
            if kind == "not_run" and st != "not run":
                continue
            links = issue_display_rows(
                execution_issue_map.get(e.id, [])) if e is not None else []
            rows.append({
                "case": r["case"], "version": r["version"], "status": st,
                "notes": e.notes if e else "",
                "executor": e.executor if e else "",
                "issue_links": links, "issues": _issue_text(links)})
        headers = ["identifier", "title", "result", "executor", "notes"]
        if issue_enabled:
            headers.append("linked issues")
        csv_rows = []
        for r in rows:
            out = [r["case"].identifier,
                   r["version"].title if r["version"] else "",
                   r["status"], r["executor"], r["notes"]]
            if issue_enabled:
                out.append(r["issues"])
            csv_rows.append(out)
        return {"entries": rows, "issues_enabled": issue_enabled,
                "headers": headers, "rows": csv_rows}
    if kind == "build_comparison":
        a_id, b_id = args.get("build_a"), args.get("build_b")
        rows = []
        regressions = 0
        rank = {"passed": 3, "skipped": 2, "blocked": 1, "failed": 0}
        if a_id and b_id and a_id != b_id:
            for r in entries:
                ea, eb = eff(r["case"].id, a_id), eff(r["case"].id, b_id)
                sa = ea.status.value if ea else "not run"
                sb = eb.status.value if eb else "not run"
                if sa != sb:
                    reg = rank.get(sb, -1) < rank.get(sa, -1) \
                        and sa != "not run"
                    regressions += 1 if reg else 0
                    rows.append({"case": r["case"], "version": r["version"],
                                 "a": sa, "b": sb, "regression": reg})
        return {"rows_in": rows, "regressions": regressions,
                "build_a": builds.get(a_id), "build_b": builds.get(b_id),
                "headers": ["identifier", "title", "build A", "build B",
                            "regression"],
                "rows": [[r["case"].identifier,
                          r["version"].title if r["version"] else "",
                          r["a"], r["b"], "yes" if r["regression"] else ""]
                         for r in rows]}
    if kind in ("req_coverage", "traceability"):
        from .models import TMReqCaseLink, TMRequirement
        from .req_routes import coverage_for_project
        rows, counts = coverage_for_project(project, plan)
        if kind == "req_coverage":
            out_rows = []
            for r in rows:
                latest = "not run"
                stats = list(r["results"].values())
                if stats:
                    # worst result wins for the requirement rollup
                    for cand in ("failed", "blocked", "not run", "skipped",
                                 "passed"):
                        if cand in stats:
                            latest = cand
                            break
                out_rows.append({
                    "req": r["req"], "version": r["version"],
                    "cases": r["cases"], "bucket": r["bucket"],
                    "latest": latest,
                    "outdated_links": r["outdated_links"],
                    "link_rows": r["link_rows"]})
            return {"cov_rows": out_rows, "counts": counts,
                    "headers": ["identifier", "title", "status",
                                "coverage", "cases", "latest result",
                                "revision flag"],
                    "rows": [[r["req"].identifier,
                              r["version"].title if r["version"] else "",
                              r["req"].status.value, r["bucket"],
                              len(r["cases"]), r["latest"],
                              (f"covered at revision "
                               f"{r['link_rows'][0]['covered_version']}, "
                               f"current revision "
                               f"{r['req'].current_version}")
                              if r["outdated_links"] else ""]
                             for r in out_rows]}
        # traceability matrix: requirements x cases with result flags
        matrix = []
        for r in rows:
            link_by_case = {row["case"].id: row for row in r["link_rows"]}
            matrix.append({
                "req": r["req"], "version": r["version"],
                "cells": [{"case": c,
                           "result": r["results"].get(c.id, "not run"),
                           "link": link_by_case.get(c.id)}
                          for c in r["cases"]]})
        return {"matrix": matrix,
                "headers": ["requirement", "case", "result"],
                "rows": [[m["req"].identifier, c["case"].identifier,
                          c["result"]]
                         for m in matrix for c in m["cells"]]}
    if kind == "platform_matrix":
        matrix = []
        for r in entries:
            row = {"case": r["case"], "version": r["version"], "cells": []}
            for p in platforms:
                e = eff(r["case"].id, pid=p.id)
                row["cells"].append(e.status.value if e else "not run")
            matrix.append(row)
        return {"matrix": matrix, "platforms": platforms,
                "headers": ["identifier", "title"] + [p.name for p in
                                                      platforms],
                "rows": [[m["case"].identifier,
                          m["version"].title if m["version"] else ""]
                         + m["cells"] for m in matrix]}
    if kind == "execution_history":
        from .issue_svc import issue_display_rows
        rows = []
        inventory_enabled = project.opt_inventory
        issue_enabled = project.opt_issue_tracker
        execution_issue_map = _issue_map_by_execution(
            plan, issue_enabled, user=user)
        inventory_items = TMInventoryItem.query.filter_by(
            project_id=project.id).order_by(TMInventoryItem.name).all() \
            if inventory_enabled else []
        inventory_filter = (args.get("inventory_item") or "") \
            if inventory_enabled else ""
        for ex in TMExecution.query.filter_by(plan_id=plan.id).order_by(
                TMExecution.executed_at.desc()).all():
            case = db.session.get(TMTestCase, ex.case_id)
            build = db.session.get(TMBuild, ex.build_id)
            if build is not None and not build.active \
                    and not include_inactive:
                continue  # BLD-06 (delta)
            if inventory_filter == "none" and ex.inventory_item_id:
                continue
            if inventory_filter and inventory_filter != "none" \
                    and ex.inventory_item_id != inventory_filter:
                continue  # INV-03: report filter by inventory item
            links = issue_display_rows(execution_issue_map.get(ex.id, []))
            rows.append({"ex": ex, "case": case, "build": build,
                         "item": ex.inventory_item,
                         "issue_links": links, "issues": _issue_text(links)})

        grouped = {}
        for row in rows:
            item = row["item"]
            key = item.id if item else ""
            label = item.name if item else "(no inventory item)"
            bucket = grouped.setdefault(
                key, {"item": item, "label": label, "total": 0,
                      "passed": 0, "failed": 0, "blocked": 0,
                      "skipped": 0})
            bucket["total"] += 1
            bucket[row["ex"].status.value] += 1
        grouped_rows = sorted(grouped.values(),
                              key=lambda r: r["label"].lower())

        headers = ["when", "identifier", "build", "result",
                   "origin", "executor"]
        if inventory_enabled:
            headers.append("inventory item")
        headers.append("notes")
        if issue_enabled:
            headers.append("linked issues")
        csv_rows = []
        for r in rows:
            out = [str(r["ex"].executed_at),
                   r["case"].identifier if r["case"] else "",
                   r["build"].name if r["build"] else "",
                   r["ex"].status.value, r["ex"].origin.value,
                   r["ex"].executor]
            if inventory_enabled:
                out.append(r["item"].name if r["item"] else "")
            out.append(r["ex"].notes)
            if issue_enabled:
                out.append(r["issues"])
            csv_rows.append(out)

        return {"history": rows, "inventory_items": inventory_items,
                "inventory_enabled": inventory_enabled,
                "issues_enabled": issue_enabled,
                "inventory_filter": inventory_filter,
                "group_inventory": inventory_enabled
                and args.get("group") == "inventory",
                "grouped_inventory": grouped_rows,
                "headers": headers,
                "rows": csv_rows}
    if kind == "milestones":
        from .milestones import milestone_rows, ordered_builds
        candidates = ordered_builds(plan)
        if not include_inactive:
            candidates = [b for b in candidates if b.active]
        requested_build = args.get("build") or None
        build = next((b for b in candidates if b.id == requested_build), None)
        if requested_build is None:
            build = candidates[-1] if candidates else None
        milestone_data = milestone_rows(project, plan, build)

        def backing(row):
            return "; ".join(
                f"{scope}: {d['done']}/{d['total']} · "
                f"{d['pct']}% of {d['goal']}%"
                for scope, d in row["details"].items())

        return {"milestone_rows": milestone_data, "milestone_build": build,
                "headers": ["milestone", "target date", "goal basis",
                            "state", "completion / goals"],
                "rows": [[r["milestone"].name, r["milestone"].target_date,
                          r["milestone"].goal_basis, r["state_label"],
                          backing(r)] for r in milestone_data]}
    if kind == "time_summary":
        # TIM-03 (delta): estimated vs actual totals and remaining
        # estimated time of not-run entries per suite, tester and build.
        def mins(secs):
            return round((secs or 0) / 60, 1)

        per_suite, per_tester, per_build = {}, {}, {}
        for r in entries:
            est = r["case"].estimated_minutes or 0
            e = eff(r["case"].id)
            suite = db.session.get(TMSuite, r["case"].suite_id) \
                if r["case"].suite_id else None
            skey = suite.name if suite else "(no suite)"
            srow = per_suite.setdefault(skey, {"est": 0, "act": 0.0,
                                               "rem": 0})
            srow["est"] += est
            if e is None:
                srow["rem"] += est
            acts = [x for x in TMExecution.query.filter_by(
                plan_id=plan.id, case_id=r["case"].id,
                build_id=build_id).all() if x.duration_seconds]
            act_total = sum(mins(x.duration_seconds) for x in acts)
            srow["act"] += act_total
            for x in acts:
                trow = per_tester.setdefault(
                    x.executor, {"est": 0, "act": 0.0, "rem": 0})
                trow["act"] += mins(x.duration_seconds)
            bobj = builds.get(build_id)
            brow = per_build.setdefault(
                bobj.name if bobj else "(build)", {"est": 0, "act": 0.0,
                                                   "rem": 0})
            brow["est"] += est
            brow["act"] += act_total
            if e is None:
                brow["rem"] += est
        # remaining estimated time per tester: not-run entries assigned
        # to them in this build
        from .assign_models import TMAssignment
        for r in entries:
            if eff(r["case"].id) is not None:
                continue
            for pid in pids:
                a = TMAssignment.query.filter_by(
                    entry_id=r["entry"].id, build_id=build_id,
                    platform_id=pid).first()
                if a is not None:
                    from ..models import User
                    au = db.session.get(User, a.user_id)
                    trow = per_tester.setdefault(
                        au.username if au else "?", {"est": 0, "act": 0.0,
                                                     "rem": 0})
                    trow["rem"] += r["case"].estimated_minutes or 0
                    break
        hdr = ["scope", "estimated (min)", "actual (min)",
               "remaining est. (min)"]

        def trows(d):
            return [[k, round(v["est"], 1), round(v["act"], 1),
                     round(v["rem"], 1)] for k, v in sorted(d.items())]

        return {"per_suite_t": trows(per_suite),
                "per_tester_t": trows(per_tester),
                "per_build_t": trows(per_build),
                "headers": hdr,
                "rows": [["(per suite)"]] + trows(per_suite)
                + [["(per tester)"]] + trows(per_tester)
                + [["(per build)"]] + trows(per_build)}
    abort(400)


def _query_filter_payload(form):
    """Whitelist and size-limit REP-34 preset criteria. Values are stored
    exactly as criteria, never as report results."""
    return _clean_query_filters(form)


def _preset_or_404(project, preset_id):
    preset = db.session.get(TMReportFilter, preset_id)
    if preset is None or preset.project_id != project.id \
            or preset.report_kind != "query_metrics":
        abort(404)
    return preset


def _handle_report_filter_post(project, plan):
    """REP-22 preset save/delete for the configurable REP-34 report.
    Project-scoped presets alter shared report configuration, so their
    management follows the same Admin/Test-Manager capability as plan
    configuration; every project report viewer may load them."""
    if not can(current_user, project, "plans.edit"):
        abort(403)
    action = request.form.get("action")
    if action == "save_filter":
        name = (request.form.get("name") or "").strip()[:128]
        if not name:
            flash("A name is required to save the filter set.", "error")
            return redirect(url_for(
                "tm.plan_reports", project_id=project.id, plan_id=plan.id,
                report="query_metrics"))
        payload = _query_filter_payload(request.form)
        preset = TMReportFilter.query.filter_by(
            project_id=project.id, report_kind="query_metrics",
            name=name).first()
        if preset is None:
            preset = TMReportFilter(
                project_id=project.id, report_kind="query_metrics",
                name=name, created_by=current_user.username)
            db.session.add(preset)
        preset.filters_json = json.dumps(payload, sort_keys=True)
        db.session.commit()
        record_audit(current_user.username, "tm.report_filter.saved",
                     f"{project.code}/{plan.identifier}: {name}")
        flash(f"Report filter set '{name}' saved.", "info")
        return redirect(url_for(
            "tm.plan_reports", project_id=project.id, plan_id=plan.id,
            report="query_metrics", preset=preset.id))
    if action == "delete_filter":
        preset = _preset_or_404(project, request.form.get("preset_id"))
        name = preset.name
        db.session.delete(preset)
        db.session.commit()
        record_audit(current_user.username, "tm.report_filter.deleted",
                     f"{project.code}/{plan.identifier}: {name}")
        flash(f"Report filter set '{name}' deleted.", "info")
    return redirect(url_for(
        "tm.plan_reports", project_id=project.id, plan_id=plan.id,
        report="query_metrics"))


def _report_export_args(values) -> dict:
    out = {}
    if not hasattr(values, "items"):
        return out
    for key, value in values.items():
        if key in ("csrf_token", "action", "format", "report", "preset"):
            continue
        text = str(value).strip()
        if text:
            out[str(key)[:64]] = text[:512]
    return out


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/reports",
             methods=["GET", "POST"])
@login_required
def plan_reports(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    kind = request.args.get("report") or request.form.get("report") \
        or "plan_status"
    visible_reports = available_reports(project)
    if kind not in REPORTS:
        abort(400)
    if kind not in visible_reports:
        abort(404)  # STA-02: link reports do not exist for manual-only projects
    export_post = request.method == "POST" and bool(request.form.get("format"))
    if request.method == "POST" and not export_post:
        if kind != "query_metrics":
            abort(400)
        return _handle_report_filter_post(project, plan)

    args = request.form if export_post else request.args
    selected_preset = None
    if kind == "query_metrics" and args.get("preset"):
        selected_preset = _preset_or_404(project, args.get("preset"))
        loaded = _clean_query_filters(selected_preset.filters())
        # Keep the preset identity in the effective arguments for rendering;
        # all other criteria come exclusively from the stored whitelisted set.
        loaded["preset"] = selected_preset.id
        args = loaded

    data = compute_report(project, plan, kind, args, user=current_user)
    if kind == "query_metrics":
        data["selected_preset"] = selected_preset
    export_format = request.form.get("format") if export_post \
        else request.args.get("format")
    if export_format:
        if request.method != "POST" and export_format != "csv":
            abort(405)
        try:
            export_format = validate_format(export_format)
        except ValueError:
            abort(400)
        export_args = _report_export_args(args)
        content = build_report_content(project, plan, kind, REPORTS[kind],
                                       data, export_args)
        payload = {"project_id": project.id, "plan_id": plan.id,
                   "report_kind": kind, "args": export_args}
        return deliver_document(current_user, project, "report",
                                content["title"], export_format, payload,
                                content, plan=plan,
                                allow_background=request.method == "POST",
                                persist=True)
    return render_template("tm/reports.html", project=project, plan=plan,
                           kind=kind, reports=visible_reports, data=data,
                           builds=plan.builds, args=args,
                           export_formats=OUTPUT_FORMATS,
                           branding=document_branding(),
                           include_plotly=kind == "charts",
                           can_manage_filters=can(current_user, project,
                                                  "plans.edit"))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/charts/<chart_key>.png")
@login_required
def plan_chart_png(project_id, plan_id, chart_key):
    """REP-36: server-rendered PNG export of one permission-scoped chart."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    data = compute_report(project, plan, "charts", request.args,
                          user=current_user)
    chart = next((row for row in data["charts"] if row["key"] == chart_key),
                 None)
    if chart is None:
        abort(404)
    figure = chart["figure"]
    if figure == "null":
        figure = json.dumps({"data": [], "layout": {}})
    from ..reporting.chart_render import render_figure_png
    png = render_figure_png(figure, key=chart_key)
    filename = f"{plan.identifier}-{chart_key}.png"
    return Response(png, mimetype="image/png", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store",
    })
