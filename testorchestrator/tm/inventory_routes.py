"""Test environment inventory (delta 1 — D6 / INV-01..04)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import User, record_audit
from . import tm_bp
from .exec_models import TMExecution
from .models import (TMBuild, TMInventoryItem, TMPlan, TMTestCase,
                     TMTestCaseVersion, plan_visible_to)
from .permissions import can
from .routes import _get_project_or_404


INVENTORY_DETAIL_ENDPOINT = "tm.inventory_detail"


def _editable(project):
    return can(current_user, project, "inventory.manage") \
        and not project.is_readonly


def _users():
    return User.query.filter_by(is_active=True).order_by(User.username).all()


def _owner_from_form(form, errors):
    owner = None
    owner_raw = (form.get("owner_user_id") or "").strip()
    if not owner_raw:
        return None
    try:
        owner = db.session.get(User, int(owner_raw))
    except (TypeError, ValueError):
        owner = None
    if owner is None or not owner.is_active:
        errors.append("Choose an active user as owner.")
    return owner


def _form_values(form, project, current=None):
    """Validate inventory fields; returns (values, errors)."""
    name = (form.get("name") or "").strip()
    address = (form.get("address") or "").strip()
    purpose = (form.get("purpose") or "").strip()
    hardware = (form.get("hardware") or "").strip()
    notes = (form.get("notes") or "").strip()
    errors = []
    if not name:
        errors.append("Name is required.")
    if len(notes) > 2000:
        errors.append("Notes must be at most 2,000 characters.")
    clash = TMInventoryItem.query.filter(
        TMInventoryItem.project_id == project.id,
        TMInventoryItem.name == name)
    if current is not None:
        clash = clash.filter(TMInventoryItem.id != current.id)
    if name and clash.first() is not None:
        errors.append("An inventory item with this name already exists.")
    owner = _owner_from_form(form, errors)
    return {
        "name": name[:128], "address": address[:255],
        "purpose": purpose[:255], "hardware": hardware[:512],
        "notes": notes, "owner_user_id": owner.id if owner else None,
    }, errors


def _item_or_404(project, item_id):
    item = db.session.get(TMInventoryItem, item_id) if item_id else None
    if item is None or item.project_id != project.id:
        abort(404)
    return item


def _save_inventory_item(project, current=None):
    values, errors = _form_values(request.form, project, current)
    if errors:
        return values, errors, None
    creating = current is None
    item = current or TMInventoryItem(
        project_id=project.id, created_by=current_user.username)
    for key, value in values.items():
        setattr(item, key, value)
    if creating:
        db.session.add(item)
    action = "created" if creating else "updated"
    record_audit(current_user.username, f"tm.inventory.{action}",
                 f"{project.code}: {item.name}")
    return values, [], item


def _flash_save_errors(errors):
    for err in errors:
        flash(err, "error")


def _create_inventory_item(project):
    _, errors, item = _save_inventory_item(project)
    if item is not None:
        flash(f"Inventory item {item.name} created.", "info")
        return
    _flash_save_errors(errors)


def _edit_inventory_item(project):
    item = _item_or_404(project, request.form.get("item_id"))
    _, errors, saved = _save_inventory_item(project, item)
    if saved is not None:
        flash(f"Inventory item {saved.name} updated.", "info")
        return
    _flash_save_errors(errors)


def _set_inventory_item_active(project, item):
    item.active = not item.active
    state = "reactivated" if item.active else "deactivated"
    record_audit(current_user.username, f"tm.inventory.{state}",
                 f"{project.code}: {item.name}")
    return state


def _toggle_inventory_item(project):
    item = _item_or_404(project, request.form.get("item_id"))
    state = _set_inventory_item_active(project, item)
    flash(f"Inventory item {item.name} {state}.", "info")


def _delete_inventory_row(project, item):
    uses = TMExecution.query.filter_by(inventory_item_id=item.id).count()
    if uses:
        return None
    from ..audit_foundation import require_valid_reason, write_audit_record
    reason = require_valid_reason(
        "tm.object_deleted", request.form.get("reason"))
    name = item.name
    db.session.delete(item)
    write_audit_record(
        current_user.username, "tm.inventory.deleted",
        f"{project.code}: {name}", actor_user=current_user,
        object_type="inventory_item", object_id=item.id,
        project_id=project.id, reason=reason,
        changes={"inventory_item": {"old": name, "new": ""}},
        enforce_reason=True)
    db.session.commit()
    return name


def _delete_inventory_item(project):
    item = _item_or_404(project, request.form.get("item_id"))
    from ..audit_foundation import AuditReasonRequired
    try:
        name = _delete_inventory_row(project, item)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return
    if name is None:
        flash("Inventory item is referenced by executions and cannot "
              "be deleted; deactivate it instead.", "error")
        return
    flash(f"Inventory item {name} deleted.", "info")


def _apply_inventory_action(project, action):
    if action == "create":
        _create_inventory_item(project)
    elif action == "edit":
        _edit_inventory_item(project)
    elif action == "toggle":
        _toggle_inventory_item(project)
    elif action == "delete":
        _delete_inventory_item(project)
    else:
        abort(400)


def _inventory_sort_key(row, sort):
    item = row["item"]
    if sort == "address":
        return item.address.lower()
    if sort == "purpose":
        return item.purpose.lower()
    if sort == "hardware":
        return item.hardware.lower()
    if sort == "owner":
        return item.owner.username.lower() if item.owner else ""
    if sort == "state":
        return not item.active
    return item.name.lower()


def _notes_preview(notes, limit=150):
    compact = " ".join((notes or "").split())
    if len(compact) <= limit:
        return compact
    return compact[:limit - 1].rstrip() + "…"


def _plan_is_visible(plan, cache):
    if plan.id not in cache:
        cache[plan.id] = plan_visible_to(current_user, plan)
    return cache[plan.id]


def _inventory_use_counts(project, items):
    item_ids = [item.id for item in items]
    if not item_ids:
        return {}
    references = db.session.query(TMExecution, TMPlan) \
        .join(TMPlan, TMExecution.plan_id == TMPlan.id) \
        .filter(TMExecution.inventory_item_id.in_(item_ids),
                TMPlan.project_id == project.id).all()
    visibility = {}
    counts = {}
    for execution, plan in references:
        if _plan_is_visible(plan, visibility):
            counts[execution.inventory_item_id] = \
                counts.get(execution.inventory_item_id, 0) + 1
    return counts


def _inventory_rows(project):
    items = TMInventoryItem.query.filter_by(project_id=project.id).all()
    counts = _inventory_use_counts(project, items)
    return [{
        "item": item,
        "uses": counts.get(item.id, 0),
        "notes_preview": _notes_preview(item.notes),
    } for item in items]


def _initial_values(item):
    if item is None:
        return {"name": "", "address": "", "purpose": "", "hardware": "",
                "notes": "", "owner_user_id": None}
    return {"name": item.name, "address": item.address,
            "purpose": item.purpose, "hardware": item.hardware,
            "notes": item.notes, "owner_user_id": item.owner_user_id}


def _render_inventory_form(project, item=None, values=None, errors=None,
                           status=200):
    return render_template(
        "tm/inventory_form.html", project=project, item=item,
        values=values if values is not None else _initial_values(item),
        errors=errors or [], users=_users()), status


def _inventory_form_write(project, item=None):
    values, errors, saved = _save_inventory_item(project, item)
    if saved is None:
        return _render_inventory_form(project, item, values, errors, 400)
    action = "created" if item is None else "updated"
    flash(f"Inventory item {saved.name} {action}.", "info")
    return redirect(url_for(INVENTORY_DETAIL_ENDPOINT, project_id=project.id,
                            item_id=saved.id))


def _model_map(model, ids):
    ids = [row_id for row_id in set(ids) if row_id]
    if not ids:
        return {}
    return {row.id: row for row in model.query.filter(model.id.in_(ids)).all()}


def _execution_history(item):
    executions = TMExecution.query.filter_by(inventory_item_id=item.id) \
        .order_by(TMExecution.recorded_at.desc(), TMExecution.sequence.desc()) \
        .all()
    plans = _model_map(TMPlan, [row.plan_id for row in executions])
    cases = _model_map(TMTestCase, [row.case_id for row in executions])
    builds = _model_map(TMBuild, [row.build_id for row in executions])
    versions = _model_map(TMTestCaseVersion,
                          [row.case_version_id for row in executions])
    rows = []
    visibility = {}
    for row in executions:
        plan = plans.get(row.plan_id)
        if plan is None or not _plan_is_visible(plan, visibility):
            continue
        rows.append({"execution": row,
                     "plan": plan,
                     "case": cases.get(row.case_id),
                     "build": builds.get(row.build_id),
                     "version": versions.get(row.case_version_id)})
    return rows


@tm_bp.route("/projects/<project_id>/inventory", methods=["GET", "POST"])
@login_required
def inventory(project_id):
    """Project inventory list with backwards-compatible CRUD posting."""
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)  # option off hides the area, never the data
    editable = _editable(project)
    if request.method == "POST":
        if not editable:
            abort(403)
        _apply_inventory_action(project, request.form.get("action"))
        return redirect(url_for("tm.inventory", project_id=project.id))

    rows = _inventory_rows(project)
    sort = request.args.get("sort") or "name"
    direction = request.args.get("direction") or "asc"
    reverse = direction == "desc"

    rows.sort(key=lambda row: _inventory_sort_key(row, sort), reverse=reverse)
    return render_template("tm/inventory.html", project=project, rows=rows,
                           editable=editable, sort=sort,
                           direction=direction)


@tm_bp.route("/projects/<project_id>/inventory/new", methods=["GET", "POST"])
@login_required
def inventory_new(project_id):
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        return _inventory_form_write(project)
    return _render_inventory_form(project)


@tm_bp.route("/projects/<project_id>/inventory/<item_id>/edit",
             methods=["GET", "POST"])
@login_required
def inventory_edit(project_id, item_id):
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)
    item = _item_or_404(project, item_id)
    if not _editable(project):
        abort(403)
    if request.method == "POST":
        return _inventory_form_write(project, item)
    return _render_inventory_form(project, item)


@tm_bp.route("/projects/<project_id>/inventory/<item_id>")
@login_required
def inventory_detail(project_id, item_id):
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)
    item = _item_or_404(project, item_id)
    history = _execution_history(item)
    return render_template(
        "tm/inventory_detail.html", project=project, item=item,
        editable=_editable(project), uses=len(history), history=history)


@tm_bp.route("/projects/<project_id>/inventory/<item_id>/toggle",
             methods=["POST"])
@login_required
def inventory_toggle(project_id, item_id):
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)
    item = _item_or_404(project, item_id)
    if not _editable(project):
        abort(403)
    state = _set_inventory_item_active(project, item)
    flash(f"Inventory item {item.name} {state}.", "info")
    return redirect(url_for(INVENTORY_DETAIL_ENDPOINT, project_id=project.id,
                            item_id=item.id))


@tm_bp.route("/projects/<project_id>/inventory/<item_id>/delete",
             methods=["POST"])
@login_required
def inventory_delete(project_id, item_id):
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)
    item = _item_or_404(project, item_id)
    if not _editable(project):
        abort(403)
    from ..audit_foundation import AuditReasonRequired
    try:
        name = _delete_inventory_row(project, item)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(INVENTORY_DETAIL_ENDPOINT, project_id=project.id,
                                item_id=item.id))
    if name is None:
        flash("Inventory item is referenced by executions and cannot "
              "be deleted; deactivate it instead.", "error")
        return redirect(url_for(INVENTORY_DETAIL_ENDPOINT, project_id=project.id,
                                item_id=item.id))
    flash(f"Inventory item {name} deleted.", "info")
    return redirect(url_for("tm.inventory", project_id=project.id))
