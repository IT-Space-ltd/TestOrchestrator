"""Copy wizard and copy-report routes (delta D1 phase 1)."""

import csv
import hashlib
import io
import json

from flask import (Response, abort, flash, redirect, render_template,
                   request, session, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from . import tm_bp
from .copy_engine import (CopyExecutionError, build_spec_copy_plan,
                          execute_spec_copy, normalize_options)
from .copy_models import TMCopyRun
from .models import (TMKeyword, TMMainStatus, TMProjectStatus, TMSuite,
                     TMTestCase)
from .permissions import can, can_view_project
from .routes import _get_project_or_404
from .spec_routes import _suite_tree

_PREVIEW_SESSION_KEY = "tm_copy_spec_preview"


def _copy_editable(project) -> bool:
    return (project.status == TMProjectStatus.ACTIVE
            and can(current_user, project, "spec.edit"))


def _raw_options_from_form(form) -> dict:
    keys = (
        "target_suite_id", "include_cases", "status_filter",
        "keyword_filter", "wrapper_suite", "keep_origin", "version_mode",
        "status_mode", "keep_original_author", "copy_attachments",
        "keyword_missing", "enable_custom_fields", "already_copied",
        "name_conflict", "invalid_policy", "match_links_by_title",
    )
    return {key: (form.get(key) or "") for key in keys}


def _default_options(target_suite_id="") -> dict:
    return {
        "target_suite_id": target_suite_id, "include_cases": "1", "status_filter": "",
        "keyword_filter": "", "wrapper_suite": "0", "keep_origin": "1",
        "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse",
        "name_conflict": normalize_options({}, True).name_conflict,
        "invalid_policy": "atomic", "match_links_by_title": "0",
    }


def _fingerprint(project, user, suite_ids, case_ids, raw_options) -> str:
    normalized = normalize_options(raw_options, True).as_dict()
    payload = {
        "project_id": project.id, "user_id": user.id,
        "suite_ids": list(suite_ids), "case_ids": list(case_ids),
        "options": normalized,
    }
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _selection_context(project, selected_suites=(), selected_cases=()):
    tree, root_cases, cases = _suite_tree(project.id)
    return {
        "tree": tree,
        "cases": sorted(cases, key=lambda c: c.identifier),
        "root_cases": root_cases,
        "selected_suite_ids": list(selected_suites),
        "selected_case_ids": list(selected_cases),
        "statuses": list(TMMainStatus),
        "keywords": TMKeyword.query.filter_by(project_id=project.id)
        .order_by(TMKeyword.name).all(),
        "may_enable_dependencies": can(current_user, project, "project.edit"),
    }


def _validate_copy_target(project):
    if project.status != TMProjectStatus.ACTIVE:
        flash("The target project must be Active.", "error")
        return False
    if not can(current_user, project, "spec.edit"):
        abort(403)
    return True


@tm_bp.route("/projects/<project_id>/copy/specification",
             methods=["GET", "POST"])
@login_required
def copy_spec_wizard(project_id):
    """CPY-20/21: selection → target/options → mandatory dry-run preview →
    confirm. Phase 1 fixes source and target to the same active project."""
    project = _get_project_or_404(project_id)
    if not _validate_copy_target(project):
        return redirect(url_for("tm.spec_tree", project_id=project.id))

    if request.method == "GET":
        suite_ids = request.args.getlist("suite_ids")
        case_ids = request.args.getlist("case_ids")
        if request.args.get("suite_id"):
            suite_ids.append(request.args["suite_id"])
        if request.args.get("case_id"):
            case_ids.append(request.args["case_id"])
        ctx = _selection_context(project, suite_ids, case_ids)
        return render_template(
            "tm/copy_wizard.html", project=project, mode="select", **ctx)

    step = request.form.get("step") or "options"
    suite_ids = request.form.getlist("suite_ids")
    case_ids = request.form.getlist("case_ids")
    ctx = _selection_context(project, suite_ids, case_ids)

    if step == "options":
        if not suite_ids and not case_ids:
            flash("Select at least one suite or test case.", "error")
            return render_template(
                "tm/copy_wizard.html", project=project, mode="select", **ctx)
        default_target = ""
        if len(case_ids) == 1 and not suite_ids:
            source_case = db.session.get(TMTestCase, case_ids[0])
            if source_case is not None and source_case.project_id == project.id:
                default_target = source_case.suite_id or ""
        elif len(suite_ids) == 1 and not case_ids:
            source_suite = db.session.get(TMSuite, suite_ids[0])
            if source_suite is not None and source_suite.project_id == project.id:
                default_target = source_suite.parent_id or ""
        return render_template(
            "tm/copy_wizard.html", project=project, mode="options",
            form_options=_default_options(default_target), errors=[], **ctx)

    if step not in ("preview", "confirm"):
        abort(400)
    raw_options = _raw_options_from_form(request.form)
    fingerprint = _fingerprint(project, current_user, suite_ids, case_ids,
                               raw_options)
    plan = build_spec_copy_plan(
        current_user, project, project, suite_ids, case_ids, raw_options)

    if step == "preview":
        if not plan["errors"]:
            session[_PREVIEW_SESSION_KEY] = fingerprint
        else:
            session.pop(_PREVIEW_SESSION_KEY, None)
        return render_template(
            "tm/copy_preview.html", project=project, plan=plan,
            form_options=raw_options, errors=plan["errors"], **ctx)

    if session.get(_PREVIEW_SESSION_KEY) != fingerprint:
        flash("Review the mandatory dry-run preview before confirming this "
              "copy.", "error")
        return redirect(url_for("tm.copy_spec_wizard", project_id=project.id))
    if plan["errors"]:
        flash("; ".join(plan["errors"]), "error")
        return render_template(
            "tm/copy_preview.html", project=project, plan=plan,
            form_options=raw_options, errors=plan["errors"], **ctx)
    try:
        run = execute_spec_copy(plan)
    except CopyExecutionError as exc:
        flash(f"Copy failed atomically; no partial objects were created. "
              f"Reason: {exc}", "error")
        return redirect(url_for("tm.copy_spec_wizard", project_id=project.id))
    session.pop(_PREVIEW_SESSION_KEY, None)
    flash("Copy completed — the stored report shows the exact mapping.",
          "info")
    return redirect(url_for("tm.copy_report", project_id=project.id,
                            run_id=run.id))


def _copy_run_or_404(project, run_id):
    run = db.session.get(TMCopyRun, run_id)
    if run is None or project.id not in (run.source_project_id,
                                         run.target_project_id):
        abort(404)
    other_id = (run.target_project_id if run.source_project_id == project.id
                else run.source_project_id)
    if other_id != project.id:
        from .models import TMProject
        other = db.session.get(TMProject, other_id)
        if other is None or not can_view_project(current_user, other):
            abort(404)
    return run


@tm_bp.route("/projects/<project_id>/copy-runs")
@login_required
def copy_runs(project_id):
    project = _get_project_or_404(project_id)
    rows = TMCopyRun.query.filter(
        (TMCopyRun.source_project_id == project.id)
        | (TMCopyRun.target_project_id == project.id)).order_by(
        TMCopyRun.created_at.desc()).all()
    return render_template("tm/copy_runs.html", project=project, rows=rows)


@tm_bp.route("/projects/<project_id>/copy-runs/<run_id>")
@login_required
def copy_report(project_id, run_id):
    project = _get_project_or_404(project_id)
    run = _copy_run_or_404(project, run_id)
    return render_template("tm/copy_report.html", project=project, run=run,
                           counts=run.counts(), options=run.options())


def _csv_safe(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@tm_bp.route("/projects/<project_id>/copy-runs/<run_id>.csv")
@login_required
def copy_report_csv(project_id, run_id):
    project = _get_project_or_404(project_id)
    run = _copy_run_or_404(project, run_id)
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
