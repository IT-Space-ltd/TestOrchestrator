"""Focused forced-fresh SSO signing-flow regressions.

Network and IdP responses are controlled fixtures. These tests prove the
product emits forced-fresh requests and fail-closed proof binding; they are
not a live identity-provider interoperability acceptance test.
"""

import base64
from datetime import datetime, timedelta, timezone
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
import uuid
import zlib

from lxml import etree

from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.sso import ExternalIdentity, SsoProvider
import test_saml_sp as fx
from tests.conftest import login


OIDC_DISCOVERY = {
    "issuer": "https://idp.example.com",
    "authorization_endpoint": "https://idp.example.com/auth",
    "token_endpoint": "https://idp.example.com/token",
    "jwks_uri": "https://idp.example.com/jwks",
}


def _oidc_provider(app):
    with app.app_context():
        provider = SsoProvider(
            id=uuid.uuid4().hex, type="oidc", name="signing-idp",
            enabled=True, issuer="https://idp.example.com",
            client_id="client-1", secret_ref="")
        db.session.add(provider)
        db.session.commit()
        return provider.id


def _link_admin(app, issuer, subject):
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        db.session.add(ExternalIdentity(
            user_id=user.id, issuer=issuer, subject=subject,
            email="admin@example.com", display_name="Administrator"))
        db.session.commit()
        return user.id


def _initiate_oidc_signing(client, provider_id):
    with patch("testorchestrator.sso_routes.discover",
               return_value=dict(OIDC_DISCOVERY)):
        response = client.get(
            f"/login/sso/signing/oidc/{provider_id}?next=/tm/projects")
    assert response.status_code == 302
    location = response.headers["Location"]
    query = parse_qs(urlparse(location).query)
    return location, query


def test_oidc_signing_initiate_forces_fresh_login(client, app):
    provider_id = _oidc_provider(app)
    login(client, "admin")
    _location, query = _initiate_oidc_signing(client, provider_id)
    assert query["max_age"] == ["0"]
    assert query["prompt"] == ["login"]
    assert query["code_challenge_method"] == ["S256"]
    with client.session_transaction() as sess:
        pending = sess["sso_pending"]
        assert pending["signing_reauth"] is True
        assert pending["signing_next"] == "/tm/projects"


def test_oidc_signing_callback_stores_bound_fresh_proof(client, app):
    provider_id = _oidc_provider(app)
    admin_id = _link_admin(app, "https://idp.example.com", "admin-oidc")
    login(client, "admin")
    _location, query = _initiate_oidc_signing(client, provider_id)
    state = query["state"][0]
    with client.session_transaction() as sess:
        nonce = sess["sso_pending"]["nonce"]
    claims = {
        "iss": "https://idp.example.com", "sub": "admin-oidc",
        "aud": "client-1", "nonce": nonce,
        "auth_time": int(time.time()),
        "email": "admin@example.com", "name": "Administrator",
    }
    with patch("testorchestrator.sso_routes.discover",
               return_value=dict(OIDC_DISCOVERY)), \
            patch("testorchestrator.sso_routes.exchange_code",
                  return_value={"id_token": "token"}), \
            patch("testorchestrator.sso_routes.fetch_jwks",
                  return_value={"keys": []}), \
            patch("testorchestrator.sso_routes.verify_id_token",
                  return_value=claims):
        response = client.get(f"/login/sso/callback?code=code&state={state}",
                              follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/tm/projects")
    with client.session_transaction() as sess:
        assert sess["signature_auth_method"] == "oidc"
        assert sess["signature_auth_provider_id"] == provider_id
        assert sess["signature_auth_user_id"] == admin_id
        authenticated_at = datetime.fromisoformat(sess["signature_auth_time"])
        assert authenticated_at.tzinfo is not None


def test_oidc_signing_callback_rejects_stale_or_missing_auth_time(client, app):
    provider_id = _oidc_provider(app)
    _link_admin(app, "https://idp.example.com", "admin-oidc")
    login(client, "admin")
    _location, query = _initiate_oidc_signing(client, provider_id)
    state = query["state"][0]
    with client.session_transaction() as sess:
        nonce = sess["sso_pending"]["nonce"]
    claims = {
        "iss": "https://idp.example.com", "sub": "admin-oidc",
        "aud": "client-1", "nonce": nonce,
        "auth_time": int(time.time()) - 3600,
    }
    with patch("testorchestrator.sso_routes.discover",
               return_value=dict(OIDC_DISCOVERY)), \
            patch("testorchestrator.sso_routes.exchange_code",
                  return_value={"id_token": "token"}), \
            patch("testorchestrator.sso_routes.fetch_jwks",
                  return_value={"keys": []}), \
            patch("testorchestrator.sso_routes.verify_id_token",
                  return_value=claims):
        response = client.get(f"/login/sso/callback?code=code&state={state}",
                              follow_redirects=False)
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert "signature_auth_time" not in sess
        assert "signature_auth_method" not in sess


def _saml_keypair():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-idp")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    return (key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()),
        cert.public_bytes(serialization.Encoding.PEM))


def _saml_provider(app):
    keypair = _saml_keypair()
    with app.app_context():
        provider = SsoProvider(
            id=uuid.uuid4().hex, type="saml", name="signing-saml",
            enabled=True, issuer="https://sp.example.com/saml",
            saml_idp_sso_url="http://test-idp/sso",
            saml_sp_entity_id="https://sp.example.com/saml",
            saml_idp_cert_pem=keypair[1].decode())
        db.session.add(provider)
        db.session.commit()
        return provider.id, provider.saml_sp_entity_id, keypair


def _initiate_saml_signing(client, provider_id):
    response = client.get(
        f"/login/sso/signing/saml/{provider_id}?next=/tm/projects")
    assert response.status_code == 302
    query = parse_qs(urlparse(response.headers["Location"]).query)
    compressed = base64.b64decode(query["SAMLRequest"][0])
    xml = zlib.decompress(compressed, -15)
    root = etree.XML(xml)
    return root, xml


def _signed_saml_response(keypair, sp_entity, acs, request_id, *,
                          authn_instant=True):
    response, assertion = fx.build_response(
        audience=sp_entity, destination=acs, recipient=acs,
        in_response_to=request_id, name_id="admin-saml")
    if authn_instant:
        instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        statement = etree.Element(f"{{{fx.SAML_NS}}}AuthnStatement")
        statement.set("AuthnInstant", instant)
        assertion.append(statement)
    parent = assertion.getparent()
    index = parent.index(assertion)
    parent.remove(assertion)
    parent.insert(index, fx.sign_assertion(assertion, *keypair))
    return base64.b64encode(etree.tostring(response)).decode()


def test_saml_signing_flow_uses_forceauthn_and_stores_fresh_proof(client, app):
    provider_id, sp_entity, keypair = _saml_provider(app)
    admin_id = _link_admin(app, "https://sp.example.com/saml", "admin-saml")
    login(client, "admin")
    request_node, request_xml = _initiate_saml_signing(client, provider_id)
    assert b'ForceAuthn="true"' in request_xml
    with app.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = _signed_saml_response(
        keypair, sp_entity, acs, request_node.get("ID"))
    response = client.post("/login/sso/saml/acs",
                           data={"SAMLResponse": payload},
                           follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/tm/projects")
    with client.session_transaction() as sess:
        assert sess["signature_auth_method"] == "saml"
        assert sess["signature_auth_provider_id"] == provider_id
        assert sess["signature_auth_user_id"] == admin_id
        assert sess["signature_auth_time"]


def test_saml_signing_without_authn_instant_fails_closed(client, app):
    provider_id, sp_entity, keypair = _saml_provider(app)
    _link_admin(app, "https://sp.example.com/saml", "admin-saml")
    login(client, "admin")
    request_node, request_xml = _initiate_saml_signing(client, provider_id)
    assert b'ForceAuthn="true"' in request_xml
    with app.test_request_context():
        from flask import url_for
        acs = url_for("sso.saml_acs", _external=True)
    payload = _signed_saml_response(
        keypair, sp_entity, acs, request_node.get("ID"),
        authn_instant=False)
    response = client.post("/login/sso/saml/acs",
                           data={"SAMLResponse": payload},
                           follow_redirects=False)
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert "signature_auth_time" not in sess
        assert "signature_auth_method" not in sess
