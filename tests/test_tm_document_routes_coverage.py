"""Behavioral coverage for generated-document settings, form and download routes."""

import pytest

from testorchestrator import modules
from testorchestrator.audit_foundation import expanded_changes
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm import document_routes
from testorchestrator.tm.document_jobs import generated_document_path
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.models import tm_setting
from testorchestrator.tm.storage_svc import TMStorageError
from tests.conftest import login
from tests.tm_document_route_helpers import (
    add_member, grant_plan, make_case, make_generated_document, make_plan,
    make_project, make_stored_document, make_suite,
    specification_post_payload)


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
def admin_client(client):
    login(client, "admin")
    return client


def test_document_settings_validation_reason_audit_and_admin_gate(
        admin_client, client, app):
    page = admin_client.get("/tm/settings/documents")
    assert page.status_code == 200
    assert 'value="200"' in page.get_data(as_text=True)

    invalid_threshold = admin_client.post("/tm/settings/documents", data={
        "company_name": "Invalid threshold company",
        "background_threshold": "not-a-number",
        "reason": "document settings validation",
    }, follow_redirects=True)
    assert invalid_threshold.status_code == 200
    assert "whole number between 1 and 1,000,000" in \
        invalid_threshold.get_data(as_text=True)

    missing_reason = admin_client.post("/tm/settings/documents", data={
        "company_name": "Unaudited company",
        "background_threshold": "42",
    }, follow_redirects=True)
    assert missing_reason.status_code == 200
    assert "reason of at least 10 characters" in \
        missing_reason.get_data(as_text=True)
    with app.app_context():
        assert tm_setting("document.company_name", "") == ""

    long_company = "C" * 140
    long_copyright = "©" * 270
    long_confidentiality = " confidential" * 30
    saved = admin_client.post("/tm/settings/documents", data={
        "company_name": long_company,
        "copyright_text": long_copyright,
        "confidentiality_statement": long_confidentiality,
        "keep_generated": "1",
        "background_threshold": "42",
        "reason": "rotate generated document branding",
    }, follow_redirects=True)
    assert saved.status_code == 200
    assert "Document settings saved" in saved.get_data(as_text=True)

    with app.app_context():
        assert tm_setting("document.company_name", "") == long_company[:128]
        assert tm_setting("document.copyright_text", "") == long_copyright[:256]
        assert tm_setting("document.confidentiality_statement", "") == \
            long_confidentiality.strip()[:256]
        assert tm_setting("document.keep_generated", "") == "1"
        assert tm_setting("document.background_threshold", "") == "42"
        event = AuditEvent.query.filter_by(
            event="tm.settings.documents", event_code="settings.changed").one()
        assert event.reason == "rotate generated document branding"
        changes = {item["field"]: item for item in expanded_changes(event)}
        assert changes["company_name"]["new"] == long_company[:128]
        assert changes["keep_generated"]["old"] == ""
        assert changes["keep_generated"]["new"] == "1"
        assert changes["background_threshold"]["old"] == ""
        assert changes["background_threshold"]["new"] == "42"

        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()

    login(client, "tester")
    assert client.get("/tm/settings/documents").status_code == 403


def test_specification_document_form_validation_and_html_success(
        admin_client, app):
    with app.app_context():
        project = make_project("DSPF", "Document specification form")
        suite = make_suite(project, "Included document suite")
        other_suite = make_suite(project, "Excluded document suite", order=2)
        included = make_case(project, title="Included route case",
                             suite_id=suite)
        excluded = make_case(project, title="Excluded route case",
                             suite_id=other_suite)

    url = f"/tm/projects/{project}/specification-document"
    form = admin_client.get(url)
    assert form.status_code == 200
    form_text = form.get_data(as_text=True)
    assert "Generate test case document" in form_text
    assert "Included document suite" in form_text
    assert "Excluded document suite" in form_text

    assert admin_client.get(url + "?format=html").status_code == 405
    invalid_format = admin_client.post(
        url, data=specification_post_payload(suite, fmt="binary"))
    assert invalid_format.status_code == 400
    invalid_suite = admin_client.post(
        url, data=specification_post_payload("missing-suite"))
    assert invalid_suite.status_code == 400
    assert "selected suite does not exist" in \
        invalid_suite.get_data(as_text=True)

    response = admin_client.post(
        url, data=specification_post_payload(suite, fmt="html"))
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert "attachment" in response.headers.get("Content-Disposition", "")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    body = response.get_data(as_text=True)
    assert included["identifier"] in body
    assert "Included route case" in body
    assert "Summary for Included route case" in body
    assert excluded["identifier"] not in body
    assert "Excluded route case" not in body


def test_generated_document_listing_detail_and_direct_access_filter_plans(
        client, app):
    with app.app_context():
        project = make_project("DVIS", "Document visibility project")
        foreign = make_project("DVRF", "Foreign document project")
        member_id = add_member(project, "test_manager", "test_manager",
                               plan_access="selected")
        visible_plan = make_plan(project, "Visible document plan")
        hidden_plan = make_plan(project, "Hidden document plan")
        grant_plan(member_id, visible_plan)
        make_generated_document(project, "Ordinary generated document")
        visible = make_generated_document(
            project, "Visible plan document", plan_id=visible_plan)
        hidden = make_generated_document(
            project, "Hidden plan document", plan_id=hidden_plan)
        missing_plan = make_generated_document(
            project, "Missing plan document", plan_id="missing-plan")
        foreign_document = make_generated_document(
            foreign, "Foreign project document")
    login(client, "test_manager")

    listing = client.get(f"/tm/projects/{project}/generated-documents")
    assert listing.status_code == 200
    page = listing.get_data(as_text=True)
    assert "Ordinary generated document" in page
    assert "Visible plan document" in page
    assert "Hidden plan document" not in page
    assert "Missing plan document" not in page

    detail = client.get(
        f"/tm/projects/{project}/generated-documents/{visible}")
    assert detail.status_code == 200
    assert "Visible plan document" in detail.get_data(as_text=True)
    for document_id in (hidden, missing_plan, foreign_document, "missing"):
        response = client.get(
            f"/tm/projects/{project}/generated-documents/{document_id}")
        assert response.status_code == 404
    assert client.get(
        f"/tm/projects/{project}/generated-documents/{hidden}/download"
    ).status_code == 404


def test_private_project_document_routes_are_invisible_to_non_member(
        client, app):
    with app.app_context():
        project = make_project("DPVT", "Private generated documents")
        document = make_generated_document(project, "Private generated document")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()
    login(client, "tester")

    assert client.get(
        f"/tm/projects/{project}/specification-document").status_code == 404
    assert client.get(
        f"/tm/projects/{project}/generated-documents").status_code == 404
    assert client.get(
        f"/tm/projects/{project}/generated-documents/{document}"
    ).status_code == 404
    assert client.get(
        f"/tm/projects/{project}/generated-documents/{document}/download"
    ).status_code == 404


def test_generated_document_download_refuses_incomplete_or_missing_bytes(
        admin_client, app):
    with app.app_context():
        project = make_project("DDLM", "Download missing bytes")
        queued = make_generated_document(
            project, "Queued generated document", status="queued")
        incomplete = make_generated_document(
            project, "Metadata without bytes", status="completed")
        missing = make_generated_document(
            project, "Missing object document", status="completed",
            storage_path=f"{project}/missing-object")

    for document_id in (queued, incomplete, missing):
        response = admin_client.get(
            f"/tm/projects/{project}/generated-documents/{document_id}/download")
        assert response.status_code == 404


def test_generated_document_download_storage_outage_returns_503_and_logs(
        admin_client, app, monkeypatch):
    with app.app_context():
        project = make_project("DOUT", "Download outage project")
        document = make_stored_document(project, "Outage document")

    def unavailable(_document):
        raise TMStorageError("configured object destination is offline")

    monkeypatch.setattr(document_routes, "read_generated_document", unavailable)
    response = admin_client.get(
        f"/tm/projects/{project}/generated-documents/{document}/download")
    assert response.status_code == 503
    assert "storage is temporarily unavailable" in response.get_data(as_text=True)

    with app.app_context():
        assert "document/local/download" in tm_setting("storage.last_error", "")
        messages = [row.message for row in OperationalLog.query.filter_by(
            component="tm.storage").all()]
        assert any("configured object destination is offline" in message
                   for message in messages)
        row = db.session.get(TMGeneratedDocument, document)
        assert row.status == "completed"
        assert row.downloaded_at is None


def test_one_shot_download_delete_failure_delivers_bytes_and_records_cleanup(
        admin_client, app, monkeypatch):
    payload = b"<html>one-shot document bytes</html>"
    with app.app_context():
        project = make_project("DDEL", "Download delete failure")
        document = make_stored_document(
            project, "One-shot cleanup document", data=payload)

    calls = []

    def failing_remove(row, *, report_failure=True):
        calls.append(report_failure)
        row._storage_delete_error = TMStorageError("delete backend unavailable")
        return False

    monkeypatch.setattr(document_routes, "remove_generated_file", failing_remove)
    response = admin_client.get(
        f"/tm/projects/{project}/generated-documents/{document}/download")
    assert response.status_code == 200
    assert response.data == payload
    assert calls == [False]

    with app.app_context():
        row = db.session.get(TMGeneratedDocument, document)
        assert row.status == "downloaded"
        assert row.file_deleted is False
        assert "byte removal failed" in row.error
        assert row.downloaded_at is not None
        assert generated_document_path(row).is_file()
        assert AuditEvent.query.filter_by(
            event="tm.document.downloaded").count() == 1
        messages = [row.message for row in OperationalLog.query.filter_by(
            component="tm.storage").all()]
        assert any("delete backend unavailable" in message
                   for message in messages)


def test_retained_download_delivers_repeat_bytes_without_one_shot_delete(
        admin_client, app):
    payload = b"<html>retained document bytes</html>"
    with app.app_context():
        project = make_project("DKEEP", "Retained download project")
        document = make_stored_document(
            project, "Retained generated document", data=payload,
            keep_file=True)

    url = f"/tm/projects/{project}/generated-documents/{document}/download"
    first = admin_client.get(url)
    second = admin_client.get(url)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.data == payload
    assert second.data == payload

    with app.app_context():
        row = db.session.get(TMGeneratedDocument, document)
        assert row.status == "completed"
        assert row.file_deleted is False
        assert row.downloaded_at is not None
        assert generated_document_path(row).is_file()
