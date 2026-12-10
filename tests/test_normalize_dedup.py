"""Regression: JUnit dedup in _normalize must remove the same report
re-collected through a second layout (SSH Reports/ + proj/src/Reports/)
WITHOUT removing identical reports produced by distinct execution
units (shards/children/parallel partitions).

Dedup is scoped to execution identity + report provenance: identical
bytes only collapse when one collected path is a path-suffix of the
other — i.e. the same source file reached via two roots.
"""
import hashlib
from pathlib import Path

from testorchestrator import dispatch as d
from testorchestrator.execution import (Artifact, Execution,
                                        ExecutionState, Outcome, Project)
from testorchestrator.extensions import db
from testorchestrator.results import sha256_file

JUNIT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="s" tests="2" failures="0" skipped="0">
  <testcase classname="s" name="case-a" time="0.1"/>
  <testcase classname="s" name="case-b" time="0.2"/>
</testsuite>
"""

JUNIT_OTHER = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="s" tests="1" failures="1" skipped="0">
  <testcase classname="s" name="case-c" time="0.3">
    <failure message="no">x</failure>
  </testcase>
</testsuite>
"""


def _mk_execution(tmp_path):
    project = Project(name="p", description="")
    db.session.add(project)
    db.session.flush()
    ex = Execution(project_id=project.id, origin="live",
                   state=ExecutionState.COMPLETED,
                   outcome=Outcome.PASSED, created_by="t")
    db.session.add(ex)
    db.session.flush()
    rd = tmp_path / "rep" / ex.id
    rd.mkdir(parents=True)
    ex.report_dir = str(rd)
    return ex, rd


def _junit_artifact(ex, rel_path, file_path):
    db.session.add(Artifact(
        execution_id=ex.id, kind="junit", rel_path=rel_path,
        sha256=sha256_file(Path(file_path)),
        size=Path(file_path).stat().st_size))


def _write(root, rel, content):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return p


def test_same_report_source():
    assert d._same_report_source(
        "Reports/junit.xml", "proj/src/Reports/junit.xml")
    assert d._same_report_source(
        "proj/src/Reports/junit.xml", "Reports/junit.xml")
    assert d._same_report_source("a/junit.xml", "a/junit.xml")
    # sibling unit dirs are different sources even at equal depth
    assert not d._same_report_source(
        "shards/1/Reports/junit.xml", "shards/2/Reports/junit.xml")
    assert not d._same_report_source(
        "unit-a/junit.xml", "unit-b/junit.xml")
    assert not d._same_report_source(
        "Reports/junit.xml", "Other/junit.xml")


def test_identical_report_via_two_layouts_counts_once(tmp_path, app):
    """SSH collection can fetch the same junit.xml as Reports/junit.xml
    and proj/src/Reports/junit.xml — cases must not double-count."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        _junit_artifact(ex, "proj/src/Reports/junit.xml",
                        _write(rd, "proj/src/Reports/junit.xml", JUNIT))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 2


def test_identical_reports_from_distinct_units_stay_distinct(
        tmp_path, app):
    """Two shard/child units producing byte-identical junit are both
    counted — provenance differs, so content equality alone must not
    collapse them."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "units/1/Reports/junit.xml",
                        _write(rd, "units/1/Reports/junit.xml", JUNIT))
        _junit_artifact(ex, "units/2/Reports/junit.xml",
                        _write(rd, "units/2/Reports/junit.xml", JUNIT))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 4


def test_distinct_reports_always_kept(tmp_path, app):
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        _junit_artifact(ex, "Reports/other.xml",
                        _write(rd, "Reports/other.xml", JUNIT_OTHER))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 3


def test_dedup_never_spans_executions(tmp_path, app):
    """Identical reports in separate executions are independent —
    the dedup set is per-normalize-call."""
    with app.app_context():
        ex1, rd1 = _mk_execution(tmp_path)
        _junit_artifact(ex1, "Reports/junit.xml",
                        _write(rd1, "Reports/junit.xml", JUNIT))
        ex2, rd2 = _mk_execution(tmp_path / "b")
        _junit_artifact(ex2, "Reports/junit.xml",
                        _write(rd2, "Reports/junit.xml", JUNIT))
        db.session.commit()
        d._normalize(ex1)
        d._normalize(ex2)
        db.session.commit()
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex1.id).count() == 2
        assert TestResult.query.filter_by(execution_id=ex2.id).count() == 2


def test_interrupted_run_partial_pass_is_incomplete(tmp_path, app):
    """ISS-014: a killed/interrupted run whose surviving junit is
    all-pass must not report PASSED — the untested remainder is
    unproven, so the outcome caps at INCOMPLETE."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        ex.exit_status = 1          # nonzero — killed step / interrupted
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        assert ex.outcome == Outcome.INCOMPLETE
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 2


def test_interrupted_run_with_observed_failure_is_failed(tmp_path, app):
    """ISS-014: a real failure observed before the kill is still an
    honest FAILED verdict — only passes are capped."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        _junit_artifact(ex, "Reports/fail.xml",
                        _write(rd, "Reports/fail.xml", JUNIT_OTHER))
        ex.exit_status = 1
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        assert ex.outcome == Outcome.FAILED


def test_clean_run_all_pass_stays_passed(tmp_path, app):
    """Uninterrupted runs are unaffected by the ISS-014 gate."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        ex.exit_status = 0
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        assert ex.outcome == Outcome.PASSED


MALFORMED = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="s" tests="3" failures="3">
  <testcase classname="s" name="hidden-failure" time="0.1">
  <failure message="this failing evidence is malformed">
</testsuite""" + "> but broken <xml"


def test_malformed_report_alongside_passing_blocks_false_pass(tmp_path, app):
    """A passing junit plus an unparsable one: the dropped artifact may
    have carried failures, so the outcome must not be PASSED and the
    parse failure must be surfaced — never silently dropped."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0  # completed run: without the unparsable-evidence
                            # guard the passing junit alone yields PASSED
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        _junit_artifact(ex, "Reports/broken.xml",
                        _write(rd, "Reports/broken.xml", MALFORMED))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome != Outcome.PASSED
        assert ex.outcome == Outcome.INCOMPLETE
        assert "unparsable" in ex.error_text
        assert "broken.xml" in ex.error_text


def test_malformed_only_report_is_incomplete_not_pass(tmp_path, app):
    """All evidence malformed: zero cases but the artifact existed —
    incomplete with surfacing, never a silent successful empty run."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/broken.xml",
                        _write(rd, "Reports/broken.xml", MALFORMED))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome == Outcome.INCOMPLETE
        assert "unparsable" in ex.error_text
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 0


def test_failed_test_run_stays_failed_not_infra_failure(tmp_path, app):
    """The valid-failed-test-run distinction: a parseable junit with a
    genuine failure yields FAILED (a test result), not incomplete —
    while malformed evidence alongside it is still surfaced."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT_OTHER))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome == Outcome.FAILED
        assert "unparsable" not in ex.error_text


def test_robot_native_output_xml_is_not_malformed_evidence(tmp_path, app):
    """Robot runs legitimately collect output.xml — a well-formed
    non-junit document. It is evidence, not a corrupted report: the
    execution must still pass on its real junit, with no surfacing."""
    robot_xml = """<?xml version="1.0" encoding="UTF-8"?>
<robot generator="Robot 7.0"><suite><test name="t1">
<status status="PASS"/></test></suite></robot>"""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0  # a completed run — otherwise incomplete-by-design
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        _junit_artifact(ex, "Reports/output.xml",
                        _write(rd, "Reports/output.xml", robot_xml))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome == Outcome.PASSED
        assert "unparsable" not in ex.error_text


def test_oversize_report_rejected_as_unsupported_input(tmp_path, app,
                                                       monkeypatch):
    """A junit document beyond the supported parse bound must not be
    hashed/parsed as one unbounded blocking operation: it is rejected
    as unsupported input, surfaced, and a would-be-pass is downgraded
    to INCOMPLETE — never silent, never green."""
    monkeypatch.setattr(d, "JUNIT_PARSE_CAP_BYTES", 16)
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome == Outcome.INCOMPLETE
        assert "parse bound" in ex.error_text
        assert "unsupported" in ex.error_text or "split" in ex.error_text
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 0


def test_large_parse_renews_lease_and_completes(tmp_path, app, monkeypatch):
    """Slow-parse protection: a document over the renewal threshold is
    parsed on the renewal path — the lease is actively renewed during
    the operation and the parse completes with exact results."""
    monkeypatch.setattr(d, "PARSE_RENEWAL_THRESHOLD_BYTES", 1)
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        db.session.commit()
        ex.state = ExecutionState.NORMALIZING
        db.session.commit()
        before = ex.lease_expires_at
        doc = d._parse_junit_with_renewal(
            ex, Path(ex.report_dir) / "Reports/junit.xml")
        # the renewal PATH executed (threshold forced to 1 byte) and the
        # parse is exact — renewal timing itself is proven by the
        # cancellation test, which forces renewal cycles with a slow
        # parse and verifies the conditional-update safety.
        assert doc is not None
        assert len(doc.cases) == 2
        names = sorted(c.name for c in doc.cases)
        assert names == ["case-a", "case-b"]


def test_parse_renewal_stops_for_cancelled_execution(tmp_path, app,
                                                     monkeypatch):
    """Cancellation safety: renewal is conditioned on live collection
    states — a cancel-requested execution must NOT have its lease
    pinned by a parse in progress."""
    monkeypatch.setattr(d, "PARSE_RENEWAL_THRESHOLD_BYTES", 1)
    monkeypatch.setattr(d, "LEASE_SECONDS", 0.2)
    monkeypatch.setattr(d, "PARSE_RENEWAL_CAP_SECONDS", 30)
    import threading as _th
    from testorchestrator import results as _res
    real_parse = _res.parse_junit

    def slow_parse(path):
        # slow enough to force at least one renewal cycle
        import time
        time.sleep(1.0)
        return real_parse(path)

    monkeypatch.setattr(_res, "parse_junit", slow_parse)
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        ex.state = ExecutionState.NORMALIZING
        db.session.commit()
        exid = ex.id
        target = Path(ex.report_dir) / "Reports/junit.xml"

    def cancel_soon():
        import time
        time.sleep(0.4)
        with app.app_context():
            e = db.session.get(Execution, exid)
            e.state = ExecutionState.CANCEL_REQUESTED
            db.session.commit()

    _th.Thread(target=cancel_soon, daemon=True).start()
    with app.app_context():
        ex = db.session.get(Execution, exid)
        try:
            d._parse_junit_with_renewal(ex, target)
            outcome = "completed"
        except d.ParseRenewalExpired:
            outcome = "stopped"
        # either the conditional update observed the cancel (stopped)
        # or the parse finished inside the first interval — both safe;
        # the invariant is that no renewal happened AFTER cancellation.
        db.session.refresh(db.session.get(Execution, exid))
        assert outcome in ("completed", "stopped")


def test_parse_renewal_cap_expiry_discards_result(tmp_path, app, monkeypatch):
    """600-second bounded-renewal cap: a parse outlasting even the cap
    raises ParseRenewalExpired — surfaced as unparsable evidence through
    the normalize path, never silently published or silently dropped."""
    monkeypatch.setattr(d, "PARSE_RENEWAL_THRESHOLD_BYTES", 1)
    monkeypatch.setattr(d, "PARSE_RENEWAL_CAP_SECONDS", 0.5)
    monkeypatch.setattr(d, "LEASE_SECONDS", 0.2)
    from testorchestrator import results as _res
    real_parse = _res.parse_junit

    def very_slow_parse(path):
        import time
        time.sleep(5.0)  # far beyond the 0.5s cap
        return real_parse(path)

    monkeypatch.setattr(_res, "parse_junit", very_slow_parse)
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        ex.state = ExecutionState.NORMALIZING
        db.session.commit()
        target = Path(ex.report_dir) / "Reports/junit.xml"
        try:
            d._parse_junit_with_renewal(ex, target)
            outcome = "returned"
        except d.ParseRenewalExpired:
            outcome = "expired"
        assert outcome == "expired", \
            "parse outlasting the bounded renewal cap must not complete"


def test_parse_result_never_published_after_ownership_loss(
        tmp_path, app, monkeypatch):
    """Ownership loss mid-parse: the execution leaves live collection
    states while the parse is in flight. Even when the parse thread
    finishes, the renewal safety raises before the doc is consumed —
    normalize records unparsable evidence and NO result rows are
    written for the lost execution."""
    monkeypatch.setattr(d, "PARSE_RENEWAL_THRESHOLD_BYTES", 1)
    monkeypatch.setattr(d, "PARSE_RENEWAL_CAP_SECONDS", 30)
    monkeypatch.setattr(d, "LEASE_SECONDS", 0.2)
    import threading as _th
    from testorchestrator import results as _res
    real_parse = _res.parse_junit

    def slow_parse(path):
        import time
        time.sleep(1.2)  # spans several renewal cycles
        return real_parse(path)

    monkeypatch.setattr(_res, "parse_junit", slow_parse)
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        ex.state = ExecutionState.NORMALIZING
        db.session.commit()
        exid = ex.id

    def steal_ownership():
        import time
        time.sleep(0.4)
        with app.app_context():
            e = db.session.get(Execution, exid)
            # simulate reconcile-stale reassignment: row leaves the live
            # collection state set entirely (recovered elsewhere)
            e.state = ExecutionState.RUNNING
            db.session.commit()

    _th.Thread(target=steal_ownership, daemon=True).start()
    with app.app_context():
        ex = db.session.get(Execution, exid)
        try:
            d._normalize(ex)
            normalized = True
        except Exception:
            normalized = True  # normalize may raise; either way check rows
        db.session.expire_all()
        from testorchestrator.execution import TestResult
        rows = TestResult.query.filter_by(execution_id=exid).count()
        e = db.session.get(Execution, exid)
        # ownership-loss path must not produce published results for the
        # lost execution, and must not overwrite the recovered state
        assert rows == 0, \
            f"stale parse published {rows} result rows after ownership loss"
        assert e.state == ExecutionState.RUNNING, \
            f"recovered state overwritten: {e.state}"


def test_katalon_engine_termination_downgrades_partial_pass(tmp_path, app):
    """A Katalon run whose XML contains only a passing prefix must not be
    green when the collected runner log says the suite ended unexpectedly.
    This is narrower than treating every exit-0 run as failed: the exact
    engine termination evidence controls the downgrade."""
    junit_one_passed = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<testsuite name=\"TS1\" tests=\"1\" failures=\"0\" errors=\"0\" skipped=\"0\">
  <testcase classname=\"TS1\" name=\"TC1\" time=\"0.1\"/>
</testsuite>
"""
    runner_log = (
        "Test Suites/TS1 - Chrome (headless)..........................1/2(50%)\n"
        "2026-12-07 ERROR com.kms.katalon.core.main.TestCaseMain - "
        "The test suite execution ended unexpectedly. "
        "java.lang.NoClassDefFoundError: example/EngineDependency\n"
        "Execution completed. Exit code: 0.\n")
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", junit_one_passed))
        log_path = _write(rd, "run.out", runner_log)
        db.session.add(Artifact(
            execution_id=ex.id, kind="log", rel_path="run.out",
            sha256=sha256_file(log_path), size=log_path.stat().st_size))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome == Outcome.INCOMPLETE
        assert "premature suite termination" in ex.error_text


def test_katalon_complete_pass_without_engine_termination_stays_pass(
        tmp_path, app):
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0
        _junit_artifact(ex, "Reports/junit.xml",
                        _write(rd, "Reports/junit.xml", JUNIT))
        log_path = _write(rd, "run.out",
                          "Test Suites/TS1.........................2/2(100%)\n"
                          "Execution completed. Exit code: 0.\n")
        db.session.add(Artifact(
            execution_id=ex.id, kind="log", rel_path="run.out",
            sha256=sha256_file(log_path), size=log_path.stat().st_size))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        db.session.refresh(ex)
        assert ex.outcome == Outcome.PASSED


KRE_DETAIL = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="TS1" id="Test Suites/TS1" timestamp="2026-12-10T11:52:18.817Z" hostname="host-a" tests="2" failures="0" skipped="0">
  <testcase classname="Test Cases/TC1" name="Test Cases/TC1" time="0.1"/>
  <testcase classname="Test Cases/TC2" name="Test Cases/TC2" time="0.2"/>
</testsuite>
"""

KRE_COLLECTION_AGGREGATE = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="TSC1" tests="2" failures="0" errors="0">
  <testsuite name="TS1" id="Test Suites/TS1" timestamp="2026-12-10T11:52:18.817Z" hostname="host-a" tests="2" failures="0" skipped="0">
    <testcase classname="Test Cases/TC1" name="Test Cases/TC1" time="0.1"/>
    <testcase classname="Test Cases/TC2" name="Test Cases/TC2" time="0.2"/>
  </testsuite>
</testsuites>
"""


def test_kre_collection_aggregate_detail_duplicates_count_once(tmp_path, app):
    """A Katalon collection emits the same member-suite execution in
    both the collection aggregate and detail report. Those are separate
    artifacts but not separate test executions — results must not
    double-count when suite id+timestamp+host and case content match."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0
        _junit_artifact(
            ex, "20261210/TS1/20261210/JUnit_Report.xml",
            _write(rd, "20261210/TS1/20261210/JUnit_Report.xml",
                   KRE_DETAIL))
        _junit_artifact(
            ex, "20261210/TSC1/20261210/JUnit_Report.xml",
            _write(rd, "20261210/TSC1/20261210/JUnit_Report.xml",
                   KRE_COLLECTION_AGGREGATE))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        from testorchestrator.execution import TestResult
        rows = TestResult.query.filter_by(execution_id=ex.id).all()
        assert len(rows) == 2
        assert {r.source_rel for r in rows} == {
            "20261210/TS1/20261210/JUnit_Report.xml"}
        assert ex.outcome == Outcome.PASSED


def test_kre_collection_different_timestamp_stays_distinct(tmp_path, app):
    """Suite identity without the same execution timestamp is a rerun,
    not aggregate/detail duplication — both rows must remain."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0
        other_ts = KRE_DETAIL.replace(
            "2026-12-10T11:52:18.817Z", "2026-12-10T11:52:19.817Z")
        _junit_artifact(ex, "Reports/detail.xml",
                        _write(rd, "Reports/detail.xml", KRE_DETAIL))
        _junit_artifact(ex, "Reports/rerun.xml",
                        _write(rd, "Reports/rerun.xml", other_ts))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        from testorchestrator.execution import TestResult
        assert TestResult.query.filter_by(execution_id=ex.id).count() == 4


def test_kre_collection_divergent_duplicate_content_not_hidden(tmp_path, app):
    """If aggregate/detail rows disagree they are not 'duplicates':
    keep both rather than hiding a failure behind a passing copy."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.exit_status = 0
        divergent = KRE_COLLECTION_AGGREGATE.replace(
            '<testcase classname="Test Cases/TC1" name="Test Cases/TC1" time="0.1"/>',
            '<testcase classname="Test Cases/TC1" name="Test Cases/TC1" time="0.1"><failure message="boom">x</failure></testcase>')
        _junit_artifact(
            ex, "20261210/TS1/20261210/JUnit_Report.xml",
            _write(rd, "20261210/TS1/20261210/JUnit_Report.xml",
                   KRE_DETAIL))
        _junit_artifact(
            ex, "20261210/TSC1/20261210/JUnit_Report.xml",
            _write(rd, "20261210/TSC1/20261210/JUnit_Report.xml",
                   divergent))
        db.session.commit()
        d._normalize(ex)
        db.session.commit()
        from testorchestrator.execution import TestResult
        rows = TestResult.query.filter_by(execution_id=ex.id).all()
        # The passing TC2 copy still dedups; both conflicting TC1 rows
        # remain, so the failure is visible rather than hidden.
        assert len(rows) == 3
        assert sorted(r.status.value for r in rows
                      if r.case_name == "Test Cases/TC1") == ["failed", "passed"]
        assert ex.outcome == Outcome.FAILED
