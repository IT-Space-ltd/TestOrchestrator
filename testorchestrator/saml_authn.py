"""SAML AuthnRequest generation (2.8.0 S4) — SP-initiated login only.

Scope decisions (surfaced in the implementation plan, not invented here):
- SP-initiated SSO only. No IdP-initiated SSO in v1: the ACS endpoint
  rejects any response whose InResponseTo does not match a pending
  request id in the server-side session.
- Requests are UNSIGNED. SAML-core makes AuthnRequest signing optional
  and the major stand-in/production IdPs (Keycloak, Entra ID) accept
  unsigned requests by default; SP keypair custody/rotation is out of
  scope for v1. IdPs configured to REQUIRE signed requests are
  unsupported in v1 — surfaced as a documented limitation.
- HTTP-Redirect binding per SAMLBind §3.4: raw DEFLATE (no zlib wrapper),
  base64, URL-encoded — no RelayState beyond the request-id correlation
  already carried by InResponseTo.
"""
from __future__ import annotations

import base64
import secrets
import zlib
from datetime import datetime, timezone
from urllib.parse import urlencode
from xml.sax.saxutils import escape

SAML_PROTOCOL_NS = "urn:oasis:names:tc:SAML:2.0:protocol"
SAML_ASSERTION_NS = "urn:oasis:names:tc:SAML:2.0:assertion"


def generate_request_id() -> str:
    # SAML IDs must begin with a letter or underscore (xsd:ID).
    return "_" + secrets.token_hex(16).upper()


def build_authn_request_xml(request_id: str, sp_entity_id: str,
                            acs_url: str, now: datetime | None = None,
                            force_fresh: bool = False) -> str:
    """Minimal spec-correct AuthnRequest. NameIDPolicy requests the
    persistent format because linkage requires a stable subject
    (design §4.3); AllowCreate permits the IdP to materialize one."""
    now = now or datetime.now(timezone.utc)
    instant = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        f'<samlp:AuthnRequest xmlns:samlp="{SAML_PROTOCOL_NS}"'
        f' xmlns:saml="{SAML_ASSERTION_NS}"'
        f' ID="{escape(request_id)}"'
        f' Version="2.0"'
        f' IssueInstant="{instant}"'
        f' AssertionConsumerServiceURL="{escape(acs_url)}"'
        f' ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"'
        + (' ForceAuthn="true"' if force_fresh else '') + '>'
        f'<saml:Issuer>{escape(sp_entity_id)}</saml:Issuer>'
        f'<samlp:NameIDPolicy'
        f' Format="urn:oasis:names:tc:SAML:2.0:nameid-format:persistent"'
        f' AllowCreate="true"/>'
        f'</samlp:AuthnRequest>'
    )


def encode_redirect_binding(xml: str) -> str:
    """SAMLBind §3.4.4: DEFLATE (raw, headerless) then base64."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    compressed = compressor.compress(xml.encode("utf-8")) + compressor.flush()
    return base64.b64encode(compressed).decode("ascii")


def build_redirect_url(idp_sso_url: str, xml: str) -> str:
    sep = "&" if "?" in idp_sso_url else "?"
    return idp_sso_url + sep + urlencode({"SAMLRequest": encode_redirect_binding(xml)})


def decode_redirect_binding(encoded: str) -> bytes:
    """Inverse for tests — raw-inflate the payload."""
    return zlib.decompress(base64.b64decode(encoded), -15)
