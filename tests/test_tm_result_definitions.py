"""Delta2 RES-01..06: one shared execution-result definition."""

from datetime import datetime, timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.exec_models import (TMExecution, TMResultStatus,
                                             effective_execution,
                                             result_counts_for_build)
from testorchestrator.tm.models import (TMBuild, TMPlan, TMPlanEntry,
                                        TMPlanStatus, TMProject,
                                        TMProjectMember, TMTestCase,
                                        TMTestCaseVersion, utcnow)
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


def _case(project, title):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


def _scenario(case_count=1):
    project = TMProject(code="RES", name="Result semantics", owner="admin",
                        created_by="admin")
    db.session.add(project)
    db.session.flush()
    plan = TMPlan(project_id=project.id, identifier="RES-PLAN-1",
                  name="Result plan", status=TMPlanStatus.ACTIVE,
                  owner="admin", created_by="admin")
    db.session.add(plan)
    db.session.flush()
    build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
    db.session.add(build)
    cases = []
    for index in range(case_count):
        case, version = _case(project, f"case {index + 1}")
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id, position=index)
        db.session.add(entry)
        cases.append({"case": case, "version": version, "entry": entry})
    db.session.commit()
    return {"project": project, "plan": plan, "build": build,
            "cases": cases}


def _execution(ids, case_index=0, status=TMResultStatus.PASSED,
               executed_at=None, recorded_at=None):
    item = ids["cases"][case_index]
    row = TMExecution(
        plan_id=ids["plan"].id, case_id=item["case"].id,
        build_id=ids["build"].id,
        case_version_id=item["version"].id,
        status=status, executor="admin",
        executed_at=executed_at or datetime(2026, 12, 1, 12),
        recorded_at=recorded_at or datetime(2026, 12, 1, 13),
        notes="prepared")
    db.session.add(row)
    db.session.flush()
    return row


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="res test", token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_sequence_ingestion_order_and_correction_place(app):
    """RES-01/04: source time is retained, but ordering is ingestion time
    plus sequence; correction changes neither position nor sequence."""
    with app.app_context():
        ids = _scenario()
        first = _execution(
            ids, status=TMResultStatus.PASSED,
            executed_at=datetime(2026, 12, 1, 11),
            recorded_at=datetime(2026, 12, 1, 12))
        second = _execution(
            ids, status=TMResultStatus.FAILED,
            executed_at=datetime(2026, 12, 1, 8),  # older source timestamp
            recorded_at=datetime(2026, 12, 1, 13))
        third = _execution(
            ids, status=TMResultStatus.BLOCKED,
            executed_at=datetime(2026, 12, 1, 9),
            recorded_at=datetime(2026, 12, 1, 13))
        db.session.commit()
        assert first.sequence < second.sequence < third.sequence
        assert len({first.sequence, second.sequence, third.sequence}) == 3
        effective = effective_execution(ids["plan"].id, ids["cases"][0]["case"].id,
                                        ids["build"].id, None)
        assert effective.id == third.id  # recorded time, then sequence
        sequence = third.sequence
        recorded_at = third.recorded_at
        executed_at = third.executed_at
        third.status = TMResultStatus.PASSED
        third.corrections += 1
        db.session.commit()
        effective = effective_execution(ids["plan"].id, ids["cases"][0]["case"].id,
                                        ids["build"].id, None)
        assert effective.id == third.id
        assert third.sequence == sequence
        assert third.recorded_at == recorded_at
        assert third.executed_at == executed_at


def test_admin_delete_recalculates_and_is_audited(client, app):
    """RES-05: only Admin may delete; dynamic figures immediately exclude
    the deleted row, revealing the previous immutable result."""
    with app.app_context():
        ids = _scenario()
        passed = _execution(ids, status=TMResultStatus.PASSED,
                            recorded_at=datetime(2026, 12, 1, 12))
        failed = _execution(ids, status=TMResultStatus.FAILED,
                            recorded_at=datetime(2026, 12, 1, 13))
        manager = User.query.filter_by(username="test_manager").one()
        db.session.add(TMProjectMember(
            project_id=ids["project"].id, user_id=manager.id,
            project_role="test_manager", added_by="admin"))
        db.session.commit()
        passed_id = passed.id
        failed_id = failed.id
        plan_id = ids["plan"].id
        build_id = ids["build"].id
        case_id = ids["cases"][0]["case"].id
        delete_url = (f"/tm/projects/{ids['project'].id}/plans/{ids['plan'].id}"
                      f"/executions/{failed_id}/delete")
    login(client, "test_manager")
    response = client.post(delete_url)
    assert response.status_code == 403
    login(client, "admin")
    response = client.post(delete_url)
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMExecution, failed_id) is not None
    response = client.post(delete_url, data={
        "reason": "duplicate result recorded during test"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMExecution, failed_id) is None
        assert db.session.get(TMExecution, passed_id) is not None
        effective = effective_execution(plan_id, case_id, build_id, None)
        assert effective.status == TMResultStatus.PASSED
        audit = AuditEvent.query.filter_by(
            event="tm.execution.deleted").order_by(AuditEvent.id.desc()).first()
        assert audit is not None
        assert "sequence" in audit.detail
        plan = db.session.get(TMPlan, plan_id)
        counts = result_counts_for_build(plan, build_id)
        assert counts["passed"] == 1
        assert counts["failed"] == 0


def test_res06_prepared_dataset_counts_align_across_surfaces(client, app):
    """RES-06 acceptance slice: one passed and one not-run unit produce the
    same current-in-build counts on plan, execution, dashboard, reports and API."""
    with app.app_context():
        ids = _scenario(case_count=2)
        _execution(ids, case_index=0, status=TMResultStatus.PASSED)
        db.session.commit()
        headers = _token()
        project_id = ids["project"].id
        plan_id = ids["plan"].id
        build_id = ids["build"].id
    login(client, "admin")
    plan_page = client.get(f"/tm/projects/{project_id}/plans/{plan_id}")
    assert plan_page.status_code == 200
    assert b"1 passed" in plan_page.data
    assert b"1 not run" in plan_page.data

    execution_page = client.get(
        f"/tm/projects/{project_id}/plans/{plan_id}/execute?build={build_id}")
    assert execution_page.status_code == 200
    assert b'data-overall-count="passed" data-count="1"' in execution_page.data
    assert b'data-overall-count="not-run" data-count="1"' in execution_page.data

    dashboard = client.get(f"/tm/projects/{project_id}")
    assert dashboard.status_code == 200
    assert b"1/2" in dashboard.data

    api = client.get(
        f"/tm/api/v1/projects/{project_id}/plans/{plan_id}/reports/plan_status",
        headers=headers)
    assert api.status_code == 200, api.get_json()
    counts = api.get_json()["data"]["counts"]
    assert counts["passed"] == 1
    assert counts["not run"] == 1
    assert api.get_json()["data"]["result_definition"]

    with app.app_context():
        from testorchestrator.tm.report_routes import (available_reports,
                                                       compute_report)
        project = db.session.get(TMProject, project_id)
        plan = db.session.get(TMPlan, plan_id)
        expected = result_counts_for_build(plan, build_id)
        assert expected["passed"] == 1
        assert expected["not run"] == 1
        assert expected["total"] == 2
        for kind in available_reports(project):
            data = compute_report(project, plan, kind, {}, user=None)
            assert data["result_definition"], kind
        plan_status = compute_report(project, plan, "plan_status", {}, user=None)
        query_metrics = compute_report(project, plan, "query_metrics", {}, user=None)
        metrics_build = compute_report(project, plan, "metrics_build", {}, user=None)
        charts = compute_report(project, plan, "charts", {}, user=None)
        assert plan_status["counts"] == {key: expected[key] for key in plan_status["counts"]}
        assert query_metrics["counts"]["passed"] == expected["passed"]
        assert query_metrics["counts"]["not run"] == expected["not run"]
        column = next(row for row in metrics_build["build_columns"]
                      if row["build"].id == build_id)
        assert column["counts"]["passed"] == expected["passed"]
        assert column["counts"]["not run"] == expected["not run"]
        overall = dict((row[0], row[1]) for row in charts["charts"][0]["table_rows"])
        assert overall["passed"] == expected["passed"]
        assert overall["not run"] == expected["not run"]

        def metric_totals(rows):
            totals = {"passed": 0, "not run": 0}
            for row in rows:
                totals["passed"] += row["counts"]["passed"]
                totals["not run"] += row["counts"]["not run"]
            return totals

        for kind in ("metrics_top_suite", "metrics_keyword"):
            data = compute_report(project, plan, kind, {}, user=None)
            assert metric_totals(data["metric_rows"]) == {
                "passed": expected["passed"], "not run": expected["not run"]}
        people = compute_report(project, plan, "metrics_people", {}, user=None)
        assert metric_totals(people["tester_rows"])["passed"] == expected["passed"]
        assert metric_totals(people["tester_rows"])["not run"] == expected["not run"]
        assert metric_totals(people["owner_rows"])["passed"] == expected["passed"]
        assert metric_totals(people["owner_rows"])["not run"] == expected["not run"]

        overview = compute_report(project, plan, "case_overview", {}, user=None)
        statuses = [row["status"] for row in overview["entries"]]
        assert statuses.count("passed") == expected["passed"]
        assert statuses.count("not run") == expected["not run"]
        not_run = compute_report(project, plan, "not_run", {}, user=None)
        assert len(not_run["entries"]) == expected["not run"]
        failed_blocked = compute_report(project, plan, "failed_blocked", {}, user=None)
        assert len(failed_blocked["entries"]) == expected["failed"]
        full = compute_report(project, plan, "full_test", {}, user=None)
        full_statuses = [unit["status"] for row in full["full_rows"]
                         for cell in row["cells"] for unit in cell["units"]]
        assert full_statuses.count("passed") == expected["passed"]
        assert full_statuses.count("not run") == expected["not run"]


def test_api_executions_expose_sequence_and_shared_order(client, app):
    """RES-01/03/04 API surface: responses expose sequence/recorded_at and
    the list uses the same recorded-time-then-sequence order as the UI."""
    with app.app_context():
        ids = _scenario()
        older = _execution(ids, status=TMResultStatus.PASSED,
                           recorded_at=datetime(2026, 12, 1, 12))
        newer = _execution(ids, status=TMResultStatus.FAILED,
                           executed_at=datetime(2026, 12, 1, 8),
                           recorded_at=datetime(2026, 12, 1, 13))
        db.session.commit()
        older_id = older.id
        newer_id = newer.id
        headers = _token()
        project_id = ids["project"].id
    response = client.get(f"/tm/api/v1/projects/{project_id}/executions",
                          headers=headers)
    assert response.status_code == 200
    items = response.get_json()["items"]
    assert [item["id"] for item in items] == [newer_id, older_id]
    assert items[0]["sequence"] > items[1]["sequence"]
    assert items[0]["recorded_at"]
    assert items[0]["executed_at"].startswith("2026-12-01T08:00:00")
