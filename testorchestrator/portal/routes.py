"""Portal blueprint: projects, bindings, suites, plans, executions (§10).

Role model (§16), enforced server-side:
  Admin + Test Manager — definitions, bindings, schedules, execution
  Tester               — launch + cancel own executions, view reports
  PO                   — read-only results/evidence, no mutation/execution
Project scope is checked on every endpoint including artifact downloads
and log streams.
"""

import hashlib
import io
import json
import re
import mimetypes
import threading
from datetime import datetime, timedelta
from pathlib import Path

import os
from flask import (abort, current_app, flash,
                   redirect, render_template, request, Response,
                   send_file, session, url_for)
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf
from sqlalchemy.exc import IntegrityError

from .. import dispatch, gitsync
from ..capture import CAPTURE_CATEGORIES
from ..execution import (ApiToken, Artifact, CiIntegration, Collection, ArtifactStore, DiscoveredItem, Execution,
                         ExecutionState, FrameworkProject,
                         ImportSession, ReleaseItem, RuntimeConnection,
                       GitBinding, OutboxEvent,
                         Outcome, Plan, Project, Release,
                         Schedule, Suite, SuiteEntry, utcnow)
from ..extensions import db
from ..models import (Role, ReportDefinition, ReportSchedule, ReportRun, ReportShareLink,
                      SavedReportFilter, User, commit_audit_records,
                      record_audit)
from ..security import role_required
from . import portal_bp
from .. import results as results_mod
from ..repo_paths import canonical_repo_path, clean_repo_path
from ..discovery import FRAMEWORK_CHOICES, discover
from .forms import (BindingForm, FrameworkProjectForm, PlainForm,
                    ProjectForm, ScheduleForm, SuiteForm,
                    reject_url_password)

PORTAL_EDIT_REPORT_DEFINITION = 'portal.edit_report_definition'
PORTAL_FRAMEWORK_PROJECT_HTML = 'portal/framework_project.html'
INVALID_REPORT_CHART_DATA = 'Invalid report chart data'
PORTAL_COLLECTION_DETAIL = 'portal.collection_detail'
PORTAL_DISCOVERED_DETAIL = 'portal.discovered_detail'
REPORT_DEFINITION_EXPORT = 'report_definition.export'
PORTAL_EXECUTION_DETAIL = 'portal.execution_detail'
PORTAL_SUITE_EDIT_HTML = 'portal/suite_edit.html'
PORTAL_PROJECT_DETAIL = 'portal.project_detail'
PORTAL_RELEASE_DETAIL = 'portal.release_detail'
PORTAL_SUITE_DETAIL = 'portal.suite_detail'
PORTAL_AUTHOR_ITEM = 'portal.author_item'
PORTAL_FP_DETAIL = 'portal.fp_detail'
APPLICATION_ZIP = 'application/zip'
PORTAL_REPORTS = 'portal.reports'
REPORT_EXPORT = 'report.export'
TEXT_PLAIN = 'text/plain'
TEXT_HTML = 'text/html'
TEXT_CSV = 'text/csv'
PLAN = 'plan:'
REPO = 'repo:'

EDIT_ROLES = (Role.ADMIN, Role.TEST_MANAGER)
RUN_ROLES = (Role.ADMIN, Role.TEST_MANAGER, Role.TESTER)


def _dash_trend(qs, days: int = 14):
    """Daily passed/failed counts — bar-chart data like the main
    dashboard's chart_outcomes. Aggregated in SQL over the window —
    never a full-history scan into Python."""
    from collections import Counter
    from datetime import date, timedelta
    from sqlalchemy import func
    cutoff = utcnow() - timedelta(days=days)
    from ..dbcompat import datetime_bound
    rows = (qs.filter(Execution.created_at >= datetime_bound(cutoff))
              .with_entities(func.date(Execution.created_at),
                             Execution.outcome,
                             func.count(Execution.id))
              .group_by(func.date(Execution.created_at),
                        Execution.outcome).all())
    cp, cf = Counter(), Counter()
    for day, outcome, n in rows:
        if outcome == Outcome.PASSED:
            cp[day] += n
        elif outcome in (Outcome.FAILED, Outcome.INCOMPLETE):
            cf[day] += n
    out = []
    for i in range(days):
        day = (date.today() - timedelta(days=days - 1 - i)).isoformat()
        out.append({"day": day, "passed": cp.get(day, 0),
                    "failed": cf.get(day, 0)})
    return out


_SIDEBAR_PROJECT_MODEL_KEYS = (
    ("suite_id", Suite),
    ("coll_id", Collection),
    ("release_id", Release),
    ("execution_id", Execution),
    ("schedule_id", Schedule),
    ("binding_id", GitBinding),
    ("store_id", ArtifactStore),
    ("fp_id", FrameworkProject),
    ("item_id", DiscoveredItem),
    ("session_id", ImportSession),
)


def _sidebar_model_project(model, object_id):
    obj = db.session.get(model, object_id) if object_id else None
    if obj is None:
        return None
    project = getattr(obj, "project", None)
    if project is not None:
        return project
    project_id = getattr(obj, "project_id", "")
    return db.session.get(Project, project_id) if project_id else None


def _to_sidebar_project_candidate(view_args):
    """Resolve the owning Firn project for project-scoped browser routes."""
    project_id = view_args.get("project_id")
    if project_id:
        return db.session.get(Project, project_id)
    for key, model in _SIDEBAR_PROJECT_MODEL_KEYS:
        project = _sidebar_model_project(model, view_args.get(key))
        if project is not None:
            return project
    artifact_id = view_args.get("artifact_id")
    if artifact_id:
        artifact = db.session.get(Artifact, artifact_id)
        if artifact is not None and artifact.execution is not None:
            return artifact.execution.project
    return None


@portal_bp.app_context_processor
def _to_project_sidebar_context():
    """Selected Firn project identity for the shared sidebar header.

    Resolution is deliberately permission-checked here as well because error
    or module shell rendering must never expose project names before the
    owning route's access gate has completed.
    """
    try:
        endpoint = request.endpoint or ""
        if not endpoint.startswith("portal."):
            return {}
        if not current_user.is_authenticated:
            return {}
        project = _to_sidebar_project_candidate(request.view_args or {})
        if project is None or not current_user.project_allowed(project.id):
            return {}
        return {"to_project_nav": {
            "project": project,
            "overview_url": url_for(
                PORTAL_PROJECT_DETAIL, project_id=project.id),
            "project_code": "",
            "overview_active": endpoint == PORTAL_PROJECT_DETAIL,
        }}
    except Exception:
        return {}


def _project_or_404(project_id) -> Project:
    project = db.session.get(Project, project_id)
    if project is None:
        abort(404)
    if not current_user.project_allowed(project_id):
        abort(403)
    return project


def _execution_or_404(execution_id) -> Execution:
    ex = db.session.get(Execution, execution_id)
    if ex is None:
        abort(404)
    if not current_user.project_allowed(ex.project_id):
        abort(403)
    return ex


def _suite_hash(suite: Suite) -> str:
    content = json.dumps([
        {"case_ref": e.case_ref, "order": e.order, "enabled": e.enabled,
         "config": e.config_json}
        for e in suite.entries
    ], sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()


# ---------- reports ----------

_REPORT_TYPES = ("execution-summary", "trends", "failures",
                 "failure-analysis", "schedule-reliability", "utilization",
                 "target-results", "framework-comparison",
                 "audit-compliance", "traceability", "comparison", "custom")


_REPORT_TITLES = {
    "execution-summary": "Execution summary",
    "trends": "Pass-rate and duration trends",
    "failures": "Top failing and flaky tests",
    "failure-analysis": "Failure analysis",
    "schedule-reliability": "Schedule reliability",
    "utilization": "Runner/runtime utilization",
    "target-results": "Plan/suite/collection results",
    "framework-comparison": "Framework comparison",
    "audit-compliance": "Admin audit and compliance",
    "traceability": "Release traceability",
    "comparison": "Side-by-side filter comparison",
    "custom": "Custom report builder",
}


def _report_filters_from_source(source):
    return {
        "project_id": source.get("project_id", ""),
        "days": source.get("days", "30"),
        "from_date": source.get("from_date", ""),
        "to_date": source.get("to_date", ""),
        "framework": source.get("framework", ""),
        "framework_project_id": source.get("framework_project_id", ""),
        "state": source.get("state", ""),
        "outcome": source.get("outcome", ""),
        "suite_id": source.get("suite_id", ""),
        "plan_id": source.get("plan_id", ""),
        "collection_key": source.get("collection_key", ""),
        "runner_id": source.get("runner_id", ""),
        "runtime_id": source.get("runtime_id", ""),
        "schedule_id": source.get("schedule_id", ""),
        "environment": source.get("environment", ""),
        "source_ref": source.get("source_ref", ""),
        "source_sha": source.get("source_sha", ""),
        "release_id": source.get("release_id", ""),
        "user": source.get("user", ""),
        "trigger": source.get("trigger", ""),
        "tags": source.get("tags", ""),
    }


def _builder_sections_from_source(source):
    """Read repeated custom-builder section selections from GET/POST data."""
    if hasattr(source, "getlist"):
        return source.getlist("builder_section")
    value = source.get("builder_section", []) if source is not None else []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value] if value else []


class ReportBundle:
    """Named result of ``_compute_report``. Attribute access, not positional
    unpacking — adding a field can never silently misalign a caller again
    (the export-arity regression this replaces went unnoticed until the
    owner-mandated rerun)."""
    __slots__ = ("report", "csv_body", "csv_name", "figs",
                 "filters_a", "filters_b", "cmp_dropped")

    def __init__(self, report, csv_body, csv_name, figs,
                 filters_a, filters_b, cmp_dropped):
        self.report = report
        self.csv_body = csv_body
        self.csv_name = csv_name
        self.figs = figs
        self.filters_a = filters_a
        self.filters_b = filters_b
        self.cmp_dropped = cmp_dropped


def _compute_report(report_type, filters, source=None):
    """Compute the canonical report rows, CSV serialization and figure JSON."""
    source = source if source is not None else request.args
    from ..reporting.queries import (audit_compliance_csv,
                                     audit_compliance_report,
                                     execution_csv, execution_summary,
                                     failure_analysis_csv,
                                     failure_analysis_report,
                                     failure_csv, failure_report,
                                     framework_comparison_csv,
                                     framework_comparison_report,
                                     schedule_reliability_csv,
                                     schedule_reliability_report,
                                     target_results_csv, target_results_report,
                                     traceability_csv, traceability_report,
                                     trend_csv, trend_report,
                                     utilization_csv, utilization_report)
    filters_a = filters_b = {}
    figs = {}
    dropped_a, dropped_b = [], []
    if report_type == "trends":
        from .. import usertz as _utz
        from ..charts import (duration_trend, logical_outcome_trend,
                              pass_rate_trend)
        report = trend_report(current_user, filters,
                              tz=_utz.user_zone(current_user))
        figs = {
            "outcomes": logical_outcome_trend(report["outcome_trend"]),
            "pass_rate": pass_rate_trend(report["pass_rate"]),
            "duration": duration_trend(report["durations"]),
        }
        csv_body = trend_csv(report)
        csv_name = "testorchestrator-trend-report.csv"
    elif report_type == "failures":
        from .. import usertz as _utz
        from ..charts import failure_breakdown
        report = failure_report(current_user, filters,
                                tz=_utz.user_zone(current_user))
        figs = {"failures": failure_breakdown(report["chart_rows"])}
        csv_body = failure_csv(report)
        csv_name = "testorchestrator-failure-report.csv"
    elif report_type == "failure-analysis":
        from .. import usertz as _utz
        from ..charts import failure_kind_bars
        report = failure_analysis_report(current_user, filters,
                                         tz=_utz.user_zone(current_user))
        figs = {"failure_kinds": failure_kind_bars(report["rows"])}
        csv_body = failure_analysis_csv(report)
        csv_name = "testorchestrator-failure-analysis.csv"
    elif report_type == "traceability":
        from .. import usertz as _utz
        from ..charts import traceability_coverage_bars
        report = traceability_report(current_user, filters,
                                     tz=_utz.user_zone(current_user))
        figs = {"coverage": traceability_coverage_bars(report["status_counts"])}
        csv_body = traceability_csv(report)
        csv_name = "testorchestrator-traceability.csv"
    elif report_type == "audit-compliance":
        from .. import usertz as _utz
        from ..charts import audit_event_bars
        report = audit_compliance_report(current_user, filters,
                                         tz=_utz.user_zone(current_user))
        figs = {"audit_events": audit_event_bars(report["aggregates"])}
        csv_body = audit_compliance_csv(report)
        csv_name = "testorchestrator-audit-compliance.csv"
    elif report_type == "framework-comparison":
        from .. import usertz as _utz
        from ..charts import framework_outcome_bars
        report = framework_comparison_report(current_user, filters,
                                             tz=_utz.user_zone(current_user))
        figs = {"frameworks": framework_outcome_bars(report["rows"])}
        csv_body = framework_comparison_csv(report)
        csv_name = "testorchestrator-framework-comparison.csv"
    elif report_type == "target-results":
        from .. import usertz as _utz
        from ..charts import schedule_reliability_bars
        report = target_results_report(current_user, filters,
                                       tz=_utz.user_zone(current_user))
        figs = {"targets": schedule_reliability_bars(report["rows"])}
        csv_body = target_results_csv(report)
        csv_name = "testorchestrator-target-results.csv"
    elif report_type == "utilization":
        from .. import usertz as _utz
        from ..charts import utilization_bars
        report = utilization_report(current_user, filters,
                                    tz=_utz.user_zone(current_user))
        figs = {"utilization": utilization_bars(report["runner_rows"])}
        csv_body = utilization_csv(report)
        csv_name = "testorchestrator-utilization.csv"
    elif report_type == "schedule-reliability":
        from .. import usertz as _utz
        from ..charts import schedule_reliability_bars
        report = schedule_reliability_report(current_user, filters,
                                             tz=_utz.user_zone(current_user))
        figs = {"reliability": schedule_reliability_bars(report["rows"])}
        csv_body = schedule_reliability_csv(report)
        csv_name = "testorchestrator-schedule-reliability.csv"
    elif report_type == "custom":
        from .. import usertz as _utz
        from ..reporting.builder import compute_custom_report
        report, csv_body, figs = compute_custom_report(
            current_user, filters, _builder_sections_from_source(source),
            tz=_utz.user_zone(current_user))
        csv_name = "testorchestrator-custom-report.csv"
    elif report_type == "comparison":
        from .. import usertz as _utz
        from ..reporting.queries import comparison_csv, comparison_report
        filters_a, dropped_a = _comparison_filters("a", source)
        filters_b, dropped_b = _comparison_filters("b", source)
        report = comparison_report(current_user, filters_a, filters_b,
                                   tz=_utz.user_zone(current_user))
        csv_body = comparison_csv(report)
        csv_name = "testorchestrator-filter-comparison.csv"
    else:
        from .. import usertz as _utz
        report = execution_summary(current_user, filters,
                                   tz=_utz.user_zone(current_user))
        csv_body = execution_csv(report)
        csv_name = "testorchestrator-execution-summary.csv"
    if report_type == "comparison":
        cmp_dropped = {"a": dropped_a, "b": dropped_b}
    else:
        cmp_dropped = {"a": [], "b": []}
    return ReportBundle(report, csv_body, csv_name, figs, filters_a, filters_b, cmp_dropped)


def _release_category(total, counts, pending):
    if total == 0:
        return "empty"
    if counts.get("passed") and not pending:
        return "ready"
    return "not_ready"


def _active_report_definition():
    definition_id = (request.args.get("definition_id") or "").strip()
    if not definition_id:
        return None
    candidate = db.session.get(ReportDefinition, definition_id)
    if candidate is not None and _report_definition_visible(
            candidate, current_user):
        return candidate
    return None


def _comparison_filter_rows(filters_a, filters_b, report_type):
    rows_a = [{"key": key, "value": value}
              for key, value in
              (filters_a if report_type == "comparison" else {}).items()]
    rows_b = [{"key": key, "value": value}
              for key, value in
              (filters_b if report_type == "comparison" else {}).items()]
    if report_type == "comparison":
        rows_a.append({"key": "", "value": ""})
        rows_b.append({"key": "", "value": ""})
    return rows_a, rows_b


def _report_definition_config(report_type, filters, filters_a, filters_b,
                              report):
    if report_type == "comparison":
        config = {"report_type": report_type,
                  "filters": filters_a, "filters_b": filters_b}
    elif report_type == "custom":
        config = {"report_type": report_type, "filters": filters,
                  "builder_sections": report.get("selected_sections", [])}
    else:
        config = {"report_type": report_type, "filters": filters}
    return json.dumps(config, sort_keys=True)


def _runner_allowed_projects(runner):
    try:
        return set(json.loads(runner.allowed_projects or "[]"))
    except (TypeError, ValueError):
        return set()


def _visible_runners(visible_ids):
    from ..execution import Runner
    if not visible_ids:
        return []
    return [runner for runner in Runner.query.all()
            if not _runner_allowed_projects(runner) or
            _runner_allowed_projects(runner).intersection(visible_ids)]


def _visible_runtimes(visible_ids):
    runtimes = []
    for runtime in RuntimeConnection.query.all():
        try:
            allowed = set(json.loads(runtime.allowed_projects or "[]"))
        except (TypeError, ValueError):
            allowed = set()
        if not allowed or allowed.intersection(visible_ids):
            runtimes.append(runtime)
    return runtimes


def _visible_collection_options(visible_ids, encode_key):
    collections = []
    for item in DiscoveredItem.query.filter_by(kind="collection").all():
        if item.project_id in visible_ids:
            collections.append({
                "value": encode_key(item.binding_id, item.path),
                "name": item.name or item.path,
                "path": item.path,
                "framework": item.framework or "unknown",
            })
    return collections


def _visible_report_definition_groups():
    visible = [definition for definition in ReportDefinition.query.all()
               if _report_definition_visible(definition, current_user)]
    mine = sorted((definition for definition in visible
                   if definition.owner_username == current_user.username),
                  key=lambda definition: definition.name.lower())
    shared = sorted((definition for definition in visible
                     if definition.scope == "shared" and
                     definition.owner_username != current_user.username),
                    key=lambda definition: definition.name.lower())
    return mine, shared


@portal_bp.route("/reports")
@login_required
def reports():
    """Report previews + CSV exports (2.8.0 incremental slices)."""
    from ..reporting.queries import (collection_key_encode,
                                     tag_snapshot_state,
                                     visible_project_ids)
    report_type = request.args.get("report_type") or "execution-summary"
    if report_type not in _REPORT_TYPES:
        report_type = "execution-summary"
    filters = _report_filters_from_source(request.args)
    if report_type == "audit-compliance" and current_user.role != Role.ADMIN:
        abort(403)
    bundle = _compute_report(report_type, filters, request.args)
    report, csv_body, csv_name, figs = bundle.report, bundle.csv_body, bundle.csv_name, bundle.figs
    filters_a, filters_b, cmp_dropped = bundle.filters_a, bundle.filters_b, bundle.cmp_dropped
    active_definition = _active_report_definition()
    if request.args.get("format") == "csv":
        record_audit(current_user.username, REPORT_EXPORT,
                     f"{report_type}-csv rows={len(report['rows'])} "
                     f"total={report['total']}")
        if active_definition is not None:
            record_audit(current_user.username,
                         REPORT_DEFINITION_EXPORT, active_definition.id)
        return Response(
            csv_body, mimetype=TEXT_CSV,
            headers={"Content-Disposition":
                     f"attachment; filename={csv_name}"})
    comparison_rows_a, comparison_rows_b = _comparison_filter_rows(
        filters_a, filters_b, report_type)
    definition_config_json = _report_definition_config(
        report_type, filters, filters_a, filters_b, report)
    visible_ids = set(visible_project_ids(current_user))
    visible_runners = _visible_runners(visible_ids)
    visible_runtimes = _visible_runtimes(visible_ids)
    collections = _visible_collection_options(visible_ids,
                                              collection_key_encode)
    my_report_definitions, shared_report_definitions = \
        _visible_report_definition_groups()
    from ..reporting.builder import builder_section_options
    return render_template(
        "portal/reports.html", report=report, report_type=report_type,
        figs=figs, filters=filters,
        tag_snapshot_state=tag_snapshot_state,
        comparison_keys=_REPORT_FILTER_KEYS,
        comparison_rows_a=comparison_rows_a,
        comparison_rows_b=comparison_rows_b,
        comparison_dropped=cmp_dropped,
        projects=sorted((project for project in Project.query.all()
                         if project.id in visible_ids),
                        key=lambda project: project.name.lower()),
        states=[state.value for state in ExecutionState],
        outcomes=[outcome.value for outcome in Outcome],
        suites=sorted((suite for suite in Suite.query.all()
                       if suite.project_id in visible_ids),
                      key=lambda suite: suite.name.lower()),
        runners=sorted(visible_runners, key=lambda runner: runner.name.lower()),
        runtimes=sorted(visible_runtimes,
                        key=lambda runtime: runtime.name.lower()),
        plans=sorted((plan for plan in Plan.query.all()
                      if plan.project_id in visible_ids),
                     key=lambda plan: plan.name.lower()),
        collections=sorted(collections,
                           key=lambda item: item["name"].lower()),
        schedules=sorted((schedule for schedule in Schedule.query.all()
                          if schedule.project_id in visible_ids),
                         key=lambda schedule: schedule.name.lower()),
        frameworks=FRAMEWORK_CHOICES,
        framework_projects=sorted((fp for fp in FrameworkProject.query.all()
                                   if fp.project_id in visible_ids),
                                  key=lambda fp: fp.name.lower()),
        releases=sorted((release for release in Release.query.all()
                         if release.project_id in visible_ids),
                        key=lambda release: release.name.lower()),
        saved_filters=SavedReportFilter.query.filter_by(
            username=current_user.username).order_by(
                SavedReportFilter.name).all(),
        my_report_definitions=my_report_definitions,
        shared_report_definitions=shared_report_definitions,
        active_definition=active_definition,
        definition_config_json=definition_config_json,
        builder_section_options=builder_section_options(current_user),
        builder_selected_sections=report.get("selected_sections", []),
        csrf_token_value=generate_csrf(),
        plain_form=PlainForm())



def _export_dependency_guard(import_error, fmt):
    """Missing export dependencies are a deployment/incomplete-install
    condition, never an opaque 500: audit honestly and return a clean 503
    with an actionable message."""
    record_audit(current_user.username, REPORT_EXPORT,
                 f"{fmt} unavailable: missing dependency {import_error}")
    abort(503, description=(
        f"{fmt.upper()} export is unavailable because an export dependency "
        f"failed to import ({import_error}). The installation is incomplete "
        "or corrupted — reinstall or repair the application packages. This "
        "incident was audited."))


def _export_resource_failure(report_type, output_format, exc):
    """Missing/corrupt packaged export resources are operational failures,
    not generic Flask HTML 500s and not misleading chart-data errors."""
    record_audit(current_user.username, REPORT_EXPORT,
                 f"{report_type}-{output_format} export resource failure: {exc}")
    abort(Response(
        "Report export generation failed; no partial export was generated. "
        f"Cause: {exc}\n", status=500, mimetype=TEXT_PLAIN))


def _server_rendered_chart_images(figs, report_type, output_format):
    """Render the report's canonical Plotly figures on the server.

    Export output must either contain the charts the report definition
    produces or fail explicitly.  Browser-submitted images are no longer part
    of the trust or correctness path.
    """
    try:
        from ..reporting.chart_render import render_plotly_pngs
        return render_plotly_pngs(figs)
    except RuntimeError as exc:
        record_audit(current_user.username, REPORT_EXPORT,
                     f"{report_type}-{output_format} chart rendering failed: {exc}")
        abort(Response(
            "Report chart rendering failed; no chartless export was generated. "
            f"Cause: {exc}\n", status=500, mimetype=TEXT_PLAIN))


def _chart_no_data_note(figs, expected_charts):
    del expected_charts  # every figure slot is represented, including no-data
    if figs and not any(fig and fig != "null" for fig in figs.values()):
        return ("No chart data matches the selected report filters. "
                "The data table remains authoritative.")
    return None


@portal_bp.route("/reports/export/pdf", methods=["POST"])
@login_required
def export_report_pdf():
    """On-demand PDF export with server-rendered Plotly charts."""
    if not PlainForm().validate_on_submit():
        abort(400)
    report_type = request.form.get("report_type") or "execution-summary"
    if report_type not in _REPORT_TYPES:
        report_type = "execution-summary"
    if report_type == "audit-compliance" and current_user.role != Role.ADMIN:
        abort(403)
    filters = _report_filters_from_source(request.form)
    bundle = _compute_report(
        report_type, filters, request.form)
    report, csv_body, figs = bundle.report, bundle.csv_body, bundle.figs
    report["title"] = _REPORT_TITLES.get(report_type, report_type)
    expected_charts = len(figs or {})
    active_definition = None
    active_definition_id = (request.form.get("definition_id") or "").strip()
    if active_definition_id:
        candidate = db.session.get(ReportDefinition, active_definition_id)
        if candidate is not None and _report_definition_visible(
                candidate, current_user):
            active_definition = candidate
    chart_note = _chart_no_data_note(figs, expected_charts)
    try:
        from ..reporting.exports import ExportResourceError, build_pdf
    except ImportError as _dep_exc:
        _export_dependency_guard(_dep_exc, "pdf")
    from .. import usertz as _utz
    try:
        rendered_charts = _server_rendered_chart_images(
            figs, report_type, "pdf")
        pdf_bytes, export_meta = build_pdf(
            report_type, csv_body, report,
            list(rendered_charts.values()),
            _utz.user_zone(current_user), expected_charts=expected_charts,
            chart_note=chart_note)
    except ExportResourceError as exc:
        _export_resource_failure(report_type, "pdf", exc)
    except ValueError as exc:
        record_audit(current_user.username, REPORT_EXPORT,
                     f"{report_type}-pdf invalid chart data: {exc}")
        abort(400, description=INVALID_REPORT_CHART_DATA)
    record_audit(current_user.username, REPORT_EXPORT,
                 f"{report_type}-pdf rows={len(report['rows'])} "
                 f"total={report['total']} charts={len(export_meta['charts'])}")
    if active_definition is not None:
        record_audit(current_user.username,
                     REPORT_DEFINITION_EXPORT, active_definition.id)
    filename = f"testorchestrator-{report_type}-report.pdf"
    return send_file(io.BytesIO(pdf_bytes), mimetype="application/pdf",
                     as_attachment=True, download_name=filename)


@portal_bp.route("/reports/export/docx", methods=["POST"])
@login_required
def export_report_docx():
    """On-demand DOCX export with server-rendered Plotly charts."""
    if not PlainForm().validate_on_submit():
        abort(400)
    report_type = request.form.get("report_type") or "execution-summary"
    if report_type not in _REPORT_TYPES:
        report_type = "execution-summary"
    if report_type == "audit-compliance" and current_user.role != Role.ADMIN:
        abort(403)
    filters = _report_filters_from_source(request.form)
    bundle = _compute_report(
        report_type, filters, request.form)
    report, csv_body, figs = bundle.report, bundle.csv_body, bundle.figs
    report["title"] = _REPORT_TITLES.get(report_type, report_type)
    expected_charts = len(figs or {})
    active_definition = None
    active_definition_id = (request.form.get("definition_id") or "").strip()
    if active_definition_id:
        candidate = db.session.get(ReportDefinition, active_definition_id)
        if candidate is not None and _report_definition_visible(
                candidate, current_user):
            active_definition = candidate
    chart_note = _chart_no_data_note(figs, expected_charts)
    try:
        from ..reporting.exports import ExportResourceError, build_docx
    except ImportError as _dep_exc:
        _export_dependency_guard(_dep_exc, "docx")
    from .. import usertz as _utz
    try:
        rendered_charts = _server_rendered_chart_images(
            figs, report_type, "docx")
        docx_bytes, export_meta = build_docx(
            report_type, csv_body, report,
            list(rendered_charts.values()),
            _utz.user_zone(current_user), expected_charts=expected_charts,
            chart_note=chart_note)
    except ExportResourceError as exc:
        _export_resource_failure(report_type, "docx", exc)
    except ValueError as exc:
        record_audit(current_user.username, REPORT_EXPORT,
                     f"{report_type}-docx invalid chart data: {exc}")
        abort(400, description=INVALID_REPORT_CHART_DATA)
    record_audit(current_user.username, REPORT_EXPORT,
                 f"{report_type}-docx rows={len(report['rows'])} "
                 f"total={report['total']} charts={len(export_meta['charts'])}")
    if active_definition is not None:
        record_audit(current_user.username,
                     REPORT_DEFINITION_EXPORT, active_definition.id)
    filename = f"testorchestrator-{report_type}-report.docx"
    return send_file(
        io.BytesIO(docx_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=True, download_name=filename)


@portal_bp.route("/reports/export/xlsx", methods=["POST"])
@login_required
def export_report_xlsx():
    """On-demand XLSX export using native Excel charts where possible."""
    if not PlainForm().validate_on_submit():
        abort(400)
    report_type = request.form.get("report_type") or "execution-summary"
    if report_type not in _REPORT_TYPES:
        report_type = "execution-summary"
    if report_type == "audit-compliance" and current_user.role != Role.ADMIN:
        abort(403)
    filters = _report_filters_from_source(request.form)
    bundle = _compute_report(
        report_type, filters, request.form)
    report, csv_body, figs = bundle.report, bundle.csv_body, bundle.figs
    report["title"] = _REPORT_TITLES.get(report_type, report_type)
    expected_charts = len(figs or {})
    active_definition = None
    active_definition_id = (request.form.get("definition_id") or "").strip()
    if active_definition_id:
        candidate = db.session.get(ReportDefinition, active_definition_id)
        if candidate is not None and _report_definition_visible(
                candidate, current_user):
            active_definition = candidate
    try:
        from ..reporting.exports import ExportResourceError, build_xlsx
    except ImportError as _dep_exc:
        _export_dependency_guard(_dep_exc, "xlsx")
    from .. import usertz as _utz
    try:
        keyed_charts = _server_rendered_chart_images(
            figs, report_type, "xlsx")
        xlsx_bytes, export_meta = build_xlsx(
            report_type, csv_body, report, figs, keyed_charts,
            _utz.user_zone(current_user), expected_charts=expected_charts)
    except ExportResourceError as exc:
        _export_resource_failure(report_type, "xlsx", exc)
    except ValueError as exc:
        record_audit(current_user.username, REPORT_EXPORT,
                     f"{report_type}-xlsx invalid chart data: {exc}")
        abort(400, description=INVALID_REPORT_CHART_DATA)
    record_audit(current_user.username, REPORT_EXPORT,
                 f"{report_type}-xlsx rows={len(report['rows'])} "
                 f"total={report['total']} native_charts={export_meta['native_charts']} "
                 f"chart_images={export_meta['embedded_chart_images']}")
    if active_definition is not None:
        record_audit(current_user.username,
                     REPORT_DEFINITION_EXPORT, active_definition.id)
    filename = f"testorchestrator-{report_type}-report.xlsx"
    return send_file(
        io.BytesIO(xlsx_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True, download_name=filename)



_REPORT_FILTER_KEYS = ("project_id", "days", "from_date", "to_date", "state",
                       "outcome", "suite_id", "runner_id", "schedule_id",
                       "framework", "framework_project_id", "environment",
                       "source_ref", "source_sha", "release_id", "user",
                       "trigger", "tags", "plan_id", "collection_key",
                       "runtime_id")


def _clean_report_filters_with_dropped(raw):
    """Whitelist/size-limit filters and report unsupported keys honestly."""
    dropped = []
    if not isinstance(raw, dict):
        return {}, ["malformed filter object"]
    for key in raw:
        if key not in _REPORT_FILTER_KEYS:
            dropped.append(str(key)[:80])
    clean = {}
    for key in _REPORT_FILTER_KEYS:
        value = str((raw or {}).get(key, ""))[:1024].strip()
        if value:
            clean[key] = value
    return clean, dropped


def _clean_report_filters(raw):
    """Whitelist and size-limit saved report filter values."""
    clean, _dropped = _clean_report_filters_with_dropped(raw)
    return clean


def _comparison_filters(prefix, source=None):
    """Read one structured comparison filter set from key/value rows.

    Returns (filters, disclosures): unsupported keys are dropped honestly —
    silently vanishing rows were the rendered-row/filter mismatch defect:
    the builder re-rendered a state that no longer matched what the user
    submitted, with no indication why. Duplicate dimension rows collapse
    last-wins (the dict filter model) and that collapse is disclosed too.
    Legacy opaque query strings are still accepted as a compatibility fallback.
    """
    source = source if source is not None else request.args
    disclosures = []
    keys = source.getlist(prefix + "_key")[:16]
    values = source.getlist(prefix + "_value")[:16]
    raw = {}
    for key, value in zip(keys, values):
        if not key:
            continue
        if key not in _REPORT_FILTER_KEYS:
            disclosures.append(key)
            continue
        if not value.strip():
            continue
        if key in raw:
            disclosures.append(f"duplicate {key} rows collapsed — last value kept")
        raw[key] = value
    if raw:
        clean, dropped = _clean_report_filters_with_dropped(raw)
        disclosures.extend(dropped)
    else:
        # Backward-compatible parsing for links saved before the visual builder.
        from urllib.parse import parse_qsl
        legacy = source.get("compare_" + prefix, "")
        pairs = parse_qsl(str(legacy or "")[:1024], keep_blank_values=False)
        clean, dropped = _clean_report_filters_with_dropped(dict(pairs[-32:]))
        disclosures.extend(dropped)
    clean.setdefault("days", "30")
    return clean, disclosures


def _report_definition_visible(definition, user):
    """Shared means signed-in users only; private means owner only."""
    if definition.scope == "shared":
        return True
    return (definition.scope == "private" and
            definition.owner_username == user.username)


def _report_definition_editable(definition, user):
    return (definition.owner_username == user.username or
            user.role == Role.ADMIN)


def _clean_definition_config_details(raw):
    """Validate definition config and return (config, dropped disclosures)."""
    dropped = []
    if not isinstance(raw, dict):
        raw = {}
        dropped.append("malformed definition object")
    report_type = str(raw.get("report_type") or "execution-summary")
    if report_type not in _REPORT_TYPES:
        dropped.append(f"unsupported report type {report_type[:80]!r}")
        report_type = "execution-summary"
    filters, filter_dropped = _clean_report_filters_with_dropped(
        raw.get("filters") or {})
    dropped.extend(f"filters.{key}" for key in filter_dropped)
    filters.setdefault("days", "30")
    config = {"report_type": report_type, "filters": filters}
    if report_type == "comparison":
        filters_b, dropped_b = _clean_report_filters_with_dropped(
            raw.get("filters_b") or {})
        dropped.extend(f"filters_b.{key}" for key in dropped_b)
        filters_b.setdefault("days", "30")
        config["filters_b"] = filters_b
    elif raw.get("filters_b") is not None:
        dropped.append("filters_b (not used outside comparison)")
    if report_type == "custom":
        from ..reporting.builder import normalize_builder_sections
        raw_sections = raw.get("builder_sections")
        if raw_sections is None:
            raw_sections = []
        if not isinstance(raw_sections, (list, tuple)):
            dropped.append("builder_sections (malformed)")
            raw_sections = []
        sections, dropped_sections = normalize_builder_sections(
            raw_sections, include_admin=True)
        config["builder_sections"] = sections
        dropped.extend(f"builder_sections.{key}" for key in dropped_sections)
    elif raw.get("builder_sections") is not None:
        dropped.append("builder_sections (not used outside custom reports)")
    return config, dropped


def _clean_definition_config(raw):
    config, _dropped = _clean_definition_config_details(raw)
    return config


def _stored_definition_config_details(definition):
    try:
        raw = json.loads(definition.config_json or "{}")
    except (TypeError, ValueError):
        config, dropped = _clean_definition_config_details(
            {"report_type": definition.report_type})
        return config, ["malformed definition JSON"] + dropped
    return _clean_definition_config_details(raw)


def _definition_query_string(definition):
    from urllib.parse import urlencode
    config, _dropped = _stored_definition_config_details(definition)
    report_type = (definition.report_type
                   if definition.report_type in _REPORT_TYPES
                   else "execution-summary")
    params = [("report_type", report_type),
              ("definition_id", definition.id)]
    if report_type == "comparison":
        for key, value in config["filters"].items():
            params.extend((("a_key", key), ("a_value", value)))
        for key, value in config.get("filters_b", {}).items():
            params.extend((("b_key", key), ("b_value", value)))
    elif report_type == "custom":
        params.extend(sorted(config["filters"].items()))
        params.extend(("builder_section", section)
                      for section in config.get("builder_sections", []))
    else:
        params.extend(sorted(config["filters"].items()))
    return urlencode(params)


def _definition_form_config():
    """Parse posted config JSON; returns (config, dropped, malformed)."""
    try:
        raw = json.loads(request.form.get("config_json") or "{}")
    except (TypeError, ValueError):
        return None, ["malformed definition JSON"], True
    config, dropped = _clean_definition_config_details(raw)
    return config, dropped, False


def _unique_copy_name(username, base):
    stem = ("Copy of " + base)[:112]
    candidate = stem[:128]
    n = 2
    while ReportDefinition.query.filter_by(
            owner_username=username, name=candidate).first() is not None:
        suffix = f" ({n})"
        candidate = (stem[:128 - len(suffix)] + suffix)
        n += 1
    return candidate


@portal_bp.route("/reports/definitions/save", methods=["POST"])
@login_required
def save_report_definition():
    """Create a private/shared definition; never overwrite implicitly."""
    if not PlainForm().validate_on_submit():
        abort(400)
    name = (request.form.get("definition_name") or "").strip()[:128]
    description = (request.form.get("description") or "").strip()[:1000]
    scope = (request.form.get("scope") or "private").strip()
    if not name:
        flash("Report definition name is required.", "error")
        return redirect(url_for(PORTAL_REPORTS))
    if scope not in ("private", "shared"):
        abort(400)
    if ReportDefinition.query.filter_by(
            owner_username=current_user.username, name=name).first():
        flash("A report definition with that name already exists; use save a copy or rename it.", "error")
        return redirect(url_for(PORTAL_REPORTS))
    config, dropped, malformed = _definition_form_config()
    if malformed:
        flash("Report definition was not saved: malformed JSON configuration.", "error")
        return redirect(url_for(PORTAL_REPORTS))
    report_type = config["report_type"]
    definition = ReportDefinition(owner_username=current_user.username,
                                  name=name)
    definition.description = description
    definition.report_type = report_type
    definition.scope = scope
    definition.config_json = json.dumps(config, sort_keys=True)
    db.session.add(definition)
    audit_rows = [record_audit(
        current_user.username, "report_definition.created",
        f"{definition.id} scope={scope}", commit=False)]
    if scope == "shared":
        audit_rows.append(record_audit(
            current_user.username, "report_definition.published",
            definition.id, commit=False))
    commit_audit_records(audit_rows)
    if dropped:
        flash("Some unsupported saved filters were dropped: " +
              ", ".join(dropped[:8]), "warning")
    flash(f"Saved report definition '{name}'.", "success")
    return redirect(url_for(PORTAL_REPORTS))


@portal_bp.route("/reports/definitions/<definition_id>/apply")
@login_required
def apply_report_definition(definition_id):
    """Open a definition; execution-time project scoping still applies."""
    definition = db.session.get(ReportDefinition, definition_id)
    if definition is None or not _report_definition_visible(definition,
                                                            current_user):
        abort(404)
    _config, dropped = _stored_definition_config_details(definition)
    if dropped:
        flash("Some saved filters were dropped because they are unsupported: "
              + ", ".join(dropped[:8]), "warning")
    return redirect(url_for(PORTAL_REPORTS) + "?" +
                    _definition_query_string(definition))


@portal_bp.route("/reports/definitions/<definition_id>/update", methods=["POST"])
@login_required
def update_report_definition(definition_id):
    """Replace an editable definition's filter configuration."""
    if not PlainForm().validate_on_submit():
        abort(400)
    definition = db.session.get(ReportDefinition, definition_id)
    if definition is None or (
            not _report_definition_visible(definition, current_user) and
            not _report_definition_editable(definition, current_user)):
        abort(404)
    if not _report_definition_editable(definition, current_user):
        abort(403)
    config, dropped, malformed = _definition_form_config()
    if malformed:
        flash("Report definition was not updated: malformed JSON configuration.", "error")
        return redirect(url_for(PORTAL_REPORTS))
    definition.report_type = config["report_type"]
    definition.config_json = json.dumps(config, sort_keys=True)
    record_audit(current_user.username, "report_definition.edited",
                 definition.id)
    if dropped:
        flash("Some unsupported saved filters were dropped: " +
              ", ".join(dropped[:8]), "warning")
    flash(f"Updated report definition '{definition.name}'.", "success")
    return redirect(url_for(PORTAL_REPORTS) + "?" +
                    _definition_query_string(definition))


def _update_report_definition(definition):
    if not PlainForm().validate_on_submit():
        abort(400)
    name = (request.form.get("name") or "").strip()[:128]
    scope = (request.form.get("scope") or "private").strip()
    edit_url = url_for(PORTAL_EDIT_REPORT_DEFINITION,
                       definition_id=definition.id)
    if not name:
        flash("Report definition name is required.", "error")
        return redirect(edit_url)
    if scope not in ("private", "shared"):
        abort(400)
    existing = ReportDefinition.query.filter_by(
        owner_username=definition.owner_username, name=name).first()
    if existing is not None and existing.id != definition.id:
        flash("The owner already has a report definition with that name.", "error")
        return redirect(edit_url)
    was_shared = definition.scope == "shared"
    definition.name = name
    definition.description = (request.form.get("description") or "").strip()[:1000]
    definition.scope = scope
    from ..audit_foundation import write_audit_record
    if scope == "shared" and not was_shared:
        write_audit_record(current_user.username,
                           "report_definition.published", definition.id)
    write_audit_record(current_user.username, "report_definition.edited",
                       definition.id)
    db.session.commit()
    flash("Report definition updated.", "success")
    return redirect(url_for(PORTAL_REPORTS))


@portal_bp.route("/reports/definitions/<definition_id>/edit", methods=["GET", "POST"])
@login_required
def edit_report_definition(definition_id):
    """Rename/edit metadata and publish/unpublish an editable definition."""
    definition = db.session.get(ReportDefinition, definition_id)
    if definition is None or (
            not _report_definition_visible(definition, current_user) and
            not _report_definition_editable(definition, current_user)):
        abort(404)
    if not _report_definition_editable(definition, current_user):
        abort(403)
    if request.method == "POST":
        return _update_report_definition(definition)
    links = ReportShareLink.query.filter_by(definition_id=definition.id).order_by(
        ReportShareLink.created_at.desc()).all()
    schedules = ReportSchedule.query.filter_by(definition_id=definition.id).order_by(
        ReportSchedule.created_at.desc()).all()
    runs = ReportRun.query.filter_by(definition_id=definition.id).order_by(
        ReportRun.created_at.desc()).limit(20).all()
    return render_template("portal/report_definition_edit.html",
                           definition=definition, share_links=links,
                           schedules=schedules, report_runs=runs,
                           plain_form=PlainForm())


def _share_token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@portal_bp.route("/reports/definitions/<definition_id>/share-links/create", methods=["POST"])
@login_required
def create_report_share_link(definition_id):
    """Create an expiring signed-in-user share grant; token shown once."""
    if not PlainForm().validate_on_submit():
        abort(400)
    definition = db.session.get(ReportDefinition, definition_id)
    if definition is None or (
            not _report_definition_visible(definition, current_user) and
            not _report_definition_editable(definition, current_user)):
        abort(404)
    if not _report_definition_editable(definition, current_user):
        abort(403)
    try:
        hours = int(request.form.get("expires_hours") or "168")
    except ValueError:
        hours = 168
    hours = min(2160, max(1, hours))  # 1 hour through 90 days
    import secrets
    token = secrets.token_urlsafe(32)
    link = ReportShareLink(
        definition_id=definition.id,
        owner_username=definition.owner_username,
        token_hash=_share_token_hash(token),
        expires_at=utcnow() + timedelta(hours=hours))
    db.session.add(link)
    record_audit(current_user.username, "report_share_link.created",
                 f"{link.id} definition={definition.id}")
    flash("Share link (shown once): " +
          url_for("portal.open_report_share_link", token=token,
                  _external=True), "success")
    return redirect(url_for(PORTAL_EDIT_REPORT_DEFINITION,
                            definition_id=definition.id))


@portal_bp.route("/reports/shared/<token>")
@login_required
def open_report_share_link(token):
    """Open an unexpired signed-in-user share link and audit access."""
    link = ReportShareLink.query.filter_by(
        token_hash=_share_token_hash(token)).first()
    if link is None:
        abort(404)
    now = utcnow()
    if link.revoked_at is not None:
        record_audit(current_user.username, "report_share_link.denied",
                     f"{link.id} revoked")
        abort(410)
    expires = link.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=now.tzinfo)
    if expires <= now:
        record_audit(current_user.username, "report_share_link.denied",
                     f"{link.id} expired")
        abort(410)
    definition = db.session.get(ReportDefinition, link.definition_id)
    if definition is None:
        abort(404)
    link.last_accessed_at = now
    link.access_count = (link.access_count or 0) + 1
    record_audit(current_user.username, "report_share_link.accessed",
                 f"{link.id} definition={definition.id}")
    return redirect(url_for(PORTAL_REPORTS) + "?" +
                    _definition_query_string(definition))


@portal_bp.route("/reports/share-links/<link_id>/revoke", methods=["POST"])
@login_required
def revoke_report_share_link(link_id):
    if not PlainForm().validate_on_submit():
        abort(400)
    link = db.session.get(ReportShareLink, link_id)
    if link is None:
        abort(404)
    definition = db.session.get(ReportDefinition, link.definition_id)
    if definition is None or not _report_definition_editable(definition,
                                                             current_user):
        abort(404)
    if link.revoked_at is None:
        link.revoked_at = utcnow()
    record_audit(current_user.username, "report_share_link.revoked", link.id)
    flash("Share link revoked.", "info")
    return redirect(url_for(PORTAL_EDIT_REPORT_DEFINITION,
                            definition_id=definition.id))


@portal_bp.route("/reports/definitions/<definition_id>/schedules/create", methods=["POST"])
@login_required
def create_report_schedule(definition_id):
    if not PlainForm().validate_on_submit():
        abort(400)
    definition = db.session.get(ReportDefinition, definition_id)
    if definition is None or not _report_definition_editable(definition, current_user):
        abort(404)
    try:
        minutes = int(request.form.get("interval_minutes") or "1440")
    except ValueError:
        minutes = 1440
    minutes = min(10080, max(15, minutes))
    output_format = request.form.get("format") or "csv"
    if output_format not in {"csv", "xlsx", "pdf", "docx"}:
        output_format = "csv"
    sched = ReportSchedule(definition_id=definition.id,
                           owner_username=definition.owner_username,
                           interval_minutes=minutes,
                           next_run_at=utcnow() + timedelta(minutes=minutes),
                           format=output_format)
    db.session.add(sched)
    db.session.flush()
    record_audit(current_user.username, "report_schedule.created", sched.id)
    flash(f"{output_format.upper()} report schedule created.", "success")
    return redirect(url_for(PORTAL_EDIT_REPORT_DEFINITION, definition_id=definition.id))


@portal_bp.route("/reports/schedules/<schedule_id>/delete", methods=["POST"])
@login_required
def delete_report_schedule(schedule_id):
    if not PlainForm().validate_on_submit():
        abort(400)
    sched = db.session.get(ReportSchedule, schedule_id)
    if sched is None:
        abort(404)
    definition = db.session.get(ReportDefinition, sched.definition_id)
    if definition is None or not _report_definition_editable(definition, current_user):
        abort(404)
    did = sched.definition_id
    root = Path(current_app.instance_path).resolve()
    for run in ReportRun.query.filter_by(schedule_id=sched.id).all():
        if run.file_path:
            path = (root / run.file_path).resolve()
            if root in path.parents and path.is_file():
                path.unlink()
        db.session.delete(run)
    db.session.delete(sched)
    record_audit(current_user.username, "report_schedule.deleted", schedule_id)
    return redirect(url_for(PORTAL_EDIT_REPORT_DEFINITION, definition_id=did))


@portal_bp.route("/reports/runs/<run_id>/download")
@login_required
def download_report_run(run_id):
    run = db.session.get(ReportRun, run_id)
    if run is None or (run.owner_username != current_user.username
                       and current_user.role != Role.ADMIN):
        abort(404)
    if run.status == "expired":
        flash("This generated report file was removed by retention pruning "
              f"({run.error_text or 'retention limit'}). The run record is "
              "kept for audit; generate a new report from the schedule if "
              "you need the data again.", "error")
        return redirect(url_for(PORTAL_EDIT_REPORT_DEFINITION,
                                definition_id=run.definition_id))
    if run.status != "complete":
        abort(404)
    root = Path(current_app.instance_path).resolve()
    path = (root / run.file_path).resolve()
    if root not in path.parents or not path.is_file():
        flash("The generated file is missing on disk although the run is "
              "marked complete — this should not happen; the incident was "
              "not generated by retention pruning.", "error")
        return redirect(url_for(PORTAL_EDIT_REPORT_DEFINITION,
                                definition_id=run.definition_id))
    record_audit(current_user.username, "report_schedule.downloaded", run.id)
    suffix = path.suffix.lower()
    mimetypes = {
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    mimetype = mimetypes.get(suffix, TEXT_CSV)
    return send_file(path, mimetype=mimetype, as_attachment=True,
                     download_name=f"scheduled-report-{run.id[:8]}{suffix or '.csv'}")


@portal_bp.route("/reports/definitions/<definition_id>/duplicate", methods=["POST"])
@login_required
def duplicate_report_definition(definition_id):
    """Save a copy into the current user's private reports."""
    if not PlainForm().validate_on_submit():
        abort(400)
    source = db.session.get(ReportDefinition, definition_id)
    if source is None or not _report_definition_visible(source, current_user):
        abort(404)
    copy = ReportDefinition(
        owner_username=current_user.username,
        name=_unique_copy_name(current_user.username, source.name),
        description=source.description,
        report_type=source.report_type,
        scope="private",
        config_json=source.config_json or "{}")
    db.session.add(copy)
    record_audit(current_user.username, "report_definition.created",
                 f"{copy.id} duplicate_of={source.id}")
    flash(f"Saved a private copy '{copy.name}'.", "success")
    return redirect(url_for(PORTAL_REPORTS))


@portal_bp.route("/reports/definitions/<definition_id>/delete", methods=["POST"])
@login_required
def delete_report_definition(definition_id):
    if not PlainForm().validate_on_submit():
        abort(400)
    definition = db.session.get(ReportDefinition, definition_id)
    if definition is None or (
            not _report_definition_visible(definition, current_user) and
            not _report_definition_editable(definition, current_user)):
        abort(404)
    if not _report_definition_editable(definition, current_user):
        abort(403)
    rid = definition.id
    # Share grants are meaningless without their definition; remove only the
    # dependent grant rows as part of the owner's explicit definition delete.
    ReportShareLink.query.filter_by(definition_id=rid).delete(
        synchronize_session=False)
    ReportRun.query.filter_by(definition_id=rid).delete(synchronize_session=False)
    ReportSchedule.query.filter_by(definition_id=rid).delete(synchronize_session=False)
    db.session.delete(definition)
    record_audit(current_user.username, "report_definition.deleted", rid)
    flash("Report definition deleted.", "info")
    return redirect(url_for(PORTAL_REPORTS))


@portal_bp.route("/reports/filters/save", methods=["POST"])
@login_required
def save_report_filter():
    if not PlainForm().validate_on_submit():
        abort(400)
    name = (request.form.get("filter_name") or "").strip()[:128]
    if not name:
        flash("Saved filter name is required.", "error")
        return redirect(url_for(PORTAL_REPORTS))
    try:
        raw = json.loads(request.form.get("filters_json") or "{}")
    except (TypeError, ValueError):
        raw = {}
    clean = _clean_report_filters(raw)
    if not clean:
        flash("No active filters to save.", "error")
        return redirect(url_for(PORTAL_REPORTS))
    saved = SavedReportFilter.query.filter_by(
        username=current_user.username, name=name).first()
    if saved is None:
        saved = SavedReportFilter(username=current_user.username, name=name)
        db.session.add(saved)
    saved.filters_json = json.dumps(clean, sort_keys=True)
    record_audit(current_user.username, "report_filter.saved", name)
    flash(f"Saved filter '{name}'.", "success")
    return redirect(url_for(PORTAL_REPORTS, **clean))


@portal_bp.route("/reports/filters/<filter_id>/apply")
@login_required
def apply_report_filter(filter_id):
    saved = db.session.get(SavedReportFilter, filter_id)
    if saved is None or saved.username != current_user.username:
        abort(404)
    return redirect(url_for(PORTAL_REPORTS,
                            **_clean_report_filters(saved.filters())))


@portal_bp.route("/reports/filters/<filter_id>/delete", methods=["POST"])
@login_required
def delete_report_filter(filter_id):
    if not PlainForm().validate_on_submit():
        abort(400)
    saved = db.session.get(SavedReportFilter, filter_id)
    if saved is None or saved.username != current_user.username:
        abort(404)
    name = saved.name
    db.session.delete(saved)
    record_audit(current_user.username, "report_filter.deleted", name)
    flash(f"Deleted saved filter '{name}'.", "success")
    return redirect(url_for(PORTAL_REPORTS))


# ---------- projects ----------

@portal_bp.route("/projects")
@login_required
def projects():
    from ..dashboard import ACTIVE_STATES, TERMINAL_STATES
    from ..execution import Execution
    q = request.args.get("q", "").strip().lower()
    sort = request.args.get("sort", "name")
    all_projects = [p for p in Project.query.all()
                    if current_user.project_allowed(p.id)]
    if q:
        all_projects = [p for p in all_projects
                        if q in p.name.lower()
                        or q in (p.description or "").lower()]
    if all_projects:
        totals = dict(db.session.query(
            Execution.project_id, db.func.count(Execution.id))
            .group_by(Execution.project_id).all())
        actives = dict(db.session.query(
            Execution.project_id, db.func.count(Execution.id))
            .filter(Execution.state.in_(ACTIVE_STATES))
            .group_by(Execution.project_id).all())
        mx = (db.session.query(
                Execution.project_id,
                db.func.max(Execution.finished_at).label("mx"))
              .filter(Execution.state.in_(TERMINAL_STATES),
                      Execution.finished_at.isnot(None))
              .group_by(Execution.project_id).subquery())
        latest_map = {
            e.project_id: e
            for e in Execution.query.join(
                mx, db.and_(Execution.project_id == mx.c.project_id,
                            Execution.finished_at == mx.c.mx)).all()}
    else:
        totals, actives, latest_map = {}, {}, {}
    cards = []
    for p in all_projects:
        cards.append({
            "project": p,
            "latest": latest_map.get(p.id),
            "active": actives.get(p.id, 0),
            "total": totals.get(p.id, 0),
        })
    if sort == "recent":
        cards.sort(key=lambda c: (c["latest"].finished_at
                                  if c["latest"] else ""),
                   reverse=True)
    else:
        cards.sort(key=lambda c: c["project"].name.lower())
    return render_template("portal/projects.html", cards=cards,
                           form=ProjectForm(), q=q, sort=sort)


@portal_bp.route("/projects", methods=["POST"])
@role_required(*EDIT_ROLES)
def create_project():
    form = ProjectForm()
    if form.validate_on_submit():
        project = Project(name=form.name.data.strip(),
                          description=form.description.data or "")
        db.session.add(project)
        record_audit(current_user.username, "project.created", project.id)
    return redirect(url_for("portal.projects"))


@portal_bp.route("/projects/<project_id>/edit", methods=["POST"])
@role_required(*EDIT_ROLES)
def edit_project(project_id):
    project = _project_or_404(project_id)
    form = ProjectForm()
    if form.validate_on_submit():
        project.name = form.name.data.strip()
        project.description = form.description.data or ""
        record_audit(current_user.username, "project.edited", project.id)
    return redirect(url_for("portal.projects"))


def _project_case_statistics(project):
    from ..execution import TestResult, Execution, CaseStatus
    from sqlalchemy import case, func
    rows = (db.session.query(
        TestResult.case_name,
        func.count(func.distinct(TestResult.execution_id)),
        func.sum(func.coalesce(TestResult.duration_s, 0.0)),
        func.sum(case((TestResult.status != CaseStatus.PASSED, 1),
                      else_=0)),
        func.max(Execution.finished_at))
        .join(Execution, TestResult.execution_id == Execution.id)
        .filter(Execution.project_id == project.id)
        .group_by(TestResult.case_name).all())
    return {
        name: {"n": int(count or 0), "dur": float(duration or 0.0),
               "fail": int(failures or 0), "last": last}
        for name, count, duration, failures, last in rows
    }


def _case_statistics(stats, name):
    stat = stats.get(name)
    if not stat:
        return None
    count = int(stat["n"])
    return {"execs": count,
            "avg_dur": round(stat["dur"] / count, 1) if count else None,
            "flakiness": round(100.0 * stat["fail"] /
                               (stat["fail"] + max(0, count - stat["fail"]))
                               if count else 0.0, 1),
            "last": stat["last"]}


def _suite_execution_summary(project):
    from ..execution import Execution
    summary = {}
    for suite in project.suites:
        execution = (Execution.query.filter_by(
            project_id=project.id, suite_id=suite.id)
            .order_by(Execution.finished_at.desc()).first())
        counts = {"passed": 0, "failed": 0, "error": 0,
                  "incomplete": 0, "skipped": 0}
        if execution:
            for result in execution.results:
                key = result.status.value if hasattr(result.status, "value") \
                    else str(result.status)
                counts[key] = counts.get(key, 0) + 1
        summary[suite.id] = {"ex": execution, "cnt": counts}
    return summary


def _project_test_context(project, bind_names):
    from .testtree import build_tree, rollup_last_results
    from ..execution import Execution
    test_subtab = request.args.get("subtab") or "tree"
    test_repo = request.args.get("repo") or ""
    test_q = (request.args.get("q") or "").strip().lower()
    bindings_nav = GitBinding.query.filter_by(
        project_id=project.id).order_by(GitBinding.name).all()
    case_defs = DiscoveredItem.query.join(GitBinding).filter(
        GitBinding.project_id == project.id,
        DiscoveredItem.kind == "case").all()
    repo_defs = DiscoveredItem.query.join(GitBinding).filter(
        GitBinding.project_id == project.id,
        DiscoveredItem.kind.in_(("suite", "collection"))).all()
    stats = _project_case_statistics(project)

    def in_repo(item):
        return (not test_repo) or item.binding_id == test_repo

    def in_query(item):
        return ((not test_q) or test_q in (item.name or "").lower()
                or test_q in (item.path or "").lower())

    all_items = DiscoveredItem.query.join(GitBinding).filter(
        GitBinding.project_id == project.id).all()
    test_tree = build_tree(all_items,
                           rollup_last_results(db, Execution, project.id))
    return {
        "test_subtab": test_subtab, "test_repo": test_repo,
        "test_q": test_q, "test_tree": test_tree,
        "bindings_nav": bindings_nav,
        "test_cases": [{"item": item,
                        "stats": _case_statistics(stats, item.name),
                        "repo": bind_names.get(item.binding_id, "?")}
                       for item in case_defs
                       if in_repo(item) and in_query(item)],
        "test_suites": [item for item in repo_defs
                        if item.kind == "suite" and in_repo(item)
                        and in_query(item)],
        "test_colls": [item for item in repo_defs
                       if item.kind == "collection" and in_repo(item)
                       and in_query(item)],
        "suite_exec": _suite_execution_summary(project),
        "repo_defs": repo_defs,
    }


def _repo_target_options(repo_defs, bind_names):
    return [
        {"v": f"{REPO}{item.id}",
         "l": f"{item.name or item.path.split('/')[-1].rsplit('.', 1)[0]} "
             f"({item.kind}) · {bind_names.get(item.binding_id, '?')} · "
             f"{item.path}",
         "fw": item.framework or "katalon",
         "kind": item.kind,
         "sel": bool(item.selectable),
         "members": item.members(),
         "runmode": next((tag[8:] for tag in (item.tags or "").split(";")
                          if tag.startswith("runmode:")), "")}
        for item in repo_defs]


def _project_schedule_form(project, repo_defs, bind_names):
    from ..execution import Plan, Runner, RuntimeConnection
    schedule_form = ScheduleForm()
    schedule_form.target_id.choices = (
        [(f"{REPO}{item.id}", f"{bind_names.get(item.binding_id, '?')} · "
          f"{item.kind} · {item.path}") for item in repo_defs] +
        [(f"app:{suite.id}", f"app-side suite · {suite.name}")
         for suite in project.suites] +
        [(f"{PLAN}{plan.id}", f"plan · {plan.name}")
         for plan in Plan.query.filter_by(project_id=project.id).all()])
    schedule_form.framework.choices = _schedule_fw_choices(project)
    runners = [runner for runner in
               Runner.query.filter_by(enabled=True).all()
               if not runner.draining]
    schedule_form.runner_id.choices = [
        ("", "Auto — first eligible")] + [
        (runner.id, f"{runner.name} ({runner.os_arch or 'unknown os'})")
        for runner in runners]
    schedule_form.runtime_id.choices = [
        ("", "Auto — compatible on runner")] + [
        (runtime.id,
         f"{runtime.name} ({runtime.detected_version or 'unknown ver'})")
        for runtime in RuntimeConnection.query.filter_by(enabled=True).all()]
    return schedule_form


def _project_dashboard_summary(project):
    from ..execution import Execution
    from sqlalchemy import func
    query = Execution.query.filter_by(project_id=project.id)
    since = request.args.get("since", "")
    if since:
        from datetime import datetime as datetime_class, timezone
        from ..dbcompat import datetime_bound
        query = query.filter(Execution.created_at >= datetime_bound(
            datetime_class.fromisoformat(since).replace(
                tzinfo=timezone.utc)))
    outcome_counts = dict(
        query.filter(Execution.finished_at.isnot(None))
        .with_entities(Execution.outcome, func.count(Execution.id))
        .group_by(Execution.outcome).all())
    done_count = sum(outcome_counts.values())
    passed = int(outcome_counts.get(Outcome.PASSED, 0))
    dash = {"count": query.count(), "passed": passed,
            "failed": int(outcome_counts.get(Outcome.FAILED, 0)),
            "running": query.filter(Execution.started_at.isnot(None),
                                    Execution.finished_at.is_(None)).count(),
            "queued": query.filter(Execution.started_at.is_(None)).count(),
            "rate": round(100 * passed / done_count) if done_count else 0,
            "since": since, "trend": _dash_trend(query),
            "pub_pending": OutboxEvent.query.filter_by(
                status="pending").count(),
            "pub_failed": OutboxEvent.query.filter_by(
                status="failed").count(),
            "recent": query.order_by(
                Execution.created_at.desc()).limit(8).all()}
    dash["trend_peak"] = max(
        (day["passed"] + day["failed"] for day in dash["trend"]), default=0)
    return dash


def _latest_release_executions(release_id):
    from ..execution import Execution
    runs = list(Execution.query.filter_by(release_id=release_id)
                .order_by(Execution.created_at.desc()))
    latest = {}
    for execution in runs:
        target = execution.snapshot().get("source_target", {})
        key = (canonical_repo_path(target.get("path", "")),
               target.get("kind", ""), target.get("binding_id", ""))
        if key not in latest:
            latest[key] = execution
    return runs, latest


def _release_item_execution(item, latest):
    source = (db.session.get(DiscoveredItem, item.source_item_id)
              if item.source_item_id else None)
    item_path = canonical_repo_path(item.path)
    key = (item_path, item.kind, source.binding_id if source else "")
    execution = latest.get(key) or next(
        (candidate for (path, _kind, _binding), candidate in latest.items()
         if canonical_repo_path(path) == item_path), None)
    return source, execution


def _accumulate_release_counts(counts, item, latest):
    source, execution = _release_item_execution(item, latest)
    if source is None and item.source_item_id:
        counts["unavailable"] += 1
    elif execution is None:
        counts["unexecuted"] += 1
    elif execution.finished_at:
        counts["passed" if execution.outcome.value == "passed"
               else "failed"] += 1
    elif execution.started_at:
        counts["running"] += 1
    else:
        counts["queued"] += 1


def _release_progress_context(project):
    progress, rel_summary = {}, {}
    for release in project.releases:
        items = ReleaseItem.query.filter_by(release_id=release.id).all()
        counts = {"passed": 0, "failed": 0, "running": 0,
                  "queued": 0, "cancelled": 0, "unexecuted": 0,
                  "unavailable": 0}
        runs, latest = _latest_release_executions(release.id)
        for item in items:
            _accumulate_release_counts(counts, item, latest)
        progress[release.id] = counts
        total = sum(counts.values())
        pending = (counts.get("failed", 0) + counts.get("running", 0)
                   + counts.get("queued", 0))
        duration = sum((execution.finished_at -
                        execution.started_at).total_seconds()
                       for execution in runs
                       if execution.started_at and execution.finished_at)
        rel_summary[release.id] = {
            "category": _release_category(total, counts, pending),
            "test_cases": total, "test_runs": len(runs),
            "duration_s": int(duration),
            "failed": counts.get("failed", 0), "counts": counts,
        }
    return progress, rel_summary


def _release_overview_context(project):
    active = [release for release in project.releases
              if release.status in ("draft", "in_progress")]
    dated_active = [release for release in active if release.start_date]
    undated_active = [release for release in active if not release.start_date]
    from datetime import timezone, datetime as datetime_class
    today = datetime_class.now(timezone.utc).date()
    overdue_active = [release for release in active
                      if release.end_date and release.end_date < today]
    timeline_low = (min((release.start_date for release in dated_active))
                    if dated_active else None)
    timeline_high = (max((release.end_date or today
                          for release in dated_active))
                     if dated_active else None)
    return active, dated_active, undated_active, overdue_active, \
        timeline_low, timeline_high

@portal_bp.route("/projects/<project_id>")
@login_required
def project_detail(project_id):
    project = _project_or_404(project_id)
    bind_aw = session.pop("_bind_aw", None)
    bind_rw = session.pop("_bind_rw", None)
    bind_err = session.pop("_bind_err", None)
    if bind_err:
        flash(f"Binding not saved — {bind_err}", "error")
    can_edit = current_user.role.value in ("admin", "test_manager")
    can_run = current_user.role.value in ("admin", "test_manager", "tester")
    suite_form = SuiteForm()
    first_binding = GitBinding.query.filter_by(project_id=project.id).first()
    cases = gitsync.list_test_cases(first_binding) if first_binding else []
    suite_form.case_refs.choices = [(case, case) for case in cases]
    bind_names = {binding.id: binding.name for binding in
                  GitBinding.query.filter_by(project_id=project.id)}
    test_ctx = _project_test_context(project, bind_names)
    repo_defs = test_ctx.pop("repo_defs")
    schedule_form = _project_schedule_form(project, repo_defs, bind_names)
    dash = _project_dashboard_summary(project)
    from ..ci_routes import SYSTEMS as _CI_SYSTEMS, _snippet_for, _can_manage
    ci_integrations = CiIntegration.query.filter_by(
        project_id=project.id).order_by(CiIntegration.created_at).all()
    ci_ctx = {
        "integrations": ci_integrations,
        "tokens": {t.id: t for t in ApiToken.query.filter(
            ApiToken.id.in_([i.token_id for i in ci_integrations])).all()}
            if ci_integrations else {},
        "systems": _CI_SYSTEMS,
        "snippets": {sys_key: _snippet_for(sys_key, project)
                     for sys_key in _CI_SYSTEMS},
        "can_manage": _can_manage(project),
    }
    progress, rel_summary = _release_progress_context(project)
    active, dated_active, undated_active, overdue_active, tlo, thi = \
        _release_overview_context(project)
    from ..tm.link_svc import project_panel_to
    return render_template(
        "portal/project_detail.html", project=project,
        tm_link_panel=project_panel_to(current_user, project.id),
        rel_progress=progress, rel_summary=rel_summary,
        repo_targets=_repo_target_options(repo_defs, bind_names),
        sched_targets=[], active_releases=active,
        dated_active=dated_active, undated_active=undated_active,
        overdue_active=overdue_active, tlo=tlo, thi=thi, dash=dash,
        binding_form=BindingForm(), bind_aw=bind_aw, bind_rw=bind_rw,
        can_author=GitBinding.query.filter_by(
            project_id=project.id, authoring_writable=True).count() > 0,
        repo_cases=cases,
        repo_suites=[item.path for item in
                     DiscoveredItem.query.filter_by(
                         binding_id=first_binding.id if first_binding else '',
                         kind='suite').all()],
        suite_form=suite_form, plain_form=PlainForm(),
        schedule_form=schedule_form, can_edit=can_edit, can_run=can_run,
        artifact_stores=ArtifactStore.query.filter_by(
            project_id=project.id).order_by(ArtifactStore.name).all(),
        capture_categories=CAPTURE_CATEGORIES,
        capture_policy=project.capture_policy(),
        retention_eff=_retention_context(project),
        users=(User.query.order_by(User.username).all()
               if current_user.role.value == "admin" else []),
        executions=Execution.query.filter_by(project_id=project_id)
        .order_by(Execution.created_at.desc()).limit(25).all(),
        discovered=_discovery_summary(project_id),
        plan_summaries={plan.id: results_mod.plan_summary(plan)
                        for plan in project.plans},
        state_labels=results_mod.STATE_LABELS,
        product_colls=Collection.query.filter_by(
            project_id=project.id).order_by(Collection.name).all(),
        **test_ctx,
        **ci_ctx,
        **(_project_dashboard_ctx(project)
           if request.args.get("tab") == "analytics" else {}),
    )


# ---------- Test Management link bridge ----------


def _generated_tm_code(name: str) -> str:
    base = re.sub(r"[^A-Z0-9]", "", (name or "").upper())[:8] or "TM"
    if len(base) < 2:
        base = (base + "TM")[:2]
    from ..tm.models import TMProject
    candidate = base
    counter = 1
    while TMProject.query.filter_by(code=candidate).first() is not None:
        suffix = str(counter)
        candidate = f"{base[:10 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


def _generated_tm_name(name: str) -> str:
    """Pre-fill from TO while preserving PRJ-02 active-name uniqueness."""
    from ..tm.models import TMProject, TMProjectStatus
    base = ((name or "Arktos Drumlin project").strip()[:235]
            or "Arktos Drumlin project")
    candidate = base
    counter = 2
    while TMProject.query.filter(
            TMProject.name == candidate,
            TMProject.status.in_([TMProjectStatus.ACTIVE,
                                  TMProjectStatus.ON_HOLD])).first() is not None:
        candidate = f"{base} ({counter})"
        counter += 1
    return candidate


def _create_new_tm_project_link(project):
    """Create a TM project shaped from the TO project and link it."""
    from ..modules import effective_tm_access
    from ..tm.link_svc import create_project_link
    from ..tm.models import (PROJECT_OPTIONS, TMProject, TMProjectMember,
                             TMRequirementSpecification,
                             TMRequirementSpecificationStatus,
                             TMRequirementSpecificationType, option_defaults)
    from ..tm.permissions import can as tm_can
    if not effective_tm_access(current_user) or not tm_can(
            current_user, None, "project.create"):
        abort(403)
    tm_project = TMProject(
        code=_generated_tm_code(project.name),
        name=_generated_tm_name(project.name),
        description=(project.description or ""),
        owner=current_user.username, created_by=current_user.username)
    defaults = option_defaults()
    for key, _label in PROJECT_OPTIONS:
        setattr(tm_project, key, defaults.get(key, True))
    # Creating the project specifically as a linked automation
    # project implies the automation area; all other switches keep
    # the administrator-configured defaults.
    tm_project.opt_automation = True
    db.session.add(tm_project)
    db.session.flush()
    db.session.add(TMRequirementSpecification(
        project_id=tm_project.id, title="Requirements",
        scope="Default requirement specification.",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by=current_user.username))
    db.session.add(TMProjectMember(
        project_id=tm_project.id, user_id=current_user.id,
        project_role="test_manager", added_by=current_user.username))
    _, _restored, _count = create_project_link(
        current_user, tm_project, project.id)
    commit_audit_records([
        record_audit(current_user.username, "tm.project.created",
                     f"{tm_project.code} {tm_project.name} (from Arktos Firn link)",
                     commit=False),
        record_audit(current_user.username, "tm.link.project.created",
                     f"TO {project.name}: created TM {tm_project.code}",
                     commit=False)])
    from ..logs import emit
    emit("tm-links",
         f"Project link created for {tm_project.code} from Arktos Firn",
         category="system", project_id=project.id)
    flash(f"Linked Arktos Drumlin project {tm_project.name} created.", "info")
    return redirect(url_for("tm.project_links", project_id=tm_project.id))


def _link_existing_tm_project(project):
    """Link the selected existing TM project to this TO project."""
    from ..tm.link_svc import create_project_link
    from ..tm.models import TMProject
    from ..tm.permissions import can as tm_can
    tm_project = db.session.get(TMProject,
                                request.form.get("tm_project_id") or "")
    if tm_project is None or not tm_can(current_user, tm_project,
                                        "links.manage"):
        abort(404)
    _, restored, restored_count = create_project_link(
        current_user, tm_project, project.id,
        restore_detached=request.form.get("restore_detached") == "1")
    record_audit(current_user.username, "tm.link.project.created",
                 f"TO {project.name} -> TM {tm_project.code}")
    from ..logs import emit
    emit("tm-links",
         f"Project link created for {tm_project.code} from Arktos Firn",
         category="system", project_id=project.id)
    if restored:
        flash(f"Project link restored; {restored_count} object links resumed.",
              "info")
    else:
        flash("Arktos Drumlin project linked.", "info")
    return redirect(url_for("tm.project_links", project_id=tm_project.id))


@portal_bp.route("/projects/<project_id>/tm-link", methods=["POST"])
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def project_tm_link(project_id):
    """TO-side project bridge creation (LNK-11b/c). Validation and the
    one-to-one rule stay in the TM link service; this route only adapts
    the Orchestrator form and permissions."""
    from ..modules import both_enabled
    if not both_enabled():
        abort(404)
    project = _project_or_404(project_id)
    from ..tm.link_svc import LinkError
    action = request.form.get("action") or "link_existing"
    try:
        if action == "create_new":
            return _create_new_tm_project_link(project)
        if action != "link_existing":
            abort(400)
        return _link_existing_tm_project(project)
    except LinkError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL, project_id=project.id))
    except IntegrityError:
        db.session.rollback()
        flash("One of these projects is already linked.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL, project_id=project.id))

# ---------- git bindings ----------

@portal_bp.route("/projects/<project_id>/access")
@role_required(Role.ADMIN)
def project_access(project_id):
    """Project → Settings → Access: this project's assigned users
    with their roles — the inverse view of Users → Project access.
    Both edit the SAME membership list (User.allowed_projects);
    Administrator rows show 'through role', not a checkbox."""
    project = _project_or_404(project_id)
    users = User.query.order_by(User.username).all()
    return render_template(
        "portal/project_access.html", project=project, users=users,
        plain_form=PlainForm())


@portal_bp.route("/projects/<project_id>/access", methods=["POST"])
@role_required(Role.ADMIN)
def save_project_access(project_id):
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    wanted = {int(x) for x in request.form.getlist("user_ids")
              if x.isdigit()}
    changes = []
    for u in User.query.filter(User.role != Role.ADMIN).all():
        before = set(u.assigned_project_ids())
        after = set(before)
        if u.id in wanted:
            after.add(project.id)
        else:
            after.discard(project.id)
        if after != before:
            u.set_assigned_projects(after)
            changes.append({
                "user": u,
                "before": sorted(before),
                "after": sorted(after),
            })
    if changes:
        from ..audit_foundation import write_audit_record
        for item in changes:
            user = item["user"]
            write_audit_record(
                current_user.username, "user.project_access",
                f"{project.name}: {user.username}: "
                f"{item['before']} -> {item['after']}",
                object_type="user", object_id=str(user.id),
                project_id=project.id,
                changes={"assigned_project_ids": {
                    "old": item["before"], "new": item["after"]}},
                enforce_reason=True)
        db.session.commit()
        flash(f"Access updated ({len(changes)} change(s)).", "info")
    else:
        flash("No changes.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="access"))


def _project_dashboard_ctx(project):
    """Reporting+advanced analytics template context — shared by the
    standalone dashboard page and the project-detail Analytics tab."""
    from ..charts import (outcome_trend, pass_rate_trend,
                          duration_trend, failure_breakdown)
    from ..project_dashboard import summary
    days = request.args.get("period", 30, type=int) or 30
    suite = request.args.get("suite", "")
    state = request.args.get("state", "")
    source_ref = request.args.get("source_ref", "")
    environment = request.args.get("environment", "")
    from .. import usertz as _utz
    data = summary(project.id, days=days, suite=suite, state=state,
                   source_ref=source_ref, environment=environment,
                   tz=_utz.user_zone(current_user))
    # filter option sets for the controls (authorized project scope)
    refs = sorted({x for (x,) in db.session.query(Execution.source_ref)
                   .filter_by(project_id=project.id)
                   if x})
    envs = sorted({x for (x,) in db.session.query(Execution.environment)
                   .filter_by(project_id=project.id)
                   if x})
    return {
        "data": data, "days": days,
        "fig_outcomes": outcome_trend(data["outcome_trend"]),
        "fig_passrate": pass_rate_trend(data["pass_rate"]),
        "fig_duration": duration_trend(data["durations"]),
        "fig_failures": failure_breakdown(data["failures"]),
        "suites": Suite.query.filter_by(project_id=project.id).all(),
        "sel_suite": suite, "sel_state": state,
        "source_refs": refs, "environments": envs,
        "sel_source_ref": source_ref, "sel_environment": environment,
        "adv": _proj_adv(project.id, request.args)}


@portal_bp.route("/projects/<project_id>/dashboard")
@login_required
def project_dashboard(project_id):
    """Project reporting dashboard — trends, failures, drill-down.
    Aggregation in project_dashboard.py; figures in charts.py.
    The same content renders in the project-detail Analytics tab."""
    project = _project_or_404(project_id)
    return render_template(
        "portal/project_dashboard.html",
        project=project, **_project_dashboard_ctx(project))


def _proj_adv(project_id: str, args):
    """Advanced-analytics payload for the project dashboard (docs/
    analytics-counting.md). Same filters as the page; JSON/CSV served
    by /projects/<id>/analytics."""
    from .. import analytics
    from ..charts import (env_comparison, result_history,
                          suite_duration_box, first_final_trend,
                          duration_regression_bars, freshness_heatmap)
    days = args.get("period", 30, type=int) or 30
    env_metric = args.get("env_metric") or "case_pass_rate"
    if env_metric not in ("case_pass_rate", "run_pass_rate",
                          "median_duration"):
        env_metric = "case_pass_rate"
    reg_mode = args.get("reg_mode") or "seconds"
    if reg_mode not in ("seconds", "percent"):
        reg_mode = "seconds"
    from .. import usertz as _utz
    tz = _utz.user_zone(current_user)
    data = analytics.project_analytics(
        project_id, days,
        suite=args.get("suite", ""),
        state=args.get("state", ""),
        source_ref=args.get("source_ref", ""),
        environment=args.get("environment", ""), tz=tz)
    return {
        "data": data, "env_metric": env_metric, "reg_mode": reg_mode,
        "fig_history": result_history(data["history"]),
        "fig_durations": suite_duration_box(data["suite_durations"]),
        "fig_env": env_comparison(
            data["env_cells"], data["env_suites"], data["env_envs"],
            env_metric),
        "fig_first_final": first_final_trend(data["first_final"]),
        "fig_regression": duration_regression_bars(
            data["duration_regression"], reg_mode),
        "fig_freshness": freshness_heatmap(
            data["evidence_freshness"], data["freshness_suites"],
            data["freshness_envs"]),
    }


def _analytics_history_rows(data):
    rows = []
    history = data["history"]
    for case in history["cases"]:
        for run in history["runs"]:
            cell = history["cells"].get(case + "|" + run["id"])
            rows.append({
                "case": case, "run": run["label"],
                "execution_id": run["id"], "attempt": run["attempt"],
                "status": cell["status"] if cell else "",
                "duration_s": cell["duration"] if cell else ""})
    return rows


def _analytics_rows_map(data):
    duration_rows = [{"suite": s["suite"], "duration_s": v,
                      "execution_id": eid}
                     for s in data["suite_durations"]
                     for v, eid in zip(s["durations"], s["executions"])]
    environment_rows = [
        {"suite": c["suite"], "environment": c["env"],
         "runs": c["runs"], "runs_passed": c["runs_passed"],
         "run_pass_rate": c["run_pass_rate"],
         "case_pass_rate": c["case_pass_rate"],
         "case_total": c["case_total"],
         "median_duration_s": c["median_duration"]}
        for c in data["env_cells"]]
    regression_rows = [
        {"suite": r["suite"], "current_median_s": r["current_median_s"],
         "baseline_median_s": r["baseline_median_s"],
         "current_n": r["current_n"], "baseline_n": r["baseline_n"],
         "delta_s": r["delta_s"], "delta_pct": r["delta_pct"],
         "insufficient": r["insufficient"]}
        for r in data["duration_regression"]]
    freshness_rows = [
        {"suite": r["suite"], "environment": r["env"],
         "state": r["state"], "age_s": r["age_s"],
         "last_execution_id": r["last_execution_id"],
         "last_finished_at_utc": r["last_finished_at"],
         "last_finished_at_local": r["last_finished_at_local"],
         "outcome": r["outcome"], "beyond_window": r["beyond_window"]}
        for r in data["evidence_freshness"]]
    return {
        "history": (["case", "run", "execution_id", "attempt",
                     "status", "duration_s"],
                    _analytics_history_rows(data)),
        "suite_durations": (["suite", "duration_s", "execution_id"],
                            duration_rows),
        "environment": (["suite", "environment", "runs", "runs_passed",
                         "run_pass_rate", "case_pass_rate", "case_total",
                         "median_duration_s"], environment_rows),
        "first_final": (["day", "total", "first_passed", "final_passed",
                         "retried", "excluded"], data["first_final"]),
        "duration_regression": (
            ["suite", "current_median_s", "baseline_median_s",
             "current_n", "baseline_n", "delta_s", "delta_pct",
             "insufficient"], regression_rows),
        "evidence_freshness": (
            ["suite", "environment", "state", "age_s",
             "last_execution_id", "last_finished_at_utc",
             "last_finished_at_local", "outcome", "beyond_window"],
            freshness_rows),
    }


def _project_analytics_csv(adv, name):
    import csv
    import io
    from flask import jsonify
    data = adv["data"]
    rows_map = _analytics_rows_map(data)
    if name not in rows_map:
        return jsonify({"error": "unknown chart"}), 404
    header, rows = rows_map[name]
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf, fieldnames=header + ["tz", "generated_at_utc",
                                  "generated_at_local"],
        extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({
            **row, "tz": data.get("timezone", "UTC"),
            "generated_at_utc": data.get("generated_at", ""),
            "generated_at_local": data.get("generated_at_local", "")})
    return Response(buf.getvalue(), mimetype=TEXT_CSV,
                    headers={"Content-Disposition":
                             f"attachment; filename={name}.csv"})


@portal_bp.route("/projects/<project_id>/analytics")
@login_required
def project_analytics(project_id):
    """Advanced-analytics JSON/CSV for the project dashboard —
    project_allowed() enforced via _project_or_404 (same as page)."""
    from flask import jsonify
    project = _project_or_404(project_id)
    adv = _proj_adv(project.id, request.args)
    if request.args.get("format") == "csv":
        return _project_analytics_csv(adv, request.args.get("chart", ""))
    return jsonify({"generated_at": adv["data"]["generated_at"],
                    "generated_at_local":
                        adv["data"]["generated_at_local"],
                    "timezone": adv["data"]["timezone"],
                    "period_days": adv["data"]["period_days"],
                    "tables": adv["data"],
                    "charts": {"history": json.loads(adv["fig_history"]),
                               "durations": json.loads(
                                   adv["fig_durations"]),
                               "env": json.loads(adv["fig_env"]),
                               "first_final": json.loads(
                                   adv["fig_first_final"]),
                               "regression": json.loads(
                                   adv["fig_regression"]),
                               "freshness": json.loads(
                                   adv["fig_freshness"])},
                    "env_metric": adv["env_metric"],
                    "reg_mode": adv["reg_mode"]})


@portal_bp.route("/projects/<project_id>/bindings", methods=["POST"])
@role_required(*EDIT_ROLES)
def create_binding(project_id):
    project = _project_or_404(project_id)
    form = BindingForm()
    if form.validate_on_submit():
        url_err = reject_url_password(form.url.data.strip())
        if url_err:
            session["_bind_err"] = url_err
            return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                    project_id=project_id))
        binding = GitBinding(
            authoring_writable=form.authoring_writable.data,
            report_writable=form.report_writable.data,
            project_id=project.id,
            name=form.name.data.strip(),
            url=form.url.data.strip(),
            ref=form.ref.data.strip() or "main",
            subdirectory=clean_repo_path(form.subdirectory.data,
                                         strip_slashes=True),
            prj_path=clean_repo_path(form.prj_path.data,
                                     strip_slashes=True),
            credential_ref=(form.credential_ref.data or "").strip(),
        )
        db.session.add(binding)
        db.session.flush()
        db.session.add(OutboxEvent(
            kind="git-sync",
            payload_json=json.dumps({"binding_id": binding.id})))
        record_audit(current_user.username, "binding.created", binding.id)
    else:
        # Validation failure: preserve the submitted selection + errors so
        # the re-rendered form shows what the user entered (not defaults).
        session["_bind_aw"] = bool(request.form.get("authoring_writable"))
        session["_bind_rw"] = bool(request.form.get("report_writable"))
        session["_bind_err"] = "; ".join(
            e for errs in form.errors.values() for e in errs)
    return redirect(url_for(PORTAL_PROJECT_DETAIL, project_id=project_id))


@portal_bp.route("/bindings/<binding_id>/edit", methods=["POST"])
@role_required(*EDIT_ROLES)
def edit_binding(binding_id):
    binding = db.session.get(GitBinding, binding_id)
    if binding is None:
        abort(404)
    _project_or_404(binding.project_id)
    form = BindingForm()
    if form.validate_on_submit():
        url_err = reject_url_password(form.url.data.strip())
        if url_err:
            flash(url_err, "error")
            return redirect(url_for(
                PORTAL_PROJECT_DETAIL,
                project_id=binding.project_id))
        binding.name = form.name.data.strip()
        binding.url = form.url.data.strip()
        binding.ref = form.ref.data.strip() or "main"
        binding.subdirectory = clean_repo_path(
            form.subdirectory.data, strip_slashes=True)
        binding.prj_path = clean_repo_path(
            form.prj_path.data, strip_slashes=True)
        binding.credential_ref = (form.credential_ref.data or "").strip()
        binding.authoring_writable = form.authoring_writable.data
        binding.report_writable = form.report_writable.data
        record_audit(current_user.username, "binding.edited", binding.id)
        flash("Binding updated.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=binding.project_id))


@portal_bp.route("/bindings/<binding_id>/sync", methods=["POST"])
@role_required(*EDIT_ROLES)
def sync_binding(binding_id):
    binding = db.session.get(GitBinding, binding_id)
    if binding is None:
        abort(404)
    _project_or_404(binding.project_id)
    PlainForm().validate_on_submit()
    db.session.add(OutboxEvent(
        kind="git-sync",
        payload_json=json.dumps({"binding_id": binding.id})))
    record_audit(current_user.username, "binding.sync_queued", binding.id,
                 object_type="git_binding", object_id=binding.id,
                 project_id=binding.project_id,
                 changes={"sync_queued": {"old": None, "new": True}})
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=binding.project_id))


# ---------- framework projects (2.7.0 onboarding) ----------

def _lines(text):
    return [l.strip() for l in (text or "").splitlines() if l.strip()]


def _repo_lines(text):
    return [clean_repo_path(line, strip_slashes=True)
            for line in _lines(text)]


def _fp_from_form(form, fp=None):
    fp = fp or FrameworkProject()
    fp.name = form.name.data.strip()
    fp.framework = form.framework.data
    fp.project_root = clean_repo_path(form.project_root.data,
                                      strip_slashes=True)
    if fp.project_root == ".":
        fp.project_root = ""
    fp.workdir = clean_repo_path(form.workdir.data, strip_slashes=True)
    fp.config_file = clean_repo_path(form.config_file.data,
                                    strip_slashes=True)
    fp.test_roots_json = json.dumps(_repo_lines(form.test_roots.data))
    fp.include_json = json.dumps(_lines(form.include.data))
    fp.exclude_json = json.dumps(_lines(form.exclude.data))
    fp.feature_roots_json = json.dumps(_repo_lines(form.feature_roots.data))
    fp.stepdef_roots_json = json.dumps(_repo_lines(form.stepdef_roots.data))
    fp.support_roots_json = json.dumps(_repo_lines(form.support_roots.data))
    return fp


def _fp_form(fp=None):
    form = FrameworkProjectForm()
    form.framework.choices = FRAMEWORK_CHOICES
    if fp is not None and request.method == "GET":
        form.name.data = fp.name
        form.framework.data = fp.framework
        form.project_root.data = canonical_repo_path(fp.project_root)
        form.workdir.data = canonical_repo_path(fp.workdir)
        form.config_file.data = canonical_repo_path(fp.config_file)
        form.test_roots.data = "\n".join(fp.test_roots())
        form.include.data = "\n".join(fp.include())
        form.exclude.data = "\n".join(fp.exclude())
        form.feature_roots.data = "\n".join(fp.feature_roots())
        form.stepdef_roots.data = "\n".join(fp.stepdef_roots())
        form.support_roots.data = "\n".join(fp.support_roots())
    return form


def _binding_or_404(bid):
    b = db.session.get(GitBinding, bid)
    if b is None:
        abort(404)
    _project_or_404(b.project_id)
    return b


@portal_bp.route("/bindings/<binding_id>/framework-projects/new",
                 methods=["GET", "POST"])
@role_required(*EDIT_ROLES)
def fp_new(binding_id):
    """Onboard a framework project: select framework → locations →
    optional preview → save. `action=preview` runs static discovery
    WITHOUT saving; `action=save` persists as draft."""
    binding = _binding_or_404(binding_id)
    form = _fp_form()
    if form.validate_on_submit():
        fp = _fp_from_form(form)
        if request.form.get("action") == "preview":
            fp.binding_id = binding.id
            fp.project_id = binding.project_id
            res = discover(fp, binding)   # static only, not persisted
            return render_template(
                PORTAL_FRAMEWORK_PROJECT_HTML, form=form,
                binding=binding, fp=fp, preview=res, saved=False,
                items=None, plain_form=PlainForm(),
                can_edit=True)
        fp.binding_id = binding.id
        fp.project_id = binding.project_id
        fp.discovery_status = "draft"
        db.session.add(fp)
        record_audit(current_user.username,
                     "framework_project.created", fp.id)
        flash(f"Framework project {fp.name!r} saved as draft — "
              "run discovery to validate before executing.", "info")
        return redirect(url_for(PORTAL_FP_DETAIL, fp_id=fp.id))
    for errs in form.errors.values():
        for e in errs:
            flash(e, "error")
    return render_template(PORTAL_FRAMEWORK_PROJECT_HTML,
                           form=form, binding=binding, fp=None,
                           preview=None, saved=False, items=None,
                           plain_form=PlainForm(), can_edit=True)


@portal_bp.route("/framework-projects/<fp_id>",
                 methods=["GET"])
@login_required
def fp_detail(fp_id):
    fp = db.session.get(FrameworkProject, fp_id)
    if fp is None:
        abort(404)
    binding = _binding_or_404(fp.binding_id)
    items = DiscoveredItem.query.filter_by(
        framework_project_id=fp.id).order_by(
        DiscoveredItem.kind, DiscoveredItem.path).all()
    form = _fp_form(fp)
    return render_template(
        PORTAL_FRAMEWORK_PROJECT_HTML, form=form, binding=binding,
        fp=fp, preview=None, saved=True, items=items,
        plain_form=PlainForm(),
        can_edit=current_user.role.value in
        ("admin", "test_manager"))


@portal_bp.route("/framework-projects/<fp_id>/edit",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def fp_edit(fp_id):
    fp = db.session.get(FrameworkProject, fp_id)
    if fp is None:
        abort(404)
    _binding_or_404(fp.binding_id)
    form = _fp_form()
    if form.validate_on_submit():
        fp = _fp_from_form(form, fp)
        # Config changed → validated inventory is stale until the
        # new fingerprint is confirmed by a discovery run.
        from ..discovery import fingerprint
        if fp.discovery_status == "ok" and \
                fp.discovery_fingerprint != fingerprint(fp):
            fp.discovery_status = "stale"
        record_audit(current_user.username,
                     "framework_project.edited", fp.id)
        flash("Framework project updated "
              + ("— discovery is stale, re-run to validate."
                 if fp.discovery_status == "stale" else "."), "info")
    else:
        for errs in form.errors.values():
            for e in errs:
                flash(e, "error")
    return redirect(url_for(PORTAL_FP_DETAIL, fp_id=fp.id))


@portal_bp.route("/framework-projects/<fp_id>/preview",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def fp_preview(fp_id):
    """Static discovery preview for a saved project — does not
    persist the inventory."""
    fp = db.session.get(FrameworkProject, fp_id)
    if fp is None:
        abort(404)
    binding = _binding_or_404(fp.binding_id)
    PlainForm().validate_on_submit()
    res = discover(fp, binding)
    items = DiscoveredItem.query.filter_by(
        framework_project_id=fp.id).all()
    return render_template(
        PORTAL_FRAMEWORK_PROJECT_HTML, form=_fp_form(fp),
        binding=binding, fp=fp, preview=res, saved=True,
        items=items, plain_form=PlainForm(), can_edit=True)


@portal_bp.route("/framework-projects/<fp_id>/discover",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def fp_discover(fp_id):
    """Validate + persist the inventory — sets the project to 'ok'
    (validated) or 'failed' (last good kept)."""
    fp = db.session.get(FrameworkProject, fp_id)
    if fp is None:
        abort(404)
    binding = _binding_or_404(fp.binding_id)
    PlainForm().validate_on_submit()
    out = gitsync.sync_framework_project(fp, binding, commit=False)
    record_audit(current_user.username,
                 "framework_project.discovered", fp.id)
    if out.get("error"):
        flash(f"Discovery failed: {out['error']}", "error")
    else:
        msg = (f"Discovery validated — {out['items']} items "
               f"({out['added']} added, {out['removed']} removed).")
        if out.get("needs_native"):
            msg += (" Some items need native collection on a worker "
                    "to become selectable.")
        flash(msg, "info")
    return redirect(url_for(PORTAL_FP_DETAIL, fp_id=fp.id))


@portal_bp.route("/framework-projects/<fp_id>/collect",
                 methods=["GET", "POST"])
@role_required(*EDIT_ROLES)
def fp_collect(fp_id):
    """Discover-on-worker: queues a native collection run. GET shows
    the code-execution notice + compatible target list; POST requires
    the `ack` checkbox (repository code may execute) and creates an
    Execution whose collector writes Reports/collect.json — the
    standard collect pipeline then reconciles validated identities
    into the inventory. A still-valid inventory (same sha + config
    fingerprint) needs no new approval — reading it is not a rerun."""
    fp = db.session.get(FrameworkProject, fp_id)
    if fp is None:
        abort(404)
    binding = _binding_or_404(fp.binding_id)
    runtimes = _native_collect_targets(fp)
    if request.method == "POST":
        PlainForm().validate_on_submit()
        runtime = next(
            (r for r in runtimes
             if r.id == (request.form.get("runtime_id") or "")),
            None)
        if not request.form.get("ack"):
            flash("Native collection needs the approval checkbox — "
                  "repository code may execute on the target.",
                  "error")
        elif runtime is None:
            flash("Select a compatible worker/SSH target.", "error")
        else:
            try:
                from ..gitsync import request_native_collection
                ex = request_native_collection(
                    fp, binding, runtime, current_user.username,
                    commit=False)
            except Exception as exc:
                flash(f"Collection queue failed: {exc}", "error")
            else:
                record_audit(
                    current_user.username,
                    "framework_project.native_collect",
                    f"{fp.id} on {runtime.name} -> {ex.id}")
                flash(
                    f"Native collection queued (execution {ex.id}) — "
                    "inventory reconciles when collect.json returns.",
                    "info")
                return redirect(url_for(
                    PORTAL_EXECUTION_DETAIL, execution_id=ex.id))
    return render_template(
        "portal/fp_collect.html", fp=fp, binding=binding,
        runtimes=runtimes, plain_form=PlainForm())


def _native_collect_targets(fp) -> list:
    """Enabled runtimes whose kind can host this framework's native
    collector (server-side gate — the UI list is a convenience)."""
    from ..dispatch import FRAMEWORK_RUNTIME
    from ..models import RunnerInstance
    want = FRAMEWORK_RUNTIME.get(fp.framework, "")
    return [r for r in RunnerInstance.query.filter_by(
        enabled=True).order_by(RunnerInstance.name).all()
        if getattr(r, "runtime_kind", "") == want]


# ---------- Results & Artifacts storage (M9–M11) ----------

def _form_values(*names):
    return {name: (request.form.get(name) or "").strip()
            for name in names}


def _local_store_fields(kind):
    cfg = {"root": (request.form.get("root") or "").strip(),
           "subdir": (request.form.get("subdir") or "").strip()}
    return kind, cfg, "" if cfg["root"] else "A root path is required."


def _amazon_store_fields():
    cfg = _form_values("bucket", "prefix", "region", "ca_bundle")
    cfg["endpoint_url"] = (request.form.get("endpoint_url") or "").strip()
    cfg["provider"] = "amazon"
    return "s3", cfg, "" if cfg["bucket"] else "Amazon S3 requires a bucket."


def _azure_store_fields(credential_ref, existing_ref):
    cfg = _form_values("account_url", "container", "prefix", "auth_mode")
    cfg["provider"] = "azure"
    if not cfg["account_url"] or not cfg["container"]:
        return "azure", cfg, ("Azure Blob requires a service endpoint "
                              "and a container.")
    if cfg["auth_mode"] not in ("account_key", "sas"):
        return "azure", cfg, "Azure requires a supported auth method."
    if not credential_ref and not existing_ref:
        return "azure", cfg, ("Azure requires a credential reference "
                              "(account key or SAS token).")
    return "azure", cfg, ""


def _google_store_fields(credential_ref, existing_ref):
    cfg = _form_values("bucket", "prefix")
    cfg["provider"] = "gcs"
    if not cfg["bucket"]:
        return "gcs", cfg, "Google Cloud Storage requires a bucket."
    if not credential_ref and not existing_ref:
        return "gcs", cfg, ("GCS interoperability requires a credential "
                            "reference holding 'access_key:secret_key' "
                            "HMAC credentials.")
    return "gcs", cfg, ""


def _manual_store_fields():
    cfg = _form_values("bucket", "prefix", "region", "endpoint_url",
                       "ca_bundle")
    cfg["path_style"] = bool(request.form.get("path_style"))
    cfg["provider"] = "manual"
    return "s3", cfg, ("" if cfg["bucket"]
                       else "S3-compatible storage requires a bucket.")


def _object_store_fields(existing_ref):
    provider = (request.form.get("provider") or "manual").strip() or "manual"
    credential_ref = (request.form.get("credential_ref") or "").strip()
    if provider == "amazon":
        kind, cfg, error = _amazon_store_fields()
    elif provider == "azure":
        kind, cfg, error = _azure_store_fields(credential_ref,
                                               existing_ref)
    elif provider == "google":
        kind, cfg, error = _google_store_fields(credential_ref,
                                                existing_ref)
    elif provider == "manual":
        kind, cfg, error = _manual_store_fields()
    else:
        kind, cfg, error = "s3", {}, f"unknown storage provider {provider!r}"
    return kind, cfg, credential_ref, error


def _store_form_fields(_project_id, existing_ref: str = ""):
    """Parse object/local storage form fields without retaining hidden
    incompatible settings."""
    kind = (request.form.get("kind") or "local").strip()
    name = (request.form.get("name") or "").strip() or kind
    if kind in ("local", "mounted"):
        kind, cfg, error = _local_store_fields(kind)
        return kind, name, cfg, "", error
    if kind in ("s3", "object"):
        kind, cfg, credential_ref, error = _object_store_fields(
            existing_ref)
        return kind, name, cfg, credential_ref, error
    return kind, name, {}, "", f"unknown store kind {kind!r}"


def _flash_probe_steps(steps):
    """Render a connection-test checklist as flash lines — one row
    per check (§Storage UI 3)."""
    for label, ok, detail in steps:
        mark = "✓" if ok else "✗"
        flash(f"{mark} {label}" + (f" — {detail}" if detail else ""),
              "info" if ok else "error")


@portal_bp.route("/projects/<project_id>/artifact-stores/test",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def store_test(project_id):
    """Test Connection — run the probe against an UNSAVED store so
    the user can verify the destination before saving. The probe
    only creates/reads/deletes a small temporary object (§3)."""
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    kind, name, cfg, credential_ref, err = _store_form_fields(
        project.id)
    if err:
        flash(err, "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project.id, tab="storage"))
    store = ArtifactStore(
        project_id=project.id, name=name[:128], kind=kind,
        config_json=json.dumps(cfg), credential_ref=credential_ref)
    try:
        from ..storage import backend_for, run_bounded
        steps = run_bounded(backend_for(store).probe_steps)
    except Exception as exc:
        steps = [("destination configuration", False, str(exc))]
    _flash_probe_steps(steps)
    ok = all(s[1] for s in steps)
    record_audit(current_user.username, "artifact_store.test",
                 f"{project.id} {kind} -> {'ok' if ok else 'FAIL'}")
    flash(("Connection test passed — the destination can be saved."
           if ok else "Connection test FAILED — fix the destination "
           "or ask an administrator for access, then test again."),
          "info" if ok else "error")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="storage"))


@portal_bp.route("/projects/<project_id>/capture-policy",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def capture_policy_update(project_id):
    """Save the project's artifact-collection permissions
    (§storage-5). These are COLLECTION permissions — they do not
    prevent a framework from generating the files. Snapshotted per
    execution at dispatch; enforcement is server-side in _collect."""
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    from ..capture import CAPTURE_CATEGORIES, normalize_policy
    raw = {k: bool(request.form.get(f"cat_{k}"))
           for k, _, req, _ in CAPTURE_CATEGORIES if not req}
    project.capture_policy_json = json.dumps(normalize_policy(raw))
    record_audit(current_user.username,
                 "capture_policy.updated",
                 f"{project.id}: {project.capture_policy()}")
    flash("Capture policy saved — applies to NEW executions; "
          "recorded policy on past runs is unchanged.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="storage"))


@portal_bp.route("/projects/<project_id>/retention",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def retention_update(project_id):
    """Per-project retention overrides — empty field = inherit the
    global default. Applies to ALL eligible records at the next
    cleanup run, not only new executions (§storage-7)."""
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    from .. import retention
    try:
        a_days = retention.parse_days(
            request.form.get("artifact_days"))
        m_days = retention.parse_days(
            request.form.get("metadata_days"))
    except ValueError as exc:
        flash(f"Retention days must be a whole number ≥ 0. {exc}",
              "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project.id, tab="storage"))
    pol = {}
    if a_days is not None:
        pol["artifact_days"] = a_days
    if m_days is not None:
        pol["metadata_days"] = m_days
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason("settings.retention_changed")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project.id, tab="storage"))
    old_policy = project.retention_json or "{}"
    project.retention_json = json.dumps(pol)
    write_audit_record(
        current_user.username, "retention.policy", f"{project.id}: {pol}",
        actor_user=current_user, event_code="settings.retention_changed",
        object_type="project_retention_policy", object_id=project.id,
        project_id=project.id, reason=reason,
        changes={"retention_policy": {"old": old_policy, "new": project.retention_json}},
        enforce_reason=True)
    db.session.commit()
    flash("Retention policy saved — it applies to existing eligible "
          "records at the next cleanup run, not only new runs. "
          "Saving a policy never deletes anything by itself.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="storage"))


@portal_bp.route("/projects/<project_id>/retention/preview",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def retention_preview(project_id):
    """Non-destructive count of what the CURRENT policy would expire —
    required before the destructive run is enabled."""
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    from .. import retention
    out = retention.preview(project_id=project.id)
    session[f"retention_preview_ok_{project.id}"] = \
        datetime.now().timestamp()
    a, m = out["artifacts"], out["metadata"]
    flash(f"Retention preview: {a['files']} artifact file(s) "
          f"({a['bytes']} bytes) across {a['executions']} execution(s) "
          f"would expire; {m['executions']} execution(s) including "
          "their summaries would be deleted. Nothing has been "
          "removed.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="storage"))


@portal_bp.route("/projects/<project_id>/retention/run",
                 methods=["POST"])
@role_required(Role.ADMIN)
def retention_run(project_id):
    """Destructive sweep — allowed only right after a preview so the
    operator saw the affected scope first (§storage-7)."""
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    key = f"retention_preview_ok_{project.id}"
    when = session.pop(key, 0)
    if datetime.now().timestamp() - when > 600:
        flash("Run the preview first — the affected scope must be "
              "shown before deletion is allowed.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project.id, tab="storage"))
    from ..audit_foundation import AuditReasonRequired, require_submitted_reason
    try:
        reason = require_submitted_reason("system.retention_swept")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project.id, tab="storage"))
    from .. import retention
    out = retention.sweep(project_id=project.id,
                          actor=current_user.username, reason=reason)
    if out["artifact_errors"]:
        flash(f"Cleanup finished with PARTIAL failures: "
              f"{out['artifacts_expired']} artifact file(s) expired, "
              f"{out['artifact_errors']} deletion error(s) (left in "
              "place for retry), "
              f"{out['executions_removed']} execution record(s) "
              "removed.", "error")
    else:
        flash(f"Cleanup complete: {out['artifacts_expired']} artifact "
              f"file(s) expired, {out['executions_removed']} "
              "execution record(s) removed.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="storage"))


@portal_bp.route("/projects/<project_id>/artifact-stores/new",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def store_new(project_id):
    """Create a durable artifact store. local/mounted roots must sit
    inside the administrator-approved root lists — enforced again at
    every use, not just save. Credentials stay referenced, never in
    config_json/URLs/logs."""
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    kind, name, cfg, credential_ref, err = _store_form_fields(
        project.id)
    if err:
        flash(err, "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project.id, tab="storage"))
    store = ArtifactStore(
        project_id=project.id, name=name[:128], kind=kind,
        config_json=json.dumps(cfg),
        credential_ref=credential_ref)
    try:
        from ..storage import backend_for
        ok, msg = backend_for(store).probe()
    except Exception as exc:
        ok, msg = False, str(exc)
    store.validated_at = utcnow() if ok else None
    store.last_error = "" if ok else msg[:512]
    db.session.add(store)
    record_audit(current_user.username, "artifact_store.created",
                 f"{store.id} {kind} probe={'ok' if ok else 'FAIL'}")
    flash(f"Store {name!r} saved — probe "
          f"{'passed' if ok else 'FAILED: ' + msg}.", "info" if ok
          else "error")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project.id, tab="storage"))


@portal_bp.route("/artifact-stores/<store_id>/probe",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def store_probe(store_id):
    """Explicit write/read/delete validation of a saved store."""
    store = db.session.get(ArtifactStore, store_id)
    if store is None:
        abort(404)
    PlainForm().validate_on_submit()
    try:
        from ..storage import backend_for, run_bounded
        steps = run_bounded(backend_for(store).probe_steps)
    except Exception as exc:
        steps = [("destination configuration", False, str(exc))]
    ok = all(s[1] for s in steps)
    msg = "; ".join(f"{l}: {d}" for l, o, d in steps if not o) or \
        "write/read/delete verified"
    store.validated_at = utcnow() if ok else None
    store.last_error = "" if ok else msg[:512]
    record_audit(current_user.username, "artifact_store.probed",
                 f"{store.id} -> {'ok' if ok else 'FAIL'}")
    _flash_probe_steps(steps)
    flash(f"Connection test {'passed' if ok else 'FAILED'}.",
          "info" if ok else "error")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=store.project_id,
                            tab="storage"))


@portal_bp.route("/artifact-stores/<store_id>/edit",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def store_edit(store_id):
    """Edit a saved destination — same per-provider validation as
    creation. Kind/provider are immutable: a destination's API
    protocol cannot silently change under existing artifact refs.
    Location changes (bucket/container/prefix) apply to new objects;
    existing artifact refs stay byte-identical keys."""
    store = db.session.get(ArtifactStore, store_id)
    if store is None:
        abort(404)
    PlainForm().validate_on_submit()
    kind, name, cfg, _cred_ref, err = _store_form_fields(
        store.project_id, existing_ref=store.credential_ref)
    if kind != store.kind:
        flash("A destination's provider cannot be changed — create "
              "a new destination instead.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=store.project_id,
                                tab="storage"))
    saved_provider = (store.config().get("provider")
                      or ("manual" if store.kind == "s3"
                          else store.kind))
    if err:
        flash(err, "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=store.project_id,
                                tab="storage"))
    store.name = (name or store.name)[:128]
    store.config_json = json.dumps(cfg)
    # credential_ref is preserved when the field is left blank —
    # masking means an empty submit is 'unchanged', not 'cleared'.
    submitted = request.form.get("credential_ref")
    if submitted is not None and submitted.strip():
        store.credential_ref = submitted.strip()
    record_audit(current_user.username, "artifact_store.edited",
                 f"{store.id} {store.kind}/{saved_provider}")
    flash(f"Store {store.name!r} updated — run Test connection to "
          "re-verify. Changes apply to new objects; existing "
          "artifacts keep their recorded keys.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=store.project_id,
                            tab="storage"))


@portal_bp.route("/artifact-stores/<store_id>/toggle",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def store_toggle(store_id):
    """Active flag applies to NEW executions only — historical
    artifacts keep their store_id/ref and stay retrievable. Retired
    destinations cannot be re-activated (retirement is final —
    create a new destination instead)."""
    store = db.session.get(ArtifactStore, store_id)
    if store is None:
        abort(404)
    PlainForm().validate_on_submit()
    if store.retired:
        flash("Retired destinations cannot be re-activated — create "
              "a new destination instead.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=store.project_id,
                                tab="storage"))
    store.active = not store.active
    record_audit(current_user.username, "artifact_store.toggled",
                 f"{store.id} active={store.active}")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=store.project_id,
                            tab="storage"))


@portal_bp.route("/artifact-stores/<store_id>/delete",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def store_delete(store_id):
    """Retire a destination that stored artifacts still reference —
    the config is kept so historical files stay retrievable, but it
    can never receive new writes. Only an unreferenced store is
    actually deleted (§Storage UI 4)."""
    store = db.session.get(ArtifactStore, store_id)
    if store is None:
        abort(404)
    PlainForm().validate_on_submit()
    from ..execution import Artifact
    in_use = Artifact.query.filter_by(
        store_id=store.id, storage_state="stored").count()
    if in_use:
        store.retired = True
        store.active = False
        record_audit(current_user.username, "artifact_store.retired",
                     f"{store.id} ({in_use} stored artifacts keep "
                     "retrieval access)")
        flash(f"Destination retired — {in_use} stored artifact(s) "
              "keep retrieval access through its saved "
              "configuration; it will not receive new files.",
              "info")
    else:
        db.session.delete(store)
        record_audit(current_user.username, "artifact_store.deleted",
                     store_id)
        flash("Destination removed — no stored artifacts referenced "
              "it.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=store.project_id,
                            tab="storage"))


@portal_bp.route("/framework-projects/<fp_id>/delete",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def fp_delete(fp_id):
    fp = db.session.get(FrameworkProject, fp_id)
    if fp is None:
        abort(404)
    binding = _binding_or_404(fp.binding_id)
    PlainForm().validate_on_submit()
    DiscoveredItem.query.filter_by(framework_project_id=fp.id).delete()
    db.session.delete(fp)
    record_audit(current_user.username,
                 "framework_project.deleted", fp_id)
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=binding.project_id,
                            tab="bindings"))


def _browse_entries(target, out, skip_dirs):
    try:
        for e in sorted(target.iterdir())[:500]:
            if e.name.startswith(".") or e.name in skip_dirs:
                continue
            if e.is_dir() and not e.is_symlink():
                out["dirs"].append(e.name)
            elif e.is_file():
                out["files"].append(e.name)
            if len(out["dirs"]) + len(out["files"]) >= 400:
                out["truncated"] = True
                break
    except OSError:
        pass


@portal_bp.route("/bindings/<binding_id>/browse")
@role_required(*EDIT_ROLES)
def binding_browse(binding_id):
    """Directory browser for onboarding — bounded, contained JSON
    listing inside the checkout. Never executes or installs."""
    from ..discovery.base import SKIP_DIRS, safe_under
    binding = _binding_or_404(binding_id)
    base = (Path(binding.worktree_path or "") /
            canonical_repo_path(binding.subdirectory or ""))
    base = base.resolve()
    rel = clean_repo_path(request.args.get("path"), strip_slashes=True)
    target = (base / rel).resolve()
    out = {"path": rel, "dirs": [], "files": [], "truncated": False}
    if not binding.worktree_path or not base.is_dir() or \
            not safe_under(target, base):
        return out
    if not target.is_dir():
        return out
    _browse_entries(target, out, SKIP_DIRS)
    return out


# ---------- suites ----------

def _posted_repo_refs(field="case_refs"):
    """Posted repository object references in canonical portable form."""
    return [canonical_repo_path(value.strip())
            for value in request.form.getlist(field) if value.strip()]


def _case_ref_choices(cases):
    """WTForms choices plus legacy Windows spellings for validation only."""
    choices = []
    for case in cases:
        choices.append((case, case))
        legacy = case.replace("/", "\\")
        if legacy != case:
            choices.append((legacy, legacy))
    return choices


@portal_bp.route("/projects/<project_id>/suites", methods=["POST"])
@role_required(*EDIT_ROLES)
def create_suite(project_id):
    project = _project_or_404(project_id)
    form = SuiteForm()
    binding = (db.session.get(GitBinding, form.binding_id.data)
               if form.binding_id.data else
               GitBinding.query.filter_by(
                   project_id=project.id).first())
    cases = gitsync.list_test_cases(binding) if binding else []
    form.case_refs.choices = _case_ref_choices(cases)
    if form.validate_on_submit():
        # posted refs — validate explicitly after canonicalizing the
        # legacy Windows separator spelling to the portable identity
        refs = _posted_repo_refs()
        if binding and refs:
            valid = set(gitsync.list_test_cases(binding))
            bad = [x for x in refs if x not in valid]
            if bad:
                flash("Some cases are not in the selected binding's "
                      f"source: {', '.join(bad[:3])}", "error")
                return redirect(url_for(
                    PORTAL_PROJECT_DETAIL, project_id=project.id))
        suite = Suite(project_id=project.id, name=form.name.data.strip(),
                      description=form.description.data or "",
                      imported=bool(binding))
        db.session.add(suite)
        db.session.flush()  # id assigned before entries reference it
        for i, ref in enumerate(refs):
            db.session.add(SuiteEntry(
                suite_id=suite.id, order=i, case_ref=ref))
        suite.content_hash = _suite_hash(suite)
        record_audit(current_user.username, "suite.created", suite.id)
    else:
        errs = "; ".join(
            f"{k}: {', '.join(v[:2])}"
            for k, v in form.errors.items())
        if errs:
            flash(f"Suite not created — {errs}", "error")
    return redirect(url_for(PORTAL_PROJECT_DETAIL, project_id=project_id))


@portal_bp.route("/projects/<project_id>/suites/new")
@role_required(*EDIT_ROLES)
def suite_new(project_id):
    project = _project_or_404(project_id)
    bindings = GitBinding.query.filter_by(project_id=project.id).all()
    binding = bindings[0] if bindings else None
    cases = (gitsync.list_test_cases(binding)
             if binding else [])
    return render_template(
        PORTAL_SUITE_EDIT_HTML, project=project, suite=None,
        binding=binding, bindings=bindings, cases=cases, selected=[],
        suite_form=SuiteForm(), can_edit=True)


@portal_bp.route("/suites/<suite_id>/edit")
@role_required(*EDIT_ROLES)
def suite_edit(suite_id):
    suite = db.session.get(Suite, suite_id)
    if suite is None:
        abort(404)
    _project_or_404(suite.project_id)
    if suite.readonly:
        abort(409)
    project = suite.project
    bindings = GitBinding.query.filter_by(project_id=project.id).all()
    binding = bindings[0] if bindings else None
    cases = (gitsync.list_test_cases(binding)
             if binding else [])
    selected = [canonical_repo_path(e.case_ref) for e in sorted(
        suite.entries, key=lambda e: e.order) if e.enabled]
    # keep selected-but-absent refs visible in the selector
    for c in selected:
        if c not in cases:
            cases.append(c)
    return render_template(
        PORTAL_SUITE_EDIT_HTML, project=project, suite=suite,
        binding=binding, bindings=bindings, cases=cases,
        selected=selected,
        suite_form=SuiteForm(), can_edit=True)


@portal_bp.route("/suites/<suite_id>/save", methods=["POST"])
@role_required(*EDIT_ROLES)
def save_suite(suite_id):
    suite = db.session.get(Suite, suite_id)
    if suite is None:
        abort(404)
    _project_or_404(suite.project_id)
    if suite.readonly:
        abort(409)
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    refs = _posted_repo_refs()
    bindings = GitBinding.query.filter_by(
        project_id=suite.project_id).all()
    binding = bindings[0] if bindings else None
    if binding and refs:
        valid = set(gitsync.list_test_cases(binding))
        bad = [r for r in refs if r not in valid]
        if bad:
            # re-render with the user's work preserved
            return render_template(
                PORTAL_SUITE_EDIT_HTML, project=suite.project,
                suite=suite, binding=binding, bindings=bindings,
                cases=gitsync.list_test_cases(binding),
                selected=refs,
                suite_form=SuiteForm(), can_edit=True,
                posted_name=name,
                error=("Some cases are not in the binding's source: "
                       + ", ".join(bad[:3])))
    if not name:
        return render_template(
            PORTAL_SUITE_EDIT_HTML, project=suite.project,
            suite=suite, binding=binding, bindings=bindings,
            cases=(gitsync.list_test_cases(binding)
                   if binding else []),
            selected=refs, suite_form=SuiteForm(), can_edit=True,
            posted_name=name,
            error="Suite name is required.")
    # wholesale ordered replacement — positions come from the selector
    for e in suite.entries:
        db.session.delete(e)
    db.session.flush()
    for i, ref in enumerate(dict.fromkeys(refs)):   # dedupe, keep order
        db.session.add(SuiteEntry(suite_id=suite.id, order=i,
                                  case_ref=ref))
    suite.name = name
    suite.description = description
    suite.version += 1
    suite.content_hash = _suite_hash(suite)
    record_audit(current_user.username, "suite.saved", suite.id)
    flash("Suite saved.", "info")
    return redirect(url_for(PORTAL_SUITE_DETAIL, suite_id=suite.id))


@portal_bp.route("/suites/<suite_id>")
@login_required
def suite_detail(suite_id):
    from ..execution import DiscoveredItem
    suite = db.session.get(Suite, suite_id)
    if suite is None:
        abort(404)
    _project_or_404(suite.project_id)
    can_run = current_user.role.value in ("admin", "test_manager", "tester")
    binding = GitBinding.query.filter_by(project_id=suite.project_id).first()
    from ..execution import Runner, RuntimeConnection
    runners = [x for x in Runner.query.filter_by(enabled=True).all()
               if not x.draining]
    runtimes = [x for x in
                RuntimeConnection.query.filter_by(enabled=True).all()
                if (not json.loads(x.allowed_projects or "[]")
                    or suite.project_id in json.loads(
                        x.allowed_projects or "[]"))]
    from ..tm.link_svc import object_panel_to
    return render_template(
        "portal/suite_detail.html", suite=suite,
        tm_link_panel=object_panel_to(current_user, "suite", suite),
        can_author=GitBinding.query.filter_by(
            project_id=suite.project_id,
            authoring_writable=True).count() > 0, can_run=can_run,
        source_items=[i for i in DiscoveredItem.query.filter_by(
            project_id=suite.project_id).all()
            if i.kind in ("suite", "collection")],
        profiles=[i.name for i in DiscoveredItem.query.filter_by(
            project_id=suite.project_id, kind="profile")],
        binding=binding, plain_form=PlainForm(),
        workers=runners, runtimes=runtimes)


def _history_matrix(exs):
    """Case × execution matrix from a chronological execution list —
    rows keyed by case_ref (source identity, not display name)."""
    from ..execution import TestResult
    ids = [e.id for e in exs]
    rows = (TestResult.query.filter(TestResult.execution_id.in_(ids))
            .all() if ids else [])
    cases = {}
    for r in rows:
        cell = cases.get(r.case_ref)
        if cell is None:
            cell = cases[r.case_ref] = {
                "ref": r.case_ref, "name": r.case_name or r.case_ref,
                "cells": {}, "statuses": set(), "unresolved": False}
        cell["cells"][r.execution_id] = r.status.value
        cell["statuses"].add(r.status.value)
        cell["unresolved"] = cell["unresolved"] or r.unresolved
    for c in cases.values():
        c["flaky"] = "passed" in c["statuses"] and \
            len(c["statuses"] - {"skipped"}) > 1
        c["always_failing"] = bool(c["statuses"]) and \
            c["statuses"] <= {"failed", "error"}
    return sorted(cases.values(),
                  key=lambda c: (not c["flaky"],
                                 not c["always_failing"],
                                 c["name"].lower()))


_TERMINAL_FOR_MATRIX = [ExecutionState.COMPLETED,
                        ExecutionState.FAILED,
                        ExecutionState.CANCELED]


@portal_bp.route("/suites/<suite_id>/matrix")
@login_required
def suite_matrix(suite_id):
    """Case × execution history matrix (§8). A flake shows as a mixed
    row, a persistent regression as a uniformly-failing one. Skips
    stay visible as skips; unresolved rows are marked, not guessed."""
    suite = db.session.get(Suite, suite_id)
    if suite is None:
        abort(404)
    _project_or_404(suite.project_id)
    exs = (Execution.query.filter(
        Execution.suite_id == suite_id,
        Execution.state.in_(_TERMINAL_FOR_MATRIX))
        .order_by(Execution.created_at.desc(), Execution.id.desc())
        .limit(15).all())
    exs = [e for e in reversed(exs)
           if current_user.project_allowed(e.project_id or "")]
    return render_template(
        "portal/suite_matrix.html", suite=suite, item=None,
        executions=exs, cases=_history_matrix(exs))


@portal_bp.route("/discovered/<item_id>/matrix")
@login_required
def discovered_matrix(item_id):
    """Same matrix for a repository-discovered suite/collection —
    its own run history (flake + regression view)."""
    from ..execution import DiscoveredItem
    item = db.session.get(DiscoveredItem, item_id)
    if item is None:
        abort(404)
    _project_or_404(item.project_id)
    exs = (Execution.query.filter(
        Execution.source_item_id == item_id,
        Execution.state.in_(_TERMINAL_FOR_MATRIX))
        .order_by(Execution.created_at.desc(), Execution.id.desc())
        .limit(15).all())
    exs = [e for e in reversed(exs)
           if current_user.project_allowed(e.project_id or "")]
    return render_template(
        "portal/suite_matrix.html", suite=None, item=item,
        executions=exs, cases=_history_matrix(exs))


# ---------- executions ----------

@portal_bp.route("/discovered/<item_id>")
@login_required
def discovered_detail(item_id):
    from ..execution import DiscoveredItem
    item = db.session.get(DiscoveredItem, item_id)
    if item is None:
        abort(404)
    _project_or_404(item.project_id)
    from ..execution import Runner, RuntimeConnection
    runners = [x for x in Runner.query.filter_by(enabled=True).all()
               if not x.draining]
    runtimes = RuntimeConnection.query.filter_by(enabled=True).all()
    profiles = [i.name for i in DiscoveredItem.query.filter_by(
        binding_id=item.binding_id, kind="profile")]
    b2 = db.session.get(GitBinding, item.binding_id)
    coll_detail = None
    if item.kind == "collection" and b2 and b2.worktree_path:
        coll_detail = gitsync.parse_collection_detail(
            os.path.join(b2.worktree_path, item.path))
    releases = [r for r in Release.query.filter_by(
        project_id=item.project_id).all()
        if r.status in ("draft", "in_progress")]
    from ..tm.link_svc import object_panel_to
    return render_template(
        "portal/discovered_detail.html", item=item, workers=runners,
        tm_link_panel=object_panel_to(current_user, "discovered_item", item),
        releases=releases,
        coll_detail=coll_detail,
        runtimes=runtimes, profiles=profiles,
        plain_form=PlainForm(),
        can_author=bool(b2 and b2.authoring_writable and
                        current_user.role.value in
                        ("admin", "test_manager")),
        binding=b2,
        can_run=current_user.role.value in
        ("admin", "test_manager", "tester"))


# ------------------------------------------------ product collections (C1/U2)
# CRUD over collections_svc — the service owns validation rules (single
# target per entry, no nesting, content_hash maintenance). These routes
# are thin: auth + project scope + form handling only.


def _collection_or_404(coll_id):
    from ..execution import Collection
    coll = db.session.get(Collection, coll_id)
    if coll is None:
        abort(404)
    _project_or_404(coll.project_id)
    return coll


@portal_bp.route("/projects/<project_id>/collections/new", methods=["POST"])
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def collection_new(project_id):
    from .. import collections_svc
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    try:
        coll = collections_svc.create_collection(
            project.id, request.form.get("name", ""),
            description=request.form.get("description", ""),
            run_mode=request.form.get("run_mode", "sequential"),
            created_by=current_user.username)
    except collections_svc.CollectionError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                project_id=project_id, tab="test",
                                subtab="collections"))
    record_audit(current_user.username, "collection.created", coll.id)
    flash(f"Collection {coll.name!r} created.", "info")
    return redirect(url_for(PORTAL_COLLECTION_DETAIL, coll_id=coll.id))


@portal_bp.route("/collections/<coll_id>")
@login_required
def collection_detail(coll_id):
    coll = _collection_or_404(coll_id)
    entries = sorted(coll.entries, key=lambda e: e.order)
    # member labels resolve through suites or discovered items
    rows = []
    for e in entries:
        if e.suite_id:
            s = db.session.get(Suite, e.suite_id)
            rows.append({"entry": e, "kind": "suite",
                         "label": s.name if s else "(missing suite)",
                         "missing": s is None})
        else:
            from ..execution import DiscoveredItem
            it = db.session.get(DiscoveredItem, e.repo_item_id)
            rows.append({"entry": e, "kind": "repo",
                         "label": (it.name or it.path) if it else "(missing item)",
                         "missing": it is None})
    suites = Suite.query.filter_by(project_id=coll.project_id).all()
    can_edit = current_user.role.value in ("admin", "test_manager")
    recent = (Execution.query
              .filter_by(collection_id=coll.id)
              .order_by(Execution.created_at.desc()).limit(20).all())
    from ..tm.link_svc import object_panel_to
    return render_template("portal/collection_detail.html", coll=coll,
                           rows=rows, suites=suites, can_edit=can_edit,
                           tm_link_panel=object_panel_to(
                               current_user, "collection", coll),
                           recent_executions=recent,
                           plain_form=PlainForm(), project=coll.project)


@portal_bp.route("/collections/<coll_id>/run", methods=["POST"])
@role_required(*RUN_ROLES)
def collection_run(coll_id):
    """Run a product collection: every member is dispatched through the
    EXISTING pipeline (collections_svc.dispatch_collection ->
    create_execution), each execution linked back for result
    navigation. Authorization is the same RUN_ROLES boundary as the
    tree run action — hiding the button is never the enforcement."""
    from .. import collections_svc
    coll = _collection_or_404(coll_id)
    PlainForm().validate_on_submit()
    run_config = {
        "profile": request.form.get("execution_profile") or "default",
        "browser": request.form.get("browser_type", "").strip(),
        "runner_id": request.form.get("runner_id", "").strip(),
        "runtime_id": request.form.get("runtime_id", "").strip(),
        "timeout_seconds":
            int(request.form.get("timeout_seconds") or 0),
        "queue_timeout_seconds":
            int(request.form.get("queue_timeout_seconds") or 0),
    }
    try:
        _, children = collections_svc.dispatch_collection(
            coll, current_user.username, run_config)
    except collections_svc.CollectionError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_COLLECTION_DETAIL,
                                coll_id=coll.id))
    except dispatch.DispatchError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_COLLECTION_DETAIL,
                                coll_id=coll.id))
    flash(f"Collection run dispatched: {len(children)} member(s) — "
          f"members run sequentially in entry order.", "success")
    return redirect(url_for(PORTAL_COLLECTION_DETAIL,
                            coll_id=coll.id))


@portal_bp.route("/collections/<coll_id>/entries", methods=["POST"])
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def collection_add_entry(coll_id):
    from .. import collections_svc
    coll = _collection_or_404(coll_id)
    PlainForm().validate_on_submit()
    suite_id = request.form.get("suite_id", "").strip() or None
    repo_item_id = request.form.get("repo_item_id", "").strip() or None
    try:
        collections_svc.add_entry(coll, suite_id=suite_id,
                                  repo_item_id=repo_item_id)
        db.session.commit()
    except collections_svc.CollectionError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for(PORTAL_COLLECTION_DETAIL, coll_id=coll.id))


@portal_bp.route("/collections/<coll_id>/entries/<entry_id>/delete",
                 methods=["POST"])
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def collection_remove_entry(coll_id, entry_id):
    from .. import collections_svc
    coll = _collection_or_404(coll_id)
    PlainForm().validate_on_submit()
    try:
        collections_svc.remove_entry(coll, entry_id)
        db.session.commit()
    except collections_svc.CollectionError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for(PORTAL_COLLECTION_DETAIL, coll_id=coll.id))


@portal_bp.route("/collections/<coll_id>/entries/<entry_id>/move",
                 methods=["POST"])
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def collection_move_entry(coll_id, entry_id):
    """Order is a membership property — swap with the neighbor in the
    requested direction so concurrent edits cannot produce duplicates."""
    coll = _collection_or_404(coll_id)
    PlainForm().validate_on_submit()
    direction = request.form.get("direction", "")
    entries = sorted(coll.entries, key=lambda e: e.order)
    idx = next((i for i, e in enumerate(entries) if e.id == entry_id), None)
    if idx is None:
        abort(404)
    if direction == "up":
        swap = idx - 1
    elif direction == "down":
        swap = idx + 1
    else:
        swap = None
    if swap is not None and 0 <= swap < len(entries):
        entries[idx].order, entries[swap].order = (
            entries[swap].order, entries[idx].order)
        db.session.commit()
    return redirect(url_for(PORTAL_COLLECTION_DETAIL, coll_id=coll.id))


@portal_bp.route("/collections/<coll_id>/delete", methods=["POST"])
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def collection_delete(coll_id):
    coll = _collection_or_404(coll_id)
    PlainForm().validate_on_submit()
    pid = coll.project_id
    db.session.delete(coll)
    record_audit(current_user.username, "collection.deleted", coll.id)
    db.session.commit()
    flash("Collection deleted.", "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL, project_id=pid,
                            tab="test", subtab="collections"))


@portal_bp.route("/discovered/<item_id>/run", methods=["POST"])
@role_required(*RUN_ROLES)
def run_discovered(item_id):
    from ..execution import DiscoveredItem
    item = db.session.get(DiscoveredItem, item_id)
    if item is None:
        abort(404)
    # Dispatch gate: legacy suite/collection items, plus any
    # framework-project item the adapter marked selectable
    # (file/test/scenario). Candidate items (selectable=False) and
    # invalidated configs are rejected server-side in
    # create_execution via _fp_item_gate.
    _dispatchable = (item.selectable and
                     (item.kind in ("suite", "collection") or
                      item.framework_project_id))
    if not _dispatchable:
        abort(404)
    _project_or_404(item.project_id)
    PlainForm().validate_on_submit()
    binding = db.session.get(GitBinding, item.binding_id)
    run_config = {
        "profile": request.form.get("execution_profile") or "default",
        "browser": request.form.get("browser_type", "").strip(),
        "runner_id": request.form.get("runner_id", "").strip(),
        "runtime_id": request.form.get("runtime_id", "").strip(),
        "timeout_seconds":
            int(request.form.get("timeout_seconds") or 0),
        "queue_timeout_seconds":
            int(request.form.get("queue_timeout_seconds") or 0),
        "parallel":
            min(max(int(request.form.get("parallel") or 0), 0), 64),
        "parallel_mode": request.form.get("parallel_mode", "").strip(),
        "shard_index": int(request.form.get("shard_index") or 0),
        "shard_total": int(request.form.get("shard_total") or 0),
        "suite_path": item.path,
        "robot_test": request.form.get("robot_test", "").strip(),
        "robot_include": request.form.get("robot_include", "").strip(),
        "robot_exclude": request.form.get("robot_exclude", "").strip(),
        "pytest_keyword": request.form.get("pytest_keyword", "").strip(),
        "pytest_markers": request.form.get("pytest_markers", "").strip(),
        "collection": item.kind == "collection",
        # Checkbox contract: hidden "0" + checkbox "on". Absent key
        # (non-form clients) = default enabled; present without "on"
        # = explicitly disabled.
        "retry_enabled": ("retry_enabled" not in request.form) or
            ("on" in request.form.getlist("retry_enabled")),
        "max_attempts": int(request.form.get("max_attempts") or 3),
    }
    try:
        ex = dispatch.create_execution(
            current_user.username, binding=binding,
            release_id=(request.form.get("release_id") or None),
            source_sha=binding.last_synced_sha if binding else "",
            run_config=run_config, source_item=item,
            trigger_origin="manual", commit=False)
    except dispatch.DispatchError as exc:
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_DISCOVERED_DETAIL,
                              item_id=item.id))
    record_audit(current_user.username, "execution.queued", ex.id)
    flash(f"Execution {ex.id[:8]} queued for "
          f"{item.kind} {item.path!r}.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL, execution_id=ex.id))


def _partition_run_config(rt, item):
    return {
        "runtime_id": rt.id,
        "runner_id": request.form.get("runner_id", "").strip(),
        "browser": request.form.get("browser_type", "").strip(),
        "timeout_seconds": int(request.form.get("timeout_seconds") or 0),
        "queue_timeout_seconds":
            int(request.form.get("queue_timeout_seconds") or 0),
        "suite_path": item.path,
        "collection": item.kind == "collection",
    }


def _partition_units(kind, binding, count):
    if kind == "cypress":
        specs = dispatch.discover_cypress_specs(
            binding, sha=binding.last_synced_sha or "",
            spec_pattern=request.form.get("spec_pattern", ""),
            exclude_pattern=request.form.get("exclude_pattern", ""),
            selection=[x for x in request.form.get(
                "selected_specs", "").splitlines() if x.strip()])
        return dispatch.partition_units(specs, count, "spec group", "specs")
    if kind == "playwright":
        return dispatch.playwright_shard_units(count)
    raise dispatch.DispatchError(
        f"partitioned runs support playwright and cypress runtimes "
        f"(got {kind!r})")


@portal_bp.route("/discovered/<item_id>/partition", methods=["POST"])
@role_required(*RUN_ROLES)
def partition_discovered(item_id):
    """Preview or submit a partitioned unit run.

    mode=preview resolves the manifest and renders the assignment;
    mode=run freezes it into the unit children and queues them. The
    preview is advisory — the run re-resolves and re-validates
    everything server-side."""
    from ..execution import DiscoveredItem
    item = db.session.get(DiscoveredItem, item_id)
    if item is None or item.kind not in ("suite", "collection"):
        abort(404)
    _project_or_404(item.project_id)
    PlainForm().validate_on_submit()
    binding = db.session.get(GitBinding, item.binding_id)
    rt = db.session.get(RuntimeConnection,
                        request.form.get("runtime_id", "").strip())
    if rt is None or not rt.enabled:
        flash("Select a runtime for the partition run.", "error")
        return redirect(url_for(PORTAL_DISCOVERED_DETAIL,
                                item_id=item.id))
    kind = rt.runtime_kind or "kre"
    try:
        n = int(request.form.get("unit_count") or 0)
        run_config = _partition_run_config(rt, item)
        units = _partition_units(kind, binding, n)
        if request.form.get("mode") == "preview":
            return render_template(
                "portal/partition_preview.html", item=item,
                units=units, runtime=rt, form=request.form,
                plain_form=PlainForm())
        run_config.update({
            "release_id": request.form.get("release_id") or None})
        parent, exs = dispatch.create_unit_run(
            current_user.username, units, commit=False, binding=binding,
            release_id=(request.form.get("release_id") or None),
            source_sha=binding.last_synced_sha if binding else "",
            run_config=run_config, source_item=item)
    except dispatch.DispatchError as exc:
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_DISCOVERED_DETAIL,
                                item_id=item.id))
    record_audit(current_user.username, "execution.unit_run_queued",
                 parent.id)
    flash(f"Unit run {parent.id[:8]} queued — {len(exs)} units "
          f"dispatch independently through capacity.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                            execution_id=parent.id))


@portal_bp.route("/executions/<execution_id>/delete",
             methods=["POST"])
@role_required(*EDIT_ROLES)
def delete_execution(execution_id):
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    ex.deletion_status = "pending"
    db.session.add(OutboxEvent(
        kind="report-delete",
        payload_json=json.dumps({"execution_id": ex.id})))
    record_audit(current_user.username, "execution.delete_queued",
                 ex.id)
    flash("Deletion queued — the repository report will be removed "
          "first, then the execution record.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=ex.id))


@portal_bp.route("/executions/<execution_id>/publish",
             methods=["POST"])
@role_required(*EDIT_ROLES)
def publish_execution_report(execution_id):
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    ex.report_pub_status = "pending"
    db.session.add(OutboxEvent(
        kind="report-publish",
        payload_json=json.dumps({"execution_id": ex.id})))
    record_audit(current_user.username, "execution.publish_queued",
                 ex.id)
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=ex.id))


@portal_bp.route("/suites/<suite_id>/sync-to-repo", methods=["POST"])
@role_required(*EDIT_ROLES)
def sync_suite_to_repo(suite_id):
    """Export an App suite into a native-authoring draft — same
    draft/diff/publish flow as repo-created definitions."""
    from .. import authoring
    suite = db.session.get(Suite, suite_id)
    if suite is None:
        abort(404)
    _project_or_404(suite.project_id)
    binding = GitBinding.query.filter_by(
        project_id=suite.project_id, authoring_writable=True).first()
    if binding is None:
        flash("Enable Source authoring on a binding first.", "error")
        return redirect(url_for(PORTAL_SUITE_DETAIL,
                              suite_id=suite.id))
    PlainForm().validate_on_submit()
    name = suite.name.replace(" ", "_")
    d = authoring.open_new_draft(
        current_user.username, binding, "suite",
        f"Test Suites/{name}.ts", suite.name, commit=False)
    refs = [canonical_repo_path(e.case_ref) for e in
            sorted(suite.entries, key=lambda e: e.order)]
    d.members_json = json.dumps(refs)
    record_audit(current_user.username, "suite.sync_to_repo", suite.id)
    flash("Draft created — review the diff and publish.", "info")
    return redirect(url_for(PORTAL_AUTHOR_ITEM,
                            item_id="", draft_id=d.id))


@portal_bp.route("/bindings/<binding_id>/author-new", methods=["POST"])
@role_required(*EDIT_ROLES)
def author_new(binding_id):
    from .. import authoring
    binding = db.session.get(GitBinding, binding_id)
    if binding is None:
        abort(404)
    _project_or_404(binding.project_id)
    if not binding.authoring_writable:
        abort(403)
    PlainForm().validate_on_submit()
    kind = request.form.get("kind", "suite")
    name = request.form.get("name", "").strip() or "New"
    path = clean_repo_path(request.form.get("path", "")).strip()
    if not path or ".." in path or path.startswith("/"):
        flash("A safe repository-relative path is required.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                              project_id=binding.project_id))
    refs = _posted_repo_refs()
    d = authoring.open_new_draft(current_user.username, binding,
                                 kind, path, name)
    if refs:
        # suites dedupe by case identity; collections keep repeated
        # suite entries (same suite, different per-entry config)
        d.members_json = json.dumps(refs if kind == "collection"
                                  else list(dict.fromkeys(refs)))
        db.session.commit()
    item = _draft_item(d)
    return redirect(url_for(PORTAL_AUTHOR_ITEM,
                            item_id=item.id if item else "new",
                            draft_id=d.id))


@portal_bp.route("/discovered/<item_id>/author")
@role_required(*EDIT_ROLES)
def author_item(item_id):
    from .. import authoring
    from ..execution import AuthoringDraft, DiscoveredItem
    draft = db.session.get(AuthoringDraft,
                           request.args.get("draft_id", ""))
    if draft is None:
        if item_id == "new":
            abort(404)   # draft_id required for draft-only authoring
        item = db.session.get(DiscoveredItem, item_id)
        if item is None or item.kind not in ("suite", "collection"):
            abort(404)
        _project_or_404(item.project_id)
        b = db.session.get(GitBinding, item.binding_id)
        if not (b and b.authoring_writable):
            abort(403)
        item_path = canonical_repo_path(item.path)
        draft = next(
            (row for row in AuthoringDraft.query.filter_by(
                binding_id=item.binding_id, owner=current_user.username,
                status="draft").all()
             if canonical_repo_path(row.path) == item_path), None)
        if draft is None:
            draft = authoring.open_draft(current_user.username, item)
    else:
        _project_or_404(draft.project_id)
        if draft.owner != current_user.username:
            abort(403)
        b = db.session.get(GitBinding, draft.binding_id)
        item = db.session.get(DiscoveredItem, item_id)
    avail = (gitsync.list_test_cases(b) if draft.kind == "suite"
             else [canonical_repo_path(i.path)
                   for i in DiscoveredItem.query.filter_by(
                       binding_id=b.id, kind="suite")])
    return render_template(
        "portal/author_edit.html", item=item, draft=draft, binding=b,
        cases=avail, diff=authoring.draft_diff(draft),
        review_sig=authoring.draft_signature(draft),
        disabled=[f"{i}:{m}" for i, m in enumerate(draft.members())
                  if draft.member_cfg().get(f"{i}:{m}",
                                            draft.member_cfg().get(m, {}))
                  .get("isRun") == "false"],
        plain_form=PlainForm())


def _draft_item(draft):
    from ..execution import DiscoveredItem
    draft_path = canonical_repo_path(draft.path)
    return next(
        (item for item in DiscoveredItem.query.filter_by(
            binding_id=draft.binding_id).all()
         if canonical_repo_path(item.path) == draft_path), None)


def _author_member_base(cfg, draft, index, ref):
    key = f"{index}:{ref}" if draft.kind == "collection" else ref
    return key, dict(cfg.get(key) or cfg.get(ref) or {})


def _save_collection_member_cfg(cfg, key, index):
    cfg[key]["runEnabled"] = (
        "true" if request.form.get(
            f"membercfg_{index}_runEnabled") else "false")
    for field in ("profileName", "runConfigurationId"):
        value = request.form.get(f"membercfg_{index}_{field}")
        if value:
            cfg[key][field] = value
    # canonical: isRun mirrors runEnabled — cannot diverge
    cfg[key]["isRun"] = cfg[key]["runEnabled"]


def _save_author_member_cfg(draft):
    # per-member enabled state: enabled[] mirrors case_refs order
    enabled = set(request.form.getlist("member_enabled"))
    cfg = draft.member_cfg()
    for i, ref in enumerate(draft.members()):
        # idx+ref key keeps same-suite entries independent; legacy
        # ref-only keys remain readable as a fallback
        # collections: idx+ref (repeated suites stay independent);
        # suites: ref key (members unique by case identity)
        key, base = _author_member_base(cfg, draft, i, ref)
        cfg[key] = dict(base, isRun=("true" if ref in enabled
                                     else "false"))
        if draft.kind == "collection":
            _save_collection_member_cfg(cfg, key, i)
    draft.member_cfg_json = json.dumps(cfg)


def _save_author_settings(draft):
    # suite-level editable settings (verified .ts fields)
    st = draft.settings()
    for k in ("description", "tag", "isRerun", "numberOfRerun",
              "rerunFailedTestCasesOnly", "rerunImmediately",
              "pageLoadTimeout", "pageLoadTimeoutDefault",
              "delayBetweenInstances", "executionMode",
              "maxConcurrentInstances"):
        v = request.form.get(f"setting_{k}")
        if v is not None and v != "":
            st[k] = v
    for k in ("isRerun", "rerunFailedTestCasesOnly",
              "rerunImmediately", "pageLoadTimeoutDefault"):
        if request.form.get(f"setting_{k}") is None:
            st[k] = "false"
    draft.settings_json = json.dumps(st)


@portal_bp.route("/author/<draft_id>/save", methods=["POST"])
@role_required(*EDIT_ROLES)
def author_save(draft_id):
    from ..execution import AuthoringDraft
    draft = db.session.get(AuthoringDraft, draft_id)
    if draft is None or draft.owner != current_user.username:
        abort(404)
    _project_or_404(draft.project_id)
    PlainForm().validate_on_submit()
    refs = _posted_repo_refs()
    draft.members_json = json.dumps(
        refs if draft.kind == "collection"
        else list(dict.fromkeys(refs)))
    name = request.form.get("name", "").strip()
    if name:
        draft.name = name
    _save_author_member_cfg(draft)
    _save_author_settings(draft)
    record_audit(current_user.username, "author.draft_saved", draft.id)
    item = _draft_item(draft)
    return redirect(url_for(PORTAL_AUTHOR_ITEM,
                            item_id=item.id if item else "",
                            draft_id=draft.id))


@portal_bp.route("/author/<draft_id>/publish", methods=["POST"])
@role_required(*EDIT_ROLES)
def author_publish(draft_id):
    from .. import authoring
    from ..execution import AuthoringDraft
    draft = db.session.get(AuthoringDraft, draft_id)
    if draft is None or draft.owner != current_user.username:
        abort(404)
    _project_or_404(draft.project_id)
    PlainForm().validate_on_submit()
    res = authoring.publish_draft(
        draft, request.form.get("review_sig", ""), commit=False)
    if res.get("error"):
        flash(f"Publish failed: {res['error']}", "error")
    else:
        flash("Published to the authoring branch — syncing "
              "inventory.", "info")
        # publish -> auto-sync: the new/edited definition appears
        # under Repository Suites without a manual Sync click.
        db.session.add(OutboxEvent(
            kind="git-sync",
            payload_json=json.dumps(
                {"binding_id": draft.binding_id})))
        record_audit(current_user.username, "author.published",
                     draft.id)
        db.session.commit()
    item = _draft_item(draft)
    return redirect(url_for(PORTAL_AUTHOR_ITEM,
                            item_id=item.id if item else "",
                            draft_id=draft.id))


@portal_bp.route("/author/<draft_id>/abandon", methods=["POST"])
@role_required(*EDIT_ROLES)
def author_abandon(draft_id):
    from ..execution import AuthoringDraft
    draft = db.session.get(AuthoringDraft, draft_id)
    if draft is None or draft.owner != current_user.username:
        abort(404)
    _project_or_404(draft.project_id)
    PlainForm().validate_on_submit()
    draft.status = "abandoned"
    record_audit(current_user.username, "author.abandoned", draft.id)
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=draft.project_id))


def _execution_id_prefix_filter(query, args):
    prefix = args.get("q", "").strip()
    return (query.filter(Execution.id.startswith(prefix[:32]))
            if prefix else query)


def _execution_enum_filter(query, args, field, enum):
    value = args.get(field, "")
    if not value:
        return query
    try:
        return query.filter(getattr(Execution, field) == enum(value))
    except ValueError:
        return query


def _execution_environment_filter(query, environment):
    if not environment:
        return query
    return query.filter(Execution.environment.is_(None)
                        if environment == "__none__" else
                        Execution.environment == environment)


def _execution_role_filter(query, role):
    if role in ("parent", "unit"):
        return query.filter(Execution.role == role)
    if role == "dispatch":
        return query.filter(Execution.role.in_(("", "unit")))
    return query

def _apply_execution_search_filters(query, args):
    if args.get("q", "").strip():
        query = query.filter(Execution.id.startswith(args["q"].strip()[:32]))
    if args.get("project_id", ""):
        query = query.filter(Execution.project_id == args["project_id"])
    return query


def _apply_execution_enum_filters(query, args):
    if args.get("state", ""):
        try:
            query = query.filter(Execution.state ==
                                 ExecutionState(args["state"]))
        except ValueError:
            pass
    if args.get("outcome", ""):
        try:
            query = query.filter(Execution.outcome == Outcome(args["outcome"]))
        except ValueError:
            pass
    return query


def _apply_execution_scalar_filters(query, args):
    for field in ("runner_id", "schedule_id", "suite_id"):
        if args.get(field, ""):
            query = query.filter(getattr(Execution, field) == args[field])
    if args.get("environment", ""):
        environment = args["environment"]
        query = query.filter(Execution.environment.is_(None)
                             if environment == "__none__" else
                             Execution.environment == environment)
    return query


def _apply_execution_kind_filters(query, args):
    if args.get("role", "") in ("parent", "unit"):
        query = query.filter(Execution.role == args["role"])
    elif args.get("role", "") == "dispatch":
        query = query.filter(Execution.role.in_(("", "unit")))
    if args.get("origin", "") in ("live", "imported"):
        query = query.filter(Execution.origin == args["origin"])
    if args.get("framework", ""):
        query = query.filter(Execution.framework == args["framework"])
    return query

def _apply_basic_execution_filters(query, args):
    query = _apply_execution_search_filters(query, args)
    query = _apply_execution_enum_filters(query, args)
    query = _apply_execution_scalar_filters(query, args)
    return _apply_execution_kind_filters(query, args)


def _visible_execution_scope(member_ids):
    scope = Execution.query
    if member_ids is not None:
        scope = scope.filter(Execution.project_id.in_(member_ids))
    return scope


def _apply_final_execution_filter(query, member_ids):
    from .. import analytics
    runs = analytics.resolve_logical_runs(
        _visible_execution_scope(member_ids).limit(50000).all())
    final_ids = [run["final"].id for run in runs if run["final"]]
    return query.filter(Execution.id.in_(final_ids))


def _activity_bucket_time(run, mode):
    if mode == "submitted":
        return run["head"].created_at
    return min((member.started_at for member in run["members"]
                if member.started_at), default=None)


def _activity_instant_utc(instant):
    if instant is None or instant.tzinfo is not None:
        return instant
    from datetime import timezone
    return instant.replace(tzinfo=timezone.utc)


def _activity_in_range(instant, low, high):
    return not ((low and instant < low) or (high and instant >= high))

def _activity_date_bounds(args, viewer_zone):
    from .. import usertz
    try:
        return usertz.local_day_bounds(
            args.get("from_date") or None, args.get("to_date") or None,
            viewer_zone)
    except ValueError:
        return None, None


def _activity_aware_instant(instant):
    if instant is None:
        return None
    if instant.tzinfo is None:
        from datetime import timezone
        return instant.replace(tzinfo=timezone.utc)
    return instant


def _activity_run_matches(run, mode, low, high, viewer_zone, dow, hour):
    instant = _activity_aware_instant(_activity_bucket_time(run, mode))
    if instant is None:
        return False
    if (low and instant < low) or (high and instant >= high):
        return False
    local = instant.astimezone(viewer_zone)
    return local.weekday() == dow and local.hour == hour

def _activity_execution_ids(member_ids, args):
    from .. import analytics, usertz
    dow, hour = int(args["dow"]), int(args["hour"])
    mode = args["activity"]
    viewer_zone = usertz.user_zone(current_user)
    low, high = _activity_date_bounds(args, viewer_zone)
    runs = analytics.resolve_logical_runs(
        _visible_execution_scope(member_ids).limit(50000).all())
    return [(run["final"] or run["head"]).id for run in runs
            if _activity_run_matches(run, mode, low, high,
                                     viewer_zone, dow, hour)]


def _activity_filter_requested(args):
    return (args.get("activity") in ("submitted", "started")
            and args.get("dow") is not None
            and args.get("hour") is not None)


def _apply_execution_date_filters(query, args):
    if not (args.get("from_date") or args.get("to_date")):
        return query
    from .. import usertz
    from ..dbcompat import datetime_bound
    try:
        low, high = usertz.local_day_bounds(
            args.get("from_date") or None, args.get("to_date") or None,
            usertz.user_zone(current_user))
    except ValueError:
        low = high = None
    if low is not None:
        query = query.filter(Execution.created_at >= datetime_bound(low))
    if high is not None:
        query = query.filter(Execution.created_at < datetime_bound(high))
    return query


def _execution_filter_options(query):
    from ..execution import Runner
    return {
        "states": [state.value for state in ExecutionState],
        "outcomes": [outcome.value for outcome in Outcome],
        "frameworks": sorted({framework for (framework,) in
                              query.with_entities(
                                  Execution.framework).distinct()}),
        "projects": [project for project in
                     Project.query.order_by(Project.name).all()
                     if current_user.project_allowed(project.id)],
        "runners": Runner.query.order_by(Runner.name).all(),
        "suites": [suite for suite in Suite.query.order_by(Suite.name).all()
                   if current_user.project_allowed(suite.project_id)],
        "environments": sorted({env for (env,) in
                                query.with_entities(
                                    Execution.environment).distinct()
                                if env}),
        "schedules": [schedule for schedule in
                      Schedule.query.order_by(Schedule.name).all()
                      if current_user.project_allowed(schedule.project_id)],
    }

@portal_bp.route("/executions")
@login_required
def executions():
    """Execution history — server-side filters + bounded pagination."""
    query = Execution.query
    member_ids = None
    if current_user.role != Role.ADMIN:
        member_ids = current_user.assigned_project_ids()
        query = query.filter(Execution.project_id.in_(member_ids))
    args = request.args
    query = _apply_basic_execution_filters(query, args)
    if args.get("final", "") == "1":
        query = _apply_final_execution_filter(query, member_ids)
    activity_mode = _activity_filter_requested(args)
    if activity_mode:
        query = query.filter(Execution.id.in_(
            _activity_execution_ids(member_ids, args)))
    elif args.get("from_date") or args.get("to_date"):
        query = _apply_execution_date_filters(query, args)
    page = max(1, int(args.get("page", 1) or 1))
    per = 50
    total = query.count()
    rows = (query.order_by(Execution.created_at.desc(), Execution.id.desc())
            .offset((page - 1) * per).limit(per).all())
    visible = [execution for execution in rows
               if current_user.project_allowed(execution.project_id)]
    page_args = {key: value for key, value in args.items()
                 if key != "page" and value != ""}
    return render_template(
        "portal/executions.html", executions=visible,
        filters=args, total=total, page=page, per=per,
        page_args=page_args,
        **_execution_filter_options(query),
        plain_form=PlainForm(),
        can_run=current_user.role.value in
        ("admin", "test_manager", "tester"))


@portal_bp.route("/reconciliation")
@role_required(Role.ADMIN, Role.TEST_MANAGER)
def reconciliation():
    """Ambiguous-execution queue (§7/A06).

    Every row here either holds runner capacity in an uncertain state
    or needs operator attention before its resources can be trusted:

    - UNKNOWN — original process may still be alive; slot+procs stay
      charged until an admin confirms it stopped (resolve on detail).
    - CANCEL_REQUESTED — cancel in flight; may be racing a submission
      with no persisted Buildbot id (must NOT be force-resolved).
    - non-terminal with an expired lease — inside the ambiguity window
      before the lease sweep marks them UNKNOWN.

    Each row shows the capacity it holds (bb slot + open reservations)
    and how stale its heartbeat/lease is — never a silent stall."""
    from ..execution import ResourceReservation, Runner
    now = utcnow()

    from datetime import timezone as _tz

    def _aware(dt):
        # SQLite returns tz-naive datetimes; treat them as UTC before
        # comparing against the tz-aware `now`.
        return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=_tz.utc)
    from ..dbcompat import datetime_bound
    now_sql = datetime_bound(now)   # SQLite is naive UTC; timestamptz stays aware
    ambiguous = (Execution.query.filter(
        Execution.state.in_([ExecutionState.UNKNOWN,
                             ExecutionState.CANCEL_REQUESTED]))
        .order_by(Execution.created_at).all())
    expired_lease = (Execution.query.filter(
        Execution.state.notin_([
            ExecutionState.COMPLETED, ExecutionState.FAILED,
            ExecutionState.CANCELED, ExecutionState.UNKNOWN,
            ExecutionState.CANCEL_REQUESTED, ExecutionState.QUEUED]),
        Execution.lease_expires_at.isnot(None),
        Execution.lease_expires_at < now_sql).all())
    rows = []
    for ex in ambiguous + expired_lease:
        if not current_user.project_allowed(ex.project_id or ""):
            continue
        resv = ResourceReservation.query.filter_by(
            execution_id=ex.id, released_at=None).all()
        runner = db.session.get(Runner, ex.runner_id) \
            if ex.runner_id else None
        rows.append({
            "ex": ex, "runner": runner, "reservations": resv,
            "lease_age_s": ((now - _aware(ex.lease_expires_at))
                            .total_seconds()
                            if ex.lease_expires_at
                            and _aware(ex.lease_expires_at) < now else 0),
            "heartbeat_age_s": ((now - _aware(ex.heartbeat_at))
                                .total_seconds()
                                if ex.heartbeat_at else None),
        })
    # Orphaned evidence dirs — top-level dirs under managed roots no
    # Execution row owns (crashed confirms, deletion races). Listed
    # only; removal is the explicit admin action below.
    from .. import evidence
    try:
        orphan_dirs = [str(d) for d in evidence.find_orphans()]
    except Exception:
        orphan_dirs = []
    return render_template("portal/reconciliation.html", rows=rows,
                           orphan_dirs=orphan_dirs,
                           plain_form=PlainForm())


@portal_bp.route("/reconciliation/prune-orphans", methods=["POST"])
@role_required(*EDIT_ROLES)
def prune_orphan_evidence():
    """Remove orphaned evidence dirs — explicit admin action.
    prune_orphans re-guards every path at delete time (managed-root
    containment, no symlinks, no live references); it can only ever
    touch application-owned roots."""
    PlainForm().validate_on_submit()
    from .. import evidence
    res = evidence.prune_orphans(dry_run=False, commit=False)
    record_audit(current_user.username, "evidence.orphans_pruned",
                 json.dumps({"removed": res["removed"]}))
    cleanup = (res.get("tm_storage") or {}).get(
        "downloaded_document_cleanup") or {}
    if cleanup.get("failure_details"):
        from ..tm.storage_svc import PURPOSE_DOCUMENT, record_storage_failure
        for failure in cleanup["failure_details"]:
            record_storage_failure(
                "generated-file-delete-retry", failure["destination"],
                PURPOSE_DOCUMENT, failure["message"])
    if res["removed"]:
        flash(f"Removed {len(res['removed'])} orphaned evidence "
              f"dir(s).", "info")
    else:
        flash("No orphaned evidence dirs to remove.", "info")
    return redirect(url_for("portal.reconciliation"))


def _bulk_cancel_one(eid, results):
    ex = db.session.get(Execution, eid)
    if ex is None:
        results["failed"].append(eid[:8])
        return
    if not current_user.project_allowed(ex.project_id):
        results["denied"].append(eid[:8])
        return
    if (current_user.role == Role.TESTER
            and ex.created_by != current_user.username):
        results["denied"].append(eid[:8])
        return
    try:
        ok = dispatch.request_cancel(ex.id, current_user.username,
                                     "bulk-cancel")
        results["canceled" if ok else "skipped"].append(eid[:8])
    except Exception:
        results["failed"].append(eid[:8])


def _bulk_cancel_return_filters():
    try:
        raw = json.loads(request.form.get("ret", "{}") or "{}")
        return {k: str(v)[:128] for k, v in raw.items()
                if k in ("q", "project_id", "state", "outcome",
                         "runner_id", "schedule_id", "from_date",
                         "to_date", "page") and isinstance(v, str)}
    except Exception:
        return {}


@portal_bp.route("/executions/bulk-cancel", methods=["POST"])
@role_required(*RUN_ROLES)
def bulk_cancel_executions():
    """Bulk cancellation of explicitly selected executions via the
    existing request_cancel path — per-item auth + eligibility,
    per-item honest results. No 'all matching pages' scope in v1."""
    PlainForm().validate_on_submit()
    ids = list(dict.fromkeys(request.form.getlist("ex_ids")))
    if not ids:
        flash("No executions selected.", "error")
        return redirect(url_for("portal.executions"))
    results = {"canceled": [], "skipped": [], "denied": [], "failed": []}
    for eid in ids[:50]:                        # bounded selection
        _bulk_cancel_one(eid, results)
    record_audit(current_user.username, "execution.bulk_cancel",
                 f"{len(ids)} selected: "
                 f"{len(results['canceled'])} accepted")
    parts = [f"{k}: {len(v)}" for k, v in results.items() if v]
    flash("Bulk cancel — " + "; ".join(parts) +
          ". A request is queued — it does NOT confirm a remote "
          "process has stopped.", "info")
    # Return to the SAME filtered view the user selected from —
    # caller-controlled ret is whitelisted to known filter keys and
    # string values only; anything else falls back to the plain page.
    return redirect(url_for("portal.executions",
                            **_bulk_cancel_return_filters()))


@portal_bp.route("/projects/<project_id>/releases", methods=["POST"])
@role_required(*EDIT_ROLES)
def create_release(project_id):
    project = _project_or_404(project_id)
    name = request.form.get("name", "").strip()
    if name:
        rel = Release(project_id=project.id, name=name,
                      description=request.form.get(
                          "description", ""),
                      start_date=_parse_date(
                          request.form.get("start_date")),
                      end_date=_parse_date(
                          request.form.get("end_date")))
        if (rel.start_date and rel.end_date and
                rel.end_date < rel.start_date):
            flash("Target end date must be on or after the "
                  "start date.", "error")
            return redirect(url_for(PORTAL_PROJECT_DETAIL,
                                  project_id=project.id))
        db.session.add(rel)
        record_audit(current_user.username, "release.created",
                     rel.id)
        return redirect(url_for(PORTAL_RELEASE_DETAIL,
                              release_id=rel.id))
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=project_id))


def _execution_config_key(execution):
    config = execution.snapshot().get("run_config", {})
    return (config.get("profile", ""), config.get("browser", ""),
            config.get("runner_id", ""), config.get("runtime_id", ""))


def _latest_release_executions_by_config(runs):
    """Latest run per target and execution configuration."""
    latest_by_path = {}
    for execution in runs:
        source = execution.snapshot().get("source_target", {})
        target = canonical_repo_path(source.get("path", ""))
        key = (target, source.get("kind", ""), source.get("binding_id", ""),
               _execution_config_key(execution))
        if target and key not in latest_by_path:
            latest_by_path[key] = execution
    return latest_by_path


def _release_scope_rows(items, latest_by_path):
    """Release-scope states, keeping unavailable and unexecuted counts."""
    scope_rows = []
    unexecuted = 0
    unavailable = 0
    for item in items:
        source = (db.session.get(DiscoveredItem, item.source_item_id)
                  if item.source_item_id else None)
        missing = source is None and item.source_item_id
        item_path = canonical_repo_path(item.path)
        latest = next(
            (execution for (target, _kind, _binding, _config), execution
             in latest_by_path.items()
             if canonical_repo_path(target) == item_path), None)
        if missing:
            unavailable += 1
            state = "unavailable — definition removed from repository"
        elif latest is None:
            unexecuted += 1
            state = "not yet executed"
        else:
            state = latest.outcome.value
        scope_rows.append({"item": item, "state": state,
                           "missing": bool(missing),
                           "latest": latest})
    return scope_rows, unexecuted, unavailable


def _available_release_collections(project_id):
    binding = GitBinding.query.filter_by(project_id=project_id).first()
    return DiscoveredItem.query.filter_by(
        binding_id=binding.id if binding else "").filter(
        DiscoveredItem.kind.in_(("suite", "collection"))).all()


def _tm_release_readiness_panel(release):
    """Linked TM release-readiness card, or None when not visible/enabled."""
    from ..modules import both_enabled
    if not both_enabled():
        return None
    from ..tm.link_svc import active_project_link_for_to
    from ..tm.permissions import can_view_project as tm_can_view
    link = active_project_link_for_to(release.project_id)
    if link is None or link.tm_project is None or \
            not link.tm_project.opt_automation or \
            not link.settings().get("link_releases", True) or \
            not tm_can_view(current_user, link.tm_project):
        return None
    from ..tm.link_reports import release_readiness_report
    data = release_readiness_report(
        link.tm_project, link, user=current_user)
    row = next((item for item in data["readiness_rows"]
                if item["release"].id == release.id), None)
    if row is None:
        return None
    report_url = None
    if row["builds"]:
        report_url = url_for(
            "tm.plan_reports", project_id=link.tm_project_id,
            plan_id=row["builds"][0]["plan"].id,
            report="release_readiness")
    return {"tm_project": link.tm_project, "row": row,
            "report_url": report_url}


@portal_bp.route("/releases/<release_id>")
@login_required
def release_detail(release_id):
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    items = ReleaseItem.query.filter_by(release_id=release.id).all()
    runs = Execution.query.filter_by(release_id=release.id).order_by(
        Execution.created_at.desc()).all()
    # Scope summary differs from historical totals: a pass under one
    # profile/runtime must not mask a failure under another.
    latest_by_path = _latest_release_executions_by_config(runs)
    scope_rows, unexecuted, unavailable = _release_scope_rows(
        items, latest_by_path)
    avail = _available_release_collections(release.project_id)
    from ..tm.link_svc import object_panel_to
    return render_template(
        "portal/release_detail.html", release=release, items=items,
        tm_link_panel=object_panel_to(current_user, "release", release),
        tm_readiness_panel=_tm_release_readiness_panel(release),
        runs=runs, scope_rows=scope_rows,
        unexecuted=unexecuted, unavailable=unavailable,
        avail=avail, plain_form=PlainForm())

def _parse_date(s):
    from datetime import date as _d
    if not s:
        return None
    try:
        return _d.fromisoformat(s.strip())
    except ValueError:
        return None


def _parse_run_at(s):
    """'YYYY-MM-DD HH:MM' (UTC) -> aware datetime; None on blank/bad."""
    from datetime import datetime as _dt, timezone as _tz
    if not s or not s.strip():
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.strptime(s.strip(), fmt).replace(tzinfo=_tz.utc)
        except ValueError:
            continue
    return None


def _release_export(release, items, binding=None):
    """Portable release definition — repo paths + binding name, no
    DB ids, no secrets or machine paths. Per-run configuration is
    NOT exported — it is a launch-time choice, not part of the
    release definition."""
    return {
        "type": "testorchestrator-release",
        "version": 1,
        "name": release.name,
        "description": release.description,
        "status": release.status,
        "start_date": (release.start_date.isoformat()
                       if release.start_date else None),
        "end_date": (release.end_date.isoformat()
                     if release.end_date else None),
        "binding": binding.name if binding else "",
        "scope": [{"kind": i.kind,
                   "path": canonical_repo_path(i.path)} for i in items]}


def _release_sync_sig(release, items, binding, path, base=""):
    h = hashlib.sha256()
    h.update(json.dumps(
        _release_export(release, items, binding),
        sort_keys=True).encode())
    h.update(path.encode())
    h.update(binding.id.encode())
    h.update(base.encode())
    return h.hexdigest()


@portal_bp.route("/releases/<release_id>/sync-preview")
@role_required(*EDIT_ROLES)
def release_sync_preview(release_id):
    from .. import git_backend
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    items = ReleaseItem.query.filter_by(release_id=release.id).all()
    binding = GitBinding.query.filter_by(
        project_id=release.project_id, authoring_writable=True).first()
    # cross-binding: scope items may reference defs on other bindings
    # — their paths don't resolve in the destination repo.
    bindings = {db.session.get(DiscoveredItem, i.source_item_id).binding_id
                for i in items
                if i.source_item_id and
                db.session.get(DiscoveredItem, i.source_item_id)}
    if len(bindings) > 1:
        flash("Release scope spans multiple bindings — sync exports "
              "only to the single binding the scope targets.", "error")
        return redirect(url_for(PORTAL_RELEASE_DETAIL,
                              release_id=release.id))
    export = _release_export(release, items, binding)
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", release.name)
    path = canonical_repo_path(
        release.sync_path or f"TestOrchestration/release/{slug}.json")
    base = ""
    if binding and binding.worktree_path:
        try:
            base = git_backend.run(
                "resolve", Path(binding.worktree_path), "HEAD") or ""
        except Exception:
            pass
    sig = (_release_sync_sig(release, items, binding, path, base)
           if binding else "")
    return render_template(
        "portal/release_sync.html", release=release, export=export,
        path=path, binding=binding, sig=sig, base=base,
        plain_form=PlainForm())


@portal_bp.route("/releases/<release_id>/sync", methods=["POST"])
@role_required(*EDIT_ROLES)
def release_sync(release_id):
    """Write the release definition to TestOrchestration/release/ in
    the authoring branch — gated by authoring_writable, remote-conflict
    checked, and commits only on change."""
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    PlainForm().validate_on_submit()
    binding = db.session.get(GitBinding,
                             request.form.get("binding_id"))
    if binding is None or binding.project_id != release.project_id:
        abort(404)
    if not binding.authoring_writable:
        flash("Source authoring is not enabled on that binding.",
              "error")
        return redirect(url_for(PORTAL_RELEASE_DETAIL,
                              release_id=release.id))
    from .. import authoring, git_backend
    items = ReleaseItem.query.filter_by(release_id=release.id).all()
    export = _release_export(release, items, binding)
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", release.name)
    path = canonical_repo_path(
        release.sync_path or f"TestOrchestration/release/{slug}.json")
    if request.form.get("sig") != _release_sync_sig(
            release, items, binding, path,
            request.form.get("base", "")):
        flash("Release changed since preview — review again.",
              "error")
        return redirect(url_for("portal.release_sync_preview",
                              release_id=release.id))
    wt = authoring._authoring_wt(binding.id)
    f = wt / path
    content = json.dumps(export, indent=2, sort_keys=True) + "\n"
    if f.exists() and f.read_text() == content:
        flash("Already in sync — no change.", "info")
        return redirect(url_for(PORTAL_RELEASE_DETAIL,
                              release_id=release.id))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content)
    git_backend.run("commit", wt, path,
                    message=f"Release {release.name}: sync")
    release.sync_binding_id = binding.id
    release.sync_path = path
    release.synced_sha = git_backend.run(
        "resolve", wt, "HEAD") or ""
    release.sync_dirty = False
    record_audit(current_user.username, "release.synced", release.id)
    flash(f"Synced {release.name} -> {path}", "info")
    return redirect(url_for(PORTAL_RELEASE_DETAIL,
                          release_id=release.id))


@portal_bp.route("/releases/<release_id>/scope", methods=["POST"])
@role_required(*EDIT_ROLES)
def release_scope_add(release_id):
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    PlainForm().validate_on_submit()
    item_id = request.form.get("item_id", "")
    item = db.session.get(DiscoveredItem, item_id)
    if item and item.kind in ("suite", "collection"):
        item_path = canonical_repo_path(item.path)
        existing = ReleaseItem.query.filter_by(release_id=release.id).all()
        if not any(canonical_repo_path(row.path) == item_path
                   for row in existing):
            db.session.add(ReleaseItem(
                release_id=release.id, kind=item.kind,
                path=item_path, source_item_id=item.id))
            release.sync_dirty = True
            db.session.commit()
    return redirect(url_for(PORTAL_RELEASE_DETAIL,
                          release_id=release.id))


@portal_bp.route("/releases/<release_id>/scope/<item_id>/remove",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def release_scope_remove(release_id, item_id):
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    PlainForm().validate_on_submit()
    it = db.session.get(ReleaseItem, item_id)
    if it and it.release_id == release.id:
        db.session.delete(it)
        release.sync_dirty = True
        db.session.commit()
    return redirect(url_for(PORTAL_RELEASE_DETAIL,
                          release_id=release.id))


@portal_bp.route("/executions/<execution_id>/link-release",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def link_execution_release(execution_id):
    """Link or unlink an existing project execution to a release."""
    ex = db.session.get(Execution, execution_id)
    if ex is None:
        abort(404)
    _project_or_404(ex.project_id)
    PlainForm().validate_on_submit()
    rel = request.form.get("release_id") or None
    if rel:
        release = db.session.get(Release, rel)
        if release is None or release.project_id != ex.project_id:
            abort(404)
    ex.release_id = rel
    record_audit(current_user.username, "execution.link_release",
                 ex.id)
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=ex.id))


@portal_bp.route("/releases/<release_id>/status", methods=["POST"])
@role_required(*EDIT_ROLES)
def release_status(release_id):
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    PlainForm().validate_on_submit()
    st = request.form.get("status", "")
    if st in ("draft", "in_progress", "released", "archived"):
        release.status = st
        release.sync_dirty = True
        if st == "released":
            release.released_at = utcnow()
        elif release.released_at:
            release.released_at = None   # reopened — re-release restamps
        record_audit(current_user.username, "release.status", release.id)
    return redirect(url_for(PORTAL_RELEASE_DETAIL,
                          release_id=release.id))


@portal_bp.route("/releases/<release_id>/run", methods=["POST"])
@role_required(*RUN_ROLES)
def run_release(release_id):
    """Queue executions for every in-scope definition, linked to the
    release — same profile/worker/runtime flow as a direct run."""
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    PlainForm().validate_on_submit()
    items = ReleaseItem.query.filter_by(release_id=release.id).all()
    n = 0
    for it in items:
        src = db.session.get(DiscoveredItem, it.source_item_id) \
            if it.source_item_id else None
        path = src.path if src else it.path
        ex = Execution(
            project_id=release.project_id,
            release_id=release.id,
            suite_id=None, source_item_id=it.source_item_id,
            source_sha=(src.sha if src else ""),
            outcome=Outcome.NONE,
            snapshot_json=json.dumps({
                "source_target": {"kind": it.kind, "path": path,
                                  "binding_id": (src.binding_id
                                                 if src else "")}}),
            config_json=json.dumps({
                "profile": request.form.get("profile", "default"),
                "browser": request.form.get("browser", ""),
                "runner_id": request.form.get("runner_id", ""),
                "runtime_id": request.form.get("runtime_id", ""),
                "timeout_seconds": 3600}),
            created_by=current_user.username)
        db.session.add(ex); n += 1
        db.session.flush()
        db.session.add(OutboxEvent(
            kind="local-dispatch",
            payload_json=json.dumps({"execution_id": ex.id})))
    record_audit(current_user.username, "release.run", release.id)
    flash(f"Queued {n} execution{'s' if n != 1 else ''} for "
          f"{release.name}.", "info")
    return redirect(url_for(PORTAL_RELEASE_DETAIL,
                          release_id=release.id))


@portal_bp.route("/releases/<release_id>/edit", methods=["POST"])
@role_required(*EDIT_ROLES)
def edit_release(release_id):
    release = db.session.get(Release, release_id)
    if release is None:
        abort(404)
    _project_or_404(release.project_id)
    name = request.form.get("name", "").strip()
    if name:
        release.name = name
        release.description = request.form.get("description", "")
        sd = _parse_date(request.form.get("start_date"))
        ed = _parse_date(request.form.get("end_date"))
        if sd and ed and ed < sd:
            flash("Target end date must be on or after the "
                  "start date.", "error")
            return redirect(url_for(PORTAL_RELEASE_DETAIL,
                                  release_id=release.id))
        release.start_date = sd
        release.end_date = ed
        release.sync_dirty = True
        record_audit(current_user.username, "release.edited",
                     release.id)
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=release.project_id))


def _launch_run_config():
    kre_options = {}
    try:
        retry_n = int(request.form.get("kre_retry", "0") or 0)
    except ValueError:
        retry_n = 0
    if retry_n > 0:
        kre_options["retry"] = min(3, retry_n)
    return {
        "profile": request.form.get("execution_profile") or "default",
        "browser": request.form.get("browser_type", "").strip(),
        "remote_webdriver_url":
            request.form.get("remote_webdriver_url", "").strip(),
        "remote_webdriver_type":
            request.form.get("remote_webdriver_type", "").strip(),
        "timeout_seconds": int(request.form.get("timeout_seconds") or 0),
        "queue_timeout_seconds":
            int(request.form.get("queue_timeout_seconds") or 0),
        "parallel": min(max(int(request.form.get("parallel") or 0), 0), 64),
        "parallel_mode": request.form.get("parallel_mode", "").strip(),
        "shard_index": int(request.form.get("shard_index") or 0),
        "shard_total": int(request.form.get("shard_total") or 0),
        # Explicit execution target ("" = auto). Re-validated at
        # dispatch — never falls back to another target.
        "runner_id": request.form.get("runner_id", "").strip(),
        "source_item": request.form.get("source_item", "").strip(),
        "runtime_id": request.form.get("runtime_id", "").strip(),
        "kre_options": kre_options,
        "retry_enabled": ("retry_enabled" not in request.form) or
            ("on" in request.form.getlist("retry_enabled")),
        "max_attempts": int(request.form.get("max_attempts") or 3),
    }


def _launch_source_item(source_item_id, suite):
    from ..execution import DiscoveredItem
    item = db.session.get(DiscoveredItem, source_item_id)
    if (item is not None and item.project_id == suite.project_id
            and item.kind in ("suite", "collection")):
        return item, None
    flash("Selected source definition is invalid for this project.",
          "error")
    return None, redirect(url_for(
        PORTAL_SUITE_DETAIL, suite_id=suite.id,
        release_id=(request.form.get("release_id") or None)))


@portal_bp.route("/suites/<suite_id>/run", methods=["POST"])
@role_required(*RUN_ROLES)
def launch_execution(suite_id):
    suite = db.session.get(Suite, suite_id)
    if suite is None:
        abort(404)
    _project_or_404(suite.project_id)
    PlainForm().validate_on_submit()
    # Submission revalidation: the required subsystem must be
    # operational now — a verified setup does not imply the worker is
    # still connected. Names the missing component (409 semantics are
    # flash + redirect here, consistent with other form rejects).
    from .. import readiness
    missing = readiness.operational_check()
    if missing:
        flash(f"Setup incomplete: {missing}", "error")
        return redirect(url_for("setup.index"))
    binding = GitBinding.query.filter_by(
        project_id=suite.project_id).first()
    sha = binding.last_synced_sha if binding else ""
    run_config = _launch_run_config()
    # Resolve the submitted discovered item SERVER-SIDE: kind comes
    # from the record — never trust a submitted type flag.
    si = run_config.pop("source_item", "")
    if si:
        item, error = _launch_source_item(si, suite)
        if error is not None:
            return error
        run_config["suite_path"] = item.path
        run_config["collection"] = (item.kind == "collection")
    ex = dispatch.create_execution(
        current_user.username, suite, binding=binding, source_sha=sha,
        run_config=run_config, trigger_origin="manual", commit=False)
    record_audit(current_user.username, "execution.queued", ex.id)
    flash(f"Execution {ex.id[:8]} queued.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL, execution_id=ex.id))


@portal_bp.route("/executions/<execution_id>")
@login_required
def execution_detail(execution_id):
    can_edit = current_user.role.value in ("admin", "test_manager")
    ex = _execution_or_404(execution_id)
    counts = {}
    unresolved = 0
    for r in ex.results:
        counts[r.status.value] = counts.get(r.status.value, 0) + 1
        unresolved += 1 if getattr(r, "unresolved", False) else 0
    from .. import settings as settings_mod
    units = []
    actual_concurrency = 0
    if ex.role == "parent":
        units = sorted(
            Execution.query.filter_by(parent_id=ex.id).all(),
            key=lambda e: e.unit_index or 0)
        from ..execution import ExecutionState as _ES
        active = (_ES.DISPATCHED, _ES.PREPARING, _ES.RUNNING,
                  _ES.COLLECTING, _ES.NORMALIZING)
        actual_concurrency = sum(
            1 for u in units if u.state in active)
    parent = (db.session.get(Execution, ex.parent_id)
              if ex.parent_id else None)
    store_active = ArtifactStore.query.filter_by(
        project_id=ex.project_id, active=True, retired=False
    ).first() is not None
    tm_intake_panel = None
    from ..modules import both_enabled
    if ex.finished_at is not None and both_enabled():
        from ..tm.link_models import TMProjectLink, LINK_ACTIVE
        from ..tm.permissions import can as tm_can, can_view_project as tm_can_view
        link = TMProjectLink.query.filter_by(
            to_project_id=ex.project_id, state=LINK_ACTIVE).first()
        if link is not None and link.tm_project is not None and \
                link.tm_project.opt_automation and \
                link.settings().get("link_executions", True) and \
                tm_can_view(current_user, link.tm_project):
            tm_intake_panel = {
                "tm_project": link.tm_project,
                "can_publish": tm_can(current_user, link.tm_project,
                                      "links.manage"),
                "automatic": link.settings().get("execution_mode") == "automatic",
                "url": url_for("tm.intake_log", project_id=link.tm_project_id,
                               execution_id=ex.id),
            }
    return render_template(
        "portal/execution_detail.html", ex=ex, counts=counts,
        plain_form=PlainForm(), can_edit=can_edit,
        unresolved=unresolved, units=units, parent=parent,
        actual_concurrency=actual_concurrency,
        store_active=store_active,
        tm_intake_panel=tm_intake_panel,
        rl_enabled=settings_mod.get("reportinglabs_enabled", True))


@portal_bp.route("/artifacts/<artifact_id>/retry", methods=["POST"])
@role_required(*EDIT_ROLES)
def artifact_retry(artifact_id):
    """Idempotent durable-storage retry for one artifact — re-runs
    the same transfer (same key), never the tests."""
    from ..execution import Artifact
    a = db.session.get(Artifact, artifact_id)
    if a is None:
        abort(404)
    ex = _execution_or_404(a.execution_id)
    PlainForm().validate_on_submit()
    from ..storage import store_execution_artifacts_bounded, StoreError
    try:
        out = store_execution_artifacts_bounded(
            ex, Path(ex.report_dir or ""), timeout=120, commit=False)
    except StoreError as exc:
        flash(f"Storage retry could not run: {exc}", "error")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                                execution_id=ex.id))
    record_audit(current_user.username, "artifact.store_retry",
                 f"{a.id} -> {out}")
    if out["skipped"]:
        flash(f"{out['skipped']} file(s) are no longer present in "
              "staging — recovery is unavailable for them; only a "
              "new run can regenerate them.", "error")
    flash(f"Storage retry: {out['stored']} stored, "
          f"{out['failed']} failed.", "info" if not out["failed"]
          else "error")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                            execution_id=ex.id))


@portal_bp.route("/executions/<execution_id>/cancel", methods=["POST"])
@login_required
def cancel_execution(execution_id):
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    # Tester cancels only their own; Admin/TM cancel any (§16).
    if current_user.role == Role.TESTER and ex.created_by != current_user.username:
        abort(403)
    if current_user.role == Role.PO:
        abort(403)
    if dispatch.request_cancel(ex.id, current_user.username,
                               request.form.get("reason", "")):
        flash("Cancellation requested — pending until the process tree "
              "confirms termination.", "info")
    else:
        flash("Execution is already in a terminal state.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=execution_id))


@portal_bp.route("/executions/<execution_id>/resolve-unknown",
                 methods=["POST"])
@role_required(Role.ADMIN)
def resolve_unknown(execution_id):
    """Operator-confirmed resolution of an UNKNOWN execution.

    UNKNOWN means 'uncertain — original process may still be running'
    and the execution HOLDS its runner slot. This action is the
    operator's recorded confirmation that the original is verified
    stopped — it marks the execution FAILED and releases capacity.
    It never marks a run successful and never auto-retries."""
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    confirm = request.form.get("confirm_stopped") == "yes"
    reason = (request.form.get("reason") or "").strip()
    if not confirm:
        flash("Confirmation required — resolving UNKNOWN does NOT stop "
              "a process; verify the original process and its children "
              "have stopped on the execution host before releasing its "
              "slot.", "error")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                              execution_id=execution_id))
    if not reason:
        flash("A confirmation note is required — record how you "
              "verified the original process stopped.", "error")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                              execution_id=execution_id))
    # CAS: only an execution still UNKNOWN can be resolved — a
    # concurrent terminal transition or double-resolve cannot
    # overwrite a newer state.
    finished_at = utcnow()
    n = db.session.query(Execution).filter(
        Execution.id == ex.id,
        Execution.state == ExecutionState.UNKNOWN,
    ).update({"state": ExecutionState.FAILED,
              "outcome": Outcome.INCOMPLETE,
              "finished_at": finished_at,
              "error_text": (db.func.substr(Execution.error_text, 1, 1400) +
                             " | ADMIN-RESOLVED by " +
                             current_user.username + ": " + reason[:500])},
             synchronize_session=False)
    if not n:
        db.session.rollback()
        flash("Execution is no longer UNKNOWN — its state already "
              "resolved elsewhere.", "info")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                              execution_id=execution_id))
    from ..audit_catalogue import AUDIT_EVENT_SECURITY_ADMIN_OVERRIDE
    record_audit(current_user.username, "execution.unknown_resolved",
                 f"{ex.id}: {reason[:400]}",
                 event_code=AUDIT_EVENT_SECURITY_ADMIN_OVERRIDE,
                 object_type="execution", object_id=ex.id,
                 project_id=ex.project_id, reason=reason,
                 changes={
                     "state": {"old": ExecutionState.UNKNOWN,
                               "new": ExecutionState.FAILED},
                     "outcome": {"old": ex.outcome,
                                 "new": Outcome.INCOMPLETE},
                     "finished_at": {"old": ex.finished_at,
                                     "new": finished_at},
                 },
                 enforce_reason=True)
    flash("Execution resolved — capacity released. Retry only when "
          "safe.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=execution_id))


@portal_bp.route("/executions/<execution_id>/retry", methods=["POST"])
@role_required(*RUN_ROLES)
def retry_execution(execution_id):
    """Queue the next attempt — a NEW execution linked to this one
    (attempt evidence chain, never a rerun/mutation of the original)."""
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    try:
        new_ex = dispatch.retry_execution(current_user.username, ex)
    except dispatch.DispatchError as exc:
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                                execution_id=execution_id))
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=new_ex.id))


def _retention_context(project) -> dict:
    """Effective retention for display: per-domain days +
    which source (project override vs global default) applies."""
    from .. import retention, settings as _s
    eff = retention.effective_policy(project)
    raw = project.retention()
    return {
        "artifact_days": eff["artifact_days"],
        "metadata_days": eff["metadata_days"],
        "artifact_source": ("project" if raw.get("artifact_days")
                            is not None else "global"),
        "metadata_source": ("project" if raw.get("metadata_days")
                            is not None else "global"),
        "global_artifact_days": int(_s.get(
            "retention_artifact_days", 0) or 0),
        "global_metadata_days": int(_s.get(
            "retention_metadata_days", 0) or 0),
        "project_raw": raw,
    }


_DL_STAGE_SEM = threading.BoundedSemaphore(4)
_DL_STAGE_MAX_AGE_S = 3600


def _dl_staging_dir() -> Path:
    """Staging dir for object-store downloads: lives in the instance
    dir — never under a report dir or an approved storage root, so a
    staged file can neither be collected as an artifact nor reached
    through another project's path space."""
    d = Path(current_app.instance_path) / ".dl-staging"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def _sweep_stale_downloads(directory, now):
    for f in directory.iterdir():
        try:
            if f.stat().st_mtime < now - _DL_STAGE_MAX_AGE_S:
                f.unlink(missing_ok=True)
        except OSError:
            pass


def _copy_object_to_temp(directory, body, artifact):
    import errno
    import tempfile
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".dl-")
    try:
        try:
            try:
                out = os.fdopen(fd, "wb")
            except Exception:
                os.close(fd)
                raise
            with out:
                remaining = (artifact.size or 0) + 1
                while remaining > 0:
                    chunk = body.read(min(65536, remaining))
                    if not chunk:
                        break
                    out.write(chunk)
                    remaining -= len(chunk)
            oversize = bool(body.read(1))
        except OSError as exc:
            Path(tmp_path).unlink(missing_ok=True)
            if exc.errno == errno.ENOSPC:
                abort(503)
            abort(500)
        except Exception:                                    # noqa: BLE001
            Path(tmp_path).unlink(missing_ok=True)
            abort(503)
        if oversize:
            # Object exceeds the registered size — refuse, never buffer
            # unbounded content.
            Path(tmp_path).unlink(missing_ok=True)
            abort(409)
        return Path(tmp_path)
    finally:
        try:
            body.close()
        except Exception:
            pass


def _stage_object_download(backend, artifact):
    """Object-store durable copy → bounded temp file for checksum
    verification; returns the staged path. The response-close hook deletes
    it after streaming; error paths unlink eagerly.

    Safeguards (§storage-5): concurrency cap so downloads can't eat
    all worker threads; size cap at the registered artifact size
    (an oversized object is refused, not trusted); ENOSPC maps to a
    clean 503; any staging error removes the partial file; a stale
    sweep removes files abandoned by process termination."""
    import time
    if not _DL_STAGE_SEM.acquire(timeout=30):
        abort(503)
    try:
        d = _dl_staging_dir()
        # Crash cleanup: staged files are response-ephemeral; anything
        # older than the bound is abandoned by definition.
        now = time.time()
        _sweep_stale_downloads(d, now)
        try:
            body = backend.open(artifact.storage_ref)
        except Exception:                                # noqa: BLE001
            abort(404)
        return _copy_object_to_temp(d, body, artifact)
    finally:
        _DL_STAGE_SEM.release()


def _local_artifact_target(root, artifact):
    from .. import reporting
    try:
        target = reporting.safe_under(root, artifact.rel_path)
        return target, target.is_file()
    except ValueError:
        return root, False


def _durable_store_backend(artifact):
    from ..storage import backend_for, StoreError
    from ..execution import ArtifactStore
    store = db.session.get(ArtifactStore, artifact.store_id or "")
    if artifact.storage_state != "stored" or store is None:
        abort(404)
    try:
        return store, backend_for(store)
    except StoreError:
        abort(404)


def _durable_artifact_target(artifact):
    store, backend = _durable_store_backend(artifact)
    staged_temp = None
    try:
        target = backend.path(artifact.storage_ref)
    except AttributeError:
        target = _stage_object_download(backend, artifact)
        staged_temp = target
    if store.kind == "mounted":
        from ..storage import run_bounded
        try:
            exists = run_bounded(lambda value=target: value.is_file())
        except StoreError:
            abort(503)
    else:
        exists = target.is_file()
    if not exists:
        abort(404)
    return store, target, staged_temp


def _verify_artifact_download_checksum(target, artifact, store,
                                       staged_temp):
    from ..results import sha256_file
    if (staged_temp is None and store is not None
            and store.kind == "mounted"):
        from ..storage import run_bounded
        try:
            valid = run_bounded(
                lambda: sha256_file(target) == artifact.sha256)
        except StoreError:
            abort(503)
        if not valid:
            abort(409)
    elif sha256_file(target) != artifact.sha256:
        if staged_temp is not None:
            staged_temp.unlink(missing_ok=True)
        abort(409)


def _send_verified_artifact(target, artifact, staged_temp):
    mime = artifact.mime or "application/octet-stream"
    download_name = (artifact.rel_path.replace("\\", "/")
                     .rpartition("/")[-1] or artifact.rel_path)
    if staged_temp is not None:
        stream = staged_temp.open("rb")
        try:
            response = send_file(stream, mimetype=mime,
                                 download_name=download_name,
                                 as_attachment=True)
        except Exception:
            stream.close()
            staged_temp.unlink(missing_ok=True)
            raise

        def remove_staged_file():
            staged_temp.unlink(missing_ok=True)

        size = getattr(artifact, "size", None)
        if isinstance(size, int) and size >= 0:
            response.content_length = size
        response.call_on_close(remove_staged_file)
        return response
    if artifact.mime in (TEXT_HTML, "image/svg+xml"):
        return send_file(target, as_attachment=True,
                         download_name=download_name)
    return send_file(target, mimetype=mime,
                     download_name=download_name, as_attachment=True)

@portal_bp.route("/executions/<execution_id>/artifacts/<artifact_id>")
@login_required
def download_artifact(execution_id, artifact_id):
    """Authorized evidence download; active content downloads only."""
    from ..execution import Artifact
    execution = _execution_or_404(execution_id)
    artifact = db.session.get(Artifact, artifact_id)
    if artifact is None or artifact.execution_id != execution_id:
        abort(404)
    root = Path(execution.report_dir or "")
    target, staged_ok = _local_artifact_target(root, artifact)
    staged_temp = None
    store = None
    if not staged_ok:
        store, target, staged_temp = _durable_artifact_target(artifact)
    try:
        _verify_artifact_download_checksum(target, artifact, store,
                                           staged_temp)
        record_audit(current_user.username, "artifact.download", artifact.id)
        return _send_verified_artifact(target, artifact, staged_temp)
    except Exception:
        if staged_temp is not None:
            staged_temp.unlink(missing_ok=True)
        raise


@portal_bp.route("/executions/<execution_id>/report")
@login_required
def view_report(execution_id):
    """Hosted native-KRE report view. The entry HTML is active content:
    it is served inside a CSP sandbox (scripts disabled) so evidence
    can never execute in the authenticated portal origin."""
    ex = _execution_or_404(execution_id)
    from .. import reporting
    if ex.report_status in ("pending", "missing", "partial"):
        reporting.refresh_report_status(ex)
    if ex.report_status != "ready" or not ex.report_path:
        flash(f"No viewable report for this run "
              f"(status: {ex.report_status}).", "info")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                                execution_id=execution_id))
    try:
        target = reporting.safe_under(reporting.report_root(ex),
                                      ex.report_path)
    except ValueError:
        abort(404)
    if not target.is_file():
        abort(404)
    record_audit(current_user.username, "report.view", execution_id)
    resp = send_file(target, mimetype=TEXT_HTML)
    resp.headers["Content-Security-Policy"] = "sandbox"
    return resp


@portal_bp.route("/executions/<execution_id>/report/files/<path:rel>")
@login_required
def report_asset(execution_id, rel):
    """Report assets (css/js/images) — resolved strictly inside the
    entry's own subtree of THIS run's evidence dir."""
    ex = _execution_or_404(execution_id)
    from .. import reporting
    try:
        target = reporting.safe_under(reporting.entry_dir(ex), rel)
    except ValueError:
        abort(404)
    if not target.is_file():
        abort(404)
    mime, _ = mimetypes.guess_type(target.name)
    if mime in (TEXT_HTML, "image/svg+xml"):  # active content policy
        return send_file(target, as_attachment=True,
                         download_name=target.name)
    return send_file(target, mimetype=mime or "application/octet-stream")


@portal_bp.route("/executions/<execution_id>/report.zip")
@login_required
def download_report(execution_id):
    """Usable report download: the entry subtree (html + assets) with a
    checksum manifest — not a bare index.html."""
    ex = _execution_or_404(execution_id)
    from .. import reporting
    if ex.report_status != "ready":
        reporting.refresh_report_status(ex)
    if ex.report_status != "ready":
        abort(404)
    record_audit(current_user.username, "report.download", execution_id)
    return send_file(reporting.build_report_zip(ex),
                     mimetype=APPLICATION_ZIP, as_attachment=True,
                     download_name=f"report-{execution_id[:8]}.zip")


@portal_bp.route("/executions/<execution_id>/artifacts.zip")
@login_required
def download_artifacts(execution_id):
    """Original evidence download — every recorded artifact as collected."""
    ex = _execution_or_404(execution_id)
    from .. import reporting
    if not ex.artifacts:
        abort(404)
    record_audit(current_user.username, "artifacts.download",
                 execution_id)
    return send_file(reporting.build_artifacts_zip(ex),
                     mimetype=APPLICATION_ZIP, as_attachment=True,
                     download_name=f"artifacts-{execution_id[:8]}.zip")


@portal_bp.route("/executions/<execution_id>/rlabs")
@login_required
def view_rlabs(execution_id):
    """Hosted reporting-labs report — a single self-contained index.html
    (scripts embedded), served inside a CSP sandbox.
    A failed regeneration keeps the PREVIOUS usable report viewable —
    the failure is surfaced, never silently hidden."""
    ex = _execution_or_404(execution_id)
    if not ex.rl_path:
        flash(f"No reporting-labs report for this run "
              f"(status: {ex.rl_status}).", "info")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                                execution_id=execution_id))
    from .. import reporting
    try:
        target = reporting.safe_under(reporting.report_root(ex),
                                      ex.rl_path)
    except ValueError:
        abort(404)
    if not target.is_file():
        abort(404)
    if ex.rl_status == "failed":
        flash("Last reporting-labs generation failed — showing the "
              "previous usable report.", "error")
    elif ex.rl_status != "ready":
        flash(f"reporting-labs report status: {ex.rl_status}", "info")
    record_audit(current_user.username, "rlabs.view", execution_id)
    # Inject a generation-scoped <base>: the single-file app fetches
    # report.json / assets/* relative to the page URL, so scoping the
    # base to the RECORDED generation means the hosted reader only ever
    # loads files from that same generation — never silently mixed with
    # a newer one. An expired generation's files 404 via rlabs_file.
    gen = target.parent.name
    base = (url_for("portal.view_rlabs", execution_id=ex.id)
            + f"/{gen}/")
    html = target.read_text(encoding="utf-8")
    html = html.replace("<head>", f'<head><base href="{base}">', 1)
    resp = Response(html, mimetype=TEXT_HTML)
    # reporting-labs is a single-file interactive app — sandboxed.
    resp.headers["Content-Security-Policy"] = \
        "sandbox allow-scripts allow-same-origin"
    return resp


@portal_bp.route("/executions/<execution_id>/rlabs/<gen>/<path:subpath>")
@login_required
def rlabs_file(execution_id, gen, subpath):
    """Generation-scoped reporting-labs files (report.json, assets/*).

    Only exact `gen-<id>` directories under reporting-labs/ are valid
    — no traversal, no `current`/tmp aliases. An expired (pruned)
    generation returns a clear 404 telling the reader to reopen the
    report page, which serves the current generation."""
    ex = _execution_or_404(execution_id)
    import re as _re
    if not _re.fullmatch(r"gen-[0-9a-f]{12}", gen):
        abort(404)
    from .. import reporting
    root = reporting.report_root(ex)
    try:
        target = reporting.safe_under(
            root, f"reporting-labs/{gen}/{subpath}")
    except ValueError:
        abort(404)
    if not target.is_file():
        # expired/pruned generation — give the stale reader a clear
        # reload path instead of a bare 404 or a substituted file
        return Response(
            "This report generation has expired. Reopen the report "
            "page to load the current version.",
            status=404, mimetype=TEXT_PLAIN)
    return send_file(target)


@portal_bp.route("/executions/<execution_id>/rlabs.zip")
@login_required
def download_rlabs(execution_id):
    """Usable reporting-labs download — the self-contained index.html
    plus report.json and a provenance manifest."""
    import io
    import zipfile
    ex = _execution_or_404(execution_id)
    if ex.rl_status not in ("ready", "failed") or not ex.rl_path:
        abort(404)
    from .. import reporting
    target = reporting.safe_under(reporting.report_root(ex), ex.rl_path)
    if not target.is_file():
        abort(404)
    rl_dir = reporting.safe_under(reporting.report_root(ex),
                                  str(Path(ex.rl_path).parent))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(rl_dir.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(rl_dir))
        z.writestr("manifest.json", json.dumps({
            "execution_id": ex.id, "format": "reporting-labs-single-file",
            "rl_version": ex.rl_version,
            "view": "open index.html — fully self-contained"}, indent=2))
    buf.seek(0)
    record_audit(current_user.username, "rlabs.download", execution_id)
    return send_file(buf, mimetype=APPLICATION_ZIP,
                     as_attachment=True,
                     download_name=f"rlabs-{execution_id[:8]}.zip")


@portal_bp.route("/executions/<execution_id>/rlabs/generate",
                 methods=["POST"])
@login_required
def generate_rlabs(execution_id):
    """Regenerate the reporting-labs report from STORED results — never
    reruns KRE. A failed
    regen preserves any previously usable report (status=failed)."""
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    from ..adapters import reporting_labs as rl_adapter
    res = rl_adapter.generate_for(ex)
    flash(f"reporting-labs generation: {res['status']}"
          + (f" — {res.get('error')}" if res.get("error") else ""),
          "info" if res["status"] == "ready" else "error")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                            execution_id=execution_id))


@portal_bp.route("/executions/<execution_id>/report/refresh",
                 methods=["POST"])
@login_required
def refresh_report(execution_id):
    """Safe retry: re-scan the run's evidence dir, register any artifacts
    not yet recorded, re-assess report status. Never reruns KRE, never
    duplicates or overwrites existing rows."""
    ex = _execution_or_404(execution_id)
    PlainForm().validate_on_submit()
    from .. import reporting
    try:
        added = reporting.register_missing_artifacts(ex)
        status = reporting.refresh_report_status(ex)
        flash(f"Report collection refreshed: {added} artifact(s) "
              f"registered, status {status}.", "info")
    except Exception as exc:
        reporting.refresh_failed(ex, exc)
        flash(f"Report collection failed: {exc}", "error")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                            execution_id=execution_id))


@portal_bp.route("/executions/<execution_id>/logs/<name>")
@login_required
def view_log(execution_id, name):
    """stdout/stderr served as text/plain — never rendered as HTML."""
    ex = _execution_or_404(execution_id)
    if name not in ("kre-stdout.log", "kre-stderr.log",
                    "kre-invocation.log"):
        abort(404)
    path = Path(ex.workspace_path or "") / "logs" / name
    if not path.is_file():
        # Remote executions: logs arrive as uploaded evidence artifacts.
        path = Path(ex.report_dir or "") / "logs" / name
    if not path.is_file():
        abort(404)
    record_audit(current_user.username, "log.view", f"{execution_id}/{name}")
    return send_file(path, mimetype=TEXT_PLAIN)


# ---------- plans & releases (definition level, §10) ----------




# Framework-specific schedule fields (create/edit) — must mirror the
# run form's per-framework options exactly, never invent new ones.
# Frameworks without run-form fields get common fields only.
SCHED_FW_FIELDS = {
    "katalon": {"execution_profile", "browser_type",
                "remote_webdriver_url", "remote_webdriver_type",
                "runtime_id"},
    "cypress": {"browser_type"},
    "playwright": {"browser_type"},
    "pytest": {"pytest_keyword", "pytest_markers"},
    "pytest-bdd": {"pytest_keyword", "pytest_markers"},
    "behave": set(),
    "robot": {"robot_test", "robot_include", "robot_exclude"},
    "gtest": set(),
    "jest": {"jest_test_path", "jest_test_name"},
    "postman": {"postman_collection", "postman_environment",
                "postman_folder", "postman_iterations"},
    "bruno": {"bruno_collection", "bruno_environment", "bruno_tags"},
}
SCHED_FW_LABELS = {
    "katalon": "Katalon", "cypress": "Cypress",
    "playwright": "Playwright", "pytest": "pytest",
    "pytest-bdd": "pytest-bdd", "behave": "behave",
    "robot": "Robot", "gtest": "GoogleTest",
    "jest": "Jest", "postman": "Postman/Newman", "bruno": "Bruno",
}
SCHED_FW_ORDER = ["katalon", "cypress", "playwright", "pytest",
                  "pytest-bdd", "behave", "robot", "gtest",
                  "jest", "postman", "bruno"]



def _nonselectable_fp_item(item) -> bool:
    """Framework-project discovery candidates cannot execute — the
    dispatch gate rejects them, so schedule creation/edit must too.
    Legacy Katalon items execute by path and are not gated here."""
    return bool(getattr(item, "framework_project_id", None)) \
        and not item.selectable

def project_frameworks(project) -> list:
    """Frameworks this project actually has, in canonical order —
    framework projects by their adapter kind, plus 'katalon' when
    legacy (framework-less) items or app suites exist. Falls back to
    katalon for an empty project so the form stays usable."""
    from ..execution import FrameworkProject
    have = {fp.framework for fp in
            FrameworkProject.query.filter_by(project_id=project.id)
            .all() if fp.framework in SCHED_FW_FIELDS}
    legacy = DiscoveredItem.query.join(GitBinding).filter(
        GitBinding.project_id == project.id,
        DiscoveredItem.framework == "").first()
    if project.suites or legacy:
        have.add("katalon")
    if not have:
        have.add("katalon")
    return [f for f in SCHED_FW_ORDER if f in have]


def _schedule_fw_choices(project):
    return [(f, SCHED_FW_LABELS[f]) for f in project_frameworks(project)]


def _populate_schedule_form_choices(project, form):
    from ..execution import Plan, Runner, RuntimeConnection
    form.target_id.choices = [
        ("", "— select via the target picker —")] + [
        (f"{REPO}{d.id}", f"{d.kind} · {d.path}") for d in
        DiscoveredItem.query.join(GitBinding).filter(
            GitBinding.project_id == project.id).all()] + [
        (s.id, f"Suite: {s.name}") for s in project.suites] + [
        (f"{PLAN}{pl.id}", f"plan · {pl.name}") for pl in
        Plan.query.filter_by(project_id=project.id).all()] + [
        (f"app:{s.id}", f"app-side suite · {s.name}")
        for s in project.suites]
    form.runner_id.choices = [("", "Auto")] + [
        (r.id, r.name) for r in Runner.query.filter_by(enabled=True).all()
        if not r.draining]
    form.runtime_id.choices = [("", "Auto")] + [
        (x.id, x.name) for x in
        RuntimeConnection.query.filter_by(enabled=True).all()]
    form.framework.choices = _schedule_fw_choices(project)


def _schedule_error(project_id, message):
    flash(message, "error")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                            project_id=project_id))


def _schedule_single_target(project, target_id):
    from ..execution import Plan
    empty = {"targets": [], "suite_id": target_id, "plan_id": None,
             "item_fw": "katalon", "error": None}
    if target_id.startswith(PLAN):
        plan = db.session.get(Plan, target_id[5:])
        if plan is None or plan.project_id != project.id:
            empty["error"] = "Selected plan is unavailable for this project."
            return empty
        return {"targets": [], "suite_id": None, "plan_id": plan.id,
                "item_fw": "katalon", "error": None}
    if not target_id.startswith(REPO):
        return empty
    item = db.session.get(DiscoveredItem, target_id[5:])
    if item is None or item.project_id != project.id:
        empty["error"] = ("Selected repository target is unavailable for "
                          "this project.")
        return empty
    if _nonselectable_fp_item(item):
        empty["error"] = (f"{item.name or item.path} is a discovery "
                          "candidate — it needs native collection before "
                          "it can be scheduled.")
        return empty
    return {"targets": [{"kind": item.kind, "path": item.path,
                         "source_item_id": item.id,
                         "binding_id": item.binding_id}],
            "suite_id": None, "plan_id": None,
            "item_fw": item.framework or "katalon", "error": None}


def _schedule_ref_target_error(item):
    if item is None:
        return "missing"
    if _nonselectable_fp_item(item):
        return "candidate"
    return ""


def _validate_schedule_ref(project, ref, target_kind):
    item = db.session.get(DiscoveredItem, ref[5:])
    error = _schedule_ref_target_error(item)
    if error == "candidate":
        return item, error
    if error or item.project_id != project.id:
        return None, error or "missing"
    if target_kind == "collection" and item.kind != "collection":
        return item, "bad-kind"
    if target_kind in ("suite", "selection") and item.kind == "collection":
        return item, "bad-kind"
    return item, ""


def _schedule_target_kind_error(target_kind, bad_kind):
    if not bad_kind:
        return None
    want = ("test suite collections" if target_kind == "collection"
            else "test suites / discovery selections")
    return (f"Target type mismatch — the picker is set to {want}, but "
            f"these do not fit: {', '.join(sorted(bad_kind))}.")


def _schedule_direct_config(form, allowed, config):
    direct = {"execution_profile": ("profile", "default"),
              "browser_type": ("browser", ""),
              "remote_webdriver_url": ("remote_webdriver_url", ""),
              "remote_webdriver_type": ("remote_webdriver_type", ""),
              "runtime_id": ("runtime_id", "")}
    for field, (key, default) in direct.items():
        if field in allowed:
            value = getattr(form, field).data
            config[key] = (value or default) if key in ("profile", "browser") \
                else (value or "").strip()


def _schedule_text_config(allowed, submitted, config):
    for field in ("pytest_keyword", "pytest_markers", "robot_test",
                  "robot_include", "robot_exclude",
                  "postman_collection", "postman_environment",
                  "postman_folder", "bruno_collection",
                  "bruno_environment", "bruno_tags"):
        if field in allowed:
            config[field] = (submitted[field] or "").strip()
    if "jest_test_path" in allowed:
        config["jest_path_pattern"] = (submitted["jest_test_path"] or "").strip()
    if "jest_test_name" in allowed:
        config["test_pattern"] = (submitted["jest_test_name"] or "").strip()


def _schedule_postman_iterations(allowed, submitted, config):
    if "postman_iterations" not in allowed:
        return
    try:
        config["postman_iterations"] = int(
            submitted["postman_iterations"] or 0)
    except (TypeError, ValueError):
        config["postman_iterations"] = 0

def _schedule_targets_from_refs(project, refs, target_kind, item_fw):
    targets, bad_kind, missing = [], [], []
    for ref in refs:
        item, error = _validate_schedule_ref(project, ref, target_kind)
        if error == "candidate":
            return None, item_fw, (f"{item.name or item.path} is a "
                                   "discovery candidate — it needs native "
                                   "collection before it can be scheduled.")
        if error == "missing":
            missing.append(ref)
        elif error == "bad-kind":
            bad_kind.append(item.path)
        else:
            targets.append({"kind": item.kind,
                            "path": canonical_repo_path(item.path),
                            "source_item_id": item.id,
                            "binding_id": item.binding_id})
            if not item_fw or item_fw == "katalon":
                item_fw = item.framework or item_fw
    if missing:
        return None, item_fw, ("Selected repository target is unavailable "
                               "for this project.")
    kind_error = _schedule_target_kind_error(target_kind, bad_kind)
    if kind_error:
        return None, item_fw, kind_error
    return targets, item_fw, None


def _resolve_schedule_framework(form, target_id, item_fw):
    framework = (form.framework.data or "").strip() or item_fw
    if framework not in SCHED_FW_FIELDS:
        return framework, f"Unknown framework {framework!r}."
    mismatch = ((target_id.startswith(REPO) and item_fw
                 and framework != item_fw)
                or (target_id.startswith(PLAN) and framework != "katalon"))
    if mismatch:
        return framework, (
            f"Framework mismatch — the selected target is "
            f"{SCHED_FW_LABELS.get(item_fw, item_fw)}, not "
            f"{SCHED_FW_LABELS.get(framework, framework)}.")
    return framework, None


def _submitted_schedule_fields(form):
    return {
        "execution_profile": form.execution_profile.data,
        "browser_type": form.browser_type.data,
        "remote_webdriver_url": form.remote_webdriver_url.data,
        "remote_webdriver_type": form.remote_webdriver_type.data,
        "pytest_keyword": form.pytest_keyword.data,
        "pytest_markers": form.pytest_markers.data,
        "robot_test": form.robot_test.data,
        "robot_include": form.robot_include.data,
        "robot_exclude": form.robot_exclude.data,
        "jest_test_path": form.jest_test_path.data,
        "jest_test_name": form.jest_test_name.data,
        "postman_collection": form.postman_collection.data,
        "postman_environment": form.postman_environment.data,
        "postman_folder": form.postman_folder.data,
        "postman_iterations": str(form.postman_iterations.data or ""),
        "bruno_collection": form.bruno_collection.data,
        "bruno_environment": form.bruno_environment.data,
        "bruno_tags": form.bruno_tags.data,
    }


def _foreign_schedule_fields(allowed, submitted):
    foreign = []
    for field, value in submitted.items():
        if field in allowed:
            continue
        if field == "browser_type" and value in ("", "Chrome (headless)"):
            continue
        if field == "execution_profile" and value in ("", "default"):
            continue
        if (value or "").strip():
            foreign.append(field)
    return foreign


def _schedule_direct_config(form, allowed, config):
    direct = {"execution_profile": ("profile", "default"),
              "browser_type": ("browser", ""),
              "remote_webdriver_url": ("remote_webdriver_url", ""),
              "remote_webdriver_type": ("remote_webdriver_type", ""),
              "runtime_id": ("runtime_id", "")}
    for field, (key, default) in direct.items():
        if field not in allowed:
            continue
        value = getattr(form, field).data
        config[key] = ((value or default)
                       if key in ("profile", "browser")
                       else (value or "").strip())


def _schedule_text_config(allowed, submitted, config):
    for field in ("pytest_keyword", "pytest_markers", "robot_test",
                  "robot_include", "robot_exclude",
                  "postman_collection", "postman_environment",
                  "postman_folder", "bruno_collection",
                  "bruno_environment", "bruno_tags"):
        if field in allowed:
            config[field] = (submitted[field] or "").strip()
    if "jest_test_path" in allowed:
        config["jest_path_pattern"] = (
            submitted["jest_test_path"] or "").strip()
    if "jest_test_name" in allowed:
        config["test_pattern"] = (
            submitted["jest_test_name"] or "").strip()


def _schedule_iterations_config(allowed, submitted, config):
    if "postman_iterations" not in allowed:
        return
    try:
        config["postman_iterations"] = int(
            submitted["postman_iterations"] or 0)
    except (TypeError, ValueError):
        config["postman_iterations"] = 0

def _schedule_run_config(form, allowed, submitted):
    config = {"timeout_seconds": form.timeout_seconds.data or 3600,
              "runner_id": form.runner_id.data or ""}
    if (form.deps_prepare.data or "") == "false":
        config["deps_prepare"] = False
    _schedule_direct_config(form, allowed, config)
    _schedule_text_config(allowed, submitted, config)
    _schedule_postman_iterations(allowed, submitted, config)
    return config


def _schedule_timing(form):
    kind = form.kind.data
    run_at = _parse_run_at(form.run_at.data)
    interval = max(5, form.interval_minutes.data or 60)
    if kind == "interval" and run_at is None:
        run_at = utcnow()
    return kind, run_at, interval


def _validated_schedule_submission(project, form):
    kind, run_at, interval = _schedule_timing(form)
    if run_at is None:
        return None, "First run time is required (UTC, YYYY-MM-DD HH:MM)."
    target_id = form.target_id.data or ""
    target = _schedule_single_target(project, target_id)
    if target["error"]:
        return None, target["error"]
    refs = [value for value in request.form.getlist("case_refs")
            if value.startswith(REPO)]
    target_kind = (request.form.get("target_kind") or "").strip()
    if refs and not target["plan_id"]:
        targets, item_fw, error = _schedule_targets_from_refs(
            project, refs, target_kind, target["item_fw"])
        if error:
            return None, error
        target["targets"] = targets
        target["item_fw"] = item_fw
        if targets:
            target["suite_id"] = None
    framework, error = _resolve_schedule_framework(
        form, target_id, target["item_fw"])
    if error:
        return None, error
    allowed = SCHED_FW_FIELDS[framework]
    submitted = _submitted_schedule_fields(form)
    foreign = _foreign_schedule_fields(allowed, submitted)
    if foreign:
        return None, (f"Fields not applicable to "
                      f"{SCHED_FW_LABELS.get(framework, framework)}: "
                      f"{', '.join(sorted(foreign))} — clear them or "
                      "switch the framework.")
    if not target["targets"] and not target["plan_id"] and \
            not (target["suite_id"] or "").strip():
        return None, "No target — pick suites, collections or a plan."
    return {"kind": kind, "run_at": run_at, "interval": interval,
            "target": target, "framework": framework,
            "run_config": _schedule_run_config(form, allowed, submitted)}, None


def _store_validated_schedule(project, form, data):
    target = data["target"]
    db.session.add(Schedule(
        project_id=project.id, name=form.name.data.strip(),
        description=form.description.data or "",
        target_type="plan" if target["plan_id"] else "suite",
        suite_id=target["suite_id"], plan_id=target["plan_id"],
        targets_json=json.dumps(target["targets"]), kind=data["kind"],
        interval_minutes=(data["interval"]
                          if data["kind"] == "interval" else None),
        next_run_at=data["run_at"], enabled=True,
        overlap_policy=form.overlap_policy.data or "allow",
        misfire_policy=form.misfire_policy.data or "late",
        run_config_json=json.dumps(data["run_config"]),
        created_by=current_user.username))
    record_audit(current_user.username, "schedule.created", project.id)

@portal_bp.route("/projects/<project_id>/schedules", methods=["POST"])
@role_required(*EDIT_ROLES)
def create_schedule(project_id):
    from .forms import ScheduleForm
    project = _project_or_404(project_id)
    form = ScheduleForm()
    _populate_schedule_form_choices(project, form)
    target_raw = (request.form.get("target_id") or "").strip()
    framework_raw = (request.form.get("framework") or "").strip()
    if target_raw.startswith(PLAN) and framework_raw not in ("", "katalon"):
        return _schedule_error(
            project_id,
            f"Framework mismatch — plans group Katalon suites, not "
            f"{SCHED_FW_LABELS.get(framework_raw, framework_raw)}.")
    if form.validate_on_submit():
        data, error = _validated_schedule_submission(project, form)
        if error:
            return _schedule_error(project_id, error)
        _store_validated_schedule(project, form, data)
    elif form.errors:
        errors = "; ".join(f"{key}: {', '.join(value[:2])}"
                           for key, value in form.errors.items())
        flash(f"Schedule not saved — {errors}", "error")
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=project_id))


@portal_bp.route("/schedules/<schedule_id>/toggle", methods=["POST"])
@role_required(*EDIT_ROLES)
def toggle_schedule(schedule_id):
    sched = db.session.get(Schedule, schedule_id)
    if sched is None:
        abort(404)
    _project_or_404(sched.project_id)
    PlainForm().validate_on_submit()
    sched.enabled = not sched.enabled
    if sched.enabled and sched.next_run_at is None:
        sched.next_run_at = utcnow()
    record_audit(current_user.username, "schedule.toggled", sched.id)
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=sched.project_id))


def _apply_schedule_form_fields(sched):
    for field in ("run_at", "interval_minutes", "kind",
                  "execution_profile", "browser_type",
                  "remote_webdriver_url", "remote_webdriver_type",
                  "runner_id", "runtime_id", "timeout_seconds"):
        value = request.form.get(field)
        if value is not None and value != "":
            setattr(sched, field, value)


def _schedule_target(ref, sched):
    item = db.session.get(DiscoveredItem, ref[5:])
    if not item or item.project_id != sched.project_id:
        return None, None
    if _nonselectable_fp_item(item):
        flash(f"{item.name or item.path} is a discovery candidate — it "
              "needs native collection before it can be scheduled; no "
              "changes were saved.", "error")
        db.session.rollback()
        return None, redirect(url_for(PORTAL_PROJECT_DETAIL,
                                      project_id=sched.project_id))
    return {"kind": item.kind, "path": canonical_repo_path(item.path),
            "source_item_id": item.id,
            "binding_id": item.binding_id}, None


def _apply_schedule_targets(sched):
    refs = [x for x in request.form.getlist("case_refs")
            if x.startswith(REPO)]
    if not refs:
        return None
    targets = []
    for ref in refs:
        target, error = _schedule_target(ref, sched)
        if error is not None:
            return error
        if target is not None:
            targets.append(target)
    if targets:
        sched.targets_json = json.dumps(targets)
        sched.target_type = "suite"   # off legacy plan
        sched.plan_id = None
    return None


@portal_bp.route("/schedules/<schedule_id>/edit", methods=["POST"])
@role_required(*EDIT_ROLES)
def edit_schedule(schedule_id):
    """Update timing/config + repository targets — preserves history."""
    sched = db.session.get(Schedule, schedule_id)
    if sched is None:
        abort(404)
    _project_or_404(sched.project_id)
    form = ScheduleForm()
    # Choice lists must be populated before validation — an empty
    # SelectField raises rather than validates (pre-existing defect
    # surfaced by legacy-schedule editing). The edit path reads only
    # raw request.form values; the form object exists for CSRF.
    form.target_id.choices = [
        (f"{REPO}{d.id}", "x") for d in
        DiscoveredItem.query.join(GitBinding).filter(
            GitBinding.project_id == sched.project_id).all()]
    form.runner_id.choices = [("", "Auto")]
    form.runtime_id.choices = [("", "Auto")]
    form.framework.choices = _schedule_fw_choices(
        db.session.get(Project, sched.project_id))
    form.validate_on_submit()
    if request.form.get("name"):
        sched.name = request.form["name"].strip()
    _apply_schedule_form_fields(sched)
    error = _apply_schedule_targets(sched)
    if error is not None:
        return error
    record_audit(current_user.username, "schedule.edited", sched.id)
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=sched.project_id))


def _manual_schedule_validation_error(sched):
    if not sched.enabled:
        flash("Schedule is disabled — enable it before triggering "
              "manually.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                              project_id=sched.project_id))
    if (sched.overlap_policy == "skip"
            and db.session.query(Execution).filter(
                Execution.schedule_id == sched.id,
                Execution.state.in_(dispatch._ACTIVE_STATES)).count()):
        flash("A previous run from this schedule is still active — "
              "overlap policy 'skip' refused the manual trigger.",
              "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                              project_id=sched.project_id))
    return None


def _prior_schedule_submission(sched, tok):
    # Submission idempotency: each form render carries a unique token;
    # a repeated submission of the SAME token maps back to the SAME
    # execution — never a second launch. The unique constraint is the
    # only race-safe barrier (concurrent requests serialize on it).
    if not tok:
        return None
    from ..execution import SubmitToken
    prior = SubmitToken.query.filter_by(
        schedule_id=sched.id, username=current_user.username,
        token=tok).first()
    if prior and prior.execution_id:
        flash("This submission was already processed — showing the "
              "same execution.", "info")
        return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                              execution_id=prior.execution_id))
    return None


def _create_manual_schedule_execution(sched, cfg):
    binding = GitBinding.query.filter_by(
        project_id=sched.project_id).first()
    sha = binding.last_synced_sha if binding else ""
    if sched.target_type == "suite" and sched.suite_id:
        suite = db.session.get(Suite, sched.suite_id)
        if suite is None:
            raise dispatch.DispatchError("scheduled suite no longer exists")
        return dispatch.create_execution(
            current_user.username, suite, binding=binding,
            source_sha=sha, run_config=cfg, schedule_id=sched.id,
            trigger_origin="manual", commit=False)
    if sched.target_type == "plan" and sched.plan_id:
        plan = db.session.get(Plan, sched.plan_id)
        if plan is None:
            raise dispatch.DispatchError("scheduled plan no longer exists")
        _, exs = dispatch.queue_plan_executions(
            current_user.username, plan, binding=binding,
            source_sha=sha, schedule_id=sched.id,
            trigger_origin="manual", commit=False)
        return exs[0] if exs else None
    raise dispatch.DispatchError(
        f"invalid schedule target {sched.target_type!r}")


def _record_schedule_submit_token(sched, tok, ex):
    if not tok or not ex:
        return None
    from ..execution import SubmitToken
    try:
        db.session.add(SubmitToken(
            schedule_id=sched.id, username=current_user.username,
            token=tok, execution_id=ex.id))
        db.session.flush()
        return None
    except Exception:
        db.session.rollback()
        # Concurrent identical submission won the unique key — its
        # token row already points at the same new execution.
        prior = SubmitToken.query.filter_by(
            schedule_id=sched.id,
            username=current_user.username, token=tok).first()
        if prior and prior.execution_id != ex.id:
            # Lost to a DIFFERENT execution — report the winner.
            return redirect(url_for(
                PORTAL_EXECUTION_DETAIL,
                execution_id=prior.execution_id))
    return None


@portal_bp.route("/schedules/<schedule_id>/run-now", methods=["POST"])
@role_required(*RUN_ROLES)
def run_schedule_now(schedule_id):
    """Manual trigger of a saved schedule — same config as a scheduled
    firing, new immutable snapshot, actor recorded. Disabled schedules
    cannot be run-now'd (enable first); overlap 'skip' still applies
    when the previous run is active. Does NOT advance next_run_at,
    consume a 'once' schedule, or alter recurrence — the next due fire
    still happens as scheduled."""
    sched = db.session.get(Schedule, schedule_id)
    if sched is None:
        abort(404)
    _project_or_404(sched.project_id)
    PlainForm().validate_on_submit()
    error_response = _manual_schedule_validation_error(sched)
    if error_response is not None:
        return error_response
    tok = (request.form.get("submit_token") or "").strip()
    prior_response = _prior_schedule_submission(sched, tok)
    if prior_response is not None:
        return prior_response
    try:
        ex = _create_manual_schedule_execution(sched, sched.run_config())
    except dispatch.DispatchError as exc:
        flash(str(exc), "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL,
                              project_id=sched.project_id))
    token_response = _record_schedule_submit_token(sched, tok, ex)
    if token_response is not None:
        return token_response
    record_audit(current_user.username, "schedule.run_now", sched.id,
                 object_type="schedule", object_id=sched.id,
                 project_id=sched.project_id, changes={})
    flash("Schedule triggered manually — execution queued. The next "
          "scheduled fire is unchanged.", "info")
    return redirect(url_for(PORTAL_EXECUTION_DETAIL,
                          execution_id=ex.id if ex else ""))


@portal_bp.route("/schedules/<schedule_id>/delete", methods=["POST"])
@role_required(*EDIT_ROLES)
def delete_schedule(schedule_id):
    sched = db.session.get(Schedule, schedule_id)
    if sched is None:
        abort(404)
    _project_or_404(sched.project_id)
    PlainForm().validate_on_submit()
    project_id = sched.project_id
    db.session.delete(sched)
    record_audit(current_user.username, "schedule.deleted", schedule_id)
    return redirect(url_for(PORTAL_PROJECT_DETAIL,
                          project_id=project_id))


def _discovery_summary(project_id: str) -> dict:
    """Typed discovered-inventory summary for the project page."""
    from ..execution import DiscoveredItem, GitBinding
    b = (GitBinding.query.filter_by(project_id=project_id)
         .order_by(GitBinding.id.desc()).first())
    if b is None:
        return {}
    items = (DiscoveredItem.query.filter_by(binding_id=b.id)
             .order_by(DiscoveredItem.parent, DiscoveredItem.path).all())
    counts = {}
    for i in items:
        counts[i.kind] = counts.get(i.kind, 0) + 1
    warns = [i for i in items if i.warnings]
    return {"binding": b, "counts": counts, "rows": items,
            "warnings": warns}


# ---------- repository-result import ----------

@portal_bp.route("/projects/<project_id>/imports/new")
@role_required(*EDIT_ROLES)
def import_new(project_id):
    project = _project_or_404(project_id)
    bindings = [b for b in project.bindings if b.worktree_path]
    return render_template("portal/import_new.html", project=project,
                           bindings=bindings, form=PlainForm())


@portal_bp.route("/projects/<project_id>/imports/preview",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def import_preview(project_id):
    project = _project_or_404(project_id)
    PlainForm().validate_on_submit()
    from .. import importer
    binding = db.session.get(GitBinding,
                             request.form.get("binding_id", ""))
    if binding is None or binding.project_id != project.id:
        flash("Unknown binding for this project.", "error")
        return redirect(url_for("portal.import_new",
                                project_id=project.id))
    try:
        session = importer.create_preview(
            project, binding,
            request.form.get("revision", "").strip(),
            clean_repo_path(request.form.get("result_dir", ""),
                            strip_slashes=True),
            current_user.username, commit=False)
    except importer.ImportFailure as exc:
        flash(str(exc), "error")
        return redirect(url_for("portal.import_new",
                                project_id=project.id))
    record_audit(current_user.username, "import.preview", session.id)
    return redirect(url_for("portal.import_session",
                            project_id=project.id, session_id=session.id))


@portal_bp.route("/projects/<project_id>/imports/<session_id>")
@role_required(*EDIT_ROLES)
def import_session(project_id, session_id):
    project = _project_or_404(project_id)
    from ..execution import ImportSession
    session = db.session.get(ImportSession, session_id)
    if session is None or session.project_id != project.id:
        abort(404)
    matched = {c.match_execution_id: db.session.get(
        Execution, c.match_execution_id)
        for c in session.candidates if c.match_execution_id}
    return render_template("portal/import_preview.html",
                           project=project, session=session,
                           matched=matched, form=PlainForm())


@portal_bp.route("/projects/<project_id>/imports/<session_id>/confirm",
                 methods=["POST"])
@role_required(*EDIT_ROLES)
def import_confirm(project_id, session_id):
    project = _project_or_404(project_id)
    from ..execution import ImportSession
    PlainForm().validate_on_submit()
    session = db.session.get(ImportSession, session_id)
    if session is None or session.project_id != project.id:
        abort(404)
    selected = request.form.getlist("cand")
    force = request.form.getlist("force_new")
    from .. import importer
    try:
        summary = importer.confirm_import(
            session, selected, force, current_user.username)
    except importer.ImportFailure as exc:
        flash(str(exc), "error")
        return redirect(url_for("portal.import_session",
                                project_id=project.id,
                                session_id=session.id))
    record_audit(current_user.username, "import.confirm",
                 f"{session.id}: "
                 f"{len(summary['imported'])} imported, "
                 f"{len(summary['skipped'])} duplicates")
    return render_template("portal/import_summary.html",
                           project=project, session=session,
                           summary=summary,
                           resolved={eid: db.session.get(Execution, eid)
                                     for _c, eid in
                                     summary["imported"] +
                                     summary["skipped"] +
                                     [(c, e) for c, e, _f in
                                      summary["supplemented"]]})
