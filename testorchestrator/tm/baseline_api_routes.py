"""Token-authenticated REST surface for Delta2 BSL baselines."""

from __future__ import annotations

from flask import jsonify, request

from ..extensions import db
from ..models import record_audit
from .api_routes import (APIError, _api_signature_auth, current_api_user,
                         json_body, paginated, project_or_404, tm_api_bp,
                         tm_api_required)
from .baseline_models import (BASELINE_KIND_PLAN,
                              BASELINE_KIND_SPECIFICATION, TMBaseline)
from .baseline_svc import (BaselineError, TARGET_CURRENT, baseline_descriptor,
                           compare_snapshots, create_baseline, delete_baseline,
                           snapshot_for_comparison)
from .models import TMPlan, plan_visible_to
from .permissions import can
from .signatures import (baseline_content_hash, object_has_signature,
                         sign_object, signature_comment)
from .storage_svc import TMStorageError

BASELINE_NOT_FOUND_MESSAGE = "baseline not found"


def _api_baseline_or_404(project, baseline_id) -> TMBaseline:
    row = db.session.get(TMBaseline, baseline_id or "")
    if row is None or row.project_id != project.id:
        raise APIError(404, "not_found", BASELINE_NOT_FOUND_MESSAGE)
    if row.kind == BASELINE_KIND_PLAN and row.plan_id:
        plan = db.session.get(TMPlan, row.plan_id)
        if plan is not None and not plan_visible_to(current_api_user(), plan):
            raise APIError(404, "not_found", BASELINE_NOT_FOUND_MESSAGE)
    return row


def _visible_baseline_rows(project):
    rows = TMBaseline.query.filter_by(project_id=project.id).order_by(
        TMBaseline.created_at.desc(), TMBaseline.id).all()
    visible = []
    for row in rows:
        if row.kind != BASELINE_KIND_PLAN or not row.plan_id:
            visible.append(row)
            continue
        plan = db.session.get(TMPlan, row.plan_id)
        if plan is not None and plan_visible_to(current_api_user(), plan):
            visible.append(row)
    return visible


@tm_api_bp.get("/projects/<project_id>/baselines")
@tm_api_required
def api_baselines_list(project_id):
    project = project_or_404(project_id)
    query_rows = _visible_baseline_rows(project)
    kind = (request.args.get("kind") or "").strip()
    if kind:
        if kind not in {BASELINE_KIND_PLAN, BASELINE_KIND_SPECIFICATION}:
            raise APIError(400, "validation", "bad baseline kind filter")
        query_rows = [row for row in query_rows if row.kind == kind]
    ids = [row.id for row in query_rows]
    query = TMBaseline.query.filter(TMBaseline.id.in_(ids)).order_by(
        TMBaseline.created_at.desc(), TMBaseline.id) if ids else \
        TMBaseline.query.filter(db.false())
    return paginated(query, baseline_descriptor)


def _baseline_plan_for_create(project, data):
    if data.get("kind") != BASELINE_KIND_PLAN:
        return None
    plan = db.session.get(TMPlan, str(data.get("plan_id") or ""))
    if plan is None or plan.project_id != project.id \
            or not plan_visible_to(current_api_user(), plan):
        raise APIError(400, "validation",
                       "plan_id must name a visible plan in the project")
    return plan


def _sign_api_baseline_creation(user, project, baseline, auth):
    if auth is None:
        return None
    return sign_object(
        user, auth, action="baseline_creation", object_type="baseline",
        object_id=baseline.id, object_version=baseline.checksum_sha256[:12],
        object_identifier=baseline.name,
        content_hash=baseline_content_hash(baseline), project_id=project.id,
        comment=signature_comment(),
        content_reference=f"tm.baseline/{baseline.id}")


@tm_api_bp.post("/projects/<project_id>/baselines")
@tm_api_required
def api_baseline_create(project_id):
    project = project_or_404(project_id)
    if not can(current_api_user(), project, "baselines.create"):
        raise APIError(403, "permission",
                       "the token owner does not have the baseline creation permission")
    data = json_body()
    plan = _baseline_plan_for_create(project, data)
    signature_auth = _api_signature_auth(
        project, "baseline_creation", object_type="project", object_id=project.id)
    try:
        row = create_baseline(
            current_api_user(), project, str(data.get("kind") or ""),
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""), plan=plan)
        _sign_api_baseline_creation(current_api_user(), project, row,
                                    signature_auth)
        record_audit(current_api_user().username, "tm.api.baseline.created",
                     f"{project.code}: {row.kind} {row.name}")
    except BaselineError as exc:
        db.session.rollback()
        raise APIError(exc.status, "validation", str(exc)) from exc
    except TMStorageError as exc:
        db.session.rollback()
        raise APIError(502, "storage", str(exc)) from exc
    return jsonify(baseline_descriptor(row)), 201


@tm_api_bp.get("/baselines/<baseline_id>")
@tm_api_required
def api_baseline_get(baseline_id):
    row = db.session.get(TMBaseline, baseline_id or "")
    if row is None:
        raise APIError(404, "not_found", BASELINE_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    row = _api_baseline_or_404(project, baseline_id)
    return jsonify(baseline_descriptor(row))


@tm_api_bp.delete("/baselines/<baseline_id>")
@tm_api_required
def api_baseline_delete(baseline_id):
    row = db.session.get(TMBaseline, baseline_id or "")
    if row is None:
        raise APIError(404, "not_found", BASELINE_NOT_FOUND_MESSAGE)
    project = project_or_404(row.project_id)
    row = _api_baseline_or_404(project, baseline_id)
    if not can(current_api_user(), project, "baselines.delete"):
        raise APIError(403, "permission",
                       "baseline deletion is administrator-only")
    if object_has_signature("baseline", row.id):
        raise APIError(409, "signed_record_immutable",
                       "signed baselines are immutable evidence and cannot be deleted")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "tm.baseline_deleted",
            data.get("reason") or request.args.get("reason"))
    except AuditReasonRequired as exc:
        raise APIError(400, "validation", str(exc)) from exc
    label = f"{project.code}: {row.kind} {row.name}"
    try:
        delete_baseline(row)
        write_audit_record(
            current_api_user().username, "tm.api.baseline.deleted",
            f"{label}; reason: {reason}",
            actor_user=current_api_user(), object_type="baseline",
            object_id=baseline_id, project_id=project.id, reason=reason,
            changes={"baseline": {"old": label, "new": ""}},
            enforce_reason=True)
        db.session.commit()
    except BaselineError as exc:
        db.session.rollback()
        raise APIError(exc.status, "conflict", str(exc)) from exc
    return jsonify({"deleted": True})


def _api_target_row(project, target):
    if target == TARGET_CURRENT:
        return None
    row = db.session.get(TMBaseline, target or "")
    if row is None or row.project_id != project.id:
        raise APIError(400, "validation", "comparison sides must be valid baselines or current")
    return row


def _api_comparison_plan(project, left_row, right_row):
    baseline_plan_ids = {row.plan_id for row in (left_row, right_row)
                         if row is not None and row.plan_id}
    if len(baseline_plan_ids) > 1:
        raise APIError(400, "validation",
                       "plan baselines from different plans cannot be compared")
    plan_id = (request.args.get("plan_id") or "").strip() or \
        (next(iter(baseline_plan_ids)) if baseline_plan_ids else "")
    plan = db.session.get(TMPlan, plan_id)
    if plan is None or plan.project_id != project.id \
            or not plan_visible_to(current_api_user(), plan):
        raise APIError(400, "validation",
                       "plan_id must name the visible compared plan")
    return plan


def _api_resolve_comparison(project):
    kind = (request.args.get("kind") or BASELINE_KIND_SPECIFICATION).strip()
    if kind not in {BASELINE_KIND_PLAN, BASELINE_KIND_SPECIFICATION}:
        raise APIError(400, "validation", "kind must be plan or specification")
    left_target = (request.args.get("left") or "").strip()
    right_target = (request.args.get("right") or "").strip()
    if not left_target or not right_target:
        raise APIError(400, "validation",
                       "choose both comparison sides")
    if left_target == right_target == TARGET_CURRENT:
        raise APIError(400, "validation",
                       "at least one side must be an immutable baseline")
    if left_target == right_target:
        raise APIError(400, "validation",
                       "choose two different comparison sides")
    left_row = _api_target_row(project, left_target)
    right_row = _api_target_row(project, right_target)
    for row in (left_row, right_row):
        if row is not None and row.kind != kind:
            raise APIError(400, "validation",
                           "comparison sides must have the requested baseline kind")
    plan = _api_comparison_plan(project, left_row, right_row) \
        if kind == BASELINE_KIND_PLAN else None
    try:
        left_name, left_snapshot = snapshot_for_comparison(
            project, kind, left_target, baseline=left_row, plan=plan)
        right_name, right_snapshot = snapshot_for_comparison(
            project, kind, right_target, baseline=right_row, plan=plan)
        comparison = compare_snapshots(kind, left_snapshot, right_snapshot)
    except BaselineError as exc:
        raise APIError(exc.status, "validation", str(exc)) from exc
    return left_name, right_name, comparison


@tm_api_bp.get("/projects/<project_id>/baseline-comparisons")
@tm_api_required
def api_baseline_compare(project_id):
    project = project_or_404(project_id)
    left_name, right_name, comparison = _api_resolve_comparison(project)
    return jsonify({
        "left": left_name,
        "right": right_name,
        "kind": comparison.get("kind"),
        "summary": comparison.get("summary"),
        "rows": comparison.get("rows"),
    })
