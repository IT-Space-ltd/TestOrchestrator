"""Custom fields (spec §7.6): admin definitions, project enablement,
typed values on cases (and later objects)."""

import json

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import (CF_OBJECTS, CF_TYPES, TMCustomField,
                     TMCustomFieldProject, TMCustomFieldValue)
from .routes import _get_project_or_404


def fields_for(project_id, object_type):
    """Enabled, non-retired fields for an object type in a project,
    ordered for display."""
    rows = []
    for link in TMCustomFieldProject.query.filter_by(
            project_id=project_id).all():
        f = db.session.get(TMCustomField, link.field_id)
        if f is not None and not f.retired \
                and object_type in f.applies_to.split(","):
            rows.append(f)
    rows.sort(key=lambda f: (f.position, f.label))
    return rows


def values_for(object_type, object_id):
    return {v.field_id: v.value for v in
            TMCustomFieldValue.query.filter_by(
                object_type=object_type, object_id=object_id).all()}


def save_values(object_type, object_id, fields, form):
    """Persist submitted values with light type validation; returns an
    error string or None."""
    for f in fields:
        raw = (form.get(f"cf_{f.id}") or "").strip()
        if f.required and not raw and f.type != "checkbox":
            return f"{f.label} is required."
        if raw:
            if f.type == "number":
                try:
                    int(raw)
                except ValueError:
                    return f"{f.label} must be a whole number."
            elif f.type == "decimal":
                try:
                    float(raw)
                except ValueError:
                    return f"{f.label} must be a number."
        if f.type == "checkbox":
            raw = "1" if form.get(f"cf_{f.id}") == "1" else ""
        row = TMCustomFieldValue.query.filter_by(
            field_id=f.id, object_type=object_type,
            object_id=object_id).first()
        if row is None:
            if raw or f.type == "checkbox":
                db.session.add(TMCustomFieldValue(
                    field_id=f.id, object_type=object_type,
                    object_id=object_id, value=raw))
        elif raw or f.type == "checkbox":
            row.value = raw
        else:
            db.session.delete(row)
    return None


@tm_bp.route("/settings/custom-fields", methods=["GET", "POST"])
@login_required
def cf_admin():
    """CF-01/02/03/05: system-level field administration."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        action = request.form.get("action")
        fid = request.form.get("field_id")
        field = db.session.get(TMCustomField, fid) if fid else None
        if action == "create":
            name = (request.form.get("name") or "").strip()
            ftype = request.form.get("type") or "text"
            applies = sorted(set(request.form.getlist("applies_to"))
                             & set(CF_OBJECTS)) or ["case"]
            if not name or ftype not in CF_TYPES:
                flash("Name and a valid type are required.", "error")
            elif TMCustomField.query.filter_by(name=name).first():
                flash("A field with this name already exists.", "error")
            else:
                db.session.add(TMCustomField(
                    name=name[:64],
                    label=(request.form.get("label") or name).strip()[:128],
                    type=ftype, applies_to=",".join(applies),
                    required=request.form.get("required") == "1",
                    position=int(request.form.get("position") or 0),
                    default_value=(request.form.get("default_value") or "")
                    [:512],
                    options=(request.form.get("options") or "").strip()))
                db.session.commit()
                record_audit(current_user.username, "tm.cf.created", name)
                flash(f"Field {name} created.", "info")
        elif action == "edit" and field is not None:
            new_type = request.form.get("type") or field.type
            if new_type != field.type and TMCustomFieldValue.query \
                    .filter_by(field_id=field.id).count():
                # CF-05: type change blocked once values exist
                flash("Type cannot change once values exist — retire this "
                      "field and create a new one.", "error")
                return redirect(url_for("tm.cf_admin"))
            field.label = (request.form.get("label") or field.label)[:128]
            field.type = new_type if new_type in CF_TYPES else field.type
            field.applies_to = ",".join(sorted(
                set(request.form.getlist("applies_to"))
                & set(CF_OBJECTS))) or field.applies_to
            field.required = request.form.get("required") == "1"
            field.position = int(request.form.get("position") or 0)
            field.default_value = (request.form.get("default_value") or
                                   "")[:512]
            field.options = (request.form.get("options") or "").strip()
            db.session.commit()
            flash("Field updated.", "info")
        elif action == "retire" and field is not None:
            field.retired = True
            db.session.commit()
            record_audit(current_user.username, "tm.cf.retired", field.name)
            flash(f"Field {field.name} retired — values stay visible in "
                  "history.", "info")
        return redirect(url_for("tm.cf_admin"))
    rows = [{"field": f, "uses": TMCustomFieldValue.query.filter_by(
        field_id=f.id).count(),
             "projects": TMCustomFieldProject.query.filter_by(
                 field_id=f.id).count()}
            for f in TMCustomField.query.order_by(
                TMCustomField.position, TMCustomField.name).all()]
    return render_template("tm/cf_admin.html", rows=rows,
                           cf_types=CF_TYPES, cf_objects=CF_OBJECTS)


@tm_bp.route("/projects/<project_id>/settings/custom-fields",
             methods=["GET", "POST"])
@login_required
def cf_project(project_id):
    """CF-04: which fields are enabled in this project."""
    project = _get_project_or_404(project_id)
    from .permissions import can
    if not can(current_user, project, "project.edit") \
            or project.is_readonly:
        abort(403)
    if request.method == "POST":
        want = set(request.form.getlist("field_ids"))
        valid = {f.id for f in
                 TMCustomField.query.filter_by(retired=False)}
        for row in TMCustomFieldProject.query.filter_by(
                project_id=project.id).all():
            if row.field_id not in want:
                db.session.delete(row)
        have = {r.field_id for r in TMCustomFieldProject.query.filter_by(
            project_id=project.id).all()}
        for fid in (want & valid) - have:
            db.session.add(TMCustomFieldProject(field_id=fid,
                                                project_id=project.id))
        db.session.commit()
        record_audit(current_user.username, "tm.cf.project",
                     f"{project.code}: {len(want & valid)} fields")
        flash("Project custom fields updated.", "info")
        return redirect(url_for("tm.cf_project", project_id=project.id))
    fields = TMCustomField.query.filter_by(retired=False).order_by(
        TMCustomField.position, TMCustomField.name).all()
    enabled = {r.field_id for r in
               TMCustomFieldProject.query.filter_by(project_id=project.id)}
    return render_template("tm/cf_project.html", project=project,
                           fields=fields, enabled=enabled)


def parse_options(field):
    try:
        return json.loads(field.options) if field.options else []
    except (ValueError, TypeError):
        return [o.strip() for o in field.options.splitlines() if o.strip()]


@tm_bp.route("/projects/<project_id>/cases/<case_id>/custom-fields",
             methods=["POST"])
@login_required
def cf_case_save(project_id, case_id):
    """Save custom field values for a case (CF-03 case object)."""
    from .models import TMTestCase
    from .permissions import can as _can
    project = _get_project_or_404(project_id)
    case = db.session.get(TMTestCase, case_id)
    if case is None or case.project_id != project.id:
        abort(404)
    if not _can(current_user, project, "spec.edit") or project.is_readonly:
        abort(403)
    fields = fields_for(project.id, "case")
    error = save_values("case", case.id, fields, request.form)
    if error:
        flash(error, "error")
    else:
        db.session.commit()
        flash("Custom fields saved.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
                            case_id=case.id))
