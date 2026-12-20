"""Copy wizard, pull entry point and copy-report routes (delta D1)."""

import csv
import hashlib
import html
import io
import json

from flask import (Response, abort, flash, redirect, render_template,
                   request, session, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from ..logs import emit as emit_operational
from ..models import record_audit
from . import tm_bp
from .copy_engine import (CopyExecutionError, build_spec_copy_plan,
                          execute_spec_copy, normalize_options)
from .copy_jobs import queue_copy_job, should_run_background, write_cancellation_marker
from .copy_models import TMCopyRun
from .copy_progress import read_copy_progress
from .keyword_svc import keyword_ids_of_version
from .models import (TMKeyword, TMMainStatus, TMPlan, TMProject,
                     TMProjectStatus, TMRequirementGroup,
                     TMRequirementKeyword, TMRequirementSpecification,
                     TMRequirementStatus, TMSuite, TMTestCase,
                     plan_visible_to, tm_set_setting, tm_setting, utcnow)
from .permissions import can, can_view_project
from .plan_copy import (build_plan_copy_plan, default_plan_options,
                        execute_plan_copy)
from .req_routes import _tree as _requirement_tree
from .requirement_copy import (build_requirement_copy_plan,
                               execute_requirement_copy)
from .routes import _get_project_or_404
from .spec_routes import _suite_tree

SPEC_EDIT_PERMISSION = "spec.edit"
PROJECT_EDIT_PERMISSION = "project.edit"
COPY_WIZARD_TEMPLATE = "tm/copy_wizard.html"
COPY_SPEC_WIZARD_ENDPOINT = "tm.copy_spec_wizard"
COPY_QUEUED_MESSAGE_PREFIX = "Copy is above the background threshold and was queued; the "
COPY_QUEUED_MESSAGE = COPY_QUEUED_MESSAGE_PREFIX + "report page shows worker progress and cancellation."
COPY_REPORT_ENDPOINT = "tm.copy_report"
COPY_KIND_LABELS = {
    "specification": "Test cases",
    "requirements": "Requirements",
    "plans": "Test plans",
}
REQUIREMENTS_MANAGE_PERMISSION = "requirements.manage"
COPY_REQ_WIZARD_TEMPLATE = "tm/copy_req_wizard.html"
COPY_REQ_WIZARD_ENDPOINT = "tm.copy_req_wizard"
PLANS_EDIT_PERMISSION = "plans.edit"
COPY_PLAN_WIZARD_TEMPLATE = "tm/copy_plan_wizard.html"
COPY_PLAN_WIZARD_ENDPOINT = "tm.copy_plan_wizard"
COPY_SETTINGS_ENDPOINT = "tm.copy_settings"
COPY_BACKGROUND_THRESHOLD_SETTING = "copy.background_threshold"
COPY_MAX_OBJECTS_SETTING = "copy.max_objects"
COPY_DEFAULT_NAME_CONFLICT_SETTING = "copy.default_name_conflict"
COPY_DEFAULT_RESET_STATUS_SETTING = "copy.default_reset_status"
TM_COPY_DOMAIN = "tm.copy"

_PREVIEW_SESSION_KEY = "tm_copy_spec_preview"
_REQ_PREVIEW_SESSION_KEY = "tm_copy_req_preview"
_PLAN_PREVIEW_SESSION_KEY = "tm_copy_plan_preview"


def _target_projects(capability: str):
    rows = TMProject.query.filter_by(status=TMProjectStatus.ACTIVE).order_by(
        TMProject.name).all()
    return [row for row in rows if can(current_user, row, capability)]


def _target_or_redirect(target_id, source_project, capability: str):
    target = db.session.get(TMProject, target_id) if target_id else source_project
    if target is None or not can_view_project(current_user, target):
        abort(404)
    if target.status != TMProjectStatus.ACTIVE:
        flash("The target project must be Active.", "error")
        return None
    if not can(current_user, target, capability):
        abort(403)
    return target


def _raw_options_from_form(form) -> dict:
    keys = (
        "target_project_id", "target_suite_id", "include_cases",
        "status_filter", "keyword_filter", "wrapper_suite", "keep_origin",
        "version_mode", "status_mode", "keep_original_author",
        "copy_attachments", "keyword_missing", "enable_custom_fields",
        "already_copied", "name_conflict", "invalid_policy",
        "match_links_by_title", "copy_automation_links", "copy_templates",
    )
    return {key: (form.get(key) or "") for key in keys}


def _default_options(target_project_id="", target_suite_id="") -> dict:
    return {
        "target_project_id": target_project_id,
        "target_suite_id": target_suite_id, "include_cases": "1",
        "status_filter": "", "keyword_filter": "", "wrapper_suite": "0",
        "keep_origin": "1", "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse",
        "name_conflict": normalize_options({}, True).name_conflict,
        "invalid_policy": "atomic", "match_links_by_title": "0",
        "copy_automation_links": "0", "copy_templates": "0",
    }


def _fingerprint(project, user, suite_ids, case_ids, raw_options) -> str:
    normalized = normalize_options(
        raw_options, project.id == (raw_options.get("target_project_id") or project.id)).as_dict()
    payload = {
        "project_id": project.id, "user_id": user.id,
        "suite_ids": list(suite_ids), "case_ids": list(case_ids),
        "options": normalized,
    }
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _copy_case_matches(case, filter_status, filter_keyword, filter_text):
    if filter_status and case.status.value != filter_status:
        return False
    version = case.version_row()
    if filter_keyword:
        linked = keyword_ids_of_version(version) if version is not None else set()
        if filter_keyword not in linked:
            return False
    if filter_text:
        haystack = " ".join([
            case.identifier,
            version.title if version else "",
            version.summary if version else "",
        ]).lower()
        if filter_text not in haystack:
            return False
    return True


def _copy_suite_ancestor_ids(tree, cases, filter_text):
    suites = {row["suite"].id: row["suite"] for row in tree}
    keep_suite_ids = set()

    def add_with_ancestors(suite_id):
        current = suites.get(suite_id)
        while current is not None and current.id not in keep_suite_ids:
            keep_suite_ids.add(current.id)
            current = suites.get(current.parent_id)

    for case in cases:
        if case.suite_id:
            add_with_ancestors(case.suite_id)
    if filter_text:
        for suite in suites.values():
            if filter_text in suite.name.lower():
                add_with_ancestors(suite.id)
    return keep_suite_ids


def _filtered_copy_case_selection(tree, root_cases, cases, browser_filters):
    filter_status = (browser_filters.get("status") or "").strip()
    filter_keyword = (browser_filters.get("keyword") or "").strip()
    filter_text = (browser_filters.get("text") or "").strip().lower()
    filtering = bool(filter_status or filter_keyword or filter_text)
    if not filtering:
        return tree, root_cases, cases, filter_status, filter_keyword, \
            browser_filters.get("text", "")

    def case_matches(case):
        return _copy_case_matches(
            case, filter_status, filter_keyword, filter_text)

    cases = [case for case in cases if case_matches(case)]
    root_cases = [case for case in root_cases if case_matches(case)]
    keep_suite_ids = _copy_suite_ancestor_ids(tree, cases, filter_text)
    tree = [row for row in tree if row["suite"].id in keep_suite_ids]
    return tree, root_cases, cases, filter_status, filter_keyword, \
        browser_filters.get("text", "")


def _selection_context(project, selected_suites=(), selected_cases=(),
                       browser_filters=None):
    tree, root_cases, cases = _suite_tree(project.id)
    tree, root_cases, cases, filter_status, filter_keyword, filter_text = \
        _filtered_copy_case_selection(
            tree, root_cases, cases, browser_filters or {})
    return {
        "tree": tree,
        "cases": sorted(cases, key=lambda c: c.identifier),
        "root_cases": root_cases,
        "selected_suite_ids": list(selected_suites),
        "selected_case_ids": list(selected_cases),
        "statuses": list(TMMainStatus),
        "keywords": TMKeyword.query.filter_by(project_id=project.id)
        .order_by(TMKeyword.name).all(),
        "filter_status": filter_status,
        "filter_keyword": filter_keyword,
        "filter_text": filter_text,
    }


def _target_spec_context(target_project):
    target_tree, _root_cases, _cases = _suite_tree(target_project.id)
    return {
        "target_project": target_project,
        "target_tree": target_tree,
        "target_projects": _target_projects(SPEC_EDIT_PERMISSION),
        "may_enable_dependencies": can(current_user, target_project,
                                       PROJECT_EDIT_PERMISSION),
    }


def _merged_options(defaults, form):
    merged = dict(defaults)
    for key, value in _raw_options_from_form(form).items():
        if key in form:
            merged[key] = value
    return merged


def _copy_spec_get(project):
    suite_ids = request.args.getlist("suite_ids")
    case_ids = request.args.getlist("case_ids")
    if request.args.get("suite_id"):
        suite_ids.append(request.args["suite_id"])
    if request.args.get("case_id"):
        case_ids.append(request.args["case_id"])
    browser_filters = {
        "status": request.args.get("filter_status") or "",
        "keyword": request.args.get("filter_keyword") or "",
        "text": request.args.get("filter_text") or "",
    }
    ctx = _selection_context(project, suite_ids, case_ids, browser_filters)
    return render_template(
        COPY_WIZARD_TEMPLATE, project=project, mode="select",
        preselect_target_project_id=request.args.get("target_project_id") or "",
        **ctx)


def _default_spec_target_suite(project, target, suite_ids, case_ids):
    if target.id != project.id:
        return ""
    if len(case_ids) == 1 and not suite_ids:
        source_case = db.session.get(TMTestCase, case_ids[0])
        if source_case is not None and source_case.project_id == project.id:
            return source_case.suite_id or ""
    if len(suite_ids) == 1 and not case_ids:
        source_suite = db.session.get(TMSuite, suite_ids[0])
        if source_suite is not None and source_suite.project_id == project.id:
            return source_suite.parent_id or ""
    return ""


def _copy_spec_options(project, suite_ids, case_ids, ctx):
    if not suite_ids and not case_ids:
        flash("Select at least one suite or test case.", "error")
        return render_template(
            COPY_WIZARD_TEMPLATE, project=project, mode="select",
            preselect_target_project_id="", **ctx)
    target = _target_or_redirect(
        request.form.get("target_project_id") or "", project, SPEC_EDIT_PERMISSION)
    if target is None:
        return redirect(url_for(COPY_SPEC_WIZARD_ENDPOINT, project_id=project.id))
    default_target = _default_spec_target_suite(
        project, target, suite_ids, case_ids)
    form_options = _merged_options(
        _default_options(target.id, default_target), request.form)
    if "status_mode" not in request.form or request.form.get("load_target"):
        form_options["status_mode"] = normalize_options(
            {}, target.id == project.id).status_mode
    form_options["target_project_id"] = target.id
    if request.form.get("load_target"):
        form_options["target_suite_id"] = ""
    return render_template(
        COPY_WIZARD_TEMPLATE, project=project, mode="options",
        form_options=form_options, errors=[],
        **_target_spec_context(target), **ctx)


def _copy_spec_preview(project, target, plan, raw_options, fingerprint, ctx):
    if not plan["errors"]:
        session[_PREVIEW_SESSION_KEY] = fingerprint
    else:
        session.pop(_PREVIEW_SESSION_KEY, None)
    return render_template(
        "tm/copy_preview.html", project=project, plan=plan,
        form_options=raw_options, errors=plan["errors"],
        **_target_spec_context(target), **ctx)


@tm_bp.route("/projects/<project_id>/copy/specification",
             methods=["GET", "POST"])
@login_required
def copy_spec_wizard(project_id):
    """CPY-20/21: selection → target/options → mandatory dry-run preview →
    confirm. The signed-in user needs only read access here; create rights
    are checked against the chosen target project (CPY-01)."""
    project = _get_project_or_404(project_id)
    if request.method == "GET":
        return _copy_spec_get(project)

    step = request.form.get("step") or "options"
    if request.form.get("load_target"):
        step = "options"
    suite_ids = request.form.getlist("suite_ids")
    case_ids = request.form.getlist("case_ids")
    ctx = _selection_context(project, suite_ids, case_ids)
    if step == "options":
        return _copy_spec_options(project, suite_ids, case_ids, ctx)
    if step not in ("preview", "confirm"):
        abort(400)
    return _copy_spec_review_or_confirm(
        project, step, suite_ids, case_ids, ctx)


def _copy_spec_execute_or_redirect(project, plan):
    try:
        return execute_spec_copy(plan), None
    except CopyExecutionError as exc:
        flash(f"Copy failed atomically; no partial objects were created. "
              f"Reason: {exc}", "error")
        return None, redirect(url_for(
            COPY_SPEC_WIZARD_ENDPOINT, project_id=project.id))


def _copy_spec_review_or_confirm(project, step, suite_ids, case_ids, ctx):
    raw_options = _raw_options_from_form(request.form)
    target = _target_or_redirect(
        raw_options.get("target_project_id") or "", project, SPEC_EDIT_PERMISSION)
    if target is None:
        return redirect(url_for(COPY_SPEC_WIZARD_ENDPOINT, project_id=project.id))
    raw_options["target_project_id"] = target.id
    fingerprint = _fingerprint(project, current_user, suite_ids, case_ids,
                               raw_options)
    plan = build_spec_copy_plan(
        current_user, project, target, suite_ids, case_ids, raw_options)
    if step == "preview":
        return _copy_spec_preview(
            project, target, plan, raw_options, fingerprint, ctx)
    return _copy_spec_confirm(
        project, target, plan, raw_options, fingerprint,
        suite_ids, case_ids, ctx)


def _copy_spec_confirm(project, target, plan, raw_options, fingerprint,
                       suite_ids, case_ids, ctx):
    if session.get(_PREVIEW_SESSION_KEY) != fingerprint:
        flash("Review the mandatory dry-run preview before confirming this "
              "copy.", "error")
        return redirect(url_for(COPY_SPEC_WIZARD_ENDPOINT, project_id=project.id))
    if plan["errors"]:
        flash("; ".join(plan["errors"]), "error")
        return render_template(
            "tm/copy_preview.html", project=project, plan=plan,
            form_options=raw_options, errors=plan["errors"],
            **_target_spec_context(target), **ctx)
    if should_run_background(plan):
        run = queue_copy_job(
            "specification", plan,
            {"suite_ids": list(suite_ids), "case_ids": list(case_ids)})
        session.pop(_PREVIEW_SESSION_KEY, None)
        flash(COPY_QUEUED_MESSAGE, "info")
        return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    run, response = _copy_spec_execute_or_redirect(project, plan)
    if response is not None:
        return response
    session.pop(_PREVIEW_SESSION_KEY, None)
    flash("Copy completed — the stored report shows the exact mapping.",
          "info")
    return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                            run_id=run.id))


# ---------- requirement copy wizard (CPY-70..75) ----------


def _raw_req_options_from_form(form) -> dict:
    keys = (
        "target_project_id", "target_specification_id", "target_group_id",
        "copy_covering_cases", "covering_target_suite_id", "keep_origin",
        "version_mode", "status_mode", "keep_original_author",
        "copy_attachments", "keyword_missing", "enable_custom_fields", "already_copied",
        "name_conflict", "invalid_policy", "match_links_by_title",
        "copy_automation_links", "copy_templates",
    )
    return {key: (form.get(key) or "") for key in keys}


def _default_req_options(target_project_id="") -> dict:
    return {
        "target_project_id": target_project_id,
        "target_specification_id": "", "target_group_id": "",
        "copy_covering_cases": "0", "covering_target_suite_id": "",
        "keep_origin": "1", "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0", "already_copied": "reuse",
        "name_conflict": normalize_options({}, True).name_conflict,
        "invalid_policy": "atomic", "match_links_by_title": "0",
        "copy_automation_links": "0", "copy_templates": "0",
    }


def _merged_req_options(defaults, form):
    merged = dict(defaults)
    for key, value in _raw_req_options_from_form(form).items():
        if key in form:
            merged[key] = value
    return merged


def _req_fingerprint(project, user, specification_ids, group_ids,
                     requirement_ids, raw_options) -> str:
    normalized = normalize_options(
        raw_options, project.id == (raw_options.get("target_project_id") or project.id)).as_dict()
    payload = {
        "project_id": project.id, "user_id": user.id,
        "specification_ids": list(specification_ids),
        "group_ids": list(group_ids),
        "requirement_ids": list(requirement_ids),
        "options": normalized,
    }
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _searchable_markdown_text(value) -> str:
    # Tiptap's portable Markdown serializer represents ordinary ampersands and
    # angle brackets as HTML entities. Decode them for substring search so the
    # filter follows the user-visible text rather than that storage spelling.
    return html.unescape(value or "").lower()


def _copy_requirement_matches(req, filter_status, keyword_req_ids,
                              filter_text):
    if filter_status and req.status.value != filter_status:
        return False
    if keyword_req_ids is not None and req.id not in keyword_req_ids:
        return False
    if filter_text:
        version = req.version_row()
        haystack = " ".join([
            req.identifier,
            version.title if version else "",
            _searchable_markdown_text(version.description if version else ""),
            req.external_ref or "",
        ]).lower()
        if filter_text not in haystack:
            return False
    return True


def _copy_group_ancestor_ids(item_by_id, group_id, keep_group_ids):
    current = item_by_id.get(group_id)
    while current is not None and current["group"].id not in keep_group_ids:
        keep_group_ids.add(current["group"].id)
        current = item_by_id.get(current["group"].parent_id)


def _filtered_requirement_spec_row(spec_row, filter_text, requirement_matches):
    items = spec_row["tree"]
    item_by_id = {item["group"].id: item for item in items}
    keep_group_ids = set()
    matching_reqs = {}
    for item in items:
        group = item["group"]
        matches = [req for req in item["reqs"] if requirement_matches(req)]
        matching_reqs[group.id] = matches
        if matches or (filter_text and filter_text in group.name.lower()):
            _copy_group_ancestor_ids(item_by_id, group.id, keep_group_ids)
    ungrouped = [req for req in spec_row["ungrouped"]
                 if requirement_matches(req)]
    spec_text_match = bool(
        filter_text and
        (filter_text in spec_row["spec"].title.lower()
         or filter_text in _searchable_markdown_text(spec_row["spec"].scope)
         or filter_text in _searchable_markdown_text(
             spec_row["spec"].acceptance_criteria)))
    new_tree = []
    for item in items:
        if item["group"].id in keep_group_ids:
            copied = dict(item)
            copied["reqs"] = matching_reqs[item["group"].id]
            new_tree.append(copied)
    if not (new_tree or ungrouped or spec_text_match):
        return None
    return {"spec": spec_row["spec"], "tree": new_tree,
            "ungrouped": ungrouped}


def _filtered_requirement_rows(spec_rows, browser_filters):
    filter_status = (browser_filters.get("status") or "").strip()
    filter_keyword = (browser_filters.get("keyword") or "").strip()
    filter_text = (browser_filters.get("text") or "").strip().lower()
    filtering = bool(filter_status or filter_keyword or filter_text)
    if not filtering:
        return spec_rows, filter_status, filter_keyword, filter_text
    keyword_req_ids = None
    if filter_keyword:
        keyword_req_ids = {row.requirement_id for row in
                           TMRequirementKeyword.query.filter_by(
                               keyword_id=filter_keyword).all()}

    def requirement_matches(req):
        return _copy_requirement_matches(
            req, filter_status, keyword_req_ids, filter_text)

    filtered_rows = []
    for spec_row in spec_rows:
        filtered = _filtered_requirement_spec_row(
            spec_row, filter_text, requirement_matches)
        if filtered is not None:
            filtered_rows.append(filtered)
    return filtered_rows, filter_status, filter_keyword, filter_text


def _req_selection_context(project, selected_specs=(), selected_groups=(),
                           selected_requirements=(), browser_filters=None):
    spec_rows = _requirement_tree(project)
    spec_rows, filter_status, filter_keyword, filter_text = \
        _filtered_requirement_rows(spec_rows, browser_filters or {})
    return {
        "spec_rows": spec_rows,
        "selected_specification_ids": list(selected_specs),
        "selected_group_ids": list(selected_groups),
        "selected_requirement_ids": list(selected_requirements),
        "statuses": list(TMRequirementStatus),
        "keywords": TMKeyword.query.filter_by(project_id=project.id)
        .order_by(TMKeyword.name).all(),
        "filter_status": filter_status,
        "filter_keyword": filter_keyword,
        "filter_text": filter_text,
    }


def _target_req_context(target_project):
    target_tree, _root_cases, _cases = _suite_tree(target_project.id)
    specs = TMRequirementSpecification.query.filter_by(
        project_id=target_project.id).order_by(
        TMRequirementSpecification.order,
        TMRequirementSpecification.title).all()
    groups = TMRequirementGroup.query.filter_by(
        project_id=target_project.id).order_by(
        TMRequirementGroup.order, TMRequirementGroup.name).all()
    return {
        "target_project": target_project,
        "target_specifications": specs,
        "target_groups": groups,
        "target_tree": target_tree,
        "target_projects": _target_projects(REQUIREMENTS_MANAGE_PERMISSION),
        "may_enable_dependencies": can(current_user, target_project,
                                       PROJECT_EDIT_PERMISSION),
    }


def _copy_req_get(project):
    spec_ids = request.args.getlist("specification_ids")
    group_ids = request.args.getlist("group_ids")
    req_ids = request.args.getlist("requirement_ids")
    for arg, target in (("specification_id", spec_ids),
                        ("group_id", group_ids),
                        ("requirement_id", req_ids)):
        if request.args.get(arg):
            target.append(request.args[arg])
    ctx = _req_selection_context(
        project, spec_ids, group_ids, req_ids,
        browser_filters={
            "status": request.args.get("filter_status"),
            "keyword": request.args.get("filter_keyword"),
            "text": request.args.get("filter_text"),
        })
    return render_template(
        COPY_REQ_WIZARD_TEMPLATE, project=project, mode="select",
        preselect_target_project_id=request.args.get("target_project_id") or "",
        **ctx)


def _copy_req_options(project, spec_ids, group_ids, req_ids, ctx):
    if not spec_ids and not group_ids and not req_ids:
        flash("Select at least one requirement specification, group or requirement.", "error")
        return render_template(
            COPY_REQ_WIZARD_TEMPLATE, project=project, mode="select",
            preselect_target_project_id="", **ctx)
    target = _target_or_redirect(
        request.form.get("target_project_id") or "", project,
        REQUIREMENTS_MANAGE_PERMISSION)
    if target is None:
        return redirect(url_for(COPY_REQ_WIZARD_ENDPOINT, project_id=project.id))
    form_options = _merged_req_options(
        _default_req_options(target.id), request.form)
    if "status_mode" not in request.form or request.form.get("load_target"):
        form_options["status_mode"] = normalize_options(
            {}, target.id == project.id).status_mode
    form_options["target_project_id"] = target.id
    if request.form.get("load_target"):
        form_options["target_specification_id"] = ""
        form_options["target_group_id"] = ""
        form_options["covering_target_suite_id"] = ""
    return render_template(
        COPY_REQ_WIZARD_TEMPLATE, project=project, mode="options",
        form_options=form_options, errors=[],
        **_target_req_context(target), **ctx)


def _copy_req_preview(project, target, plan, raw_options, fingerprint, ctx):
    if not plan["errors"]:
        session[_REQ_PREVIEW_SESSION_KEY] = fingerprint
    else:
        session.pop(_REQ_PREVIEW_SESSION_KEY, None)
    return render_template(
        "tm/copy_req_preview.html", project=project, plan=plan,
        form_options=raw_options, errors=plan["errors"],
        **_target_req_context(target), **ctx)


def _copy_req_execute_or_redirect(project, plan):
    try:
        return execute_requirement_copy(plan), None
    except CopyExecutionError as exc:
        flash(f"Copy failed atomically; no partial objects were created. "
              f"Reason: {exc}", "error")
        return None, redirect(url_for(
            COPY_REQ_WIZARD_ENDPOINT, project_id=project.id))


def _copy_req_confirm(project, target, plan, raw_options, fingerprint,
                      spec_ids, group_ids, req_ids, ctx):
    if session.get(_REQ_PREVIEW_SESSION_KEY) != fingerprint:
        flash("Review the mandatory dry-run preview before confirming this "
              "copy.", "error")
        return redirect(url_for(COPY_REQ_WIZARD_ENDPOINT, project_id=project.id))
    if plan["errors"]:
        flash("; ".join(plan["errors"]), "error")
        return render_template(
            "tm/copy_req_preview.html", project=project, plan=plan,
            form_options=raw_options, errors=plan["errors"],
            **_target_req_context(target), **ctx)
    if should_run_background(plan):
        run = queue_copy_job(
            "requirements", plan,
            {"specification_ids": list(spec_ids),
             "group_ids": list(group_ids),
             "requirement_ids": list(req_ids)})
        session.pop(_REQ_PREVIEW_SESSION_KEY, None)
        flash(COPY_QUEUED_MESSAGE, "info")
        return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    run, response = _copy_req_execute_or_redirect(project, plan)
    if response is not None:
        return response
    session.pop(_REQ_PREVIEW_SESSION_KEY, None)
    flash("Requirement copy completed — the stored report shows the exact mapping.",
          "info")
    return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                            run_id=run.id))


def _copy_req_review_or_confirm(project, step, spec_ids, group_ids,
                                req_ids, ctx):
    raw_options = _raw_req_options_from_form(request.form)
    target = _target_or_redirect(
        raw_options.get("target_project_id") or "", project,
        REQUIREMENTS_MANAGE_PERMISSION)
    if target is None:
        return redirect(url_for(COPY_REQ_WIZARD_ENDPOINT, project_id=project.id))
    raw_options["target_project_id"] = target.id
    wants_covering = raw_options.get("copy_covering_cases") in ("1", "true", "on")
    if wants_covering and not can(current_user, target, SPEC_EDIT_PERMISSION):
        abort(403)
    fingerprint = _req_fingerprint(
        project, current_user, spec_ids, group_ids, req_ids, raw_options)
    plan = build_requirement_copy_plan(
        current_user, project, target, spec_ids, group_ids, req_ids,
        raw_options)
    if step == "preview":
        return _copy_req_preview(
            project, target, plan, raw_options, fingerprint, ctx)
    return _copy_req_confirm(
        project, target, plan, raw_options, fingerprint,
        spec_ids, group_ids, req_ids, ctx)


@tm_bp.route("/projects/<project_id>/copy/requirements",
             methods=["GET", "POST"])
@login_required
def copy_req_wizard(project_id):
    """CPY-20/21 + CPY-70..75 requirement copy wizard."""
    project = _get_project_or_404(project_id)
    if request.method == "GET":
        return _copy_req_get(project)

    step = request.form.get("step") or "options"
    if request.form.get("load_target"):
        step = "options"
    spec_ids = request.form.getlist("specification_ids")
    group_ids = request.form.getlist("group_ids")
    req_ids = request.form.getlist("requirement_ids")
    ctx = _req_selection_context(project, spec_ids, group_ids, req_ids)
    if step == "options":
        return _copy_req_options(project, spec_ids, group_ids, req_ids, ctx)
    if step not in ("preview", "confirm"):
        abort(400)
    return _copy_req_review_or_confirm(
        project, step, spec_ids, group_ids, req_ids, ctx)


# ---------- test-plan copy wizard (CPY-80..87) ----------


def _raw_plan_options_from_form(form) -> dict:
    keys = (
        "target_project_id", "target_suite_id", "content_mode",
        "case_placement", "keep_origin", "version_mode", "status_mode",
        "keep_original_author", "copy_attachments", "keyword_missing",
        "enable_custom_fields", "already_copied", "name_conflict",
        "invalid_policy", "match_links_by_title", "copy_automation_links",
        "copy_templates",
        "copy_execution_order", "copy_urgency", "copy_assignments", "copy_builds",
        "copy_platforms", "platform_missing", "copy_milestones",
        "milestone_date_shift", "exclude_obsolete", "match_cases_by_title",
    )
    return {key: (form.get(key) or "") for key in keys}


def _merged_plan_options(defaults, form):
    merged = dict(defaults)
    for key, value in _raw_plan_options_from_form(form).items():
        if key in form:
            merged[key] = value
    return merged


def _plan_fingerprint(project, user, plan_id, raw_options) -> str:
    payload = {
        "project_id": project.id, "user_id": user.id, "plan_id": plan_id,
        "options": raw_options,
    }
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _plan_selection_context(project, selected_plan_id=""):
    rows = TMPlan.query.filter_by(project_id=project.id).order_by(
        TMPlan.created_at.desc()).all()
    rows = [row for row in rows if plan_visible_to(current_user, row)]
    return {"plans": rows, "selected_plan_id": selected_plan_id}


def _target_plan_context(target_project):
    target_tree, _root_cases, _cases = _suite_tree(target_project.id)
    return {
        "target_project": target_project,
        "target_tree": target_tree,
        "target_projects": _target_projects(PLANS_EDIT_PERMISSION),
        "may_enable_dependencies": can(current_user, target_project,
                                       PROJECT_EDIT_PERMISSION),
    }


def _source_plan_or_error(project, plan_id):
    row = db.session.get(TMPlan, plan_id or "")
    if row is None or row.project_id != project.id or \
            not plan_visible_to(current_user, row):
        return None
    return row


# ---------- administrator copy settings (CPY-23/24 defaults) ----------


def _save_copy_settings():
    try:
        background = int(request.form.get("background_threshold") or 200)
        maximum = int(request.form.get("max_objects") or 10000)
        if not (1 <= background <= maximum <= 1000000):
            raise ValueError
    except (TypeError, ValueError):
        flash("Copy limits must be whole numbers with "
              "1 ≤ background threshold ≤ maximum ≤ 1,000,000.", "error")
        return redirect(url_for(COPY_SETTINGS_ENDPOINT))
    conflict = request.form.get("default_name_conflict") or "suffix"
    if conflict not in ("suffix", "skip", "allow"):
        conflict = "suffix"
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason("settings.changed")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(COPY_SETTINGS_ENDPOINT))
    before = {
        "background_threshold": tm_setting(COPY_BACKGROUND_THRESHOLD_SETTING, "200"),
        "max_objects": tm_setting(COPY_MAX_OBJECTS_SETTING, "10000"),
        "default_name_conflict": tm_setting(COPY_DEFAULT_NAME_CONFLICT_SETTING, "suffix"),
        "default_reset_status": tm_setting(COPY_DEFAULT_RESET_STATUS_SETTING, "1"),
    }
    tm_set_setting(COPY_BACKGROUND_THRESHOLD_SETTING, str(background))
    tm_set_setting(COPY_MAX_OBJECTS_SETTING, str(maximum))
    tm_set_setting(COPY_DEFAULT_NAME_CONFLICT_SETTING, conflict)
    reset_status = "1" if request.form.get("default_reset_status") == "1" else "0"
    tm_set_setting(COPY_DEFAULT_RESET_STATUS_SETTING, reset_status)
    write_audit_record(
        current_user.username, "tm.settings.copy", "updated",
        event_code="settings.changed", object_type="settings",
        object_id=TM_COPY_DOMAIN, reason=reason,
        changes={
            "background_threshold": {"old": before["background_threshold"], "new": str(background)},
            "max_objects": {"old": before["max_objects"], "new": str(maximum)},
            "default_name_conflict": {"old": before["default_name_conflict"], "new": conflict},
            "default_reset_status": {"old": before["default_reset_status"], "new": reset_status},
        }, enforce_reason=True)
    db.session.commit()
    flash("Copy settings saved.", "info")
    return redirect(url_for(COPY_SETTINGS_ENDPOINT))


@tm_bp.route("/settings/copy", methods=["GET", "POST"])
@login_required
def copy_settings():
    """Administrator-controlled copy limits and defaults. The engine reads
    these keys for every wizard run; they are module settings, not per-project
    overrides."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        return _save_copy_settings()
    return render_template(
        "tm/copy_settings.html",
        background_threshold=tm_setting(COPY_BACKGROUND_THRESHOLD_SETTING, "200") or "200",
        max_objects=tm_setting(COPY_MAX_OBJECTS_SETTING, "10000") or "10000",
        default_name_conflict=tm_setting(COPY_DEFAULT_NAME_CONFLICT_SETTING, "suffix") or "suffix",
        default_reset_status=(tm_setting(COPY_DEFAULT_RESET_STATUS_SETTING, "1") or "1") == "1")


def _copy_plan_get(project):
    selected = request.args.get("plan_id") or ""
    ctx = _plan_selection_context(project, selected)
    return render_template(
        COPY_PLAN_WIZARD_TEMPLATE, project=project, mode="select",
        preselect_target_project_id=request.args.get("target_project_id") or "",
        **ctx)


def _copy_plan_options(project, source_plan, ctx):
    target = _target_or_redirect(
        request.form.get("target_project_id") or "", project, PLANS_EDIT_PERMISSION)
    if target is None:
        return redirect(url_for(COPY_PLAN_WIZARD_ENDPOINT, project_id=project.id))
    form_options = _merged_plan_options(
        default_plan_options(target.id), request.form)
    if "status_mode" not in request.form or request.form.get("load_target"):
        form_options["status_mode"] = normalize_options(
            {}, target.id == project.id).status_mode
    form_options["target_project_id"] = target.id
    if request.form.get("load_target"):
        form_options["target_suite_id"] = ""
    return render_template(
        COPY_PLAN_WIZARD_TEMPLATE, project=project, mode="options",
        source_plan=source_plan, form_options=form_options, errors=[],
        **_target_plan_context(target), **ctx)


def _copy_plan_preview(project, target, plan, source_plan, raw_options,
                       fingerprint, ctx):
    if not plan["errors"]:
        session[_PLAN_PREVIEW_SESSION_KEY] = fingerprint
    else:
        session.pop(_PLAN_PREVIEW_SESSION_KEY, None)
    return render_template(
        "tm/copy_plan_preview.html", project=project, plan=plan,
        source_plan=source_plan, form_options=raw_options,
        errors=plan["errors"], **_target_plan_context(target), **ctx)


def _copy_plan_execute_or_redirect(project, plan, source_plan):
    try:
        return execute_plan_copy(plan), None
    except CopyExecutionError as exc:
        flash(f"Copy failed atomically; no partial objects were created. "
              f"Reason: {exc}", "error")
        return None, redirect(url_for(
            COPY_PLAN_WIZARD_ENDPOINT, project_id=project.id,
            plan_id=source_plan.id))


def _copy_plan_confirm(project, target, plan, source_plan, raw_options,
                       fingerprint, ctx):
    if session.get(_PLAN_PREVIEW_SESSION_KEY) != fingerprint:
        flash("Review the mandatory dry-run preview before confirming this copy.",
              "error")
        return redirect(url_for(COPY_PLAN_WIZARD_ENDPOINT, project_id=project.id,
                                plan_id=source_plan.id))
    if plan["errors"]:
        flash("; ".join(plan["errors"]), "error")
        return render_template(
            "tm/copy_plan_preview.html", project=project, plan=plan,
            source_plan=source_plan, form_options=raw_options,
            errors=plan["errors"], **_target_plan_context(target), **ctx)
    if should_run_background(plan):
        run = queue_copy_job("plan", plan, {"plan_id": source_plan.id})
        session.pop(_PLAN_PREVIEW_SESSION_KEY, None)
        flash(COPY_QUEUED_MESSAGE, "info")
        return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    run, response = _copy_plan_execute_or_redirect(project, plan, source_plan)
    if response is not None:
        return response
    session.pop(_PLAN_PREVIEW_SESSION_KEY, None)
    flash("Plan copy completed — the stored report shows the exact mapping.",
          "info")
    return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                            run_id=run.id))


def _copy_plan_review_or_confirm(project, step, source_plan, ctx):
    raw_options = _raw_plan_options_from_form(request.form)
    target = _target_or_redirect(
        raw_options.get("target_project_id") or "", project, PLANS_EDIT_PERMISSION)
    if target is None:
        return redirect(url_for(COPY_PLAN_WIZARD_ENDPOINT, project_id=project.id))
    raw_options["target_project_id"] = target.id
    fingerprint = _plan_fingerprint(project, current_user, source_plan.id,
                                    raw_options)
    plan = build_plan_copy_plan(
        current_user, project, target, source_plan, raw_options)
    if step == "preview":
        return _copy_plan_preview(
            project, target, plan, source_plan, raw_options, fingerprint, ctx)
    return _copy_plan_confirm(
        project, target, plan, source_plan, raw_options, fingerprint, ctx)


@tm_bp.route("/projects/<project_id>/copy/plans", methods=["GET", "POST"])
@login_required
def copy_plan_wizard(project_id):
    """CPY-20/21 + CPY-80..87: plan content modes a/b/c with mandatory
    dry-run preview. Source read access and target plan-create rights are
    enforced separately (CPY-01)."""
    project = _get_project_or_404(project_id)
    if request.method == "GET":
        return _copy_plan_get(project)

    step = request.form.get("step") or "options"
    if request.form.get("load_target"):
        step = "options"
    plan_id = request.form.get("plan_id") or ""
    source_plan = _source_plan_or_error(project, plan_id)
    ctx = _plan_selection_context(project, plan_id)
    if source_plan is None:
        flash("Choose one visible source test plan.", "error")
        return render_template(
            COPY_PLAN_WIZARD_TEMPLATE, project=project, mode="select",
            preselect_target_project_id="", **ctx)
    if step == "options":
        return _copy_plan_options(project, source_plan, ctx)
    if step not in ("preview", "confirm"):
        abort(400)
    return _copy_plan_review_or_confirm(project, step, source_plan, ctx)


# ---------- pull entry point (CPY-11) ----------


@tm_bp.route("/projects/<project_id>/copy/pull/<kind>",
             methods=["GET", "POST"])
@login_required
def copy_pull(project_id, kind):
    """CPY-11 pull entry: choose a readable source project from the target
    project, then continue in that source tree with the target preselected."""
    if kind not in ("specification", "requirements", "plans"):
        abort(404)
    target = _get_project_or_404(project_id)
    capability = {"specification": SPEC_EDIT_PERMISSION,
                  "requirements": REQUIREMENTS_MANAGE_PERMISSION,
                  "plans": PLANS_EDIT_PERMISSION}[kind]
    checked = _target_or_redirect(target.id, target, capability)
    if checked is None:
        return redirect(url_for("tm.project_detail", project_id=target.id))
    if request.method == "POST":
        source = db.session.get(TMProject,
                                request.form.get("source_project_id") or "")
        if source is None or not can_view_project(current_user, source):
            abort(404)
        endpoint = {"specification": COPY_SPEC_WIZARD_ENDPOINT,
                    "requirements": COPY_REQ_WIZARD_ENDPOINT,
                    "plans": COPY_PLAN_WIZARD_ENDPOINT}[kind]
        return redirect(url_for(endpoint, project_id=source.id,
                                target_project_id=target.id))
    sources = [row for row in TMProject.query.filter(
        TMProject.id != target.id).order_by(TMProject.name).all()
        if can_view_project(current_user, row)]
    return render_template("tm/copy_pull.html", project=target, kind=kind,
                           sources=sources)


def _copy_run_or_404(project, run_id):
    run = db.session.get(TMCopyRun, run_id)
    if run is None or project.id not in (run.source_project_id,
                                         run.target_project_id):
        abort(404)
    return run


def _can_view_copy_run(user, run) -> bool:
    """Delta §4: copy history is visible to Admin/Test Manager/Test
    Designer in either involved project; creators retain access to their
    own job/report even when they do not hold the broader history right."""
    if run.created_by_id == getattr(user, "id", None):
        return True
    for project_id in (run.source_project_id, run.target_project_id):
        related = db.session.get(TMProject, project_id)
        if related is not None and can(user, related, "copy.history"):
            return True
    return False


def _require_copy_run_access(run) -> None:
    if not _can_view_copy_run(current_user, run):
        abort(403)


@tm_bp.route("/projects/<project_id>/copy-runs")
@login_required
def copy_runs(project_id):
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "copy.history"):
        abort(403)
    rows = TMCopyRun.query.filter(
        (TMCopyRun.source_project_id == project.id)
        | (TMCopyRun.target_project_id == project.id)).order_by(
        TMCopyRun.created_at.desc()).all()
    project_ids = {row.source_project_id for row in rows} | {
        row.target_project_id for row in rows}
    project_names = {row.id: f"{row.name} ({row.code})" for row in
                     TMProject.query.filter(TMProject.id.in_(project_ids)).all()}
    live_progress = {row.id: read_copy_progress(row.id)
                     for row in rows if row.status == "running"}
    return render_template(
        "tm/copy_runs.html", project=project, rows=rows,
        project_names=project_names, live_progress=live_progress,
        copy_kind_labels=COPY_KIND_LABELS)


@tm_bp.route("/projects/<project_id>/copy-runs/<run_id>")
@login_required
def copy_report(project_id, run_id):
    project = _get_project_or_404(project_id)
    run = _copy_run_or_404(project, run_id)
    _require_copy_run_access(run)
    target_project = db.session.get(TMProject, run.target_project_id)
    may_cancel = (run.status in ("queued", "running") and
                  (run.created_by_id == current_user.id or
                   (target_project is not None and
                    can(current_user, target_project, "copy.cancel"))))
    project_names = {}
    for related_project_id in (run.source_project_id, run.target_project_id):
        row = db.session.get(TMProject, related_project_id)
        if row is not None:
            project_names[row.id] = f"{row.name} ({row.code})"
    live_progress = ({run.id: read_copy_progress(run.id)}
                     if run.status == "running" else {})
    live = live_progress.get(run.id) or {}
    done = live.get("done", run.progress_done)
    total = live.get("total", run.progress_total)
    if total:
        percent = max(0, min(100, round(100 * done / total)))
    elif run.status == "completed":
        percent = 100
    else:
        percent = 0
    job_progress = {
        "done": done, "total": total, "percent": percent,
        "message": live.get("message") or run.progress_message,
    }
    return render_template(
        "tm/copy_report.html", project=project, run=run,
        counts=run.counts(), options=run.options(), may_cancel=may_cancel,
        project_names=project_names, live_progress=live_progress,
        job_progress=job_progress, copy_kind_labels=COPY_KIND_LABELS)


def _csv_safe(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@tm_bp.route("/projects/<project_id>/copy-runs/<run_id>/cancel",
             methods=["POST"])
@login_required
def copy_run_cancel(project_id, run_id):
    """CPY-53: cancel a queued copy immediately or signal a running worker.
    Only the creator or a target-project manager may cancel."""
    project = _get_project_or_404(project_id)
    run = _copy_run_or_404(project, run_id)
    if run.status in ("completed", "failed", "cancelled"):
        flash("This copy operation is already finished.", "error")
        return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    target_project = db.session.get(TMProject, run.target_project_id)
    if run.created_by_id != current_user.id and \
            (target_project is None or
             not can(current_user, target_project, "copy.cancel")):
        abort(403)
    queued_cancelled = False
    if run.status == "queued":
        # Do not commit or emit here: both would commit the cancellation state
        # before its audit row. record_audit below is the single owner commit.
        run.status = "cancelled"
        run.cancel_requested = True
        run.progress_message = "cancelled before the worker claimed it"
        run.finished_at = utcnow()
        queued_cancelled = True
    elif run.status == "running":
        # SQLite may already be write-locked by the atomic copy transaction.
        # The instance-local marker is therefore written before the optional
        # database flag update; the worker checks both signals.
        write_cancellation_marker(run.id)
        run.cancel_requested = True
        run.progress_message = "cancellation requested; rollback occurs before commit"
    else:
        flash("This copy operation cannot be cancelled in its current state.",
              "error")
        return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                                run_id=run.id))
    record_audit(current_user.username, "tm.copy.cancel_requested",
                 f"{project.code}: copy run {run.id}")
    if queued_cancelled:
        emit_operational(
            TM_COPY_DOMAIN, "queued copy cancelled before worker claim",
            severity="warning", category="system",
            project_id=run.target_project_id)
    emit_operational(
        TM_COPY_DOMAIN, f"copy cancellation requested for run {run.id}",
        severity="warning", category="system", project_id=project.id)
    flash("Cancellation requested — a queued job is stopped and a running "
          "job rolls back before commit, leaving no partial result.", "info")
    return redirect(url_for(COPY_REPORT_ENDPOINT, project_id=project.id,
                            run_id=run.id))


@tm_bp.route("/projects/<project_id>/copy-runs/<run_id>.csv")
@login_required
def copy_report_csv(project_id, run_id):
    project = _get_project_or_404(project_id)
    run = _copy_run_or_404(project, run_id)
    _require_copy_run_access(run)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["object_type", "source_identifier", "new_identifier",
                     "outcome", "note"])
    for item in run.items:
        writer.writerow([_csv_safe(item.object_type),
                         _csv_safe(item.source_identifier),
                         _csv_safe(item.new_identifier),
                         _csv_safe(item.outcome), _csv_safe(item.note)])
    return Response(
        out.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition":
            f'attachment; filename="copy-report-{run.id}.csv"'})
