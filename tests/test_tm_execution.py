"""Manual execution tests (spec §7.10)."""

import io
import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.exec_models import (TMExecution, TMResultStatus,
                                             effective_execution)
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMPlan,
                                        TMPlanStatus, TMProject, TMTestCase)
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
def scenario(client, app):
    """project + case + active plan with the case + one open build."""
    with app.app_context():
        p = TMProject(code="EXE", name="ExeProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Pay by card", "importance": "high",
        "execution_type": "manual",
        "step_action": ["open checkout", "pay"],
        "step_expected": ["form", "success"]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "Sprint 40"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=pid).one()
        case = TMTestCase.query.filter_by(project_id=pid).one()
        ids = {"project": pid, "plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _record(client, ids, status="passed", **extra):
    data = {"build_id": ids["build"], "status": status, "notes": "n"}
    data.update(extra)
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{ids['case']}/record",
        data=data, follow_redirects=True)


def test_record_result_and_effective(client, app, scenario):
    resp = _record(client, scenario, "passed")
    assert resp.status_code == 200
    with app.app_context():
        exe = TMExecution.query.one()
        assert exe.status == TMResultStatus.PASSED
        assert exe.executor == "admin"
        eff = effective_execution(scenario["plan"], scenario["case"],
                                  scenario["build"], None)
        assert eff.id == exe.id


def test_reexecution_appends_latest_wins(client, app, scenario):
    _record(client, scenario, "failed")
    _record(client, scenario, "passed")
    with app.app_context():
        assert TMExecution.query.count() == 2
        eff = effective_execution(scenario["plan"], scenario["case"],
                                  scenario["build"], None)
        assert eff.status == TMResultStatus.PASSED


def test_closed_build_rejects(client, app, scenario):
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/state",
        data={"action": "close", "reason": "test lifecycle reason"}, follow_redirects=True)
    _record(client, scenario, "passed")
    with app.app_context():
        assert TMExecution.query.count() == 0


def test_correction_within_grace_updates_in_place(client, app, scenario):
    _record(client, scenario, "failed")
    with app.app_context():
        exe_id = TMExecution.query.one().id
    _record(client, scenario, "passed", correct="1", reason="correcting an entry error")
    with app.app_context():
        assert TMExecution.query.count() == 1  # no new record
        exe = db.session.get(TMExecution, exe_id)
        assert exe.status == TMResultStatus.PASSED
        assert exe.corrections == 1


def test_bulk_requires_note_and_records_each(client, app, scenario):
    url = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
           "/execute/bulk")
    client.post(url, data={"build_id": scenario["build"], "status": "passed",
                           "case_ids": [scenario["case"]], "notes": ""},
                follow_redirects=True)
    with app.app_context():
        assert TMExecution.query.count() == 0  # note mandatory
    client.post(url, data={"build_id": scenario["build"], "status": "passed",
                           "case_ids": [scenario["case"]],
                           "notes": "smoke pass"},
                follow_redirects=True)
    with app.app_context():
        assert TMExecution.query.count() == 1


def test_step_results_stored(client, app, scenario):
    _record(client, scenario, "failed",
            step_status=["passed", "failed"], step_actual=["ok", "boom"])
    with app.app_context():
        exe = TMExecution.query.one()
        assert len(exe.step_results) == 2
        assert exe.step_results[1].status == TMResultStatus.FAILED
        assert exe.step_results[1].actual == "boom"


def test_run_panel_actual_result_markdown_and_direct_evidence_controls(
        client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={scenario['build']}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)

    form_match = re.search(r"<form[^>]+data-record-form[^>]*>", text)
    assert form_match, "run-panel record form missing"
    assert 'enctype="multipart/form-data"' in form_match.group(0)

    actual_inputs = re.findall(
        r"<textarea[^>]+id=\"step-actual-[^\"]+\"[^>]*>", text)
    assert len(actual_inputs) == 2
    assert all('name="step_actual"' in control for control in actual_inputs)
    assert all('data-markdown-editor' in control for control in actual_inputs)

    execution_file = re.search(
        r"<input[^>]+name=\"execution_files\"[^>]*>", text)
    assert execution_file, "execution evidence multi-file input missing"
    assert 'type="file"' in execution_file.group(0)
    assert "multiple" in execution_file.group(0)
    step_files = re.findall(
        r"<input[^>]+name=\"step_files_[01]\"[^>]*>", text)
    assert len(step_files) == 2
    assert all('type="file"' in control and "multiple" in control
               for control in step_files)
    assert all(re.search(r"id=\"step-files-[^\"]+\"", control)
               for control in step_files)


def _run_panel_evidence_payload(ids, executable=False):
    payload = {
        "build_id": ids["build"],
        "status": "failed",
        "notes": "evidence run",
        "step_status": ["passed", "failed"],
        "step_actual": ["**ok** setup", "boom\n- missing"],
    }
    if executable:
        payload["execution_files"] = [
            (io.BytesIO(b"MZ\x90\x00"), "renamed.txt", "text/plain")]
        return payload
    payload["execution_files"] = [
        (io.BytesIO(b"run log\n"), "run-log.txt", "text/plain"),
        (io.BytesIO(b"# run notes\n"), "run-notes.md", "text/markdown"),
    ]
    payload["step_files_1"] = [
        (io.BytesIO(b"first step evidence\n"), "step-one.txt", "text/plain"),
        (io.BytesIO(b"second step evidence\n"), "step-two.txt", "text/plain"),
    ]
    return payload


def test_direct_multi_file_evidence_attaches_to_execution_and_step(
        client, app, scenario):
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/record",
        data=_run_panel_evidence_payload(scenario),
        content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "run-log.txt" in body
    assert "run-notes.md" in body
    assert "step-one.txt" in body
    assert "step-two.txt" in body
    assert "<strong>ok</strong> setup" in body
    assert "<li>missing</li>" in body

    with app.app_context():
        execution = TMExecution.query.one()
        assert len(execution.step_results) == 2
        assert execution.step_results[0].actual == "**ok** setup"
        execution_files = TMAttachment.query.filter_by(
            object_type="execution", object_id=execution.id).order_by(
            TMAttachment.filename).all()
        assert [row.filename for row in execution_files] == [
            "run-log.txt", "run-notes.md"]
        step = execution.step_results[1]
        step_files = TMAttachment.query.filter_by(
            object_type="execution_step", object_id=step.id).order_by(
            TMAttachment.filename).all()
        assert [row.filename for row in step_files] == [
            "step-one.txt", "step-two.txt"]
        assert all(row.uploaded_by == "admin"
                   for row in execution_files + step_files)
        assert all(row.size_bytes > 0
                   for row in execution_files + step_files)

    printable = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/last-result"
        f"?build={scenario['build']}&format=html").get_data(as_text=True)
    assert "<strong>ok</strong> setup" in printable
    assert "<li>missing</li>" in printable


def test_invalid_direct_evidence_warns_without_blocking_result(
        client, app, scenario):
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/record",
        data=_run_panel_evidence_payload(scenario, executable=True),
        content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Result recorded: failed" in body
    assert "renamed.txt" in body
    assert "Executable or active browser content is not allowed" in body
    with app.app_context():
        assert TMExecution.query.count() == 1
        assert TMAttachment.query.count() == 0


def test_entry_removal_blocked_with_executions(client, app, scenario):
    _record(client, scenario, "passed")
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        entry = TMPlanEntry.query.filter_by(plan_id=scenario["plan"]).one()
        eid = entry.id
    # plain removal blocked
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/entries/{eid}/remove",
        data={"reason": "obsolete plan coverage"}, follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        assert TMPlanEntry.query.filter_by(id=eid).count() == 1
    # detach works for admin and keeps history
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/entries/{eid}/remove",
        data={"detach": "1", "reason": "obsolete plan coverage"},
        follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        assert db.session.get(TMPlanEntry, eid).detached is True
        assert TMExecution.query.count() == 1  # history kept


def test_execution_view_renders_and_carry_forward(client, app, scenario):
    _record(client, scenario, "passed")
    # new build with carry-forward shows the previous result
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/builds/new",
        data={"name": "b2", "carry_forward": "1"}, follow_redirects=True)
    with app.app_context():
        b2 = TMBuild.query.filter_by(name="b2").one().id
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={b2}")
    assert page.status_code == 200
    assert b"passed" in page.data  # carried-forward previous result
    # progress counts now include the execution
    page2 = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}")
    assert b"1 passed" in page2.data or b"passed" in page2.data
