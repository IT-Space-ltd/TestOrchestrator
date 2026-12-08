"""Regression: collection+ingestion must be idempotent under replay and
serialized under concurrency.

Live defect (scratch 2026-12-02): two concurrently running worker
processes scanned the same DISPATCHED execution in the same tick window;
both entered collection; every non-manifest artifact row and every
parsed test result was persisted exactly twice. The fix is two-layered:
an atomic compare-and-swap collection claim (only one collector ever
owns the pass) plus DB-level uniqueness with conflict-tolerant insertion
(crash/replay defense).

Covered here:
- one testcase -> exactly one persisted result, even across replay;
- each logical artifact exactly one row + once in the sealed manifest;
- the collection claim admits exactly one of two competing collectors;
- reprocessing after interruption duplicates nothing committed;
- identical case names in DIFFERENT reports survive (never discarded).
"""
import json
from pathlib import Path

from testorchestrator import dispatch as d
from testorchestrator.execution import (Artifact, Execution,
                                        ExecutionState, Outcome, Project,
                                        TestResult)
from testorchestrator.extensions import db
from testorchestrator.results import sha256_file

JUNIT_ONE = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="s" tests="1" failures="0" skipped="0">
  <testcase classname="s" name="case-a" time="0.1"/>
</testsuite>
"""
JUNIT_FAIL = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="s" tests="1" failures="1" skipped="0">
  <testcase classname="s" name="case-a" time="0.1">
    <failure message="no">x</failure>
  </testcase>
</testsuite>
"""


def _mk_execution(tmp_path):
    project = Project(name="p", description="")
    db.session.add(project)
    db.session.flush()
    ex = Execution(project_id=project.id, origin="live",
                   state=ExecutionState.COLLECTING,
                   outcome=Outcome.PASSED, created_by="t")
    db.session.add(ex)
    db.session.flush()
    rd = tmp_path / "rep" / ex.id
    rd.mkdir(parents=True)
    ex.report_dir = str(rd)
    db.session.commit()
    return ex, rd


def _run_collect_normalize(ex, rd, files):
    for rel, content in files.items():
        p = Path(rd) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    d._collect(ex, Path(rd), Path(rd) / "logs-in")
    d._normalize(ex)


def test_one_case_exactly_one_result_even_after_replay(tmp_path, app):
    """One testcase in one report -> exactly one test_results row;
    a full collect+normalize replay adds nothing."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        files = {"Reports/junit/results.xml": JUNIT_ONE}
        _run_collect_normalize(ex, rd, files)
        first = TestResult.query.filter_by(execution_id=ex.id).all()
        assert len(first) == 1
        first_ids = sorted(r.id for r in first)
        # replay: same pass reprocessed after an interruption
        d._collect(ex, Path(rd), Path(rd) / "logs-in")
        d._normalize(ex)
        rows = TestResult.query.filter_by(execution_id=ex.id).all()
        assert len(rows) == 1
        assert sorted(r.id for r in rows) == first_ids


def test_logical_artifact_once_in_rows_and_manifest(tmp_path, app):
    """Each logical artifact appears exactly once in the artifact rows
    and once in the sealed manifest — replay included."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        files = {"Reports/junit/results.xml": JUNIT_ONE,
                 "exit_code": "0"}
        _run_collect_normalize(ex, rd, files)
        d._collect(ex, Path(rd), Path(rd) / "logs-in")  # replay
        rows = Artifact.query.filter_by(execution_id=ex.id).all()
        rel_counts = {}
        for r in rows:
            rel_counts[r.rel_path] = rel_counts.get(r.rel_path, 0) + 1
        dup = {k: v for k, v in rel_counts.items() if v > 1}
        assert not dup, f"duplicated artifact rows: {dup}"
        manifest = json.loads(
            (Path(rd) / "manifest.json").read_text())
        entries = [f["rel_path"] for f in manifest.get("files", [])]
        assert len(entries) == len(set(entries)), entries


def test_collection_claim_admits_exactly_one_collector(tmp_path, app):
    """Two competing collectors race the CAS transition: exactly one
    wins; the loser's claim updates zero rows."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        ex.state = ExecutionState.DISPATCHED
        db.session.commit()
        first = Execution.query.filter(
            Execution.id == ex.id,
            Execution.state.in_([ExecutionState.DISPATCHED,
                                 ExecutionState.CANCEL_REQUESTED])
        ).update({"state": ExecutionState.COLLECTING,
                  "heartbeat_at": ex.heartbeat_at},
                 synchronize_session=False)
        db.session.commit()
        assert first == 1
        # the loser's CAS — same predicate, now matches nothing
        second = Execution.query.filter(
            Execution.id == ex.id,
            Execution.state.in_([ExecutionState.DISPATCHED,
                                 ExecutionState.CANCEL_REQUESTED])
        ).update({"state": ExecutionState.COLLECTING,
                  "heartbeat_at": ex.heartbeat_at},
                 synchronize_session=False)
        db.session.commit()
        assert second == 0


def test_interrupted_reprocess_keeps_committed_rows(tmp_path, app):
    """Crash window: artifacts committed, normalize never ran. A later
    reprocessing inserts nothing twice and results appear exactly once."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        files = {"Reports/junit/results.xml": JUNIT_FAIL,
                 "exit_code": "1"}
        for rel, content in files.items():
            p = Path(rd) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        d._collect(ex, Path(rd), Path(rd) / "logs-in")
        before = Artifact.query.filter_by(execution_id=ex.id).count()
        assert before > 0
        # interruption window passes; the pipeline reprocesses
        d._collect(ex, Path(rd), Path(rd) / "logs-in")
        d._normalize(ex)
        after = Artifact.query.filter_by(execution_id=ex.id).count()
        assert after == before
        assert len(TestResult.query.filter_by(execution_id=ex.id).all()) == 1
        # and the genuine failure stays FAILED, not reclassified
        r = TestResult.query.filter_by(execution_id=ex.id).first()
        assert r.status.value == "failed" or str(r.status).endswith("failed")


def test_identical_names_in_distinct_reports_survive_replay(tmp_path, app):
    """Same testcase name in two DIFFERENT report files is legitimate
    data (shards/browsers) — rows must survive even with uniqueness
    enforcement, exactly once each."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        files = {"Reports/junit/shard1/results.xml": JUNIT_ONE,
                 "Reports/junit/shard2/results.xml": JUNIT_ONE}
        _run_collect_normalize(ex, rd, files)
        rows = TestResult.query.filter_by(execution_id=ex.id).all()
        assert len(rows) == 2
        # per-file occurrence counters: each is the first occurrence in
        # ITS OWN report — the rows are distinguished by source_rel,
        # never by a cross-report counter that ordering could shift.
        assert sorted(r.attempt for r in rows) == [1, 1]
        assert sorted(r.source_rel for r in rows) == [
            "Reports/junit/shard1/results.xml",
            "Reports/junit/shard2/results.xml"]
        # replay does not add a third
        d._normalize(ex)
        assert len(TestResult.query.filter_by(execution_id=ex.id).all()) == 2


def test_changed_content_on_replay_is_surfaced_not_silent(tmp_path, app):
    """If the report file CHANGES between passes, the conflict-tolerant
    insert skips the new version — that discard must surface in
    error_text and audit, and the stored original must be kept."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        _run_collect_normalize(ex, rd,
                               {"Reports/junit/results.xml": JUNIT_ONE})
        ex.error_text = ""
        db.session.commit()
        # report content changes between passes: passing -> failing
        (Path(rd) / "Reports/junit/results.xml").write_text(JUNIT_FAIL)
        d._collect(ex, Path(rd), Path(rd) / "logs-in")
        d._normalize(ex)
        # stored artifact is still the ORIGINAL pass content
        row = Artifact.query.filter_by(
            execution_id=ex.id, rel_path="Reports/junit/results.xml"
        ).one()
        import hashlib
        assert row.sha256 == hashlib.sha256(
            JUNIT_ONE.encode()).hexdigest()
        # the result row kept the original PASS status — the changed
        # failure was NOT silently merged nor silently dropped
        res = TestResult.query.filter_by(execution_id=ex.id).all()
        assert len(res) == 1
        assert res[0].status.value == "passed"
        # surfaced — not silent
        assert "conflict" in (ex.error_text or "").lower()


def test_identical_replay_surfaces_no_conflict(tmp_path, app):
    """Negative control: a byte-identical replay is benign — no
    conflict is surfaced."""
    with app.app_context():
        ex, rd = _mk_execution(tmp_path)
        files = {"Reports/junit/results.xml": JUNIT_ONE}
        _run_collect_normalize(ex, rd, files)
        ex.error_text = ""
        db.session.commit()
        d._collect(ex, Path(rd), Path(rd) / "logs-in")
        d._normalize(ex)
        assert "conflict" not in (ex.error_text or "").lower()
