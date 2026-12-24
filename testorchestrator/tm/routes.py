"""Test Management workspace routes — projects and membership (§7.1/7.2).

Every route here is owned by the TM module in the registry, so a
switched-off module blocks them all centrally (OFF-02); the per-user
access gate is this blueprint's before_request. Permission checks
follow the fixed matrix (§12) through tm.permissions — never inline
role guessing.
"""

import re
from datetime import datetime

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import case, false, func, or_, select

from .. import audit_catalogue as audit_events
from .. import settings as settings_mod
from ..extensions import db
from ..models import ElectronicSignature, User, record_audit
from ..modules import effective_tm_access
from . import tm_bp
from .issue_models import TMIssueTrackerConnection
from .models import (TMBuild, TMBuildState, TMInventoryItem, TMMemberPlan,
                     TMPlan, TMPlanStatus, TMProject, TMProjectMember,
                     TMProjectStatus, TMRequirement,
                     TMRequirementSpecification,
                     TMRequirementSpecificationStatus,
                     TMRequirementSpecificationType, TMSearchFilter, TMTestCase,
                     TMVisibility, plan_visible_to, tm_set_setting, tm_setting)
from .permissions import (audit_governance_capable, can, can_view_project,
                         membership_role_choices)

TM_PROJECT_DETAIL_ENDPOINT = "tm.project_detail"
TM_PROJECT_SETTINGS_ENDPOINT = "tm.project_settings"
TM_PROJECT_SIGNATURE_SETTINGS_ENDPOINT = "tm.project_signature_settings"
PROJECT_CREATE_PERMISSION = "project.create"
PROJECT_EDIT_PERMISSION = "project.edit"
PROJECT_LIST_PER_PAGE = 50
PROJECT_LIST_SORTS = {"name", "code", "status", "owner"}
_FILTER_INCLUDE_ARCHIVED = "include_archived"
_FILTER_SEARCH = "search"
_FILTER_STATUS = "status"
_QUERY_ARCHIVED = "archived"
_QUERY_SEARCH = "q"
_QUERY_STATUS = "status"

_FORM_DESCRIPTION = "description"
_FORM_VISIBILITY = "visibility"
_FORM_ISSUE_CONNECTION = "issue_tracker_connection_id"
_FORM_START_DATE = "start_date"
_FORM_END_DATE = "end_date"
_FORM_TESTER_ASSIGNED = "optform_tester_assigned"
_FORM_DATE_FORMAT = "%Y-%m-%d"
_VISIBILITY_PRIVATE = "private"


def _tm_forbidden(user) -> bool:
    return not effective_tm_access(user)


@tm_bp.before_request
def _require_tm_access():
    if not current_user.is_authenticated:
        from flask import current_app
        return current_app.login_manager.unauthorized()
    if _tm_forbidden(current_user):
        abort(403)
    return None


def _get_project_or_404(project_id) -> TMProject:
    project = db.session.get(TMProject, project_id)
    if project is None or not can_view_project(current_user, project):
        abort(404)  # invisible projects are indistinguishable from missing
    return project


# ---------- unified project navigation (delta D20/UIX-06) ----------

_AREA_INDEX_ENDPOINTS = {
    "project_detail", "spec_tree", "req_tree", "plans", "project_settings",
}

_PAGE_LABELS = {
    "baselines": "Baselines",
    "project_executions": "Executions",
    "project_reports": "Reports",
    "keywords": "Keywords",
    "platforms": "Platforms",
    "inventory": "Inventory",
    "inventory_new": "Create inventory item",
    "inventory_edit": "Edit inventory item",
    "project_members": "Members",
    "project_text_templates": "Text templates",
    "issue_tracker_project_mapping": "Issue tracker mapping",
    "generated_documents": "Generated documents",
    "project_edit": "Edit project",
    "project_signature_settings": "Electronic signatures",
    "cf_project": "Custom fields",
    "case_new": "Create test case",
    "case_edit": "Edit test case",
    "case_compare": "Compare versions",
    "req_spec_new": "Create requirement specification",
    "req_spec_edit": "Edit requirement specification",
    "req_spec_document": "Printable specification",
    "req_new": "Create requirement",
    "req_edit": "Edit requirement",
    "req_compare": "Compare versions",
    "coverage": "Coverage",
    "plan_new": "Create test plan",
    "plan_edit": "Edit test plan",
    "plan_entries_add": "Add entries",
    "plan_adopt_versions": "Adopt versions",
    "execute_view": "Execute",
    "workload": "Workload",
    "plan_reports": "Reports",
    "test_specification_document": "Test case document",
    "generated_document_detail": "Generated document",
    "copy_spec_wizard": "Copy test cases",
    "copy_req_wizard": "Copy requirements",
    "copy_plan_wizard": "Copy test plan",
    "copy_pull": "Copy into project",
    "copy_runs": "Copy history",
    "copy_report": "Copy report",
    "project_links": "Arktos Firn links",
    "link_health": "Link health",
    "intake_log": "Result intake",
    "intake_run_detail": "Intake run",
    "import_cases": "Import",
    "xml_exchange": "XML exchange",
    "xml_import_detail": "XML import report",
    "xml_mapping_profiles": "XML mapping profiles",
    "xml_mapping_profile_edit": "Edit XML mapping profile",
    "attachment_manager": "Attachments",
    "execution_issues": "Issue links",
    "repository_project_bindings": "Repository connections",
    "baseline_new": "Create baseline",
    "baseline_detail": "Baseline",
    "baseline_compare": "Compare baselines",
    "requirement_source_bindings": "Requirement sources",
    "requirement_source_run": "Requirement synchronisation",
}


_TM_NAV_ENDPOINT_AREAS = (
    ("overview", {
        "project_detail", "project_executions", "project_reports",
        "generated_documents", "generated_document_detail",
        "generated_document_download",
        "baselines", "baseline_new", "baseline_detail", "baseline_delete",
        "baseline_compare", "baseline_compare_export",
    }),
    ("specification", {
        "spec_tree", "suite_new", "suite_edit", "suite_delete", "case_new",
        "case_detail", "case_edit", "case_compare", "case_delete",
        "case_relation_new", "case_relation_delete", "export_cases",
        "import_cases", "test_specification_document", "copy_spec_wizard",
        "case_script_link_check", "case_script_link_create",
        "case_script_link_delete", "case_version_delete", "cf_case_save",
        "review_comment", "spec_bulk", "transition",
    }),
    ("requirements", {
        "coverage", "group_new", "case_reqs", "copy_req_wizard",
        "req_detail", "req_compare", "requirement_source_bindings",
        "requirement_source_run", "requirement_source_run_confirm",
        "requirement_source_sync",
    }),
    ("plans", {
        "plans", "plan_new", "plan_detail", "plan_edit", "plan_state",
        "plan_entries_add", "plan_entry_urgency", "plan_urgency_bulk",
        "plan_entry_remove", "plan_entry_move", "plan_copy", "build_new",
        "build_state", "build_active", "milestone_new", "milestone_edit",
        "milestone_delete", "copy_plan_wizard",
        "execute_view", "case_last_result", "record_result", "bulk_record",
        "assign", "unassign", "workload", "execution_issues",
        "issue_link_retry", "issue_link_unlink", "plan_reports",
        "delete_result", "plan_adopt_versions", "plan_chart_png",
    }),
    ("settings", {
        "project_settings", "project_edit", "project_signature_settings",
        "cf_project", "project_links",
        "project_link_save", "object_link_create", "object_link_detach",
        "project_link_check", "link_health", "intake_log", "intake_publish",
        "repository_project_bindings",
        "intake_run_detail", "intake_run_retry", "intake_unmapped_remediate",
        "copy_runs", "copy_report", "copy_run_cancel", "copy_report_csv",
        "copy_pull", "xml_exchange", "xml_import_detail",
        "xml_mapping_profiles", "xml_mapping_profile_edit",
        "xml_mapping_profile_delete",
        "keywords", "case_keywords", "requirement_keywords",
        "platforms", "inventory", "inventory_new", "inventory_detail",
        "inventory_edit", "inventory_toggle", "inventory_delete",
        "project_members",
        "project_text_templates", "issue_tracker_project_mapping",
        "project_delete", "project_status", "xml_export", "xml_import",
        "xml_import_confirm", "xml_schema_download",
    }),
)


def _tm_attachment_nav_area(object_type):
    if object_type in {"suite", "case", "step"}:
        return "specification"
    if object_type in {"requirement", "requirement_specification"}:
        return "requirements"
    if object_type in {"plan", "build"}:
        return "plans"
    if object_type in {"execution", "execution_step"}:
        return "plans"
    return "overview"


def _tm_nav_area(endpoint, view_args):
    """Map every project-scoped TM endpoint onto one stable project tab."""
    endpoint = (endpoint or "").removeprefix("tm.")
    object_type = (view_args or {}).get("object_type", "")
    for area, endpoints in _TM_NAV_ENDPOINT_AREAS:
        if endpoint in endpoints:
            return area
    if endpoint.startswith("req_"):
        return "requirements"
    if endpoint.startswith("attachment"):
        return _tm_attachment_nav_area(object_type)
    return "overview"


_PROJECT_SETTINGS_CAPABILITIES = (PROJECT_EDIT_PERMISSION, "keywords.manage")


def _can_configure_project_settings(user, project) -> bool:
    return any(can(user, project, capability)
               for capability in _PROJECT_SETTINGS_CAPABILITIES)


def _tm_project_tabs(project, active):
    rows = [("overview", "Overview", TM_PROJECT_DETAIL_ENDPOINT)]
    if project.opt_requirements:
        rows.append(("requirements", "Requirements", "tm.req_tree"))
    rows.extend([
        ("plans", "Test Plans", "tm.plans"),
        ("specification", "Test Cases", "tm.spec_tree"),
    ])
    if _can_configure_project_settings(current_user, project):
        rows.append(("settings", "Settings", TM_PROJECT_SETTINGS_ENDPOINT))
    return [{
        "key": key, "label": label,
        "url": url_for(endpoint, project_id=project.id),
        "active": key == active,
    } for key, label, endpoint in rows]


def _tm_breadcrumb_object_label(project, view_args):
    lookups = (
        ("plan_id", TMPlan, "identifier"),
        ("case_id", TMTestCase, "identifier"),
        ("req_id", TMRequirement, "identifier"),
        ("spec_id", TMRequirementSpecification, "title"),
        ("item_id", TMInventoryItem, "name"),
    )
    label = ""
    for arg_name, model, attr in lookups:
        object_id = view_args.get(arg_name)
        if not object_id:
            continue
        row = db.session.get(model, object_id)
        if row is not None and row.project_id == project.id:
            label = getattr(row, attr)
    return label


def _append_tm_page_crumbs(crumbs, object_label, page_label, area_label):
    if page_label and page_label != area_label:
        if object_label:
            crumbs.append({"label": object_label, "url": ""})
        crumbs.append({"label": page_label, "url": ""})
    elif object_label:
        crumbs.append({"label": object_label, "url": ""})


def _tm_project_breadcrumbs(project, endpoint, view_args, tabs, active):
    endpoint = (endpoint or "").removeprefix("tm.")
    area_url = next((tab["url"] for tab in tabs if tab["key"] == active), "")
    area_label = next((tab["label"] for tab in tabs if tab["key"] == active), "Overview")
    if active == "settings":
        area_url = url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id)
        area_label = "Project settings"
    crumbs = []
    if endpoint not in _AREA_INDEX_ENDPOINTS and area_url:
        crumbs.append({"label": area_label, "url": area_url})
    view_args = view_args or {}
    if endpoint.startswith("inventory") and endpoint != "inventory":
        crumbs.append({"label": "Inventory",
                       "url": url_for("tm.inventory", project_id=project.id)})
    object_label = _tm_breadcrumb_object_label(project, view_args)
    _append_tm_page_crumbs(
        crumbs, object_label, _PAGE_LABELS.get(endpoint, ""), area_label)
    # Adjacent duplicate labels are noise on pages such as Requirements →
    # requirement specification details; keep the path compact.
    compact = []
    for crumb in crumbs:
        if not compact or compact[-1]["label"] != crumb["label"]:
            compact.append(crumb)
    return compact


def _signature_ui_state(project, action):
    """Template state for the signing ceremony of one optional action."""
    from .signatures import browser_signature_ui_state, signature_required
    if not signature_required(project, action):
        return {"required": False}
    return browser_signature_ui_state(current_user)


@tm_bp.context_processor
def _tm_project_navigation_context():
    """Project context header data for every project-scoped TM page.

    The shell renders this once from base.html, so individual feature
    templates cannot drift back to ad-hoc tab bars or back links. Visibility
    is checked here as well because the module-disabled/error shell can be
    rendered before the owning route's project gate completes.
    """
    try:
        from flask import request as _request
        endpoint = _request.endpoint or ""
        view_args = _request.view_args or {}
        project_id = view_args.get("project_id")
        if not endpoint.startswith("tm."):
            return {}
        if not project_id:
            return {"tm_signature_ui": _signature_ui_state}
        if not current_user.is_authenticated:
            return {}
        project = db.session.get(TMProject, project_id)
        if project is None or not can_view_project(current_user, project):
            return {}
        active = _tm_nav_area(endpoint, view_args)
        tabs = _tm_project_tabs(project, active)
        return {"tm_signature_ui": _signature_ui_state,
            "tm_project_nav": {
            "project": project,
            "active": active,
            "tabs": tabs,
            "overview_url": url_for("tm.project_detail", project_id=project.id),
            "project_code": project.code,
            "overview_active": active == "overview",
            "settings_url": url_for(
                TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id),
            "settings_active": active == "settings",
            "settings_visible": any(tab["key"] == "settings" for tab in tabs),
            "breadcrumbs": _tm_project_breadcrumbs(
                project, endpoint, view_args, tabs, active),
        }}
    except Exception:
        return {}


def _code_pattern() -> re.Pattern:
    fmt = settings_mod.get("tm_project_code_pattern", "^[A-Z0-9]{2,10}$")
    try:
        return re.compile(fmt)
    except re.error:
        return re.compile(r"^[A-Z0-9]{2,10}$")


def _add_field_error(errors, field_errors, field, message):
    errors.append(message)
    field_errors.setdefault(field, message)


def _validate_project_form(form) -> tuple[list[str], dict[str, str]]:
    errors = []
    field_errors = {}
    name = (form.get("name") or "").strip()
    code = (form.get("code") or "").strip().upper()
    if not name:
        _add_field_error(errors, field_errors, "name", "Name is required.")
    if len(name) > 255:
        _add_field_error(errors, field_errors, "name",
                         "Name must be at most 255 characters.")
    if not code:
        _add_field_error(errors, field_errors, "code",
                         "Short code is required.")
    elif not _code_pattern().match(code):
        _add_field_error(
            errors, field_errors, "code",
            "Short code does not match the configured format "
            f"({_code_pattern().pattern}).")
    start = (form.get(_FORM_START_DATE) or "").strip()
    end = (form.get(_FORM_END_DATE) or "").strip()
    for label, field, value in (("Start date", _FORM_START_DATE, start),
                                ("End date", _FORM_END_DATE, end)):
        if value:
            try:
                datetime.strptime(value, _FORM_DATE_FORMAT)
            except ValueError:
                _add_field_error(errors, field_errors, field,
                                 f"{label} must be YYYY-MM-DD.")
    return errors, field_errors


# ---------- home ----------


@tm_bp.route("/")
@tm_bp.route("/home")
@login_required
def home():
    """TM module home dashboard (HOME-01/REP-41) over visible projects."""
    from .api_token_routes import api_enabled, can_use_tm_api
    from .home_widgets import (home_project_sets, home_widget_settings,
                               plan_widget_from_metric_rows,
                               project_health_context,
                               recent_execution_context,
                               tester_widget_context,
                               uncovered_requirements_context,
                               visible_plan_metric_rows)
    projects, visible_projects = home_project_sets(current_user)
    plan_metric_rows = visible_plan_metric_rows(current_user, visible_projects)
    uncovered = uncovered_requirements_context(visible_projects)
    widgets = home_widget_settings()
    return render_template(
        "tm/home.html", projects=projects,
        visible_project_count=len(visible_projects),
        can_create=can(current_user, None, PROJECT_CREATE_PERMISSION),
        show_api_tokens=api_enabled() and can_use_tm_api(current_user),
        show_audit_reviews=audit_governance_capable(
            current_user, "audit.review"),
        home_widgets=widgets,
        tester_widget=(tester_widget_context(current_user)
                       if widgets["tester"] else None),
        plan_widget=(plan_widget_from_metric_rows(plan_metric_rows)
                     if widgets["plan"] else None),
        project_health=project_health_context(
            projects, plan_metric_rows, uncovered),
        recent_executions=recent_execution_context(
            current_user, visible_projects,
            exclude_assigned=widgets["tester"]),
        uncovered_requirements=uncovered)


@tm_bp.route("/settings/home-page", methods=["GET", "POST"])
@login_required
def home_settings():
    """REP-41 administrator switches for optional Home-page widgets."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        from ..audit_foundation import (AuditReasonRequired,
                                        require_submitted_reason,
                                        write_audit_record)
        try:
            reason = require_submitted_reason("settings.changed")
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return redirect(url_for("tm.home_settings"))
        before = {
            "tester_metrics": tm_setting("home.tester_metrics", "1"),
            "plan_metrics": tm_setting("home.plan_metrics", "1"),
        }
        tester_metrics = "1" if request.form.get("tester_metrics") == "1" else "0"
        plan_metrics = "1" if request.form.get("plan_metrics") == "1" else "0"
        tm_set_setting("home.tester_metrics", tester_metrics)
        tm_set_setting("home.plan_metrics", plan_metrics)
        write_audit_record(
            current_user.username, "tm.settings.home", "updated",
            event_code="settings.changed", object_type="settings",
            object_id="tm.home", reason=reason,
            changes={
                "tester_metrics": {"old": before["tester_metrics"], "new": tester_metrics},
                "plan_metrics": {"old": before["plan_metrics"], "new": plan_metrics},
            }, enforce_reason=True)
        db.session.commit()
        flash("Home page widget settings saved.", "info")
        return redirect(url_for("tm.home_settings"))
    from .home_widgets import home_widget_settings
    return render_template("tm/home_settings.html",
                           widgets=home_widget_settings())


# ---------- projects ----------


def _visible_project_list_query(user):
    """SQL-side project sight gate for the list (ACC-05).

    Keeping this predicate in the query is both a privacy boundary and the
    reason text/search pagination counts cannot leak invisible rows.
    """
    if getattr(user, "is_admin", False):
        return TMProject.query
    member_projects = select(TMProjectMember.project_id).where(
        TMProjectMember.user_id == user.id)
    return TMProject.query.filter(or_(
        TMProject.visibility == TMVisibility.INTERNAL,
        TMProject.id.in_(member_projects)))


def _contains_pattern(value):
    escaped = (value.replace("\\", "\\\\").replace("%", "\\%")
               .replace("_", "\\_"))
    return f"%{escaped}%"


def _project_list_filter_state(query, values=None):
    values = request.args if values is None else values
    search = (values.get(_QUERY_SEARCH) or "").strip()[:120]
    requested_status = (values.get(_QUERY_STATUS) or "").strip()
    valid_statuses = {status.value for status in TMProjectStatus}
    status_filter = (requested_status if requested_status in valid_statuses
                     else "")
    include_archived = (values.get(_QUERY_ARCHIVED) == "1"
                        or status_filter == TMProjectStatus.ARCHIVED.value)
    if search:
        pattern = _contains_pattern(search)
        query = query.filter(or_(
            TMProject.name.ilike(pattern, escape="\\"),
            TMProject.code.ilike(pattern, escape="\\")))
    if status_filter:
        query = query.filter(
            TMProject.status == TMProjectStatus(status_filter))
    if not include_archived:
        query = query.filter(TMProject.status != TMProjectStatus.ARCHIVED)
    return query, {
        _FILTER_SEARCH: search,
        _FILTER_STATUS: status_filter,
        _FILTER_INCLUDE_ARCHIVED: include_archived,
    }


def _project_list_sorting(sort, direction):
    status_order = case(
        (TMProject.status == TMProjectStatus.ACTIVE, 0),
        (TMProject.status == TMProjectStatus.ON_HOLD, 1),
        (TMProject.status == TMProjectStatus.CLOSED, 2),
        (TMProject.status == TMProjectStatus.ARCHIVED, 3),
        else_=4)
    columns = {
        "name": TMProject.name,
        "code": TMProject.code,
        "status": status_order,
        "owner": TMProject.owner,
    }
    column = columns.get(sort, TMProject.name)
    primary = column.desc() if direction == "desc" else column.asc()
    return primary, TMProject.name.asc(), TMProject.id.asc()


def _count_by_project(model, project_ids):
    if not project_ids:
        return {}
    rows = db.session.query(
        model.project_id, func.count(model.id)).filter(
        model.project_id.in_(project_ids)).group_by(model.project_id).all()
    return dict(rows)


def _visible_plan_filter(user, project_ids):
    unrestricted = set(project_ids)
    selected_member_ids = []
    if project_ids and not getattr(user, "is_admin", False):
        memberships = TMProjectMember.query.filter(
            TMProjectMember.project_id.in_(project_ids),
            TMProjectMember.user_id == user.id).all()
        restricted = [member for member in memberships
                      if member.plan_access == "selected"]
        unrestricted -= {member.project_id for member in restricted}
        selected_member_ids = [member.id for member in restricted]

    clauses = []
    if unrestricted:
        clauses.append(TMPlan.project_id.in_(sorted(unrestricted)))
    if selected_member_ids:
        assigned_plan_ids = select(TMMemberPlan.plan_id).where(
            TMMemberPlan.member_id.in_(selected_member_ids))
        clauses.append(TMPlan.id.in_(assigned_plan_ids))
    return or_(*clauses) if clauses else false()


def _active_plan_count_by_project(project_ids, plan_filter):
    if not project_ids:
        return {}
    rows = db.session.query(
        TMPlan.project_id, func.count(TMPlan.id)).filter(
        TMPlan.project_id.in_(project_ids), plan_filter,
        TMPlan.status == TMPlanStatus.ACTIVE).group_by(TMPlan.project_id).all()
    return dict(rows)


def _latest_execution_by_project(project_ids, plan_filter):
    if not project_ids:
        return {}
    from .exec_models import TMExecution
    rows = db.session.query(
        TMPlan.project_id, func.max(TMExecution.recorded_at)).join(
        TMExecution, TMExecution.plan_id == TMPlan.id).filter(
        TMPlan.project_id.in_(project_ids), plan_filter).group_by(
        TMPlan.project_id).all()
    return dict(rows)


def _project_list_rows(projects, user):
    project_ids = [project.id for project in projects]
    plan_filter = _visible_plan_filter(user, project_ids)
    member_counts = _count_by_project(TMProjectMember, project_ids)
    case_counts = _count_by_project(TMTestCase, project_ids)
    requirement_counts = _count_by_project(TMRequirement, project_ids)
    active_plan_counts = _active_plan_count_by_project(
        project_ids, plan_filter)
    latest_executions = _latest_execution_by_project(project_ids, plan_filter)
    return [{
        "project": project,
        "member_count": member_counts.get(project.id, 0),
        "case_count": case_counts.get(project.id, 0),
        "requirement_count": requirement_counts.get(project.id, 0),
        "active_plan_count": active_plan_counts.get(project.id, 0),
        "latest_execution_at": latest_executions.get(project.id),
    } for project in projects]


def _requested_page():
    try:
        return max(1, int(request.args.get("page") or 1))
    except (TypeError, ValueError):
        return 1


@tm_bp.route("/projects")
@login_required
def projects():
    """Wide projects directory (ACC-05/PRJ-03) with server-side search,
    lifecycle filtering, sorting, pagination and constant-query aggregate
    project facts."""
    base_query = _visible_project_list_query(current_user)
    unfiltered_total = base_query.count()
    query, filters = _project_list_filter_state(base_query)
    total = query.count()

    sort = request.args.get("sort") or "name"
    if sort not in PROJECT_LIST_SORTS:
        sort = "name"
    direction = ("desc" if request.args.get("direction") == "desc" else "asc")
    total_pages = max(1, (total + PROJECT_LIST_PER_PAGE - 1)
                      // PROJECT_LIST_PER_PAGE)
    page = min(_requested_page(), total_pages)
    page_projects = query.order_by(
        *_project_list_sorting(sort, direction)).offset(
        (page - 1) * PROJECT_LIST_PER_PAGE).limit(
        PROJECT_LIST_PER_PAGE).all()
    rows = _project_list_rows(page_projects, current_user)

    query_args = {}
    if filters[_FILTER_SEARCH]:
        query_args[_QUERY_SEARCH] = filters[_FILTER_SEARCH]
    if filters[_FILTER_STATUS]:
        query_args[_QUERY_STATUS] = filters[_FILTER_STATUS]
    if filters[_FILTER_INCLUDE_ARCHIVED]:
        query_args[_QUERY_ARCHIVED] = "1"
    showing_start = ((page - 1) * PROJECT_LIST_PER_PAGE + 1) if rows else 0
    pagination = {
        "page": page,
        "pages": total_pages,
        "per_page": PROJECT_LIST_PER_PAGE,
        "total": total,
        "start": showing_start,
        "end": showing_start + len(rows) - 1 if rows else 0,
    }
    return render_template(
        "tm/projects.html", rows=rows,
        status_choices=[(status.value, status.label)
                        for status in TMProjectStatus],
        search=filters[_FILTER_SEARCH], status_filter=filters[_FILTER_STATUS],
        show_archived=filters[_FILTER_INCLUDE_ARCHIVED],
        sort=sort, direction=direction, query_args=query_args,
        pagination=pagination, unfiltered_total=unfiltered_total,
        can_create=can(current_user, None, PROJECT_CREATE_PERMISSION))


def _visible_plans_for_project(project):
    return [plan for plan in TMPlan.query.filter_by(project_id=project.id)
            .order_by(TMPlan.identifier).all()
            if plan_visible_to(current_user, plan)]


@tm_bp.route("/projects/<project_id>/executions")
@login_required
def project_executions(project_id):
    """Project-level execution launchpad used by the unified UIX-06 tab."""
    project = _get_project_or_404(project_id)
    rows = []
    from .milestones import latest_active_build
    for plan in _visible_plans_for_project(project):
        build = latest_active_build(plan)
        rows.append({
            "plan": plan,
            "build": build,
            "open_build": build if build is not None and
            build.state == TMBuildState.OPEN else None,
            "entry_count": sum(1 for entry in plan.entries if not entry.detached),
        })
    return render_template("tm/project_executions.html", project=project,
                           rows=rows)


@tm_bp.route("/projects/<project_id>/reports")
@login_required
def project_reports(project_id):
    """Project-level report chooser behind the unified UIX-06 tab."""
    project = _get_project_or_404(project_id)
    rows = []
    from .milestones import latest_active_build
    for plan in _visible_plans_for_project(project):
        rows.append({"plan": plan,
                     "build": latest_active_build(plan)})
    return render_template("tm/project_reports.html", project=project,
                           rows=rows)


@tm_bp.route("/projects/<project_id>/settings")
@login_required
def project_settings(project_id):
    """Project settings landing page for administration and optional areas."""
    project = _get_project_or_404(project_id)
    from .link_svc import project_panel_tm
    return render_template(
        "tm/project_settings.html", project=project,
        can_edit=can(current_user, project, PROJECT_EDIT_PERMISSION),
        can_archive=can(current_user, project, "project.archive"),
        can_delete=can(current_user, project, "project.delete"),
        can_manage_custom_fields=can(current_user, project, "spec.edit"),
        can_manage_inventory=can(current_user, project, "inventory.manage"),
        can_manage_members=can(current_user, project, "members.manage"),
        can_manage_templates=can(current_user, project, "templates.project"),
        can_manage_links=can(current_user, project, "links.manage"),
        can_bind_connection=can(current_user, project, "connections.bind"),
        can_view_copy_history=can(current_user, project, "copy.history"),
        can_xml_exchange=can(current_user, project, "import_export"),
        link_panel=project_panel_tm(current_user, project))


def _signature_form_values(project):
    from .signatures import configurable_signature_rows
    values = {}
    for row in configurable_signature_rows(project):
        posted = request.form.getlist(f"sign_{row['action']}")
        values[row["action"]] = bool(posted) and posted[-1] == "1"
    return values


def _save_project_signature_settings(project):
    if project.is_readonly:
        flash("Closed and archived projects are read-only — reopen or "
              "restore them first.", "error")
        return redirect(url_for(TM_PROJECT_SIGNATURE_SETTINGS_ENDPOINT,
                                project_id=project.id))
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_SIGNATURE_SETTINGS_ENDPOINT,
                                project_id=project.id))
    from .signatures import apply_signature_option_values
    changes = apply_signature_option_values(
        project, _signature_form_values(project))
    write_audit_record(
        current_user.username, "tm.project.signature_settings",
        f"{project.code}: {len(changes)} signature option(s) changed",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        actor_user=current_user, object_type="project", object_id=project.id,
        project_id=project.id, reason=reason, changes=changes,
        enforce_reason=True)
    db.session.commit()
    flash("Electronic signature settings saved.", "info")
    return redirect(url_for(TM_PROJECT_SIGNATURE_SETTINGS_ENDPOINT,
                            project_id=project.id))


@tm_bp.route("/projects/<project_id>/settings/signatures",
             methods=["GET", "POST"])
@login_required
def project_signature_settings(project_id):
    """Project-scoped GX-SIG-04 signature-requirement configuration."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, PROJECT_EDIT_PERMISSION):
        abort(403)
    if request.method == "POST":
        return _save_project_signature_settings(project)
    from .signatures import (always_required_signature_rows,
                             configurable_signature_rows)
    return render_template(
        "tm/signature_settings.html", project=project,
        signature_rows=configurable_signature_rows(project),
        always_required_rows=always_required_signature_rows(),
        readonly=project.is_readonly)


def _posted_checkbox(form, field):
    posted = form.getlist(field)
    return bool(posted) and posted[-1] == "1"


def _project_options_ctx(project, form=None):
    """(key, label, enabled) triples for the project form."""
    from .models import PROJECT_OPTIONS, option_defaults
    defaults = option_defaults()
    rows = []
    from .signatures import SIGNATURE_OPTION_KEYS
    for key, label in PROJECT_OPTIONS:
        if key in SIGNATURE_OPTION_KEYS:
            continue  # governed on the dedicated audited signature-settings page
        if form is not None:
            enabled = _posted_checkbox(form, f"optform_{key}")
        elif project is not None:
            enabled = bool(getattr(project, key))
        else:
            enabled = defaults.get(key, True)
        rows.append((key, label, enabled))
    return rows


def _issue_connection_choices(project=None):
    """Active connections for ISS-02 assignment, plus the current assignment
    when it has since been deactivated so the form never silently drops it."""
    rows = TMIssueTrackerConnection.query.filter_by(active=True).order_by(
        TMIssueTrackerConnection.name).all()
    current_id = getattr(project, _FORM_ISSUE_CONNECTION, None) \
        if project is not None else None
    if current_id and all(row.id != current_id for row in rows):
        current = db.session.get(TMIssueTrackerConnection, current_id)
        if current is not None:
            rows.append(current)
    return rows


def _validate_issue_connection_assignment(form, project=None) \
        -> tuple[str, str]:
    """Return (connection_id, error) for the optional project assignment."""
    raw = (form.get(_FORM_ISSUE_CONNECTION) or "").strip()
    if not raw:
        return "", ""
    connection = db.session.get(TMIssueTrackerConnection, raw)
    unchanged = project is not None \
        and project.issue_tracker_connection_id == raw
    if connection is None or (not connection.active and not unchanged):
        return "", "Choose an active issue tracker connection."
    return connection.id, ""


def _validate_new_project_form(form):
    errors, field_errors = _validate_project_form(form)
    name = (form.get("name") or "").strip()
    code = (form.get("code") or "").strip().upper()
    # PRJ-02: name unique among active projects, code unique overall.
    clash = TMProject.query.filter(
        TMProject.name == name,
        TMProject.status.in_([TMProjectStatus.ACTIVE,
                              TMProjectStatus.ON_HOLD])).first()
    if clash:
        _add_field_error(errors, field_errors, "name",
                         "A project with this name already exists.")
    if TMProject.query.filter_by(code=code).first():
        _add_field_error(errors, field_errors, "code",
                         "This short code is already in use — codes are "
                         "never reused because identifiers embed them.")
    issue_connection_id, issue_error = \
        _validate_issue_connection_assignment(form)
    if issue_error:
        _add_field_error(errors, field_errors,
                         _FORM_ISSUE_CONNECTION, issue_error)
    return errors, issue_connection_id, field_errors


def _apply_new_project_options(project, form):
    # OPT-01/02: options come from the admin defaults; the creation form
    # may explicitly override them
    from .models import PROJECT_OPTIONS, option_defaults
    defaults = option_defaults()
    for key, _label in PROJECT_OPTIONS:
        posted = form.getlist(f"optform_{key}")
        if posted:
            setattr(project, key, posted[-1] == "1")
        else:
            setattr(project, key, defaults.get(key, True))
    tester_assigned = form.getlist(_FORM_TESTER_ASSIGNED)
    if tester_assigned:
        project.opt_tester_assigned_only = tester_assigned[-1] == "1"


def _create_project_from_form(form, issue_connection_id):
    name = (form.get("name") or "").strip()
    code = (form.get("code") or "").strip().upper()
    vis = (form.get(_FORM_VISIBILITY) or _VISIBILITY_PRIVATE)
    project = TMProject(
        code=code, name=name,
        description=(form.get(_FORM_DESCRIPTION) or "").strip(),
        visibility=(TMVisibility.INTERNAL if vis == "internal"
                    else TMVisibility.PRIVATE),
        owner=current_user.username,
        created_by=current_user.username,
        issue_tracker_connection_id=issue_connection_id or None,
    )
    _apply_new_project_options(project, form)
    for field in (_FORM_START_DATE, _FORM_END_DATE):
        raw = (form.get(field) or "").strip()
        if raw:
            setattr(project, field,
                    datetime.strptime(raw, _FORM_DATE_FORMAT).date())
    db.session.add(project)
    db.session.flush()
    # REQ-01 (delta): every project starts with a usable default
    # requirement specification; additional ones are optional.
    db.session.add(TMRequirementSpecification(
        project_id=project.id, title="Requirements",
        scope="Default requirement specification.",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by=current_user.username))
    # The creator is the first member with the manager role.
    db.session.add(TMProjectMember(
        project_id=project.id, user_id=current_user.id,
        project_role="test_manager",
        added_by=current_user.username))
    record_audit(current_user.username, "tm.project.created",
                 f"{project.code} {project.name}")
    flash(f"Project {project.name} created.", "info")
    return redirect(url_for(TM_PROJECT_DETAIL_ENDPOINT,
                            project_id=project.id))


def _project_form_values(project=None, form=None):
    fields = ("name", "code", _FORM_DESCRIPTION, _FORM_VISIBILITY,
              _FORM_ISSUE_CONNECTION, _FORM_START_DATE, _FORM_END_DATE)
    if form is not None:
        values = {field: (form.get(field) or "") for field in fields}
        values[_FORM_VISIBILITY] = (
            values[_FORM_VISIBILITY] or _VISIBILITY_PRIVATE).strip()
        values[_FORM_ISSUE_CONNECTION] = \
            values[_FORM_ISSUE_CONNECTION].strip()
        values["tester_assigned"] = _posted_checkbox(
            form, _FORM_TESTER_ASSIGNED)
        return values
    if project is None:
        return dict.fromkeys(fields, "") | {
            _FORM_VISIBILITY: _VISIBILITY_PRIVATE,
            "tester_assigned": False}
    visibility = getattr(project.visibility, "value", project.visibility)
    return {
        "name": project.name,
        "code": project.code,
        _FORM_DESCRIPTION: project.description,
        _FORM_VISIBILITY: visibility or _VISIBILITY_PRIVATE,
        _FORM_ISSUE_CONNECTION:
            str(project.issue_tracker_connection_id or ""),
        _FORM_START_DATE: project.start_date.isoformat()
        if project.start_date else "",
        _FORM_END_DATE: project.end_date.isoformat()
        if project.end_date else "",
        "tester_assigned": bool(project.opt_tester_assigned_only),
    }


def _render_project_form(project=None, form=None, errors=None,
                         field_errors=None, status=200):
    return render_template(
        "tm/project_form.html", project=project,
        include_tiptap=True,
        values=_project_form_values(project, form),
        errors=errors or [], field_errors=field_errors or {},
        project_options=_project_options_ctx(project, form),
        issue_connections=_issue_connection_choices(project)), status


@tm_bp.route("/projects/new", methods=["GET", "POST"])
@login_required
def project_new():
    """PRJ-01: create a TM project directly in the Test Management
    workspace — no TO project, no automation questions. This is the
    default path."""
    if not can(current_user, None, PROJECT_CREATE_PERMISSION):
        abort(403)
    if request.method == "POST":
        errors, issue_connection_id, field_errors = \
            _validate_new_project_form(request.form)
        if not errors:
            return _create_project_from_form(request.form, issue_connection_id)
        return _render_project_form(
            form=request.form, errors=errors, field_errors=field_errors,
            status=400)
    return _render_project_form()


@tm_bp.route("/projects/<project_id>")
@login_required
def project_detail(project_id):
    """Project dashboard (PRJ-10/UIX-12) with live milestone chips (MIL-06)."""
    project = _get_project_or_404(project_id)
    from .dashboard import project_dashboard_context
    from .milestones import milestone_chip_rows
    from .models import TMPlan, plan_visible_to
    plans = [p for p in TMPlan.query.filter_by(project_id=project.id)
             .order_by(TMPlan.identifier).all()
             if plan_visible_to(current_user, p)]
    milestone_chips = [c for c in milestone_chip_rows(project, plans)
                       if c["current"] is not None]
    dashboard = project_dashboard_context(project, plans, milestone_chips)
    from .link_svc import project_panel_tm
    return render_template("tm/project_detail.html", project=project,
                           milestone_chips=milestone_chips,
                           dashboard=dashboard,
                           link_panel=project_panel_tm(current_user, project))


def _validate_project_edit_form(project, form):
    errors, field_errors = _validate_project_form(form)
    name = (form.get("name") or "").strip()
    clash = TMProject.query.filter(
        TMProject.name == name, TMProject.id != project.id,
        TMProject.status.in_([TMProjectStatus.ACTIVE,
                              TMProjectStatus.ON_HOLD])).first()
    if clash:
        _add_field_error(errors, field_errors, "name",
                         "A project with this name already exists.")
    issue_connection_id, issue_error = \
        _validate_issue_connection_assignment(form, project)
    if issue_error:
        _add_field_error(errors, field_errors,
                         _FORM_ISSUE_CONNECTION, issue_error)
    new_code = (form.get("code") or "").strip().upper()
    return errors, new_code, issue_connection_id, field_errors


def _project_code_locked(project, new_code) -> bool:
    # The code is immutable once identifiers exist — identifiers embed it
    # (ID-01/PRJ-02).
    return new_code != project.code and bool(
        project.tc_seq or project.req_seq or project.plan_seq)


def _project_edit_code_errors(project, new_code):
    if new_code != project.code and TMProject.query.filter_by(
            code=new_code).first():
        return ["This short code is already in use."]
    return []


def _apply_project_edit_form(project, form, name, new_code,
                             issue_connection_id):
    project.code = new_code
    project.name = name
    project.description = (form.get(_FORM_DESCRIPTION) or "").strip()
    vis = (form.get(_FORM_VISIBILITY) or _VISIBILITY_PRIVATE)
    project.visibility = (TMVisibility.INTERNAL if vis == "internal"
                          else TMVisibility.PRIVATE)
    # OPT-01: project owner or Test Manager may toggle the options — nothing
    # is deleted by switching off
    from .models import PROJECT_OPTIONS
    from .signatures import SIGNATURE_OPTION_KEYS
    for key, _label in PROJECT_OPTIONS:
        if key in SIGNATURE_OPTION_KEYS:
            continue  # signature requirements only change through their audited settings surface
        vals = form.getlist(f"optform_{key}")
        if vals:
            setattr(project, key, vals[-1] == "1")
    vals = form.getlist(_FORM_TESTER_ASSIGNED)
    if vals:
        project.opt_tester_assigned_only = vals[-1] == "1"
    project.issue_tracker_connection_id = issue_connection_id or None
    for field in (_FORM_START_DATE, _FORM_END_DATE):
        raw = (form.get(field) or "").strip()
        setattr(project, field,
                datetime.strptime(raw, _FORM_DATE_FORMAT).date() if raw else None)
    record_audit(current_user.username, "tm.project.updated", project.code)
    flash("Project saved.", "info")
    return redirect(url_for(TM_PROJECT_DETAIL_ENDPOINT,
                            project_id=project.id))


@tm_bp.route("/projects/<project_id>/edit", methods=["GET", "POST"])
@login_required
def project_edit(project_id):
    project = _get_project_or_404(project_id)
    if not can(current_user, project, PROJECT_EDIT_PERMISSION):
        abort(403)
    if project.is_readonly:
        flash("Closed and archived projects are read-only — reopen or "
              "restore them first.", "error")
        return redirect(url_for(TM_PROJECT_DETAIL_ENDPOINT, project_id=project.id))
    if request.method == "POST":
        errors, new_code, issue_connection_id, field_errors = \
            _validate_project_edit_form(project, request.form)
        if not errors and _project_code_locked(project, new_code):
            flash("The short code cannot change once identifiers "
                  "exist — they embed it.", "error")
            return redirect(url_for("tm.project_edit",
                                    project_id=project.id))
        if not errors:
            for error in _project_edit_code_errors(project, new_code):
                _add_field_error(errors, field_errors, "code", error)
        if not errors:
            return _apply_project_edit_form(
                project, request.form,
                (request.form.get("name") or "").strip(), new_code,
                issue_connection_id)
        return _render_project_form(
            project, request.form, errors, field_errors, 400)
    return _render_project_form(project)


@tm_bp.route("/projects/<project_id>/status", methods=["POST"])
@login_required
def project_status(project_id):
    """PRJ-03 lifecycle transitions. Closing makes the project read-only;
    archiving hides it; both are reversible except deletion (PRJ-09)."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "project.archive"):
        abort(403)
    target = (request.form.get("status") or "").strip()
    mapping = {"active": TMProjectStatus.ACTIVE,
               "on_hold": TMProjectStatus.ON_HOLD,
               "closed": TMProjectStatus.CLOSED,
               "archived": TMProjectStatus.ARCHIVED}
    if target not in mapping:
        abort(400)
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "tm.object_status_changed", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id))
    old = project.status
    project.status = mapping[target]
    write_audit_record(
        current_user.username, "tm.project.status",
        f"{project.code}: {old.value} -> {target}", actor_user=current_user,
        object_type="project", object_id=project.id, project_id=project.id,
        reason=reason,
        changes={"status": {"old": old.value, "new": target}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Project is now {mapping[target].label}.", "info")
    return redirect(url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id))


@tm_bp.route("/projects/<project_id>/delete", methods=["POST"])
@login_required
def project_delete(project_id):
    """PRJ-09: only archived projects, only administrators, typing the
    project code to confirm, object counts shown beforehand, audited."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "project.delete"):
        abort(403)
    if project.status != TMProjectStatus.ARCHIVED:
        flash("Only archived projects can be deleted.", "error")
        return redirect(url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id))
    typed = (request.form.get("confirm_code") or "").strip().upper()
    if typed != project.code:
        flash("Type the project code exactly to confirm deletion.", "error")
        return redirect(url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id))
    if ElectronicSignature.query.filter_by(project_id=project.id).first() is not None:
        flash("This project contains electronic-signature evidence and cannot "
              "be hard-deleted; keep it archived so the signed records remain "
              "available.", "error")
        return redirect(url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        audit_reason = require_valid_reason(
            "tm.object_deleted", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_SETTINGS_ENDPOINT, project_id=project.id))
    code, name = project.code, project.name
    members = len(project.members)
    # STO-09: hard project deletion queues every TM byte object before the
    # metadata cascade commits. Queue rows carry destination/key outside
    # the project schema, so unreachable storage can be retried after the
    # project rows are gone rather than creating silent orphans.
    from .attachment_models import TMAttachment
    from .baseline_models import BASELINE_STORAGE_OBJECT, TMBaseline
    from .document_models import TMGeneratedDocument
    from .issue_models import TMIssueLink, TMIssueTrackerProjectMapping
    from .storage_jobs import (queue_storage_deletion,
                               retire_attachment_files, retire_document_file)
    TMIssueLink.query.filter_by(project_id=project.id).delete(
        synchronize_session=False)
    TMIssueTrackerProjectMapping.query.filter_by(project_id=project.id).delete(
        synchronize_session=False)
    TMSearchFilter.query.filter_by(project_id=project.id).delete(
        synchronize_session=False)
    retire_attachment_files(TMAttachment.query.filter_by(
        project_id=project.id, file_state="stored").all(),
        reason="project deleted")
    for document in TMGeneratedDocument.query.filter_by(
            project_id=project.id).all():
        retire_document_file(document)
    for baseline in TMBaseline.query.filter_by(
            project_id=project.id, storage_mode=BASELINE_STORAGE_OBJECT).all():
        if baseline.storage_path:
            queue_storage_deletion(baseline, "baseline")
    from .ers_svc import delete_requirement_source_state
    delete_requirement_source_state(project_id=project.id)
    db.session.delete(project)
    write_audit_record(
        current_user.username, "tm.project.deleted",
        f"{code} {name} ({members} members removed)", actor_user=current_user,
        object_type="project", object_id=project_id, project_id=project_id,
        reason=audit_reason,
        changes={"project": {"old": {"code": code, "name": name}, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Project {name} deleted permanently.", "info")
    return redirect(url_for("tm.projects"))


# ---------- membership (ACC-04) ----------


def _member_action_add(project, form):
    username = (form.get("username") or "").strip()
    user = User.query.filter_by(username=username).first()
    if user is None or not user.is_active:
        flash("No active user with that username.", "error")
        return
    if not effective_tm_access(user):
        flash("That user has no Arktos Drumlin access — an "
              "administrator can grant it on the user record.",
              "error")
        return
    if TMProjectMember.query.filter_by(
            project_id=project.id, user_id=user.id).first():
        flash("Already a member.", "error")
        return
    role = (form.get("project_role") or "").strip()
    role_choices = dict(membership_role_choices())
    valid_roles = set(role_choices)
    assigned_role = role if role in valid_roles else ""
    db.session.add(TMProjectMember(
        project_id=project.id, user_id=user.id,
        project_role=assigned_role,
        added_by=current_user.username))
    if assigned_role:
        audit_detail = (f"{user.username} added to project {project.code} "
                        f"as {role_choices[assigned_role]}.")
    else:
        audit_detail = (f"{user.username} added to project {project.code} "
                        "with their default role.")
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.member.added", audit_detail,
        actor_user=current_user, object_type="project_membership",
        object_id=f"{project.id}:{user.id}", project_id=project.id,
        reason=form.get("reason"),
        changes={"member": {"old": "", "new": user.username}},
        enforce_reason=True)
    db.session.commit()
    flash(f"{username} added to the project.", "info")


def _member_row_for_action(project, form):
    member_id = form.get("member_id", type=int)
    row = db.session.get(TMProjectMember, member_id)
    if row is not None and row.project_id == project.id:
        return row
    return None


def _member_action_remove(project, form):
    row = _member_row_for_action(project, form)
    if row is None:
        return
    uname = db.session.get(User, row.user_id)
    member_name = uname.username if uname else str(row.user_id)
    db.session.delete(row)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.member.removed",
        f"{member_name} removed from project {project.code}.",
        actor_user=current_user, object_type="project_membership",
        object_id=f"{project.id}:{row.user_id}", project_id=project.id,
        reason=form.get("reason"),
        changes={"member": {"old": member_name, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    flash("Member removed.", "info")


def _member_action_role(project, form):
    row = _member_row_for_action(project, form)
    role = (form.get("project_role") or "").strip()
    valid_roles = {r for r, _ in membership_role_choices()}
    if row is None or (role not in valid_roles and role != ""):
        return
    old_role = row.project_role or ""
    row.project_role = role
    uname = db.session.get(User, row.user_id)
    member_name = uname.username if uname else str(row.user_id)
    if role:
        role_label = dict(membership_role_choices())[role]
        audit_detail = (f"{member_name} project role in {project.code} "
                        f"changed to {role_label}.")
    else:
        audit_detail = (f"{member_name} project role in {project.code} "
                        "reset to their default role.")
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.member.role", audit_detail,
        actor_user=current_user, object_type="project_membership",
        object_id=f"{project.id}:{row.user_id}", project_id=project.id,
        reason=form.get("reason"),
        changes={"project_role": {"old": old_role, "new": role}},
        enforce_reason=True)
    db.session.commit()


def _save_member_plan_rows(row, form):
    from .models import TMMemberPlan
    TMMemberPlan.query.filter_by(member_id=row.id).delete()
    if row.plan_access != "selected":
        return
    for plan_id in form.getlist("plan_ids"):
        ov = (form.get(f"override_{plan_id}") or "")
        if ov not in ("", "tester", "test_designer",
                      "test_manager", "viewer"):
            ov = ""
        db.session.add(TMMemberPlan(
            member_id=row.id, plan_id=plan_id,
            role_override=ov))


def _member_action_plan_access(project, form):
    # ACC-30/31/33: managed by owner or Test Manager, audited
    row = _member_row_for_action(project, form)
    if row is None:
        return
    access = form.get("plan_access") or "all"
    old_access = row.plan_access
    row.plan_access = "selected" if access == "selected" else "all"
    _save_member_plan_rows(row, form)
    uname = db.session.get(User, row.user_id)
    member_name = uname.username if uname else str(row.user_id)
    access_label = ("selected test plans" if row.plan_access == "selected"
                    else "all test plans")
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "tm.member.plan_access",
        f"{member_name} plan access in {project.code} changed to "
        f"{access_label}.",
        actor_user=current_user, object_type="project_membership",
        object_id=f"{project.id}:{row.user_id}", project_id=project.id,
        reason=form.get("reason"),
        changes={"plan_access": {"old": old_access, "new": row.plan_access}},
        enforce_reason=True)
    db.session.commit()
    flash("Plan access saved.", "info")
    flash("Project role updated.", "info")


def _project_membership_rows(project):
    rows = []
    from .models import TMMemberPlan
    for member in project.members:
        user = db.session.get(User, member.user_id)
        selected = {r.plan_id: r.role_override for r in
                    TMMemberPlan.query.filter_by(member_id=member.id)}
        rows.append({"member": member, "user": user,
                     "selected_plans": selected})
    return rows


@tm_bp.route("/projects/<project_id>/members", methods=["GET", "POST"])
@login_required
def project_members(project_id):
    """Project membership management. A project owner/Test Manager may
    manage membership without being a system administrator — but can
    never touch system-level user fields (ACC-04)."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "members.manage"):
        abort(403)
    if project.is_readonly:
        flash("Read-only project — membership is frozen.", "error")
        return redirect(url_for(TM_PROJECT_DETAIL_ENDPOINT, project_id=project.id))
    if request.method == "POST":
        handlers = {
            "add": _member_action_add,
            "remove": _member_action_remove,
            "role": _member_action_role,
            "plan_access": _member_action_plan_access,
        }
        handler = handlers.get(request.form.get("action"))
        if handler is not None:
            action_event = {
                "add": "tm.member.added",
                "remove": "tm.member.removed",
                "role": "tm.member.role",
                "plan_access": "tm.member.plan_access",
            }[request.form.get("action")]
            from ..audit_catalogue import canonical_event_code
            from ..audit_foundation import AuditReasonRequired, require_valid_reason
            try:
                require_valid_reason(canonical_event_code(action_event),
                                     request.form.get("reason"))
            except AuditReasonRequired:
                flash("A reason of at least 10 characters is required for "
                      "membership and role changes.", "error")
                return redirect(url_for("tm.project_members",
                                        project_id=project.id))
            handler(project, request.form)
        return redirect(url_for("tm.project_members",
                                project_id=project.id))
    from .models import TMPlan
    plans = TMPlan.query.filter_by(project_id=project.id).order_by(
        TMPlan.created_at.desc()).all()
    return render_template("tm/members.html", project=project,
                           rows=_project_membership_rows(project),
                           plans=plans,
                           role_choices=membership_role_choices())
