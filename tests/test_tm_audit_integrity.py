"""Focused Delta-3 audit integrity-chain tests."""

import json
from datetime import datetime, timedelta, timezone
from threading import Barrier, Thread

import pytest
from sqlalchemy.exc import DatabaseError
from sqlalchemy import text

from testorchestrator import modules
from testorchestrator.audit_foundation import write_audit_record
from testorchestrator.audit_integrity import (
    CHAIN_START_EVENT_CODE, ZERO_HASH, canonical_datetime,
    compute_record_hash, create_audit_seal, evaluate_audit_chain,
    perform_integrity_verification)
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import AuditEvent, AuditIntegrityRun, AuditSeal, User
from testorchestrator import settings as settings_mod
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import utcnow


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _write_pair():
    first = write_audit_record(
        "admin", "system.operation", "integrity first",
        object_type="test", object_id="one")
    second = write_audit_record(
        "admin", "system.operation", "integrity second",
        object_type="test", object_id="two")
    db.session.commit()
    return first, second


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="audit-integrity-test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_chain_start_links_and_verification_pass(app):
    with app.app_context():
        first, second = _write_pair()
        start = AuditEvent.query.filter_by(
            event_code=CHAIN_START_EVENT_CODE).one()
        assert start.sequence_no == 0
        assert start.previous_hash == ZERO_HASH
        assert start.record_hash == compute_record_hash(start)
        predecessor = AuditEvent.query.filter_by(
            sequence_no=first.sequence_no - 1).one()
        assert first.sequence_no > start.sequence_no
        assert first.previous_hash == predecessor.record_hash
        assert second.previous_hash == first.record_hash
        assert first.record_hash == compute_record_hash(first)
        assert second.record_hash == compute_record_hash(second)
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "verified"
        assert evaluation.checked_count >= 3


def test_sqlite_database_barrier_rejects_update_and_delete(app):
    with app.app_context():
        first, _second = _write_pair()
        with pytest.raises(DatabaseError, match="audit records are immutable"):
            db.session.execute(text(
                "UPDATE audit_events SET detail = 'tampered' WHERE id = :id"),
                {"id": first.id})
        db.session.rollback()
        with pytest.raises(DatabaseError, match="audit records are immutable"):
            db.session.execute(text(
                "DELETE FROM audit_events WHERE id = :id"), {"id": first.id})
        db.session.rollback()
        assert "integrity first" in db.session.get(AuditEvent, first.id).detail_full


def test_verification_reports_exact_first_changed_sequence(app):
    with app.app_context():
        first, _second = _write_pair()
        # Barrier bypass simulates an attacker/operator with DDL rights; the
        # chain verifier must still detect the resulting content manipulation.
        db.session.execute(text("DROP TRIGGER audit_audit_events_no_update"))
        db.session.execute(text(
            "UPDATE audit_events SET detail_full = 'tampered' WHERE id = :id"),
            {"id": first.id})
        db.session.commit()
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == first.sequence_no
        assert evaluation.failure_nature == "changed content"
        run = perform_integrity_verification(trigger_source="manual")
        assert run.status == "failed"
        assert AuditEvent.query.filter_by(
            event_code="audit.integrity_verified").count() >= 1
        assert run.first_failing_sequence == first.sequence_no
        alarm = OperationalLog.query.filter_by(
            severity="critical", details="integrity_failure").one()
        assert "sequence" in alarm.message


def test_external_file_seal_and_anchor_verification(app, tmp_path):
    anchor = tmp_path / "seals.jsonl"
    with app.app_context():
        settings_mod.set("audit_seal_external_path", str(anchor))
        _write_pair()
        seal = create_audit_seal(seal_type="on_demand", actor_key="admin",
                                 commit=True)
        assert seal.external_status == "written"
        assert anchor.exists()
        lines = [json.loads(line) for line in anchor.read_text().splitlines()]
        assert any(line.get("seal_hash") == seal.seal_hash for line in lines)
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "verified"
        assert evaluation.external_status == "configured"

        anchor.write_text("[]\n", encoding="utf-8")
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "failed"
        assert evaluation.failure_nature == "seal mismatch"
        assert evaluation.first_failing_sequence == seal.last_sequence


def test_unconfigured_anchor_is_honest_but_internal_verification_passes(app):
    with app.app_context():
        _write_pair()
        seal = create_audit_seal(seal_type="daily", commit=True)
        assert seal.external_status == "not_configured"
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "verified"
        assert evaluation.external_status == "not_configured"


def test_clock_never_goes_backwards_and_anomaly_is_chained(app, monkeypatch):
    with app.app_context():
        first, _ = _write_pair()
        import testorchestrator.audit_foundation as foundation
        past = first.occurred_at - timedelta(days=1)
        if past.tzinfo is None:
            past = past.replace(tzinfo=timezone.utc)
        monkeypatch.setattr(foundation, "utcnow", lambda: past)
        write_audit_record(
            "admin", "system.operation", "after clock moved backwards",
            object_type="test", object_id="clock")
        db.session.commit()
        anomaly = AuditEvent.query.filter_by(event_code="audit.clock_anomaly").one()
        ordinary = AuditEvent.query.filter_by(
            object_type="test", object_id="clock").one()
        assert anomaly.sequence_no < ordinary.sequence_no
        assert anomaly.occurred_at < ordinary.occurred_at
        assert ordinary.occurred_at > first.occurred_at
        assert evaluate_audit_chain().status == "verified"
        assert OperationalLog.query.filter_by(details="clock_anomaly").count() == 1


def test_equal_clock_ticks_are_not_backwards_or_anomalous(app, monkeypatch):
    with app.app_context():
        initial = write_audit_record(
            "admin", "system.operation", "before equal clock tick",
            object_type="test", object_id="clock-equal-seed")
        db.session.commit()
        tick = initial.occurred_at
        if tick.tzinfo is None:
            tick = tick.replace(tzinfo=timezone.utc)

        import testorchestrator.audit_foundation as foundation
        monkeypatch.setattr(foundation, "utcnow", lambda: tick)
        first_equal = write_audit_record(
            "admin", "system.operation", "first equal clock tick",
            object_type="test", object_id="clock-equal-first")
        second_equal = write_audit_record(
            "admin", "system.operation", "second equal clock tick",
            object_type="test", object_id="clock-equal-second")
        db.session.commit()

        assert canonical_datetime(first_equal.occurred_at) == canonical_datetime(tick)
        assert canonical_datetime(second_equal.occurred_at) == canonical_datetime(tick)
        assert second_equal.sequence_no == first_equal.sequence_no + 1
        assert second_equal.previous_hash == first_equal.record_hash
        assert AuditEvent.query.filter_by(
            event_code="audit.clock_anomaly").count() == 0
        assert OperationalLog.query.filter_by(details="clock_anomaly").count() == 0
        assert evaluate_audit_chain().status == "verified"


def test_identity_pseudonymisation_does_not_break_verification(app):
    from testorchestrator.audit_foundation import pseudonymise_audit_identity
    with app.app_context():
        user = User.query.filter_by(username="po").one()
        write_audit_record(
            user.username, "system.operation", "identity chain footprint",
            actor_user=user, object_type="user", object_id=str(user.id))
        db.session.commit()
        pseudonymise_audit_identity(
            user, actor_username="admin", reason="lawful erasure request")
        db.session.commit()
        assert evaluate_audit_chain().status == "verified"


def test_rest_parity_config_seal_verify_openapi(client, app, tmp_path):
    with app.app_context():
        headers = _api_token()
        _write_pair()
    anchor = tmp_path / "api-seals.jsonl"
    bad = client.post("/tm/api/v1/audit/integrity/config", headers=headers,
                      json={"external_file_path": str(anchor), "reason": "short"})
    assert bad.status_code == 400
    saved = client.post(
        "/tm/api/v1/audit/integrity/config", headers=headers,
        json={"external_file_path": str(anchor),
              "reason": "separate compliance storage"})
    assert saved.status_code == 200, saved.get_json()
    assert saved.get_json()["external_anchoring"]["configured"] is True

    sealed = client.post("/tm/api/v1/audit/integrity/seals", headers=headers)
    assert sealed.status_code == 201, sealed.get_json()
    assert sealed.get_json()["external_status"] == "written"
    seals = client.get("/tm/api/v1/audit/integrity/seals", headers=headers)
    assert seals.status_code == 200
    assert seals.get_json()["items"][0]["seal_hash"] == sealed.get_json()["seal_hash"]
    events = client.get("/tm/api/v1/audit/events", headers=headers)
    assert events.status_code == 200
    chained = next(row for row in events.get_json()["items"]
                   if row["sequence_no"] is not None)
    assert len(chained["previous_hash"]) == 64
    assert len(chained["record_hash"]) == 64

    started = client.post("/tm/api/v1/audit/integrity/verifications", headers=headers)
    assert started.status_code == 202
    run_id = started.get_json()["id"]
    # The endpoint is intentionally non-blocking. Complete the same engine
    # synchronously for deterministic behavior evidence if the worker thread
    # has not already persisted this id.
    with app.app_context():
        if db.session.get(AuditIntegrityRun, run_id) is None:
            import time
            for _ in range(40):
                if db.session.get(AuditIntegrityRun, run_id) is not None:
                    break
                time.sleep(0.05)
    with app.app_context():
        assert db.session.get(AuditIntegrityRun, run_id) is not None
    fetched = client.get(
        f"/tm/api/v1/audit/integrity/verifications/{run_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.get_json()["status"] == "verified"

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert openapi.status_code == 200
    paths = openapi.get_json()["paths"]
    assert "/audit/integrity/seals" in paths
    assert "/audit/integrity/verifications" in paths
    assert "AuditSeal" in openapi.get_json()["components"]["schemas"]


def test_health_page_reports_unconfigured_external_anchor(client, app):
    client.post("/login", data={"username": "admin",
                                "password": "TestPassword-12345"})
    response = client.get("/system/health")
    assert response.status_code == 200
    assert b"external anchoring not configured" in response.data


def test_audit_export_states_integrity_and_records_file_hash(client, app):
    with app.app_context():
        _write_pair()
    client.post("/login", data={"username": "admin",
                                "password": "TestPassword-12345"})
    response = client.get("/system/audit/export")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "integrity_status" in body
    with app.app_context():
        completion = AuditEvent.query.filter_by(
            event="logs.export.completed").order_by(AuditEvent.id.desc()).first()
        assert completion is not None
        assert "sha256" in completion.detail_full
        assert "integrity" in completion.detail_full


def test_concurrent_first_writers_have_one_start_and_no_fork(app):
    barrier = Barrier(4)
    errors = []

    def write_one(index):
        try:
            with app.app_context():
                barrier.wait(timeout=10)
                write_audit_record(
                    "admin", "system.operation", f"integrity concurrent {index}",
                    object_type="test", object_id=f"c{index}")
                db.session.commit()
        except Exception as exc:
            errors.append(exc)

    threads = [Thread(target=write_one, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    assert not errors
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event_code=CHAIN_START_EVENT_CODE).count() == 1
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "verified"
        rows = sorted(
            AuditEvent.query.filter(AuditEvent.sequence_no.isnot(None)).all(),
            key=lambda row: row.sequence_no)
        assert [row.sequence_no for row in rows] == list(range(len(rows)))
