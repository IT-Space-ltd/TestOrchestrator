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


def test_settings_catalog_is_unique_complete_and_routable(app):
    from testorchestrator.settings_catalog import SETTINGS_GROUPS

    assert [group["key"] for group in SETTINGS_GROUPS] == [
        "general", "drumlin", "firn"]
    seen = set()
    navigable = []
    for group in SETTINGS_GROUPS:
        for entry in group["entries"]:
            children = entry.get("children", ())
            for item in (entry, *children):
                assert item["key"] not in seen
                seen.add(item["key"])
                assert item["endpoint"] in app.view_functions
                if item.get("nav", False):
                    navigable.append((group["key"], item["key"]))
    assert navigable == [
        ("general", "modules"),
        ("general", "network"),
        ("general", "database"),
        ("general", "backup"),
        ("general", "validation"),
        ("general", "licence"),
        ("general", "about"),
        ("general", "users"),
        ("general", "sso"),
        ("general", "secrets"),
        ("general", "health"),
        ("general", "audit-settings"),
        ("general", "alarm-settings"),
        ("general", "operational-log-retention"),
        ("drumlin", "attachments"),
        ("drumlin", "storage"),
        ("drumlin", "review"),
        ("drumlin", "project-options"),
        ("drumlin", "copy"),
        ("drumlin", "documents"),
        ("drumlin", "home-page"),
        ("drumlin", "watching"),
        ("drumlin", "custom-fields"),
        ("drumlin", "issue-trackers"),
        ("drumlin", "repositories"),
        ("drumlin", "requirement-sources"),
        ("drumlin", "templates"),
        ("drumlin", "api"),
        ("drumlin", "extensions"),
        ("drumlin", "audit-review"),
        ("firn", "infrastructure"),
        ("firn", "integrations"),
        ("firn", "reporting"),
        ("firn", "reconciliation"),
    ]


def test_settings_hub_contains_complete_grouped_settings_inventory(client, app):
    _set_modules(app, tm=True, to=True)
    login(client, ADMIN)

    html = _settings_html(client)
    general = _section(html, "settings-section-general", DRUMLIN_SECTION)
    drumlin = _section(html, DRUMLIN_SECTION, FIRN_SECTION)
    firn = _section(html, FIRN_SECTION)

    assert "Audit settings" in general
    assert "Alarm settings" in general
    assert 'href="/system/health#system-alarms"' in general
    assert "Operational log retention" in general
    assert 'href="/system/logs/retention"' in general
    assert "Audit review settings" in drumlin
    assert 'href="/tm/settings/audit-review"' in drumlin
    assert "Reconciliation" in firn
    assert 'href="/reconciliation"' in firn


def test_settings_breadcrumb_follows_settings_subflow_paths(app):
    from testorchestrator.settings_catalog import settings_breadcrumb

    with app.test_request_context("/system/users/1/access"):
        trail = settings_breadcrumb(
            "system.user_access", "/system/users/1/access")
    assert trail["group_label"] == "General"
    assert trail["entry_label"] == "Users"

    with app.test_request_context(
            "/tm/settings/storage/migrations/job-1"):
        trail = settings_breadcrumb(
            "tm.storage_migration_detail",
            "/tm/settings/storage/migrations/job-1")
    assert trail["group_label"] == "Arktos Drumlin"
    assert trail["entry_label"] == "Storage destinations"
