"""Admin -> System -> Network & certificates (v1.8 §3–§5).

All mutations are Admin-only, validated, staged through the Caddy renderer,
audited without secrets, and recoverable via previous_good_config.
"""

import os
import re
import sys
import json
from datetime import datetime, timedelta, timezone

from flask import (Response, abort, current_app, flash, redirect,
                   render_template, request, send_file, url_for)
from flask_login import current_user, login_required

from ..audit import record_page_view
from ..branding import PRODUCT_DISPLAY_NAME
from .. import audit_catalogue as audit_events
from ..extensions import db
from ..install_identity import (
    LINUX_RESTART_HELPER_PREFIX, LINUX_SERVICE_FILES,
    WINDOWS_RESTART_HELPER_PREFIX, WINDOWS_TASKS)

from .. import settings as settings_mod
from ..netconf import (NetApplyError, apply_config, network_config_snapshot,
                       rollback_config)
from ..certs import (CertificateError, generate_local, import_pem)
from .. import dispatch
from ..models import Role, record_audit
from ..network import (ValidationError, access_links, check_port_conflicts,
                       detect_address_candidates, parse_host,
                       port_needs_privilege, validate_port)
from ..security import role_required
from . import system_bp
from .forms import (AddressForm, ApplyForm, GenerateCertForm, ImportCertForm,
                    PortsForm, ResetForm, RunnerForm, RuntimeForm, SecretForm,
                    UserForm, UserTimezoneForm)

SYSTEM_ADD_RUNTIME_WIZARD = 'system.add_runtime_wizard'
SYSTEM_INTEGRATIONS_PAGE = 'system.integrations_page'
SYSTEM_INFRASTRUCTURE = 'system.infrastructure'
SYSTEM_REPORTING_PAGE = 'system.reporting_page'
SYSTEM_SYSTEM_HEALTH = 'system.system_health'
SYSTEM_BACKUP_PAGE = 'system.backup_page'
SYSTEM_USER_ACCESS = 'system.user_access'
RUNNER_CREATED = 'runner.created'
SYSTEM_NETWORK = 'system.network'
SYSTEM_SECRETS = 'system.secrets'
SYSTEM_USERS = 'system.users'
SYSTEM_AUDIT_SETTINGS = 'system.audit_settings'
OPERATIONAL_CONFIG_EVENT = 'operational.config_event'
SYSTEM_ALARMS_FRAGMENT = '#system-alarms'
SYSTEM_VALIDATION_OVERVIEW = 'system.validation_overview'
SYSTEM_VALIDATION_PERIODIC_DETAIL = 'system.validation_periodic_detail'


def _one_time_secret_page(title, fields, return_endpoint):
    """Render a newly minted credential in the POST response only.

    Flask's default session is a signed client-side cookie, so one-time
    secrets must never travel through ``flash()`` during a redirect.
    """
    return render_template(
        "system/one_time_secret.html", title=title, fields=fields,
        return_url=url_for(return_endpoint))


def _runtime_cred_ref_error(ref: str):
    """Server-side guard for runtime credential_ref fields: the named
    secret must exist and be kind 'runtime' — a git/ssh/buildbot
    secret selected here can never work for KRE invocation, so the
    form rejects it rather than letting dispatch fail later.
    Returns the error text, or "" when the ref is usable/empty."""
    ref = (ref or "").strip()
    if not ref:
        return ""
    from ..execution import SecretRef
    row = SecretRef.query.filter_by(name=ref).first()
    if row is None:
        return (f"credential reference {ref!r} does not exist — "
                "create it under Secrets (kind 'runtime')")
    if row.kind != "runtime":
        return (f"credential {ref!r} is a {row.kind!r}-kind secret — "
                "choose a 'runtime' secret for KRE invocation")
    return ""


def _runtime_license_ref_error(ref: str):
    """Server-side guard for offline-license refs: the named secret
    must exist and be kind 'license' — each entry holds one genuine
    Katalon-issued .lic file body. Returns error text or ""."""
    ref = (ref or "").strip()
    if not ref:
        return ""
    from ..execution import SecretRef
    row = SecretRef.query.filter_by(name=ref).first()
    if row is None:
        return (f"license reference {ref!r} does not exist — "
                "create it under Secrets (kind 'license')")
    if row.kind != "license":
        return (f"license reference {ref!r} is a {row.kind!r}-kind "
                "secret — choose a 'license' secret")
    return ""


def _license_refs_from_form() -> tuple:
    """Parse + validate the license_refs form field (comma/newline
    separated names). Returns (json_str, first_error)."""
    import json as _json
    raw = (request.form.get("license_refs") or "") \
        .replace("\r", ",").replace("\n", ",")
    names = [n.strip() for n in raw.split(",") if n.strip()]
    for n in names:
        err = _runtime_license_ref_error(n)
        if err:
            return "[]", err
    return _json.dumps(names), ""


def _license_org_id_from_form() -> tuple:
    from ..adapters.kre import validate_org_id
    org_id = (request.form.get("license_org_id") or "").strip()
    return org_id, validate_org_id(org_id)


def _address_form(candidates, **kwargs):
    """Build an address form with the same detected choices the page renders."""
    form = AddressForm(**kwargs)
    form.candidate.choices = [(c.address, c.address) for c in candidates]
    return form


def _context():
    settings = settings_mod.all_settings()
    candidates = detect_address_candidates()
    return {
        "settings": settings,
        "links": access_links(settings),
        "candidates": candidates,
        "multi_candidate": len(candidates) > 1,
        "address_form": _address_form(
            candidates,
            external_enabled=settings["external_enabled"],
            external_host=settings["external_host"],
        ),
        "ports_form": PortsForm(
            https_port=settings["https_port"],
            http_port=settings["http_port"],
            internal_app_port=settings["internal_app_port"],
            http_mode=settings["http_mode"],
        ),
        "generate_form": GenerateCertForm(),
        "import_form": ImportCertForm(),
        "apply_form": ApplyForm(),
        "cert_meta": settings.get("certificate_public_metadata") or {},
        "cert_dir": current_app.config["CERT_DIR"],
    }


def _san_choices(settings):
    """Hosts offered for SAN coverage: local aliases + external if enabled."""
    hosts = ["localhost", "127.0.0.1", "::1", settings["local_host"]]
    if settings["external_enabled"] and settings["external_host"]:
        hosts.append(settings["external_host"])
    seen, out = set(), []
    for h in hosts:
        if h and h not in seen:
            seen.add(h)
            out.append((h, h))
    return out


def _submitted_configuration_reason():
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason)
    try:
        return require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return None


def _write_network_settings_change(event, detail, before: dict, updates: dict,
                                   reason: str) -> None:
    """Commit network settings and their mandatory audit row atomically."""
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, event, detail, event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="settings", object_id="network", reason=reason,
        changes={key: {"old": before.get(key), "new": value}
                 for key, value in updates.items()},
        enforce_reason=True)
    db.session.commit()


def _apply_and_report(previous_settings=None):
    """Stage + validate + apply rendered Caddy config; flash the result."""
    try:
        result = apply_config(current_app, settings_mod.all_settings(),
                              commit=False, previous_settings=previous_settings)
    except NetApplyError as exc:
        flash(f"Configuration NOT applied: {exc}. {exc.stderr}", "error")
        record_audit(
            current_user.username, "network.apply_failed", str(exc)[:200]
        )
        return False
    flash(f"Configuration applied (v{result['version']}).", "info")
    record_audit(current_user.username, "network.applied")
    return True


@system_bp.route("/network")
@role_required(Role.ADMIN)
def network():
    record_page_view(current_user.username, "network")
    ctx = _context()
    ctx["generate_form"].san_hosts.choices = _san_choices(ctx["settings"])
    ctx["generate_form"].san_hosts.data = [
        c[0] for c in ctx["generate_form"].san_hosts.choices
    ]
    return render_template("system/network.html", **ctx)


@system_bp.route("/network/address", methods=["POST"])
@role_required(Role.ADMIN)
def save_address():
    form = _address_form(detect_address_candidates())
    if not form.validate_on_submit():
        flash("Invalid address settings.", "error")
        return redirect(url_for(SYSTEM_NETWORK))

    updates = {"external_enabled": bool(form.external_enabled.data)}
    if form.external_enabled.data:
        # A chosen candidate or an Admin-typed value; both are validated as
        # plain host/IP (no URLs, no implicit public-IP claims).
        chosen = form.candidate.data or form.external_host.data
        try:
            updates["external_host"] = parse_host(chosen)
        except ValidationError as exc:
            flash(f"External address rejected: {exc}", "error")
            return redirect(url_for(SYSTEM_NETWORK))
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_NETWORK))
    before = {key: settings_mod.get(key) for key in updates}
    network_before = network_config_snapshot(settings_mod.all_settings())
    settings_mod.update(updates, commit=False)
    _write_network_settings_change(
        "network.address",
        f"external_enabled={updates['external_enabled']} "
        f"external_host={updates.get('external_host', '')}",
        before, updates, reason)
    _apply_and_report(network_before)
    return redirect(url_for(SYSTEM_NETWORK))


@system_bp.route("/network/ports", methods=["POST"])
@role_required(Role.ADMIN)
def save_ports():
    form = PortsForm()
    if not form.validate_on_submit():
        flash("Invalid port settings (integers 1-65535 required).", "error")
        return redirect(url_for(SYSTEM_NETWORK))

    ports = {
        "https_port": validate_port(form.https_port.data, "HTTPS port"),
        "http_port": validate_port(form.http_port.data, "HTTP port"),
        "internal_app_port": validate_port(
            form.internal_app_port.data, "internal app port"
        ),
    }
    try:
        check_port_conflicts(ports)
    except ValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_NETWORK))

    for name, port in ports.items():
        if port_needs_privilege(port):
            flash(
                f"{name} {port} is privileged (<1024); Caddy needs "
                "CAP_NET_BIND_SERVICE or root.", "info"
            )
        # Probe runtime availability only for ports we are not already using.
        if name == "internal_app_port":
            continue

    updates = {**ports, "http_mode": form.http_mode.data}
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_NETWORK))
    before = {key: settings_mod.get(key) for key in updates}
    network_before = network_config_snapshot(settings_mod.all_settings())
    settings_mod.update(updates, commit=False)
    _write_network_settings_change(
        "network.ports",
        f"https={ports['https_port']} http={ports['http_port']} "
        f"internal={ports['internal_app_port']} mode={form.http_mode.data}",
        before, updates, reason)
    _apply_and_report(network_before)
    return redirect(url_for(SYSTEM_NETWORK))


@system_bp.route("/network/certificate/generate", methods=["POST"])
@role_required(Role.ADMIN)
def generate_certificate():
    settings = settings_mod.all_settings()
    form = GenerateCertForm()
    form.san_hosts.choices = _san_choices(settings)
    if not form.validate_on_submit():
        flash("Select at least one hostname/IP for SAN coverage.", "error")
        return redirect(url_for(SYSTEM_NETWORK))
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_NETWORK))

    try:
        meta = generate_local(
            form.san_hosts.data, current_app.config["CERT_DIR"]
        )
    except CertificateError as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_NETWORK))

    updates = {
        "certificate_mode": "local",
        "certificate_reference": "certs/fullchain.pem",
        "certificate_public_metadata": meta,
    }
    before = {key: settings_mod.get(key) for key in updates}
    network_before = network_config_snapshot(settings_mod.all_settings())
    settings_mod.update(updates, commit=False)
    # Sanitized audit: fingerprints/paths only, never key material.
    _write_network_settings_change(
        "cert.generated",
        f"fingerprint={meta['fingerprint_sha256']} sans={','.join(meta['sans'])}",
        before, updates, reason)
    _apply_and_report(network_before)
    flash(
        "Local CA generated. Browsers must trust the local CA certificate "
        "(download below and install into the client trust store — your "
        "explicit choice). The private key never leaves this server.",
        "info",
    )
    return redirect(url_for(SYSTEM_NETWORK))


@system_bp.route("/network/certificate/import", methods=["POST"])
@role_required(Role.ADMIN)
def import_certificate():
    settings = settings_mod.all_settings()
    advertised = (
        settings["external_host"]
        if settings["external_enabled"] and settings["external_host"]
        else settings["local_host"]
    )
    form = ImportCertForm()
    if not form.validate_on_submit():
        flash("Certificate and matching private key files are required.", "error")
        return redirect(url_for(SYSTEM_NETWORK))
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_NETWORK))

    cert_pem = form.certificate.data.read()
    key_pem = form.private_key.data.read()
    intermediates = (
        form.intermediates.data.read() if form.intermediates.data else b""
    )
    try:
        meta = import_pem(
            cert_pem, key_pem, advertised,
            intermediates_pem=intermediates,
            cert_dir=current_app.config["CERT_DIR"],
        )
    except CertificateError as exc:
        record_audit(current_user.username, "cert.import_rejected", str(exc)[:200])
        flash(f"Certificate rejected: {exc}", "error")
        return redirect(url_for(SYSTEM_NETWORK))

    updates = {
        "certificate_mode": "imported",
        "certificate_reference": "certs/fullchain.pem",
        "certificate_public_metadata": meta,
    }
    before = {key: settings_mod.get(key) for key in updates}
    network_before = network_config_snapshot(settings_mod.all_settings())
    settings_mod.update(updates, commit=False)
    _write_network_settings_change(
        "cert.imported",
        f"fingerprint={meta['fingerprint_sha256']} subject={meta['subject']}",
        before, updates, reason)
    _apply_and_report(network_before)
    flash(
        "Certificate stored. Trust still cannot be guaranteed for every "
        "client — imported certificates do not change CA trust on user "
        "devices.", "info",
    )
    return redirect(url_for(SYSTEM_NETWORK))


@system_bp.route("/network/apply", methods=["POST"])
@role_required(Role.ADMIN)
def apply():
    form = ApplyForm()
    if not form.validate_on_submit():
        flash("Invalid network apply request.", "error")
        return redirect(url_for(SYSTEM_NETWORK))
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_NETWORK))
    _apply_and_report()
    return redirect(url_for(SYSTEM_NETWORK))


@system_bp.route("/network/rollback", methods=["POST"])
@role_required(Role.ADMIN)
def rollback():
    form = ApplyForm()
    if not form.validate_on_submit():
        flash("Invalid network rollback request.", "error")
        return redirect(url_for(SYSTEM_NETWORK))
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_NETWORK))
    try:
        rollback_config(current_app, commit=False)
    except NetApplyError as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_NETWORK))
    record_audit(current_user.username, "network.rollback")
    flash("Rolled back to the last known good configuration.", "info")
    return redirect(url_for(SYSTEM_NETWORK))


@system_bp.route("/network/ca.pem")
@role_required(Role.ADMIN)
def download_ca():
    """Public CA certificate export (local mode). The private key is never
    offered as a download — this route only serves the public file."""
    if settings_mod.get("certificate_mode") != "local":
        flash("No locally generated CA exists.", "error")
        return redirect(url_for(SYSTEM_NETWORK))
    ca_path = current_app.config["CERT_DIR"] / "local-ca.pem"
    if not ca_path.exists():
        flash("Local CA file missing.", "error")
        return redirect(url_for(SYSTEM_NETWORK))
    return send_file(ca_path, as_attachment=True,
                     download_name="testorchestrator-local-ca.pem")


# ---------- audit foundation settings (GX-AUD-03) ----------

def _audit_catalogue_context():
    from ..audit_catalogue import BASE_MANDATORY_REASON_CODES, catalogue_rows
    from ..models import AuditReasonPolicy
    custom = {row.event_code for row in AuditReasonPolicy.query.all()}
    rows = []
    for row in catalogue_rows():
        base = row["code"] in BASE_MANDATORY_REASON_CODES
        added = row["code"] in custom
        rows.append(dict(row, base_mandatory=base, custom_mandatory=added,
                         effective_mandatory=base or added))
    return rows, sorted(custom)


@system_bp.route("/audit-settings")
@role_required(Role.ADMIN)
def audit_settings():
    rows, custom_codes = _audit_catalogue_context()
    try:
        from ..audit_integrity import integrity_display_status
        integrity = integrity_display_status()
    except Exception:
        integrity = None
    return render_template("system/audit_settings.html", catalogue=rows,
                           custom_codes=custom_codes, form=ApplyForm(),
                           integrity=integrity,
                           seal_external_path=settings_mod.get(
                               "audit_seal_external_path", ""))


@system_bp.route("/audit-settings/reasons", methods=["POST"])
@role_required(Role.ADMIN)
def audit_reason_policy_save():
    """Atomically change the administrator-extension reason policy.

    The configuration row and its audit record share one commit. A missing or
    short reason is refused before either is written; fixed-baseline rows are
    not represented in the table and therefore can never be removed.
    """
    from ..audit_catalogue import valid_catalogue_code
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    from ..models import AuditReasonPolicy
    ApplyForm().validate_on_submit()
    action = (request.form.get("action") or "").strip()
    code = (request.form.get("event_code") or "").strip()
    reason = (request.form.get("reason") or "").strip()
    if action not in {"add", "remove"} or not valid_catalogue_code(code):
        flash("Choose a valid audit-catalogue event code.", "error")
        return redirect(url_for(SYSTEM_AUDIT_SETTINGS))
    try:
        reason = require_valid_reason("audit.configuration_changed", reason)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_AUDIT_SETTINGS))
    row = db.session.get(AuditReasonPolicy, code)
    if action == "add":
        if row is None:
            row = AuditReasonPolicy(event_code=code,
                                    created_by_user_id=current_user.id)
            db.session.add(row)
        change = {"event_code": {"old": "", "new": code}}
        detail = f"mandatory reason added for {code}"
    else:
        if row is None:
            flash("That event code is not an administrator-added policy.", "error")
            return redirect(url_for(SYSTEM_AUDIT_SETTINGS))
        db.session.delete(row)
        change = {"event_code": {"old": code, "new": ""}}
        detail = f"mandatory reason addition removed for {code}"
    write_audit_record(
        current_user.username, "audit.configuration", detail,
        event_code="audit.configuration_changed",
        object_type="audit_configuration", object_id="mandatory-reasons",
        reason=reason, changes=change, enforce_reason=True)
    db.session.commit()
    flash("Audit reason configuration saved.", "info")
    return redirect(url_for(SYSTEM_AUDIT_SETTINGS))


@system_bp.route("/audit-settings/integrity", methods=["POST"])
@role_required(Role.ADMIN)
def audit_integrity_config_save():
    """Configure the administrator-selected external seal file anchor."""
    from pathlib import Path
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    ApplyForm().validate_on_submit()
    path = (request.form.get("external_file_path") or "").strip()
    reason = (request.form.get("reason") or "").strip()
    if path and not Path(path).is_absolute():
        flash("The external seal path must be empty or an absolute file path.", "error")
        return redirect(url_for(SYSTEM_AUDIT_SETTINGS))
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_SETTINGS_STORAGE_CHANGED, reason)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_AUDIT_SETTINGS))
    old = str(settings_mod.get("audit_seal_external_path", "") or "")
    settings_mod.set("audit_seal_external_path", path)
    write_audit_record(
        current_user.username, "settings.storage",
        "audit external seal anchoring configured",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_STORAGE_CHANGED,
        object_type="audit_configuration", object_id="external-seal-anchor",
        reason=reason, changes={"external_file_path": {"old": old, "new": path}},
        enforce_reason=True)
    db.session.commit()
    flash("Audit external anchoring configuration saved.", "info")
    return redirect(url_for(SYSTEM_AUDIT_SETTINGS))


@system_bp.route("/audit-settings/integrity/seal", methods=["POST"])
@role_required(Role.ADMIN)
def audit_integrity_seal_now():
    """Write an on-demand database seal and configured external anchor."""
    from ..audit_integrity import create_audit_seal
    ApplyForm().validate_on_submit()
    try:
        seal = create_audit_seal(
            seal_type="on_demand", actor_user=current_user,
            actor_key=current_user.username, commit=True)
    except Exception as exc:
        db.session.rollback()
        flash(f"Audit seal could not be written: {exc}", "error")
        return redirect(url_for(SYSTEM_AUDIT_SETTINGS))
    if seal.external_status == "failed":
        flash(f"Database seal written, but external anchoring failed: "
              f"{seal.external_error}", "error")
    elif seal.external_status == "not_configured":
        flash("On-demand audit seal written. External anchoring not configured.", "info")
    else:
        flash("On-demand audit seal written and externally anchored.", "info")
    return redirect(url_for(SYSTEM_AUDIT_SETTINGS))


@system_bp.route("/audit-settings/integrity/verify", methods=["POST"])
@role_required(Role.ADMIN)
def audit_integrity_verify_now():
    """Start a non-blocking on-demand audit-chain verification."""
    from ..audit_integrity import start_integrity_verification
    ApplyForm().validate_on_submit()
    _run_id, started = start_integrity_verification(
        current_app._get_current_object(), trigger_source="manual",
        actor_user_id=current_user.id, actor_key=current_user.username)
    flash("Audit integrity verification started in the background." if started
          else "An audit integrity verification is already running.", "info")
    return redirect(url_for(SYSTEM_AUDIT_SETTINGS))


# ---------- users (§16) ----------

@system_bp.route("/reporting")
@role_required(Role.ADMIN)
def reporting_page():
    """Admin -> Reporting settings. reporting-labs is the sole
    report backend in 2.0 — enable/disable toggle only."""
    return render_template(
        "system/reporting.html",
        settings=settings_mod.all_settings(),
        report_files_use=_report_files_use())


@system_bp.route("/integrations")
@role_required(Role.ADMIN)
def integrations_page():
    """Subsystem-separated integration config (Git evidence export,
    CI API tokens, webhook endpoints). Each section is its own
    labelled card; secrets are referenced by name only."""
    from ..execution import ApiToken, Project, WebhookEndpoint, utcnow
    from datetime import timezone as _tz
    tokens = ApiToken.query.order_by(ApiToken.created_at).all()
    now = utcnow()
    days_left = {}
    for t in tokens:
        exp = t.expires_at
        if exp is not None:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=_tz.utc)   # sqlite drops tz
            days_left[t.id] = (exp - now).days
    return render_template(
        "system/integrations.html",
        token_days_left=days_left,
        settings=settings_mod.all_settings(),
        api_tokens=tokens,
        webhooks=WebhookEndpoint.query.order_by(
            WebhookEndpoint.created_at).all(),
        projects=Project.query.order_by(Project.name).all())


@system_bp.route("/integrations/tokens", methods=["POST"])
@role_required(Role.ADMIN)
def create_api_token():
    """Mint a CI bearer credential. The plaintext token is shown ONCE
    via flash — only its SHA-256 is stored; loss means re-mint."""
    import hashlib
    import json as _json
    import secrets as _secrets
    from ..execution import ApiToken
    name = (request.form.get("name") or "").strip()
    scope = request.form.get("scope") or "read"
    if not name or scope not in ("read", "run"):
        flash("Token name and a valid scope (read|run) are required.",
              "error")
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    projects = _json.dumps(request.form.getlist("project_ids"))
    token = "to_" + _secrets.token_hex(24)
    # Expiry: default 90 days (decision §A) — the admin may shorten/
    # extend it, or explicitly opt out with never_expires. An expiry
    # in the past is rejected as a form error.
    from datetime import timedelta as _td
    expires_at = None
    expiry_note = "never expires (explicit admin choice)"
    if request.form.get("never_expires"):
        expires_at = None
    else:
        try:
            days = int(request.form.get("expires_days") or "90")
        except ValueError:
            days = 90
        days = max(1, min(days, 3650))
        from ..execution import utcnow as _utcnow
        expires_at = _utcnow() + _td(days=days)
        expiry_note = f"expires {expires_at.date().isoformat()}"
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    row = ApiToken(name=name, scope=scope, allowed_projects=projects,
                   token_hash=hashlib.sha256(token.encode()).hexdigest(),
                   created_by=current_user.username,
                   expires_at=expires_at)
    db.session.add(row)
    db.session.flush()
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "api.token.created",
        f"{name} scope={scope} {expiry_note}",
        event_code="user.api_token_created", object_type="api_token",
        object_id=row.id, reason=reason,
        changes={
            "name": {"old": None, "new": name},
            "scope": {"old": None, "new": scope},
            "allowed_projects": {"old": None,
                                  "new": request.form.getlist("project_ids")},
            "expires_at": {"old": None, "new": expires_at},
        }, enforce_reason=True)
    db.session.commit()
    return _one_time_secret_page(
        "API token created",
        (("Token name", name), ("Expiry", expiry_note),
         ("Bearer token", token)),
        SYSTEM_INTEGRATIONS_PAGE)


@system_bp.route("/integrations/tokens/<token_id>/revoke",
                 methods=["POST"])
@role_required(Role.ADMIN)
def revoke_api_token(token_id):
    from ..execution import ApiToken, utcnow
    row = db.session.get(ApiToken, token_id)
    if row is None:
        abort(404)
    if row.revoked_at is None:
        reason = _submitted_configuration_reason()
        if reason is None:
            return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
        row.revoked_at = utcnow()
        from ..audit_foundation import write_audit_record
        write_audit_record(
            current_user.username, "api.token.revoked", row.name,
            event_code="user.api_token_revoked", object_type="api_token",
            object_id=row.id, reason=reason,
            changes={"revoked_at": {"old": None, "new": row.revoked_at}},
            enforce_reason=True)
        db.session.commit()
        flash(f"Token {row.name!r} revoked.", "info")
    return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))


@system_bp.route("/integrations/webhooks", methods=["POST"])
@role_required(Role.ADMIN)
def create_webhook():
    """Subscribe a URL to execution-state notifications. The optional
    HMAC key is generated into the encrypted secret store — the
    endpoint row only references its name."""
    import json as _json
    import secrets as _secrets
    from ..execution import WebhookEndpoint
    from .. import secrets_store
    name = (request.form.get("name") or "").strip()
    url = (request.form.get("url") or "").strip()
    events = ",".join(e.strip().lower() for e in
                      (request.form.get("events") or "").split(",")
                      if e.strip()) or "completed,failed,canceled"
    if not name or not url.startswith(("http://", "https://")):
        flash("Webhook name and an http(s) URL are required.", "error")
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    ep = WebhookEndpoint(
        name=name, url=url, events=events,
        project_scope=_json.dumps(request.form.getlist("project_ids")),
        created_by=current_user.username)
    db.session.add(ep)
    db.session.flush()
    if request.form.get("sign"):
        ref = f"webhook-{ep.id[:12]}"
        secrets_store.store_secret(current_app, ref, "webhook",
                                   _secrets.token_hex(32), commit=False)
        ep.secret_ref = ref
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "webhook.endpoint.created",
        f"{name} -> {url} events={events}",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="webhook_endpoint", object_id=ep.id, reason=reason,
        changes={
            "name": {"old": None, "new": name},
            "url": {"old": None, "new": url},
            "events": {"old": None, "new": events},
            "signed": {"old": None, "new": bool(ep.secret_ref)},
        }, enforce_reason=True)
    db.session.commit()
    flash(f"Webhook {name!r} created.", "info")
    return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))


@system_bp.route("/integrations/webhooks/<endpoint_id>/toggle",
                 methods=["POST"])
@role_required(Role.ADMIN)
def toggle_webhook(endpoint_id):
    from ..execution import WebhookEndpoint
    ep = db.session.get(WebhookEndpoint, endpoint_id)
    if ep is None:
        abort(404)
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    old_enabled = bool(ep.enabled)
    ep.enabled = not ep.enabled
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username,
        "webhook.endpoint." + ("enabled" if ep.enabled else "disabled"),
        ep.name,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="webhook_endpoint", object_id=ep.id, reason=reason,
        changes={"enabled": {"old": old_enabled, "new": bool(ep.enabled)}},
        enforce_reason=True)
    db.session.commit()
    return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))


@system_bp.route("/integrations/webhooks/<endpoint_id>/delete",
                 methods=["POST"])
@role_required(Role.ADMIN)
def delete_webhook(endpoint_id):
    from ..execution import WebhookEndpoint
    from .. import secrets_store
    ep = db.session.get(WebhookEndpoint, endpoint_id)
    if ep is None:
        abort(404)
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    endpoint_name = ep.name
    endpoint_snapshot = {
        "name": ep.name,
        "url": ep.url,
        "events": ep.events,
        "enabled": bool(ep.enabled),
        "signed": bool(ep.secret_ref),
    }
    if ep.secret_ref:
        secrets_store.delete_secret(ep.secret_ref, commit=False)
    db.session.delete(ep)
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "webhook.endpoint.deleted", endpoint_name,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="webhook_endpoint", object_id=endpoint_id, reason=reason,
        changes={"presence": {"old": endpoint_snapshot, "new": None}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Webhook {endpoint_name!r} deleted.", "info")
    return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))


@system_bp.route("/integrations/save", methods=["POST"])
@role_required(Role.ADMIN)
def integrations_save():
    """Persist integration settings — names/paths only, never secret
    values. Applies to future operations; no restart needed."""
    from flask import request
    updates = {}
    hidden = set()
    for key in ("buildbot_endpoint", "buildbot_credential_ref",
                "buildbot_username", "git_export_repo",
                "git_export_credential_ref", "git_export_ref"):
        if key not in request.form:
            continue
        # Backend-managed keys (orchestrator config) are not
        # user-configurable: rejecting + auditing so an ignored update
        # is never silently dropped.
        if key.startswith("buildbot_"):
            hidden.add(key)
            continue
        updates[key] = request.form.get(key, "").strip()
    if hidden:
        record_audit(current_user.username,
                     "integrations.hidden_key.rejected",
                     "ignored backend-managed keys: " +
                     ",".join(sorted(hidden)))
        flash("Coordinator settings are managed internally and were "
              "not changed.", "warn")
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    before = {key: settings_mod.get(key) for key in updates}
    try:
        settings_mod.update(updates, commit=False)
    except KeyError as exc:
        flash(f"Integration field {exc} rejected — expected format "
              "per its section.", "error")
        return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))
    write_audit_record(
        current_user.username, "integrations.config.saved",
        "integration settings updated (no values)",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="settings",
        object_id="integrations", reason=reason,
        changes={key: {"old": before[key], "new": updates[key]}
                 for key in updates},
        enforce_reason=True)
    db.session.commit()
    flash("Integration settings saved.", "info")
    return redirect(url_for(SYSTEM_INTEGRATIONS_PAGE))



def _report_files_use():
    try:
        from ..reporting.scheduled import generated_reports_disk_use
        return generated_reports_disk_use()
    except Exception:
        return 0

@system_bp.route("/reporting/save", methods=["POST"])
@role_required(Role.ADMIN)
def reporting_save():
    """Persist reporting config. Saving NEVER publishes — publication is
    a separate explicit action."""
    from flask import request
    upd = {"reportinglabs_enabled":
           bool(request.form.get("reportinglabs_enabled"))}
    for key in ("retention_artifact_days", "retention_metadata_days",
                "report_files_max_age_days", "report_files_total_cap_bytes"):
        raw = (request.form.get(key) or "").strip()
        try:
            upd[key] = max(0, int(raw or 0))
        except ValueError:
            flash(f"{key} must be a whole number ≥ 0.", "error")
            return redirect(url_for(SYSTEM_REPORTING_PAGE))
    raw = (request.form.get("report_files_keep_count") or "").strip()
    try:
        upd["report_files_keep_count"] = max(1, int(raw or 30))
    except ValueError:
        flash("report_files_keep_count must be a whole number ≥ 1.", "error")
        return redirect(url_for(SYSTEM_REPORTING_PAGE))
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_REPORTING_PAGE))
    before = {key: settings_mod.get(key) for key in upd}
    settings_mod.update(upd, commit=False)
    write_audit_record(
        current_user.username, "reporting.config.saved",
        "reporting settings updated (no values)",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="settings",
        object_id="reporting", reason=reason,
        changes={key: {"old": before[key], "new": upd[key]} for key in upd},
        enforce_reason=True)
    db.session.commit()
    flash("Reporting settings saved. No runs were published and "
          "no records were deleted — retention runs are a separate "
          "explicit action.", "info")
    return redirect(url_for(SYSTEM_REPORTING_PAGE))


def _op_log_time_filter(bound: str, raw: str):
    from .. import usertz as _utz
    if len(raw) == 10:
        # local calendar day → UTC instant (viewer zone)
        try:
            lo, hi = _utz.local_day_bounds(raw, raw, _utz.request_tz())
            return (lo if bound == "since" else hi).replace(tzinfo=None)
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _op_log_filters():
    """Current Operational Logs filters — shared by the page, pagination
    and export so the exported scope always matches the view."""
    filters = {
        "severity": request.args.get("severity") or None,
        "component": request.args.get("component") or None,
        "category": request.args.get("category") or None,
        "project_id": request.args.get("project") or None,
        "execution_id": request.args.get("execution") or None,
        "worker_id": request.args.get("worker") or None,
        "correlation_id": request.args.get("corr") or None,
        "q": request.args.get("q") or None,
    }
    for bound in ("since", "until"):
        raw = (request.args.get(bound) or "").strip()
        if raw:
            value = _op_log_time_filter(bound, raw)
            if value is not None:
                filters[bound] = value
    return filters


# Filter key -> query-string parameter name (page, pagination, export).
_OP_FILTER_PARAMS = {
    "severity": "severity", "component": "component",
    "category": "category", "project_id": "project",
    "execution_id": "execution", "worker_id": "worker",
    "correlation_id": "corr", "q": "q",
    "since": "since", "until": "until",
}


def _op_filter_qs(filters: dict) -> str:
    from urllib.parse import urlencode
    pairs = {}
    for key, param in _OP_FILTER_PARAMS.items():
        v = filters.get(key)
        if v in (None, ""):
            continue
        pairs[param] = v.isoformat() if hasattr(v, "isoformat") else v
    return urlencode(pairs)


@system_bp.route("/database")
@role_required(Role.ADMIN)
def database_status():
    """Admin → Database — read-only backend status and the supported
    PostgreSQL setup path. Deliberately NO runtime backend switcher:
    changing databases without proven migration is data loss, so the
    honest surface explains the procedure instead of offering a button
    that would silently bypass migration checks."""
    from ..config import Config, backend_name
    from sqlalchemy.engine import make_url
    url = make_url(Config.SQLALCHEMY_DATABASE_URI)
    redacted = url.render_as_string(hide_password=True)
    live_dialect = db.engine.dialect.name
    from .. import pgmigrate
    return render_template(
        "system/database.html",
        backend=backend_name(),
        live_dialect=live_dialect,
        uri_redacted=redacted,
        host=url.host or "",
        database=url.database or "",
        username=url.username or "",
        port=url.port or "",
        driver=url.drivername or "",
        pg_config=pgmigrate.configured_target(),
        pg_state=pgmigrate.migration_status(current_app._get_current_object()),
        pg_target_redacted=pgmigrate.redacted_target(current_app._get_current_object()),
        sslmodes=pgmigrate.SSLMODES,
    )


def _pg_redirect(message, category="info"):
    flash(message, category)
    return redirect(url_for("system.database_status"))


@system_bp.route("/database/postgresql/save", methods=["POST"])
@role_required(Role.ADMIN)
def database_pg_save():
    from .. import pgmigrate
    try:
        pgmigrate.save_target_config(current_app._get_current_object(), request.form,
                                     commit=False)
        record_audit(current_user.username, "database.postgresql_configured",
                     pgmigrate.redacted_target(current_app._get_current_object()))
        return _pg_redirect("PostgreSQL connection configuration saved.", "success")
    except pgmigrate.MigrationError as exc:
        return _pg_redirect(str(exc), "error")


@system_bp.route("/database/postgresql/test", methods=["POST"])
@role_required(Role.ADMIN)
def database_pg_test():
    from .. import pgmigrate
    try:
        result = pgmigrate.test_connection(current_app._get_current_object())
        record_audit(current_user.username, "database.postgresql_test_passed",
                     pgmigrate.redacted_target(current_app._get_current_object()))
        return _pg_redirect(
            "PostgreSQL connection succeeded as "
            f"{result['user']} to database {result['database']}.", "success")
    except pgmigrate.MigrationError as exc:
        record_audit(current_user.username, "database.postgresql_test_failed",
                     "target redacted")
        return _pg_redirect(str(exc), "error")


@system_bp.route("/database/postgresql/initialize", methods=["POST"])
@role_required(Role.ADMIN)
def database_pg_initialize():
    from .. import pgmigrate
    try:
        result = pgmigrate.initialize_schema(current_app._get_current_object())
        record_audit(current_user.username, "database.postgresql_initialized",
                     pgmigrate.redacted_target(current_app._get_current_object()))
        msg = "PostgreSQL tables are already initialized and empty."             if result.get("already_initialized") else             "PostgreSQL tables initialized through the Alembic migration chain."
        return _pg_redirect(msg, "success")
    except pgmigrate.MigrationError as exc:
        return _pg_redirect(str(exc), "error")


@system_bp.route("/database/postgresql/migrate", methods=["POST"])
@role_required(Role.ADMIN)
def database_pg_migrate():
    from .. import pgmigrate
    if request.form.get("confirm") != "yes":
        return _pg_redirect(
            "Migration requires the explicit confirmation checkbox.", "error")
    try:
        pgmigrate.start_migration(current_app._get_current_object())
        record_audit(current_user.username, "database.postgresql_migration_started",
                     pgmigrate.redacted_target(current_app._get_current_object()))
        db.session.commit()
        return _pg_redirect(
            "Migration started. Application writes, workers, scheduled jobs and "
            "ingestion are suspended until activation or explicit abandonment.")
    except pgmigrate.MigrationError as exc:
        return _pg_redirect(str(exc), "error")


@system_bp.route("/database/postgresql/activate", methods=["POST"])
@role_required(Role.ADMIN)
def database_pg_activate():
    from .. import pgmigrate
    if request.form.get("confirm") != "yes":
        return _pg_redirect(
            "Activation requires the explicit confirmation checkbox.", "error")
    try:
        pgmigrate.activate(current_app._get_current_object())
        return _pg_redirect(
            "PostgreSQL activation staged. Restart the web and worker services; "
            "the running processes still use SQLite until that restart.", "success")
    except pgmigrate.MigrationError as exc:
        return _pg_redirect(str(exc), "error")


@system_bp.route("/database/postgresql/abandon", methods=["POST"])
@role_required(Role.ADMIN)
def database_pg_abandon():
    from .. import pgmigrate
    if request.form.get("confirm") != "yes":
        return _pg_redirect(
            "Abandoning the migration requires the explicit confirmation checkbox.", "error")
    try:
        pgmigrate.abandon(current_app._get_current_object())
        record_audit(current_user.username, "database.postgresql_migration_abandoned",
                     "target preserved")
        db.session.commit()
        return _pg_redirect(
            "Migration abandoned. SQLite remains active; the PostgreSQL target "
            "was preserved unchanged and is not automatically cleaned.", "success")
    except pgmigrate.MigrationError as exc:
        return _pg_redirect(str(exc), "error")


@system_bp.route("/logs")
@role_required(Role.ADMIN)
def operational_logs():
    """Admin -> Operational Logs — structured events, filters, live
    tail, CSV export of ALL matching rows. Separate from Audit."""
    record_page_view(current_user.username, "logs")
    from .. import logs
    filters = _op_log_filters()
    page = request.args.get("page", 1, type=int) or 1
    paged = logs.query(filters).paginate(
        page=page, per_page=50, error_out=False)
    components = [r[0] for r in
                  db.session.query(logs.OperationalLog.component)
                  .distinct()]
    from .. import log_output
    sink = log_output.status() if _sink_enabled() else None
    return render_template("system/operational_logs.html",
                           rows=paged.items, page=paged,
                           filters=filters, filter_qs=_op_filter_qs(filters),
                           components=components,
                           severities=logs.SEVERITIES,
                           categories=logs.CATEGORIES,
                           sink_status=sink)


def _sink_enabled() -> bool:
    """Is any structured-output sink configured? (health row only shows
    when relevant — counters are per-process, see external-logging.md)"""
    from .. import settings as _sm
    try:
        return bool(_sm.get("logs_json_enabled") or
                    _sm.get("logs_stdout_enabled"))
    except Exception:
        return False


@system_bp.route("/logs/tail")
@role_required(Role.ADMIN)
def operational_logs_tail():
    """JSON rows newer than `after` — live-tail feed for the page."""
    from .. import logs
    from datetime import datetime, timezone
    after = request.args.get("after", "")
    q = logs.OperationalLog.query.order_by(
        logs.OperationalLog.occurred_at.desc(),
        logs.OperationalLog.id.desc()).limit(200)
    if after:
        try:
            from ..dbcompat import datetime_bound
            q = logs.OperationalLog.query.filter(
                logs.OperationalLog.occurred_at >
                datetime_bound(datetime.fromisoformat(after))).order_by(
                    logs.OperationalLog.occurred_at)
        except ValueError:
            pass
    from .. import usertz as _utz
    _tzv = _utz.request_tz()
    rows = [{"id": r.id, "sequence_no": r.sequence_no, "ts": r.occurred_at.isoformat(),
             "ts_local": _utz.fmt_instant(r.occurred_at, _tzv),
             "severity": r.severity, "component": r.component,
             "category": r.category, "project": r.project_id,
             "execution": r.execution_id, "worker": r.worker_id,
             "corr": r.correlation_id, "source": r.source,
             "event_code": r.event_code, "outcome": r.outcome,
             "instance_id": r.instance_id, "product_version": r.product_version,
             "message": logs.redact(r.message)}
            for r in q.limit(200)]
    return {"rows": rows,
            "timezone": _utz.request_tz_name(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "generated_at_local": _utz.fmt_instant(
                datetime.now(timezone.utc), _tzv)}


@system_bp.route("/logs/export")
@login_required
def operational_logs_export():
    """Export ALL rows matching the current filters — inline CSV/JSONL
    when bounded, a background job for large exports. Audited with
    filters + count (never content); nothing is silently truncated."""
    from .. import logexport
    from .. import usertz as _utz
    from ..models import record_audit
    from ..tm.permissions import audit_governance_capable
    if not audit_governance_capable(current_user, "audit.export"):
        abort(403)
    fmt = request.args.get("format", "csv")
    if fmt not in ("csv", "jsonl"):
        fmt = "csv"
    filters = _op_log_filters()
    try:
        mode, job, count, cutoff, max_id = logexport.request_export(
            "operational", filters, current_user.username,
            tz_name=_utz.request_tz_name(), commit=False, export_format=fmt)
    except logexport.TooManyRowsError as exc:
        record_audit(current_user.username, "logs.export.denied",
                     f"operational export refused: {exc}")
        flash(f"Export refused: {exc}. Narrow the filters.", "error")
        return redirect(url_for("system.operational_logs",
                                **request.args))
    except logexport.BusyError:
        flash("Another large export is still running — retry shortly.",
              "error")
        return redirect(url_for("system.operational_logs",
                                **request.args))
    record_audit(
        current_user.username, "logs.export",
        f"operational {fmt} export: {count} rows, cutoff "
        f"{cutoff.isoformat()}, filters {json.dumps(filters, default=str)}"
        + (f", job {job.id}" if job else ""))
    if mode == "job":
        logexport.start_export_job(job.id)
        return redirect(url_for("system.log_export_status",
                                job_id=job.id))
    fname = logexport.export_filename("operational", "inline", cutoff, fmt)
    app = current_app._get_current_object()
    if fmt == "jsonl":
        return Response(
            logexport.stream_jsonl(app, "operational", filters, cutoff,
                                   max_id, tz_name=_utz.request_tz_name()),
            mimetype="application/x-ndjson",
            headers={"Content-Disposition":
                     f"attachment; filename={fname}"})
    return Response(
        logexport.stream_csv(app, "operational", filters, cutoff, max_id,
                             tz_name=_utz.request_tz_name()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition":
                 f"attachment; filename={fname}"})


@system_bp.route("/logs/retention")
@role_required(Role.ADMIN)
def operational_log_retention():
    """Operational-log retention, legal hold, archive and forwarding state."""
    from ..op_log_retention import retention_status
    from .. import log_output
    from ..op_log_integrity import operational_integrity_display_status
    return render_template(
        "system/operational_log_retention.html",
        state=retention_status(), output=log_output.status(), form=ApplyForm(),
        integrity=operational_integrity_display_status())


def _oplog_retention_page():
    return redirect(url_for("system.operational_log_retention"))


def _emit_oplog_config_event(message: str, code: str, severity: str = "info",
                             outcome: str = "success") -> None:
    try:
        from .. import logs
        logs.emit("system", message, severity=severity, category="config",
                  source="ui", event_code=code, outcome=outcome)
    except Exception:
        pass


@system_bp.route("/logs/retention/save", methods=["POST"])
@role_required(Role.ADMIN)
def operational_log_retention_save():
    from ..op_log_retention import save_retention_configuration
    ApplyForm().validate_on_submit()
    try:
        values = {category: request.form.get(f"retention_{category}", "")
                  for category in ("system", "dispatch", "execution", "report",
                                   "worker", "auth", "config", "storage",
                                   "audit-system", "audit-trail")}
        save_retention_configuration(
            values, request.form.get("archive_path", ""),
            actor_key=current_user.username, actor_user=current_user,
            reason=request.form.get("reason", ""))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return _oplog_retention_page()
    except Exception as exc:
        db.session.rollback()
        flash(f"Operational-log retention configuration was refused: {exc}",
              "error")
        return _oplog_retention_page()
    _emit_oplog_config_event(
        "Operational-log retention configuration saved",
        OPERATIONAL_CONFIG_EVENT)
    flash("Operational-log retention configuration saved and reviewed.", "success")
    return _oplog_retention_page()


@system_bp.route("/logs/retention/review", methods=["POST"])
@role_required(Role.ADMIN)
def operational_log_retention_review():
    from ..op_log_retention import confirm_retention_review
    ApplyForm().validate_on_submit()
    try:
        confirm_retention_review(
            actor_key=current_user.username, actor_user=current_user,
            reason=request.form.get("reason", ""))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return _oplog_retention_page()
    except Exception as exc:
        db.session.rollback()
        flash(f"Retention review confirmation was refused: {exc}", "error")
        return _oplog_retention_page()
    _emit_oplog_config_event(
        "Operational-log retention configuration reviewed",
        OPERATIONAL_CONFIG_EVENT)
    flash("Operational-log retention review confirmed.", "success")
    return _oplog_retention_page()


@system_bp.route("/logs/legal-hold", methods=["POST"])
@role_required(Role.ADMIN)
def operational_log_legal_hold_save():
    from ..op_log_retention import set_legal_hold
    ApplyForm().validate_on_submit()
    enabled = request.form.get("enabled") == "1"
    try:
        set_legal_hold(enabled, actor_key=current_user.username,
                       actor_user=current_user,
                       reason=request.form.get("reason", ""))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return _oplog_retention_page()
    except Exception as exc:
        db.session.rollback()
        flash(f"Legal-hold change was refused: {exc}", "error")
        return _oplog_retention_page()
    _emit_oplog_config_event(
        f"Operational-log legal hold {'enabled' if enabled else 'disabled'}",
        "operational.legal_hold_changed",
        severity="warning" if enabled else "info")
    flash(f"Legal hold {'enabled' if enabled else 'disabled'}; all operational-log removal is "
          f"{'blocked' if enabled else 'governed by retention again'}.", "success")
    return _oplog_retention_page()


@system_bp.route("/logs/integrity/seal", methods=["POST"])
@role_required(Role.ADMIN)
def operational_log_integrity_seal_now():
    """Write on-demand seals for every operational category chain."""
    from ..op_log_integrity import create_operational_log_seals
    ApplyForm().validate_on_submit()
    try:
        seals = create_operational_log_seals(
            seal_type="on_demand", actor_user=current_user,
            actor_key=current_user.username, source="ui", commit=True)
    except Exception as exc:
        db.session.rollback()
        flash(f"Operational-log seal could not be written: {exc}", "error")
        return _oplog_retention_page()
    if not seals:
        flash("No operational-log chain records exist to seal yet.", "info")
    elif any(seal.external_status == "failed" for seal in seals):
        errors = "; ".join(seal.external_error for seal in seals
                           if seal.external_error)
        flash(f"Database seals written, but external anchoring failed: {errors}",
              "error")
    elif any(seal.external_status == "not_configured" for seal in seals):
        flash(f"On-demand operational-log seals written for "
              f"{len(seals)} category chain(s). External anchoring not configured.",
              "info")
    else:
        flash(f"On-demand operational-log seals written and externally anchored "
              f"for {len(seals)} category chain(s).", "info")
    return _oplog_retention_page()


@system_bp.route("/logs/integrity/verify", methods=["POST"])
@role_required(Role.ADMIN)
def operational_log_integrity_verify_now():
    """Start a non-blocking on-demand operational-chain verification."""
    from ..op_log_integrity import start_operational_integrity_verification
    ApplyForm().validate_on_submit()
    _run_id, started = start_operational_integrity_verification(
        current_app._get_current_object(), trigger_source="manual",
        actor_user_id=current_user.id, actor_key=current_user.username)
    flash("Operational-log integrity verification started in the background."
          if started else
          "An operational-log integrity verification is already running.", "info")
    return _oplog_retention_page()


def _export_job_visible(job):
    """Admins see all jobs; audit/log exporters see jobs they created."""
    from ..tm.permissions import audit_governance_capable
    if not audit_governance_capable(current_user, "audit.export"):
        abort(403)
    if getattr(current_user, "role", None) == Role.ADMIN:
        return True
    return job.created_by == current_user.username


@system_bp.route("/log-exports/<job_id>")
@login_required
def log_export_status(job_id):
    """Export-job status — scope, count, download when ready."""
    from .. import logexport
    logexport.purge_expired()
    job = logexport.get_job(job_id)
    if job is None or not _export_job_visible(job):
        abort(404)
    return render_template("system/log_export.html", job=job)


@system_bp.route("/log-exports/<job_id>/download")
@login_required
def log_export_download(job_id):
    """Protected download — audit/log-export capability and job ownership
    are rechecked, and the job must be complete and unexpired."""
    from .. import logexport
    from ..models import record_audit
    logexport.purge_expired()
    job = logexport.get_job(job_id)
    if job is None or not _export_job_visible(job):
        abort(404)
    expires = job.expires_at
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if job.status != "done" or expires < datetime.now(timezone.utc):
        abort(410)
    path = logexport.job_file(job)
    if path is None:
        abort(404)
    record_audit(current_user.username, "logs.export.download",
                 f"{job.kind} export {job.id[:8]}: {job.row_count} rows")
    mimetype = {"csv": "text/csv", "json": "application/json",
                "jsonl": "application/x-ndjson",
                "pdf": "application/pdf"}.get(
        getattr(job, "format", "csv"), "text/csv")
    return send_file(path, mimetype=mimetype,
                     as_attachment=True, download_name=job.file_name)


@system_bp.route("/users")
@role_required(Role.ADMIN)
def users():
    from ..models import User
    from ..execution import Project
    record_page_view(current_user.username, "users")
    from ..usertz import tz_choice_groups
    return render_template(
        "system/users.html",
        users=User.query.order_by(User.username).all(),
        projects=Project.query.order_by(Project.name).all(),
        form=UserForm(), reset_form=ResetForm(), apply_form=ApplyForm(),
        tz_groups=tz_choice_groups(), tz_row_form=UserTimezoneForm())


@system_bp.route("/users", methods=["POST"])
@role_required(Role.ADMIN)
def create_user():
    from ..models import User
    form = UserForm()
    if form.validate_on_submit():
        username = form.username.data.strip()
        if User.query.filter_by(username=username).first():
            flash("Username already exists.", "error")
            return redirect(url_for(SYSTEM_USERS))
        from ..audit_foundation import (AuditReasonRequired,
                                        require_valid_reason,
                                        write_audit_record)
        try:
            reason = require_valid_reason(
                audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
                request.form.get("reason"))
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return redirect(url_for(SYSTEM_USERS))
        user = User(
            username=username,
            display_name=form.display_name.data or "",
            role=Role(form.role.data),
            timezone=(form.timezone.data or "UTC").strip(),
            must_change_password=True,  # mandatory first change (§16)
        )
        user.set_password(form.temporary_password.data)
        if user.role != Role.ADMIN:
            from ..execution import Project
            valid = {p.id for p in
                     Project.query.with_entities(Project.id).all()}
            user.set_assigned_projects(
                {pid for pid in request.form.getlist("project_ids")
                 if pid in valid})
        db.session.add(user)
        db.session.flush()
        assigned = user.assigned_project_ids()
        write_audit_record(
            current_user.username, audit_events.AUDIT_EVENT_USER_CREATED,
            f"{username} ({len(assigned)} projects assigned)",
            event_code=audit_events.AUDIT_EVENT_USER_CREATED,
            object_type="user", object_id=str(user.id), reason=reason,
            changes={
                "username": {"old": None, "new": username},
                "display_name": {"old": None, "new": user.display_name},
                "role": {"old": None, "new": user.role.value},
                "timezone": {"old": None, "new": user.timezone},
                "forced_signin_change": {"old": None, "new": True},
                "project_access": {"old": None, "new": assigned},
            }, enforce_reason=True)
        db.session.commit()
        flash(f"User {username} created; first login requires a password "
              "change.", "info")
    return redirect(url_for(SYSTEM_USERS))


@system_bp.route("/users/<int:user_id>/reset", methods=["POST"])
@role_required(Role.ADMIN)
def reset_user(user_id):
    from ..models import User
    form = ResetForm()
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if form.validate_on_submit():
        from ..audit_foundation import (AuditReasonRequired,
                                        require_valid_reason,
                                        write_audit_record)
        try:
            reason = require_valid_reason(
                audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
                request.form.get("reason"))
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return redirect(url_for(SYSTEM_USERS))
        old_must_change = bool(user.must_change_password)
        old_session_version = user.session_version
        user.set_password(form.temporary_password.data)
        user.must_change_password = True
        user.session_version += 1  # reset revokes sessions (§16)
        write_audit_record(
            current_user.username, "user.reset", user.username,
            event_code=audit_events.AUDIT_EVENT_USER_CHANGED,
            object_type="user", object_id=str(user.id), reason=reason,
            changes={
                "forced_signin_change": {
                    "old": old_must_change, "new": True},
                "login_revision": {
                    "old": old_session_version, "new": user.session_version},
            }, enforce_reason=True)
        db.session.commit()
        flash(f"Password reset for {user.username}; their sessions were "
              "revoked.", "info")
    return redirect(url_for(SYSTEM_USERS))


@system_bp.route("/users/<int:user_id>/deactivate", methods=["POST"])
@role_required(Role.ADMIN)
def deactivate_user(user_id):
    from ..models import User
    ApplyForm().validate_on_submit()
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    # Protect the last active Admin (§16).
    if user.role == Role.ADMIN:
        others = User.query.filter(
            User.role == Role.ADMIN, User.is_active, User.id != user.id
        ).count()
        if others == 0:
            flash("Cannot deactivate the last active Admin.", "error")
            return redirect(url_for(SYSTEM_USERS))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            audit_events.AUDIT_EVENT_USER_DEACTIVATED, request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_USERS))
    old_active = bool(user.is_active)
    user.is_active = False
    user.session_version += 1
    write_audit_record(
        current_user.username, audit_events.AUDIT_EVENT_USER_DEACTIVATED, user.username,
        actor_user=current_user, object_type="user", object_id=str(user.id),
        reason=reason,
        changes={"is_active": {"old": old_active, "new": False}},
        enforce_reason=True)
    db.session.commit()
    return redirect(url_for(SYSTEM_USERS))


@system_bp.route("/users/<int:user_id>/delete", methods=["POST"])
@role_required(Role.ADMIN)
def delete_user(user_id):
    """Delete only footprint-free accounts; otherwise deactivate.

    GX-AUD-06 makes the audit footprint authoritative: once a user appears in
    the trail the account row is retained and deactivated so the stable actor
    id remains resolvable. The action, reason and audit row share one commit.
    """
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    user_has_audit_footprint,
                                    write_audit_record)
    from ..models import User
    ApplyForm().validate_on_submit()
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if user.id == current_user.id:
        flash("Cannot delete your own account.", "error")
        return redirect(url_for(SYSTEM_USERS))
    if user.role == Role.ADMIN:
        others = User.query.filter(
            User.role == Role.ADMIN, User.is_active, User.id != user.id
        ).count()
        if others == 0:
            flash("Cannot delete the last active Admin.", "error")
            return redirect(url_for(SYSTEM_USERS))
    try:
        reason = require_valid_reason(
            "user.deleted", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_USERS))
    name = user.username
    footprint = user_has_audit_footprint(user.id)
    if footprint:
        old_active = bool(user.is_active)
        user.is_active = False
        user.session_version += 1
        write_audit_record(
            current_user.username, audit_events.AUDIT_EVENT_USER_DEACTIVATED,
            f"{name}: deletion requested; retained and deactivated because the user has an audit footprint",
            object_type="user", object_id=str(user.id), reason=reason,
            changes={"is_active": {"old": old_active, "new": False}},
            enforce_reason=True)
        message = (f"User {name} has an audit footprint and was deactivated "
                   "instead of hard-deleted.")
    else:
        db.session.delete(user)
        write_audit_record(
            current_user.username, "user.deleted", name,
            object_type="user", object_id=str(user_id), reason=reason,
            changes={"user": {"old": name, "new": ""}},
            enforce_reason=True)
        message = f"User {name} deleted."
    db.session.commit()
    flash(message, "info")
    return redirect(url_for(SYSTEM_USERS))


@system_bp.route("/users/<int:user_id>/pseudonymise", methods=["POST"])
@role_required(Role.ADMIN)
def pseudonymise_user(user_id):
    """Lawful-erasure pseudonymisation of audit identity snapshots."""
    from ..audit_foundation import (AuditReasonRequired,
                                    pseudonymise_audit_identity)
    from ..models import User
    ApplyForm().validate_on_submit()
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    try:
        updated = pseudonymise_audit_identity(
            user, actor_username=current_user.username,
            reason=request.form.get("reason") or "")
    except AuditReasonRequired as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_USERS))
    db.session.commit()
    flash(f"Pseudonymised {updated} audit identity snapshot(s); the user was deactivated.",
          "info")
    return redirect(url_for(SYSTEM_USERS))


@system_bp.route("/users/<int:user_id>/access")
@role_required(Role.ADMIN)
def user_access(user_id):
    """Admin → Users → Edit → Project access: one user's project
    membership, edited as a checked list. Administrators are shown
    'all projects through role' — no ineffective deny controls."""
    from ..models import User
    from ..execution import Project
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    projects = Project.query.order_by(Project.name).all()
    return render_template(
        "system/user_access.html", u=user, projects=projects,
        assigned=set(user.assigned_project_ids()),
        apply_form=ApplyForm())


@system_bp.route("/users/<int:user_id>/access", methods=["POST"])
@role_required(Role.ADMIN)
def save_user_access(user_id):
    from ..models import User
    from ..execution import Project
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    ApplyForm().validate_on_submit()
    if user.role == Role.ADMIN:
        flash("Administrators access all projects through the role "
              "— nothing to assign.", "info")
        return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "user.membership_changed", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))
    before = set(user.assigned_project_ids())
    valid = {p.id for p in Project.query.with_entities(
        Project.id).all()}
    after = {pid for pid in
             request.form.getlist("project_ids") if pid in valid}
    user.set_assigned_projects(after)
    write_audit_record(
        current_user.username, "user.project_access",
        f"{user.username}: {sorted(before)} -> {sorted(after)}",
        object_type="user", object_id=str(user.id), reason=reason,
        changes={"project_access": {"old": sorted(before), "new": sorted(after)}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Project access for {user.username} saved "
          f"({len(after)} assigned).", "info")
    if request.form.get("next") == "users":
        return redirect(url_for(SYSTEM_USERS))
    return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))


@system_bp.route("/users/<int:user_id>/timezone", methods=["POST"])
@role_required(Role.ADMIN)
def save_user_timezone(user_id):
    """Change a user's display zone — audited; touches neither the
    role nor project memberships."""
    from ..models import User
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    form = UserTimezoneForm()
    if form.validate_on_submit():
        new = form.timezone.data.strip()
        old = user.timezone or "UTC"
        if new != old:
            user.timezone = new
            record_audit(current_user.username, "user.timezone",
                         f"{user.username}: {old} -> {new}")
            flash(f"Display time zone for {user.username} set to "
                  f"{new}.", "info")
    else:
        for errs in form.errors.values():
            for e in errs:
                flash(str(e), "error")
    if request.form.get("next") == "users":
        return redirect(url_for(SYSTEM_USERS))
    return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))


# ---------- credentials (§12) ----------

@system_bp.route("/secrets")
@role_required(Role.ADMIN)
def secrets():
    from ..secrets_store import list_secret_meta
    record_page_view(current_user.username, "secrets")
    return render_template("system/secrets.html",
                           secrets=list_secret_meta(), form=SecretForm())


def _store_valid_secret(form):
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    from ..execution import SecretRef
    from ..secrets_store import store_secret
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_SECRET_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return
    name = form.name.data.strip()
    existed = SecretRef.query.filter_by(name=name).first() is not None
    store_secret(
        current_app, name, form.kind.data,
        form.value.data, {"description": form.description.data or ""},
        commit=False,
    )
    # Metadata only — never the value (§12/GX-AUD-04).
    write_audit_record(
        current_user.username, "secret.stored", f"{name} ({form.kind.data})",
        event_code=audit_events.AUDIT_EVENT_SETTINGS_SECRET_CHANGED, object_type="secret",
        object_id=name, reason=reason,
        changes={"secret": {"old": "present" if existed else "", "new": "present"}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Credential {name} stored.", "info")


def _flash_secret_form_errors(form):
    valid_kinds = {choice[0] for choice in form.kind.choices}
    if form.kind.data not in valid_kinds:
        flash("Credential kind must be one of: "
              + ", ".join(sorted(valid_kinds)) + ".", "error")
    for field, errs in form.errors.items():
        if field == "kind" and form.kind.data not in valid_kinds:
            continue
        for error in errs:
            flash(str(error), "error")


@system_bp.route("/secrets", methods=["POST"])
@role_required(Role.ADMIN)
def create_secret():
    form = SecretForm()
    if form.validate_on_submit():
        _store_valid_secret(form)
    else:
        _flash_secret_form_errors(form)
    return redirect(url_for(SYSTEM_SECRETS))


@system_bp.route("/secrets/<name>/scope", methods=["POST"])
@role_required(Role.ADMIN)
def update_secret_scope_route(name):
    """Administer authorization scope for a credential: grants and
    pending associations as JSON. Runtime-kind scope is enforced at
    dispatch ('use'); editing it is the 'administer' action — both are
    admin-only here. Saving scope marks the migration review complete."""
    from ..execution import SecretRef
    from ..secrets_store import SecretError, update_secret_scope
    import json as _json
    ApplyForm().validate_on_submit()
    sec = SecretRef.query.filter_by(name=name).first()
    if sec is None:
        flash(f"Credential {name!r} does not exist.", "error")
        return redirect(url_for(SYSTEM_SECRETS))
    if sec.kind in ("buildbot", "runner"):
        flash("System-managed credentials have no editable scope.",
              "error")
        return redirect(url_for(SYSTEM_SECRETS))
    raw = (request.form.get("scope") or "").strip()
    try:
        scope = _json.loads(raw) if raw else {"grants": [], "pending": []}
    except ValueError:
        flash("Scope must be valid JSON — not saved.", "error")
        return redirect(url_for(SYSTEM_SECRETS))
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_SECRET_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_SECRETS))
    old_scope = sec.scope_json or "{}"
    try:
        update_secret_scope(name, scope, commit=False)
    except SecretError as exc:
        flash(f"Scope rejected — {exc}", "error")
        return redirect(url_for(SYSTEM_SECRETS))
    write_audit_record(
        current_user.username, "secret.scope_updated", name,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_SECRET_CHANGED, object_type="secret",
        object_id=name, reason=reason,
        changes={"scope": {"old": old_scope, "new": sec.scope_json}},
        enforce_reason=True)
    db.session.commit()
    flash(f"Authorization scope for {name!r} updated.", "info")
    return redirect(url_for(SYSTEM_SECRETS))


@system_bp.route("/secrets/<name>/delete", methods=["POST"])
@role_required(Role.ADMIN)
def delete_secret(name):
    from ..secrets_store import delete_secret
    from ..execution import SecretRef
    ApplyForm().validate_on_submit()
    sec = SecretRef.query.filter_by(name=name).first()
    if sec is not None and sec.kind in ("buildbot", "runner"):
        flash("System-managed credentials cannot be deleted here — "
              "they are provisioned by orchestration/worker "
              "enrollment.", "error")
        return redirect(url_for(SYSTEM_SECRETS))
    from ..audit_foundation import (AuditReasonRequired,
                                    require_submitted_reason,
                                    write_audit_record)
    try:
        reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_SECRET_CHANGED)
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_SECRETS))
    if delete_secret(name, commit=False):
        write_audit_record(
            current_user.username, "secret.deleted", name,
            event_code=audit_events.AUDIT_EVENT_SETTINGS_SECRET_CHANGED, object_type="secret",
            object_id=name, reason=reason,
            changes={"presence": {"old": "present", "new": ""}},
            enforce_reason=True)
        db.session.commit()
    return redirect(url_for(SYSTEM_SECRETS))


# ---------- runners & runtime connections (§5–§6) ----------

def _bb_worker_installer_asset() -> dict | None:
    """The bundled offline Buildbot-worker Windows installer — the
    standalone .exe the admin downloads and runs on the remote host.
    Missing artifact -> the UI shows an explicit error, not a broken
    link (§3 of the replacement contract)."""
    import hashlib
    from pathlib import Path
    d = (_packaging_root() / "windows")
    for p in sorted(d.glob("Arktos-Cryosphere-Buildbot-Worker-Setup-"
                           "*.exe")):
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        ver = re.search(r"Setup-(\d+\.\d+\.\d+)(-UNSIGNED)?\.exe",
                        p.name)
        return {"file": p.name, "size": p.stat().st_size,
                "version": ver.group(1) if ver else "?",
                "sha256": h.hexdigest()}
    return None


def _packaging_root():
    """Locate the packaging/ asset dir across install layouts.

    Source-tree/non-frozen: <payload>/packaging (root_path is
    <payload>/testorchestrator). Frozen onedir: root_path is
    <payload>/app/_internal/testorchestrator, so packaging sits two
    levels further up at <payload>/packaging. Without the upward
    search frozen installs never render the worker download assets —
    the portal looked only beside the package directory."""
    from pathlib import Path as _P
    base = _P(current_app.root_path).parent
    candidates = [base, base.parent, base.parent.parent]
    for cand in candidates:
        if (cand / "packaging").is_dir():
            return cand / "packaging"
    return base / "packaging"


@system_bp.route("/infrastructure/buildbot-worker-installer/"
                 "<filename>")
@role_required(Role.ADMIN)
def buildbot_worker_installer_download(filename):
    """Serve the bundled offline Buildbot worker installer — no
    credentials in the URL or the artifact; workername/password come
    from the target record, entered at install time."""
    import re
    from pathlib import Path
    if not re.fullmatch(
            r"Arktos-Cryosphere-Buildbot-Worker-Setup-"
            r"\d+\.\d+\.\d+(-UNSIGNED)?\.exe", filename):
        abort(404)
    path = (_packaging_root() / "windows" / filename)
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True,
                     download_name=filename)


def _bb_linux_worker_asset() -> dict | None:
    """The bundled self-contained Linux worker install — script +
    offline wheel closure (py3.10-3.12) in one tarball."""
    import hashlib
    from pathlib import Path
    d = (_packaging_root() / "windows")
    for p in sorted(d.glob("Arktos-Cryosphere-Buildbot-Worker-*"
                           "-linux-x86_64.tar.gz")):
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        ver = re.search(r"Worker-(\d+\.\d+\.\d+)-linux", p.name)
        return {"file": p.name, "size": p.stat().st_size,
                "version": ver.group(1) if ver else "?",
                "sha256": h.hexdigest()}
    return None


@system_bp.route("/infrastructure/buildbot-worker-linux/<filename>")
@role_required(Role.ADMIN)
def buildbot_worker_linux_download(filename):
    """Serve the self-contained Linux worker bundle — same contract as
    the .exe: no credentials in the URL or the artifact."""
    import re
    from pathlib import Path
    if not re.fullmatch(
            r"Arktos-Cryosphere-Buildbot-Worker-\d+\.\d+\.\d+"
            r"-linux-x86_64\.tar\.gz", filename):
        abort(404)
    path = (_packaging_root() / "windows" / filename)
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True,
                     download_name=filename)


def _bb_sources_asset() -> dict | None:
    """Corresponding-source archive offered next to the worker .exe —
    GPLv2 §3(a) delivery: source accompanies the binary download."""
    import hashlib
    from pathlib import Path
    d = (_packaging_root() / "windows")
    for p in sorted(d.glob("Arktos-Cryosphere-Buildbot-Sources-*"
                           ".tar.gz")):
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        return {"file": p.name, "size": p.stat().st_size,
                "sha256": h}
    return None


@system_bp.route("/infrastructure/buildbot-sources/<filename>")
@role_required(Role.ADMIN)
def buildbot_sources_download(filename):
    """Corresponding source for the GPL/LGPL-covered worker packages —
    served beside the binary installer so every .exe offer is
    accompanied by its source offer."""
    import re
    from pathlib import Path
    if not re.fullmatch(r"Arktos-Cryosphere-Buildbot-Sources-"
                        r"\d+\.\d+\.\d+\.tar\.gz", filename):
        abort(404)
    path = (_packaging_root() / "windows" / filename)
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True,
                     download_name=filename)


@system_bp.route("/settings")
@role_required(Role.ADMIN)
def settings_home():
    """Centralized task-oriented settings hub — the single entry point
    for normal configuration; component-level overrides stay under
    Advanced/diagnostics."""
    return render_template("system/settings.html")


@system_bp.route("/about")
@role_required(Role.ADMIN)
def settings_about():
    """Legacy Settings About destination retired in favour of canonical About."""
    return redirect(url_for("main.about"))


# ---------- system health & application-managed services ----------

_DEFAULT_UNITS = LINUX_SERVICE_FILES
_UNIT_RE = re.compile(r"^[a-zA-Z0-9@._ -]+\.service$")
_TASK_RE = re.compile(r"^[a-zA-Z0-9@._ -]+$")
_RESTART_FLAG = "restart-request.json"


def _managed_config() -> dict:
    """The service set the restart controls act on — from server-side
    configuration only (env for isolated/managed installs, packaged
    default otherwise). Never from request input. Scope: "system" or
    "user" systemd, or "schtasks" for the Windows scheduled-task model
    the full Windows installer registers."""
    raw = os.environ.get("TO_SERVICE_UNITS", "")
    scope = os.environ.get("TO_SERVICE_SCOPE",
                           "schtasks" if os.name == "nt" else "system")
    default = (list(WINDOWS_TASKS[:3]) if scope == "schtasks"
        else list(_DEFAULT_UNITS))
    units = [u.strip() for u in raw.split(",") if u.strip()] or default
    name_re = _TASK_RE if scope == "schtasks" else _UNIT_RE
    valid = all(name_re.match(u) for u in units) and \
        scope in ("system", "user", "schtasks")
    return {"units": units, "scope": scope, "valid": valid}


def _schtasks_state(u):
    import subprocess
    r = subprocess.run(
        ["schtasks", "/Query", "/TN", u, "/FO", "LIST"],
        capture_output=True, text=True)
    if r.returncode != 0:
        return "inactive"
    st = "unknown"
    for line in r.stdout.splitlines():
        if "Status:" in line or ":" in line:
            st = "active" if "Running" in line or \
                "" in line else "inactive"
    return st


def _systemd_state(scope, u):
    import subprocess
    cmd = ["systemctl", "--user"] if scope == "user" \
        else ["systemctl"]
    ld = subprocess.run(
        [*cmd, "show", u, "-p", "LoadState", "--value"],
        capture_output=True, text=True)
    if ld.stdout.strip() == "not-found":
        return "not installed"
    r = subprocess.run([*cmd, "is-active", u],
                       capture_output=True, text=True)
    return ((r.stdout.strip() or "unknown")
            if r.returncode == 0 else (r.stdout.strip() or "inactive"))


def _managed_service_state(scope, u):
    if scope == "schtasks":
        return _schtasks_state(u)
    return _systemd_state(scope, u)


def _service_status() -> dict:
    """Status of application-managed services — systemd units (system or
    user scope), Windows scheduled tasks, or an honest unmanaged report
    where no service manager is installed."""
    import shutil
    cfg = _managed_config()
    scope = cfg["scope"]
    tool = {"system": "systemctl", "user": "systemctl",
            "schtasks": "schtasks"}[scope]
    out = {"managed": shutil.which(tool) is not None,
           "scope": scope, "config_valid": cfg["valid"], "services": []}
    for u in cfg["units"]:
        state = (_managed_service_state(scope, u) if out["managed"]
                 else "unmanaged")
        out["services"].append({"unit": u, "state": state})
    return out


def _restart_marker() -> "Path":
    from pathlib import Path
    return Path(current_app.instance_path) / _RESTART_FLAG


def _active_work_count() -> int:
    from ..execution import Execution, ExecutionState
    return Execution.query.filter(Execution.state.in_([
        ExecutionState.DISPATCHED, ExecutionState.PREPARING,
        ExecutionState.RUNNING, ExecutionState.COLLECTING,
        ExecutionState.NORMALIZING])).count()


def _schtasks_invocation(unit):
    import subprocess
    r = subprocess.run(
        ["schtasks", "/Query", "/TN", unit, "/FO", "LIST", "/V"],
        capture_output=True, text=True, timeout=10)
    ident = "missing"
    for line in r.stdout.splitlines():
        if "Last Run Time" in line:
            ident = line.split(":", 1)[1].strip()
    return ident


def _systemd_invocation(unit, scope):
    import subprocess
    cmd = ["systemctl", "--user"] if scope == "user" else ["systemctl"]
    r = subprocess.run([*cmd, "show", unit, "-p", "MainPID", "--value"],
                       capture_output=True, text=True, timeout=10)
    return r.stdout.strip() or "0"


def _unit_invocation(unit, scope):
    try:
        if scope == "schtasks":
            return _schtasks_invocation(unit)
        return _systemd_invocation(unit, scope)
    except Exception:
        return "error"


def _unit_invocations(units: list, scope: str) -> dict:
    """Pre-request invocation identity per service — systemd MainPID,
    schtasks last-run timestamp — so a restart is proven by a NEW
    invocation, not merely by the service being active."""
    return {u: _unit_invocation(u, scope) for u in units}


def _resolve_pending_restart(status: dict, marker) -> None:
    """Resolve pending ONLY on helper-confirmed evidence of a NEW
    invocation per service — never merely because units are active
    (they may be the original processes if the helper never launched).
    Helper evidence distinguishes verified restart from false-positive
    liveness; missing evidence ages out to failed."""
    import json as _j
    if not marker.exists():
        return
    try:
        rec = _j.loads(marker.read_text())
    except Exception:
        return
    if rec.get("result") != "pending":
        return
    states = {s["unit"]: s["state"] for s in status["services"]}
    age = 0.0
    try:
        req = datetime.fromisoformat(rec["requested_at"])
        age = (datetime.now(timezone.utc) - req).total_seconds()
    except Exception:
        pass
    evidence = rec.get("evidence") or {}
    confirmed = bool(evidence) and all(
        evidence.get(u, {}).get("restarted") is True
        and evidence.get(u, {}).get("new") !=
            evidence.get(u, {}).get("old")
        and states.get(u) == "active"
        for u in rec.get("units", []))
    if confirmed:
        rec["result"] = "done"
        rec["basis"] = "helper_confirmed"
    elif age > 60:
        rec["result"] = "failed"
        rec["basis"] = ("no_helper_evidence" if not evidence
                        else "partial_or_no_new_invocation")
        rec["failed_states"] = states
    else:
        return                                   # still settling
    rec["resolved_at"] = datetime.now(timezone.utc).isoformat()
    marker.write_text(_j.dumps(rec))
    record_audit(rec.get("requested_by", "?"),
                 "services.restart_result",
                 f"{rec['result']} ({rec.get('basis')}) — {states}")


@system_bp.route("/health")
@role_required(Role.ADMIN)
def system_health():
    status = _service_status()
    marker = _restart_marker()
    _resolve_pending_restart(status, marker)
    last_restart = None
    if marker.exists():
        import json as _j
        try:
            last_restart = _j.loads(marker.read_text())
        except Exception:
            pass
    healthy = (not status["managed"]) or all(
        s["state"] == "active" for s in status["services"])
    report_files = None
    try:
        from ..reporting.scheduled import report_files_cap_state
        report_files = report_files_cap_state()
    except Exception:
        report_files = None
    tm_storage_rows = []
    tm_storage_error = ""
    tm_storage_jobs = {"queued": 0, "running": 0, "deletion_pending": 0,
                       "deletion_failed": 0, "latest": None}
    try:
        from .. import modules
        if modules.is_enabled(modules.MODULE_TM):
            from ..tm.storage_svc import configured_storage_health
            from ..tm.storage_models import TMStorageDeletion, TMStorageMigration
            tm_storage_rows = configured_storage_health(probe=True)
            tm_storage_jobs["queued"] = TMStorageMigration.query.filter_by(
                status="queued").count()
            tm_storage_jobs["running"] = TMStorageMigration.query.filter_by(
                status="running").count()
            tm_storage_jobs["deletion_pending"] = TMStorageDeletion.query.filter_by(
                status="pending").count()
            tm_storage_jobs["deletion_failed"] = TMStorageDeletion.query.filter_by(
                status="failed").count()
            tm_storage_jobs["latest"] = TMStorageMigration.query.order_by(
                TMStorageMigration.created_at.desc()).first()
    except Exception as exc:
        tm_storage_error = str(exc)[:500]
    audit_integrity = None
    audit_integrity_error = ""
    try:
        from ..audit_integrity import integrity_display_status
        audit_integrity = integrity_display_status()
    except Exception as exc:
        audit_integrity_error = str(exc)[:500]
    time_monitoring = None
    time_latest_check = None
    time_monitor_error = ""
    try:
        from ..time_monitor import latest_check, time_status
        time_monitoring = time_status()
        time_latest_check = (latest_check(time_monitoring["source"])
                             if time_monitoring["configured"] else None)
    except Exception as exc:
        time_monitor_error = str(exc)[:500]
    operational_log_health = None
    operational_log_error = ""
    try:
        from ..op_log_retention import retention_status
        from ..op_log_integrity import operational_integrity_display_status
        from .. import log_output
        operational_log_health = retention_status()
        operational_log_health["output"] = log_output.status()
        operational_log_health["integrity"] = operational_integrity_display_status()
    except Exception as exc:
        operational_log_error = str(exc)[:500]
    alarm_rows = []
    alarm_config = None
    alarm_error = ""
    try:
        from ..alarms import (alarm_configuration, current_alarms,
                              evaluate_alarms)
        evaluate_alarms()
        alarm_rows = current_alarms(include_acknowledged=True)
        alarm_config = alarm_configuration()
    except Exception as exc:
        db.session.rollback()
        alarm_error = str(exc)[:500]
    return render_template(
        "system/health.html", status=status, healthy=healthy,
        active_work=_active_work_count(), last_restart=last_restart,
        restart_form=ApplyForm(), report_files=report_files,
        tm_storage_rows=tm_storage_rows, tm_storage_error=tm_storage_error,
        tm_storage_jobs=tm_storage_jobs,
        audit_integrity=audit_integrity,
        audit_integrity_error=audit_integrity_error,
        time_monitoring=time_monitoring,
        time_latest_check=time_latest_check,
        time_monitor_error=time_monitor_error,
        operational_log_health=operational_log_health,
        operational_log_error=operational_log_error,
        alarm_rows=alarm_rows, alarm_config=alarm_config,
        alarm_error=alarm_error,
        alarm_form=ApplyForm(),
        time_form=ApplyForm())


@system_bp.route("/alarms/<alarm_id>/acknowledge", methods=["POST"])
@role_required(Role.ADMIN)
def system_alarm_acknowledge(alarm_id):
    """Acknowledge one active alarm with mandatory audited comment."""
    from ..alarms import AlarmError, acknowledge_alarm
    from ..models import SystemAlarm
    ApplyForm().validate_on_submit()
    row = db.session.get(SystemAlarm, alarm_id)
    if row is None:
        abort(404)
    try:
        acknowledge_alarm(
            row, comment=request.form.get("comment", ""),
            actor_key=current_user.username, actor_user=current_user)
        db.session.commit()
    except AlarmError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)
    except Exception as exc:
        db.session.rollback()
        flash(f"Alarm acknowledgement was refused: {exc}", "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)
    flash("Alarm acknowledged; the condition is monitored for re-raise or resolution.", "success")
    return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)


@system_bp.route("/alarm-settings", methods=["POST"])
@role_required(Role.ADMIN)
def system_alarm_settings_save():
    """Save alarm re-raise and detection thresholds with audit evidence."""
    from ..alarms import save_alarm_configuration
    ApplyForm().validate_on_submit()
    try:
        save_alarm_configuration({
            "acknowledgement_period_hours": request.form.get(
                "acknowledgement_period_hours", ""),
            "external_seal_unreachable_hours": request.form.get(
                "external_seal_unreachable_hours", ""),
            "log_storage_threshold_percent": request.form.get(
                "log_storage_threshold_percent", ""),
            "unreviewed_audit_age_days": request.form.get(
                "unreviewed_audit_age_days", ""),
        }, actor_key=current_user.username, actor_user=current_user,
            reason=request.form.get("reason", ""))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)
    except Exception as exc:
        db.session.rollback()
        flash(f"Alarm settings were refused: {exc}", "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)
    _emit_oplog_config_event("Alarm settings saved", OPERATIONAL_CONFIG_EVENT)
    flash("Alarm settings saved.", "success")
    return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)


@system_bp.route("/alarms/evaluate", methods=["POST"])
@role_required(Role.ADMIN)
def system_alarm_evaluate_now():
    """Run one explicit evidence-backed alarm evaluation pass."""
    from ..alarms import evaluate_alarms
    ApplyForm().validate_on_submit()
    try:
        result = evaluate_alarms()
        flash(f"Alarm evaluation completed: {result.get('open', 0)} open, "
              f"{result.get('active', 0)} active.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(f"Alarm evaluation failed: {exc}", "error")
    return redirect(url_for(SYSTEM_SYSTEM_HEALTH) + SYSTEM_ALARMS_FRAGMENT)


@system_bp.route("/time-monitoring", methods=["POST"])
@role_required(Role.ADMIN)
def time_monitoring_config_save():
    """Configure the NTP clock source and drift alarm threshold.

    Validation happens before either settings row is staged; the settings
    mutation and mandatory configuration audit record then share one commit.
    """
    from ..audit_foundation import AuditReasonRequired
    from ..time_monitor import (TimeSourceError, save_time_configuration)
    ApplyForm().validate_on_submit()
    try:
        save_time_configuration(
            actor_key=current_user.username, actor_user=current_user,
            source=request.form.get("time_source", ""),
            threshold_seconds=request.form.get("drift_threshold_seconds", ""),
            reason=request.form.get("reason", ""))
        db.session.commit()
    except (TimeSourceError, AuditReasonRequired) as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception as exc:
        db.session.rollback()
        flash(f"Time monitoring configuration could not be saved: {exc}",
              "error")
    else:
        flash("Time monitoring configuration saved.", "info")
    return redirect(url_for(SYSTEM_SYSTEM_HEALTH))


@system_bp.route("/time-monitoring/check", methods=["POST"])
@role_required(Role.ADMIN)
def time_monitoring_check_now():
    """Administrator-triggered clock comparison, using the saved source."""
    from ..time_monitor import perform_clock_check
    ApplyForm().validate_on_submit()
    try:
        row = perform_clock_check(commit=True)
    except Exception as exc:
        db.session.rollback()
        flash(f"Clock check could not be completed: {exc}", "error")
    else:
        if row is None:
            flash("time not monitored — configure an NTP time source first.",
                  "error")
        elif row.status == "error":
            flash(f"Clock check failed: {row.error}", "error")
        elif row.status == "over_threshold":
            flash(f"Clock drift {row.drift_seconds:+.3f}s exceeds the "
                  f"{row.threshold_seconds:.3f}s threshold.", "error")
        else:
            flash(f"Clock drift is {row.drift_seconds:+.3f}s.", "info")
    return redirect(url_for(SYSTEM_SYSTEM_HEALTH))


@system_bp.route("/services/restart", methods=["POST"])
@role_required(Role.ADMIN)
def restart_services():
    """Restart the platform-managed services through systemd — the
    mechanism the package itself installed. Detached via a new session
    so completion does not depend on this web request surviving its own
    restart. Never touches remote workers or their KRE processes."""
    import json as _j
    if not ApplyForm().validate_on_submit():
        abort(400)
    status = _service_status()
    if not status["managed"]:
        flash("No managed services — this installation runs without "
              "systemd units (isolated/dev mode). Nothing to restart.",
              "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH))
    if not status["config_valid"]:
        flash("Service configuration invalid — refusing to restart "
              "unrecognized unit names.", "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH))
    active = _active_work_count()
    if active:
        flash(f"Restart deferred — {active} execution(s) still active. "
              "Wait for them to finish or cancel them first; restarting "
              "mid-run loses the portal-side collect/normalize step.",
              "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH))
    marker = _restart_marker()
    if marker.exists():
        flash("A restart was already requested — refusing a duplicate "
              "request. Check System health for its result.", "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH))
    units = [s["unit"] for s in status["services"]]
    scope = _managed_config()["scope"]
    reason = _submitted_configuration_reason()
    if reason is None:
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH))
    pre_inv = _unit_invocations(units, scope)
    if scope == "schtasks":
        ctl = ["schtasks"]
    elif scope == "user":
        ctl = ["systemctl", "--user"]
    else:
        ctl = ["systemctl"]
    # Independent completion: the service manager performs the restart;
    # the helper only reports the outcome into the marker afterwards.
    if scope == "schtasks":
        ident = ("subprocess.run(['schtasks','/Query','/TN',u,'/FO','LIST','/V'],capture_output=True,text=True).stdout")
        actions = ("for u in units:\n"
                   "    subprocess.run(['schtasks','/End','/TN',u])\n"
                   "time.sleep(2)\n"
                   "ok=True\n"
                   "for u in units:\n"
                   "    nr=subprocess.run(['schtasks','/Run','/TN',u]); ok = ok and nr.returncode==0\n"
                   "    new_id=''\n"
                   "    for ln in " + ident + ".splitlines():\n"
                   "        if 'Last Run Time' in ln: new_id=ln.split(':',1)[1].strip()\n"
                   "    ev[u]={'old':pre.get(u),'new':new_id,'restarted':nr.returncode==0}\n")
    else:
        ident = ("subprocess.run([*ctl,'show',u,'-p','MainPID','--value'],capture_output=True,text=True).stdout.strip()")
        actions = (f"ctl={ctl!r}\nunits={units!r}\n"
                   "for u in units:\n"
                   "    nr=subprocess.run([*ctl,'restart',u]); \n"
                   "    new_id=" + ident + "\n"
                   "    ev[u]={'old':pre.get(u),'new':new_id,'restarted':nr.returncode==0 and new_id not in ('0','',pre.get(u))}\n"
                   "ok=all(v['restarted'] for v in ev.values())\n")
    helper = (
        "import json,subprocess,sys,time\n"
        "from pathlib import Path\n"
        f"m=Path({str(marker)!r})\n"
        # Allow the dispatching request to finish before we restart the
        # portal serving it — killing it mid-response yields curl 000
        # and can truncate the marker's helper_unit write.
        "time.sleep(8)\n"
        f"units={units!r}\n"
        f"pre={pre_inv!r}\n"
        "ev={}\n"
        + actions +
        "d=json.loads(m.read_text())\n"  # noqa: E501
        "d['evidence']=ev\n"
        "d['helper_result']='done' if ok else 'failed'\n"
        "m.write_text(json.dumps(d))\n"
        "sys.exit(0 if ok else 1)\n")
    helper_path = marker.parent / "restart-helper.py"
    from ..audit_foundation import write_audit_record
    write_audit_record(
        current_user.username, "services.restart_requested",
        ", ".join(units), actor_user=current_user,
        event_code=audit_events.AUDIT_EVENT_SYSTEM_OPERATION,
        object_type="service_set", object_id=scope, reason=reason,
        changes={
            "restart_request": {"old": "absent", "new": "pending"},
            "units": {"old": [], "new": units},
            "scope": {"old": "", "new": scope},
        }, enforce_reason=True)
    try:
        marker.write_text(_j.dumps({
            "requested_by": current_user.username,
            "requested_at": datetime.now(timezone.utc).isoformat(),
            "units": units, "scope": scope,
            "pre_invocations": pre_inv, "result": "pending"}))
        helper_path.write_text(helper)
    except Exception:
        db.session.rollback()
        marker.unlink(missing_ok=True)
        helper_path.unlink(missing_ok=True)
        raise
    try:
        launched = _launch_restart_helper(helper_path, scope)
    except Exception:
        db.session.rollback()
        marker.unlink(missing_ok=True)
        helper_path.unlink(missing_ok=True)
        raise
    if not launched:
        db.session.rollback()
        marker.unlink(missing_ok=True)
        helper_path.unlink(missing_ok=True)
        flash("Restart could not be dispatched through the service "
              "manager.", "error")
        return redirect(url_for(SYSTEM_SYSTEM_HEALTH))
    # Bind this request to the exact helper unit/task it dispatched —
    # evidence collection and cleanup must not depend on globbing.
    rec = _j.loads(marker.read_text())
    rec["helper_unit"] = launched
    marker.write_text(_j.dumps(rec))
    db.session.commit()
    flash(f"Restart dispatched via {launched} — watch System health "
          "for the writeback result.", "info")
    return redirect(url_for(SYSTEM_SYSTEM_HEALTH))


def _launch_restart_helper(helper_path, scope: str) -> "bool | str":
    """Dispatch the restart helper as an INDEPENDENT async unit:
    a uniquely-named transient systemd service (scope would run
    SYNCHRONOUSLY — not fire-and-forget), or a unique one-shot
    schtasks task. No silent Popen: if no service-manager launch is
    available the caller fails the request explicitly. Returns a
    truthy launch label or False."""
    import shutil, subprocess, uuid
    py = sys.executable or "python3"
    uid = uuid.uuid4().hex[:8]
    if scope in ("user", "system") and shutil.which("systemd-run"):
        unit = f"{LINUX_RESTART_HELPER_PREFIX}{uid}.service"
        cmd = ["systemd-run"]
        if scope == "user":
            cmd.append("--user")
        # Transient SERVICE (not --scope): asynchronous, own cgroup,
        # survives the portal's KillMode=control-group kill. Do NOT set
        # Type=oneshot — StartUnit then blocks until the helper exits,
        # synchronizing the request with the helper's full runtime.
        cmd += ["--unit=" + unit, "--collect", "--same-dir", "--",
                py, str(helper_path)]
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=15)
        if r.returncode == 0:
            return unit
        return False
    if scope == "schtasks" and shutil.which("schtasks"):
        task = f"{WINDOWS_RESTART_HELPER_PREFIX}{uid}"
        # Unique name per request — no shared-name overwrite; /Create
        # checked BEFORE /Run so a stale task is never relaunched.
        tr = f'"{py}" "{helper_path}"'
        c = subprocess.run(["schtasks", "/Create", "/TN", task,
                            "/SC", "ONCE", "/ST", "00:00", "/RU",
                            "SYSTEM", "/TR", tr],
                           capture_output=True, text=True, timeout=15)
        if c.returncode != 0:
            return False                     # creation failed — report
        r = subprocess.run(["schtasks", "/Run", "/TN", task],
                           capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            subprocess.run(["schtasks", "/Delete", "/TN", task, "/F"],
                           capture_output=True)
            return False
        return task
    return False


@system_bp.route("/infrastructure")
@role_required(Role.ADMIN)
def infrastructure():
    record_page_view(current_user.username, "infrastructure")
    runner_form = RunnerForm()
    runtime_form = RuntimeForm()
    return _render_infrastructure(runner_form, runtime_form)


def _pb_endpoint_hints() -> list:
    """Candidate PB endpoints for remote workers — hostname, FQDN, the
    address the admin is browsing with, and this host's IPv4s. All
    offline; reachability from a given worker is not guaranteed."""
    import socket
    seen, hints = set(), []

    def add(v):
        v = (v or "").strip("[]").strip()
        if v and v not in seen:
            seen.add(v)
            hints.append(v)

    try:
        add(socket.getfqdn())
        add(socket.gethostname())
    except Exception:
        pass
    try:
        host = request.host.split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            add(host)
    except Exception:
        pass
    try:
        # UDP connect sends nothing — reveals the primary route iface
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            add(s.getsockname()[0])
    except Exception:
        pass
    try:
        for _f, _t, _p, _c, sa in socket.getaddrinfo(
                socket.gethostname(), None, socket.AF_INET):
            if not sa[0].startswith("127."):
                add(sa[0])
    except Exception:
        pass
    return hints


def _render_infrastructure(runner_form, runtime_form):
    from ..execution import Runner, RuntimeConnection
    try:
        from .. import runner_readiness
        runner_readiness.poll_all_pending()
    except Exception:
        pass  # readiness reconcile must never break the page
    from ..execution import Project
    runner_form.allowed_projects.choices = [
        (p.id, p.name) for p in Project.query.all()]
    runtime_form.runner_id = ""
    runners = [x for x in Runner.query.all()
               if not x.name.startswith("fx-")]
    fixture_runners = [x for x in Runner.query.all()
                       if x.name.startswith("fx-")]
    runtimes = [x for x in RuntimeConnection.query.all()
                if not (x.runner and x.runner.name.startswith("fx-"))]
    from datetime import datetime, timedelta, timezone
    _now = datetime.now(timezone.utc)
    for x in Runner.query.all():
        # freshness: heartbeat within 120s => live; older => last seen
        hb = x.heartbeat_at
        if hb is not None and hb.tzinfo is None:
            hb = hb.replace(tzinfo=timezone.utc)
        x.fresh = (hb is not None and
                   (_now - hb) < timedelta(seconds=120))
    per_runner = {}
    unbound = []
    for rt in runtimes:
        if rt.runner_id and rt.runner:
            per_runner.setdefault(rt.runner_id, []).append(rt)
        else:
            unbound.append(rt)
    from ..secrets_store import list_secret_meta
    try:
        _meta = list_secret_meta()
        secret_names = sorted(s["name"] for s in _meta)
        runtime_secret_names = sorted(
            s["name"] for s in _meta if s["kind"] == "runtime")
    except Exception:
        secret_names = []
        runtime_secret_names = []
    return render_template(
        "system/infrastructure.html",
        runners=runners, runtimes=runtimes,
        per_runner=per_runner, unbound=unbound,
        fixture_runners=fixture_runners,
        runner_form=runner_form, runtime_form=runtime_form,
        runner_choices=[(r.id, r.name) for r in Runner.query.all()],
        bb_installer=_bb_worker_installer_asset(),
        bb_linux_worker=_bb_linux_worker_asset(),
        bb_sources=_bb_sources_asset(),
        pb_hints=_pb_endpoint_hints(),
        secret_names=secret_names,
        runtime_secret_names=runtime_secret_names,
        all_projects=Project.query.order_by(Project.name).all(),
        readiness_help=_readiness_help(),
    )


def _readiness_help():
    from ..runtime_profiles import READINESS_HELP
    return READINESS_HELP


def _new_runner_from_form(form, kind):
    import json
    from ..execution import Runner
    return Runner(
        name=form.name.data.strip(),
        description=form.description.data or "",
        os_arch=form.os_arch.data or "",
        connection_mode="local" if kind == "local" else "remote",
        target_type=kind,
        workspace_root=form.workspace_root.data or "",
        max_slots=form.max_slots.data or 1,
        # An empty multi-select posts [""], not [] — strip blanks or
        # the empty string becomes a one-entry scope that excludes
        # every real project.
        allowed_projects=json.dumps(
            [p for p in (form.allowed_projects.data or []) if p]),
    )


def _create_buildbot_runner(runner):
    import secrets as _secrets
    from .. import buildbot_cfg
    from ..secrets_store import SecretError, store_secret
    db.session.add(runner)
    db.session.flush()
    worker = buildbot_cfg.ensure_worker_name(runner)
    ref = f"buildbot-worker-{worker}"
    password = _secrets.token_urlsafe(24)
    try:
        store_secret(current_app._get_current_object(), ref,
                     "buildbot", password,
                     {"purpose": "pb worker password"}, commit=False)
    except SecretError as exc:
        db.session.rollback()
        flash(f"Worker credential could not be stored — {exc}", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    runner.bb_credential_ref = ref
    record_audit(current_user.username, RUNNER_CREATED, runner.name)
    buildbot_cfg.sync()
    return _one_time_secret_page(
        "Buildbot worker credentials",
        (("Runner", runner.name), ("Worker name", worker),
         ("Worker password", password)),
        SYSTEM_INFRASTRUCTURE)


def _store_ssh_key_text(runner, key_text):
    from ..secrets_store import SecretError, store_secret
    ref = f"ssh-{runner.name[:24]}"
    try:
        store_secret(current_app._get_current_object(),
                     ref, "ssh", key_text,
                     {"purpose": "ssh target private key"}, commit=False)
    except SecretError as exc:
        db.session.rollback()
        flash(f"SSH key could not be stored — {exc}", "error")
        return ""
    return ref


def _create_ssh_runner(runner, form):
    from .. import buildbot_cfg
    host = (form.ssh_host.data or "").strip()
    user = (form.ssh_username.data or "").strip()
    if not host or not user:
        flash("SSH targets require a host and SSH username.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    runner.ssh_host = host
    runner.ssh_port = form.ssh_port.data or 22
    runner.ssh_username = user
    runner.ssh_workdir = (form.ssh_workdir.data or "").strip()
    key_text = (form.ssh_key.data or "").strip()
    ref = (form.ssh_credential_ref.data or "").strip()
    if key_text:
        ref = _store_ssh_key_text(runner, key_text)
        if not ref:
            return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    if not ref:
        flash("SSH targets need a credential — select an "
              "existing secret or paste a private key.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    runner.ssh_credential_ref = ref
    db.session.add(runner)
    record_audit(current_user.username, RUNNER_CREATED, runner.name)
    buildbot_cfg.sync()
    flash("SSH target saved — run Test Connection and approve "
          "the host key before dispatch.", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runners", methods=["POST"])
@role_required(Role.ADMIN)
def create_runner():
    """Add an execution target. target_type picks the delivery path."""
    from .. import buildbot_cfg
    from ..execution import Project, Runner
    form = RunnerForm()
    form.allowed_projects.choices = [
        (p.id, p.name) for p in Project.query.all()]
    if form.validate_on_submit():
        kind = form.target_type.data or "local"
        if Runner.query.filter_by(
                name=form.name.data.strip()).first() is not None:
            flash("An execution target with that name already exists.", "error")
            return redirect(url_for(SYSTEM_INFRASTRUCTURE))
        runner = _new_runner_from_form(form, kind)
        if kind == "buildbot-worker":
            return _create_buildbot_runner(runner)
        if kind == "ssh":
            return _create_ssh_runner(runner, form)
        db.session.add(runner)
        record_audit(current_user.username, RUNNER_CREATED, runner.name)
        buildbot_cfg.sync()
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runners/<runner_id>/toggle",
                 methods=["POST"])
@role_required(Role.ADMIN)
def toggle_runner(runner_id):
    """Enable/disable a target. Disabled = excluded from assignment —
    queued rows already assigned stay bound to it (never silently
    retargeted); running work is untouched."""
    from ..execution import Runner
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None:
        abort(404)
    runner.enabled = not runner.enabled
    record_audit(current_user.username, "runner.toggle", runner.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runners/<runner_id>/remove",
                 methods=["POST"])
@role_required(Role.ADMIN)
def remove_runner(runner_id):
    """Remove a target — refused while any non-terminal execution
    references it or a runtime is still bound. The admin disables and
    unbinds first; nothing is silently redirected or abandoned."""
    from ..execution import (Execution, ExecutionState, Runner,
                             RuntimeConnection)
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None:
        abort(404)
    bound = RuntimeConnection.query.filter_by(
        runner_id=runner.id).count()
    if bound:
        flash(f"Cannot remove {runner.name} — {bound} runtime "
              "installation(s) still bound. Remove or rebind them "
              "first.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    active = Execution.query.filter(
        Execution.runner_id == runner.id,
        Execution.state.in_([
            ExecutionState.QUEUED, ExecutionState.DISPATCHED,
            ExecutionState.PREPARING, ExecutionState.RUNNING,
            ExecutionState.COLLECTING, ExecutionState.NORMALIZING,
            ExecutionState.FINALIZING, ExecutionState.CANCEL_REQUESTED,
        ])).count()
    if active:
        flash(f"Cannot remove {runner.name} — {active} execution(s) "
              "still reference it. Cancel or let them finish first.",
              "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    name = runner.name
    Execution.query.filter_by(runner_id=runner.id).update(
        {"runner_id": None}, synchronize_session=False)
    db.session.delete(runner)
    record_audit(current_user.username, "runner.removed", name)
    flash(f"Target {name} removed.", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


def _test_buildbot_worker(runner, utcnow):
    try:
        from ..adapters.buildbot import BuildbotAdapter
        online = {w.get("name") for w in
                  BuildbotAdapter.from_settings().workers()
                  if w.get("connected_to")}
    except Exception as exc:
        runner.check_status, runner.check_error = (
            "fail", f"master unreachable — {exc}")
        flash(f"Worker check failed: {exc}", "error")
        return
    if runner.bb_worker_name in online:
        runner.check_status, runner.check_error = "ok", ""
        runner.health, runner.heartbeat_at = "ok", utcnow()
        flash(f"Worker {runner.bb_worker_name} connected.", "info")
        return
    runner.check_status = "unregistered"
    runner.check_error = ("worker has not connected — install/run it on "
                          "the host first")
    runner.health = "unreachable"
    flash("Worker not connected — the portal record exists but no worker "
          "has registered.", "error")


def _test_ssh_runner(runner, runtime_model, utcnow):
    try:
        from .. import ssh_check
        rts = runtime_model.query.filter_by(
            runner_id=runner.id, enabled=True).all()
        res = ssh_check.check_target(runner, rts)
    except Exception as exc:
        runner.check_status, runner.check_error = (
            "fail", f"check unavailable — {exc}")
        flash(f"SSH check could not run: {exc}", "error")
        return
    runner.check_status = res.status
    runner.check_error = res.error
    if res.status == "ok":
        runner.health, runner.heartbeat_at = "ok", utcnow()
        flash("SSH connection verified — all checks passed.", "info")
    elif res.status == "unverified":
        # The discovered fingerprint is what the admin approves — stored
        # in check_error so the Approve action can pin exactly the
        # displayed key (re-fetched and matched server-side at approval).
        runner.check_error = res.fingerprint
        flash(f"Host key needs approval — {res.key_alg} "
              f"{res.fingerprint}. Verify it against the host's known "
              "key, then Approve.", "error")
    else:
        runner.health = "unreachable"
        flash(f"SSH check failed at {res.stage}: {res.error}", "error")


@system_bp.route("/infrastructure/runners/<runner_id>/test",
                 methods=["POST"])
@role_required(Role.ADMIN)
def test_runner(runner_id):
    """Admin 'Test' per target type — records check_status/error/at:

    - local            trivially ok (the portal host itself)
    - buildbot-worker  PB worker currently connected?
      unregistered/unreachable are distinct from ok.
    - ssh              staged probe: reachability -> host-key ->
      authentication -> workdir -> sftp -> runner prerequisites.
      A first-contact host returns its fingerprint for approval —
      that is a required step, not a failure.
    """
    from ..execution import Runner, RuntimeConnection, utcnow
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None:
        abort(404)
    runner.check_at = utcnow()
    if runner.target_type == "local":
        runner.check_status, runner.check_error = "ok", ""
        flash("Local target — always available on this host.", "info")
    elif runner.target_type == "buildbot-worker":
        _test_buildbot_worker(runner, utcnow)
    elif runner.target_type == "ssh":
        _test_ssh_runner(runner, RuntimeConnection, utcnow)
    record_audit(current_user.username, "runner.test", runner.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runners/<runner_id>/approve-hostkey",
                 methods=["POST"])
@role_required(Role.ADMIN)
def approve_hostkey(runner_id):
    """Pin the displayed host key — the admin saw the fingerprint in
    the check output; we re-fetch and require it to match the value
    shown, so a key swapped between display and approval is rejected."""
    from ..execution import Runner, utcnow
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None or runner.target_type != "ssh":
        abort(404)
    expected = (request.form.get("fingerprint") or "").strip()
    try:
        from .. import ssh_check
        alg, fp = ssh_check.probe_host_key(
            runner.ssh_host, runner.ssh_port or 22)
    except Exception as exc:
        flash(f"Could not fetch host key — {exc}", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    if not expected or fp != expected:
        flash(f"Refusing to pin — displayed fingerprint "
              f"{expected or '(none)'} does not match the host's "
              f"current key {fp}. Re-run Test Connection.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    runner.ssh_host_key_alg = alg
    runner.ssh_host_key_fingerprint = fp
    runner.check_status, runner.check_error = "", ""
    runner.check_at = utcnow()
    record_audit(current_user.username, "runner.hostkey_approved",
                 runner.name)
    flash(f"Host key pinned: {alg} {fp}", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runners/<runner_id>/issue-bb-secret",
                 methods=["POST"])
@role_required(Role.ADMIN)
def issue_bb_secret(runner_id):
    """(Re)issue the per-worker PB password — plaintext shown once,
    same pattern as the agent token. Old password stops working."""
    import secrets as _secrets
    from .. import buildbot_cfg
    from ..execution import Runner
    from ..secrets_store import store_secret
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None or runner.target_type != "buildbot-worker":
        abort(404)
    worker = buildbot_cfg.ensure_worker_name(runner)
    ref = f"buildbot-worker-{worker}"
    password = _secrets.token_urlsafe(24)
    store_secret(current_app._get_current_object(), ref, "buildbot",
                 password, {"purpose": "pb worker password"},
                 internal=True, commit=False)
    runner.bb_credential_ref = ref
    record_audit(current_user.username, "runner.bb_secret_issued",
                 runner.name)
    buildbot_cfg.sync()
    return _one_time_secret_page(
        "Buildbot worker password reissued",
        (("Runner", runner.name), ("Worker name", worker),
         ("Worker password", password)),
        SYSTEM_INFRASTRUCTURE)


def _select_runtime_runner(form, want_mode):
    from ..execution import Runner
    if form.runner_id.data and form.runner_id.data.strip():
        runner = db.session.get(Runner, form.runner_id.data.strip())
        if runner is None or not runner.enabled:
            flash("Selected runner is unavailable.", "error")
            return None, True
        if runner.connection_mode != want_mode:
            flash(f"Runner {runner.name!r} is a "
                  f"{runner.connection_mode} host — a {want_mode} "
                  "runtime cannot be bound to it.", "error")
            return None, True
        return runner, False
    runner = Runner.query.filter_by(connection_mode=want_mode).first()
    if runner is None:
        runner = Runner(
            name="local",
            connection_mode=want_mode,
            os_arch="local",
            max_slots=4)
        db.session.add(runner)
        db.session.flush()
    return runner, False


def _runtime_kind_from_form():
    kind = (request.form.get("runtime_kind") or "kre").strip()[:16]
    if kind not in ("kre", "playwright", "cypress", "robot",
                    "pytest", "behave", "gtest", "jest",
                    "postman", "bruno"):
        return "kre"
    return kind


def _runtime_license_config(kind, credential_ref_error):
    mode = (request.form.get("licensing_mode") or "online").strip()
    if mode not in ("online", "offline", "private"):
        mode = "online"
    if kind != "kre":
        mode = "online"
    refs_json, refs_error = _license_refs_from_form()
    server_url = (request.form.get("license_server_url") or "").strip()
    org_id, org_error = _license_org_id_from_form()
    if kind != "kre" or mode == "offline":
        org_id, org_error = "", ""
    refs_error = refs_error or org_error
    if mode == "offline" and not refs_error and credential_ref_error:
        credential_ref_error = ""  # offline needs no api-key credential
    if mode == "private" and not server_url:
        refs_error = (refs_error or "private licensing mode requires a license "
                      "server URL")
    return (mode, refs_json, refs_error, server_url, org_id,
            credential_ref_error)


def _new_runtime_from_form(form, runner, is_remote, kind,
                           licensing_mode, license_refs_json, license_server_url,
                           license_org_id):
    from ..execution import RuntimeConnection
    return RuntimeConnection(
        name=form.name.data.strip(),
        description=form.description.data or "",
        runner_id=runner.id,
        transport=(runner.target_type if is_remote else "local"),
        executable_path=form.executable_path.data.strip(),
        workspace_root=form.workspace_root.data or "",
        git_ssh_key_path=form.git_ssh_key_path.data or "",
        credential_ref=(form.credential_ref.data or "").strip(),
        credential_file=(form.credential_file.data or "").strip(),
        licensing_mode=licensing_mode,
        license_refs=license_refs_json,
        license_server_url=license_server_url if licensing_mode == "private" else "",
        license_org_id=license_org_id,
        concurrency=form.concurrency.data or 1,
        runtime_kind=kind,
    )


def _record_runtime_secret_associations(runtime):
    from ..secrets_store import record_pending_association
    if runtime.credential_ref:
        record_pending_association(
            runtime.credential_ref, runtime.id, runtime.runner_id,
            commit=False)
    for license_ref in runtime.license_ref_names():
        record_pending_association(
            license_ref, runtime.id, runtime.runner_id, commit=False)


def _flash_runtime_form_errors(form, kre_missing_path, pyfamily_err,
                               credential_ref_error, license_ref_error):
    errs = "; ".join(
        f"{key}: {', '.join(value[:2])}"
        for key, value in form.errors.items())
    if errs:
        flash(f"Runtime not registered — {errs}", "error")
    if kre_missing_path:
        flash("KRE and Robot runtimes require the executable "
              "path on the selected worker (KRE binary or "
              "Python interpreter).", "error")
    if pyfamily_err:
        flash(f"Executable path rejected — {pyfamily_err}", "error")
    if credential_ref_error:
        flash(f"Credential reference rejected — {credential_ref_error}", "error")
    if license_ref_error:
        flash(f"License configuration rejected — {license_ref_error}", "error")
    return bool(errs or kre_missing_path or credential_ref_error
                or license_ref_error or pyfamily_err)


def _runtime_error_response(form, kre_missing_path, pyfamily_err,
                            credential_ref_error, license_ref_error):
    if not _flash_runtime_form_errors(
            form, kre_missing_path, pyfamily_err,
            credential_ref_error, license_ref_error):
        return None
    from ..execution import Project
    runner_form = RunnerForm()
    runner_form.allowed_projects.choices = [
        (project.id, project.name) for project in Project.query.all()]
    return _render_infrastructure(runner_form, form)


@system_bp.route("/infrastructure/runtimes", methods=["POST"])
@role_required(Role.ADMIN)
def create_runtime():
    from ..execution import RuntimeConnection  # noqa: F401  (model registration)
    form = RuntimeForm()
    is_remote = request.form.get("exec_location") == "remote"
    want_mode = "remote" if is_remote else "local"
    runner, runner_error = _select_runtime_runner(form, want_mode)
    if runner_error:
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    kind = _runtime_kind_from_form()
    kre_missing_path = (
        kind in ("kre", "robot", "pytest", "behave")
        and not (form.executable_path.data or "").strip())
    pyfamily_err = _python_family_exec_error(
        kind, form.executable_path.data or "")
    credential_ref_error = _runtime_cred_ref_error(form.credential_ref.data)
    licensing_mode, license_refs_json, license_ref_error, license_server_url, \
        license_org_id, credential_ref_error = _runtime_license_config(
            kind, credential_ref_error)
    if (form.validate_on_submit() and not kre_missing_path
            and not credential_ref_error and not license_ref_error
            and not pyfamily_err):
        runtime = _new_runtime_from_form(
            form, runner, is_remote, kind, licensing_mode,
            license_refs_json, license_server_url, license_org_id)
        db.session.add(runtime)
        db.session.flush()
        _record_runtime_secret_associations(runtime)
        record_audit(current_user.username, "runtime.registered",
                     form.name.data.strip())
    else:
        response = _runtime_error_response(
            form, kre_missing_path, pyfamily_err,
            credential_ref_error, license_ref_error)
        if response is not None:
            return response
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runtimes/<runtime_id>/probe",
                 methods=["POST"])
@role_required(Role.ADMIN)
def probe_runtime(runtime_id):
    """Test connection: executable presence + version probe only. Does not
    install anything, change licensing, or run project tests (§5)."""
    from ..adapters.kre import KreError, probe_version
    from ..execution import RuntimeConnection
    ApplyForm().validate_on_submit()
    rt = db.session.get(RuntimeConnection, runtime_id)
    if rt and rt.runner and rt.runner.connection_mode != "local":
        flash("Remote installation — the portal-host check cannot "
              "verify a remote worker's KRE. Use the target's "
              "connection check instead.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    if rt is None:
        abort(404)
    try:
        version = probe_version(rt.executable_path)
        rt.detected_version = version
        from ..readiness import record_verified, _engine_fp
        record_verified(f"engine_{rt.id}", _engine_fp(rt), commit=False)
        from ..execution import utcnow
        rt.last_check_at = utcnow()
        rt.last_diagnostic = f"probe ok: version {version}"
        flash(f"Probe OK — detected version {version}. Licence readiness is "
              "not implied by executable presence.", "info")
    except KreError as exc:
        from ..execution import utcnow
        rt.last_check_at = utcnow()
        rt.last_diagnostic = str(exc)
        flash(f"Probe failed: {exc}", "error")
    record_audit(current_user.username, "runtime.probe", rt.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runtimes/<runtime_id>/readiness",
                 methods=["POST"])
@role_required(Role.ADMIN)
def runtime_readiness(runtime_id):
    """Check runner readiness on the TARGET — submits the probe on the
    runtime's own builder under the run account (§2.6.0-3). Installs
    nothing, runs no tests. The result lands in last_diagnostic on the
    next poll — the infrastructure page polls pending probes."""
    from ..execution import RuntimeConnection
    from .. import runner_readiness
    ApplyForm().validate_on_submit()
    rt = db.session.get(RuntimeConnection, runtime_id)
    if rt is None:
        abort(404)
    if (rt.runtime_kind or "kre") == "kre" or not rt.runner:
        flash("Runner readiness applies to non-KRE framework runtimes "
              "on the target worker — KRE uses the local executable "
              "probe instead.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    if runner_readiness.pending(rt):
        flash("A readiness check is already running for this "
              "runtime.", "info")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    ok, msg = runner_readiness.submit(
        rt, request.form.get("app_url", ""),
        required_libs=request.form.get("required_libs", ""), commit=False)
    flash(f"Readiness check submitted (run {msg}) — the result "
          "appears here once the probe completes."
          if ok else f"Readiness check failed to submit: {msg}",
          "info" if ok else "error")
    record_audit(current_user.username, "runtime.readiness", rt.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


def _edit_ssh_identity_fields(runner):
    changed_identity = False
    for field_name, attr in (("ssh_host", "ssh_host"),
                             ("ssh_username", "ssh_username"),
                             ("ssh_workdir", "ssh_workdir")):
        value = request.form.get(field_name)
        if value is not None and value.strip() != getattr(runner, attr):
            if attr != "ssh_workdir":
                changed_identity = True
            setattr(runner, attr, value.strip())
    port_value = request.form.get("ssh_port")
    if port_value:
        port = int(port_value)
        if port != (runner.ssh_port or 22):
            changed_identity = True
            runner.ssh_port = port
    return changed_identity


def _edit_ssh_credentials(runner):
    ref = request.form.get("ssh_credential_ref")
    if ref is not None and ref.strip():
        runner.ssh_credential_ref = ref.strip()
    key_text = (request.form.get("ssh_key") or "").strip()
    if key_text:
        from ..secrets_store import store_secret
        new_ref = f"ssh-{runner.name[:24]}-{runner.id[:8]}"
        store_secret(current_app._get_current_object(), new_ref,
                     "ssh", key_text,
                     {"purpose": "ssh target private key"}, commit=False)
        runner.ssh_credential_ref = new_ref


def _edit_ssh_runner_fields(runner):
    if runner.target_type != "ssh":
        return
    changed_identity = _edit_ssh_identity_fields(runner)
    _edit_ssh_credentials(runner)
    if changed_identity:
        runner.ssh_host_key_alg = ""
        runner.ssh_host_key_fingerprint = ""
        runner.check_status = "unverified"
        runner.check_error = ("identity changed — re-approve the host key")
        flash("SSH identity changed — the host key must be "
              "re-approved before dispatch.", "info")


def _invalidate_runner_runtime_checks(runner, old_arch, old_ws):
    if runner.os_arch == old_arch and runner.workspace_root == old_ws:
        return
    from ..execution import RuntimeConnection, utcnow
    for runtime in RuntimeConnection.query.filter_by(runner_id=runner.id):
        runtime.detected_version = ""
        runtime.last_check_at = utcnow()
        runtime.last_diagnostic = (
            "re-check required — runner config changed")


@system_bp.route("/runners/<runner_id>/edit", methods=["POST"])
@role_required(Role.ADMIN)
def edit_runner(runner_id):
    """Edit mutable runner fields; probe-relevant changes invalidate
    the last check."""
    from ..execution import Runner
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None:
        abort(404)
    runner.name = request.form.get("name", runner.name).strip()
    runner.description = request.form.get(
        "description", runner.description)
    old_arch, old_ws = runner.os_arch, runner.workspace_root
    runner.os_arch = request.form.get("os_arch", runner.os_arch)
    workspace = request.form.get("workspace_root")
    if workspace is not None and workspace != runner.workspace_root:
        runner.workspace_root = workspace
    max_slots = request.form.get("max_slots")
    if max_slots:
        runner.max_slots = int(max_slots)
    max_procs = request.form.get("max_procs")
    if max_procs is not None:
        runner.max_procs = int(max_procs) if max_procs.strip() else None
    license_slots = request.form.get("license_slots")
    if license_slots is not None:
        runner.license_slots = int(license_slots) if license_slots.strip() else None
    _edit_ssh_runner_fields(runner)
    _invalidate_runner_runtime_checks(runner, old_arch, old_ws)
    record_audit(current_user.username, "runner.edited", runner.name)
    from .. import buildbot_cfg
    buildbot_cfg.sync()
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


def _python_family_exec_error(kind: str, executable_path: str) -> str:
    """pytest/behave/robot runtimes invoke the framework as a module of
    the configured interpreter (`python -m pytest` / `-m behave` /
    `-m robot`) — the executable must be the python interpreter, never
    the framework entry-point binary. Catch the common misconfiguration
    at save time rather than at probe time."""
    if (kind or "") not in ("pytest", "behave", "robot"):
        return ""
    base = (executable_path or "").strip().replace("\\", "/") \
        .rsplit("/", 1)[-1].lower()
    if base in ("robot", "robot.exe", "pytest", "pytest.exe",
                "behave", "behave.exe"):
        return (f"{kind} runtimes execute as 'python -m {kind}' — the "
                f"executable must be the python interpreter (e.g. "
                f"/opt/venv/bin/python), not the {base!r} entry-point "
                "binary")
    return ""


def _runtime_probe_changed(rt, executable_path, workspace_root, runner_id):
    return ((executable_path is not None and executable_path != rt.executable_path)
            or (workspace_root is not None and workspace_root != rt.workspace_root)
            or (runner_id is not None and runner_id != (rt.runner_id or "")))


def _edit_runtime_executable(rt, executable_path):
    if executable_path is None:
        return True
    error = _python_family_exec_error(rt.runtime_kind or "", executable_path)
    if error:
        flash(f"Executable path rejected — {error}", "error")
        return False
    rt.executable_path = executable_path
    return True


def _edit_runtime_credential(rt):
    credential_ref = request.form.get("credential_ref")
    if credential_ref is None or credential_ref == rt.credential_ref:
        return True
    error = _runtime_cred_ref_error(credential_ref)
    if error:
        flash(f"Credential reference rejected — {error}", "error")
        return False
    rt.credential_ref = credential_ref.strip()
    if credential_ref.strip():
        from ..secrets_store import record_pending_association
        record_pending_association(credential_ref.strip(), rt.id, rt.runner_id,
                                   commit=False)
    return True


def _edit_runtime_license_mode(rt, probe_changed):
    licensing_mode = request.form.get("licensing_mode")
    if licensing_mode is None:
        return probe_changed
    licensing_mode = licensing_mode.strip()
    if licensing_mode in ("online", "offline", "private") and \
            licensing_mode != (rt.licensing_mode or "online"):
        rt.licensing_mode = licensing_mode
        return True
    return probe_changed


def _edit_runtime_license_refs(rt, probe_changed):
    if request.form.get("license_refs") is None:
        return probe_changed, True
    refs_json, refs_error = _license_refs_from_form()
    if refs_error:
        flash(f"License configuration rejected — {refs_error}", "error")
        return probe_changed, False
    if refs_json != (rt.license_refs or "[]"):
        rt.license_refs = refs_json
        probe_changed = True
        for ref in rt.license_ref_names():
            from ..secrets_store import record_pending_association
            record_pending_association(ref, rt.id, rt.runner_id, commit=False)
    return probe_changed, True


def _edit_runtime_license_server(rt):
    server_url = request.form.get("license_server_url")
    if server_url is None:
        return True
    rt.license_server_url = server_url.strip()
    if (rt.licensing_mode or "") == "private" and not server_url.strip():
        flash("Private licensing mode requires a license server URL.", "error")
        return False
    return True


def _edit_runtime_license_org(rt):
    org_id = request.form.get("license_org_id")
    if org_id is None:
        return True
    org_id = org_id.strip()
    from ..adapters.kre import validate_org_id
    error = validate_org_id(org_id)
    if error:
        flash(f"License configuration rejected — {error}", "error")
        return False
    rt.license_org_id = org_id
    return True


def _invalidate_runtime_probe(rt):
    rt.detected_version = ""
    from ..execution import utcnow
    rt.last_check_at = utcnow()
    # Machine-readable markers are invalidated too — a stale
    # opt_xdist/opt_pabot must never authorize a parallel run against
    # changed interpreter/workspace/target.
    rt.probe_json = ""
    rt.last_diagnostic = (
        "re-check required — probe-relevant config changed")
    if (rt.runtime_kind or "kre") != "kre":
        from .. import execution_readiness
        execution_readiness.clear_evidence(rt)
        rt.readiness_state = "evidence-stale"


@system_bp.route("/runtimes/<runtime_id>/edit", methods=["POST"])
@role_required(Role.ADMIN)
def edit_runtime(runtime_id):
    """Edit mutable runtime fields; executable/workspace changes
    clear the last probe result (old check no longer validates the
    new config)."""
    from ..execution import RuntimeConnection
    ApplyForm().validate_on_submit()
    rt = db.session.get(RuntimeConnection, runtime_id)
    if rt is None:
        abort(404)
    rt.name = request.form.get("name", rt.name).strip()
    rt.description = request.form.get("description", rt.description)
    executable_path = request.form.get("executable_path")
    workspace_root = request.form.get("workspace_root")
    runner_id = request.form.get("runner_id")
    probe_changed = _runtime_probe_changed(
        rt, executable_path, workspace_root, runner_id)
    if not _edit_runtime_executable(rt, executable_path):
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    if workspace_root is not None:
        rt.workspace_root = workspace_root
    if not _edit_runtime_credential(rt):
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    credential_file = request.form.get("credential_file")
    if credential_file is not None:
        rt.credential_file = credential_file.strip()
    probe_changed = _edit_runtime_license_mode(rt, probe_changed)
    probe_changed, license_ok = _edit_runtime_license_refs(rt, probe_changed)
    if (not license_ok or not _edit_runtime_license_server(rt)
            or not _edit_runtime_license_org(rt)):
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    concurrency = request.form.get("concurrency")
    if concurrency:
        rt.concurrency = int(concurrency)
    if runner_id is not None and runner_id:
        rt.runner_id = runner_id
    if probe_changed:
        _invalidate_runtime_probe(rt)
    record_audit(current_user.username, "runtime.edited", rt.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/runtimes/<runtime_id>/toggle", methods=["POST"])
@role_required(Role.ADMIN)
def toggle_runtime(runtime_id):
    """Enable/disable the runtime — disabled connections are excluded
    from launch/runtime selectors; history is preserved."""
    from ..execution import RuntimeConnection
    ApplyForm().validate_on_submit()
    rt = db.session.get(RuntimeConnection, runtime_id)
    if rt is None:
        abort(404)
    rt.enabled = not rt.enabled
    record_audit(current_user.username, "runtime.toggle", rt.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/infrastructure/runners/<runner_id>/drain",
                 methods=["POST"])
@role_required(Role.ADMIN)
def drain_runner(runner_id):
    """Drain stops new work but lets active jobs finish (§6)."""
    from ..execution import Runner
    ApplyForm().validate_on_submit()
    runner = db.session.get(Runner, runner_id)
    if runner is None:
        abort(404)
    runner.draining = not runner.draining
    record_audit(current_user.username, "runner.drain", runner.name)
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))




@system_bp.route("/licence", methods=["GET", "POST"])
@role_required(Role.ADMIN)
def licence_admin():
    from .. import licensing
    if request.method == "POST":
        code = (request.form.get("licence_code") or "").strip()
        ok, msg = licensing.add(code, actor=current_user.username)
        flash(msg, "info" if ok else "error")
        return redirect(url_for("system.licence_admin"))
    st, best, all_lic = licensing.current_status()
    return render_template(
        "system/licence.html", status=st, best=best,
        licences=all_lic)


@system_bp.route("/licence/resume", methods=["POST"])
@role_required(Role.ADMIN)
def licence_resume():
    # Compatibility stub: application licensing no longer holds the
    # dispatch queue, so there is nothing to resume. Kept so older
    # automation/links do not 404.
    flash("Licence status is informational — dispatch is not held.", "info")
    return redirect(url_for("system.licence_admin"))


# -------------------------------------------------------------------------
# Admin -> System -> Backup & restore (2.6 settings-only scope).
#
# Every sensitive action re-verifies the acting admin's password unless a
# re-auth happened within REAUTH_WINDOW seconds. On a FRESH install (no
# users yet) restore is authorized instead by the one-time, local,
# time-limited setup token in <instance>/.restore-setup-token — there is
# no unauthenticated network restore endpoint. All actions are audited;
# secrets and passphrases never enter logs/audit.
# -------------------------------------------------------------------------

import io
import time as _time
from pathlib import Path
from flask import session as _session
from .. import backup as _bk
from ..models import User
from .forms import (BackupCreateForm, RestoreApplyForm, RestoreStageForm)

SYSTEM_MODULES_PAGE_ENDPOINT = "system.modules_page"


def _fresh_install() -> bool:
    """Setup not yet completed — the bootstrap admin row already exists,
    so 'no users' is not the right signal for first-run."""
    return _bk.unconfigured()


def _reauth_ok() -> bool:
    return _time.time() - _session.get("reauth_at", 0) < _bk.REAUTH_WINDOW


def _verify_credential(app, raw: str) -> tuple:
    """Returns (authorized, actor). Fresh install: setup token. Otherwise:
    admin + recent re-auth (or inline password, which sets the window)."""
    if _fresh_install():
        if _bk.check_setup_token(app, (raw or "").strip()):
            return True, "setup-token(fresh-install)"
        return False, ""
    if not (current_user.is_authenticated
            and current_user.role == Role.ADMIN):
        return False, ""
    if _reauth_ok() or (raw and current_user.check_password(raw)):
        _session["reauth_at"] = _time.time()
        return True, current_user.username
    return False, current_user.username


def _admin_or_abort():
    if not (current_user.is_authenticated
            and current_user.role == Role.ADMIN):
        abort(403)


@system_bp.route("/backup")
def backup_page():
    app = current_app._get_current_object()
    fresh = _fresh_install()
    if not fresh:
        _admin_or_abort()
    create_form = BackupCreateForm()
    stage_form = RestoreStageForm()
    return render_template(
        "system/backup.html", fresh=fresh,
        last=_bk.last_backup_info(app), counts=_bk.section_counts(),
        excluded=_bk.EXCLUDED, min_pp=_bk.MIN_PASSPHRASE,
        tm_storage=_bk.tm_storage_manifest(),
        create_form=create_form, stage_form=stage_form,
        setup_token_hint=_fresh_install())


@system_bp.route("/backup/create", methods=["POST"])
@role_required(Role.ADMIN)
def backup_create():
    app = current_app._get_current_object()
    form = BackupCreateForm()
    if not form.validate_on_submit():
        flash("Backup request invalid — check the passphrase fields.",
              "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    if form.passphrase.data != form.confirm.data:
        flash("Backup passphrases do not match.", "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    ok, _ = _verify_credential(app, form.password.data or "")
    if not ok:
        record_audit(current_user.username, "backup.create_denied",
                     "re-authentication failed")
        db.session.commit()
        flash("Re-authentication failed — enter your current password.",
              "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    try:
        data = _bk.create_backup(app, form.passphrase.data)
    except _bk.BackupError as exc:
        record_audit(current_user.username, "backup.create_failed", str(exc))
        db.session.commit()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    header = _bk.parse_header(data)
    _bk.record_backup_marker(app, current_user.username, header)
    record_audit(current_user.username, "backup.created",
                 f"format=v{header['format_version']} "
                 f"app={header['app_version']} sections="
                 f"{len(_bk.section_counts())}")
    db.session.commit()
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name=_bk.backup_filename(app),
                     mimetype="application/octet-stream")


@system_bp.route("/backup/restore/stage", methods=["POST"])
def backup_restore_stage():
    app = current_app._get_current_object()
    form = RestoreStageForm()
    ok, actor = _verify_credential(
        app, form.credential.data if form.credential.data else "")
    if not ok:
        record_audit(current_user.username if current_user.is_authenticated
                     else "anonymous", "backup.restore_denied",
                     "authorization failed at staging")
        db.session.commit()
        abort(403)
    if not form.validate_on_submit():
        flash("Restore request invalid — a .tobackup file and its "
              "passphrase are required.", "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    data = form.backup_file.data.read(_bk.MAX_ARCHIVE_BYTES + 1)
    try:
        header = _bk.parse_header(data)
        payload = _bk.decrypt_backup(data, form.passphrase.data)
    except _bk.BackupError as exc:
        record_audit(actor, "backup.validate_failed", str(exc))
        db.session.commit()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    record_audit(actor, "backup.validate_ok",
                 f"format=v{header['format_version']} "
                 f"app={header['app_version']}")
    db.session.commit()
    stage_id = _bk.stage_backup(app, data)
    apply_form = RestoreApplyForm(
        staged_id=stage_id,
        mode="fresh" if _fresh_install() else "replace")
    return render_template(
        "system/backup_restore.html",
        manifest=payload["manifest"], header=header,
        staged_id=stage_id, apply_form=apply_form,
        fresh=_fresh_install())


@system_bp.route("/backup/restore/cancel/<stage_id>", methods=["POST"])
def backup_restore_cancel(stage_id):
    app = current_app._get_current_object()
    try:
        _bk.staged_path(app, stage_id).unlink(missing_ok=True)
    except _bk.BackupError:
        pass
    return redirect(url_for(SYSTEM_BACKUP_PAGE))


@system_bp.route("/backup/restore/apply", methods=["POST"])
def backup_restore_apply():
    app = current_app._get_current_object()
    form = RestoreApplyForm()
    ok, actor = _verify_credential(app, form.credential.data or "")
    if not ok:
        record_audit(current_user.username if current_user.is_authenticated
                     else "anonymous", "backup.restore_denied",
                     "authorization failed at apply")
        db.session.commit()
        abort(403)
    if not form.validate_on_submit():
        flash("Restore confirmation invalid.", "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    was_fresh = _fresh_install()
    mode = "fresh" if was_fresh else "replace"
    try:
        path = _bk.staged_path(app, form.staged_id.data)
        data = path.read_bytes()
        payload = _bk.decrypt_backup(data, form.passphrase.data)
    except _bk.BackupError as exc:
        record_audit(actor, "backup.restore_failed", str(exc))
        db.session.commit()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    if mode == "replace":
        if _active_work_count():
            flash("Restore deferred — executions are still active. Wait "
                  "for them to finish or cancel them first.", "error")
            return redirect(url_for(SYSTEM_BACKUP_PAGE))
        # Automatic pre-restore safety backup, protected the same way.
        safety = _bk.create_backup(app, form.passphrase.data)
        sname = _bk.backup_filename(app).replace(
            "settings-", "pre-restore-")
        (Path(_bk.safety_backup_dir(app)) / sname).write_bytes(safety)
        record_audit(actor, "backup.safety_created", sname)
        db.session.commit()
    try:
        report = _bk.apply_restore(app, payload, mode, actor)
    except Exception as exc:
        flash(f"Restore failed — previous configuration kept intact. "
              f"({exc})", "error")
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    path.unlink(missing_ok=True)
    _bk.consume_setup_token(app)
    # Keep the acting admin's own re-authenticated session alive; every
    # other session was revoked by the session_version bump. The old ORM
    # object was replaced by the restore — re-query, never dereference it.
    if actor and not actor.startswith("setup-token"):
        me = User.query.filter_by(username=actor).first()
        if me is not None:
            _session["session_version"] = me.session_version
            _session["reauth_at"] = _time.time()
    # Redirect (PRG): this request's current_user is a detached pre-restore
    # row — a fresh request reloads it cleanly, and a reload can't re-apply.
    _session["restore_report"] = {"report": report, "mode": mode,
                                  "fresh": was_fresh}
    return redirect(url_for("system.backup_restore_report"))


@system_bp.route("/backup/restore/report")
def backup_restore_report():
    stashed = _session.pop("restore_report", None)
    if stashed is None:
        return redirect(url_for(SYSTEM_BACKUP_PAGE))
    return render_template("system/backup_report.html", **stashed)


# ---------- Guided Add Runtime wizard (M16 — non-KRE only) ----------

def _wizard_targets():
    """Existing authorized execution targets for step 2 — workers +
    SSH hosts with their reachability shown; nothing is provisioned."""
    from ..execution import Runner
    return [r for r in Runner.query.filter_by(enabled=True)
            .order_by(Runner.name).all()
            if not r.name.startswith("fx-")]


@system_bp.route("/infrastructure/add-runtime")
@role_required(Role.ADMIN)
def add_runtime_wizard():
    """Guided runtime-profile creation, KRE included.

    A runtime tells TestOrchestrator which installed tools to use on
    a worker or SSH target — adding one never installs software."""
    from ..runtime_profiles import RUNTIME_PROFILES, sandbox_choices
    from ..secrets_store import list_secret_meta
    try:
        runtime_secret_names = sorted(
            s["name"] for s in list_secret_meta()
            if s["kind"] == "runtime")
    except Exception:
        runtime_secret_names = []
    return render_template(
        "system/runtime_wizard.html",
        apply_form=ApplyForm(),
        profiles=RUNTIME_PROFILES,
        sandbox_choices=sandbox_choices(),
        targets=_wizard_targets(),
        runtime_secret_names=runtime_secret_names,
        selected_fw=(request.args.get("framework") or ""))


def _runtime_cfg_from_form(prof):
    cfg = {}
    for key, _kind, _label, _help in prof["fields"]:
        v = (request.form.get(f"cfg_{key}") or "").strip()
        if key == "env":
            v = "\n".join(l.strip() for l in v.splitlines()
                          if l.strip())[:2048]
        if v:
            cfg[key] = v[:512] if key != "env" else v
    return cfg


def _validated_engine_choice(prof, cfg):
    ef = prof.get("engine_field")
    if not ef:
        return True
    engine = (request.form.get(f"cfg_{ef[0]}") or "").strip()
    if engine in {v for v, _ in ef[2]}:
        cfg[ef[0]] = engine
        return True
    flash("Postman requires an explicit engine choice — "
          "Newman or Postman CLI; they support different "
          "collection formats.", "error")
    return False


def _runtime_from_wizard_form(runner, framework, cfg):
    from ..execution import RuntimeConnection
    return RuntimeConnection(
        name=(request.form.get("name") or "").strip()[:128]
            or f"{framework} @ {runner.name}",
        description=(request.form.get("description") or "")[:1024],
        runner_id=runner.id,
        transport=runner.target_type,
        executable_path=(request.form.get("cfg_exec_path")
                         or request.form.get("cfg_python_env")
                         or request.form.get("cfg_node_bin") or "")
                         .strip()[:512],
        workspace_root=(request.form.get("workspace_root")
                        or "").strip()[:512],
        runtime_kind=dispatch.FRAMEWORK_RUNTIME[framework],
        config_json=json.dumps(cfg),
        readiness_state="not-checked")


@system_bp.route("/infrastructure/add-runtime", methods=["POST"])
@role_required(Role.ADMIN)
def add_runtime_create():
    """Create a runtime profile. Only fields belonging to the chosen
    framework are read — hidden/incompatible settings are dropped
    even if forcibly submitted. Saves are allowed incomplete with
    readiness_state 'not-checked'; dispatch gates on readiness."""
    from ..execution import Runner
    from ..runtime_profiles import profile
    ApplyForm().validate_on_submit()
    framework = (request.form.get("framework") or "").strip()
    prof = profile(framework)
    if prof is None:
        flash("Unknown framework.", "error")
        return redirect(url_for(SYSTEM_ADD_RUNTIME_WIZARD))
    runner = db.session.get(Runner,
                            (request.form.get("runner_id") or ""))
    if runner is None or not runner.enabled:
        flash("Choose an existing enabled execution target — the "
              "wizard never provisions hosts.", "error")
        return redirect(url_for(
            SYSTEM_ADD_RUNTIME_WIZARD, framework=framework))
    if framework == "katalon":
        return _add_runtime_create_kre(request, runner)
    cfg = _runtime_cfg_from_form(prof)
    if not _validated_engine_choice(prof, cfg):
        return redirect(url_for(
            SYSTEM_ADD_RUNTIME_WIZARD, framework=framework))
    rt = _runtime_from_wizard_form(runner, framework, cfg)
    db.session.add(rt)
    record_audit(current_user.username, "runtime.wizard_created",
                 f"{rt.id} {framework} on {runner.name}")
    flash(f"Runtime {rt.name!r} saved — status: not checked. "
          "Run Check readiness before using it; project "
          "compatibility is validated when a repository is "
          "connected.", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


def _add_runtime_create_kre(request, runner):
    """Wizard creation for a KRE runtime — the katalon profile maps
    onto the existing RuntimeConnection columns (executable_path,
    credential_ref, legacy credential_file, concurrency), not
    config_json."""
    from ..execution import RuntimeConnection
    exe = (request.form.get("cfg_exec_path") or "").strip()[:512]
    if not exe:
        flash("KRE requires the executable path on the selected "
              "target (katalonc / katalonc.exe).", "error")
        return redirect(url_for(
            SYSTEM_ADD_RUNTIME_WIZARD, framework="katalon"))
    cred_ref = (request.form.get("cfg_credential_ref") or "").strip()
    cred_err = _runtime_cred_ref_error(cred_ref)
    if cred_err:
        flash(f"Credential reference rejected — {cred_err}", "error")
        return redirect(url_for(
            SYSTEM_ADD_RUNTIME_WIZARD, framework="katalon"))
    org_id = (request.form.get("cfg_license_org_id") or "").strip()
    from ..adapters.kre import validate_org_id
    org_err = validate_org_id(org_id)
    if org_err:
        flash(f"License configuration rejected — {org_err}", "error")
        return redirect(url_for(
            SYSTEM_ADD_RUNTIME_WIZARD, framework="katalon"))
    try:
        conc = int((request.form.get("cfg_concurrency") or "1").strip())
        if conc < 1:
            raise ValueError
    except ValueError:
        flash("Max parallel sessions must be an integer ≥ 1.",
              "error")
        return redirect(url_for(
            SYSTEM_ADD_RUNTIME_WIZARD, framework="katalon"))
    rt = RuntimeConnection(
        name=(request.form.get("name") or "").strip()[:128]
            or f"KRE @ {runner.name}",
        description=(request.form.get("description") or "")[:1024],
        runner_id=runner.id,
        transport=runner.target_type,
        executable_path=exe,
        workspace_root=(request.form.get("workspace_root")
                        or "").strip()[:512],
        credential_ref=cred_ref,
        credential_file=(request.form.get("cfg_credential_file")
                         or "").strip()[:512],
        license_org_id=org_id,
        concurrency=conc,
        runtime_kind="kre",
        readiness_state="not-checked")
    db.session.add(rt)
    db.session.flush()
    if cred_ref:
        from ..secrets_store import record_pending_association
        record_pending_association(cred_ref, rt.id, rt.runner_id,
                                   commit=False)
    record_audit(current_user.username, "runtime.wizard_created",
                 f"{rt.id} katalon on {runner.name}")
    flash(f"KRE runtime {rt.name!r} saved — run its Check to probe "
          "the executable, launcher, and credential delivery on the "
          "target before using it.", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/runtimes/<runtime_id>/projects", methods=["POST"])
@role_required(Role.ADMIN)
def runtime_projects(runtime_id):
    """Manage project associations for a runtime profile. Also applies
    to KRE: an admin can scope a KRE runtime (and therefore where its
    managed credential may be delivered) to named projects; the
    dispatch gate and the run-UI selectors honor the list for every
    runtime kind."""
    from ..execution import Project, RuntimeConnection
    ApplyForm().validate_on_submit()
    rt = db.session.get(RuntimeConnection, runtime_id)
    if rt is None:
        abort(404)
    selected = request.form.getlist("project_ids")
    known = {p.id for p in Project.query.all()}
    rt.allowed_projects = json.dumps(
        [s for s in selected if s in known])
    from .. import execution_readiness
    execution_readiness.prune_projects(rt)
    record_audit(current_user.username, "runtime.projects_set",
                 f"{rt.id} -> {len(selected)} project(s)")
    flash("Project associations updated.", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


@system_bp.route("/runtimes/<runtime_id>/validate-project",
                 methods=["POST"])
@role_required(Role.ADMIN)
def runtime_validate_project(runtime_id):
    """Execution-level readiness (M16 §5): toolchain readiness alone
    is not execution readiness — this validates the (runtime,
    project) pair and stamps durable evidence the dispatch gate
    requires for non-KRE runtimes. No repository code is loaded onto
    the target; all checks are server-side."""
    from .. import execution_readiness
    from ..execution import Project, RuntimeConnection
    ApplyForm().validate_on_submit()
    rt = db.session.get(RuntimeConnection, runtime_id)
    if rt is None:
        abort(404)
    if (rt.runtime_kind or "kre") == "kre":
        flash("KRE runtimes use the existing readiness flow.",
              "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    project = db.session.get(
        Project, request.form.get("project_id") or "")
    if project is None:
        flash("Select a project to validate against.", "error")
        return redirect(url_for(SYSTEM_INFRASTRUCTURE))
    failed = execution_readiness.validate_project(
        rt, project, actor=current_user.username)
    if failed:
        flash(f"Execution readiness NOT ready for "
              f"{project.name!r}: " + "; ".join(failed), "error")
    else:
        flash(f"Runtime is ready-execution for {project.name!r} — "
              "toolchain and project checks passed.", "info")
    return redirect(url_for(SYSTEM_INFRASTRUCTURE))


# ---------- module registry (spec §6) ----------


@system_bp.route("/modules")
@role_required(Role.ADMIN)
def modules_page():
    """System → Modules (SET-01): the two product modules with state
    toggles and data summaries. Administrator-only; every state change is
    confirmed, validated server-side and audited."""
    from ..modules import MODULES, MODULE_TM, MODULE_TO, data_summary, states
    rows = []
    for mod in (MODULE_TM, MODULE_TO):
        rows.append({
            "id": mod,
            "name": MODULES[mod]["name"],
            "description": MODULES[mod]["description"],
            "enabled": states()[mod],
            "summary": data_summary(mod),
        })
    from ..modules import to_active_run_counts
    return render_template("system/modules.html", rows=rows,
                           to_counts=to_active_run_counts())


@system_bp.route("/modules/<module>/toggle", methods=["POST"])
@role_required(Role.ADMIN)
def module_toggle(module):
    """SET-02/03/04/05 + OFF-08. The POST carries ``enable`` and, for
    switching Test Orchestrator off, an explicit acknowledgment of the
    active/scheduled-run consequence choice. The confirmation dialog in
    the UI states the consequences; validation here is server-side and
    never relies on the UI hiding anything."""
    from ..modules import MODULES, set_enabled, states
    if module not in MODULES:
        abort(404)
    enable = request.form.get("enable") == "1"
    if enable == states()[module]:
        flash("No change — the module is already "
              f"{'on' if enable else 'off'}.", "info")
        return redirect(url_for(SYSTEM_MODULES_PAGE_ENDPOINT))
    from ..audit_foundation import AuditReasonRequired, require_valid_reason
    try:
        reason = require_valid_reason(
            "settings.module_switched", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_MODULES_PAGE_ENDPOINT))
    cancellation_audit, cancellation_error = (
        _module_switchoff_cancellation(module, enable))
    if cancellation_error is not None:
        return cancellation_error
    try:
        set_enabled(module, enable, current_user.username, reason=reason)
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_MODULES_PAGE_ENDPOINT))
    if cancellation_audit is not None:
        from ..models import publish_audit_output
        publish_audit_output(cancellation_audit)
    name = MODULES[module]["name"]
    flash(f"{name} module switched {'on' if enable else 'off'}. "
          "The change applies immediately; no data was removed.", "info")
    return redirect(url_for(SYSTEM_MODULES_PAGE_ENDPOINT))


def _module_switchoff_cancellation(module, enable):
    """Validate the TO switch-off consequence choice and stage its audit.

    The cancellation audit row is intentionally returned uncommitted so it
    commits atomically with the module-state mutation in the caller."""
    from ..modules import MODULE_TO, to_active_run_counts
    if module != MODULE_TO or enable:
        return None, None
    counts = to_active_run_counts()
    choice = request.form.get("active_runs", "")
    if counts["active"] and choice not in ("finish", "cancel"):
        flash("There are active executions — choose explicitly whether "
              "they may finish or should be cancelled.", "error")
        return None, redirect(url_for(SYSTEM_MODULES_PAGE_ENDPOINT))
    if counts["active"] and choice == "cancel":
        from .. import dispatch as _dispatch
        cancelled = _cancel_active_executions()
        return record_audit(
            current_user.username, "module.to.cancel_runs",
            f"cancelled {cancelled} active executions on "
            "module switch-off", commit=False), None
    return None, None


def _cancel_active_executions() -> int:
    """OFF-08 cancel choice: transition queued/dispatched executions to
    cancelled so the frozen module leaves no half-visible work. Running
    executions are left to their own terminal state — killing runners
    mid-flight would destroy evidence already produced."""
    from ..execution import Execution, ExecutionState
    count = 0
    for state in (ExecutionState.QUEUED, ExecutionState.DISPATCHED):
        rows = Execution.query.filter_by(state=state).all()
        for ex in rows:
            ex.state = ExecutionState.CANCELED
            count += 1
    return count


@system_bp.route("/users/<int:user_id>/tm-settings", methods=["POST"])
@role_required(Role.ADMIN)
def save_user_tm_settings(user_id):
    """Test Management section of the user record (spec §7.2.2): access
    flags for both workspaces, the TM default role, default workspace and
    assignment notification preference. Shown only when the TM module is
    on (ACC-06) — and validated here regardless of what the UI renders.
    Administrators keep implied full access; their flags are stored but
    never restrictive."""
    from ..models import User
    from ..modules import TM_ROLES, is_enabled, MODULE_TM
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if not is_enabled(MODULE_TM):
        flash("The Arktos Drumlin module is off — its user fields are "
              "hidden and cannot be edited.", "error")
        return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))
    ApplyForm().validate_on_submit()
    from ..audit_foundation import (AuditReasonRequired, require_valid_reason,
                                    write_audit_record)
    try:
        reason = require_valid_reason(
            "user.membership_changed", request.form.get("reason"))
    except AuditReasonRequired as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))
    before = (user.tm_access, user.to_access, user.tm_role,
              user.default_workspace, user.notify_assignments)
    user.tm_access = request.form.get("tm_access") == "1"
    user.to_access = request.form.get("to_access") == "1"
    tm_role = (request.form.get("tm_role") or "").strip()
    user.tm_role = tm_role if tm_role in TM_ROLES else ""
    ws = (request.form.get("default_workspace") or "").strip()
    user.default_workspace = ws if ws in ("tm", "to", "last") else ""
    notify = (request.form.get("notify_assignments") or "").strip()
    user.notify_assignments = (notify if notify in
                               ("in-app", "none") else "in-app")
    # ACC-10 / last-admin protection shape: a user must keep access to at
    # least one workspace that is on — otherwise they would sign in to
    # nothing, which is never the intent of an access edit.
    if not user.tm_access and not user.to_access \
            and user.role != Role.ADMIN:
        flash("Refusing to remove access to both workspaces — the user "
              "would sign in to nothing. Deactivate the account instead.",
              "error")
        db.session.rollback()
        return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))
    after = (user.tm_access, user.to_access, user.tm_role,
             user.default_workspace, user.notify_assignments)
    write_audit_record(
        current_user.username, "user.tm_settings",
        f"{user.username}: {before} -> {after}",
        event_code=audit_events.AUDIT_EVENT_USER_MEMBERSHIP_CHANGED,
        object_type="user", object_id=str(user.id), reason=reason,
        changes={"workspace_access": {"old": list(before), "new": list(after)}},
        enforce_reason=True)
    db.session.commit()
    flash(f"{PRODUCT_DISPLAY_NAME} settings for {user.username} saved.", "info")
    return redirect(url_for(SYSTEM_USER_ACCESS, user_id=user.id))


# ---------- Validation support (GX-VAL) ----------

def _validation_csrf_or_400():
    form = ApplyForm()
    if not form.validate_on_submit():
        abort(400)
    return form


def _validation_report_or_404(report_id):
    from ..models import ValidationPeriodicReport
    row = db.session.get(ValidationPeriodicReport, report_id or "")
    if row is None:
        abort(404)
    return row


def _parse_validation_datetime(value: str, label: str, *, end=False):
    try:
        parsed = datetime.fromisoformat((value or "").strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO date or datetime") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if end and len((value or "").strip()) == 10:
        parsed = parsed.replace(hour=23, minute=59, second=59,
                                microsecond=999999)
    return parsed


@system_bp.route("/validation")
@role_required(Role.ADMIN)
def validation_overview():
    """System information and validation evidence hub (GX-VAL-03)."""
    from ..models import (ValidationConfigurationBaseline,
                          ValidationConfigurationComparison,
                          ValidationInstallationCheck,
                          ValidationPeriodicReport,
                          ValidationRestoreReport)
    from ..validation_svc import system_information, validation_pack_index
    latest_check = (ValidationInstallationCheck.query
                    .order_by(ValidationInstallationCheck.created_at.desc())
                    .first())
    baselines = (ValidationConfigurationBaseline.query
                 .order_by(ValidationConfigurationBaseline.created_at.desc())
                 .limit(20).all())
    comparisons = (ValidationConfigurationComparison.query
                   .order_by(ValidationConfigurationComparison.compared_at.desc())
                   .limit(10).all())
    reports = (ValidationPeriodicReport.query
               .order_by(ValidationPeriodicReport.generated_at.desc())
               .limit(10).all())
    restore_reports = (ValidationRestoreReport.query
                       .order_by(ValidationRestoreReport.restored_at.desc())
                       .limit(10).all())
    return render_template(
        "system/validation.html", info=system_information(),
        latest_check=latest_check, baselines=baselines,
        comparisons=comparisons, reports=reports,
        restore_reports=restore_reports, csrf_form=ApplyForm(),
        pack_documents=validation_pack_index())


@system_bp.route("/validation/installation/verify", methods=["POST"])
@role_required(Role.ADMIN)
def validation_installation_verify():
    _validation_csrf_or_400()
    from ..validation_svc import verify_installation
    row = verify_installation(current_user, source="ui")
    flash(f"Installation verification finished: {row.status}.",
          "info" if row.status == "pass" else "error")
    return redirect(url_for(SYSTEM_VALIDATION_OVERVIEW))


@system_bp.route("/validation/baselines", methods=["POST"])
@role_required(Role.ADMIN)
def validation_baseline_create():
    _validation_csrf_or_400()
    from ..validation_svc import create_configuration_baseline
    row = create_configuration_baseline(
        current_user, name=request.form.get("name") or "", source="ui")
    flash(f"Configuration baseline exported ({row.content_hash[:12]}).", "info")
    return redirect(url_for(SYSTEM_VALIDATION_OVERVIEW))


@system_bp.route("/validation/baselines/<baseline_id>.json")
@role_required(Role.ADMIN)
def validation_baseline_download(baseline_id):
    from ..models import ValidationConfigurationBaseline
    row = db.session.get(ValidationConfigurationBaseline, baseline_id or "")
    if row is None:
        abort(404)
    filename = f"configuration-baseline-{row.created_at:%Y%m%dT%H%M%S}Z-{row.id[:8]}.json"
    return Response(row.content_json, mimetype="application/json", headers={
        "Content-Disposition": f'attachment; filename="{filename}"'})


@system_bp.route("/validation/baselines/<baseline_id>/compare", methods=["POST"])
@role_required(Role.ADMIN)
def validation_baseline_compare(baseline_id):
    _validation_csrf_or_400()
    from ..models import ValidationConfigurationBaseline
    from ..validation_svc import compare_configuration_baseline
    baseline = db.session.get(ValidationConfigurationBaseline, baseline_id or "")
    if baseline is None:
        abort(404)
    row = compare_configuration_baseline(baseline, actor_user=current_user,
                                         source="ui")
    flash(f"Configuration comparison finished: {row.difference_count} difference(s).",
          "info" if row.difference_count == 0 else "error")
    return redirect(url_for("system.validation_comparison_detail",
                            comparison_id=row.id))


@system_bp.route("/validation/baselines/compare-upload", methods=["POST"])
@role_required(Role.ADMIN)
def validation_baseline_compare_upload():
    _validation_csrf_or_400()
    upload = request.files.get("baseline_file")
    if upload is None:
        flash("Choose a previously exported configuration baseline JSON file.", "error")
        return redirect(url_for(SYSTEM_VALIDATION_OVERVIEW))
    raw = upload.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        flash("Configuration baseline file exceeds the 2 MiB limit.", "error")
        return redirect(url_for(SYSTEM_VALIDATION_OVERVIEW))
    try:
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("tables"), dict):
            raise ValueError("not an exported configuration baseline")
    except ValueError as exc:
        flash(f"Configuration baseline file invalid: {exc}", "error")
        return redirect(url_for(SYSTEM_VALIDATION_OVERVIEW))
    from ..validation_svc import compare_configuration_baseline
    row = compare_configuration_baseline(
        None, baseline_payload=payload, actor_user=current_user,
        label=upload.filename or "uploaded baseline", source="ui")
    flash(f"Configuration comparison finished: {row.difference_count} difference(s).",
          "info" if row.difference_count == 0 else "error")
    return redirect(url_for("system.validation_comparison_detail",
                            comparison_id=row.id))


@system_bp.route("/validation/comparisons/<comparison_id>")
@role_required(Role.ADMIN)
def validation_comparison_detail(comparison_id):
    from ..models import ValidationConfigurationComparison
    from ..validation_svc import comparison_json
    row = db.session.get(ValidationConfigurationComparison, comparison_id or "")
    if row is None:
        abort(404)
    return render_template("system/validation_comparison.html",
                           comparison=comparison_json(row))


@system_bp.route("/validation/reports/periodic", methods=["POST"])
@role_required(Role.ADMIN)
def validation_periodic_generate():
    _validation_csrf_or_400()
    try:
        start = _parse_validation_datetime(
            request.form.get("period_start") or "", "period start")
        end = _parse_validation_datetime(
            request.form.get("period_end") or "", "period end", end=True)
        if end <= start:
            raise ValueError("period end must be after period start")
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for(SYSTEM_VALIDATION_OVERVIEW))
    from ..validation_svc import generate_periodic_report
    row = generate_periodic_report(start, end, current_user, source="ui")
    flash("Periodic validation review report generated.", "info")
    return redirect(url_for(SYSTEM_VALIDATION_PERIODIC_DETAIL, report_id=row.id))


@system_bp.route("/validation/reports/periodic/<report_id>")
@role_required(Role.ADMIN)
def validation_periodic_detail(report_id):
    from ..validation_svc import periodic_report_json
    from ..tm.signatures import (browser_signature_ui_state,
                                 signatures_for_object)
    row = _validation_report_or_404(report_id)
    return render_template(
        "system/validation_periodic_report.html",
        report=periodic_report_json(row, include_content=True),
        signature_rows=signatures_for_object("validation_periodic_report", row.id),
        signature_ui=browser_signature_ui_state(current_user),
        csrf_form=ApplyForm())


@system_bp.route("/validation/reports/periodic/<report_id>/sign", methods=["POST"])
@role_required(Role.ADMIN)
def validation_periodic_sign(report_id):
    _validation_csrf_or_400()
    from ..tm.signatures import (SignatureAuthenticationError,
                                 SignatureValidationError, action_meaning,
                                 create_signature, object_has_signature,
                                 prepare_signature, signature_comment)
    row = _validation_report_or_404(report_id)
    if object_has_signature("validation_periodic_report", row.id):
        flash("This periodic review report is already signed.", "error")
        return redirect(url_for(SYSTEM_VALIDATION_PERIODIC_DETAIL, report_id=row.id))
    try:
        auth = prepare_signature(
            current_user, None, "validation_periodic_review", values=request.form,
            object_type="validation_periodic_report", object_id=row.id)
        if auth is None:
            raise SignatureValidationError("signature ceremony unavailable")
        create_signature(
            current_user, action="validation_periodic_review",
            meaning=action_meaning("validation_periodic_review"),
            object_type="validation_periodic_report", object_id=row.id,
            object_version=row.generated_at.isoformat(),
            object_identifier=f"Periodic validation review {row.generated_at:%Y-%m-%d}",
            content_hash=row.content_hash,
            comment=signature_comment(request.form), auth_method=auth.method,
            content_reference=f"validation-periodic-report:{row.id}")
        db.session.commit()
        flash("Periodic validation review report signed.", "info")
    except (SignatureAuthenticationError, SignatureValidationError) as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for(SYSTEM_VALIDATION_PERIODIC_DETAIL, report_id=row.id))


@system_bp.route("/validation/restore-reports/<report_id>")
@role_required(Role.ADMIN)
def validation_restore_detail(report_id):
    from ..models import ValidationRestoreReport
    from ..validation_svc import restore_report_content
    row = db.session.get(ValidationRestoreReport, report_id or "")
    if row is None:
        abort(404)
    return render_template("system/validation_restore_report.html",
                           report=restore_report_content(row))


@system_bp.route("/validation/pack.zip")
@role_required(Role.ADMIN)
def validation_pack_download():
    """Download the shipped validation pack plus generated current evidence indexes."""
    import io
    import zipfile
    from ..validation_svc import installation_root, validation_pack_index
    root = installation_root()
    pack_items = validation_pack_index()
    missing_pack_files = [
        item["path"] for item in pack_items
        if not os.path.isfile(os.path.join(root, item["path"]))]
    if missing_pack_files:
        abort(500, description=(
            "validation pack payload is incomplete; run installation "
            "verification and inspect missing files: "
            + ", ".join(missing_pack_files)))
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in pack_items:
            path = os.path.join(root, item["path"])
            archive.write(path, arcname=item["path"])
        archive.writestr("docs/validation-pack/generated-event-catalogue.md",
                         _validation_event_catalogue_markdown())
        archive.writestr("docs/validation-pack/generated-test-traceability.md",
                         _validation_traceability_markdown(root))
    memory.seek(0)
    return send_file(memory, as_attachment=True, download_name="validation-pack.zip",
                     mimetype="application/zip")


def _validation_event_catalogue_markdown() -> str:
    from ..audit_catalogue import catalogue_rows
    catalogue = ["# Audit and operational event catalogue", "",
                 "| Event code | Log | Meaning | Severity guidance | Mandatory reason |",
                 "|---|---|---|---|---|"]
    for row in catalogue_rows():
        catalogue.append(
            f"| `{row['code']}` | {row['log_type']} | {row['description']} | "
            f"{row['severity_guidance'] or '—'} | "
            f"{'yes' if row['mandatory_reason'] else 'no'} |")
    return "\n".join(catalogue) + "\n"


def _validation_traceability_markdown(root: str) -> str:
    tests, pending_evidence = _validation_test_traceability(root)
    lines = ["# Automated validation tests by requirement", ""]
    _extend_validation_test_lines(lines, tests, pending_evidence)
    _extend_validation_pending_evidence_lines(lines, pending_evidence)
    return "\n".join(lines)


def _extend_validation_test_lines(lines: list, tests: dict, pending_evidence: dict):
    for requirement, files in sorted(tests.items()):
        if not files and requirement in pending_evidence:
            continue
        lines.append(f"## {requirement}")
        for filename in sorted(files):
            lines.append(f"- `{filename}`")
        if not files:
            lines.append("- No automated test entry is recorded in the shipped index.")
        lines.append("")


def _extend_validation_pending_evidence_lines(lines: list, pending_evidence: dict):
    if pending_evidence:
        lines.extend(["# Pending evidence", ""])
    for requirement, evidence in sorted(pending_evidence.items()):
        lines.append(f"## {requirement}")
        lines.append(f"- Status: `{evidence.get('status', 'pending-evidence')}`")
        if evidence.get("evidence_needed"):
            lines.append(f"- Evidence needed: {evidence['evidence_needed']}")
        if evidence.get("note"):
            lines.append(f"- Note: {evidence['note']}")
        lines.append("")


def _validation_test_traceability(root: str) -> tuple[dict, dict]:
    """Read the shipped requirement/test index plus honest pending-evidence markers."""
    index_path = os.path.join(root, "tests", "gx_traceability.json")
    try:
        with open(index_path, encoding="utf-8") as handle:
            index = json.load(handle)
        requirements = index.get("requirements")
        if isinstance(requirements, dict):
            tests = {str(requirement): set(entries or [])
                     for requirement, entries in requirements.items()
                     if isinstance(entries, list)}
            raw_pending = index.get("pending_evidence")
            pending = {}
            if isinstance(raw_pending, dict):
                pending = {str(requirement): evidence
                           for requirement, evidence in raw_pending.items()
                           if isinstance(evidence, dict)}
            return tests, pending
    except (OSError, ValueError, TypeError):
        pass
    import glob
    trace = {}
    pattern = re.compile(r"GX-(?:G\d{2}|[A-Z]+-\d{2})")
    for filename in glob.glob(os.path.join(root, "tests", "test_*.py")):
        try:
            with open(filename, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            continue
        rel = os.path.relpath(filename, root)
        for requirement in sorted(set(pattern.findall(text))):
            trace.setdefault(requirement, set()).add(rel)
    return trace, {}
