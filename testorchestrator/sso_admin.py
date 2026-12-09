"""Admin UI for SSO/authentication configuration (owner-visible gap fix).

Honesty contract: only providers whose login flow actually works end to
end may be created/enabled here. OIDC is the working provider in this
build (initiation + callback live in sso_routes). SAML carries only the
assertion-validation core — no wired login flow — and LDAP is not
started; the UI says so plainly instead of offering dead configuration.
"""
import json

from flask import (Blueprint, flash, redirect, render_template, request,
                   session, url_for)

from .extensions import db
from .models import Role
from .sso import SsoProvider
from .sso_guard import get_enforce_sso, set_enforce_sso, BreakGlassError
from .security import role_required

SSO_ADMIN_PROVIDERS = 'sso_admin.providers'
UNKNOWN_PROVIDER = 'unknown provider'
SSO_ADMIN_EDIT = 'sso_admin.edit'

sso_admin_bp = Blueprint("sso_admin", __name__, url_prefix="/system/sso")

# type -> (label, creatable, honest status note)
PROVIDER_KINDS = {
    "oidc": ("OpenID Connect", True,
             "working — initiation, callback and mapping are live"),
    "saml": ("SAML 2.0", True,
             "working — SP-initiated login, ACS validation and mapping are "
             "live; unsigned AuthnRequests only (v1), persistent NameID "
             "required"),
    "ldap": ("LDAP / Active Directory", True,
             "working — bind authentication and directory import are live; "
             "live-server verification pending"),
}


# S2 presets — configuration validation, not code. A preset constrains the
# issuer to the real provider's shape so a mis-typed issuer is caught at
# save time rather than at first login.
PRESETS = {
    "generic": {"pattern": None,
                "hint": "any OIDC-compliant issuer URL"},
    "entra": {"pattern": r"^https://login\.microsoftonline\.com/[0-9a-fA-F-]{36}/v2\.0$",
              "hint": "https://login.microsoftonline.com/<tenant-id>/v2.0 — "
                      "the tenant GUID, not the domain name; register the "
                      "redirect URI <app>/login/sso/callback in Entra"},
    "google": {"pattern": r"^https://accounts\.google\.com$",
               "hint": "https://accounts.google.com — Google issues exactly "
                       "this issuer; configure the redirect URI in the Google "
                       "Cloud console OAuth client"},
}


def _secrets_names():
    from .secrets_store import list_secret_meta
    try:
        return sorted(m["name"] for m in list_secret_meta())
    except Exception:
        return []


@sso_admin_bp.route("/", methods=["GET"])
@role_required(Role.ADMIN)
def providers():
    rows = SsoProvider.query.order_by(SsoProvider.created_at).all()
    return render_template(
        "system/sso_providers.html", providers=rows,
        kinds=PROVIDER_KINDS, enforce=get_enforce_sso())


@sso_admin_bp.route("/new", methods=["POST"])
@role_required(Role.ADMIN)
def create():
    ptype = request.form.get("type", "")
    kind = PROVIDER_KINDS.get(ptype)
    if kind is None:
        flash("unknown provider type", "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    if not kind[1]:
        flash(f"{kind[0]} cannot be configured yet: {kind[2]}", "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    name = request.form.get("name", "").strip()
    if not name:
        flash("provider name is required", "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    if SsoProvider.query.filter_by(name=name).first():
        flash(f"a provider named {name!r} already exists", "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    p = SsoProvider(type=ptype, name=name, enabled=False)
    db.session.add(p)
    db.session.commit()
    flash(f"provider {name!r} created — finish its configuration below; "
          "it stays disabled until you enable it", "success")
    return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))


@sso_admin_bp.route("/<provider_id>", methods=["GET", "POST"])
@role_required(Role.ADMIN)
def edit(provider_id):
    p = db.session.get(SsoProvider, provider_id)
    if p is None:
        flash(UNKNOWN_PROVIDER, "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    if request.method == "POST":
        p.issuer = request.form.get("issuer", "").strip()
        p.client_id = request.form.get("client_id", "").strip()
        p.preset = request.form.get("preset", "generic").strip()
        if p.preset not in PRESETS:
            p.preset = "generic"
        issuer = request.form.get("issuer", "").strip()
        import re as _re
        pat = PRESETS[p.preset]["pattern"]
        if pat and issuer and not _re.match(pat, issuer):
            flash(f"issuer does not match the {p.preset} preset shape — "
                  f"expected: {PRESETS[p.preset]['hint']}", "error")
            return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
        secret_ref = request.form.get("secret_ref", "").strip()
        if secret_ref and secret_ref not in _secrets_names():
            flash(f"no credential named {secret_ref!r} — store it under "
                  "System → Credentials first; the client secret is never "
                  "saved here directly", "error")
            return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
        p.secret_ref = secret_ref
        dir_type = request.form.get("directory_type", "").strip()
        allowed_dir_types = {"", "scim"} | ({"ldap"} if p.type == "ldap" else set())
        if dir_type not in allowed_dir_types:
            flash(f"unknown directory type {dir_type!r}", "error")
            return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
        p.directory_type = dir_type
        p.directory_url = request.form.get("directory_url", "").strip()
        dir_secret = request.form.get("directory_secret_ref", "").strip()
        if dir_secret and dir_secret not in _secrets_names():
            flash(f"no credential named {dir_secret!r} — store the SCIM "
                  "bearer token under System → Credentials first", "error")
            return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
        p.directory_secret_ref = dir_secret
        p.directory_subject_attr = (
            request.form.get("directory_subject_attr", "").strip() or "externalId")
        if dir_type == "scim" and (not p.directory_url or not dir_secret):
            flash("a SCIM directory connection needs both the base URL and "
                  "the bearer-token credential — saved as incomplete; user "
                  "discovery stays unavailable until both are set", "error")
        if p.type == "ldap":
            if dir_type == "ldap":
                # LDAP discovery deliberately reuses the already-configured
                # login connection and service credential; the SCIM URL/token
                # fields are not a second LDAP configuration.
                p.directory_url = request.form.get("ldap_server_url", "").strip()
                p.directory_secret_ref = secret_ref
            new_subject_attr = (
                request.form.get("directory_subject_attr", "").strip() or "objectGUID")
            correlation_changed = (
                (p.directory_subject_attr or "") != new_subject_attr)
            if correlation_changed:
                from .sso import ExternalIdentity
                issuer = p.issuer or p.ldap_server_url
                bound = ExternalIdentity.query.filter_by(issuer=issuer).count()
                if bound and request.form.get("acknowledge_correlation_change") != "yes":
                    flash(
                        f"refusing to change the subject attribute: {bound} "
                        "identity binding(s) exist for this provider. Changing "
                        "correlation would strand them and duplicate accounts "
                        "at next login. Tick the acknowledgment checkbox only "
                        "after reviewing every binding.", "error")
                    return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
            p.ldap_server_url = request.form.get("ldap_server_url", "").strip()
            p.ldap_base_dn = request.form.get("ldap_base_dn", "").strip()
            p.ldap_bind_dn = request.form.get("ldap_bind_dn", "").strip()
            p.ldap_user_attr = (request.form.get("ldap_user_attr", "").strip()
                                or "sAMAccountName")
            p.ldap_starttls = request.form.get("ldap_starttls") == "yes"
            # the issuer defaults to the server URL — the stable identity
            # namespace shared by import and login.
            if not p.issuer:
                p.issuer = p.ldap_server_url
        if p.type == "saml":
            p.saml_idp_sso_url = request.form.get("saml_idp_sso_url", "").strip()
            p.saml_sp_entity_id = request.form.get("saml_sp_entity_id", "").strip()
            cert = request.form.get("saml_idp_cert_pem", "").strip()
            if cert and "BEGIN CERTIFICATE" not in cert:
                flash("the IdP signing certificate must be PEM-encoded "
                      "(-----BEGIN CERTIFICATE-----) — paste the public "
                      "certificate, never a private key", "error")
                return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
            if cert:
                # the certificate must actually parse — a malformed PEM
                # stored here would surface only as an unexplained 401 at
                # login time. Validate at configuration time instead.
                from cryptography import x509 as _x509
                try:
                    _x509.load_pem_x509_certificate(cert.encode())
                except Exception:
                    flash("the IdP signing certificate does not parse as a "
                          "valid PEM x509 certificate — check for missing or "
                          "blank lines in the pasted text", "error")
                    return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
            if cert and "PRIVATE KEY" in cert:
                flash("private key material must never be stored here — the "
                      "IdP signing certificate is public information; paste "
                      "the certificate only", "error")
                return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
            p.saml_idp_cert_pem = cert
            if p.type == "saml" and not p.issuer:
                p.issuer = p.saml_sp_entity_id
        db.session.commit()
        flash("provider configuration saved", "success")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    try:
        mapping = json.loads(p.mapping_json or "{}")
    except json.JSONDecodeError:
        mapping = {}
    return render_template(
        "system/sso_provider_edit.html", p=p, kinds=PROVIDER_KINDS,
        preset_hints={k: v["hint"] for k, v in PRESETS.items()},
        secrets_names=_secrets_names(), mapping=mapping,
        mapping_text=json.dumps(mapping, indent=2) if mapping else "",
        enforce=get_enforce_sso())


@sso_admin_bp.route("/<provider_id>/toggle", methods=["POST"])
@role_required(Role.ADMIN)
def toggle(provider_id):
    p = db.session.get(SsoProvider, provider_id)
    if p is None:
        flash(UNKNOWN_PROVIDER, "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    if not p.enabled:
        missing = []
        if p.type == "ldap":
            if not p.ldap_server_url:
                missing.append("LDAP server URL")
            if not p.ldap_base_dn:
                missing.append("base DN")
            if not p.secret_ref:
                missing.append("service-account credential reference")
        elif p.type == "saml":
            if not p.saml_idp_sso_url:
                missing.append("IdP single-sign-on URL")
            if not p.saml_sp_entity_id:
                missing.append("SP entity id")
            if not p.saml_idp_cert_pem:
                missing.append("IdP signing certificate")
        else:
            if not p.issuer:
                missing.append("issuer URL")
            if not p.client_id:
                missing.append("client id")
            if not p.secret_ref:
                missing.append("client-secret credential reference")
        if missing:
            flash("cannot enable — missing: " + ", ".join(missing), "error")
            return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    p.enabled = not p.enabled
    db.session.commit()
    flash(f"provider {p.name!r} "
          f"{'enabled — it now appears on the login page' if p.enabled else 'disabled'}",
          "success")
    return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))


@sso_admin_bp.route("/<provider_id>/preview", methods=["POST"])
@role_required(Role.ADMIN)
def preview(provider_id):
    """Mandatory mapping preview: evaluate the draft mapping against the
    admin's sample claims, show the outcome, and issue the session-bound
    token without which saving is impossible (S-G1 contract)."""
    from . import sso_mapping as sm
    p = db.session.get(SsoProvider, provider_id)
    if p is None:
        flash(UNKNOWN_PROVIDER, "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    try:
        mapping = json.loads(request.form.get("mapping_json", "") or "{}")
    except json.JSONDecodeError as exc:
        flash(f"mapping JSON invalid: {exc}", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    try:
        claims = json.loads(request.form.get("claims_json", "") or "{}")
    except json.JSONDecodeError as exc:
        flash(f"sample-claims JSON invalid: {exc}", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    try:
        result = sm.evaluate_mapping(mapping, claims)
    except sm.MappingError as exc:
        flash(f"mapping invalid: {exc}", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    sid = session.get("_id", "") or session.setdefault("_id", __import__("os").urandom(8).hex())
    token = sm.issue_preview_token(mapping, claims, session_id=sid)
    # carry the exact payload in the session — saving re-validates both
    session["sso_preview"] = {
        "provider_id": p.id, "mapping": mapping, "claims": claims,
        "token": token,
    }
    if result.denied:
        outcome = "DENIED"
    else:
        outcome = f"role {result.role!r}"
        if result.matched_rule:
            outcome += f" via rule {result.matched_rule!r}"
        else:
            outcome += " (default)"
    flash(f"preview outcome for the sample claims: {outcome}"
          + (f" — {result.note}" if result.note else "")
          + ". Review it; only this exact mapping can now be saved.",
          "success" if not result.denied else "warning")
    return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))


@sso_admin_bp.route("/<provider_id>/mapping", methods=["POST"])
@role_required(Role.ADMIN)
def save_mapping(provider_id):
    from . import sso_mapping as sm
    p = db.session.get(SsoProvider, provider_id)
    if p is None:
        flash(UNKNOWN_PROVIDER, "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    staged = session.get("sso_preview") or {}
    if staged.get("provider_id") != p.id:
        flash("no preview in this session — evaluate the mapping with "
              "sample claims first; saving without a preview is refused "
              "by design", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    try:
        mapping = json.loads(request.form.get("mapping_json", "") or "{}")
    except json.JSONDecodeError as exc:
        flash(f"mapping JSON invalid: {exc}", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    try:
        sm.verify_preview_token(
            staged["token"], mapping, staged["claims"],
            session_id=session.get("_id", ""))
    except sm.MappingError as exc:
        flash(f"save refused: {exc}", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    if mapping != staged["mapping"]:
        flash("save refused: the submitted mapping differs from what was "
              "previewed — preview exactly what you intend to save", "error")
        return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))
    p.mapping_json = json.dumps(mapping, sort_keys=True)
    db.session.commit()
    session.pop("sso_preview", None)
    flash("mapping saved — it re-evaluates at every SSO login and "
          "overwrites local role/project edits (IdP is authoritative)",
          "success")
    return redirect(url_for(SSO_ADMIN_EDIT, provider_id=p.id))


@sso_admin_bp.route("/enforce", methods=["POST"])
@role_required(Role.ADMIN)
def enforce():
    want = request.form.get("enforce") == "1"
    try:
        set_enforce_sso(want)
    except BreakGlassError as exc:
        flash(str(exc), "error")
        return redirect(url_for(SSO_ADMIN_PROVIDERS))
    flash("enforce-SSO " + ("enabled — local logins other than the "
                            "break-glass admin are refused"
                            if want else "disabled"), "success")
    return redirect(url_for(SSO_ADMIN_PROVIDERS))
