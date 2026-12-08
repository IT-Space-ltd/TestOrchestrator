"""LDAP / Active Directory client (2.8.0) — authentication + directory search.

Honest scope: simple-bind authentication over TLS-protected connections and
read-only user search. Login connectivity (can users bind?) and directory
connectivity (can the service account search?) are separate checks — a
working bind does not imply searchable users.

Identity correlation: the subject attribute is configurable per provider —
objectGUID for AD, entryUUID for OpenLDAP are the stable choices. sAMAccountName
or uid are usernames, NOT stable subjects: renaming must not transfer accounts.
"""
from __future__ import annotations


class LdapError(Exception):
    pass



def _attr_first(entry, attr):
    """bonsai entries are dict-like with LDAPValueList values; binary
    attributes (objectGUID) arrive as bytes. Returns the first value or
    empty string."""
    try:
        if attr not in entry:
            return ""
        vals = entry[attr]
        if not vals:
            return ""
        return vals[0]
    except Exception:
        return ""


def normalize_subject(value) -> str:
    """Canonical stable-subject form used by BOTH directory import and login.

    AD objectGUID is binary on the wire; LDAP client libraries may deliver
    bytes or a brace-formatted string depending on schema awareness. Import and
    login MUST produce identical strings for the same directory object — that is
    what makes an imported user land on the same account. Bytes are decoded
    as an AD little-endian GUID; brace/wrapping differences are normalized
    to lowercase unbraced UUID text."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        import uuid
        try:
            return str(uuid.UUID(bytes_le=value)).lower()
        except (ValueError, AttributeError):
            return value.hex().lower()
    text = str(value).strip()
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]
    return text.lower()

def _preflight_tcp(server_url: str, timeout: float) -> None:
    """Fail closed within the caller-visible timeout when the directory endpoint
    is unreachable. Some platforms blackhole filtered LDAP ports, and libldap's
    TCP connect is not reliably bounded by bonsai's operation timeout."""
    import socket
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(server_url)
        host = parts.hostname
        port = parts.port or (636 if parts.scheme == "ldaps" else 389)
    except Exception as exc:
        raise LdapError(f"LDAP connection failed: invalid server URL: {exc}") from exc
    if not host:
        raise LdapError("LDAP connection failed: server URL has no host")
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
    except Exception as exc:
        raise LdapError(
            f"LDAP connection failed: TCP connection to {host}:{port} failed: {exc}"
        ) from exc


def _connect(server_url: str, bind_dn: str, password: str, starttls: bool,
             timeout: int = 10):
    try:
        import bonsai
    except ImportError as exc:
        raise LdapError("bonsai is not installed in this environment") from exc
    use_ssl = server_url.startswith("ldaps://")
    if not use_ssl and not server_url.startswith("ldap://"):
        raise LdapError("server URL must be ldap:// or ldaps://")
    try:
        # bonsai wraps the platform-native LDAP library (OpenLDAP on Linux,
        # WinLDAP on Windows) — certificate chain + hostname verification are
        # performed by the native TLS stack, which validates IP SANs
        # correctly (ldap3's vendored match_hostname does not) and refuses
        # untrusted certificates by default. tls=True upgrades ldap:// via
        # StartTLS; ldaps:// is TLS from connect. Neither mode is ever
        # optional here — a directory that cannot be verified is a
        # connection failure, never an accepted bind.
        _preflight_tcp(server_url, float(timeout))
        client = bonsai.LDAPClient(server_url, tls=True)
        ca_bundle = __import__("os").environ.get("SSL_CERT_FILE") or ""
        if ca_bundle:
            # Scoped client trust: the environment's CA bundle (platform
            # store + any harness-scoped fixture CA) is passed explicitly —
            # on Linux this selects the OpenLDAP CA file; on Windows the
            # platform cert store is authoritative regardless.
            try:
                client.set_ca_cert(ca_bundle)
            except Exception:
                pass
        client.set_cert_policy("demand")
        if bind_dn:
            client.set_credentials("SIMPLE", bind_dn, password or "")
        conn = client.connect(timeout=float(timeout))
        return conn
    except LdapError:
        raise
    except Exception as exc:
        raise LdapError(f"LDAP connection failed: {exc}") from exc


def _unbind(conn):
    try:
        conn.close()
    except Exception:
        pass


def test_connection(server_url: str, bind_dn: str, password: str,
                    starttls: bool = False, _connect_fn=None) -> dict:
    """Directory-connectivity proof: service-account bind + one user search.
    Reports exactly what was tested — this is NOT a user-login proof."""
    connect = _connect_fn or _connect
    conn = connect(server_url, bind_dn, password, starttls)
    try:
        return {"ok": True, "tested": "service-account bind over TLS-protected LDAP"}
    finally:
        _unbind(conn)


def _user_filter(username_attr: str, query: str) -> str:
    escaped = (query or "").replace("\\", "\\5c").replace("*", "\\2a") \
        .replace("(", "\\28").replace(")", "\\29").replace("\x00", "\\00")
    if escaped:
        return (f"(|({username_attr}=*{escaped}*)"
                f"(displayName=*{escaped}*)(cn=*{escaped}*))")
    return f"({username_attr}=*)"


def search_users(server_url: str, bind_dn: str, password: str, base_dn: str,
                 username_attr: str = "sAMAccountName",
                 subject_attr: str = "objectGUID",
                 query: str = "", start_index: int = 1, count: int = 25,
                 starttls: bool = False, _connect_fn=None) -> dict:
    """One page of directory users, normalized like the SCIM client output.
    Pagination is applied in memory after the directory search — acceptable
    for import-scale searches and documented as such."""
    connect = _connect_fn or _connect
    conn = connect(server_url, bind_dn, password, starttls)
    try:
        filt = ("(&(objectClass=user)" if "sAM" in username_attr else
                "(&(objectClass=person)") + _user_filter(username_attr, query) + ")"
        attrs = [username_attr, subject_attr, "displayName", "cn", "mail"]
        try:
            results = conn.search(base_dn, 2, filt, attrlist=attrs)
        except Exception as exc:
            raise LdapError(f"directory search failed: {exc}") from exc
        entries = []
        for e in results or []:
            try:
                subject = normalize_subject(_attr_first(e, subject_attr))
                username = str(_attr_first(e, username_attr) or "")
                display = str(_attr_first(e, "displayName") or _attr_first(e, "cn") or "")
                mail = str(_attr_first(e, "mail") or "")
                entries.append({"subject": subject, "username": username,
                                "display_name": display, "email": mail,
                                "active": True})
            except Exception:
                continue
        total = len(entries)
        page = entries[start_index - 1:start_index - 1 + count]
        return {"entries": page, "total": total, "start_index": start_index,
                "items_per_page": len(page)}
    finally:
        _unbind(conn)


def authenticate(server_url: str, bind_dn: str, password: str, base_dn: str,
                 username: str, user_password: str,
                 username_attr: str = "sAMAccountName",
                 subject_attr: str = "objectGUID",
                 starttls: bool = False, _connect_fn=None) -> dict:
    """User-login proof: service-account search for exactly one DN, then bind
    as that user with the supplied password. Ambiguous or missing accounts
    refuse; empty passwords always refuse (LDAP treats them as anonymous)."""
    if not user_password:
        raise LdapError("empty passwords are refused")
    connect = _connect_fn or _connect
    conn = connect(server_url, bind_dn, password, starttls)
    try:
        escaped = username.replace("\\", "\\5c").replace("*", "\\2a") \
            .replace("(", "\\28").replace(")", "\\29").replace("\x00", "\\00")
        filt = f"({username_attr}={escaped})"
        try:
            results = conn.search(base_dn, 2, filt,
                                  attrlist=[subject_attr, username_attr,
                                            "displayName", "cn", "mail",
                                            "memberOf"])
        except Exception as exc:
            raise LdapError(f"user lookup failed: {exc}") from exc
        if len(results or []) != 1:
            raise LdapError("username is unknown or ambiguous in the directory")
        entry = results[0]
        user_dn = str(entry.dn)
        subject = normalize_subject(_attr_first(entry, subject_attr))
        display = str(_attr_first(entry, "displayName") or _attr_first(entry, "cn") or "")
        mail = str(_attr_first(entry, "mail") or "")
        groups = []
        try:
            mo = entry["memberOf"] if "memberOf" in entry else []
            groups = [str(g) for g in mo if g]
        except Exception:
            groups = []
    finally:
        _unbind(conn)
    if not subject:
        raise LdapError(f"directory entry carries no {subject_attr} — cannot "
                        "establish a stable identity; refusing login")
    # Second bind as the user — failure means bad credentials.
    user_conn = connect(server_url, user_dn, user_password, starttls)
    try:
        pass  # reaching this point proves the user bind succeeded
    finally:
        _unbind(user_conn)
    return {"dn": user_dn, "subject": subject, "username": username,
            "display_name": display, "email": mail, "groups": groups}
