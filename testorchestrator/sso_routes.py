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


def _flask_app():
    from flask import current_app
    return current_app._get_current_object()
