"""authlib network integration for the OIDC flow (2.8.0 S1).

Thin wrapper — all security invariants live in oidc_flow.py; this
module only does discovery, token exchange and ID-token signature
verification against the provider JWKS. Network functions are small
and single-purpose so tests can stub them; nothing here is trusted
without the oidc_flow.verify_callback bindings.
"""
from __future__ import annotations

import json
import urllib.request


class OidcClientError(RuntimeError):
    pass


def discover(issuer: str, timeout: int = 10, _fetch=None) -> dict:
    """OIDC discovery document. `_fetch` injectable for tests."""
    fetch = _fetch or _http_get_json
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    doc = fetch(url, timeout)
    for required in ("authorization_endpoint", "token_endpoint",
                     "jwks_uri", "issuer"):
        if required not in doc:
            raise OidcClientError(f"discovery missing {required}")
    if doc["issuer"].rstrip("/") != issuer.rstrip("/"):
        raise OidcClientError("discovery issuer mismatch")
    return doc


def exchange_code(token_endpoint: str, code: str, client_id: str,
                  client_secret: str, redirect_uri: str,
                  pkce_verifier: str, timeout: int = 10,
                  _post=None) -> dict:
    """Token exchange with the PKCE verifier — the verifier is what
    makes the intercepted-code attack worthless."""
    post = _post or _http_post_form
    if not pkce_verifier:
        raise OidcClientError("PKCE verifier is mandatory")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": pkce_verifier,
    }
    if client_secret:
        data["client_secret"] = client_secret
    return post(token_endpoint, data, timeout)


def verify_id_token(id_token: str, jwks: dict, issuer: str,
                    client_id: str) -> dict:
    """Signature + issuer + audience + expiry validation via joserfc
    (authlib's JOSE layer). Returns validated claims — flow bindings
    (nonce/state) are enforced separately in oidc_flow."""
    from joserfc import jwt as jose_jwt
    from joserfc.jwk import KeySet
    key_set = KeySet.import_key_set(jwks)
    try:
        token = jose_jwt.decode(id_token, key_set)
        claims = token.claims
    except Exception as exc:
        raise OidcClientError(f"ID token signature invalid: "
                              f"{type(exc).__name__}") from None
    if claims.get("iss") != issuer:
        raise OidcClientError("issuer mismatch")
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    if client_id not in auds:
        raise OidcClientError("audience mismatch")
    return dict(claims)


def fetch_jwks(jwks_uri: str, timeout: int = 10, _fetch=None) -> dict:
    fetch = _fetch or _http_get_json
    return fetch(jwks_uri, timeout)


def _http_get_json(url: str, timeout: int) -> dict:
    if not url.startswith("https://"):
        raise OidcClientError("plain HTTP endpoints refused")
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _http_post_form(url: str, data: dict, timeout: int) -> dict:
    if not url.startswith("https://"):
        raise OidcClientError("plain HTTP endpoints refused")
    from urllib.parse import urlencode
    req = urllib.request.Request(url, data=urlencode(data).encode(),
                                 headers={"Content-Type":
                                          "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())
