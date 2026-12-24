"""Regression tests for workspace continuity across platform pages."""

import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from tests.conftest import login


ADMIN = "admin"
TESTER = "tester"
DRUMLIN_HOME_TARGETS = ("/tm/", "/tm/home")


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _enable_drumlin(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()


def _main_nav(html: str) -> str:
    match = re.search(
        r'<nav aria-label="Main navigation">(?P<nav>.*?)</nav>',
        html, re.DOTALL)
    assert match is not None
    return match.group("nav")


def _assert_drumlin_primary_nav(nav: str):
    for needle in (
            'href="/tm/home"', 'href="/tm/projects"',
            'href="/tm/search"', 'href="/tm/my-executions"',
            'href="/tm/reports"', 'href="/tm/watched-changes"',
            'href="/tm/templates/personal"'):
        assert needle in nav
    assert 'href="/projects"' not in nav
    assert 'href="/executions"' not in nav
    assert 'href="/reports"' not in nav


def _assert_firn_primary_nav(nav: str):
    for needle in (
            '>Dashboard</a>', 'href="/projects"', 'href="/executions"',
            'href="/reports"'):
        assert needle in nav
    assert 'href="/tm/home"' not in nav
    assert 'href="/tm/projects"' not in nav
    assert 'href="/tm/search"' not in nav


def test_settings_preserves_drumlin_context_and_shell_return(client, app):
    """Drumlin active → visit workspace-neutral settings → the shell still
    returns to Drumlin instead of silently re-entering Firn."""
    _enable_drumlin(app)
    login(client, ADMIN)

    assert client.get("/tm/").status_code == 200
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        assert admin.last_workspace == "tm"

    settings = client.get("/system/settings")
    assert settings.status_code == 200

    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        assert admin.last_workspace == "tm"

    html = settings.get_data(as_text=True)
    brand = re.search(r'<a class="sidebar-brand" href="([^"]+)"', html)
    assert brand is not None
    assert brand.group(1) in DRUMLIN_HOME_TARGETS

    tm_segment = re.search(
        r'<a class="workspace-segment([^"]*)"\s+href="(/tm(?:/home)?/?)"',
        html)
    assert tm_segment is not None
    assert "active" not in tm_segment.group(1)
    assert "workspace-badge" not in html
    _assert_drumlin_primary_nav(_main_nav(html))

    returned = client.get(brand.group(1))
    assert returned.status_code == 200
    assert "Welcome to your Arktos Drumlin workspace" in \
        returned.get_data(as_text=True)
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        assert admin.last_workspace == "tm"


def test_settings_pages_keep_drumlin_primary_navigation(client, app):
    """The settings hub, Drumlin module settings and system settings keep
    the same primary sidebar entries the user had on the Drumlin home."""
    _enable_drumlin(app)
    login(client, ADMIN)
    assert client.get("/tm/").status_code == 200

    home_nav = _main_nav(client.get("/tm/").get_data(as_text=True))
    _assert_drumlin_primary_nav(home_nav)

    for path in (
            "/system/settings", "/tm/settings/attachments",
            "/system/reporting", "/system/users", "/system/modules"):
        response = client.get(path)
        assert response.status_code == 200, path
        _assert_drumlin_primary_nav(
            _main_nav(response.get_data(as_text=True)))


def test_settings_pages_keep_firn_primary_navigation(client, app):
    """The same continuity rule applies when Arktos Firn was the active
    workspace before entering suite or system settings."""
    _enable_drumlin(app)
    login(client, ADMIN)
    assert client.get("/").status_code == 200

    home_nav = _main_nav(client.get("/").get_data(as_text=True))
    _assert_firn_primary_nav(home_nav)

    for path in (
            "/system/settings", "/system/reporting",
            "/system/users", "/system/modules"):
        response = client.get(path)
        assert response.status_code == 200, path
        _assert_firn_primary_nav(
            _main_nav(response.get_data(as_text=True)))


def test_settings_navigation_ignores_disabled_workspace(app):
    """Continuity never resurrects a switched-off workspace merely because
    it was the user's most recent selection before entering settings."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.set_enabled(modules.MODULE_TO, False, "test")
        modules.invalidate_cache()
        admin = User.query.filter_by(username=ADMIN).one()
        admin.last_workspace = modules.MODULE_TO
        db.session.commit()
        assert modules.navigation_workspace_for_path(
            admin, "/system/settings") == modules.MODULE_TM


def test_neutral_context_ignores_inaccessible_stored_workspace(client, app):
    """The continuity fallback never widens access: a stale stored Drumlin
    selection is ignored when the user may not enter that workspace."""
    _enable_drumlin(app)
    with app.app_context():
        tester = User.query.filter_by(username=TESTER).one()
        tester.last_workspace = "tm"
        db.session.commit()
        assert modules.navigation_workspace_for_path(
            tester, "/system/settings") == modules.MODULE_TO

    login(client, TESTER)
    account = client.get("/account")
    assert account.status_code == 200
    html = account.get_data(as_text=True)
    brand = re.search(r'<a class="sidebar-brand" href="([^"]+)"', html)
    assert brand is not None
    assert brand.group(1) == "/"
