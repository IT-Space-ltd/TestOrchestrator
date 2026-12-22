"""Electronic-signature authentication, binding and evidence helpers.

The signing ceremony is deliberately part of the protected business action:
authentication is verified immediately before the mutation, the immutable
signature row and the business mutation share one transaction, and refusal
leaves the target object untouched. Neither the supplied secret nor any IdP
material is copied into audit or signature evidence.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from flask import current_app, g, has_request_context, session

from ..audit_foundation import write_audit_record
from ..bootstrap import rate_limit_exceeded, reset_attempts
from ..extensions import db
from ..models import ElectronicSignature, User

SIGNATURE_MEANINGS = ("Authored", "Reviewed", "Approved", "Verified")
SIGNATURE_MAX_AUTH_AGE = timedelta(minutes=5)
SIGNATURE_EVENT = "audit.signature_applied"
SIGNATURE_FAILURE_EVENT = "audit.signature_failed"

SIGNABLE_ACTIONS = {
    "case_approval": {
        "label": "Test case approval",
        "meaning": "Approved",
        "option": "opt_sign_case_approval",
        "object_type": "case",
    },
    "requirement_approval": {
        "label": "Requirement approval",
        "meaning": "Approved",
        "option": "opt_sign_requirement_approval",
        "object_type": "requirement",
    },
    "plan_approval": {
        "label": "Test plan approval",
        "meaning": "Approved",
        "option": "opt_sign_plan_approval",
        "object_type": "plan",
    },
    "plan_completion": {
        "label": "Test plan completion",
        "meaning": "Approved",
        "option": "opt_sign_plan_completion",
        "object_type": "plan",
    },
    "build_closure": {
        "label": "Build closure",
        "meaning": "Approved",
        "option": "opt_sign_build_closure",
        "object_type": "build",
    },
    "baseline_creation": {
        "label": "Baseline creation",
        "meaning": "Approved",
        "option": "opt_sign_baseline_creation",
        "object_type": "baseline",
    },
    "result_recording": {
        "label": "Test result recording",
        "meaning": "Verified",
        "option": "opt_sign_result_recording",
        "object_type": "execution",
    },
    "result_correction": {
        "label": "Test result correction",
        "meaning": "Verified",
        "option": "opt_sign_result_correction",
        "object_type": "execution",
    },
    # These governance actions are always signature-required. They are
    # listed here for a single meaning/action catalogue, but no project
    # option key controls them.
    "audit_review_completion": {
        "label": "Audit review completion",
        "meaning": "Reviewed",
        "option": None,
        "object_type": "audit_review",
    },
    "audit_exception_resolution": {
        "label": "Audit exception resolution",
        "meaning": "Reviewed",
        "option": None,
        "object_type": "audit_exception",
    },
    "validation_periodic_review": {
        "label": "Periodic validation review",
        "meaning": "Reviewed",
        "option": None,
        "object_type": "validation_periodic_report",
    },
}
SIGNABLE_ACTION_CHOICES = tuple(
    key for key, meta in SIGNABLE_ACTIONS.items() if meta["option"])
SIGNATURE_OPTION_KEYS = tuple(
    meta["option"] for meta in SIGNABLE_ACTIONS.values() if meta["option"])
PROJECT_SIGNATURE_ALWAYS_REQUIRED_ACTIONS = (
    "audit_review_completion", "audit_exception_resolution")


class SignatureAuthenticationError(ValueError):
    """Fresh-authentication refusal; message is safe to display."""

    def __init__(self, message: str, *, method: str = "",
                 locked: bool = False):
        super().__init__(message)
        self.method = method
        self.locked = locked


class SignatureValidationError(ValueError):
    """Signature payload/binding validation failure."""


@dataclass(frozen=True)
class SignatureAuthContext:
    user: User
    method: str
    provider_id: str = ""
    authenticated_at: datetime | None = None


def canonical_json(payload) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def canonical_content_hash(payload) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def action_meaning(action: str) -> str:
    try:
        return SIGNABLE_ACTIONS[action]["meaning"]
    except KeyError as exc:
        raise SignatureValidationError("unsupported signable action") from exc


def signature_required(project, action: str) -> bool:
    """Whether this project requires a signature for one signable action."""
    meta = SIGNABLE_ACTIONS.get(action)
    if meta is None:
        raise SignatureValidationError("unsupported signable action")
    if meta["option"] is None:
        return True  # audit review completion / exception resolution
    return bool(project is not None and getattr(project, meta["option"], False))


def result_signature_action(project, correction: bool) -> str:
    """Choose the enforced signature action for result recording/correction.

    Correction is the more specific action when its own option is enabled.
    Otherwise a correction is still result recording, so enabling the normal
    recording requirement can never be bypassed by submitting the correction
    form or correction API.
    """
    if correction and getattr(project, "opt_sign_result_correction", False):
        return "result_correction"
    return "result_recording"


def signature_options(project) -> dict:
    """Public per-project signature-option state for UI and REST parity."""
    return {key: bool(getattr(project, meta["option"], False))
            for key, meta in SIGNABLE_ACTIONS.items() if meta["option"]}


def configurable_signature_rows(project) -> list[dict]:
    """Ordered configurable action metadata and current project state."""
    rows = []
    current = signature_options(project)
    for action in SIGNABLE_ACTION_CHOICES:
        meta = SIGNABLE_ACTIONS[action]
        rows.append({
            "action": action,
            "label": meta["label"],
            "meaning": meta["meaning"],
            "option": meta["option"],
            "required": current[action],
        })
    return rows


def always_required_signature_rows() -> list[dict]:
    """Project-governance actions whose signatures cannot be switched off."""
    return [{
        "action": action,
        "label": SIGNABLE_ACTIONS[action]["label"],
        "meaning": SIGNABLE_ACTIONS[action]["meaning"],
    } for action in PROJECT_SIGNATURE_ALWAYS_REQUIRED_ACTIONS]


def apply_signature_option_values(project, values: dict) -> dict:
    """Apply validated action-keyed booleans and return column-keyed changes.

    The values dictionary must contain every configurable action. Audit change
    keys remain the stable project column names used by project detail JSON.
    """
    before = signature_options(project)
    changes = {}
    for action in SIGNABLE_ACTION_CHOICES:
        value = bool(values[action])
        if before[action] == value:
            continue
        option = SIGNABLE_ACTIONS[action]["option"]
        setattr(project, option, value)
        changes[option] = {"old": before[action], "new": value}
    return changes


def _extract_values(values=None) -> dict:
    if values is not None:
        return values or {}
    if not has_request_context():
        return {}
    from flask import request
    if request.is_json:
        body = request.get_json(silent=True) or {}
        if isinstance(body, dict):
            return body
    return request.form


def _signature_secret(values) -> str:
    for key in ("signature_password", "signing_password", "password"):
        value = values.get(key)
        if value:
            return str(value)
    return ""


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _auth_time_fresh(value: datetime | None, now: datetime) -> bool:
    value = _aware(value)
    if value is None or now - value > SIGNATURE_MAX_AUTH_AGE:
        return False
    # The proof is written by this service immediately before the ceremony;
    # tolerate only small clock/serialization noise, never arbitrary future
    # timestamps.
    return value <= now + timedelta(seconds=60)


def authentication_methods(user: User) -> tuple[str, ...]:
    if getattr(user, "external_identities", None):
        # LDAP providers accept direct-bind credentials; OIDC/SAML require
        # browser proof from the identity provider.
        methods = []
        for identity in user.external_identities:
            issuer = identity.issuer or ""
            try:
                from ..sso import SsoProvider
                provider = SsoProvider.query.filter(
                    (SsoProvider.issuer == issuer) |
                    (SsoProvider.ldap_server_url == issuer) |
                    (SsoProvider.saml_sp_entity_id == issuer)
                ).first()
            except Exception:
                db.session.rollback()
                provider = None
            if provider is not None and provider.type in ("oidc", "saml"):
                methods.append(provider.type)
            elif provider is not None and provider.type == "ldap":
                methods.append("ldap")
        if methods:
            return tuple(dict.fromkeys(methods))
    return ("local",)


def _external_identity_provider(user: User):
    identities = list(getattr(user, "external_identities", []) or [])
    if not identities:
        return None, None
    try:
        from ..sso import SsoProvider
        for identity in identities:
            issuer = identity.issuer or ""
            provider = SsoProvider.query.filter(
                (SsoProvider.issuer == issuer) |
                (SsoProvider.ldap_server_url == issuer) |
                (SsoProvider.saml_sp_entity_id == issuer)
            ).first()
            if provider is not None:
                return identity, provider
        return identities[0], None
    except Exception:
        db.session.rollback()
        return identities[0], None


def _ldap_provider_password(provider) -> str:
    if not provider.secret_ref:
        return ""
    try:
        from ..secrets_store import read_secret
        return read_secret(current_app._get_current_object(), provider.secret_ref)
    except Exception:
        return ""


def _authenticate_ldap(user: User, password: str, provider) -> None:
    if provider is None:
        raise SignatureAuthenticationError(
            "no enabled identity provider configuration matches this account")
    bind_password = _ldap_provider_password(provider)
    if provider.secret_ref and not bind_password:
        raise SignatureAuthenticationError(
            "the identity provider service credential is unavailable; "
            "signing is unavailable")
    try:
        from ..ldap_client import authenticate
        identity = authenticate(
            provider.ldap_server_url, provider.ldap_bind_dn, bind_password,
            provider.ldap_base_dn, user.username, password,
            username_attr=provider.ldap_user_attr or "sAMAccountName",
            subject_attr=provider.directory_subject_attr or "objectGUID",
            starttls=bool(provider.ldap_starttls))
    except Exception as exc:
        raise SignatureAuthenticationError(
            "the identity provider rejected the supplied credentials") from exc
    local_identity, _provider_row = _external_identity_provider(user)
    expected = local_identity.subject if local_identity is not None else ""
    if expected and identity.get("subject") != expected:
        raise SignatureAuthenticationError(
            "the authenticated directory subject does not match this account")


def _failure_outcome(exc: SignatureAuthenticationError) -> str:
    if exc.locked:
        return "denied"
    if "required" in str(exc) or "unavailable" in str(exc):
        return "denied"
    return "failed"


def write_signature_failure(user: User, action: str, exc: Exception,
                            *, object_type: str = "signature",
                            object_id: str = "", project_id: str = "") -> None:
    """Audit a failed ceremony in its own transaction before the action exits.

    This helper is intentionally called before any protected business object
    is mutated. It therefore can commit the standalone refusal evidence
    without accidentally committing part of the protected action.
    """
    try:
        db.session.rollback()
        detail = (f"{SIGNABLE_ACTIONS.get(action, {}).get('label', action)} "
                  f"refused: {exc}")
        write_audit_record(
            user.username if user is not None else "<unknown>",
            SIGNATURE_FAILURE_EVENT, detail,
            actor_user=user,
            object_type=object_type, object_id=str(object_id or ""),
            project_id=project_id or "",
            outcome=_failure_outcome(exc)
            if isinstance(exc, SignatureAuthenticationError) else "failed",
            changes={"action": action,
                     "reason": type(exc).__name__})
        db.session.commit()
    except Exception:
        db.session.rollback()


def _count_and_check_attempt(user: User) -> None:
    if rate_limit_exceeded(user.username):
        raise SignatureAuthenticationError(
            "too many failed signing attempts; try again after the login "
            "lockout window expires", locked=True)


def external_signing_provider(user: User):
    """Return ``(method, provider_id)`` for browser IdP signing re-auth."""
    _, provider = _external_identity_provider(user)
    if provider is not None and provider.type in ("oidc", "saml"):
        return provider.type, provider.id
    return "", ""


def browser_signature_ui_state(user: User) -> dict:
    """Template state for a required browser signing ceremony.

    TM project actions and system-level validation reports share the same
    ceremony. In particular OIDC/SAML users must be offered the provider
    re-authentication link rather than a password box they cannot use.
    """
    methods = authentication_methods(user)
    method = methods[0] if methods else "local"
    state = {
        "required": True,
        "method": method,
        "password_required": method in {"local", "ldap"},
        "password_label": ("Directory password" if method == "ldap"
                           else "Current password"),
        "reauth_url": "",
        "explanation": "",
    }
    if method in {"oidc", "saml"}:
        from flask import request, url_for
        provider_method, provider_id = external_signing_provider(user)
        if provider_method == method and provider_id:
            endpoint = ("sso.signing_oidc_initiate" if method == "oidc"
                        else "sso.signing_saml_initiate")
            next_url = request.full_path if request.query_string else request.path
            state["reauth_url"] = url_for(
                endpoint, provider_id=provider_id, next=next_url)
        state["explanation"] = (
            f"Fresh {method.upper()} authentication within the last five "
            "minutes is required. If the identity provider cannot force or "
            "prove a fresh login, signing is unavailable and the action will "
            "be refused rather than performed unsigned.")
    return state


def _authenticate_local_signing(user: User, password: str, method: str) -> None:
    if not password:
        raise SignatureAuthenticationError(
            "your current password is required to apply an electronic "
            "signature", method=method)
    if not user.check_password(password):
        raise SignatureAuthenticationError(
            "the supplied password is incorrect", method=method)


def _authenticate_ldap_signing(user: User, password: str, method: str) -> None:
    if not password:
        raise SignatureAuthenticationError(
            "your directory password is required to apply an electronic "
            "signature", method=method)
    _identity, provider = _external_identity_provider(user)
    _authenticate_ldap(user, password, provider)


def _session_signature_authenticated_at():
    auth_time = session.get("signature_auth_time")
    try:
        authenticated_at = datetime.fromisoformat(auth_time) \
            if auth_time else None
    except (TypeError, ValueError):
        authenticated_at = None
    return _aware(authenticated_at)


def _authenticate_browser_signing(user: User, method: str, now: datetime) -> None:
    authenticated_at = _session_signature_authenticated_at()
    session_method = session.get("signature_auth_method", "")
    _identity, expected_provider = _external_identity_provider(user)
    expected_provider_id = (expected_provider.id
                            if expected_provider is not None else "")
    if (session_method != method or
            session.get("signature_auth_provider_id", "") !=
            expected_provider_id or
            session.get("signature_auth_user_id") != user.id or
            not _auth_time_fresh(authenticated_at, now)):
        raise SignatureAuthenticationError(
            f"fresh {method.upper()} authentication within the last "
            "five minutes is required. If the identity provider cannot "
            "force or prove a fresh login, signing is unavailable; "
            "complete the provider sign-in again and retry.",
            method=method)


def _consume_browser_signing_proof(method: str) -> str:
    if method not in ("oidc", "saml"):
        return ""
    provider_id = session.get("signature_auth_provider_id", "")
    session.pop("signature_auth_time", None)
    session.pop("signature_auth_method", None)
    session.pop("signature_auth_provider_id", None)
    session.pop("signature_auth_user_id", None)
    return provider_id


def authenticate_for_signature(user: User, values=None) -> SignatureAuthContext:
    """Perform the fresh re-authentication half of the signing ceremony.

    Local accounts prove possession of the current password on every signed
    action. LDAP accounts use a fresh direct bind. OIDC/SAML browser sessions
    instead require provider proof captured no more than five minutes ago —
    normally produced by the explicit signing re-authentication redirect. Any
    failure counts in the same sliding-window lockout mechanism as login.
    """
    values = _extract_values(values)
    password = _signature_secret(values)
    methods = authentication_methods(user)
    method = methods[0]
    _count_and_check_attempt(user)
    now = datetime.now(timezone.utc)

    # Every refused ceremony consumes one shared login-limiter attempt.
    # ``rate_limit_exceeded`` already recorded the current attempt when
    # checked above; successful authentication clears the whole window.
    if method == "local":
        _authenticate_local_signing(user, password, method)
    elif method == "ldap":
        _authenticate_ldap_signing(user, password, method)
    elif method in ("oidc", "saml"):
        _authenticate_browser_signing(user, method, now)
    else:
        raise SignatureAuthenticationError(
            "this account cannot perform electronic signatures",
            method=method)

    reset_attempts(user.username)
    provider_id = _consume_browser_signing_proof(method)
    return SignatureAuthContext(
        user=user, method=method, provider_id=provider_id,
        authenticated_at=now)


def prepare_signature(user: User, project, action: str, values=None, *,
                      object_type: str = "", object_id: str = ""
                      ) -> SignatureAuthContext | None:
    """Authenticate when the action is configured as signature-required.

    Returns ``None`` when no signature is configured. Raises only after a
    failure audit row has been written, so callers can translate the refusal
    without re-implementing evidence or accidentally applying the action.
    """
    if not signature_required(project, action):
        return None
    values = _extract_values(values)
    try:
        return authenticate_for_signature(user, values)
    except Exception as exc:
        write_signature_failure(
            user, action, exc,
            object_type=(object_type or
                         SIGNABLE_ACTIONS[action]["object_type"]),
            object_id=object_id,
            project_id=getattr(project, "id", "") or "")
        raise


def signature_comment(values=None) -> str:
    values = _extract_values(values)
    return str(values.get("signature_comment") or values.get("signing_comment")
               or "").strip()[:2000]


def validate_signature_payload(meaning: str, comment: str = "") -> str:
    if meaning not in SIGNATURE_MEANINGS:
        raise SignatureValidationError(
            "signature meaning must be Authored, Reviewed, Approved or Verified")
    if len(comment or "") > 2000:
        raise SignatureValidationError("signature comment is too long")
    return (comment or "").strip()


def create_signature(user: User, *, action: str, meaning: str,
                     object_type: str, object_id: str,
                     object_version: str, object_identifier: str,
                     content_hash: str, project_id: str = "",
                     comment: str = "", auth_method: str = "local",
                     content_reference: str = "") -> ElectronicSignature:
    """Create immutable evidence inside the protected action transaction."""
    if object_type not in {"case", "requirement", "plan", "build",
                           "baseline", "execution", "audit_review",
                           "audit_exception", "validation_periodic_report"}:
        raise SignatureValidationError("unsupported signed object type")
    if not object_id or not content_hash or len(content_hash) != 64:
        raise SignatureValidationError(
            "the exact signed object and content hash are required")
    action_meaning(action)
    comment = validate_signature_payload(meaning, comment)
    request_id = ""
    if has_request_context():
        request_id = str(getattr(g, "request_id", "") or "")
    row = ElectronicSignature(
        signer_user_id=user.id,
        signer_username=user.username,
        signer_printed_name=(user.display_name or user.username)[:128],
        meaning=meaning,
        action=action,
        comment=comment,
        object_type=object_type,
        object_id=str(object_id),
        object_version=str(object_version or ""),
        object_identifier=(object_identifier or "")[:128],
        project_id=project_id or "",
        content_reference=(content_reference or
                           f"{object_type}:{object_id}:{object_version or '-'}"),
        content_hash=content_hash,
        auth_method=auth_method,
        request_id=request_id)
    db.session.add(row)
    db.session.flush()
    write_audit_record(
        user.username, SIGNATURE_EVENT,
        f"{SIGNABLE_ACTIONS[action]['label']} signed as {meaning} for "
        f"{object_type} {object_identifier or object_id}",
        actor_user=user,
        object_type=object_type, object_id=str(object_id),
        project_id=project_id or "",
        outcome="success",
        changes={
            "signature_id": row.id,
            "action": action,
            "meaning": meaning,
            "object_version": str(object_version or ""),
            "content_sha256": content_hash,
            "auth_method": auth_method,
        })
    return row


def sign_object(user: User, auth: SignatureAuthContext | None, *, action: str,
                object_type: str, object_id: str, object_version,
                object_identifier: str, content_hash: str,
                project_id: str = "", comment: str = "",
                content_reference: str = "") -> ElectronicSignature | None:
    """Create a signature only when a ceremony context was required."""
    if auth is None:
        return None
    return create_signature(
        user, action=action, meaning=action_meaning(action),
        object_type=object_type, object_id=object_id,
        object_version=str(object_version or ""),
        object_identifier=object_identifier, content_hash=content_hash,
        project_id=project_id, comment=comment,
        auth_method=auth.method, content_reference=content_reference)


def sign_baseline_creation(user: User, auth: SignatureAuthContext | None,
                           project, baseline, comment: str = ""):
    """Bind one immutable baseline row to its creation ceremony."""
    if auth is None:
        return None
    return sign_object(
        user, auth, action="baseline_creation", object_type="baseline",
        object_id=baseline.id,
        object_version=baseline.checksum_sha256[:12],
        object_identifier=baseline.name,
        content_hash=baseline_content_hash(baseline), project_id=project.id,
        comment=comment, content_reference=f"tm.baseline/{baseline.id}")


def automatic_baseline_signature_auth(
        user: User, project, inherited_auth: SignatureAuthContext | None = None,
        *, object_type: str = "", object_id: str = "") -> SignatureAuthContext | None:
    """Authenticate an automatic baseline side-effect when separately required.

    A plan completion or build close can create the project's automatic
    baseline. If the triggering transition already performed a fresh ceremony
    in the same atomic user action, that proof is also fresh for the baseline
    created milliseconds later and is reused. Otherwise the baseline-specific
    configured action performs its own ceremony before any mutation begins.
    """
    if not getattr(project, "opt_auto_baselines", False) or \
            not signature_required(project, "baseline_creation"):
        return None
    if inherited_auth is not None:
        return inherited_auth
    return prepare_signature(
        user, project, "baseline_creation",
        object_type=object_type or "baseline", object_id=object_id)


def signatures_for_object(object_type: str, object_id: str,
                          object_version: str | None = None):
    query = ElectronicSignature.query.filter_by(
        object_type=object_type, object_id=str(object_id))
    if object_version is not None:
        query = query.filter_by(object_version=str(object_version))
    return query.order_by(ElectronicSignature.signed_at,
                          ElectronicSignature.id).all()


def signatures_for_objects(object_type: str, object_ids) -> dict:
    ids = [str(value) for value in object_ids if value]
    if not ids:
        return {}
    rows = ElectronicSignature.query.filter(
        ElectronicSignature.object_type == object_type,
        ElectronicSignature.object_id.in_(ids)).order_by(
        ElectronicSignature.signed_at, ElectronicSignature.id).all()
    grouped = {}
    for row in rows:
        grouped.setdefault(row.object_id, []).append(row)
    return grouped


def object_has_signature(object_type: str, object_id: str) -> bool:
    return db.session.query(ElectronicSignature.id).filter_by(
        object_type=object_type, object_id=str(object_id)).first() is not None


def case_has_signed_execution(case_id: str) -> bool:
    """Whether removing a case would orphan signed result evidence."""
    from .exec_models import TMExecution
    return db.session.query(ElectronicSignature.id).join(
        TMExecution, ElectronicSignature.object_id == TMExecution.id).filter(
        ElectronicSignature.object_type == "execution",
        TMExecution.case_id == str(case_id)).first() is not None


def signature_json(row: ElectronicSignature) -> dict:
    signed_at = row.signed_at
    if signed_at is not None and signed_at.tzinfo is None:
        signed_at = signed_at.replace(tzinfo=timezone.utc)
    return {
        "id": row.id,
        "signer_user_id": row.signer_user_id,
        "signer_username": row.signer_username,
        "signer_printed_name": row.signer_printed_name,
        "signed_at": signed_at.isoformat() if signed_at else None,
        "meaning": row.meaning,
        "action": row.action,
        "comment": row.comment,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "object_version": row.object_version,
        "object_identifier": row.object_identifier,
        "project_id": row.project_id,
        "content_reference": row.content_reference,
        "content_hash": row.content_hash,
        "auth_method": row.auth_method,
    }


def signature_json_list(rows) -> list[dict]:
    return [signature_json(row) for row in rows]


def execution_content_hash(execution) -> str:
    payload = {
        "id": execution.id,
        "plan_id": execution.plan_id,
        "case_id": execution.case_id,
        "build_id": execution.build_id,
        "platform_id": execution.platform_id,
        "inventory_item_id": execution.inventory_item_id,
        "case_version_id": execution.case_version_id,
        "status": execution.status.value if execution.status else "",
        "origin": execution.origin.value if execution.origin else "",
        "executor": execution.executor,
        "executed_at": execution.executed_at.isoformat()
        if execution.executed_at else "",
        "duration_seconds": execution.duration_seconds,
        "notes": execution.notes,
        "corrections": execution.corrections,
        "automation_key": execution.automation_key,
        "automation": execution.automation(),
        "steps": [{
            "position": step.position,
            "status": step.status.value if step.status else "",
            "actual": step.actual,
        } for step in sorted(execution.step_results,
                             key=lambda item: (item.position or 0, item.id))],
    }
    return canonical_content_hash(payload)


def plan_content_hash(plan) -> str:
    payload = {
        "id": plan.id,
        "identifier": plan.identifier,
        "name": plan.name,
        "description": plan.description,
        "status": plan.status.value if plan.status else "",
        "planned_start": str(plan.planned_start or ""),
        "planned_end": str(plan.planned_end or ""),
        "owner": plan.owner,
        "auto_adopt_newer_versions": bool(plan.auto_adopt_newer_versions),
        "entries": [{
            "id": entry.id,
            "case_id": entry.case_id,
            "pinned_version_id": entry.pinned_version_id,
            "position": entry.position,
            "urgency": entry.urgency,
            "detached": bool(entry.detached),
        } for entry in sorted(plan.entries,
                              key=lambda item: (item.position or 0, item.id))],
        "platform_ids": sorted(platform.id for platform in plan.platforms),
    }
    return canonical_content_hash(payload)


def build_content_hash(build) -> str:
    payload = {
        "id": build.id,
        "plan_id": build.plan_id,
        "name": build.name,
        "description": build.description,
        "release_date": str(build.release_date or ""),
        "state": build.state.value if build.state else "",
        "product_version": build.product_version,
        "carry_forward": bool(build.carry_forward),
        "active": bool(build.active),
    }
    return canonical_content_hash(payload)


def baseline_content_hash(baseline) -> str:
    """Hash one immutable baseline metadata envelope plus its payload digest.

    Baseline snapshots are gzip-compressed canonical JSON guarded by
    ``checksum_sha256``; including that digest binds the exact snapshot bytes
    without duplicating a second decompressed serialization format here.
    """
    payload = {
        "id": baseline.id,
        "project_id": baseline.project_id,
        "plan_id": baseline.plan_id,
        "kind": baseline.kind,
        "name": baseline.name,
        "description": baseline.description,
        "automatic": bool(baseline.automatic),
        "auto_trigger": baseline.auto_trigger,
        "storage_mode": baseline.storage_mode,
        "storage_destination": baseline.storage_destination,
        "storage_path": baseline.storage_path,
        "payload_format": baseline.payload_format,
        "checksum_sha256": baseline.checksum_sha256,
        "size_bytes": baseline.size_bytes,
    }
    return canonical_content_hash(payload)


def case_version_content_hash(version) -> str:
    """Signature hash for a test-case version.

    This intentionally uses the same canonical immutable-content hash already
    written into audit evidence, so independently exported audit and signature
    records refer to byte-identical content rather than parallel encodings.
    """
    from .versioning import case_version_content_hash as versioned_hash
    return versioned_hash(version)


def requirement_version_content_hash(version) -> str:
    """Signature hash matching the requirement-version audit content hash."""
    from .versioning import requirement_version_content_hash as versioned_hash
    return versioned_hash(version)
