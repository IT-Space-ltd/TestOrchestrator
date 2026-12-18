"""Administrator extension management and same-origin extension assets."""

from flask import Response, abort, flash, redirect, render_template, request, \
    url_for
from flask_login import current_user, login_required

from ..execution import SecretRef
from ..extensions import db
from ..models import record_audit
from ..modules import effective_tm_access
from . import tm_bp
from .extension_models import (STATE_DISABLED, STATE_ENABLED,
                               STATE_INCOMPATIBLE, TMExtension)
from .extension_svc import (DEFAULT_FAILURE_THRESHOLD, MAX_FAILURE_THRESHOLD,
                            active_extensions, extension_asset,
                            extension_configuration, failure_threshold,
                            reset_extension_runtime,
                            save_extension_configuration, set_failure_threshold,
                            sync_discovered_extensions, validate_setting_value)
from .permissions import can

EXTENSION_SETTINGS_ENDPOINT = "tm.extension_settings"


def _extensions_admin_or_403():
    if not can(current_user, None, "extensions.manage"):
        abort(403)


def _extension_or_404(key) -> TMExtension:
    row = db.session.get(TMExtension, key or "")
    if row is None:
        abort(404)
    return row


def _secret_names():
    return [row.name for row in SecretRef.query.order_by(SecretRef.name).all()]


def _extension_rows():
    sync_discovered_extensions(force=True)
    return TMExtension.query.order_by(TMExtension.display_name,
                                      TMExtension.key).all()


def _save_failure_threshold():
    raw = (request.form.get("failure_threshold") or "").strip()
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if not 1 <= value <= MAX_FAILURE_THRESHOLD:
        flash(f"Failure threshold must be between 1 and {MAX_FAILURE_THRESHOLD}.",
              "error")
        return
    set_failure_threshold(value)
    db.session.commit()
    record_audit(current_user.username, "tm.extension.failure_threshold",
                 f"threshold -> {value}")
    flash("Extension fault threshold saved.", "info")


def _change_extension_state(row, enable: bool):
    if row.state == STATE_INCOMPATIBLE and enable:
        flash(f"Extension {row.display_name or row.key} cannot be enabled: "
              f"{row.incompatibility_reason}", "error")
        return
    row.enabled = enable
    row.state = STATE_ENABLED if enable else STATE_DISABLED
    if enable:
        row.failure_count = 0
        row.last_error = ""
    db.session.commit()
    record_audit(current_user.username,
                 "tm.extension.enabled" if enable else "tm.extension.disabled",
                 row.key)
    reset_extension_runtime()
    # Load immediately when enabling so registration faults are visible in
    # the entry right after the admin action rather than on an unrelated page.
    if enable:
        active_extensions()
    flash(f"Extension {row.display_name or row.key} "
          f"{'enabled' if enable else 'disabled'} without restart.", "info")


def _save_extension_configuration(row):
    schema = row.settings_schema()
    if not schema:
        flash("This extension declares no configurable settings.", "error")
        return
    values = {}
    try:
        for item in schema:
            key = item["key"]
            if item["type"] == "boolean":
                raw = request.form.get(f"cfg_{key}") == "1"
            else:
                raw = request.form.get(f"cfg_{key}", "")
            values[key] = validate_setting_value(row, key, raw)
    except Exception as exc:
        flash(str(exc), "error")
        return
    save_extension_configuration(row, values)
    record_audit(current_user.username, "tm.extension.configured", row.key)
    flash(f"Extension {row.display_name or row.key} configuration saved.", "info")


@tm_bp.route("/settings/extensions", methods=["GET", "POST"])
@login_required
def extension_settings():
    """PLG-01/02/07/08 administrator extension lifecycle and settings."""
    _extensions_admin_or_403()
    if request.method == "POST":
        action = request.form.get("action") or ""
        if action == "threshold":
            _save_failure_threshold()
        else:
            row = _extension_or_404(request.form.get("extension_key"))
            if action == "enable":
                _change_extension_state(row, True)
            elif action == "disable":
                _change_extension_state(row, False)
            elif action == "configure":
                _save_extension_configuration(row)
            else:
                abort(400)
        return redirect(url_for(EXTENSION_SETTINGS_ENDPOINT))
    rows = _extension_rows()
    configurations = {row.key: extension_configuration(row) for row in rows}
    active = active_extensions()
    return render_template(
        "tm/extensions.html", rows=rows, configurations=configurations,
        active_keys=sorted(active), secret_names=_secret_names(),
        failure_threshold=failure_threshold(),
        default_failure_threshold=DEFAULT_FAILURE_THRESHOLD,
        max_failure_threshold=MAX_FAILURE_THRESHOLD)


@tm_bp.route("/extensions/assets/<extension_key>/<path:filename>")
@login_required
def extension_static_asset(extension_key, filename):
    """Serve extension scripts/styles from the installed package at the
    product origin. This is not a general file endpoint: the package must be
    enabled, the normalized path must stay inside its static folder, and the
    response is bounded."""
    if not effective_tm_access(current_user):
        abort(404)
    asset = extension_asset(extension_key, filename)
    if asset is None:
        abort(404)
    data, mimetype = asset
    return Response(data, mimetype=mimetype, headers={
        "Cache-Control": "private, max-age=300",
        "X-Content-Type-Options": "nosniff",
    })
