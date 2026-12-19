"""D20 regression contracts for issue-tracker connection form layouts."""

import json
import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.issue_models import (TRACKER_REST,
                                              TMIssueTrackerConnection)
from testorchestrator.tm.models import TMProject
from tests.conftest import login


SECTIONED_FORM = "sectioned-form"
FORM_GRID = "form-grid"
FIELD_MAPPING = "Field mapping"
FORM_SPAN_2 = "form-span-2"
FORM_ACTIONS_CLASS = 'class="form-actions"'
ADMIN_USER = "admin"
CLASSES_GROUP = "classes"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


@pytest.fixture
def issue_form_scenario(client, app):
    with app.app_context():
        project = TMProject(code="ITUI", name="Issue tracker form UI",
                            owner=ADMIN_USER, created_by=ADMIN_USER)
        connection = TMIssueTrackerConnection(
            name="REST tracker", tracker_type=TRACKER_REST,
            base_url="https://tracker.example",
            credential_ref="",
            issue_url_template="/browse/{issue_id}",
            lookup_url_template="/rest/api/2/issue/{issue_id}",
            create_url_template="/rest/api/2/issue",
            field_mapping_json='{"create": {"summary": "{summary}"}}',
            tls_verify=True, allow_private_network=False,
            created_by=ADMIN_USER)
        db.session.add_all((project, connection))
        db.session.flush()
        project.issue_tracker_connection_id = connection.id
        db.session.commit()
        ids = {"project": project.id, "connection": connection.id}
    login(client, ADMIN_USER)
    return ids


def _post_forms(page_html):
    forms = []
    for match in re.finditer(
            r'<form method="post" class="(?P<classes>[^"]+)">(?P<body>.*?)</form>',
            page_html, re.DOTALL):
        forms.append((match.group(CLASSES_GROUP).split(), match.group("body")))
    return forms


def _connection_form(page_html, action):
    token = f'name="action" value="{action}"'
    for classes, body in _post_forms(page_html):
        if token in body:
            return classes, body
    raise AssertionError(f"{action} connection form missing")


def _sections(form_html):
    sections = {}
    order = []
    for match in re.finditer(
            r'<section\b(?P<attrs>[^>]*)>(?P<body>.*?)</section>',
            form_html, re.DOTALL):
        heading = re.search(r'<h2[^>]*>(?P<label>[^<]+)</h2>',
                            match.group("body"))
        assert heading, "form section is missing its visible heading"
        label = heading.group("label").strip()
        sections[label] = match.group("body")
        order.append(label)
    return order, sections


def _assert_connection_form_layout(classes, form_html, prefix, submit_label):
    assert SECTIONED_FORM in classes
    assert FORM_GRID not in classes

    order, sections = _sections(form_html)
    assert order == ["Identity", "Credentials", "URL patterns",
                     FIELD_MAPPING]

    identity = sections["Identity"]
    assert identity.index(f'id="{prefix}-name"') < identity.index(
        f'id="{prefix}-type"')
    assert identity.index(f'id="{prefix}-type"') < identity.index(
        f'id="{prefix}-base"')
    assert f'for="{prefix}-name"' in identity
    assert f'for="{prefix}-type"' in identity
    assert f'for="{prefix}-base"' in identity

    credentials = sections["Credentials"]
    assert f'id="{prefix}-credential"' in credentials
    assert f'id="{prefix}-tls-verify"' in credentials
    assert f'id="{prefix}-allow-private-network"' in credentials
    assert "secret values are never shown" not in credentials
    assert "System → Credentials" in credentials

    patterns = sections["URL patterns"]
    assert patterns.index(f'id="{prefix}-issue-url"') < patterns.index(
        f'id="{prefix}-lookup"')
    assert patterns.index(f'id="{prefix}-lookup"') < patterns.index(
        f'id="{prefix}-create"')

    mapping = sections[FIELD_MAPPING]
    field_wrapper = re.search(
        r'<div class="(?P<classes>[^"]+)">\s*<label '
        f'for="{prefix}-mapping"', mapping, re.DOTALL)
    assert field_wrapper, "field-mapping wrapper missing"
    assert FORM_SPAN_2 in field_wrapper.group(CLASSES_GROUP).split()
    assert mapping.index(f'id="{prefix}-mapping"') < mapping.index(
        f'id="{prefix}-mapping-help"')
    assert "response values are dotted JSON paths" in mapping

    assert form_html.index(FIELD_MAPPING) < form_html.index(
        FORM_ACTIONS_CLASS)
    assert submit_label in form_html


def test_create_and_edit_connection_forms_use_sectioned_design_system_groups(
        client, issue_form_scenario):
    page = client.get("/tm/settings/issue-trackers").get_data(as_text=True)

    create_classes, create_form = _connection_form(page, "create")
    _assert_connection_form_layout(create_classes, create_form, "new",
                                   "Create connection")
    default_mapping = re.search(
        r'<textarea id="new-mapping"[^>]*>(?P<body>.*?)</textarea>',
        create_form, re.DOTALL)
    assert default_mapping, "create mapping template textarea missing"
    assert json.loads(default_mapping.group("body"))["create"]["summary"] == \
        "{summary}"

    update_classes, update_form = _connection_form(page, "update")
    _assert_connection_form_layout(
        update_classes, update_form,
        f"edit-{issue_form_scenario['connection']}", "Save connection")
    assert 'value="REST tracker"' in update_form
    assert 'value="https://tracker.example"' in update_form


def test_project_mapping_form_uses_sectioned_design_system_groups(
        client, issue_form_scenario):
    page = client.get(
        f"/tm/projects/{issue_form_scenario['project']}"
        "/issue-tracker/mapping").get_data(as_text=True)

    forms = _post_forms(page)
    assert len(forms) == 1
    classes, form_html = forms[0]
    assert SECTIONED_FORM in classes
    assert FORM_GRID not in classes

    order, sections = _sections(form_html)
    assert order == ["Connection", "Remote mapping", FIELD_MAPPING]

    assert 'id="connection_id"' in sections["Connection"]
    remote = sections["Remote mapping"]
    assert remote.index('id="tracker_project"') < remote.index(
        'id="issue_type"')
    assert "Meaning depends on the vendor" in remote

    mapping = sections[FIELD_MAPPING]
    field_wrapper = re.search(
        r'<div class="(?P<classes>[^"]+)">\s*<label '
        r'for="field_mapping_json"', mapping, re.DOTALL)
    assert field_wrapper, "mapping field wrapper missing"
    assert FORM_SPAN_2 in field_wrapper.group(CLASSES_GROUP).split()
    assert mapping.index('id="field_mapping_json"') < mapping.index(
        'id="field-mapping-help"')
    assert "Credentials are never accepted here" in mapping

    assert form_html.index(FIELD_MAPPING) < form_html.index(
        FORM_ACTIONS_CLASS)
    assert form_html.index('value="choices"') < form_html.index(
        'value="test"')
    assert form_html.index('value="test"') < form_html.index(
        'value="save"')
