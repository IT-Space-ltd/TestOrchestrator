"""Behavioral coverage for local evidence-report assessment and collection."""

import pytest

from testorchestrator import reporting
from testorchestrator.execution import (Artifact, CaseStatus, Execution,
                                        ExecutionState, Outcome, Project,
                                        TestResult as DbTestResult)
from testorchestrator.extensions import db
from testorchestrator.results import sha256_file


STATUS_FIELD = "status"
ENTRY_FIELD = "entry"
READY_STATUS = "ready"
PARTIAL_STATUS = "partial"
MISSING_STATUS = "missing"
EMPTY_ENTRY = ""
EVIDENCE_DIR = "evidence"
WORKSPACE_DIR = "workspace"
REPORT_HTML = "report.html"
NESTED_REPORT = "nested/report.html"
JUNIT_XML = "junit.xml"
R_JUNIT_XML = "R/junit.xml"
R_REPORT_HTML = "R/report.html"
R_FAILURE_PNG = "R/screens/failure.png"
KRE_LOG_REL = "logs/kre-run.log"
PREEXISTING_SHA256 = "0" * 64
COLLECTION_ERROR = "collection failed"


def write_files(root, files):
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def make_execution(app, tmp_path, files=None, *, results=0,
                   preexisting_rel="", missing_root=False):
    """Create one real execution row and its evidence/workspace directories."""
    with app.app_context():
        project = Project(name="reporting core coverage")
        db.session.add(project)
        db.session.flush()
        ex = Execution(project_id=project.id, created_by="coverage",
                       state=ExecutionState.COMPLETED,
                       outcome=Outcome.PASSED)
        db.session.add(ex)
        db.session.flush()
        root = tmp_path / EVIDENCE_DIR / ex.id
        if not missing_root:
            root.mkdir(parents=True)
        workspace = tmp_path / WORKSPACE_DIR / ex.id
        ex.report_dir = str(root)
        ex.workspace_path = str(workspace)
        write_files(root, files or {})
        for index in range(results):
            db.session.add(DbTestResult(
                execution_id=ex.id, case_ref=f"case-{index}.tc",
                case_name=f"case {index}", classname="suite",
                status=CaseStatus.PASSED, duration_s=0.1))
        if preexisting_rel:
            artifact_path = root / preexisting_rel
            db.session.add(Artifact(
                execution_id=ex.id, kind="junit", rel_path=preexisting_rel,
                sha256=PREEXISTING_SHA256, size=artifact_path.stat().st_size,
                mime="application/xml", mapped=True))
        db.session.commit()
        return ex.id, root, workspace


def get_execution(ex_id):
    return db.session.get(Execution, ex_id)


def test_safe_under_accepts_componentwise_nested_paths(tmp_path):
    root = (tmp_path / EVIDENCE_DIR / "run").resolve()
    root.mkdir(parents=True)

    assert reporting.safe_under(root, "report/app.js") == (
        root / "report" / "app.js").resolve()
    assert reporting.safe_under(root, "report/../report/style.css") == (
        root / "report" / "style.css").resolve()


def test_safe_under_rejects_the_root_itself_and_every_escape(tmp_path):
    root = (tmp_path / EVIDENCE_DIR / "run").resolve()
    root.mkdir(parents=True)
    sibling = tmp_path / EVIDENCE_DIR / "run-other"
    sibling.mkdir(parents=True)

    for rel in ("", ".", "..", "../escape.txt",
                "report/../../escape.txt", "../run-other/secret.txt",
                str((sibling / "secret.txt").resolve())):
        with pytest.raises(ValueError, match="escapes evidence root"):
            reporting.safe_under(root, rel)


def test_assess_missing_report_root_is_actionably_missing(app, tmp_path):
    ex_id, _root, _workspace = make_execution(
        app, tmp_path, missing_root=True)

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: MISSING_STATUS, ENTRY_FIELD: ""}


def test_assess_prefers_the_native_report_entry(app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, {
        "z/custom.html": b"<html>fallback</html>",
        NESTED_REPORT: b"<html>native</html>",
    })

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: READY_STATUS, ENTRY_FIELD: NESTED_REPORT}


def test_assess_falls_back_to_the_first_html_evidence_file(app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, {
        "z/last.html": b"<html>last</html>",
        "a/first.htm": b"<html>first</html>",
    })

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: READY_STATUS, ENTRY_FIELD: "a/first.htm"}


def test_assess_partial_when_result_rows_exist_without_report_html(app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, results=1)

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: PARTIAL_STATUS, ENTRY_FIELD: ""}


def test_assess_partial_when_registered_artifacts_exist_without_html(app, tmp_path):
    ex_id, root, _workspace = make_execution(app, tmp_path, {
        JUNIT_XML: b"<testsuite/>",
    }, preexisting_rel=JUNIT_XML)
    assert root.is_dir()

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: PARTIAL_STATUS, ENTRY_FIELD: ""}


def test_assess_partial_when_unregistered_evidence_files_exist(app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, {
        "trace.txt": b"producer stopped before report generation",
    })

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: PARTIAL_STATUS, ENTRY_FIELD: ""}


def test_assess_empty_existing_report_root_is_missing(app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path)

    with app.app_context():
        assert reporting.assess(get_execution(ex_id)) == {
            STATUS_FIELD: MISSING_STATUS, ENTRY_FIELD: ""}


def test_refresh_report_status_persists_assessment_without_touching_outcome(
        app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, {
        NESTED_REPORT: b"<html>native</html>",
    })

    with app.app_context():
        ex = get_execution(ex_id)
        assert reporting.refresh_report_status(ex) == READY_STATUS
        db.session.rollback()
        ex = get_execution(ex_id)
        assert ex.report_status == READY_STATUS
        assert ex.report_path == NESTED_REPORT
        assert ex.state == ExecutionState.COMPLETED
        assert ex.outcome == Outcome.PASSED


def test_refresh_failed_marks_only_reporting_and_honors_commit_choice(app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, {
        REPORT_HTML: b"<html>native</html>",
    })

    with app.app_context():
        ex = get_execution(ex_id)
        ex.report_status = READY_STATUS
        ex.report_path = REPORT_HTML
        db.session.commit()

        reporting.refresh_failed(ex, RuntimeError(COLLECTION_ERROR), commit=False)
        assert ex.report_status == "failed"
        assert ex.report_path == ""
        db.session.rollback()

        ex = get_execution(ex_id)
        assert ex.report_status == READY_STATUS
        assert ex.report_path == REPORT_HTML

        reporting.refresh_failed(ex, RuntimeError(COLLECTION_ERROR), commit=True)
        db.session.rollback()
        ex = get_execution(ex_id)
        assert ex.report_status == "failed"
        assert ex.report_path == ""
        assert ex.state == ExecutionState.COMPLETED
        assert ex.outcome == Outcome.PASSED


def test_register_missing_artifacts_missing_root_adds_nothing(app, tmp_path):
    ex_id, _root, _workspace = make_execution(
        app, tmp_path, missing_root=True)

    with app.app_context():
        ex = get_execution(ex_id)
        assert reporting.register_missing_artifacts(ex) == 0
        assert Artifact.query.filter_by(execution_id=ex.id).count() == 0


def test_register_missing_artifacts_scans_new_evidence_without_workspace_logs(
        app, tmp_path):
    ex_id, _root, _workspace = make_execution(app, tmp_path, {
        JUNIT_XML: b"<testsuite/>",
    })

    with app.app_context():
        ex = get_execution(ex_id)
        assert reporting.register_missing_artifacts(ex) == 1
        artifact = Artifact.query.filter_by(execution_id=ex.id).one()
        assert artifact.rel_path == JUNIT_XML
        assert artifact.kind == "junit"
        assert artifact.mapped is True
        assert reporting.register_missing_artifacts(ex) == 0
        assert Artifact.query.filter_by(execution_id=ex.id).count() == 1


def test_register_missing_artifacts_preserves_known_rows_and_adds_kre_logs(
        app, tmp_path):
    files = {
        R_JUNIT_XML: b"<testsuite/>",
        R_FAILURE_PNG: b"\x89PNG\r\n\x1a\n",
        R_REPORT_HTML: b"<html>native</html>",
    }
    ex_id, root, workspace = make_execution(
        app, tmp_path, files, preexisting_rel=R_JUNIT_XML)
    log_dir = workspace / "logs"
    log_dir.mkdir(parents=True)
    kre_log = log_dir / "kre-run.log"
    kre_log.write_bytes(b"katalon output")
    (log_dir / "unrelated.log").write_bytes(b"not a kre log")

    with app.app_context():
        ex = get_execution(ex_id)
        assert reporting.register_missing_artifacts(ex) == 3
        artifacts = {item.rel_path: item for item in
                     Artifact.query.filter_by(execution_id=ex.id)}
        assert set(artifacts) == {
            R_JUNIT_XML, R_FAILURE_PNG, R_REPORT_HTML,
            KRE_LOG_REL}
        assert artifacts[R_JUNIT_XML].sha256 == PREEXISTING_SHA256
        assert artifacts[R_FAILURE_PNG].kind == "screenshot"
        assert artifacts[R_FAILURE_PNG].mapped is False
        assert artifacts[R_REPORT_HTML].kind == "html"
        assert artifacts[R_REPORT_HTML].mime == "text/html"
        assert artifacts[KRE_LOG_REL].kind == "log"
        assert artifacts[KRE_LOG_REL].sha256 == sha256_file(kre_log)
        assert artifacts[KRE_LOG_REL].size == kre_log.stat().st_size
        assert artifacts[KRE_LOG_REL].mime == "text/plain"
        assert "logs/unrelated.log" not in artifacts
        assert all(item.sha256 for item in artifacts.values())
        assert artifacts[R_FAILURE_PNG].sha256 == sha256_file(
            root / "R" / "screens" / "failure.png")

        assert reporting.register_missing_artifacts(ex) == 0
        assert Artifact.query.filter_by(execution_id=ex.id).count() == 4


def test_entry_dir_is_root_until_a_nested_report_entry_exists(app, tmp_path):
    ex_id, root, _workspace = make_execution(app, tmp_path, {
        NESTED_REPORT: b"<html>native</html>",
    })

    with app.app_context():
        ex = get_execution(ex_id)
        assert reporting.entry_dir(ex) == root.resolve()
        ex.report_path = NESTED_REPORT
        assert reporting.entry_dir(ex) == (
            root / "nested").resolve()
