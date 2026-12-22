"""D20 regression contracts for Drumlin administration form layouts."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.ers_models import TMRequirementSourceConnection
from testorchestrator.tm.models import TMCustomField
from testorchestrator.tm.repo_models import TMRepositoryConnection
from testorchestrator.tm.template_models import TMTextTemplate
from tests.conftest import login


ADMIN = "admin"
REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_ROOT = REPOSITORY_ROOT / "testorchestrator/tm/templates/tm"
STYLESHEET = REPOSITORY_ROOT / "testorchestrator/static/css/app.css"

# T59 sweep inventory: the fifteen Arktos Drumlin administration
# destinations linked from the system settings hub. Row-action-only forms
# inside these pages (test/toggle/delete/enable) may remain compact inline
# forms; every create/edit/configuration form must use the sectioned grid.
# Self-service token, project object-management and binding forms are not
# suite-administration destinations and are deliberately outside this inventory.
ADMIN_SETTINGS_TEMPLATES = {
    "attachment_settings.html": "/tm/settings/attachments",
    "storage_settings.html": "/tm/settings/storage",
    "review_settings.html": "/tm/settings/review",
    "project_option_settings.html": "/tm/settings/project-options",
    "copy_settings.html": "/tm/settings/copy",
    "document_settings.html": "/tm/settings/documents",
    "home_settings.html": "/tm/settings/home-page",
    "watch_settings.html": "/tm/settings/watching",
    "cf_admin.html": "/tm/settings/custom-fields",
    "issue_tracker_settings.html": "/tm/settings/issue-trackers",
    "repository_settings.html": "/tm/settings/repositories",
    "requirement_source_settings.html": "/tm/settings/requirement-sources",
    "text_templates.html": "/tm/settings/templates",
    "api_settings.html": "/tm/settings/api",
    "extensions.html": "/tm/settings/extensions",
}

LEGACY_FLOATING_GRIDS = ("form-grid", "field-grid")


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _template_text(name):
    return (TEMPLATE_ROOT / name).read_text(encoding="utf-8")


def _post_form_bodies(html):
    return [match.group("body") for match in re.finditer(
        r'<form method="post"(?P<attrs>[^>]*)>(?P<body>.*?)</form>',
        html, re.DOTALL)]


def _sectioned_post_forms(html):
    forms = []
    for match in re.finditer(
            r'<form method="post" class="(?P<classes>[^"]+)">'
            r'(?P<body>.*?)</form>', html, re.DOTALL):
        if "sectioned-form" in match.group("classes").split():
            forms.append(match.group("body"))
    return forms


def test_admin_settings_template_inventory_is_full_width_and_sectioned():
    css = STYLESHEET.read_text(encoding="utf-8")
    assert ".content.wide { max-width: 96rem; }" in css
    assert ".sectioned-form.form-layout-wide { max-width: none; }" in css
    assert ".content-wide{max-width:none}" in css
    assert len(ADMIN_SETTINGS_TEMPLATES) == 15
    for template_name in ADMIN_SETTINGS_TEMPLATES:
        text = _template_text(template_name)
        assert "{% block content_class %}content-wide{% endblock %}" in text, (
            f"{template_name} does not opt into the full-width settings layout")
        assert "form-layout-wide" in text, (
            f"{template_name} does not use the wide administration form grid")
        for legacy_class in LEGACY_FLOATING_GRIDS:
            assert legacy_class not in text, (
                f"{template_name} still uses accidental {legacy_class}")


def test_every_admin_settings_page_renders_full_width_without_legacy_grids(
        client):
    login(client, ADMIN)
    for template_name, path in ADMIN_SETTINGS_TEMPLATES.items():
        page = client.get(path)
        assert page.status_code == 200, (
            f"{template_name} route returned {page.status_code}")
        html = page.get_data(as_text=True)
        assert 'class="content content-wide"' in html, (
            f"{template_name} rendered narrow content")
        for legacy_class in LEGACY_FLOATING_GRIDS:
            assert legacy_class not in html, (
                f"{template_name} rendered legacy {legacy_class}")


def test_storage_destination_forms_use_grouped_wide_sectioned_layout(
        client):
    login(client, ADMIN)
    html = client.get("/tm/settings/storage").get_data(as_text=True)

    forms = _sectioned_post_forms(html)
    assert len(forms) == 2
    destination_form = next(
        form for form in forms if 'name="action" value="destinations"' in form)
    migration_form = next(
        form for form in forms
        if 'name="action" value="start_migration"' in form)

    assert destination_form.index("Destination selection") < destination_form.index(
        'id="attachment_destination"')
    assert destination_form.index('id="attachment_destination"') < destination_form.index(
        'id="document_destination"')
    assert destination_form.index('id="document_destination"') < destination_form.index(
        'id="baseline_destination"')
    assert "form-section-grid" in destination_form
    assert destination_form.rindex('class="form-actions"') > destination_form.index(
        'id="baseline_destination"')

    assert migration_form.index("Migration scope") < migration_form.index(
        'name="include_attachments"')
    assert migration_form.index('id="target_destination"') < migration_form.index(
        'name="include_attachments"')
    assert migration_form.index('name="include_baselines"') < migration_form.index(
        'name="remove_after_verification"')
    assert "checkbox-grid" in migration_form


def test_copy_document_home_and_api_settings_use_full_width_control_groups(
        client):
    login(client, ADMIN)

    copy_html = client.get("/tm/settings/copy").get_data(as_text=True)
    copy_form = _sectioned_post_forms(copy_html)[0]
    assert copy_form.index("Operation size and execution mode") < copy_form.index(
        'id="background_threshold"')
    assert copy_form.index("Copy defaults") < copy_form.index(
        'id="default_name_conflict"')
    assert copy_form.index('id="default_name_conflict"') < copy_form.index(
        'id="default_reset_status"')
    assert "form-section-grid" in copy_form
    assert 'class="form-actions"' in copy_form
    assert "rename with suffix “(copy)”" in copy_form
    assert "reset copied cases and requirements to Draft" in copy_form

    document_html = client.get("/tm/settings/documents").get_data(as_text=True)
    document_form = _sectioned_post_forms(document_html)[0]
    assert document_form.index("Branding and confidentiality") < document_form.index(
        'id="company_name"')
    assert document_form.index("Generation and retention") < document_form.index(
        'id="background_threshold"')
    assert "checkbox-field" in document_form

    home_html = client.get("/tm/settings/home-page").get_data(as_text=True)
    home_form = _sectioned_post_forms(home_html)[0]
    assert home_form.count("checkbox-field") == 2
    assert "Tester metrics with open assignments" in home_form
    assert "Plan progress metrics" in home_form

    api_html = client.get("/tm/settings/api").get_data(as_text=True)
    api_form = _sectioned_post_forms(api_html)[0]
    assert api_form.index('name="enabled"') < api_form.index(
        'id="token_default_expiry_days"')
    assert api_form.index('id="token_default_expiry_days"') < api_form.index(
        'id="rate_limit_per_minute"')


def test_repeated_edit_forms_render_as_full_width_sectioned_rows(client, app):
    with app.app_context():
        db.session.add_all((
            TMCustomField(name="severity", label="Severity", type="text",
                          applies_to="case"),
            TMRepositoryConnection(
                name="UI repo", repository_type="github",
                repository_url="https://repo.example/acme/project",
                default_ref="main", created_by=ADMIN),
            TMRequirementSourceConnection(
                name="UI requirements", source_type="generic_rest",
                base_url="https://requirements.example",
                field_mapping_json="{}", created_by=ADMIN),
            TMTextTemplate(name="UI summary", target_field="case_summary",
                           content="Template **content**", scope="global",
                           scope_owner_key="global", created_by=ADMIN,
                           updated_by=ADMIN),
        ))
        db.session.commit()
    login(client, ADMIN)

    expectations = (
        ("/tm/settings/custom-fields", "edit-", "Definition", 8),
        ("/tm/settings/repositories", "edit-", "Reuse and access", 9),
        ("/tm/settings/requirement-sources", "edit-", "Generic REST mapping", 7),
        ("/tm/settings/templates", "edit-template-", "Content", 5),
    )
    for path, prefix, section, colspan in expectations:
        html = client.get(path).get_data(as_text=True)
        assert f'<tr><td colspan="{colspan}">' in html
        assert f'id="{prefix}' in html
        assert section in html
        assert "sectioned-form form-layout-wide" in html


def test_connection_template_sources_define_sectioned_create_and_edit_forms():
    for template_name, sections in {
        "repository_settings.html": ("Identity", "Repository", "Reuse and access",
                                      "Security and state"),
        "requirement_source_settings.html": ("Identity", "Credentials",
                                             "Generic REST mapping",
                                             "Security and state"),
        "text_templates.html": ("Template",),
        "cf_admin.html": ("Definition", "Validation", "Visibility"),
    }.items():
        text = _template_text(template_name)
        assert 'class="sectioned-form' in text
        for section in sections:
            assert section in text
        grid_count = (text.count("form-section-grid")
                      + text.count("checkbox-grid"))
        assert grid_count >= len(sections)
