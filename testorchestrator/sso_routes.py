"""SSO login routes (2.8.0 S1) — OIDC initiation and callback.

Flow: /login/sso/<provider_id> redirects to the IdP with PKCE/state/
nonce stored in the server-side session; /login/sso/callback validates
everything, links or provisions the account, creates the session.
Local login is untouched — break-glass always available at /login.
"""
from __future__ import annotations

from flask import Blueprint, abort, redirect, request, session, url_for

from .extensions import db
from .oidc_client import (discover, exchange_code, fetch_jwks,
                          verify_id_token)
from .oidc_flow import (OidcError, build_authorization_url, generate_nonce,
                        generate_pkce, generate_state, verify_callback)
from .sso import SsoProvider

bp = Blueprint("sso", __name__, url_prefix="/login/sso")


def _provider(provider_id: str) -> SsoProvider:
    p = db.session.get(SsoProvider, provider_id)
    if p is None or p.type != "oidc" or not p.enabled:
        abort(404)
    return p


@bp.route("/<provider_id>")
def initiate(provider_id: str):
    p = _provider(provider_id)
    doc = discover(p.issuer)
    verifier, challenge = generate_pkce()
    state, nonce = generate_state(), generate_nonce()
    session["sso_pending"] = {
        "provider_id": p.id, "verifier": verifier,
        "state": state, "nonce": nonce,
    }
    redirect_uri = url_for("sso.callback", _external=True)
    return redirect(build_authorization_url(
        doc["authorization_endpoint"], p.client_id, redirect_uri,
        state, nonce, challenge))


@bp.route("/callback")
def callback():
    pending = session.pop("sso_pending", None)
    if pending is None:
        abort(400)
    p = _provider(pending["provider_id"])
    doc = discover(p.issuer)
    error = request.args.get("error")
    if error:
        abort(401)
    code = request.args.get("code", "")
    if not code:
        abort(400)

    from .secrets_store import read_secret
    try:
        client_secret = read_secret(_flask_app(), p.secret_ref) \
            if p.secret_ref else ""
    except Exception:
        client_secret = ""

    tokens = exchange_code(doc["token_endpoint"], code, p.client_id,
                           client_secret,
                           url_for("sso.callback", _external=True),
                           pending["verifier"])
    id_token = tokens.get("id_token", "")
    if not id_token:
        abort(401)
    jwks = fetch_jwks(doc["jwks_uri"])
    claims = verify_id_token(id_token, jwks, doc["issuer"], p.client_id)
    try:
        identity = verify_callback(pending["state"],
                                   request.args.get("state", ""),
                                   pending["nonce"], claims,
                                   doc["issuer"])
    except OidcError:
        abort(401)

    from .models import Role
    from .sso_linking import (find_user_by_identity, provision_user,
                              update_profile)
    user = find_user_by_identity(identity.issuer, identity.subject)
    if user is None:
        user = provision_user(identity.issuer, identity.subject,
                              identity.email, identity.display_name,
                              Role.TESTER)  # default least privilege;
        # mapping evaluation (S1 follow-up) re-assigns per claims
    else:
        ei = user.external_identities[0]
        update_profile(ei, identity.email, identity.display_name)
    db.session.commit()

    from flask_login import login_user
    login_user(user)
    return redirect(url_for("main.dashboard"))


@bp.route("/ldap/<provider_id>", methods=["GET", "POST"])
def ldap_login(provider_id: str):
    """LDAP username/password login. Unlike OIDC there is no browser redirect:
    the user authenticates with a direct bind through the configured provider.
    Identity resolution is the same (issuer, subject) pair — imported users
    land on their imported account, never a duplicate."""
    from flask import flash, render_template
    p = db.session.get(SsoProvider, provider_id)
    if p is None or p.type != "ldap" or not p.enabled:
        abort(404)
    if request.method == "GET":
        return render_template("auth/ldap_login.html", provider=p)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not username or not password:
        flash("username and password are required", "error")
        return render_template("auth/ldap_login.html", provider=p), 401

    from .secrets_store import read_secret, SecretError
    try:
        bind_password = read_secret(_flask_app(), p.secret_ref) if p.secret_ref else ""
    except (SecretError, Exception):
        bind_password = ""
    if p.secret_ref and not bind_password:
        flash("the provider service credential is unavailable — contact an "
              "administrator", "error")
        return render_template("auth/ldap_login.html", provider=p), 503

    from .ldap_client import authenticate, LdapError
    try:
        identity = authenticate(
            p.ldap_server_url, p.ldap_bind_dn, bind_password, p.ldap_base_dn,
            username, password,
            username_attr=p.ldap_user_attr or "sAMAccountName",
            subject_attr=p.directory_subject_attr or "objectGUID",
            starttls=bool(p.ldap_starttls))
    except LdapError as exc:
        msg = str(exc)
        # Never log or flash the password; LdapError messages carry no secrets.
        safe = "invalid username or password" if "bind" in msg.lower() or "rejected" in msg.lower() else msg
        flash(safe, "error")
        return render_template("auth/ldap_login.html", provider=p), 401

    issuer = p.issuer or p.ldap_server_url
    from .sso_linking import find_user_by_identity, provision_user, update_profile
    user = find_user_by_identity(issuer, identity["subject"])
    if user is None:
        # Correlation-change protection: if this directory username already
        # belongs to a local user who carries an external identity for THIS
        # issuer with a different subject, the correlation configuration has
        # changed since import/binding. Provisioning would silently duplicate
        # the person — refuse with an actionable error instead.
        from .models import User as _User
        conflict = _User.query.filter_by(username=username).first()
        if conflict is not None:
            for ei in conflict.external_identities:
                if ei.issuer == issuer and ei.subject != identity["subject"]:
                    flash(
                        "this directory account no longer matches its stored "
                        "identity binding — the provider subject-correlation "
                        "configuration appears to have changed. Login is refused "
                        "rather than duplicating your account; an administrator "
                        "must review the identity binding explicitly.", "error")
                    return render_template("auth/ldap_login.html", provider=p), 403
        from .models import Role
        user = provision_user(issuer, identity["subject"],
                              identity.get("email", ""),
                              identity.get("display_name", "") or username,
                              Role.TESTER)
    else:
        ei = user.external_identities[0]
        update_profile(ei, identity.get("email", ""),
                       identity.get("display_name", ""))
    db.session.commit()

    if not user.is_active:
        flash("this account is disabled", "error")
        return render_template("auth/ldap_login.html", provider=p), 403

    # Group-to-role mapping: IdP-authoritative — rules re-evaluate at every
    # login and overwrite import-time/local role assignment, exactly as the
    # provider page documents. Evaluation failures fail closed: the login is
    # refused rather than silently keeping a stale role.
    import json as _json
    try:
        mapping = _json.loads(p.mapping_json or "{}")
    except ValueError:
        mapping = {}
    if mapping.get("role_rules") or mapping.get("default_role"):
        from .sso_mapping import evaluate_mapping, MappingError
        try:
            result = evaluate_mapping(mapping, {"groups": identity.get("groups", [])})
        except MappingError as exc:
            flash(f"provider mapping is invalid: {exc}", "error")
            return render_template("auth/ldap_login.html", provider=p), 500
        if result.denied:
            from .models import record_audit as _ra
            _ra(username, "login.ldap_denied_by_mapping", f"provider {p.name}")
            db.session.commit()
            flash("no mapping rule matched your directory groups — access "
                  "denied by provider policy", "error")
            return render_template("auth/ldap_login.html", provider=p), 403
        from .models import Role as _Role
        new_role = _Role(result.role.lower()) if result.role else user.role
        if new_role != user.role:
            user.role = new_role
            db.session.commit()

    from flask_login import login_user
    login_user(user)
    session["session_version"] = user.session_version
    from .models import record_audit
    record_audit(user.username, "login.ldap_success", f"provider {p.name}")
    db.session.commit()
    return redirect(url_for("main.dashboard"))


def _flask_app():
    from flask import current_app
    return current_app._get_current_object()
