"""Permission-scoped cross-project Drumlin report aggregation."""

import json

from sqlalchemy import func
from sqlalchemy.orm import selectinload

from .. import usertz
from ..extensions import db
from .exec_models import (RESULT_DEFINITION_CURRENT, TMExecution,
                          result_counts_for_build)
from .milestones import latest_active_build
from .models import TMPlan, TMProject, TMRequirement, TMTestCase, utcnow
from .routes import (_active_plan_count_by_project, _count_by_project,
                     _project_list_filter_state, _visible_plan_filter,
                     _visible_project_list_query)

NOT_RUN_STATUS = "not run"
PASSED_STATUS = "passed"
FAILED_STATUS = "failed"
BLOCKED_STATUS = "blocked"
SKIPPED_STATUS = "skipped"
STATUS_KEYS = (NOT_RUN_STATUS, PASSED_STATUS, FAILED_STATUS,
               BLOCKED_STATUS, SKIPPED_STATUS)
WORKSPACE_RESULT_DEFINITION = (
    RESULT_DEFINITION_CURRENT +
    " The cross-project distribution combines the latest active build of "
    "every visible test plan in every visible project; plans without an "
    "active build contribute no execution units. In plans with platforms, "
    "one plan entry counts once per required platform.")
WORKSPACE_SCOPE_NOTE = (
    "Only projects visible to the signed-in user contribute. Private "
    "non-member projects and plans hidden by selected-plan access are "
    "excluded server-side before aggregation.")


def _zero_counts():
    return dict.fromkeys(STATUS_KEYS, 0)


def _percentages(counts, total):
    return {key: round(100 * counts[key] / total) if total else 0
            for key in STATUS_KEYS}


def _execution_activity_by_project(project_ids, plan_filter):
    """Execution-record count and newest record time per visible project."""
    if not project_ids:
        return {}
    rows = db.session.query(
        TMPlan.project_id,
        func.count(TMExecution.id),
        func.max(TMExecution.recorded_at)).join(
        TMExecution, TMExecution.plan_id == TMPlan.id).filter(
        TMPlan.project_id.in_(project_ids), plan_filter).group_by(
        TMPlan.project_id).all()
    return {project_id: {"count": count, "latest": latest}
            for project_id, count, latest in rows}


def _visible_plans(project_ids, plan_filter):
    if not project_ids:
        return []
    return TMPlan.query.filter(
        TMPlan.project_id.in_(project_ids), plan_filter).options(
        selectinload(TMPlan.entries), selectinload(TMPlan.builds),
        selectinload(TMPlan.platforms)).order_by(
        TMPlan.project_id.asc(), TMPlan.identifier.asc()).all()


def _result_scope_by_project(plans):
    """Latest-active-build result counts grouped by project."""
    grouped = {}
    for plan in plans:
        grouped.setdefault(plan.project_id, []).append(plan)
    counts_by_project = {}
    active_build_plans = {}
    for project_id, project_plans in grouped.items():
        counts = _zero_counts()
        with_active_build = 0
        for plan in project_plans:
            build = latest_active_build(plan)
            if build is None:
                continue
            with_active_build += 1
            plan_counts = result_counts_for_build(plan, build.id)
            for key in STATUS_KEYS:
                counts[key] += plan_counts.get(key, 0)
        counts_by_project[project_id] = counts
        active_build_plans[project_id] = with_active_build
    return grouped, counts_by_project, active_build_plans


def collect_workspace_overview(user, filter_values=None):
    """Build the complete cross-project overview inside the sight gate.

    The project predicate is SQL-side before any row is read. Plan access is
    likewise SQL-side, while result selection deliberately reuses the canonical
    current-in-build counter so precedence, platforms and detached entries match
    project-scoped reports exactly.
    """
    base_query = _visible_project_list_query(user)
    unfiltered_total = base_query.count()
    query, filters = _project_list_filter_state(base_query, filter_values)
    projects = query.order_by(
        TMProject.name.asc(), TMProject.id.asc()).all()
    project_ids = [project.id for project in projects]
    plan_filter = _visible_plan_filter(user, project_ids)
    case_counts = _count_by_project(TMTestCase, project_ids)
    requirement_counts = _count_by_project(TMRequirement, project_ids)
    active_plan_counts = _active_plan_count_by_project(
        project_ids, plan_filter)
    execution_activity = _execution_activity_by_project(
        project_ids, plan_filter)
    plans = _visible_plans(project_ids, plan_filter)
    plans_by_project, counts_by_project, active_build_plans = \
        _result_scope_by_project(plans)

    rows = []
    overall_counts = _zero_counts()
    totals = {
        "projects": len(projects),
        "cases": 0,
        "requirements": 0,
        "visible_plans": 0,
        "active_plans": 0,
        "execution_records": 0,
    }
    latest_execution_at = None
    for project in projects:
        counts = counts_by_project.get(project.id, _zero_counts())
        total_units = sum(counts.values())
        activity = execution_activity.get(
            project.id, {"count": 0, "latest": None})
        visible_plan_count = len(plans_by_project.get(project.id, []))
        active_plan_count = active_plan_counts.get(project.id, 0)
        row = {
            "project": project,
            "case_count": case_counts.get(project.id, 0),
            "requirement_count": requirement_counts.get(project.id, 0),
            "visible_plan_count": visible_plan_count,
            "active_plan_count": active_plan_count,
            "plans_with_active_build": active_build_plans.get(project.id, 0),
            "execution_record_count": activity["count"],
            "latest_execution_at": activity["latest"],
            "counts": counts,
            "total_units": total_units,
            "pcts": _percentages(counts, total_units),
        }
        rows.append(row)
        for key in STATUS_KEYS:
            overall_counts[key] += counts[key]
        totals["cases"] += row["case_count"]
        totals["requirements"] += row["requirement_count"]
        totals["visible_plans"] += visible_plan_count
        totals["active_plans"] += active_plan_count
        totals["execution_records"] += row["execution_record_count"]
        if activity["latest"] is not None and (
                latest_execution_at is None
                or activity["latest"] > latest_execution_at):
            latest_execution_at = activity["latest"]

    total_units = sum(overall_counts.values())
    return {
        "rows": rows,
        "filters": filters,
        "unfiltered_total": unfiltered_total,
        "totals": totals,
        "counts": overall_counts,
        "total_units": total_units,
        "pcts": _percentages(overall_counts, total_units),
        "latest_execution_at": latest_execution_at,
        "result_definition": WORKSPACE_RESULT_DEFINITION,
        "scope_note": WORKSPACE_SCOPE_NOTE,
    }


EXPORT_HEADERS = [
    "project code", "project name", "lifecycle", "visibility",
    "test cases", "requirements", "visible plans", "active plans",
    "execution records", "latest execution utc", "execution units",
    *STATUS_KEYS,
]
DOCUMENT_PROJECT_HEADERS = EXPORT_HEADERS[:10]
DOCUMENT_RESULT_HEADERS = [
    "project code", "project name", "execution units",
    *STATUS_KEYS,
]


def _export_row(row):
    project = row["project"]
    counts = row["counts"]
    return [
        project.code, project.name, project.status.label,
        ("Internal" if project.visibility.value == "internal" else "Private"),
        row["case_count"], row["requirement_count"],
        row["visible_plan_count"], row["active_plan_count"],
        row["execution_record_count"],
        usertz.utc_iso(row["latest_execution_at"]),
        row["total_units"],
    ] + [counts[key] for key in STATUS_KEYS]


def build_workspace_report_content(overview):
    """Document-builder payload for the project-independent overview."""
    rows = [_export_row(row) for row in overview["rows"]]
    project_document_rows = [row[:10] for row in rows]
    result_document_rows = [row[:2] + row[10:] for row in rows]
    totals = overview["totals"]
    summary_rows = [
        ["Projects", totals["projects"]],
        ["Test cases", totals["cases"]],
        ["Requirements", totals["requirements"]],
        ["Visible plans", totals["visible_plans"]],
        ["Active plans", totals["active_plans"]],
        ["Execution records", totals["execution_records"]],
        ["Current execution units", overview["total_units"]],
    ]
    for key in STATUS_KEYS:
        summary_rows.append([f"Current {key}", overview["counts"][key]])
    return {
        "title": "Cross-project Arktos Drumlin overview",
        "filename_stem": "drumlin-cross-project-overview",
        "toc": False,
        "generated_at": utcnow(),
        "metadata": [
            ("Workspace", "Arktos Drumlin"),
            ("Scope", overview["scope_note"]),
            ("Counting rule", overview["result_definition"]),
            ("Projects", str(totals["projects"])),
            ("Rows", str(len(rows))),
            ("Filters", json.dumps(overview.get("filters") or {},
                                  sort_keys=True, ensure_ascii=False)
             if any((overview.get("filters") or {}).values()) else "none"),
        ],
        "sections": [
            {"heading": "Portfolio totals", "level": 1,
             "anchor": "portfolio-totals", "paragraphs": [],
             "tables": [{"headers": ["metric", "value"],
                         "rows": summary_rows}]},
            {"heading": "Projects", "level": 1, "anchor": "projects",
             "paragraphs": [overview["scope_note"]],
             "tables": [{"headers": DOCUMENT_PROJECT_HEADERS,
                         "rows": project_document_rows}]},
            {"heading": "Current result distribution", "level": 1,
             "anchor": "result-distribution", "paragraphs": [
                 overview["result_definition"]],
             "tables": [{"headers": DOCUMENT_RESULT_HEADERS,
                         "rows": result_document_rows}]},
        ],
        "export_table": {"headers": EXPORT_HEADERS, "rows": rows},
        "estimated_rows": len(rows),
    }
