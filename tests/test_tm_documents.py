"""Delta 1 — D12 generated documents and REP-20 output formats."""

import io
import json
import zipfile

import pytest
from openpyxl import load_workbook

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.document_jobs import (generated_document_path,
                                               process_document_jobs)
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.models import (TMBuild, TMCaseVersionKeyword,
                                        TMCustomField,
                                        TMCustomFieldProject,
                                        TMCustomFieldValue, TMKeyword, TMPlan,
                                        TMPlanEntry, TMProject, TMReqCaseLink,
                                        TMRequirement,
                                        TMRequirementGroup,
                                        TMRequirementSpecification,
                                        TMRequirementSpecificationStatus,
                                        TMRequirementSpecificationType,
                                        TMRequirementStatus,
                                        TMRequirementVersion, TMReportFilter,
                                        TMStep, TMSuite, TMTestCase,
                                        TMTestCaseVersion, tm_set_setting)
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
def scenario(app):
    with app.app_context():
        project = TMProject(code="D12", name="Document project", owner="admin",
                            created_by="admin", opt_custom_fields=True)
        db.session.add(project)
        db.session.flush()

        root = TMSuite(project_id=project.id, name="Documented suite", order=1,
                       description="Suite **description**")
        other = TMSuite(project_id=project.id, name="Excluded suite", order=2)
        db.session.add_all([root, other])
        db.session.flush()

        case = TMTestCase(project_id=project.id, suite_id=root.id,
                          identifier=project.next_identifier("TC"),
                          owner="admin", created_by="admin")
        excluded = TMTestCase(project_id=project.id, suite_id=other.id,
                              identifier=project.next_identifier("TC"),
                              owner="admin", created_by="admin")
        db.session.add_all([case, excluded])
        db.session.flush()
        version = TMTestCaseVersion(
            case_id=case.id, version=1, title="Login document case",
            summary="Document **summary**", preconditions="Precondition text",
            postconditions="Postcondition text", author="admin")
        excluded_version = TMTestCaseVersion(
            case_id=excluded.id, version=1, title="Excluded case title",
            author="admin")
        db.session.add_all([version, excluded_version])
        db.session.flush()
        step = TMStep(version_id=version.id, order=0,
                      action="Open the login page",
                      expected="The login page is shown")
        db.session.add(step)
        db.session.flush()

        keyword = TMKeyword(project_id=project.id, name="documentation")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            version_id=version.id, keyword_id=keyword.id))

        field = TMCustomField(name="component", label="Component", type="text",
                              applies_to="case")
        db.session.add(field)
        db.session.flush()
        hidden_field = TMCustomField(
            name="hidden_component", label="Hidden component", type="text",
            applies_to="case", show_in_spec=False)
        db.session.add(hidden_field)
        db.session.flush()
        db.session.add_all([
            TMCustomFieldProject(field_id=field.id, project_id=project.id),
            TMCustomFieldProject(field_id=hidden_field.id, project_id=project.id),
            TMCustomFieldValue(field_id=field.id, object_type="case",
                               object_id=case.id, value="documents"),
            TMCustomFieldValue(field_id=hidden_field.id, object_type="case",
                               object_id=case.id, value="secret field value"),
        ])

        req_spec = TMRequirementSpecification(
            project_id=project.id, title="Document requirements",
            scope="Requirement scope text",
            type=TMRequirementSpecificationType.FUNCTIONAL,
            status=TMRequirementSpecificationStatus.VALID,
            created_by="admin")
        db.session.add(req_spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id,
                                   specification_id=req_spec.id,
                                   name="Document group")
        db.session.add(group)
        db.session.flush()
        req = TMRequirement(project_id=project.id, specification_id=req_spec.id,
                            group_id=group.id,
                            identifier=project.next_identifier("REQ"),
                            status=TMRequirementStatus.VALID,
                            created_by="admin")
        db.session.add(req)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req.id, version=1, title="Generate documents",
            description="Requirement description", author="admin"))
        db.session.add(TMReqCaseLink(requirement_id=req.id, case_id=case.id,
                                     requirement_version=1))

        db.session.add(TMAttachment(
            project_id=project.id, object_type="case", object_id=case.id,
            filename="notes.txt", content_type="text/plain", size_bytes=12,
            checksum_sha256="0" * 64, storage_path=f"{project.id}/missing-attachment",
            uploaded_by="admin"))

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Document plan", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="build one", created_by="admin")
        db.session.add(build)
        db.session.flush()
        db.session.add_all([
            TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=1),
            TMPlanEntry(plan_id=plan.id, case_id=excluded.id,
                        pinned_version_id=excluded_version.id, position=2),
        ])
        db.session.commit()
        return {"project": project.id, "root_suite": root.id,
                "other_suite": other.id, "case": case.id,
                "excluded_case": excluded.id, "case_identifier": case.identifier,
                "requirement_spec": req_spec.id,
                "requirement": req.id, "requirement_identifier": req.identifier,
                "keyword": keyword.id, "plan": plan.id, "plan_identifier": plan.identifier,
                "build": build.id}


def _set_branding(app):
    with app.app_context():
        tm_set_setting("document.company_name", "Example Corp")
        tm_set_setting("document.copyright_text", "Copyright 2026 Example Corp")
        tm_set_setting("document.confidentiality_statement", "Internal use only")
        db.session.commit()


def test_document_settings_and_specification_html_options(client, app, scenario):
    login(client, "admin")
    response = client.post("/tm/settings/documents", data={
        "reason": "test configuration change",
        "company_name": "Example Corp",
        "copyright_text": "Copyright 2026 Example Corp",
        "confidentiality_statement": "Internal use only",
        "background_threshold": "200",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"Document settings saved" in response.data

    project_page = client.get(f"/tm/projects/{scenario['project']}")
    assert project_page.status_code == 200
    assert b"Generated documents" in project_page.data

    form = client.get(f"/tm/projects/{scenario['project']}/specification-document")
    assert form.status_code == 200
    assert b"Table of contents" in form.data
    assert b"Mailable HTML" in form.data
    assert client.get(
        f"/tm/projects/{scenario['project']}/specification-document?format=html"
    ).status_code == 405

    response = client.post(
        f"/tm/projects/{scenario['project']}/specification-document",
        data={"options_present": "1", "suite_id": scenario["root_suite"],
              "summary": "1", "steps": "1", "expected_results": "1",
              "keywords": "1", "requirements": "1", "custom_fields": "1",
              "attachments": "1", "toc": "1", "language": "de",
              "format": "html"})
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert "attachment" in response.headers.get("Content-Disposition", "")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    body = response.get_data(as_text=True)
    assert "Example Corp" in body
    assert "Internal use only" in body
    assert "Copyright 2026 Example Corp" in body
    assert "Inhaltsverzeichnis" in body
    assert "Zusammenfassung" in body
    assert "Documented suite" in body
    assert scenario["case_identifier"] in body
    assert "Open the login page" in body
    assert "The login page is shown" in body
    assert "documentation" in body
    assert scenario["requirement_identifier"] in body
    assert "notes.txt" in body
    assert "documents" in body
    assert "secret field value" not in body
    assert "Hidden component" not in body
    assert "Excluded case title" not in body
    assert "Excluded suite" not in body
    assert "Precondition text" not in body
    assert "Postcondition text" not in body

    expected_only = client.post(
        f"/tm/projects/{scenario['project']}/specification-document",
        data={"options_present": "1", "suite_id": scenario["root_suite"],
              "expected_results": "1", "language": "en", "format": "html"})
    assert expected_only.status_code == 200
    expected_body = expected_only.get_data(as_text=True)
    assert "The login page is shown" in expected_body
    assert "Open the login page" not in expected_body


def test_specification_document_csv_and_office_formats(client, app, scenario):
    _set_branding(app)
    login(client, "admin")
    url = f"/tm/projects/{scenario['project']}/specification-document"
    data = {"options_present": "1", "suite_id": scenario["root_suite"],
            "summary": "1", "steps": "1", "expected_results": "1",
            "toc": "1", "language": "en"}

    csv_response = client.post(url, data=data | {"format": "csv"})
    assert csv_response.status_code == 200
    csv_text = csv_response.get_data(as_text=True)
    assert csv_text.startswith("section,identifier,title,field,value")
    assert scenario["case_identifier"] in csv_text
    assert "Open the login page" in csv_text
    assert "Excluded case title" not in csv_text

    xlsx_response = client.post(url, data=data | {"format": "xlsx"})
    assert xlsx_response.status_code == 200
    workbook = load_workbook(io.BytesIO(xlsx_response.data))
    values = [str(row[0]) for row in workbook["Metadata"].iter_rows(values_only=True) if row and row[0]]
    assert any("Example Corp" in value for value in values)
    assert workbook["Document"]["A1"].value == "section"

    docx_response = client.post(url, data=data | {"format": "docx"})
    assert docx_response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(docx_response.data)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert "Login document case" in xml
    assert "Open the login page" in xml

    pdf_response = client.post(url, data=data | {"format": "pdf"})
    assert pdf_response.status_code == 200
    assert pdf_response.data.startswith(b"%PDF-")
    assert len(pdf_response.data) > 1000


def test_retained_generated_document_can_be_downloaded_repeatedly(client, app, scenario):
    _set_branding(app)
    login(client, "admin")
    with app.app_context():
        tm_set_setting("document.keep_generated", "1")
        db.session.commit()

    response = client.post(
        f"/tm/projects/{scenario['project']}/specification-document",
        data={"options_present": "1", "summary": "1", "format": "html"})
    assert response.status_code == 200
    with app.app_context():
        document = TMGeneratedDocument.query.one()
        assert document.status == "completed"
        assert document.keep_file is True
        document_id = document.id
        assert generated_document_path(document).is_file()

    url = (f"/tm/projects/{scenario['project']}/generated-documents/"
           f"{document_id}/download")
    first = client.get(url)
    second = client.get(url)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.data == second.data
    with app.app_context():
        document = db.session.get(TMGeneratedDocument, document_id)
        assert generated_document_path(document).is_file()


def test_saved_report_filter_export_uses_stored_filters(client, app, scenario):
    login(client, "admin")
    with app.app_context():
        preset = TMReportFilter(
            project_id=scenario["project"], report_kind="query_metrics",
            name="documentation keyword",
            filters_json=json.dumps({"keyword": scenario["keyword"]}),
            created_by="admin")
        db.session.add(preset)
        db.session.commit()
        preset_id = preset.id

    url = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
           "/reports")
    unfiltered = client.post(url, data={"report": "query_metrics", "format": "csv"})
    assert unfiltered.status_code == 200
    assert unfiltered.data.count(b"D12-TC-") >= 2

    filtered = client.post(url, data={
        "report": "query_metrics", "preset": preset_id, "format": "csv"})
    assert filtered.status_code == 200
    text = filtered.get_data(as_text=True)
    assert scenario["case_identifier"] in text
    assert "Excluded case title" not in text


def test_report_exports_all_rep20_formats_with_branding(client, app, scenario):
    _set_branding(app)
    login(client, "admin")
    base_path = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
                 "/reports")
    base = base_path + "?report=case_overview"

    page = client.get(base)
    assert page.status_code == 200
    assert b"print-document-header" in page.data
    assert b"print-document-footer" in page.data
    assert b"Example Corp" in page.data
    assert b"Internal use only" in page.data

    csv_response = client.get(base + "&format=csv")
    assert csv_response.status_code == 200
    assert csv_response.mimetype == "text/csv"
    expected_name = f"{scenario['plan_identifier']}-case_overview.csv"
    assert expected_name in csv_response.headers.get("Content-Disposition", "")
    assert b"identifier,title,result,executor,notes" in csv_response.data
    assert scenario["case_identifier"].encode() in csv_response.data

    html_response = client.post(base_path, data={"report": "case_overview", "format": "html"})
    assert html_response.status_code == 200
    assert b"Example Corp" in html_response.data
    assert b"Internal use only" in html_response.data
    assert b"latest result per case" in html_response.data

    assert client.get(base + "&format=html").status_code == 405

    mail_response = client.post(base_path, data={"report": "case_overview", "format": "email_html"})
    assert mail_response.status_code == 200
    assert b"font-family:Arial" in mail_response.data
    assert b"<script" not in mail_response.data.lower()

    xlsx_response = client.post(base_path, data={"report": "case_overview", "format": "xlsx"})
    assert xlsx_response.status_code == 200
    assert xlsx_response.data.startswith(b"PK")
    workbook = load_workbook(io.BytesIO(xlsx_response.data))
    metadata = "\n".join(str(row[0]) for row in workbook["Metadata"].iter_rows(values_only=True) if row and row[0])
    assert "Example Corp" in metadata
    assert "Internal use only" in metadata
    assert workbook["Document"]["A1"].value == "identifier"

    docx_response = client.post(base_path, data={"report": "case_overview", "format": "docx"})
    assert docx_response.status_code == 200
    assert docx_response.data.startswith(b"PK")
    with zipfile.ZipFile(io.BytesIO(docx_response.data)) as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
        header_xml = "".join(
            archive.read(name).decode("utf-8") for name in archive.namelist()
            if name.startswith("word/header") and name.endswith(".xml"))
    assert "Test case overview" in document_xml
    assert "Example Corp" in header_xml
    assert "Internal use only" in header_xml

    pdf_response = client.post(base_path, data={"report": "case_overview", "format": "pdf"})
    assert pdf_response.status_code == 200
    assert pdf_response.mimetype == "application/pdf"
    assert pdf_response.data.startswith(b"%PDF-")
    assert len(pdf_response.data) > 1000


def test_large_specification_document_uses_worker_and_permission_checked_download(client, app, scenario):
    _set_branding(app)
    login(client, "admin")
    with app.app_context():
        tm_set_setting("document.background_threshold", "1")
        db.session.commit()

    response = client.post(
        f"/tm/projects/{scenario['project']}/specification-document",
        data={"options_present": "1", "summary": "1", "format": "html"})
    assert response.status_code == 302
    with app.app_context():
        document = TMGeneratedDocument.query.one()
        assert document.status == "queued"
        document_id = document.id
    assert f"/generated-documents/{document_id}" in response.headers["Location"]

    second_queue = client.post(
        f"/tm/projects/{scenario['project']}/specification-document",
        data={"options_present": "1", "summary": "1", "format": "csv"})
    assert second_queue.status_code == 302
    with app.app_context():
        assert TMGeneratedDocument.query.count() == 2
        assert process_document_jobs(limit=2) == 2
        assert TMGeneratedDocument.query.filter_by(status="completed").count() == 2
        document = db.session.get(TMGeneratedDocument, document_id)
        assert document.status == "completed"
        assert document.filename.endswith(".html")
        assert generated_document_path(document).is_file()
        checksum = document.checksum_sha256
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()

    login(client, "tester")
    assert client.get("/tm/settings/documents").status_code == 403
    assert client.get(
        f"/tm/projects/{scenario['project']}/generated-documents").status_code == 404
    assert client.get(
        f"/tm/projects/{scenario['project']}/generated-documents/{document_id}"
    ).status_code == 404
    assert client.get(
        f"/tm/projects/{scenario['project']}/generated-documents/{document_id}/download"
    ).status_code == 404

    login(client, "admin")
    listing = client.get(f"/tm/projects/{scenario['project']}/generated-documents")
    assert listing.status_code == 200
    assert b"Test cases" in listing.data
    detail = client.get(
        f"/tm/projects/{scenario['project']}/generated-documents/{document_id}")
    assert detail.status_code == 200
    assert b"SHA-256" in detail.data

    download = client.get(
        f"/tm/projects/{scenario['project']}/generated-documents/{document_id}/download")
    assert download.status_code == 200
    assert download.data.startswith(b"<!doctype html>")
    assert b"Example Corp" in download.data
    assert download.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in download.headers["Content-Security-Policy"]
    with app.app_context():
        document = db.session.get(TMGeneratedDocument, document_id)
        assert document.checksum_sha256 == checksum
        assert document.status == "downloaded"
        assert not generated_document_path(document).exists()

    second = client.get(
        f"/tm/projects/{scenario['project']}/generated-documents/{document_id}/download")
    assert second.status_code == 404


def test_requirement_specification_document_exports(client, app, scenario):
    _set_branding(app)
    login(client, "admin")
    url = (f"/tm/projects/{scenario['project']}/requirements/specifications/"
           f"{scenario['requirement_spec']}/document")
    page = client.get(url)
    assert page.status_code == 200
    assert b"Export HTML document" in page.data
    assert b"print-document-header" in page.data
    assert b"print-document-footer" in page.data
    assert b"Example Corp" in page.data

    assert client.get(url + "?format=html").status_code == 405

    exported = client.post(url, data={"format": "html"})
    assert exported.status_code == 200
    body = exported.get_data(as_text=True)
    assert "Document requirements" in body
    assert "Generate documents" in body
    assert "Requirement description" in body
    assert "Example Corp" in body
    assert "Internal use only" in body


def test_large_report_export_uses_worker_payload_rebuild(client, app, scenario):
    login(client, "admin")
    with app.app_context():
        tm_set_setting("document.background_threshold", "1")
        db.session.commit()

    legacy_get = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/reports"
        "?report=case_overview&format=csv")
    assert legacy_get.status_code == 200
    with app.app_context():
        assert TMGeneratedDocument.query.count() == 0
        assert AuditEvent.query.filter_by(
            event="tm.document.exported").count() == 1

    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/reports",
        data={"report": "case_overview", "format": "csv"})
    assert response.status_code == 302
    with app.app_context():
        document = TMGeneratedDocument.query.one()
        assert document.kind == "report"
        assert document.plan_id == scenario["plan"]
        document_id = document.id
        modules.set_enabled(modules.MODULE_TM, False, "test")
        modules.invalidate_cache()
        assert process_document_jobs(limit=1) == 0
        assert db.session.get(TMGeneratedDocument, document_id).status == "queued"
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
        assert process_document_jobs(limit=1) == 1
        document = db.session.get(TMGeneratedDocument, document_id)
        assert document.status == "completed"
        assert document.filename.endswith(".csv")

    download = client.get(
        f"/tm/projects/{scenario['project']}/generated-documents/{document_id}/download")
    assert download.status_code == 200
    assert b"identifier,title,result,executor,notes" in download.data
    assert scenario["case_identifier"].encode() in download.data
