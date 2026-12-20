"""Browser self-service and administration for the TM REST API (API-02).

The bearer secret is rendered once in the POST response and is never stored
or written to the session. Later page loads show metadata only: name,
created/expiry/last-use times, read-only intent and revocation state.
"""

from datetime import timedelta

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from ..modules import effective_tm_role
from . import tm_bp
from .api_models import TMAPIToken
from .models import TMProjectMember, tm_set_setting, tm_setting, utcnow
from .permissions import MATRIX


API_ENABLED_SETTING = "api.enabled"
API_TOKEN_DEFAULT_EXPIRY_DAYS_SETTING = "api.token_default_expiry_days"
API_RATE_LIMIT_PER_MINUTE_SETTING = "api.rate_limit_per_minute"


def _setting_int(key: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(tm_setting(key, str(default)) or default)
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def api_enabled() -> bool:
    return (tm_setting(API_ENABLED_SETTING, "1") or "1") != "0"


def api_default_expiry_days() -> int:
    return _setting_int(API_TOKEN_DEFAULT_EXPIRY_DAYS_SETTING, 90, 1, 3650)


def api_rate_limit_per_minute() -> int:
    return _setting_int(API_RATE_LIMIT_PER_MINUTE_SETTING, 120, 1, 100000)


def can_use_tm_api(user) -> bool:
    """Whether the fixed matrix permits this user to own API tokens.

    Token creation is user-level rather than project-level, so both the
    default TM role and project-specific memberships are considered. This
    only creates a credential; object writes still use the project matrix
    on every API request.
    """
    allowed = MATRIX.get("api.tokens", set())
    if getattr(user, "is_admin", False):
        return "admin" in allowed
    if effective_tm_role(user) in allowed:
        return True
    rows = TMProjectMember.query.filter_by(user_id=user.id).all()
    return any((row.project_role or effective_tm_role(user)) in allowed
               for row in rows)


def _create_api_token_from_form():
    """Validate and create one token; return ``(response, secret, name)``."""
    if not api_enabled():
        flash("The Arktos Drumlin REST API is disabled by the "
              "administrator.", "error")
        return redirect(url_for("tm.api_tokens")), None, ""
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Token name is required.", "error")
        return None, None, ""
    if len(name) > 128:
        flash("Token name must be at most 128 characters.", "error")
        return None, None, ""
    try:
        days = int(request.form.get("expires_in_days") or
                   api_default_expiry_days())
    except (TypeError, ValueError):
        days = 0
    if not 1 <= days <= 3650:
        flash("Expiry must be between 1 and 3650 days.", "error")
        return None, None, ""
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(
        user_id=current_user.id, name=name,
        token_hash=TMAPIToken.digest(secret),
        read_only=request.form.get("read_only") == "1",
        expires_at=utcnow() + timedelta(days=days))
    db.session.add(row)
    record_audit(current_user.username, "tm.api_token.created",
                 f"{name} ({'read-only' if row.read_only else 'read/write'}, expires {row.expires_at.date().isoformat()})")
    return None, secret, name


@tm_bp.route("/api-tokens", methods=["GET", "POST"])
@login_required
def api_tokens():
    if not can_use_tm_api(current_user):
        abort(403)
    new_token = None
    new_token_name = ""
    if request.method == "POST":
        response, new_token, new_token_name = _create_api_token_from_form()
        if response is not None:
            return response
    rows = TMAPIToken.query.filter_by(user_id=current_user.id).order_by(
        TMAPIToken.created_at.desc()).all()
    return render_template(
        "tm/api_tokens.html", tokens=rows, new_token=new_token,
        new_token_name=new_token_name,
        default_expiry_days=api_default_expiry_days(),
        api_enabled=api_enabled(), now=utcnow())


@tm_bp.route("/api-tokens/<token_id>/revoke", methods=["POST"])
@login_required
def api_token_revoke(token_id):
    if not can_use_tm_api(current_user):
        abort(403)
    row = db.session.get(TMAPIToken, token_id)
    if row is None or row.user_id != current_user.id:
        abort(404)  # other users' credentials are indistinguishable
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        record_audit(current_user.username, "tm.api_token.revoked", row.name)
        flash(f"Token {row.name} revoked.", "info")
    return redirect(url_for("tm.api_tokens"))


def _save_api_settings_from_form():
    """Validate and persist API settings; return a redirect when saved."""
    enabled = request.form.get("enabled") == "1"
    try:
        expiry = int(request.form.get("token_default_expiry_days") or 90)
        rate = int(request.form.get("rate_limit_per_minute") or 120)
    except (TypeError, ValueError):
        expiry = rate = 0
    errors = []
    if not 1 <= expiry <= 3650:
        errors.append("Default token expiry must be 1..3650 days.")
    if not 1 <= rate <= 100000:
        errors.append("Rate limit must be 1..100000 requests per minute.")
    if errors:
        for error in errors:
            flash(error, "error")
        return None
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason("settings.changed")
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None
    before = {
        "enabled": tm_setting(API_ENABLED_SETTING, "0"),
        "token_default_expiry_days": tm_setting(API_TOKEN_DEFAULT_EXPIRY_DAYS_SETTING, "90"),
        "rate_limit_per_minute": tm_setting(API_RATE_LIMIT_PER_MINUTE_SETTING, "120"),
    }
    enabled_value = "1" if enabled else "0"
    tm_set_setting(API_ENABLED_SETTING, enabled_value)
    tm_set_setting(API_TOKEN_DEFAULT_EXPIRY_DAYS_SETTING, str(expiry))
    tm_set_setting(API_RATE_LIMIT_PER_MINUTE_SETTING, str(rate))
    write_audit_record(
        current_user.username, "tm.api_settings.updated",
        f"enabled={enabled} expiry={expiry} rate={rate}",
        event_code="settings.changed", object_type="settings",
        object_id="tm.api", reason=reason,
        changes={
            "enabled": {"old": before["enabled"], "new": enabled_value},
            "token_default_expiry_days": {"old": before["token_default_expiry_days"], "new": str(expiry)},
            "rate_limit_per_minute": {"old": before["rate_limit_per_minute"], "new": str(rate)},
        }, enforce_reason=True)
    db.session.commit()
    flash("API settings saved.", "info")
    return redirect(url_for("tm.api_settings"))


@tm_bp.route("/settings/api", methods=["GET", "POST"])
@login_required
def api_settings():
    """System settings required by §9: enablement, token expiry default
    and the per-token rate limit. Administrator-only because these are
    installation security controls."""
    if not current_user.is_admin:
        abort(403)
    if request.method == "POST":
        response = _save_api_settings_from_form()
        if response is not None:
            return response
    return render_template(
        "tm/api_settings.html", enabled=api_enabled(),
        token_default_expiry_days=api_default_expiry_days(),
        rate_limit_per_minute=api_rate_limit_per_minute())
