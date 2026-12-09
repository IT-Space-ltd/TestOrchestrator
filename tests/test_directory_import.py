"""Directory-user import tests — fake in-process SCIM directory, real routes."""
import json
import urllib.parse

import pytest

from testorchestrator import directory_import, scim_client
from testorchestrator.extensions import db
from testorchestrator.models import Role, User
from testorchestrator.sso import ExternalIdentity, SsoProvider


DIRECTORY = {
    "sub-001": {"id": "scim-1", "externalId": "sub-001", "userName": "alice",
                "displayName": "Alice A", "active": True,
                "emails": [{"value": "alice@example.com", "primary": True}]},
    "sub-002": {"id": "scim-2", "externalId": "sub-002", "userName": "bob",
                "displayName": "Bob B", "active": True,
                "emails": [{"value": "bob@example.com", "primary": True}]},
    "sub-003": {"id": "scim-3", "externalId": "sub-003", "userName": "carol",
                "displayName": "Carol C", "active": False, "emails": []},
}


def fake_scim(url, token, timeout=15):
    assert token == "test-bearer-token"
    parsed = urllib.parse.urlparse(url)
    params = urllib.parse.parse_qs(parsed.query)
    resources = list(DIRECTORY.values())
    filt = (params.get("filter") or [""])[0]
    if " eq " in filt:
        # subject re-verification: attr eq "value"
        attr, val = filt.split(" eq ", 1)
        val = val.strip().strip('"').replace('\\"', '"')
        resources = [r for r in resources if str(r.get(attr.strip(), "")) == val]
    elif " co " in filt:
        term = filt.split(' co "', 1)[1].split('"')[0].lower()
        resources = [r for r in resources
                     if term in r["userName"].lower()
                     or term in r.get("displayName", "").lower()]
    start = int((params.get("startIndex") or ["1"])[0])
    count = int((params.get("count") or ["25"])[0])
    page = resources[start - 1:start - 1 + count]
    return {"Resources": page, "totalResults": len(resources),
            "startIndex": start, "itemsPerPage": len(page)}


@pytest.fixture
def provider(app):
    with app.app_context():
        db.create_all()
        p = SsoProvider(type="oidc", name="Test IdP", enabled=True,
                        issuer="https://idp.example.com",
                        client_id="client-1",
                        directory_type="scim",
                        directory_url="https://idp.example.com/scim/v2",
                        directory_secret_ref="scim-token",
                        directory_subject_attr="externalId")
        db.session.add(p)
        db.session.commit()
        yield p


@pytest.fixture(autouse=True)
def patch_scim(monkeypatch):
    monkeypatch.setattr(scim_client, "_http_get_json_bearer", fake_scim)
    # directory_routes imported the symbol directly — patch there too
    import testorchestrator.directory_routes as dr
    monkeypatch.setattr(dr, "_token_for", lambda p: "test-bearer-token")
    monkeypatch.setattr(scim_client, "_http_get_json_bearer", fake_scim)
    import testorchestrator.scim_client as sc
    monkeypatch.setattr(sc, "_http_get_json_bearer", fake_scim)
    # _refetch_entries uses the imported symbol inside the module
    monkeypatch.setattr(
        "testorchestrator.scim_client._http_get_json_bearer", fake_scim)


def test_search_pagination_and_normalization(app, provider):
    with app.app_context():
        result = scim_client.search_users(
            provider.directory_url, "test-bearer-token",
            subject_attr="externalId", count=2)
        assert result["total"] == 3
        assert len(result["entries"]) == 2
        assert result["entries"][0]["subject"] == "sub-001"
        assert result["entries"][0]["email"] == "alice@example.com"
        page2 = scim_client.search_users(
            provider.directory_url, "test-bearer-token",
            start_index=3, count=2, subject_attr="externalId")
        assert len(page2["entries"]) == 1
        assert page2["entries"][0]["username"] == "carol"


def test_classify_prevents_duplicates_and_email_linking(app, provider):
    with app.app_context():
        db.create_all()
        # alice already imported (bound by subject)
        u = User(username="alice", role=Role.TESTER, must_change_password=False)
        u.set_password("x" * 16)
        db.session.add(u)
        db.session.flush()
        db.session.add(ExternalIdentity(
            user_id=u.id, issuer=provider.issuer, subject="sub-001"))
        # a LOCAL user happens to share bob's email — import must not link it
        local = User(username="robert-local", role=Role.TESTER,
                     must_change_password=False)
        local.set_password("x" * 16)
        db.session.add(local)
        # carol's username collides with a local account
        collide = User(username="carol", role=Role.TESTER, must_change_password=False)
        collide.set_password("x" * 16)
        db.session.add(collide)
        db.session.commit()

        entries = [
            {"subject": "sub-001", "username": "alice", "display_name": "", "email": "", "active": True},
            {"subject": "sub-002", "username": "bob", "display_name": "", "email": "bob@example.com", "active": True},
            {"subject": "sub-003", "username": "carol", "display_name": "", "email": "", "active": True},
        ]
        classified = directory_import.classify_entries(provider, entries)
        statuses = {e["username"]: e["status"] for e in classified}
        assert statuses["alice"] == "already-imported"
        assert statuses["bob"] == "importable"
        assert statuses["carol"] == "blocked"
        assert "never merges" in classified[2]["detail"]


def test_import_creates_bound_users_with_assignment(app, provider):
    with app.app_context():
        db.create_all()
        from testorchestrator.execution import Project
        proj = Project(name="ImportTarget")
        db.session.add(proj)
        db.session.commit()
        entries = directory_import.classify_entries(provider, [
            {"subject": "sub-001", "username": "alice", "display_name": "Alice A",
             "email": "alice@example.com", "active": True},
            {"subject": "sub-002", "username": "bob", "display_name": "Bob B",
             "email": "bob@example.com", "active": True},
        ])
        result = directory_import.import_users(
            provider, entries, Role.TEST_MANAGER, [proj.id], "Admin")
        assert sorted(result["created"]) == ["alice", "bob"]
        alice = User.query.filter_by(username="alice").first()
        assert alice.role == Role.TEST_MANAGER
        assert alice.assigned_project_ids() == [proj.id]
        assert not alice.must_change_password
        ei = ExternalIdentity.query.filter_by(subject="sub-001").first()
        assert ei is not None
        assert ei.user_id == alice.id
        assert ei.issuer == provider.issuer
        # audit record exists
        from testorchestrator.models import AuditEvent
        row = AuditEvent.query.filter_by(event="user.directory_import").first()
        assert row is not None
        assert "alice" in row.detail
        # repeat import of same entries hard-refuses (nothing importable)
        entries2 = directory_import.classify_entries(provider, [
            {"subject": "sub-001", "username": "alice", "display_name": "",
             "email": "", "active": True}])
        assert entries2[0]["status"] == "already-imported"
        with pytest.raises(directory_import.ImportFailure):
            directory_import.import_users(provider, entries2, Role.TESTER, [], "Admin")


def test_imported_user_signin_finds_same_account(app, provider):
    """SSO login linkage: find_user_by_identity must resolve the imported
    account — no duplicate provisioning."""
    with app.app_context():
        db.create_all()
        entries = directory_import.classify_entries(provider, [
            {"subject": "sub-001", "username": "alice", "display_name": "Alice A",
             "email": "alice@example.com", "active": True}])
        directory_import.import_users(provider, entries, Role.TESTER, [], "Admin")
        from testorchestrator.sso_linking import find_user_by_identity
        user = find_user_by_identity(provider.issuer, "sub-001")
        assert user is not None
        assert user.username == "alice"
        count = User.query.filter_by(username="alice").count()
        assert count == 1


def test_directory_status_distinguishes_login_from_discovery(app):
    with app.app_context():
        db.create_all()
        p = SsoProvider(type="oidc", name="NoDir", enabled=True,
                        issuer="https://idp.example.com", client_id="c")
        st = directory_import.directory_status(p)
        assert st["directory"] == "not-configured"
        assert "not an empty directory" in st["message"]
        p.directory_type = "scim"
        p.directory_url = "https://idp.example.com/scim/v2"
        st = directory_import.directory_status(p)
        assert st["directory"] == "configured"


def test_routes_require_admin(client):
    r = client.get("/system/users/import/")
    assert r.status_code in (302, 401, 403)


def test_search_route_renders_with_directory(client, app, provider, monkeypatch):
    import testorchestrator.directory_routes as dr
    monkeypatch.setattr(dr, "_token_for", lambda p: "test-bearer-token")
    import testorchestrator.scim_client as sc
    monkeypatch.setattr(sc, "_http_get_json_bearer", fake_scim)
    from tests.conftest import login
    login(client, "admin")  # seeded per-role user; seeded app fixture users
    r = client.get(f"/system/users/import/{provider.id}/search?q=ali")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "alice" in body
    assert "bob" not in body  # filtered out by the co search


def test_users_page_offers_directory_import_entry(client):
    from tests.conftest import login
    login(client, "admin")
    r = client.get("/system/users")
    assert r.status_code == 200
    assert "Add from connected directory" in r.get_data(as_text=True)
