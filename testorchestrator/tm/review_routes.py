"""Review workflow (spec §7.3.4): controlled status transitions, review
comments, optional approved-only plan addition."""

import json

from flask import abort, flash, redirect, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import (TMMainStatus, TMReviewComment, TMTestCase,
                     tm_set_setting, tm_setting)
from .permissions import can, role_in_project
from .routes import _get_project_or_404

TM_PROJECT_OPTION_SETTINGS_ENDPOINT = "tm.project_option_settings"

# REV-01 default transition rules: which TM roles may perform which
# transition. Administrators may override per-transition role lists in
# the module settings (key review.rules as JSON).
DEFAULT_RULES = {
    "submit": {"from": ["draft", "rework", "future"], "to": "ready_for_review",
               "roles": ["admin", "test_manager", "test_designer"]},
    "start_review": {"from": ["ready_for_review"], "to": "in_review",
                     "roles": ["admin", "test_manager", "test_designer"]},
    "approve": {"from": ["in_review", "ready_for_review"], "to": "approved",
                "roles": ["admin", "test_manager"]},
    "rework": {"from": ["in_review", "ready_for_review"], "to": "rework",
               "roles": ["admin", "test_manager", "test_designer"]},
    "obsolete": {"from": ["approved", "draft", "rework", "future"],
                 "to": "obsolete",
                 "roles": ["admin", "test_manager"]},
    "revive": {"from": ["obsolete"], "to": "draft",
               "roles": ["admin", "test_manager", "test_designer"]},
    "defer": {"from": ["draft", "ready_for_review", "in_review", "rework"],
              "to": "future",
              "roles": ["admin", "test_manager", "test_designer"]},
}

ACTION_LABELS = {
    "submit": "Submit for review", "start_review": "Start review",
    "approve": "Approve", "rework": "Send back to rework",
    "obsolete": "Mark obsolete", "revive": "Revive to draft",
    "defer": "Defer (future)",
}


def rules():
    raw = tm_setting("review.rules", "")
    if raw:
        try:
            custom = json.loads(raw)
            merged = dict(DEFAULT_RULES)
            merged.update(custom)
            return merged
        except (ValueError, TypeError):
            pass
    return DEFAULT_RULES


def allowed_actions(user, project, case):
    """Transitions available to this user for the case's current status."""
    role = role_in_project(user, project.id) or (
        "admin" if getattr(user, "is_admin", False) else None)
    if role is None:
        return []
    out = []
    for action, rule in rules().items():
        if role in rule["roles"] and case.status.value in rule["from"]:
            out.append(action)
    return out


def require_approved_for_plan() -> bool:
    return tm_setting("review.require_approved", "0") == "1"


@tm_bp.route("/projects/<project_id>/cases/<case_id>/transition",
             methods=["POST"])
@login_required
def transition(project_id, case_id):
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    action = request.form.get("action")
    rule = rules().get(action)
    if rule is None:
        abort(400)
    if action not in allowed_actions(current_user, project, case):
        abort(403)
    old = case.status
    case.status = TMMainStatus(rule["to"])
    db.session.commit()
    record_audit(current_user.username, "tm.case.transition",
                 f"{case.identifier}: {old.value} -> {case.status.value}")
    flash(f"{case.identifier}: {ACTION_LABELS[action]} — now "
          f"{case.status.label}.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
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
        db.session.commit()
        record_audit(current_user.username, "tm.case.review_comment_added",
                     f"{case.identifier} v{v.version if v else '?'}")
        flash("Review comment added.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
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
                           all_roles=["admin", "test_manager", "test_designer",
                                      "tester", "viewer"])


def _save_review_settings():
    if request.form.get("require_approved") is not None or \
            request.form.get("form") == "general":
        tm_set_setting(
            "review.require_approved",
            "1" if request.form.get("require_approved") == "1" else "0")
    custom = {}
    for action in DEFAULT_RULES:
        roles = sorted(r for r in request.form.getlist(f"roles_{action}")
                       if r in ("admin", "test_manager", "test_designer",
                                "tester", "viewer"))
        if roles and roles != sorted(DEFAULT_RULES[action]["roles"]):
            custom[action] = dict(DEFAULT_RULES[action])
            custom[action]["roles"] = roles
    tm_set_setting("review.rules", json.dumps(custom) if custom else "")
    db.session.commit()
    record_audit(current_user.username, "tm.settings.review", "updated")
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
        result_precedence=tm_setting("execution.result_precedence", "latest"))


def _save_project_option_settings():
    form_response = _apply_project_option_form()
    if form_response is not None:
        return form_response
    db.session.commit()
    record_audit(current_user.username, "tm.settings.project_options",
                 "updated")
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
    tm_set_setting("execution.result_precedence", precedence)
    return None
