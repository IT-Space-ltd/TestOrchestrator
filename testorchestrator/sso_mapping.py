"""SSO group/role mapping — pure evaluation + mandatory-preview tokens.

Design notes (S1, owner-approved shape): role/project mappings evaluate
at login and OVERWRITE local edits — the evaluation must therefore be
exactly what the admin previewed. The preview token is an HMAC over the
canonical mapping+claims payload with the instance secret key; saving a
mapping requires the token for that exact payload, which makes skipping
or altering-after-preview impossible without server cooperation.
"""
import fnmatch
import hashlib
import hmac
import json
import os
from dataclasses import dataclass

from .install_identity import LEGACY_LINUX_DATA_DIR, LINUX_DATA_DIR


class MappingError(ValueError):
    pass


# Role values derive from the models.Role enum itself — never a
# hand-maintained copy. (A stale copy once carried "viewer", which the
# product does not have, while refusing the real "po" role.)
def _roles():
    from .models import Role
    return {r.value for r in Role}

VALID_ROLES = _roles()


@dataclass
class MappingResult:
    role: str
    matched_rule: str | None
    denied: bool
    note: str = ""


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _secret() -> bytes:
    key = os.environ.get("TO_SSO_PREVIEW_KEY", "")
    if key:
        return key.encode()
    # fall back to the instance secret.key file when present; tests use
    # a fixed ephemeral key through the env var or accept per-process
    # randomness (tokens never cross processes in the preview flow).
    return getattr(_secret, "_cache", None) or _load_cached()


def _load_cached() -> bytes:
    for cand in (f"{LINUX_DATA_DIR}/secret.key",
                 f"{LEGACY_LINUX_DATA_DIR}/secret.key"):
        try:
            with open(cand, "rb") as f:
                data = f.read()
                _secret._cache = data
                return data
        except OSError:
            pass
    data = os.urandom(32)
    _secret._cache = data
    return data


def _validate_roles(rules, default_role):
    for r in rules:
        if r.get("role") not in VALID_ROLES:
            raise MappingError(
                f"invalid role {r.get('role')!r} in mapping rule")
    if default_role not in VALID_ROLES:
        raise MappingError(f"invalid default role {default_role!r}")


def _claim_groups(claims, groups_claim):
    groups = claims.get(groups_claim)
    note = ""
    if groups is None:
        return [], f"groups claim {groups_claim!r} absent in token"
    if isinstance(groups, str):
        groups = [groups]
    if not isinstance(groups, list):
        raise MappingError("groups claim is not a list or string")
    return groups, note


def _matching_rule(rules, groups):
    for r in rules:
        pat = r.get("match", "")
        if any(fnmatch.fnmatchcase(str(g).lower(), pat.lower())
               for g in groups):
            return r
    return None


def evaluate_mapping(mapping: dict, claims: dict) -> MappingResult:
    """Evaluate a mapping draft against a claims set. Pure function —
    used identically by the preview and the real login path, which is
    what makes the preview honest."""
    groups_claim = (mapping or {}).get("groups_claim", "groups")
    default_role = (mapping or {}).get("default_role", "TESTER")
    unmatched = (mapping or {}).get("unmatched", "default")
    rules = (mapping or {}).get("role_rules", []) or []

    _validate_roles(rules, default_role)
    groups, note = _claim_groups(claims, groups_claim)
    matched = _matching_rule(rules, groups)
    if matched is not None:
        return MappingResult(role=matched["role"],
                             matched_rule=matched.get("match", ""),
                             denied=False, note=note)
    if unmatched == "deny":
        return MappingResult(role="", matched_rule=None, denied=True,
                             note=note or "no rule matched; access denied")
    return MappingResult(role=default_role, matched_rule=None,
                         denied=False, note=note)


# S-G1: preview tokens carry a 10-minute expiry and are bound to the
# issuing admin session. Token format: "<expiry_unix>.<hmac-hex>"; the
# HMAC covers the canonical mapping+claims payload AND the expiry AND
# the session id — tampering with any part invalidates the token.
PREVIEW_TOKEN_TTL_S = 600


def issue_preview_token(mapping: dict, claims: dict, session_id: str = "",
                        now: float | None = None) -> str:
    import time as _t
    issued = now if now is not None else _t.time()
    expiry = int(issued) + PREVIEW_TOKEN_TTL_S
    payload = _canon({"mapping": mapping, "claims": claims,
                      "session": session_id, "expiry": expiry})
    sig = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{expiry}.{sig}"


def verify_preview_token(token: str, mapping: dict,
                         claims: dict, session_id: str = "") -> None:
    import time as _t
    parts = (token or "").split(".", 1)
    if len(parts) != 2 or not parts[0].isdigit():
        raise MappingError("preview token malformed")
    expiry, sig = int(parts[0]), parts[1]
    if not session_id:
        raise MappingError(
            "preview token has no session binding — tokens are issued "
            "per admin session and cannot be used outside one")
    payload = _canon({"mapping": mapping, "claims": claims,
                      "session": session_id, "expiry": expiry})
    expect = hmac.new(_secret(), payload.encode(),
                      hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        raise MappingError(
            "preview token does not match this mapping+session — the "
            "mapping must be previewed exactly as saved, in the same "
            "session (mandatory preview)")
    if _t.time() > expiry:
        raise MappingError(
            "preview token expired — preview tokens live 10 minutes; "
            "re-run the preview before saving")
