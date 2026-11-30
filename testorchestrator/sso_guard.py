"""Break-glass invariant (2.8.0 SSO, owner-mandatory).

Exactly one working local admin must always survive: the enforce-SSO
setting refuses to save when it would orphan the installation. The
check is deliberately simple and total — if in doubt, refuse.
"""
from __future__ import annotations


class BreakGlassError(ValueError):
    pass


def assert_not_orphaned(local_admin_count: int, enforce_sso: bool) -> None:
    """Refuse the state transition that orphans the instance.

    local_admin_count: number of ENABLED local (non-SSO-only) admin
    users with a working password — callers compute this from the user
    table; we enforce the invariant on the number.
    """
    if enforce_sso and local_admin_count < 1:
        raise BreakGlassError(
            "refusing: enforce-SSO would orphan the installation — "
            "exactly one working local admin must always survive")


def count_local_admins(db_session, User, ExternalIdentity) -> int:
    """Enabled admins whose authentication does not depend on an IdP.
    A user with ONLY external identities is not break-glass; a user
    with a local password is — hybrid users count as local because
    their password still works when the IdP is down."""
    admins = User.query.filter_by(role="admin", enabled=True).all() \
        if hasattr(User, 'enabled') else User.query.filter_by(
            role="admin").all()
    count = 0
    for admin in admins:
        # any local password hash means the local path works
        if getattr(admin, "password_hash", None):
            count += 1
    return count
