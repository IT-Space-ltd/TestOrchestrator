"""Focused GX electronic-signature regression tests."""

import base64
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from testorchestrator import modules
from testorchestrator.execution import (CaseStatus, DiscoveredItem, Execution,
                                        ExecutionState, GitBinding, Outcome,
                                        Project as TOProject, Release, TestResult)
from testorchestrator.execution import utcnow as execution_utcnow
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, ElectronicSignature, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.intake_svc import IntakeError, project_to_execution
from testorchestrator.tm.link_models import TMProjectLink
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMMainStatus, TMPlan,
                                        TMPlanEntry, TMPlanStatus, TMProject,
                                        TMProjectStatus,
                                        TMRequirement, TMRequirementStatus,
                                        TMRequirementVersion, TMStep, TMSuite, TMTestCase,
                                        TMTestCaseVersion, tm_set_setting, utcnow)
from testorchestrator.tm.signatures import case_version_content_hash
from tests.conftest import login

PASSWORD = "TestPassword-12345"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        tm_set_setting("review.require_approved", "0")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        db.session.commit()
        modules.invalidate_cache()


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="signature tests",
        token_hash=TMAPIToken.digest(secret), read_only=False,
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _case(project, title="Signed case", status=TMMainStatus.DRAFT):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      status=status, created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title, summary="summary",
        author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    db.session.add(TMStep(version_id=version.id, order=0,
                          action="do", expected="done"))
    db.session.flush()
    return case, version


@pytest.fixture
def case_scenario(app):
    with app.app_context():
        project = TMProject(code="SIG", name="Signatures", owner="admin",
                            created_by="admin")
        project.opt_sign_case_approval = True
        db.session.add(project)
        db.session.flush()
        case, version = _case(project, status=TMMainStatus.IN_REVIEW)
        db.session.commit()
        return {"project": project.id, "case": case.id,
                "version": version.id}


def _execution_scenario(app, *, sign_recording=True, sign_correction=True):
    with app.app_context():
        project = TMProject(code="SIGX", name="Signature executions",
                            owner="admin", created_by="admin")
        project.opt_sign_result_recording = sign_recording
        project.opt_sign_result_correction = sign_correction
        db.session.add(project)
        db.session.flush()
        case, version = _case(project, status=TMMainStatus.APPROVED)
        plan = TMPlan(project_id=project.id, identifier="SIGX-PLAN-1",
                      name="Signed execution plan", status=TMPlanStatus.ACTIVE,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id, position=0)
        build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
        db.session.add_all([entry, build])
        db.session.commit()
        return {"project": project.id, "case": case.id, "plan": plan.id,
                "build": build.id, "version": version.id}


def _transition_case(client, ids, password=None):
    data = {"action": "approve", "comment": "approval",
            "reason": "signature test approval"}
    if password is not None:
        data["signature_password"] = password
        data["signature_comment"] = "approved for release"
    return client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/transition",
        data=data)


def test_case_approval_requires_fresh_password_and_creates_bound_signature(
        client, app, case_scenario):
    login(client, "admin")

    response = _transition_case(client, case_scenario)
    assert response.status_code == 302
    with app.app_context():
        case = db.session.get(TMTestCase, case_scenario["case"])
        assert case.status == TMMainStatus.IN_REVIEW
        assert ElectronicSignature.query.count() == 0
        failure = AuditEvent.query.filter_by(
            event="audit.signature_failed").one()
        assert "password is required" in failure.detail

    response = _transition_case(client, case_scenario, password="wrong-password")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, case_scenario["case"]).status == \
            TMMainStatus.IN_REVIEW
        assert ElectronicSignature.query.count() == 0
        assert AuditEvent.query.filter_by(
            event="audit.signature_failed").count() == 2

    response = _transition_case(client, case_scenario, password=PASSWORD)
    assert response.status_code == 302
    with app.app_context():
        case = db.session.get(TMTestCase, case_scenario["case"])
        assert case.status == TMMainStatus.APPROVED
        row = ElectronicSignature.query.one()
        version = case.version_row()
        assert row.signer_username == "admin"
        assert row.signer_printed_name
        assert row.meaning == "Approved"
        assert row.action == "case_approval"
        assert row.comment == "approved for release"
        assert row.object_type == "case"
        assert row.object_id == case.id
        assert row.object_version == str(version.version)
        assert row.object_identifier == case.identifier
        assert row.content_hash == case_version_content_hash(version)
        assert row.auth_method == "local"
        applied = AuditEvent.query.filter_by(
            event="audit.signature_applied").one()
        assert "Approved" in applied.detail

        from lxml import etree
        from testorchestrator.tm.xml_export import export_exchange_xml
        project = db.session.get(TMProject, case_scenario["project"])
        payload, _media_type, _extension = export_exchange_xml(
            project, kind="specification", attachment_mode="none")
        nodes = etree.XML(payload).xpath("//case/version/signatures/signature")
        assert len(nodes) == 1
        assert nodes[0].get("meaning") == "Approved"

        # Evidence is immutable at the database barrier, not only by service
        # convention. The failed direct mutation must roll back cleanly.
        row.comment = "tampered"
        with pytest.raises(IntegrityError):
            db.session.flush()
        db.session.rollback()


def test_signed_case_survives_bulk_and_suite_cascade_delete(client, app,
                                                            case_scenario):
    login(client, "admin")
    response = _transition_case(client, case_scenario, password=PASSWORD)
    assert response.status_code == 302
    with app.app_context():
        project = db.session.get(TMProject, case_scenario["project"])
        case = db.session.get(TMTestCase, case_scenario["case"])
        suite = TMSuite(project_id=project.id, name="signed evidence")  # noqa: E501
        db.session.add(suite)
        db.session.flush()
        case.suite_id = suite.id
        db.session.commit()
        suite_id = suite.id

    response = client.post(
        f"/tm/projects/{case_scenario['project']}/spec/bulk",
        data={"operation": "delete", "case_ids": [case_scenario["case"]],
              "reason": "bulk delete signed evidence"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, case_scenario["case"]) is not None

    response = client.post(
        f"/tm/projects/{case_scenario['project']}/suites/{suite_id}/delete",
        data={"with_contents": "1",
              "reason": "suite cascade signed evidence"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, case_scenario["case"]) is not None
        assert db.session.get(TMSuite, suite_id) is not None
        assert ElectronicSignature.query.filter_by(
            object_type="case", object_id=case_scenario["case"]).count() == 1


def test_browser_requirement_approval_persists_signature_atomically(
        client, app):
    """The common Draft→Valid edit changes no content and therefore does not
    copy the requirement version. It must still persist the signature in the
    same committed transaction as the approval."""
    with app.app_context():
        project = TMProject(code="SIGR", name="Requirement signatures",
                            owner="admin", created_by="admin")
        project.opt_sign_requirement_approval = True
        db.session.add(project)
        db.session.flush()
        req = TMRequirement(
            project_id=project.id, identifier="SIGR-REQ-1",
            status=TMRequirementStatus.DRAFT, created_by="admin")
        db.session.add(req)
        db.session.flush()
        version = TMRequirementVersion(
            requirement_id=req.id, version=1, title="Sign me",
            description="approval candidate", author="admin",
            change_note="initial")
        db.session.add(version)
        db.session.commit()
        project_id, req_id = project.id, req.id

    login(client, "admin")
    # Prime the workspace-remembering after-request hook through the normal
    # edit-page navigation. Otherwise that unrelated hook can accidentally
    # commit the pending signature and mask the route's transaction boundary.
    get_response = client.get(
        f"/tm/projects/{project_id}/requirements/{req_id}/edit")
    assert get_response.status_code == 200
    response = client.post(
        f"/tm/projects/{project_id}/requirements/{req_id}/edit",
        data={"title": "Sign me", "type": "functional", "status": "valid",
              "priority": "medium", "owner": "", "external_ref": "",
              "description": "approval candidate",
              "signature_password": PASSWORD,
              "signature_comment": "requirement approved"})
    assert response.status_code == 302

    with app.app_context():
        req = db.session.get(TMRequirement, req_id)
        assert req.status == TMRequirementStatus.VALID
        row = ElectronicSignature.query.filter_by(
            object_type="requirement", object_id=req_id).one()
        assert row.action == "requirement_approval"
        assert row.object_version == "1"
        assert row.comment == "requirement approved"


def test_failed_signing_attempts_count_toward_login_lockout(
        client, app, case_scenario):
    login(client, "admin")
    for _ in range(5):
        response = _transition_case(client, case_scenario,
                                    password="wrong-password")
        assert response.status_code == 302

    response = _transition_case(client, case_scenario, password=PASSWORD)
    assert response.status_code == 302
    with app.app_context():
        case = db.session.get(TMTestCase, case_scenario["case"])
        assert case.status == TMMainStatus.IN_REVIEW
        assert ElectronicSignature.query.count() == 0
        failures = AuditEvent.query.filter_by(
            event="audit.signature_failed").all()
        assert len(failures) == 6
        assert "too many failed signing attempts" in failures[-1].detail


def test_api_signed_result_correction_supersedes_without_altering_original(
        client, app):
    ids = _execution_scenario(app)
    with app.app_context():
        headers = _token()

    payload = {"case_id": ids["case"], "build_id": ids["build"],
               "status": "failed", "notes": "initial failure",
               "steps": [{"position": 0, "status": "failed",
                          "actual": "broken"}]}
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=headers, json=payload)
    assert response.status_code == 401
    assert "password is required" in response.get_json()["error"]["message"]
    with app.app_context():
        assert TMExecution.query.count() == 0

    payload["signature_password"] = PASSWORD
    payload["signature_comment"] = "witnessed execution"
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=headers, json=payload)
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    original_id = body["id"]
    assert body["signatures"][0]["meaning"] == "Verified"
    assert body["signatures"][0]["action"] == "result_recording"
    assert body["signatures"][0]["comment"] == "witnessed execution"
    original_hash = body["signatures"][0]["content_hash"]

    response = client.patch(f"/tm/api/v1/executions/{original_id}",
                            headers=headers, json={
                                "status": "passed", "notes": "passed after rerun",
                                "reason": "defect was fixed and rerun",
                                "signature_password": PASSWORD,
                                "signature_comment": "correction verified"})
    assert response.status_code == 200, response.get_json()
    correction = response.get_json()
    assert correction["id"] != original_id
    assert correction["status"] == "passed"
    assert correction["signatures"][0]["action"] == "result_correction"

    with app.app_context():
        original = db.session.get(TMExecution, original_id)
        assert original.status.value == "failed"
        assert original.notes == "initial failure"
        original_signatures = ElectronicSignature.query.filter_by(
            object_type="execution", object_id=original_id).all()
        assert len(original_signatures) == 1
        assert original_signatures[0].content_hash == original_hash
        correction_signatures = ElectronicSignature.query.filter_by(
            object_type="execution", object_id=correction["id"]).all()
        assert len(correction_signatures) == 1
        assert correction_signatures[0].meaning == "Verified"
        assert correction_signatures[0].comment == "correction verified"

    response = client.delete(
        f"/tm/api/v1/executions/{original_id}?reason=must%20remain%20visible",
        headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "signed_result_immutable"

    login(client, "admin")
    response = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute"
        f"?print=1&build={ids['build']}")
    assert response.status_code == 200
    printout = response.get_data(as_text=True)
    correction_signature = correction_signatures[0]
    assert "Verified" in printout
    assert correction_signature.signer_printed_name in printout
    assert correction_signature.signed_at.strftime("%Y-%m-%d") in printout
    assert correction_signature.signed_at.strftime("%H:%M:%S") in printout

    response = client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/delete",
        data={"reason": "remove signed result case evidence"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, ids["case"]) is not None
        assert db.session.get(TMExecution, original_id) is not None


def test_xml_results_export_carries_signature_evidence(client, app):
    ids = _execution_scenario(app)
    with app.app_context():
        headers = _token()
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=headers, json={
                               "case_id": ids["case"], "build_id": ids["build"],
                               "status": "passed",
                               "signature_password": PASSWORD})
    assert response.status_code == 201, response.get_json()

    with app.app_context():
        from lxml import etree
        from testorchestrator.tm.xml_export import export_exchange_xml
        project = db.session.get(TMProject, ids["project"])
        payload, media_type, extension = export_exchange_xml(
            project, kind="results", attachment_mode="none")
        assert media_type == "application/xml"
        assert extension == "xml"
        root = etree.XML(payload)
        nodes = root.xpath("//result/signatures/signature")
        assert len(nodes) == 1
        assert nodes[0].get("meaning") == "Verified"
        assert nodes[0].get("signer-username") == "admin"
        assert len(nodes[0].get("content-hash")) == 64


def test_signed_plan_content_is_immutable_in_browser_and_rest(client, app):
    ids = _execution_scenario(app, sign_recording=False,
                              sign_correction=False)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        project.opt_sign_plan_approval = True
        plan = db.session.get(TMPlan, ids["plan"])
        plan.status = TMPlanStatus.DRAFT
        db.session.commit()
        headers = _token()

    response = client.patch(f"/tm/api/v1/plans/{ids['plan']}", headers=headers,
                            json={"status": "active",
                                  "reason": "activate signed test plan",
                                  "signature_password": PASSWORD})
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        signature = ElectronicSignature.query.filter_by(
            object_type="plan", object_id=ids["plan"]).one()
        assert signature.action == "plan_approval"
        assert signature.object_version == "active"
        signed_name = db.session.get(TMPlan, ids["plan"]).name

    response = client.patch(f"/tm/api/v1/plans/{ids['plan']}", headers=headers,
                            json={"name": "tampered signed plan"})
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "signed_record_immutable"

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/edit",
        data={"name": "browser tampered", "description": "changed",
              "planned_start": "", "planned_end": "", "owner": "admin"})
    assert response.status_code == 302
    with app.app_context():
        plan = db.session.get(TMPlan, ids["plan"])
        assert plan.name == signed_name
        assert plan.description != "changed"
        extra_case, extra_version = _case(
            db.session.get(TMProject, ids["project"]))
        db.session.commit()
        extra_case_id, extra_version_id = extra_case.id, extra_version.id

    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/entries",
                           headers=headers,
                           json={"case_id": extra_case_id,
                                 "pinned_version_id": extra_version_id})
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "signed_record_immutable"

    response = client.delete(
        f"/tm/api/v1/plans/{ids['plan']}?reason=signed%20evidence%20removal",
        headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "signed_record_immutable"
    with app.app_context():
        assert db.session.get(TMPlan, ids["plan"]) is not None
        assert TMPlanEntry.query.filter_by(
            plan_id=ids["plan"], case_id=extra_case_id).count() == 0
        project = db.session.get(TMProject, ids["project"])
        project.status = TMProjectStatus.ARCHIVED
        db.session.commit()

    response = client.delete(
        f"/tm/api/v1/projects/{ids['project']}?confirm_code=SIGX"
        "&reason=signed%20project%20evidence",
        headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "signed_record_immutable"
    with app.app_context():
        assert db.session.get(TMProject, ids["project"]) is not None


def test_signed_build_content_is_immutable_and_cannot_be_hard_deleted(
        client, app):
    ids = _execution_scenario(app, sign_recording=False,
                              sign_correction=False)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        project.opt_sign_build_closure = True
        db.session.commit()
        headers = _token()

    response = client.patch(f"/tm/api/v1/builds/{ids['build']}",
                            headers=headers,
                            json={"state": "closed",
                                  "reason": "close signed test build",
                                  "signature_password": PASSWORD})
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        signature = ElectronicSignature.query.filter_by(
            object_type="build", object_id=ids["build"]).one()
        assert signature.action == "build_closure"
        assert signature.object_version == "closed"
        signed_name = db.session.get(TMBuild, ids["build"]).name

    for payload in ({"name": "tampered build"},
                    {"active": False},
                    {"product_version": "9.9.9"}):
        response = client.patch(f"/tm/api/v1/builds/{ids['build']}",
                                headers=headers, json=payload)
        assert response.status_code == 409, payload
        assert response.get_json()["error"]["kind"] == \
            "signed_record_immutable"
    with app.app_context():
        build = db.session.get(TMBuild, ids["build"])
        assert build.name == signed_name
        assert build.active is True
        assert build.product_version == ""

    response = client.delete(
        f"/tm/api/v1/builds/{ids['build']}?reason=signed%20evidence%20removal",
        headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "signed_record_immutable"
    with app.app_context():
        assert db.session.get(TMBuild, ids["build"]) is not None


def test_automatic_plan_completion_baseline_uses_configured_signature(
        client, app):
    ids = _execution_scenario(app, sign_recording=False,
                              sign_correction=False)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        project.opt_auto_baselines = True
        project.opt_sign_baseline_creation = True
        db.session.commit()
        headers = _token()

    payload = {"status": "completed", "reason": "complete signed baseline plan"}
    response = client.patch(f"/tm/api/v1/plans/{ids['plan']}",
                            headers=headers, json=payload)
    assert response.status_code == 401
    with app.app_context():
        assert db.session.get(TMPlan, ids["plan"]).status == TMPlanStatus.ACTIVE

    payload["signature_password"] = PASSWORD
    payload["signature_comment"] = "baseline witnessed"
    response = client.patch(f"/tm/api/v1/plans/{ids['plan']}",
                            headers=headers, json=payload)
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        from testorchestrator.tm.baseline_models import TMBaseline
        baseline = TMBaseline.query.filter_by(plan_id=ids["plan"]).one()
        assert baseline.automatic is True
        signature = ElectronicSignature.query.filter_by(
            object_type="baseline", object_id=baseline.id).one()
        assert signature.action == "baseline_creation"
        assert signature.meaning == "Approved"
        assert signature.comment == "baseline witnessed"
        assert signature.content_hash
        failure = AuditEvent.query.filter_by(
            event="audit.signature_failed").first()
        assert failure is not None
        assert failure.object_id == ids["plan"]


def test_automatic_build_close_baseline_uses_configured_signature(client, app):
    ids = _execution_scenario(app, sign_recording=False,
                              sign_correction=False)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        project.opt_auto_baselines = True
        project.opt_sign_baseline_creation = True
        db.session.commit()
        headers = _token()

    response = client.patch(
        f"/tm/api/v1/builds/{ids['build']}", headers=headers,
        json={"state": "closed", "reason": "close signed baseline build",
              "signature_password": PASSWORD,
              "signature_comment": "build baseline witnessed"})
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        from testorchestrator.tm.baseline_models import TMBaseline
        baseline = TMBaseline.query.filter_by(plan_id=ids["plan"]).one()
        assert baseline.automatic is True
        signature = ElectronicSignature.query.filter_by(
            object_type="baseline", object_id=baseline.id).one()
        assert signature.action == "baseline_creation"
        assert signature.comment == "build baseline witnessed"


def test_xml_result_import_requires_and_binds_result_signature(client, app):
    ids = _execution_scenario(app)
    xml = (
        '<tm-results-exchange version="1"><execution-results>'
        '<result case="SIGX-TC-0001" plan="SIGX-PLAN-1" build="build 1" '
        'status="passed" executor="runner" '
        'executed-at="2026-01-01T00:00:00Z" />'
        '</execution-results></tm-results-exchange>').encode("utf-8")
    with app.app_context():
        headers = _token()
    response = client.post(
        f"/tm/api/v1/projects/{ids['project']}/xml-imports", headers=headers,
        json={"filename": "results.xml",
              "content_base64": base64.b64encode(xml).decode("ascii")})
    assert response.status_code == 201, response.get_json()
    session_id = response.get_json()["id"]

    response = client.post(f"/tm/api/v1/xml-imports/{session_id}/confirm",
                           headers=headers, json={})
    assert response.status_code == 401
    with app.app_context():
        assert TMExecution.query.count() == 0
        failure = AuditEvent.query.filter_by(
            event="audit.signature_failed").one()
        assert failure.object_type == "xml_import_session"
        assert failure.object_id == session_id

    response = client.post(
        f"/tm/api/v1/xml-imports/{session_id}/confirm", headers=headers,
        json={"signature_password": PASSWORD,
              "signature_comment": "imported result witnessed"})
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        execution = TMExecution.query.one()
        signature = ElectronicSignature.query.filter_by(
            object_type="execution", object_id=execution.id).one()
        assert signature.action == "result_recording"
        assert signature.meaning == "Verified"
        assert signature.comment == "imported result witnessed"


def _intake_signature_world(app):
    with app.app_context():
        tm = TMProject(code="SGI", name="Signed intake", owner="admin",
                       created_by="admin")
        tm.opt_sign_result_recording = True
        to = TOProject(name="Signed intake automation", description="")
        db.session.add_all([tm, to])
        db.session.flush()
        binding = GitBinding(project_id=to.id, name="repo", url="/tmp/repo",
                             ref="main")
        db.session.add(binding)
        db.session.flush()
        item = DiscoveredItem(project_id=to.id, binding_id=binding.id,
                              sha="abc123", kind="case",
                              path="tests/test_signed.py",
                              name="test_signed")
        release = Release(project_id=to.id, name="Release", status="in_progress")
        db.session.add_all([item, release])
        case = TMTestCase(project_id=tm.id, identifier="SGI-TC-0001",
                          status=TMMainStatus.APPROVED, created_by="admin")
        tm.tc_seq = 1
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1,
                                    title="Signed automated case",
                                    author="admin")
        plan = TMPlan(project_id=tm.id, identifier="SGI-PLAN-0001",
                      name="Signed intake plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin")
        db.session.add_all([version, plan])
        db.session.flush()
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id, position=1)
        build = TMBuild(plan_id=plan.id, name="Build 1", created_by="admin")
        db.session.add_all([entry, build])
        db.session.flush()
        finished = execution_utcnow()
        execution = Execution(
            project_id=to.id, release_id=release.id,
            state=ExecutionState.COMPLETED, outcome=Outcome.PASSED,
            started_at=finished - timedelta(minutes=1), finished_at=finished)
        db.session.add(execution)
        db.session.flush()
        result = TestResult(
            execution_id=execution.id, case_ref="tests/test_signed.py",
            case_name="test_signed", classname="tests.test_signed",
            status=CaseStatus.PASSED, duration_s=1.0, attempt=1)
        db.session.add(result)
        db.session.flush()
        link = TMProjectLink(
            tm_project_id=tm.id, to_project_id=to.id, state="active",
            active_tm_key=tm.id, active_to_key=to.id, created_by="admin")
        db.session.add(link)
        db.session.flush()
        from testorchestrator.tm.link_models import TMObjectLink
        db.session.add(TMObjectLink(
            project_link_id=link.id, kind="case", tm_object_type="case",
            tm_object_id=case.id, to_object_type="discovered_item",
            to_object_id=item.id, state="active", created_by="admin"))
        db.session.commit()
        return {"tm": tm.id, "to": to.id, "case": case.id,
                "plan": plan.id, "build": build.id, "execution": execution.id,
                "result": result.id}


def test_automated_result_intake_is_signed_or_refused_and_never_rewrites_signed_rows(
        client, app):
    ids = _intake_signature_world(app)
    with app.app_context():
        link = TMProjectLink.query.filter_by(tm_project_id=ids["tm"]).one()
        execution = db.session.get(Execution, ids["execution"])
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build"])
        with pytest.raises(IntakeError, match="electronic signature"):
            project_to_execution(link, execution, plan, build,
                                 actor="Arktos Firn", mode="automatic")
        db.session.rollback()
        assert TMExecution.query.count() == 0

    login(client, "admin")
    target = f"{ids['plan']}:{ids['build']}"
    response = client.post(
        f"/tm/projects/{ids['tm']}/links/intake/publish",
        data={"execution_id": ids["execution"], "target": target},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert TMExecution.query.count() == 0
        failure = AuditEvent.query.filter_by(
            event="audit.signature_failed").one()
        assert failure.object_id == ids["plan"]

    response = client.post(
        f"/tm/projects/{ids['tm']}/links/intake/publish",
        data={"execution_id": ids["execution"], "target": target,
              "signature_password": PASSWORD,
              "signature_comment": "automated result witnessed"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        original = TMExecution.query.one()
        original_id = original.id
        signature = ElectronicSignature.query.filter_by(
            object_type="execution", object_id=original_id).one()
        assert signature.action == "result_recording"
        assert signature.comment == "automated result witnessed"
        assert original.status.value == "passed"
        result = db.session.get(TestResult, ids["result"])
        result.status = CaseStatus.FAILED
        db.session.commit()

    response = client.post(
        f"/tm/projects/{ids['tm']}/links/intake/publish",
        data={"execution_id": ids["execution"], "target": target,
              "signature_password": PASSWORD}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        rows = TMExecution.query.order_by(TMExecution.sequence).all()
        assert len(rows) == 2
        assert rows[0].id == original_id
        assert rows[0].status.value == "passed"
        assert rows[1].status.value == "failed"
        assert rows[1].corrections == rows[0].corrections + 1
        assert rows[1].automation_key == rows[0].automation_key
        assert ElectronicSignature.query.filter_by(
            object_type="execution", object_id=rows[0].id).count() == 1
        assert ElectronicSignature.query.filter_by(
            object_type="execution", object_id=rows[1].id).count() == 1
        correction_audit = AuditEvent.query.filter_by(
            object_type="execution_result", object_id=rows[1].id,
            event="tm.execution.corrected").one()
        assert "authoritative automated source data changed" in             correction_audit.reason
