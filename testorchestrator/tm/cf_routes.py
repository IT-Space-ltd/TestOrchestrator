"""Custom fields (spec §7.6): admin definitions, project enablement,
typed values on cases (and later objects)."""

import json
import re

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


def custom_field_value_matches(field, actual, wanted):
    """CF-07 exact-value predicate, with multiselect values compared as
    discrete comma-separated items rather than fragile substrings."""
    if wanted is None or wanted == "":
        return True
    actual = actual or ""
    if field is not None and field.type == "multiselect":
        return wanted in [part.strip() for part in actual.split(",")]
    return actual == wanted


def case_custom_value_map(case_ids, field_ids=None):
    """Bulk-load custom field values for cases as
    ``{case_id: {field_id: value}}`` without per-case queries."""
    case_ids = list(dict.fromkeys(case_ids))
    if not case_ids:
        return {}
    query = TMCustomFieldValue.query.filter(
        TMCustomFieldValue.object_type == "case",
        TMCustomFieldValue.object_id.in_(case_ids))
    if field_ids is not None:
        field_ids = list(dict.fromkeys(field_ids))
        if not field_ids:
            return {}
        query = query.filter(TMCustomFieldValue.field_id.in_(field_ids))
    out = {}
    for row in query.all():
        out.setdefault(row.object_id, {})[row.field_id] = row.value
    return out


def filter_cases_by_custom_field(cases, project, field_id, wanted):
    """CF-07: filter case rows by a custom field value.

    ``wanted`` activates the criterion. Choosing no field means any enabled
    case field may match; choosing one constrains the match to that field.
    Hidden/disabled feature data is never used as a filtering oracle: when
    the project option is off or the selected field is not enabled, no case
    matches an active custom-field criterion.
    """
    cases = list(cases)
    wanted = (wanted or "").strip()
    if not wanted:
        return cases
    if not getattr(project, "opt_custom_fields", False):
        return []
    fields = fields_for(project.id, "case")
    if field_id:
        fields = [field for field in fields if field.id == field_id]
    if not fields:
        return []
    value_map = case_custom_value_map(
        [case.id for case in cases], [field.id for field in fields])
    out = []
    for case in cases:
        values = value_map.get(case.id, {})
        if any(custom_field_value_matches(
                field, values.get(field.id, field.default_value or ""),
                wanted)
               for field in fields):
            out.append(case)
    return out


def _validate_textual_value(f, raw):
    """Validate length/pattern constraints shared by text-like types."""
    # CF-02: single-line text capped at 255; text area (multiline) at
    # the field's max length, defaulting to 4,000.
    if f.type == "text" and len(raw) > 255:
        return f"{f.label} is limited to 255 characters."
    multiline_error = _validate_multiline_length(f, raw)
    if multiline_error:
        return multiline_error
    if f.type not in ("text", "multiline", "email", "url"):
        return None
    return _validate_textual_constraints(f, raw)


def _validate_multiline_length(f, raw):
    if f.type != "multiline":
        return None
    cap = f.max_length if f.max_length is not None else 4000
    if len(raw) > cap:
        return f"{f.label} is limited to {cap} characters."
    return None


def _validate_textual_constraints(f, raw):
    if f.min_length is not None and len(raw) < f.min_length:
        return f"{f.label} must be at least {f.min_length} characters."
    if (f.max_length is not None and f.type != "multiline"
            and len(raw) > f.max_length):
        return f"{f.label} is limited to {f.max_length} characters."
    if f.validation_pattern:
        try:
            if not re.search(f.validation_pattern, raw):
                return f"{f.label} does not match the required format."
        except re.error:
            pass  # a broken pattern never blocks users
    return None


def _validate_numeric_value(f, raw):
    """Validate whole/decimal number syntax and configured inclusive range."""
    if f.type == "number":
        try:
            num = int(raw)
        except ValueError:
            return f"{f.label} must be a whole number."
    elif f.type == "decimal":
        try:
            num = float(raw)
        except ValueError:
            return f"{f.label} must be a number."
    else:
        return None
    try:
        if f.min_value and num < float(f.min_value):
            return f"{f.label} must be at least {f.min_value}."
        if f.max_value and num > float(f.max_value):
            return f"{f.label} must be at most {f.max_value}."
    except ValueError:
        pass
    return None


def _validate_date_value(f, raw):
    """Validate ISO date shape and configured inclusive date range."""
    if f.type != "date":
        return None
    # ISO dates compare lexically; validate the shape loosely.
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        return f"{f.label} must be a date (YYYY-MM-DD)."
    if f.min_value and raw < f.min_value:
        return f"{f.label} must not be before {f.min_value}."
    if f.max_value and raw > f.max_value:
        return f"{f.label} must not be after {f.max_value}."
    return None


def _validate_choice_value(f, raw):
    """Validate select/multiselect values against configured options."""
    if f.type not in ("select", "multiselect"):
        return None
    try:
        opts = set(json.loads(f.options or "[]"))
    except (ValueError, TypeError):
        opts = set()
    if not opts:
        return None
    chosen = ([p.strip() for p in raw.split(",")]
              if f.type == "multiselect" else [raw])
    for choice in chosen:
        if choice and choice not in opts:
            return f"{f.label} must be one of the possible values."
    return None


def validate_value(f, raw):
    """CF-01/02 (delta): full validation of one value; returns an error
    string or None. Enforced in forms, import and the API alike."""
    if not raw:
        return None
    validators = (
        _validate_textual_value,
        _validate_numeric_value,
        _validate_date_value,
        _validate_choice_value,
    )
    for validator in validators:
        error = validator(f, raw)
        if error:
            return error
    return None


def save_values(object_type, object_id, fields, form):
    """Persist submitted values with type validation; returns an
    error string or None."""
    for field in fields:
        error = _save_field_value(object_type, object_id, field, form)
        if error:
            return error
    return None


def _save_field_value(object_type, object_id, field, form):
    raw = (form.get(f"cf_{field.id}") or "").strip()
    error = _validated_field_input(field, raw)
    if error:
        return error
    if field.type == "checkbox":
        raw = "1" if form.get(f"cf_{field.id}") == "1" else ""
    row = TMCustomFieldValue.query.filter_by(
        field_id=field.id, object_type=object_type,
        object_id=object_id).first()
    if row is None:
        if raw or field.type == "checkbox":
            db.session.add(TMCustomFieldValue(
                field_id=field.id, object_type=object_type,
                object_id=object_id, value=raw))
    elif raw or field.type == "checkbox":
        row.value = raw
    else:
        db.session.delete(row)
    return None


def _validated_field_input(field, raw):
    if field.required and not raw and field.type != "checkbox":
        return f"{field.label} is required."
    if raw and field.type != "checkbox":
        return validate_value(field, raw)
    return None


def _flag(form, key, default):
    vals = form.getlist(key)
    if not vals:
        return default
    return vals[-1] == "1"


def _cf_delta_kwargs(form):
    """CF-01 (delta) validation/visibility settings from an admin form."""

    def _int_or_none(key):
        raw = (form.get(key) or "").strip()
        try:
            return int(raw) if raw else None
        except ValueError:
            return None

    return {
        "validation_pattern": (form.get("validation_pattern") or "")
        .strip()[:512],
        "min_length": _int_or_none("min_length"),
        "max_length": _int_or_none("max_length"),
        "min_value": (form.get("min_value") or "").strip()[:64],
        "max_value": (form.get("max_value") or "").strip()[:64],
        # hidden-input markers precede the checkboxes in the form, so
        # the last submitted value wins; keys missing entirely (API or
        # older clients) keep the permissive default for the show flags
        "show_in_spec": _flag(form, "show_in_spec", True),
        "show_in_execution": _flag(form, "show_in_execution", True),
        "editable_in_execution": _flag(form, "editable_in_execution",
                                       False),
    }


@tm_bp.route("/settings/custom-fields", methods=["GET", "POST"])
@login_required
def cf_admin():
    """CF-01/02/03/05: system-level field administration."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        _handle_custom_field_admin_post()
        return redirect(url_for("tm.cf_admin"))
    rows = [{"field": f, "uses": TMCustomFieldValue.query.filter_by(
        field_id=f.id).count(),
             "projects": TMCustomFieldProject.query.filter_by(
                 field_id=f.id).count()}
            for f in TMCustomField.query.order_by(
                TMCustomField.position, TMCustomField.name).all()]
    return render_template("tm/cf_admin.html", rows=rows,
                           cf_types=CF_TYPES, cf_objects=CF_OBJECTS)


def _handle_custom_field_admin_post() -> None:
    action = request.form.get("action")
    fid = request.form.get("field_id")
    field = db.session.get(TMCustomField, fid) if fid else None
    if action == "create":
        _create_custom_field()
    elif action == "edit" and field is not None:
        _edit_custom_field(field)
    elif action == "retire" and field is not None:
        field.retired = True
        record_audit(current_user.username, "tm.cf.retired", field.name)
        flash(f"Field {field.name} retired — values stay visible in "
              "history.", "info")


def _create_custom_field() -> None:
    name = (request.form.get("name") or "").strip()
    ftype = request.form.get("type") or "text"
    applies = sorted(set(request.form.getlist("applies_to"))
                     & set(CF_OBJECTS)) or ["case"]
    if not name or ftype not in CF_TYPES:
        flash("Name and a valid type are required.", "error")
        return
    if TMCustomField.query.filter_by(name=name).first():
        flash("A field with this name already exists.", "error")
        return
    db.session.add(TMCustomField(
        name=name[:64],
        label=(request.form.get("label") or name).strip()[:128],
        type=ftype, applies_to=",".join(applies),
        required=request.form.get("required") == "1",
        position=int(request.form.get("position") or 0),
        default_value=(request.form.get("default_value") or "")
        [:512],
        options=(request.form.get("options") or "").strip(),
        **_cf_delta_kwargs(request.form)))
    record_audit(current_user.username, "tm.cf.created", name)
    flash(f"Field {name} created.", "info")


def _edit_custom_field(field) -> None:
    new_type = request.form.get("type") or field.type
    if new_type != field.type and TMCustomFieldValue.query \
            .filter_by(field_id=field.id).count():
        # CF-05: type change blocked once values exist
        flash("Type cannot change once values exist — retire this "
              "field and create a new one.", "error")
        return
    field.label = (request.form.get("label") or field.label)[:128]
    field.type = new_type if new_type in CF_TYPES else field.type
    field.applies_to = ",".join(sorted(
        set(request.form.getlist("applies_to"))
        & set(CF_OBJECTS))) or field.applies_to
    field.required = request.form.get("required") == "1"
    field.position = int(request.form.get("position") or 0)
    field.default_value = (request.form.get("default_value") or
                           "")[:512]
    for key, val in _cf_delta_kwargs(request.form).items():
        setattr(field, key, val)
    field.options = (request.form.get("options") or "").strip()
    record_audit(current_user.username, "tm.cf.updated", field.name)
    flash("Field updated.", "info")


@tm_bp.route("/projects/<project_id>/settings/custom-fields",
             methods=["GET", "POST"])
@login_required
def cf_project(project_id):
    """CF-04: which fields are enabled in this project."""
    project = _get_project_or_404(project_id)
    if not project.opt_custom_fields:
        abort(404)  # OPT-03: option off hides the area
    from .permissions import can
    if not can(current_user, project, "project.edit") \
            or project.is_readonly:
        abort(403)
    if request.method == "POST":
        from ..audit_foundation import (AuditReasonRequired,
                                        require_submitted_reason,
                                        write_audit_record)
        try:
            reason = require_submitted_reason("settings.changed")
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return redirect(url_for("tm.cf_project", project_id=project.id))
        want = set(request.form.getlist("field_ids"))
        valid = {f.id for f in
                 TMCustomField.query.filter_by(retired=False)}
        before = sorted(r.field_id for r in
                        TMCustomFieldProject.query.filter_by(
                            project_id=project.id).all())
        after = sorted(want & valid)
        for row in TMCustomFieldProject.query.filter_by(
                project_id=project.id).all():
            if row.field_id not in want:
                db.session.delete(row)
        have = {r.field_id for r in TMCustomFieldProject.query.filter_by(
            project_id=project.id).all()}
        for fid in (want & valid) - have:
            db.session.add(TMCustomFieldProject(field_id=fid,
                                                project_id=project.id))
        write_audit_record(
            current_user.username, "tm.cf.project",
            f"{project.code}: {len(after)} fields",
            event_code="settings.changed", object_type="project_configuration",
            object_id=project.id, project_id=project.id, reason=reason,
            changes={"enabled_custom_fields": {"old": before, "new": after}},
            enforce_reason=True)
        db.session.commit()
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
        record_audit(current_user.username, "tm.case.custom_fields_updated",
                     case.identifier)
        flash("Custom fields saved.", "info")
    return redirect(url_for("tm.case_detail", project_id=project.id,
                            case_id=case.id))
