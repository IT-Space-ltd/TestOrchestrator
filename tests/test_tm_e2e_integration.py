"""Permanent end-to-end integration coverage across Drumlin and Firn.

These tests intentionally exercise the product boundary rather than isolated
helpers: Drumlin is driven through its HTTP routes, Firn dispatch runs through
the real outbox/Buildbot state machine, and the remote end is a live
in-process SSH server controlled by the test.
"""

import json
import time
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

from testorchestrator import buildbot_cfg, dispatch, modules
from testorchestrator.execution import (Artifact, DiscoveredItem, Execution,
                                        ExecutionState, GitBinding, Outcome,
                                        Plan, PlanEntry, Project, Runner,
                                        RuntimeConnection, Suite, SuiteEntry,
                                        TestResult as FirnTestResult)
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, ElectronicSignature, User
from testorchestrator.secrets_store import store_secret
from testorchestrator.tm.exec_models import (TMExecution, TMExecutionStep,
                                             TMResultOrigin, TMResultStatus,
                                             effective_execution,
                                             result_counts_for_build)
from testorchestrator.tm.intake_models import TMResultIntakeRun
from testorchestrator.tm.link_models import TMObjectLink, TMLinkEvent
from testorchestrator.tm.models import (TMBuild, TMPlan, TMProject,
                                        TMProjectMember,
                                        TMReqCaseLink, TMRequirement,
                                        TMSuite, TMTestCase)
from testorchestrator.tm.plan_routes import plan_progress
from testorchestrator.tm.signatures import SIGNABLE_ACTION_CHOICES
from tests.conftest import login


TEST_PASSWORD = "TestPassword-12345"
RESULT_RECORDING_ACTION = "result_recording"
SIGNATURE_PASSWORD_FIELD = "signature_password"
SIGNATURE_COMMENT_FIELD = "signature_comment"
TEST_MANAGER_USERNAME = "test_manager"
LOGIN_CASE_CLASSNAME = "tests/test_login.py"
LOGIN_CASE_NAME = "test_login"
LOCAL_SOURCE_SHA = "local123"
TM_TRIGGER_KEY = "tm_trigger"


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


def _post_ok(client, url, data):
    response = client.post(url, data=data, follow_redirects=True)
    assert response.status_code == 200, response.get_data(as_text=True)[:1000]
    return response


def _drumlin_world_via_http(client, app, code="E2E"):
    """Create a small Drumlin project exactly through the user-facing routes."""
    login(client, "admin")
    _post_ok(client, "/tm/projects/new", {
        "name": f"End-to-end {code}", "code": code,
        "description": "focused integration seed", "visibility": "private",
        "optform_opt_automation": "1",
    })
    with app.app_context():
        project = TMProject.query.filter_by(code=code).one()
        ids = {"project": project.id}
    # Signature governance is configured through its audited settings
    # surface, then the ordinary execution-recording route must perform the
    # signing ceremony as part of the business action.
    signature_form = []
    for action in SIGNABLE_ACTION_CHOICES:
        signature_form.append((f"sign_{action}", "0"))
        if action == RESULT_RECORDING_ACTION:
            signature_form.append((f"sign_{action}", "1"))
    signature_form.append(("reason", "enable signed end-to-end result evidence"))
    _post_ok(client,
             f"/tm/projects/{ids['project']}/settings/signatures",
             MultiDict(signature_form))
    _post_ok(client, f"/tm/projects/{ids['project']}/suites/new", {
        "name": "End-to-end specification", "description": "suite layer",
    })
    with app.app_context():
        ids["suite"] = TMSuite.query.filter_by(
            project_id=ids["project"], name="End-to-end specification").one().id
    _post_ok(client, f"/tm/projects/{ids['project']}/cases/new", {
        "title": "Login automation smoke", "importance": "high",
        "execution_type": "both", "suite_id": ids["suite"],
        "step_action": ["open sign-in", "submit valid credentials"],
        "step_expected": ["form is shown", "user reaches the dashboard"],
    })
    _post_ok(client, f"/tm/projects/{ids['project']}/requirements/new", {
        "title": "Users can sign in", "type": "functional",
        "priority": "high",
    })
    with app.app_context():
        ids["case"] = TMTestCase.query.filter_by(
            project_id=ids["project"]).one().id
        ids["requirement"] = TMRequirement.query.filter_by(
            project_id=ids["project"]).one().id
    _post_ok(
        client,
        f"/tm/projects/{ids['project']}/requirements/{ids['requirement']}/links",
        {"case_ids": [ids["case"]]})
    _post_ok(client, f"/tm/projects/{ids['project']}/plans/new", {
        "name": "Release regression", "description": "focused e2e plan",
    })
    with app.app_context():
        ids["plan"] = TMPlan.query.filter_by(project_id=ids["project"]).one().id
    _post_ok(
        client,
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/entries/add",
        {"case_ids": [ids["case"]]})
    _post_ok(
        client,
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/state",
        {"action": "activate", "reason": "end-to-end activation reason"})
    _post_ok(
        client,
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/builds/new",
        {"name": "2.9.0-e2e"})
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _record_manual(client, ids, status="passed", notes="manual evidence"):
    return _post_ok(
        client,
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{ids['case']}/record",
        {"build_id": ids["build"], "status": status, "notes": notes,
         "step_status": [status, status],
         "step_actual": ["observed sign-in form", "observed dashboard"],
         SIGNATURE_PASSWORD_FIELD: TEST_PASSWORD,
         SIGNATURE_COMMENT_FIELD: "verified in the end-to-end flow"})


def test_drumlin_manual_end_to_end_information_flow(client, app):
    """Drumlin alone: project/specification/requirements/plan/build/manual
    execution, immutable latest-wins history, audit and reporting surfaces."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TO, False, "drumlin isolation")
        modules.invalidate_cache()
    ids = _drumlin_world_via_http(client, app, code="DME2E")
    with app.app_context():
        assert TMReqCaseLink.query.filter_by(case_id=ids["case"]).count() == 1
        assert db.session.get(TMTestCase, ids["case"]).suite_id == ids["suite"]

    spec_page = client.get(f"/tm/projects/{ids['project']}/spec")
    assert spec_page.status_code == 200
    spec_text = spec_page.get_data(as_text=True)
    assert "End-to-end specification" in spec_text
    assert "Login automation smoke" in spec_text

    _record_manual(client, ids, "failed", "first manual attempt failed")
    _record_manual(client, ids, "passed", "retest passed after fix")
    with app.app_context():
        rows = TMExecution.query.filter_by(
            plan_id=ids["plan"], case_id=ids["case"],
            build_id=ids["build"]).order_by(TMExecution.sequence).all()
        assert len(rows) == 2
        assert rows[0].status == TMResultStatus.FAILED
        assert rows[1].status == TMResultStatus.PASSED
        assert rows[0].origin == TMResultOrigin.MANUAL
        ids["execution"] = rows[1].id
        effective = effective_execution(
            ids["plan"], ids["case"], ids["build"], None)
        assert effective.id == rows[1].id
        assert TMExecutionStep.query.filter_by(
            execution_id=rows[1].id).count() == 2
        assert AuditEvent.query.filter_by(
            event="tm.execution.recorded").count() >= 2
        signatures = ElectronicSignature.query.filter_by(
            action=RESULT_RECORDING_ACTION).all()
        assert len(signatures) == 2
        assert {row.object_id for row in signatures} == {row.id for row in rows}
        assert all(row.meaning == "Verified" for row in signatures)
        assert all(len(row.content_hash) == 64 for row in signatures)

    execute_page = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute")
    assert execute_page.status_code == 200
    assert "passed" in execute_page.get_data(as_text=True)
    reports_page = client.get(f"/tm/projects/{ids['project']}/reports")
    assert reports_page.status_code == 200
    history_page = client.get(
        f"/tm/projects/{ids['project']}/history/execution/{ids['execution']}")
    assert history_page.status_code == 200
    assert "result.recorded" in history_page.get_data(as_text=True)


def _fake_kre(tmp_path: Path, classname=LOGIN_CASE_CLASSNAME,
              case_name=LOGIN_CASE_NAME) -> Path:
    xml = (
        '<testsuite tests="1" failures="0" errors="0" skipped="0">'
        f'<testcase classname="{classname}" name="{case_name}" time="0.25"/>'
        '</testsuite>')
    exe = tmp_path / "fake-katalonc"
    exe.write_text(
        "#!/bin/sh\n"
        "RF=''\n"
        "for a in \"$@\"; do case \"$a\" in -reportFolder=*) RF=\"${a#-reportFolder=}\";; esac; done\n"
        "[ -n \"$RF\" ] || RF=Reports\n"
        "mkdir -p \"$RF\"\n"
        "cat > \"$RF/junit.xml\" <<'XML'\n"
        f"{xml}\n"
        "XML\n"
        "echo fake KRE execution finished\n"
        "exit 0\n")
    exe.chmod(0o755)
    return exe


def _local_world(app, tmp_path: Path):
    """Small controller-local Firn target using the same fake runtime."""
    executable = _fake_kre(tmp_path)
    worktree = tmp_path / "local-worktree"
    worktree.mkdir()
    (worktree / "README.md").write_text("focused local source fixture\n")
    with app.app_context():
        project = Project(name="Firn local e2e", description="")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(
            project_id=project.id, name="local product repo", url="/repo",
            ref="main", worktree_path=str(worktree),
            last_synced_sha=LOCAL_SOURCE_SHA, discovered_sha=LOCAL_SOURCE_SHA,
            discovery_status="ok")
        runner = Runner(
            name="local-e2e-target", os_arch="linux/amd64",
            connection_mode="local", target_type="local", max_slots=1)
        db.session.add_all([binding, runner])
        db.session.flush()
        runtime = RuntimeConnection(
            name="fake controller-local KRE", runner_id=runner.id,
            executable_path=str(executable), runtime_kind="kre",
            licensing_mode="offline", enabled=True)
        db.session.add(runtime)
        db.session.flush()
        suite = Suite(project_id=project.id, name="Local login smoke suite")
        db.session.add(suite)
        db.session.flush()
        db.session.add(SuiteEntry(
            suite_id=suite.id, order=1,
            case_ref="Test Suites/Login Smoke.ts", enabled=True))
        db.session.commit()
        return {"project": project.id, "binding": binding.id,
                "runner": runner.id, "runtime": runtime.id,
                "suite": suite.id}


def _remote_world(app, tmp_path: Path):
    """Firn project plus a real SSH-endpoint double and a fake KRE binary."""
    pytest.importorskip("paramiko")  # dependency gate; the server imports it
    from tests.ssh_test_server import TestSSHServer, generate_client_key

    key_path = tmp_path / "ssh-client-key.pem"
    client_key = generate_client_key(key_path)
    server = TestSSHServer(Path("/")).start(client_key)
    executable = _fake_kre(tmp_path)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / "README.md").write_text("focused source fixture\n")
    remote_base = tmp_path / "remote-runs"
    remote_base.mkdir()

    with app.app_context():
        secret_ref = "e2e-ssh-client-key"
        store_secret(app, secret_ref, "ssh", key_path.read_text(),
                     internal=True, commit=False)
        project = Project(name="Firn remote e2e", description="")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(
            project_id=project.id, name="product repo", url="/repo",
            ref="main", worktree_path=str(worktree),
            last_synced_sha="e2e123", discovered_sha="e2e123",
            discovery_status="ok")
        runner = Runner(
            name="ssh-e2e-target", os_arch="linux/amd64",
            connection_mode="local", target_type="ssh", max_slots=1,
            ssh_host="127.0.0.1", ssh_port=server.port,
            ssh_username="to-runner", ssh_credential_ref=secret_ref,
            ssh_host_key_alg=server.key_alg,
            ssh_host_key_fingerprint=server.fingerprint,
            ssh_workdir=str(remote_base))
        db.session.add_all([binding, runner])
        db.session.flush()
        runtime = RuntimeConnection(
            name="fake KRE over SSH", runner_id=runner.id,
            executable_path=str(executable), runtime_kind="kre",
            licensing_mode="offline", enabled=True)
        db.session.add(runtime)
        db.session.flush()
        suite = Suite(project_id=project.id, name="Login smoke suite")
        db.session.add(suite)
        db.session.flush()
        db.session.add(SuiteEntry(
            suite_id=suite.id, order=1,
            case_ref="Test Suites/Login Smoke.ts", enabled=True))
        plan = Plan(project_id=project.id, name="Automated release regression")
        db.session.add(plan)
        db.session.flush()
        db.session.add(PlanEntry(plan_id=plan.id, order=1, suite_id=suite.id))
        item = DiscoveredItem(
            project_id=project.id, binding_id=binding.id, kind="case",
            path=LOGIN_CASE_CLASSNAME, name=LOGIN_CASE_NAME, sha="e2e123",
            order_idx=1)
        db.session.add(item)
        db.session.commit()
        ids = {"project": project.id, "binding": binding.id,
               "runner": runner.id, "runtime": runtime.id,
               "suite": suite.id, "plan": plan.id, "item": item.id}
    return ids, server


def _dispatch_event_for(ex):
    from testorchestrator.execution import OutboxEvent
    return OutboxEvent.query.filter(
        OutboxEvent.kind == "orchestrator-dispatch",
        OutboxEvent.payload_json.contains(ex.id)).first()


def _drive_execution_to_terminal(app, execution_id, timeout_s=20):
    deadline = time.monotonic() + timeout_s
    with app.app_context():
        ex = db.session.get(Execution, execution_id)
        event = _dispatch_event_for(ex)
        assert event is not None
        dispatch._handle_event(event)
        db.session.refresh(ex)
        assert ex.state == ExecutionState.DISPATCHED, ex.error_text
    while time.monotonic() < deadline:
        with app.app_context():
            dispatch.reconcile_buildbot_runs()
            ex = db.session.get(Execution, execution_id)
            if ex.state in (ExecutionState.COMPLETED, ExecutionState.FAILED,
                            ExecutionState.CANCELED, ExecutionState.UNKNOWN):
                return ex
        time.sleep(0.1)
    raise AssertionError(f"execution {execution_id} did not finish")


def test_firn_local_direct_execution_end_to_end(app, tmp_path):
    """Firn direct path: the same queue/assignment/Buildbot contract runs
    a controller-local target as a real subprocess and normalizes evidence."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "firn isolation")
        modules.invalidate_cache()
    ids = _local_world(app, tmp_path)
    with app.app_context():
        suite = db.session.get(Suite, ids["suite"])
        binding = db.session.get(GitBinding, ids["binding"])
        ex = dispatch.create_execution(
            "admin", suite, binding=binding, source_sha=LOCAL_SOURCE_SHA,
            run_config={"runtime_id": ids["runtime"]},
            trigger_origin="manual")
        execution_id = ex.id
    ex = _drive_execution_to_terminal(app, execution_id)
    assert ex.state == ExecutionState.COMPLETED, ex.error_text
    assert ex.outcome == Outcome.PASSED
    assert ex.runner_id == ids["runner"]
    assert ex.runtime_id == ids["runtime"]
    with app.app_context():
        result = FirnTestResult.query.filter_by(execution_id=execution_id).one()
        assert result.case_name == LOGIN_CASE_NAME
        junit = Artifact.query.filter_by(
            execution_id=execution_id, kind="junit").all()
        assert junit
        spec_path = buildbot_cfg.run_specs_dir() / f"{execution_id}.spec.json"
        assert spec_path.is_file()
        serialized = spec_path.read_text()
        assert "PRIVATE KEY" not in serialized


def test_firn_remote_execution_end_to_end(app, tmp_path):
    """Firn alone: a queued execution is assigned, submitted through the
    Buildbot contract, run through real SSH/SFTP, collected and normalized."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "firn isolation")
        modules.invalidate_cache()
    ids, server = _remote_world(app, tmp_path)
    try:
        with app.app_context():
            suite = db.session.get(Suite, ids["suite"])
            binding = db.session.get(GitBinding, ids["binding"])
            ex = dispatch.create_execution(
                "admin", suite, binding=binding, source_sha="e2e123",
                run_config={"runtime_id": ids["runtime"]},
                trigger_origin="manual")
            execution_id = ex.id
        ex = _drive_execution_to_terminal(app, execution_id)
        assert ex.state == ExecutionState.COMPLETED, ex.error_text
        assert ex.outcome == Outcome.PASSED
        with app.app_context():
            result = FirnTestResult.query.filter_by(execution_id=execution_id).one()
            assert result.case_name == LOGIN_CASE_NAME
            assert result.classname == LOGIN_CASE_CLASSNAME
            junit = Artifact.query.filter_by(
                execution_id=execution_id, kind="junit").all()
            assert junit, "the remote report must be collected as evidence"
            assert all(len(row.sha256) == 64 and row.size > 0 for row in junit)

            # The SSH handoff names endpoint, account and the materialized
            # key-file reference, but never embeds the private-key payload.
            spec_path = buildbot_cfg.run_specs_dir() / f"{execution_id}.json"
            assert spec_path.is_file()
            spec = json.loads(spec_path.read_text())
            assert spec["host"] == "127.0.0.1"
            assert spec["port"] == server.port
            assert spec["username"] == "to-runner"
            assert spec["key_file"].endswith(f"key-{ids['runner']}")
            assert spec["host_key_fingerprint"] == server.fingerprint
            serialized = json.dumps(spec)
            assert "PRIVATE KEY" not in serialized
            assert "e2e-ssh-client-key" not in serialized
            assert spec_path.stat().st_mode & 0o777 == 0o600
            key_path = Path(spec["key_file"])
            assert key_path.stat().st_mode & 0o777 == 0o600
            assert spec["remote_workdir"].endswith(execution_id)
            collected_output = (
                buildbot_cfg.artifact_dir(execution_id) / "run.out")
            assert collected_output.is_file()
            assert "fake KRE execution finished" in collected_output.read_text()
    finally:
        server.stop()


def _link_projects(client, tm_project_id, to_project_id):
    return _post_ok(client, f"/tm/projects/{tm_project_id}/links/project", {
        "action": "create", "to_project_id": to_project_id,
    })


def _enable_run_automation(client, tm_project_id):
    return _post_ok(client, f"/tm/projects/{tm_project_id}/links/project", {
        "action": "settings", "link_releases": "1", "link_plans": "1",
        "link_cases": "1", "link_executions": "1", "run_automated": "1",
        "release_mode": "manual", "plan_mode": "manual",
        "case_mode": "manual", "execution_mode": "manual",
        "result_precedence": "automated", "user_mapping": "system_actor",
        "verdict_rule": "all_must_pass", "error_status": "blocked",
        "manual_threshold": "100", "automated_threshold": "100",
        "reason": "enable focused end-to-end automation",
    })


def _link_object(client, tm_project_id, kind, tm_ref, to_ref):
    return _post_ok(client, f"/tm/projects/{tm_project_id}/links/objects", {
        "kind": kind, "tm_ref": tm_ref, "to_ref": to_ref,
    })


def test_run_automation_permission_boundary(client, app, tmp_path):
    """The trigger uses Drumlin execution rights plus real Firn project
    execution rights; selected-plan hiding remains indistinguishable from
    a missing plan even on the direct POST route."""
    tm = _drumlin_world_via_http(client, app, code="PERM2E")
    remote, server = _remote_world(app, tmp_path)
    try:
        _link_projects(client, tm["project"], remote["project"])
        opt_in_off = client.get(
            f"/tm/projects/{tm['project']}/plans/{tm['plan']}")
        assert "Automated triggering is disabled" in opt_in_off.get_data(as_text=True)
        _enable_run_automation(client, tm["project"])
        _link_object(client, tm["project"], "plan",
                     f"plan:{tm['plan']}", f"plan:{remote['plan']}")
        with app.app_context():
            user = User.query.filter_by(username=TEST_MANAGER_USERNAME).one()
            member = TMProjectMember(
                project_id=tm["project"], user_id=user.id,
                project_role="tester", plan_access="selected",
                added_by="admin")
            db.session.add(member)
            db.session.commit()
            member_id = member.id

        login(client, TEST_MANAGER_USERNAME)
        url = (f"/tm/projects/{tm['project']}/plans/{tm['plan']}"
               "/run-automation")
        hidden = client.post(url, follow_redirects=False)
        assert hidden.status_code == 404

        with app.app_context():
            db.session.get(TMProjectMember, member_id).plan_access = "all"
            db.session.commit()
        detail = client.get(
            f"/tm/projects/{tm['project']}/plans/{tm['plan']}")
        assert detail.status_code == 200
        assert "You do not hold execution rights in the linked Arktos Firn project." \
            in detail.get_data(as_text=True)
        denied = client.post(url, follow_redirects=True)
        assert denied.status_code == 200
        assert "You do not hold execution rights in the linked Arktos Firn project." \
            in denied.get_data(as_text=True)
        with app.app_context():
            assert Execution.query.count() == 0

        with app.app_context():
            user = User.query.filter_by(username=TEST_MANAGER_USERNAME).one()
            user.set_assigned_projects([remote["project"]])
            db.session.commit()
        detail = client.get(
            f"/tm/projects/{tm['project']}/plans/{tm['plan']}")
        assert "Run automated part" in detail.get_data(as_text=True)
        allowed = client.post(url, follow_redirects=True)
        assert allowed.status_code == 200
        assert "Queued 1 automated execution" in allowed.get_data(as_text=True)
        with app.app_context():
            execution = Execution.query.one()
            assert execution.created_by == TEST_MANAGER_USERNAME
            assert execution.snapshot()[TM_TRIGGER_KEY]["tm_plan_id"] == tm["plan"]
    finally:
        server.stop()


def test_cross_module_trigger_remote_execution_and_result_flow(client, app, tmp_path):
    """Together: Drumlin triggers the linked Firn plan; remote results return
    through intake as immutable automated TM executions with latest-wins state."""
    tm = _drumlin_world_via_http(client, app, code="XME2E")
    remote, server = _remote_world(app, tmp_path)
    try:
        # A prior manual failure stays immutable; the newer automated result
        # is the authoritative latest state for this build.
        _record_manual(client, tm, "failed", "manual pre-check failed")
        _link_projects(client, tm["project"], remote["project"])
        _enable_run_automation(client, tm["project"])
        _link_object(client, tm["project"], "case",
                     f"case:{tm['case']}", f"discovered_item:{remote['item']}")
        _link_object(client, tm["project"], "plan",
                     f"plan:{tm['plan']}", f"plan:{remote['plan']}")

        detail = client.get(
            f"/tm/projects/{tm['project']}/plans/{tm['plan']}")
        assert detail.status_code == 200
        assert "Run automated part" in detail.get_data(as_text=True)
        response = client.post(
            f"/tm/projects/{tm['project']}/plans/{tm['plan']}/run-automation",
            follow_redirects=True)
        assert response.status_code == 200
        assert "Queued 1 automated execution" in response.get_data(as_text=True)

        with app.app_context():
            ex = Execution.query.filter_by(project_id=remote["project"]).one()
            execution_id = ex.id
            snap = ex.snapshot()
            assert snap[TM_TRIGGER_KEY]["tm_project_id"] == tm["project"]
            assert snap[TM_TRIGGER_KEY]["tm_plan_id"] == tm["plan"]
            assert snap["plan_run_id"]
            assert TMLinkEvent.query.filter_by(event="plan.triggered").count() == 1
            assert AuditEvent.query.filter_by(event="execution.queued").count() >= 1

        ex = _drive_execution_to_terminal(app, execution_id)
        assert ex.state == ExecutionState.COMPLETED, ex.error_text
        assert ex.outcome == Outcome.PASSED

        target = f"{tm['plan']}:{tm['build']}"
        publish = client.post(
            f"/tm/projects/{tm['project']}/links/intake/publish",
            data={"execution_id": execution_id, "target": target,
                  SIGNATURE_PASSWORD_FIELD: TEST_PASSWORD,
                  SIGNATURE_COMMENT_FIELD: "verified automated result intake"},
            follow_redirects=True)
        assert publish.status_code == 200
        assert "Result intake completed: 1 projected" in publish.get_data(as_text=True)
        with app.app_context():
            automated = TMExecution.query.filter_by(
                plan_id=tm["plan"], case_id=tm["case"], build_id=tm["build"],
                origin=TMResultOrigin.AUTOMATED).one()
            assert automated.status == TMResultStatus.PASSED
            payload = json.loads(automated.automation_json)
            assert payload["to_execution_id"] == execution_id
            assert payload["discovered_item_id"] == remote["item"]
            assert "authoritative result" in automated.notes
            automated_signature = ElectronicSignature.query.filter_by(
                action=RESULT_RECORDING_ACTION, object_id=automated.id).one()
            assert automated_signature.meaning == "Verified"
            effective = effective_execution(
                tm["plan"], tm["case"], tm["build"], None)
            assert effective.id == automated.id
            assert effective.status == TMResultStatus.PASSED
            plan_row = db.session.get(TMPlan, tm["plan"])
            progress = plan_progress(plan_row)
            assert progress["counts"]["passed"] == 1
            assert progress["counts"]["not run"] == 0
            build_counts = result_counts_for_build(plan_row, tm["build"])
            assert build_counts["passed"] == 1
            assert build_counts["failed"] == 0
            assert TMExecution.query.filter_by(
                plan_id=tm["plan"], case_id=tm["case"],
                build_id=tm["build"]).count() == 2  # manual failure + automated pass

        # Manual republication is idempotent: it records a second intake run
        # but never duplicates or rewrites the already-current TM execution.
        with app.app_context():
            before_id = automated.id
            before_notes = automated.notes
        republish = client.post(
            f"/tm/projects/{tm['project']}/links/intake/publish",
            data={"execution_id": execution_id, "target": target,
                  SIGNATURE_PASSWORD_FIELD: TEST_PASSWORD,
                  SIGNATURE_COMMENT_FIELD: "verified automated result intake"},
            follow_redirects=True)
        assert republish.status_code == 200
        with app.app_context():
            rows = TMExecution.query.filter_by(
                plan_id=tm["plan"], case_id=tm["case"], build_id=tm["build"],
                origin=TMResultOrigin.AUTOMATED).all()
            assert len(rows) == 1
            assert rows[0].id == before_id
            assert rows[0].notes == before_notes
            assert TMResultIntakeRun.query.filter_by(
                to_execution_id=execution_id).count() == 2
            assert TMObjectLink.query.filter_by(
                kind="case", tm_object_id=tm["case"],
                to_object_id=remote["item"]).count() == 1
    finally:
        server.stop()
