"""Regression tests for the retired duplicate Settings About destination."""

import html as html_lib
import re
from pathlib import Path

import pytest

from testorchestrator import modules
from tests.conftest import login


ACTOR = "test"
ADMIN = "admin"
LEGACY_ABOUT_PATH = "/system/about"
CANONICAL_ABOUT_PATH = "/about"


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _enable_both_modules(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, ACTOR)
        modules.set_enabled(modules.MODULE_TO, True, ACTOR)
        modules.invalidate_cache()


def _visible_text(page_html):
    without_scripts = re.sub(
        r"<script\b[^>]*>.*?</script>", " ", page_html,
        flags=re.IGNORECASE | re.DOTALL)
    without_tags = re.sub(r"<[^>]+>", " ", without_scripts)
    return re.sub(r"\s+", " ", html_lib.unescape(without_tags))


def test_settings_hub_general_group_omits_duplicate_about_card(client, app):
    _enable_both_modules(app)
    login(client, ADMIN)

    page = client.get("/system/settings")
    assert page.status_code == 200
    page_html = page.get_data(as_text=True)
    general_start = page_html.index('id="settings-section-general"')
    general_end = page_html.index('id="settings-section-drumlin"')
    general = page_html[general_start:general_end]

    assert "<h3>About</h3>" not in general
    assert f'href="{LEGACY_ABOUT_PATH}"' not in general
    assert (
        "Current version and the story behind the suite and product names."
        not in general)
    licence = general.index("<h3>Licence</h3>")
    users = general.index("<h3>Users &amp; access</h3>")
    assert licence < users


def test_legacy_settings_about_redirects_to_canonical_about(client, app):
    _enable_both_modules(app)
    login(client, ADMIN)

    response = client.get(LEGACY_ABOUT_PATH)

    assert response.status_code == 302
    assert response.headers["Location"] == CANONICAL_ABOUT_PATH

    page = client.get(LEGACY_ABOUT_PATH, follow_redirects=True)
    assert page.status_code == 200
    page_html = page.get_data(as_text=True)
    text = _visible_text(page_html)
    assert "Product and module names" in text
    assert "Arktos Cryosphere" in text
    assert "Arktos Drumlin" in text
    assert "Arktos Firn" in text
    assert "System → About" not in text
    assert "The two products" not in text


def test_legacy_settings_about_redirect_is_stable_across_workspaces(
        client, app):
    _enable_both_modules(app)
    login(client, ADMIN)

    assert client.get("/tm/").status_code == 200
    drumlin_response = client.get(LEGACY_ABOUT_PATH)
    assert drumlin_response.status_code == 302
    assert drumlin_response.headers["Location"] == CANONICAL_ABOUT_PATH

    assert client.get("/").status_code == 200
    firn_response = client.get(LEGACY_ABOUT_PATH)
    assert firn_response.status_code == 302
    assert firn_response.headers["Location"] == CANONICAL_ABOUT_PATH


def test_retired_settings_about_template_is_removed_and_unlinked():
    templates = Path("testorchestrator/templates")
    assert not (templates / "system" / "about.html").exists()
    template_roots = (
        templates,
        Path("testorchestrator/tm/templates"),
    )
    for root in template_roots:
        for template in root.rglob("*.html"):
            body = template.read_text(encoding="utf-8")
            assert "system.settings_about" not in body, template
            assert 'href="/system/about"' not in body, template


def test_legacy_settings_about_remains_admin_only(client, app):
    _enable_both_modules(app)
    login(client, "tester")

    assert client.get(LEGACY_ABOUT_PATH).status_code == 403
