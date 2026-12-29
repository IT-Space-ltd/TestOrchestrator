import hashlib
import io
import json
import os
import sqlite3
import time
from collections import deque
from datetime import timedelta
from types import SimpleNamespace

import pytest

from testorchestrator import dispatch, ingest, log_output
from testorchestrator.execution import OutboxEvent, utcnow
from testorchestrator.extensions import db
from testorchestrator.logschema import event as schema_event
from testorchestrator.tm import api_routes
from testorchestrator.tm.models import TMProject
from testorchestrator.tm.xml_models import (SESSION_APPLIED, SESSION_PREVIEW,
                                            TMXMLImportSession)
from testorchestrator.tm.xml_sessions import prune_xml_import_session_payloads


@pytest.fixture(autouse=True)
def clear_process_state():
    ingest._attempts.clear()
    ingest._attempts_next_prune = None
    api_routes._rate_windows.clear()
    api_routes._rate_windows_next_prune = None
    yield
    ingest._attempts.clear()
    ingest._attempts_next_prune = None
    api_routes._rate_windows.clear()
    api_routes._rate_windows_next_prune = None


def test_ingest_rate_limiter_prunes_empty_keys_and_bounds_distinct_keys(
        monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ingest, "time",
                        SimpleNamespace(monotonic=lambda: now[0]))
    assert not ingest._rate_limited("first")
    now[0] += ingest.RATE_LIMIT_WINDOW_S + 1
    assert not ingest._rate_limited("second")
    assert "first" not in ingest._attempts
    for index in range(ingest._RATE_KEYS_MAX - len(ingest._attempts)):
        ingest._attempts[f"filler-{index}"] = deque([now[0]])
    assert ingest._rate_limited("new-key")
    assert len(ingest._attempts) <= ingest._RATE_KEYS_MAX


def test_tm_api_rate_limiter_prunes_empty_windows_and_fail_closed_cap(
        app, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(api_routes, "time",
                        SimpleNamespace(monotonic=lambda: now[0]))
    row = SimpleNamespace(id="token-a")
    with app.app_context():
        api_routes._rate_limit(row)
        now[0] += 61.0
        api_routes._rate_limit(SimpleNamespace(id="token-b"))
    assert "token-a" not in api_routes._rate_windows
    for index in range(api_routes._RATE_WINDOWS_MAX_KEYS -
                       len(api_routes._rate_windows)):
        api_routes._rate_windows[f"filler-{index}"] = deque([now[0]])
    with app.app_context(), pytest.raises(api_routes.APIError) as err:
        api_routes._rate_limit(SimpleNamespace(id="token-c"))
    assert err.value.status == 429
    assert len(api_routes._rate_windows) <= api_routes._RATE_WINDOWS_MAX_KEYS


def test_report_digest_streams_large_files(tmp_path, monkeypatch):
    target = tmp_path / "junit.xml"
    payload = b"<testsuite tests='0'></testsuite>" * 1000
    target.write_bytes(payload)

    def fail_read_bytes(self):
        raise AssertionError("whole-file read used")

    monkeypatch.setattr(type(target), "read_bytes", fail_read_bytes)
    assert dispatch._report_digest(target, enforce_cap=False) == (
        hashlib.sha256(payload).hexdigest(), None)


def test_object_store_copy_closes_backend_stream(tmp_path):
    from testorchestrator.portal.routes import _copy_object_to_temp

    class Body(io.BytesIO):
        closed_seen = False

        def close(self):
            self.closed_seen = True
            super().close()

    body = Body(b"artifact-bytes")
    artifact = SimpleNamespace(size=len(b"artifact-bytes"))
    copied = _copy_object_to_temp(tmp_path, body, artifact)
    assert copied.read_bytes() == b"artifact-bytes"
    assert body.closed_seen
    copied.unlink()


def test_staged_object_download_streams_and_removes_file_on_close(app, tmp_path):
    from testorchestrator.portal.routes import _send_verified_artifact
    staged = tmp_path / "staged-artifact"
    staged.write_bytes(b"x" * 8192)
    artifact = SimpleNamespace(mime="application/octet-stream",
                               rel_path="evidence.bin", size=8192)
    with app.test_request_context():
        response = _send_verified_artifact(staged, artifact, staged)
        assert response.content_length == 8192
        assert staged.exists()
        response.close()
    assert not staged.exists()


def test_xml_import_payloads_cleared_when_expired_or_terminal(app):
    from testorchestrator.tm.xml_models import utcnow as tm_utcnow
    with app.app_context():
        project = TMProject(code="RLC", name="resource lifecycle")
        db.session.add(project)
        db.session.flush()
        old = tm_utcnow() - timedelta(hours=2)
        future = tm_utcnow() + timedelta(hours=1)
        expired = TMXMLImportSession(
            project_id=project.id, filename="expired.xml",
            payload_blob=b"expired", status=SESSION_PREVIEW,
            expires_at=old)
        terminal = TMXMLImportSession(
            project_id=project.id, filename="terminal.xml",
            payload_blob=b"terminal", status=SESSION_APPLIED,
            expires_at=future)
        live = TMXMLImportSession(
            project_id=project.id, filename="live.xml",
            payload_blob=b"live", status=SESSION_PREVIEW,
            expires_at=future)
        db.session.add_all([expired, terminal, live])
        db.session.commit()
        assert prune_xml_import_session_payloads() == 2
        db.session.refresh(expired)
        db.session.refresh(terminal)
        db.session.refresh(live)
        assert expired.status == "expired"
        assert expired.payload_blob == b""
        assert terminal.payload_blob == b""
        assert live.payload_blob == b"live"


def test_finished_verification_state_registries_are_bounded():
    from testorchestrator import audit_integrity, op_log_integrity
    for module in (audit_integrity, op_log_integrity):
        module._RUNNING.clear()
        now = time.monotonic()
        module._RUNNING["running"] = {
            "status": "running", "started_at": "now"}
        module._RUNNING["expired"] = {
            "status": "finished", "finished_at": "then",
            "_finished_monotonic": now - module._FINISHED_STATE_TTL_S - 1}
        for index in range(module._FINISHED_STATE_MAX + 5):
            module._RUNNING[f"finished-{index}"] = {
                "status": "finished", "finished_at": "now",
                "_finished_monotonic": now - index}
        with module._RUNNING_LOCK:
            module._prune_finished_running_states(now)
        assert "running" in module._RUNNING
        assert "expired" not in module._RUNNING
        assert len(module._RUNNING) <= module._FINISHED_STATE_MAX + 1
        module._RUNNING.clear()


def test_saml_replay_cache_fail_closed_at_bound():
    from datetime import timezone
    from testorchestrator import saml_sp
    now = utcnow().astimezone(timezone.utc)
    saml_sp.reset_replay_cache()
    try:
        for index in range(saml_sp._REPLAY_CACHE_MAX):
            saml_sp._seen_assertion_ids[f"assertion-{index}"] = now
        with pytest.raises(saml_sp.SamlError, match="saturated"):
            saml_sp._reject_seen_assertion("new-assertion", now)
        assert len(saml_sp._seen_assertion_ids) == saml_sp._REPLAY_CACHE_MAX
    finally:
        saml_sp.reset_replay_cache()


def test_terminal_outbox_rows_have_bounded_retention(app):
    with app.app_context():
        now = utcnow()
        rows = [
            OutboxEvent(kind="git-sync", status="done",
                        created_at=now - timedelta(days=3),
                        processed_at=now - timedelta(days=2)),
            OutboxEvent(kind="git-sync", status="done",
                        created_at=now - timedelta(hours=2),
                        processed_at=now - timedelta(hours=1)),
            OutboxEvent(kind="git-sync", status="failed",
                        created_at=now - timedelta(days=8)),
            OutboxEvent(kind="git-sync", status="pending",
                        created_at=now - timedelta(days=30)),
        ]
        db.session.add_all(rows)
        db.session.commit()
        assert dispatch.prune_outbox_history(now=now) == 2
        remaining = {row.status for row in OutboxEvent.query.all()}
        assert remaining == {"done", "pending"}


def test_completed_storage_deletion_rows_have_bounded_retention(app):
    from testorchestrator.tm.storage_jobs import prune_completed_storage_deletions
    from testorchestrator.tm.storage_models import TMStorageDeletion
    with app.app_context():
        now = utcnow()
        old = TMStorageDeletion(
            object_kind="attachment", object_id="old-object",
            status="completed", completed_at=now - timedelta(days=8))
        recent = TMStorageDeletion(
            object_kind="attachment", object_id="recent-object",
            status="completed", completed_at=now - timedelta(hours=2))
        pending = TMStorageDeletion(
            object_kind="document", object_id="pending-object",
            status="failed", created_at=now - timedelta(days=30))
        db.session.add_all([old, recent, pending])
        db.session.commit()
        assert prune_completed_storage_deletions(now=now) == 1
        remaining = {row.object_id for row in TMStorageDeletion.query.all()}
        assert remaining == {"recent-object", "pending-object"}


def test_storage_migration_counts_use_database_aggregates(monkeypatch):
    from testorchestrator.tm import storage_jobs

    class CountOnlyQuery:
        def __init__(self, count):
            self.count_value = count

        def count(self):
            return self.count_value

        def all(self):
            raise AssertionError("candidate rows were materialized")

    migration = SimpleNamespace(include_attachments=True,
                                include_documents=True,
                                include_baselines=True,
                                total_count=0)
    monkeypatch.setattr(storage_jobs, "_attachment_candidate_query",
                        lambda row: CountOnlyQuery(3))
    monkeypatch.setattr(storage_jobs, "_document_candidate_query",
                        lambda row: CountOnlyQuery(4))
    monkeypatch.setattr(storage_jobs, "_baseline_candidate_query",
                        lambda row: CountOnlyQuery(5))
    assert storage_jobs._initialise_total(migration) == 12
    assert migration.total_count == 12


def test_storage_verified_cleanup_is_batched(app, monkeypatch):
    from testorchestrator.tm import storage_jobs
    from testorchestrator.tm.storage_models import (TMStorageMigration,
                                                    TMStorageMigrationItem)
    with app.app_context():
        migration = TMStorageMigration(to_destination="store-b",
                                       remove_after_verification=True)
        db.session.add(migration)
        db.session.flush()
        for index in range(105):
            db.session.add(TMStorageMigrationItem(
                migration_id=migration.id, object_kind="attachment",
                object_id=f"object-{index}", status="verified",
                cleanup_pending=True, source_key=f"old-{index}"))
        db.session.commit()
        monkeypatch.setattr(storage_jobs, "delete_object",
                            lambda target, purpose: None)
        assert storage_jobs._retry_cleanup(migration) == 100
        remaining = TMStorageMigrationItem.query.filter_by(
            migration_id=migration.id, cleanup_pending=True).count()
        assert remaining == 5


def test_storage_cleanup_without_progress_fails_instead_of_hot_looping(
        app, monkeypatch):
    from testorchestrator.tm import storage_jobs
    from testorchestrator.tm.storage_models import (TMStorageMigration,
                                                    TMStorageMigrationItem)
    with app.app_context():
        migration = TMStorageMigration(
            to_destination="store-b", include_attachments=False,
            include_documents=False, include_baselines=False,
            remove_after_verification=True)
        db.session.add(migration)
        db.session.flush()
        db.session.add(TMStorageMigrationItem(
            migration_id=migration.id, object_kind="attachment",
            object_id="object", status="verified", cleanup_pending=True,
            source_key="old-key"))
        db.session.commit()

        def failing_delete(target, purpose):
            raise OSError("destination unavailable")

        monkeypatch.setattr(storage_jobs, "delete_object", failing_delete)
        assert storage_jobs._finish_if_done(migration)
        db.session.refresh(migration)
        assert migration.status == "failed"
        assert "old-copy removal is still failing" in migration.error


def test_storage_integrity_reference_collection_streams_live_rows(
        app, monkeypatch):
    from testorchestrator.tm import storage_svc
    from testorchestrator.tm.attachment_models import TMAttachment
    with app.app_context():
        project = TMProject(code="STM", name="storage stream")
        db.session.add(project)
        db.session.flush()
        db.session.add(TMAttachment(
            project_id=project.id, object_type="case", object_id="case-1",
            filename="evidence.txt", content_type="text/plain", size_bytes=1,
            checksum_sha256="x" * 64, storage_path="local/tm/key",
            storage_destination="local", uploaded_by="tester"))
        db.session.commit()
        import gc
        import weakref
        seen = []

        def exists_and_remember(row, purpose):
            seen.append(weakref.ref(row))
            return True

        monkeypatch.setattr(storage_svc, "object_exists", exists_and_remember)
        report = {"records_missing_file": [], "unreachable": []}
        references = storage_svc._collect_live_integrity_references(report)
        assert references[("local", "attachment")] == {"local/tm/key"}
        assert report["records_missing_file"] == []
        gc.collect()
        assert seen
        assert all(ref() is None for ref in seen)


def test_submitted_grant_rows_are_pruned_without_touching_recent_rows(app):
    with app.app_context():
        first = dispatch._open_grant_db()
        first.close()
        path = dispatch._grant_db_path()
    conn = sqlite3.connect(path)
    now = time.time()
    conn.execute(
        "INSERT INTO submit_grant (execution_id, state, brid, created_at,"
        " updated_at) VALUES ('old', 'submitted', '1', ?, ?)",
        (now - 8 * 24 * 3600, now - 8 * 24 * 3600))
    conn.execute(
        "INSERT INTO submit_grant (execution_id, state, brid, created_at,"
        " updated_at) VALUES ('recent', 'submitted', '2', ?, ?)",
        (now, now))
    conn.commit()
    conn.close()
    with app.app_context():
        second = dispatch._open_grant_db()
        rows = dict(second.execute(
            "SELECT execution_id, brid FROM submit_grant").fetchall())
        second.close()
    assert rows == {"recent": "2"}


def test_structured_output_retry_buffer_is_capped_and_overflow_counted(
        app, monkeypatch, tmp_path):
    from testorchestrator import settings as settings_mod
    from testorchestrator.logs import OperationalLogOutputBuffer
    monkeypatch.setenv("TO_LOGS_JSON_DIR", str(tmp_path / "json"))
    with app.app_context():
        settings_mod.update({"logs_json_enabled": True,
                             "logs_json_buffer_max_events": 1})
        db.session.commit()
        log_output.reset_config_cache()
        log_output.reset_stats()

        def broken_delivery(line, cfg):
            raise log_output.SinkDeliveryError("sink unavailable")

        monkeypatch.setattr(log_output, "_deliver_line", broken_delivery)
        log_output.publish(schema_event(
            log_type="operational", message="first", event_id="cap-first"))
        log_output.publish(schema_event(
            log_type="operational", message="second", event_id="cap-second"))
        status = log_output.status()
        assert OperationalLogOutputBuffer.query.count() == 1
        assert status["buffered"] == 1
        assert status["buffer_limit"] == 1
        assert status["overflow_dropped"] == 1
        assert status["dropped"] == 1
        settings_mod.set("logs_json_enabled", False)
        db.session.commit()
        log_output.reset_config_cache()


def test_large_junit_parse_runs_in_isolated_worker_process(
        app, tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "PARSE_RENEWAL_THRESHOLD_BYTES", 128)
    target = tmp_path / "junit.xml"
    target.write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase classname="Suite" name="case" time="0.1"/>'
        + (" " * 200) + "</testsuite>", encoding="utf-8")
    parsed = dispatch._parse_junit_with_renewal(
        SimpleNamespace(id="execution-x"), target)
    assert len(parsed.cases) == 1
    assert parsed.cases[0].classname == "Suite"
    assert parsed.producer_tests == 1


def test_isolated_junit_parser_preserves_not_junit_error(
        tmp_path, monkeypatch):
    from testorchestrator.results import JunitParseError
    monkeypatch.setattr(dispatch, "PARSE_RENEWAL_THRESHOLD_BYTES", 128)
    target = tmp_path / "output.xml"
    target.write_text("<not-results>" + (" " * 200) + "</not-results>",
                      encoding="utf-8")
    with pytest.raises(JunitParseError, match="not JUnit XML"):
        dispatch._parse_junit_with_renewal(
            SimpleNamespace(id="execution-not-junit"), target)


def test_junit_parse_worker_command_uses_toctl_subcommand_when_frozen(
        monkeypatch, tmp_path):
    monkeypatch.setattr(dispatch.sys, "frozen", True, raising=False)
    monkeypatch.setattr(dispatch.sys, "executable", "/opt/arktos/toctl")
    command = dispatch._junit_parse_worker_command(
        tmp_path / "in.xml", tmp_path / "out.json")
    assert command[:2] == ["/opt/arktos/toctl", "junit-parse"]
    assert command[2].endswith("in.xml")


def test_junit_parse_cli_subcommand_delegates_to_worker(monkeypatch):
    from testorchestrator import cli
    calls = []

    def fake_main(argv):
        calls.append(argv)
        return 0

    import testorchestrator.junit_parse_worker as worker
    monkeypatch.setattr(worker, "main", fake_main)
    args = SimpleNamespace(xml_path="in.xml", output_path="out.json",
                           parent_pid="123")
    assert cli.cmd_junit_parse(args) == 0
    assert calls == [["junit-parse", "in.xml", "out.json", "123"]]


def test_timed_out_junit_parse_worker_is_killed(tmp_path, monkeypatch):
    import subprocess
    target = tmp_path / "junit.xml"
    target.write_text("<testsuite tests='0'></testsuite>" + " " * 200,
                      encoding="utf-8")
    monkeypatch.setattr(dispatch, "PARSE_RENEWAL_THRESHOLD_BYTES", 128)
    monkeypatch.setattr(dispatch, "PARSE_RENEWAL_CAP_SECONDS", 0)

    class NeverEndingProcess:
        killed = False
        returncode = None

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("cmd", timeout)

        def kill(self):
            self.killed = True

        def poll(self):
            return self.returncode

    process = NeverEndingProcess()
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    with pytest.raises(dispatch.ParseRenewalExpired):
        dispatch._parse_junit_with_renewal(
            SimpleNamespace(id="execution-timeout"), target)
    assert process.killed


def test_ingest_duplicate_lookup_prefilters_json_identity_candidates(
        app, monkeypatch):
    import json as json_mod
    from testorchestrator.execution import Execution, Project
    with app.app_context():
        project = Project(name="ingest prefetch")
        db.session.add(project)
        db.session.flush()
        for index in range(8):
            db.session.add(Execution(
                project_id=project.id, origin="imported",
                provenance_json=json_mod.dumps({
                    "system": "jenkins", "job": f"other-{index}",
                    "build_number": index + 1, "attempt": 1})))
        wanted = Execution(
            project_id=project.id, origin="imported",
            provenance_json=json_mod.dumps({
                "system": "jenkins", "job": "folder/nightly",
                "build_number": 42, "attempt": 1}))
        db.session.add(wanted)
        db.session.commit()
        calls = []
        original_loads = ingest.json.loads

        def counting_loads(value, *args, **kwargs):
            calls.append(value)
            return original_loads(value, *args, **kwargs)

        monkeypatch.setattr(ingest.json, "loads", counting_loads)
        found = ingest._find_prior_execution(project.id, {
            "system": "jenkins", "job": "folder/nightly",
            "build_number": "42", "attempt": 1})
        assert found is not None
        assert found.id == wanted.id
        assert len(calls) == 1


def test_plan_policy_skips_execution_history_without_active_plan_run(
        app, monkeypatch):
    from testorchestrator.execution import Execution, Project
    with app.app_context():
        project = Project(name="inactive plan scan")
        db.session.add(project)
        db.session.flush()
        db.session.add(Execution(
            project_id=project.id, state="completed",
            snapshot_json=json.dumps({"plan_run_id": "historical-run"})))
        db.session.commit()
        calls = []
        original_snapshot = dispatch.Execution.snapshot

        def counting_snapshot(execution):
            calls.append(execution.id)
            return original_snapshot(execution)

        monkeypatch.setattr(dispatch.Execution, "snapshot", counting_snapshot)
        assert dispatch.enforce_plan_policies() == 0
        assert calls == []


def test_plan_policy_still_cancels_later_active_plan_entries(app):
    from testorchestrator.execution import (ExecutionState, Outcome, Plan,
                                            PlanEntry, Project, Suite)
    with app.app_context():
        project = Project(name="plan stop")
        db.session.add(project)
        db.session.flush()
        first = Suite(project_id=project.id, name="first")
        second = Suite(project_id=project.id, name="second")
        db.session.add_all([first, second])
        db.session.flush()
        plan = Plan(project_id=project.id, name="release plan")
        db.session.add(plan)
        db.session.flush()
        db.session.add_all([
            PlanEntry(plan_id=plan.id, order=0, suite_id=first.id,
                      config_json=json.dumps({"on_failure": "stop"})),
            PlanEntry(plan_id=plan.id, order=1, suite_id=second.id)])
        db.session.commit()
        _run_id, executions = dispatch.queue_plan_executions("manager", plan)
        executions[0].state = ExecutionState.FAILED
        executions[0].outcome = Outcome.INCOMPLETE
        db.session.commit()
        assert dispatch.enforce_plan_policies() == 1
        db.session.refresh(executions[1])
        assert executions[1].state == ExecutionState.CANCELED


def test_stale_outbox_claim_recovery_is_batched(app):
    with app.app_context():
        stale_at = utcnow() - timedelta(
            seconds=dispatch.OUTBOX_PROCESSING_LEASE_S + 60)
        for index in range(12):
            db.session.add(OutboxEvent(
                kind="rp-publish", status="processing", available_at=stale_at,
                attempts=1))
        db.session.commit()
        assert dispatch.process_outbox(limit=10) == 10
        remaining = OutboxEvent.query.filter_by(status="processing").count()
        completed = OutboxEvent.query.filter_by(status="done").count()
        assert (remaining, completed) == (2, 10)


def test_operation_marker_disposes_engine_on_connect_failure(
        app, monkeypatch):
    from testorchestrator import pgmigrate

    class FakeEngine:
        disposed = False

        def connect(self):
            raise RuntimeError("connect failed")

        def dispose(self):
            self.disposed = True

    engine = FakeEngine()
    monkeypatch.setattr(pgmigrate, "target_uri", lambda app: "postgresql://x")
    monkeypatch.setattr(pgmigrate, "_engine", lambda uri: engine)
    assert pgmigrate._operation_marker(app) == ""
    assert engine.disposed


def test_pg_migration_validation_failure_disposes_target_engine(
        app, monkeypatch):
    from testorchestrator import pgmigrate

    class FakeEngine:
        def __init__(self):
            self.disposed = False

        def dispose(self):
            self.disposed = True

    engine = FakeEngine()
    metadata = []

    def fake_metadata():
        index = len(metadata)
        row = SimpleNamespace(
            tables={},
            sorted_tables=[] if index == 0 else [SimpleNamespace(name="missing")])
        row.reflect = lambda bind: None
        metadata.append(row)
        return row

    monkeypatch.setattr(pgmigrate, "_engine", lambda uri: engine)
    monkeypatch.setattr(pgmigrate, "MetaData", fake_metadata)
    with app.app_context(), pytest.raises(pgmigrate.MigrationError,
                                          match="source is missing"):
        pgmigrate._copy_data(app, "postgresql://target", lambda **kw: None)
    assert engine.disposed


def test_watch_feed_retention_is_batched(app):
    from testorchestrator.models import User
    from testorchestrator.tm.watch_models import TMWatch, TMWatchFeedEntry
    from testorchestrator.tm.watch_svc import prune_expired_watch_entries
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        watch = TMWatch(user_id=user.id, object_type="case",
                        object_id="watched", project_id="project",
                        active=True)
        db.session.add(watch)
        db.session.flush()
        old_at = utcnow() - timedelta(days=4000)
        for index in range(3):
            db.session.add(TMWatchFeedEntry(
                watch_id=watch.id, user_id=user.id, project_id="project",
                object_type="case", object_id=f"case-{index}",
                event_type="updated", created_at=old_at))
        db.session.commit()
        assert prune_expired_watch_entries(limit=2) == 2
        assert TMWatchFeedEntry.query.count() == 1
        assert prune_expired_watch_entries(limit=2) == 1
        assert TMWatchFeedEntry.query.count() == 0


def test_watch_feed_retention_periodic_scan_is_throttled(monkeypatch):
    from testorchestrator.tm import watch_svc
    now = [1000.0]
    calls = []
    monkeypatch.setattr(watch_svc, "time",
                        SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(watch_svc, "_last_watch_feed_prune_monotonic", None)
    monkeypatch.setattr(watch_svc, "prune_expired_watch_entries",
                        lambda: calls.append(now[0]) or 1)
    assert watch_svc.prune_expired_watch_entries_periodically() == 1
    assert watch_svc.prune_expired_watch_entries_periodically() == 0
    now[0] += watch_svc.WATCH_FEED_PRUNE_INTERVAL_S + 1
    assert watch_svc.prune_expired_watch_entries_periodically() == 1
    assert len(calls) == 2


def test_plan_policy_does_not_materialize_unrelated_active_queue_rows(
        app, monkeypatch):
    from testorchestrator.execution import (ExecutionState, Outcome, Plan,
                                            PlanEntry, Project, Suite)
    from testorchestrator.execution import Execution
    with app.app_context():
        project = Project(name="plan queue prefilter")
        db.session.add(project)
        db.session.flush()
        first = Suite(project_id=project.id, name="first")
        second = Suite(project_id=project.id, name="second")
        db.session.add_all([first, second])
        db.session.flush()
        plan = Plan(project_id=project.id, name="prefilter plan")
        db.session.add(plan)
        db.session.flush()
        db.session.add_all([
            PlanEntry(plan_id=plan.id, order=0, suite_id=first.id,
                      config_json=json.dumps({"on_failure": "stop"})),
            PlanEntry(plan_id=plan.id, order=1, suite_id=second.id)])
        unrelated = Execution(
            project_id=project.id, state=ExecutionState.QUEUED,
            snapshot_json=json.dumps({"suite_id": "standalone"}))
        db.session.add(unrelated)
        db.session.commit()
        _run_id, executions = dispatch.queue_plan_executions("manager", plan)
        executions[0].state = ExecutionState.FAILED
        executions[0].outcome = Outcome.INCOMPLETE
        db.session.commit()
        calls = []
        original_snapshot = dispatch.Execution.snapshot

        def counting_snapshot(execution):
            calls.append(execution.id)
            return original_snapshot(execution)

        monkeypatch.setattr(dispatch.Execution, "snapshot", counting_snapshot)
        assert dispatch.enforce_plan_policies() == 1
        assert unrelated.id not in calls


def test_expired_failed_log_export_leaves_retry_scan_set(app):
    from datetime import datetime, timezone
    from testorchestrator.logexport import LogExportJob, purge_expired
    with app.app_context():
        job = LogExportJob(
            created_by="admin", kind="operational", filters_json="{}",
            status="failed", file_name="failed-export.csv",
            cutoff_utc=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        db.session.add(job)
        db.session.commit()
        purge_expired()
        db.session.refresh(job)
        assert job.status == "expired"


def test_tm_storage_stale_temp_files_are_pruned_in_bounded_batches(tmp_path):
    from testorchestrator.tm.storage_svc import (TM_STORAGE_TEMP_MAX_AGE_S,
                                                 prune_storage_temp_files)
    now = time.time()
    old_files = []
    for index in range(3):
        path = tmp_path / f".tm-storage-old-{index}"
        path.write_bytes(b"x")
        old_at = now - TM_STORAGE_TEMP_MAX_AGE_S - 100 - index
        os.utime(path, (old_at, old_at))
        old_files.append(path)
    recent = tmp_path / ".tm-storage-recent"
    recent.write_bytes(b"x")
    unrelated = tmp_path / "ordinary"
    unrelated.write_bytes(b"x")
    old_at = now - TM_STORAGE_TEMP_MAX_AGE_S - 200
    os.utime(unrelated, (old_at, old_at))
    assert prune_storage_temp_files(tmp_path, now=now, limit=2) == 2
    assert sum(path.exists() for path in old_files) == 1
    assert recent.exists()
    assert unrelated.exists()
    assert prune_storage_temp_files(tmp_path, now=now, limit=2) == 1
    assert not any(path.exists() for path in old_files)


def test_lifecycle_queue_models_define_hot_scan_indexes():
    from testorchestrator.logexport import LogExportJob

    def index_columns(model, name):
        for index in model.__table__.indexes:
            if index.name == name:
                return [column.name for column in index.columns]
        return []

    assert index_columns(OutboxEvent, "ix_outbox_events_status_available") == [
        "status", "available_at"]
    assert index_columns(LogExportJob, "ix_log_export_jobs_status_expires") == [
        "status", "expires_at"]
