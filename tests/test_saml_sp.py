"""SAML SP validation — positive control plus the owner-mandated
negative-test suite: signature wrapping, parser differential, replay,
wrong audience, wrong destination/recipient, InResponseTo mismatch,
expiry, unsigned elements."""
from datetime import datetime, timedelta, timezone
import uuid

import pytest
from lxml import etree
from signxml import XMLSigner, methods

from testorchestrator.saml_sp import (SamlConfig, SamlError,
                                      reset_replay_cache, validate_response)

SAML_NS = "urn:oasis:names:tc:SAML:2.0:assertion"
SAMLP_NS = "urn:oasis:names:tc:SAML:2.0:protocol"

SP_ENTITY = "https://sp.example.com/metadata"
ACS = "https://sp.example.com/acs"
REQUEST_ID = "_request-abc"

def NOW():
    return datetime.now(timezone.utc)


@pytest.fixture(scope="module")
def idp_keypair():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-idp")])
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW() - timedelta(days=1))
            .not_valid_after(NOW() + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()).decode()
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    return key_pem, cert_pem


@pytest.fixture
def config(idp_keypair):
    reset_replay_cache()
    return SamlConfig(sp_entity_id=SP_ENTITY, acs_url=ACS,
                      idp_cert_pem=idp_keypair[1])


def E(tag, text=None, **attrs):
    el = etree.Element(tag)
    for k, v in attrs.items():
        el.set(k, v)
    if text is not None:
        el.text = text
    return el


def build_response(assertion_id=None, audience=SP_ENTITY, destination=ACS,
                   recipient=ACS, in_response_to=REQUEST_ID,
                   not_before=None, not_on_or_after=None,
                   scd_not_on_or_after=None, name_id="user@example.com"):
    """Builds an UNSIGNED response tree; callers sign as needed."""
    aid = assertion_id or ("_" + uuid.uuid4().hex)
    nb = (not_before or (NOW() - timedelta(minutes=5))).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    noa = (not_on_or_after or (NOW() + timedelta(minutes=5))).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    scd_noa = (scd_not_on_or_after or (NOW() + timedelta(minutes=5))).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    response = E(f"{{{SAMLP_NS}}}Response", ID="_resp" + uuid.uuid4().hex,
                 Version="2.0", IssueInstant=nb, Destination=destination)
    assertion = E(f"{{{SAML_NS}}}Assertion", ID=aid, Version="2.0",
                  IssueInstant=nb)
    response.append(assertion)
    assertion.append(E(f"{{{SAML_NS}}}Issuer", "https://idp.example.com/"))
    subject = E(f"{{{SAML_NS}}}Subject")
    assertion.append(subject)
    subject.append(E(f"{{{SAML_NS}}}NameID", name_id))
    sc = E(f"{{{SAML_NS}}}SubjectConfirmation",
           Method="urn:oasis:names:tc:SAML:2.0:cm:bearer")
    subject.append(sc)
    scd = E(f"{{{SAML_NS}}}SubjectConfirmationData",
            Recipient=recipient, InResponseTo=in_response_to,
            NotOnOrAfter=scd_noa)
    sc.append(scd)
    conds = E(f"{{{SAML_NS}}}Conditions", NotBefore=nb, NotOnOrAfter=noa)
    assertion.append(conds)
    ar = E(f"{{{SAML_NS}}}AudienceRestriction")
    ar.append(E(f"{{{SAML_NS}}}Audience", audience))
    conds.append(ar)
    stmt = E(f"{{{SAML_NS}}}AttributeStatement")
    attr = E(f"{{{SAML_NS}}}Attribute", Name="email")
    attr.append(E(f"{{{SAML_NS}}}AttributeValue", "user@example.com"))
    stmt.append(attr)
    assertion.append(stmt)
    return response, assertion


def sign_assertion(assertion, key_pem, cert_pem):
    signer = XMLSigner(method=methods.enveloped,
                       signature_algorithm="rsa-sha256",
                       digest_algorithm="sha256",
                       c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#")
    signed = signer.sign(assertion, key=key_pem, cert=cert_pem,
                         reference_uri="#" + assertion.get("ID"),
                         always_add_key_value=False)
    return signed


def valid_payload(idp_keypair, **kwargs):
    response, assertion = build_response(**kwargs)
    parent = assertion.getparent()
    idx = parent.index(assertion)
    parent.remove(assertion)
    parent.insert(idx, sign_assertion(assertion, *idp_keypair))
    return etree.tostring(response)


# --- positive control ---

def test_valid_response_accepted(config, idp_keypair):
    result = validate_response(valid_payload(idp_keypair), config,
                               expected_in_response_to=REQUEST_ID)
    assert result.subject == "user@example.com"
    assert result.attributes["email"] == ["user@example.com"]


# --- negative suite ---

def test_rejects_unsigned_assertion(config):
    response, _ = build_response()
    with pytest.raises(SamlError, match="unsigned"):
        validate_response(etree.tostring(response), config,
                          expected_in_response_to=REQUEST_ID)


def test_rejects_signature_wrapping(config, idp_keypair):
    """Classic XSW: a validly-signed assertion is embedded as a hidden
    sibling while an unsigned attacker-controlled assertion carries the
    consumed identity. Must reject: exactly-one-assertion rule."""
    response, assertion = build_response()
    evil = build_response(name_id="attacker@example.com")[1]
    parent = assertion.getparent()
    idx = parent.index(assertion)
    parent.remove(assertion)
    parent.insert(idx, sign_assertion(assertion, *idp_keypair))
    response.insert(0, evil)  # unsigned evil assertion first
    with pytest.raises(SamlError, match="exactly one assertion"):
        validate_response(etree.tostring(response), config,
                          expected_in_response_to=REQUEST_ID)


def test_rejects_replay(config, idp_keypair):
    payload = valid_payload(idp_keypair)
    validate_response(payload, config, expected_in_response_to=REQUEST_ID)
    with pytest.raises(SamlError, match="replay"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_wrong_audience(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, audience="https://other-sp.example.com")
    with pytest.raises(SamlError, match="audience"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_missing_audience(config, idp_keypair):
    # no AudienceRestriction element at all
    response, assertion = build_response()
    conds = assertion.find(f"{{{SAML_NS}}}Conditions")
    for ar in conds.findall(f"{{{SAML_NS}}}AudienceRestriction"):
        conds.remove(ar)
    parent = assertion.getparent()
    idx = parent.index(assertion)
    parent.remove(assertion)
    parent.insert(idx, sign_assertion(assertion, *idp_keypair))
    payload = etree.tostring(response)
    with pytest.raises(SamlError, match="AudienceRestriction"):
        validate_response(payload, config,
                          expected_in_response_to=REQUEST_ID)


def test_rejects_wrong_destination(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, destination="https://evil.example.com/acs")
    with pytest.raises(SamlError, match="destination"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_wrong_recipient(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, recipient="https://evil.example.com/acs")
    with pytest.raises(SamlError, match="recipient"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_wrong_in_response_to(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, in_response_to="_somebody-elses-request")
    with pytest.raises(SamlError, match="InResponseTo"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_expired_assertion(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, not_on_or_after=NOW() - timedelta(minutes=10))
    with pytest.raises(SamlError, match="expired"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_not_yet_valid(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, not_before=NOW() + timedelta(minutes=10))
    with pytest.raises(SamlError, match="not yet valid"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)


def test_rejects_tampered_content(config, idp_keypair):
    """Modify the NameID AFTER signing — signature must not verify.
    This is the parser-differential control: the tree that is verified
    is the tree that is read, so tampering anywhere in the consumed
    assertion invalidates the signature."""
    payload = valid_payload(idp_keypair)
    root = etree.fromstring(payload)
    nid = root.find(f"{{{SAML_NS}}}Assertion/{{{SAML_NS}}}Subject/{{{SAML_NS}}}NameID")
    nid.text = "attacker@example.com"
    with pytest.raises(SamlError, match="signature"):
        validate_response(etree.tostring(root), config,
                          expected_in_response_to=REQUEST_ID)


def test_rejects_xxe(config):
    xxe = b"""<?xml version="1.0"?>
<!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<Response xmlns="urn:oasis:names:tc:SAML:2.0:protocol"><x>&xxe;</x></Response>"""
    with pytest.raises(SamlError):
        validate_response(xxe, config, expected_in_response_to=REQUEST_ID)


def test_rejects_malformed_xml(config):
    with pytest.raises(SamlError, match="malformed"):
        validate_response(b"<not-xml", config,
                          expected_in_response_to=REQUEST_ID)


def test_rejects_encrypted_assertion(config):
    response, _ = build_response()
    enc = E(f"{{{SAML_NS}}}EncryptedAssertion")
    response.insert(0, enc)
    response.remove(response.find(f"{{{SAML_NS}}}Assertion"))
    payload = etree.tostring(response)
    with pytest.raises(SamlError, match="encrypted"):
        validate_response(payload, config,
                          expected_in_response_to=REQUEST_ID)


def test_rejects_expired_subject_confirmation(config, idp_keypair):
    payload = valid_payload(
        idp_keypair, scd_not_on_or_after=NOW() - timedelta(minutes=10))
    with pytest.raises(SamlError, match="expired"):
        validate_response(payload, config, expected_in_response_to=REQUEST_ID)
