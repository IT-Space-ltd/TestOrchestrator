"""Browser routes for scoped audit review, coverage and record history."""

from __future__ import annotations

from flask import (abort, current_app, flash, redirect, render_template,
                   request, url_for)
from flask_login import current_user, login_required

from ..audit_review import (CRITICAL_EVENT_GROUPS, EVENT_CATEGORIES,
                            REVIEW_COMPLETED, REVIEW_OPEN, REVIEW_RESULT_LABELS,
                            REVIEW_RESULTS, AuditException, AuditReview,
                            AuditReviewError, build_unreviewed_count,
                            complete_review, coverage_summary, create_review,
                            flag_exception, oldest_unreviewed, parse_datetime,
                            plan_unreviewed_count, record_history_query,
                            resolve_exception, review_scope_query,
                            review_settings, save_review_settings,
                            unreviewed_count)
from ..extensions import db
from ..models import AuditEvent
from . import tm_bp
from .models import TMBuild, TMPlan, TMProject, TMProjectMember
from .permissions import audit_governance_capable, can_view_project
from .routes import _get_project_or_404
from .signatures import (SignatureAuthenticationError, prepare_signature,
                         signature_comment)

AUDIT_REVIEW_DETAIL_ENDPOINT = "tm.audit_review_detail"


def _require_audit_reviewer():
    if not audit_governance_capable(current_user, "audit.review"):
        abort(403)


def _require_exception_resolver():
    if not audit_governance_capable(current_user, "audit.exceptions.resolve"):
        abort(403)


def _require_integrity_runner():
    if not audit_governance_capable(current_user, "audit.integrity.run"):
        abort(403)


def _review_or_404(review_id):
    row = db.session.get(AuditReview, review_id or "")
    if row is None:
        abort(404)
    return row


def _exception_or_404(exception_id):
    row = db.session.get(AuditException, exception_id or "")
    if row is None:
        abort(404)
    return row


def _scope_choices():
    if getattr(current_user, "is_admin", False):
        projects = TMProject.query.order_by(TMProject.code).all()
    else:
        projects = TMProject.query.join(
            TMProjectMember, TMProjectMember.project_id == TMProject.id).filter(
            TMProjectMember.user_id == current_user.id).order_by(TMProject.code).all()
    project_ids = [project.id for project in projects]
    plans = TMPlan.query.filter(TMPlan.project_id.in_(project_ids)).order_by(
        TMPlan.identifier).all() if project_ids else []
    plan_ids = [plan.id for plan in plans]
    builds = TMBuild.query.filter(TMBuild.plan_id.in_(plan_ids)).order_by(
        TMBuild.created_at.desc()).all() if plan_ids else []
    return projects, plans, builds


def _parse_scope_form(form):
    try:
        start = parse_datetime(form.get("scope_start"), "scope start")
        end = parse_datetime(form.get("scope_end"), "scope end", end=True)
    except AuditReviewError:
        raise
    critical_filters = form.getlist("critical_filters")
    return {
        "scope_start": start,
        "scope_end": end,
        "project_id": (form.get("project_id") or "").strip(),
        "plan_id": (form.get("plan_id") or "").strip(),
        "build_id": (form.get("build_id") or "").strip(),
        "event_category": (form.get("event_category") or "").strip(),
        "critical_only": form.get("critical_only") == "1",
        "critical_filters": critical_filters,
        "comment": form.get("comment") or "",
    }


def _signature_auth_or_redirect(action, object_type, object_id, redirect_endpoint,
                                **redirect_values):
    try:
        return prepare_signature(
            current_user, None, action, values=request.form,
            object_type=object_type, object_id=object_id), None
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return None, redirect(url_for(redirect_endpoint, **redirect_values))


@tm_bp.route("/audit-reviews")
@login_required
def audit_reviews():
    _require_audit_reviewer()
    page = max(1, request.args.get("page", 1, type=int) or 1)
    query = AuditReview.query.order_by(AuditReview.created_at.desc(),
                                       AuditReview.id.desc())
    status = (request.args.get("status") or "").strip()
    if status in {REVIEW_OPEN, REVIEW_COMPLETED}:
        query = query.filter_by(status=status)
    pagination = query.paginate(page=page, per_page=50, error_out=False)
    from ..audit_integrity import integrity_display_status
    from ..op_log_integrity import operational_integrity_display_status
    return render_template(
        "tm/audit_reviews.html", reviews=pagination.items,
        pagination=pagination, status=status,
        integrity=integrity_display_status(),
        operational_integrity=operational_integrity_display_status(),
        result_labels=REVIEW_RESULT_LABELS)


@tm_bp.route("/audit-reviews/integrity/verify", methods=["POST"])
@login_required
def audit_review_integrity_verify():
    """Start the audit-chain verification available to authorised reviewers."""
    _require_integrity_runner()
    from ..audit_integrity import start_integrity_verification
    _run_id, started = start_integrity_verification(
        current_app._get_current_object(), trigger_source="manual",
        actor_user_id=current_user.id, actor_key=current_user.username)
    flash("Audit integrity verification started in the background." if started
          else "An audit integrity verification is already running.", "info")
    return redirect(url_for("tm.audit_reviews"))


@tm_bp.route("/audit-reviews/operational-integrity/verify", methods=["POST"])
@login_required
def audit_review_operational_integrity_verify():
    """Start the operational-chain verification available to authorised reviewers."""
    _require_integrity_runner()
    from ..op_log_integrity import start_operational_integrity_verification
    _run_id, started = start_operational_integrity_verification(
        current_app._get_current_object(), trigger_source="manual",
        actor_user_id=current_user.id, actor_key=current_user.username)
    flash("Operational-log integrity verification started in the background."
          if started else
          "An operational-log integrity verification is already running.", "info")
    return redirect(url_for("tm.audit_reviews"))


@tm_bp.route("/audit-reviews/new", methods=["GET", "POST"])
@login_required
def audit_review_new():
    _require_audit_reviewer()
    projects, plans, builds = _scope_choices()
    if request.method == "POST":
        try:
            values = _parse_scope_form(request.form)
            review = create_review(current_user, **values)
            db.session.commit()
            flash("Audit review created. Review the listed entries, flag exceptions, then complete it with a signature.", "info")
            return redirect(url_for(AUDIT_REVIEW_DETAIL_ENDPOINT, review_id=review.id))
        except AuditReviewError as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return render_template(
        "tm/audit_review_new.html", projects=projects, plans=plans,
        builds=builds, categories=EVENT_CATEGORIES,
        critical_groups=CRITICAL_EVENT_GROUPS, settings=review_settings())


@tm_bp.route("/audit-reviews/<review_id>")
@login_required
def audit_review_detail(review_id):
    _require_audit_reviewer()
    review = _review_or_404(review_id)
    page = max(1, request.args.get("page", 1, type=int) or 1)
    critical_only = request.args.get("critical") == "1"
    query = review_scope_query(review)
    if critical_only and not review.critical_only:
        import json
        try:
            filters = json.loads(review.critical_filters or "[]")
        except ValueError:
            filters = []
        from ..audit_review import critical_predicate
        query = query.filter(critical_predicate(filters))
    pagination = query.order_by(AuditEvent.occurred_at, AuditEvent.id).paginate(
        page=page, per_page=100, error_out=False)
    exceptions = AuditException.query.filter_by(review_id=review.id).order_by(
        AuditException.flagged_at, AuditException.id).all()
    exception_event_ids = {row.audit_event_id for row in exceptions}
    return render_template(
        "tm/audit_review_detail.html", review=review, pagination=pagination,
        entries=pagination.items, exceptions=exceptions,
        exception_event_ids=exception_event_ids,
        result_labels=REVIEW_RESULT_LABELS, results=REVIEW_RESULTS,
        critical_only=critical_only, project=None,
        review_open=review.status == REVIEW_OPEN)


@tm_bp.route("/audit-reviews/<review_id>/exceptions", methods=["POST"])
@login_required
def audit_review_exception_flag(review_id):
    _require_audit_reviewer()
    review = _review_or_404(review_id)
    try:
        flag_exception(
            current_user, review, request.form.get("audit_event_id", type=int),
            comment=request.form.get("comment") or "",
            owner_username=request.form.get("owner_username") or "")
        db.session.commit()
        flash("Exception flagged.", "info")
    except (AuditReviewError, TypeError, ValueError) as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for(AUDIT_REVIEW_DETAIL_ENDPOINT, review_id=review.id,
                            page=request.form.get("page") or 1))


@tm_bp.route("/audit-reviews/<review_id>/complete", methods=["POST"])
@login_required
def audit_review_complete(review_id):
    _require_audit_reviewer()
    review = _review_or_404(review_id)
    auth, response = _signature_auth_or_redirect(
        "audit_review_completion", "audit_review", review.id,
        AUDIT_REVIEW_DETAIL_ENDPOINT, review_id=review.id)
    if response is not None:
        return response
    try:
        complete_review(
            current_user, review, result=request.form.get("result") or "",
            auth=auth, comment=signature_comment(request.form))
        db.session.commit()
        flash("Audit review completed and signed.", "info")
    except AuditReviewError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for(AUDIT_REVIEW_DETAIL_ENDPOINT, review_id=review.id))


@tm_bp.route("/audit-exceptions")
@login_required
def audit_exceptions():
    _require_exception_resolver()
    query = AuditException.query.order_by(
        AuditException.status, AuditException.flagged_at.desc())
    status = (request.args.get("status") or "").strip()
    if status in {"open", "resolved"}:
        query = query.filter_by(status=status)
    page = max(1, request.args.get("page", 1, type=int) or 1)
    pagination = query.paginate(page=page, per_page=100, error_out=False)
    return render_template(
        "tm/audit_exceptions.html", exceptions=pagination.items,
        pagination=pagination, status=status, project=None)


@tm_bp.route("/audit-exceptions/<exception_id>/resolve", methods=["POST"])
@login_required
def audit_exception_resolve(exception_id):
    _require_exception_resolver()
    exception = _exception_or_404(exception_id)
    auth, response = _signature_auth_or_redirect(
        "audit_exception_resolution", "audit_exception", exception.id,
        "tm.audit_exceptions")
    if response is not None:
        return response
    try:
        resolve_exception(
            current_user, exception,
            resolution_comment=request.form.get("resolution_comment") or "",
            auth=auth, signature_comment=signature_comment(request.form))
        db.session.commit()
        flash("Exception resolved and signed.", "info")
    except AuditReviewError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for("tm.audit_exceptions"))


@tm_bp.route("/audit-reviews/coverage")
@login_required
def audit_review_coverage():
    _require_audit_reviewer()
    return render_template(
        "tm/audit_review_coverage.html", coverage=coverage_summary(),
        oldest=oldest_unreviewed())


@tm_bp.route("/settings/audit-review", methods=["GET", "POST"])
@login_required
def audit_review_settings():
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        try:
            save_review_settings(
                procedure_reference=request.form.get("procedure_reference") or "",
                alarm_age_days=request.form.get("alarm_age_days"),
                critical_filters=request.form.getlist("critical_filters"),
                actor=current_user, reason=request.form.get("reason") or "")
            db.session.commit()
            flash("Audit review settings saved.", "info")
            return redirect(url_for("tm.audit_review_settings"))
        except AuditReviewError as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return render_template(
        "tm/audit_review_settings.html", settings=review_settings(),
        critical_groups=CRITICAL_EVENT_GROUPS)


@tm_bp.route("/projects/<project_id>/history/<object_type>/<object_id>")
@login_required
def record_history(project_id, object_type, object_id):
    project = _get_project_or_404(project_id)
    filters = {key: request.args.get(key, "") for key in
               ("actor", "event_code", "outcome", "source", "request_id",
                "from", "to", "order")}
    try:
        target, query = record_history_query(project, object_type, object_id,
                                             filters)
    except AuditReviewError as exc:
        flash(str(exc), "error")
        return redirect(url_for("tm.project_detail", project_id=project.id))
    if target is None:
        abort(404)
    page = max(1, request.args.get("page", 1, type=int) or 1)
    pagination = query.paginate(page=page, per_page=100, error_out=False)
    return render_template(
        "tm/record_history.html", project=project, target=target,
        entries=pagination.items, pagination=pagination, filters=filters)


def plan_audit_badge_context(plan):
    """Small context helper used by plan detail."""
    return {"count": plan_unreviewed_count(plan)}


def build_audit_badge_context(build):
    return {"count": build_unreviewed_count(build)}
