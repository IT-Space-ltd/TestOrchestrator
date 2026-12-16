"""Test environment inventory (delta 1 — D6 / INV-01..04)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import User, record_audit
from . import tm_bp
from .exec_models import TMExecution
from .models import TMInventoryItem
from .permissions import can
from .routes import _get_project_or_404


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
    """Validate INV-01 fields; returns (values, errors)."""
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


def _create_inventory_item(project):
    values, errors = _form_values(request.form, project)
    if not errors:
        db.session.add(TMInventoryItem(
            project_id=project.id, created_by=current_user.username,
            **values))
        db.session.commit()
        record_audit(current_user.username, "tm.inventory.created",
                     f"{project.code}: {values['name']}")
        flash(f"Inventory item {values['name']} created.", "info")
    for err in errors:
        flash(err, "error")


def _edit_inventory_item(project):
    item = _item_or_404(project, request.form.get("item_id"))
    values, errors = _form_values(request.form, project, item)
    if not errors:
        for key, value in values.items():
            setattr(item, key, value)
        db.session.commit()
        record_audit(current_user.username, "tm.inventory.updated",
                     f"{project.code}: {item.name}")
        flash(f"Inventory item {item.name} updated.", "info")
    for err in errors:
        flash(err, "error")


def _toggle_inventory_item(project):
    item = _item_or_404(project, request.form.get("item_id"))
    item.active = not item.active
    db.session.commit()
    state = "reactivated" if item.active else "deactivated"
    record_audit(current_user.username, f"tm.inventory.{state}",
                 f"{project.code}: {item.name}")
    flash(f"Inventory item {item.name} {state}.", "info")


def _delete_inventory_item(project):
    item = _item_or_404(project, request.form.get("item_id"))
    uses = TMExecution.query.filter_by(inventory_item_id=item.id).count()
    if uses:
        flash("Inventory item is referenced by executions and cannot "
              "be deleted; deactivate it instead.", "error")
        return
    name = item.name
    db.session.delete(item)
    db.session.commit()
    record_audit(current_user.username, "tm.inventory.deleted",
                 f"{project.code}: {name}")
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


@tm_bp.route("/projects/<project_id>/inventory", methods=["GET", "POST"])
@login_required
def inventory(project_id):
    """INV-01/02: project inventory list with CRUD and server-side sorting."""
    project = _get_project_or_404(project_id)
    if not project.opt_inventory:
        abort(404)  # OPT-03: option off hides the area, never the data
    editable = _editable(project)
    if request.method == "POST":
        if not editable:
            abort(403)
        _apply_inventory_action(project, request.form.get("action"))
        return redirect(url_for("tm.inventory", project_id=project.id))

    items = TMInventoryItem.query.filter_by(project_id=project.id).all()
    rows = [{"item": item,
             "uses": TMExecution.query.filter_by(
                 inventory_item_id=item.id).count()}
            for item in items]
    sort = request.args.get("sort") or "name"
    direction = request.args.get("direction") or "asc"
    reverse = direction == "desc"

    rows.sort(key=lambda row: _inventory_sort_key(row, sort), reverse=reverse)
    return render_template("tm/inventory.html", project=project, rows=rows,
                           editable=editable, users=_users(), sort=sort,
                           direction=direction)
