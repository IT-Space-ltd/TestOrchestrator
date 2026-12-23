"""SSO login routes (2.8.0 S1) — OIDC initiation and callback.

Flow: /login/sso/<provider_id> redirects to the IdP with PKCE/state/
nonce stored in the server-side session; /login/sso/callback validates
everything, links or provisions the account, creates the session.
Local login is untouched — break-glass always available at /login.
"""
from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, request, session, url_for

from .extensions import db
from .oidc_client import (discover, exchange_code, fetch_jwks,
                          verify_id_token)
from .oidc_flow import (OidcError, build_authorization_url, generate_nonce,
                        generate_pkce, generate_state, verify_callback)
from .sso import SsoProvider

AUTH_LDAP_LOGIN_HTML = 'auth/ldap_login.html'
LOGIN_SSO_SAML = '/login/sso/saml'
MAIN_DASHBOARD = 'main.dashboard'
SSO_CALLBACK = 'sso.callback'
SSO_SAML_ACS = 'sso.saml_acs'

bp = Blueprint("sso", __name__, url_prefix="/login/sso")


def _safe_signing_next() -> str:
    value = (request.args.get("next") or request.form.get("next") or "").strip()
    if value.startswith("/") and not value.startswith("//"):
        return value
    return ""


def _signing_fresh_instant(value, now=None) -> bool:
    from datetime import datetime, timedelta, timezone
    now = now or datetime.now(timezone.utc)
    if value is None:
        return False
    if isinstance(value, (int, float)):
        instant = datetime.fromtimestamp(value, tz=timezone.utc)
    elif isinstance(value, datetime):
        instant = (value if value.tzinfo is not None
                   else value.replace(tzinfo=timezone.utc))
    else:
        return False
    instant = instant.astimezone(timezone.utc)
    return (instant <= now + timedelta(seconds=60)
            and now - instant <= timedelta(minutes=5))


def _store_signing_proof(method: str, provider_id: str, instant, user_id=None) -> None:
    from datetime import timezone
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    session["signature_auth_method"] = method
    session["signature_auth_provider_id"] = provider_id
    session["signature_auth_user_id"] = user_id
    session["signature_auth_time"] = instant.astimezone(timezone.utc).isoformat()


def _clear_signing_proof() -> None:
    for key in ("signature_auth_method", "signature_auth_provider_id",
                "signature_auth_user_id", "signature_auth_time"):
        session.pop(key, None)


def _signing_unavailable_flash() -> None:
    flash("The identity provider did not prove a fresh authentication within "
          "the last five minutes. Electronic signing is unavailable for this "
          "provider session; the action was not performed unsigned.", "error")


def _signing_redirect_target(fallback_endpoint=MAIN_DASHBOARD) -> str:
    target = _safe_signing_next()
    return target or url_for(fallback_endpoint)


def _provider(provider_id: str) -> SsoProvider:
    p = db.session.get(SsoProvider, provider_id)
    if p is None or p.type != "oidc" or not p.enabled:
        abort(404)
    return p


@bp.route("/<provider_id>", methods=["GET"])
def initiate(provider_id: str):
    p = _provider(provider_id)
    doc = discover(p.issuer)
    verifier, challenge = generate_pkce()
    state, nonce = generate_state(), generate_nonce()
    session["sso_pending"] = {
        "provider_id": p.id, "verifier": verifier,
        "state": state, "nonce": nonce,
    }
    redirect_uri = url_for(SSO_CALLBACK, _external=True)
    return redirect(build_authorization_url(
        doc["authorization_endpoint"], p.client_id, redirect_uri,
        state, nonce, challenge))


@bp.route("/signing/oidc/<provider_id>", methods=["GET"])
def signing_oidc_initiate(provider_id: str):
    """Start a forced-fresh OIDC authentication solely for signing.

    The normal login route remains unchanged. This flow carries a marker in
    the server-side pending state so the callback stores provider auth_time
    proof for at most one subsequent signing ceremony instead of treating an
    ordinary SSO session as sufficient.
    """
    from flask_login import current_user
    if not current_user.is_authenticated:
        abort(401)
    p = _provider(provider_id)
    doc = discover(p.issuer)
    verifier, challenge = generate_pkce()
    state, nonce = generate_state(), generate_nonce()
    session["sso_pending"] = {
        "provider_id": p.id, "verifier": verifier,
        "state": state, "nonce": nonce,
        "signing_reauth": True,
        "signing_user_id": current_user.id,
        "signing_next": _safe_signing_next(),
    }
    redirect_uri = url_for(SSO_CALLBACK, _external=True)
    return redirect(build_authorization_url(
        doc["authorization_endpoint"], p.client_id, redirect_uri,
        state, nonce, challenge, force_fresh=True))


def _oidc_client_secret(p) -> str:
    from .secrets_store import read_secret
    try:
        return read_secret(_flask_app(), p.secret_ref) if p.secret_ref else ""
    except Exception:
        return ""


def _validated_oidc_identity(doc, p, pending, code):
    tokens = exchange_code(doc["token_endpoint"], code, p.client_id,
                           _oidc_client_secret(p),
                           url_for(SSO_CALLBACK, _external=True),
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
    return identity, claims


def _oidc_user(identity, signing_reauth=False, signing_user_id=None):
    from .models import Role
    from .sso_linking import (find_user_by_identity, provision_user,
                              update_profile)
    user = find_user_by_identity(identity.issuer, identity.subject)
    if signing_reauth and (user is None or user.id != signing_user_id):
        abort(403)
    if user is None:
        user = provision_user(identity.issuer, identity.subject,
                              identity.email, identity.display_name,
                              Role.TESTER)  # default least privilege;
        # mapping evaluation (S1 follow-up) re-assigns per claims
    else:
        ei = user.external_identities[0]
        update_profile(ei, identity.email, identity.display_name)
    db.session.commit()
    return user


def _establish_sso_session(user, p) -> None:
    from flask_login import login_user
    login_user(user)
    # session revocation control: load_user rejects sessions without the
    # user's current version — the password/LDAP paths set this at login,
    # and the SAML ACS must too or every SAML session is silently anonymous
    session["session_version"] = user.session_version
    from .models import record_audit
    record_audit(user.username, "login.saml_success", f"provider {p.name}")
    db.session.commit()


def _oidc_signing_target(signing_reauth, claims, p, user, signing_next) -> str:
    target = url_for(MAIN_DASHBOARD)
    if not signing_reauth:
        return target
    raw_auth_time = claims.get("auth_time")
    if _signing_fresh_instant(raw_auth_time):
        from datetime import datetime, timezone
        _store_signing_proof(
            "oidc", p.id,
            datetime.fromtimestamp(float(raw_auth_time), tz=timezone.utc),
            user_id=user.id)
        flash("Fresh identity-provider authentication captured for one "
              "electronic signature.", "info")
    else:
        _clear_signing_proof()
        _signing_unavailable_flash()
    if signing_next.startswith("/") and not signing_next.startswith("//"):
        target = signing_next
    return target


@bp.route("/callback", methods=["GET"])
def callback():
    pending = session.pop("sso_pending", None)
    if pending is None:
        abort(400)
    signing_reauth = bool(pending.get("signing_reauth"))
    signing_user_id = pending.get("signing_user_id")
    signing_next = pending.get("signing_next") or ""
    p = _provider(pending["provider_id"])
    doc = discover(p.issuer)
    if request.args.get("error"):
        abort(401)
    code = request.args.get("code", "")
    if not code:
        abort(400)

    identity, claims = _validated_oidc_identity(doc, p, pending, code)
    user = _oidc_user(identity, signing_reauth, signing_user_id)
    _establish_sso_session(user, p)
    target = _oidc_signing_target(
        signing_reauth, claims, p, user, signing_next)
    resp = redirect(target)
    resp.delete_cookie("saml_flow", path=LOGIN_SSO_SAML)
    return resp


@bp.route("/saml/<provider_id>", methods=["GET"])
def saml_initiate(provider_id: str):
    """SP-initiated SAML login: build an unsigned AuthnRequest (v1 scope —
    signing optional per SAML-core; IdPs requiring signed requests are a
    documented non-goal), keep the request id in the server-side session
    for the InResponseTo correlation, redirect to the IdP."""
    p = db.session.get(SsoProvider, provider_id)
    if p is None or p.type != "saml" or not p.enabled:
        abort(404)
    if not p.saml_idp_sso_url or not p.saml_sp_entity_id:
        abort(503)  # provider present but not yet fully configured —
        # a 404 here would misreport it as absent
    from .saml_authn import (build_authn_request_xml, build_redirect_url,
                             generate_request_id)
    request_id = generate_request_id()
    acs_url = url_for(SSO_SAML_ACS, _external=True)
    xml = build_authn_request_xml(request_id, p.saml_sp_entity_id, acs_url)
    session["sso_pending"] = {
        "provider_id": p.id, "saml_request_id": request_id,
    }
    # The session cookie is SameSite=Lax — browsers correctly refuse to
    # send it on the IdP's cross-site POST back to the ACS, so the pending
    # correlation cannot live in the session alone. Carry it in a dedicated
    # signed, SameSite=None flow cookie scoped to this single attempt:
    # HttpOnly, Secure, short-lived, single-use (cleared by the ACS). The
    # value is flask-signed so it cannot be forged, and it only ever
    # correlates — the security decision rests on the validated response.
    import json as _json
    from itsdangerous import URLSafeSerializer
    signer = URLSafeSerializer(_flask_app().secret_key, salt="saml-flow")
    flow = signer.dumps({"provider_id": p.id, "rid": request_id})
    resp = redirect(build_redirect_url(p.saml_idp_sso_url, xml))
    resp.set_cookie("saml_flow", flow, max_age=600, httponly=True,
                    secure=True, samesite="None", path=LOGIN_SSO_SAML)
    return resp


@bp.route("/signing/saml/<provider_id>", methods=["GET"])
def signing_saml_initiate(provider_id: str):
    """Start a ForceAuthn SAML authentication solely for signing."""
    from flask_login import current_user
    if not current_user.is_authenticated:
        abort(401)
    p = db.session.get(SsoProvider, provider_id)
    if p is None or p.type != "saml" or not p.enabled:
        abort(404)
    if not p.saml_idp_sso_url or not p.saml_sp_entity_id:
        abort(503)
    from .saml_authn import (build_authn_request_xml, build_redirect_url,
                             generate_request_id)
    request_id = generate_request_id()
    acs_url = url_for(SSO_SAML_ACS, _external=True)
    xml = build_authn_request_xml(request_id, p.saml_sp_entity_id, acs_url,
                                  force_fresh=True)
    import json as _json  # noqa: F401 — parity with the normal flow payload
    from itsdangerous import URLSafeSerializer
    signer = URLSafeSerializer(_flask_app().secret_key, salt="saml-flow")
    flow = signer.dumps({
        "provider_id": p.id, "rid": request_id,
        "signing": True, "signing_user_id": current_user.id,
        "next": _safe_signing_next(),
    })
    resp = redirect(build_redirect_url(p.saml_idp_sso_url, xml))
    resp.set_cookie("saml_flow", flow, max_age=600, httponly=True,
                    secure=True, samesite="None", path=LOGIN_SSO_SAML)
    return resp


def _pending_saml_flow():
    import json as _json  # noqa: F401 — retained for parity with the flow payload
    from itsdangerous import URLSafeSerializer, BadSignature
    raw_flow = request.cookies.get("saml_flow")
    if not raw_flow:
        return None
    signer = URLSafeSerializer(_flask_app().secret_key, salt="saml-flow")
    try:
        data = signer.loads(raw_flow, max_age=600)
        return {"provider_id": data.get("provider_id"),
                "saml_request_id": data.get("rid"),
                "signing_reauth": bool(data.get("signing")),
                "signing_user_id": data.get("signing_user_id"),
                "signing_next": data.get("next") or ""}
    except BadSignature:
        return None


def _decode_saml_response():
    import base64
    encoded = request.form.get("SAMLResponse", "")
    if not encoded:
        abort(400)
    try:
        return base64.b64decode(encoded, validate=True)
    except Exception:
        abort(400)


def _validated_saml_assertion(p, pending):
    payload = _decode_saml_response()
    from .saml_sp import SamlConfig, SamlError, validate_response
    config = SamlConfig(
        sp_entity_id=p.saml_sp_entity_id,
        acs_url=url_for(SSO_SAML_ACS, _external=True),
        idp_cert_pem=p.saml_idp_cert_pem,
    )
    try:
        return validate_response(
            payload, config,
            expected_in_response_to=pending["saml_request_id"])
    except SamlError:
        abort(401)


def _saml_attribute_values(p, assertion):
    import json as _json
    try:
        mapping = _json.loads(p.mapping_json or "{}")
    except ValueError:
        mapping = {}
    attrs = assertion.attributes or {}
    email = (attrs.get(mapping.get("email_attribute", "email")) or [""])
    display = (attrs.get(mapping.get("display_name_attribute", "displayName")) or [""])
    return (email[0] if isinstance(email, list) else str(email),
            (display[0] if isinstance(display, list) else str(display)))


def _saml_user(p, assertion):
    email, display = _saml_attribute_values(p, assertion)
    issuer = p.issuer or p.saml_sp_entity_id
    from .models import Role
    from .sso_linking import (find_user_by_identity, provision_user,
                              update_profile)
    user = find_user_by_identity(issuer, assertion.subject)
    if user is None:
        return provision_user(
            issuer, assertion.subject, email,
            display or assertion.subject,
            Role.TESTER)  # least privilege default;
        # mapping evaluation re-assigns per claims, same as OIDC/LDAP
    ei = user.external_identities[0]
    update_profile(ei, email, display)
    return user


@bp.route("/saml/acs", methods=["POST"])
def saml_acs():
    # NOTE: csrf-exempted at blueprint registration below — see module docstring
    """Assertion consumer service. The response is consumed ONLY through
    saml_sp.validate_response — no check is re-implemented or bypassed
    here. SP-initiated-only enforcement: without a pending request id in
    the session there is nothing a valid InResponseTo could match, so
    unsolicited (IdP-initiated) responses are structurally rejected."""
    pending = _pending_saml_flow()
    if pending is None or not pending.get("saml_request_id"):
        abort(400)
    p = db.session.get(SsoProvider, pending["provider_id"])
    if p is None or p.type != "saml" or not p.enabled:
        abort(404)
    assertion = _validated_saml_assertion(p, pending)
    user = _saml_user(p, assertion)
    if (pending.get("signing_reauth")
            and user.id != pending.get("signing_user_id")):
        db.session.rollback()
        abort(403)
    db.session.commit()
    from flask_login import login_user
    login_user(user)
    # session revocation control: load_user rejects sessions without the
    # user's current version — the password/LDAP paths set this at login,
    # and the SAML ACS must too or every SAML session is silently anonymous
    session["session_version"] = user.session_version
    from .models import record_audit
    record_audit(user.username, "login.saml_success", f"provider {p.name}")
    db.session.commit()
    target = url_for(MAIN_DASHBOARD)
    if pending.get("signing_reauth"):
        if _signing_fresh_instant(assertion.authn_instant):
            _store_signing_proof("saml", p.id, assertion.authn_instant,
                                 user_id=user.id)
            flash("Fresh identity-provider authentication captured for one "
                  "electronic signature.", "info")
        else:
            _clear_signing_proof()
            _signing_unavailable_flash()
        signing_next = pending.get("signing_next") or ""
        if signing_next.startswith("/") and not signing_next.startswith("//"):
            target = signing_next
    resp = redirect(target)
    resp.delete_cookie("saml_flow", path=LOGIN_SSO_SAML)
    return resp


@bp.route("/saml/metadata.xml", methods=["GET"])
def saml_metadata():
    """SP metadata document (S4 requirement) — the configuration artifact
    an IdP administrator imports. Entity id and ACS URL derive from the
    deployment, never from admin-entered free text beyond the configured
    entity id of the first enabled SAML provider."""
    from flask import Response
    p = (SsoProvider.query
         .filter_by(type="saml", enabled=True)
         .order_by(SsoProvider.created_at).first())
    entity_id = (p.saml_sp_entity_id if p and p.saml_sp_entity_id
                 else url_for("sso.saml_metadata", _external=True))
    acs_url = url_for(SSO_SAML_ACS, _external=True)
    from xml.sax.saxutils import escape
    doc = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"'
        f' entityID="{escape(entity_id)}">'
        '<md:SPSSODescriptor'
        ' AuthnRequestsSigned="false" WantAssertionsSigned="true"'
        ' protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
        '<md:NameIDFormat>urn:oasis:names:tc:SAML:2.0:nameid-format:persistent</md:NameIDFormat>'
        f'<md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"'
        f' Location="{escape(acs_url)}" index="0"/>'
        '</md:SPSSODescriptor>'
        '</md:EntityDescriptor>'
    )
    return Response(doc, mimetype="application/samlmetadata+xml")


def _ldap_service_password(p):
    from .secrets_store import read_secret
    try:
        return read_secret(_flask_app(), p.secret_ref) if p.secret_ref else ""
    except Exception:
        return ""


def _ldap_authenticate(p, bind_password, username, password):
    from .ldap_client import authenticate
    return authenticate(
        p.ldap_server_url, p.ldap_bind_dn, bind_password,
        p.ldap_base_dn, username, password,
        username_attr=p.ldap_user_attr or "sAMAccountName",
        subject_attr=p.directory_subject_attr or "objectGUID",
        starttls=bool(p.ldap_starttls))


def _ldap_identity_conflict(issuer, username, identity):
    from .models import User as _User
    conflict = _User.query.filter_by(username=username).first()
    if conflict is None:
        return False
    return any(
        ei.issuer == issuer and ei.subject != identity["subject"]
        for ei in conflict.external_identities)


def _ldap_user(issuer, username, identity):
    from .sso_linking import find_user_by_identity, provision_user, update_profile
    user = find_user_by_identity(issuer, identity["subject"])
    if user is not None:
        identity_row = user.external_identities[0]
        update_profile(identity_row, identity.get("email", ""),
                       identity.get("display_name", ""))
        return user, False
    if _ldap_identity_conflict(issuer, username, identity):
        return None, True
    from .models import Role
    return provision_user(
        issuer, identity["subject"], identity.get("email", ""),
        identity.get("display_name", "") or username, Role.TESTER), False


def _apply_ldap_role_mapping(p, username, user, identity):
    import json as _json
    try:
        mapping = _json.loads(p.mapping_json or "{}")
    except ValueError:
        mapping = {}
    if not (mapping.get("role_rules") or mapping.get("default_role")):
        return None, None
    from .sso_mapping import evaluate_mapping, MappingError
    try:
        result = evaluate_mapping(mapping, {"groups": identity.get("groups", [])})
    except MappingError as exc:
        return f"provider mapping is invalid: {exc}", 500
    if result.denied:
        from .models import record_audit as _ra
        _ra(username, "login.ldap_denied_by_mapping", f"provider {p.name}")
        db.session.commit()
        return ("no mapping rule matched your directory groups — access "
                "denied by provider policy"), 403
    from .models import Role as _Role
    new_role = _Role(result.role.lower()) if result.role else user.role
    if new_role != user.role:
        user.role = new_role
        db.session.commit()
    return None, None


@bp.route("/ldap/<provider_id>", methods=["GET", "POST"])
def ldap_login(provider_id: str):
    """LDAP username/password login. Unlike OIDC there is no browser redirect:
    the user authenticates with a direct bind through the configured provider.
    Identity resolution is the same (issuer, subject) pair — imported users
    land on their imported account, never a duplicate."""
    from flask import render_template
    p = db.session.get(SsoProvider, provider_id)
    if p is None or p.type != "ldap" or not p.enabled:
        abort(404)
    if request.method == "GET":
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p)
    return _ldap_login_post(p)


def _ldap_login_post(p: SsoProvider):
    from flask import flash, render_template
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not username or not password:
        flash("username and password are required", "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), 401

    # Direct-bind LDAP is the same online password-guessing surface as the
    # local login form, so it shares the sliding per-account limiter and
    # never reaches the directory once the account is throttled.
    from .bootstrap import rate_limit_exceeded, reset_attempts
    # LDAP login-name matching is commonly case-insensitive even though the
    # limiter map is exact-string keyed. Canonicalise the rate-limit identity
    # so Alice/alICE cannot bypass throttling while targeting one account.
    rate_limit_username = username.casefold()
    if rate_limit_exceeded(rate_limit_username):
        from .models import record_audit
        record_audit(username, "login.rate_limited",
                     f"ldap provider {p.name}")
        flash("Too many attempts. Try again shortly.", "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), 429

    bind_password = _ldap_service_password(p)
    if p.secret_ref and not bind_password:
        flash("the provider service credential is unavailable — contact an "
              "administrator", "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), 503

    from .ldap_client import LdapError
    try:
        identity = _ldap_authenticate(p, bind_password, username, password)
    except LdapError as exc:
        msg = str(exc)
        # Never log or flash the password; LdapError messages carry no secrets.
        safe = "invalid username or password" if "bind" in msg.lower() or "rejected" in msg.lower() else msg
        from .models import record_audit
        record_audit(username, "login.ldap_failure", f"provider {p.name}")
        flash(safe, "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), 401

    issuer = p.issuer or p.ldap_server_url
    user, conflict = _ldap_user(issuer, username, identity)
    if conflict:
        flash(
            "this directory account no longer matches its stored "
            "identity binding — the provider subject-correlation "
            "configuration appears to have changed. Login is refused "
            "rather than duplicating your account; an administrator "
            "must review the identity binding explicitly.", "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), 403
    db.session.commit()
    if not user.is_active:
        flash("this account is disabled", "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), 403

    error, status = _apply_ldap_role_mapping(p, username, user, identity)
    if error:
        flash(error, "error")
        return render_template(AUTH_LDAP_LOGIN_HTML, provider=p), status

    from flask_login import login_user
    reset_attempts(rate_limit_username)
    login_user(user)
    session["session_version"] = user.session_version
    from .models import record_audit
    record_audit(user.username, "login.ldap_success", f"provider {p.name}")
    db.session.commit()
    return redirect(url_for(MAIN_DASHBOARD))


def _flask_app():
    from flask import current_app
    return current_app._get_current_object()


# The ACS endpoint must be exempt from CSRFProtect: a SAML response POST
# originates at the external IdP and can never carry a same-site form
# token. Login-CSRF is instead defeated structurally — the response is
# accepted only when its InResponseTo matches a server-side pending
# request this session initiated (SP-initiated-only), the assertion is
# signature-validated against the configured IdP certificate, and
# audience/destination/recipient/expiry are enforced by saml_sp. This is
# the standard SAML ACS pattern.
from .extensions import csrf as _csrf
_csrf.exempt(saml_acs)
