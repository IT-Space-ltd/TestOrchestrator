"""Browser preview-confirm flow for VER-22 plan version adoption."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import TMSuite
from .permissions import can_in_plan
from .plan_routes import TM_PLAN_DETAIL_ENDPOINT, _get_plan_or_404
from .routes import _get_project_or_404
from .signatures import object_has_signature
from .version_adoption import (adoption_audit_detail, adoption_candidates,
                               apply_adoption, persist_adoption_run,
                               select_adoption_candidates)

ADOPT_PERMISSION = "plans.adopt_versions"
ENTRY_IDS_FIELD = "entry_ids"


def _adoption_editable(project, plan) -> bool:
    return can_in_plan(current_user, project, plan, ADOPT_PERMISSION) \
        and not project.is_readonly and not plan.is_readonly


def _scope_from_values(values):
    entry_ids = list(values.getlist(ENTRY_IDS_FIELD))
    if values.get("entry_id"):
        entry_ids.append(values.get("entry_id"))
    return {
        "scope": (values.get("scope") or "all").strip(),
        "entry_ids": entry_ids,
        "suite_id": (values.get("suite_id") or "").strip(),
    }


def _selection_or_redirect(plan, project, scope):
    try:
        return select_adoption_candidates(plan, project, **scope)
    except ValueError:
        flash("Choose one entry, a selection, a suite or all outdated entries.",
              "error")
        return None


def _confirm_adoption(project, plan):
    """Apply the reviewed adoption scope after POST confirmation."""
    if request.form.get("action") != "confirm":
        abort(400)
    scope = _scope_from_values(request.form)
    if not request.form.get("scope") and scope["entry_ids"]:
        # Preview confirmations carry the exact reviewed entry ids as
        # hidden fields rather than a mutable scope. Direct posts may
        # alternatively name an explicit scope (entry/selection/suite/all).
        scope["scope"] = "selection"
    try:
        candidates = select_adoption_candidates(plan, project, **scope)
    except ValueError:
        abort(400)
    if object_has_signature("plan", plan.id):
        flash("This test plan has electronic signatures. Its pinned "
              "content is immutable; copy it before adopting newer "
              "versions.", "error")
        return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT,
                                project_id=project.id, plan_id=plan.id))
    changes = apply_adoption(candidates)
    if not changes:
        flash("No outdated entries remained eligible for adoption.",
              "error")
        db.session.rollback()
        return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT,
                                project_id=project.id, plan_id=plan.id))
    run = persist_adoption_run(
        plan, project, changes, current_user.username, "browser")
    audit_detail = adoption_audit_detail(plan, changes, run)
    record_audit(current_user.username, "tm.plan.version_adoption",
                 audit_detail)
    flash(f"Adopted newer versions for {len(changes)} plan entries; "
          "assignments and recorded results were kept.", "info")
    return redirect(url_for(TM_PLAN_DETAIL_ENDPOINT,
                            project_id=project.id, plan_id=plan.id))


@tm_bp.route("/projects/<project_id>/plans/<plan_id>/adopt-versions",
             methods=["GET", "POST"])
@login_required
def plan_adopt_versions(project_id, plan_id):
    """VER-22: mandatory preview before confirmed adoption.

    GET renders either the scope picker or a read-only preview. Only POSTed
    confirmation mutates pins, in one transaction and one audit operation.
    """
    project = _get_project_or_404(project_id)
    plan = _get_plan_or_404(project, plan_id)
    if not _adoption_editable(project, plan):
        abort(403)

    if request.method == "POST":
        return _confirm_adoption(project, plan)

    scope = _scope_from_values(request.args)
    if request.args.get("preview") == "1":
        candidates = _selection_or_redirect(plan, project, scope)
        if candidates is None:
            return redirect(url_for("tm.plan_adopt_versions",
                                    project_id=project.id, plan_id=plan.id))
        return render_template(
            "tm/adopt_versions.html", project=project, plan=plan,
            mode="preview", candidates=candidates, scope=scope)

    candidates = adoption_candidates(plan, project)
    suites = TMSuite.query.filter_by(project_id=project.id).order_by(
        TMSuite.order, TMSuite.name).all()
    return render_template(
        "tm/adopt_versions.html", project=project, plan=plan,
        mode="select", candidates=candidates, suites=suites, scope=scope)
