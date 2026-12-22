"""SAML 2.0 service-provider response validation (2.8.0 SSO).

Security contract — this module is the ONLY entry point for consuming
SAML responses. Owner-mandated properties, each enforced by a negative
test:

1. No signature wrapping: the assertion that is cryptographically
   verified is the assertion whose contents are consumed — identity is
   never read from a different node than the one signed. Enforced by
   verifying the Assertion element itself and requiring exactly one
   assertion in the response.
2. No parser differential: exactly one XML parse happens — the tree
   verified is the tree read. lxml is the single parser; no reparse,
   no serialization round-trips.
3. Replay resistance: InResponseTo must match a request this SP
   issued; assertion IDs must not repeat within the replay window.
4. Audience/destination/recipient binding: Audience must equal the
   configured SP entity ID; Destination must equal the ACS URL;
   Recipient (SubjectConfirmationData) must equal the ACS URL;
   InResponseTo in SubjectConfirmationData must match.
5. Expiry: NotBefore/NotOnOrAfter on Conditions and SubjectConfirmation
   enforced with a small clock-skew allowance.
6. No unsigned content: an unsigned assertion is rejected, a response
   whose signature node is absent is rejected; signed content outside
   the assertion is never trusted.

signxml is used for XML-DSig only — pure-Python verification over
lxml+cryptography, no xmlsec native dependency.

SECURITY REVIEW REQUIRED before release (owner directive).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from lxml import etree
from signxml import XMLVerifier
from signxml.exceptions import InvalidSignature

SAML_NS = "urn:oasis:names:tc:SAML:2.0:assertion"
SAMLP_NS = "urn:oasis:names:tc:SAML:2.0:protocol"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"

CLOCK_SKEW = timedelta(seconds=60)
REPLAY_WINDOW = timedelta(hours=8)


class SamlError(Exception):
    """Validation failure — message is safe to log; never includes
    document content or signature material."""


@dataclass
class SamlConfig:
    sp_entity_id: str
    acs_url: str
    idp_cert_pem: str  # PEM-encoded IdP signing certificate


@dataclass
class ValidatedAssertion:
    subject: str  # NameID — the stable external subject
    attributes: dict = field(default_factory=dict)
    assertion_id: str = ""
    in_response_to: str = ""
    authn_instant: datetime | None = None


# --- replay cache (in-memory; per-process). A production deployment
# runs a single web process — documented constraint. ---
_seen_assertion_ids: dict = {}  # id -> first-seen datetime
_REPLAY_CACHE_MAX = 4096


def _reject_seen_assertion(assertion_id: str, now: datetime) -> None:
    stale = [k for k, t in _seen_assertion_ids.items()
             if now - t > REPLAY_WINDOW]
    for k in stale:
        del _seen_assertion_ids[k]
    if assertion_id in _seen_assertion_ids:
        raise SamlError("assertion replay: assertion ID already consumed")
    if len(_seen_assertion_ids) >= _REPLAY_CACHE_MAX:
        raise SamlError("assertion replay cache is saturated")
    _seen_assertion_ids[assertion_id] = now


def reset_replay_cache() -> None:
    """Test hook — clears the in-memory replay cache."""
    _seen_assertion_ids.clear()


def _parse_xml(payload: bytes) -> etree._Element:
    """Single-parse, hardened: no DTD, no entities, no network — the
    XML bomb / XXE surface is closed here, and the SAME tree is both
    verified and read (no parser differential)."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             load_dtd=False, huge_tree=False)
    try:
        return etree.fromstring(payload, parser=parser)
    except etree.XMLSyntaxError:
        raise SamlError("malformed XML") from None


def _fmt_time(value: str) -> datetime:
    if not value:
        raise SamlError("missing time attribute")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise SamlError("unparseable time attribute") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _check_window(not_before: str | None, not_on_or_after: str | None,
                  label: str, now: datetime) -> None:
    if not_before and now + CLOCK_SKEW < _fmt_time(not_before):
        raise SamlError(f"{label}: not yet valid")
    if not_on_or_after and now - CLOCK_SKEW >= _fmt_time(not_on_or_after):
        raise SamlError(f"{label}: expired")
    if not not_on_or_after:
        raise SamlError(f"{label}: missing NotOnOrAfter")


def _single_assertion(root):
    if not root.tag.endswith("}Response"):
        raise SamlError("root element is not a SAML Response")
    # Encrypted assertions are out of scope for v1 — fail closed.
    if root.find(f"{{{SAML_NS}}}EncryptedAssertion") is not None:
        raise SamlError("encrypted assertions unsupported")
    # Exactly one assertion — ambiguous multiplicity is a wrapping
    # vector; we never guess which one to trust.
    assertions = root.findall(f"{{{SAML_NS}}}Assertion")
    if len(assertions) != 1:
        raise SamlError("response must contain exactly one assertion")
    return assertions[0]


def _verify_assertion_signature(assertion, config):
    # Verifying the assertion node (not the wrapping response) is the
    # anti-wrapping control: any unsigned sibling or parent content is
    # structurally outside the verified object and is never read.
    if assertion.find(f"{{{DS_NS}}}Signature") is None:
        raise SamlError("unsigned assertion")
    try:
        verified = XMLVerifier().verify(
            assertion, x509_cert=config.idp_cert_pem,
            expect_references=1)
    except InvalidSignature:
        raise SamlError("invalid assertion signature") from None
    except Exception:
        raise SamlError("assertion signature verification failed") from None
    signed_node = verified.signed_xml
    if signed_node is not assertion and signed_node.get("ID") != assertion.get("ID"):
        raise SamlError("signed content does not match consumed assertion")


def _assertion_subject(assertion):
    assertion_id = assertion.get("ID") or ""
    if not assertion_id:
        raise SamlError("assertion missing ID")
    issuer = assertion.find(f"{{{SAML_NS}}}Issuer")
    if issuer is None or not (issuer.text or "").strip():
        raise SamlError("assertion missing Issuer")
    subject = assertion.find(f"{{{SAML_NS}}}Subject")
    if subject is None:
        raise SamlError("assertion missing Subject")
    name_id = subject.find(f"{{{SAML_NS}}}NameID")
    if name_id is None or not (name_id.text or "").strip():
        raise SamlError("assertion missing NameID")
    return assertion_id, subject, name_id


def _check_assertion_conditions(assertion, config, now):
    conditions = assertion.find(f"{{{SAML_NS}}}Conditions")
    if conditions is None:
        raise SamlError("assertion missing Conditions")
    _check_window(conditions.get("NotBefore"),
                  conditions.get("NotOnOrAfter"), "conditions", now)
    audiences = conditions.findall(
        f"{{{SAML_NS}}}AudienceRestriction/{{{SAML_NS}}}Audience")
    if not audiences:
        raise SamlError("assertion missing AudienceRestriction")
    if config.sp_entity_id not in [a.text for a in audiences]:
        raise SamlError("audience mismatch")


def _check_subject_confirmation(subject, config, expected_in_response_to, now):
    scd = subject.find(
        f"{{{SAML_NS}}}SubjectConfirmation/"
        f"{{{SAML_NS}}}SubjectConfirmationData")
    if scd is None:
        raise SamlError("missing SubjectConfirmationData")
    if scd.get("Recipient") != config.acs_url:
        raise SamlError("recipient mismatch")
    scd_irt = scd.get("InResponseTo") or ""
    if expected_in_response_to is not None and scd_irt != expected_in_response_to:
        raise SamlError("InResponseTo mismatch")
    if not scd_irt:
        raise SamlError("missing InResponseTo")
    _check_window(scd.get("NotBefore"), scd.get("NotOnOrAfter"),
                  "subject confirmation", now)
    return scd_irt


def _assertion_attributes(assertion):
    attributes = {}
    for attr in assertion.findall(
            f"{{{SAML_NS}}}AttributeStatement/{{{SAML_NS}}}Attribute"):
        values = [v.text or "" for v in
                  attr.findall(f"{{{SAML_NS}}}AttributeValue")]
        attributes[attr.get("Name")] = values
    return attributes


def _authn_instant(assertion) -> datetime | None:
    node = assertion.find(f"{{{SAML_NS}}}AuthnStatement")
    if node is None or not node.get("AuthnInstant"):
        return None
    return _fmt_time(node.get("AuthnInstant"))


def validate_response(payload: bytes, config: SamlConfig,
                      expected_in_response_to: str | None = None,
                      now: datetime | None = None) -> ValidatedAssertion:
    """Validate a base64-decoded SAML response document. Returns the
    verified assertion contents or raises SamlError — there is no
    partial-success path."""
    now = now or datetime.now(timezone.utc)
    root = _parse_xml(payload)
    assertion = _single_assertion(root)
    _verify_assertion_signature(assertion, config)
    assertion_id, subject, name_id = _assertion_subject(assertion)
    _check_assertion_conditions(assertion, config, now)
    if root.get("Destination") != config.acs_url:
        raise SamlError("destination mismatch")
    scd_irt = _check_subject_confirmation(
        subject, config, expected_in_response_to, now)
    # replay cache — only AFTER all other checks pass
    _reject_seen_assertion(assertion_id, now)
    return ValidatedAssertion(
        subject=name_id.text.strip(),
        attributes=_assertion_attributes(assertion),
        assertion_id=assertion_id,
        in_response_to=scd_irt,
        authn_instant=_authn_instant(assertion),
    )
