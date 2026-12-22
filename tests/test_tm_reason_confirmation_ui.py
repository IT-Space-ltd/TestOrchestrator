"""T91 — shared audited-reason confirmation UX regression tests."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import TMProject, TMTestCase
from tests.conftest import login

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_ROOTS = (
    ROOT / "testorchestrator" / "templates",
    ROOT / "testorchestrator" / "tm" / "templates",
)
SHARED_REASON_TEMPLATE = ROOT / "testorchestrator" / "templates" / "shared" / "_reason_confirm.html"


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
        row = TMProject(code="RUI", name="Reason UI", owner="admin",
                        created_by="admin")
        db.session.add(row)
        db.session.commit()
        project_id = row.id
    login(client, "admin")
    return project_id


def _product_templates():
    for root in TEMPLATE_ROOTS:
        yield from sorted(root.rglob("*.html"))


def test_reason_inputs_are_only_defined_by_the_shared_component():
    """No product template renders its own permanent reason input."""
    offenders = []
    input_re = re.compile(r"<input\b[^>]*\bname=[\"']reason[\"']", re.I | re.S)
    placeholder_re = re.compile(r"placeholder=[\"'][^\"']*reason", re.I)
    inline_form_re = re.compile(
        r"<form\b[^>]*class=[\"'][^\"']*inline[^\"']*[\"'][\s\S]*?</form>", re.I)
    inline_reason_comment_re = re.compile(
        r"<(?:input|textarea)\b[^>]*\bname=[\"'][^\"']*(?:reason|comment)[^\"']*[\"']",
        re.I | re.S)
    for path in _product_templates():
        if path == SHARED_REASON_TEMPLATE:
            continue
        text = path.read_text(encoding="utf-8")
        if input_re.search(text) or placeholder_re.search(text):
            offenders.append(str(path.relative_to(ROOT)))
        for form in inline_form_re.finditer(text):
            if inline_reason_comment_re.search(form.group(0)):
                offenders.append(str(path.relative_to(ROOT)) + " (inline reason/comment field)")
    assert offenders == []

    adopted = (
        "testorchestrator/tm/templates/tm/case_detail.html",
        "testorchestrator/tm/templates/tm/execute.html",
        "testorchestrator/tm/templates/tm/plan_detail.html",
        "testorchestrator/tm/templates/tm/spec_tree.html",
        "testorchestrator/templates/portal/project_detail.html",
        "testorchestrator/templates/portal/execution_detail.html",
        "testorchestrator/templates/system/users.html",
        "testorchestrator/templates/system/network.html",
    )
    for relative in adopted:
        path = ROOT / relative
        assert "reason_ui.reason_confirm" in path.read_text(encoding="utf-8"), relative


def test_shared_reason_confirmation_is_progressively_enhanced_and_accessible():
    template = SHARED_REASON_TEMPLATE.read_text(encoding="utf-8")
    assert "<details" in template
    assert "<summary" in template
    assert "<label>" in template
    assert 'name="{{ reason_name }}"' in template
    assert "required" in template
    assert 'minlength="{{ minlength }}"' in template
    assert "comment" in template
    assert "confirm_label" in template

    base = (ROOT / "testorchestrator" / "templates" / "base.html").read_text(encoding="utf-8")
    assert 'js/reason-confirm.js' in base
    assert "<script>" not in base

    script = (ROOT / "testorchestrator" / "static" / "js" / "reason-confirm.js").read_text(encoding="utf-8")
    for expected in (
        "Escape", "focus()", "requestSubmit", "data-reason-confirm",
        "aria-modal", "event.key !== \"Tab\"", "closeModal",
    ):
        assert expected in script


class _ReasonInputLocations(HTMLParser):
    def __init__(self):
        super().__init__()
        self.details_depth = 0
        self.reason_inputs = []
        self.shared_confirmations = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "details":
            self.details_depth += 1
            if "data-reason-confirm" in attrs:
                self.shared_confirmations += 1
        if tag == "input" and attrs.get("name") == "reason":
            self.reason_inputs.append({
                "inside_details": self.details_depth > 0,
                "required": "required" in attrs,
                "minlength": attrs.get("minlength"),
            })

    def handle_endtag(self, tag):
        if tag == "details" and self.details_depth:
            self.details_depth -= 1


def test_rendered_case_detail_keeps_reason_inputs_inside_confirmation_steps(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Reason confirmation rendering", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        case_id = case.id

    response = client.get(f"/tm/projects/{project}/cases/{case_id}")
    assert response.status_code == 200
    parser = _ReasonInputLocations()
    parser.feed(response.get_data(as_text=True))
    assert parser.shared_confirmations > 0
    assert parser.reason_inputs, "audited actions must still collect reasons"
    assert all(row["inside_details"] for row in parser.reason_inputs)
    assert any(row["required"] and row["minlength"] == "10"
               for row in parser.reason_inputs)


def test_case_delete_still_refuses_missing_or_short_reason(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Reason protected delete", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        case_id = case.id

    for payload in ({}, {"reason": "short"}):
        response = client.post(
            f"/tm/projects/{project}/cases/{case_id}/delete",
            data=payload, follow_redirects=True)
        assert b"at least 10 characters" in response.data
        with app.app_context():
            assert db.session.get(TMTestCase, case_id) is not None

    response = client.post(
        f"/tm/projects/{project}/cases/{case_id}/delete",
        data={"reason": "obsolete verification target"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMTestCase, case_id) is None
