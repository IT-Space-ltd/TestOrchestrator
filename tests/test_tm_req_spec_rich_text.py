"""Requirement-specification rich text and authoring-form regression tests."""

import io
import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.baseline_svc import compare_specification_snapshots
from testorchestrator.tm.document_builders import (
    build_requirement_specification_content)
from testorchestrator.tm.ers_models import (
    SOURCE_GENERIC_REST, TMRequirementSourceBinding,
    TMRequirementSourceConnection)
from testorchestrator.tm.models import (
    TMProject, TMRequirement, TMRequirementSpecification,
    TMRequirementSpecificationStatus, TMRequirementSpecificationType,
    TMRequirementStatus, TMRequirementVersion)
from testorchestrator.tm.rich_text import render_markdown
from testorchestrator.tm.version_compare import compare_requirement_versions
from testorchestrator.tm.xml_export import export_exchange_xml
from testorchestrator.tm.xml_import import (execute_xml_import,
                                            parse_uploaded_exchange)
from testorchestrator.tm.xml_format import XML_SCHEMA
from tests.conftest import login

PNG_BYTES = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
             b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89")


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
        row = TMProject(code="RSR", name="Req spec rich", owner="admin",
                        created_by="admin")
        db.session.add(row)
        db.session.commit()
        pid = row.id
    login(client, "admin")
    return pid


def _create_spec(client, project_id, title="Product requirements", scope="",
                 acceptance=""):
    response = client.post(
        f"/tm/projects/{project_id}/requirements/specifications/new",
        data={"title": title, "scope": scope,
              "acceptance_criteria": acceptance,
              "type": "functional", "status": "draft"},
        follow_redirects=True)
    assert response.status_code == 200
    match = re.search(r"/requirements/specifications/([^/]+)$",
                      response.request.path)
    assert match, response.request.path
    return match.group(1)


def test_requirement_authoring_forms_use_sectioned_rich_editor_markup(
        client, project):
    spec_page = client.get(
        f"/tm/projects/{project}/requirements/specifications/new")
    assert spec_page.status_code == 200
    html = spec_page.get_data(as_text=True)
    assert 'class="sectioned-form form-layout-wide"' in html
    assert html.count("form-section-card") >= 2
    assert 'id="scope" name="scope" rows="10" data-markdown-editor' in html
    assert ('id="acceptance_criteria" name="acceptance_criteria" rows="10" '
            'data-markdown-editor') in html
    assert "vendor/tm-tiptap.js" in html
    assert "form-grid form-wide" not in html
    # The server-rendered fallback is an ordinary visible textarea; only the
    # client editor hides it after successfully initializing.
    assert 'id="acceptance_criteria"' in html
    assert 'id="acceptance_criteria" hidden' not in html

    requirement_page = client.get(f"/tm/projects/{project}/requirements/new")
    assert requirement_page.status_code == 200
    html = requirement_page.get_data(as_text=True)
    assert 'class="sectioned-form form-layout-wide"' in html
    assert html.count("form-section-card") >= 3
    assert 'id="description" name="description" rows="12" data-markdown-editor' in html
    assert 'data-template-target="requirement_description"' in html
    assert "vendor/tm-tiptap.js" in html
    assert "form-grid form-wide" not in html


def test_external_source_binding_forms_use_sectioned_layout(
        client, app, project):
    spec_id = _create_spec(client, project)
    with app.app_context():
        connection = TMRequirementSourceConnection(
            name="Requirements service", source_type=SOURCE_GENERIC_REST,
            base_url="https://ers.example", created_by="admin")
        db.session.add(connection)
        db.session.flush()
        db.session.add(TMRequirementSourceBinding(
            project_id=project, specification_id=spec_id,
            connection_id=connection.id, source_query="requirements",
            created_by="admin"))
        db.session.commit()

    response = client.get(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}/sources")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert html.count("sectioned-form form-layout-wide") == 2
    assert "form-section-card" in html
    assert "form-grid" not in html


def test_markdown_tables_render_safely_with_formatting_and_escaped_pipes(app):
    source = (
        "| Name | Expected |\n"
        "| --- | --- |\n"
        "| **Login** | `200` response |\n"
        "| a \\| b | ~~obsolete~~ |\n"
        "<script>alert(1)</script>")
    with app.app_context():
        html = str(render_markdown(source))
    assert '<table class="rich-text-table">' in html
    assert "<th>Name</th><th>Expected</th>" in html
    assert "<td><strong>Login</strong></td><td><code>200</code> response</td>" in html
    assert "<td>a | b</td><td><del>obsolete</del></td>" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>" not in html

    entity_html = str(render_markdown("fish &amp; chips &lt;safe&gt;"))
    assert "fish &amp; chips &lt;safe&gt;" in entity_html
    assert "&amp;amp;" not in entity_html
    assert "&amp;lt;" not in entity_html


def test_specification_attachment_image_round_trips_in_rendered_rich_text(
        client, app, project):
    spec_id = _create_spec(client, project)
    upload = client.post(
        f"/tm/projects/{project}/attachments/requirement_specification/{spec_id}/upload",
        data={"file": (io.BytesIO(PNG_BYTES), "screen.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        attachment = TMAttachment.query.filter_by(
            object_type="requirement_specification", object_id=spec_id).one()
        assert attachment.is_image
        reference = f"![screen](attachment:{attachment.id})"

    edit = client.post(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}/edit",
        data={"title": "Product requirements", "scope": reference,
              "acceptance_criteria": "| Criterion | Result |\n| --- | --- |\n| audit | passes |",
              "type": "functional", "status": "draft"},
        follow_redirects=True)
    assert edit.status_code == 200
    page = client.get(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}")
    html = page.get_data(as_text=True)
    assert '<img class="rich-text-image"' in html
    assert f"/attachments/{attachment.id}/thumbnail" in html
    assert '<table class="rich-text-table">' in html
    assert "<h2>Acceptance criteria</h2>" in html

    with app.app_context(), app.test_request_context():
        wrong_context = str(render_markdown(
            reference, "requirement", spec_id))
        correct_context = str(render_markdown(
            reference, "requirement_specification", spec_id))
    assert "<img" not in wrong_context
    assert "<img" in correct_context


def test_acceptance_criteria_persists_across_edits_and_document_content(
        client, app, project):
    spec_id = _create_spec(
        client, project, acceptance="**Given** access\n\n- audit passes")
    with app.app_context():
        spec = db.session.get(TMRequirementSpecification, spec_id)
        assert spec.acceptance_criteria == "**Given** access\n\n- audit passes"

    client.post(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}/edit",
        data={"title": "Product requirements", "scope": "scope v2",
              "acceptance_criteria": "| Gate | Required |\n| --- | --- |\n| audit | yes |",
              "type": "functional", "status": "valid"},
        follow_redirects=True)
    with app.app_context():
        spec = db.session.get(TMRequirementSpecification, spec_id)
        assert "audit | yes" in spec.acceptance_criteria
        assert spec.status == TMRequirementSpecificationStatus.VALID
        content = build_requirement_specification_content(
            db.session.get(TMProject, project), spec)
        acceptance_sections = [
            section for section in content["sections"]
            if section["heading"] == "Acceptance criteria"]
        assert len(acceptance_sections) == 1
        assert acceptance_sections[0]["object_type"] == "requirement_specification"
        assert acceptance_sections[0]["object_id"] == spec.id
        assert acceptance_sections[0]["paragraphs"] == [spec.acceptance_criteria]
    tree_page = client.get(
        f"/tm/projects/{project}/requirements?spec={spec_id}")
    tree_html = tree_page.get_data(as_text=True)
    assert tree_page.status_code == 200
    assert "<h3>Acceptance criteria</h3>" in tree_html
    assert "<td>audit</td><td>yes</td>" in tree_html


def _requirement_with_versions(app, project_id, spec_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        requirement = TMRequirement(
            project_id=project_id, specification_id=spec_id,
            type="functional", status=TMRequirementStatus.VALID,
            priority="high", current_version=2, created_by="admin")
        requirement.identifier = project.next_identifier("REQ")
        db.session.add(requirement)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=requirement.id, version=1,
            title="Original", description="old", author="admin",
            change_note="created"))
        db.session.add(TMRequirementVersion(
            requirement_id=requirement.id, version=2,
            title="Current", description="new", author="admin",
            change_note="reviewed"))
        db.session.commit()
        return requirement.id


def test_baseline_comparison_includes_acceptance_criteria():
    base = {"key": "spec-1", "title": "Product requirements", "scope": "",
            "acceptance_criteria": "old", "type": "functional",
            "status": "valid", "order": 0}
    changed = dict(base, acceptance_criteria="new")
    comparison = compare_specification_snapshots(
        {"requirement_specifications": [base]},
        {"requirement_specifications": [changed]})
    row = next(item for item in comparison["rows"]
               if item["field"] == "acceptance_criteria")
    assert row["action"] == "changed"
    assert row["left"] == "old"
    assert row["right"] == "new"


def test_requirement_version_comparison_exposes_current_specification_acceptance_criteria(
        client, app, project):
    spec_id = _create_spec(client, project, acceptance="acceptance **criteria**")
    requirement_id = _requirement_with_versions(app, project, spec_id)
    with app.app_context():
        requirement = db.session.get(TMRequirement, requirement_id)
        comparison = compare_requirement_versions(
            db.session.get(TMProject, project), requirement,
            requirement.version_row(1), requirement.version_row(2))
        row = next(item for item in comparison["fields"]
                   if item["key"] == "specification_acceptance_criteria")
        assert row["label"] == "Specification acceptance criteria (current)"
        assert row["left_text"] == "acceptance **criteria**"
        assert row["right_text"] == "acceptance **criteria**"
        assert row["state"] == "unchanged"


def _target_project(app):
    with app.app_context():
        row = TMProject(code="RDT", name="Rich XML target", owner="admin",
                        created_by="admin")
        db.session.add(row)
        db.session.commit()
        return row.id


def test_xml_exchange_preserves_acceptance_criteria(client, app, project):
    spec_id = _create_spec(
        client, project, scope="portable scope",
        acceptance="| Gate | Required |\n| --- | --- |\n| audit | yes |")
    _requirement_with_versions(app, project, spec_id)
    with app.app_context():
        source = db.session.get(TMProject, project)
        payload, media_type, extension = export_exchange_xml(
            source, attachment_mode="none")
        assert media_type == "application/xml"
        assert extension == "xml"
        assert b"<acceptance-criteria>" in payload
        published_schema = (
            Path(__file__).parents[1] / "docs" / "tm" /
            "tm-xml-exchange-v1.xsd").read_text(encoding="utf-8")
        assert published_schema == XML_SCHEMA
        assert 'name="acceptance-criteria"' in published_schema
        target = db.session.get(TMProject, _target_project(app))
        _uploaded, root, _xml = parse_uploaded_exchange(payload, "exchange.xml")
        actor = User.query.filter_by(username="admin").one()
        execute_xml_import(target, root, None, actor)
        db.session.flush()
        imported = TMRequirementSpecification.query.filter_by(
            project_id=target.id, title="Product requirements").one()
        assert imported.scope == "portable scope"
        assert "| audit | yes |" in imported.acceptance_criteria


def test_xml_exchange_remaps_specification_attachment_references(
        client, app, project):
    spec_id = _create_spec(client, project)
    upload = client.post(
        f"/tm/projects/{project}/attachments/requirement_specification/{spec_id}/upload",
        data={"file": (io.BytesIO(PNG_BYTES), "screen.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        source_attachment = TMAttachment.query.filter_by(
            object_type="requirement_specification", object_id=spec_id).one()
        reference = f"![screen](attachment:{source_attachment.id})"
    client.post(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}/edit",
        data={"title": "Product requirements", "scope": reference,
              "acceptance_criteria": "Accepted when this evidence is present:\n\n"
              + reference,
              "type": "functional", "status": "draft"},
        follow_redirects=True)

    with app.app_context():
        source = db.session.get(TMProject, project)
        payload, media_type, _extension = export_exchange_xml(
            source, attachment_mode="embedded")
        assert media_type == "application/xml"
        target = db.session.get(TMProject, _target_project(app))
        _uploaded, root, _xml = parse_uploaded_exchange(payload, "exchange.xml")
        actor = User.query.filter_by(username="admin").one()
        execute_xml_import(target, root, None, actor)
        db.session.flush()

        imported = TMRequirementSpecification.query.filter_by(
            project_id=target.id, title="Product requirements").one()
        imported_attachment = TMAttachment.query.filter_by(
            project_id=target.id, object_type="requirement_specification",
            object_id=imported.id).one()
        assert imported_attachment.id != source_attachment.id
        assert f"attachment:{source_attachment.id}" not in imported.scope
        assert f"attachment:{imported_attachment.id}" in imported.scope
        assert f"attachment:{imported_attachment.id}" in \
            imported.acceptance_criteria


def _req_copy_options(**overrides):
    values = {
        "target_project_id": "", "target_specification_id": "",
        "target_group_id": "", "copy_covering_cases": "0",
        "covering_target_suite_id": "", "keep_origin": "1",
        "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "enable_custom_fields": "0", "already_copied": "reuse",
        "name_conflict": "suffix", "invalid_policy": "atomic",
        "match_links_by_title": "0",
    }
    values.update(overrides)
    return values


def test_requirement_copy_text_filter_searches_acceptance_criteria(
        client, project):
    matching_id = _create_spec(
        client, project, title="Matching specification",
        acceptance="unique acceptance &amp; token")
    other_id = _create_spec(
        client, project, title="Other specification",
        acceptance="ordinary text")
    response = client.get(
        f"/tm/projects/{project}/copy/requirements?filter_text=unique%20acceptance%20%26%20token")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Matching specification" in html
    assert f'value="{matching_id}"' in html
    assert f'value="{other_id}"' not in html


def test_requirement_specification_copy_carries_acceptance_criteria(
        client, app, project):
    spec_id = _create_spec(client, project, acceptance="copied acceptance")
    upload = client.post(
        f"/tm/projects/{project}/attachments/requirement_specification/{spec_id}/upload",
        data={"file": (io.BytesIO(PNG_BYTES), "screen.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        source_attachment = TMAttachment.query.filter_by(
            object_type="requirement_specification", object_id=spec_id).one()
        reference = f"![screen](attachment:{source_attachment.id})"
    client.post(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}/edit",
        data={"title": "Product requirements", "scope": "",
              "acceptance_criteria": "copied acceptance\n\n" + reference,
              "type": "functional", "status": "draft"},
        follow_redirects=True)
    _requirement_with_versions(app, project, spec_id)
    with app.app_context():
        target_id = _target_project(app)
    options = _req_copy_options(target_project_id=target_id)
    payload = dict(options)
    payload["specification_ids"] = [spec_id]
    payload["step"] = "preview"
    preview = client.post(f"/tm/projects/{project}/copy/requirements",
                          data=payload)
    assert preview.status_code == 200, preview.get_data(as_text=True)
    payload["step"] = "confirm"
    response = client.post(f"/tm/projects/{project}/copy/requirements",
                           data=payload)
    assert response.status_code == 302, response.get_data(as_text=True)
    with app.app_context():
        copied = TMRequirementSpecification.query.filter_by(
            project_id=target_id).one()
        copied_attachment = TMAttachment.query.filter_by(
            project_id=target_id, object_type="requirement_specification",
            object_id=copied.id).one()
        assert copied_attachment.id != source_attachment.id
        assert "copied acceptance" in copied.acceptance_criteria
        assert f"attachment:{source_attachment.id}" not in \
            copied.acceptance_criteria
        assert f"attachment:{copied_attachment.id}" in \
            copied.acceptance_criteria
