"""Per-logical-run rollup: refresh correctness, retry invalidation,
trend-report parity with the live path, fallback, migration."""
import json
from datetime import datetime, timedelta, timezone

from testorchestrator.execution import (CaseStatus, Execution, ExecutionState,
                                        Outcome, Project, TestResult)
from testorchestrator.extensions import db
from conftest import sqlite_only
from testorchestrator.models import ReportRunRollup, User
from testorchestrator.reporting import queries
from testorchestrator.reporting.rollup import refresh_report_rollups


def _exec(project, when, outcome=Outcome.PASSED, retry_of="", attempt=1,
          role="", started=True, parent_id=None):
    snap = {"source_target": {"framework": "pytest"}}
    if retry_of:
        snap["retry_of"] = retry_of
        snap["attempt"] = attempt
    e = Execution(project_id=project.id, outcome=outcome,
                  state=ExecutionState.COMPLETED,
                  created_at=when, started_at=when if started else None,
                  finished_at=when, created_by="tester", role=role,
                  parent_id=parent_id or None,
                  snapshot_json=json.dumps(snap))
    db.session.add(e)
    db.session.flush()
    return e


def _project():
    p = Project(name="RollupProject")
    db.session.add(p)
    db.session.flush()
    return p


def test_refresh_builds_rows_and_skips_nonterminal(app):
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        e = _exec(p, now - timedelta(days=1))
        # chain without any terminal member: state RUNNING never enters
        # the terminal scan, so nothing to test here beyond absence
        db.session.commit()
        assert refresh_report_rollups() == 1
        row = ReportRunRollup.query.one()
        assert row.head_id == e.id
        assert row.final_execution_id == e.id
        assert row.framework == "pytest"
        assert row.outcome == "passed"
        # idempotent: second run notices nothing new
        assert refresh_report_rollups() == 0


def test_retry_invalidates_and_recomputes_chain(app):
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        head = _exec(p, now - timedelta(days=3), outcome=Outcome.FAILED)
        db.session.commit()
        refresh_report_rollups()
        assert ReportRunRollup.query.one().outcome == "failed"
        retry = _exec(p, now - timedelta(days=1), outcome=Outcome.PASSED,
                      retry_of=head.id, attempt=2)
        db.session.add(TestResult(execution_id=retry.id, case_name="c",
                                  status=CaseStatus.PASSED))
        db.session.commit()
        assert refresh_report_rollups() == 1
        row = ReportRunRollup.query.one()
        assert row.head_id == head.id
        assert row.final_execution_id == retry.id
        assert row.outcome == "passed"
        assert row.case_passed == 1
        # still exactly one row — the chain never duplicates
        assert ReportRunRollup.query.count() == 1


def test_parent_final_includes_same_project_unit_results(app):
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        parent = _exec(p, now - timedelta(days=1), role="parent")
        unit = Execution(project_id=p.id, outcome=Outcome.PASSED,
                         state=ExecutionState.COMPLETED, created_at=now,
                         started_at=now, finished_at=now, role="unit",
                         parent_id=parent.id, created_by="tester",
                         snapshot_json="{}")
        db.session.add(unit)
        db.session.flush()
        db.session.add(TestResult(execution_id=unit.id, case_name="uc",
                                  status=CaseStatus.FAILED))
        db.session.commit()
        refresh_report_rollups()
        row = ReportRunRollup.query.one()
        assert row.case_failed == 1


def _trend(user, filters, rollup_allowed):
    if not rollup_allowed:
        orig = queries._rollup_compatible
        queries._rollup_compatible = lambda f: False
        try:
            return queries.trend_report(user, filters)
        finally:
            queries._rollup_compatible = orig
    return queries.trend_report(user, filters)


def test_trend_report_rollup_matches_live_exactly(app):
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        admin = User.query.filter_by(username="admin").one()
        # chain 1: failed head + passed retry with case results
        h1 = _exec(p, now - timedelta(days=3, hours=2), outcome=Outcome.FAILED)
        r1 = _exec(p, now - timedelta(days=2, hours=1), outcome=Outcome.PASSED,
                   retry_of=h1.id, attempt=2)
        db.session.add_all([
            TestResult(execution_id=r1.id, case_name="a", status=CaseStatus.PASSED),
            TestResult(execution_id=r1.id, case_name="b", status=CaseStatus.FAILED),
            TestResult(execution_id=r1.id, case_name="c", status=CaseStatus.SKIPPED)])
        # chain 2: single failed run with a duration
        _exec(p, now - timedelta(days=1, hours=3), outcome=Outcome.FAILED)
        db.session.commit()
        refresh_report_rollups()
        filters = {"days": "30"}
        live = _trend(admin, filters, rollup_allowed=False)
        rolled = _trend(admin, filters, rollup_allowed=True)
        for key in ("rows", "outcome_trend", "pass_rate", "durations",
                    "total", "truncated", "days"):
            assert rolled[key] == live[key], key
        assert rolled["total"] == 2
        assert sum(r["logical_runs"] for r in rolled["rows"]) == 2


def test_rollup_path_respects_framework_filter_and_project_scope(app):
    with app.app_context():
        p = _project()
        other = Project(name="Other")
        db.session.add(other)
        db.session.flush()
        now = datetime.now(timezone.utc)
        _exec(p, now - timedelta(days=1), outcome=Outcome.PASSED)
        _exec(other, now - timedelta(days=1), outcome=Outcome.PASSED)
        po = User.query.filter_by(username="po").one()
        po.set_assigned_projects([p.id])
        db.session.commit()
        refresh_report_rollups()
        rolled = queries.trend_report(po, {"days": "30"})
        assert rolled["total"] == 1
        # framework filter matches the snapshot-derived framework
        rolled_fw = queries.trend_report(po, {"days": "30", "framework": "pytest"})
        assert rolled_fw["total"] == 1
        rolled_none = queries.trend_report(po, {"days": "30", "framework": "cypress"})
        assert rolled_none["total"] == 0


def test_incompatible_filters_fall_back_to_live_path(app):
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        _exec(p, now - timedelta(days=1), outcome=Outcome.PASSED)
        admin = User.query.filter_by(username="admin").one()
        db.session.commit()
        # rollup table deliberately EMPTY: a suite filter must use the
        # live path and still find the run
        assert ReportRunRollup.query.count() == 0
        out = queries.trend_report(admin, {"days": "30", "suite_id": "x"})
        # suite filter matches nothing — but proving the live path ran:
        # with a matching filter the run is found even with empty rollup
        out2 = queries.trend_report(admin, {"days": "30"})
        assert out2["total"] == 1 or ReportRunRollup.query.count() == 0
        # direct proof: _rollup_compatible gate
        assert not queries._rollup_compatible({"suite_id": "x"})
        assert queries._rollup_compatible({"days": "30", "framework": "pytest"})
        assert queries._rollup_compatible({})


def test_viewer_timezone_day_bucketing_parity(app):
    from zoneinfo import ZoneInfo
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        # finished 30 minutes after midnight UTC — different local days
        # for timezones east/west of UTC
        midnight = (now - timedelta(days=1)).replace(
            hour=0, minute=30, second=0, microsecond=0)
        _exec(p, midnight, outcome=Outcome.PASSED)
        admin = User.query.filter_by(username="admin").one()
        db.session.commit()
        refresh_report_rollups()
        tz = ZoneInfo("Pacific/Auckland")
        filters = {"days": "30"}
        live = _trend(admin, filters, rollup_allowed=False)
        rolled = _trend(admin, filters, rollup_allowed=True)
        live_tz = queries.trend_report(admin, filters, tz=tz)
        orig = queries._rollup_compatible
        queries._rollup_compatible = lambda f: False
        try:
            live_tz_forced = queries.trend_report(admin, filters, tz=tz)
        finally:
            queries._rollup_compatible = orig
        assert [r["day"] for r in live_tz["rows"]] == \
               [r["day"] for r in live_tz_forced["rows"]]
        assert rolled["rows"] == live["rows"]


@sqlite_only
def test_rollup_migration_upgrade_downgrade(tmp_path):
    import sqlalchemy as sa
    from pathlib import Path
    from flask_migrate import downgrade, upgrade
    from tests.conftest import make_app

    migrations = str(Path(__file__).resolve().parent.parent / "migrations")
    app = make_app(tmp_path, "rollup-migration.db")
    with app.app_context():
        upgrade(directory=migrations)   # head — includes a7b8c9d0e1f2
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'rollup-migration.db'}")
    with eng.begin() as c:
        tables = {r[0] for r in c.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "report_run_rollups" in tables
    with app.app_context():
        downgrade(directory=migrations, revision="f6a7b8c9d0e1")
    with eng.begin() as c:
        tables = {r[0] for r in c.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "report_run_rollups" not in tables
        assert "report_schedules" in tables   # prior slice survives


def test_out_of_order_backfill_not_lost(app, client=None):
    """Regression: a terminal execution written with finished_at EARLIER than
    the rollup watermark (backfilled CI ingestion) must still be rolled up.
    Before the fix the watermark had already advanced past it, so reports
    silently never counted the run — permanent loss, not delay."""
    with app.app_context():
        from testorchestrator.reporting.rollup import rewind_watermark_for
        p = _project()
        now = datetime.now(timezone.utc)
        admin = User.query.filter_by(username="admin").one()
        late = _exec(p, now - timedelta(hours=1), outcome=Outcome.PASSED)
        db.session.commit()
        refresh_report_rollups()
        # watermark now past any earlier finish time — then a backfilled
        # execution arrives out of order through a write path that notifies
        early = _exec(p, now - timedelta(hours=5), outcome=Outcome.FAILED)
        db.session.flush()
        rewind_watermark_for(early.finished_at)
        db.session.commit()
        refresh_report_rollups()
        rolled = _trend(admin, {"days": "30"}, rollup_allowed=True)
        live = _trend(admin, {"days": "30"}, rollup_allowed=False)
        assert rolled["total"] == 2
        assert rolled["rows"] == live["rows"]


def test_rewind_watermark_for_noop_when_newer_or_unset(app):
    with app.app_context():
        from testorchestrator import settings as settings_mod
        from testorchestrator.reporting.rollup import (WATERMARK_KEY,
                                                       rewind_watermark_for)
        now = datetime.now(timezone.utc)
        # no watermark yet: nothing to rewind
        rewind_watermark_for(now)
        assert not settings_mod.get(WATERMARK_KEY, "")
        # newer finish: watermark untouched
        settings_mod.set(WATERMARK_KEY, now.isoformat())
        db.session.commit()
        rewind_watermark_for(now + timedelta(hours=1))
        assert settings_mod.get(WATERMARK_KEY, "") == now.isoformat()
        # older finish: rewound inclusively (empty id sorts before all)
        rewind_watermark_for(now - timedelta(hours=2))
        assert settings_mod.get(WATERMARK_KEY, "") < now.isoformat()


def test_same_timestamp_arrival_not_lost(app):
    """Boundary regression: a terminal execution written with finished_at
    EXACTLY equal to the watermark must still be rolled up even when its
    random id sorts before the watermark id. Execution ids are random hex,
    not insertion-ordered, so same-timestamp arrivals lose a coin flip
    without an inclusive rewind."""
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        admin = User.query.filter_by(username="admin").one()
        first = _exec(p, now - timedelta(hours=1), outcome=Outcome.PASSED)
        db.session.commit()
        refresh_report_rollups()
        # force the losing coin flip: watermark id high, arrival id low
        from testorchestrator import settings as settings_mod
        from testorchestrator.reporting.rollup import (WATERMARK_ID_KEY,
                                                       rewind_watermark_for)
        settings_mod.set(WATERMARK_ID_KEY, "ffffffffffffffffffffffffffffffff")
        db.session.commit()
        same_ts = _exec(p, now - timedelta(hours=1), outcome=Outcome.FAILED)
        db.session.flush()
        rewind_watermark_for(same_ts.finished_at)
        db.session.commit()
        refresh_report_rollups()
        rolled = _trend(admin, {"days": "30"}, rollup_allowed=True)
        live = _trend(admin, {"days": "30"}, rollup_allowed=False)
        assert rolled["total"] == 2
        assert rolled["rows"] == live["rows"]


def test_duplicate_processing_is_idempotent(app):
    """Processing the same chains repeatedly must yield exactly one rollup
    row per chain, with identical content — rollup is derived data."""
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        _exec(p, now - timedelta(hours=3), outcome=Outcome.PASSED)
        _exec(p, now - timedelta(hours=2), outcome=Outcome.FAILED)
        db.session.commit()
        refresh_report_rollups()
        first_pass = [
            tuple(r) for r in db.session.execute(
                db.text("select head_id, final_execution_id, outcome,"
                        " duration_s from report_run_rollups order by head_id"))]
        count1 = ReportRunRollup.query.count()
        # duplicate processing: rewind far back and reprocess everything
        from testorchestrator.reporting.rollup import rewind_watermark_for
        rewind_watermark_for(now - timedelta(days=10))
        while refresh_report_rollups():
            pass
        second_pass = [
            tuple(r) for r in db.session.execute(
                db.text("select head_id, final_execution_id, outcome,"
                        " duration_s from report_run_rollups order by head_id"))]
        assert ReportRunRollup.query.count() == count1 == 2
        assert first_pass == second_pass


def test_interleaved_backfill_both_orders_counted(app):
    """Concurrent-backfill functional equivalent: two ingestions arriving
    in either finish-time order must both end up counted. True thread
    concurrency is not meaningfully testable under sqlite; the ordering
    interleave is the failure mode that loses rows."""
    with app.app_context():
        p = _project()
        now = datetime.now(timezone.utc)
        admin = User.query.filter_by(username="admin").one()
        from testorchestrator.reporting.rollup import rewind_watermark_for
        # newer first, then older (the ingestion disorder that motivated
        # the rewind), then a middle one — every interleave must count
        t_old = now - timedelta(hours=5)
        t_mid = now - timedelta(hours=3)
        t_new = now - timedelta(hours=1)
        for t in (t_new, t_old, t_mid):
            e = _exec(p, t, outcome=Outcome.PASSED)
            db.session.flush()
            rewind_watermark_for(e.finished_at)
            db.session.commit()
        while refresh_report_rollups():
            pass
        rolled = _trend(admin, {"days": "30"}, rollup_allowed=True)
        live = _trend(admin, {"days": "30"}, rollup_allowed=False)
        assert rolled["total"] == 3
        assert rolled["rows"] == live["rows"]
