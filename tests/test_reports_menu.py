import json
from datetime import datetime, timedelta, timezone

from testorchestrator.execution import (CaseStatus, DiscoveredItem, Execution,
                                        ExecutionState, FrameworkProject, GitBinding, Outcome, Plan,
                                        Project, Release, ReleaseItem, Runner,
                                        RuntimeConnection, Schedule, Suite, TestResult)
from testorchestrator.extensions import db
from conftest import sqlite_only
from testorchestrator.models import (AuditEvent, ReportDefinition,
                                     ReportRun, ReportSchedule, ReportShareLink,
                                     SavedReportFilter, User)


def _mk_exec(project, outcome=Outcome.PASSED, created_by="tester"):
    e = Execution(project_id=project.id, outcome=outcome, created_by=created_by,
                  created_at=datetime.now(timezone.utc))
    db.session.add(e)
    db.session.commit()
    return e


def test_reports_menu_page_and_csv_are_project_scoped(app, client, login_as):
    with app.app_context():
        p1 = Project(name="Visible")
        p2 = Project(name="Hidden")
        db.session.add_all([p1, p2]); db.session.commit()
        p2id = p2.id
        e1 = _mk_exec(p1, Outcome.PASSED).id
        e2 = _mk_exec(p2, Outcome.FAILED).id
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([p1.id]); db.session.commit()
    login_as("po")
    resp = client.get("/reports")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert e1[:8] in body
    assert e2[:8] not in body
    assert "Hidden" not in body
    # Even an explicit client filter for the hidden project cannot widen scope.
    resp = client.get(f"/reports?project_id={p2id}&format=csv")
    assert resp.status_code == 200
    text = resp.data.decode()
    assert e1 not in text
    assert e2 not in text
    assert "execution_id,project_id" in text


def test_reports_menu_shows_admin_rows_and_audit_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="ReportsProject")
        db.session.add(p); db.session.commit()
        e = _mk_exec(p, Outcome.PASSED).id
    login_as("admin")
    resp = client.get("/reports")
    assert resp.status_code == 200
    assert e[:8] in resp.data.decode()
    resp = client.get("/reports?format=csv")
    assert resp.status_code == 200
    assert resp.headers["Content-Type"].startswith("text/csv")
    assert e in resp.data.decode()
    filtered = client.get("/reports?outcome=failed")
    assert e[:8] not in filtered.data.decode()
    filtered = client.get("/reports?outcome=passed")
    assert e[:8] in filtered.data.decode()


def test_reports_csv_neutralizes_spreadsheet_formulas(app, client, login_as):
    with app.app_context():
        p = Project(name="CsvSafety")
        db.session.add(p); db.session.commit()
        e = Execution(project_id=p.id, outcome=Outcome.PASSED,
                      created_at=datetime.now(timezone.utc),
                      created_by="=cmd", environment="+prod")
        db.session.add(e); db.session.commit()
    login_as("admin")
    resp = client.get("/reports?format=csv")
    text = resp.data.decode()
    assert "'=cmd" in text
    assert "'+prod" in text


def test_reports_trend_type_charts_table_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="TrendProject")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        e = Execution(project_id=p.id, outcome=Outcome.PASSED,
                      state=ExecutionState.COMPLETED, created_at=now,
                      started_at=now, finished_at=now, created_by="tester")
        db.session.add(e); db.session.flush()
        db.session.add_all([
            TestResult(execution_id=e.id, case_name="passing", status=CaseStatus.PASSED),
            TestResult(execution_id=e.id, case_name="failing", status=CaseStatus.FAILED),
        ])
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=trends")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Pass-rate and duration trends" in body
    assert "data-plotly-fig" in body
    assert "plotly.min.js" in body
    import html
    import re
    match = re.search(r'data-plotly-fig="([^"]+)"', body)
    assert match
    assert json.loads(html.unescape(match.group(1)))["data"]
    assert "50.0" in body  # one passed of two non-skipped cases
    csv_resp = client.get("/reports?report_type=trends&format=csv")
    text = csv_resp.data.decode()
    assert csv_resp.status_code == 200
    assert "day,logical_runs,passed_runs" in text
    assert ",1,1,0" in text
    assert "50.0" in text
    assert ",UTC," in text


def _terminal(project, outcome, when, attempt=1, retry_of="", role="",
              parent_id=None):
    e = Execution(project_id=project.id, outcome=outcome,
                  state=ExecutionState.COMPLETED, created_at=when,
                  started_at=when - timedelta(seconds=10), finished_at=when,
                  role=role, parent_id=parent_id)
    e.snapshot_json = json.dumps({"attempt": attempt, "retry_of": retry_of})
    db.session.add(e); db.session.flush()
    return e


def test_trend_report_counts_retry_chain_once_by_final_outcome(app):
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="RetryTrend")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=2))
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        db.session.add(TestResult(execution_id=head.id, case_name="case",
                                  status=CaseStatus.FAILED))
        db.session.add(TestResult(execution_id=retry.id, case_name="case",
                                  status=CaseStatus.PASSED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = trend_report(user, {"days": "30"})
        assert report["total"] == 1
        row = report["rows"][0]
        assert row["logical_runs"] == 1
        assert row["passed_runs"] == 1
        assert row["failed_runs"] == 0
        assert row["case_passed"] == 1
        assert row["case_failed"] == 0
        assert row["case_pass_rate"] == 100.0
        assert trend_report(user, {"days": "30", "outcome": "failed"})["total"] == 0
        assert trend_report(user, {"days": "30", "outcome": "passed"})["total"] == 1


def test_trend_report_resolves_retry_when_head_finished_before_window(app):
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="OldHeadTrend")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(days=40))
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        db.session.add(TestResult(execution_id=retry.id, case_name="case",
                                  status=CaseStatus.PASSED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = trend_report(user, {"days": "30"})
        assert report["total"] == 1
        assert report["rows"][0]["passed_runs"] == 1
        assert report["rows"][0]["case_pass_rate"] == 100.0


def test_trend_report_includes_partitioned_unit_results_once(app):
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="PartitionTrend")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        parent = _terminal(p, Outcome.PASSED, now, role="parent")
        u1 = _terminal(p, Outcome.PASSED, now, role="unit", parent_id=parent.id)
        u2 = _terminal(p, Outcome.PASSED, now, role="unit", parent_id=parent.id)
        db.session.add(TestResult(execution_id=u1.id, case_name="ok",
                                  status=CaseStatus.PASSED))
        db.session.add(TestResult(execution_id=u2.id, case_name="bad",
                                  status=CaseStatus.FAILED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = trend_report(user, {"days": "30"})
        assert report["total"] == 1       # units never become logical runs
        row = report["rows"][0]
        assert row["logical_runs"] == 1
        assert row["case_passed"] == 1
        assert row["case_failed"] == 1
        assert row["case_pass_rate"] == 50.0


def test_trend_report_project_scoping_is_enforced(app, client, login_as):
    import csv
    import io
    with app.app_context():
        visible = Project(name="TrendVisible")
        hidden = Project(name="TrendHidden")
        db.session.add_all([visible, hidden]); db.session.flush()
        now = datetime.now(timezone.utc)
        _terminal(visible, Outcome.PASSED, now)
        _terminal(hidden, Outcome.FAILED, now)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id])
        db.session.commit()
    login_as("po")
    resp = client.get("/reports?report_type=trends&format=csv")
    rows = list(csv.DictReader(io.StringIO(resp.data.decode())))
    assert len(rows) == 1
    assert rows[0]["logical_runs"] == "1"
    assert rows[0]["passed_runs"] == "1"
    assert rows[0]["failed_runs"] == "0"


def test_trend_report_buckets_days_in_viewer_timezone(app):
    from testorchestrator import usertz
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="ZoneTrend")
        db.session.add(p); db.session.flush()
        finish = (datetime.now(timezone.utc).replace(hour=0, minute=0,
                                                     second=0, microsecond=0)
                  - timedelta(minutes=30))
        _terminal(p, Outcome.PASSED, finish)
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        zone = usertz.coerce_zone("Europe/Budapest")
        report = trend_report(user, {"days": "30"}, tz=zone)
        assert report["timezone"] == "Europe/Budapest"
        assert report["rows"][0]["day"] == finish.astimezone(zone).date().isoformat()
        assert report["rows"][0]["day"] != finish.date().isoformat()


def test_logical_outcome_trend_serializes_execution_outcome_categories():
    from testorchestrator.charts import logical_outcome_trend
    fig = json.loads(logical_outcome_trend([
        {"day": "2026-01-01", "passed": 1, "failed": 2,
         "incomplete": 3, "none": 4}]))
    assert [t["name"] for t in fig["data"]] == [
        "passed", "failed", "incomplete", "no outcome"]
    assert fig["layout"]["yaxis"]["title"] == "Logical runs"


def test_execution_summary_period_window_excludes_old_rows(app):
    from testorchestrator.reporting.queries import execution_summary
    with app.app_context():
        p = Project(name="WindowSummary")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        db.session.add(Execution(project_id=p.id, created_at=now,
                                 outcome=Outcome.PASSED))
        db.session.add(Execution(project_id=p.id,
                                 created_at=now - timedelta(days=40),
                                 outcome=Outcome.PASSED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        assert execution_summary(user, {"days": "30"})["total"] == 1


def test_execution_summary_avg_duration_covers_all_matching_rows(app, monkeypatch):
    from testorchestrator.reporting import queries
    monkeypatch.setattr(queries, "MAX_REPORT_ROWS", 1)
    with app.app_context():
        p = Project(name="DurationSummary")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for minutes, seconds in ((3, 10), (2, 30)):
            finished = now - timedelta(minutes=minutes)
            db.session.add(Execution(
                project_id=p.id, outcome=Outcome.PASSED,
                state=ExecutionState.COMPLETED,
                created_at=finished - timedelta(seconds=seconds + 5),
                started_at=finished - timedelta(seconds=seconds),
                finished_at=finished))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = queries.execution_summary(user, {"days": "30"})
        assert report["total"] == 2
        assert len(report["rows"]) == 1
        assert report["avg_duration_s"] == 20.0


def _case_result(execution, status, name="case", classname="pkg.Class"):
    db.session.add(TestResult(execution_id=execution.id, case_name=name,
                              case_ref=name, classname=classname,
                              status=status))


def test_failure_report_ranks_top_failing_and_flaky_cases(app):
    from testorchestrator.reporting.queries import failure_report
    with app.app_context():
        p = Project(name="FailureReport")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for i, status in enumerate((CaseStatus.PASSED, CaseStatus.FAILED,
                                    CaseStatus.PASSED)):
            ex = _terminal(p, Outcome.FAILED, now - timedelta(minutes=10 - i))
            _case_result(ex, status, name="flaky", classname="pkg.Flaky")
        for i in range(3):
            ex = _terminal(p, Outcome.FAILED, now - timedelta(minutes=30 - i))
            _case_result(ex, CaseStatus.FAILED, name="always", classname="pkg.Stable")
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = failure_report(user, {"days": "30"})
        assert report["total"] == 6
        assert [r["case_name"] for r in report["top_failing"]] == ["always", "flaky"]
        always, flaky = report["top_failing"]
        assert always["failure_count"] == 3
        assert always["failure_rate"] == 100.0
        assert always["flaky_candidate"] is False
        assert flaky["failure_count"] == 1
        assert flaky["passed"] == 2
        assert flaky["executed_runs"] == 3
        assert flaky["instability_score"] == 66.7
        assert flaky["flaky_candidate"] is True
        assert [r["case_name"] for r in report["flaky"]] == ["flaky"]


def test_failure_report_retry_chain_counts_only_final_attempt(app):
    from testorchestrator.reporting.queries import failure_report
    with app.app_context():
        p = Project(name="FailureRetry")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=2))
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        _case_result(head, CaseStatus.FAILED, name="retried")
        _case_result(retry, CaseStatus.PASSED, name="retried")
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = failure_report(user, {"days": "30"})
        assert report["total"] == 1
        assert report["top_failing"] == []
        assert report["total_cases"] == 1


def test_failure_report_project_scoping_and_csv_escaping(app):
    import csv
    import io
    from testorchestrator.reporting.queries import failure_csv, failure_report
    with app.app_context():
        visible = Project(name="FailureVisible")
        hidden = Project(name="FailureHidden")
        db.session.add_all([visible, hidden]); db.session.flush()
        now = datetime.now(timezone.utc)
        ex = _terminal(visible, Outcome.FAILED, now)
        _case_result(ex, CaseStatus.FAILED, name="=visible_case")
        ex = _terminal(hidden, Outcome.FAILED, now)
        _case_result(ex, CaseStatus.FAILED, name="hidden_case")
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id])
        db.session.commit()
        report = failure_report(po, {"days": "30"})
        assert report["total"] == 1
        assert [r["case_name"] for r in report["top_failing"]] == ["=visible_case"]
        text = failure_csv(report)
        rows = list(csv.DictReader(io.StringIO(text)))
        assert rows[0]["case_name"] == "'=visible_case"
        assert "hidden_case" not in text
        assert rows[0]["report_type"] == "failures"
        assert rows[0]["truncated"] == "false"


def test_failure_analysis_classifies_error_kinds_and_test_failures(app):
    from testorchestrator.reporting.queries import failure_analysis_report
    with app.app_context():
        p = Project(name="FailureAnalysis")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        passed = _terminal(p, Outcome.PASSED, now)
        _case_result(passed, CaseStatus.PASSED, name="ok")
        test_fail = _terminal(p, Outcome.FAILED, now)
        _case_result(test_fail, CaseStatus.FAILED, name="bad")
        config = _terminal(p, Outcome.INCOMPLETE, now)
        config.error_kind = "config"
        license_ex = _terminal(p, Outcome.INCOMPLETE, now)
        license_ex.error_kind = "license"
        unknown = _terminal(p, Outcome.NONE, now)
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = failure_analysis_report(user, {"days": "30"})
        rows = {r["kind"]: r for r in report["rows"]}
        assert report["total"] == 5
        assert report["analyzed_failures"] == 4
        assert rows["test failure"]["logical_runs"] == 1
        assert rows["config"]["logical_runs"] == 1
        assert rows["license"]["logical_runs"] == 1
        assert rows["uncategorized"]["logical_runs"] == 1
        assert "passed" not in rows
        assert rows["test failure"]["share_pct"] == 25.0
        assert rows["test failure"]["example_execution_id"] == test_fail.id


def test_failure_analysis_csv_and_project_scoping(app):
    import csv
    import io
    from testorchestrator.reporting.queries import (failure_analysis_csv,
                                                    failure_analysis_report)
    with app.app_context():
        visible = Project(name="AnalysisVisible")
        hidden = Project(name="AnalysisHidden")
        db.session.add_all([visible, hidden]); db.session.flush()
        now = datetime.now(timezone.utc)
        ex = _terminal(visible, Outcome.INCOMPLETE, now)
        ex.error_kind = "config"
        ex = _terminal(hidden, Outcome.INCOMPLETE, now)
        ex.error_kind = "license"
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id])
        db.session.commit()
        report = failure_analysis_report(po, {"days": "30"})
        assert [r["kind"] for r in report["rows"]] == ["config"]
        rows = list(csv.DictReader(io.StringIO(failure_analysis_csv(report))))
        assert rows[0]["kind"] == "config"
        assert rows[0]["logical_runs"] == "1"
        assert rows[0]["report_type"] == "failure-analysis"
        assert "license" not in failure_analysis_csv(report)


def test_reports_failure_analysis_page_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="AnalysisUi")
        db.session.add(p); db.session.flush()
        ex = _terminal(p, Outcome.INCOMPLETE, datetime.now(timezone.utc))
        ex.error_kind = "license"
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=failure-analysis")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Failure analysis by error kind" in body
    assert "license" in body
    assert "data-plotly-fig" in body
    csv_resp = client.get("/reports?report_type=failure-analysis&format=csv")
    assert csv_resp.status_code == 200
    assert "kind,logical_runs,share_pct" in csv_resp.data.decode()
    assert "license" in csv_resp.data.decode()


def test_failure_report_case_cap_is_disclosed(app, monkeypatch):
    from testorchestrator.reporting import queries
    monkeypatch.setattr(queries, "MAX_CASE_ROWS", 1)
    with app.app_context():
        p = Project(name="FailureCap")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for i in range(2):
            ex = _terminal(p, Outcome.FAILED, now - timedelta(minutes=i))
            _case_result(ex, CaseStatus.FAILED, name=f"capped-{i}")
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = queries.failure_report(user, {"days": "30"})
        assert report["failing_cases"] == 2
        assert len(report["top_failing"]) == 1
        assert report["cases_truncated"] is True
        assert report["truncated"] is False  # case cap is separate from run cap
        assert "total_cases" in report


def test_reports_failure_type_page_chart_tables_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="FailureUi")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for i, status in enumerate((CaseStatus.PASSED, CaseStatus.FAILED,
                                    CaseStatus.PASSED)):
            ex = _terminal(p, Outcome.FAILED, now - timedelta(minutes=5 - i))
            _case_result(ex, status, name="flaky-ui", classname="pkg.Ui")
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=failures")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Top failing and flaky tests" in body
    assert "Flaky heuristic" in body
    assert "pkg.Ui.flaky-ui" in body
    assert "66.7%" in body
    assert "data-plotly-fig" in body
    csv_resp = client.get("/reports?report_type=failures&format=csv")
    text = csv_resp.data.decode()
    assert csv_resp.status_code == 200
    assert "project,suite,case,case_ref" in text
    assert "flaky-ui" in text
    assert "instability_score" in text


def test_failure_report_does_not_nplus1_cases(app):
    from sqlalchemy import event
    from testorchestrator.reporting.queries import failure_report
    with app.app_context():
        p = Project(name="FailureNplusOne")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for i in range(5):
            ex = _terminal(p, Outcome.FAILED, now - timedelta(minutes=i))
            _case_result(ex, CaseStatus.FAILED, name=f"case-{i}")
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        queries = []
        engine = db.session.get_bind()
        def count(*a, **k): queries.append(1)
        event.listen(engine, "before_cursor_execute", count)
        try:
            report = failure_report(user, {"days": "30"})
        finally:
            event.remove(engine, "before_cursor_execute", count)
        assert report["total"] == 5
        assert len(queries) <= 5, queries


def test_trend_report_truncation_is_disclosed_in_preview_data_and_csv(app, monkeypatch):
    import csv
    import io
    from testorchestrator.reporting import queries
    monkeypatch.setattr(queries, "MAX_REPORT_ROWS", 1)
    with app.app_context():
        p = Project(name="TruncatedTrend")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for i in range(3):
            _terminal(p, Outcome.PASSED, now - timedelta(minutes=i))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = queries.trend_report(user, {"days": "30"})
        assert report["total"] == 3
        assert report["truncated"] is True
        rows = list(csv.DictReader(io.StringIO(queries.trend_csv(report))))
        assert rows[0]["total_logical_runs"] == "3"
        assert rows[0]["truncated"] == "true"
        assert rows[0]["max_rows"] == "1"


def test_trend_report_does_not_nplus1_results(app):
    from sqlalchemy import event
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="NplusOne")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        for i in range(4):
            e = Execution(project_id=p.id, outcome=Outcome.PASSED,
                          state=ExecutionState.COMPLETED, created_at=now,
                          started_at=now, finished_at=now)
            db.session.add(e); db.session.flush()
            db.session.add(TestResult(execution_id=e.id, case_name=f"c{i}",
                                      status=CaseStatus.PASSED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        # First call pays the one-time rollup catch-up; the steady-state
        # read path is what must never go one-query-per-run.
        trend_report(user, {"days": "30"})
        db.session.expire_all()
        queries = []
        engine = db.session.get_bind()
        def count(*a, **k): queries.append(1)
        event.listen(engine, "before_cursor_execute", count)
        try:
            report = trend_report(user, {"days": "30"})
        finally:
            event.remove(engine, "before_cursor_execute", count)
        assert report["total"] == 4
        # project scope + rollup freshness probe + rollup rows +
        # watermark bookkeeping; never one per run
        assert len(queries) <= 8, queries


def test_reports_invalid_days_falls_back_instead_of_500(app, client, login_as):
    login_as("admin")
    assert client.get("/reports?days=not-a-number").status_code == 200
    assert client.get("/reports?report_type=trends&days=not-a-number").status_code == 200


def test_schedule_reliability_counts_logical_runs_audit_events_and_zero_runs(app):
    from testorchestrator.reporting.queries import (schedule_reliability_csv,
                                                    schedule_reliability_report)
    with app.app_context():
        p = Project(name="ReliabilityProject")
        db.session.add(p); db.session.flush()
        sched = Schedule(project_id=p.id, name="nightly", target_type="suite",
                         kind="interval", interval_minutes=60)
        silent = Schedule(project_id=p.id, name="silent", target_type="suite",
                          kind="once")
        db.session.add_all([sched, silent]); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=2))
        head.schedule_id = sched.id
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        retry.schedule_id = sched.id
        db.session.add_all([
            AuditEvent(occurred_at=now, username="system",
                       event="schedule.misfire_skipped",
                       detail=f"{sched.id}: overdue 100s"),
            AuditEvent(occurred_at=now, username="system",
                       event="schedule.overlap_skipped",
                       detail=f"{sched.id}: 1 active"),
            AuditEvent(occurred_at=now, username="system",
                       event="schedule.fire_failed",
                       detail=f"{sched.id}: DispatchError: missing"),
        ])
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = schedule_reliability_report(user, {"days": "30"})
        assert report["total_schedules"] == 2
        row = next(r for r in report["rows"] if r["name"] == "nightly")
        # retry chain contributes one logical run and passes under final outcome
        assert row["runs"] == 1
        assert row["passed"] == 1
        assert row["failed"] == 0
        assert row["success_rate"] == 100.0
        assert row["misfire_skips"] == 1
        assert row["overlap_skips"] == 1
        assert row["fire_failures"] == 1
        assert row["latest_outcome"] == "passed"
        zero = next(r for r in report["rows"] if r["name"] == "silent")
        assert zero["runs"] == 0
        assert zero["success_rate"] is None
        text = schedule_reliability_csv(report)
        assert "schedule_id,schedule,project" in text
        assert "nightly" in text
        assert "silent" in text
        assert "total_logical_runs" in text


def test_schedule_reliability_is_project_scoped(app):
    from testorchestrator.reporting.queries import schedule_reliability_report
    with app.app_context():
        visible = Project(name="ReliabilityVisible")
        hidden = Project(name="ReliabilityHidden")
        db.session.add_all([visible, hidden]); db.session.flush()
        db.session.add_all([
            Schedule(project_id=visible.id, name="visible-sched",
                     target_type="suite", kind="interval"),
            Schedule(project_id=hidden.id, name="hidden-sched",
                     target_type="suite", kind="interval"),
        ])
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id])
        db.session.commit()
        report = schedule_reliability_report(po, {"days": "30"})
        names = [r["name"] for r in report["rows"]]
        assert names == ["visible-sched"]
        scoped = schedule_reliability_report(
            po, {"days": "30", "project_id": hidden.id})
        assert scoped["rows"] == []


def test_reports_schedule_reliability_page_chart_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="ReliabilityUi")
        db.session.add(p); db.session.flush()
        sched = Schedule(project_id=p.id, name="ui-nightly", target_type="suite",
                         kind="interval")
        db.session.add(sched); db.session.flush()
        now = datetime.now(timezone.utc)
        ex = _terminal(p, Outcome.FAILED, now)
        ex.schedule_id = sched.id
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=schedule-reliability")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Schedule reliability" in body
    assert "ui-nightly" in body
    assert "data-plotly-fig" in body
    assert "0.0%" in body
    csv_resp = client.get("/reports?report_type=schedule-reliability&format=csv")
    assert csv_resp.status_code == 200
    text = csv_resp.data.decode()
    assert "schedule_id,schedule,project" in text
    assert "ui-nightly" in text


def test_utilization_report_is_attempt_level_and_capacity_aware(app):
    from testorchestrator.reporting.queries import (utilization_csv,
                                                    utilization_report)
    with app.app_context():
        p = Project(name="UtilizationProject")
        db.session.add(p); db.session.flush()
        runner = Runner(name="util-runner", max_slots=4, license_slots=2,
                        target_type="local")
        db.session.add(runner); db.session.flush()
        runtime = RuntimeConnection(name="util-runtime", runner_id=runner.id,
                                    executable_path="/bin/kre", concurrency=8)
        db.session.add(runtime); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=2))
        retry = _terminal(p, Outcome.PASSED, now - timedelta(hours=1),
                          attempt=2, retry_of=head.id)
        for ex in (head, retry):
            ex.runner_id = runner.id
            ex.runtime_id = runtime.id
            ex.started_at = ex.finished_at - timedelta(hours=1)
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = utilization_report(user, {"days": "1"})
        row = next(r for r in report["runner_rows"] if r["name"] == "util-runner")
        assert row["attempts"] == 2      # retries consume capacity twice
        assert row["busy_seconds"] == 7200.0
        assert row["capacity"] == 2      # min(max_slots=4, license_slots=2)
        assert row["utilization_pct"] == 4.17
        assert row["pass_rate"] == 50.0
        rt = next(r for r in report["runtime_rows"] if r["name"] == "util-runtime")
        assert rt["capacity"] == 2       # runtime concurrency capped by runner ceiling
        assert rt["attempts"] == 2
        assert report["total"] == 2
        assert "retries/units included" in report["counting"]
        text = utilization_csv(report)
        assert "resource_type,resource_id,name" in text
        assert "runner," in text
        assert "runtime," in text
        assert "util-runner" in text
        assert "util-runtime" in text


def test_utilization_report_scope_hides_hidden_only_unused_infrastructure(app):
    from testorchestrator.reporting.queries import utilization_report
    with app.app_context():
        visible = Project(name="UtilVisible")
        hidden = Project(name="UtilHidden")
        db.session.add_all([visible, hidden]); db.session.flush()
        db.session.add_all([
            Runner(name="wild-runner", allowed_projects="[]"),
            Runner(name="hidden-only-runner",
                   allowed_projects=json.dumps([hidden.id])),
        ])
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id])
        db.session.commit()
        report = utilization_report(po, {"days": "30"})
        names = [r["name"] for r in report["runner_rows"]]
        assert "wild-runner" in names
        assert "hidden-only-runner" not in names


def test_reports_utilization_page_chart_tables_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="UtilizationUi")
        db.session.add(p); db.session.flush()
        runner = Runner(name="ui-util-runner", max_slots=1)
        db.session.add(runner); db.session.flush()
        runtime = RuntimeConnection(name="ui-util-runtime", runner_id=runner.id,
                                    executable_path="/bin/kre")
        db.session.add(runtime); db.session.flush()
        now = datetime.now(timezone.utc)
        ex = _terminal(p, Outcome.PASSED, now)
        ex.runner_id = runner.id
        ex.runtime_id = runtime.id
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=utilization")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Runner/runtime utilization" in body
    assert "ui-util-runner" in body
    assert "ui-util-runtime" in body
    assert "data-plotly-fig" in body
    assert "terminal execution attempts" in body
    csv_resp = client.get("/reports?report_type=utilization&format=csv")
    assert csv_resp.status_code == 200
    text = csv_resp.data.decode()
    assert "resource_type,resource_id,name" in text
    assert "ui-util-runner" in text
    assert "ui-util-runtime" in text


def _merge_snapshot(ex, **values):
    snap = json.loads(ex.snapshot_json or "{}")
    snap.update(values)
    ex.snapshot_json = json.dumps(snap)


def test_target_results_groups_plan_suite_collection_and_omits_direct_tests(app):
    from testorchestrator.reporting.queries import (target_results_csv,
                                                    target_results_report)
    with app.app_context():
        p = Project(name="TargetProject")
        db.session.add(p); db.session.flush()
        plan = Plan(project_id=p.id, name="release-plan")
        suite = Suite(project_id=p.id, name="app-suite")
        db.session.add_all([plan, suite]); db.session.flush()
        now = datetime.now(timezone.utc)
        pe1 = _terminal(p, Outcome.PASSED, now - timedelta(minutes=4))
        _merge_snapshot(pe1, plan_id=plan.id, plan_run_id="prun1",
                        suite_id=suite.id, suite_name="app-suite")
        pe2 = _terminal(p, Outcome.FAILED, now - timedelta(minutes=3))
        _merge_snapshot(pe2, plan_id=plan.id, plan_run_id="prun1",
                        suite_id=suite.id, suite_name="app-suite")
        se = _terminal(p, Outcome.PASSED, now - timedelta(minutes=2))
        se.suite_id = suite.id
        ce = _terminal(p, Outcome.INCOMPLETE, now - timedelta(minutes=1))
        _merge_snapshot(ce, source_target={
            "binding_id": "bind1", "kind": "collection",
            "path": "collections/regression.ts", "name": "regression"})
        direct = _terminal(p, Outcome.FAILED, now)
        _merge_snapshot(direct, source_target={
            "binding_id": "bind1", "kind": "test", "path": "tests/a.py",
            "name": "a"})
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = target_results_report(user, {"days": "30"})
        by_type = {(r["target_type"], r["name"]): r for r in report["rows"]}
        plan_row = by_type[("plan", "release-plan")]
        assert plan_row["runs"] == 2
        assert plan_row["passed"] == 1
        assert plan_row["failed"] == 1
        assert plan_row["success_rate"] == 50.0
        suite_row = by_type[("suite", "app-suite")]
        # Direct suite run + plan-member rows remain distinct targets even
        # though plan members also belong to the app suite definition.
        assert suite_row["runs"] == 1
        assert suite_row["passed"] == 1
        coll = by_type[("collection", "regression")]
        assert coll["runs"] == 1
        assert coll["incomplete"] == 1
        assert coll["path"] == "collections/regression.ts"
        assert report["omitted_logical_runs"] == 1
        assert report["total"] == 4
        text = target_results_csv(report)
        assert "target_type,target,project" in text
        assert "release-plan" in text
        assert "regression" in text
        assert "omitted_logical_runs" in text


def test_target_results_retry_chain_counts_only_final_attempt(app):
    from testorchestrator.reporting.queries import target_results_report
    with app.app_context():
        p = Project(name="TargetRetry")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=1))
        _merge_snapshot(head, source_target={
            "binding_id": "b", "kind": "suite", "path": "suite.robot",
            "name": "repo-suite"})
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        _merge_snapshot(retry, source_target={
            "binding_id": "b", "kind": "suite", "path": "suite.robot",
            "name": "repo-suite"})
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = target_results_report(user, {"days": "30"})
        row = next(r for r in report["rows"] if r["name"] == "repo-suite")
        assert row["runs"] == 1
        assert row["passed"] == 1
        assert row["failed"] == 0
        assert row["success_rate"] == 100.0


def test_reports_target_results_page_chart_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="TargetUi")
        db.session.add(p); db.session.flush()
        ex = _terminal(p, Outcome.PASSED, datetime.now(timezone.utc))
        _merge_snapshot(ex, source_target={
            "binding_id": "b", "kind": "collection",
            "path": "collections/ui.ts", "name": "ui-collection"})
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=target-results")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Plan/suite/collection results" in body
    assert "ui-collection" in body
    assert "member-execution rollups" in body
    assert "data-plotly-fig" in body
    csv_resp = client.get("/reports?report_type=target-results&format=csv")
    assert csv_resp.status_code == 200
    text = csv_resp.data.decode()
    assert "target_type,target,project" in text
    assert "ui-collection" in text


def test_framework_comparison_attributes_counts_cases_and_excludes_collect(app):
    from testorchestrator.reporting.queries import (framework_comparison_csv,
                                                    framework_comparison_report)
    with app.app_context():
        p = Project(name="FrameworkProject")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=1))
        _merge_snapshot(head, source_target={
            "binding_id": "b", "kind": "suite", "path": "tests",
            "name": "pytest-suite", "framework": "pytest"})
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        _merge_snapshot(retry, source_target={
            "binding_id": "b", "kind": "suite", "path": "tests",
            "name": "pytest-suite", "framework": "pytest"})
        db.session.add(TestResult(execution_id=retry.id, case_name="ok",
                                  status=CaseStatus.PASSED))
        db.session.add(TestResult(execution_id=retry.id, case_name="bad",
                                  status=CaseStatus.FAILED))
        db.session.add(TestResult(execution_id=retry.id, case_name="skip",
                                  status=CaseStatus.SKIPPED))
        suite = Suite(project_id=p.id, name="katalon-suite")
        db.session.add(suite); db.session.flush()
        kre = _terminal(p, Outcome.FAILED, now)
        kre.suite_id = suite.id
        collect = _terminal(p, Outcome.PASSED, now)
        _merge_snapshot(collect, run_config={"native_collect": True})
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = framework_comparison_report(user, {"days": "30"})
        rows = {r["framework"]: r for r in report["rows"]}
        assert rows["pytest"]["runs"] == 1       # retry chain counts once
        assert rows["pytest"]["passed"] == 1
        assert rows["pytest"]["case_passed"] == 1
        assert rows["pytest"]["case_failed"] == 1
        assert rows["pytest"]["case_skipped"] == 1
        assert rows["pytest"]["case_pass_rate"] == 50.0
        assert rows["katalon"]["runs"] == 1
        assert rows["katalon"]["failed"] == 1
        assert report["excluded_collection_ops"] == 1
        assert report["total"] == 2
        text = framework_comparison_csv(report)
        assert "framework,logical_runs,passed" in text
        assert "pytest" in text
        assert "katalon" in text


def test_framework_comparison_partitioned_unit_results_count_once(app):
    from testorchestrator.reporting.queries import framework_comparison_report
    with app.app_context():
        p = Project(name="FrameworkPartition")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        parent = _terminal(p, Outcome.PASSED, now, role="parent")
        _merge_snapshot(parent, source_target={
            "binding_id": "b", "kind": "suite", "path": "robot",
            "name": "robot-suite", "framework": "robot"})
        unit = _terminal(p, Outcome.PASSED, now, role="unit",
                         parent_id=parent.id)
        db.session.add(TestResult(execution_id=unit.id, case_name="case",
                                  status=CaseStatus.PASSED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = framework_comparison_report(user, {"days": "30"})
        row = next(r for r in report["rows"] if r["framework"] == "robot")
        assert row["runs"] == 1
        assert row["case_passed"] == 1
        assert row["case_pass_rate"] == 100.0


def test_reports_framework_comparison_page_chart_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="FrameworkUi")
        db.session.add(p); db.session.flush()
        ex = _terminal(p, Outcome.PASSED, datetime.now(timezone.utc))
        _merge_snapshot(ex, source_target={
            "binding_id": "b", "kind": "suite", "path": "tests",
            "name": "pytest-suite", "framework": "pytest"})
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=framework-comparison")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Framework comparison" in body
    assert "pytest" in body
    assert "data-plotly-fig" in body
    csv_resp = client.get("/reports?report_type=framework-comparison&format=csv")
    assert csv_resp.status_code == 200
    text = csv_resp.data.decode()
    assert "framework,logical_runs,passed" in text
    assert "pytest" in text


def test_audit_compliance_aggregates_window_and_neutralizes_csv(app, client, login_as):
    from testorchestrator.reporting.queries import (audit_compliance_csv,
                                                    audit_compliance_report)
    with app.app_context():
        now = datetime.now(timezone.utc)
        db.session.add_all([
            AuditEvent(occurred_at=now - timedelta(minutes=3), username="admin",
                       event="report.export", detail="trends-csv"),
            AuditEvent(occurred_at=now - timedelta(minutes=2), username="=admin",
                       event="report.export", detail="+details"),
            AuditEvent(occurred_at=now - timedelta(minutes=1), username="po",
                       event="execution.retry_queued", detail="exec1"),
        ])
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = audit_compliance_report(user, {"days": "1"})
        agg = {r["event"]: r for r in report["aggregates"]}
        assert agg["report.export"]["count"] == 2
        assert agg["report.export"]["user_count"] == 2
        assert agg["execution.retry_queued"]["count"] == 1
        assert report["total"] >= 3
        assert report["export_count"] >= 2
        text = audit_compliance_csv(report)
        assert "audit_id,occurred_at_utc,username" in text
        assert "'=admin" in text
        assert "'+details" in text
    login_as("admin")
    resp = client.get("/reports?report_type=audit-compliance")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Admin audit and compliance" in body
    assert "execution.retry_queued" in body
    assert "data-plotly-fig" in body
    csv_resp = client.get("/reports?report_type=audit-compliance&format=csv")
    assert csv_resp.status_code == 200
    assert "audit_id,occurred_at_utc,username" in csv_resp.data.decode()


def test_audit_compliance_is_admin_only(app, client, login_as):
    login_as("po")
    assert client.get("/reports?report_type=audit-compliance").status_code == 403
    assert client.get("/reports?report_type=audit-compliance&format=csv").status_code == 403
    body = client.get("/reports").data.decode()
    assert 'value="audit-compliance"' not in body
    login_as("admin")
    body = client.get("/reports").data.decode()
    assert 'value="audit-compliance"' in body


def _release_item_fixture(project, binding, path="suites/regression.ts",
                          kind="suite", link=True):
    item = DiscoveredItem(binding_id=binding.id, project_id=project.id,
                          sha=binding.last_synced_sha, kind=kind, path=path,
                          name=path.rsplit("/", 1)[-1])
    db.session.add(item); db.session.flush()
    rel = Release(project_id=project.id, name="release-1")
    db.session.add(rel); db.session.flush()
    ri = ReleaseItem(release_id=rel.id, kind=kind, path=path,
                     source_item_id=item.id if link else None)
    db.session.add(ri); db.session.flush()
    return item, rel, ri


def test_traceability_matches_exact_source_target_and_retry_final_once(app):
    from testorchestrator.reporting.queries import (traceability_csv,
                                                    traceability_report)
    with app.app_context():
        p = Project(name="TraceProject")
        db.session.add(p); db.session.flush()
        binding = GitBinding(project_id=p.id, name="repo", url="/tmp/x",
                             ref="main", last_synced_sha="sha1")
        db.session.add(binding); db.session.flush()
        item, rel, ri = _release_item_fixture(p, binding)
        now = datetime.now(timezone.utc)
        head = _terminal(p, Outcome.FAILED, now - timedelta(hours=1))
        _merge_snapshot(head, source_target={
            "binding_id": binding.id, "kind": "suite",
            "path": "suites/regression.ts", "name": "regression"})
        retry = _terminal(p, Outcome.PASSED, now, attempt=2, retry_of=head.id)
        _merge_snapshot(retry, source_target={
            "binding_id": binding.id, "kind": "suite",
            "path": "suites/regression.ts", "name": "regression"})
        db.session.add(TestResult(execution_id=retry.id, case_name="case",
                                  status=CaseStatus.PASSED))
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = traceability_report(user, {"days": "30"})
        row = report["rows"][0]
        assert row["release"] == "release-1"
        assert row["link_state"] == "linked"
        assert row["runs"] == 1       # retry chain resolves to final attempt
        assert row["passed"] == 1
        assert row["failed"] == 0
        assert row["coverage"] == "passing"
        assert row["case_pass_rate"] == 100.0
        assert report["evidence_runs"] == 1
        assert report["status_counts"]["passing"] == 1
        text = traceability_csv(report)
        assert "release,release_status,project" in text
        assert "release-1" in text
        assert "suites/regression.ts" in text


def test_traceability_never_conflates_ambiguous_same_path_bindings(app):
    from testorchestrator.reporting.queries import traceability_report
    with app.app_context():
        p = Project(name="TraceAmbiguous")
        db.session.add(p); db.session.flush()
        b1 = GitBinding(project_id=p.id, name="repo1", url="/tmp/x",
                        ref="main", last_synced_sha="sha1")
        b2 = GitBinding(project_id=p.id, name="repo2", url="/tmp/y",
                        ref="main", last_synced_sha="sha2")
        db.session.add_all([b1, b2]); db.session.flush()
        for binding in (b1, b2):
            db.session.add(DiscoveredItem(
                binding_id=binding.id, project_id=p.id,
                sha=binding.last_synced_sha, kind="suite",
                path="suites/common.ts", name="common"))
        rel = Release(project_id=p.id, name="ambiguous-release")
        db.session.add(rel); db.session.flush()
        db.session.add(ReleaseItem(release_id=rel.id, kind="suite",
                                   path="suites/common.ts",
                                   source_item_id=None))
        ex = _terminal(p, Outcome.PASSED, datetime.now(timezone.utc))
        _merge_snapshot(ex, source_target={
            "binding_id": b1.id, "kind": "suite",
            "path": "suites/common.ts", "name": "common"})
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = traceability_report(user, {"days": "30"})
        row = report["rows"][0]
        assert row["link_state"] == "ambiguous"
        assert row["runs"] == 0
        assert row["coverage"] == "no evidence"


def test_reports_traceability_page_chart_and_csv(app, client, login_as):
    with app.app_context():
        p = Project(name="TraceUi")
        db.session.add(p); db.session.flush()
        binding = GitBinding(project_id=p.id, name="repo", url="/tmp/x",
                             ref="main", last_synced_sha="sha1")
        db.session.add(binding); db.session.flush()
        item, rel, ri = _release_item_fixture(p, binding)
        db.session.commit()
    login_as("admin")
    resp = client.get("/reports?report_type=traceability")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Release traceability" in body
    assert "release-1" in body
    assert "no requirement/issue-link model" in body
    assert "data-plotly-fig" in body
    csv_resp = client.get("/reports?report_type=traceability&format=csv")
    assert csv_resp.status_code == 200
    text = csv_resp.data.decode()
    assert "release,release_status,project" in text
    assert "release-1" in text


def test_saved_report_filters_save_apply_delete_and_owner_scope(app, client, login_as):
    login_as("admin")
    payload = json.dumps({"environment": "prod", "outcome": "failed",
                          "report_type": "trends", "evil": "x"})
    resp = client.post("/reports/filters/save", data={
        "filter_name": "failed prod", "filters_json": payload})
    assert resp.status_code == 302
    with app.app_context():
        saved = SavedReportFilter.query.filter_by(name="failed prod").one()
        assert saved.username == "admin"
        assert saved.filters() == {"environment": "prod", "outcome": "failed"}
        fid = saved.id
    resp = client.get(f"/reports/filters/{fid}/apply")
    assert resp.status_code == 302
    assert "environment=prod" in resp.headers["Location"]
    assert "outcome=failed" in resp.headers["Location"]
    assert "report_type" not in resp.headers["Location"]
    assert "evil" not in resp.headers["Location"]
    login_as("po")
    assert client.get(f"/reports/filters/{fid}/apply").status_code == 404
    assert client.post(f"/reports/filters/{fid}/delete").status_code == 404
    login_as("admin")
    assert client.post(f"/reports/filters/{fid}/delete").status_code == 302
    with app.app_context():
        assert SavedReportFilter.query.count() == 0


def test_saved_report_filters_render_on_reports_page(app, client, login_as):
    with app.app_context():
        db.session.add(SavedReportFilter(
            username="admin", name="mine",
            filters_json='{"outcome":"passed"}'))
        db.session.commit()
    login_as("admin")
    body = client.get("/reports").data.decode()
    assert "Saved reports" in body
    # Legacy rows are backup data only; migrated copies appear as report
    # definitions rather than a separate filter-set management surface.
    assert "mine" not in body
    assert "My reports" in body


def test_reports_exposes_scoped_suite_runner_schedule_filters(app, client, login_as):
    with app.app_context():
        visible = Project(name="FilterVisible")
        hidden = Project(name="FilterHidden")
        db.session.add_all([visible, hidden]); db.session.flush()
        db.session.add_all([
            Suite(project_id=visible.id, name="visible-suite-filter"),
            Suite(project_id=hidden.id, name="hidden-suite-filter"),
            Schedule(project_id=visible.id, name="visible-sched-filter",
                     target_type="suite", kind="interval"),
            Schedule(project_id=hidden.id, name="hidden-sched-filter",
                     target_type="suite", kind="interval"),
            Runner(name="wild-filter-runner", allowed_projects="[]"),
            Runner(name="hidden-filter-runner",
                   allowed_projects=json.dumps([hidden.id])),
        ])
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id])
        db.session.commit()
    login_as("po")
    body = client.get("/reports").data.decode()
    assert 'name="suite_id"' in body
    assert 'name="runner_id"' in body
    assert 'name="schedule_id"' in body
    assert "visible-suite-filter" in body
    assert "visible-sched-filter" in body
    assert "wild-filter-runner" in body
    assert "hidden-suite-filter" not in body
    assert "hidden-sched-filter" not in body
    assert "hidden-filter-runner" not in body


def test_reports_suite_runner_schedule_filters_compose(app, client, login_as):
    with app.app_context():
        p = Project(name="ComposeFilters")
        db.session.add(p); db.session.flush()
        suite = Suite(project_id=p.id, name="compose-suite")
        runner = Runner(name="compose-runner")
        db.session.add_all([suite, runner]); db.session.flush()
        sched = Schedule(project_id=p.id, name="compose-sched",
                         target_type="suite", kind="interval")
        db.session.add(sched); db.session.flush()
        now = datetime.now(timezone.utc)
        match = _terminal(p, Outcome.PASSED, now)
        match.suite_id = suite.id
        match.runner_id = runner.id
        match.schedule_id = sched.id
        other = _terminal(p, Outcome.PASSED, now)
        db.session.commit()
        mid, oid = match.id, other.id
        sid, rid, scid = suite.id, runner.id, sched.id
    login_as("admin")
    resp = client.get(f"/reports?suite_id={sid}&runner_id={rid}"
                      f"&schedule_id={scid}")
    body = resp.data.decode()
    assert mid[:8] in body
    assert oid[:8] not in body


def test_reports_user_release_and_commit_filters_compose(app, client, login_as):
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="MetaFilters")
        db.session.add(p); db.session.flush()
        rel = Release(project_id=p.id, name="meta-release")
        db.session.add(rel); db.session.flush()
        now = datetime.now(timezone.utc)
        match = _terminal(p, Outcome.PASSED, now)
        match.created_by = "tester"
        match.release_id = rel.id
        match.source_sha = "abc123"
        other = _terminal(p, Outcome.PASSED, now)
        other.created_by = "admin"
        other.source_sha = "def456"
        db.session.commit()
        mid, oid, rid = match.id, other.id, rel.id
        user = User.query.filter_by(username="admin").one()
        logical = trend_report(user, {"days": "30", "user": "tester",
                                      "release_id": rid,
                                      "source_sha": "abc123"})
        assert logical["total"] == 1
        assert trend_report(user, {"days": "30", "user": "admin",
                                   "release_id": rid})["total"] == 0
    login_as("admin")
    resp = client.get(f"/reports?user=tester&release_id={rid}&source_sha=abc123")
    body = resp.data.decode()
    assert mid[:8] in body
    assert oid[:8] not in body
    assert 'name="release_id"' in body
    assert 'name="user"' in body
    assert 'name="source_sha"' in body


def test_reports_custom_range_uses_viewer_local_days(app):
    from zoneinfo import ZoneInfo
    from testorchestrator.reporting.queries import (execution_summary,
                                                    trend_report)
    with app.app_context():
        p = Project(name="CustomRange")
        db.session.add(p); db.session.flush()
        # 2026-01-02 02:00 UTC is still 2026-01-01 in New York.
        when = datetime(2026, 1, 2, 2, 0, tzinfo=timezone.utc)
        e = Execution(project_id=p.id, outcome=Outcome.PASSED,
                      state=ExecutionState.COMPLETED, created_at=when,
                      started_at=when - timedelta(seconds=5),
                      finished_at=when, created_by="tester")
        db.session.add(e); db.session.commit()
        user = User.query.filter_by(username="admin").one()
        filters = {"days": "30", "from_date": "2026-01-02",
                   "to_date": "2026-01-02"}
        assert execution_summary(user, filters, tz=ZoneInfo("UTC"))["total"] == 1
        assert trend_report(user, filters, tz=ZoneInfo("UTC"))["total"] == 1
        ny = ZoneInfo("America/New_York")
        assert execution_summary(user, filters, tz=ny)["total"] == 0
        assert trend_report(user, filters, tz=ny)["total"] == 0
        filters["from_date"] = "2026-01-01"
        filters["to_date"] = "2026-01-01"
        assert execution_summary(user, filters, tz=ny)["total"] == 1
        assert trend_report(user, filters, tz=ny)["total"] == 1


def test_reports_custom_range_inputs_render_and_save(app, client, login_as):
    login_as("admin")
    resp = client.get("/reports?from_date=2026-01-01&to_date=2026-01-02")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert 'name="from_date"' in body
    assert 'name="to_date"' in body
    assert 'value="2026-01-01"' in body
    assert 'value="2026-01-02"' in body
    with app.app_context():
        saved = SavedReportFilter(username="admin", name="range",
                                  filters_json=json.dumps({
                                      "from_date": "2026-01-01",
                                      "to_date": "2026-01-02"}))
        db.session.add(saved); db.session.commit()
        sid = saved.id
    applied = client.get(f"/reports/filters/{sid}/apply", follow_redirects=True)
    assert applied.status_code == 200
    assert 'value="2026-01-01"' in applied.data.decode()


def test_audit_report_custom_range_bounds_events(app):
    from zoneinfo import ZoneInfo
    from testorchestrator.reporting.queries import audit_compliance_report
    with app.app_context():
        inside = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)
        outside = datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc)
        db.session.add_all([
            AuditEvent(username="admin", event="inside.event", detail="",
                       occurred_at=inside),
            AuditEvent(username="admin", event="outside.event", detail="",
                       occurred_at=outside),
        ])
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        report = audit_compliance_report(
            user, {"from_date": "2026-01-02", "to_date": "2026-01-02"},
            tz=ZoneInfo("UTC"))
        events = {row["event"] for row in report["rows"]}
        assert "inside.event" in events
        assert "outside.event" not in events
        aggregates = {row["event"] for row in report["aggregates"]}
        assert "inside.event" in aggregates
        assert "outside.event" not in aggregates


def test_custom_range_does_not_treat_superseded_head_as_final(app):
    from zoneinfo import ZoneInfo
    from testorchestrator.reporting.queries import trend_report
    with app.app_context():
        p = Project(name="RangeRetryBoundary")
        db.session.add(p); db.session.flush()
        head_at = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)
        retry_at = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)
        head = _terminal(p, Outcome.FAILED, head_at)
        _terminal(p, Outcome.PASSED, retry_at, attempt=2, retry_of=head.id)
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        filters = {"from_date": "2026-01-02", "to_date": "2026-01-02"}
        # The logical run belongs to the later final retry, so the in-range
        # head must not be counted as a separate final failure.
        assert trend_report(user, filters, tz=ZoneInfo("UTC"))["total"] == 0
        filters = {"from_date": "2026-01-05", "to_date": "2026-01-05"}
        report = trend_report(user, filters, tz=ZoneInfo("UTC"))
        assert report["total"] == 1
        assert report["rows"][0]["passed_runs"] == 1


def test_framework_and_framework_project_filters_compose_raw_and_logical(app):
    from testorchestrator.reporting.queries import (execution_summary,
                                                    trend_report)
    with app.app_context():
        p = Project(name="FrameworkFilters")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        pytest_ex = _terminal(p, Outcome.PASSED, now)
        _merge_snapshot(pytest_ex, source_target={
            "binding_id": "b", "kind": "suite", "path": "tests",
            "name": "pytest-suite", "framework": "pytest",
            "framework_project_id": "fp-pytest"})
        robot_ex = _terminal(p, Outcome.FAILED, now)
        _merge_snapshot(robot_ex, source_target={
            "binding_id": "b", "kind": "suite", "path": "robot",
            "name": "robot-suite", "framework": "robot",
            "framework_project_id": "fp-robot"})
        suite = Suite(project_id=p.id, name="katalon-suite")
        db.session.add(suite); db.session.flush()
        katalon_ex = _terminal(p, Outcome.PASSED, now)
        katalon_ex.suite_id = suite.id
        unknown_ex = _terminal(p, Outcome.FAILED, now)  # no target attribution
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        base = {"days": "30"}
        for report_fn in (execution_summary, trend_report):
            assert report_fn(user, {**base, "framework": "pytest"})["total"] == 1
            assert report_fn(user, {**base, "framework": "robot"})["total"] == 1
            assert report_fn(user, {**base, "framework": "katalon"})["total"] == 1
            assert report_fn(user, {**base, "framework": "unknown"})["total"] == 1
            assert report_fn(user, {**base, "framework_project_id": "fp-pytest"})["total"] == 1
            assert report_fn(user, {**base, "framework_project_id": "missing"})["total"] == 0
        # The unknown row is the unattributed execution, never a suite or a
        # repository-target row guessed into a framework bucket.
        report = execution_summary(user, {**base, "framework": "unknown"})
        assert [r.id for r in report["rows"]] == [unknown_ex.id]


def test_reports_framework_filter_inputs_render(app, client, login_as):
    with app.app_context():
        p = Project(name="FrameworkFilterUi")
        db.session.add(p); db.session.flush()
        binding = GitBinding(project_id=p.id, name="repo", url="https://example.invalid/repo.git")
        db.session.add(binding); db.session.flush()
        fp = FrameworkProject(binding_id=binding.id, project_id=p.id,
                              name="UI tests", framework="playwright")
        db.session.add(fp); db.session.commit()
        fpid = fp.id
    login_as("admin")
    resp = client.get(f"/reports?framework=playwright&framework_project_id={fpid}")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert 'name="framework"' in body
    assert 'name="framework_project_id"' in body
    assert 'value="playwright" selected' in body
    assert "UI tests (playwright)" in body
    assert "never guesses overlapping historical roots" in body
    assert '<details class="advanced-filters" open>' in body
    assert "More filters — 1 active" in body


def test_trigger_origin_filters_compose_raw_and_logical(app, client, login_as):
    from testorchestrator.reporting.queries import (execution_summary,
                                                    trend_report)
    with app.app_context():
        p = Project(name="TriggerFilters")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        rows = {}
        for origin in ("manual", "schedule", "api", "unknown"):
            ex = _terminal(p, Outcome.PASSED, now)
            ex.trigger_origin = origin
            rows[origin] = ex.id
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        for report_fn in (execution_summary, trend_report):
            for origin in rows:
                report = report_fn(user, {"days": "30", "trigger": origin})
                assert report["total"] == 1
            assert report_fn(user, {"days": "30", "trigger": "bogus"})["total"] == 4
        report = execution_summary(user, {"days": "30", "trigger": "api"})
        assert [r.id for r in report["rows"]] == [rows["api"]]
    login_as("admin")
    resp = client.get("/reports?trigger=api")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert 'name="trigger"' in body
    import re
    assert re.search(r'<option value="api"\s+selected', body)
    assert rows["api"][:8] in body
    assert rows["manual"][:8] not in body


@sqlite_only
def test_trigger_origin_upgrade_keeps_ambiguous_history_unknown(tmp_path):
    """The additive migration must not infer legacy trigger attribution.

    In particular, a non-null schedule_id is ambiguous because manual run-now
    also links the schedule, and an api:* created_by string is only an actor
    convention. Both stay unknown until newly explicit rows are created.
    """
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import upgrade
    from tests.conftest import make_app

    migrations = str(Path(__file__).resolve().parent.parent / "migrations")
    app = make_app(tmp_path, "trigger-upgrade.db")
    with app.app_context():
        upgrade(directory=migrations, revision="a3b4c5d6e7f8")
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'trigger-upgrade.db'}")
    row = {
        "id": "e1", "project_id": "p1", "snapshot_json": "{}",
        "source_sha": "", "created_by": "api:legacy", "state": "completed",
        "outcome": "passed", "git_state": "clean", "dispatch_id": "",
        "workspace_path": "", "report_dir": "", "error_kind": "",
        "error_text": "", "cancel_reason": "", "schedule_id": "legacy-sched",
    }
    with eng.begin() as c:
        c.execute(sa.text(
            "INSERT INTO projects (id, name, description) "
            "VALUES ('p1', 'P', '')"))
        cols = ", ".join(row)
        vals = ", ".join(f":{k}" for k in row)
        c.execute(sa.text(f"INSERT INTO executions ({cols}) VALUES ({vals})"),
                  row)
    with app.app_context():
        upgrade(directory=migrations, revision="head")
    with eng.begin() as c:
        value = c.execute(sa.text(
            "SELECT trigger_origin FROM executions WHERE id='e1'")).scalar_one()
    assert value == "unknown"


def test_tag_filters_use_immutable_snapshot_tokens_raw_and_logical(app, client, login_as):
    from testorchestrator.reporting.queries import (execution_summary,
                                                    trend_report)
    with app.app_context():
        p = Project(name="TagFilters")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        smoke_fast = _terminal(p, Outcome.PASSED, now)
        _merge_snapshot(smoke_fast, source_target={
            "binding_id": "b", "kind": "test", "path": "tests/test_a.py::test_a",
            "framework": "pytest", "tags": "Smoke, fast;format:v3"})
        smoke_only = _terminal(p, Outcome.PASSED, now)
        _merge_snapshot(smoke_only, source_target={
            "binding_id": "b", "kind": "test", "path": "tests/test_b.py::test_b",
            "framework": "pytest", "tags": "smoke"})
        legacy = _terminal(p, Outcome.PASSED, now)
        _merge_snapshot(legacy, source_target={
            "binding_id": "b", "kind": "test", "path": "tests/test_c.py::test_c",
            "framework": "pytest"})  # no immutable tag snapshot
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        for report_fn in (execution_summary, trend_report):
            assert report_fn(user, {"days": "30", "tags": "smoke"})["total"] == 2
            assert report_fn(user, {"days": "30", "tags": "SMOKE,fast"})["total"] == 1
            assert report_fn(user, {"days": "30", "tags": "fast"})["total"] == 1
            # LIKE metacharacters are literals, never user-controlled wildcards.
            assert report_fn(user, {"days": "30", "tags": "%"})["total"] == 0
            assert report_fn(user, {"days": "30", "tags": "smoke,missing"})["total"] == 0
        report = execution_summary(user, {"days": "30", "tags": "smoke"})
        assert {r.id for r in report["rows"]} == {smoke_fast.id, smoke_only.id}
    login_as("admin")
    resp = client.get("/reports?tags=smoke")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert 'name="tags"' in body
    assert 'value="smoke"' in body
    assert smoke_fast.id[:8] in body
    assert legacy.id[:8] not in body


def test_execution_creation_snapshots_source_tags(app):
    from testorchestrator import dispatch
    with app.app_context():
        p = Project(name="TagSnapshot")
        db.session.add(p); db.session.flush()
        binding = GitBinding(id="binding-a", project_id=p.id, name="repo",
                             url="https://example.invalid/repo.git")
        db.session.add(binding); db.session.flush()
        item = DiscoveredItem(binding_id=binding.id, project_id=p.id,
                              kind="suite", path="tests", name="tests",
                              sha="abc", framework="pytest", tags="smoke,fast")
        db.session.add(item); db.session.commit()
        ex = dispatch.create_execution("tester", binding=binding,
                                       source_item=item, run_config={})
        assert ex.snapshot()["source_target"]["tags"] == "smoke,fast"


def test_side_by_side_comparison_independent_scoped_sets_and_csv(app, client, login_as):
    from testorchestrator.reporting.queries import comparison_report
    with app.app_context():
        p = Project(name="CompareVisible")
        hidden = Project(name="CompareHidden")
        db.session.add_all([p, hidden]); db.session.flush()
        now = datetime.now(timezone.utc)
        manual = _terminal(p, Outcome.PASSED, now)
        manual.trigger_origin = "manual"
        db.session.add(TestResult(execution_id=manual.id, case_name="ok",
                                  status=CaseStatus.PASSED))
        api = _terminal(p, Outcome.FAILED, now)
        api.trigger_origin = "api"
        db.session.add(TestResult(execution_id=api.id, case_name="bad",
                                  status=CaseStatus.FAILED))
        outside = _terminal(hidden, Outcome.PASSED, now)
        outside.trigger_origin = "manual"
        db.session.commit()
        user = User.query.filter_by(username="po").one()
        user.set_assigned_projects([p.id]); db.session.commit()
        report = comparison_report(
            user,
            {"days": "30", "trigger": "manual", "bogus": "ignored"},
            {"days": "30", "trigger": "api"})
        rows = {r["key"]: r for r in report["rows"]}
        # Project scoping is applied before either independent filter set: the
        # hidden project's manual row is invisible even without a project filter.
        assert rows["logical_runs"]["a"] == 1
        assert comparison_report(
            user, {"days": "30", "project_id": hidden.id},
            {"days": "30"})["side_a"]["logical_runs"] == 0
        assert rows["logical_runs"]["b"] == 1
        assert rows["run_pass_rate"]["a"] == 100.0
        assert rows["run_pass_rate"]["b"] == 0.0
        assert rows["run_pass_rate"]["delta"] == -100.0
        assert rows["case_pass_rate"]["a"] == 100.0
        assert rows["case_pass_rate"]["b"] == 0.0
    login_as("po")
    resp = client.get("/reports?report_type=comparison"
                      "&a_key=trigger&a_value=manual"
                      "&a_key=bogus&a_value=ignored"
                      "&b_key=trigger&b_value=api")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Side-by-side comparison" in body
    assert "Run pass rate" in body
    assert 'name="a_key"' in body
    assert 'name="a_value"' in body
    assert 'name="b_key"' in body
    assert 'name="b_value"' in body
    assert 'name="compare_a"' not in body
    assert 'name="compare_b"' not in body
    assert "unknown dimensions are ignored" in body.lower()
    assert "report-filter-builder.js" in body
    csv_resp = client.get("/reports?report_type=comparison&format=csv"
                          "&a_key=trigger&a_value=manual"
                          "&b_key=trigger&b_value=api")
    text = csv_resp.data.decode()
    assert csv_resp.status_code == 200
    assert "metric,set_a,set_b,delta_b_minus_a" in text
    assert "run_pass_rate,100.0,0.0,-100.0" in text
    assert "bogus" not in text


def test_reports_disclose_unknown_trigger_and_missing_tag_snapshots(app, client, login_as):
    with app.app_context():
        p = Project(name="Disclosure")
        db.session.add(p); db.session.flush()
        now = datetime.now(timezone.utc)
        legacy = _terminal(p, Outcome.PASSED, now)
        legacy.trigger_origin = "unknown"
        _merge_snapshot(legacy, source_target={
            "binding_id": "b", "kind": "test", "path": "tests/test_old.py::test_old",
            "framework": "pytest"})
        manual = _terminal(p, Outcome.PASSED, now)
        manual.trigger_origin = "manual"
        _merge_snapshot(manual, source_target={
            "binding_id": "b", "kind": "test", "path": "tests/test_new.py::test_new",
            "framework": "pytest", "tags": "smoke"})
        db.session.commit()
        legacy_id, manual_id = legacy.id, manual.id
    login_as("admin")
    resp = client.get("/reports")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert "Unknown / legacy" in body
    assert "1 matching rows have explicit" in body
    assert "1 matching repository-target rows have no immutable tag snapshot" in body
    assert "trigger origin is an explicit legacy/unattributed bucket" in body
    assert "repository-target rows without tag snapshots" in body
    assert legacy_id[:8] in body
    assert manual_id[:8] in body
    assert ">unknown</span>" in body
    assert ">missing</td>" in body
    assert ">present</td>" in body
    # The explicit unknown filter remains selectable and returns only that bucket.
    filtered = client.get("/reports?trigger=unknown")
    filtered_body = filtered.data.decode()
    assert legacy_id[:8] in filtered_body
    assert manual_id[:8] not in filtered_body
    csv_text = client.get("/reports?format=csv").data.decode()
    assert "trigger_origin" in csv_text
    assert "tag_snapshot_state" in csv_text
    assert "trigger_origin_disclosure" in csv_text
    assert "tag_snapshot_disclosure" in csv_text
    assert f"{legacy_id}" in csv_text
    assert ",unknown,missing," in csv_text
    assert f"{manual_id}" in csv_text
    assert ",manual,present," in csv_text
    assert "not treated as manual" in csv_text
    assert "do not match tag filters" in csv_text


@sqlite_only
def test_trigger_origin_migration_path_from_270_head_and_downgrade(tmp_path):
    """2.7.0-head upgrade path p5 -> a3 -> b4, then downgrade b4 -> a3.

    The pre-existing execution row must survive both migrations, gain only the
    honest unknown trigger default at b4, and remain intact after downgrade.
    """
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import downgrade, upgrade
    from tests.conftest import make_app

    migrations = str(Path(__file__).resolve().parent.parent / "migrations")
    app = make_app(tmp_path, "trigger-path.db")
    with app.app_context():
        upgrade(directory=migrations, revision="p5c6d7e8f9a0")
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'trigger-path.db'}")
    row = {
        "id": "legacy-execution", "project_id": "p1", "snapshot_json": "{}",
        "source_sha": "", "created_by": "api:legacy", "state": "completed",
        "outcome": "passed", "git_state": "clean", "dispatch_id": "",
        "workspace_path": "", "report_dir": "", "error_kind": "",
        "error_text": "", "cancel_reason": "", "schedule_id": "legacy-sched",
    }
    with eng.begin() as c:
        c.execute(sa.text(
            "INSERT INTO projects (id, name, description) "
            "VALUES ('p1', 'P', '')"))
        cols = ", ".join(row)
        vals = ", ".join(f":{k}" for k in row)
        c.execute(sa.text(f"INSERT INTO executions ({cols}) VALUES ({vals})"),
                  row)
    with app.app_context():
        upgrade(directory=migrations, revision="a3b4c5d6e7f8")
    with eng.begin() as c:
        assert c.execute(sa.text(
            "SELECT count(*) FROM executions WHERE id='legacy-execution'"
        )).scalar_one() == 1
        cols = {r[1] for r in c.execute(sa.text("PRAGMA table_info(executions)"))}
        assert "trigger_origin" not in cols
    with app.app_context():
        upgrade(directory=migrations, revision="b4c5d6e7f8a9")
    with eng.begin() as c:
        value = c.execute(sa.text(
            "SELECT trigger_origin FROM executions WHERE id='legacy-execution'"
        )).scalar_one()
        assert value == "unknown"
    with app.app_context():
        downgrade(directory=migrations, revision="a3b4c5d6e7f8")
    with eng.begin() as c:
        assert c.execute(sa.text(
            "SELECT count(*) FROM executions WHERE id='legacy-execution'"
        )).scalar_one() == 1
        cols = {r[1] for r in c.execute(sa.text("PRAGMA table_info(executions)"))}
        assert "trigger_origin" not in cols


def test_plan_collection_and_runtime_filters_compose_raw_logical_and_ui(app, client, login_as):
    from testorchestrator.reporting.queries import (collection_key_encode,
                                                    execution_summary,
                                                    trend_report)
    with app.app_context():
        p = Project(name="FirstClassFilters")
        db.session.add(p); db.session.flush()
        plan = Plan(project_id=p.id, name="Regression plan")
        runner = Runner(name="fc-runner", allowed_projects=json.dumps([p.id]))
        db.session.add_all([plan, runner]); db.session.flush()
        runtime = RuntimeConnection(name="fc-runtime", runner_id=runner.id,
                                    executable_path="/bin/kre",
                                    allowed_projects=json.dumps([p.id]))
        binding = GitBinding(project_id=p.id, name="repo",
                             url="https://example.invalid/repo.git")
        db.session.add_all([runtime, binding]); db.session.flush()
        db.session.add(DiscoveredItem(
            binding_id=binding.id, project_id=p.id, kind="collection",
            path="collections/regression.postman_collection.json",
            name="Regression collection", framework="postman"))
        now = datetime.now(timezone.utc)
        wanted = _terminal(p, Outcome.PASSED, now)
        wanted.runtime_id = runtime.id
        _merge_snapshot(wanted, plan_id=plan.id, source_target={
            "binding_id": "binding-a", "kind": "collection",
            "path": "collections/regression.postman_collection.json",
            "framework": "postman"})
        other_collection = _terminal(p, Outcome.PASSED, now)
        other_collection.runtime_id = runtime.id
        _merge_snapshot(other_collection, plan_id=plan.id, source_target={
            "binding_id": "binding-b", "kind": "collection",
            "path": "collections/regression.postman_collection.json",
            "framework": "postman"})
        other_plan = _terminal(p, Outcome.PASSED, now)
        db.session.commit()
        key = collection_key_encode(
            "binding-a", "collections/regression.postman_collection.json")
        user = User.query.filter_by(username="admin").one()
        base = {"days": "30"}
        for report_fn in (execution_summary, trend_report):
            assert report_fn(user, {**base, "plan_id": plan.id})["total"] == 2
            assert report_fn(user, {**base, "runtime_id": runtime.id})["total"] == 2
            assert report_fn(user, {**base, "collection_key": key})["total"] == 1
            assert report_fn(user, {**base, "collection_key": "bad-key"})["total"] == 0
            combined = report_fn(user, {**base, "plan_id": plan.id,
                                        "runtime_id": runtime.id,
                                        "collection_key": key})
            assert combined["total"] == 1
        report = execution_summary(user, {**base, "collection_key": key})
        assert [r.id for r in report["rows"]] == [wanted.id]
    login_as("admin")
    resp = client.get(f"/reports?plan_id={plan.id}&runtime_id={runtime.id}"
                      f"&collection_key={key}")
    body = resp.data.decode()
    assert resp.status_code == 200
    assert 'name="plan_id"' in body
    assert 'name="runtime_id"' in body
    assert 'name="collection_key"' in body
    assert "Regression plan" in body
    assert "fc-runtime" in body
    assert "collections/regression.postman_collection.json" in body
    assert wanted.id[:8] in body
    assert other_collection.id[:8] not in body


def _definition_payload(report_type="execution-summary", filters=None,
                        filters_b=None):
    payload = {"report_type": report_type,
               "filters": filters or {"days": "14"}}
    if filters_b is not None:
        payload["filters_b"] = filters_b
    return json.dumps(payload)


def test_saved_reports_private_isolation_shared_visibility_and_crud(app, client, login_as):
    login_as("po")
    resp = client.post("/reports/definitions/save", data={
        "definition_name": "po private",
        "description": "private report",
        "scope": "private",
        "config_json": _definition_payload(
            "trends", {"days": "14", "outcome": "failed", "evil": "x"})})
    assert resp.status_code == 302
    with app.app_context():
        private_rd = ReportDefinition.query.filter_by(name="po private").one()
        assert private_rd.owner_username == "po"
        assert private_rd.scope == "private"
        assert private_rd.report_type == "trends"
        assert private_rd.config()["filters"] == {"days": "14", "outcome": "failed"}
        assert "evil" not in private_rd.config()["filters"]
        private_id = private_rd.id
    login_as("tester")
    assert client.get(f"/reports/definitions/{private_id}/apply").status_code == 404
    assert client.post(f"/reports/definitions/{private_id}/delete").status_code == 404

    login_as("po")
    resp = client.post("/reports/definitions/save", data={
        "definition_name": "team shared", "scope": "shared",
        "config_json": _definition_payload(
            "comparison", {"trigger": "manual", "days": "30"},
            {"trigger": "api", "days": "30"})})
    assert resp.status_code == 302
    with app.app_context():
        shared = ReportDefinition.query.filter_by(name="team shared").one()
        shared_id = shared.id
    login_as("tester")
    page = client.get("/reports").data.decode()
    assert "team shared" in page
    assert "Shared reports" in page
    resp = client.get(f"/reports/definitions/{shared_id}/apply")
    assert resp.status_code == 302
    loc = resp.headers["Location"]
    assert "report_type=comparison" in loc
    assert "a_key=trigger" in loc
    assert "a_value=manual" in loc
    assert "b_key=trigger" in loc
    assert "b_value=api" in loc
    assert "definition_id=" in loc
    assert client.get(loc).status_code == 200

    # Non-owner/non-admin can open and copy, but cannot edit/delete the original.
    assert client.get(f"/reports/definitions/{shared_id}/edit").status_code == 403
    assert client.post(f"/reports/definitions/{shared_id}/delete").status_code == 403
    assert client.post(f"/reports/definitions/{shared_id}/update", data={
        "config_json": "{}"}).status_code == 403
    resp = client.post(f"/reports/definitions/{shared_id}/duplicate")
    assert resp.status_code == 302
    with app.app_context():
        copy = ReportDefinition.query.filter_by(
            owner_username="tester", name="Copy of team shared").one()
        assert copy.scope == "private"
        copy_id = copy.id
    # Owner rename/edit/publish path.
    login_as("po")
    resp = client.post(f"/reports/definitions/{copy_id}/edit", data={
        "name": "nope", "scope": "private"}, follow_redirects=False)
    assert resp.status_code == 404
    resp = client.post(f"/reports/definitions/{shared_id}/edit", data={
        "name": "team shared renamed", "description": "renamed",
        "scope": "shared"})
    assert resp.status_code == 302
    with app.app_context():
        rd = db.session.get(ReportDefinition, shared_id)
        assert rd.name == "team shared renamed"
        assert rd.description == "renamed"
        actions = {a.event for a in AuditEvent.query.all()}
        assert "report_definition.created" in actions
        assert "report_definition.published" in actions
        assert "report_definition.edited" in actions
    # Admin can edit/delete another user's private or shared definition.
    login_as("admin")
    assert client.get(f"/reports/definitions/{private_id}/edit").status_code == 200
    assert client.post(f"/reports/definitions/{private_id}/delete").status_code == 302
    assert client.post(f"/reports/definitions/{shared_id}/edit", data={
        "name": "admin renamed shared", "scope": "shared"}).status_code == 302
    assert client.post(f"/reports/definitions/{shared_id}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(ReportDefinition, shared_id) is None
        assert "report_definition.deleted" in {
            a.event for a in AuditEvent.query.all()}


def test_saved_report_update_open_export_and_scope_enforced_at_runtime(app, client, login_as):
    with app.app_context():
        visible = Project(name="ReportVisible")
        hidden = Project(name="ReportHidden")
        db.session.add_all([visible, hidden]); db.session.commit()
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id]); db.session.commit()
        _mk_exec(hidden, Outcome.FAILED)
        hidden_id = hidden.id
    login_as("po")
    payload = _definition_payload(
        "execution-summary", {"days": "30", "project_id": hidden_id})
    resp = client.post("/reports/definitions/save", data={
        "definition_name": "widening attempt", "scope": "shared",
        "config_json": payload})
    assert resp.status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="widening attempt").one()
        rid = rd.id
    login_as("tester")
    resp = client.get(f"/reports/definitions/{rid}/apply")
    assert resp.status_code == 302
    page_resp = client.get(resp.headers["Location"])
    assert page_resp.status_code == 200
    page = page_resp.data.decode()
    # The stored hidden project filter must not widen the viewer's runtime scope.
    assert '<span class="metric-value">0</span>' in page
    assert "ReportHidden" not in page
    csv_resp = client.get(resp.headers["Location"] + "&format=csv")
    assert csv_resp.status_code == 200
    with app.app_context():
        assert "report_definition.export" in {
            a.event for a in AuditEvent.query.all()}

    # Open the report, alter filters through the UI state, and update it.
    login_as("po")
    updated = _definition_payload(
        "execution-summary", {"days": "7", "outcome": "failed"})
    resp = client.post(f"/reports/definitions/{rid}/update", data={
        "config_json": updated})
    assert resp.status_code == 302
    assert "outcome=failed" in resp.headers["Location"]
    with app.app_context():
        rd = db.session.get(ReportDefinition, rid)
        assert rd.config()["filters"] == {"days": "7", "outcome": "failed"}


def test_saved_report_ui_config_preserves_report_type(app, client, login_as):
    login_as("po")
    page = client.get("/reports?report_type=trends&days=14").data.decode()
    marker = 'name="config_json" value="'
    assert marker in page
    encoded = page.split(marker, 1)[1].split('"', 1)[0]
    import html
    embedded = json.loads(html.unescape(encoded))
    assert embedded["report_type"] == "trends"
    assert embedded["filters"]["days"] == "14"


def test_saved_report_malformed_json_duplicate_names_and_dropped_filter_disclosure(app, client, login_as):
    login_as("po")
    with app.app_context():
        before = ReportDefinition.query.count()
    resp = client.post("/reports/definitions/save", data={
        "definition_name": "broken", "scope": "private",
        "config_json": "{not-json"}, follow_redirects=True)
    assert resp.status_code == 200
    assert b"malformed JSON" in resp.data
    with app.app_context():
        assert ReportDefinition.query.count() == before

    resp = client.post("/reports/definitions/save", data={
        "definition_name": "valid", "scope": "private",
        "config_json": _definition_payload(
            "execution-summary", {"days": "14", "unsupported_future_key": "x"})},
        follow_redirects=True)
    assert b"unsupported" in resp.data or b"dropped" in resp.data
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="valid").one()
        rid = rd.id
    resp = client.post("/reports/definitions/save", data={
        "definition_name": "valid", "scope": "private",
        "config_json": "{}"}, follow_redirects=True)
    assert b"already exists" in resp.data
    with app.app_context():
        assert ReportDefinition.query.filter_by(owner_username="po", name="valid").count() == 1

    # Simulate a definition written by a future version with now-unknown keys;
    # opening discloses what was dropped instead of silently reinterpreting it.
    with app.app_context():
        rd = db.session.get(ReportDefinition, rid)
        rd.config_json = json.dumps({
            "report_type": "execution-summary",
            "filters": {"days": "14", "future_filter": "yes"}})
        db.session.commit()
    resp = client.get(f"/reports/definitions/{rid}/apply", follow_redirects=True)
    assert b"future_filter" in resp.data
    assert b"dropped" in resp.data
    with app.app_context():
        rd = db.session.get(ReportDefinition, rid)
        rd.config_json = "{malformed"
        db.session.commit()
    resp = client.get(f"/reports/definitions/{rid}/apply", follow_redirects=True)
    assert resp.status_code == 200
    assert b"malformed definition JSON" in resp.data


@sqlite_only
def test_report_definitions_migration_folds_filter_sets_upgrade_downgrade(tmp_path):
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import downgrade, upgrade
    from tests.conftest import make_app

    migrations = str(Path(__file__).resolve().parent.parent / "migrations")
    app = make_app(tmp_path, "report-definitions.db")
    with app.app_context():
        upgrade(directory=migrations, revision="b4c5d6e7f8a9")
    db_file = tmp_path / "report-definitions.db"
    eng = sa.create_engine(f"sqlite:///{db_file}")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with eng.begin() as c:
        tables = {r[0] for r in c.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "report_definitions" not in tables
        c.execute(sa.text(
            "INSERT INTO saved_report_filters "
            "(id, username, name, filters_json, created_at, updated_at) "
            "VALUES (:id, :username, :name, :filters, :created, :updated)"),
            {"id": "legacy-filter-1", "username": "po", "name": "legacy mine",
             "filters": json.dumps({"days": "21", "outcome": "failed"}),
             "created": now, "updated": now})
    with app.app_context():
        upgrade(directory=migrations, revision="c5d6e7f8a9b0")
    with eng.begin() as c:
        cols = {r[1] for r in c.execute(sa.text(
            "PRAGMA table_info(report_definitions)"))}
        assert {"id", "name", "description", "scope", "owner_username",
                "config_json", "report_type", "created_at",
                "updated_at"}.issubset(cols)
        assert "project_id" not in cols
        row = c.execute(sa.text(
            "SELECT name, scope, owner_username, report_type, config_json "
            "FROM report_definitions WHERE owner_username='po'")).mappings().one()
        assert row["name"] == "legacy mine"
        assert row["scope"] == "private"
        assert row["report_type"] == "execution-summary"
        config = json.loads(row["config_json"])
        assert config["filters"] == {"days": "21", "outcome": "failed"}
        # Folding is additive: the pre-migration table/data remains as backup.
        assert c.execute(sa.text(
            "SELECT COUNT(*) FROM saved_report_filters")).scalar_one() == 1
    with app.app_context():
        downgrade(directory=migrations, revision="b4c5d6e7f8a9")
    with eng.begin() as c:
        tables = {r[0] for r in c.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "report_definitions" not in tables
        assert c.execute(sa.text(
            "SELECT COUNT(*) FROM saved_report_filters")).scalar_one() == 1

@sqlite_only
def test_obsolete_project_scoped_report_definitions_shape_is_blocked(tmp_path):
    import sqlite3
    import pytest
    from tests.conftest import make_app

    db_file = tmp_path / "obsolete-report-definitions.db"
    con = sqlite3.connect(db_file)
    con.execute("CREATE TABLE report_definitions "
                "(id TEXT PRIMARY KEY, project_id TEXT)")
    con.commit(); con.close()
    with pytest.raises(RuntimeError, match="Obsolete report_definitions schema"):
        make_app(tmp_path, "obsolete-report-definitions.db")

def test_report_share_links_signed_in_expiry_revoke_access_and_audit(app, client, login_as):
    login_as("po")
    resp = client.post("/reports/definitions/save", data={
        "definition_name": "link source", "scope": "private",
        "config_json": _definition_payload("execution-summary", {"days": "14"})})
    assert resp.status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="link source").one()
        rid = rd.id
    login_as("tester")
    assert client.post(f"/reports/definitions/{rid}/share-links/create", data={
        "expires_hours": "24"}).status_code == 404
    login_as("po")
    resp = client.post(f"/reports/definitions/{rid}/share-links/create", data={
        "expires_hours": "24"}, follow_redirects=True)
    assert resp.status_code == 200
    import re
    match = re.search(r'href="[^"]*(/reports/shared/[^"]+)"|(?:^|\s)(/reports/shared/[^\s<]+)',
                      resp.data.decode())
    body = resp.data.decode()
    match = re.search(r'/reports/shared/[A-Za-z0-9_\-]+', body)
    assert match, body[-1000:]
    path = match.group(0)
    with app.app_context():
        link = ReportShareLink.query.filter_by(definition_id=rid).one()
        assert len(link.token_hash) == 64
        assert path.rsplit("/", 1)[-1] not in link.token_hash
        lid = link.id
    login_as("tester")
    opened = client.get(path)
    assert opened.status_code == 302
    assert "definition_id=" in opened.headers["Location"]
    assert client.get(opened.headers["Location"]).status_code == 200
    with app.app_context():
        link = db.session.get(ReportShareLink, lid)
        assert link.access_count == 1
        assert link.last_accessed_at is not None
        events = {a.event for a in AuditEvent.query.all()}
        assert "report_share_link.created" in events
        assert "report_share_link.accessed" in events
    # Recipients cannot manage the grant; only owner/Admin can.
    assert client.post(f"/reports/share-links/{lid}/revoke").status_code == 404
    login_as("po")
    assert client.post(f"/reports/share-links/{lid}/revoke").status_code == 302
    login_as("tester")
    assert client.get(path).status_code == 410
    with app.app_context():
        assert "report_share_link.revoked" in {
            a.event for a in AuditEvent.query.all()}
        assert "report_share_link.denied" in {
            a.event for a in AuditEvent.query.all()}
        link = db.session.get(ReportShareLink, lid)
        link.revoked_at = None
        link.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()
    assert client.get(path).status_code == 410
    # Definition deletion explicitly removes dependent grants instead of
    # failing on the foreign key.
    login_as("po")
    assert client.post(f"/reports/definitions/{rid}/delete").status_code == 302
    with app.app_context():
        assert ReportShareLink.query.filter_by(definition_id=rid).count() == 0


@sqlite_only
def test_report_share_links_migration_upgrade_downgrade(tmp_path):
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import downgrade, upgrade
    from tests.conftest import make_app

    migrations = str(Path(__file__).resolve().parent.parent / "migrations")
    app = make_app(tmp_path, "report-share-links.db")
    with app.app_context():
        upgrade(directory=migrations, revision="e5f6a7b8c9d0")
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'report-share-links.db'}")
    with eng.begin() as c:
        cols = {r[1] for r in c.execute(sa.text(
            "PRAGMA table_info(report_share_links)"))}
        assert {"id", "definition_id", "owner_username", "token_hash",
                "expires_at", "revoked_at", "access_count"}.issubset(cols)
    with app.app_context():
        downgrade(directory=migrations, revision="c5d6e7f8a9b0")
    with eng.begin() as c:
        tables = {r[0] for r in c.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "report_share_links" not in tables
        assert "report_definitions" in tables

def test_scheduled_report_generation_download_security_and_migration(tmp_path, app, client, login_as):
    login_as("po")
    assert client.post("/reports/definitions/save", data={
        "definition_name": "sched source", "scope": "private",
        "config_json": _definition_payload("execution-summary", {"days": "14"})}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="sched source").one(); rid=rd.id
    assert client.post(f"/reports/definitions/{rid}/schedules/create", data={
        "interval_minutes": "15"}).status_code == 302
    with app.app_context():
        sched = ReportSchedule.query.filter_by(definition_id=rid).one()
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit(); sid=sched.id
        from testorchestrator.reporting.scheduled import fire_due_report_schedules
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).one()
        assert run.status == "complete"
        assert run.row_count >= 0
        assert run.file_path
        runid=run.id
    resp=client.get(f"/reports/runs/{runid}/download")
    assert resp.status_code==200
    assert b"generated_at_utc" in resp.data
    login_as("tester")
    assert client.get(f"/reports/runs/{runid}/download").status_code==404
    login_as("admin")
    assert client.get(f"/reports/runs/{runid}/download").status_code==200
    with app.app_context():
        events={a.event for a in AuditEvent.query.all()}
        assert "report_schedule.created" in events
        assert "report_schedule.generated" in events
        assert "report_schedule.downloaded" in events


@sqlite_only
def test_report_schedule_migration_upgrade_downgrade(tmp_path):
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import downgrade, upgrade
    from tests.conftest import make_app
    migrations=str(Path(__file__).resolve().parent.parent/"migrations")
    app=make_app(tmp_path,"report-schedules.db")
    with app.app_context(): upgrade(directory=migrations,revision="f6a7b8c9d0e1")
    eng=sa.create_engine(f"sqlite:///{tmp_path/'report-schedules.db'}")
    with eng.begin() as c:
        assert c.execute(sa.text("SELECT count(*) FROM sqlite_master WHERE name='report_schedules'")).scalar_one()==1
        assert c.execute(sa.text("SELECT count(*) FROM sqlite_master WHERE name='report_runs'")).scalar_one()==1
    with app.app_context(): downgrade(directory=migrations,revision="e5f6a7b8c9d0")
    with eng.begin() as c:
        assert c.execute(sa.text("SELECT count(*) FROM sqlite_master WHERE name='report_schedules'")).scalar_one()==0
        assert c.execute(sa.text("SELECT count(*) FROM sqlite_master WHERE name='report_runs'")).scalar_one()==0

@sqlite_only
def test_280_migration_chain_from_270_head_preserves_data_and_downgrades(tmp_path):
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import downgrade, upgrade
    from tests.conftest import make_app

    migrations = str(Path(__file__).resolve().parent.parent / "migrations")
    db_name = "full-280-chain.db"
    app = make_app(tmp_path, db_name)
    with app.app_context():
        upgrade(directory=migrations, revision="p5c6d7e8f9a0")
    eng = sa.create_engine(f"sqlite:///{tmp_path / db_name}")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with eng.begin() as c:
        c.execute(sa.text(
            "INSERT INTO projects (id, name, description, created_at) "
            "VALUES ('chain-project', 'Chain Project', '', :now)"),
            {"now": now})
    with app.app_context():
        upgrade(directory=migrations, revision="f6a7b8c9d0e1")
    with eng.begin() as c:
        assert c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one() == "f6a7b8c9d0e1"
        assert c.execute(sa.text(
            "SELECT COUNT(*) FROM projects WHERE id='chain-project'")).scalar_one() == 1
        for table in ("report_share_links", "report_schedules", "report_runs"):
            assert c.execute(sa.text(
                f"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='{table}'")).scalar_one() == 1
    with app.app_context():
        downgrade(directory=migrations, revision="p5c6d7e8f9a0")
    with eng.begin() as c:
        assert c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one() == "p5c6d7e8f9a0"
        assert c.execute(sa.text(
            "SELECT COUNT(*) FROM projects WHERE id='chain-project'")).scalar_one() == 1
        for table in ("report_definitions", "report_share_links", "report_schedules", "report_runs"):
            assert c.execute(sa.text(
                f"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='{table}'")).scalar_one() == 0

def test_scheduled_report_scope_disabled_owner_retention_and_csv_safety(tmp_path, app, client, login_as):
    with app.app_context():
        project = Project(name="ScheduledScope")
        db.session.add(project); db.session.commit()
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([project.id]); db.session.commit()
        e = _mk_exec(project, Outcome.PASSED)
        e.environment = "=cmd|'/c calc'!A0"
        db.session.commit()
    login_as("po")
    assert client.post("/reports/definitions/save", data={
        "definition_name": "scope sched", "scope": "private",
        "config_json": _definition_payload("execution-summary", {"days": "30"})}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="scope sched").one(); rid=rd.id
    assert client.post(f"/reports/definitions/{rid}/schedules/create", data={
        "interval_minutes": "15"}).status_code == 302
    with app.app_context():
        from testorchestrator.reporting.scheduled import fire_due_report_schedules
        sched = ReportSchedule.query.filter_by(definition_id=rid).one(); sid=sched.id
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).order_by(ReportRun.created_at.desc()).first()
        assert run.status == "complete"
        assert run.row_count == 1
    # CSV content uses the same spreadsheet-formula escaping as on-demand export.
    with app.app_context():
        run = ReportRun.query.filter_by(schedule_id=sid).order_by(ReportRun.created_at.desc()).first()
        from flask import current_app
        content = (__import__('pathlib').Path(current_app.instance_path) / run.file_path).read_text()
        assert "'=cmd" in content
    # Losing project access does not fail or widen scope; it generates the now-empty owner scope.
    with app.app_context():
        po = User.query.filter_by(username="po").one(); po.set_assigned_projects([]); db.session.commit()
        sched = db.session.get(ReportSchedule, sid)
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1); db.session.commit()
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).order_by(ReportRun.created_at.desc()).first()
        assert run.status == "complete"
        assert run.row_count == 0
    # Disabled owner is a durable explained failure, never generation with stale authority.
    with app.app_context():
        po = User.query.filter_by(username="po").one(); po.is_active=False; db.session.commit()
        sched = db.session.get(ReportSchedule, sid)
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1); db.session.commit()
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).order_by(ReportRun.created_at.desc()).first()
        assert run.status == "failed"
        assert "disabled" in run.error_text
        po.is_active=True; db.session.commit()
    # Keep newest ten files per schedule while preserving run metadata
    # (configured explicitly here; the shipped default is thirty).
    with app.app_context():
        from testorchestrator import settings as _smod
        _smod.set("report_files_keep_count", 10); db.session.commit()
        from flask import current_app
        from pathlib import Path
        root=Path(current_app.instance_path)
        for i in range(11):
            sched=db.session.get(ReportSchedule,sid)
            sched.next_run_at=datetime.now(timezone.utc)-timedelta(minutes=1)
            db.session.commit(); fire_due_report_schedules()
        complete=ReportRun.query.filter_by(schedule_id=sid,status="complete").all()
        expired=ReportRun.query.filter_by(schedule_id=sid,status="expired").all()
        assert len(complete) <= 10
        assert expired
        assert all(not (root/r.file_path).exists() for r in expired if r.file_path)


def _png_data_url(width=32, height=20, metadata=False):
    import base64
    import io
    from PIL import Image
    img = Image.new("RGB", (width, height), (30, 90, 160))
    out = io.BytesIO()
    if metadata:
        img.save(out, format="PNG", pnginfo=None, comment="secret-metadata")
    else:
        img.save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def _pdf_rgb_images(pdf_bytes):
    """Decode fpdf image XObjects for content assertions in export tests."""
    import re
    import zlib
    images = []
    for match in re.finditer(rb"<<(?P<dict>.*?)>>\s*stream\r?\n", pdf_bytes, re.S):
        dictionary = match.group("dict")
        if b"/Subtype /Image" not in dictionary:
            continue
        width = int(re.search(rb"/Width (\d+)", dictionary).group(1))
        height = int(re.search(rb"/Height (\d+)", dictionary).group(1))
        start = match.end()
        end = pdf_bytes.index(b"endstream", start)
        compressed = pdf_bytes[start:end].rstrip(b"\r\n")
        raw = zlib.decompress(compressed)
        bpp = 3
        stride = width * bpp
        assert len(raw) == height * (stride + 1)
        pos = 0
        prev = bytearray(stride)
        pixels = bytearray()
        for _row in range(height):
            filter_type = raw[pos]; pos += 1
            row = bytearray(raw[pos:pos + stride]); pos += stride
            if filter_type == 1:      # Sub
                for i in range(bpp, stride):
                    row[i] = (row[i] + row[i - bpp]) & 0xff
            elif filter_type == 2:    # Up
                for i in range(stride):
                    row[i] = (row[i] + prev[i]) & 0xff
            elif filter_type == 3:    # Average
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + ((left + prev[i]) // 2)) & 0xff
            elif filter_type == 4:    # Paeth
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    up = prev[i]
                    upper_left = prev[i - bpp] if i >= bpp else 0
                    pval = left + up - upper_left
                    pa, pb, pc = abs(pval - left), abs(pval - up), abs(pval - upper_left)
                    predictor = left if pa <= pb and pa <= pc else (up if pb <= pc else upper_left)
                    row[i] = (row[i] + predictor) & 0xff
            else:
                assert filter_type == 0
            pixels.extend(row)
            prev = row
        images.append((width, height, bytes(pixels)))
    return images


def _completed_execution_with_results(project, outcome=Outcome.PASSED):
    now = datetime.now(timezone.utc)
    execution = Execution(project_id=project.id, outcome=outcome,
                          state=ExecutionState.COMPLETED, created_at=now,
                          started_at=now, finished_at=now,
                          created_by="tester")
    db.session.add(execution)
    db.session.flush()
    db.session.add_all([
        TestResult(execution_id=execution.id, case_name="passing",
                   status=CaseStatus.PASSED),
        TestResult(execution_id=execution.id, case_name="failing",
                   status=CaseStatus.FAILED),
    ])
    db.session.commit()
    return execution


def test_report_pdf_export_server_renders_charts_and_audits_same_csv_numbers(app, client, login_as):
    with app.app_context():
        p1 = Project(name="PdfVisible")
        p2 = Project(name="PdfHidden")
        db.session.add_all([p1, p2]); db.session.commit()
        visible = _completed_execution_with_results(p1, Outcome.PASSED).id
        _completed_execution_with_results(p1, Outcome.FAILED)
        hidden = _completed_execution_with_results(p2, Outcome.FAILED).id
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([p1.id]); db.session.commit()
    login_as("po")
    resp = client.post("/reports/export/pdf", data={
        "report_type": "trends", "days": "30",
    })
    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF-")
    assert len(resp.data) > 1000
    # The trends report has three canonical Plotly figures; all three are
    # embedded by the server-side renderer, independent of any browser.
    assert resp.data.count(b"/Subtype /Image") == 3
    images = _pdf_rgb_images(resp.data)
    assert len(images) == 3
    assert all((width, height) == (1200, 675) for width, height, _px in images)
    green, red, blue = bytes((46, 125, 50)), bytes((198, 40, 40)), bytes((21, 101, 192))
    # Outcome bars carry the semantic pass/fail colors; the pass-rate and
    # duration exports contain their respective line colors. These assertions
    # decode the actual PDF image streams rather than trusting file signatures.
    assert green in images[0][2]
    assert red in images[0][2]
    assert green in images[1][2]
    assert blue in images[2][2]
    with app.app_context():
        events = [e.detail for e in AuditEvent.query.filter_by(
            event="report.export").all() if "trends-pdf" in e.detail]
        assert events
        assert "rows=1" in events[-1]
        assert "charts=3" in events[-1]
    # Compare the canonical CSV rows for the same scoped request: exactly one
    # logical run is visible even though a hidden project also has one.
    csv_resp = client.get("/reports?report_type=trends&days=30&format=csv")
    assert csv_resp.status_code == 200
    csv_text = csv_resp.data.decode()
    assert str(visible) not in csv_text
    assert str(hidden) not in csv_text
    from testorchestrator.reporting.exports import csv_table
    table = csv_table(csv_text)
    assert table["row_count"] == 1
    assert table["rows"][0]["logical_runs"] == "2"
    assert table["rows"][0]["case_passed"] == "2"


def test_immediate_chart_rendering_failure_is_explicit(app, client, login_as, monkeypatch):
    import testorchestrator.reporting.chart_render as chart_render
    def _broken(figures):
        raise RuntimeError("synthetic immediate renderer failure")
    monkeypatch.setattr(chart_render, "render_plotly_pngs", _broken)
    with app.app_context():
        p = Project(name="ImmediateRenderFailure")
        db.session.add(p); db.session.commit()
        _completed_execution_with_results(p)
    login_as("po")
    resp = client.post("/reports/export/pdf", data={
        "report_type": "trends", "days": "30",
    })
    assert resp.status_code == 500
    assert b"Report chart rendering failed" in resp.data
    assert b"no chartless export was generated" in resp.data
    with app.app_context():
        details = [e.detail for e in AuditEvent.query.filter_by(event="report.export").all()]
        assert any("chart rendering failed" in d and "synthetic immediate" in d
                   for d in details)


def test_immediate_export_resource_failure_is_actionable_plaintext(app, client, login_as, monkeypatch, tmp_path):
    import testorchestrator.reporting.exports as exports
    monkeypatch.setattr(exports, "_font_path", lambda name: tmp_path / name)
    login_as("po")
    resp = client.post("/reports/export/pdf", data={
        "report_type": "execution-summary", "days": "30",
    })
    assert resp.status_code == 500
    assert resp.mimetype == "text/plain"
    assert b"Report export generation failed" in resp.data
    assert b"Cause: packaged PDF font is missing" in resp.data
    assert b"<html" not in resp.data.lower()
    with app.app_context():
        details = [e.detail for e in AuditEvent.query.filter_by(event="report.export").all()]
        assert any("export resource failure" in d and "packaged PDF font is missing" in d
                   for d in details)


def test_report_pdf_export_ignores_legacy_client_chart_uploads(app, client, login_as):
    with app.app_context():
        p = Project(name="PdfValidation")
        db.session.add(p); db.session.commit()
        _completed_execution_with_results(p)
    login_as("admin")
    resp = client.post("/reports/export/pdf", data={
        "report_type": "trends", "days": "30",
        "chart_png": ["data:image/svg+xml;base64,PHN2Zy8+"],
    })
    assert resp.status_code == 200
    # The SVG is not embedded or trusted; the three canonical figures are
    # rendered server-side instead.
    assert resp.data.count(b"/Subtype /Image") == 3
    with app.app_context():
        details = [e.detail for e in AuditEvent.query.filter_by(event="report.export").all()]
        assert any("trends-pdf" in d and "charts=3" in d for d in details)


def test_pdf_builder_unicode_chart_reencoding_and_csv_formula_preservation():
    import io
    from testorchestrator.reporting.exports import build_pdf, csv_table, validate_chart_pngs
    csv_body = (
        "case,rate,generated_at_utc,tz,report_type,truncated,max_rows,filters_json\n"
        "'=formula,50.0,2026-01-01T00:00:00+00:00,UTC,execution-summary,false,5000,{}\n"
    )
    accepted = validate_chart_pngs([_png_data_url()])
    assert len(accepted) == 1
    pdf_bytes, meta = build_pdf(
        "execution-summary", csv_body,
        {"title": "Unicode täst ✓", "filters": {"project_id": "p1"}},
        [_png_data_url()], "UTC", expected_charts=1)
    assert pdf_bytes.startswith(b"%PDF-")
    assert meta["table"]["rows"][0]["case"] == "'=formula"
    assert meta["table"]["rows"][0]["rate"] == "50.0"
    assert csv_table(csv_body)["rows"] == meta["table"]["rows"]


def test_report_docx_export_valid_docx_audit_and_scope(app, client, login_as):
    with app.app_context():
        p1 = Project(name="DocxVisible")
        p2 = Project(name="DocxHidden")
        db.session.add_all([p1, p2]); db.session.commit()
        visible = _mk_exec(p1, Outcome.PASSED).id
        hidden = _mk_exec(p2, Outcome.FAILED).id
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([p1.id]); db.session.commit()
        hidden_project_id = p2.id
    login_as("po")
    resp = client.post("/reports/export/docx", data={
        "report_type": "execution-summary", "days": "30",
        "project_id": hidden_project_id,
    })
    assert resp.status_code == 200
    assert resp.data.startswith(b"PK")
    assert "wordprocessingml.document" in resp.mimetype
    import io
    import zipfile
    from docx import Document
    doc = Document(io.BytesIO(resp.data))
    assert doc.tables
    assert len(doc.tables[0].rows) == 1  # headers only: hidden scope widened to zero rows
    assert len(doc.inline_shapes) == 0
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        names = set(zf.namelist())
        assert not any(name.endswith("vbaProject.bin") for name in names)
        rels = zf.read("word/_rels/document.xml.rels").decode()
        assert "TargetMode=\"External\"" not in rels
    assert visible not in str(resp.data)
    assert hidden not in str(resp.data)
    with app.app_context():
        details = [e.detail for e in AuditEvent.query.filter_by(event="report.export").all()
                   if "execution-summary-docx" in e.detail]
        assert details
        assert "rows=0" in details[-1]
        assert "charts=0" in details[-1]


def test_docx_builder_same_csv_numbers_and_rejected_images():
    import io
    from docx import Document
    from testorchestrator.reporting.exports import build_docx
    csv_body = (
        "case,rate,generated_at_utc,tz,report_type,truncated,max_rows,filters_json\n"
        "'=formula,50.0,2026-01-01T00:00:00+00:00,UTC,execution-summary,false,5000,{}\n"
    )
    data, meta = build_docx(
        "execution-summary", csv_body,
        {"title": "Unicode täst ✓", "filters": {"project_id": "p1"}},
        [_png_data_url()], "UTC", expected_charts=1)
    doc = Document(io.BytesIO(data))
    table = doc.tables[0]
    assert table.cell(1, 0).text == "'=formula"
    assert table.cell(1, 1).text == "50.0"
    assert meta["table"]["rows"][0]["rate"] == "50.0"
    assert len(doc.inline_shapes) == 1
    try:
        build_docx("execution-summary", csv_body, {"filters": {}},
                   ["data:image/svg+xml;base64,PHN2Zy8+"], "UTC", 1)
    except ValueError:
        pass
    else:
        raise AssertionError("SVG chart input accepted")


def test_export_ignores_client_supplied_chart_images(app, client, login_as):
    login_as("po")
    for endpoint in ("/reports/export/pdf", "/reports/export/docx",
                     "/reports/export/xlsx"):
        resp = client.post(endpoint, data={
            "report_type": "execution-summary", "days": "30",
            "chart_png": [_png_data_url()],
        })
        assert resp.status_code == 200, endpoint
        assert resp.data[:4] in (b"%PDF", b"PK")


def test_empty_report_scope_has_distinct_no_data_export_state(app, client, login_as):
    login_as("po")
    resp = client.post("/reports/export/docx", data={
        "report_type": "trends", "days": "1",
    })
    assert resp.status_code == 200
    import io
    from docx import Document
    doc = Document(io.BytesIO(resp.data))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "No chart data matches the selected report filters" in text
    assert "data table remains authoritative" in text
    # Each of the three trends chart slots is represented by a distinct
    # no-data image rather than being silently omitted.
    assert len(doc.inline_shapes) == 3
    xlsx_resp = client.post("/reports/export/xlsx", data={
        "report_type": "trends", "days": "1",
    })
    assert xlsx_resp.status_code == 200
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx_resp.data))
    assert len(wb["Charts"]._images) == 3
    assert not wb["Charts"]._charts


def test_report_xlsx_export_native_charts_audit_scope_and_csv_numbers(app, client, login_as):
    with app.app_context():
        p1 = Project(name="XlsxVisible")
        p2 = Project(name="XlsxHidden")
        db.session.add_all([p1, p2]); db.session.commit()
        _completed_execution_with_results(p1, Outcome.PASSED)
        _completed_execution_with_results(p2, Outcome.FAILED)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([p1.id]); db.session.commit()
    login_as("po")
    resp = client.post("/reports/export/xlsx", data={
        "report_type": "trends", "days": "30",
    })
    assert resp.status_code == 200
    assert resp.data.startswith(b"PK")
    assert "spreadsheetml.sheet" in resp.mimetype
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(resp.data))
    assert {"Metadata", "Report data", "Chart data", "Charts"} <= set(wb.sheetnames)
    data_ws = wb["Report data"]
    headers = [cell.value for cell in data_ws[1]]
    row = {header: data_ws.cell(2, pos + 1).value
           for pos, header in enumerate(headers)}
    assert row["logical_runs"] == "1"
    assert row["case_passed"] == "1"
    assert len(wb["Charts"]._charts) == 3
    assert not wb["Charts"]._images  # native charts do not need browser PNGs
    import zipfile
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        names = set(zf.namelist())
        assert not any(name.endswith("vbaProject.bin") for name in names)
        rel_text = "".join(zf.read(name).decode("utf-8", "ignore")
                           for name in names if name.endswith(".rels"))
        assert "TargetMode=\"External\"" not in rel_text
    csv_resp = client.get("/reports?report_type=trends&days=30&format=csv")
    from testorchestrator.reporting.exports import csv_table
    canonical = csv_table(csv_resp.data.decode())["rows"][0]
    assert row["logical_runs"] == canonical["logical_runs"]
    assert row["case_passed"] == canonical["case_passed"]
    with app.app_context():
        details = [e.detail for e in AuditEvent.query.filter_by(event="report.export").all()
                   if "trends-xlsx" in e.detail]
        assert details
        assert "rows=1" in details[-1]
        assert "native_charts=3" in details[-1]
        assert "chart_images=0" in details[-1]


def test_xlsx_builder_formula_escaping_same_numbers_and_png_fallback():
    import io
    import json
    from openpyxl import load_workbook
    from testorchestrator.charts import logical_outcome_trend
    from testorchestrator.reporting.exports import build_xlsx
    csv_body = (
        "case,rate,generated_at_utc,tz,report_type,truncated,max_rows,filters_json\n"
        "=formula,50.0,2026-01-01T00:00:00+00:00,UTC,execution-summary,false,5000,{}\n"
    )
    figures = {
        "native": logical_outcome_trend([
            {"day": "2026-01-01", "passed": 1, "failed": 0,
             "incomplete": 0, "none": 0}]),
        "heat": json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                            "layout": {"title": {"text": "Heatmap"}}}),
    }
    data, meta = build_xlsx(
        "execution-summary", csv_body,
        {"title": "Unicode täst ✓", "filters": {"project_id": "=bad"}},
        figures, {"heat": _png_data_url()}, "UTC", expected_charts=2)
    assert meta["table"]["rows"][0]["rate"] == "50.0"
    assert meta["native_charts"] == 1
    assert meta["embedded_chart_images"] == 1
    wb = load_workbook(io.BytesIO(data))
    data_ws = wb["Report data"]
    assert data_ws["A2"].value == "'=formula"
    assert data_ws["B2"].value == "50.0"
    assert len(wb["Charts"]._charts) == 1
    assert len(wb["Charts"]._images) == 1
    metadata_values = [cell.value for row in wb["Metadata"].iter_rows()
                       for cell in row if cell.value]
    assert any("=bad" in str(v) for v in metadata_values)


def test_xlsx_unsupported_chart_without_server_png_fails_explicitly():
    import json
    import pytest
    from testorchestrator.reporting.exports import build_xlsx
    csv_body = (
        "case,generated_at_utc,tz,report_type,truncated,max_rows,filters_json\n"
        "ok,2026-01-01T00:00:00+00:00,UTC,execution-summary,false,5000,{}\n"
    )
    figures = {"heat": json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                                   "layout": {}})}
    with pytest.raises(ValueError, match="chart representation mismatch"):
        build_xlsx("execution-summary", csv_body,
                   {"title": "No image", "filters": {}},
                   figures, [], "UTC", expected_charts=1)


def test_xlsx_heatmap_uses_server_rendered_png_fallback():
    import io
    import json
    from openpyxl import load_workbook
    from testorchestrator.reporting.chart_render import render_plotly_pngs
    from testorchestrator.reporting.exports import build_xlsx
    csv_body = (
        "case,generated_at_utc,tz,report_type,truncated,max_rows,filters_json\n"
        "ok,2026-01-01T00:00:00+00:00,UTC,execution-summary,false,5000,{}\n"
    )
    figures = {"heat": json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                                   "layout": {}})}
    rendered = render_plotly_pngs(figures)
    data, meta = build_xlsx("execution-summary", csv_body,
                            {"title": "Heatmap", "filters": {}},
                            figures, rendered, "UTC", expected_charts=1)
    assert meta["embedded_chart_images"] == 1
    assert meta["omitted_chart_images"] == 0
    wb = load_workbook(io.BytesIO(data))
    assert len(wb["Charts"]._images) == 1


def test_pdf_docx_xlsx_exports_use_same_canonical_csv_numbers():
    import io
    from docx import Document
    from openpyxl import load_workbook
    from testorchestrator.charts import logical_outcome_trend
    from testorchestrator.reporting.exports import (build_docx, build_pdf,
                                                    build_xlsx, csv_table)
    csv_body = (
        "day,logical_runs,case_passed,generated_at_utc,tz,report_type,truncated,max_rows,filters_json\n"
        "2026-01-01,7,42,2026-01-01T00:00:00+00:00,UTC,trends,false,5000,{}\n"
    )
    figures = {"outcomes": logical_outcome_trend([
        {"day": "2026-01-01", "passed": 7, "failed": 0,
         "incomplete": 0, "none": 0}])}
    report = {"title": "Cross format", "filters": {"days": "30"}}
    canonical = csv_table(csv_body)["rows"]
    from testorchestrator.reporting.chart_render import render_plotly_pngs
    rendered = render_plotly_pngs(figures)
    submissions = list(rendered.values())
    _pdf, pdf_meta = build_pdf("trends", csv_body, report, submissions, "UTC", 1)
    docx_bytes, docx_meta = build_docx("trends", csv_body, report, submissions, "UTC", 1)
    xlsx_bytes, xlsx_meta = build_xlsx("trends", csv_body, report, figures,
                                       rendered, "UTC", 1)
    assert pdf_meta["table"]["rows"] == canonical
    assert docx_meta["table"]["rows"] == canonical
    assert xlsx_meta["table"]["rows"] == canonical
    doc = Document(io.BytesIO(docx_bytes))
    assert doc.tables[0].cell(1, 1).text == "7"
    assert doc.tables[0].cell(1, 2).text == "42"
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Report data"]
    headers = [cell.value for cell in ws[1]]
    row = {header: ws.cell(2, pos + 1).value
           for pos, header in enumerate(headers)}
    assert row["logical_runs"] == canonical[0]["logical_runs"]
    assert row["case_passed"] == canonical[0]["case_passed"]


def test_scheduled_xlsx_generation_native_charts_download_and_ui(app, client, login_as):
    with app.app_context():
        project = Project(name="ScheduledXlsx")
        db.session.add(project); db.session.commit()
        _completed_execution_with_results(project, Outcome.PASSED)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([project.id]); db.session.commit()
    login_as("po")
    assert client.post("/reports/definitions/save", data={
        "definition_name": "xlsx sched", "scope": "private",
        "config_json": _definition_payload("trends", {"days": "30"})}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="xlsx sched").one(); rid = rd.id
    page = client.get(f"/reports/definitions/{rid}/edit")
    assert page.status_code == 200
    assert b"Scheduled generation" in page.data
    assert b"XLSX" in page.data
    assert b"native charts" in page.data
    assert client.post(f"/reports/definitions/{rid}/schedules/create", data={
        "interval_minutes": "15", "format": "xlsx"}).status_code == 302
    with app.app_context():
        from testorchestrator.reporting.scheduled import fire_due_report_schedules
        sched = ReportSchedule.query.filter_by(definition_id=rid).one()
        assert sched.format == "xlsx"
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit(); sid = sched.id
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).one()
        assert run.status == "complete"
        assert run.file_path.endswith(".xlsx")
        from flask import current_app
        from pathlib import Path
        payload = (Path(current_app.instance_path) / run.file_path).read_bytes()
        runid = run.id
    assert payload.startswith(b"PK")
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(payload))
    assert "Report data" in wb.sheetnames
    assert "Chart data" in wb.sheetnames
    assert len(wb["Charts"]._charts) == 3
    assert not wb["Charts"]._images
    resp = client.get(f"/reports/runs/{runid}/download")
    assert resp.status_code == 200
    assert "spreadsheetml.sheet" in resp.mimetype
    assert resp.headers["Content-Disposition"].endswith(".xlsx")


def test_scheduled_pdf_docx_include_server_rendered_charts(app, client, login_as):
    with app.app_context():
        project = Project(name="ScheduledPdfDocx")
        db.session.add(project); db.session.commit()
        _completed_execution_with_results(project, Outcome.PASSED)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([project.id]); db.session.commit()
    login_as("po")
    assert client.post("/reports/definitions/save", data={
        "definition_name": "pdfdocx sched", "scope": "private",
        "config_json": _definition_payload("trends", {"days": "30"})}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="pdfdocx sched").one(); rid = rd.id
    for output_format in ("pdf", "docx"):
        assert client.post(f"/reports/definitions/{rid}/schedules/create", data={
            "interval_minutes": "15", "format": output_format}).status_code == 302
    with app.app_context():
        from testorchestrator.reporting.scheduled import fire_due_report_schedules
        schedules = ReportSchedule.query.filter_by(definition_id=rid).all()
        assert {s.format for s in schedules} == {"pdf", "docx"}
        for sched in schedules:
            sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()
        assert fire_due_report_schedules() == 2
        runs = ReportRun.query.filter_by(definition_id=rid).all()
        assert len(runs) == 2
        payloads = {}
        for run in runs:
            assert run.status == "complete"
            assert not run.error_text
            from flask import current_app
            from pathlib import Path
            payloads[Path(run.file_path).suffix] = (
                Path(current_app.instance_path) / run.file_path).read_bytes(), run.id
    pdf_payload, pdf_run = payloads[".pdf"]
    docx_payload, docx_run = payloads[".docx"]
    assert pdf_payload.startswith(b"%PDF-")
    assert pdf_payload.count(b"/Subtype /Image") == 3
    import io
    import zipfile
    from docx import Document
    doc = Document(io.BytesIO(docx_payload))
    assert len(doc.inline_shapes) == 3
    with zipfile.ZipFile(io.BytesIO(docx_payload)) as zf:
        media = [name for name in zf.namelist() if name.startswith("word/media/")]
        assert len(media) == 3
    resp = client.get(f"/reports/runs/{pdf_run}/download")
    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    resp = client.get(f"/reports/runs/{docx_run}/download")
    assert resp.status_code == 200
    assert "wordprocessingml.document" in resp.mimetype


def test_scheduled_chart_rendering_failure_is_explicit(app, client, login_as, monkeypatch):
    import testorchestrator.reporting.chart_render as chart_render
    def _missing(figures):
        raise RuntimeError("synthetic renderer failure")
    monkeypatch.setattr(chart_render, "render_plotly_pngs", _missing)
    with app.app_context():
        project = Project(name="ScheduledRenderFailure")
        db.session.add(project); db.session.commit()
        _completed_execution_with_results(project, Outcome.PASSED)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([project.id]); db.session.commit()
    login_as("po")
    assert client.post("/reports/definitions/save", data={
        "definition_name": "render failure sched", "scope": "private",
        "config_json": _definition_payload("trends", {"days": "30"})}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="render failure sched").one(); rid = rd.id
    assert client.post(f"/reports/definitions/{rid}/schedules/create", data={
        "interval_minutes": "15", "format": "pdf"}).status_code == 302
    with app.app_context():
        from testorchestrator.reporting.scheduled import fire_due_report_schedules
        sched = ReportSchedule.query.filter_by(definition_id=rid).one()
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit(); sid = sched.id
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).one()
        assert run.status == "failed"
        assert "synthetic renderer failure" in run.error_text
        assert not run.file_path


def test_admin_health_has_no_optional_chart_rendering_section(app, client, login_as):
    login_as("admin")
    resp = client.get("/system/health")
    assert resp.status_code == 200
    assert b"Scheduled report chart rendering" not in resp.data
    assert b"Optional Kaleido package" not in resp.data
    assert b"Admin-installed Chrome/Chromium" not in resp.data
    assert b"chartless fallback" not in resp.data


def _custom_definition_payload(sections, filters=None):
    return json.dumps({
        "report_type": "custom",
        "filters": filters or {"days": "30"},
        "builder_sections": list(sections),
    })


def test_custom_report_builder_selection_saved_definition_and_scope(app, client, login_as):
    with app.app_context():
        visible = Project(name="BuilderVisible")
        hidden = Project(name="BuilderHidden")
        db.session.add_all([visible, hidden]); db.session.commit()
        visible_exec = _completed_execution_with_results(visible, Outcome.PASSED).id
        hidden_exec = _completed_execution_with_results(hidden, Outcome.FAILED).id
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([visible.id]); db.session.commit()
    login_as("po")
    url = ("/reports?report_type=custom&builder_section=summary-cards"
           "&builder_section=outcome-trend-chart&builder_section=trend-table")
    resp = client.get(url)
    assert resp.status_code == 200
    body = resp.data.decode()
    assert "Custom report builder" in body
    assert "Execution summary cards" in body
    assert "Outcome trend chart" in body
    assert "Daily trend rows" in body
    assert 'data-chart-key="custom__outcome_trend_chart"' in body
    assert "BuilderHidden" not in body
    assert hidden_exec[:8] not in body

    marker = 'name="config_json" value="'
    assert marker in body
    import html
    embedded = json.loads(html.unescape(body.split(marker, 1)[1].split('"', 1)[0]))
    assert embedded["report_type"] == "custom"
    assert embedded["builder_sections"] == [
        "summary-cards", "outcome-trend-chart", "trend-table"]

    assert client.post("/reports/definitions/save", data={
        "definition_name": "builder saved", "scope": "private",
        "config_json": json.dumps(embedded)}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="builder saved").one()
        assert rd.report_type == "custom"
        assert rd.config()["builder_sections"] == [
            "summary-cards", "outcome-trend-chart", "trend-table"]
        rid = rd.id
    resp = client.get(f"/reports/definitions/{rid}/apply")
    assert resp.status_code == 302
    loc = resp.headers["Location"]
    assert "report_type=custom" in loc
    assert loc.count("builder_section=") == 3
    page = client.get(loc)
    assert page.status_code == 200
    assert visible_exec[:8] not in page.data.decode()  # execution-table was not selected
    assert "50.0" in page.data.decode()


def test_custom_builder_rejects_unknown_and_admin_only_sections_for_non_admin(app, client, login_as):
    with app.app_context():
        project = Project(name="BuilderDenied")
        db.session.add(project); db.session.commit()
        _completed_execution_with_results(project, Outcome.PASSED)
        tester = User.query.filter_by(username="tester").one()
        tester.set_assigned_projects([project.id]); db.session.commit()
    login_as("tester")
    resp = client.get("/reports?report_type=custom"
                      "&builder_section=trend-table"
                      "&builder_section=audit-events-table"
                      "&builder_section=no-such-section")
    assert resp.status_code == 200
    body = resp.data.decode()
    assert "Ignored builder sections" in body
    assert "no-such-section" in body
    assert "audit-events-table (admin only)" in body
    assert "Daily trend rows" in body
    assert "Audit event rows" not in body
    csv_resp = client.get("/reports?report_type=custom&format=csv"
                          "&builder_section=trend-table"
                          "&builder_section=audit-events-table")
    text = csv_resp.data.decode()
    assert "audit_id" not in text
    assert "trend-table" in text


def test_custom_report_csv_pdf_docx_xlsx_share_canonical_rows(app, client, login_as):
    with app.app_context():
        project = Project(name="BuilderExport")
        db.session.add(project); db.session.commit()
        _completed_execution_with_results(project, Outcome.PASSED)
    login_as("admin")
    from werkzeug.datastructures import MultiDict
    form = MultiDict([
        ("report_type", "custom"), ("days", "30"),
        ("builder_section", "outcome-trend-chart"),
        ("builder_section", "trend-table"),
    ])
    csv_resp = client.get("/reports?report_type=custom&days=30&format=csv"
                          "&builder_section=outcome-trend-chart"
                          "&builder_section=trend-table")
    assert csv_resp.status_code == 200
    text = csv_resp.data.decode()
    assert text.startswith("section,")
    assert "outcome-trend-chart" in text
    assert "trend-table" in text
    from testorchestrator.reporting.exports import csv_table
    canonical = csv_table(text)
    assert canonical["row_count"] == 2
    assert "selected_sections_json" not in canonical["headers"]
    assert canonical["metadata"]["selected_sections_json"]
    assert {row["section"] for row in canonical["rows"]} == {
        "outcome-trend-chart", "trend-table"}
    assert all(row["logical_runs"] == "1" for row in canonical["rows"])

    pdf = client.post("/reports/export/pdf", data=form)
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF-")
    docx = client.post("/reports/export/docx", data=form)
    assert docx.status_code == 200
    assert docx.data.startswith(b"PK")
    xlsx = client.post("/reports/export/xlsx", data=form)
    assert xlsx.status_code == 200
    assert xlsx.data.startswith(b"PK")
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx.data))
    assert "Report data" in wb.sheetnames
    ws = wb["Report data"]
    headers = [cell.value for cell in ws[1]]
    rows = [{header: ws.cell(r, pos + 1).value
             for pos, header in enumerate(headers)}
            for r in range(2, 4)]
    assert [row["logical_runs"] for row in rows] == ["1", "1"]
    assert len(wb["Charts"]._charts) == 1
    with app.app_context():
        details = [e.detail for e in AuditEvent.query.filter_by(event="report.export").all()]
        assert any("custom-pdf" in detail for detail in details)
        assert any("custom-docx" in detail for detail in details)
        assert any("custom-xlsx" in detail for detail in details)


def test_scheduled_custom_xlsx_generation_uses_saved_builder_sections(app, client, login_as):
    with app.app_context():
        project = Project(name="BuilderScheduled")
        db.session.add(project); db.session.commit()
        _completed_execution_with_results(project, Outcome.PASSED)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([project.id]); db.session.commit()
    login_as("po")
    payload = _custom_definition_payload(
        ["outcome-trend-chart", "trend-table"], {"days": "30"})
    assert client.post("/reports/definitions/save", data={
        "definition_name": "custom sched", "scope": "private",
        "config_json": payload}).status_code == 302
    with app.app_context():
        rd = ReportDefinition.query.filter_by(name="custom sched").one(); rid = rd.id
    assert client.post(f"/reports/definitions/{rid}/schedules/create", data={
        "interval_minutes": "15", "format": "xlsx"}).status_code == 302
    with app.app_context():
        from testorchestrator.reporting.scheduled import fire_due_report_schedules
        sched = ReportSchedule.query.filter_by(definition_id=rid).one()
        sched.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit(); sid = sched.id
        assert fire_due_report_schedules() == 1
        run = ReportRun.query.filter_by(schedule_id=sid).one()
        assert run.status == "complete"
        assert run.file_path.endswith(".xlsx")
        from flask import current_app
        from pathlib import Path
        payload_bytes = (Path(current_app.instance_path) / run.file_path).read_bytes()
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(payload_bytes))
    ws = wb["Report data"]
    headers = [cell.value for cell in ws[1]]
    assert "section" in headers
    assert "logical_runs" in headers
    assert ws.max_row == 3
    assert len(wb["Charts"]._charts) == 1


def test_missing_export_dependency_returns_clean_503_not_500(app, client, login_as, monkeypatch):
    """Owner requirement: a missing export dependency (e.g. Pillow absent
    from a broken install) must produce a clear actionable error, never an
    opaque 500."""
    import builtins
    import sys as _sys
    # ensure the lazy import inside the route really re-executes regardless
    # of test ordering in a full-suite run
    for mod in [m for m in list(_sys.modules)
                if m == "testorchestrator.reporting.exports"
                or m.startswith("PIL") or m in ("fpdf", "docx", "openpyxl")]:
        monkeypatch.delitem(_sys.modules, mod)
    real_import = builtins.__import__

    def blocking_import(name, *args, **kwargs):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("No module named 'PIL'")
        return real_import(name, *args, **kwargs)

    login_as("admin")
    monkeypatch.setattr(builtins, "__import__", blocking_import)
    for fmt in ("pdf", "docx", "xlsx"):
        resp = client.post(f"/reports/export/{fmt}", data={
            "report_type": "execution-summary", "days": "30"})
        assert resp.status_code == 503, (fmt, resp.status_code)
        assert resp.status_code != 500
        assert b"dependency" in resp.data.lower() or b"unavailable" in resp.data.lower()
