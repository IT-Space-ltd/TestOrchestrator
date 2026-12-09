"""Directory-user import business logic (2.8.0).

Invariants:
- linkage key is (issuer, subject) — NEVER email. Importing never links
  to an existing local account by matching email addresses.
- duplicate import prevention: a subject already bound to ANY local user
  is classified 'already-imported' and cannot be re-imported.
- a username collision with a LOCAL (unlinked) user blocks that entry:
  the admin must resolve it explicitly — no silent merging.
- every import writes an audit record with provider, subjects, role and
  project assignment; imported users are ordinary users afterwards —
  later editing goes through the Users menu like any other account.
"""
from __future__ import annotations

from .extensions import db
from .models import Role, User, record_audit
from .sso import ExternalIdentity, SsoProvider


class ImportFailure(Exception):
    pass


def directory_status(provider: SsoProvider) -> dict:
    """Distinguish login connectivity from directory connectivity. A
    provider may sign users in perfectly while having NO searchable
    directory — that must never render as an empty directory."""
    if provider.type == "oidc":
        login = "configured" if (provider.issuer and provider.client_id) \
            else "incomplete"
    elif provider.type == "ldap":
        login = "configured" if (provider.ldap_server_url
                                 and provider.ldap_base_dn
                                 and provider.ldap_bind_dn) else "incomplete"
    else:
        login = "not-applicable"
    if not provider.directory_type:
        return {"login": login, "directory": "not-configured",
                "message": "no directory/provisioning connection configured — "
                           "user discovery is unavailable; this is not an "
                           "empty directory"}
    return {"login": login, "directory": "configured"}


def classify_entries(provider: SsoProvider, entries: list) -> list:
    """Annotate directory entries for the preview step."""
    out = []
    for e in entries:
        subject = e.get("subject", "")
        username = e.get("username", "")
        status = "importable"
        detail = ""
        if not subject:
            status, detail = "blocked", "directory entry carries no subject attribute"
        elif not username:
            status, detail = "blocked", "directory entry carries no userName"
        else:
            bound = ExternalIdentity.query.filter_by(
                issuer=provider.issuer, subject=subject).first()
            if bound is not None:
                status, detail = "already-imported", \
                    "subject already linked to a local account"
            elif User.query.filter_by(username=username).first() is not None:
                status, detail = "blocked", (
                    "a local user with this username already exists; "
                    "import never merges by name or email — resolve explicitly")
        out.append({**e, "status": status, "detail": detail})
    return out


def _import_one_user(provider, e, role, projects):
    if e.get("status") != "importable":
        return ("error", f"{e.get('username') or e.get('subject')}: "
                         f"{e.get('status')} — {e.get('detail')}")
    username = e["username"][:64]
    # Race-safe re-check at write time.
    if ExternalIdentity.query.filter_by(
            issuer=provider.issuer, subject=e["subject"]).first():
        return "skipped", username
    if User.query.filter_by(username=username).first():
        return "error", f"{username}: local username appeared during import"
    user = User(
        username=username,
        display_name=(e.get("display_name") or "")[:128],
        role=role,
        must_change_password=False,
        is_active=bool(e.get("active", True)),
    )
    # Imported SSO users authenticate through their provider; the local
    # password is a random unusable secret, never a known value.
    import secrets as _secrets
    user.set_password(_secrets.token_urlsafe(32))
    if user.role != Role.ADMIN:
        user.set_assigned_projects(set(projects))
    db.session.add(user)
    db.session.flush()
    db.session.add(ExternalIdentity(
        user_id=user.id, issuer=provider.issuer, subject=e["subject"],
        email=(e.get("email") or "")[:256],
        display_name=(e.get("display_name") or "")[:256]))
    return "created", username


def import_users(provider: SsoProvider, entries: list, role: Role,
                 project_ids, actor: str) -> dict:
    """Create local users + external-identity bindings for the confirmed
    selection. entries must be the classified preview rows; only
    'importable' rows are accepted — anything else is a hard error, never
    a silent skip."""
    try:
        role = Role(role)
    except ValueError as exc:
        raise ImportFailure(f"unknown role {role!r}") from exc
    from .execution import Project
    valid_projects = {p.id for p in Project.query.with_entities(Project.id).all()}
    projects = [pid for pid in (project_ids or []) if pid in valid_projects]

    created, skipped = [], []
    errors = []
    for e in entries:
        outcome = _import_one_user(provider, e, role, projects)
        if outcome[0] == "created":
            created.append(outcome[1])
        elif outcome[0] == "skipped":
            skipped.append(outcome[1])
        elif outcome[0] == "error":
            errors.append(outcome[1])
    if errors:
        db.session.rollback()
        raise ImportFailure("import refused — resolve every blocked entry: "
                           + "; ".join(errors))
    db.session.commit()
    record_audit(actor, "user.directory_import",
                 f"provider {provider.name}: {len(created)} imported "
                 f"({', '.join(created) or 'none'}), role {role.value}, "
                 f"{len(projects)} projects, {len(skipped)} already-imported skipped")
    db.session.commit()
    return {"created": created, "skipped": skipped}
