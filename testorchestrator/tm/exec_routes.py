"""Manual execution screen and result recording (spec §7.10)."""

import csv
import io
import re
from datetime import datetime, timezone
from urllib.parse import unquote

from flask import (Response, abort, flash, redirect, render_template,
                   request, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from ..models import User, record_audit
from . import tm_bp
from .exec_models import (TMExecution, TMExecutionStep, TMResultOrigin,
                          TMResultStatus, effective_execution,
                          executions_for, latest_overall_result,
                          latest_results_across_builds,
                          latest_results_before_build, previous_results,
                          within_grace)
from .models import (TMBuild, TMBuildState, TMCaseVersionKeyword,
                     TMInventoryItem, TMKeyword, TMPlanEntry, TMSuite,
                     TMTestCase, TMTestCaseVersion)
from .permissions import can, can_in_plan, role_in_project
from .plan_routes import _get_plan_or_404, plan_progress  # noqa: F401
from .relation_svc import (dependency_blocker_text, dependency_execution_rows,
                           unpassed_dependencies)
from .routes import _get_project_or_404
from .signatures import (SignatureAuthenticationError,
                         execution_content_hash, object_has_signature,
                         prepare_signature, result_signature_action, sign_object, signature_comment,
                         signatures_for_objects)
from .template_svc import default_content
from .version_adoption import (entry_adoption_state,
                               entry_result_needs_retest)

NOT_RUN_STATUS = "not run"
NO_SUITE_LABEL = "No suite"
TM_EXECUTE_VIEW_ENDPOINT = "tm.execute_view"
BULK_OUTCOME_SKIPPED = TMResultStatus.SKIPPED.value
BULK_OUTCOME_BLOCKED = TMResultStatus.BLOCKED.value
BULK_OUTCOME_RECORDED = "recorded"

STATUSES = [s.value for s in TMResultStatus]
RESULT_COUNT_ORDER = ["passed", "failed", "blocked", "skipped", NOT_RUN_STATUS]
STATUS_ICONS = {
    "passed": "✓",
    "failed": "✕",
    "blocked": "⊘",
    "skipped": "↷",
    "not run": "○",
}
FORMULA_PREFIXES = ("=", "+", "-", "@")


def _exec_ctx(project, plan, build, platform_id):
    entries = []
    for e in plan.entries:
        if e.detached:
            continue
        case = db.session.get(TMTestCase, e.case_id)
        eff = effective_execution(plan.id, e.case_id, build.id, platform_id)
        prio = None
        if project.opt_prioritization and case is not None:
            from .models import priority_of
            prio = priority_of(case, e)  # PRI-03: shown in execution
        pinned = db.session.get(TMTestCaseVersion, e.pinned_version_id)
        dependency_rows = dependency_execution_rows(
            plan, case, build.id, platform_id) if case is not None else []
        entries.append({
            "entry": e, "case": case, "priority": prio,
            "version": pinned,
            "effective": eff,
            "adoption": entry_adoption_state(e, project),
            "needs_retest": entry_result_needs_retest(e, eff, build),
            "dependencies": dependency_rows,
            "dependency_blockers": [row for row in dependency_rows
                                    if not row["passed"]],
            "history": executions_for(plan.id, e.case_id, build.id,
                                      platform_id)[:5],
        })
    return entries


def _selected_execution_build(plan):
    from .milestones import latest_active_build, ordered_builds
    builds = ordered_builds(plan)
    # BLD-02: inactive builds are hidden from execution pickers; a deep
    # link to one still works (it is appended to the selector).
    active_builds = [build for build in builds if build.active]
    latest = latest_active_build(plan)
    build_id = request.args.get("build") or (latest.id if latest else "")
    sel_builds = list(active_builds)
    if build_id and all(build.id != build_id for build in sel_builds):
        extra = db.session.get(TMBuild, build_id)
        if extra is not None and extra.plan_id == plan.id:
            sel_builds.append(extra)
    build = db.session.get(TMBuild, build_id) if build_id else None
    if build is not None and build.plan_id != plan.id:
        build = None
    return sel_builds, build


def _selected_execution_platform(plan):
    platforms = sorted(plan.platforms, key=lambda item: item.name)
    requested_platform = (request.args.get("platform") or "").strip()
    if not platforms:
        return platforms, None
    if requested_platform:
        if not any(platform.id == requested_platform for platform in platforms):
            abort(404)
        return platforms, requested_platform
    # EXE-01/PLAT-03: the platform selector is a real filter. A
    # platformed plan therefore defaults to its first platform
    # instead of accidentally querying the null-platform bucket.
    return platforms, platforms[0].id


def _select_build_and_platform(plan):
    sel_builds, build = _selected_execution_build(plan)
    platforms, platform_id = _selected_execution_platform(plan)
    return sel_builds, build, platforms, platform_id


def _suite_data(project_id):
    suites = TMSuite.query.filter_by(project_id=project_id).order_by(
        TMSuite.order, TMSuite.name).all()
    by_id = {s.id: s for s in suites}
    children = {}
    for suite in suites:
        children.setdefault(suite.parent_id, []).append(suite)

    paths = {}

    def path_for(suite_id):
        if suite_id in paths:
            return paths[suite_id]
        suite = by_id.get(suite_id)
        if suite is None:
            return NO_SUITE_LABEL
        parts = []
        seen = set()
        cursor = suite
        while cursor is not None and cursor.id not in seen:
            seen.add(cursor.id)
            parts.append(cursor.name)
            cursor = by_id.get(cursor.parent_id)
        value = " / ".join(reversed(parts))
        paths[suite_id] = value
        return value

    for suite in suites:
        path_for(suite.id)
    return suites, children, paths


def _status_counts(rows):
    counts = dict.fromkeys(RESULT_COUNT_ORDER, 0)
    for row in rows:
        status = row["effective"].status.value if row["effective"] else NOT_RUN_STATUS
        counts[status if status in counts else NOT_RUN_STATUS] += 1
    return counts


def _suite_execution_groups(_project, rows, count_rows, suite_data):
    """Group visible execution rows as a suite tree and attach per-suite
    current-build counters. Counter rows are supplied separately so user
    filters do not change the underlying current-build metrics."""
    _suites, children, paths = suite_data
    rows_by_suite = {}
    count_by_suite = {}
    for row in rows:
        suite_id = row["case"].suite_id if row["case"] else None
        rows_by_suite.setdefault(suite_id, []).append(row)
    for row in count_rows:
        suite_id = row["case"].suite_id if row["case"] else None
        count_by_suite.setdefault(suite_id, []).append(row)

    def build_info(suite, depth):
        child_infos = [build_info(child, depth + 1)
                       for child in children.get(suite.id, [])]
        metric_rows = list(count_by_suite.get(suite.id, []))
        for child in child_infos:
            metric_rows.extend(child["_metric_rows"])
        visible = bool(rows_by_suite.get(suite.id)) or any(
            child["visible"] for child in child_infos)
        return {
            "suite": suite, "label": suite.name,
            "path": paths.get(suite.id, suite.name), "depth": depth,
            "rows": rows_by_suite.get(suite.id, []),
            "counts": _status_counts(metric_rows),
            "visible": visible, "children": child_infos,
            "_metric_rows": metric_rows,
        }

    roots = [build_info(suite, 0) for suite in children.get(None, [])]
    out = []

    def emit(info):
        if info["visible"]:
            public = {key: value for key, value in info.items()
                      if key not in ("children", "_metric_rows")}
            out.append(public)
        for child in info["children"]:
            emit(child)

    for info in roots:
        emit(info)
    root_rows = rows_by_suite.get(None, [])
    if root_rows:
        out.append({
            "suite": None, "label": NO_SUITE_LABEL, "path": NO_SUITE_LABEL,
            "depth": 0, "rows": root_rows,
            "counts": _status_counts(count_by_suite.get(None, [])),
            "visible": True,
        })
    return out


def _keyword_version_map(project_id):
    rows = db.session.query(TMCaseVersionKeyword).join(
        TMKeyword, TMCaseVersionKeyword.keyword_id == TMKeyword.id).filter(
        TMKeyword.project_id == project_id).all()
    out = {}
    for row in rows:
        out.setdefault(row.version_id, set()).add(row.keyword_id)
    return out


def _execution_filter_values(args):
    keys = ("q", "identifier", "status", "latest_result", "assignee",
            "keyword", "priority", "importance", "suite", "inventory_item")
    return {key: (args.get(key) or "").strip() for key in keys}


def _filter_execution_text(rows, filters):
    filtered = rows
    q = filters["q"].lower()
    if q:
        filtered = [row for row in filtered if row["case"] is not None and q in (
            row["case"].identifier.lower() + " " +
            (row["version"].title.lower() if row["version"] else ""))]
    identifier = filters["identifier"].lower()
    if identifier:
        filtered = [row for row in filtered if row["case"] is not None
                    and identifier in row["case"].identifier.lower()]
    return filtered


def _filter_execution_status(rows, filters):
    status_f = filters["status"]
    if status_f == NOT_RUN_STATUS:
        return [row for row in rows if row["effective"] is None]
    if status_f:
        return [row for row in rows if row["effective"] is not None
                and row["effective"].status.value == status_f]
    return rows


def _filter_execution_latest(rows, filters):
    latest_f = filters["latest_result"]
    if latest_f == NOT_RUN_STATUS:
        return [row for row in rows if row.get("latest_any") is None]
    if latest_f:
        return [row for row in rows
                if row.get("latest_any") is not None
                and row["latest_any"].status.value == latest_f]
    return rows


def _filter_execution_assignee(project, rows, filters):
    assignee_f = filters["assignee"] if project.opt_assignments else ""
    if assignee_f == "unassigned":
        return [row for row in rows if row.get("assignment") is None]
    if assignee_f:
        return [row for row in rows
                if row.get("assignment") is not None
                and str(row["assignment"].user_id) == assignee_f]
    return rows


def _filter_execution_case_attributes(project, rows, filters, keyword_map):
    filtered = rows
    keyword_f = filters["keyword"]
    if keyword_f:
        filtered = [row for row in filtered if row["version"] is not None
                    and keyword_f in keyword_map.get(row["version"].id, set())]
    priority_f = filters["priority"]
    if priority_f and project.opt_prioritization:
        filtered = [row for row in filtered if row.get("priority") is not None
                    and row["priority"][1] == priority_f]
    importance_f = filters["importance"]
    if importance_f:
        filtered = [row for row in filtered if row["case"] is not None
                    and row["case"].importance.value == importance_f]
    return filtered


def _suite_filter_ids(suite_f, suite_children):
    suite_ids = {suite_f}
    stack = list(suite_children.get(suite_f, []))
    while stack:
        child = stack.pop()
        if child.id in suite_ids:
            continue
        suite_ids.add(child.id)
        stack.extend(suite_children.get(child.id, []))
    return suite_ids


def _filter_execution_suite(rows, filters, suite_children):
    suite_f = filters["suite"]
    if suite_f == "none":
        return [row for row in rows if row["case"] is not None
                and row["case"].suite_id is None]
    if not suite_f:
        return rows
    suite_ids = _suite_filter_ids(suite_f, suite_children)
    return [row for row in rows if row["case"] is not None
            and row["case"].suite_id in suite_ids]


def _filter_execution_inventory(project, rows, filters):
    inventory_f = filters["inventory_item"] if project.opt_inventory else ""
    if inventory_f == "none":
        return [row for row in rows if row["effective"] is not None
                and not row["effective"].inventory_item_id]
    if inventory_f:
        return [row for row in rows if row["effective"] is not None
                and row["effective"].inventory_item_id == inventory_f]
    return rows


def _apply_execution_filters(project, rows, args, keyword_map,
                             suite_children):
    """EXE-01 baseline plus delta D10 filters. All filters operate on the
    selected build/platform effective result unless their name says
    otherwise; earlier-build results never alter current-build metrics."""
    filters = _execution_filter_values(args)
    filtered = _filter_execution_text(list(rows), filters)
    filtered = _filter_execution_status(filtered, filters)
    filtered = _filter_execution_latest(filtered, filters)
    filtered = _filter_execution_assignee(project, filtered, filters)
    filtered = _filter_execution_case_attributes(
        project, filtered, filters, keyword_map)
    filtered = _filter_execution_suite(filtered, filters, suite_children)
    return _filter_execution_inventory(project, filtered, filters)


def _visible_next_entries(project, entries, build, platform_id):
    if not project.opt_tester_assigned_only:
        return entries
    from .permissions import role_in_project as _rip
    if _rip(current_user, project.id) != "tester":
        return entries
    from .assign_models import assignment_for
    visible = []
    for entry in entries:
        assignment = assignment_for(entry.id, build.id, platform_id)
        if assignment is not None and assignment.user_id == current_user.id:
            visible.append(entry)
    return visible


def _entry_sequence_after_current(ordered, current_case_id):
    if current_case_id in ordered:
        index = ordered.index(current_case_id)
        return ordered[index + 1:] + ordered[:index]
    return ordered


def _next_not_run_case_id(project, plan, build, platform_id, current_case_id):
    """Next ordered entry without an effective result in this run context.

    The search starts after the current case and wraps, so keyboard execution
    can move forward through the plan while still reaching earlier not-run
    cases at the end. ACC-32 visibility is part of the sequence — a restricted
    tester is never moved to an unassigned entry.
    """
    entries = [entry for entry in plan.entries if not entry.detached]
    entries = _visible_next_entries(project, entries, build, platform_id)
    ordered = [entry.case_id for entry in entries]
    if not ordered:
        return current_case_id
    sequence = _entry_sequence_after_current(ordered, current_case_id)
    for case_id in sequence:
        if effective_execution(plan.id, case_id, build.id, platform_id) is None:
            return case_id
    return current_case_id


def _enrich_execution_rows(entries, plan, build, platform_id, suite_paths):
    latest_map = latest_results_before_build(plan, build, platform_id)
    latest_any_map = latest_results_across_builds(plan, platform_id)
    from .assign_models import assignment_for
    for row in entries:
        row["latest_previous"] = latest_map.get(row["case"].id)
        row["latest_any"] = latest_any_map.get(row["case"].id)
        row["assignment"] = assignment_for(
            row["entry"].id, build.id, platform_id)
        row["assignee_user"] = db.session.get(
            User, row["assignment"].user_id) if row["assignment"] else None
        row["suite_path"] = suite_paths.get(
            row["case"].suite_id, NO_SUITE_LABEL) if row["case"] else NO_SUITE_LABEL


def _restrict_tester_execution_entries(project, entries):
    # ACC-32: with the project option on, Testers see only entries
    # assigned to them; other roles are unaffected
    if not project.opt_tester_assigned_only:
        return entries
    from .permissions import role_in_project as _rip
    if _rip(current_user, project.id) != "tester":
        return entries
    return [row for row in entries
            if row.get("assignment") is not None
            and row["assignment"].user_id == current_user.id]


def _selected_execution_row(filtered_entries):
    if not filtered_entries:
        return None
    requested_case = (request.args.get("case") or "").strip()
    if requested_case:
        selected = next((row for row in filtered_entries
                         if row["case"] is not None and
                         row["case"].id == requested_case), None)
        if selected is not None:
            return selected
    selected = next((row for row in filtered_entries
                     if row["effective"] is None), None)
    return selected if selected is not None else filtered_entries[0]


def _execution_filter_args():
    filter_args = {key: value for key, value in
                   request.args.to_dict(flat=True).items()
                   if key not in ("format", "print", "recorded") and value != ""}
    filter_args_base = dict(filter_args)
    filter_args_base.pop("case", None)
    return filter_args, filter_args_base


def _execution_case_url_factory(project, plan, build, platform_id,
                                filter_args_base):
    def execution_case_url(case_id):
        values = dict(filter_args_base)
        if build is not None:
            values["build"] = build.id
        if platform_id:
            values["platform"] = platform_id
        else:
            values.pop("platform", None)
        values["case"] = case_id
        return url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                       plan_id=plan.id, **values)
    return execution_case_url


def _next_not_run_for_selection(project, plan, build, platform_id,
                                selected_row):
    if build is None or selected_row is None or selected_row["case"] is None:
        return ""
    candidate_id = _next_not_run_case_id(
        project, plan, build, platform_id, selected_row["case"].id)
    if candidate_id != selected_row["case"].id:
        return candidate_id
    return ""


def _execution_inventory_filter_items(project):
    if not project.opt_inventory:
        return []
    return TMInventoryItem.query.filter_by(
        project_id=project.id, active=True).order_by(
        TMInventoryItem.name).all()


def _execution_rows_context(project, plan, build, platform_id,
                            suite_data, keyword_map):
    _suites, children, suite_paths = suite_data
    entries = _exec_ctx(project, plan, build, platform_id)
    prev = previous_results(plan, build)
    _enrich_execution_rows(entries, plan, build, platform_id, suite_paths)
    entries = _restrict_tester_execution_entries(project, entries)
    filtered_entries = _apply_execution_filters(
        project, entries, request.args, keyword_map, children)
    suite_groups = _suite_execution_groups(
        project, filtered_entries, entries, suite_data)
    return entries, filtered_entries, prev, suite_groups


def _execution_view_data(project, plan):
    sel_builds, build, platforms, platform_id = \
        _select_build_and_platform(plan)
    entries, filtered_entries, prev = [], [], {}
    overall_counts = _status_counts([])
    suite_groups = []
    suite_data = _suite_data(project.id)
    suites, _children, suite_paths = suite_data
    keyword_map = _keyword_version_map(project.id)
    if build is not None:
        entries, filtered_entries, prev, suite_groups = \
            _execution_rows_context(
                project, plan, build, platform_id, suite_data, keyword_map)
        overall_counts = _status_counts(entries)

    selected_row = _selected_execution_row(filtered_entries)
    filter_args, filter_args_base = _execution_filter_args()
    execution_case_url = _execution_case_url_factory(
        project, plan, build, platform_id, filter_args_base)
    return {
        "builds": sel_builds, "build": build, "platforms": platforms,
        "platform_id": platform_id, "entries": filtered_entries,
        "all_visible_entries": entries, "prev": prev,
        "overall_counts": overall_counts, "suite_groups": suite_groups,
        "suite_options": suites, "suite_paths": suite_paths,
        "keyword_options": TMKeyword.query.filter_by(project_id=project.id)
        .order_by(TMKeyword.name).all(),
        "inventory_filter_items": _execution_inventory_filter_items(project),
        "status_icons": STATUS_ICONS, "result_count_order": RESULT_COUNT_ORDER,
        "filter_args": filter_args, "selected_row": selected_row,
        "execution_case_url": execution_case_url,
        "next_not_run_id": _next_not_run_for_selection(
            project, plan, build, platform_id, selected_row),
    }


def _csv_cell(value):
    s = "" if value is None else str(value)
    if s.startswith(FORMULA_PREFIXES):
        s = "'" + s
    return s


def _export_time_values(dt):
    """Local/UTC/zone columns for user-facing timestamp exports."""
    if not dt:
        return ["", "", ""]
    from .. import usertz
    tz = usertz.request_tz()
    return [usertz.fmt_local(dt, tz), usertz.utc_iso(dt),
            usertz.zone_display_name(tz)]


def _platform_name(platforms, platform_id):
    for platform in platforms:
        if platform.id == platform_id:
            return platform.name
    return ""


def _signature_export_values(rows):
    rows = list(rows or [])
    if not rows:
        return ["", "", "", ""]
    signer_text = "; ".join(
        f"{row.signer_printed_name} ({row.signer_username})" for row in rows)
    meanings = "; ".join(row.meaning for row in rows)
    times = "; ".join(row.signed_at.isoformat() if row.signed_at else ""
                      for row in rows)
    hashes = "; ".join(row.content_hash for row in rows)
    return [meanings, signer_text, times, hashes]


def _execution_export_values(row, platforms, platform_id, signature_map=None):
    eff = row.get("effective")
    latest = row.get("latest_previous")
    priority = ""
    if row.get("priority"):
        priority = f"{row['priority'][1]} ({row['priority'][0]})"
    assignee = ""
    if row.get("assignee_user") is not None:
        assignee = row["assignee_user"].username
    return [
        row["case"].identifier if row["case"] else "",
        row["version"].title if row["version"] else "",
        row.get("suite_path", ""),
        eff.status.value if eff else NOT_RUN_STATUS,
        row["latest_any"].status.value if row.get("latest_any") else "",
        latest.status.value if latest else "",
        assignee,
        priority,
        eff.executor if eff else "",
        *_export_time_values(eff.executed_at if eff else None),
        _platform_name(platforms, platform_id),
        eff.inventory_item.name if eff and eff.inventory_item else "",
        eff.notes if eff else "",
        *_signature_export_values(
            (signature_map or {}).get(eff.id, []) if eff else []),
    ]


def _execution_list_csv(plan, entries, platforms, platform_id,
                        signature_map=None):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "identifier", "title", "suite", "current_result",
        "latest_result", "latest_earlier_result", "assignee", "priority", "executor",
        "executed_at_local", "executed_at_utc", "timezone",
        "platform", "inventory_item", "notes", "signature_meanings",
        "signature_signers", "signature_signed_at_utc", "signature_content_hashes"])
    for row in entries:
        writer.writerow([_csv_cell(value) for value in
                         _execution_export_values(row, platforms,
                                                  platform_id, signature_map)])
    return Response(
        buf.getvalue(), content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition":
                 f"attachment; filename={plan.identifier}-execution-list.csv"})


def _execution_inventory_items(project):
    if not project.opt_inventory:
        return []
    return TMInventoryItem.query.filter_by(
        project_id=project.id, active=True).order_by(
        TMInventoryItem.name).all()


def _execution_custom_field_context(project):
    # CF-01/03 (delta): execution-type custom fields — shown per the
    # visibility flag, editable in the run panel when flagged
    cf_exec, cf_exec_edit = [], []
    try:
        from .cf_routes import fields_for, parse_options
        for field in fields_for(project.id, "execution"):
            if not field.show_in_execution:
                continue
            row = {"field": field, "options": parse_options(field)}
            cf_exec.append(row)
            if field.editable_in_execution:
                cf_exec_edit.append(field)
    except ImportError:
        pass
    return cf_exec, cf_exec_edit


def _execution_attachment_context(project, entries):
    execution_ids = [h.id for row in entries for h in row.get("history", [])]
    execution_step_ids = [
        step.id for row in entries for h in row.get("history", [])
        for step in h.step_results]
    from .attachment_routes import attachment_map
    return (execution_ids,
            attachment_map(current_user, project, "execution", execution_ids),
            attachment_map(current_user, project, "execution_step",
                           execution_step_ids))


def _execution_issue_context(project, plan, execution_ids):
    issue_link_map = {}
    can_link_issues = False
    if not project.opt_issue_tracker:
        return issue_link_map, can_link_issues
    from .issue_models import (TMIssueLink,
                               active_connection_for_project)
    if execution_ids:
        for link in TMIssueLink.query.filter(
                TMIssueLink.execution_id.in_(execution_ids)).order_by(
                TMIssueLink.created_at.desc(), TMIssueLink.id.desc()).all():
            issue_link_map.setdefault(link.execution_id, []).append(link)
    can_link_issues = active_connection_for_project(project) is not None \
        and can_in_plan(current_user, project, plan, "issues.link") \
        and not project.is_readonly
    return issue_link_map, can_link_issues


def _execution_assignable_users(project, rows):
    from .assign_routes import _assignable_users
    assignable = list(_assignable_users(project))
    seen_assignees = {user.id for user in assignable}
    for row in rows:
        user = row.get("assignee_user")
        if user is not None and user.id not in seen_assignees:
            assignable.append(user)
            seen_assignees.add(user.id)
    assignable.sort(key=lambda user: user.username)
    return assignable


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/execute")
@login_required
def execute_view(project_id, plan_id):
    """EXE-01: the execution view — plan entries for the chosen build and
    platform with effective-status icons and a run panel per case."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    data = _execution_view_data(project, plan)
    build = data["build"]
    platform_id = data["platform_id"]
    entries = data["entries"]
    execution_ids = [h.id for row in entries for h in row.get("history", [])]
    execution_signature_map = signatures_for_objects(
        "execution", execution_ids)

    if request.args.get("format") == "csv" and build is not None:
        return _execution_list_csv(plan, entries, data["platforms"],
                                   platform_id, execution_signature_map)
    if (request.args.get("print") == "1"
            or request.args.get("format") == "html") and build is not None:
        return render_template(
            "tm/execute_print.html", project=project, plan=plan,
            generated_at=datetime.now(timezone.utc),
            execution_signature_map=execution_signature_map,
            args=request.args, **data)

    inventory_items = _execution_inventory_items(project)
    cf_exec, _cf_exec_edit = _execution_custom_field_context(project)
    execution_ids, execution_attachment_map, execution_step_attachment_map = \
        _execution_attachment_context(project, entries)
    issue_link_map, can_link_issues = _execution_issue_context(
        project, plan, execution_ids)
    current_return_to = request.full_path if request.query_string else request.path
    assignable = _execution_assignable_users(
        project, data["all_visible_entries"])
    selected_row = data.get("selected_row") or {}
    selected_case = selected_row.get("case")
    effective = selected_row.get("effective")
    from .extension_svc import render_extension_panels
    extension_panels = render_extension_panels(
        "execution", project,
        {"object_type": "execution", "project_id": project.id,
         "plan_id": plan.id,
         "case_id": selected_case.id if selected_case else "",
         "execution_id": effective.id if effective else "",
         "identifier": selected_case.identifier if selected_case else ""},
        current_user)
    return render_template(
        "tm/execute.html", project=project, plan=plan,
        include_tiptap=True,
        extension_panels=extension_panels,
        cf_exec=cf_exec, inventory_items=inventory_items,
        execution_attachment_map=execution_attachment_map,
        execution_step_attachment_map=execution_step_attachment_map,
        execution_signature_map=execution_signature_map,
        issue_link_map=issue_link_map,
        can_link_issues=can_link_issues,
        current_return_to=current_return_to,
        assignable=assignable,
        can_assign=project.opt_assignments
        and can(current_user, project, "assignments.manage")
        and not plan.is_readonly,
        statuses=STATUSES,
        can_execute=can(current_user, project, "execute")
        and not plan.is_readonly
        and build is not None and build.state == TMBuildState.OPEN,
        can_delete_results=can_in_plan(
            current_user, project, plan, "results.delete")
        and not project.is_readonly and not plan.is_readonly,
        can_override_dependencies=can_in_plan(
            current_user, project, plan, "dependencies.override")
        and not project.is_readonly and not plan.is_readonly,
        template_defaults={
            "execution_notes": default_content(
                current_user, project, "execution_notes")},
        args=request.args,
        **data)


def _validate_last_result_access(project, entry, build, platform_id):
    if not project.opt_tester_assigned_only \
            or role_in_project(current_user, project.id) != "tester":
        return
    from .assign_models import assignment_for
    assignment = assignment_for(entry.id, build.id, platform_id)
    if assignment is None or assignment.user_id != current_user.id:
        abort(404)


def _last_result_version(entry, execution):
    version = db.session.get(TMTestCaseVersion, entry.pinned_version_id)
    if execution is not None:
        version = db.session.get(TMTestCaseVersion,
                                 execution.case_version_id) or version
    return version


def _last_result_context_csv_values(case, version, suite_path, build,
                                    result_build, platform_name):
    return [
        case.identifier,
        version.title if version else "",
        suite_path,
        build.name,
        result_build.name if result_build else "",
        platform_name,
    ]


def _last_result_execution_csv_values(execution):
    if execution is None:
        return [NOT_RUN_STATUS, "", "", "", "", "", "", "", ""]
    executed_local, executed_utc, timezone_name = _export_time_values(
        execution.executed_at)
    duration = ""
    if execution.duration_seconds is not None:
        duration = execution.duration_seconds
    inventory_name = ""
    if execution.inventory_item:
        inventory_name = execution.inventory_item.name
    return [
        execution.status.value,
        execution.origin.label,
        execution.executor,
        executed_local,
        executed_utc,
        timezone_name,
        duration,
        inventory_name,
        execution.notes,
    ]


def _last_result_step_csv_values(step):
    return [
        step.position + 1,
        step.status.value if step.status else "",
        step.actual,
    ]


def _write_csv_row(writer, values):
    writer.writerow([_csv_cell(value) for value in values])


def _last_result_csv_response(case, version, suite_path, build, result_build,
                              platform_name, execution):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "identifier", "title", "suite", "context_build", "result_build",
        "platform", "result", "origin", "executor", "executed_at_local",
        "executed_at_utc", "timezone", "duration_seconds", "inventory_item", "notes",
        "signature_meanings", "signature_signers", "signature_signed_at_utc",
        "signature_content_hashes",
        "step_position", "step_status", "step_actual"])
    signature_values = _signature_export_values(
        signatures_for_objects("execution", [execution.id]).get(execution.id, [])
        if execution else [])
    execution_values = (
        _last_result_context_csv_values(
            case, version, suite_path, build, result_build, platform_name)
        + _last_result_execution_csv_values(execution) + signature_values)
    step_rows = list(execution.step_results) if execution else []
    if not step_rows:
        _write_csv_row(writer, execution_values + ["", "", ""])
    for step in step_rows:
        _write_csv_row(
            writer, execution_values + _last_result_step_csv_values(step))
    return Response(
        buf.getvalue(), content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition":
                 f"attachment; filename={case.identifier}-last-result.csv"})


@tm_bp.route(
    "/projects/<project_id>/plans/<plan_id>/execute/<case_id>/last-result")
@login_required
def case_last_result(project_id, plan_id, case_id):
    """EXE-32: print or export one case's latest cross-build result for
    the selected platform as HTML or CSV."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                        case_id=case_id).first()
    case = db.session.get(TMTestCase, case_id)
    if entry is None or entry.detached or case is None \
            or case.project_id != project.id:
        abort(404)
    _builds, build, platforms, platform_id = _select_build_and_platform(plan)
    if build is None:
        abort(404)
    output_format = request.args.get("format") or "html"
    if output_format not in ("html", "csv"):
        abort(400)
    _validate_last_result_access(project, entry, build, platform_id)
    execution = latest_overall_result(plan.id, case_id, platform_id)
    result_build = db.session.get(TMBuild, execution.build_id) \
        if execution else None
    version = _last_result_version(entry, execution)
    _suites, _children, suite_paths = _suite_data(project.id)
    platform_name = _platform_name(platforms, platform_id)
    suite_path = suite_paths.get(case.suite_id, NO_SUITE_LABEL)
    if output_format == "csv":
        return _last_result_csv_response(
            case, version, suite_path, build, result_build,
            platform_name, execution)
    step_result_map = (
        {step.position: step for step in execution.step_results}
        if execution else {})
    from .extension_svc import render_extension_panels
    extension_panels = render_extension_panels(
        "execution", project,
        {"object_type": "execution", "project_id": project.id,
         "plan_id": plan.id, "case_id": case.id,
         "execution_id": execution.id if execution else "",
         "identifier": case.identifier},
        current_user)
    return render_template(
        "tm/execution_case_result.html", project=project, plan=plan,
        extension_panels=extension_panels,
        case=case, version=version, entry=entry, build=build,
        platform_name=platform_name, suite_path=suite_path,
        execution=execution, result_build=result_build,
        execution_signatures=(signatures_for_objects("execution", [execution.id])
                              .get(execution.id, []) if execution else []),
        step_result_map=step_result_map,
        generated_at=datetime.now(timezone.utc), status_icons=STATUS_ICONS)


def _inventory_from_form(project):
    """Validate the optional INV-03 run-on reference.

    Returns (item, error). Blank means no reference; inactive, foreign or
    missing items are rejected rather than silently dropped.
    """
    raw = (request.form.get("inventory_item_id") or "").strip()
    if not raw:
        return None, None
    if not project.opt_inventory:
        return None, "Inventory is disabled for this project."
    item = db.session.get(TMInventoryItem, raw)
    if item is None or item.project_id != project.id:
        return None, "Choose an inventory item from this project."
    if not item.active:
        return None, "Inactive inventory items cannot be selected for new executions."
    return item, None


def _sign_execution_if_needed(user, project, execution, action, auth):
    if auth is None or execution is None:
        return None
    db.session.flush()
    return sign_object(
        user, auth, action=action, object_type="execution",
        object_id=execution.id, object_version=execution.sequence,
        object_identifier=f"execution #{execution.sequence}",
        content_hash=execution_content_hash(execution),
        project_id=project.id, comment=signature_comment(),
        content_reference=f"tm.execution/{execution.id}")


def _signature_auth_or_redirect(project, action, plan, build, platform_id,
                                case_id=None, object_type="test_plan",
                                object_id=None):
    try:
        return prepare_signature(
            current_user, project, action, object_type=object_type,
            object_id=object_id if object_id is not None else plan.id), None
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return None, _execute_redirect(project, plan, build, platform_id,
                                       case=case_id)


def _validate_recordable(project, plan, build):
    if plan.is_readonly:
        flash("The plan is read-only.", "error")
        return False
    if build is None or build.plan_id != plan.id:
        abort(404)
    if build.state != TMBuildState.OPEN:
        flash("Only Open builds accept new executions.", "error")
        return False
    if not can(current_user, project, "execute"):
        abort(403)
    return True


def _execution_duration_from_form():
    try:
        return int(request.form.get("duration") or 0) or None
    except ValueError:
        return None


def _execute_redirect(project, plan, build, platform_id, **extra):
    return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                            plan_id=plan.id, build=build.id,
                            platform=platform_id or "", **extra))


def _correctable_execution(latest, correct):
    return bool(correct and latest is not None
                and not object_has_signature("execution", latest.id)
                and latest.executor == current_user.username
                and latest.origin == TMResultOrigin.MANUAL
                and within_grace(latest))


def _correct_latest_execution(project, plan, build, platform_id,
                              case_id, latest, status, notes, duration,
                              dependency_comment="", signature_auth=None,
                              signature_action="result_recording"):
    # EXE-08/GX-AUD-03: in-place correction, atomically audited with old/new
    # values and a mandatory independent reason.
    from ..audit_foundation import write_audit_record
    reason = (request.form.get("reason") or "").strip()
    old = latest.status.value
    old_notes = latest.notes
    old_duration = latest.duration_seconds
    latest.status = TMResultStatus(status)
    latest.notes = notes
    latest.duration_seconds = duration
    latest.corrections += 1
    write_audit_record(
        current_user.username, "tm.execution.corrected",
        f"{plan.identifier}/{case_id[:8]}: {old} -> {status}",
        object_type="execution_result", object_id=latest.id,
        project_id=project.id, reason=reason,
        changes={"status": {"old": old, "new": status},
                 "notes": {"old": old_notes, "new": notes},
                 "duration_seconds": {"old": old_duration, "new": duration}},
        enforce_reason=True)
    _sign_execution_if_needed(current_user, project, latest,
                              signature_action, signature_auth)
    if dependency_comment:
        case = db.session.get(TMTestCase, case_id)
        if case is not None:
            _dependency_override_audit(plan, case, dependency_comment)
    db.session.commit()
    from .extension_svc import notify_after_result
    notify_after_result(latest, actor_username=current_user.username)
    flash(f"Result corrected ({old} → {status}).", "info")
    return _execute_redirect(project, plan, build, platform_id,
                             case=case_id, recorded=case_id)


def _warn_correction_window_if_needed(project, correct, latest):
    if correct and latest is not None and not within_grace(latest) \
            and role_in_project(current_user, project.id) not in \
            ("admin", "test_manager"):
        flash("The correction window has passed — a new execution record "
              "is created instead.", "info")


def _save_execution_custom_fields(project, execution):
    # CF-03 (delta): execution custom fields editable during execution
    try:
        from .cf_routes import fields_for, save_values
        cf_fields = [field for field in fields_for(project.id, "execution")
                     if field.editable_in_execution]
        if cf_fields:
            return save_values("execution", execution.id, cf_fields,
                               request.form)
    except ImportError:
        pass
    return None


def _uploaded_files(field_name):
    """Selected files for one multipart control, ignoring empty inputs."""
    return [upload for upload in request.files.getlist(field_name)
            if upload is not None and (upload.filename or "").strip()]


def _write_execution_steps(execution):
    # EXE-04: step-level results keyed by position. Actual-result Markdown or
    # evidence without a step status still creates the nullable-status row so
    # the user-supplied execution detail is never silently discarded.
    actuals = request.form.getlist("step_actual")
    for pos, status in enumerate(request.form.getlist("step_status")):
        actual = actuals[pos][:2000] if pos < len(actuals) else ""
        has_status = status in STATUSES
        if not has_status and not actual.strip() \
                and not _uploaded_files(f"step_files_{pos}"):
            continue
        db.session.add(TMExecutionStep(
            execution_id=execution.id, position=pos,
            status=TMResultStatus(status) if has_status else None,
            actual=actual))


def _display_filename(upload):
    return ((upload.filename or "").split("\\")[-1].split("/")[-1].strip()
            or "attachment")


def _save_evidence_files(project, object_type, object_id, obj, uploads,
                         label, *, commit=True):
    """Store run-panel files through the central attachment permission and
    validation gates.

    Returns ``(saved_count, user-facing errors, attachment rows)``. The
    attachment rows are needed by the same submission that created them so
    editor-inserted pending image references can be canonicalized to their
    permanent same-object ``attachment:<id>`` form.
    """
    if not uploads:
        return 0, [], []
    from .attachment_routes import (can_modify_attachment,
                                    save_attachment_upload)
    if not can_modify_attachment(current_user, project, object_type, obj):
        return 0, [
            f"{label}: attachment permission checks rejected the upload."], []
    saved = 0
    errors = []
    attachments = []
    for upload in uploads:
        filename = _display_filename(upload)
        attachment, error = save_attachment_upload(
            project, object_type, object_id, upload, commit=commit)
        if error:
            errors.append(f"{label} {filename}: {error}")
        else:
            saved += 1
            attachments.append(attachment)
    return saved, errors, attachments


def _pending_upload_alt_end(text, start):
    pos = start
    while pos < len(text):
        if text[pos] == "\\":
            pos += 2
            continue
        if text[pos] == "]":
            return pos
        pos += 1
    return None


def _pending_upload_target_end(text, start):
    end = start
    while end < len(text) and text[end] != ")" \
            and not text[end].isspace():
        end += 1
    if end == start or end >= len(text) or text[end] != ")":
        return None
    return end


def _parse_pending_upload_image(text, start):
    alt_start = start + 2
    alt_end = _pending_upload_alt_end(text, alt_start)
    target_marker = "](upload:"
    if alt_end is None or not text.startswith(target_marker, alt_end):
        return None
    target_start = alt_end + len(target_marker)
    target_end = _pending_upload_target_end(text, target_start)
    if target_end is None:
        return None
    return (text[alt_start:alt_end], text[target_start:target_end],
            target_end + 1)


def _image_attachments_by_filename(attachments):
    by_filename = {}
    for attachment in attachments:
        if attachment.is_image:
            by_filename.setdefault(attachment.filename, attachment)
    return by_filename


def _canonicalize_pending_upload_images(text, attachments):
    """Resolve editor-created ``upload:<filename>`` image references.

    Execution-step rows do not exist before the result form is submitted, so
    the browser editor cannot know a permanent attachment id while the user is
    writing. It therefore inserts a same-submission pending reference when the
    image picker adds a file to the step-evidence input. Only files that were
    successfully validated and attached to that exact execution step are
    substituted; unresolved references remain inert under the normal renderer
    instead of becoming a path, URL or cross-object image.
    """
    if not text or "upload:" not in text or not attachments:
        return text
    by_filename = _image_attachments_by_filename(attachments)

    parts = []
    cursor = 0
    pos = 0
    while True:
        start = text.find("![", pos)
        if start < 0:
            break
        parsed = _parse_pending_upload_image(text, start)
        if parsed is None:
            pos = start + 2
            continue
        alt, encoded_filename, end = parsed
        attachment = by_filename.get(unquote(encoded_filename))
        if attachment is None:
            pos = end
            continue
        parts.append(text[cursor:start])
        parts.append(f"![{alt}](attachment:{attachment.id})")
        cursor = end
        pos = end
    if cursor == 0:
        return text
    parts.append(text[cursor:])
    return "".join(parts)


def _store_run_panel_evidence(project, execution, *, commit=True):
    """Attach multipart files submitted with a result to its new immutable
    execution and nullable-status step rows.

    Evidence is additive and optional: an invalid file is reported by
    filename and can be retried from the evidence panel. Valid evidence rows
    share the result transaction so editor-inserted image references are
    canonical before any required signature hash is bound.
    """
    total = 0
    errors = []
    saved, new_errors, execution_attachments = _save_evidence_files(
        project, "execution", execution.id, execution,
        _uploaded_files("execution_files"), "Execution evidence",
        commit=commit)
    total += saved
    errors.extend(new_errors)
    stored_attachments = list(execution_attachments)
    step_positions = set()
    for field_name in request.files:
        match = re.fullmatch(r"step_files_(\d+)", field_name)
        if match and _uploaded_files(field_name):
            step_positions.add(int(match.group(1)))
    step_rows = {row.position: row for row in execution.step_results}
    image_references_changed = False
    for position in sorted(step_positions):
        step = step_rows.get(position)
        label = f"Step {position + 1} evidence"
        if step is None:
            errors.append(
                f"{label}: the target result has no recorded step row; "
                "the file was not attached. Save without correction or "
                "upload evidence after recording the step.")
            continue
        saved, new_errors, step_attachments = _save_evidence_files(
            project, "execution_step", step.id, step,
            _uploaded_files(f"step_files_{position}"), label,
            commit=commit)
        total += saved
        errors.extend(new_errors)
        stored_attachments.extend(step_attachments)
        canonical_actual = _canonicalize_pending_upload_images(
            step.actual, step_attachments)
        if canonical_actual != step.actual:
            step.actual = canonical_actual
            image_references_changed = True
    if image_references_changed and commit:
        db.session.commit()
    if total:
        noun = "file" if total == 1 else "files"
        flash(f"{total} evidence {noun} attached.", "info")
    for error in errors:
        flash(error, "error")
    return stored_attachments


def _discard_uncommitted_evidence_files(attachments):
    """Best-effort object cleanup when the shared DB transaction rolls back.

    Object storage cannot participate in a database transaction. The normal
    success path keeps every uploaded object; this cleanup only covers the
    failure path so a refused signed action does not leave user-visible bytes
    behind even though the database rows were rolled back.
    """
    if not attachments:
        return
    from .attachment_models import delete_stored_file
    for attachment in attachments:
        try:
            delete_stored_file(attachment)
        except Exception:
            pass


def _new_manual_execution(project, plan, build, entry, case_id, platform_id,
                          inventory_item, status, duration, notes):
    execution = TMExecution(
        plan_id=plan.id, case_id=case_id, build_id=build.id,
        platform_id=platform_id, case_version_id=entry.pinned_version_id,
        inventory_item_id=inventory_item.id if inventory_item else None,
        status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
        executor=current_user.username, duration_seconds=duration,
        notes=notes)
    db.session.add(execution)
    db.session.flush()
    error = _save_execution_custom_fields(project, execution)
    if error:
        db.session.rollback()
        flash(error, "error")
        return None
    _write_execution_steps(execution)
    return execution


def _dependency_enforcement_state(project, plan, build, entry, platform_id):
    """Return direct unpassed REL-06 blockers for one execution unit."""
    if not project.opt_enforce_dependencies or entry is None:
        return []
    case = db.session.get(TMTestCase, entry.case_id)
    if case is None:
        return []
    return unpassed_dependencies(plan, case, build.id, platform_id)


def _dependency_override_request(project, plan, form):
    """Validate the audited REL-06 override control.

    Returns ``(approved, comment)``. An unchecked or uncommented control is
    never an approval, even for an Admin/Test Manager.
    """
    if form.get("dependency_override") != "1":
        return False, ""
    comment = (form.get("dependency_override_comment") or "").strip()
    if len(comment) < 10:
        return False, ""
    return can_in_plan(
        current_user, project, plan, "dependencies.override"), comment


def _dependency_override_audit(plan, case, comment):
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.execution.dependency_override",
        f"{plan.identifier}: {case.identifier}; {comment}",
        actor_user=current_user, object_type="test_case", object_id=case.id,
        project_id=plan.project_id, reason=comment, enforce_reason=True)


def _finish_result_recording(project, plan, build, platform_id, case_id,
                             execution, status, dependency_comment,
                             signature_auth=None, corrected_from=None,
                             correction_reason="",
                             signature_action="result_recording"):
    if execution is None:
        return _execute_redirect(project, plan, build, platform_id)
    from ..audit_foundation import write_audit_record
    if corrected_from is not None:
        write_audit_record(
            current_user.username, "tm.execution.corrected",
            f"{plan.identifier}/{case_id[:8]}: correction supersedes "
            f"execution #{corrected_from.sequence} with {status}",
            actor_user=current_user,
            object_type="execution_result", object_id=execution.id,
            project_id=project.id, reason=correction_reason,
            changes={"status": {"old": corrected_from.status.value,
                                "new": status},
                     "superseded_execution": {
                         "old": corrected_from.id, "new": execution.id}},
            enforce_reason=True)
    else:
        write_audit_record(
            current_user.username, "tm.execution.recorded",
            f"{plan.identifier}: {status}", actor_user=current_user,
            object_type="execution_result", object_id=execution.id,
            project_id=project.id,
            changes={"status": {"old": "", "new": status}})
    _sign_execution_if_needed(
        current_user, project, execution, signature_action, signature_auth)
    if dependency_comment:
        case = db.session.get(TMTestCase, case_id)
        if case is not None:
            _dependency_override_audit(plan, case, dependency_comment)
    db.session.commit()
    from .extension_svc import notify_after_result
    notify_after_result(execution, actor_username=current_user.username)
    flash(f"Result recorded: {status}.", "info")
    selected_case_id = case_id
    if request.form.get("next_not_run") == "1":
        selected_case_id = _next_not_run_case_id(
            project, plan, build, platform_id, case_id)
    return _execute_redirect(project, plan, build, platform_id,
                             case=selected_case_id, recorded=case_id)


def _record_request_context(project, plan, case_id):
    build = db.session.get(TMBuild, request.form.get("build_id"))
    if not _validate_recordable(project, plan, build):
        return None, redirect(url_for(
            TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id, plan_id=plan.id))
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                        case_id=case_id).first()
    if entry is None or entry.detached:
        abort(404)
    status = request.form.get("status")
    if status not in STATUSES:
        abort(400)
    platform_id = request.form.get("platform_id") or None
    inventory_item, inventory_error = _inventory_from_form(project)
    if inventory_error:
        flash(inventory_error, "error")
        return None, _execute_redirect(project, plan, build, platform_id)
    return (build, entry, status, platform_id, inventory_item), None


def _dependency_override_or_response(project, plan, build, entry,
                                     platform_id, case_id):
    blockers = _dependency_enforcement_state(
        project, plan, build, entry, platform_id)
    override_approved, override_comment = _dependency_override_request(
        project, plan, request.form)
    if blockers and not override_approved:
        flash("Dependencies are enforced for this project; result recording "
              "is blocked because " + dependency_blocker_text(blockers) +
              ". An Admin or Test Manager may override with a mandatory comment.",
              "error")
        return "", _execute_redirect(project, plan, build, platform_id,
                                     case=case_id)
    if blockers and override_approved:
        return override_comment, None
    return "", None


def _correction_reason_or_response(project, plan, build, platform_id, case_id,
                                   correction_requested):
    if not correction_requested:
        return "", None
    from ..audit_foundation import AuditReasonRequired, require_valid_reason
    try:
        return require_valid_reason(
            "result.corrected", request.form.get("reason")), None
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return "", _execute_redirect(project, plan, build, platform_id,
                                     case=case_id)


def _corrected_execution_response(project, plan, build, platform_id,
                                  case_id, latest, correct, status, notes,
                                  duration, dependency_comment,
                                  signature_auth, signature_action):
    if not _correctable_execution(latest, correct):
        return None
    stored_attachments = _store_run_panel_evidence(
        project, latest, commit=False)
    try:
        return _correct_latest_execution(
            project, plan, build, platform_id, case_id, latest,
            status, notes, duration, dependency_comment,
            signature_auth=signature_auth,
            signature_action=signature_action)
    except Exception:
        _discard_uncommitted_evidence_files(stored_attachments)
        raise


@tm_bp.route(
    "/projects/<project_id>/plans/<plan_id>/execute/<case_id>/record",
    methods=["POST"])
@login_required
def record_result(project_id, plan_id, case_id):
    """EXE-05/07: record a result — always a new row unless it corrects
    the executor's own latest record inside the grace window (EXE-08)."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    context, response = _record_request_context(project, plan, case_id)
    if response is not None:
        return response
    build, entry, status, platform_id, inventory_item = context
    notes = (request.form.get("notes") or "").strip()
    duration = _execution_duration_from_form()
    correct = request.form.get("correct") == "1"
    latest = effective_execution(plan.id, case_id, build.id, platform_id)
    dependency_comment, response = _dependency_override_or_response(
        project, plan, build, entry, platform_id, case_id)
    if response is not None:
        return response
    correction_requested = bool(correct and latest is not None)
    correction_reason, response = _correction_reason_or_response(
        project, plan, build, platform_id, case_id, correction_requested)
    if response is not None:
        return response
    signature_action = result_signature_action(project, correction_requested)
    signature_auth, response = _signature_auth_or_redirect(
        project, signature_action, plan, build, platform_id, case_id=case_id,
        object_type="execution" if correction_requested else "test_plan",
        object_id=latest.id if correction_requested and latest is not None else plan.id)
    if response is not None:
        return response
    response = _corrected_execution_response(
        project, plan, build, platform_id, case_id, latest, correct,
        status, notes, duration, dependency_comment, signature_auth,
        signature_action)
    if response is not None:
        return response
    _warn_correction_window_if_needed(project, correct, latest)
    execution = _new_manual_execution(
        project, plan, build, entry, case_id, platform_id,
        inventory_item, status, duration, notes)
    stored_attachments = []
    if execution is not None:
        stored_attachments = _store_run_panel_evidence(
            project, execution, commit=False)
    try:
        return _finish_result_recording(
            project, plan, build, platform_id, case_id, execution, status,
            dependency_comment, signature_auth=signature_auth,
            corrected_from=latest if correction_requested else None,
            correction_reason=correction_reason,
            signature_action=signature_action)
    except Exception:
        _discard_uncommitted_evidence_files(stored_attachments)
        raise


@tm_bp.route(
    "/projects/<project_id>/plans/<plan_id>/executions/<execution_id>/delete",
    methods=["POST"])
@login_required
def delete_result(project_id, plan_id, execution_id):
    """RES-05: administrator-only result deletion with audited before state.

    Figures are computed from the immutable execution table on every read,
    so deleting the row recalculates every plan, dashboard, report, export
    and API figure without a separate denormalised cache invalidation step.
    """
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    row = db.session.get(TMExecution, execution_id)
    if row is None or row.plan_id != plan.id:
        abort(404)
    if project.is_readonly or plan.is_readonly:
        flash("Closed or archived objects are read-only.", "error")
        return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                                plan_id=plan.id, build=row.build_id,
                                platform=row.platform_id or ""))
    if not can_in_plan(current_user, project, plan, "results.delete"):
        abort(403)
    if object_has_signature("execution", row.id):
        flash("Signed test results are immutable and cannot be deleted. "
              "Record a correction instead; the original result and its "
              "signature remain visible.", "error")
        return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                                plan_id=plan.id, build=row.build_id,
                                platform=row.platform_id or ""))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                     write_audit_record)
    try:
        reason = require_valid_reason("result.deleted", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                                plan_id=plan.id, build=row.build_id,
                                platform=row.platform_id or ""))
    before = (f"{row.status.value} case {row.case_id[:8]}, "
              f"build {row.build_id[:8]}, sequence {row.sequence}")
    build_id = row.build_id
    platform_id = row.platform_id or ""
    before_state = {"status": row.status.value, "case_id": row.case_id,
                    "build_id": row.build_id, "sequence": row.sequence,
                    "executor": row.executor, "notes": row.notes}
    from .issue_models import TMIssueLink
    TMIssueLink.query.filter_by(execution_id=row.id).delete(
        synchronize_session=False)
    for step in row.step_results[:]:
        db.session.delete(step)
    db.session.delete(row)
    write_audit_record(
        current_user.username, "tm.execution.deleted",
        f"{plan.identifier}: {before} -> deleted",
        object_type="execution_result", object_id=execution_id,
        project_id=project.id, reason=reason,
        changes={"result": {"old": before_state, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash("Result deleted. All result figures now exclude it.", "info")
    return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                            plan_id=plan.id, build=build_id,
                            platform=platform_id))


def _bulk_case_execution_outcome(project, plan, build, case_id, platform_id,
                                 inventory_item, status, notes,
                                 override_approved):
    entry = TMPlanEntry.query.filter_by(plan_id=plan.id,
                                        case_id=case_id).first()
    if entry is None or entry.detached:
        return BULK_OUTCOME_SKIPPED, None, None
    blockers = _dependency_enforcement_state(
        project, plan, build, entry, platform_id)
    if blockers and not override_approved:
        detail = None
        blocked_case = db.session.get(TMTestCase, case_id)
        if blocked_case is not None:
            detail = (f"{blocked_case.identifier}: "
                      f"{dependency_blocker_text(blockers)}")
        return BULK_OUTCOME_BLOCKED, detail, None
    override_identifier = ""
    if blockers:
        override_case = db.session.get(TMTestCase, case_id)
        if override_case is not None:
            override_identifier = override_case.identifier
    execution = TMExecution(
        plan_id=plan.id, case_id=case_id, build_id=build.id,
        platform_id=platform_id,
        case_version_id=entry.pinned_version_id,
        inventory_item_id=inventory_item.id if inventory_item else None,
        status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
        executor=current_user.username, notes=notes)
    db.session.add(execution)
    return BULK_OUTCOME_RECORDED, override_identifier, execution


def _record_bulk_executions(project, plan, build, case_ids, platform_id,
                            inventory_item, status, notes,
                            override_approved):
    count = blocked_count = 0
    blocked_details = []
    override_cases = []
    executions = []
    for case_id in case_ids:
        outcome, detail, execution = _bulk_case_execution_outcome(
            project, plan, build, case_id, platform_id, inventory_item,
            status, notes, override_approved)
        if outcome == BULK_OUTCOME_BLOCKED:
            blocked_count += 1
            if detail is not None:
                blocked_details.append(detail)
        elif outcome == BULK_OUTCOME_RECORDED:
            if detail:
                override_cases.append(detail)
            if execution is not None:
                executions.append(execution)
            count += 1
    return count, blocked_count, blocked_details, override_cases, executions


def _write_bulk_result_audit(plan, status, count, override_cases,
                             override_comment):
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.execution.bulk",
        f"{plan.identifier}: {count}x {status}", actor_user=current_user,
        object_type="test_plan", object_id=plan.id, project_id=plan.project_id,
        outcome="success" if count else "denied",
        changes={"status": {"old": "", "new": status},
                 "recorded_count": {"old": 0, "new": count}})
    for identifier in override_cases:
        write_audit_record(
            current_user.username, "tm.execution.dependency_override",
            f"{plan.identifier}: {identifier}; {override_comment}",
            actor_user=current_user, object_type="test_plan", object_id=plan.id,
            project_id=plan.project_id, reason=override_comment,
            enforce_reason=True)


def _flash_bulk_result(count, blocked_count, blocked_details):
    if not blocked_count:
        flash(f"Bulk result recorded for {count} cases.", "info")
        return
    detail = ""
    if blocked_details:
        detail = " (" + "; ".join(blocked_details[:4]) + ")"
    flash(f"Bulk result recorded for {count} cases; "
          f"{blocked_count} cases were blocked by enforced "
          "dependencies" + detail + ".", "warning")


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/execute/bulk",
             methods=["POST"])
@login_required
def bulk_record(project_id, plan_id):
    """EXE-06: same result for several selected cases, mandatory note,
    one execution record per case."""
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    build = db.session.get(TMBuild, request.form.get("build_id"))
    if not _validate_recordable(project, plan, build):
        return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                                plan_id=plan.id))
    status = request.form.get("status")
    notes = (request.form.get("notes") or "").strip()
    if status not in STATUSES:
        abort(400)
    if not notes:
        flash("Bulk execution requires a note.", "error")
        return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                                plan_id=plan.id, build=build.id))
    platform_id = request.form.get("platform_id") or None
    inventory_item, inventory_error = _inventory_from_form(project)
    if inventory_error:
        flash(inventory_error, "error")
        return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                                plan_id=plan.id, build=build.id,
                                platform=platform_id or ""))
    override_approved, override_comment = _dependency_override_request(
        project, plan, request.form)
    signature_auth, response = _signature_auth_or_redirect(
        project, "result_recording", plan, build, platform_id)
    if response is not None:
        return response
    count, blocked_count, blocked_details, override_cases, executions = (
        _record_bulk_executions(
            project, plan, build, request.form.getlist("case_ids"),
            platform_id, inventory_item, status, notes, override_approved))
    db.session.flush()
    for execution in executions:
        _sign_execution_if_needed(current_user, project, execution,
                                  "result_recording", signature_auth)
    _write_bulk_result_audit(plan, status, count, override_cases,
                             override_comment)
    db.session.commit()
    from .extension_svc import notify_after_result
    for execution in executions:
        notify_after_result(execution, actor_username=current_user.username)
    _flash_bulk_result(count, blocked_count, blocked_details)
    return redirect(url_for(TM_EXECUTE_VIEW_ENDPOINT, project_id=project.id,
                            plan_id=plan.id, build=build.id,
                            platform=platform_id or ""))
