"""LDAP login-route identity and access proofs (2.8.0).

These tests exercise the REAL route /login/sso/ldap/<provider_id> with a fake
LDAP connection layer — contract/integration evidence, NOT live-provider
acceptance (no live AD/LDAP server exists in this environment).
"""
import uuid

import pytest

from testorchestrator import ldap_client
from testorchestrator.extensions import db
from testorchestrator.models import Role, User
from testorchestrator.sso import ExternalIdentity, SsoProvider
from tests.conftest import login


class FakeEntry:
    """bonsai-shaped entry: .dn plus dict-like access returning value lists."""
    def __init__(self, dn, attrs):
        self.dn = dn
        self._attrs = {}
        for k, v in attrs.items():
            if k.startswith("_"):
                continue
            self._attrs[k] = v if isinstance(v, list) else [v]

    def __contains__(self, name):
        return name in self._attrs

    def __getitem__(self, name):
        return self._attrs[name]


class Attr:
    """ldap3-like attribute: str() yields the scalar/first value."""
    def __init__(self, value):
        self.value = value
        self.values = value if isinstance(value, list) else [value]

    def __str__(self):
        v = self.values[0] if self.values else ""
        return v if isinstance(v, str) else str(v)


class FakeConn:
    directory = {}   # username -> dict of attrs (+ _password)
    binds = []

    def __init__(self, server_url, bind_dn, password, starttls, timeout=10):
        FakeConn.binds.append((bind_dn, password))
        self.entries = []
        # user-bind validation: password must match the directory record
        if bind_dn and bind_dn.startswith("cn="):
            for uname, rec in FakeConn.directory.items():
                if rec["_dn"] == bind_dn and rec.get("_password") != password:
                    raise ldap_client.LdapError("bind rejected")
        if bind_dn == "svc-dn" and password != "svc-secret":
            raise ldap_client.LdapError("service bind rejected")

    def search(self, base_dn, scope, filt, attrlist=None, **kw):
        # emulate exact-match user lookup or substring search
        out = []
        for uname, rec in FakeConn.directory.items():
            if f"(sAMAccountName={uname})" in filt or "=*)" in filt or "co " in filt or "*)" in filt:
                out.append(FakeEntry(rec["_dn"], rec))
        return out

    def close(self):
        pass


def fake_connect(server_url, bind_dn, password, starttls, timeout=10):
    return FakeConn(server_url, bind_dn, password, starttls)


GUID_BYTES = uuid.UUID("12345678-1234-1234-1234-123456789abc").bytes_le
GUID_TEXT = "12345678-1234-1234-1234-123456789abc"


def make_directory(**overrides):
    rec = {
        "_dn": "cn=Alice,ou=users,dc=example,dc=com",
        "_password": "alice-directory-pw",
        "sAMAccountName": "alice",
        "objectGUID": GUID_TEXT,
        "displayName": "Alice A",
        "mail": "alice@example.com",
        "cn": "Alice",
        "memberOf": ["cn=grp-testers,dc=example,dc=com"],
    }
    rec.update(overrides)
    return {"alice": rec}


@pytest.fixture
def provider(app):
    with app.app_context():
        db.create_all()
        p = SsoProvider(
            type="ldap", name="AD Test", enabled=True,
            issuer="ldaps://ad.example.com",
            ldap_server_url="ldaps://ad.example.com",
            ldap_base_dn="dc=example,dc=com",
            ldap_bind_dn="svc-dn",
            ldap_user_attr="sAMAccountName",
            secret_ref="ldap-svc-secret",
            directory_type="ldap",
            directory_url="ldaps://ad.example.com",
            directory_secret_ref="ldap-svc-secret",
            directory_subject_attr="objectGUID")
        db.session.add(p)
        db.session.commit()
        yield p


@pytest.fixture(autouse=True)
def patch_ldap(monkeypatch):
    import testorchestrator.sso_routes as sr
    monkeypatch.setattr(ldap_client, "_connect", fake_connect)
    # authenticate/search internally call module-level _connect, so patching
    # ldap_client._connect covers every consumer.
    monkeypatch.setattr("testorchestrator.directory_routes._token_for",
                        lambda p: "svc-secret")
    monkeypatch.setattr("testorchestrator.secrets_store.read_secret",
                        lambda app, name: "svc-secret")
    FakeConn.directory = make_directory()
    FakeConn.binds = []


def _ldap_login(client, provider, username="alice", password="alice-directory-pw"):
    return client.post(
        f"/login/sso/ldap/{provider.id}",
        data={"username": username, "password": password},
        headers={"Referer": f"https://localhost/login/sso/ldap/{provider.id}"},
        follow_redirects=True)


def test_first_login_provisions_and_repeat_lands_on_same_account(client, provider, app):
    with app.app_context():
        r = _ldap_login(client, provider)
        assert r.status_code == 200
        ei = ExternalIdentity.query.filter_by(
            issuer=provider.issuer, subject=GUID_TEXT).first()
        assert ei is not None, "first login must provision through the identity binding"
        user = db.session.get(User, ei.user_id)
        assert user is not None
        assert user.role == Role.TESTER  # least-privilege default
        first_id = user.id
        client.post("/logout")
        r = _ldap_login(client, provider)
        assert r.status_code == 200
        assert ExternalIdentity.query.filter_by(
            issuer=provider.issuer, subject=GUID_TEXT).count() == 1
        assert db.session.get(User, first_id) is not None


def test_imported_user_login_lands_on_imported_account(client, provider, app):
    """The core proof: import through the directory workflow, then sign in
    through the real login route — same account, no duplicate."""
    with app.app_context():
        from testorchestrator.directory_import import classify_entries, import_users
        from testorchestrator.execution import Project
        proj = Project(name="LDAPAccessProject")
        db.session.add(proj)
        db.session.commit()
        entries = classify_entries(provider, [
            {"subject": GUID_TEXT, "username": "alice", "display_name": "Alice A",
             "email": "alice@example.com", "active": True}])
        result = import_users(provider, entries, Role.TEST_MANAGER, [proj.id], "Admin")
        assert result["created"] == ["alice"]
        imported_id = User.query.filter_by(username="alice").first().id

        r = _ldap_login(client, provider)
        assert r.status_code == 200
        # exactly one account, and it IS the imported one
        assert User.query.filter_by(username="alice").count() == 1
        user = User.query.filter_by(username="alice").first()
        assert user.id == imported_id
        assert user.role == Role.TEST_MANAGER  # import-time role preserved (no mapping rules)
        assert user.assigned_project_ids() == [proj.id]


def test_directory_username_change_does_not_transfer_or_duplicate(client, provider, app, monkeypatch):
    """Stable subject unchanged + renamed username: the SAME account keeps
    working — identity is the subject, never the username."""
    with app.app_context():
        from testorchestrator.directory_import import classify_entries, import_users
        entries = classify_entries(provider, [
            {"subject": GUID_TEXT, "username": "alice", "display_name": "Alice A",
             "email": "", "active": True}])
        import_users(provider, entries, Role.TESTER, [], "Admin")
        # directory admin renames the user; subject is stable
        rec = make_directory()["alice"]
        rec["sAMAccountName"] = "alice-renamed"
        monkeypatch.setattr(FakeConn, "directory", {"alice-renamed": rec})
        r = _ldap_login(client, provider, username="alice-renamed")
        assert r.status_code == 200
        # no duplicate, no new account — still exactly one user row for alice
        assert User.query.filter_by(username="alice").count() == 1
        assert User.query.filter_by(username="alice-renamed").count() == 0
        assert ExternalIdentity.query.filter_by(subject=GUID_TEXT).count() == 1


def test_wrong_password_refused(client, provider, app):
    with app.app_context():
        r = _ldap_login(client, provider, password="wrong")
        assert r.status_code == 401
        assert User.query.filter_by(username="alice").count() == 0


def test_empty_password_refused_before_bind(client, provider):
    r = client.post(
        f"/login/sso/ldap/{provider.id}",
        data={"username": "alice", "password": ""},
        headers={"Referer": "https://localhost/x"})
    assert r.status_code == 401
    # no bind attempt at all
    assert not any(b[0] and b[0].startswith("cn=") for b in FakeConn.binds)


def test_unknown_user_not_duplicated_after_failed_login(client, provider, app, monkeypatch):
    monkeypatch.setattr(FakeConn, "directory", {})
    with app.app_context():
        r = _ldap_login(client, provider, username="nobody")
        assert r.status_code == 401
        assert User.query.filter_by(username="nobody").count() == 0


def test_objectGUID_normalization_identical_import_and_login(app):
    """AD objectGUID arrives binary on the wire. Import (search) and login
    must normalize bytes and brace-strings to the identical canonical form."""
    assert ldap_client.normalize_subject(GUID_BYTES) == GUID_TEXT
    assert ldap_client.normalize_subject("{" + GUID_TEXT.upper() + "}") == GUID_TEXT
    assert ldap_client.normalize_subject(GUID_TEXT) == GUID_TEXT


def test_correlation_change_after_import_refuses_duplicate(client, provider, app, monkeypatch):
    """Admin changes subject attr after import → the old binding no longer
    matches; login must REFUSE rather than silently provision a duplicate."""
    with app.app_context():
        from testorchestrator.directory_import import classify_entries, import_users
        entries = classify_entries(provider, [
            {"subject": GUID_TEXT, "username": "alice", "display_name": "",
             "email": "", "active": True}])
        import_users(provider, entries, Role.TESTER, [], "Admin")
        # correlation config changed: now correlating on a different attribute.
        # Re-fetch inside this context — the fixture object is detached after
        # its own context closed, so mutating it would never reach the db.
        prov = db.session.get(SsoProvider, provider.id)
        prov.directory_subject_attr = "employeeID"
        rec = make_directory()["alice"]
        rec["employeeID"] = "emp-999"
        monkeypatch.setattr(FakeConn, "directory", {"alice": rec})
        db.session.commit()
        r = _ldap_login(client, provider)
        assert r.status_code == 403
        assert b"identity" in r.get_data() or b"correlation" in r.get_data()
        # no duplicate provisioned
        assert User.query.filter_by(username="alice").count() == 1
        assert ExternalIdentity.query.count() == 1


def test_assigned_access_after_login(client, provider, app):
    """Imported TEST_MANAGER with project membership can reach the project;
    the effective access is what the assignment produced, not just a stored row."""
    with app.app_context():
        from testorchestrator.directory_import import classify_entries, import_users
        from testorchestrator.execution import Project
        proj = Project(name="AccessProof")
        db.session.add(proj)
        other = Project(name="NotAssigned")
        db.session.add(other)
        db.session.commit()
        entries = classify_entries(provider, [
            {"subject": GUID_TEXT, "username": "alice", "display_name": "",
             "email": "", "active": True}])
        import_users(provider, entries, Role.TESTER, [proj.id], "Admin")
        pid, other_id = proj.id, other.id
    r = _ldap_login(client, provider)
    assert r.status_code == 200
    # access proof through real authorization: assigned project reachable…
    r = client.get(f"/projects/{pid}")
    assert r.status_code == 200
    # …unassigned project refused for a non-admin
    r = client.get(f"/projects/{other_id}")
    assert r.status_code in (302, 403, 404)


def test_group_mapping_overwrites_import_role(client, provider, app):
    """Documented IdP-authoritative behavior: mapping rules re-evaluate at
    login and overwrite the import-time role."""
    import json
    with app.app_context():
        prov = db.session.get(SsoProvider, provider.id)
        prov.mapping_json = json.dumps({
            "groups_claim": "groups",
            "role_rules": [{"match": "cn=grp-testers,*", "role": "po"}],
            "default_role": "tester", "unmatched": "default"})
        db.session.commit()
        from testorchestrator.directory_import import classify_entries, import_users
        entries = classify_entries(provider, [
            {"subject": GUID_TEXT, "username": "alice", "display_name": "",
             "email": "", "active": True}])
        import_users(provider, entries, Role.TEST_MANAGER, [], "Admin")
        user_before = User.query.filter_by(username="alice").first()
        assert user_before.role == Role.TEST_MANAGER
    r = _ldap_login(client, provider)
    assert r.status_code == 200
    with app.app_context():
        user = User.query.filter_by(username="alice").first()
        # memberOf cn=grp-testers matches the rule → role overwritten to po
        assert user.role == Role.PO


def test_group_mapping_deny_blocks_login(client, provider, app):
    import json
    with app.app_context():
        prov = db.session.get(SsoProvider, provider.id)
        prov.mapping_json = json.dumps({
            "groups_claim": "groups",
            "role_rules": [{"match": "cn=admins,*", "role": "admin"}],
            "default_role": "tester", "unmatched": "deny"})
        db.session.commit()
        r = _ldap_login(client, provider)  # alice is in grp-testers, not admins
        assert r.status_code == 403
        assert User.query.filter_by(username="alice").count() == 0


def test_ldap_login_page_offered_on_login(client, provider):
    r = client.get("/login")
    assert r.status_code == 200
    assert "AD Test" in r.get_data(as_text=True)


def test_login_page_renders_on_unmigrated_instance(tmp_path):
    """Regression: fresh instances have no sso_providers table yet — /login
    must still render (it is the recovery path). Frozen-build smoke caught this."""
    from tests.conftest import make_app
    fresh = tmp_path / "fresh"
    fresh.mkdir()  # sqlite can OPEN the db file — genuinely empty:
    # no create_all / migrations, so sso_providers does not exist
    app = make_app(fresh)
    client = app.test_client()
    r = client.get("/login")
    assert r.status_code == 200


def test_role_capability_distinctions_after_login(client, provider, app):
    """Effective authorization is role×membership, not membership alone:
    an imported TESTER with membership can VIEW the project but cannot
    manage its CI integrations (server-enforced 403), while the same
    user re-imported/mapped as TEST_MANAGER can. The capability probe
    is a real mutating route, not a visibility check."""
    with app.app_context():
        from testorchestrator.directory_import import classify_entries, import_users
        from testorchestrator.execution import Project
        proj = Project(name="CapProof")
        db.session.add(proj)
        db.session.commit()
        entries = classify_entries(provider, [
            {"subject": GUID_TEXT, "username": "alice", "display_name": "",
             "email": "", "active": True}])
        import_users(provider, entries, Role.TESTER, [proj.id], "Admin")
        pid = proj.id
    r = _ldap_login(client, provider)
    assert r.status_code == 200
    # membership visibility: yes
    assert client.get(f"/projects/{pid}").status_code == 200
    # capability distinction: tester membership does NOT permit management
    r = client.post(f"/projects/{pid}/settings/ci/new",
                    data={"system": "jenkins", "name": "x"},
                    follow_redirects=False)
    assert r.status_code == 403, \
        "tester must be refused CI management despite membership"
    # even viewing the page works (member) — view vs manage are distinct
    r = client.get(f"/projects/{pid}/settings/ci")
    assert r.status_code == 200
    assert "only Administrators" in r.get_data(as_text=True) or \
        "may manage them" in r.get_data(as_text=True)
    # elevate through group mapping and re-login: same account, new capability
    import json
    with app.app_context():
        prov = db.session.get(SsoProvider, provider.id)
        prov.mapping_json = json.dumps({
            "groups_claim": "groups",
            "role_rules": [{"match": "cn=grp-testers,*", "role": "test_manager"}],
            "default_role": "tester", "unmatched": "default"})
        db.session.commit()
    client.get("/logout", follow_redirects=True)
    r = _ldap_login(client, provider)
    assert r.status_code == 200
    with app.app_context():
        users = User.query.filter_by(username="alice").all()
        assert len(users) == 1, "elevation must never duplicate the account"
        assert users[0].role == Role.TEST_MANAGER
    r = client.post(f"/projects/{pid}/settings/ci/new",
                    data={"system": "jenkins", "name": "x"},
                    follow_redirects=False)
    assert r.status_code in (200, 302), \
        "test_manager with membership may manage CI integrations"
