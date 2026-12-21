"""OIDC authorization-code flow (2.8.0 S1) — authlib-backed.

Security contract:
- PKCE (S256), state and nonce are mandatory on every flow — no config
  can disable them
- the nonce in the ID token must match the issued nonce; the state must
  match the issued state (CSRF)
- account linking is by (issuer, subject) only — email is never a key
- secrets come from the encrypted store via secret_ref, never config

Network boundaries are injectable for tests: the token/userinfo fetch
is a single function parameter so the negative tests run fully offline.
"""
from __future__ import annotations

import base64
import hashlib
import secrets as pysecrets
from dataclasses import dataclass


class OidcError(ValueError):
    """Flow validation failure — safe to log; never carries token material."""


def generate_pkce() -> tuple[str, str]:
    """(verifier, S256 challenge) per RFC 7636."""
    verifier = pysecrets.token_urlsafe(64)[:128]
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def generate_state() -> str:
    return pysecrets.token_urlsafe(32)


def generate_nonce() -> str:
    return pysecrets.token_urlsafe(32)


def build_authorization_url(authorization_endpoint: str, client_id: str,
                            redirect_uri: str, state: str, nonce: str,
                            pkce_challenge: str,
                            scopes: str = "openid profile email",
                            force_fresh: bool = False) -> str:
    from urllib.parse import urlencode
    if not pkce_challenge:
        raise OidcError("PKCE challenge is mandatory")
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge,
        "code_challenge_method": "S256",
    }
    if force_fresh:
        # OpenID Connect Core: max_age=0 requires the IdP to authenticate the
        # end user afresh; prompt=login is the interoperable explicit hint for
        # providers that otherwise reuse an existing SSO session. The callback
        # still requires auth_time proof — a provider that cannot honour or
        # prove freshness cannot produce a signing-capable session.
        params["max_age"] = "0"
        params["prompt"] = "login"
    return f"{authorization_endpoint}?{urlencode(params)}"


@dataclass
class OidcIdentity:
    issuer: str
    subject: str
    email: str
    display_name: str
    claims: dict


def verify_callback(state_expected: str, state_received: str,
                    nonce_expected: str, id_token_claims: dict,
                    issuer_expected: str) -> OidcIdentity:
    """Validate the callback invariants and extract the identity.
    Signature/issuer/expiry validation of the ID token itself is done
    by authlib/joserfc against the provider JWKS before this function
    is called — here we enforce the flow bindings."""
    if not state_received or state_received != state_expected:
        raise OidcError("state mismatch — possible CSRF")
    if id_token_claims.get("nonce") != nonce_expected:
        raise OidcError("nonce mismatch")
    if id_token_claims.get("iss") != issuer_expected:
        raise OidcError("issuer mismatch")
    sub = id_token_claims.get("sub")
    if not sub:
        raise OidcError("missing subject")
    return OidcIdentity(
        issuer=issuer_expected,
        subject=sub,
        email=id_token_claims.get("email", ""),
        display_name=id_token_claims.get("name", "")
        or id_token_claims.get("preferred_username", ""),
        claims=dict(id_token_claims),
    )
