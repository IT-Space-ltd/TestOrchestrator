"""Browser routes for Delta2 text templates (TPL-01..05)."""

from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from ..modules import effective_tm_access
from . import tm_bp
from .permissions import can
from .routes import _get_project_or_404
from .template_models import TEMPLATE_TARGET_FIELDS, TMTextTemplate
from .template_svc import (PLACEHOLDER_HELP, TemplateError,
                           can_manage_template,
                           can_use_template, create_template,
                           resolve_placeholders, template_or_error,
                           update_template, validate_target_field,
                           visible_templates_for_project)

TEMPLATE_ADMIN_TEMPLATE = "tm/text_templates.html"


def _scope_query(scope):
    if scope == "global":
        return TMTextTemplate.query.filter_by(scope="global")
    if scope == "personal":
        return TMTextTemplate.query.filter_by(
            scope="personal", user_id=current_user.id)
    raise ValueError("project scope requires a project query")


def _template_rows(scope, project=None):
    if scope == "project":
        query = TMTextTemplate.query.filter_by(
            scope="project", project_id=project.id)
    else:
        query = _scope_query(scope)
    return query.order_by(TMTextTemplate.target_field,
                          TMTextTemplate.name).all()


def _redirect_for_scope(scope, project=None):
    if scope == "global":
        return redirect(url_for("tm.global_text_templates"))
    if scope == "personal":
        return redirect(url_for("tm.personal_text_templates"))
    return redirect(url_for("tm.project_text_templates",
                            project_id=project.id))


def _form_bool(key) -> bool:
    return request.form.get(key) in {"1", "true", "yes", "on"}


def _audit_detail(row):
    owner = row.scope
    if row.scope == "project" and row.project is not None:
        owner = f"project {row.project.code}"
    return (f"{owner}: {row.name} [{row.target_field}]"
            f"{' default' if row.is_default else ''}")


def _template_error(exc):
    db.session.rollback()
    if exc.status_code in {403, 404}:
        abort(exc.status_code)
    flash(exc.message, "error")


def _handle_template_post(scope, project=None):
    action = request.form.get("action") or "create"
    try:
        if action == "create":
            row = create_template(
                current_user, scope, project,
                request.form.get("name"), request.form.get("target_field"),
                request.form.get("content"), _form_bool("is_default"))
            db.session.commit()
            record_audit(current_user.username, "tm.template.created",
                         _audit_detail(row))
            flash(f"Template {row.name} created.", "info")
            return _redirect_for_scope(scope, project)
        row = template_or_error(request.form.get("template_id"))
        if row.scope != scope or (scope == "project" and
                                  row.project_id != project.id):
            raise TemplateError(404, "text template not found")
        if not can_manage_template(current_user, row):
            raise TemplateError(403, "You cannot manage this template.")
        if action == "update":
            before = _audit_detail(row)
            update_template(current_user, row, {
                "name": request.form.get("name"),
                "target_field": request.form.get("target_field"),
                "content": request.form.get("content"),
                "is_default": _form_bool("is_default"),
            })
            db.session.commit()
            record_audit(current_user.username, "tm.template.updated",
                         f"{before} -> {_audit_detail(row)}")
            flash(f"Template {row.name} updated.", "info")
        elif action == "delete":
            detail = _audit_detail(row)
            db.session.delete(row)
            db.session.commit()
            record_audit(current_user.username, "tm.template.deleted", detail)
            flash("Template deleted. Text already inserted from it is unchanged.",
                  "info")
        else:
            abort(400)
    except TemplateError as exc:
        _template_error(exc)
    return _redirect_for_scope(scope, project)


def _template_admin_page(scope, project=None):
    if request.method == "POST":
        return _handle_template_post(scope, project)
    rows = _template_rows(scope, project)
    titles = {
        "global": "Global text templates",
        "project": "Project text templates",
        "personal": "My text templates",
    }
    descriptions = {
        "global": "Global templates are available in every project. Only administrators manage them.",
        "project": "Project templates are available to everyone who can view this project. Test Managers and Test Designers manage them.",
        "personal": "Personal templates are visible only to you and override project and global defaults.",
    }
    return render_template(
        TEMPLATE_ADMIN_TEMPLATE, rows=rows, scope=scope, project=project,
        include_tiptap=True,
        title=titles[scope], scope_description=descriptions[scope],
        target_fields=sorted(TEMPLATE_TARGET_FIELDS.items()),
        placeholder_help=PLACEHOLDER_HELP)


@tm_bp.route("/settings/templates", methods=["GET", "POST"])
@login_required
def global_text_templates():
    """TPL-02 global-scope template administration (Admin only)."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    return _template_admin_page("global")


@tm_bp.route("/templates/personal", methods=["GET", "POST"])
@login_required
def personal_text_templates():
    """TPL-02 personal templates owned by the signed-in user."""
    if not effective_tm_access(current_user):
        abort(403)
    return _template_admin_page("personal")


@tm_bp.route("/projects/<project_id>/templates", methods=["GET", "POST"])
@login_required
def project_text_templates(project_id):
    """TPL-02 project-scope template administration."""
    project = _get_project_or_404(project_id)
    if not can(current_user, project, "templates.project") \
            or project.is_readonly:
        abort(403)
    return _template_admin_page("project", project)


@tm_bp.route("/projects/<project_id>/template-options/<target_field>")
@login_required
def template_options(project_id, target_field):
    """JSON insert-control choices for one editor target field."""
    project = _get_project_or_404(project_id)
    try:
        target_field = validate_target_field(target_field)
    except TemplateError:
        abort(400)
    rows = visible_templates_for_project(current_user, project, target_field)
    return jsonify(items=[{
        "id": row.id, "name": row.name, "scope": row.scope,
        "is_default": row.is_default,
        "target_field": row.target_field,
    } for row in rows])


@tm_bp.route("/projects/<project_id>/templates/<template_id>/insert-text")
@login_required
def template_insert_text(project_id, template_id):
    """Resolve one template for client-side insertion into an editor.

    This is a read-only resolution operation: insertion itself happens in the
    textarea and becomes data only when the enclosing object form is saved.
    """
    project = _get_project_or_404(project_id)
    row = template_or_error(template_id)
    if not can_use_template(current_user, row, project):
        abort(404)
    requested_target = (request.args.get("target_field") or "").strip()
    if requested_target:
        try:
            requested_target = validate_target_field(requested_target)
        except TemplateError:
            abort(400)
        if requested_target != row.target_field:
            abort(400)
    identifier = (request.args.get("identifier") or "").strip()[:64]
    return jsonify(
        template_id=row.id, name=row.name, scope=row.scope,
        target_field=row.target_field,
        content=resolve_placeholders(
            row.content, project, current_user, identifier))
