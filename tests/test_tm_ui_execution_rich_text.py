"""Execution actual-result Tiptap migration and rich-output regressions."""

import io
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.models import TMBuild, TMPlan, TMProject, TMTestCase
from tests.conftest import login

ADMIN = "admin"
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
def scenario(client, app):
    """A project with one two-step executable case, active plan and build."""
    with app.app_context():
        project = TMProject(code="EXR", name="Execution rich text",
                            owner=ADMIN, created_by=ADMIN)
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, ADMIN)
    client.post(f"/tm/projects/{project_id}/cases/new", data={
        "title": "Checkout payment",
        "execution_type": "manual",
        "importance": "high",
        "step_action": ["open checkout", "pay"],
        "step_expected": ["checkout opens", "payment succeeds"],
    }, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Execution rich plan"}, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        plan = TMPlan.query.filter_by(project_id=project_id).one()
        ids = {"project": project_id, "case": case.id, "plan": plan.id}
    client.post(f"/tm/projects/{project_id}/plans/{plan.id}/entries/add",
                data={"case_ids": [case.id]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{plan.id}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{plan.id}/builds/new",
                data={"name": "rich-build"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=plan.id).one().id
    return ids


def _execute_url(ids):
    return (f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
            f"/execute?build={ids['build']}")


def _record_url(ids):
    return (f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
            f"/execute/{ids['case']}/record")


def test_run_panel_actual_results_use_shared_tiptap_and_image_upload_wiring(
        client, scenario):
    page = client.get(_execute_url(scenario))
    assert page.status_code == 200
    html = page.get_data(as_text=True)

    assert "vendor/tm-tiptap.js" in html
    actual_controls = re.findall(
        r"<textarea[^>]+id=\"step-actual-[^\"]+\"[^>]*>", html)
    assert len(actual_controls) == 2
    for index, control in enumerate(actual_controls):
        assert "data-markdown-editor" in control
        target = re.search(r'data-evidence-file-input="([^"]+)"', control)
        assert target is not None
        file_control = re.search(
            r"<input[^>]+id=\"" + re.escape(target.group(1)) + r"\"[^>]*>",
            html)
        assert file_control is not None
        assert f'name="step_files_{index}"' in file_control.group(0)
    assert "Use the editor image control" in html

    root = Path(__file__).resolve().parents[1]
    script = (root / "testorchestrator" / "static" / "js" /
              "ui-inline.js").read_text(encoding="utf-8")
    assert "data-evidence-file-input" in script
    assert "DataTransfer" in script
    assert '"upload:" + window.encodeURIComponent' in script
    assert "attachMarkdownPreview" not in script
    assert "/tm/rich-text-preview" not in script


def test_actual_result_roundtrip_embeds_new_step_image_and_exports_markdown(
        client, app, scenario):
    image_name = "checkout failure.png"
    formatted_actual = (
        "## Observed failure\n\n"
        "**Checkout** rejected the card; compare the "
        "[gateway log](https://example.test/log).\n\n"
        "- subtotal was correct\n"
        "- payment authorisation was missing\n\n"
        f"![payment screen](upload:{quote(image_name)})"
    )
    response = client.post(_record_url(scenario), data={
        "build_id": scenario["build"],
        "status": "failed",
        "notes": "rich execution",
        "step_status": ["failed", "passed"],
        "step_actual": [formatted_actual, "second **step** passed"],
        "execution_files": [
            (io.BytesIO(b"whole run log\n"), "run.log", "text/plain")],
        "step_files_0": [
            (io.BytesIO(PNG_BYTES), image_name, "image/png"),
            (io.BytesIO(b"request trace\n"), "trace.txt", "text/plain")],
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        execution = TMExecution.query.one()
        step = execution.step_results[0]
        image = TMAttachment.query.filter_by(
            object_type="execution_step", object_id=step.id,
            filename=image_name).one()
        assert f"![payment screen](attachment:{image.id})" in step.actual
        assert "upload:" not in step.actual
        assert execution.step_results[1].actual == "second **step** passed"
        filenames = sorted(row.filename for row in TMAttachment.query.filter_by(
            object_type="execution_step", object_id=step.id))
        assert filenames == [image_name, "trace.txt"]
        image_id = image.id

    history = client.get(_execute_url(scenario)).get_data(as_text=True)
    assert "<h2>Observed failure</h2>" in history
    assert "<strong>Checkout</strong>" in history
    assert 'href="https://example.test/log"' in history
    assert "<li>payment authorisation was missing</li>" in history
    assert f"/attachments/{image_id}/thumbnail" in history
    assert 'alt="payment screen"' in history
    assert "second <strong>step</strong> passed" in history
    assert "trace.txt" in history

    printable = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/last-result"
        f"?build={scenario['build']}&format=html").get_data(as_text=True)
    assert "<h2>Observed failure</h2>" in printable
    assert f"/attachments/{image_id}/thumbnail" in printable

    exported = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/last-result"
        f"?build={scenario['build']}&format=csv").get_data(as_text=True)
    assert "step_position,step_status,step_actual" in exported
    assert "[gateway log](https://example.test/log)" in exported
    assert f"![payment screen](attachment:{image_id})" in exported


def test_pending_upload_reference_stays_inert_when_file_is_rejected(
        client, app, scenario):
    response = client.post(_record_url(scenario), data={
        "build_id": scenario["build"],
        "status": "failed",
        "notes": "rejected evidence file",
        "step_status": ["failed", "passed"],
        "step_actual": [
            "![missing capture](upload:missing.exe)", "ok"],
        "step_files_0": [
            (io.BytesIO(b"not really a png"), "missing.exe", "application/octet-stream")],
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        execution = TMExecution.query.one()
        step = execution.step_results[0]
        assert step.actual == "![missing capture](upload:missing.exe)"
        assert not TMAttachment.query.filter_by(
            object_type="execution_step", object_id=step.id).count()

    history = client.get(_execute_url(scenario)).get_data(as_text=True)
    assert "missing capture" in history
    assert "rich-text-image" not in history


def test_pre_upgrade_markdown_actual_result_renders_unchanged(
        client, app, scenario):
    response = client.post(_record_url(scenario), data={
        "build_id": scenario["build"],
        "status": "failed",
        "notes": "legacy result",
        "step_status": ["failed", "passed"],
        "step_actual": ["legacy plain actual", "ok"],
        "step_files_0": [
            (io.BytesIO(PNG_BYTES), "legacy screen.png", "image/png")],
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        execution = TMExecution.query.one()
        step = execution.step_results[0]
        image = TMAttachment.query.filter_by(
            object_type="execution_step", object_id=step.id,
            filename="legacy screen.png").one()
        legacy_markdown = (
            "## Legacy checkout failure\n\n"
            "Before the editor migration the tester wrote:\n\n"
            "- **missing** authorisation\n"
            "- see [incident INC-42](https://tracker.example.test/INC-42)\n\n"
            "| Check | Observed |\n"
            "| --- | --- |\n"
            "| subtotal | correct |\n"
            "| authorisation | missing |\n\n"
            "<script>alert('legacy')</script>\n\n"
            f"![legacy capture](attachment:{image.id})"
        )
        step.actual = legacy_markdown
        db.session.commit()
        image_id = image.id

    with app.app_context():
        step = TMExecution.query.one().step_results[0]
        assert step.actual == legacy_markdown

    for path in (
            _execute_url(scenario),
            f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
            f"/execute/{scenario['case']}/last-result"
            f"?build={scenario['build']}&format=html"):
        html = client.get(path).get_data(as_text=True)
        assert "<h2>Legacy checkout failure</h2>" in html
        assert "<strong>missing</strong> authorisation" in html
        assert 'href="https://tracker.example.test/INC-42"' in html
        assert "<table" in html
        assert "<td>authorisation</td>" in html
        assert "&lt;script&gt;alert(&#x27;legacy&#x27;)&lt;/script&gt;" in html
        assert "<script>" not in html
        assert f"/attachments/{image_id}/thumbnail" in html


def test_shared_editor_is_loaded_for_every_markdown_authoring_page(
        client, app, scenario):
    project_id = scenario["project"]
    with app.app_context():
        from testorchestrator.tm.models import TMSuite
        suite = TMSuite(project_id=project_id, name="Editor suite")
        db.session.add(suite)
        db.session.commit()
        suite_id = suite.id

    urls = [
        "/tm/projects/new",
        f"/tm/projects/{project_id}/spec?suite={suite_id}",
        f"/tm/projects/{project_id}/cases/new",
        f"/tm/projects/{project_id}/requirements/specifications/new",
        f"/tm/projects/{project_id}/requirements/new",
        f"/tm/projects/{project_id}/plans/new",
        f"/tm/projects/{project_id}/plans/{scenario['plan']}",
        f"/tm/projects/{project_id}/plans/{scenario['plan']}/edit",
        "/tm/templates/personal",
        _execute_url(scenario),
    ]
    for url in urls:
        page = client.get(url)
        assert page.status_code == 200, url
        assert "vendor/tm-tiptap.js" in page.get_data(as_text=True), url

    spec_html = client.get(
        f"/tm/projects/{project_id}/spec?suite={suite_id}") \
        .get_data(as_text=True)
    quick_summary = re.search(
        r"<textarea[^>]+id=\"quick-case-summary\"[^>]*>", spec_html)
    assert quick_summary is not None
    assert "data-markdown-editor" in quick_summary.group(0)
    assert 'id="edit-suite-description"' in spec_html
    assert 'id="edit-suite-details"' in spec_html
