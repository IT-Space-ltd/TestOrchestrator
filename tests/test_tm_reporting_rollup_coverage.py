"""Behavioral coverage for incremental report-run rollup maintenance."""

import json
from datetime import datetime, timedelta, timezone

from testorchestrator.execution import (CaseStatus, Execution, ExecutionState,
                                        Outcome, Project, TestResult)
from testorchestrator.extensions import db
from testorchestrator.models import ReportRunRollup
from testorchestrator.reporting import rollup


SOURCE_TARGET = "source_target"
FRAMEWORK = "framework"
PYTEST = "pytest"
RETRY_OF = "retry_of"
ATTEMPT = "attempt"
TESTER = "tester"
PASSED = "passed"
FAILED = "failed"
ERROR = "error"
SKIPPED = "skipped"
KATALON = "katalon"
CORRUPT_WATERMARK = "corrupt-watermark"


def execution_with_snapshot(snapshot=None, **overrides):
    values = {
        "project_id": "project-1",
        "created_by": TESTER,
        "state": ExecutionState.COMPLETED,
        "outcome": Outcome.PASSED,
        "snapshot_json": json.dumps(snapshot or {}),
    }
    values.update(overrides)
    return Execution(**values)


def add_project(name="Rollup coverage"):
    project = Project(name=name)
    db.session.add(project)
    db.session.flush()
    return project


def add_execution(project, when, *, outcome=Outcome.PASSED,
                  state=ExecutionState.COMPLETED, retry_of="", attempt=1,
                  role="", started=True, finished=True, snapshot=None,
                  parent_id=None):
    snap = {SOURCE_TARGET: {FRAMEWORK: PYTEST}}
    if snapshot is not None:
        snap = snapshot
    if retry_of:
        snap[RETRY_OF] = retry_of
        snap[ATTEMPT] = attempt
    execution = Execution(
        project_id=project.id, outcome=outcome, state=state,
        created_at=when, started_at=when if started else None,
        finished_at=when if finished else None, created_by=TESTER,
        role=role, parent_id=parent_id, snapshot_json=json.dumps(snap))
    db.session.add(execution)
    db.session.flush()
    return execution


def test_enum_value_unwraps_enums_and_preserves_plain_values():
    assert rollup._enum_value(Outcome.INCOMPLETE) == "incomplete"
    assert rollup._enum_value("legacy-value") == "legacy-value"
    assert rollup._enum_value(None) is None


def test_snapshot_framework_truncates_explicit_values_and_uses_source_markers():
    explicit = execution_with_snapshot({
        SOURCE_TARGET: {FRAMEWORK: "a-framework-name-that-is-too-long"}})
    legacy_target = execution_with_snapshot({
        SOURCE_TARGET: {"binding_id": "binding", "kind": "suite",
                        "path": "Test Suites/main.ts"}})
    execution_suite = execution_with_snapshot({}, suite_id="suite-1")
    snapshot_suite = execution_with_snapshot({"suite_id": "suite-2"})
    unattributed = execution_with_snapshot({})

    assert rollup._snapshot_framework(explicit) == "a-framework-name-tha"
    assert rollup._snapshot_framework(legacy_target) == KATALON
    assert rollup._snapshot_framework(execution_suite) == KATALON
    assert rollup._snapshot_framework(snapshot_suite) == KATALON
    assert rollup._snapshot_framework(unattributed) == "unknown"


def test_chain_members_resolves_retry_graph_and_cycles_without_duplicates(app):
    with app.app_context():
        project = add_project()
        now = datetime.now(timezone.utc)
        head = add_execution(project, now - timedelta(hours=3))
        retry = add_execution(project, now - timedelta(hours=2),
                              retry_of=head.id, attempt=2)
        final = add_execution(project, now - timedelta(hours=1),
                              retry_of=retry.id, attempt=3)
        db.session.commit()

        root, members = rollup._chain_members(retry)
        assert root.id == head.id
        assert {member.id for member in members} == {head.id, retry.id, final.id}
        assert len(members) == 3

        # Corrupted historical snapshots must not make refresh loop forever:
        # a retry cycle is cycle-guarded and each execution is collected once.
        head.snapshot_json = json.dumps({
            SOURCE_TARGET: {FRAMEWORK: PYTEST},
            RETRY_OF: final.id,
            ATTEMPT: 4,
        })
        db.session.flush()
        cycle_root, cycle_members = rollup._chain_members(final)
        assert cycle_root.id in {head.id, retry.id, final.id}
        assert sorted(member.id for member in cycle_members) == sorted(
            [head.id, retry.id, final.id])
        assert len({member.id for member in cycle_members}) == len(cycle_members)


def test_attempt_uses_numeric_snapshot_values_and_defaults_malformed_values():
    assert rollup._attempt(execution_with_snapshot({ATTEMPT: "4"})) == 4
    assert rollup._attempt(execution_with_snapshot({ATTEMPT: 3})) == 3
    assert rollup._attempt(execution_with_snapshot({ATTEMPT: "bad"})) == 1
    assert rollup._attempt(execution_with_snapshot({ATTEMPT: ["bad"]})) == 1
    assert rollup._attempt(execution_with_snapshot({})) == 1


def test_rollup_result_sources_include_only_same_project_parent_units(app):
    with app.app_context():
        project = add_project()
        other = add_project("Other rollup project")
        now = datetime.now(timezone.utc)
        parent = add_execution(project, now, role="parent")
        same_unit = add_execution(project, now, role="unit", parent_id=parent.id)
        other_unit = add_execution(other, now, role="unit", parent_id=parent.id)
        ordinary = add_execution(project, now)
        db.session.commit()

        parent_sources = rollup._rollup_result_sources(parent)
        assert {source.id for source in parent_sources} == {parent.id, same_unit.id}
        assert other_unit.id not in {source.id for source in parent_sources}
        assert [source.id for source in rollup._rollup_result_sources(ordinary)] == [ordinary.id]


def test_rollup_case_counts_empty_and_grouped_status_totals(app):
    with app.app_context():
        assert rollup._rollup_case_counts([]) == {
            PASSED: 0, FAILED: 0, ERROR: 0, SKIPPED: 0}

        project = add_project()
        execution = add_execution(project, datetime.now(timezone.utc))
        db.session.add_all([
            TestResult(execution_id=execution.id, case_name="pass-1",
                       status=CaseStatus.PASSED),
            TestResult(execution_id=execution.id, case_name="pass-2",
                       status=CaseStatus.PASSED),
            TestResult(execution_id=execution.id, case_name="fail",
                       status=CaseStatus.FAILED),
            TestResult(execution_id=execution.id, case_name="error-case",
                       status=CaseStatus.ERROR),
            TestResult(execution_id=execution.id, case_name="skip",
                       status=CaseStatus.SKIPPED),
        ])
        db.session.commit()

        assert rollup._rollup_case_counts([execution]) == {
            PASSED: 2, FAILED: 1, ERROR: 1, SKIPPED: 1}


def test_execution_duration_requires_bounds_normalizes_naive_and_rejects_negative():
    aware_start = datetime(2026, 1, 2, 10, 0, tzinfo=timezone.utc)
    aware_end = aware_start + timedelta(seconds=90)
    naive_start = datetime(2026, 1, 2, 10, 0)
    naive_end = datetime(2026, 1, 2, 10, 1, 30)

    missing = execution_with_snapshot({}, started_at=None, finished_at=aware_end)
    assert rollup._execution_duration_seconds(missing) is None
    missing_finish = execution_with_snapshot({}, started_at=aware_start,
                                             finished_at=None)
    assert rollup._execution_duration_seconds(missing_finish) is None

    aware = execution_with_snapshot({}, started_at=aware_start,
                                    finished_at=aware_end)
    assert rollup._execution_duration_seconds(aware) == 90
    naive = execution_with_snapshot({}, started_at=naive_start,
                                    finished_at=naive_end)
    assert rollup._execution_duration_seconds(naive) == 90
    mixed_start = execution_with_snapshot({}, started_at=naive_start,
                                          finished_at=aware_end)
    assert rollup._execution_duration_seconds(mixed_start) == 90
    mixed_finish = execution_with_snapshot({}, started_at=aware_start,
                                           finished_at=naive_end)
    assert rollup._execution_duration_seconds(mixed_finish) == 90
    negative = execution_with_snapshot({}, started_at=aware_end,
                                       finished_at=aware_start)
    assert rollup._execution_duration_seconds(negative) is None


def test_recompute_chain_deletes_stale_rows_and_upserts_final_retry_state(app):
    with app.app_context():
        project = add_project()
        now = datetime.now(timezone.utc)
        unit = add_execution(project, now, role="unit")
        assert rollup._recompute_chain(unit, [unit]) == 0
        assert ReportRunRollup.query.count() == 0

        running = add_execution(project, now, state=ExecutionState.RUNNING,
                                outcome=Outcome.NONE, finished=False)
        stale = ReportRunRollup(
            head_id=running.id, project_id=project.id, framework=PYTEST,
            final_execution_id=running.id, finished_at=now, outcome=PASSED)
        db.session.add(stale)
        db.session.flush()
        assert rollup._recompute_chain(running, [running]) == 0
        assert ReportRunRollup.query.filter_by(head_id=running.id).count() == 0

        head = add_execution(project, now - timedelta(hours=3),
                             outcome=Outcome.FAILED)
        retry = add_execution(project, now - timedelta(hours=2),
                              outcome=Outcome.PASSED, retry_of=head.id,
                              attempt=2)
        db.session.add(TestResult(execution_id=retry.id, case_name="case",
                                  status=CaseStatus.PASSED))
        db.session.flush()

        assert rollup._recompute_chain(head, [retry, head]) == 1
        row = ReportRunRollup.query.filter_by(head_id=head.id).one()
        assert row.final_execution_id == retry.id
        assert row.outcome == PASSED
        assert row.case_passed == 1
        assert row.duration_s == 0

        retry.outcome = Outcome.FAILED
        db.session.add(TestResult(execution_id=retry.id, case_name="case-2",
                                  status=CaseStatus.FAILED))
        db.session.flush()
        assert rollup._recompute_chain(head, [retry, head]) == 1
        updated = ReportRunRollup.query.filter_by(head_id=head.id).one()
        assert updated.id == row.id
        assert updated.outcome == FAILED
        assert updated.case_passed == 1
        assert updated.case_failed == 1
        assert ReportRunRollup.query.count() == 1


def test_rewind_watermark_noops_and_inclusive_older_or_equal_rewind(app):
    with app.app_context():
        from testorchestrator import settings as settings_mod
        now = datetime.now(timezone.utc)

        rollup.rewind_watermark_for(None)
        assert not settings_mod.get(rollup.WATERMARK_KEY, "")

        rollup.rewind_watermark_for(now - timedelta(hours=1))
        assert not settings_mod.get(rollup.WATERMARK_KEY, "")

        settings_mod.set(rollup.WATERMARK_KEY, "not-a-date")
        db.session.commit()
        rollup.rewind_watermark_for(now - timedelta(hours=1))
        assert settings_mod.get(rollup.WATERMARK_KEY, "") == "not-a-date"

        watermark = now.isoformat()
        settings_mod.set(rollup.WATERMARK_KEY, watermark)
        settings_mod.set(rollup.WATERMARK_ID_KEY, "abc123")
        db.session.commit()
        rollup.rewind_watermark_for(now + timedelta(minutes=1))
        assert settings_mod.get(rollup.WATERMARK_KEY, "") == watermark
        assert settings_mod.get(rollup.WATERMARK_ID_KEY, "") == "abc123"

        rollup.rewind_watermark_for(now)
        assert settings_mod.get(rollup.WATERMARK_KEY, "") == now.isoformat()
        assert settings_mod.get(rollup.WATERMARK_ID_KEY, "") == ""

        rollup.rewind_watermark_for(now - timedelta(minutes=1))
        assert settings_mod.get(rollup.WATERMARK_KEY, "") == (
            now - timedelta(minutes=1)).isoformat()


def test_rewind_watermark_compares_mixed_naive_and_aware_database_times(app):
    with app.app_context():
        from testorchestrator import settings as settings_mod
        aware = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)
        naive = datetime(2026, 1, 2, 12, 0)

        settings_mod.set(rollup.WATERMARK_KEY, aware.isoformat())
        db.session.commit()
        rollup.rewind_watermark_for(naive - timedelta(minutes=5))
        assert settings_mod.get(rollup.WATERMARK_KEY, "") == (
            naive - timedelta(minutes=5)).isoformat()

        settings_mod.set(rollup.WATERMARK_KEY, naive.isoformat())
        db.session.commit()
        rollup.rewind_watermark_for(aware + timedelta(minutes=5))
        assert settings_mod.get(rollup.WATERMARK_KEY, "") == naive.isoformat()

        rollup.rewind_watermark_for(aware - timedelta(minutes=5))
        stored = datetime.fromisoformat(settings_mod.get(rollup.WATERMARK_KEY, ""))
        if stored.tzinfo is None:
            stored = stored.replace(tzinfo=timezone.utc)
        assert stored == aware - timedelta(minutes=5)


def test_refresh_rollups_deduplicates_chains_rebuilds_corrupt_watermark(app):
    with app.app_context():
        from testorchestrator import settings as settings_mod
        assert rollup.refresh_report_rollups() == 0

        project = add_project()
        now = datetime.now(timezone.utc)
        head = add_execution(project, now - timedelta(hours=3),
                             outcome=Outcome.FAILED)
        retry = add_execution(project, now - timedelta(hours=2),
                              outcome=Outcome.PASSED, retry_of=head.id,
                              attempt=2)
        separate = add_execution(project, now - timedelta(hours=1),
                                 outcome=Outcome.INCOMPLETE)
        db.session.commit()

        assert rollup.refresh_report_rollups(batch_size=10) == 3
        assert ReportRunRollup.query.count() == 2
        rows = {row.head_id: row for row in ReportRunRollup.query.all()}
        assert rows[head.id].final_execution_id == retry.id
        assert rows[separate.id].final_execution_id == separate.id
        assert rollup.refresh_report_rollups(batch_size=10) == 0

        settings_mod.set(rollup.WATERMARK_KEY, CORRUPT_WATERMARK)
        db.session.commit()
        assert rollup.refresh_report_rollups(batch_size=10) == 3
        assert ReportRunRollup.query.count() == 2
        assert settings_mod.get(rollup.WATERMARK_KEY, "") != CORRUPT_WATERMARK


def test_refresh_rollups_same_timestamp_batch_cut_uses_id_boundary(app):
    with app.app_context():
        project = add_project()
        when = datetime.now(timezone.utc) - timedelta(hours=1)
        first = add_execution(project, when)
        second = add_execution(project, when, outcome=Outcome.FAILED)
        db.session.commit()
        ordered = sorted([first, second], key=lambda execution: execution.id)

        assert rollup.refresh_report_rollups(batch_size=1) == 1
        assert ReportRunRollup.query.count() == 1
        assert ReportRunRollup.query.one().head_id == ordered[0].id
        assert rollup.refresh_report_rollups(batch_size=1) == 1
        assert {row.head_id for row in ReportRunRollup.query.all()} == {
            first.id, second.id}
        assert rollup.refresh_report_rollups(batch_size=1) == 0


def test_ensure_rollup_current_reports_caught_up_backlog_and_failure(app, monkeypatch):
    with app.app_context():
        assert rollup.ensure_rollup_current(max_rounds=1) is True

        project = add_project()
        add_execution(project, datetime.now(timezone.utc))
        db.session.commit()
        assert rollup.ensure_rollup_current(max_rounds=1) is False
        assert rollup.ensure_rollup_current() is True

        def raising_refresh():
            raise RuntimeError("database unavailable")

        monkeypatch.setattr(rollup, "refresh_report_rollups", raising_refresh)
        assert rollup.ensure_rollup_current() is False
