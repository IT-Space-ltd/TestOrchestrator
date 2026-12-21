"""Focused GX operational-log enrichment, chain, retention and REST tests."""

import hashlib
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from flask import g
from sqlalchemy import text

from testorchestrator import logs, modules
from testorchestrator.extensions import db
from testorchestrator.logs import (CHAIN_START_EVENT_CODE, OperationalLog,
                                   OperationalLogArchive, ZERO_HASH)
from testorchestrator.models import AuditEvent, User
from testorchestrator.op_log_retention import (RetentionConfigError,
                                               confirm_retention_review,
                                               run_retention_once,
                                               save_retention_configuration,
                                               set_legal_hold)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import utcnow


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
        logs._emits_since_prune = 0
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()
        logs._emits_since_prune = 0


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="operational-log-gx-test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _make_old(row, days=60):
    row.occurred_at = datetime.now(timezone.utc) - timedelta(days=days)


def _manual_chain_row(sequence, message, previous_hash, *, category="auth"):
    row = OperationalLog(
        occurred_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        severity="info", component=category, category=category,
        source="portal", message=message, details="", sequence_no=sequence,
        instance_id="manual-test-instance", product_version="2.9.0-test",
        event_code="operational.auth_event", outcome="success",
        actor_user_id=None, message_truncated=False,
        message_full_hash=logs.sha256_text(message),
        previous_hash=previous_hash)
    row.record_hash = logs.compute_record_hash(row, previous_hash)
    return row


def _live_legacy_chain_fixture(category="auth"):
    legacy = OperationalLog(
        component=category, category=category, severity="info",
        source="portal", message="live legacy pre-chain row", details="")
    db.session.add(legacy)
    db.session.flush()
    chained = logs.emit(category, "first chained post-legacy entry",
                        category=category)
    start = OperationalLog.query.filter_by(
        category=category, event_code=CHAIN_START_EVENT_CODE).one()
    return legacy, start, chained


def _complete_empty_security_chain_starts():
    """Give create_all fixtures the migration-managed empty security heads.

    Production fresh/upgrade databases receive all four documented security
    heads from the migration chain. Runtime tests often exercise only one or
    two categories; complete only still-empty categories here, never a
    category with sequence/hash evidence whose head is missing.
    """
    added = 0
    for category in sorted(logs.CHAINED_CATEGORIES):
        has_start = OperationalLog.query.filter_by(
            category=category, event_code=CHAIN_START_EVENT_CODE).first()
        has_sequence_evidence = OperationalLog.query.filter(
            OperationalLog.category == category,
            OperationalLog.sequence_no.isnot(None)).first()
        has_archive = OperationalLogArchive.query.filter_by(
            category=category, status="verified").first()
        if has_start is not None or has_sequence_evidence is not None or has_archive is not None:
            continue
        legacy_rows = (OperationalLog.query
                       .filter(OperationalLog.category == category,
                               OperationalLog.sequence_no.is_(None),
                               OperationalLog.record_hash == "")
                       .order_by(OperationalLog.id.asc()).all())
        sequence = logs.allocate_sequence()
        db.session.add(logs.new_chain_start_row(
            category, sequence, legacy_rows,
            bootstrap_reason="migration-bootstrap"))
        added += 1
    db.session.commit()
    return added


def test_enriched_entries_truncation_and_chain_tamper_detection(app):
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        full_message = "x" * 4300
        row = logs.emit(
            "auth", full_message, category="auth", correlation_id="req-gx-1",
            actor_user_id=admin.id)
        assert row.sequence_no is not None
        assert row.instance_id
        assert row.product_version
        assert row.event_code == "operational.auth_event"
        assert row.outcome == "success"
        assert row.actor_user_id == admin.id
        assert len(row.message) == 4000
        assert row.message.endswith(logs.TRUNCATION_MARKER)
        assert row.message_truncated is True
        assert row.message_full_hash == hashlib.sha256(
            full_message.encode("utf-8")).hexdigest()
        start = OperationalLog.query.filter_by(
            category="auth", event_code=CHAIN_START_EVENT_CODE).one()
        assert start.sequence_no < row.sequence_no
        assert start.previous_hash == ZERO_HASH
        assert row.previous_hash == start.record_hash
        assert row.record_hash
        start_details = json.loads(start.details)
        assert start_details["legacy_record_count"] == 0
        assert start_details["bootstrap_reason"] == "runtime-first-chained-entry"
        assert start_details["chain_scope"] == "category"

        ordinary = logs.emit("system", "ordinary system event", category="system")
        assert ordinary.record_hash == ""
        critical = logs.emit("dispatch", "critical dispatch event",
                             severity="critical", category="dispatch")
        dispatch_start = OperationalLog.query.filter_by(
            category="dispatch", event_code=CHAIN_START_EVENT_CODE).one()
        assert dispatch_start.sequence_no < critical.sequence_no
        assert critical.previous_hash == dispatch_start.record_hash
        assert critical.record_hash
        security_heads = _complete_empty_security_chain_starts()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "verified", evaluation
        assert evaluation.checked_count == 4 + security_heads

        row.message = "directly altered content"
        db.session.commit()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == row.sequence_no
        assert evaluation.failure_nature == "changed content"


def test_live_pre_chain_row_alteration_breaks_start_legacy_proof(app):
    with app.app_context():
        legacy, start, _chained = _live_legacy_chain_fixture()
        detail = json.loads(start.details)
        assert detail["legacy_record_count"] == 1
        _complete_empty_security_chain_starts()
        assert logs.evaluate_operational_chain().status == "verified"

        legacy.message = "directly altered live pre-chain content"
        db.session.commit()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == start.sequence_no
        assert evaluation.failure_nature == "changed content"
        assert "legacy-range hash" in evaluation.failure_message


def test_legacy_proof_failure_precedes_later_chain_tamper(app):
    with app.app_context():
        legacy, start, chained = _live_legacy_chain_fixture()
        _complete_empty_security_chain_starts()
        legacy.message = "altered live pre-chain content"
        chained.message = "also altered later chain content"
        db.session.commit()

        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == start.sequence_no
        assert evaluation.failure_nature == "changed content"
        assert "legacy-range hash" in evaluation.failure_message


def test_live_pre_chain_row_deletion_breaks_start_legacy_proof(app):
    with app.app_context():
        legacy, start, _chained = _live_legacy_chain_fixture()
        _complete_empty_security_chain_starts()
        assert logs.evaluate_operational_chain().status == "verified"

        db.session.delete(legacy)
        db.session.commit()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == start.sequence_no
        assert evaluation.failure_nature == "missing record"
        assert "pre-chain" in evaluation.failure_message


def test_ordinary_zero_link_head_is_not_a_valid_chain_start(app):
    with app.app_context():
        OperationalLog.query.delete()
        db.session.commit()
        row = _manual_chain_row(
            logs.allocate_sequence(), "ordinary zero-link head", ZERO_HASH)
        db.session.add(row)
        db.session.commit()
        _complete_empty_security_chain_starts()

        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == row.sequence_no
        assert evaluation.failure_nature == "missing record"
        assert "ordinary ZERO-link head" in evaluation.failure_message


def test_empty_operational_log_is_not_verified(app):
    with app.app_context():
        OperationalLog.query.delete()
        db.session.commit()

        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.checked_count == 0
        assert evaluation.failure_nature == "missing record"
        assert "documented operational.chain_started" in evaluation.failure_message


def test_sequence_bearing_row_cannot_pose_as_legacy_before_start(app):
    with app.app_context():
        OperationalLog.query.delete()
        db.session.commit()
        impostor = _manual_chain_row(
            logs.allocate_sequence(), "sequence-bearing zero-link impostor",
            ZERO_HASH)
        db.session.add(impostor)
        db.session.flush()
        # This malicious state is internally consistent only under the former
        # verifier bug: the start documents the impostor as legacy evidence,
        # while the impostor nevertheless carries chain membership fields.
        start = logs.new_chain_start_row(
            "auth", logs.allocate_sequence(), [impostor],
            bootstrap_reason="migration-bootstrap")
        db.session.add(start)
        db.session.commit()
        _complete_empty_security_chain_starts()

        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == impostor.sequence_no
        assert evaluation.failure_nature == "missing record"
        assert "precedes the documented" in evaluation.failure_message


def test_deleted_fixed_security_category_is_not_invisible(app):
    with app.app_context():
        logs.emit("auth", "auth chain entry before direct deletion",
                  category="auth")
        logs.emit("config", "config chain entry remains as evidence",
                  category="config")
        _complete_empty_security_chain_starts()
        assert logs.evaluate_operational_chain().status == "verified"

        OperationalLog.query.filter_by(category="auth").delete()
        db.session.commit()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.failure_nature == "missing record"
        assert "category auth" in evaluation.failure_message
        assert "documented operational.chain_started" in evaluation.failure_message


def test_replaced_chain_segment_fails_at_first_unreplaced_successor(app):
    with app.app_context():
        rows = [logs.emit("auth", f"segment replacement original {index}",
                          category="auth")
                for index in range(4)]
        _complete_empty_security_chain_starts()
        assert logs.evaluate_operational_chain().status == "verified"

        replaced = rows[1:3]
        for index, row in enumerate(replaced, 1):
            row.message = f"substituted chain segment row {index}"
            row.message_full_hash = logs.sha256_text(row.message)
        replaced[0].record_hash = logs.compute_record_hash(
            replaced[0], replaced[0].previous_hash)
        replaced[1].previous_hash = replaced[0].record_hash
        replaced[1].record_hash = logs.compute_record_hash(
            replaced[1], replaced[1].previous_hash)
        db.session.commit()

        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == rows[3].sequence_no
        assert evaluation.failure_nature == "broken link"


def test_deleted_middle_chain_row_breaks_following_link(app):
    with app.app_context():
        rows = [logs.emit("auth", f"middle deletion original {index}",
                          category="auth")
                for index in range(3)]
        _complete_empty_security_chain_starts()
        assert logs.evaluate_operational_chain().status == "verified"
        following_sequence = rows[2].sequence_no

        db.session.delete(rows[1])
        db.session.commit()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == following_sequence
        assert evaluation.failure_nature == "broken link"


def test_request_context_supplies_correlation_id_automatically(app):
    with app.test_request_context("/system/logs"):
        row = logs.emit("system", "request-scoped operational event")
        assert row.correlation_id
        assert row.correlation_id == g.audit_request_id
        explicit = logs.emit("system", "explicit correlation wins",
                             correlation_id="caller-supplied")
        assert explicit.correlation_id == "caller-supplied"


def test_migration_chain_start_hash_survives_database_round_trip(app):
    migration_path = (Path(__file__).resolve().parent.parent /
                      "migrations/versions/d14e5f6a7b82_gx_operational_log.py")
    spec = importlib.util.spec_from_file_location("gx_operational_log_migration",
                                                  migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    legacy_row = {
        "id": 1,
        "occurred_at": datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        "severity": "critical", "component": "dispatch", "category": "system",
        "project_id": "PRJ", "execution_id": "EX", "worker_id": "W",
        "correlation_id": "REQ", "source": "portal",
        "message": "pre-upgrade critical row", "details": "legacy details",
    }
    enriched = migration._row_namespace(
        legacy_row, None, "migration-test-instance", "2.9.0-test")
    assert enriched.event_code == "operational.critical"
    assert enriched.outcome == "failed"

    with app.app_context():
        # Simulate the migration boundary: pre-upgrade rows have no sequence
        # numbers, so no sequence-bearing rows exist when chain starts insert.
        OperationalLog.query.delete()
        db.session.commit()
        db.session.add(OperationalLog(
            id=legacy_row["id"], occurred_at=legacy_row["occurred_at"],
            severity=legacy_row["severity"], component=legacy_row["component"],
            category=legacy_row["category"], project_id=legacy_row["project_id"],
            execution_id=legacy_row["execution_id"],
            worker_id=legacy_row["worker_id"],
            correlation_id=legacy_row["correlation_id"],
            source=legacy_row["source"], message=legacy_row["message"],
            details=legacy_row["details"]))
        db.session.commit()
        inserted = migration._insert_operational_chain_starts(
            db.session.connection(), [legacy_row], "migration-test-instance")
        assert inserted == 5
        db.session.execute(text(
            "UPDATE operational_log_sequence_state SET next_sequence = :next "
            "WHERE id = 1"), {"next": inserted + 1})
        db.session.commit()
        starts = OperationalLog.query.filter_by(
            event_code=CHAIN_START_EVENT_CODE).order_by(
            OperationalLog.sequence_no).all()
        assert len(starts) == 5
        assert {row.category for row in starts} == {
            "audit-system", "auth", "config", "storage", "system"}
        assert all(row.previous_hash == ZERO_HASH for row in starts)
        assert all(row.record_hash for row in starts)
        start = next(row for row in starts if row.category == "system")
        assert start.sequence_no == 5
        detail = json.loads(start.details)
        assert detail["legacy_record_count"] == 1
        assert detail["legacy_range_sha256"]
        assert detail["bootstrap_reason"] == "migration-bootstrap"
        for category in ("audit-system", "auth", "config", "storage"):
            empty_start = next(row for row in starts if row.category == category)
            empty_detail = json.loads(empty_start.details)
            assert empty_detail["legacy_record_count"] == 0
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "verified", evaluation
        assert evaluation.checked_count == 5


def test_migration_bootstraps_security_categories_without_legacy_rows(app):
    migration_path = (Path(__file__).resolve().parent.parent /
                      "migrations/versions/d14e5f6a7b82_gx_operational_log.py")
    spec = importlib.util.spec_from_file_location("gx_operational_log_migration_empty",
                                                  migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with app.app_context():
        OperationalLog.query.delete()
        db.session.commit()
        inserted = migration._insert_operational_chain_starts(
            db.session.connection(), [], "migration-test-instance")
        assert inserted == 4
        db.session.execute(text(
            "UPDATE operational_log_sequence_state SET next_sequence = :next "
            "WHERE id = 1"), {"next": inserted + 1})
        db.session.commit()
        starts = OperationalLog.query.filter_by(
            event_code=CHAIN_START_EVENT_CODE).all()
        assert {row.category for row in starts} == {
            "audit-system", "auth", "config", "storage"}
        assert all(json.loads(row.details)["legacy_record_count"] == 0
                   for row in starts)
        assert all(json.loads(row.details)["bootstrap_reason"] ==
                   "migration-bootstrap" for row in starts)

        first_post_upgrade = logs.emit("auth", "first post-upgrade auth entry",
                                       category="auth")
        auth_start = next(row for row in starts if row.category == "auth")
        assert first_post_upgrade.previous_hash == auth_start.record_hash
        assert OperationalLog.query.filter_by(
            category="auth", event_code=CHAIN_START_EVENT_CODE).count() == 1


def test_ordinary_category_critical_chain_begins_with_start(app):
    with app.app_context():
        ordinary = logs.emit("system", "ordinary system event", category="system")
        assert ordinary.record_hash == ""
        critical = logs.emit("system", "first critical system event",
                             severity="critical", category="system")
        start = OperationalLog.query.filter_by(
            category="system", event_code=CHAIN_START_EVENT_CODE).one()
        assert ordinary.sequence_no < start.sequence_no < critical.sequence_no
        assert start.previous_hash == ZERO_HASH
        assert critical.previous_hash == start.record_hash
        detail = json.loads(start.details)
        assert detail["legacy_record_count"] == 0
        assert detail["chain_scope"] == "critical-severity entries"
        assert detail["bootstrap_reason"] == "runtime-first-chained-entry"
        security_heads = _complete_empty_security_chain_starts()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "verified", evaluation
        assert evaluation.checked_count == 2 + security_heads


def test_first_chained_entry_publishes_start_before_row(app, monkeypatch):
    from testorchestrator import log_output

    published = []
    monkeypatch.setattr(log_output, "publish", published.append)
    with app.app_context():
        row = logs.emit("auth", "first externally published auth entry",
                        category="auth")
        assert [payload["event_name"] for payload in published] == [
            CHAIN_START_EVENT_CODE, "operational.auth_event"]
        assert [payload["sequence_no"] for payload in published] == [
            row.sequence_no - 1, row.sequence_no]
        assert published[0]["details"]["record_hash"] == row.previous_hash


def test_zero_link_head_backfill_relinks_pre_fix_chain(app):
    migration_path = (Path(__file__).resolve().parent.parent /
                      "migrations/versions/c81d0e1f2a3b_gx_operational_chain_start_backfill.py")
    spec = importlib.util.spec_from_file_location("gx_operational_chain_backfill",
                                                  migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def defective_row(sequence, message, previous_hash):
        row = OperationalLog(
            occurred_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            severity="info", component="auth", category="auth", source="portal",
            message=message, details="", sequence_no=sequence,
            instance_id="pre-fix-instance", product_version="2.9.0-pre",
            event_code="operational.auth_event", outcome="success",
            actor_user_id=None, message_truncated=False,
            message_full_hash=logs.sha256_text(message),
            previous_hash=previous_hash)
        row.record_hash = logs.compute_record_hash(row, previous_hash)
        return row

    with app.app_context():
        OperationalLog.query.delete()
        logs.OperationalLogSequenceState.query.delete()
        db.session.add(logs.OperationalLogSequenceState(id=1, next_sequence=3))
        first = defective_row(1, "pre-fix zero-link head", ZERO_HASH)
        db.session.add(first)
        db.session.flush()
        second = defective_row(2, "pre-fix linked successor", first.record_hash)
        db.session.add(second)
        db.session.commit()

        stats = migration._repair_zero_link_chain_heads(
            db.session.connection(), instance_id="pre-fix-instance",
            product_version="2.9.0-test")
        assert stats["relinked_categories"] == {"auth": 2}
        assert stats["repair_start_sequences"]["auth"] == 0
        assert set(stats["missing_security_starts"]) == {
            "audit-system", "config", "storage"}
        db.session.commit()

        rows = OperationalLog.query.order_by(OperationalLog.sequence_no).all()
        auth_rows = [row for row in rows if row.category == "auth"]
        start = auth_rows[0]
        assert start.event_code == CHAIN_START_EVENT_CODE
        assert start.sequence_no == 0
        assert start.previous_hash == ZERO_HASH
        detail = json.loads(start.details)
        assert detail["bootstrap_reason"] == "zero-link-head-backfill"
        assert detail["migration_treatment"] == "zero-link-head-backfill"
        assert detail["relinked_head_sequence"] == 1
        assert detail["relinked_record_count"] == 2
        assert auth_rows[1].sequence_no == 1
        assert auth_rows[1].previous_hash == start.record_hash
        assert auth_rows[2].previous_hash == auth_rows[1].record_hash
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "verified", evaluation
        assert evaluation.checked_count == 6


def test_retention_floor_upgrade_review_and_legal_hold(app, tmp_path):
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        with pytest.raises(RetentionConfigError):
            save_retention_configuration(
                {"auth": 364}, str(tmp_path / "archive"), actor_key="admin",
                actor_user=admin, reason="security floor test")
        db.session.rollback()

        save_retention_configuration(
            {"system": 30, "auth": 365, "config": 365, "storage": 365,
             "audit-system": 365}, str(tmp_path / "archive"),
            actor_key="admin", actor_user=admin,
            reason="initial retention review")
        # Simulate upgrade-carried values that predate the floors.
        for category in ("system", "auth"):
            policy = db.session.get(logs.OperationalLogRetentionPolicy, category)
            policy.retention_days = 7
            policy.reviewed = False
        db.session.commit()

        confirm_retention_review(
            actor_key="admin", actor_user=admin,
            reason="upgrade retention confirmed")
        db.session.commit()
        assert db.session.get(
            logs.OperationalLogRetentionPolicy, "system").retention_days == 30
        auth_policy = db.session.get(
            logs.OperationalLogRetentionPolicy, "auth")
        assert auth_policy.retention_days == 365
        assert auth_policy.reviewed is True
        from testorchestrator.op_log_retention import retention_status
        assert retention_status()["review_pending"] is False

        expired = logs.emit("system", "legal-hold expired row",
                            severity="critical", category="system")
        _make_old(expired)
        db.session.commit()
        set_legal_hold(True, actor_key="admin", actor_user=admin,
                       reason="litigation preservation hold")
        db.session.commit()
        summary = run_retention_once(trigger="test")
        assert summary["legal_hold"] is True
        assert summary["removed_rows"] == 0
        assert db.session.get(OperationalLog, expired.id) is not None
        assert AuditEvent.query.filter(
            AuditEvent.detail.contains("legal hold enabled")).count() >= 1


def test_verified_archive_removal_legacy_rows_chain_boundary_and_tamper_proof(app, tmp_path, monkeypatch):
    with app.app_context():
        legacy = OperationalLog(
            component="system", category="system", severity="critical",
            source="portal", message="legacy pre-chain row", details="")
        db.session.add(legacy)
        db.session.flush()
        old_instant = datetime.now(timezone.utc) - timedelta(days=60)
        legacy.occurred_at = old_instant
        with monkeypatch.context() as time_patch:
            time_patch.setattr(logs, "_now", lambda: old_instant)
            first = logs.emit("system", "first chained expired row",
                              severity="critical", category="system")
            second = logs.emit("system", "second chained expired row",
                               severity="critical", category="system")
        db.session.commit()
        assert legacy.sequence_no is None
        assert second.previous_hash == first.record_hash
        chain_start = OperationalLog.query.filter_by(
            category="system", event_code=CHAIN_START_EVENT_CODE).one()
        chain_start_sequence = chain_start.sequence_no
        assert json.loads(chain_start.details)["legacy_record_count"] == 1

        admin = User.query.filter_by(username="admin").one()
        save_retention_configuration(
            {"system": 30}, str(tmp_path / "archive"), actor_key="admin",
            actor_user=admin, reason="archive retention test")
        db.session.commit()
        summary = run_retention_once(trigger="test")
        assert summary["errors"] == []
        assert summary["removed_rows"] == 4

        archive = OperationalLogArchive.query.filter_by(status="verified").one()
        assert archive.row_count == 4
        assert archive.first_sequence == chain_start_sequence
        assert archive.last_sequence == second.sequence_no
        data_path = tmp_path / "archive" / "system"
        data_files = list(data_path.rglob("*.jsonl"))
        manifest_files = list(data_path.rglob("*.manifest.json"))
        checksum_files = list(data_path.rglob("*.sha256"))
        assert len(data_files) == 1
        assert len(manifest_files) == 1
        assert len(checksum_files) == 2
        archived_rows = [json.loads(line) for line in
                         data_files[0].read_text().splitlines()]
        assert archived_rows[0]["sequence_no"] is None
        assert archived_rows[0]["message"] == "legacy pre-chain row"
        assert archived_rows[-1]["sequence_no"] == second.sequence_no
        manifest = json.loads(manifest_files[0].read_text())
        assert manifest["format_version"] == logs.ARCHIVE_FORMAT
        assert manifest["row_count"] == 4
        assert manifest["data_sha256"] == hashlib.sha256(
            data_files[0].read_bytes()).hexdigest()
        assert manifest["last_chain_hash"] == second.record_hash
        assert db.session.get(OperationalLog, legacy.id) is None
        assert db.session.get(OperationalLog, first.id) is None

        continuation = logs.emit("system", "post-archive critical row",
                                 severity="critical", category="system")
        assert continuation.previous_hash == archive.last_chain_hash
        _complete_empty_security_chain_starts()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "verified", evaluation
        removal_audit = AuditEvent.query.filter(
            AuditEvent.detail.contains(archive.id)).one()
        assert "archived and removed 4 row(s)" in removal_audit.detail_full

        archived_rows[0]["message"] = "substituted archived legacy content"
        archived_rows[0]["message_full_hash"] = hashlib.sha256(
            archived_rows[0]["message"].encode("utf-8")).hexdigest()
        archive_lines = [
            json.dumps(payload, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")).encode("utf-8")
            for payload in archived_rows]
        rewritten_data = b"\n".join(archive_lines) + b"\n"
        data_files[0].write_bytes(rewritten_data)
        manifest["data_sha256"] = hashlib.sha256(rewritten_data).hexdigest()
        manifest["data_size_bytes"] = len(rewritten_data)
        manifest["row_sha256"] = [hashlib.sha256(line).hexdigest()
                                  for line in archive_lines]
        rewritten_manifest = (json.dumps(
            manifest, ensure_ascii=False, sort_keys=True,
            indent=2).encode("utf-8") + b"\n")
        manifest_files[0].write_bytes(rewritten_manifest)
        db.session.execute(text("DROP TRIGGER operational_log_archives_no_update"))
        db.session.execute(text(
            "UPDATE operational_log_archives SET data_sha256 = :data_hash, "
            "manifest_sha256 = :manifest_hash WHERE id = :archive_id"), {
                "data_hash": manifest["data_sha256"],
                "manifest_hash": hashlib.sha256(rewritten_manifest).hexdigest(),
                "archive_id": archive.id})
        db.session.commit()

        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == chain_start_sequence
        assert evaluation.failure_nature == "changed content"
        assert "legacy-range hash" in evaluation.failure_message


def test_archive_verification_failure_prevents_removal(app, tmp_path, monkeypatch):
    with app.app_context():
        row = logs.emit("config", "must survive failed archive verification",
                        category="config")
        _make_old(row)
        db.session.commit()
        admin = User.query.filter_by(username="admin").one()
        # Security-category floor is part of the behaviour under test.
        save_retention_configuration(
            {"config": 365}, str(tmp_path / "archive"), actor_key="admin",
            actor_user=admin, reason="archive failure test")
        db.session.commit()
        row.occurred_at = datetime.now(timezone.utc) - timedelta(days=400)
        db.session.commit()

        from testorchestrator import op_log_retention
        def fail_readback(*args, **kwargs):
            raise op_log_retention.ArchiveVerificationError(
                "simulated read-back checksum mismatch")
        monkeypatch.setattr(op_log_retention, "verify_archive_files", fail_readback)
        summary = run_retention_once(trigger="test")
        assert summary["removed_rows"] == 0
        assert summary["errors"]
        assert db.session.get(OperationalLog, row.id) is not None
        failure = OperationalLogArchive.query.filter_by(status="failed").one()
        assert "simulated read-back checksum mismatch" in failure.verification_error
        assert OperationalLog.query.filter_by(
            event_code="operational.retention_failed", severity="critical").count() >= 1


def test_operational_log_rest_parity_permissions_and_openapi(client, app, tmp_path):
    with app.app_context():
        admin_headers = _api_token("admin")
        non_admin_headers = _api_token("test_manager")
        row = logs.emit("auth", "rest-visible operational event",
                        category="auth", correlation_id="req-rest-gx")
        sequence = row.sequence_no

    denied = client.get("/tm/api/v1/operational-log/events",
                        headers=non_admin_headers)
    assert denied.status_code == 403
    response = client.get(
        "/tm/api/v1/operational-log/events?event_code=operational.auth_event",
        headers=admin_headers)
    assert response.status_code == 200, response.get_json()
    items = response.get_json()["items"]
    match = next(item for item in items if item["sequence_no"] == sequence)
    assert match["event_code"] == "operational.auth_event"
    assert match["request_id"] == "req-rest-gx"
    assert match["instance_id"]
    assert match["record_hash"]

    integrity = client.get("/tm/api/v1/operational-log/integrity",
                           headers=admin_headers)
    assert integrity.status_code == 200
    # A status read is deliberately honest and non-blocking: before the
    # background engine has completed a verification it reports unverified
    # rather than synchronously recomputing a potentially large chain.
    assert integrity.get_json()["status"] == "unverified"

    missing_reason = client.post(
        "/tm/api/v1/operational-log/retention", headers=admin_headers,
        json={"policies": {"system": 30}, "archive_path": str(tmp_path / "archive")})
    assert missing_reason.status_code == 400
    saved = client.post(
        "/tm/api/v1/operational-log/retention", headers=admin_headers,
        json={"policies": {"system": 30},
              "archive_path": str(tmp_path / "archive"),
              "reason": "REST retention configuration"})
    assert saved.status_code == 200, saved.get_json()
    assert saved.get_json()["policies"]["system"]["retention_days"] == 30
    assert saved.get_json()["policies"]["audit-trail"]["retention_days"] is None
    assert saved.get_json()["policies"]["audit-trail"]["floor_days"] == 0

    hold_denied = client.post(
        "/tm/api/v1/operational-log/legal-hold", headers=admin_headers,
        json={"enabled": True, "reason": "short"})
    assert hold_denied.status_code == 400
    hold = client.post(
        "/tm/api/v1/operational-log/legal-hold", headers=admin_headers,
        json={"enabled": True, "reason": "REST legal preservation hold"})
    assert hold.status_code == 200, hold.get_json()
    assert hold.get_json()["enabled"] is True
    run = client.post("/tm/api/v1/operational-log/retention/run",
                      headers=admin_headers, json={})
    assert run.status_code == 200
    assert run.get_json()["legal_hold"] is True

    archives = client.get("/tm/api/v1/operational-log/archives",
                          headers=admin_headers)
    assert archives.status_code == 200
    output = client.get("/tm/api/v1/operational-log/external-output",
                        headers=admin_headers)
    assert output.status_code == 200
    assert "buffered" in output.get_json()
    assert "last_success_at" in output.get_json()
    catalogue = client.get("/tm/api/v1/audit/catalogue", headers=admin_headers)
    assert catalogue.status_code == 200
    assert any(row["log_type"] == "operational" and
               row["code"] == "operational.chain_started"
               for row in catalogue.get_json()["items"])

    openapi = client.get("/tm/api/v1/openapi.json", headers=admin_headers)
    assert openapi.status_code == 200
    document = openapi.get_json()
    paths = document["paths"]
    for path in ("/operational-log/events", "/operational-log/integrity",
                 "/operational-log/retention", "/operational-log/legal-hold",
                 "/operational-log/archives", "/operational-log/external-output"):
        assert path in paths
    event_params = {row["name"] for row in
                    paths["/operational-log/events"]["get"].get("parameters", [])}
    assert {"event_code", "outcome", "correlation_id", "request_id",
            "from", "to", "page", "per_page"} <= event_params
    schemas = document["components"]["schemas"]
    assert "OperationalLogEvent" in schemas
    assert "OperationalLogArchive" in schemas
    assert "OperationalLogRetentionStatus" in schemas


def test_operational_seals_external_anchor_and_archive_aware_verification(app, tmp_path, monkeypatch):
    from testorchestrator import settings as settings_mod
    from testorchestrator.op_log_integrity import (
        create_operational_log_seals, perform_operational_integrity_verification)
    from testorchestrator.logs import OperationalLogSeal

    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        anchor = tmp_path / "operational-seals.jsonl"
        settings_mod.set("audit_seal_external_path", str(anchor))
        db.session.commit()
        old_instant = datetime.now(timezone.utc) - timedelta(days=400)
        with monkeypatch.context() as time_patch:
            time_patch.setattr(logs, "_now", lambda: old_instant)
            first = logs.emit("auth", "first sealed auth entry", category="auth")
        assert first.record_hash
        logs.emit("config", "sealed config entry", category="config")
        _complete_empty_security_chain_starts()
        seals = create_operational_log_seals(
            seal_type="on_demand", actor_user=admin,
            actor_key="admin", commit=True)
        categories = {seal.category for seal in seals}
        assert {"auth", "config"} <= categories
        assert all(seal.external_status == "written" for seal in seals)
        assert all(seal.last_hash and seal.seal_hash for seal in seals)
        lines = [json.loads(line) for line in anchor.read_text().splitlines()]
        operational_lines = [line for line in lines if line.get(
            "format") == "operational-log-seal-sha256-v1"]
        assert {line.get("category") for line in operational_lines} >= {
            "auth", "config"}
        assert {line.get("seal_hash") for line in operational_lines} >= {
            seal.seal_hash for seal in seals}

        run = perform_operational_integrity_verification(
            trigger_source="manual", actor_user=admin, actor_key="admin")
        assert run.status == "verified"
        assert run.seal_count == OperationalLogSeal.query.count()

        # Once the sealed prefix is archive-first removed, verification still
        # recomputes across the open archive plus the live continuation rather
        # than treating removal as a chain break or the seal as unverifiable.
        save_retention_configuration(
            {"auth": 365}, str(tmp_path / "archive"), actor_key="admin",
            actor_user=admin, reason="sealed archive continuity")
        db.session.commit()
        summary = run_retention_once(trigger="test")
        assert summary["errors"] == []
        assert OperationalLog.query.filter_by(category="auth").count() == 0
        from testorchestrator.op_log_integrity import evaluate_operational_integrity
        assert evaluate_operational_integrity().status == "verified"
        continuation = logs.emit("auth", "post-archive auth entry",
                                 category="auth")
        archive = OperationalLogArchive.query.filter_by(
            category="auth", status="verified").one()
        assert continuation.previous_hash == archive.last_chain_hash

        archived_run = perform_operational_integrity_verification(
            trigger_source="manual", actor_user=admin, actor_key="admin")
        assert archived_run.status == "verified"
        assert archived_run.failure_nature == ""


def test_operational_external_anchor_tamper_fails_seal_verification(app, tmp_path):
    from testorchestrator import settings as settings_mod
    from testorchestrator.op_log_integrity import (
        create_operational_log_seals, evaluate_operational_integrity)

    with app.app_context():
        anchor = tmp_path / "operational-seals.jsonl"
        settings_mod.set("audit_seal_external_path", str(anchor))
        db.session.commit()
        logs.emit("config", "anchored config entry", category="config")
        _complete_empty_security_chain_starts()
        seals = create_operational_log_seals(commit=True)
        assert seals
        assert evaluate_operational_integrity().status == "verified"
        anchor.write_text("[]\n", encoding="utf-8")
        evaluation = evaluate_operational_integrity()
        assert evaluation.status == "failed"
        assert evaluation.failure_nature == "seal mismatch"
        assert evaluation.first_failing_sequence == seals[0].last_sequence


def test_operational_integrity_browser_rest_and_openapi(client, app, tmp_path):
    from testorchestrator.logs import (OperationalLogIntegrityRun,
                                       OperationalLogSeal)

    with app.app_context():
        admin_headers = _api_token("admin")
        non_admin_headers = _api_token("test_manager")
        logs.emit("config", "browser-visible config entry", category="config")
        _complete_empty_security_chain_starts()

    client.post("/login", data={"username": "admin",
                                "password": "TestPassword-12345"})
    page = client.get("/system/logs/retention")
    assert page.status_code == 200
    assert b'name="retention_audit-trail"' in page.data
    assert b"Write seal now" in page.data
    assert b"Verify integrity now" in page.data

    sealed = client.post("/system/logs/integrity/seal", follow_redirects=True)
    assert sealed.status_code == 200
    with app.app_context():
        assert OperationalLogSeal.query.count() >= 1

    started = client.post("/system/logs/integrity/verify", follow_redirects=True)
    assert started.status_code == 200
    with app.app_context():
        latest = OperationalLogIntegrityRun.query.order_by(
            OperationalLogIntegrityRun.finished_at.desc()).first()
        # The browser action is asynchronous; if the worker thread has not
        # committed yet, wait briefly rather than testing thread timing.
    if latest is None:
        import time
        for _ in range(40):
            time.sleep(0.05)
            with app.app_context():
                latest = OperationalLogIntegrityRun.query.order_by(
                    OperationalLogIntegrityRun.finished_at.desc()).first()
            if latest is not None:
                break
    assert latest is not None
    assert latest.status == "verified"

    denied = client.post("/tm/api/v1/operational-log/integrity/seals",
                         headers=non_admin_headers)
    assert denied.status_code == 403
    api_sealed = client.post("/tm/api/v1/operational-log/integrity/seals",
                             headers=admin_headers)
    assert api_sealed.status_code == 201, api_sealed.get_json()
    assert api_sealed.get_json()["items"]
    assert api_sealed.get_json()["items"][0]["category"]

    api_started = client.post(
        "/tm/api/v1/operational-log/integrity/verifications",
        headers=admin_headers)
    assert api_started.status_code == 202, api_started.get_json()
    run_id = api_started.get_json()["id"]
    import time
    for _ in range(40):
        with app.app_context():
            run = db.session.get(OperationalLogIntegrityRun, run_id)
        if run is not None:
            break
        time.sleep(0.05)
    assert run is not None
    fetched = client.get(
        f"/tm/api/v1/operational-log/integrity/verifications/{run_id}",
        headers=admin_headers)
    assert fetched.status_code == 200
    assert fetched.get_json()["status"] == "verified"

    status = client.get("/tm/api/v1/operational-log/integrity",
                        headers=admin_headers)
    assert status.status_code == 200
    payload = status.get_json()
    assert payload["status"] == "verified"
    assert payload["latest_verification"]["id"] == run_id
    assert payload["latest_seals"]
    assert payload["external_anchoring"]["configured"] is False

    seals_page = client.get("/tm/api/v1/operational-log/integrity/seals",
                            headers=admin_headers)
    assert seals_page.status_code == 200
    assert seals_page.get_json()["items"]
    verifications_page = client.get(
        "/tm/api/v1/operational-log/integrity/verifications",
        headers=admin_headers)
    assert verifications_page.status_code == 200
    assert verifications_page.get_json()["items"]

    openapi = client.get("/tm/api/v1/openapi.json", headers=admin_headers)
    assert openapi.status_code == 200
    document = openapi.get_json()
    paths = document["paths"]
    for path in ("/operational-log/integrity/seals",
                 "/operational-log/integrity/verifications",
                 "/operational-log/integrity/verifications/{run_id}"):
        assert path in paths
    schemas = document["components"]["schemas"]
    assert "OperationalLogSeal" in schemas
    assert "OperationalLogIntegrityRun" in schemas



def _write_expired_audit_event(days=400, *, large_value=False):
    """Write one legitimately chained audit row at an expired server instant."""
    from testorchestrator import audit_foundation, audit_integrity
    from testorchestrator.audit_foundation import write_audit_record

    admin = User.query.filter_by(username="admin").one()
    expired_instant = datetime.now(timezone.utc) - timedelta(days=days)
    changes = None
    if large_value:
        changes = {"large_text": {"old": "old-value-" + "x" * 5000,
                                  "new": "new-value"}}
    with pytest.MonkeyPatch.context() as time_patch:
        time_patch.setattr(audit_foundation, "utcnow", lambda: expired_instant)
        # The artificial historical row is test fixture data, not evidence of a
        # backwards clock. Sequence/hash chaining remains fully real.
        time_patch.setattr(audit_integrity, "latest_chain_occurred_at", lambda: None)
        row = write_audit_record(
            admin.username, "settings.retention_changed",
            "expired audit retention archive target",
            actor_user=admin, object_type="settings",
            object_id="audit-archive-test", reason="expired audit fixture row",
            enforce_reason=True, source="system", changes=changes)
    db.session.commit()
    return int(row.id)


def test_audit_trail_verified_archive_removal_and_chain_reconstruction(app, tmp_path):
    from testorchestrator.audit_integrity import evaluate_audit_chain
    from testorchestrator.models import AuditActorIdentity, AuditEventValue

    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        target_id = _write_expired_audit_event(large_value=True)
        save_retention_configuration(
            {"audit-trail": 365}, str(tmp_path / "archive"),
            actor_key="admin", actor_user=admin,
            reason="audit archive retention test")
        db.session.commit()

        summary = run_retention_once(trigger="test")
        assert summary["errors"] == []
        assert summary["removed_rows"] >= 1
        assert db.session.get(AuditEvent, target_id) is None
        assert AuditEventValue.query.filter_by(audit_event_id=target_id).count() == 0
        assert AuditActorIdentity.query.filter_by(audit_event_id=target_id).count() == 0

        archive = OperationalLogArchive.query.filter_by(
            category="audit-trail", status="verified").one()
        assert archive.format_version == "audit-trail-archive/1.0"
        assert str(target_id) in archive.row_ids_csv.split(",")
        assert archive.row_count == len(archive.row_ids_csv.split(","))
        data_path = Path(archive.data_path)
        manifest_path = Path(archive.manifest_path)
        payloads = [json.loads(line) for line in
                    data_path.read_text(encoding="utf-8").splitlines()]
        payload = next(row for row in payloads if int(row["id"]) == target_id)
        assert payload["identity"]["username"] == "admin"
        assert payload["oversize_values"]
        assert payload["oversize_values"][0]["value_text"].startswith("old-value-")
        assert payload["record_hash"]
        assert payload["previous_hash"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["format_version"] == "audit-trail-archive/1.0"
        assert manifest["includes_identity_snapshots"] is True
        assert manifest["includes_oversize_change_values"] is True
        assert manifest["row_ids_csv"] == archive.row_ids_csv

        removal_audit = AuditEvent.query.filter(
            AuditEvent.object_type == "audit_trail",
            AuditEvent.detail.contains(archive.id)).one()
        assert "archived and removed" in removal_audit.detail_full
        assert archive.id in removal_audit.detail_full
        assert evaluate_audit_chain().status == "verified"
        _complete_empty_security_chain_starts()
        from testorchestrator.op_log_integrity import evaluate_operational_integrity
        assert evaluate_operational_integrity().status == "verified"

        # Even after the controlled path has run, ordinary direct deletion is
        # still rejected by the database barrier rather than by convention.
        remaining_id = AuditEvent.query.order_by(AuditEvent.id.asc()).first().id
        delete_statement = text("DELETE FROM audit_events WHERE id = :id")
        delete_params = {"id": remaining_id}
        with pytest.raises(Exception):
            db.session.execute(delete_statement, delete_params)
        db.session.rollback()
        assert evaluate_audit_chain().status == "verified"


def test_audit_archive_verification_failure_prevents_removal(app, tmp_path, monkeypatch):
    from testorchestrator.models import AuditArchiveDeletePermit

    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        target_id = _write_expired_audit_event()
        save_retention_configuration(
            {"audit-trail": 365}, str(tmp_path / "archive"),
            actor_key="admin", actor_user=admin,
            reason="audit archive failure test")
        db.session.commit()

        from testorchestrator import op_log_retention
        def fail_readback(*args, **kwargs):
            raise op_log_retention.ArchiveVerificationError(
                "simulated audit archive mismatch")
        monkeypatch.setattr(op_log_retention, "verify_archive_files", fail_readback)
        summary = run_retention_once(trigger="test")
        assert summary["errors"]
        assert summary["removed_rows"] == 0
        assert db.session.get(AuditEvent, target_id) is not None
        assert AuditArchiveDeletePermit.query.count() == 0
        failure = OperationalLogArchive.query.filter_by(
            category="audit-trail", status="failed").one()
        assert "simulated audit archive mismatch" in failure.verification_error


def test_audit_retention_floor_and_legal_hold(app, tmp_path):
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        with pytest.raises(RetentionConfigError):
            save_retention_configuration(
                {"audit-trail": 400, "auth": 365}, str(tmp_path / "archive"),
                actor_key="admin", actor_user=admin,
                reason="audit floor validation test")
        db.session.rollback()

        save_retention_configuration(
            {"audit-trail": 400, "auth": 400, "config": 400,
             "storage": 400, "audit-system": 400},
            str(tmp_path / "archive"), actor_key="admin", actor_user=admin,
            reason="audit floor configuration test")
        db.session.commit()
        auth_policy = db.session.get(logs.OperationalLogRetentionPolicy, "auth")
        assert auth_policy.floor_days == 400
        assert auth_policy.retention_days == 400

        target_id = _write_expired_audit_event(days=401)
        set_legal_hold(True, actor_key="admin", actor_user=admin,
                       reason="audit litigation preservation")
        db.session.commit()
        summary = run_retention_once(trigger="test")
        assert summary["legal_hold"] is True
        assert summary["removed_rows"] == 0
        assert db.session.get(AuditEvent, target_id) is not None
        assert OperationalLogArchive.query.filter_by(
            category="audit-trail", status="verified").count() == 0


def test_archived_chain_start_remains_single_chain_anchor(app, tmp_path):
    from testorchestrator.audit_foundation import write_audit_record
    from testorchestrator.audit_integrity import (CHAIN_START_EVENT_CODE,
                                                  chain_start,
                                                  evaluate_audit_chain)
    from testorchestrator.op_log_retention import archive_and_remove_audit_batch

    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        save_retention_configuration(
            {"audit-trail": 365}, str(tmp_path / "archive"),
            actor_key="admin", actor_user=admin,
            reason="audit chain anchor archive test")
        db.session.commit()
        start = chain_start()
        assert start is not None
        start_id = int(start.id)

        archive = archive_and_remove_audit_batch([start])
        assert db.session.get(AuditEvent, start_id) is None
        assert archive.first_row_id == start_id

        row = write_audit_record(
            admin.username, "settings.retention_changed",
            "post-anchor-archive audit write", actor_user=admin,
            object_type="settings", object_id="post-archive-anchor",
            reason="post archive chain write", enforce_reason=True,
            source="system")
        db.session.commit()
        assert row.event_code != CHAIN_START_EVENT_CODE
        assert AuditEvent.query.filter_by(
            event_code=CHAIN_START_EVENT_CODE).count() == 0
        assert evaluate_audit_chain().status == "verified"


def test_missing_audit_archive_is_missing_record_integrity_failure(app, tmp_path):
    from testorchestrator.audit_integrity import (MISSING_RECORD_FAILURE,
                                                  evaluate_audit_chain)

    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        _write_expired_audit_event()
        save_retention_configuration(
            {"audit-trail": 365}, str(tmp_path / "archive"),
            actor_key="admin", actor_user=admin,
            reason="missing audit archive test")
        db.session.commit()
        summary = run_retention_once(trigger="test")
        assert summary["errors"] == []
        archive = OperationalLogArchive.query.filter_by(
            category="audit-trail", status="verified").one()
        assert evaluate_audit_chain().status == "verified"

        Path(archive.data_path).unlink()
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "failed"
        assert evaluation.failure_nature == MISSING_RECORD_FAILURE
        assert str(archive.id) in evaluation.failure_message


def test_audit_seal_verification_reconstructs_archived_covered_row(app, tmp_path):
    from testorchestrator.audit_integrity import (chain_tip, create_audit_seal,
                                                  evaluate_audit_chain)
    from testorchestrator.op_log_retention import archive_and_remove_audit_batch

    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        save_retention_configuration(
            {"audit-trail": 365}, str(tmp_path / "archive"),
            actor_key="admin", actor_user=admin,
            reason="sealed audit archive test")
        db.session.commit()
        tip = chain_tip()
        seal = create_audit_seal(actor_user=admin, actor_key="admin", commit=True)
        assert int(tip.sequence_no) == int(seal.last_sequence)

        archive_and_remove_audit_batch([tip])
        assert db.session.get(AuditEvent, int(tip.id)) is None
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "verified"
        assert evaluation.seal_count >= 1
