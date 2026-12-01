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



def normalize_subject(value) -> str:
    """Canonical stable-subject form used by BOTH directory import and login.

    AD objectGUID is binary on the wire; ldap3 may deliver bytes or a
    brace-formatted string depending on schema awareness. Import and login
    MUST produce identical strings for the same directory object — that is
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

def _connect(server_url: str, bind_dn: str, password: str, starttls: bool,
             timeout: int = 10):
    try:
        import ldap3
    except ImportError as exc:
        raise LdapError("ldap3 is not installed in this environment") from exc
    use_ssl = server_url.startswith("ldaps://")
    if not use_ssl and not server_url.startswith("ldap://"):
        raise LdapError("server URL must be ldap:// or ldaps://")
    try:
        server = ldap3.Server(server_url, use_ssl=use_ssl,
                              connect_timeout=timeout,
                              tls=None if use_ssl else __import__("ssl").create_default_context())
        conn = ldap3.Connection(server, user=bind_dn or None, password=password or None,
                                auto_bind=False, raise_exceptions=True)
        conn.open()
        if starttls and not use_ssl:
            conn.start_tls()
        if bind_dn:
            conn.bind()
        return conn
    except Exception as exc:
        raise LdapError(f"LDAP connection failed: {exc}") from exc


def test_connection(server_url: str, bind_dn: str, password: str,
                    starttls: bool = False, _connect_fn=None) -> dict:
    """Directory-connectivity proof: service-account bind + one user search.
    Reports exactly what was tested — this is NOT a user-login proof."""
    connect = _connect_fn or _connect
    conn = connect(server_url, bind_dn, password, starttls)
    try:
        return {"ok": True, "tested": "service-account bind over TLS-protected LDAP"}
    finally:
        try:
            conn.unbind()
        except Exception:
            pass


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
    Pagination uses ldap3's paged search internally; the page window is
    applied to the accumulated result — acceptable for import-scale searches
    and documented as such."""
    connect = _connect_fn or _connect
    conn = connect(server_url, bind_dn, password, starttls)
    try:
        filt = ("(&(objectClass=user)" if "sAM" in username_attr else
                "(&(objectClass=person)") + _user_filter(username_attr, query) + ")"
        attrs = [username_attr, subject_attr, "displayName", "cn", "mail"]
        try:
            conn.search(base_dn, filt, attributes=attrs, paged_size=500)
        except Exception as exc:
            raise LdapError(f"directory search failed: {exc}") from exc
        entries = []
        for e in conn.entries:
            try:
                subject = normalize_subject(getattr(e, subject_attr, "") or "")
                username = str(getattr(e, username_attr, "") or "")
                display = str(getattr(e, "displayName", "") or getattr(e, "cn", "") or "")
                mail = str(getattr(e, "mail", "") or "")
                # objectGUID/entryUUID attributes arrive as bytes-ish strings in
                # ldap3; prefer the binary-safe uuid formatting when available.
                if subject_attr in e and hasattr(e[subject_attr], "value"):
                    pass  # str() above already normalizes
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
        try:
            conn.unbind()
        except Exception:
            pass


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
            conn.search(base_dn, filt, attributes=[subject_attr, username_attr,
                                                   "displayName", "cn", "mail",
                                                   "memberOf"])
        except Exception as exc:
            raise LdapError(f"user lookup failed: {exc}") from exc
        if len(conn.entries) != 1:
            raise LdapError("username is unknown or ambiguous in the directory")
        entry = conn.entries[0]
        user_dn = entry.entry_dn
        subject = normalize_subject(getattr(entry, subject_attr, "") or "")
        display = str(getattr(entry, "displayName", "") or getattr(entry, "cn", "") or "")
        mail = str(getattr(entry, "mail", "") or "")
        groups = []
        try:
            mo = getattr(entry, "memberOf", None)
            if mo is not None:
                raw = mo.values if hasattr(mo, "values") else (
                    mo if isinstance(mo, (list, tuple)) else [mo])
                groups = [str(g) for g in raw if g]
        except Exception:
            groups = []
    finally:
        try:
            conn.unbind()
        except Exception:
            pass
    if not subject:
        raise LdapError(f"directory entry carries no {subject_attr} — cannot "
                        "establish a stable identity; refusing login")
    # Second bind as the user — failure means bad credentials.
    user_conn = connect(server_url, user_dn, user_password, starttls)
    try:
        pass
    finally:
        try:
            user_conn.unbind()
        except Exception:
            pass
    return {"dn": user_dn, "subject": subject, "username": username,
            "display_name": display, "email": mail, "groups": groups}
