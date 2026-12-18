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
    assert 'href="/tm/projects"' not in html
    assert 'href="/projects"' not in html

    returned = client.get(brand.group(1))
    assert returned.status_code == 200
    assert "Welcome to your Arktos Drumlin workspace" in \
        returned.get_data(as_text=True)
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        assert admin.last_workspace == "tm"


def test_neutral_context_ignores_inaccessible_stored_workspace(client, app):
    """The continuity fallback never widens access: a stale stored Drumlin
    selection is ignored when the user may not enter that workspace."""
    _enable_drumlin(app)
    with app.app_context():
        tester = User.query.filter_by(username=TESTER).one()
        tester.last_workspace = "tm"
        db.session.commit()

    login(client, TESTER)
    account = client.get("/account")
    assert account.status_code == 200
    html = account.get_data(as_text=True)
    brand = re.search(r'<a class="sidebar-brand" href="([^"]+)"', html)
    assert brand is not None
    assert brand.group(1) == "/"
