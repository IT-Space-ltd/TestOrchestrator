"""LDAP client contract tests — fake connection layer, no live server."""
import pytest

from testorchestrator import ldap_client


class FakeEntry:
    """bonsai-shaped entry: .dn plus dict-like attr access returning
    value lists."""
    def __init__(self, dn, attrs):
        self.dn = dn
        self._attrs = {k: (v if isinstance(v, list) else [v])
                       for k, v in attrs.items()}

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

    def search(self, base_dn, scope, filt, attrlist=None, **kw):
        if FakeConn.fail_search:
            raise FakeConn.fail_search
        return list(FakeConn.users)

    def close(self):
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


def test_search_normalizes_entries(monkeypatch):
    monkeypatch.setattr(FakeConn, "users", [AD_USER])
    result = ldap_client.search_users(
        "ldaps://ad.example.com", "cn=svc,dc=example,dc=com", "secret",
        "dc=example,dc=com", _connect_fn=fake_connect)
    assert result["total"] == 1
    e = result["entries"][0]
    assert e["subject"] == "guid-001"
    assert e["username"] == "alice"
    assert e["email"] == "alice@example.com"


def test_authenticate_binds_as_user_and_returns_subject(monkeypatch):
    monkeypatch.setattr(FakeConn, "users", [AD_USER])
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


def test_authenticate_refuses_missing_subject(monkeypatch):
    monkeypatch.setattr(FakeConn, "users", [FakeEntry("cn=NoGuid,dc=x", {
        "sAMAccountName": "noguid", "objectGUID": "", "cn": "NoGuid"})])
    with pytest.raises(ldap_client.LdapError, match="stable identity"):
        ldap_client.authenticate(
            "ldaps://ad.example.com", "cn=svc", "secret", "dc=x",
            "noguid", "pw", _connect_fn=fake_connect)


def test_authenticate_refuses_ambiguous_or_unknown(monkeypatch):
    monkeypatch.setattr(FakeConn, "users", [])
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


def test_tls_validation_is_strict_and_native(monkeypatch):
    """ldap3's defaults (CERT_NONE + broken vendored match_hostname) are why
    the client moved to bonsai: _connect must build a bonsai client with TLS
    required and a strict cert policy — never optional validation."""
    captured = {}

    class ProbeClient:
        def __init__(self, url, tls=False):
            captured["url"] = url
            captured["tls"] = tls
            captured["policies"] = []
            captured["creds"] = None
        def set_cert_policy(self, pol):
            captured["policies"].append(pol)
        def set_ca_cert(self, path):
            captured["ca"] = path
        def set_credentials(self, mech, dn, pw):
            captured["creds"] = (mech, dn)
        def connect(self, timeout=None):
            raise OSError("probe stop")

    import bonsai
    monkeypatch.setattr(bonsai, "LDAPClient", ProbeClient)
    monkeypatch.setattr(ldap_client, "_preflight_tcp", lambda url, timeout: None)
    try:
        ldap_client._connect("ldaps://directory.example:636",
                             "cn=u,dc=x", "pw", False)
    except ldap_client.LdapError:
        pass
    assert captured.get("tls") is True, "TLS must be required"
    assert "demand" in (captured.get("policies") or []), \
        f"cert policy must be demand, got {captured.get('policies')}"
    assert captured.get("creds", (None,))[0] == "SIMPLE"


def test_starttls_also_requires_tls(monkeypatch):
    """The ldap://+starttls path must also run with TLS required."""
    captured = {}

    class ProbeClient:
        def __init__(self, url, tls=False):
            captured["tls"] = tls
        def set_cert_policy(self, pol):
            pass
        def set_credentials(self, mech, dn, pw):
            pass
        def connect(self, timeout=None):
            raise OSError("probe stop")

    import bonsai
    monkeypatch.setattr(bonsai, "LDAPClient", ProbeClient)
    monkeypatch.setattr(ldap_client, "_preflight_tcp", lambda url, timeout: None)
    try:
        ldap_client._connect("ldap://directory.example:389",
                             "cn=u,dc=x", "pw", True)
    except ldap_client.LdapError:
        pass
    assert captured.get("tls") is True


def test_unreachable_endpoint_is_bounded_before_ldap_connect(monkeypatch):
    """A filtered directory port must not leave the login request waiting on
    the platform TCP retransmission timeout."""
    calls = {}

    def fake_create_connection(address, timeout=None):
        calls["address"] = address
        calls["timeout"] = timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr("socket.create_connection", fake_create_connection)
    with pytest.raises(ldap_client.LdapError, match="TCP connection"):
        ldap_client._connect("ldaps://directory.example:636",
                             "cn=u,dc=x", "pw", False, timeout=3)
    assert calls == {"address": ("directory.example", 636), "timeout": 3.0}
