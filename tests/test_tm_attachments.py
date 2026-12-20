"""Main spec §7.12 + delta ATT-01 attachment baseline."""

import hashlib
import io
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.attachment_models import (
    TMAttachment, attachment_file_path)
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import (TMExecution, TMExecutionStep,
                                             TMResultStatus)
from testorchestrator.tm.models import (
    TMBuild, TMBuildState, TMMemberPlan, TMPlan, TMPlanEntry, TMPlanStatus,
    TMProject, TMProjectMember, TMRequirement, TMRequirementVersion, TMStep,
    TMSuite, TMTestCase, TMTestCaseVersion, tm_set_setting)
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
        p = TMProject(code="ATT", name="AttachmentProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def _upload(client, project_id, object_type, object_id, data=b"hello\n",
            filename="note.txt", description="", follow=True):
    return client.post(
        f"/tm/projects/{project_id}/attachments/{object_type}/{object_id}/upload",
        data={"file": (io.BytesIO(data), filename, "text/plain"),
              "description": description},
        content_type="multipart/form-data", follow_redirects=follow)


def _make_case(app, project_id, with_step=True):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id, created_by="admin")
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1,
                                    title="Attachable case", author="admin")
        db.session.add(version)
        db.session.flush()
        step = None
        if with_step:
            step = TMStep(version_id=version.id, order=0, action="open",
                          expected="opened")
            db.session.add(step)
        db.session.commit()
        return {"case": case.id, "version": version.id,
                "step": step.id if step else None,
                "identifier": case.identifier}


def _make_plan_execution(app, project_id, case_id, version_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        plan = TMPlan(project_id=project_id, name="Attachment plan",
                      status=TMPlanStatus.ACTIVE, created_by="admin")
        plan.identifier = project.next_identifier("PLAN")
        db.session.add(plan)
        db.session.flush()
        entry = TMPlanEntry(plan_id=plan.id, case_id=case_id,
                            pinned_version_id=version_id)
        build = TMBuild(plan_id=plan.id, name="build-1", state=TMBuildState.OPEN,
                        created_by="admin")
        db.session.add_all([entry, build])
        db.session.flush()
        execution = TMExecution(
            plan_id=plan.id, case_id=case_id, build_id=build.id,
            case_version_id=version_id, status=TMResultStatus.PASSED,
            executor="tester", notes="run")
        db.session.add(execution)
        db.session.flush()
        execution_step = TMExecutionStep(
            execution_id=execution.id, position=0,
            status=TMResultStatus.PASSED, actual="opened")
        db.session.add(execution_step)
        db.session.commit()
        return {"plan": plan.id, "entry": entry.id, "build": build.id,
                "execution": execution.id, "execution_step": execution_step.id}


def test_case_upload_sniffs_magic_downloads_safely_and_audits(
        client, app, project):
    ids = _make_case(app, project)
    resp = _upload(client, project, "case", ids["case"], data=PNG_BYTES,
                   filename="not-really.txt", description="screen capture")
    assert resp.status_code == 200

    with app.app_context():
        attachment = TMAttachment.query.one()
        assert attachment.object_type == "case"
        assert attachment.content_type == "image/png"  # magic bytes win
        assert attachment.filename == "not-really.txt"
        assert attachment.size_bytes == len(PNG_BYTES)
        assert attachment.checksum_sha256 == hashlib.sha256(
            PNG_BYTES).hexdigest()
        assert attachment.uploaded_by == "admin"
        assert attachment_file_path(attachment).is_file()
        assert Path(app.instance_path).resolve() in \
            attachment_file_path(attachment).resolve().parents
        aid = attachment.id

    page = client.get(f"/tm/projects/{project}/cases/{ids['case']}") \
        .get_data(as_text=True)
    assert "not-really.txt" in page
    assert "Thumbnail of not-really.txt" in page

    download = client.get(f"/tm/projects/{project}/attachments/{aid}/download")
    assert download.status_code == 200
    assert download.data == PNG_BYTES
    assert "attachment" in download.headers.get("Content-Disposition", "")
    assert download.headers.get("X-Content-Type-Options") == "nosniff"
    thumbnail = client.get(
        f"/tm/projects/{project}/attachments/{aid}/thumbnail")
    assert thumbnail.status_code == 200
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="tm.attachment.uploaded").count() == 1


def test_upload_rejects_executables_unknown_types_and_size_limit(
        client, app, project):
    ids = _make_case(app, project)
    resp = _upload(client, project, "case", ids["case"], data=b"MZ\x90\x00",
                   filename="renamed.txt")
    assert "Executable or active browser content" in resp.get_data(as_text=True)
    resp = _upload(client, project, "case", ids["case"],
                   data=b"\x00\x01\x02\x03", filename="blob.bin")
    assert "not allowed" in resp.get_data(as_text=True)
    with app.app_context():
        assert TMAttachment.query.count() == 0
        tm_set_setting("attachment.max_bytes", "5")
        db.session.commit()
    resp = _upload(client, project, "case", ids["case"], data=b"123456",
                   filename="too-large.txt")
    assert "maximum size" in resp.get_data(as_text=True)
    resp = _upload(client, project, "case", ids["case"], data=b"12345",
                   filename="small.txt")
    assert "uploaded" in resp.get_data(as_text=True)
    with app.app_context():
        assert TMAttachment.query.count() == 1

    resp = client.post("/tm/settings/attachments", data={
        "reason": "test configuration change",
        "action": "settings", "allowed_types": "text/plain, image/*",
        "max_mib": "1", "evidence_retention_days": "30"},
        follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="tm.attachments.settings").count() == 1
    resp = _upload(client, project, "case", ids["case"], data=b"MZ\x90\x00",
                   filename="still-not-allowed.txt")
    assert "Executable or active browser content" in resp.get_data(as_text=True)


def test_suite_and_supported_object_types_render_and_scope_to_project(
        client, app, project):
    ids = _make_case(app, project)
    with app.app_context():
        suite = TMSuite(project_id=project, name="Evidence suite")
        db.session.add(suite)
        db.session.flush()
        requirement = TMRequirement(project_id=project,
                                    identifier="ATT-REQ-0001")
        db.session.add(requirement)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=requirement.id, version=1, title="Requirement"))
        db.session.commit()
        suite_id, requirement_id = suite.id, requirement.id
    execution_ids = _make_plan_execution(
        app, project, ids["case"], ids["version"])

    targets = [
        ("suite", suite_id), ("case", ids["case"]), ("step", ids["step"]),
        ("requirement", requirement_id), ("plan", execution_ids["plan"]),
        ("build", execution_ids["build"]),
        ("execution", execution_ids["execution"]),
        ("execution_step", execution_ids["execution_step"]),
    ]
    for index, (object_type, object_id) in enumerate(targets):
        filename = f"{object_type}-{index}.txt"
        resp = _upload(client, project, object_type, object_id,
                       data=f"{object_type} evidence".encode(),
                       filename=filename)
        assert resp.status_code == 200, object_type
        manager = client.get(
            f"/tm/projects/{project}/attachments/{object_type}/{object_id}")
        assert filename in manager.get_data(as_text=True)
    with app.app_context():
        assert TMAttachment.query.count() == len(targets)
        assert {row.object_type for row in TMAttachment.query.all()} == \
            {kind for kind, _oid in targets}

    spec_page = client.get(f"/tm/projects/{project}/spec") \
        .get_data(as_text=True)
    assert "suite-0.txt" in spec_page  # ATT-01 suite attachments are visible
    plan_page = client.get(
        f"/tm/projects/{project}/plans/{execution_ids['plan']}") \
        .get_data(as_text=True)
    assert "plan-4.txt" in plan_page
    assert "build-5.txt" in plan_page
    execute_page = client.get(
        f"/tm/projects/{project}/plans/{execution_ids['plan']}/execute"
        f"?build={execution_ids['build']}").get_data(as_text=True)
    assert "execution-6.txt" in execute_page
    assert "execution_step-7.txt" in execute_page

    # A foreign object id is never resolved through another project's URL.
    with app.app_context():
        other = TMProject(code="ATT2", name="Other", owner="admin",
                          created_by="admin")
        db.session.add(other)
        db.session.flush()
        foreign = TMSuite(project_id=other.id, name="foreign")
        db.session.add(foreign)
        db.session.commit()
        foreign_id = foreign.id
    assert client.get(
        f"/tm/projects/{project}/attachments/suite/{foreign_id}") \
        .status_code == 404


def test_permission_matrix_and_private_project_download_rules(
        client, app, project):
    ids = _make_case(app, project)
    execution_ids = _make_plan_execution(
        app, project, ids["case"], ids["version"])
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester.id, project_role="tester",
            added_by="admin"))
        db.session.commit()

    login(client, "tester")
    resp = _upload(client, project, "case", ids["case"], data=b"case",
                   filename="forbidden.txt", follow=False)
    assert resp.status_code == 403
    resp = _upload(client, project, "execution", execution_ids["execution"],
                   data=b"execution evidence", filename="evidence.txt")
    assert resp.status_code == 200
    with app.app_context():
        evidence = TMAttachment.query.filter_by(
            object_type="execution").one()
        evidence_id = evidence.id

    # Testers may delete evidence they uploaded themselves.
    delete = client.post(
        f"/tm/projects/{project}/attachments/{evidence_id}/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert delete.status_code == 200
    with app.app_context():
        assert db.session.get(TMAttachment, evidence_id) is None

    resp = _upload(client, project, "execution", execution_ids["execution"],
                   data=b"execution evidence", filename="evidence.txt")
    assert resp.status_code == 200
    with app.app_context():
        evidence_id = TMAttachment.query.filter_by(
            object_type="execution").one().id

    with app.app_context():
        po = User.query.filter_by(username="po").one()
        po.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project, user_id=po.id, project_role="viewer",
            added_by="admin"))
        db.session.commit()
    login(client, "po")
    assert client.get(
        f"/tm/projects/{project}/attachments/{evidence_id}/download") \
        .status_code == 200
    assert _upload(client, project, "execution", execution_ids["execution"],
                   follow=False).status_code == 403
    assert client.post(
        f"/tm/projects/{project}/attachments/{evidence_id}/delete",
        follow_redirects=False).status_code == 403

    # A user with TM access but no membership in a private project cannot
    # even discover whether the attachment exists.
    with app.app_context():
        manager = User.query.filter_by(username="test_manager").one()
        manager.tm_access = True
        db.session.commit()
    login(client, "test_manager")
    assert client.get(
        f"/tm/projects/{project}/attachments/{evidence_id}/download") \
        .status_code == 404


def test_evidence_retention_prunes_bytes_but_keeps_metadata(
        client, app, project):
    ids = _make_case(app, project)
    execution_ids = _make_plan_execution(
        app, project, ids["case"], ids["version"])
    resp = _upload(client, project, "execution", execution_ids["execution"],
                   data=b"old evidence", filename="old.txt")
    assert resp.status_code == 200
    with app.app_context():
        attachment = TMAttachment.query.one()
        path = attachment_file_path(attachment)
        assert path.is_file()
        execution = db.session.get(TMExecution, execution_ids["execution"])
        execution.executed_at = datetime.utcnow() - timedelta(days=45)
        tm_set_setting("attachment.evidence_retention_days", "30")
        db.session.commit()
        aid = attachment.id

    page = client.get("/tm/settings/attachments").get_data(as_text=True)
    assert "1</strong> stored execution-evidence" in page
    resp = client.post("/tm/settings/attachments", data={
        "reason": "test configuration change",
        "action": "prune", "confirm": "1"}, follow_redirects=True)
    assert "1 files pruned" in resp.get_data(as_text=True)
    with app.app_context():
        attachment = db.session.get(TMAttachment, aid)
        assert attachment.file_state == "pruned"
        assert attachment.prune_reason == "evidence removed by retention policy"
        assert not path.exists()

    manager = client.get(
        f"/tm/projects/{project}/attachments/execution/"
        f"{execution_ids['execution']}").get_data(as_text=True)
    assert "evidence removed by retention policy" in manager
    assert client.get(f"/tm/projects/{project}/attachments/{aid}/download") \
        .status_code == 410
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="tm.attachments.pruned").count() == 1


def test_object_deletion_tombstones_metadata_and_queues_byte_removal(
        client, app, project):
    ids = _make_case(app, project)
    resp = _upload(client, project, "case", ids["case"], data=b"keep me",
                   filename="kept.txt")
    assert resp.status_code == 200
    with app.app_context():
        attachment = TMAttachment.query.one()
        path = attachment_file_path(attachment)
        aid = attachment.id
    resp = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/delete",
        data={"reason": "obsolete test case removal"},
        follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert db.session.get(TMTestCase, ids["case"]) is None
        attachment = db.session.get(TMAttachment, aid)
        assert attachment is not None
        # Delta D19 STO-09 supersedes the pre-delta byte-preserving object
        # deletion behaviour: metadata remains as immutable history, but
        # the bytes are tombstoned immediately and physically removed by
        # the retrying storage-deletion cleanup.
        assert attachment.file_state == "pruned"
        assert attachment.prune_reason == "owning object deleted"
    assert client.get(f"/tm/projects/{project}/attachments/{aid}/download") \
        .status_code == 410
    assert client.get(
        f"/tm/projects/{project}/attachments/case/{ids['case']}") \
        .status_code == 404
    with app.app_context():
        from testorchestrator.tm.storage_jobs import process_storage_deletions
        from testorchestrator.tm.storage_models import TMStorageDeletion
        assert process_storage_deletions() == 1
        deletion = TMStorageDeletion.query.one()
        assert deletion.status == "completed"
        assert not path.exists()


def test_plan_scoped_attachments_enforce_plan_visibility_and_role_override(
        client, app, project):
    ids = _make_case(app, project)
    visible = _make_plan_execution(app, project, ids["case"], ids["version"])
    hidden_ids = _make_case(app, project)
    hidden = _make_plan_execution(
        app, project, hidden_ids["case"], hidden_ids["version"])

    # Seed one attachment in the plan that will be hidden from the member.
    resp = _upload(client, project, "plan", hidden["plan"], data=b"hidden",
                   filename="hidden-plan.txt")
    assert resp.status_code == 200
    with app.app_context():
        hidden_attachment = TMAttachment.query.filter_by(
            object_type="plan", object_id=hidden["plan"]).one()
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        member = TMProjectMember(
            project_id=project, user_id=tester.id, project_role="tester",
            plan_access="selected", added_by="admin")
        db.session.add(member)
        db.session.flush()
        db.session.add(TMMemberPlan(
            member_id=member.id, plan_id=visible["plan"],
            role_override="test_manager"))
        db.session.commit()
        hidden_aid = hidden_attachment.id
        tester_id = tester.id

    login(client, "tester")
    assert client.get(
        f"/tm/projects/{project}/attachments/plan/{hidden['plan']}") \
        .status_code == 404
    assert client.get(
        f"/tm/projects/{project}/attachments/{hidden_aid}/download") \
        .status_code == 404
    assert client.get(
        f"/tm/projects/{project}/attachments/plan/{visible['plan']}") \
        .status_code == 200

    # ACC-31: the per-plan override is the effective role — here it elevates
    # a project Tester to Test Manager for this one plan, allowing upload.
    resp = _upload(client, project, "plan", visible["plan"], data=b"visible",
                   filename="visible-plan.txt")
    assert resp.status_code == 200
    with app.app_context():
        member = TMProjectMember.query.filter_by(
            project_id=project, user_id=tester_id).one()
        override = TMMemberPlan.query.filter_by(
            member_id=member.id, plan_id=visible["plan"]).one()
        override.role_override = "viewer"
        db.session.commit()
    resp = _upload(client, project, "plan", visible["plan"], data=b"deny",
                   filename="denied-plan.txt", follow=False)
    assert resp.status_code == 403


def test_assigned_only_option_hides_unassigned_execution_evidence(
        client, app, project):
    first_case = _make_case(app, project)
    first = _make_plan_execution(
        app, project, first_case["case"], first_case["version"])
    second_case = _make_case(app, project)
    second = _make_plan_execution(
        app, project, second_case["case"], second_case["version"])
    for ids, name in ((first, "assigned.txt"), (second, "unassigned.txt")):
        resp = _upload(client, project, "execution", ids["execution"],
                       data=name.encode(), filename=name)
        assert resp.status_code == 200

    with app.app_context():
        project_row = db.session.get(TMProject, project)
        project_row.opt_tester_assigned_only = True
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester.id, project_role="tester",
            added_by="admin"))
        db.session.add(TMAssignment(
            entry_id=first["entry"], build_id=first["build"],
            platform_id=None, user_id=tester.id, assigned_by="admin"))
        db.session.commit()
        assigned_aid = TMAttachment.query.filter_by(
            object_type="execution", object_id=first["execution"]).one().id
        unassigned_aid = TMAttachment.query.filter_by(
            object_type="execution", object_id=second["execution"]).one().id

    login(client, "tester")
    assert client.get(
        f"/tm/projects/{project}/attachments/{assigned_aid}/download") \
        .status_code == 200
    assert client.get(
        f"/tm/projects/{project}/attachments/execution/{first['execution']}") \
        .status_code == 200
    assert client.get(
        f"/tm/projects/{project}/attachments/{unassigned_aid}/download") \
        .status_code == 404
    assert client.get(
        f"/tm/projects/{project}/attachments/execution/{second['execution']}") \
        .status_code == 404
    assert _upload(client, project, "execution", second["execution"],
                   follow=False).status_code == 404
