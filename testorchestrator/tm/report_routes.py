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
from .exec_models import (RESULT_DEFINITION_CURRENT,
                          RESULT_DEFINITION_HISTORY,
                          RESULT_DEFINITION_LATEST,
                          TMExecution, TMResultOrigin, effective_execution,
                          execution_order_clause, execution_order_key,
                          result_units_for_build)
from .keyword_svc import keyword_map_for_versions
from .models import (TMBuild, TMInventoryItem, TMKeyword, TMPlan, TMPlanEntry,
                     TMProject, TMReportFilter, TMSuite, TMTestCase,
                     TMTestCaseVersion, priority_of)
from .permissions import can
from .plan_routes import _get_plan_or_404
from .routes import _get_project_or_404

NOT_RUN_STATUS = "not run"
LINKED_ISSUES_LABEL = "linked issues"
NO_SUITE_LABEL = "(no suite)"
TOP_LEVEL_SUITE_LABEL = "Top-level suite"
TM_PLAN_REPORTS_ENDPOINT = "tm.plan_reports"

REPORTS = {
    "plan_status": "Plan status",
    "case_overview": "Test case overview",
    "failed_blocked": "Failed / blocked cases",
    "not_run": "Not run cases",
    "build_comparison": "Build comparison",
    "req_coverage": "Requirements coverage",
    "traceability": "Traceability matrix",
    "platform_matrix": "Platform matrix",
    "execution_history": "Execution history",
    "automation_coverage": "Automation coverage",
    "release_readiness": "Release readiness",
    "metrics_top_suite": "Metrics by top-level suite",
    "metrics_keyword": "Metrics by keyword",
    "metrics_people": "Metrics by tester / owner",
    "metrics_build": "Metrics by build",
    "query_metrics": "Query metrics",
    "full_test": "Full test report",
    "charts": "Charts",
    "issues_per_case": "Issues per case",
    "milestones": "Milestone goals",
    "time_summary": "Time summary (estimated vs actual)",
}


def extension_report_contributions():
    """Enabled PLG report-kind contributions, isolated from core kinds."""
    try:
        from .extension_svc import extension_contributions
        return extension_contributions("report_kinds")
    except Exception:
        return {}


def report_label(kind) -> str:
    contribution = extension_report_contributions().get(kind)
    if contribution is not None:
        return contribution["label"]
    return REPORTS.get(kind, kind)


def available_reports(project):
    """Report menu with project options and STA-02 applied: hidden feature
    areas expose no report entries at all. Extension report kinds are added
    only while their package is enabled and compatible."""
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
    for key, contribution in sorted(extension_report_contributions().items()):
        rows[key] = contribution["label"]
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


STATUSES = (NOT_RUN_STATUS, "passed", "failed", "blocked", "skipped")
QUERY_FILTER_KEYS = ("keyword", "owner", "tester", "suite", "build",
                     "platform", "priority", "cf_field", "cf_value",
                     "include_inactive", "exclude_inactive")
QUERY_FILTER_LIMITS = {"keyword": 64, "owner": 64, "tester": 64,
                       "suite": 64, "build": 64, "platform": 64,
                       "priority": 16, "cf_field": 64, "cf_value": 512,
                       "include_inactive": 1, "exclude_inactive": 1}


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
    return dict.fromkeys(STATUSES, 0)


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


def _keyword_map(entries):
    """case_id -> sorted keyword objects of that entry's pinned version."""
    pinned_ids = {getattr(row.get("entry"), "pinned_version_id", None)
                  for row in entries}
    pinned_ids.discard(None)
    pinned_versions = {row.id: row for row in TMTestCaseVersion.query.filter(
        TMTestCaseVersion.id.in_(pinned_ids)).all()} if pinned_ids else {}
    version_by_case = {}
    for row in entries:
        case = row.get("case")
        entry = row.get("entry")
        pinned_id = getattr(entry, "pinned_version_id", None)
        version = pinned_versions.get(pinned_id) or row.get("version")
        if case is not None and version is not None:
            version_by_case[case.id] = version
    by_version = keyword_map_for_versions(
        [version.id for version in version_by_case.values()])
    return {case_id: by_version.get(version.id, [])
            for case_id, version in version_by_case.items()
            if by_version.get(version.id)}


def _platform_units(plan, case_id, build_id, requested_platform=None):
    """Compatibility wrapper for the shared RES-02 result-unit definition."""
    return result_units_for_build(
        plan, case_id, build_id, requested_platform=requested_platform)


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


def _group_label_items(labels):
    if isinstance(labels, (str, tuple)):
        labels = [labels]
    for item in labels:
        if isinstance(item, tuple):
            yield item
        else:
            yield item, item


def _accumulate_grouped_metric(grouped, display_labels, row, plan,
                               build_id, keyfunc):
    case = row["case"]
    if case is None:
        return
    labels = keyfunc(row) or ["(ungrouped)"]
    for unit in _platform_units(plan, case.id, build_id):
        for key, label in _group_label_items(labels):
            bucket = grouped.setdefault(key, _empty_counts())
            display_labels[key] = label
            bucket[unit["status"]] += 1


def _grouped_metric_report(plan, entries, build_id, keyfunc,
                           first_header):
    grouped = {}
    display_labels = {}
    for row in entries:
        _accumulate_grouped_metric(
            grouped, display_labels, row, plan, build_id, keyfunc)
    rows = _metric_rows(grouped, display_labels)
    headers, csv_rows = _metric_csv(rows, first_header)
    return rows, headers, csv_rows


def _query_metric_filters(project, args, suites_by_id):
    """Normalize REP-34 request filters without changing their semantics."""
    keyword_filter = (args.get("keyword") or "").strip()
    valid_keyword_ids = {keyword.id for keyword in TMKeyword.query.filter_by(
        project_id=project.id).all()}
    if (keyword_filter and keyword_filter != "none"
            and keyword_filter not in valid_keyword_ids):
        keyword_filter = "__invalid__"

    suite_filter = (args.get("suite") or "").strip()
    suite_ids = None
    if suite_filter:
        if suite_filter in suites_by_id:
            suite_ids = _suite_descendant_ids(suites_by_id, suite_filter)
        else:
            suite_ids = set()

    return {
        "keyword": keyword_filter,
        "suite_ids": suite_ids,
        "owner": (args.get("owner") or "").strip(),
        "tester": (args.get("tester") or "").strip(),
        "priority": (args.get("priority") or "").strip().lower(),
        "cf_field_id": (args.get("cf_field") or "").strip(),
        "cf_value": (args.get("cf_value") or "").strip(),
        "platform": (args.get("platform") or "").strip(),
    }


def _query_metric_custom_fields(project, case_ids, filters):
    """Resolve the enabled custom fields and values used by REP-34."""
    from .cf_routes import case_custom_value_map, fields_for
    case_fields = (fields_for(project.id, "case")
                   if project.opt_custom_fields else [])
    case_field_map = {field.id: field for field in case_fields}
    cf_fields = []
    cf_invalid = False
    if filters["cf_value"]:
        if filters["cf_field_id"]:
            cf_field = case_field_map.get(filters["cf_field_id"])
            cf_invalid = cf_field is None
            cf_fields = [cf_field] if cf_field is not None else []
        else:
            # REP-34/CF-07: a value without a field selection may match any
            # enabled case custom field, mirroring tree and search behavior.
            cf_fields = list(case_fields)
    cf_values = (case_custom_value_map(case_ids, [field.id for field in cf_fields])
                 if cf_fields else {})
    return case_fields, cf_fields, cf_invalid, cf_values


def _query_metric_priority(project, case, entry):
    priority = priority_of(case, entry) if project.opt_prioritization else None
    priority_class = priority[1] if priority else ""
    priority_label = f"{priority[1]} ({priority[0]})" if priority else "—"
    return priority_class, priority_label


def _query_metric_keyword_excluded(keywords, keyword_filter):
    if keyword_filter == "__invalid__":
        return True
    if keyword_filter == "none" and keywords:
        return True
    if (keyword_filter and keyword_filter != "none"
            and keyword_filter not in {keyword.id for keyword in keywords}):
        return True
    return False


def _query_metric_cf_excluded(case, filters, cf_fields, cf_invalid, cf_values):
    if not filters["cf_value"]:
        return False
    if cf_invalid or not cf_fields:
        return True
    from .cf_routes import custom_field_value_matches
    values = cf_values.get(case.id, {})
    return not any(custom_field_value_matches(
        field, values.get(field.id, field.default_value or ""),
        filters["cf_value"])
        for field in cf_fields)


def _query_metric_case_excluded(project, case, entry, keywords, filters,
                                cf_context):
    cf_fields, cf_invalid, cf_values = cf_context
    if case is None or cf_invalid:
        return True, "—"
    if _query_metric_keyword_excluded(keywords, filters["keyword"]):
        return True, "—"
    if filters["owner"] and (case.owner or "") != filters["owner"]:
        return True, "—"
    if (filters["suite_ids"] is not None
            and case.suite_id not in filters["suite_ids"]):
        return True, "—"
    priority_class, priority_label = _query_metric_priority(
        project, case, entry)
    if filters["priority"] and priority_class != filters["priority"]:
        return True, priority_label
    if _query_metric_cf_excluded(
            case, filters, cf_fields, cf_invalid, cf_values):
        return True, priority_label
    return False, priority_label


def _query_metric_row(case, entry, suite, priority_label, unit, keywords):
    execution = unit["execution"]
    return {
        "case": case, "version": entry["version"],
        "suite": suite, "owner": case.owner or "—",
        "priority": priority_label, "status": unit["status"],
        "tester": (execution.executor if execution else "") or "—",
        "notes": execution.notes if execution else "",
        "keywords": keywords,
        "platform": unit["platform"],
    }


def _query_metric_csv(rows):
    headers = ["identifier", "title", "suite", "owner", "priority",
               "result", "tester", "keywords", "notes"]
    csv_rows = [[
        row["case"].identifier,
        row["version"].title if row["version"] else "",
        row["suite"].name if row["suite"] else "",
        row["owner"], row["priority"], row["status"], row["tester"],
        ", ".join(keyword.name for keyword in row["keywords"]),
        row["notes"]]
        for row in rows]
    return headers, csv_rows


def _query_metric_options(project, plan, entries, suites_by_id):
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
    return owners, testers, keywords, suite_options, presets


def _query_metrics_report(project, plan, entries, build_id, args):
    """REP-34: composable filter criteria plus counts and a result list.
    Filtering is deliberately server-side and uses the same latest-result
    rule as every other metrics report."""
    case_ids = [row["case"].id for row in entries if row["case"] is not None]
    keyword_map = _keyword_map(entries)
    suites_by_id = _suites_by_id(project.id)
    filters = _query_metric_filters(project, args, suites_by_id)
    case_fields, cf_fields, cf_invalid, cf_values = (
        _query_metric_custom_fields(project, case_ids, filters))

    rows = []
    counts = _empty_counts()
    for entry in entries:
        case = entry["case"]
        keywords = keyword_map.get(case.id, []) if case is not None else []
        excluded, priority_label = (
            _query_metric_case_excluded(
                project, case, entry["entry"], keywords, filters,
                (cf_fields, cf_invalid, cf_values)))
        if excluded:
            continue
        suite = suites_by_id.get(case.suite_id)
        for unit in _platform_units(plan, case.id, build_id,
                                    filters["platform"]):
            execution = unit["execution"]
            tester = execution.executor if execution else ""
            if filters["tester"] and tester != filters["tester"]:
                continue
            counts[unit["status"]] += 1
            rows.append(_query_metric_row(
                case, entry, suite, priority_label, unit, keywords))

    total = len(rows)
    pct = {status: round(100 * counts[status] / total) if total else 0
           for status in STATUSES}
    headers, csv_rows = _query_metric_csv(rows)
    owners, testers, keyword_options, suite_options, presets = (
        _query_metric_options(project, plan, entries, suites_by_id))

    return {"query_rows": rows, "counts": counts, "pct": pct,
            "total": total, "owner_options": owners,
            "tester_options": testers, "keyword_options": keyword_options,
            "suite_options": suite_options,
            "platform_options": plan.platforms,
            "case_fields": case_fields, "presets": presets,
            "headers": headers, "rows": csv_rows}


def _unit_execution_details(execution, signature_map):
    if execution is None:
        return "", "", []
    return (execution.notes, execution.executor,
            (signature_map or {}).get(execution.id, []))


def _signature_report_text(sig):
    signed_at = sig.signed_at.isoformat() if sig.signed_at else ""
    return (f"{sig.meaning} by {sig.signer_printed_name} at "
            f"{signed_at}")


def _signature_report_label(signatures):
    if not signatures:
        return ""
    return " — " + "; ".join(
        _signature_report_text(sig) for sig in signatures)


def _full_report_unit_cell(unit, build, notes_parts, signature_map):
    execution = unit["execution"]
    note, executor, signatures = _unit_execution_details(
        execution, signature_map)
    item = {"platform": unit["platform"],
            "status": unit["status"], "notes": note,
            "executor": executor, "signatures": signatures}
    label = unit["status"] + _signature_report_label(signatures)
    if unit["platform"] is not None:
        label = f"{unit['platform'].name}: {label}"
    if note:
        label = f"{label} — {note}"
        notes_parts.append(f"{build.name}: {note}")
    return item, label


def _full_report_build_cell(plan, case, build, notes_parts,
                            signature_map=None):
    units = []
    unit_labels = []
    for unit in _platform_units(plan, case.id, build.id):
        item, label = _full_report_unit_cell(
            unit, build, notes_parts, signature_map)
        units.append(item)
        unit_labels.append(label)
    return {"build": build, "units": units}, "; ".join(unit_labels)


def _full_report_case_row(plan, row, ordered_builds, issue_map,
                          issue_enabled, signature_map=None):
    case = row["case"]
    cells = []
    notes_parts = []
    csv_cells = []
    for build in ordered_builds:
        cell, csv_cell = _full_report_build_cell(
            plan, case, build, notes_parts, signature_map)
        csv_cells.append(csv_cell)
        cells.append(cell)
    case_issues = issue_map.get(case.id, [])
    matrix_row = {"case": case, "version": row["version"],
                  "cells": cells, "notes": " | ".join(notes_parts),
                  "issue_links": case_issues,
                  "issues": _issue_text(case_issues)}
    csv_row = [case.identifier,
               row["version"].title if row["version"] else ""] \
        + csv_cells + [" | ".join(notes_parts)]
    if issue_enabled:
        csv_row.append(_issue_text(case_issues))
    return matrix_row, csv_row


def _full_test_report(plan, entries, builds, issue_enabled=True,
                      user=None):
    """REP-35: cases × builds matrix. Every cell is latest-only for the
    exact case/build/platform combination and carries its latest notes."""
    ordered_builds = sorted(builds, key=lambda build: (build.created_at,
                                                       build.id))
    build_ids = [build.id for build in ordered_builds]
    issue_map = _issue_map_by_case(plan, issue_enabled, build_ids,
                                    user=user)
    from .signatures import signatures_for_objects
    execution_ids = [row.id for row in TMExecution.query.filter_by(
        plan_id=plan.id).all()]
    signature_map = signatures_for_objects("execution", execution_ids)
    matrix = []
    csv_rows = []
    for row in entries:
        if row["case"] is None:
            continue
        matrix_row, csv_row = _full_report_case_row(
            plan, row, ordered_builds, issue_map, issue_enabled,
            signature_map)
        matrix.append(matrix_row)
        csv_rows.append(csv_row)
    headers = ["identifier", "title"] + [build.name for build in
                                         ordered_builds] + ["notes"]
    if issue_enabled:
        headers.append(LINKED_ISSUES_LABEL)
    return {"full_rows": matrix, "full_builds": ordered_builds,
            "issues_enabled": issue_enabled,
            "headers": headers, "rows": csv_rows}


def _overall_status_export_rows(chart):
    rows = []
    total = sum(row[1] for row in chart["table_rows"])
    for row in chart["table_rows"]:
        counts = dict.fromkeys(STATUSES, 0)
        counts[row[0]] = row[1]
        rows.append([chart["title"], row[0], total, "",
                     counts[NOT_RUN_STATUS], counts["passed"],
                     counts["failed"], counts["blocked"],
                     counts["skipped"], row[2], ""])
    return rows


def _metric_chart_export_rows(chart):
    rows = []
    for row in chart["metric_rows"]:
        executed = row["total"] - row["counts"][NOT_RUN_STATUS]
        rows.append([chart["title"], row["label"], row["total"],
                     executed, row["counts"][NOT_RUN_STATUS],
                     row["counts"]["passed"], row["counts"]["failed"],
                     row["counts"]["blocked"],
                     row["counts"]["skipped"], "", ""])
    return rows


def _burnup_chart_export_rows(chart):
    return [[chart["title"], row[0], row[2], row[1],
             "", "", "", "", "", row[3], ""]
            for row in chart["table_rows"]]


def _milestone_chart_export_rows(chart):
    return [[chart["title"], row[0] + " · " + row[1],
             row[3], row[2], "", "", "", "", "",
             row[4], row[5]]
            for row in chart["table_rows"]]


def _chart_rows_for_export(chart):
    key = chart["key"]
    if key == "overall_status":
        return _overall_status_export_rows(chart)
    if key in {"status_by_keyword", "status_by_tester",
               "status_by_top_suite"}:
        return _metric_chart_export_rows(chart)
    if key == "burnup":
        return _burnup_chart_export_rows(chart)
    if key == "milestones":
        return _milestone_chart_export_rows(chart)
    return []


def _chart_export_rows(charts):
    headers = ["chart", "item", "total units", "done/executed",
               NOT_RUN_STATUS, "passed", "failed", "blocked", "skipped",
               "percent", "goal percent"]
    rows = []
    for chart in charts:
        rows.extend(_chart_rows_for_export(chart))
    return headers, rows


def _first_burnup_executions(plan, build_id, valid_cases, platforms):
    valid_platforms = set(platforms)
    first_by_unit = {}
    executions = TMExecution.query.filter_by(
        plan_id=plan.id, build_id=build_id).all()
    executions.sort(key=execution_order_key)
    for execution in executions:
        platform_id = execution.platform_id if platforms != [None] else None
        if execution.case_id not in valid_cases \
                or platform_id not in valid_platforms:
            continue
        key = (execution.case_id, platform_id)
        if key not in first_by_unit:
            first_by_unit[key] = execution
    return first_by_unit


def _burnup_cumulative_rows(first_by_unit, total):
    rows = []
    cumulative = 0
    current_day = None
    for execution in sorted(first_by_unit.values(), key=execution_order_key):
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
    return rows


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
    first_by_unit = _first_burnup_executions(
        plan, build_id, valid_cases, platforms)
    return _burnup_cumulative_rows(first_by_unit, total), total


def _overall_chart_counts(plan, entries, build_id):
    overall = _empty_counts()
    for row in entries:
        case = row["case"]
        if case is None:
            continue
        for unit in _platform_units(plan, case.id, build_id):
            overall[unit["status"]] += 1
    total = sum(overall.values())
    rows = [[status, overall[status],
             round(100 * overall[status] / total) if total else 0]
            for status in STATUSES]
    return overall, rows


def _top_suite_chart_label_factory(suites_by_id):
    def top_label(row):
        suite = _top_suite(row["case"], suites_by_id)
        return ((suite.id, suite.name) if suite is not None
                else ("", NO_SUITE_LABEL))
    return top_label


def _keyword_chart_label_factory(keyword_map):
    def keyword_labels(row):
        keywords = keyword_map.get(row["case"].id, [])
        return [keyword.name for keyword in keywords] or ["(no keyword)"]
    return keyword_labels


def _tester_chart_rows(plan, entries, build_id):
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
    return _metric_rows(tester_grouped)


def _milestone_chart_data(milestone_data):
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
    return milestone_flat, milestone_table


def _chart_metric_table(rows):
    return [[row["label"], row["total"]]
            + [row["counts"][status] for status in STATUSES]
            for row in rows]


def _charts_list(overall, overall_rows, keyword_rows, tester_rows,
                 top_rows, burn_rows, burn_total, milestone_flat,
                 milestone_table):
    metric_headers = ["group", "total"] + list(STATUSES)
    return [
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
         "headers": metric_headers, "table_rows": _chart_metric_table(keyword_rows)},
        {"key": "status_by_tester", "title": "Status by tester",
         "description": "Latest effective execution units grouped by the executor of the effective record; units without a result are grouped as not run.",
         "figure": status_stacked_bar_figure(
             tester_rows, "Status by tester", "Tester"),
         "metric_rows": tester_rows,
         "headers": metric_headers, "table_rows": _chart_metric_table(tester_rows)},
        {"key": "status_by_top_suite", "title": "Status by top-level suite",
         "description": "Latest effective execution units grouped by the top-level test case suite.",
         "figure": status_stacked_bar_figure(
             top_rows, "Status by top-level suite", TOP_LEVEL_SUITE_LABEL),
         "metric_rows": top_rows,
         "headers": metric_headers, "table_rows": _chart_metric_table(top_rows)},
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


def _charts_report(project, plan, entries, build_id, include_inactive=False):
    """REP-36 chart aggregation on the same latest-effective semantics as
    the tabular reports. Data tables accompany every figure so the numbers
    remain available without JavaScript or image rendering."""
    overall, overall_rows = _overall_chart_counts(plan, entries, build_id)
    suites_by_id = _suites_by_id(project.id)
    top_rows, _headers, _csv_rows = _grouped_metric_report(
        plan, entries, build_id,
        _top_suite_chart_label_factory(suites_by_id), "top-level suite")
    keyword_map = _keyword_map(entries)
    keyword_rows, _headers, _csv_rows = _grouped_metric_report(
        plan, entries, build_id,
        _keyword_chart_label_factory(keyword_map), "keyword")
    tester_rows = _tester_chart_rows(plan, entries, build_id)
    burn_rows, burn_total = _burnup_rows(plan, entries, build_id)
    build = db.session.get(TMBuild, build_id) if build_id else None
    from .milestones import milestone_rows
    milestone_data = milestone_rows(project, plan, build)
    milestone_flat, milestone_table = _milestone_chart_data(milestone_data)
    charts = _charts_list(
        overall, overall_rows, keyword_rows, tester_rows, top_rows,
        burn_rows, burn_total, milestone_flat, milestone_table)
    headers, rows = _chart_export_rows(charts)
    return {"charts": charts, "chart_keys": [chart["key"] for chart in charts],
            "selected_build_id": build_id or "",
            "chart_query": urlencode({
                "build": build_id or "",
                "exclude_inactive": "" if include_inactive else "1"}),
            "headers": headers, "rows": rows}


def _compute_link_report(project, kind, user):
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


class ReportComputation:
    """Server-side report computation with one method per report kind."""

    def __init__(self, project, plan, args, user):
        self.project = project
        self.plan = plan
        self.args = args
        self.user = current_user if user is None else user
        self.entries = _entries_ctx(plan)
        self.builds = {b.id: b for b in plan.builds}
        # BLD-02 (Delta 2): reports include inactive builds by default;
        # exclude_inactive=1 is the explicit filter-out control. The legacy
        # include_inactive key remains accepted in saved filter URLs but is
        # now redundant because inclusion is the default.
        self.exclude_inactive = args.get("exclude_inactive") == "1"
        self.include_inactive = not self.exclude_inactive
        if self.exclude_inactive:
            self.builds = {bid: b for bid, b in self.builds.items() if b.active}
        from .milestones import latest_active_build
        latest_active = latest_active_build(plan)
        default_build_id = latest_active.id if latest_active is not None else None
        requested_build_id = args.get("build")
        # Report build filters are plan-scoped and honour the inactive-build
        # visibility filter: a foreign or filtered-out id is never a way to
        # read otherwise excluded data. An inactive build may still be chosen
        # explicitly while inactive rows are included.
        self.build_id = requested_build_id if requested_build_id in self.builds \
            else default_build_id
        self.platforms = plan.platforms
        self.pids = [p.id for p in self.platforms] or [None]

    def eff(self, case_id, bid=None, pid=None):
        return effective_execution(
            self.plan.id, case_id, bid or self.build_id, pid)

    def charts(self):
        return _charts_report(
            self.project, self.plan, self.entries, self.build_id,
            include_inactive=self.include_inactive)

    def query_metrics(self):
        return _query_metrics_report(
            self.project, self.plan, self.entries, self.build_id, self.args)

    def full_test(self):
        visible_builds = list(self.builds.values())
        return _full_test_report(
            self.plan, self.entries, visible_builds,
            issue_enabled=self.project.opt_issue_tracker,
            user=self.user)

    def metrics_top_suite(self):
        project = self.project
        plan = self.plan
        entries = self.entries
        build_id = self.build_id
        suites_by_id = _suites_by_id(project.id)

        def top_label(row):
            suite = _top_suite(row["case"], suites_by_id)
            if suite is not None:
                return suite.id, suite.name
            return "", NO_SUITE_LABEL

        rows, headers, csv_rows = _grouped_metric_report(
            plan, entries, build_id, top_label, "top-level suite")
        return {"metric_rows": rows, "metric_title": TOP_LEVEL_SUITE_LABEL,
                "metric_first_header": TOP_LEVEL_SUITE_LABEL,
                "headers": headers, "rows": csv_rows}


    def metrics_keyword(self):
        plan = self.plan
        entries = self.entries
        build_id = self.build_id
        keyword_map = _keyword_map(entries)

        def keyword_labels(row):
            keywords = keyword_map.get(row["case"].id, [])
            return [kw.name for kw in keywords] or ["(no keyword)"]

        rows, headers, csv_rows = _grouped_metric_report(
            plan, entries, build_id, keyword_labels, "keyword")
        return {"metric_rows": rows, "metric_title": "Keyword",
                "metric_first_header": "Keyword",
                "multi_keyword_note": True,
                "headers": headers, "rows": csv_rows}


    def metrics_people(self):
        plan = self.plan
        entries = self.entries
        build_id = self.build_id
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


    def _metrics_build_column(self, build):
        counts = _empty_counts()
        total = 0
        for row in self.entries:
            case = row["case"]
            if case is None:
                continue
            for unit in _platform_units(self.plan, case.id, build.id):
                counts[unit["status"]] += 1
                total += 1
        return {"build": build, "counts": counts, "total": total}

    @staticmethod
    def _metrics_build_cell(count, total):
        pct = round(100 * count / total) if total else 0
        return {"count": count, "total": total, "pct": pct,
                "label": f"{count} / {total} ({pct}%)"}

    def _metrics_build_rows(self, columns):
        status_rows = []
        for status in STATUSES:
            cells = [self._metrics_build_cell(
                column["counts"][status], column["total"])
                for column in columns]
            status_rows.append({"status": status, "cells": cells})
        total_cells = []
        for column in columns:
            total = column["total"]
            pct = 100 if total else 0
            total_cells.append({"count": total, "total": total, "pct": pct,
                                "label": f"{total} / {total} ({pct}%)"})
        status_rows.append({"status": "total", "cells": total_cells})
        return status_rows

    def metrics_build(self):
        ordered = sorted(self.builds.values(),
                         key=lambda build: (build.created_at, build.id))
        columns = [self._metrics_build_column(build) for build in ordered]
        status_rows = self._metrics_build_rows(columns)
        headers = ["result"] + [column["build"].name for column in columns]
        csv_rows = [[row["status"]] + [cell["label"] for cell in
                                       row["cells"]]
                    for row in status_rows]
        return {"build_columns": columns, "build_status_rows": status_rows,
                "headers": headers, "rows": csv_rows}


    def issues_per_case(self):
        project = self.project
        plan = self.plan
        entries = self.entries
        user = self.user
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
                            LINKED_ISSUES_LABEL],
                "rows": [[row["case"].identifier,
                          row["version"].title if row["version"] else "",
                          row["issue_count"], row["issues"]]
                         for row in report_rows]}


    def plan_status(self):
        entries = self.entries
        counts = {NOT_RUN_STATUS: 0, "passed": 0, "failed": 0, "blocked": 0,
                  "skipped": 0}
        per_suite, per_tester = {}, {}
        for r in entries:
            if r["case"] is None:
                continue
            suite = db.session.get(TMSuite, r["case"].suite_id) \
                if r["case"].suite_id else None
            key = suite.name if suite else NO_SUITE_LABEL
            per_suite.setdefault(key, {NOT_RUN_STATUS: 0, "passed": 0,
                                       "failed": 0, "blocked": 0,
                                       "skipped": 0})
            for unit in _platform_units(self.plan, r["case"].id,
                                        self.build_id):
                st = unit["status"]
                execution = unit["execution"]
                counts[st] = counts.get(st, 0) + 1
                per_suite[key][st] = per_suite[key].get(st, 0) + 1
                if execution is not None:
                    who = execution.executor
                    per_tester[who] = per_tester.get(who, {})
                    per_tester[who][st] = per_tester[who].get(st, 0) + 1
        total_units = sum(counts.values())
        total = total_units or 1
        return {"counts": counts,
                "pct": {k: round(100 * v / total) for k, v in
                        counts.items()},
                "total": total_units, "per_suite": per_suite,
                "per_tester": per_tester,
                "headers": ["suite", NOT_RUN_STATUS, "passed", "failed",
                            "blocked", "skipped"],
                "rows": [[k] + [v.get(s, 0) for s in
                                (NOT_RUN_STATUS, "passed", "failed", "blocked",
                                 "skipped")]
                         for k, v in sorted(per_suite.items())]}


    @staticmethod
    def _case_status_excluded(kind, status):
        if kind == "failed_blocked" and status not in ("failed", "blocked"):
            return True
        return kind == "not_run" and status != NOT_RUN_STATUS

    @staticmethod
    def _case_status_csv_row(row, issue_enabled):
        out = [row["case"].identifier,
               row["version"].title if row["version"] else "",
               row["status"], row["executor"], row["notes"]]
        if issue_enabled:
            out.append(row["issues"])
        return out

    def _case_status_row(self, row, execution_issue_map):
        from .issue_svc import issue_display_rows
        execution = self.eff(row["case"].id)
        status = execution.status.value if execution else NOT_RUN_STATUS
        if self._case_status_excluded(self.kind, status):
            return None
        links = issue_display_rows(
            execution_issue_map.get(execution.id, [])) \
            if execution is not None else []
        return {
            "case": row["case"], "version": row["version"], "status": status,
            "notes": execution.notes if execution else "",
            "executor": execution.executor if execution else "",
            "issue_links": links, "issues": _issue_text(links)}

    def case_status(self):
        issue_enabled = self.project.opt_issue_tracker
        execution_issue_map = _issue_map_by_execution(
            self.plan, issue_enabled, user=self.user)
        rows = []
        for entry_row in self.entries:
            row = self._case_status_row(entry_row, execution_issue_map)
            if row is not None:
                rows.append(row)
        headers = ["identifier", "title", "result", "executor", "notes"]
        if issue_enabled:
            headers.append(LINKED_ISSUES_LABEL)
        csv_rows = [self._case_status_csv_row(row, issue_enabled)
                    for row in rows]
        return {"entries": rows, "issues_enabled": issue_enabled,
                "headers": headers, "rows": csv_rows}


    def _build_comparison_row(self, row, a_id, b_id, rank):
        ea, eb = self.eff(row["case"].id, a_id), self.eff(row["case"].id, b_id)
        sa = ea.status.value if ea else NOT_RUN_STATUS
        sb = eb.status.value if eb else NOT_RUN_STATUS
        if sa == sb:
            return None, False
        regression = rank.get(sb, -1) < rank.get(sa, -1) \
            and sa != NOT_RUN_STATUS
        return {"case": row["case"], "version": row["version"],
                "a": sa, "b": sb, "regression": regression}, regression

    def _build_comparison_rows(self, a_id, b_id):
        rows = []
        regressions = 0
        rank = {"passed": 3, "skipped": 2, "blocked": 1, "failed": 0}
        if not (a_id and b_id and a_id != b_id):
            return rows, regressions
        for entry_row in self.entries:
            row, regression = self._build_comparison_row(
                entry_row, a_id, b_id, rank)
            if row is None:
                continue
            regressions += 1 if regression else 0
            rows.append(row)
        return rows, regressions

    def build_comparison(self):
        a_id, b_id = self.args.get("build_a"), self.args.get("build_b")
        rows, regressions = self._build_comparison_rows(a_id, b_id)
        return {"rows_in": rows, "regressions": regressions,
                "build_a": self.builds.get(a_id), "build_b": self.builds.get(b_id),
                "headers": ["identifier", "title", "build A", "build B",
                            "regression"],
                "rows": [[r["case"].identifier,
                          r["version"].title if r["version"] else "",
                          r["a"], r["b"], "yes" if r["regression"] else ""]
                         for r in rows]}


    @staticmethod
    def _requirement_latest_result(row):
        latest = NOT_RUN_STATUS
        stats = list(row["results"].values())
        if stats:
            # worst result wins for the requirement rollup
            for candidate in ("failed", "blocked", NOT_RUN_STATUS, "skipped",
                              "passed"):
                if candidate in stats:
                    latest = candidate
                    break
        return latest

    def _requirement_coverage_rows(self, rows):
        out_rows = []
        for row in rows:
            out_rows.append({
                "req": row["req"], "version": row["version"],
                "cases": row["cases"], "bucket": row["bucket"],
                "latest": self._requirement_latest_result(row),
                "outdated_links": row["outdated_links"],
                "link_rows": row["link_rows"]})
        return out_rows

    @staticmethod
    def _requirement_revision_flag(row):
        if not row["outdated_links"]:
            return ""
        return (f"covered at revision "
                f"{row['link_rows'][0]['covered_version']}, "
                f"current revision "
                f"{row['req'].current_version}")

    def _requirement_coverage_csv_rows(self, rows):
        return [[row["req"].identifier,
                 row["version"].title if row["version"] else "",
                 row["req"].status.value, row["bucket"],
                 len(row["cases"]), row["latest"],
                 self._requirement_revision_flag(row)]
                for row in rows]

    @staticmethod
    def _traceability_rows(rows):
        matrix = []
        for row in rows:
            link_by_case = {link["case"].id: link for link in row["link_rows"]}
            matrix.append({
                "req": row["req"], "version": row["version"],
                "cells": [{"case": case,
                           "result": row["results"].get(case.id, NOT_RUN_STATUS),
                           "link": link_by_case.get(case.id)}
                          for case in row["cases"]]})
        return matrix

    def requirement_coverage(self):
        from .models import TMReqCaseLink, TMRequirement
        from .req_routes import coverage_for_project
        rows, counts = coverage_for_project(self.project, self.plan)
        if self.kind == "req_coverage":
            out_rows = self._requirement_coverage_rows(rows)
            return {"cov_rows": out_rows, "counts": counts,
                    "headers": ["identifier", "title", "status",
                                "coverage", "cases", "latest result",
                                "revision flag"],
                    "rows": self._requirement_coverage_csv_rows(out_rows)}
        # traceability matrix: requirements x cases with result flags
        matrix = self._traceability_rows(rows)
        return {"matrix": matrix,
                "headers": ["requirement", "case", "result"],
                "rows": [[m["req"].identifier, c["case"].identifier,
                          c["result"]]
                         for m in matrix for c in m["cells"]]}


    def platform_matrix(self):
        entries = self.entries
        platforms = self.platforms
        eff = self.eff
        matrix = []
        for r in entries:
            row = {"case": r["case"], "version": r["version"], "cells": []}
            for p in platforms:
                e = eff(r["case"].id, pid=p.id)
                row["cells"].append(e.status.value if e else NOT_RUN_STATUS)
            matrix.append(row)
        return {"matrix": matrix, "platforms": platforms,
                "headers": ["identifier", "title"] + [p.name for p in
                                                      platforms],
                "rows": [[m["case"].identifier,
                          m["version"].title if m["version"] else ""]
                         + m["cells"] for m in matrix]}


    def _execution_history_included(self, execution, build,
                                    inventory_filter):
        if build is not None and not build.active \
                and not self.include_inactive:
            return False  # BLD-02 explicit inactive-build report filter
        if inventory_filter == "none" and execution.inventory_item_id:
            return False
        if inventory_filter and inventory_filter != "none" \
                and execution.inventory_item_id != inventory_filter:
            return False  # INV-03: report filter by inventory item
        return True

    def _execution_history_rows(self, inventory_filter, execution_issue_map):
        from .issue_svc import issue_display_rows
        rows = []
        for ex in TMExecution.query.filter_by(plan_id=self.plan.id).order_by(
                *execution_order_clause(descending=True)).all():
            case = db.session.get(TMTestCase, ex.case_id)
            build = db.session.get(TMBuild, ex.build_id)
            if not self._execution_history_included(
                    ex, build, inventory_filter):
                continue
            links = issue_display_rows(execution_issue_map.get(ex.id, []))
            rows.append({"ex": ex, "case": case, "build": build,
                         "item": ex.inventory_item,
                         "issue_links": links, "issues": _issue_text(links)})
        from .signatures import signatures_for_objects
        signature_map = signatures_for_objects(
            "execution", [row["ex"].id for row in rows])
        for row in rows:
            row["signatures"] = signature_map.get(row["ex"].id, [])
        return rows

    @staticmethod
    def _grouped_inventory_rows(rows):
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
        return sorted(grouped.values(), key=lambda r: r["label"].lower())

    @staticmethod
    def _execution_history_headers(inventory_enabled, issue_enabled):
        headers = ["when_local", "when_utc", "timezone",
                   "identifier", "build", "result", "origin", "executor"]
        if inventory_enabled:
            headers.append("inventory item")
        headers.extend(["notes", "signature meanings", "signature signers",
                        "signature signed at utc"])
        if issue_enabled:
            headers.append(LINKED_ISSUES_LABEL)
        return headers

    @staticmethod
    def _execution_history_csv_row(row, inventory_enabled, issue_enabled):
        from .. import usertz
        tz = usertz.request_tz()
        out = [usertz.fmt_local(row["ex"].executed_at, tz),
               usertz.utc_iso(row["ex"].executed_at),
               usertz.zone_display_name(tz),
               row["case"].identifier if row["case"] else "",
               row["build"].name if row["build"] else "",
               row["ex"].status.value, row["ex"].origin.value,
               row["ex"].executor]
        if inventory_enabled:
            out.append(row["item"].name if row["item"] else "")
        out.append(row["ex"].notes)
        signatures = row.get("signatures") or []
        out.extend([
            "; ".join(sig.meaning for sig in signatures),
            "; ".join(f"{sig.signer_printed_name} ({sig.signer_username})"
                      for sig in signatures),
            "; ".join(sig.signed_at.isoformat() if sig.signed_at else ""
                      for sig in signatures)])
        if issue_enabled:
            out.append(row["issues"])
        return out

    def execution_history(self):
        inventory_enabled = self.project.opt_inventory
        issue_enabled = self.project.opt_issue_tracker
        execution_issue_map = _issue_map_by_execution(
            self.plan, issue_enabled, user=self.user)
        inventory_items = TMInventoryItem.query.filter_by(
            project_id=self.project.id).order_by(TMInventoryItem.name).all() \
            if inventory_enabled else []
        inventory_filter = (self.args.get("inventory_item") or "") \
            if inventory_enabled else ""
        rows = self._execution_history_rows(
            inventory_filter, execution_issue_map)
        grouped_rows = self._grouped_inventory_rows(rows)
        headers = self._execution_history_headers(
            inventory_enabled, issue_enabled)
        csv_rows = [self._execution_history_csv_row(
            row, inventory_enabled, issue_enabled) for row in rows]
        return {"history": rows, "inventory_items": inventory_items,
                "inventory_enabled": inventory_enabled,
                "issues_enabled": issue_enabled,
                "inventory_filter": inventory_filter,
                "group_inventory": inventory_enabled
                and self.args.get("group") == "inventory",
                "grouped_inventory": grouped_rows,
                "headers": headers,
                "rows": csv_rows}


    def milestones(self):
        project = self.project
        plan = self.plan
        include_inactive = self.include_inactive
        args = self.args
        from .milestones import milestone_rows, ordered_builds
        candidates = ordered_builds(plan)
        if not include_inactive:
            candidates = [b for b in candidates if b.active]
        requested_build = args.get("build") or None
        build = next((b for b in candidates if b.id == requested_build), None)
        if requested_build is None:
            from .milestones import latest_active_build
            latest = latest_active_build(plan)
            build = latest if latest is not None and \
                (include_inactive or latest.active) else None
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


    @staticmethod
    def _time_minutes(seconds):
        return round((seconds or 0) / 60, 1)

    @staticmethod
    def _time_bucket(rows, key):
        return rows.setdefault(key, {"est": 0, "act": 0.0, "rem": 0})

    def _time_summary_executions(self, case_id):
        return [x for x in TMExecution.query.filter_by(
            plan_id=self.plan.id, case_id=case_id,
            build_id=self.build_id).all() if x.duration_seconds]

    def _accumulate_time_summary_entry(self, row, per_suite, per_tester,
                                       per_build):
        est = row["case"].estimated_minutes or 0
        execution = self.eff(row["case"].id)
        suite = db.session.get(TMSuite, row["case"].suite_id) \
            if row["case"].suite_id else None
        suite_key = suite.name if suite else NO_SUITE_LABEL
        suite_row = self._time_bucket(per_suite, suite_key)
        suite_row["est"] += est
        if execution is None:
            suite_row["rem"] += est
        actions = self._time_summary_executions(row["case"].id)
        act_total = sum(self._time_minutes(x.duration_seconds) for x in actions)
        suite_row["act"] += act_total
        for action in actions:
            tester_row = self._time_bucket(per_tester, action.executor)
            tester_row["act"] += self._time_minutes(action.duration_seconds)
        build = self.builds.get(self.build_id)
        build_row = self._time_bucket(
            per_build, build.name if build else "(build)")
        build_row["est"] += est
        build_row["act"] += act_total
        if execution is None:
            build_row["rem"] += est

    def _remaining_assignment_username(self, row):
        from .assign_models import TMAssignment
        for pid in self.pids:
            assignment = TMAssignment.query.filter_by(
                entry_id=row["entry"].id, build_id=self.build_id,
                platform_id=pid).first()
            if assignment is not None:
                from ..models import User
                user = db.session.get(User, assignment.user_id)
                return user.username if user else "?"
        return None

    def _accumulate_remaining_tester_time(self, per_tester):
        # remaining estimated time per tester: not-run entries assigned
        # to them in this build
        for row in self.entries:
            if self.eff(row["case"].id) is not None:
                continue
            username = self._remaining_assignment_username(row)
            if username is not None:
                tester_row = self._time_bucket(per_tester, username)
                tester_row["rem"] += row["case"].estimated_minutes or 0

    @staticmethod
    def _time_summary_rows(rows):
        return [[key, round(value["est"], 1), round(value["act"], 1),
                 round(value["rem"], 1)] for key, value in sorted(rows.items())]

    def time_summary(self):
        # TIM-03 (delta): estimated vs actual totals and remaining
        # estimated time of not-run entries per suite, tester and build.
        per_suite, per_tester, per_build = {}, {}, {}
        for row in self.entries:
            self._accumulate_time_summary_entry(
                row, per_suite, per_tester, per_build)
        self._accumulate_remaining_tester_time(per_tester)
        hdr = ["scope", "estimated (min)", "actual (min)",
               "remaining est. (min)"]
        suite_rows = self._time_summary_rows(per_suite)
        tester_rows = self._time_summary_rows(per_tester)
        build_rows = self._time_summary_rows(per_build)
        return {"per_suite_t": suite_rows,
                "per_tester_t": tester_rows,
                "per_build_t": build_rows,
                "headers": hdr,
                "rows": [["(per suite)"]] + suite_rows
                + [["(per tester)"]] + tester_rows
                + [["(per build)"]] + build_rows}


    def compute(self, kind):
        self.kind = kind
        handlers = {
            "charts": self.charts,
            "metrics_top_suite": self.metrics_top_suite,
            "metrics_keyword": self.metrics_keyword,
            "metrics_people": self.metrics_people,
            "metrics_build": self.metrics_build,
            "query_metrics": self.query_metrics,
            "issues_per_case": self.issues_per_case,
            "full_test": self.full_test,
            "plan_status": self.plan_status,
            "case_overview": self.case_status,
            "failed_blocked": self.case_status,
            "not_run": self.case_status,
            "build_comparison": self.build_comparison,
            "req_coverage": self.requirement_coverage,
            "traceability": self.requirement_coverage,
            "platform_matrix": self.platform_matrix,
            "execution_history": self.execution_history,
            "milestones": self.milestones,
            "time_summary": self.time_summary,
        }
        handler = handlers.get(kind)
        if handler is None:
            abort(400)
        return handler()


def result_definition_for_report(kind) -> str:
    """Human-readable RES-03 label for one report computation."""
    if kind == "execution_history":
        return RESULT_DEFINITION_HISTORY
    if kind == "automation_coverage":
        return (RESULT_DEFINITION_LATEST + " This report restricts the "
                "shared definition to automated records; coverage itself "
                "counts active automation links.")
    if kind == "release_readiness":
        return (RESULT_DEFINITION_CURRENT + " Manual and automated release "
                "readiness figures are counted separately; manual needs "
                "re-test counts open-build results recorded against an "
                "earlier pinned version.")
    if kind == "build_comparison":
        return ("Current result in each compared build: newest record for "
                "the case, build and platform, ordered by recorded time "
                "then sequence.")
    if kind in {"req_coverage", "traceability"}:
        return (RESULT_DEFINITION_CURRENT + " Requirement rollups then use "
                "the worst linked-case result and are not execution-unit counts.")
    if kind == "time_summary":
        return (RESULT_DEFINITION_CURRENT + " Actual time additionally sums "
                "every execution record with a duration in the selected build.")
    if kind == "issues_per_case":
        return ("No result count: this report lists issue links attached to "
                "execution records; issue rows are not aggregated into result "
                "status figures.")
    if kind == "milestones":
        return (RESULT_DEFINITION_CURRENT + " Milestone completion is the "
                "done/total ratio of the configured milestone scopes.")
    return RESULT_DEFINITION_CURRENT


def compute_report(project, plan, kind, args, user=None):
    """REP-23: aggregation computed on the server in Python."""
    contribution = extension_report_contributions().get(kind)
    if contribution is not None:
        from .extension_svc import compute_extension_report
        ok, data = compute_extension_report(
            contribution, project, plan, args, user)
        if not ok:
            data = {"headers": [], "rows": [], "extension_report": True,
                    "summary": "The extension report is unavailable because the extension failed; details are shown in Settings → Extensions."}
        data["result_definition"] = (
            "Extension-defined read-only report. Counting semantics are documented "
            "by the extension; core result definitions are not implicitly applied.")
        return data
    if kind in {"automation_coverage", "release_readiness"}:
        data = _compute_link_report(project, kind, user)
    else:
        computation = ReportComputation(project, plan, args, user)
        data = computation.compute(kind)
    data["result_definition"] = result_definition_for_report(kind)
    return data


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
                TM_PLAN_REPORTS_ENDPOINT, project_id=project.id, plan_id=plan.id,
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
        record_audit(current_user.username, "tm.report_filter.saved",
                     f"{project.code}/{plan.identifier}: {name}")
        flash(f"Report filter set '{name}' saved.", "info")
        return redirect(url_for(
            TM_PLAN_REPORTS_ENDPOINT, project_id=project.id, plan_id=plan.id,
            report="query_metrics", preset=preset.id))
    if action == "delete_filter":
        preset = _preset_or_404(project, request.form.get("preset_id"))
        name = preset.name
        db.session.delete(preset)
        record_audit(current_user.username, "tm.report_filter.deleted",
                     f"{project.code}/{plan.identifier}: {name}")
        flash(f"Report filter set '{name}' deleted.", "info")
    return redirect(url_for(
        TM_PLAN_REPORTS_ENDPOINT, project_id=project.id, plan_id=plan.id,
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


def _validate_report_request(project, kind):
    visible_reports = available_reports(project)
    if kind not in REPORTS and kind not in extension_report_contributions():
        abort(400)
    if kind not in visible_reports:
        abort(404)  # STA-02: link reports do not exist for manual-only projects
    return visible_reports


def _report_args_and_preset(project, kind, args):
    selected_preset = None
    if kind == "query_metrics" and args.get("preset"):
        selected_preset = _preset_or_404(project, args.get("preset"))
        loaded = _clean_query_filters(selected_preset.filters())
        # Keep the preset identity in the effective arguments for rendering;
        # all other criteria come exclusively from the stored whitelisted set.
        loaded["preset"] = selected_preset.id
        args = loaded
    return args, selected_preset


def _deliver_report_export(project, plan, kind, args, data, export_format):
    if request.method != "POST" and export_format != "csv":
        abort(405)
    try:
        export_format = validate_format(export_format)
    except ValueError:
        abort(400)
    export_args = _report_export_args(args)
    content = build_report_content(project, plan, kind, report_label(kind),
                                   data, export_args)
    payload = {"project_id": project.id, "plan_id": plan.id,
               "report_kind": kind, "args": export_args}
    return deliver_document(current_user, project, "report",
                            content["title"], export_format, payload,
                            content, plan=plan,
                            allow_background=request.method == "POST",
                            persist=True)


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/reports",
             methods=["GET", "POST"])
@login_required
def plan_reports(project_id, plan_id):
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    kind = request.args.get("report") or request.form.get("report") \
        or "plan_status"
    visible_reports = _validate_report_request(project, kind)
    export_post = request.method == "POST" and bool(request.form.get("format"))
    if request.method == "POST" and not export_post:
        if kind != "query_metrics":
            abort(400)
        return _handle_report_filter_post(project, plan)

    args = request.form if export_post else request.args
    args, selected_preset = _report_args_and_preset(project, kind, args)
    data = compute_report(project, plan, kind, args, user=current_user)
    if kind == "query_metrics":
        data["selected_preset"] = selected_preset
    export_format = request.form.get("format") if export_post \
        else request.args.get("format")
    if export_format:
        return _deliver_report_export(
            project, plan, kind, args, data, export_format)
    from .milestones import ordered_builds
    selectable_builds = ordered_builds(plan)
    if args.get("exclude_inactive") == "1":
        selectable_builds = [build for build in selectable_builds
                             if build.active]
    return render_template("tm/reports.html", project=project, plan=plan,
                           kind=kind, reports=visible_reports, data=data,
                           builds=selectable_builds, args=args,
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
