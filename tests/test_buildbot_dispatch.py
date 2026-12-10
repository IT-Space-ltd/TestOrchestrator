"""Regression: buildbot dispatch must preserve the orchestration
semantics verified for the previous orchestration path:

- assignment commits BEFORE the buildrequest exists (a claimed build
  can start executing immediately — the DISPATCHED row + runner
  ownership must already be durable);
- a cancel landing between assign and submit is re-issued to the new
  brid so the build doesn't run a cancelled execution;
- explicit runner/runtime picks are honored or visibly rejected —
  never silently retargeted;
- a lost submission response is reconciled by the execution-id
  property before any resubmit — never a duplicate buildrequest;
- results=CANCELLED maps to CANCELED only when the portal requested
  the cancel; an unrequested abort is honest FAILED/infrastructure;
- connect-level master outages leave the row QUEUED for the redrive
  (slot released), other failures fail visibly.
"""
import json

import pytest
from pathlib import Path
import requests as _req

from testorchestrator import buildbot_cfg, dispatch as d
from testorchestrator import settings as _s
from testorchestrator.adapters.buildbot import BuildbotAdapter
from testorchestrator.execution import (DiscoveredItem, Execution,
                                        ExecutionState, GitBinding,
                                        OutboxEvent, Outcome, Project,
                                        Runner, RuntimeConnection)
from testorchestrator.extensions import db


class _BBProbe(BuildbotAdapter):
    """Captures submission calls and serves canned master state."""
    def __init__(self):
        super().__init__("http://stub")
        self.submits = []
        self.cancels = []
        self.existing = []          # find_buildrequests -> live brids
        self.br_state = {}          # brid -> buildrequest dict
        self.row_at_submit = None
        self.fail_submit = None
        self.prep_log = ""

    def find_buildrequests(self, execution_id):
        return list(self.existing)

    def submit(self, builder_name, execution_id, properties=None):
        self.submits.append((builder_name, execution_id, properties))
        if self.fail_submit is not None:
            raise self.fail_submit
        ex = db.session.get(Execution, execution_id)
        self.row_at_submit = dict(
            state=ex.state, runner_id=ex.runner_id,
            runtime_id=ex.runtime_id, lease=ex.lease_expires_at)
        return "7"

    def cancel(self, dispatch_id):
        self.cancels.append(dispatch_id)
        return True

    def buildrequest(self, dispatch_id):
        return self.br_state.get(str(dispatch_id), {})

    def builds_for_request(self, dispatch_id):
        return [{"buildid": 1}]

    def run_log(self, buildid, step_names=None):
        if step_names and "prep" in step_names:
            return self.prep_log
        return "kre stdout"

    def workers(self):
        return []


def _env(app, monkeypatch, stub, target_type="local",
         worktree="/tmp/bb-proto/src-repo"):
    monkeypatch.setattr(BuildbotAdapter, "from_settings",
                        classmethod(lambda cls: stub))
    with app.app_context():
        _s.update({
            "buildbot_endpoint": "http://stub",
            "buildbot_home": "/tmp/bb-test-home",
        })
        r = Runner(name="bb-target", connection_mode="local",
                   target_type=target_type, os_arch="linux",
                   max_slots=2,
                   ssh_workdir="/tmp/ssh-runs" if target_type == "ssh"
                   else "")
        db.session.add(r)
        db.session.flush()
        rt = RuntimeConnection(name="kre", runner_id=r.id,
                               executable_path="/opt/kre/katalonc",
                               credential_file="/opt/kre/.krecred",
                               enabled=True)
        db.session.add(rt)
        db.session.flush()
        p = Project(name="p")
        db.session.add(p)
        db.session.flush()
        Path(str(worktree)).mkdir(parents=True, exist_ok=True)
        b = GitBinding(project_id=p.id, name="b", url="/x",
                       worktree_path=str(worktree))
        db.session.add(b)
        db.session.flush()
        di = DiscoveredItem(project_id=p.id, binding_id=b.id,
                            kind="suite", path="T/x.ts", name="x",
                            sha="s", order_idx=0)
        db.session.add(di)
        db.session.commit()
        return r.id, rt.id, di.id


def _event_for(ex):
    return OutboxEvent.query.filter(
        OutboxEvent.kind == "orchestrator-dispatch",
        OutboxEvent.payload_json.contains(ex.id)).first()


def test_assignment_committed_before_submit(app, monkeypatch, tmp_path):
    """At the instant the buildrequest is forced, the execution is
    already DISPATCHED to its runner with a live lease."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home",
                            lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub,
                         worktree=tmp_path / "wt")
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        assert ex.snapshot()["dispatch_transport"] == "buildbot"
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        builder, eid, props = stub.submits[0]
        assert builder == f"to-target-{ex.runner_id}" or \
            builder.startswith("to-target-")
        assert stub.row_at_submit["state"] == ExecutionState.DISPATCHED
        assert stub.row_at_submit["runner_id"]
        assert stub.row_at_submit["lease"] is not None
        db.session.refresh(ex)
        assert ex.dispatch_id == "bb:7"
        # spec travels in the declared property; no secrets anywhere
        spec = json.loads(props["exec_spec"])
        assert spec["executable"] == "/opt/kre/katalonc"


def test_kre_ssh_executes_from_project_root(app, monkeypatch, tmp_path):
    """SSH KRE matches the worker topology's project-root cwd — running
    from the parent staging dir diverged live (suite aborted after the
    first case while the worker ran the same suite completely)."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub, target_type="ssh",
                             worktree=tmp_path / "wt")
        item = db.session.get(DiscoveredItem, diid)
        item.path = r"Test Suites\TS1.ts"
        db.session.commit()
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._buildbot_assign_and_submit(ex)
        spec = json.loads((tmp_path / "run-specs" / f"{ex.id}.json")
                          .read_text())
        assert spec["exec_subdir"] == "src"
        assert spec["report_rel"] == "Reports"
        assert "-testSuitePath=Test Suites/TS1" in spec["args"]
        assert not any("Test Suites\\TS1" in str(a) for a in spec["args"])


def test_cancel_between_assign_and_submit(app, monkeypatch, tmp_path):
    """A cancel arriving after assignment but before submission is
    re-issued against the new brid — the build must not run."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub,
                         worktree=tmp_path / "wt")
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._buildbot_assign_and_submit(ex)
        db.session.refresh(ex)
        assert ex.dispatch_id == "bb:7"
        # simulate cancel landing between assign and submit: mark the
        # state then re-run the post-submit guard path
        ex.state = ExecutionState.CANCEL_REQUESTED
        db.session.commit()
        # request_cancel on the now-dispatched execution issues cancel
        d.request_cancel(ex.id, "u", "reason")
        assert "7" in stub.cancels


def test_explicit_pick_unavailable_fails_visibly(app, monkeypatch,
                                                 tmp_path):
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub,
                         worktree=tmp_path / "wt")
        # create guards disabled runtimes up front
        rt = db.session.get(RuntimeConnection, rtid)
        rt.enabled = False
        db.session.commit()
        with pytest.raises(d.DispatchError):
            d.create_execution(
                "u", None, run_config={"runtime_id": rtid},
                source_item=db.session.get(DiscoveredItem, diid))
        # if the pick becomes unavailable after queueing but before
        # submission, the submit path must fail visibly — not retarget
        rt.enabled = True
        db.session.commit()
        ex2 = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        rt.enabled = False
        db.session.commit()
        d._buildbot_assign_and_submit(ex2)
        db.session.refresh(ex2)
        assert ex2.state == ExecutionState.FAILED
        assert ex2.error_kind == "infrastructure"
        assert not stub.submits


def test_lost_response_reconciles_no_duplicate(app, monkeypatch,
                                               tmp_path):
    """A submission whose response was lost leaves a live brid — the
    redrive adopts it instead of forcing a second buildrequest."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub,
                         worktree=tmp_path / "wt")
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        # master already has a live brid carrying this execution id
        stub.existing = [{"buildrequestid": 42, "complete": False}]
        d._buildbot_assign_and_submit(ex)
        db.session.refresh(ex)
        assert ex.dispatch_id == "bb:42"
        assert not stub.submits        # adopted, never resubmitted


def test_connection_error_stays_queued_releases_slot(app, monkeypatch,
                                                     tmp_path):
    stub = _BBProbe()
    stub.fail_submit = _req.ConnectionError(
            "Failed to establish a new connection: connection refused")
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._buildbot_assign_and_submit(ex)
        db.session.refresh(ex)
        assert ex.state == ExecutionState.QUEUED
        assert ex.runner_id is None      # slot released for redrive
        # recovery: redrive submits again
        stub.fail_submit = None
        d._redrive_queued_remote()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.DISPATCHED
        assert ex.dispatch_id == "bb:7"


def test_requested_cancel_maps_canceled(app, monkeypatch, tmp_path):
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 6, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.CANCEL_REQUESTED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.CANCELED
        assert ex.outcome == Outcome.INCOMPLETE


def test_unrequested_cancel_maps_failed_infra(app, monkeypatch,
                                              tmp_path):
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 6, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        # Unrequested abort is NOT a user cancellation
        assert ex.state == ExecutionState.FAILED
        assert ex.error_kind == "infrastructure"
        assert "without a recorded cancellation" in ex.error_text


def test_success_collects_and_completes(app, monkeypatch, tmp_path):
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 0, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        # stage a fake uploaded artifact where _collect_buildbot reads
        arts = buildbot_cfg.artifacts_dir() / "PLACEHOLDER"
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        src = buildbot_cfg.artifacts_dir() / ex.id
        src.mkdir(parents=True)
        (src / "junit.xml").write_text(
            '<testsuite tests="1" failures="0"><testcase '
            'classname="T" name="c" time="0.1"/></testsuite>')
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.COMPLETED
        assert ex.outcome == Outcome.PASSED


def test_native_collect_outcome_reflects_operation(app, monkeypatch,
                                                   tmp_path):
    """A successful native collection ends PASSED (the operation
    succeeded), never INCOMPLETE from junit aggregation over zero
    cases. Ingest failure reads INCOMPLETE with the reason in
    error_text (regression: error_message was never a model column —
    ingest errors were silently dropped)."""
    import json as _json
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 0, "claimed": True}
    stub.br_state["8"] = {"complete": True, "results": 0, "claimed": True}
    stub.br_state["9"] = {"complete": True, "results": 0, "claimed": True}
    stub.br_state["10"] = {"complete": True, "results": 0, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        from testorchestrator.execution import (FrameworkProject,
                                                GitBinding)
        di = db.session.get(DiscoveredItem, diid)
        fp = FrameworkProject(project_id=di.project_id,
                              binding_id=di.binding_id,
                              framework="jest", name="jest",
                              discovery_status="ok")
        fp.test_roots_json = "[\".\"]"
        db.session.add(fp)
        db.session.flush()
        bnd = db.session.get(GitBinding, di.binding_id)

        def _mkex(brid):
            ex = d.create_execution(
                "u", None, binding=bnd,
                run_config={"runtime_id": rtid, "native_collect": True,
                            "fp_id": fp.id, "collect_roots": ["."]})
            ex.state = ExecutionState.DISPATCHED
            ex.dispatch_id = f"bb:{brid}"
            ex.runner_id = rid
            ex.runtime_id = rtid
            db.session.commit()
            return ex

        # success: valid collect.json -> COMPLETED/PASSED, no error
        ex = _mkex("7")
        src = buildbot_cfg.artifacts_dir() / ex.id
        src.mkdir(parents=True)
        (src / "collect.json").write_text(_json.dumps({
            "framework": fp.framework, "complete": True, "items": [
                {"kind": "test", "path": di.path, "name": "t1",
                 "node_id": di.path + "::t1", "granularity": "test",
                 "tags": []}], "warnings": []}))
        # failure: unreadable collect.json -> INCOMPLETE + reason
        ex2 = _mkex("8")
        src2 = buildbot_cfg.artifacts_dir() / ex2.id
        src2.mkdir(parents=True)
        (src2 / "collect.json").write_text("{not json")
        # SSH artifact layout preserves the remote report path; it is
        # the same collect document and must ingest identically.
        ex3 = _mkex("9")
        src3 = buildbot_cfg.artifacts_dir() / ex3.id
        nested = src3 / "proj" / "src" / "jest" / "Reports"
        nested.mkdir(parents=True)
        (nested / "collect.json").write_text(_json.dumps({
            "framework": fp.framework, "complete": True, "items": [
                {"kind": "test", "path": di.path, "name": "t1",
                 "node_id": di.path + "::t1", "granularity": "test",
                 "tags": []}], "warnings": []}))

        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        db.session.refresh(ex2)
        db.session.refresh(ex3)
        assert ex.state == ExecutionState.COMPLETED, ex.error_text
        assert ex.outcome == Outcome.PASSED, \
            f"collect outcome: {ex.outcome} err={ex.error_text}"
        assert not ex.error_text
        assert ex2.outcome == Outcome.INCOMPLETE
        assert "ingest failed" in (ex2.error_text or "").lower()
        assert ex3.state == ExecutionState.COMPLETED, ex3.error_text
        assert ex3.outcome == Outcome.PASSED, ex3.error_text
        assert not ex3.error_text


def test_native_collect_untrusted_inventory_is_not_passed(
        app, monkeypatch, tmp_path):
    """A collect document without authoritative completion evidence
    preserves inventory but must not be presented as a passed collection
    operation; partial collection is honest INCOMPLETE evidence."""
    import json as _json
    stub = _BBProbe()
    stub.br_state["11"] = {"complete": True, "results": 0,
                           "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        from testorchestrator.execution import (FrameworkProject,
                                                GitBinding)
        di = db.session.get(DiscoveredItem, diid)
        fp = FrameworkProject(project_id=di.project_id,
                              binding_id=di.binding_id,
                              framework="pytest", name="pytest",
                              discovery_status="ok")
        fp.test_roots_json = '["."]'
        db.session.add(fp)
        db.session.flush()
        bnd = db.session.get(GitBinding, di.binding_id)
        ex = d.create_execution(
            "u", None, binding=bnd,
            run_config={"runtime_id": rtid, "native_collect": True,
                        "fp_id": fp.id, "collect_roots": ["."]})
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:11"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        src = buildbot_cfg.artifacts_dir() / ex.id
        src.mkdir(parents=True)
        (src / "collect.json").write_text(_json.dumps({
            "framework": fp.framework, "complete": False, "items": [],
            "warnings": ["collection interrupted"]}))
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.COMPLETED
        assert ex.outcome == Outcome.INCOMPLETE
        assert "not trustworthy" in (ex.error_text or "")


def test_kre_buildbot_failure_classifies_license(
        app, monkeypatch, tmp_path):
    """A KRE run ending results=2 with a license error in the run log
    must surface error_kind='license' — not the generic 'no result
    data' execution verdict."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 2,
                          "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        stub_run_log_orig = stub.run_log
        stub.run_log = lambda *a, **k: "License is not activated"
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        stub.run_log = stub_run_log_orig
        assert ex.state == ExecutionState.FAILED
        assert ex.error_kind == "license"
        assert "license" in ex.error_text.lower()


def test_kre_ssh_failure_classifies_via_run_out(
        app, monkeypatch, tmp_path):
    """Agentless-SSH runs have no worker step log — the remote output
    lands as a run.out artifact. Classification must read it: a
    missing credential is 'license', never bare 'infrastructure'."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 2,
                          "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub,
                               target_type="ssh")
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        src = buildbot_cfg.artifacts_dir() / ex.id
        src.mkdir(parents=True)
        (src / "run.out").write_text(
            "Activation failed: No Offline License or you have "
            "forgot to put in your -apiKey command for online "
            "activation.\nKRE exit code: 2\n")
        stub.run_log = lambda *a, **k: ""  # no 'ssh-run' step match
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert ex.error_kind == "license"
        assert "license" in ex.error_text.lower()


def test_failed_ssh_run_confirms_remote_death(
        app, monkeypatch, tmp_path):
    """A failed/timed-out SSH run leaves the detached remote group
    running — terminal failure must confirm remote death (§6 timeout
    stops the full process tree)."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 2,
                          "claimed": True}
    kills = []
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        monkeypatch.setattr(d, "_ssh_remote_cancel",
                            lambda ex: kills.append(ex.id) or True)
        rid, rtid, diid = _env(app, monkeypatch, stub,
                               target_type="ssh")
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert kills == [ex.id]
        assert "[ssh remote group terminated]" in ex.error_text


def test_redrive_cancels_reissues_until_complete(
        app, monkeypatch, tmp_path):
    """request_cancel's buildrequest cancel is best-effort — a
    transient failure must not strand the remote run: each tick
    re-issues cancel while the buildrequest stays incomplete."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": False, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.CANCEL_REQUESTED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        assert d._redrive_cancels() == 1
        assert stub.cancels == ["7"]
        # Already-complete buildrequests are left alone.
        stub.br_state["7"] = {"complete": True, "results": 6}
        assert d._redrive_cancels() == 0
        assert stub.cancels == ["7"]


def test_kre_classify_ignores_benign_testcloud_fallback():
    """KRE logs "Failed to activate with TestCloud license" in every
    run before acquiring the KRE license. A run that activates fine
    and then fails for another reason must not classify 'license'."""
    from testorchestrator.adapters import kre
    from testorchestrator.adapters.kre import InvocationResult

    res = InvocationResult(exit_status=2)
    tail = (
        "Failed to activate with TestCloud license. "
        "Activated successfully with Katalon Runtime Engine license. "
        "Execution failed with error: "
        "com.katalon.execution.exception.ExecutionException: "
        "Found no test suite to execute in the test suite collection.")
    assert kre.classify_error(res, tail) != "license"

    fatal = InvocationResult(exit_status=2)
    assert kre.classify_error(
        fatal, "Failed to activate with Katalon Runtime Engine "
        "license.") == "license"

    # ISS-013: a failed API-key activation followed by KRE's own
    # argv-validation complaint ("Cannot find project") is a genuine
    # license rejection — the project marker must not mask it.
    # Sequence observed verbatim on real katalonc over SSH.
    lic_tail = (
        "Start activating offline...\n"
        "The number of valid offline licenses: 0\n"
        "Failed to activate with API key\n"
        "Failed to activate with TestCloud license. "
        "Failed to get organization or project info\n"
        "Project path is a folder.\n"
        "Invalid argument: Cannot find project '/w/proj/src'.\n"
        "KRE exit code: 5")
    assert kre.classify_error(InvocationResult(exit_status=5),
                            lic_tail) == "license"

    noact = InvocationResult(exit_status=2)
    assert kre.classify_error(noact, "License is not activated") \
        == "license"

    # The staged credential resolver failing before KRE launches is
    # never a license verdict (the license was never reached). Split by
    # layer: credential VALUE problems are config; file/transfer/
    # permission/executable problems are infrastructure.
    wrap = InvocationResult(exit_status=1)
    assert kre.classify_error(
        wrap, "kre_cred_exec: credential file unreadable") \
        == "infrastructure"
    assert kre.classify_error(
        wrap, "kre_cred_exec: KRE executable not found at the "
        "configured path") == "infrastructure"
    assert kre.classify_error(
        wrap, "kre_cred_exec: credential file is empty") == "config"
    assert kre.classify_error(
        wrap, "kre_cred_exec: conflicting credential source: -apiKey "
        "already supplied") == "config"

    # The step runner's kill marker → timeout is infrastructure even
    # when the coordinator reports a bare failure code.
    to = InvocationResult(exit_status=1)
    assert kre.classify_error(
        to, "command timed out: 20 seconds without output "
        "running [...] attempting to kill") == "infrastructure"

    # The logged argv always echoes "-projectPath=<dir>" — data, not
    # an error. The bare substring must not fire "config".
    argvecho = InvocationResult(exit_status=1)
    assert kre.classify_error(
        argvecho,
        "argv: [b'katalonc', b'-projectPath=.', b'-reportFolder=R'] "
        "program finished with exit code 1") != "config"
    # …while a real project-path complaint still classifies config.
    badproj = InvocationResult(exit_status=4)
    assert kre.classify_error(
        badproj, "cannot find project") == "config"
    # KRE's bad-selection marker is config, not infrastructure — but a
    # test failure mentioning "not found" inside a suite stays honest.
    badsuite = InvocationResult(exit_status=4)
    assert kre.classify_error(
        badsuite, "Test suite 'Test Suites/NOPE' not found.") \
        == "config"
    testfail = InvocationResult(exit_status=1)
    assert kre.classify_error(
        testfail, "Test suite 'TS2' — Test Cases/TC3 FAILED: "
        "element not found on page") != "config"

    # A truncated tail can lose the "Activated successfully" line
    # while keeping stray "Failed to activate with TestCloud" noise —
    # the suite-not-found marker only appears after activation, so it
    # outranks generic license words.
    truncated = InvocationResult(exit_status=4)
    assert kre.classify_error(
        truncated,
        "Failed to activate with TestCloud license. "
        "Test suite 'Test Suites/NOPE' not found. "
        "KRE exit code: 4") == "config"


def test_kre_exec_spec_staged_helper(app):
    """Credentialed KRE on a PB worker: the launcher travels inside
    the exec tar as src/.to_kre_cred_exec.{sh,ps1} and runs under the
    target-native shell — never a controller-host path or a
    PATH-resolved Python."""
    with app.app_context():
        ex = type("E", (), {})()
        ex.snapshot = lambda: {"run_config": {}}
        rt = type("R", (), {"executable_path": "/x"})()
        spec = buildbot_cfg.kre_exec_spec(
            ex, rt, ["a"], credential_file="C:/to/kre.key",
            posix=False, helper_launch=["powershell", "-File"],
            helper_sha256="ab12")
        assert spec["credential_wrapper"] == ".to_kre_cred_exec.ps1"
        assert spec["credential_wrapper"] == \
            buildbot_cfg.kre_cred_helper_name(True)
        assert spec["credential_launch"] == ["powershell", "-File"]
        assert spec["credential_file"] == "C:/to/kre.key"
        assert spec["helper_sha256"] == "ab12"
        spec_posix = buildbot_cfg.kre_exec_spec(
            ex, rt, ["a"], credential_file="/t/kre.key",
            credential_mastersrc="/staging/x.cred",
            helper_launch=["sh"], helper_sha256="cd34")
        assert spec_posix["credential_wrapper"] == ".to_kre_cred_exec.sh"
        assert spec_posix["credential_mastersrc"] == "/staging/x.cred"
        # No credential → no helper fields at all (missing-cred path
        # still runs the bare executable).
        spec2 = buildbot_cfg.kre_exec_spec(ex, rt, ["a"])
        assert "credential_wrapper" not in spec2
        assert "credential_launch" not in spec2


def test_kre_cred_helper_source_is_portable():
    """The staged launchers must exist in the payload: the POSIX one
    syntax-checks under sh and carries the setsid/scrub contract; the
    Windows one carries the kill-on-close job object."""
    import subprocess as _sp
    sh_src = buildbot_cfg.kre_cred_helper_source(False)
    assert sh_src.is_file()
    text = sh_src.read_text(encoding="utf-8")
    assert "setsid" in text
    assert "REDACTED" in text
    assert _sp.run(["sh", "-n", str(sh_src)]).returncode == 0
    ps_src = buildbot_cfg.kre_cred_helper_source(True)
    assert ps_src.is_file()
    ps = ps_src.read_text(encoding="utf-8")
    assert "AssignProcessToJobObject" in ps
    assert "KILL_ON_JOB_CLOSE" in ps or "0x2000" in ps
    assert "$limits = $info.BasicLimitInformation" in ps
    assert "$limits.LimitFlags = 0x2000" in ps
    assert "$info.BasicLimitInformation = $limits" in ps
    assert "$info.BasicLimitInformation.LimitFlags = 0x2000" not in ps


def test_prep_script_echo_is_not_a_retry_block(
        app, monkeypatch, tmp_path):
    """The prep step's stdio echoes the whole prep script in its
    header lines — including the literal TO_RETRY_BLOCKED echo text.
    That script echo must NOT be read as a refusal marker: only an
    emitted TO_RETRY_BLOCKED: output line means the prep refused."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 2,
                          "claimed": True}
    # Real log shape: header line contains the script body (marker
    # text embedded mid-line); no emitted marker anywhere.
    stub.prep_log = (
        "hsh -c 'af=.to_exec_attempt_deadbeef; n=$(( $(cat \"$af\" "
        "|| echo 0) + 1 )); echo \"$n\" > \"$af\"; if [ \"$n\" "
        "-gt 1 ]; then echo \"TO_RETRY_BLOCKED: attempt $n\"; "
        "exit 70; fi' to-exec ./katalonc\n"
        "oNPX-FAKE completed\n"
        "hprogram finished with exit code 2")
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert "TO_RETRY_BLOCKED" not in ex.error_text


def test_retry_blocked_maps_unknown_and_holds_reservations(
        app, monkeypatch, tmp_path):
    """A buildrequest resubmit REFUSED by prep (unresolvable prior
    attempt / retry policy exceeded) must map to UNKNOWN — not FAILED:
    the original attempt may still be live, so its reservations stay
    held and the row lands on the reconciliation queue."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 2,
                          "claimed": True}
    stub.prep_log = ("TO_RETRY_BLOCKED: pid 4242 alive; env marker "
                     "mismatch or unreadable — original attempt state "
                     "unresolved, relaunch blocked")
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.DISPATCHED
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.add(d.ResourceReservation(
            execution_id=ex.id, runner_id=rid,
            resource_kind="slot", slot_index=0))
        db.session.commit()
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.UNKNOWN
        assert ex.error_kind == "infrastructure"
        assert "TO_RETRY_BLOCKED" in ex.error_text
        assert "reconciliation" in ex.error_text
        resv = d.ResourceReservation.query.filter_by(
            execution_id=ex.id, released_at=None).all()
        assert resv                  # claims stay held — never freed
        assert Outcome[ex.outcome.name] == Outcome.INCOMPLETE


def test_retry_policy_rendered_into_specs(app):
    """retry_enabled/max_attempts come from run_config — explicit, not
    implied by attempt bookkeeping."""
    with app.app_context():
        ex = type("E", (), {})()
        ex.snapshot = lambda: {"run_config": {
            "max_attempts": "5", "retry_enabled": False}}
        spec = buildbot_cfg.kre_exec_spec(
            ex, type("R", (), {"executable_path": "/x"})(), ["a"])
        assert spec["max_attempts"] == 5
        assert spec["retry_enabled"] is False
        ex2 = type("E", (), {})()
        ex2.snapshot = lambda: {"run_config": {}}
        spec2 = buildbot_cfg.node_exec_spec(ex2, "/x", ["a"])
        assert spec2["max_attempts"] == 3
        assert spec2["retry_enabled"] is True
        # None (readiness probe) gets the safe defaults, no crash
        spec3 = buildbot_cfg.ssh_exec_spec(None, "py", "d", "f")
        assert spec3["max_attempts"] == 3


def test_ssh_exec_spec_windows_controller_disables_posix_retries(app, monkeypatch):
    """SSH specs run on the controller-side dispatcher worker. On a
    Windows controller the spec must select the Windows worker steps
    and disable automatic relaunch, independent of the POSIX SSH
    target's shell protocol."""
    ex = type("E", (), {})()
    ex.snapshot = lambda: {"run_config": {
        "retry_enabled": True, "max_attempts": 3}}
    monkeypatch.setattr(buildbot_cfg.os, "name", "nt")
    spec = buildbot_cfg.ssh_exec_spec(ex, "py", "d", "f")
    assert spec["posix"] is False
    assert spec["retry_enabled"] is False
    assert spec["max_attempts"] == 1


def test_retry_policy_persisted_in_snapshot(app, monkeypatch, tmp_path):
    """The policy must survive the immutable snapshot — a UI/API
    run_config reaches the worker-side prep unchanged. Disabling
    retries means a resubmitted buildrequest hits attempt 2 and is
    blocked, not relaunched."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub,
                             worktree=tmp_path / "wt")
        ex = d.create_execution(
            "u", None,
            run_config={"runtime_id": rtid,
                        "retry_enabled": False, "max_attempts": "5"},
            source_item=db.session.get(DiscoveredItem, diid))
        rc = ex.snapshot()["run_config"]
        assert rc["retry_enabled"] is False
        assert rc["max_attempts"] == 5          # clamped/str→int
        rt = db.session.get(RuntimeConnection, rtid)
        spec = buildbot_cfg.kre_exec_spec(ex, rt, ["a"])
        assert spec["retry_enabled"] is False   # snapshot→spec chain
        assert spec["max_attempts"] == 5
        # defaults when unset
        ex2 = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        rc2 = ex2.snapshot()["run_config"]
        assert rc2["retry_enabled"] is True
        assert rc2["max_attempts"] == 3


def test_windows_spec_forces_retry_disabled(app):
    """No confirmed-orphan resolution exists on Windows, so the spec
    forces retry_enabled=false/max_attempts=1 regardless of what the
    run_config asked for — a silent unconditional relaunch must be
    impossible. The worker-side prep counter enforces attempt>1."""
    with app.app_context():
        ex = type("E", (), {})()
        ex.snapshot = lambda: {"run_config": {
            "max_attempts": "5", "retry_enabled": True}}
        rt = type("R", (), {"executable_path": "/x"})()
        spec = buildbot_cfg.kre_exec_spec(ex, rt, ["a"], posix=False)
        assert spec["posix"] is False
        assert spec["retry_enabled"] is False
        assert spec["max_attempts"] == 1
        spec2 = buildbot_cfg.node_exec_spec(ex, "npx", ["a"],
                                            posix=False)
        assert spec2["retry_enabled"] is False
        assert spec2["max_attempts"] == 1


class _FakeChan:
    def __init__(self, out=b"", rc=0):
        self._out = out
        self._rc = rc
    def settimeout(self, t):
        pass
    def exec_command(self, cmd):
        self.cmd = cmd
    def makefile(self, mode):
        import io
        return io.BytesIO(self._out)
    def makefile_stderr(self, mode):
        import io
        return io.BytesIO(b"")
    def recv_exit_status(self):
        return self._rc


def test_ssh_remote_cancel_kills_process_group(app, monkeypatch, tmp_path):
    """Regression: portal cancel must kill the detached remote process
    group itself — the buildbot worker SIGKILLs to_ssh_exec before its
    SIGTERM handler runs, so nothing else terminates the sshd-side run."""
    import json as _json
    from testorchestrator import dispatch as d, buildbot_cfg
    with app.app_context():
        rid, rtid, diid = _env(app, monkeypatch, _BBProbe())
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        specs = buildbot_cfg.run_specs_dir()
        specs.mkdir(parents=True, exist_ok=True)
        (specs / f"{ex.id}.json").write_text(_json.dumps({
            "host": "127.0.0.1", "port": "22", "username": "u",
            "key_file": str(tmp_path / "k"),
            "host_key_fingerprint": "", "remote_workdir": "/w/e1"}))

        # no paramiko transport needed at all -> None only without spec
        import paramiko
        (tmp_path / "k").write_text("x")
        monkeypatch.setattr(paramiko.Ed25519Key, "from_private_key_file",
                            classmethod(lambda cls, f: object()))
        calls = []

        class _T:
            def __init__(self, sock):
                pass
            def start_client(self, timeout=0):
                pass
            def auth_publickey(self, u, k):
                pass
            def open_session(self, timeout=0):
                # pid present on first exec (cat run.pid), dead on check
                c = _FakeChan(b"4242\n" if not calls else b"dead\n")
                calls.append(c)
                return c
            def close(self):
                pass
        import socket as _sock
        monkeypatch.setattr(d, "_sock", None, raising=False)
        import testorchestrator.dispatch as dd
        # patch the socket create used inside _ssh_remote_cancel
        orig = _sock.create_connection
        monkeypatch.setattr(_sock, "create_connection",
                            lambda *a, **k: object())
        monkeypatch.setattr(paramiko, "Transport", _T)
        monkeypatch.setattr(dd.time, "sleep", lambda s: None)

        # first _run returns "4242" for every command; make the
        # kill -0 check return dead by keying on command content
        class _T2(_T):
            def open_session(self, timeout=0):
                c = _FakeChan(b"4242\n")
                calls.append(c)
                return c
        # Simpler: sequence channels — cat run.pid, kill cmd, kill -0
        seq = [b"4242\n", b"", b"dead\n"]
        class _T3:
            def __init__(self, sock): pass
            def start_client(self, timeout=0): pass
            def auth_publickey(self, u, k): pass
            def open_session(self, timeout=0):
                out = seq.pop(0) if seq else b"dead\n"
                c = _FakeChan(out); calls.append(c)
                return c
            def close(self): pass
        monkeypatch.setattr(paramiko, "Transport", _T3)

        ok = d._ssh_remote_cancel(ex)
        assert ok is True
        kill_cmds = [c.cmd for c in calls]
        assert any("kill -TERM -4242" in c for c in kill_cmds)
        assert any("kill -0 4242" in c for c in kill_cmds)

        # group still alive -> unconfirmed
        seq2 = [b"4242\n", b"", b"alive\n"]
        class _T4(_T3):
            def open_session(self, timeout=0):
                out = seq2.pop(0) if seq2 else b"alive\n"
                c = _FakeChan(out); calls.append(c)
                return c
        monkeypatch.setattr(paramiko, "Transport", _T4)
        assert d._ssh_remote_cancel(ex) is False

        # no spec file at all -> None (non-SSH run)
        ex2 = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        assert d._ssh_remote_cancel(ex2) is None


def test_staging_cleared_on_predispatch_fail(app, monkeypatch, tmp_path):
    """A _fail INSIDE _submit_buildbot (after stage_source — e.g. an
    unresolvable credential_ref) leaves no staged tar/cred behind."""
    stub = _BBProbe()
    ids = _env(app, monkeypatch, stub, target_type="ssh")
    rid, rtid, diid = ids
    with app.app_context():
        rt = db.session.get(RuntimeConnection, rtid)
        rt.credential_ref = "portal-side-secret"   # unknown ref → fail
        db.session.commit()
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        sd = buildbot_cfg.staging_dir()
        sd.mkdir(parents=True, exist_ok=True)
        d._buildbot_assign_and_submit(ex)
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert "does not exist" in ex.error_text
        assert not (sd / f"{ex.id}.tar").exists()
        assert not (sd / f"{ex.id}.cred").exists()


def test_sweep_removes_terminal_leftovers_keeps_live(app, tmp_path):
    """Reconcile sweep deletes staged files of terminal executions;
    DISPATCHED/QUEUED runs and unknown ids keep theirs."""
    with app.app_context():
        sd = buildbot_cfg.staging_dir()
        sd.mkdir(parents=True, exist_ok=True)
        db.session.add(Project(id="p-x", name="p-x"))
        db.session.flush()
        done = Execution(project_id="p-x",
                         state=ExecutionState.FAILED)
        live = Execution(project_id="p-x",
                         state=ExecutionState.DISPATCHED)
        db.session.add_all([done, live])
        db.session.commit()
        for eid in (done.id, live.id, "no-such-exec"):
            (sd / f"{eid}.tar").write_text("x")
        removed = d._sweep_stale_staging()
        assert removed >= 1
        assert not (sd / f"{done.id}.tar").exists()
        assert (sd / f"{live.id}.tar").exists()
        assert (sd / "no-such-exec.tar").exists()


def test_gtest_windows_pb_uses_python_driver(app, monkeypatch, tmp_path):
    """Windows PB runner + gtest runtime: no POSIX gate — the spec runs
    the staged Python driver with posix=False and carries the run
    manifest as argv."""
    stub = _BBProbe()
    monkeypatch.setattr(BuildbotAdapter, "from_settings",
                        classmethod(lambda cls: stub))
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _s.update({"buildbot_endpoint": "http://stub",
                   "buildbot_home": "/tmp/bb-test-home"})
        r = Runner(name="bb-win", connection_mode="remote",
                   target_type="buildbot-worker",
                   os_arch="windows-x86_64", max_slots=2)
        db.session.add(r)
        db.session.flush()
        rt = RuntimeConnection(
            name="gt", runner_id=r.id, runtime_kind="gtest",
            executable_path=r"C:\Python312\python.exe", enabled=True,
            readiness_state="ready-execution")
        db.session.add(rt)
        db.session.flush()
        p = Project(name="p")
        db.session.add(p)
        db.session.flush()
        cfg = rt.config()
        cfg["_exec_ready"] = {p.id: {"validated_at": "now"}}
        rt.config_json = json.dumps(cfg)
        wt = tmp_path / "wt"
        (wt / "gtest" / "build").mkdir(parents=True)
        (wt / "gtest" / "build" / "to_gtest.exe").write_text("pe")
        b = GitBinding(project_id=p.id, name="b", url="/x",
                       worktree_path=str(wt))
        db.session.add(b)
        db.session.flush()
        di = DiscoveredItem(project_id=p.id, binding_id=b.id,
                            kind="suite", path="gtest/build", name="gt",
                            sha="s", order_idx=0)
        db.session.add(di)
        db.session.commit()
        ex = d.create_execution(
            "u", None, run_config={
                "runtime_id": rt.id,
                "spec": "gtest/build/to_gtest.exe",
                "gtest_filter": "Smoke.*"},
            source_item=db.session.get(DiscoveredItem, di.id))
        d._handle_event(_event_for(ex))
        ex = db.session.get(Execution, ex.id)
        assert ex.state == ExecutionState.DISPATCHED, (
            ex.state, ex.error_kind, ex.error_text)
        assert len(stub.submits) == 1
        spec = json.loads(stub.submits[0][2]["exec_spec"])
        assert spec["posix"] is False
        assert spec["args"][0] == ".to_gtest_run.py"
        manifest = json.loads(spec["args"][1])
        assert manifest["runs"] == [["gtest/build/to_gtest.exe",
                                     "Smoke.*", "to_gtest.exe"]]
        assert manifest["posix"] is False


def test_cancel_request_governs_over_late_passing_results(
        app, monkeypatch, tmp_path):
    """ISS-023 (lost cancel, live cell 8fa43035): a cancel requested
    while running must NEVER surface as COMPLETED/PASSED, even when
    the run — typically a buildbot auto-retry the cancel didn't reach
    — produced clean passing junit afterwards. The user intent governs
    the terminal state; the results remain collected as evidence but
    the execution is CANCELED/INCOMPLETE."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 0, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.CANCEL_REQUESTED
        ex.cancel_reason = "user cancel"
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        # passing junit lands despite the cancel (retry ran to completion)
        src = buildbot_cfg.artifacts_dir() / ex.id
        src.mkdir(parents=True)
        (src / "junit.xml").write_text(
            '<testsuite tests="1" failures="0"><testcase '
            'classname="T" name="c" time="0.1"/></testsuite>')
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state != ExecutionState.COMPLETED, \
            "a cancelled execution must never report completed"
        assert ex.outcome != Outcome.PASSED, \
            "a cancelled execution must never report passed"
        assert ex.state == ExecutionState.CANCELED
        assert ex.outcome == Outcome.INCOMPLETE


def test_cancel_unconfirmed_with_results_stays_failed_infra(
        app, monkeypatch, tmp_path):
    """Cancel with UNCONFIRMED remote kill + results arriving anyway:
    the process tree may have run unsupervised — FAILED/infrastructure,
    never canceled-and-certainly never passed."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 0, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.CANCEL_REQUESTED
        ex.cancel_reason = "user cancel [ssh remote kill UNCONFIRMED]"
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        src = buildbot_cfg.artifacts_dir() / ex.id
        src.mkdir(parents=True)
        (src / "junit.xml").write_text(
            '<testsuite tests="1" failures="0"><testcase '
            'classname="T" name="c" time="0.1"/></testsuite>')
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.FAILED
        assert ex.error_kind == "infrastructure"
        assert ex.outcome == Outcome.INCOMPLETE


def test_requested_cancel_clears_racing_unrequested_text(
        app, monkeypatch, tmp_path):
    """Live cell 45566a02: a racing first pass can write the
    unrequested-abort message before the cancel commit lands; when the
    requested-cancel classification later wins, the contradicting text
    must not survive — CANCELED carries no error."""
    stub = _BBProbe()
    stub.br_state["7"] = {"complete": True, "results": 6, "claimed": True}
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _env(app, monkeypatch, stub)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        ex.state = ExecutionState.CANCEL_REQUESTED
        ex.cancel_reason = "user cancel"
        # stale text from the racing first pass
        ex.error_kind = "infrastructure"
        ex.error_text = ("buildbot run bb:7 ended CANCELLED without a "
                         "recorded cancellation request")
        ex.dispatch_id = "bb:7"
        ex.runner_id = rid
        ex.runtime_id = rtid
        db.session.commit()
        d.reconcile_buildbot_runs()
        db.session.refresh(ex)
        assert ex.state == ExecutionState.CANCELED
        assert not ex.error_text
        assert not ex.error_kind


def test_suite_path_rebased_for_subdirectory_binding(app, monkeypatch, tmp_path):
    """Discovered paths are repo-root-relative but a subdirectory binding
    stages that subdir as the source root — suite_path must be rebased or
    the runner exits 'file or directory not found' with no results."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _, rtid, diid = _env(app, monkeypatch, stub,
                             worktree=tmp_path / "wt")
        di = db.session.get(DiscoveredItem, diid)
        b = db.session.get(GitBinding, di.binding_id)
        b.subdirectory = "pytest"
        di.path = "pytest/test_smoke.py"
        db.session.commit()
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        assert ex.snapshot()["run_config"]["suite_path"] == "test_smoke.py"
        # exact-subdir selection means 'the whole staged root'
        di2 = DiscoveredItem(project_id=di.project_id, binding_id=b.id,
                             kind="suite", path="pytest", name="root",
                             sha="s", order_idx=9)
        db.session.add(di2)
        db.session.commit()
        ex2 = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, di2.id))
        assert ex2.snapshot()["run_config"]["suite_path"] == ""
        # no subdirectory — path passes through verbatim
        b.subdirectory = ""
        db.session.commit()
        ex3 = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        assert ex3.snapshot()["run_config"]["suite_path"] == "pytest/test_smoke.py"


def _bdd_env(app, monkeypatch, stub, tmp_path):
    """pytest-bdd fixture: one framework project, two features — the
    selected one with two exactly-bound scenarios, plus a bound
    scenario in the OTHER feature (the negative-selection witness)."""
    from testorchestrator.execution import FrameworkProject
    _, rtid, diid = _env(app, monkeypatch, stub,
                         worktree=tmp_path / "wt")
    di = db.session.get(DiscoveredItem, diid)
    rt = db.session.get(RuntimeConnection, rtid)
    rt.runtime_kind = "pytest"
    fp = FrameworkProject(project_id=di.project_id, name="bdd",
                          framework="pytest-bdd", binding_id=di.binding_id,
                          discovery_status="ok")
    db.session.add(fp)
    db.session.flush()

    def _item(kind, path, name, gran, node_id="", selectable=True):
        it = DiscoveredItem(
            project_id=di.project_id, binding_id=di.binding_id,
            framework_project_id=fp.id, framework="pytest-bdd",
            kind=kind, path=path, name=name, sha="s", order_idx=0,
            node_id=node_id, granularity=gran, selectable=selectable)
        db.session.add(it)
        return it

    suite = _item("suite", "features/smoke.feature", "smoke", "file",
                  node_id="features/smoke.feature")
    _item("scenario", "features/smoke.feature", "addition works",
          "scenario", node_id="tests/test_bdd.py::test_addition")
    _item("scenario", "features/smoke.feature", "addition negative",
          "scenario", node_id="tests/test_bdd.py::test_addition_neg")
    # unbound scenario in the same feature — no node id, must not run
    _item("scenario", "features/smoke.feature", "unbound", "scenario",
          node_id="", selectable=False)
    # negative witness: a bound scenario of a DIFFERENT feature
    _item("scenario", "features/fail.feature", "subtraction fails",
          "scenario", node_id="tests/test_bdd.py::test_subtraction")
    db.session.commit()
    return fp, suite, rtid


def test_pytestbdd_feature_translates_to_bound_scenario_node_ids(
        app, monkeypatch, tmp_path):
    """ISS-026: pytest never collects a bare .feature positional — the
    feature selection must dispatch the exact node IDs of its bound
    scenarios, and ONLY those (negative selection)."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        from testorchestrator import execution_readiness
        monkeypatch.setattr(execution_readiness, "execution_ready",
                            lambda rt, pid: True)
        fp, suite, rtid = _bdd_env(app, monkeypatch, stub, tmp_path)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, suite.id))
        rc = ex.snapshot()["run_config"]
        nids = sorted(rc.get("node_ids") or [])
        assert nids == ["tests/test_bdd.py::test_addition",
                        "tests/test_bdd.py::test_addition_neg"]
        # negative selection: the other feature's bound scenario and
        # this feature's unbound scenario are absent
        assert "tests/test_bdd.py::test_subtraction" not in nids
        assert all("unbound" not in n for n in nids)
        # suite_path stays for provenance; argv drops it (node_ids win)
        assert rc["suite_path"] == "features/smoke.feature"
        from testorchestrator.adapters import pytestfw
        args = pytestfw.build_args(suite_path=rc["suite_path"],
                                   node_ids=rc["node_ids"])
        assert "features/smoke.feature" not in args


def test_pytestbdd_feature_without_binding_refused(
        app, monkeypatch, tmp_path):
    """A feature whose scenarios all lack exact bindings cannot resolve
    node IDs — dispatch refuses with the explanation."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        from testorchestrator import execution_readiness
        monkeypatch.setattr(execution_readiness, "execution_ready",
                            lambda rt, pid: True)
        fp, suite, rtid = _bdd_env(app, monkeypatch, stub, tmp_path)
        # sever every binding in the selected feature
        for it in DiscoveredItem.query.filter_by(
                framework_project_id=fp.id,
                path="features/smoke.feature",
                granularity="scenario").all():
            it.node_id = ""
            it.selectable = False
        db.session.commit()
        import pytest as _pt
        with _pt.raises(d.DispatchError, match="no exact @scenario"):
            d.create_execution(
                "u", None, run_config={"runtime_id": rtid},
                source_item=db.session.get(DiscoveredItem, suite.id))


def _fp_env(app, monkeypatch, stub, framework, project_root,
            item_path, tmp_path, engine="", target_type="local"):
    """Framework-project dispatch environment: binding worktree,
    validated FP with the given project_root, one discovered item,
    matching-kind runtime. Returns (runner_id, runtime_id, item_id)."""
    monkeypatch.setattr(BuildbotAdapter, "from_settings",
                        classmethod(lambda cls: stub))
    with app.app_context():
        _s.update({"buildbot_endpoint": "http://stub",
                   "buildbot_home": "/tmp/bb-test-home"})
        r = Runner(name="fp-target", connection_mode="local",
                   target_type=target_type, os_arch="linux", max_slots=2,
                   ssh_workdir=("/tmp/to-ssh-runs" if target_type == "ssh"
                                else ""))
        db.session.add(r)
        db.session.flush()
        kind = {"postman": "postman", "bruno": "bruno",
                "pytest": "pytest", "robot": "robot", "jest": "jest",
                "behave": "behave", "gtest": "gtest"}[framework]
        rt = RuntimeConnection(name=f"{kind}-rt", runner_id=r.id,
                               executable_path="/opt/tc/bin",
                               enabled=True, runtime_kind=kind)
        db.session.add(rt)
        db.session.flush()
        p = Project(name="fp-proj")
        db.session.add(p)
        db.session.flush()
        wt = tmp_path / "wt"
        (wt / project_root).mkdir(parents=True, exist_ok=True)
        b = GitBinding(project_id=p.id, name="b", url="/x",
                       worktree_path=str(wt))
        db.session.add(b)
        db.session.flush()
        from testorchestrator.execution import FrameworkProject
        fp = FrameworkProject(project_id=p.id, binding_id=b.id,
                              name=f"{framework}-fp", framework=framework,
                              project_root=project_root,
                              discovery_status="ok")
        db.session.add(fp)
        db.session.flush()
        di = DiscoveredItem(project_id=p.id, binding_id=b.id,
                            framework_project_id=fp.id,
                            framework=framework,
                            kind=("collection" if framework
                                  in ("postman", "bruno") else "suite"),
                            path=item_path, name=item_path,
                            node_id=item_path,
                            granularity=("collection" if framework
                                         == "bruno" else "file"),
                            sha="s", order_idx=0)
        db.session.add(di)
        db.session.commit()
        from testorchestrator import execution_readiness
        rt_row = db.session.get(RuntimeConnection, rt.id)
        rt_row.readiness_state = "project-validation-required"
        execution_readiness._stamp(rt_row, p.id,
                                   ["toolchain", "association"])
        db.session.commit()
        return r.id, rt.id, di.id


def _decode_spec(props):
    import json as _j
    enc = props.get("exec_spec", "")
    try:
        return _j.loads(enc)
    except (TypeError, ValueError):
        pass
    # encode_props may nest/base64 — try the adapter decode
    try:
        from testorchestrator.buildbot_adapter import BuildbotAdapter
        return BuildbotAdapter.decode_props(enc)
    except Exception:
        return {"_raw": str(enc)[:300]}


def test_postman_exec_workdir_rebased_to_project_root(app, monkeypatch,
                                                      tmp_path):
    """Regression: discovery scopes item paths to fp.project_root —
    a collection at postman/collection.json in the checkout is
    pathed 'collection.json'. The exec workdir must be rebased into
    build/src/postman or newman exits 'no such file' and the run
    ends with 'no result data' (v9 live failure bb:358)."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _fp_env(app, monkeypatch, stub, "postman",
                                  "postman", "collection.json", tmp_path)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        spec = _decode_spec(stub.submits[0][2] or {})
        wd = spec.get("exec_workdir") or spec.get("workdir") or ""
        assert wd == "build/src/postman", (
            f"exec workdir must include the framework project root; "
            f"got {wd!r} — spec keys: {sorted(spec)[:12]}")


def test_bruno_exec_workdir_rebased_to_project_root(app, monkeypatch,
                                                    tmp_path):
    """Regression: bruno executes FROM the collection root; with the
    collection scoped under fp.project_root='bruno' the workdir must
    be build/src/bruno (collection root '.'), not the bare checkout."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _fp_env(app, monkeypatch, stub, "bruno",
                                  "bruno", ".", tmp_path)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        spec = _decode_spec(stub.submits[0][2] or {})
        wd = spec.get("exec_workdir") or spec.get("workdir") or ""
        assert wd.rstrip("/.") in ("build/src/bruno",), (
            f"bruno exec workdir must include project root; got {wd!r}")


@pytest.mark.parametrize("framework,item_path,root", [
    ("pytest", "test_pass.py", "pytest suite áé"),
    ("robot", "pass.robot", "robot suite áé"),
    ("behave", "pass.feature", "behave suite áé"),
])
def test_python_framework_exec_workdir_rebased_to_project_root(
        app, monkeypatch, tmp_path, framework, item_path, root):
    """Regression: pytest/robot discovered-item paths are scoped to
    fp.project_root. Running them from the bare checkout makes the
    framework exit 'file not found' before producing results — the
    live Windows standalone-worker failures bb:15/bb:16. The exec
    cwd and report upload must follow the framework project root."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _fp_env(app, monkeypatch, stub, framework,
                                  root, item_path, tmp_path)
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        spec = _decode_spec(stub.submits[0][2] or {})
        wd = spec.get("exec_workdir") or spec.get("workdir") or ""
        assert wd == "build/src/" + root, (
            f"{framework} exec workdir must include fp.project_root; "
            f"got {wd!r}")
        assert spec.get("report_src") == "src/" + root + "/Reports", (
            f"report upload must follow the exec workdir; got "
            f"{spec.get('report_src')!r}")
        assert item_path in [str(a) for a in spec.get("args") or []], (
            f"item path must stay project-root-relative; args: "
            f"{spec.get('args')!r}")


@pytest.mark.parametrize("framework,item_path,root", [
    ("pytest", "test_pass.py", "pytest suite áé"),
    ("robot", "pass.robot", "robot suite áé"),
    ("behave", "pass.feature", "behave suite áé"),
])
def test_python_framework_ssh_exec_subdir_rebased_to_project_root(
        app, monkeypatch, tmp_path, framework, item_path, root):
    """SSH dispatcher variant of the fp.project_root regression: the
    agentless remote cwd and report path must match the worker
    topology exactly, including spaces/non-ASCII path fragments."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _fp_env(app, monkeypatch, stub, framework,
                                  root, item_path, tmp_path,
                                  target_type="ssh")
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._handle_event(_event_for(ex))
        spec = json.loads((tmp_path / "run-specs" / f"{ex.id}.json")
                          .read_text())
        assert spec["exec_subdir"] == "src/" + root
        assert spec["report_rel"] == "proj/src/" + root + "/Reports"
        assert item_path in [str(a) for a in spec.get("args") or []]


def test_postman_cli_engine_from_runtime_config(app, monkeypatch, tmp_path):
    """Regression: the add-runtime wizard stores the engine choice in
    the runtime config (postman-cli vs newman); readiness validates it,
    but dispatch only read fp.settings — a wizard-created Postman CLI
    runtime silently executed with newman argv ('run collection.json'
    rejected by postman-cli as unknown command; v10 live bb:378)."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        rid, rtid, diid = _fp_env(app, monkeypatch, stub, "postman",
                                  "postman", "collection.json", tmp_path)
        import json as _j
        rt = db.session.get(RuntimeConnection, rtid)
        cfg = dict(rt.config())
        cfg["engine"] = "postman-cli"
        rt.config_json = _j.dumps(cfg)
        db.session.commit()
        ex = d.create_execution(
            "u", None, run_config={"runtime_id": rtid},
            source_item=db.session.get(DiscoveredItem, diid))
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        spec = _decode_spec(stub.submits[0][2] or {})
        argv = [spec.get("executable", "")] + list(spec.get("args") or [])
        joined = " ".join(str(a) for a in argv)
        assert "collection run" in joined or argv[1:3] == ["collection", "run"], (
            f"postman-cli engine must produce 'collection run' argv; "
            f"got {joined[:160]}")
        assert "Reports/junit/postman.xml" in joined, (
            "postman-cli v2.1 junit export path expected")
        assert "newman" not in joined, (
            "newman invocation must not reach a postman-cli runtime")


def test_node_native_collect_uses_configured_toolchain_siblings():
    """Native collection executes the collector with the node binary
    beside the configured npx while npm ci still uses the sibling npm;
    substituting PATH-provided tools loses the pinned toolchain."""
    rt = RuntimeConnection(
        name="node-rt", executable_path="/opt/tc/bin/npx",
        runtime_kind="jest")
    node, npm = d._node_npm_paths(rt, False, True)
    assert node == "/opt/tc/bin/node"
    assert npm == "/opt/tc/bin/npm"


def test_node_toolchain_paths_follow_target_platform_not_controller():
    """A Windows controller targeting POSIX SSH must not rewrite the
    configured POSIX npx sibling path with backslashes (matrix wave:
    npm ci never started remotely). Windows targets keep ntpath shape."""
    rt = RuntimeConnection(
        name="node-rt", executable_path="/home/to-target/node24/bin/npx",
        runtime_kind="jest")
    node, npm = d._node_npm_paths(rt, False, True)
    assert node == "/home/to-target/node24/bin/node"
    assert npm == "/home/to-target/node24/bin/npm"
    rt.executable_path = r"C:\tools\nodejs24\npx.cmd"
    node, npm = d._node_npm_paths(rt, True, True)
    assert node == r"C:\tools\nodejs24\node.exe"
    assert npm == r"C:\tools\nodejs24\npm.cmd"


def test_gtest_windows_driver_rebased_to_project_root(app, monkeypatch,
                                                      tmp_path):
    """Regression: the staged Windows gtest driver lives at the source
    root. In a monorepo it must be referenced relative to the project-root
    cwd, otherwise Windows executions fail before the binary starts."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _rid, rtid, diid = _fp_env(app, monkeypatch, stub, "gtest",
                                   "gtest", "build/to_gtest.exe",
                                   tmp_path)
        di = db.session.get(DiscoveredItem, diid)
        runner = db.session.get(Runner, di.project.runners[0].id) if False else None
        # _fp_env uses a local runner; make it explicitly Windows so the
        # staged-Python-driver branch is exercised.
        rt = db.session.get(RuntimeConnection, rtid)
        rt.runner.os_arch = "windows/amd64"
        db.session.commit()
        ex = d.create_execution(
            "u", None, binding=db.session.get(GitBinding, di.binding_id),
            run_config={"runtime_id": rtid,
                        "framework": "gtest",
                        "fp_id": di.framework_project_id,
                        "gtest": {"executables": ["build/to_gtest*.exe"]}},
            source_item=di)
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        spec = _decode_spec(stub.submits[0][2] or {})
        assert spec["exec_workdir"] == "build/src/gtest"
        assert spec["args"][0] == "../.to_gtest_run.py"


def test_gtest_native_collect_rebased_to_project_root(app, monkeypatch,
                                                      tmp_path):
    """Regression: gtest executable patterns are project-root-relative.
    Native collection must run from build/src/<project_root> (and use
    the collector staged at the source root), or build/* never matches
    in a monorepo layout."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _rid, rtid, diid = _fp_env(app, monkeypatch, stub, "gtest",
                                   "gtest", "build/to_gtest.exe",
                                   tmp_path)
        di = db.session.get(DiscoveredItem, diid)
        ex = d.create_execution(
            "u", None, binding=db.session.get(GitBinding, di.binding_id),
            run_config={"runtime_id": rtid, "framework": "gtest",
                        "fp_id": di.framework_project_id,
                        "native_collect": True,
                        "gtest": {"executables": ["build/to_gtest*.exe"]}})
        d._handle_event(_event_for(ex))
        assert len(stub.submits) == 1
        spec = _decode_spec(stub.submits[0][2] or {})
        assert spec["exec_workdir"] == "build/src/gtest"
        assert spec["report_src"] == "src/gtest/Reports"
        assert spec["args"][0] == "../.to_collect.py"
        assert spec["args"][1] == "build/to_gtest*.exe"


def test_gtest_native_collect_ssh_rebased_to_project_root(
        app, monkeypatch, tmp_path):
    """SSH native gtest collection must use the same project-root cwd
    and report layout as worker execution; previously it was submitted
    as a worker-local spec even for an SSH runtime."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _rid, rtid, diid = _fp_env(app, monkeypatch, stub, "gtest",
                                   "gtest", "build/to_gtest.exe",
                                   tmp_path, target_type="ssh")
        di = db.session.get(DiscoveredItem, diid)
        ex = d.create_execution(
            "u", None, binding=db.session.get(GitBinding, di.binding_id),
            run_config={"runtime_id": rtid, "framework": "gtest",
                        "fp_id": di.framework_project_id,
                        "native_collect": True,
                        "gtest": {"executables": ["build/to_gtest*.exe"]}})
        d._handle_event(_event_for(ex))
        spec = json.loads((tmp_path / "run-specs" / f"{ex.id}.json")
                          .read_text())
        assert spec["exec_subdir"] == "src/gtest"
        assert spec["report_rel"] == "proj/src/gtest/Reports"
        assert spec["args"][0] == "../.to_collect.py"
        assert spec["args"][1] == "build/to_gtest*.exe"


def test_node_native_collect_ssh_uses_node_and_toolchain_npm(
        app, monkeypatch, tmp_path):
    """Regression: native node collection must execute .to_collect.js
    with the node sibling of the configured npx, while dependency
    preparation still uses the sibling npm. Passing the collector to
    npx made npm treat the script path as a package on SSH targets."""
    stub = _BBProbe()
    with app.app_context():
        monkeypatch.setattr(buildbot_cfg, "home", lambda: tmp_path)
        _rid, rtid, diid = _fp_env(app, monkeypatch, stub, "jest",
                                   "jest", "smoke.test.js", tmp_path,
                                   target_type="ssh")
        (tmp_path / "wt" / "jest" / "package-lock.json").write_text("{}")
        rt = db.session.get(RuntimeConnection, rtid)
        rt.executable_path = "/opt/tc/bin/npx"
        db.session.commit()
        di = db.session.get(DiscoveredItem, diid)
        ex = d.create_execution(
            "u", None, binding=db.session.get(GitBinding, di.binding_id),
            run_config={"runtime_id": rtid, "framework": "jest",
                        "fp_id": di.framework_project_id,
                        "native_collect": True,
                        "collect_roots": ["jest"]})
        d._handle_event(_event_for(ex))
        spec = json.loads((tmp_path / "run-specs" / f"{ex.id}.json")
                          .read_text())
        assert spec["executable"] == "/opt/tc/bin/node"
        assert spec["deps_argv"][0] == "/opt/tc/bin/npm"
        assert spec["path_prefix"] == "/opt/tc/bin"
        assert spec["args"][0] == "../.to_collect.js"
        assert spec["exec_subdir"] == "src/jest"
        assert spec["report_rel"] == "proj/src/jest/Reports"
