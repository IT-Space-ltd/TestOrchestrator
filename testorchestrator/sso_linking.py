"""SSO account linking and provisioning (2.8.0 S1).

The security-critical rules:
- linkage is by (issuer, subject) only — email is profile data, never
  a key; an IdP reassigning an email must not transfer a product account
- first login provisions a new local user with NO local password
  (SSO-only); the break-glass admin is unaffected because it has a
  password
- every login updates profile data (email/display name) from claims
- role/project mappings re-evaluate at login and OVERWRITE local edits
  (IdP authoritative, owner decision B4); converting to local is the
  escape hatch
"""
from __future__ import annotations

from .extensions import db
from .execution import utcnow
from .sso import ExternalIdentity


class LinkingError(ValueError):
    pass


def find_user_by_identity(issuer: str, subject: str):
    """The ONLY identity resolution path — the unique pair."""
    from .models import User
    ei = ExternalIdentity.query.filter_by(issuer=issuer,
                                          subject=subject).first()
    if ei is None:
        return None
    return db.session.get(User, ei.user_id)


def provision_user(issuer: str, subject: str, email: str,
                   display_name: str, role):
    """First-login provisioning: new SSO-only user, no local password.
    Email is stored on the identity as profile data — never used for
    linkage. The username derives from the subject, uniqueness-safe."""
    from .models import User
    base = (display_name or email.split("@")[0] or "sso-user")[:48]
    username = base
    n = 1
    while User.query.filter_by(username=username).first():
        n += 1
        username = f"{base}-{n}"
    user = User(username=username, role=role)
    user.set_password(pysecrets_token())  # unusable random — SSO-only
    db.session.add(user)
    db.session.flush()
    ei = ExternalIdentity(user_id=user.id, issuer=issuer, subject=subject,
                          email=email, display_name=display_name,
                          last_login_at=utcnow())
    db.session.add(ei)
    return user


def pysecrets_token() -> str:
    import secrets
    return secrets.token_urlsafe(64) + "!A1a"  # unguessable, satisfies strength rules


def update_profile(identity: ExternalIdentity, email: str,
                   display_name: str) -> None:
    identity.email = email
    identity.display_name = display_name
    identity.last_login_at = utcnow()
