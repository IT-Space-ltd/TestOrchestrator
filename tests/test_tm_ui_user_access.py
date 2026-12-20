"""Regression tests for suite-wide workspace settings on user access."""

import pytest

from testorchestrator import modules
from testorchestrator.models import User
from tests.conftest import login


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _enable_tm(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()


def _tester_id(app):
    with app.app_context():
        return User.query.filter_by(username="tester").first().id


def _access_page(client, app):
    _enable_tm(app)
    login(client, "admin")
    page = client.get(f"/system/users/{_tester_id(app)}/access")
    assert page.status_code == 200
    return page.get_data(as_text=True)


def test_workspace_settings_section_uses_suite_product_name(client, app):
    html = _access_page(client, app)

    assert '<section class="card" aria-label="Arktos Cryosphere settings">' in html
    assert '<h2>Arktos Cryosphere</h2>' in html
    assert '>Save Arktos Cryosphere settings</button>' in html
    assert '<h2>Arktos Drumlin</h2>' not in html
    assert 'Save Arktos Drumlin settings' not in html


def test_workspace_settings_keep_module_specific_field_names(client, app):
    html = _access_page(client, app)

    assert 'Arktos Drumlin access' in html
    assert 'Arktos Firn access' in html
    assert '<label for="tm-role">Arktos Drumlin role</label>' in html
    assert 'Suite-wide workspace access and defaults' in html


def test_workspace_settings_save_message_uses_suite_product_name(client, app):
    _enable_tm(app)
    login(client, "admin")
    user_id = _tester_id(app)

    response = client.post(
        f"/system/users/{user_id}/tm-settings",
        data={"tm_access": "1", "to_access": "1",
              "tm_role": "", "default_workspace": "",
              "notify_assignments": "in-app",
              "reason": "workspace settings review"},
        follow_redirects=True)

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'Arktos Cryosphere settings for tester saved.' in html
    assert 'Arktos Drumlin settings for tester saved.' not in html
