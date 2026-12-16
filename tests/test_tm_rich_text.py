"""Delta 1 — D15: Markdown rich text with live server-rendered preview."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.models import (
    TMBuild, TMPlan, TMProject, TMRequirement, TMRequirementSpecification,
    TMRequirementVersion, TMSuite, TMTestCase, TMTestCaseVersion)
from tests.conftest import login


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
        p = TMProject(code="RTE", name="Rich text", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def test_markdown_renderer_safe_subset_and_link_policy():
    from testorchestrator.tm.rich_text import render_markdown

    html = str(render_markdown(
        "# Heading\n\n"
        "**bold** *italic* ~~gone~~ `code`\n\n"
        "- one\n- two\n\n"
        "[good](https://example.test/path?q=1) "
        "[bad](javascript:alert(1))\n\n"
        "<script>alert(1)</script>"
    ))
    assert "<h1>Heading</h1>" in html
    assert "<strong>bold</strong>" in html
    assert "<em>italic</em>" in html
    assert "<del>gone</del>" in html
    assert "<code>code</code>" in html
    assert "<li>one</li>" in html
    assert "<li>two</li>" in html
    assert 'href="https://example.test/path?q=1"' in html
    assert 'href="javascript:' not in html
    assert "<script" not in html.lower()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_preview_endpoint_uses_same_server_side_sanitized_rendering(client, project):
    source = "**preview** <script>alert(1)</script> [bad](javascript:alert(1))"
    r = client.post("/tm/rich-text-preview", data={"text": source})
    assert r.status_code == 200
    html = r.get_json()["html"]
    assert "<strong>preview</strong>" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script" not in html.lower()
    assert 'href="javascript:' not in html


def test_case_form_marks_rich_text_areas_and_detail_renders_markdown(client, app, project):
    r = client.get(f"/tm/projects/{project}/cases/new")
    form = r.get_data(as_text=True)
    assert 'id="summary"' in form
    assert "data-markdown-editor" in form
    assert 'id="preconditions"' in form
    assert 'id="postconditions"' in form

    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Markdown case",
        "summary": "**objective** <script>alert(1)</script>",
        "preconditions": "*setup* complete",
        "postconditions": "`cleanup` database",
        "execution_type": "manual",
        "step_action": ["**open** checkout"],
        "step_expected": ["checkout *opens*"],
    }, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        cid = case.id
    body = client.get(f"/tm/projects/{project}/cases/{cid}").get_data(as_text=True)
    assert "<strong>objective</strong>" in body
    assert "<em>setup</em> complete" in body
    assert "<code>cleanup</code> database" in body
    assert "<strong>open</strong> checkout" in body
    assert "checkout <em>opens</em>" in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "<script>alert(1)</script>" not in body


def _execution_scenario(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Executable markdown case",
        "preconditions": "*pre* condition",
        "postconditions": "**post** condition",
        "execution_type": "manual",
        "step_action": ["**open** checkout"],
        "step_expected": ["checkout *opens*"],
    }, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "Rich plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/state",
                data={"action": "activate"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def test_execution_screen_and_print_use_same_rich_text_rendering(client, app, project):
    ids = _execution_scenario(client, app, project)
    execute = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}/execute?build={ids['build']}"
    ).get_data(as_text=True)
    assert "<em>pre</em> condition" in execute
    assert "<strong>post</strong> condition" in execute
    assert "<strong>open</strong> checkout" in execute

    printable = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}/execute/{ids['case']}/last-result"
        f"?build={ids['build']}&format=html"
    ).get_data(as_text=True)
    assert "<em>pre</em> condition" in printable
    assert "<strong>post</strong> condition" in printable
    assert "<strong>open</strong> checkout" in printable
    assert "checkout <em>opens</em>" in printable


def test_descriptions_render_in_project_specification_plan_and_requirements(client, app, project):
    with app.app_context():
        proj = db.session.get(TMProject, project)
        proj.description = "**project** description"
        suite = TMSuite(project_id=project, name="Rich suite",
                        description="*suite* description",
                        details="**suite details**", order=1)
        spec = TMRequirementSpecification(
            project_id=project, title="Req spec", scope="**scoped** text",
            created_by="admin")
        db.session.add_all([suite, spec])
        db.session.flush()
        req = TMRequirement(project_id=project, specification_id=spec.id,
                            identifier="RTE-REQ-0001", created_by="admin")
        db.session.add(req)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req.id, version=1, title="Requirement",
            description="`requirement` description", author="admin"))
        plan = TMPlan(project_id=project, identifier="RTE-PLAN-0001",
                      name="Rich plan", description="**plan** description",
                      created_by="admin")
        db.session.add(plan)
        db.session.commit()
        suite_id, spec_id, req_id, plan_id = suite.id, spec.id, req.id, plan.id

    assert "<strong>project</strong> description" in client.get(
        f"/tm/projects/{project}").get_data(as_text=True)
    spec_tree = client.get(f"/tm/projects/{project}/spec").get_data(as_text=True)
    assert "<em>suite</em> description" in spec_tree
    assert "<strong>suite details</strong>" in spec_tree
    assert "<strong>plan</strong> description" in client.get(
        f"/tm/projects/{project}/plans/{plan_id}").get_data(as_text=True)
    assert "<code>requirement</code> description" in client.get(
        f"/tm/projects/{project}/requirements/{req_id}").get_data(as_text=True)
    document = client.get(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}/document"
    ).get_data(as_text=True)
    assert "<strong>scoped</strong> text" in document
    assert "<code>requirement</code> description" in document


def test_inline_images_are_limited_to_same_object_attachments(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Image case", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        other = TMTestCase(project_id=project, identifier="RTE-TC-9999",
                           created_by="admin")
        db.session.add(other)
        db.session.flush()
        own = TMAttachment(
            project_id=project, object_type="case", object_id=case.id,
            filename="own.png", content_type="image/png", size_bytes=4,
            checksum_sha256="0" * 64, storage_path="own-test-image",
            uploaded_by="admin")
        foreign = TMAttachment(
            project_id=project, object_type="case", object_id=other.id,
            filename="foreign.png", content_type="image/png", size_bytes=4,
            checksum_sha256="1" * 64, storage_path="foreign-test-image",
            uploaded_by="admin")
        db.session.add_all([own, foreign])
        db.session.commit()
        case_id, own_id, foreign_id = case.id, own.id, foreign.id

    r = client.post("/tm/rich-text-preview", data={
        "text": (f"![own](attachment:{own_id})\n\n"
                 f"![foreign](attachment:{foreign_id})\n\n"
                 "![external](https://example.test/x.png)"),
        "object_type": "case", "object_id": case_id})
    assert r.status_code == 200
    html = r.get_json()["html"]
    assert html.count('class="rich-text-image"') == 1
    assert f"/tm/projects/{project}/attachments/{own_id}/thumbnail" in html
    assert foreign_id not in html
    assert "<img" in html
    assert "external" in html


def test_storage_and_rendering_strip_control_characters(app, project):
    with app.app_context():
        version = TMTestCaseVersion(
            case_id="no-case-needed-for-validator", version=1,
            title="control", summary="alpha\x00\x07beta\r\nnext",
            author="admin")
        assert version.summary == "alphabeta\nnext"
    from testorchestrator.tm.rich_text import render_markdown
    html = str(render_markdown("alpha\x00beta"))
    assert "alphabeta" in html
    assert "\x00" not in html
