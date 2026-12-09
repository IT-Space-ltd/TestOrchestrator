"""End-to-end SAML login tests through the real product routes.

The responses are genuinely signxml-signed fixtures posted as the browser
would (base64 form POST to the ACS), and consumption happens exclusively
through testorchestrator.saml_sp.validate_response via the production
route — nothing is stubbed or weakened.
"""
import base64
from datetime import datetime, timedelta, timezone
import uuid

import pytest
from lxml import etree
from signxml import XMLSigner, methods

from testorchestrator import db
from testorchestrator.models import Role, User
from testorchestrator.sso import SsoProvider

import test_saml_sp as fx  # fixture machinery shared with the module suite


def NOW():
    return datetime.now(timezone.utc).replace(microsecond=0)


# pytest fixtures can't be shared across modules easily; re-derive locally
@pytest.fixture
def keypair():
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
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption())
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    return key_pem, cert_pem


def make_response(keypair, *, audience, acs, destination=None, recipient=None,
                  in_response_to="_req-1", issuer="http://test-idp",
                  subject="saml.user@example.com", skew_secs=0,
                  expired=False):
    response, assertion = fx.build_response(
        audience=audience, destination=destination or acs,
        recipient=recipient or acs, in_response_to=in_response_to,
        name_id=subject)
    # adjust timing if needed
    if expired:
        for cond in assertion.iter(f"{{{fx.SAML_NS}}}Conditions"):
            cond.set("NotOnOrAfter",
                     (NOW() - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
            cond.set("NotBefore",
                     (NOW() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    parent = assertion.getparent()
    idx = parent.index(assertion)
    parent.remove(assertion)
    parent.insert(idx, fx.sign_assertion(assertion, *keypair))
    return base64.b64encode(etree.tostring(response)).decode()


@pytest.fixture
def saml_provider(app, keypair):
    """A fully-configured SAML provider; cert_pem is public key material."""
    with app.test_request_context():
        acs = "http://localhost/login/sso/saml/acs"  # _external under test ctx
    p = SsoProvider(id=str(uuid.uuid4()), type="saml", name="test-saml", enabled=True,
                    issuer="https://sp.example.com/saml",
                    saml_idp_sso_url="http://test-idp/sso",
                    saml_sp_entity_id="https://sp.example.com/saml",
                    saml_idp_cert_pem=keypair[1].decode())
    pid, pentity, psso = p.id, p.saml_sp_entity_id, p.saml_idp_sso_url
    with app.app_context():
        db.session.add(p)
        db.session.commit()
    class _P:
        pass
    out = _P()
    out.id, out.saml_sp_entity_id, out.saml_idp_sso_url = pid, pentity, psso
    return out


def _client_initiate(client, provider):
    """Drive the real initiate endpoint so the session carries the pending
    request id, exactly as a browser would."""
    r = client.get(f"/login/sso/saml/{provider.id}")
    assert r.status_code == 302
    assert provider.saml_idp_sso_url in r.headers["Location"]
    # extract the SAMLRequest id the route generated? It's in session —
    # flask test client exposes it via the transaction.
    with client.session_transaction() as sess:
        pending = sess.get("sso_pending")
    assert pending
    assert pending.get("saml_request_id")
    return pending["saml_request_id"]


def test_initiate_redirects_to_idp_with_signed_out_request(client, saml_provider):
    rid = _client_initiate(client, saml_provider)
    assert rid.startswith("_")


def test_valid_signed_response_logs_in(client, saml_provider, keypair):
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to=rid)
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload},
                    follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    with client.application.app_context():
        # displayName is absent in the fixture, so the username derives
        # from the subject; linkage is via the SSO identity — verify both
        user = User.query.filter_by(username="saml.user@example.com").first()
        assert user is not None
        assert user.role == Role.TESTER  # least-privilege default
        assert len(user.external_identities) == 1
    # session continuity: the post-login session must survive the
    # revocation control — load_user rejects sessions missing the user's
    # current session_version. The live mocksaml acceptance caught this
    # as a redirect loop back to /login; assert it here.
    r2 = client.get("/", follow_redirects=False)
    assert r2.status_code != 302 or "/login" not in r2.headers.get("Location", "")


def test_replay_of_same_response_rejected(client, saml_provider, keypair):
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to=rid)
    r1 = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r1.status_code in (302, 303)
    # replay: the same bytes again — the pending request id is consumed AND
    # the assertion id is in the replay cache; either way it must not succeed
    r2 = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r2.status_code in (400, 401)


def test_idp_initiated_unsolicited_rejected(client, saml_provider, keypair):
    """No initiate step — nothing pending — must be refused outright."""
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to="_never-requested")
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 400


def test_wrong_audience_rejected(client, saml_provider, keypair):
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience="https://attacker.example.com/evil-sp", acs=acs,
        in_response_to=rid)
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 401


def test_wrong_destination_rejected(client, saml_provider, keypair):
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        destination="https://attacker.example.com/acs", recipient="x",
        in_response_to=rid)
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 401


def test_expired_assertion_rejected(client, saml_provider, keypair):
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to=rid, expired=True)
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 401


def test_invalid_signature_rejected(client, saml_provider, keypair):
    """Response signed with a DIFFERENT key than the configured IdP cert."""
    rid = _client_initiate(client, saml_provider)
    other = keypair  # generate an unrelated keypair
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID
    k2 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "evil")])
    c2 = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm)
          .public_key(k2.public_key()).serial_number(1)
          .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
          .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
          .sign(k2, hashes.SHA256()))
    evil_pair = (k2.private_bytes(serialization.Encoding.PEM,
                                  serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()),
                 c2.public_bytes(serialization.Encoding.PEM))
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        evil_pair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to=rid)
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 401


def test_no_unintended_account_on_failure(client, saml_provider, keypair):
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience="https://wrong.example.com", acs=acs,
        in_response_to=rid)
    client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    with client.application.app_context():
        assert User.query.filter_by(username="saml.user@example.com").first() is None


def test_login_page_renders_saml_button(client, saml_provider):
    """The login page must offer the SAML provider and link to the SAML
    initiate endpoint — not the OIDC-only generic one."""
    r = client.get("/login")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Sign in with test-saml" in html
    assert f"/login/sso/saml/{saml_provider.id}" in html


def test_flow_cookie_rejects_forged_value(client, saml_provider, keypair):
    """An altered/forged correlation cookie must not authenticate — the
    signature check rejects it before any response validation."""
    r_init = client.get(f"/login/sso/saml/{saml_provider.id}")
    raw = [c for c in r_init.headers.getlist("Set-Cookie") if c.startswith("saml_flow=")]
    assert raw, "flow cookie not set at initiate"
    value = raw[0].split(";", 1)[0].split("=", 1)[1]
    rid = value  # not needed directly — the pending rid is signed inside
    # tamper: alter the trailing signature characters
    forged = value[:-8] + ("AAAAAAAA" if not value.endswith("AAAAAAAA") else "BBBBBBBB")
    client.delete_cookie("saml_flow", path="/login/sso/saml")
    client.set_cookie("saml_flow", forged, path="/login/sso/saml")
    with client.session_transaction() as sess:
        rid = sess.get("sso_pending", {}).get("saml_request_id", "_req-1")
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to=rid)
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 400


def test_flow_cookie_absent_rejects_even_valid_response(client, saml_provider, keypair):
    """No correlation cookie at all — even a perfectly valid signed
    response is refused: SP-initiated-only is structural."""
    # do NOT initiate — but hand-craft what a valid response would be
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to="_anything")
    r = client.post("/login/sso/saml/acs", data={"SAMLResponse": payload})
    assert r.status_code == 400


def test_flow_cookie_single_use(client, saml_provider, keypair):
    """The correlation cookie is single-use: a second response against the
    same flow fails because the cookie is cleared on success and the
    assertion id is in the replay cache regardless."""
    rid = _client_initiate(client, saml_provider)
    with client.application.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = make_response(
        keypair, audience=saml_provider.saml_sp_entity_id, acs=acs,
        in_response_to=rid)
    assert client.post("/login/sso/saml/acs", data={"SAMLResponse": payload}).status_code in (302, 303)
    # the ACS clears the cookie — a replay with the same browser state has
    # neither cookie nor assertion-id freshness
    assert client.post("/login/sso/saml/acs", data={"SAMLResponse": payload}).status_code in (400, 401)


def test_flow_cookie_security_attributes(client, saml_provider):
    """The correlation cookie must carry its documented security posture:
    HttpOnly, Secure, SameSite=None, path-scoped, short-lived."""
    client.get(f"/login/sso/saml/{saml_provider.id}")
    # werkzeug test client exposes the raw header through the response —
    # re-issue and inspect
    r = client.get(f"/login/sso/saml/{saml_provider.id}")
    cookies = r.headers.getlist("Set-Cookie")
    flow = [c for c in cookies if "saml_flow" in c]
    assert flow, "flow cookie not set"
    c = flow[0]
    assert "HttpOnly" in c
    assert "Secure" in c
    assert "SameSite=None" in c
    assert "Path=/login/sso/saml" in c
    assert "Max-Age=600" in c
