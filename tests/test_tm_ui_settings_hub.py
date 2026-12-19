"""Regression tests for the restructured system settings hub."""

import pytest

from testorchestrator import modules
from tests.conftest import login


ACTOR = "test"
ADMIN = "admin"
DRUMLIN_SECTION = "settings-section-drumlin"
FIRN_SECTION = "settings-section-firn"
DRUMLIN_SECTION_ID = f'id="{DRUMLIN_SECTION}"'
FIRN_SECTION_ID = f'id="{FIRN_SECTION}"'
ADMIN_LINKS_CLASS = "tm-home-admin-links"


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _set_modules(app, *, tm=True, to=True):
    """Reach a valid module combination without attempting to disable the
    last active module first."""
    with app.app_context():
        if tm:
            modules.set_enabled(modules.MODULE_TM, True, ACTOR)
        if to:
            modules.set_enabled(modules.MODULE_TO, True, ACTOR)
        if not tm:
            modules.set_enabled(modules.MODULE_TM, False, ACTOR)
        if not to:
            modules.set_enabled(modules.MODULE_TO, False, ACTOR)
        modules.invalidate_cache()


def _settings_html(client):
    page = client.get("/system/settings")
    assert page.status_code == 200
    return page.get_data(as_text=True)


def _section(html, heading_id, next_heading_id=None):
    start = html.index(f'id="{heading_id}"')
    end = (html.index(f'id="{next_heading_id}"')
           if next_heading_id else len(html))
    return html[start:end]


def test_settings_hub_is_wide_with_ordered_general_drumlin_firn_sections(
        client, app):
    _set_modules(app, tm=True, to=True)
    login(client, ADMIN)

    html = _settings_html(client)

    assert 'class="content wide"' in html
    general = html.index('id="settings-section-general"')
    drumlin = html.index(DRUMLIN_SECTION_ID)
    firn = html.index(FIRN_SECTION_ID)
    assert general < drumlin < firn
    assert "settings-hub-section" in html
    assert '<svg class="card-icon"' in html
    assert "&lt;svg" not in html


def test_settings_hub_groups_general_and_firn_cards(client, app):
    _set_modules(app, tm=True, to=True)
    login(client, ADMIN)

    html = _settings_html(client)
    general = _section(html, "settings-section-general", DRUMLIN_SECTION)
    for label in (
            "Modules", "Server &amp; security", "Database",
            "Backup &amp; restore", "Licence", "Users &amp; access",
            "SSO &amp; authentication", "Credentials &amp; secrets",
            "System health &amp; services"):
        assert label in general

    firn = _section(html, FIRN_SECTION)
    for label in (
            "Workers &amp; Test Framework Runtimes",
            "Orchestrator integrations",
            "Reports, storage &amp; retention"):
        assert label in firn
    assert 'href="/system/integrations"' in firn
    assert 'href="/system/infrastructure"' in firn
    assert 'href="/system/reporting"' in firn


def test_drumlin_administration_links_are_proper_settings_hub_cards(
        client, app):
    _set_modules(app, tm=True, to=True)
    login(client, ADMIN)

    html = _settings_html(client)
    drumlin = _section(html, DRUMLIN_SECTION, FIRN_SECTION)
    for label in (
            "Attachment settings", "Storage destinations",
            "Review workflow", "Project option defaults", "Copy settings",
            "Document settings", "Home page widgets", "Watching",
            "Custom fields", "Issue trackers", "Code repositories",
            "Requirement sources", "Text templates", "REST API settings",
            "Extensions"):
        assert label in drumlin

    assert drumlin.count('class="card link-card hub"') >= 15
    assert ADMIN_LINKS_CLASS not in drumlin
    assert f'<ul class="{ADMIN_LINKS_CLASS}">' not in drumlin
    for path in (
            "/tm/settings/attachments", "/tm/settings/storage",
            "/tm/settings/review", "/tm/settings/project-options",
            "/tm/settings/copy", "/tm/settings/documents",
            "/tm/settings/home-page", "/tm/settings/watching",
            "/tm/settings/custom-fields", "/tm/settings/issue-trackers",
            "/tm/settings/repositories", "/tm/settings/requirement-sources",
            "/tm/settings/templates", "/tm/settings/api",
            "/tm/settings/extensions"):
        assert f'href="{path}"' in drumlin


def test_module_off_states_hide_only_the_matching_settings_section(
        client, app):
    _set_modules(app, tm=False, to=True)
    login(client, ADMIN)

    html = _settings_html(client)
    assert DRUMLIN_SECTION_ID not in html
    assert "/tm/settings/" not in html
    assert FIRN_SECTION_ID in html

    _set_modules(app, tm=True, to=False)
    html = _settings_html(client)
    assert DRUMLIN_SECTION_ID in html
    assert FIRN_SECTION_ID not in html
    assert "Workers &amp; Test Framework Runtimes" not in html
    assert "Orchestrator integrations" not in html
    assert "Reports, storage &amp; retention" not in html


def test_drumlin_home_no_longer_duplicates_administration_link_list(
        client, app):
    _set_modules(app, tm=True, to=True)
    login(client, ADMIN)

    html = client.get("/tm/home").get_data(as_text=True)

    assert "Drumlin administration" not in html
    assert ADMIN_LINKS_CLASS not in html


def test_settings_hub_remains_admin_only(client, app):
    _set_modules(app, tm=True, to=True)
    login(client, "tester")

    assert client.get("/system/settings").status_code == 403
