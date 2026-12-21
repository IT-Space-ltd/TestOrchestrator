"""Browser routes for immutable Delta2 BSL baselines."""

from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .baseline_models import (BASELINE_KIND_PLAN, BASELINE_KIND_SPECIFICATION,
                              BASELINE_OBJECT_CASE_VERSION, TMBaseline,
                              TMBaselineVersion)
from .baseline_svc import (BaselineError, TARGET_CURRENT, baseline_descriptor,
                           compare_snapshots, comparison_export_content,
                           create_baseline, delete_baseline,
                           load_baseline_snapshot, snapshot_for_comparison)
from .document_exports import OUTPUT_FORMATS
from .document_jobs import deliver_document
from .models import TMPlan, plan_visible_to
from .permissions import can
from .routes import _get_project_or_404
from .signatures import (SignatureAuthenticationError,
                         baseline_content_hash, object_has_signature,
                         prepare_signature,
                         sign_object, signature_comment)
from .storage_svc import TMStorageError

TM_BASELINES_ENDPOINT = "tm.baselines"
TM_BASELINE_DETAIL_ENDPOINT = "tm.baseline_detail"
TM_BASELINE_COMPARE_ENDPOINT = "tm.baseline_compare"
CURRENT_LABEL = "Current state"


def _baseline_kind_label(kind) -> str:
    return "Test case" if kind == BASELINE_KIND_SPECIFICATION else "Plan"


def _visible_plans(project):
    return [plan for plan in TMPlan.query.filter_by(project_id=project.id)
            .order_by(TMPlan.identifier).all()
            if plan_visible_to(current_user, plan)]


def _baseline_or_404(project, baseline_id) -> TMBaseline:
    baseline = db.session.get(TMBaseline, baseline_id or "")
    if baseline is None or baseline.project_id != project.id:
        abort(404)
    if baseline.kind == BASELINE_KIND_PLAN and baseline.plan_id:
        plan = db.session.get(TMPlan, baseline.plan_id)
        if plan is not None and not plan_visible_to(current_user, plan):
            abort(404)
    return baseline


def _visible_baselines(project):
    rows = TMBaseline.query.filter_by(project_id=project.id).order_by(
        TMBaseline.created_at.desc(), TMBaseline.name).all()
    visible = []
    for row in rows:
        if row.kind != BASELINE_KIND_PLAN or not row.plan_id:
            visible.append(row)
            continue
        plan = db.session.get(TMPlan, row.plan_id)
        if plan is not None and plan_visible_to(current_user, plan):
            visible.append(row)
    return visible


def _snapshot_metrics(snapshot: dict) -> list[tuple[str, int]]:
    labels = (
        ("entries", "Plan entries"), ("platforms", "Platforms"),
        ("builds", "Builds"), ("results", "Result cells"),
        ("assignments", "Assignments"), ("coverage", "Coverage rows"),
        ("suites", "Suites"), ("cases", "Test cases"),
        ("requirement_specifications", "Requirement specifications"),
        ("requirement_groups", "Requirement groups"),
        ("requirements", "Requirements"), ("case_relations", "Case relations"),
        ("requirement_relations", "Requirement relations"),
        ("requirement_case_links", "Coverage links"),
        ("keywords", "Keywords"),
    )
    return [(label, len(snapshot.get(key, []))) for key, label in labels
            if key in snapshot]


@tm_bp.route("/projects/<project_id>/baselines")
@login_required
def baselines(project_id):
    project = _get_project_or_404(project_id)
    rows = _visible_baselines(project)
    descriptors = [baseline_descriptor(row) for row in rows]
    for descriptor in descriptors:
        descriptor["kind_label"] = _baseline_kind_label(descriptor["kind"])
    by_id = {row.id: row for row in rows}
    return render_template(
        "tm/baselines.html", project=project, rows=descriptors,
        baselines_by_id=by_id,
        can_create=can(current_user, project, "baselines.create"))


def _create_form_context(project):
    return {
        "project": project,
        "plans": _visible_plans(project),
        "plan_kind": BASELINE_KIND_PLAN,
        "specification_kind": BASELINE_KIND_SPECIFICATION,
    }


def _sign_baseline_creation(project, baseline, auth):
    if auth is None:
        return None
    return sign_object(
        current_user, auth, action="baseline_creation",
        object_type="baseline", object_id=baseline.id,
        object_version=baseline.checksum_sha256[:12],
        object_identifier=baseline.name,
        content_hash=baseline_content_hash(baseline), project_id=project.id,
        comment=signature_comment(),
        content_reference=f"tm.baseline/{baseline.id}")


def _create_baseline_from_form(project):
    kind = (request.form.get("kind") or "").strip()
    plan = None
    if kind == BASELINE_KIND_PLAN:
        plan = db.session.get(TMPlan, request.form.get("plan_id") or "")
        if plan is None or plan.project_id != project.id \
                or not plan_visible_to(current_user, plan):
            flash("Choose a visible test plan for the plan baseline.", "error")
            return None
    try:
        signature_auth = prepare_signature(
            current_user, project, "baseline_creation",
            object_type="project", object_id=project.id)
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return None
    try:
        baseline = create_baseline(
            current_user, project, kind,
            name=request.form.get("name") or "",
            description=request.form.get("description") or "", plan=plan)
        _sign_baseline_creation(project, baseline, signature_auth)
        record_audit(current_user.username, "tm.baseline.created",
                     f"{project.code}: {baseline.kind} {baseline.name}")
    except (BaselineError, TMStorageError) as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return None
    except Exception as exc:
        db.session.rollback()
        flash(f"Baseline creation failed without changing the project: {exc}",
              "error")
        return None
    flash("Immutable baseline created and checksum-verified.", "info")
    return redirect(url_for(TM_BASELINE_DETAIL_ENDPOINT,
                            project_id=project.id, baseline_id=baseline.id))


@tm_bp.route("/projects/<project_id>/baselines/new", methods=["GET", "POST"])
@login_required
def baseline_new(project_id):
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "baselines.create"):
        abort(403)
    if request.method == "POST":
        response = _create_baseline_from_form(project)
        if response is not None:
            return response
    return render_template("tm/baseline_form.html", **_create_form_context(project))


def _version_rows(baseline):
    return TMBaselineVersion.query.filter_by(baseline_id=baseline.id).order_by(
        TMBaselineVersion.object_type, TMBaselineVersion.object_identifier,
        TMBaselineVersion.object_number).limit(200).all()


@tm_bp.route("/projects/<project_id>/baselines/<baseline_id>")
@login_required
def baseline_detail(project_id, baseline_id):
    project = _get_project_or_404(project_id)
    baseline = _baseline_or_404(project, baseline_id)
    try:
        snapshot = load_baseline_snapshot(baseline)
        checksum_error = ""
    except BaselineError as exc:
        snapshot = {}
        checksum_error = str(exc)
    from .signatures import signatures_for_object
    return render_template(
        "tm/baseline_detail.html", project=project, baseline=baseline,
        signature_rows=signatures_for_object("baseline", baseline.id),
        descriptor=baseline_descriptor(baseline),
        kind_label=_baseline_kind_label(baseline.kind), snapshot=snapshot,
        metrics=_snapshot_metrics(snapshot), checksum_error=checksum_error,
        version_rows=_version_rows(baseline),
        can_delete=can(current_user, project, "baselines.delete"))


@tm_bp.route("/projects/<project_id>/baselines/<baseline_id>/delete",
             methods=["POST"])
@login_required
def baseline_delete(project_id, baseline_id):
    project = _get_project_or_404(project_id)
    baseline = _baseline_or_404(project, baseline_id)
    if not can(current_user, project, "baselines.delete"):
        abort(403)
    if object_has_signature("baseline", baseline.id):
        flash("Signed baselines are immutable evidence and cannot be deleted; "
              "the signature and signed snapshot must remain available.",
              "error")
        return redirect(url_for(TM_BASELINE_DETAIL_ENDPOINT,
                                project_id=project.id, baseline_id=baseline.id))
    reason = (request.form.get("reason") or "").strip()
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                     write_audit_record)
    try:
        reason = require_valid_reason("tm.baseline_deleted", reason)
    except AuditReasonRequired:
        flash("A deletion reason of at least 10 characters is mandatory and is written to the audit log.",
              "error")
        return redirect(url_for(TM_BASELINE_DETAIL_ENDPOINT,
                                project_id=project.id, baseline_id=baseline.id))
    label = f"{project.code}: {baseline.kind} {baseline.name}"
    try:
        delete_baseline(baseline)
        write_audit_record(
            current_user.username, "tm.baseline.deleted",
            f"{label}; reason: {reason}",
            object_type="baseline", object_id=baseline_id,
            project_id=project.id, reason=reason,
            changes={"baseline": {"old": label, "new": ""}},
            enforce_reason=True)
        db.session.commit()
    except BaselineError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_BASELINE_DETAIL_ENDPOINT,
                                project_id=project.id, baseline_id=baseline.id))
    flash("Baseline deleted; the audited reason is retained.", "info")
    return redirect(url_for(TM_BASELINES_ENDPOINT, project_id=project.id))


def _target_row(project, target: str):
    if target == TARGET_CURRENT:
        return None
    row = db.session.get(TMBaseline, target or "")
    if row is None or row.project_id != project.id:
        raise BaselineError("Choose valid baselines for the comparison.", 400)
    return row


def _comparison_plan(project, values, left_row, right_row, kind):
    if kind != BASELINE_KIND_PLAN:
        return None
    baseline_plan_ids = {row.plan_id for row in (left_row, right_row)
                         if row is not None and row.plan_id}
    if len(baseline_plan_ids) > 1:
        raise BaselineError("Plan baselines from different plans cannot be compared.",
                            400)
    plan_id = (values.get("plan_id") or "").strip() or \
        (next(iter(baseline_plan_ids)) if baseline_plan_ids else "")
    plan = db.session.get(TMPlan, plan_id)
    if plan is None or plan.project_id != project.id \
            or not plan_visible_to(current_user, plan):
        raise BaselineError("Choose the visible plan represented by the comparison.",
                            400)
    if baseline_plan_ids and plan.id not in baseline_plan_ids:
        raise BaselineError("The selected plan does not match the selected baseline.",
                            400)
    return plan


def _resolve_side(project, kind, target, row, plan):
    return snapshot_for_comparison(project, kind, target, baseline=row, plan=plan)


def resolve_comparison(project, values):
    kind = (values.get("kind") or BASELINE_KIND_SPECIFICATION).strip()
    if kind not in {BASELINE_KIND_PLAN, BASELINE_KIND_SPECIFICATION}:
        raise BaselineError("Choose a valid baseline type.", 400)
    left_target = (values.get("left") or "").strip()
    right_target = (values.get("right") or "").strip()
    if not left_target or not right_target:
        raise BaselineError("Choose both comparison sides.", 400)
    if left_target == right_target == TARGET_CURRENT:
        raise BaselineError("At least one side must be an immutable baseline.", 400)
    if left_target == right_target:
        raise BaselineError("Choose two different comparison sides.", 400)
    left_row = _target_row(project, left_target)
    right_row = _target_row(project, right_target)
    for row in (left_row, right_row):
        if row is not None and row.kind != kind:
            raise BaselineError("The selected baselines have different types.", 400)
    plan = _comparison_plan(project, values, left_row, right_row, kind)
    left_name, left_snapshot = _resolve_side(
        project, kind, left_target, left_row, plan)
    right_name, right_snapshot = _resolve_side(
        project, kind, right_target, right_row, plan)
    comparison = compare_snapshots(kind, left_snapshot, right_snapshot)
    _decorate_version_links(project, comparison.get("rows", []))
    return {
        "kind": kind, "plan": plan,
        "left_target": left_target, "right_target": right_target,
        "left_name": left_name, "right_name": right_name,
        "comparison": comparison,
    }


def _decorate_version_links(project, rows):
    for row in rows:
        link = row.get("metadata", {}).get("version_compare") or {}
        object_id = link.get("object_id") or ""
        if not object_id:
            continue
        args = {"project_id": project.id, "from": link.get("left_version"),
                "to": link.get("right_version")}
        if link.get("object_type") == BASELINE_OBJECT_CASE_VERSION:
            row["version_compare_url"] = url_for(
                "tm.case_compare", case_id=object_id, **args)
        else:
            row["version_compare_url"] = url_for(
                "tm.req_compare", req_id=object_id, **args)


def _compare_form_context(project, resolved=None, error=""):
    return {
        "project": project,
        "plans": _visible_plans(project),
        "baselines": _visible_baselines(project),
        "output_formats": OUTPUT_FORMATS,
        "plan_kind": BASELINE_KIND_PLAN,
        "specification_kind": BASELINE_KIND_SPECIFICATION,
        "current_target": TARGET_CURRENT,
        "current_label": CURRENT_LABEL,
        "resolved": resolved,
        "error": error,
    }


@tm_bp.route("/projects/<project_id>/baselines/compare",
             methods=["GET", "POST"])
@login_required
def baseline_compare(project_id):
    project = _get_project_or_404(project_id)
    values = request.form if request.method == "POST" else request.args
    if not values.get("left") or not values.get("right"):
        return render_template("tm/baseline_compare.html",
                               **_compare_form_context(project))
    try:
        resolved = resolve_comparison(project, values)
        error = ""
    except BaselineError as exc:
        resolved = None
        error = str(exc)
    return render_template(
        "tm/baseline_compare.html",
        **_compare_form_context(project, resolved=resolved, error=error))


@tm_bp.route("/projects/<project_id>/baselines/compare/export",
             methods=["POST"])
@login_required
def baseline_compare_export(project_id):
    project = _get_project_or_404(project_id)
    try:
        resolved = resolve_comparison(project, request.form)
    except BaselineError as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_BASELINE_COMPARE_ENDPOINT,
                                project_id=project.id))
    fmt = (request.form.get("format") or "").strip()
    if fmt not in OUTPUT_FORMATS:
        abort(400)
    content = comparison_export_content(
        project, resolved["left_name"], resolved["right_name"],
        resolved["comparison"])
    payload = {
        "project_id": project.id,
        "baseline_comparison": True,
        "baseline_kind": resolved["kind"],
        "left": resolved["left_target"],
        "right": resolved["right_target"],
    }
    record_audit(current_user.username, "tm.baseline_comparison.exported",
                 f"{project.code}: {resolved['left_name']} vs "
                 f"{resolved['right_name']} [{fmt}]")
    return deliver_document(
        current_user, project, "baseline_comparison", content["title"], fmt,
        payload, content, plan=resolved.get("plan"), allow_background=False,
        persist=False)
