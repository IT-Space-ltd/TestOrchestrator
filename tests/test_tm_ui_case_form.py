"""Test case authoring form layout, rich steps and versioning regressions."""

import io
import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.models import (
    TMBuild, TMPlan, TMProject, TMStep, TMTestCase)
from tests.conftest import login

ADMIN = "admin"
PNG_BYTES = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
             b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89")
EXPECTED_SECTIONS = [
    "Identity and placement",
    "Ownership and automation",
    "Narrative",
    "Steps",
]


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
def project(client, app):
    with app.app_context():
        row = TMProject(code="TCUI", name="Case form UI", owner=ADMIN,
                        created_by=ADMIN)
        db.session.add(row)
        db.session.commit()
        project_id = row.id
    login(client, ADMIN)
    return project_id


def _create_case(client, app, project_id, title="Authored case",
                 steps=(("First action", "First expected"),)):
    payload = {
        "title": title,
        "execution_type": "manual",
        "importance": "medium",
        "step_action": [row[0] for row in steps],
        "step_expected": [row[1] for row in steps],
    }
    response = client.post(f"/tm/projects/{project_id}/cases/new",
                           data=payload, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        version = case.version_row()
        return {
            "case": case.id,
            "version": version.id,
            "steps": [step.id for step in version.steps],
        }


def _lock_version(app, project_id, case_id, version_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        plan = TMPlan(project_id=project_id, name="Locking plan",
                      created_by=ADMIN)
        plan.identifier = project.next_identifier("PLAN")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="locking build",
                        created_by=ADMIN)
        db.session.add(build)
        db.session.flush()
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case_id, build_id=build.id,
            case_version_id=version_id, status=TMResultStatus.PASSED,
            executor=ADMIN))
        db.session.commit()


def test_new_case_form_uses_wide_sectioned_layout_and_side_by_side_steps(
        client, project):
    page = client.get(f"/tm/projects/{project}/cases/new")
    assert page.status_code == 200
    html = page.get_data(as_text=True)

    assert 'class="content content-wide"' in html
    assert "vendor/tm-tiptap.js" in html
    assert 'class="sectioned-form form-layout-wide case-form"' in html
    assert "form-grid" not in html
    for heading in EXPECTED_SECTIONS:
        assert heading in html
    positions = [html.index(heading) for heading in EXPECTED_SECTIONS]
    assert positions == sorted(positions)

    assert 'id="steps-table"' not in html
    assert "data-case-step-list" in html
    assert "data-case-step-template" in html
    assert "case-step-fields" in html
    first_row = re.search(
        r'<li class="case-step-row".*?</li>', html, re.DOTALL)
    assert first_row, "server-rendered initial step row missing"
    row_html = first_row.group(0)
    assert row_html.index('name="step_action"') < row_html.index(
        'name="step_expected"')
    assert "data-markdown-editor" in row_html
    assert html.index("data-case-step-list") < html.index(
        'class="case-step-bulk"')
    assert "<details" in html
    assert 'id="steps_bulk"' in html


def test_case_form_static_assets_implement_editor_behaviour_without_inline_code():
    root = Path(__file__).resolve().parents[1]
    script = (root / "testorchestrator" / "static" / "js" /
              "ui-inline.js").read_text(encoding="utf-8")
    stylesheet = (root / "testorchestrator" / "static" / "css" /
                  "app.css").read_text(encoding="utf-8")
    template = (root / "testorchestrator" / "tm" / "templates" / "tm" /
                "case_form.html").read_text(encoding="utf-8")

    assert "data-case-step-template" in script
    assert "data-step-add" in script
    assert 'data-step-action="move-up"' in template
    assert 'data-step-action="move-down"' in template
    assert 'data-step-action="duplicate"' in template
    assert 'data-step-action="remove"' in template
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in stylesheet
    assert ".case-step-fields" in stylesheet
    assert "<script" not in template
    assert "onClick" not in template


def test_edit_case_form_populates_rich_fields_and_step_attachment_controls(
        client, app, project):
    ids = _create_case(client, app, project)
    page = client.get(f"/tm/projects/{project}/cases/{ids['case']}/edit")
    assert page.status_code == 200
    html = page.get_data(as_text=True)

    assert 'class="sectioned-form form-layout-wide case-form"' in html
    assert "Authored case" in html
    assert "First action" in html
    assert "First expected" in html
    assert f'value="{ids["steps"][0]}"' in html
    assert f"/attachments/step/{ids['steps'][0]}" in html
    assert "Workflow status changes use the controlled transition actions" in html


def test_validation_rerender_preserves_scalar_narrative_and_step_input(
        client, project):
    response = client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "",
        "execution_type": "manual",
        "importance": "high",
        "owner": "case owner",
        "estimated_minutes": "17",
        "not_automatable": "1",
        "summary": "**submitted summary**",
        "preconditions": "*submitted precondition*",
        "postconditions": "`submitted cleanup`",
        "step_action": ["first **action**", "second action"],
        "step_expected": ["first expected", "second *expected*"],
        "steps_bulk": "Bulk action\tBulk expected",
    })
    assert response.status_code == 400
    html = response.get_data(as_text=True)

    assert "The test case could not be saved" in html
    assert 'id="title-error"' in html
    assert 'id="not-automatable-reason-error"' in html
    assert "**submitted summary**" in html
    assert "*submitted precondition*" in html
    assert "`submitted cleanup`" in html
    assert "first **action**" in html
    assert "second *expected*" in html
    assert 'value="case owner"' in html
    assert 'value="17"' in html
    assert html.count('name="step_action"') >= 2
    assert html.count("Bulk action") == 1


def test_create_roundtrip_stores_formatted_steps_and_renders_execution(
        client, app, project):
    response = client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Formatted round trip",
        "execution_type": "manual",
        "importance": "high",
        "summary": "**Objective** with [link](https://example.test)",
        "preconditions": "*Prepared* environment",
        "postconditions": "`Cleanup` data",
        "step_action": ["**Open** checkout", "Pay with `card`"],
        "step_expected": ["Checkout *opens*", "Payment succeeds"],
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        version = case.version_row()
        assert version.steps[0].action == "**Open** checkout"
        assert version.steps[1].expected == "Payment succeeds"
        case_id = case.id

    detail = client.get(f"/tm/projects/{project}/cases/{case_id}") \
        .get_data(as_text=True)
    assert "<strong>Objective</strong>" in detail
    assert 'href="https://example.test"' in detail
    assert "<em>Prepared</em> environment" in detail
    assert "<code>Cleanup</code> data" in detail
    assert "<strong>Open</strong> checkout" in detail
    assert "Checkout <em>opens</em>" in detail
    assert "Pay with <code>card</code>" in detail

    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "Rich execution plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        plan_id = plan.id
    client.post(f"/tm/projects/{project}/plans/{plan_id}/entries/add",
                data={"case_ids": [case_id]}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{plan_id}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{plan_id}/builds/new",
                data={"name": "rich build"}, follow_redirects=True)
    with app.app_context():
        build_id = TMBuild.query.filter_by(plan_id=plan_id).one().id
    execute = client.get(
        f"/tm/projects/{project}/plans/{plan_id}/execute?build={build_id}"
    ).get_data(as_text=True)
    assert "<strong>Open</strong> checkout" in execute
    assert "Checkout <em>opens</em>" in execute
    assert "Pay with <code>card</code>" in execute


def test_bulk_paste_remains_available_and_appends_parsed_rows(
        client, app, project):
    response = client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Bulk paste round trip",
        "execution_type": "manual",
        "importance": "medium",
        "step_action": ["Editor action"],
        "step_expected": ["Editor expected"],
        "steps_bulk": "Bulk **action**\tBulk *expected*\n"
                      "Pipe action | Pipe `expected`",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        steps = case.version_row().steps
        assert [(step.action, step.expected) for step in steps] == [
            ("Editor action", "Editor expected"),
            ("Bulk **action**", "Bulk *expected*"),
            ("Pipe action", "Pipe `expected`"),
        ]


def test_draft_step_reorder_preserves_step_identity_and_attachments_context(
        client, app, project):
    ids = _create_case(client, app, project, steps=(
        ("First action", "First expected"),
        ("Second action", "Second expected"),
    ))
    first_id, second_id = ids["steps"]
    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit", data={
            "title": "Authored case",
            "execution_type": "manual",
            "importance": "medium",
            "step_id": [second_id, first_id],
            "step_action": ["Second action", "First action"],
            "step_expected": ["Second expected", "First expected"],
        }, follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        steps = TMStep.query.order_by(TMStep.order).all()
        assert [step.id for step in steps] == [second_id, first_id]
        assert [step.action for step in steps] == [
            "Second action", "First action"]


def test_browser_step_editor_can_remove_the_last_step(client, app, project):
    ids = _create_case(client, app, project)
    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit", data={
            "title": "Authored case",
            "execution_type": "manual",
            "importance": "medium",
            "steps_editor_present": "1",
        }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.version_row().steps == []


@pytest.mark.parametrize("use_step_ids", [True, False])
def test_locked_version_copy_copies_embedded_step_images_to_new_step(
        client, app, project, use_step_ids):
    ids = _create_case(client, app, project)
    old_step_id = ids["steps"][0]
    upload = client.post(
        f"/tm/projects/{project}/attachments/step/{old_step_id}/upload",
        data={"file": (io.BytesIO(PNG_BYTES), "screen.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        source_attachment = TMAttachment.query.filter_by(
            object_type="step", object_id=old_step_id).one()
        source_attachment_id = source_attachment.id

    image_text = (f"First action with image\n\n"
                  f"![screen](attachment:{source_attachment_id})")
    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit", data={
            "title": "Authored case",
            "execution_type": "manual",
            "importance": "medium",
            "step_id": [old_step_id],
            "step_action": [image_text],
            "step_expected": ["First expected"],
        }, follow_redirects=True)
    assert response.status_code == 200
    _lock_version(app, project, ids["case"], ids["version"])

    copy_payload = {
        "title": "Authored case",
        "summary": "changed after execution",
        "execution_type": "manual",
        "importance": "medium",
        "step_action": [image_text],
        "step_expected": ["First expected"],
        "change_note": "copy with embedded image",
    }
    if use_step_ids:
        copy_payload["step_id"] = [old_step_id]
    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit",
        data=copy_payload, follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.current_version == 2
        new_step = case.version_row().steps[0]
        assert new_step.id != old_step_id
        match = re.search(r"attachment:([A-Za-z0-9]+)", new_step.action)
        assert match, "copied step lost its embedded image reference"
        copied_attachment_id = match.group(1)
        assert copied_attachment_id != source_attachment_id
        copied = db.session.get(TMAttachment, copied_attachment_id)
        assert copied is not None
        assert copied.object_type == "step"
        assert copied.object_id == new_step.id
        original = db.session.get(TMAttachment, source_attachment_id)
        assert original.object_id == old_step_id

    detail = client.get(f"/tm/projects/{project}/cases/{ids['case']}") \
        .get_data(as_text=True)
    assert f"/attachments/{copied_attachment_id}/thumbnail" in detail


def test_locked_copy_inserted_middle_step_does_not_steal_later_step_attachment(
        client, app, project):
    ids = _create_case(client, app, project, steps=(
        ("First action", "First expected"),
        ("Second action", "Second expected"),
    ))
    first_step_id, second_step_id = ids["steps"]
    upload = client.post(
        f"/tm/projects/{project}/attachments/step/{second_step_id}/upload",
        data={"file": (io.BytesIO(PNG_BYTES), "embedded.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        source_attachment = TMAttachment.query.filter_by(
            object_type="step", object_id=second_step_id).one()
        source_attachment_id = source_attachment.id

    image_action = (f"Second action with image\n\n"
                    f"![embedded](attachment:{source_attachment_id})")
    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit", data={
            "title": "Authored case",
            "execution_type": "manual",
            "importance": "medium",
            "step_id": [first_step_id, second_step_id],
            "step_action": ["First action", image_action],
            "step_expected": ["First expected", "Second expected"],
        }, follow_redirects=True)
    assert response.status_code == 200
    _lock_version(app, project, ids["case"], ids["version"])

    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit", data={
            "title": "Authored case",
            "summary": "changed after inserting a step",
            "execution_type": "manual",
            "importance": "medium",
            "step_id": [first_step_id, "", second_step_id],
            "step_action": [
                "First action",
                "Inserted middle action",
                image_action,
            ],
            "step_expected": [
                "First expected",
                "Inserted middle expected",
                "Second expected",
            ],
            "change_note": "insert a middle step",
        }, follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.current_version == 2
        copied_steps = case.version_row().steps
        assert [step.action for step in copied_steps[:2]] == [
            "First action", "Inserted middle action"]
        assert copied_steps[2].action.startswith(
            "Second action with image\n\n![embedded](attachment:")
        copied_reference = re.search(
            r"attachment:([A-Za-z0-9]+)", copied_steps[2].action)
        assert copied_reference, "later step lost its embedded image"
        copied_attachment_id = copied_reference.group(1)
        assert copied_attachment_id != source_attachment_id
        copied = db.session.get(TMAttachment, copied_attachment_id)
        assert copied is not None
        assert copied.object_type == "step"
        assert copied.object_id == copied_steps[2].id
        inserted_attachments = TMAttachment.query.filter_by(
            object_type="step", object_id=copied_steps[1].id).all()
        assert inserted_attachments == []
        original = db.session.get(TMAttachment, source_attachment_id)
        assert original.object_id == second_step_id
