import json

import pytest

from testorchestrator.extensions import db as _db
from testorchestrator.models import Role, User
from testorchestrator.sso import SsoProvider


@pytest.fixture()
def admin_client(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path)
    with app.app_context():
        _db.create_all()
        u = User(username="admin", display_name="a", role=Role.ADMIN,
                 must_change_password=False)
        u.set_password("x" * 12)
        _db.session.add(u)
        p = SsoProvider(type="ldap", name="AD fixture", enabled=True,
                        issuer="ldaps://ad.example.com",
                        ldap_server_url="ldaps://ad.example.com",
                        ldap_base_dn="dc=example,dc=com",
                        ldap_bind_dn="cn=svc,dc=example,dc=com",
                        ldap_user_attr="sAMAccountName",
                        secret_ref="ldap-svc",
                        directory_subject_attr="objectGUID")
        _db.session.add(p)
        _db.session.commit()
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "x" * 12},
           follow_redirects=True)
    return c


def _provider_id(client):
    with client.application.app_context():
        return SsoProvider.query.filter_by(name="AD fixture").first().id


def _fake_ldap_search(monkeypatch, entries=None):
    monkeypatch.setattr("testorchestrator.directory_routes._token_for",
                        lambda p: "svc-secret")

    def fake_search(server_url, bind_dn, password, base_dn, **kw):
        return {"entries": entries or [], "total": len(entries or []),
                "start_index": 1, "items_per_page": len(entries or [])}

    monkeypatch.setattr("testorchestrator.ldap_client.search_users", fake_search)


def test_ldap_directory_connection_can_be_saved(admin_client, monkeypatch):
    monkeypatch.setattr("testorchestrator.sso_admin._secrets_names",
                        lambda: ["ldap-svc"])
    pid = _provider_id(admin_client)
    r = admin_client.post(f"/system/sso/{pid}", data={
        "issuer": "ldaps://ad.example.com", "client_id": "",
        "preset": "generic", "secret_ref": "ldap-svc",
        "ldap_server_url": "ldaps://ad.example.com",
        "ldap_base_dn": "dc=example,dc=com",
        "ldap_bind_dn": "cn=svc,dc=example,dc=com",
        "ldap_user_attr": "sAMAccountName",
        "directory_type": "ldap",
        "directory_url": "ldaps://ad.example.com",
        "directory_secret_ref": "ldap-svc",
        "directory_subject_attr": "objectGUID"},
        follow_redirects=True)
    assert "unknown directory type" not in r.get_data(as_text=True)
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        assert p.directory_type == "ldap"


def test_ldap_search_page_offers_real_search(admin_client, monkeypatch):
    pid = _provider_id(admin_client)
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        p.directory_type = "ldap"
        p.directory_url = p.ldap_server_url
        p.directory_secret_ref = p.secret_ref
        _db.session.commit()
    _fake_ldap_search(monkeypatch)
    r = admin_client.get(f"/system/users/import/{pid}/search")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Test directory connection" in body
    assert "no directory connection" not in body


def test_ldap_directory_test_uses_ldap_bind_not_scim(admin_client, monkeypatch):
    pid = _provider_id(admin_client)
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        p.directory_type = "ldap"
        p.directory_url = p.ldap_server_url
        p.directory_secret_ref = p.secret_ref
        _db.session.commit()
    monkeypatch.setattr("testorchestrator.directory_routes._token_for",
                        lambda p: "svc-secret")
    calls = {}

    def fake_test(server_url, bind_dn, password, starttls=False):
        calls.update(server_url=server_url, bind_dn=bind_dn,
                     password=password, starttls=starttls)
        return {"tested": "service-account bind over TLS-protected LDAP"}

    monkeypatch.setattr("testorchestrator.ldap_client.test_connection", fake_test)
    r = admin_client.post(f"/system/users/import/{pid}/test",
                          follow_redirects=False)
    assert r.status_code == 302
    assert calls["server_url"] == "ldaps://ad.example.com"
    assert calls["bind_dn"] == "cn=svc,dc=example,dc=com"
    assert calls["password"] == "svc-secret"


def test_ldap_search_uses_login_connection_settings(admin_client, monkeypatch):
    with admin_client.application.app_context():
        p = SsoProvider.query.filter_by(name="AD fixture").first()
        p.directory_type = "ldap"
        p.directory_url = p.ldap_server_url
        p.directory_secret_ref = p.secret_ref
        _db.session.commit()
    monkeypatch.setattr("testorchestrator.directory_routes._token_for",
                        lambda p: "svc-secret")
    calls = {}

    def fake_search(server_url, bind_dn, password, base_dn, **kw):
        calls.update(server_url=server_url, bind_dn=bind_dn,
                     password=password, base_dn=base_dn, kw=kw)
        return {"entries": [], "total": 0, "start_index": 1,
                "items_per_page": 0}

    monkeypatch.setattr("testorchestrator.ldap_client.search_users", fake_search)
    pid = _provider_id(admin_client)
    r = admin_client.get(f"/system/users/import/{pid}/search?q=alice")
    assert r.status_code == 200
    assert calls["server_url"] == "ldaps://ad.example.com"
    assert calls["bind_dn"] == "cn=svc,dc=example,dc=com"
    assert calls["base_dn"] == "dc=example,dc=com"


def test_confirm_passes_selected_subjects_to_refetch(admin_client, monkeypatch):
    pid = _provider_id(admin_client)
    with admin_client.application.app_context():
        p = _db.session.get(SsoProvider, pid)
        p.directory_type = "ldap"
        p.directory_url = p.ldap_server_url
        p.directory_secret_ref = p.secret_ref
        _db.session.commit()
    seen = {}

    def fake_refetch(p, subjects):
        seen["subjects"] = list(subjects)
        return [{"subject": "guid-1", "username": "alice",
                 "display_name": "Alice", "email": "", "active": True}]

    def fake_classify(p, entries):
        return [dict(e, status="importable", detail="") for e in entries]

    def fake_import(p, entries, role, project_ids, actor):
        seen["imported"] = [e["username"] for e in entries]
        return {"created": ["alice"], "skipped": []}

    monkeypatch.setattr("testorchestrator.directory_routes._refetch_entries", fake_refetch)
    monkeypatch.setattr("testorchestrator.directory_routes.classify_entries", fake_classify)
    monkeypatch.setattr("testorchestrator.directory_routes.import_users", fake_import)
    r = admin_client.post(f"/system/users/import/{pid}/confirm", data={
        "subject": ["guid-1"], "confirm": "yes", "role": "tester"},
        follow_redirects=True)
    assert r.status_code == 200
    assert seen["subjects"] == ["guid-1"]
    assert seen["imported"] == ["alice"]
