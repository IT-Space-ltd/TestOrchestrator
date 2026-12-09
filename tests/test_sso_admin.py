"""SSO admin UI — the owner-visible gap was that NO configuration UI
existed at all. These tests pin the discoverability (nav + page), the
honesty contract (unfinished providers can't be created), and the
mandatory-preview mapping save flow with its session binding."""
import json

import pytest

from testorchestrator.extensions import db as _db
from testorchestrator.models import Role, User
from testorchestrator.sso import SsoProvider


@pytest.fixture
def admin_client(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        u = User(username="admin", display_name="a", role=Role.ADMIN,
                 must_change_password=False)
        u.set_password("x" * 12)
        _db.session.add(u)
        _db.session.commit()
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "x" * 12},
           follow_redirects=True)
    return c


def _create_oidc(c, name="corp-idp"):
    return c.post("/system/sso/new",
                  data={"type": "oidc", "name": name},
                  follow_redirects=True)


def test_nav_links_to_sso_admin(admin_client):
    r = admin_client.get("/")
    assert "sso_admin.providers" not in r.get_data(as_text=True)  # url, not endpoint name
    assert "/system/sso/" in r.get_data(as_text=True), \
        "the admin navigation must carry a discoverable SSO entry"


def test_providers_page_renders(admin_client):
    r = admin_client.get("/system/sso/")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "OpenID Connect" in body
    assert "working" in body
    # SAML login wiring landed in 2.8.0 S4 — no longer "not usable yet"
    assert "SAML" in body
    assert "not usable yet" not in body
    assert "LDAP" in body


def test_non_admin_cannot_open(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        u = User(username="tester", display_name="v", role=Role.PO,
                 must_change_password=False)
        u.set_password("x" * 12)
        _db.session.add(u)
        _db.session.commit()
    c = app.test_client()
    c.post("/login", data={"username": "tester", "password": "x" * 12},
           follow_redirects=True)
    r = c.get("/system/sso/")
    assert r.status_code in (302, 403)


def test_saml_provider_creatable(admin_client):
    # SAML login wiring landed in the 2.8.0 S4 slice — creation must no
    # longer be refused as unfinished.
    r = admin_client.post("/system/sso/new",
                          data={"type": "saml", "name": "x-saml"},
                          follow_redirects=True)
    assert "cannot be configured yet" not in r.get_data(as_text=True)
    with admin_client.application.app_context():
        assert SsoProvider.query.filter_by(name="x-saml").first() is not None


def test_ldap_provider_creatable(admin_client):
    r = admin_client.post("/system/sso/new",
                          data={"type": "ldap", "name": "x-ldap"},
                          follow_redirects=True)
    assert "cannot be configured yet" not in r.get_data(as_text=True)


def test_oidc_create_edit_enable_flow(admin_client):
    assert _create_oidc(admin_client).status_code == 200
    with admin_client.application.app_context():
        p = SsoProvider.query.filter_by(name="corp-idp").first()
        assert p is not None
        assert not p.enabled
        pid = p.id
    # enabling with empty connection fields is refused honestly
    r = admin_client.post(f"/system/sso/{pid}/toggle", follow_redirects=True)
    assert "cannot enable" in r.get_data(as_text=True)
    # secret_ref must exist in the credential store
    r = admin_client.post(f"/system/sso/{pid}", data={
        "issuer": "https://idp.example", "client_id": "abc",
        "preset": "generic", "secret_ref": "no-such-secret"},
        follow_redirects=True)
    assert "no credential named" in r.get_data(as_text=True)


def test_mapping_save_requires_session_preview(admin_client):
    _create_oidc(admin_client)
    with admin_client.application.app_context():
        pid = SsoProvider.query.filter_by(name="corp-idp").first().id
    mapping = json.dumps({"rules": [], "default_role": "tester",
                          "groups_claim": "groups"})
    # saving without any preview is refused
    r = admin_client.post(f"/system/sso/{pid}/mapping",
                          data={"mapping_json": mapping},
                          follow_redirects=True)
    assert "no preview in this session" in r.get_data(as_text=True)
    # preview then save the exact same mapping works
    admin_client.post(f"/system/sso/{pid}/preview", data={
        "mapping_json": mapping,
        "claims_json": json.dumps({"sub": "u1", "groups": []})},
        follow_redirects=True)
    r = admin_client.post(f"/system/sso/{pid}/mapping",
                          data={"mapping_json": mapping},
                          follow_redirects=True)
    assert "mapping saved" in r.get_data(as_text=True)
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        assert json.loads(p.mapping_json)["default_role"] == "tester"


def test_altered_mapping_after_preview_refused(admin_client):
    _create_oidc(admin_client)
    with admin_client.application.app_context():
        pid = SsoProvider.query.filter_by(name="corp-idp").first().id
    original = json.dumps({"rules": [], "default_role": "tester"})
    admin_client.post(f"/system/sso/{pid}/preview", data={
        "mapping_json": original, "claims_json": "{}"},
        follow_redirects=True)
    evil = json.dumps({"rules": [], "default_role": "admin"})
    r = admin_client.post(f"/system/sso/{pid}/mapping",
                          data={"mapping_json": evil},
                          follow_redirects=True)
    assert "refused" in r.get_data(as_text=True)
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        assert "admin" not in (p.mapping_json or "")


def test_google_preset_validates_issuer_shape(admin_client):
    """S2: google preset accepts only the real Google issuer."""
    admin_client.post("/system/sso/new", data={"type": "oidc", "name": "g-test"},
                      follow_redirects=True)
    with admin_client.application.app_context():
        pid = SsoProvider.query.filter_by(name="g-test").first().id
    r = admin_client.post(f"/system/sso/{pid}",
                          data={"issuer": "https://evil.example.com",
                                "client_id": "x", "preset": "google",
                                "secret_ref": ""}, follow_redirects=True)
    assert "does not match the google preset" in r.get_data(as_text=True)
    r = admin_client.post(f"/system/sso/{pid}",
                          data={"issuer": "https://accounts.google.com",
                                "client_id": "x", "preset": "google",
                                "secret_ref": ""}, follow_redirects=True)
    assert "does not match" not in r.get_data(as_text=True)


def test_entra_preset_requires_tenant_guid(admin_client):
    admin_client.post("/system/sso/new", data={"type": "oidc", "name": "e-test"},
                      follow_redirects=True)
    with admin_client.application.app_context():
        pid = SsoProvider.query.filter_by(name="e-test").first().id
    # domain-name form is NOT the v2.0 tenant-GUID issuer shape
    r = admin_client.post(f"/system/sso/{pid}",
                          data={"issuer": "https://login.microsoftonline.com/contoso/v2.0",
                                "client_id": "x", "preset": "entra",
                                "secret_ref": ""}, follow_redirects=True)
    assert "does not match the entra preset" in r.get_data(as_text=True)
    r = admin_client.post(f"/system/sso/{pid}",
                          data={"issuer": "https://login.microsoftonline.com/12345678-1234-1234-1234-123456789abc/v2.0",
                                "client_id": "x", "preset": "entra",
                                "secret_ref": ""}, follow_redirects=True)
    assert "does not match" not in r.get_data(as_text=True)


def test_login_hides_only_missing_table_not_real_db_failure(admin_client, monkeypatch):
    """A live database failure must NOT silently render as 'no providers' —
    SSO users would lose their login path with no signal. Probed
    UNAUTHENTICATED: /login redirects authenticated users before rendering."""
    import sqlalchemy.exc as saexc
    import testorchestrator.sso as sso_mod
    anon = admin_client.application.test_client()

    class FakeProvider:
        class query:
            @staticmethod
            def filter_by(**kw):
                class _R:
                    @staticmethod
                    def all():
                        raise saexc.OperationalError(
                            "x", {}, Exception("connection refused"))
                return _R()

    monkeypatch.setattr(sso_mod, "SsoProvider", FakeProvider)
    # TESTING mode propagates exceptions instead of returning 500 — the
    # proof is identical either way: the error escapes rather than
    # silently rendering an empty provider list.
    import pytest as _pt
    try:
        r = anon.get("/login")
        assert r.status_code == 500, "real db failure must surface, not degrade"
    except saexc.OperationalError:
        pass  # propagated in TESTING mode — surfaced, not hidden

    class FakeProvider2(FakeProvider):
        class query:
            @staticmethod
            def filter_by(**kw):
                class _R:
                    @staticmethod
                    def all():
                        raise saexc.OperationalError(
                            "x", {}, Exception("no such table: sso_providers"))
                return _R()

    monkeypatch.setattr(sso_mod, "SsoProvider", FakeProvider2)
    r = anon.get("/login")
    assert r.status_code == 200, "missing table on unmigrated instance still renders"


def test_create_form_offers_saml_enabled(admin_client):
    """The provider-creation dropdown must not render SAML as disabled —
    a hardcoded disabled attribute previously made the working provider
    impossible to create through the genuine UI."""
    r = admin_client.get("/system/sso")
    html = r.get_data(as_text=True)
    assert 'value="saml" disabled' not in html


def test_saml_provider_enable_gate(admin_client):
    """Enablement must validate SAML-specific requirements, not OIDC's
    client id/secret — a fully-configured SAML provider enables cleanly."""
    r = admin_client.post("/system/sso/new",
                          data={"type": "saml", "name": "gate-saml"},
                          follow_redirects=True)
    with admin_client.application.app_context():
        p = SsoProvider.query.filter_by(name="gate-saml").first()
        pid = p.id
    # incomplete — must refuse with saml-specific missing fields
    r = admin_client.post(f"/system/sso/{pid}/toggle", follow_redirects=True)
    body = r.get_data(as_text=True)
    assert "IdP single-sign-on URL" in body
    with admin_client.application.app_context():
        assert not _db.session.get(SsoProvider, pid).enabled
    # complete the configuration — enable must succeed
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        p.saml_idp_sso_url = "https://idp.example.com/sso"
        p.saml_sp_entity_id = "https://sp.example.com/meta"
        p.saml_idp_cert_pem = "-----BEGIN CERTIFICATE-----\nx\n-----END CERTIFICATE-----"
        _db.session.commit()
    r = admin_client.post(f"/system/sso/{pid}/toggle", follow_redirects=True)
    with admin_client.application.app_context():
        assert _db.session.get(SsoProvider, pid).enabled
