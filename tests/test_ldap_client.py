"""LDAP client contract tests — fake connection layer, no live server."""
import pytest

from testorchestrator import ldap_client


class FakeEntry:
    def __init__(self, dn, attrs):
        self.entry_dn = dn
        self._attrs = attrs

    def __getattr__(self, name):
        if name in self._attrs:
            return self._attrs[name]
        raise AttributeError(name)

    def __contains__(self, name):
        return name in self._attrs

    def __getitem__(self, name):
        return self._attrs[name]


class FakeConn:
    users = []
    binds = []
    fail_search = None

    def __init__(self, server_url, bind_dn, password, starttls):
        self.server_url, self.bind_dn, self.starttls = server_url, bind_dn, starttls
        FakeConn.binds.append((bind_dn, bool(password)))
        if bind_dn and not password and bind_dn != "":
            raise ldap_client.LdapError("bind rejected")
        self.entries = []

    def search(self, base_dn, filt, attributes=None, paged_size=0):
        if FakeConn.fail_search:
            raise FakeConn.fail_search
        self.entries = list(FakeConn.users)
        return True

    def unbind(self):
        pass


def fake_connect(server_url, bind_dn, password, starttls, timeout=10):
    return FakeConn(server_url, bind_dn, password, starttls)


AD_USER = FakeEntry("cn=Alice,ou=users,dc=example,dc=com", {
    "sAMAccountName": "alice", "objectGUID": "guid-001",
    "displayName": "Alice A", "mail": "alice@example.com", "cn": "Alice"})


def setup_function():
    FakeConn.users = [AD_USER]
    FakeConn.binds = []
    FakeConn.fail_search = None


def test_search_normalizes_entries():
    FakeConn.users = [AD_USER]
    result = ldap_client.search_users(
        "ldaps://ad.example.com", "cn=svc,dc=example,dc=com", "secret",
        "dc=example,dc=com", _connect_fn=fake_connect)
    assert result["total"] == 1
    e = result["entries"][0]
    assert e["subject"] == "guid-001"
    assert e["username"] == "alice"
    assert e["email"] == "alice@example.com"


def test_authenticate_binds_as_user_and_returns_subject():
    FakeConn.users = [AD_USER]
    identity = ldap_client.authenticate(
        "ldaps://ad.example.com", "cn=svc,dc=example,dc=com", "secret",
        "dc=example,dc=com", "alice", "user-password",
        _connect_fn=fake_connect)
    assert identity["subject"] == "guid-001"
    # service bind + user bind both happened
    assert len(FakeConn.binds) == 2
    assert FakeConn.binds[1][0] == "cn=Alice,ou=users,dc=example,dc=com"


def test_authenticate_refuses_empty_password():
    with pytest.raises(ldap_client.LdapError, match="empty"):
        ldap_client.authenticate(
            "ldaps://ad.example.com", "cn=svc", "secret", "dc=x",
            "alice", "", _connect_fn=fake_connect)


def test_authenticate_refuses_missing_subject():
    FakeConn.users = [FakeEntry("cn=NoGuid,dc=x", {
        "sAMAccountName": "noguid", "objectGUID": "", "cn": "NoGuid"})]
    with pytest.raises(ldap_client.LdapError, match="stable identity"):
        ldap_client.authenticate(
            "ldaps://ad.example.com", "cn=svc", "secret", "dc=x",
            "noguid", "pw", _connect_fn=fake_connect)


def test_authenticate_refuses_ambiguous_or_unknown():
    FakeConn.users = []
    with pytest.raises(ldap_client.LdapError, match="unknown or ambiguous"):
        ldap_client.authenticate(
            "ldaps://ad.example.com", "cn=svc", "secret", "dc=x",
            "nobody", "pw", _connect_fn=fake_connect)


def test_ldap_directory_entries_flow_through_import_classification(app):
    """LDAP-normalized entries are shape-compatible with the SCIM import
    workflow — same subject/username/display/email keys."""
    with app.app_context():
        from testorchestrator.extensions import db
        from testorchestrator.sso import SsoProvider
        from testorchestrator.directory_import import classify_entries
        db.create_all()
        p = SsoProvider(type="ldap", name="AD", enabled=True,
                        issuer="ldaps://ad.example.com",
                        directory_type="ldap",
                        directory_url="ldaps://ad.example.com",
                        directory_secret_ref="ldap-svc",
                        directory_subject_attr="objectGUID")
        entries = classify_entries(p, [
            {"subject": "guid-001", "username": "alice", "display_name": "Alice A",
             "email": "alice@example.com", "active": True}])
        assert entries[0]["status"] == "importable"
