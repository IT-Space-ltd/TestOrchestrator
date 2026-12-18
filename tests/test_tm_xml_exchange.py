"""Delta2 XCH XML exchange tests (XCH-01..09)."""

import base64
import io
import json
import zipfile
from datetime import datetime, timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.attachment_models import (TMAttachment,
                                                   open_stored_file,
                                                   store_upload)
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (
    TMBuild, TMCaseRelationType, TMCaseVersionKeyword, TMCustomField,
    TMCustomFieldProject, TMCustomFieldValue, TMExecutionType, TMImportance,
    TMInventoryItem, TMKeyword, TMMilestone, TMPlan, TMPlanEntry,
    TMPlanPlatform, TMPlanStatus, TMPlatform, TMProject, TMReqCaseLink,
    TMRequirement, TMRequirementGroup, TMRequirementKeyword,
    TMRequirementRelation, TMRequirementRelationType,
    TMRequirementSpecification, TMRequirementVersion, TMStep, TMSuite,
    TMTestCase, TMTestCaseRelation, TMTestCaseVersion, TMVisibility, new_id,
    utcnow)
from testorchestrator.tm.repo_models import (TMCaseScriptLink,
                                             TMRepositoryConnection)
from testorchestrator.tm.xml_export import export_exchange_xml
from testorchestrator.tm.xml_format import (MAX_XML_ELEMENTS, XMLExchangeError,
                                            parse_exchange_xml)
from testorchestrator.tm.xml_import import execute_xml_import, parse_uploaded_exchange
from testorchestrator.tm.xml_models import (TMXMLImportSession,
                                             TMXMLMappingProfile)
from tests.conftest import login


UPDATED_TITLE = "Login updated"
EXCHANGE_XML_FILENAME = "exchange.xml"


def project_url(project_id, suffix):
    return f"/tm/projects/{project_id}{suffix}"


def api_project_url(project_id, suffix):
    return f"/tm/api/v1/projects/{project_id}{suffix}"


def browser_confirm_url(project_id, session_id):
    return project_url(project_id, f"/xml-imports/{session_id}/confirm")


def api_confirm_url(session_id):
    return f"/tm/api/v1/xml-imports/{session_id}/confirm"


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
def project(app):
    with app.app_context():
        row = TMProject(code="XCH", name="XML project", owner="admin",
                        created_by="admin")
        db.session.add(row)
        db.session.commit()
        return row.id


def _admin_actor():
    return User.query.filter_by(username="admin").one()


def _store_test_attachment(project_id, object_type, object_id,
                           data=b"hello attachment\n", filename="note.txt"):
    attachment = TMAttachment(
        id=new_id(), project_id=project_id, object_type=object_type,
        object_id=object_id, filename=filename,
        content_type="application/octet-stream", size_bytes=0,
        checksum_sha256="", storage_path="", description="exchange evidence",
        uploaded_by="admin")
    content_type, size, checksum, relative, destination = store_upload(
        io.BytesIO(data), filename, project_id, attachment.id)
    attachment.content_type = content_type
    attachment.size_bytes = size
    attachment.checksum_sha256 = checksum
    attachment.storage_path = relative
    attachment.storage_destination = destination
    db.session.add(attachment)
    db.session.flush()
    return attachment


def _rich_project(app):
    """Build a cross-section of every XCH-01 object family."""
    with app.app_context():
        admin = _admin_actor()
        project = TMProject(code="XSRC", name="XML source", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()

        suite = TMSuite(project_id=project.id, name="Regression", order=1)
        db.session.add(suite)
        db.session.flush()
        child = TMSuite(project_id=project.id, parent_id=suite.id,
                        name="Authentication", order=1)
        db.session.add(child)
        db.session.flush()

        keyword = TMKeyword(project_id=project.id, name="smoke",
                            description="smoke coverage")
        db.session.add(keyword)
        connection = TMRepositoryConnection(
            name="Main repo", repository_type="generic_git",
            repository_url="https://example.invalid/repo.git",
            default_ref="main", active=True, created_by="admin")
        field = TMCustomField(name="xch_text", label="XCH text", type="text",
                              applies_to="case,execution")
        db.session.add_all([keyword, connection, field])
        db.session.flush()
        db.session.add(TMCustomFieldProject(project_id=project.id,
                                            field_id=field.id))

        case1 = TMTestCase(
            project_id=project.id, identifier=project.next_identifier("TC"),
            suite_id=child.id, execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.HIGH, owner="admin", estimated_minutes=7,
            not_automatable=True, not_automatable_reason="requires physical device",
            current_version=2, version_seq=2, created_by="admin")
        db.session.add(case1)
        db.session.flush()
        version1 = TMTestCaseVersion(
            case_id=case1.id, version=1, title="Login original",
            summary="first", preconditions="user exists",
            postconditions="done", execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.MEDIUM, author="admin",
            change_note="initial")
        db.session.add(version1)
        db.session.flush()
        db.session.add(TMStep(version_id=version1.id, order=0,
                              action="open", expected="login shown"))
        version2 = TMTestCaseVersion(
            case_id=case1.id, version=2, title=UPDATED_TITLE,
            summary="current", preconditions="user exists",
            postconditions="audit written", execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.HIGH, author="admin",
            change_note="clarified")
        db.session.add(version2)
        db.session.flush()
        db.session.add(TMStep(version_id=version2.id, order=0,
                              action="log in", expected="dashboard"))
        db.session.add(TMCaseVersionKeyword(keyword_id=keyword.id,
                                            version_id=version2.id))
        db.session.add(TMCaseScriptLink(
            project_id=project.id, version_id=version2.id,
            connection_id=connection.id, path="tests/login.py",
            ref_type="branch", ref_value="main", created_by="admin"))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case", object_id=case1.id,
            value="portable value"))

        case2 = TMTestCase(
            project_id=project.id, identifier=project.next_identifier("TC"),
            suite_id=child.id, execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.LOW, created_by="admin")
        db.session.add(case2)
        db.session.flush()
        case2_version = TMTestCaseVersion(
            case_id=case2.id, version=1, title="Logout",
            execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.LOW, author="admin", change_note="initial")
        db.session.add(case2_version)
        db.session.flush()
        db.session.add(TMStep(version_id=case2_version.id, order=0,
                              action="log out", expected="bye"))
        db.session.add(TMTestCaseRelation(
            project_id=project.id, case_id=case1.id, related_case_id=case2.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin"))

        spec = TMRequirementSpecification(
            project_id=project.id, title="Product requirements", scope="all",
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id, specification_id=spec.id,
                                   name="Security", order=1)
        db.session.add(group)
        db.session.flush()
        req1 = TMRequirement(
            project_id=project.id, specification_id=spec.id, group_id=group.id,
            identifier=project.next_identifier("REQ"), priority="high",
            owner="admin", external_ref="EXT-1", created_by="admin")
        db.session.add(req1)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req1.id, version=1, title="Users authenticate",
            description="Login is required", author="admin"))
        req2 = TMRequirement(
            project_id=project.id, specification_id=spec.id,
            identifier=project.next_identifier("REQ"), priority="medium",
            created_by="admin")
        db.session.add(req2)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req2.id, version=1, title="Users log out",
            description="Logout ends the session", author="admin"))
        db.session.add(TMRequirementKeyword(requirement_id=req1.id,
                                            keyword_id=keyword.id))
        db.session.add(TMRequirementRelation(
            project_id=project.id, requirement_id=req1.id,
            related_requirement_id=req2.id,
            relation_type=TMRequirementRelationType.RELATED,
            created_by="admin"))
        db.session.add(TMReqCaseLink(requirement_id=req1.id, case_id=case1.id,
                                     requirement_version=1))

        platform = TMPlatform(project_id=project.id, name="Linux",
                              description="linux runner")
        inventory = TMInventoryItem(project_id=project.id, name="Runner 1",
                                    address="runner.local", purpose="execution",
                                    owner_user_id=admin.id, created_by="admin")
        db.session.add_all([platform, inventory])
        db.session.flush()
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Release plan", status=TMPlanStatus.ACTIVE,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=platform.id))
        entry1 = TMPlanEntry(plan_id=plan.id, case_id=case1.id,
                             pinned_version_id=version2.id, position=1,
                             urgency="high")
        entry2 = TMPlanEntry(plan_id=plan.id, case_id=case2.id,
                             pinned_version_id=case2_version.id, position=2)
        build = TMBuild(plan_id=plan.id, name="Build 1", product_version="1.0",
                        created_by="admin")
        db.session.add_all([entry1, entry2, build])
        db.session.flush()
        db.session.add(TMAssignment(entry_id=entry1.id, build_id=build.id,
                                    platform_id=platform.id, user_id=admin.id,
                                    due_date="2026-01-10", assigned_by="admin"))
        db.session.add(TMMilestone(plan_id=plan.id, name="Release candidate",
                                   target_date="2026-01-15", goal_overall=100,
                                   created_by="admin"))
        executed_at = datetime(2025, 5, 4, 12, 30, 0)
        execution = TMExecution(
            plan_id=plan.id, case_id=case1.id, build_id=build.id,
            platform_id=platform.id, inventory_item_id=inventory.id,
            case_version_id=version2.id, status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="admin",
            executed_at=executed_at, duration_seconds=19, corrections=2,
            notes="source result")
        db.session.add(execution)
        db.session.flush()
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="execution", object_id=execution.id,
            value="imported execution fact"))
        attachment = _store_test_attachment(project.id, "case", case1.id)
        db.session.commit()
        return {
            "project": project.id, "case1": case1.id, "case2": case2.id,
            "version2": version2.id, "requirement1": req1.id,
            "plan": plan.id, "build": build.id, "attachment": attachment.id,
            "executed_at": executed_at,
        }


def _target_project(code="XDST"):
    row = TMProject(code=code, name="XML target", owner="admin",
                    created_by="admin")
    db.session.add(row)
    db.session.flush()
    return row


def test_hardened_parser_rejects_dtd_external_entities_depth_and_size():
    malicious = (b'<?xml version="1.0"?><!DOCTYPE tm-results-exchange '
                 b'[<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
                 b'<tm-results-exchange version="1"><execution-results/>'
                 b'</tm-results-exchange>')
    with pytest.raises(XMLExchangeError, match="unsafe XML"):
        parse_exchange_xml(malicious)

    plain_dtd = (b'<!DOCTYPE tm-results-exchange>'
                 b'<tm-results-exchange version="1"><execution-results/>'
                 b'</tm-results-exchange>')
    with pytest.raises(XMLExchangeError, match="unsafe XML"):
        parse_exchange_xml(plain_dtd)

    deep = ['<tm-results-exchange version="1"><execution-results>']
    deep.extend("<nest>" for _ in range(70))
    deep.extend("</nest>" for _ in range(70))
    deep.append('</execution-results></tm-results-exchange>')
    deep_payload = "".join(deep).encode()
    with pytest.raises(XMLExchangeError, match="nesting-depth"):
        parse_exchange_xml(deep_payload)

    many = (b'<tm-results-exchange version="1"><execution-results>'
            + b"<x/>" * (MAX_XML_ELEMENTS + 1)
            + b'</execution-results></tm-results-exchange>')
    with pytest.raises(XMLExchangeError, match="element-count"):
        parse_exchange_xml(many)

    huge = b" " * (25 * 1024 * 1024 + 1)
    with pytest.raises(XMLExchangeError, match="size limit"):
        parse_exchange_xml(huge)

    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, "w") as archive:
        archive.writestr("attachments/same.bin", b"a")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("attachments/same.bin", b"b")
    from testorchestrator.tm.xml_format import read_xml_upload
    archive_payload = archive_bytes.getvalue()
    with pytest.raises(XMLExchangeError, match="duplicated"):
        read_xml_upload(archive_payload, "exchange.zip")


def test_schema_validation_reports_line_and_element():
    invalid = (b'<tm-results-exchange version="1">\n'
               b'  <execution-results>\n'
               b'    <result case="C" plan="P" build="B" executor="e"/>\n'
               b'  </execution-results>\n'
               b'</tm-results-exchange>')
    with pytest.raises(XMLExchangeError) as caught:
        parse_exchange_xml(invalid)
    exc = caught.value
    assert "schema" in exc.message
    assert exc.line == 3
    assert exc.element
    assert exc.errors


def test_project_archive_roundtrip_regenerates_identifiers_and_preserves_graph(app):
    ids = _rich_project(app)
    with app.app_context():
        source = db.session.get(TMProject, ids["project"])
        payload, media_type, extension = export_exchange_xml(
            source, attachment_mode="archive")
        assert media_type == "application/zip"
        assert extension == "zip"
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            assert EXCHANGE_XML_FILENAME in archive.namelist()
            assert any(name.startswith("attachments/")
                       for name in archive.namelist())
            exchange_xml = archive.read(EXCHANGE_XML_FILENAME)
            assert b'release-date="None"' not in exchange_xml

        target = _target_project()
        db.session.commit()
        uploaded, root, _xml = parse_uploaded_exchange(payload, "exchange.zip")
        report = execute_xml_import(
            target, root, uploaded.original_bytes, _admin_actor())
        db.session.flush()

        cases = TMTestCase.query.filter_by(project_id=target.id).order_by(
            TMTestCase.identifier).all()
        assert [row.identifier for row in cases] == ["XDST-TC-0001", "XDST-TC-0002"]
        first = cases[0]
        assert first.current_version == 2
        assert first.not_automatable is True
        assert first.not_automatable_reason == "requires physical device"
        assert len(first.versions) == 2
        assert first.version_row().title == UPDATED_TITLE
        assert first.version_row().steps[0].action == "log in"
        assert len(first.version_row().script_links) == 1
        assert first.version_row().script_links[0].path == "tests/login.py"
        assert len(first.version_row().keyword_links) == 1

        relation = TMTestCaseRelation.query.filter_by(project_id=target.id).one()
        assert relation.case_id == first.id
        assert relation.related_case_id == cases[1].id

        requirements = TMRequirement.query.filter_by(project_id=target.id).order_by(
            TMRequirement.identifier).all()
        assert [row.identifier for row in requirements] == [
            "XDST-REQ-0001", "XDST-REQ-0002"]
        assert requirements[0].version_row().title == "Users authenticate"
        assert TMRequirementRelation.query.filter_by(project_id=target.id).count() == 1
        link = TMReqCaseLink.query.join(
            TMRequirement, TMReqCaseLink.requirement_id == TMRequirement.id).filter(
            TMRequirement.project_id == target.id).one()
        assert link.case_id == first.id
        assert link.requirement_id == requirements[0].id

        plan = TMPlan.query.filter_by(project_id=target.id).one()
        assert plan.identifier == "XDST-PLAN-0001"
        assert len(plan.entries) == 2
        assert len(plan.builds) == 1
        assert plan.builds[0].release_date == ""
        assert len(plan.platforms) == 1
        assert TMAssignment.query.count() == 2  # source + imported in this database
        assert TMMilestone.query.filter_by(plan_id=plan.id).count() == 1

        execution = TMExecution.query.filter_by(plan_id=plan.id).one()
        assert execution.origin == TMResultOrigin.IMPORT
        assert execution.executed_at == ids["executed_at"]
        assert execution.executor == "admin"
        assert execution.duration_seconds == 19
        assert execution.corrections == 2
        assert execution.inventory_item.name == "Runner 1"
        assert execution.case_version_id == first.version_row(2).id
        execution_value = TMCustomFieldValue.query.filter_by(
            object_type="execution", object_id=execution.id).one()
        assert execution_value.value == "imported execution fact"

        copied_attachment = TMAttachment.query.filter_by(
            project_id=target.id, object_type="case", object_id=first.id).one()
        assert copied_attachment.filename == "note.txt"
        with open_stored_file(copied_attachment) as stream:
            assert stream.read() == b"hello attachment\n"
        assert copied_attachment.id != ids["attachment"]

        case_rows = [row for row in report["rows"] if row["object_type"] == "case"]
        assert {row["source"] for row in case_rows} == {"XSRC-TC-0001", "XSRC-TC-0002"}
        assert {row["target"] for row in case_rows} == {"XDST-TC-0001", "XDST-TC-0002"}
        assert report["counts"]["created"] >= 10


def test_create_new_version_conflict_policy_appends_without_rewriting_history(app):
    ids = _rich_project(app)
    with app.app_context():
        source = db.session.get(TMProject, ids["project"])
        payload, _media, _ext = export_exchange_xml(
            source, attachment_mode="none")
        case = db.session.get(TMTestCase, ids["case1"])
        before_titles = [row.title for row in case.versions]
        uploaded, root, _xml = parse_uploaded_exchange(payload, EXCHANGE_XML_FILENAME)
        report = execute_xml_import(
            source, root, None, _admin_actor(), policy="create-new-version")
        db.session.flush()
        assert case.current_version == 3
        db.session.expire(case)
        assert [row.title for row in sorted(case.versions, key=lambda row: row.version)][:2] == before_titles
        assert case.version_row(3).title == UPDATED_TITLE
        assert any(row["object_type"] == "case" and row["action"] == "changed"
                   for row in report["rows"])


def test_unmatched_results_can_be_reported_or_skipped_without_creating_rows(app, project):
    xml = (b'<tm-results-exchange version="1"><execution-results>'
           b'<result case="NO-SUCH-CASE" plan="No plan" build="No build" '
           b'status="passed" executor="runner" executed-at="2025-01-01T00:00:00Z"/>'
           b'</execution-results></tm-results-exchange>')
    with app.app_context():
        target = db.session.get(TMProject, project)
        _uploaded, root, _xml = parse_uploaded_exchange(xml, "results.xml")
        report = execute_xml_import(target, root, None, _admin_actor(),
                                    unmatched_policy="report")
        assert report["rows"][0]["action"] == "unmatched"
        assert report["warnings"]
        report = execute_xml_import(target, root, None, _admin_actor(),
                                    unmatched_policy="skip")
        assert report["rows"][-1]["action"] == "skipped"
        assert not report["warnings"]
        assert TMExecution.query.count() == 0


def _minimal_specification_xml():
    return (b'<tm-specification-exchange version="1"><specification>'
            b'<case identifier="EXT-TC-1" status="draft">'
            b'<version number="1" execution-type="manual" importance="medium">'
            b'<title>Browser import case</title><summary/><preconditions/>'
            b'<postconditions/><steps><step order="0"><action>do</action>'
            b'<expected>done</expected></step></steps></version></case>'
            b'</specification></tm-specification-exchange>')


def test_browser_preview_confirm_is_atomic_and_permission_gated(client, app, project):
    login(client, "admin")
    landing = client.get(project_url(project, "/xml-exchange"))
    assert landing.status_code == 200
    assert b"Export XML" in landing.data
    schema = client.get(project_url(project, "/xml-schema"))
    assert schema.status_code == 200
    assert b"tm-project-exchange" in schema.data
    exported = client.get(project_url(project, "/xml-export?kind=specification"))
    assert exported.status_code == 200
    assert exported.mimetype == "application/xml"
    parse_exchange_xml(exported.data)

    resp = client.post(project_url(project, "/xml-import"), data={
        "policy": "rename", "unmatched_policy": "report",
        "xmlfile": (io.BytesIO(_minimal_specification_xml()), "cases.xml")},
        content_type="multipart/form-data")
    assert resp.status_code == 200
    assert b"Confirm import" in resp.data
    with app.app_context():
        session = TMXMLImportSession.query.one()
        assert session.status == "preview"
        session_id = session.id
        assert TMTestCase.query.count() == 0

    resp = client.post(browser_confirm_url(project, session_id),
                       follow_redirects=True)
    assert resp.status_code == 200
    assert b"XML import complete" in resp.data
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        assert case.identifier == "XCH-TC-0001"
        assert case.version_row().title == "Browser import case"
        row = db.session.get(TMXMLImportSession, session_id)
        assert row.status == "applied"
        assert "created" in json.loads(row.report_json)["counts"]

    # Terminal sessions cannot be applied a second time.
    resp = client.post(browser_confirm_url(project, session_id),
                       follow_redirects=True)
    assert b"already completed" in resp.data
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=project).count() == 1

    with app.app_context():
        row = db.session.get(TMProject, project)
        row.visibility = TMVisibility.INTERNAL
        db.session.commit()
    login(client, "tester")
    assert client.get(project_url(project, "/xml-exchange")).status_code == 403


def test_browser_confirm_failure_is_atomic_and_marks_session_failed(client, app, project):
    login(client, "admin")
    invalid = (b'<tm-specification-exchange version="1"><specification>'
               b'<case identifier="GOOD-1" status="draft"><version number="1" execution-type="manual" importance="medium">'
               b'<title>Valid first</title><steps/></version></case>'
               b'<case identifier="BAD-1" status="draft"><version number="1" execution-type="not-a-type" importance="medium">'
               b'<title>Invalid second</title><steps/></version></case>'
               b'</specification></tm-specification-exchange>')
    resp = client.post(project_url(project, "/xml-import"), data={
        "xmlfile": (io.BytesIO(invalid), "bad.xml")},
        content_type="multipart/form-data")
    assert resp.status_code == 200
    with app.app_context():
        session = TMXMLImportSession.query.one()
        session_id = session.id
    resp = client.post(browser_confirm_url(project, session_id),
                       follow_redirects=True)
    assert resp.status_code == 200
    assert b"nothing was imported" in resp.data
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=project).count() == 0
        row = db.session.get(TMXMLImportSession, session_id)
        assert row.status == "failed"
        assert "invalid execution type" in row.error


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="xml tests",
                     token_hash=TMAPIToken.digest(secret),
                     expires_at=utcnow() + timedelta(days=7))
    db.session.add(row)
    db.session.commit()
    return secret


def test_api_schema_export_mapping_profile_foreign_import_and_openapi(client, app, project):
    with app.app_context():
        secret = _token()
    auth = {"Authorization": f"Bearer {secret}"}

    schema = client.get("/tm/api/v1/xml-exchange/schema", headers=auth)
    assert schema.status_code == 200
    assert "tm-project-exchange" in schema.get_json()["schema"]

    exported = client.get(api_project_url(project, "/xml-export?kind=specification"),
                          headers=auth)
    assert exported.status_code == 200
    export_body = exported.get_json()
    assert export_body["encoding"] == "base64"
    parse_exchange_xml(base64.b64decode(export_body["content_base64"]))

    profile_response = client.post(
        api_project_url(project, "/xml-mapping-profiles"), headers=auth,
        json={"name": "Foreign cases", "target_type": "cases",
              "item_element": "//testcase",
              "mapping_json": {"title": "name", "identifier": "@id",
                               "steps": "steps"}})
    assert profile_response.status_code == 201
    profile_id = profile_response.get_json()["id"]

    foreign = (b'<tests><testcase id="F-1"><name>Foreign login</name>'
               b'<steps>open | shown</steps></testcase></tests>')
    staged = client.post(api_project_url(project, "/xml-imports"), headers=auth,
                         json={"filename": "foreign.xml",
                               "content_base64": base64.b64encode(foreign).decode(),
                               "mapping_profile_id": profile_id,
                               "policy": "rename"})
    assert staged.status_code == 201
    staged_body = staged.get_json()
    assert staged_body["status"] == "preview"
    assert staged_body["format_kind"] == "specification"
    assert staged_body["payload_kind"] == "xml"

    # Editing the reusable profile after preview must not change the exact
    # transformation snapshot that is confirmed.
    with app.app_context():
        profile = db.session.get(TMXMLMappingProfile, profile_id)
        profile.mapping_json = json.dumps({"title": "missing"})
        db.session.commit()

    confirmed = client.post(api_confirm_url(staged_body["id"]),
                            headers=auth)
    assert confirmed.status_code == 200
    assert confirmed.get_json()["status"] == "applied"
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        assert case.version_row().title == "Foreign login"
        assert case.version_row().steps[0].action == "open"

    document = client.get("/tm/api/v1/openapi.json", headers=auth).get_json()
    assert "/projects/{project_id}/xml-export" in document["paths"]
    assert "/projects/{project_id}/xml-imports" in document["paths"]
    assert "/projects/{project_id}/xml-mapping-profiles" in document["paths"]


def test_result_intake_contract_does_not_accept_import_origin(client, app):
    ids = _rich_project(app)
    with app.app_context():
        secret = _token()
    auth = {"Authorization": f"Bearer {secret}"}
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=auth,
                           json={"case_id": ids["case1"],
                                 "build_id": ids["build"],
                                 "status": "passed", "origin": "import"})
    assert response.status_code == 400
    assert "manual or automated" in response.get_json()["error"]["message"]


def test_mapping_profile_validation_rejects_arbitrary_xpath(app, project):
    with app.app_context():
        from testorchestrator.tm.xml_mapping import validate_mapping_profile_payload
        with pytest.raises(XMLExchangeError, match="safe element"):
            validate_mapping_profile_payload({
                "name": "unsafe", "target_type": "cases",
                "item_element": "//case[contains(title,'x')]",
                "mapping_json": {"title": "title"}})
        with pytest.raises(XMLExchangeError, match="required product field"):
            validate_mapping_profile_payload({
                "name": "incomplete", "target_type": "cases",
                "item_element": "//case",
                "mapping_json": {"summary": "summary"}})

        from testorchestrator.tm.xml_mapping import transform_foreign_xml
        from testorchestrator.tm.xml_models import TMXMLMappingProfile
        profile = TMXMLMappingProfile(
            project_id=project, name="reqs", target_type="requirements",
            item_element="//req",
            mapping_json=json.dumps({"title": "name", "group": "group"}))
        canonical = transform_foreign_xml(
            b'<foreign><req><name>Requirement one</name><group>Security</group></req></foreign>',
            profile)
        root = parse_exchange_xml(canonical)
        group = root.find("requirement-specifications/specification/group")
        requirement = root.find("requirement-specifications/specification/requirement")
        assert group.get("name") == "Security"
        assert requirement.get("group-key") == group.get("key")
