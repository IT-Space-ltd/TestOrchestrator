"""Browser routes for Delta2 test-case relations (REL-01..04/10)."""

from flask import abort, flash, redirect, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import TMTestCase, TMTestCaseRelation
from .permissions import can
from .relation_svc import RelationError, create_relation, relation_type_value
from .routes import _get_project_or_404

TM_CASE_DETAIL_ENDPOINT = "tm.case_detail"
RELATIONS_PERMISSION = "relations.manage"


def _case_or_404(project, case_id):
    case = db.session.get(TMTestCase, case_id or "")
    if case is None or case.project_id != project.id:
        abort(404)
    return case


def _relation_edit_allowed(project):
    return can(current_user, project, RELATIONS_PERMISSION) \
        and not project.is_readonly


@tm_bp.route("/projects/<project_id>/cases/<case_id>/relations",
             methods=["POST"])
@login_required
def case_relation_new(project_id, case_id):
    project = _get_project_or_404(project_id)
    case = _case_or_404(project, case_id)
    if not _relation_edit_allowed(project):
        abort(403)
    other = _case_or_404(project, request.form.get("related_case_id"))
    try:
        relation_type = relation_type_value(request.form.get("relation_type"))
        create_relation(project, case, other, relation_type,
                        current_user.username)
        db.session.commit()
    except RelationError as exc:
        db.session.rollback()
        flash(exc.message, "error")
        return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                                project_id=project.id, case_id=case.id))
    record_audit(current_user.username, "tm.case_relation.created",
                 f"{case.identifier} {relation_type.value} {other.identifier}")
    flash(f"Relation added: {case.identifier} "
          f"{relation_type.forward_label} {other.identifier}.", "info")
    return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                            project_id=project.id, case_id=case.id,
                            _anchor="relations"))


@tm_bp.route(
    "/projects/<project_id>/cases/<case_id>/relations/<relation_id>/delete",
    methods=["POST"])
@login_required
def case_relation_delete(project_id, case_id, relation_id):
    project = _get_project_or_404(project_id)
    case = _case_or_404(project, case_id)
    if not _relation_edit_allowed(project):
        abort(403)
    row = db.session.get(TMTestCaseRelation, relation_id or "")
    if row is None or row.project_id != project.id or \
            case.id not in {row.case_id, row.related_case_id}:
        abort(404)
    source = row.case.identifier if row.case else row.case_id[:8]
    target = row.related_case.identifier if row.related_case else row.related_case_id[:8]
    detail = f"{source} {row.relation_type.value} {target}"
    db.session.delete(row)
    db.session.commit()
    record_audit(current_user.username, "tm.case_relation.deleted", detail)
    flash("Test case relation removed.", "info")
    return redirect(url_for(TM_CASE_DETAIL_ENDPOINT,
                            project_id=project.id, case_id=case.id,
                            _anchor="relations"))
