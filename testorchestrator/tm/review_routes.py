"""Review workflow (spec §7.3.4): controlled status transitions, review
comments, optional approved-only plan addition."""

import json

from flask import abort, flash, redirect, request, url_for
from flask_login import current_user, login_required

from ..audit_foundation import AuditReasonRequired
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import (TMReviewComment, TMTestCase,
                     tm_set_setting, tm_setting)
from .permissions import can, role_in_project
from .routes import _get_project_or_404
from .signatures import SignatureAuthenticationError

TM_PROJECT_OPTION_SETTINGS_ENDPOINT = "tm.project_option_settings"
TM_CASE_DETAIL_ENDPOINT = "tm.case_detail"
EXECUTION_RESULT_PRECEDENCE_SETTING = "execution.result_precedence"

# WFL-01 transition rules live in workflow.py so browser, bulk and API
# paths share exactly the same graph. Delta-1 role customization may narrow
# those actors but never widen them.
from .workflow import (ACTION_LABELS, DEFAULT_RULES, WorkflowError,
                       allowed_actions, perform_case_transition,
                       review_required, transition_rules)


def rules():
    return transition_rules()


def require_approved_for_plan() -> bool:
    return review_required()


@tm_bp.route("/projects/<project_id>/cases/<case_id>/transition",
             methods=["POST"])
@login_required
def transition(project_id, case_id):
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    action = request.form.get("action")
    try:
        outcome = perform_case_transition(
            current_user, project, case, action,
            request.form.get("comment") or "",
            reason=request.form.get("reason"))
    except SignatureAuthenticationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                case_id=case.id))
    except WorkflowError as exc:
        abort(exc.status_code)
    except AuditReasonRequired as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                                case_id=case.id))
    flash(f"{case.identifier}: {ACTION_LABELS[action]} — now "
          f"{outcome.new_status.label}.", "info")
    return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                            case_id=case.id))


@tm_bp.route("/projects/<project_id>/cases/<case_id>/review-comment",
             methods=["POST"])
@login_required
def review_comment(project_id, case_id):
    """REV-02: reviewers comment on the current version."""
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    role = role_in_project(current_user, project.id)
    if role not in ("admin", "test_manager", "test_designer"):
        abort(403)
    text = (request.form.get("text") or "").strip()
    if not text:
        flash("Comment text is required.", "error")
    else:
        v = case.version_row()
        db.session.add(TMReviewComment(
            case_id=case.id, version_id=v.id if v else "",
            author=current_user.username, text=text[:4000]))
        record_audit(current_user.username, "tm.case.review_comment_added",
                     f"{case.identifier} v{v.version if v else '?'}")
        flash("Review comment added.", "info")
    return redirect(url_for(TM_CASE_DETAIL_ENDPOINT, project_id=project.id,
                            case_id=case.id))


@tm_bp.route("/settings/review", methods=["GET", "POST"])
@login_required
def review_settings():
    """REV-01/03: administrator-editable transition roles and the
    approved-only plan setting."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        return _save_review_settings()
    from flask import render_template
    current = rules()
    return render_template("tm/review_settings.html", rules=current,
                           labels=ACTION_LABELS,
                           require_approved=require_approved_for_plan(),
                           all_roles=["admin", "test_manager", "test_designer"])


def _save_review_settings():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for("tm.review_settings"))
    before = {
        "require_approved": tm_setting("review.require_approved", ""),
        "rules": tm_setting("review.rules", ""),
    }
    if request.form.get("require_approved") is not None or \
            request.form.get("form") == "general":
        tm_set_setting(
            "review.require_approved",
            "1" if request.form.get("require_approved") == "1" else "0")
    custom = {}
    for action in DEFAULT_RULES:
        roles = sorted(r for r in request.form.getlist(f"roles_{action}")
                       if r in DEFAULT_RULES[action]["roles"])
        if roles and roles != sorted(DEFAULT_RULES[action]["roles"]):
            custom[action] = dict(DEFAULT_RULES[action])
            custom[action]["roles"] = roles
    rules_value = json.dumps(custom) if custom else ""
    tm_set_setting("review.rules", rules_value)
    approved_value = "1" if request.form.get("require_approved") == "1" else "0"
    write_audit_record(
        current_user.username, "tm.settings.review", "updated",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="settings",
        object_id="tm.review", reason=reason,
        changes={
            "require_approved": {"old": before["require_approved"],
                                 "new": approved_value},
            "rules": {"old": before["rules"], "new": rules_value},
        }, enforce_reason=True)
    db.session.commit()
    flash("Review workflow settings saved.", "info")
    return redirect(url_for("tm.review_settings"))


@tm_bp.route("/settings/project-options", methods=["GET", "POST"])
@login_required
def project_option_settings():
    """OPT-02 + PRI-02: administrator defaults for new projects and the
    priority class limits."""
    from flask import render_template
    from .models import (PROJECT_OPTIONS, option_defaults,
                         priority_class_limits)
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        return _save_project_option_settings()
    high_min, medium_min = priority_class_limits()
    return render_template(
        "tm/project_option_settings.html",
        options=[(k, label) for k, label in PROJECT_OPTIONS],
        defaults=option_defaults(), high_min=high_min,
        medium_min=medium_min,
        result_precedence=tm_setting(EXECUTION_RESULT_PRECEDENCE_SETTING, "latest"))


def _save_project_option_settings():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_PROJECT_OPTION_SETTINGS_ENDPOINT))
    keys = ("project.option_defaults", "priority.class_limits",
            EXECUTION_RESULT_PRECEDENCE_SETTING)
    before = {key: tm_setting(key, "") for key in keys}
    form_response = _apply_project_option_form()
    if form_response is not None:
        return form_response
    db.session.flush()
    changes = {
        key: {"old": before[key], "new": tm_setting(key, "")}
        for key in keys
        if tm_setting(key, "") != before[key]
    }
    write_audit_record(
        current_user.username, "tm.settings.project_options", "updated",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="settings",
        object_id="tm.project_options", reason=reason, changes=changes,
        enforce_reason=True)
    db.session.commit()
    flash("Settings saved.", "info")
    return redirect(url_for(TM_PROJECT_OPTION_SETTINGS_ENDPOINT))


def _apply_project_option_form():
    from .models import PROJECT_OPTIONS
    if request.form.get("form") == "defaults":
        import json as _json
        vals = {}
        for key, _label in PROJECT_OPTIONS:
            posted = request.form.getlist(f"opt_{key}")
            vals[key] = (posted[-1] == "1") if posted else False
        tm_set_setting("project.option_defaults", _json.dumps(vals))
    elif request.form.get("form") == "limits":
        response = _apply_priority_class_limits()
        if response is not None:
            return response
    elif request.form.get("form") == "execution":
        response = _apply_result_precedence()
        if response is not None:
            return response
    return None


def _apply_priority_class_limits():
    import json as _json
    try:
        high_min = int(request.form.get("high_min") or 6)
        medium_min = int(request.form.get("medium_min") or 3)
        if not (2 <= medium_min < high_min <= 9):
            raise ValueError
    except ValueError:
        flash("Class limits must satisfy 2 ≤ medium < high ≤ 9.",
              "error")
        return redirect(url_for(TM_PROJECT_OPTION_SETTINGS_ENDPOINT))
    tm_set_setting("priority.class_limits", _json.dumps(
        {"high_min": high_min, "medium_min": medium_min}))
    return None


def _apply_result_precedence():
    precedence = (request.form.get("result_precedence") or "").strip()
    if precedence not in {"latest", "manual", "automated", "worst"}:
        flash("Choose a valid result precedence rule.", "error")
        return redirect(url_for(TM_PROJECT_OPTION_SETTINGS_ENDPOINT))
    tm_set_setting(EXECUTION_RESULT_PRECEDENCE_SETTING, precedence)
    return None
