from flask import flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..bootstrap import rate_limit_exceeded, reset_attempts
from ..models import User, record_audit
from ..settings import mark_setup_complete
from . import auth_bp
from .forms import AccountForm, ChangePasswordForm, LoginForm

MAIN_DASHBOARD = 'main.dashboard'



def _enabled_sso_providers():
    """Enabled SSO providers for the login page. On fresh/pre-migration
    instances the table does not exist yet — no provider can be configured
    then either, so an empty list is the honest answer and /login must
    still render (it is the recovery path for everything else).

    ONLY the missing-table shape degrades to an empty list. A live
    database failure (connection loss, permission error, corruption)
    must surface loudly — silently rendering 'no providers' in that
    case would hide every SSO user's login path behind a wrong but
    innocent-looking page."""
    import sqlalchemy.exc as _saexc
    try:
        from ..sso import SsoProvider
        return SsoProvider.query.filter_by(enabled=True).all()
    except _saexc.OperationalError as exc:
        from ..settings import is_missing_table_error
        if is_missing_table_error(exc):
            from ..extensions import db
            db.session.rollback()
            return []
        raise
    except _saexc.ProgrammingError as exc:
        # postgresql undefined-table surfaces as ProgrammingError
        from ..settings import is_missing_table_error
        if is_missing_table_error(exc):
            from ..extensions import db
            db.session.rollback()
            return []
        raise

def _licence_unsupported() -> bool:
    """Informational flag for the login notice. Never fails closed on
    access — a status error shows the notice and keeps login usable."""
    from .. import licensing
    try:
        return licensing.current_status()[0] != "valid"
    except Exception:
        from ..extensions import db
        db.session.rollback()
        return True


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for(MAIN_DASHBOARD))

    form = LoginForm()
    if form.validate_on_submit():
        username = form.username.data.strip()
        # Rate-limit bootstrap/login attempts (v1.8 §2).
        if rate_limit_exceeded(username):
            record_audit(username, "login.rate_limited")
            form.password.errors = (
                *form.password.errors,
                "Too many attempts. Try again shortly.",
            )
            return render_template(
                "auth/login.html", form=form,
                licence_unsupported=_licence_unsupported(),
                sso_providers=_enabled_sso_providers()), 429

        user = User.query.filter_by(username=username).first()
        if user and user.is_active and user.check_password(form.password.data):
            reset_attempts(username)
            login_user(user)
            session["session_version"] = user.session_version
            record_audit(user.username, "login.success")
            # A bootstrap login lands on the forced password change only.
            if user.must_change_password:
                return redirect(url_for("auth.change_password"))
            next_url = request.args.get("next")
            # Only same-origin redirects — never an open redirector.
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            # WS-03/WS-06: land in the user's default/remembered workspace
            # when usable, else the single workspace they may enter.
            from ..modules import landing_endpoint
            return redirect(url_for(landing_endpoint(user)))
        record_audit(username or "<empty>", "login.failure")
        form.password.errors = (*form.password.errors, "Invalid username or password.")

    return render_template(
        "auth/login.html", form=form,
        licence_unsupported=_licence_unsupported(),
        sso_providers=_enabled_sso_providers())


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    record_audit(current_user.username, "logout")
    logout_user()
    return redirect(url_for("auth.login"))


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    """Mandatory first-login change (bootstrap) and normal self-service.

    While must_change_password is set this is the only reachable endpoint —
    the gate in bootstrap.py guarantees it cannot be bypassed (BOOT02).
    """

    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            form.current_password.errors = (
                *form.current_password.errors, "Current password is incorrect."
            )
        elif form.new_password.data == form.current_password.data:
            form.new_password.errors = (
                *form.new_password.errors,
                "New password must differ from the current password.",
            )
        else:
            bootstrap = current_user.must_change_password
            current_user.set_password(form.new_password.data)
            current_user.must_change_password = False
            from ..audit_foundation import write_audit_record
            from ..extensions import db
            if bootstrap:
                write_audit_record(
                    current_user.username, "password.bootstrap_replaced",
                    actor_user=current_user, object_type="user",
                    object_id=str(current_user.id))
            write_audit_record(
                current_user.username, "password.changed",
                actor_user=current_user, object_type="user",
                object_id=str(current_user.id),
                changes={"password": {"old": "•••", "new": "•••"}})

            if bootstrap:
                # Invalidate the bootstrap credential, rotate the session,
                # and mark setup complete durably (v1.8 §2). Its commit is
                # also the atomic commit for the password change and audit rows.
                mark_setup_complete()
            else:
                db.session.commit()

            # Session rotation: drop the old session cookie entirely, then
            # issue a fresh authenticated one.
            username = current_user.username
            logout_user()
            session.clear()
            user = User.query.filter_by(username=username).first()
            login_user(user)
            session["session_version"] = user.session_version

            flash("Password updated.", "info")
            return redirect(url_for(MAIN_DASHBOARD))

    return render_template(
        "auth/change_password.html", form=form,
        bootstrap=current_user.must_change_password,
    )


def _account_timezone_update(form):
    new = form.timezone.data.strip()
    old = current_user.timezone or "UTC"
    if new == old:
        return False, None
    current_user.timezone = new
    return True, ("user.timezone", f"self: {old} -> {new}")


def _account_watch_update(form):
    if request.form.get("tm_auto_watch_present") != "1":
        return False, False, False
    old = bool(getattr(current_user, "tm_auto_watch", False))
    new = bool(form.tm_auto_watch.data)
    if new == old:
        return False, old, new
    current_user.tm_auto_watch = new
    return True, old, new


def _preference_on_off(value) -> str:
    return "on" if value else "off"


def _audit_account_updates(timezone_audit, watch_changed, old_watch, new_watch):
    from ..audit_foundation import write_audit_record
    if timezone_audit:
        event, detail = timezone_audit
        write_audit_record(current_user.username, event, detail,
                           actor_user=current_user, object_type="user",
                           object_id=str(current_user.id))
    if watch_changed:
        write_audit_record(
            current_user.username, "user.tm_auto_watch",
            f"self: {_preference_on_off(old_watch)} -> {_preference_on_off(new_watch)}",
            actor_user=current_user, object_type="user",
            object_id=str(current_user.id),
            changes={"tm_auto_watch": {"old": old_watch, "new": new_watch}})


def _save_account_preferences(form) -> bool:
    from ..extensions import db
    timezone_changed, timezone_audit = _account_timezone_update(form)
    watch_changed, old_watch, new_watch = _account_watch_update(form)
    if not timezone_changed and not watch_changed:
        return False
    _audit_account_updates(timezone_audit, watch_changed, old_watch, new_watch)
    db.session.commit()
    return True


@auth_bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    """My Account — self-service display preferences. The browser's
    detected zone is offered as a suggestion only; it never overrides
    the saved preference. Role and project membership are untouched."""
    from ..usertz import tz_choice_groups
    form = AccountForm()
    if form.validate_on_submit():
        if _save_account_preferences(form):
            flash("Preferences saved.", "info")
            return redirect(url_for("auth.account"))
    elif request.method == "GET":
        form.timezone.data = current_user.timezone or "UTC"
        form.tm_auto_watch.data = bool(getattr(current_user, "tm_auto_watch", False))
    return render_template(
        "auth/account.html", form=form, tz_groups=tz_choice_groups())
