"""Link Bridge phase 2 result intake, precedence and REP-12/13 tests."""

import hashlib
from datetime import datetime, timedelta

import pytest

from testorchestrator import modules
from testorchestrator.execution import (Artifact, CaseStatus, DiscoveredItem,
                                        Execution, ExecutionState, GitBinding,
                                        Outcome, Project, Release, TestResult)
from testorchestrator.execution import utcnow as execution_utcnow
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus,
                                             effective_execution)
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.intake_models import (TMResultIntakeItem,
                                               TMResultIntakeRun)
from testorchestrator.tm.intake_svc import process_automatic_result_intake
from testorchestrator.tm.link_models import (LINK_ACTIVE, TMObjectLink,
                                             TMProjectLink)
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMPlan,
                                        TMPlanEntry, TMProject,
                                        TMProjectMember, TMTestCase,
                                        TMTestCaseVersion)
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        if not modules.is_enabled(modules.MODULE_TO):
            modules.set_enabled(modules.MODULE_TO, True, "teardown")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _world(include_unmapped=True):
    tm = TMProject(code="INT", name="Intake management", owner="admin",
                   created_by="admin")
    to = Project(name="Intake automation", description="")
    db.session.add_all([tm, to])
    db.session.flush()
    binding = GitBinding(project_id=to.id, name="repo", url="/tmp/repo",
                         ref="main")
    db.session.add(binding)
    db.session.flush()
    item = DiscoveredItem(project_id=to.id, binding_id=binding.id,
                          sha="abc123", kind="case",
                          path="tests/test_login.py", name="test_login")
    unmapped_item = DiscoveredItem(project_id=to.id, binding_id=binding.id,
                                   sha="abc123", kind="case",
                                   path="tests/test_checkout.py",
                                   name="test_checkout")
    release = Release(project_id=to.id, name="Release 2026.12", status="in_progress")
    db.session.add_all([item, unmapped_item, release])
    case = TMTestCase(project_id=tm.id, identifier="INT-TC-0001",
                      status="draft", created_by="admin")
    tm.tc_seq = 1  # normally maintained by next_identifier during case creation
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title="Login",
                                author="admin")
    plan = TMPlan(project_id=tm.id, identifier="INT-PLAN-0001",
                  name="Release regression", created_by="admin")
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
        state=ExecutionState.COMPLETED, outcome=Outcome.FAILED,
        started_at=finished - timedelta(minutes=3), finished_at=finished)
    db.session.add(execution)
    db.session.flush()
    rows = [
        TestResult(execution_id=execution.id, case_ref="tests/test_login.py",
                   case_name="test_login", classname="tests.test_login",
                   status=CaseStatus.PASSED, duration_s=1.2, attempt=1),
        TestResult(execution_id=execution.id, case_ref="tests/test_login.py",
                   case_name="test_login", classname="tests.test_login",
                   status=CaseStatus.FAILED, duration_s=2.4, attempt=2,
                   message="final retry failed"),
    ]
    if include_unmapped:
        rows.append(TestResult(
            execution_id=execution.id, case_ref="tests/test_checkout.py",
            case_name="test_checkout", classname="tests.test_checkout",
            status=CaseStatus.PASSED, duration_s=1.0, attempt=1))
    db.session.add_all(rows)
    db.session.commit()
    return {"tm": tm.id, "to": to.id, "item": item.id,
            "unmapped_item": unmapped_item.id, "case": case.id,
            "version": version.id, "plan": plan.id, "entry": entry.id,
            "build": build.id, "release": release.id,
            "execution": execution.id}


def _link_world(client, ids):
    login(client, "admin")
    resp = client.post(f"/tm/projects/{ids['tm']}/links/project", data={
        "action": "create", "to_project_id": ids["to"],
    }, follow_redirects=True)
    assert b"Project link created" in resp.data
    resp = client.post(f"/tm/projects/{ids['tm']}/links/objects", data={
        "kind": "case", "tm_ref": f"case:{ids['case']}",
        "to_ref": f"discovered_item:{ids['item']}",
    }, follow_redirects=True)
    assert b"Object link created" in resp.data


def _target(ids):
    return f"{ids['plan']}:{ids['build']}"


def test_manual_publish_target_picker_offers_only_open_active_builds(
        client, app):
    with app.app_context():
        ids = _world()
        inactive = TMBuild(plan_id=ids["plan"], name="Inactive build",
                           active=False, created_by="admin")
        closed = TMBuild(plan_id=ids["plan"], name="Closed build",
                         state=TMBuildState.CLOSED, created_by="admin")
        db.session.add_all([inactive, closed])
        db.session.commit()
    _link_world(client, ids)

    body = client.get(f"/tm/projects/{ids['tm']}/links/intake") \
        .get_data(as_text=True)
    assert "Build 1" in body
    assert "Inactive build" not in body
    assert "Closed build" not in body


def test_manual_publish_projects_final_attempt_idempotently(client, app):
    with app.app_context():
        ids = _world()
    _link_world(client, ids)
    resp = client.get(
        f"/tm/projects/{ids['tm']}/links/intake?execution_id={ids['execution']}&target={_target(ids)}")
    assert resp.status_code == 200
    assert b"Projection preview" in resp.data
    assert b"final is effective" in resp.data
    assert b"Not mapped" in resp.data

    resp = client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert b"Result intake completed" in resp.data
    with app.app_context():
        run = TMResultIntakeRun.query.one()
        assert run.projected_count == 1
        assert run.unmapped_count == 1
        assert run.error_count == 0
        executions = TMExecution.query.all()
        assert len(executions) == 1
        projected = executions[0]
        assert projected.status == TMResultStatus.FAILED  # final attempt won
        assert projected.origin == TMResultOrigin.AUTOMATED
        assert projected.executor == "Arktos Firn"
        assert projected.automation_key == \
            f"{ids['execution']}:{projected.automation()['logical_result_key']}"
        meta = projected.automation()
        assert meta["attempt"] == 2
        assert meta["runtime"] == ""
        assert meta["execution_url"] == f"/executions/{ids['execution']}"
        assert len(meta["attempts"]) == 2
        first_count = len(executions)

    resp = client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert TMResultIntakeRun.query.count() == 2
        assert TMExecution.query.count() == first_count
        latest = TMResultIntakeRun.query.order_by(
            TMResultIntakeRun.created_at.desc()).first()
        assert latest.projected_count == 0
        assert latest.skipped_count == 1
        assert latest.unmapped_count == 1


def test_result_precedence_latest_manual_automated_and_worst(client, app):
    with app.app_context():
        ids = _world(include_unmapped=False)
    _link_world(client, ids)
    with app.app_context():
        link = TMProjectLink.query.one()
        now = datetime.utcnow()
        manual = TMExecution(
            plan_id=ids["plan"], case_id=ids["case"], build_id=ids["build"],
            case_version_id=ids["version"], status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="tester", executed_at=now)
        automated = TMExecution(
            plan_id=ids["plan"], case_id=ids["case"], build_id=ids["build"],
            case_version_id=ids["version"], status=TMResultStatus.FAILED,
            origin=TMResultOrigin.AUTOMATED, executor="Arktos Firn",
            executed_at=now - timedelta(minutes=10))
        db.session.add_all([automated, manual])
        db.session.commit()

        def effective_with(rule):
            settings = link.settings()
            settings["result_precedence"] = rule
            link.set_settings(settings)
            db.session.commit()
            return effective_execution(ids["plan"], ids["case"], ids["build"], None)

        assert effective_with("latest").status == TMResultStatus.PASSED
        assert effective_with("manual").status == TMResultStatus.PASSED
        assert effective_with("automated").status == TMResultStatus.FAILED
        assert effective_with("worst").status == TMResultStatus.FAILED


def test_unmapped_create_case_remediation_republishes_without_duplicate(client, app):
    with app.app_context():
        ids = _world()
    _link_world(client, ids)
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        run = TMResultIntakeRun.query.one()
        unmapped = TMResultIntakeItem.query.filter_by(
            run_id=run.id, action="unmapped").one()
        unmapped_id = unmapped.id
        execution_count = TMExecution.query.count()
        case_count = TMTestCase.query.count()

    resp = client.post(
        f"/tm/projects/{ids['tm']}/links/intake/runs/{run.id}/items/{unmapped_id}/remediate",
        data={"action": "create_case", "suite_id": ""}, follow_redirects=True)
    assert resp.status_code == 200
    assert b"republished idempotently" in resp.data
    with app.app_context():
        assert TMTestCase.query.count() == case_count + 1
        new_case = TMTestCase.query.filter(
            TMTestCase.id != ids["case"]).one()
        assert new_case.identifier.startswith("INT-TC-")
        assert TMObjectLink.query.filter_by(
            kind="case", tm_object_id=new_case.id,
            to_object_id=ids["unmapped_item"], state=LINK_ACTIVE).count() == 1
        assert TMPlanEntry.query.filter_by(
            plan_id=ids["plan"], case_id=new_case.id).count() == 1
        # The remediated result is projected once; the original mapped
        # result is idempotently skipped rather than duplicated.
        assert TMExecution.query.count() == execution_count + 1
        latest = TMResultIntakeRun.query.order_by(
            TMResultIntakeRun.created_at.desc()).first()
        assert latest.unmapped_count == 0
        assert latest.projected_count == 1
        assert latest.skipped_count == 1


def test_automatic_worker_sweep_projects_release_linked_execution(client, app):
    with app.app_context():
        ids = _world()
    _link_world(client, ids)
    with app.app_context():
        link = TMProjectLink.query.one()
        db.session.add(TMObjectLink(
            project_link_id=link.id, kind="release", tm_object_type="build",
            tm_object_id=ids["build"], to_object_type="release",
            to_object_id=ids["release"], state=LINK_ACTIVE,
            created_by="admin"))
        settings = link.settings()
        settings["execution_mode"] = "automatic"
        link.set_settings(settings)
        db.session.commit()

        assert process_automatic_result_intake() == 1
        run = TMResultIntakeRun.query.filter_by(mode="automatic").one()
        assert run.actor == "Arktos Firn"
        assert run.projected_count == 1
        assert run.unmapped_count == 1
        assert TMExecution.query.one().executor == "Arktos Firn"
        # The durable automatic-run marker prevents a duplicate projection on
        # the next worker tick; manual publish remains the remediation path.
        assert process_automatic_result_intake() == 0
        assert TMExecution.query.count() == 1


def test_late_final_attempt_updates_same_projection(client, app):
    with app.app_context():
        ids = _world(include_unmapped=False)
        late = TestResult.query.filter_by(
            execution_id=ids["execution"], attempt=2).one()
        db.session.delete(late)
        db.session.commit()
    _link_world(client, ids)
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        projected = TMExecution.query.one()
        assert projected.status == TMResultStatus.PASSED
        first_id = projected.id
        first_key = projected.automation_key
        assert not first_key.endswith(str(projected.automation()["to_result_id"]))
        db.session.add(TestResult(
            execution_id=ids["execution"], case_ref="tests/test_login.py",
            case_name="test_login", classname="tests.test_login",
            status=CaseStatus.FAILED, duration_s=3.5, attempt=2,
            message="late retry failed"))
        db.session.commit()

    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        assert TMExecution.query.count() == 1
        projected = db.session.get(TMExecution, first_id)
        assert projected.status == TMResultStatus.FAILED
        assert projected.automation_key == first_key
        assert projected.automation()["attempt"] == 2
        assert "late retry failed" in projected.notes
        item = TMResultIntakeItem.query.filter_by(tm_case_id=ids["case"]).one()
        assert item.payload()["attempt"] == 2
        latest = TMResultIntakeRun.query.order_by(
            TMResultIntakeRun.created_at.desc()).first()
        assert latest.updated_count == 1
        assert latest.projected_count == 0


def test_every_attempt_projects_history_but_final_attempt_is_effective(client, app):
    with app.app_context():
        ids = _world(include_unmapped=False)
    _link_world(client, ids)
    with app.app_context():
        link = TMProjectLink.query.one()
        settings = link.settings()
        settings["project_every_attempt"] = True
        link.set_settings(settings)
        db.session.commit()
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        rows = TMExecution.query.order_by(TMExecution.automation_key).all()
        assert len(rows) == 2
        assert {row.automation()["attempt"] for row in rows} == {1, 2}
        effective = effective_execution(ids["plan"], ids["case"], ids["build"], None)
        assert effective.status == TMResultStatus.FAILED
        assert effective.automation()["attempt"] == 2


def test_error_status_and_triggering_user_mapping_settings(client, app):
    with app.app_context():
        ids = _world(include_unmapped=False)
        result = TestResult.query.filter_by(
            execution_id=ids["execution"], attempt=2).one()
        result.status = CaseStatus.ERROR
        db.session.commit()
    _link_world(client, ids)
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        projected = TMExecution.query.one()
        assert projected.status == TMResultStatus.BLOCKED
        assert projected.executor == "Arktos Firn"
        link = TMProjectLink.query.one()
        settings = link.settings()
        settings["error_status"] = "failed"
        settings["user_mapping"] = "triggering_user"
        link.set_settings(settings)
        db.session.commit()
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        projected = TMExecution.query.one()
        assert projected.status == TMResultStatus.FAILED
        assert projected.executor == "admin"
        latest = TMResultIntakeRun.query.order_by(
            TMResultIntakeRun.created_at.desc()).first()
        assert latest.updated_count == 1


def test_copy_key_artifacts_into_tm_storage_is_checksumed_and_idempotent(client, app, tmp_path):
    with app.app_context():
        ids = _world(include_unmapped=False)
        report_dir = tmp_path / "report"
        report_dir.mkdir()
        png = (b"\x89PNG\r\n\x1a\n" + b"screenshot-bytes")
        (report_dir / "failure.png").write_bytes(png)
        execution = db.session.get(Execution, ids["execution"])
        execution.report_dir = str(report_dir)
        result = TestResult.query.filter_by(
            execution_id=ids["execution"], attempt=2).one()
        db.session.add(Artifact(
            execution_id=ids["execution"], result_id=result.id,
            kind="screenshot", rel_path="failure.png",
            sha256=hashlib.sha256(png).hexdigest(), size=len(png),
            mime="image/png", mapped=True))
        db.session.commit()
    _link_world(client, ids)
    with app.app_context():
        link = TMProjectLink.query.one()
        settings = link.settings()
        settings["copy_key_artifacts"] = True
        link.set_settings(settings)
        db.session.commit()
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        projected = TMExecution.query.one()
        attachments = TMAttachment.query.filter_by(
            project_id=ids["tm"], object_type="execution",
            object_id=projected.id).all()
        assert len(attachments) == 1
        copied = attachments[0]
        assert copied.content_type == "image/png"
        assert copied.size_bytes == len(png)
        assert copied.checksum_sha256 == hashlib.sha256(png).hexdigest()
        payload = projected.automation()
        assert len(payload["copied_artifacts"]) == 1
        assert payload["artifact_copy_failures"] == []

    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        assert TMAttachment.query.filter_by(
            project_id=ids["tm"], object_type="execution",
            object_id=projected.id).count() == 1


def test_rep12_automation_coverage_report(client, app):
    with app.app_context():
        ids = _world(include_unmapped=False)
        uncovered = TMTestCase(project_id=ids["tm"], identifier="INT-TC-0002",
                               created_by="admin")
        db.session.add(uncovered)
        db.session.flush()
        db.session.add(TMTestCaseVersion(case_id=uncovered.id, version=1,
                                         title="Manual only", author="admin"))
        db.session.commit()
    _link_world(client, ids)
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    resp = client.get(
        f"/tm/projects/{ids['tm']}/plans/{ids['plan']}/reports?report=automation_coverage")
    assert resp.status_code == 200
    assert b"REP-12" in resp.data or b"Automation coverage" in resp.data
    assert b"50%" in resp.data
    assert b"INT-TC-0001" in resp.data
    assert b"tests/test_login.py" in resp.data
    assert b"failed" in resp.data


def test_rep13_release_readiness_report_combines_manual_and_automated(client, app):
    with app.app_context():
        ids = _world()
    _link_world(client, ids)
    with app.app_context():
        link = TMProjectLink.query.one()
        db.session.add(TMObjectLink(
            project_link_id=link.id, kind="release", tm_object_type="build",
            tm_object_id=ids["build"], to_object_type="release",
            to_object_id=ids["release"], state=LINK_ACTIVE,
            created_by="admin"))
        # A projected automated row in the TM build must not be counted as
        # a manual result: REP-13 compares the manual and automated sides.
        now = datetime.utcnow()
        db.session.add_all([
            TMExecution(
                plan_id=ids["plan"], case_id=ids["case"],
                build_id=ids["build"], case_version_id=ids["version"],
                status=TMResultStatus.PASSED, origin=TMResultOrigin.MANUAL,
                executor="tester", executed_at=now - timedelta(minutes=5)),
            TMExecution(
                plan_id=ids["plan"], case_id=ids["case"],
                build_id=ids["build"], case_version_id=ids["version"],
                status=TMResultStatus.FAILED, origin=TMResultOrigin.AUTOMATED,
                executor="Arktos Firn", executed_at=now),
        ])
        db.session.commit()
    resp = client.get(
        f"/tm/projects/{ids['tm']}/plans/{ids['plan']}/reports?report=release_readiness")
    assert resp.status_code == 200
    assert b"Release 2026.12" in resp.data
    assert b"Not ready" in resp.data
    assert b"Manual results" in resp.data
    assert b"100% passed of 1 execution units" in resp.data
    assert b"Automated results" in resp.data
    assert b"50% passed of 2 effective results" in resp.data
    assert b"open blockers" in resp.data
    assert b"Manual-only scope" in resp.data
    assert b"test_checkout" in resp.data  # automated-only gap

    # LNK-48: the Orchestrator release shows the manual/readiness side by
    # read-through without copying manual results into TO history.
    resp = client.get(f"/releases/{ids['release']}")
    assert resp.status_code == 200
    assert b"Arktos Drumlin release readiness" in resp.data
    assert b"manual passed" in resp.data
    assert b"Open full readiness report" in resp.data


def test_counterpart_details_hidden_without_orchestrator_access(client, app):
    with app.app_context():
        ids = _world()
    _link_world(client, ids)
    client.post(f"/tm/projects/{ids['tm']}/links/intake/publish", data={
        "execution_id": ids["execution"], "target": _target(ids),
    }, follow_redirects=True)
    with app.app_context():
        run = TMResultIntakeRun.query.one()
        run_id = run.id
        link = TMProjectLink.query.one()
        db.session.add(TMObjectLink(
            project_link_id=link.id, kind="release", tm_object_type="build",
            tm_object_id=ids["build"], to_object_type="release",
            to_object_id=ids["release"], state=LINK_ACTIVE,
            created_by="admin"))
        user = User.query.filter_by(username="test_manager").one()
        user.to_access = False
        db.session.add(TMProjectMember(
            project_id=ids["tm"], user_id=user.id,
            project_role="test_manager", added_by="admin"))
        db.session.commit()
    login(client, "test_manager")
    resp = client.get(f"/tm/projects/{ids['tm']}/links/intake/runs/{run_id}")
    assert resp.status_code == 200
    assert b"Counterpart details hidden" in resp.data
    assert b"tests/test_login.py" not in resp.data

    resp = client.get(
        f"/tm/projects/{ids['tm']}/plans/{ids['plan']}/reports?report=automation_coverage")
    assert resp.status_code == 200
    assert b"Counterpart details hidden" in resp.data
    assert b"tests/test_login.py" not in resp.data

    resp = client.get(
        f"/tm/projects/{ids['tm']}/plans/{ids['plan']}/reports?report=release_readiness")
    assert resp.status_code == 200
    assert b"Counterpart release details hidden" in resp.data
    assert b"Release 2026.12" not in resp.data
    assert b"test_checkout" not in resp.data


def test_link_reports_hidden_for_manual_only_project(client, app):
    with app.app_context():
        ids = _world(include_unmapped=False)
    login(client, "admin")
    resp = client.get(
        f"/tm/projects/{ids['tm']}/plans/{ids['plan']}/reports?report=automation_coverage")
    assert resp.status_code == 404
    resp = client.get(f"/tm/projects/{ids['tm']}/plans/{ids['plan']}/reports")
    assert b"REP-12 Automation coverage" not in resp.data
