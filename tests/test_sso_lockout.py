"""Lockout integration — the break-glass path end-to-end.

The owner-mandatory invariant: no SSO configuration may ever lock the
operator out. These tests exercise the real login route and the enforce
setting against the real user table, not mocks of themselves.
"""
import pytest
from unittest.mock import patch

from testorchestrator.extensions import db
from testorchestrator.sso import SsoProvider
from testorchestrator.sso_guard import (
    BreakGlassError, set_enforce_sso, get_enforce_sso)


@pytest.fixture(autouse=True)
def _ctx(app):
    with app.app_context():
        yield


def _add_provider(enabled=True):
    p = SsoProvider(type="oidc", name="corp-idp", enabled=enabled,
                    issuer="https://idp.example.com",
                    client_id="client-1", secret_ref="")
    db.session.add(p)
    db.session.commit()
    return p.id


def test_local_admin_login_works_with_sso_enabled(client, login_as):
    _add_provider(enabled=True)
    # the local path must be fully functional — an unreachable IdP is
    # irrelevant to local authentication
    resp = login_as("admin")
    assert resp.status_code in (302, 200)
    assert "/login" not in resp.headers.get("Location", "") or         resp.status_code == 200


def test_local_login_works_when_idp_unreachable(client, login_as):
    _add_provider(enabled=True)
    # discovery exploding must not affect the local password path at all
    with patch("testorchestrator.sso_routes.discover",
               side_effect=ConnectionError("idp down")):
        resp = login_as("admin")
    assert resp.status_code in (302, 200)


def test_enforce_sso_refused_when_no_local_admin(app):
    from testorchestrator.models import User
    # strip every local password — the orphan state
    for u in User.query.all():
        u.password_hash = ""
    db.session.commit()
    with pytest.raises(BreakGlassError):
        set_enforce_sso(True)


def test_enforce_sso_allowed_with_surviving_local_admin(app):
    # fixture users have local passwords — enforcement must pass
    set_enforce_sso(True)
    assert get_enforce_sso() is True
    set_enforce_sso(False)


def test_enforce_sso_off_never_refused(app):
    from testorchestrator.models import User
    for u in User.query.all():
        u.password_hash = ""
    db.session.commit()
    set_enforce_sso(False)  # turning OFF is always safe
    assert get_enforce_sso() is False


def test_breakglass_login_still_works_under_enforce(client, login_as):
    _add_provider(enabled=True)
    set_enforce_sso(True)
    try:
        resp = login_as("admin")
        assert resp.status_code in (302, 200)
    finally:
        set_enforce_sso(False)
