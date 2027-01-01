"""Focused mandatory-audit-reason behavior and failure-path coverage."""

from datetime import datetime, timedelta, timezone

import pytest

from testorchestrator import audit_foundation as foundation
from testorchestrator.audit_foundation import (AuditReasonRequired,
                                               AuditWriteError,
                                               extract_embedded_reason,
                                               mandatory_reason_codes,
                                               require_submitted_reason,
                                               require_valid_reason,
                                               submitted_reason,
                                               validate_event_code,
                                               write_audit_record)
from testorchestrator.execution import Runner
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import AuditEvent, AuditReasonPolicy
from tests.conftest import login


def test_submitted_reason_sources_and_validation_boundaries(app):
    assert submitted_reason() == ""

    with app.test_request_context(
            "/form", method="POST", data={"reason": "form supplied reason"}):
        assert submitted_reason() == "form supplied reason"
        assert require_submitted_reason("result.deleted") == "form supplied reason"

    with app.test_request_context(
            "/json", method="POST", json={"reason": "json supplied reason"}):
        assert submitted_reason() == "json supplied reason"

    with app.test_request_context(
            "/json", method="POST", json={"reason": 12345}):
        assert submitted_reason() == "12345"

    for value in (None, "", "          ", "too short"):
        with pytest.raises(AuditReasonRequired) as excinfo:
            require_valid_reason("result.deleted", value)
        assert excinfo.value.event_code == "result.deleted"

    oversized = "x" * 600
    assert require_valid_reason("result.deleted", oversized) == oversized
    assert require_valid_reason("result.recorded", "") == ""


def test_mandatory_reason_codes_keep_fixed_baseline_when_policy_table_unreadable(
        monkeypatch):
    class BrokenQuery:
        def all(self):
            raise RuntimeError("policy table unavailable")

    class BrokenPolicy:
        query = BrokenQuery()

    monkeypatch.setattr(foundation, "AuditReasonPolicy", BrokenPolicy)
    codes = mandatory_reason_codes()
    assert "result.deleted" in codes
    assert "settings.changed" in codes
    assert "result.recorded" not in codes


def test_legacy_embedded_reason_is_preserved_and_explicit_reason_wins(app):
    embedded = "legacy operator justification"
    detail = f"delete obsolete result; reason: {embedded}; ticket=AUD-1"
    assert extract_embedded_reason(detail) == embedded

    with app.app_context():
        row = write_audit_record(
            "admin", "result.deleted", detail,
            object_type="execution_result", object_id="legacy-1",
            enforce_reason=True)
        assert row.reason == embedded
        assert "ticket=AUD-1" in row.detail_full

        explicit = write_audit_record(
            "admin", "result.deleted", detail,
            object_type="execution_result", object_id="legacy-2",
            reason="explicit migration reason", enforce_reason=True)
        assert explicit.reason == "explicit migration reason"
        db.session.commit()


def test_catalogue_and_outcome_validation_are_fail_closed():
    assert validate_event_code("result.deleted") == "result.deleted"
    with pytest.raises(ValueError, match="unknown audit event"):
        validate_event_code("invented.runtime.event")
    assert foundation._validated_outcome("x", "DENIED") == "denied"
    with pytest.raises(ValueError, match="audit outcome"):
        foundation._validated_outcome("x", "partial")


def test_monotonic_audit_time_only_clamps_strictly_backwards_clock(monkeypatch):
    from testorchestrator import audit_integrity

    last = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    actual = last - timedelta(seconds=30)
    monkeypatch.setattr(foundation, "utcnow", lambda: actual)
    monkeypatch.setattr(audit_integrity, "latest_chain_occurred_at", lambda: last)
    occurred, backwards, returned_actual, returned_last = \
        foundation._monotonic_audit_time()
    assert backwards is True
    assert occurred == last + timedelta(microseconds=1)
    assert returned_actual == actual
    assert returned_last == last

    monkeypatch.setattr(foundation, "utcnow", lambda: last)
    occurred, backwards, _, _ = foundation._monotonic_audit_time()
    assert backwards is False
    assert occurred == last


def test_audit_write_failed_raises_alarm_without_duplicate_log(app, monkeypatch):
    calls = []

    def raised(condition, message, *, source_key, details):
        calls.append((condition, message, source_key, details))

    monkeypatch.setattr("testorchestrator.alarms.raise_condition", raised)
    monkeypatch.setattr(
        "testorchestrator.logs.emit",
        lambda *args, **kwargs: pytest.fail("successful alarm raise must not use fallback emit"))
    row = type("AuditRow", (), {"request_id": "request-1"})()
    foundation.audit_write_failed(row, RuntimeError("boom"))
    assert calls
    condition, message, source_key, details = calls[-1]
    assert condition == foundation.AUDIT_WRITE_ALARM
    assert "action was refused and rolled back" in message
    assert source_key == "audit_write"
    assert details == "request-1"


def test_audit_write_failed_falls_back_to_operational_log_when_alarm_write_fails(
        app, monkeypatch):
    emitted = []

    def broken_alarm(*args, **kwargs):
        raise RuntimeError("alarm store unavailable")

    def capture_emit(*args, **kwargs):
        emitted.append((args, kwargs))

    monkeypatch.setattr("testorchestrator.alarms.raise_condition", broken_alarm)
    monkeypatch.setattr("testorchestrator.logs.emit", capture_emit)
    row = type("AuditRow", (), {"request_id": "request-fallback"})()
    with app.app_context():
        foundation.audit_write_failed(row, ValueError("forced"))
    assert emitted
    args, kwargs = emitted[-1]
    assert args[0] == "audit-trail"
    assert "ValueError" in args[1]
    assert kwargs["severity"] == "critical"
    assert kwargs["details"] == foundation.AUDIT_WRITE_ALARM
    assert kwargs["correlation_id"] == "request-fallback"
    assert kwargs["source"] == "audit-system"


def test_audit_reason_policy_validation_boundaries_and_oversized_reason(
        app, client):
    login(client, "admin")

    invalid_action = client.post("/system/audit-settings/reasons", data={
        "action": "replace", "event_code": "result.recorded",
        "reason": "valid administrator reason"}, follow_redirects=True)
    assert invalid_action.status_code == 200
    assert b"Choose a valid audit-catalogue event code" in invalid_action.data

    invalid_code = client.post("/system/audit-settings/reasons", data={
        "action": "add", "event_code": "not.catalogued",
        "reason": "valid administrator reason"}, follow_redirects=True)
    assert invalid_code.status_code == 200
    assert b"Choose a valid audit-catalogue event code" in invalid_code.data

    blank = client.post("/system/audit-settings/reasons", data={
        "action": "add", "event_code": "result.recorded", "reason": "   "},
        follow_redirects=True)
    assert blank.status_code == 200
    assert b"at least 10 characters" in blank.data
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is None

    absent_remove = client.post("/system/audit-settings/reasons", data={
        "action": "remove", "event_code": "result.recorded",
        "reason": "valid administrator reason"}, follow_redirects=True)
    assert absent_remove.status_code == 200
    assert b"not an administrator-added policy" in absent_remove.data

    oversized = ("audit policy justification " * 24).strip()
    added = client.post("/system/audit-settings/reasons", data={
        "action": "add", "event_code": "result.recorded",
        "reason": oversized}, follow_redirects=True)
    assert added.status_code == 200
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is not None
        audit = AuditEvent.query.filter_by(
            event_code="audit.configuration_changed").order_by(
            AuditEvent.id.desc()).first()
        assert audit.reason == oversized

    removed = client.post("/system/audit-settings/reasons", data={
        "action": "remove", "event_code": "result.recorded",
        "reason": "policy review completed"}, follow_redirects=True)
    assert removed.status_code == 200
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is None


def test_audit_integrity_config_save_ui_validation_and_atomic_write(
        app, client, tmp_path):
    from testorchestrator import settings as settings_mod

    login(client, "admin")
    relative = client.post("/system/audit-settings/integrity", data={
        "external_file_path": "relative/seals.jsonl",
        "reason": "configure separate evidence storage"}, follow_redirects=True)
    assert relative.status_code == 200
    assert b"absolute file path" in relative.data

    anchor = tmp_path / "audit-seals.jsonl"
    missing_reason = client.post("/system/audit-settings/integrity", data={
        "external_file_path": str(anchor), "reason": ""}, follow_redirects=True)
    assert missing_reason.status_code == 200
    assert b"at least 10 characters" in missing_reason.data
    with app.app_context():
        assert settings_mod.get("audit_seal_external_path", "") == ""

    saved = client.post("/system/audit-settings/integrity", data={
        "external_file_path": str(anchor),
        "reason": "configure separate evidence storage"}, follow_redirects=True)
    assert saved.status_code == 200
    with app.app_context():
        assert settings_mod.get("audit_seal_external_path", "") == str(anchor)
        audit = AuditEvent.query.filter_by(
            event_code="settings.storage_changed").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.reason == "configure separate evidence storage"
        changes = {row["field"]: row for row in foundation.expanded_changes(audit)}
        assert changes["external_file_path"]["new"] == str(anchor)

    disabled = client.post("/system/audit-settings/integrity", data={
        "external_file_path": "",
        "reason": "retire separate evidence storage"}, follow_redirects=True)
    assert disabled.status_code == 200
    with app.app_context():
        assert settings_mod.get("audit_seal_external_path", "") == ""


def _runner(app, name="audit-target", **overrides):
    with app.app_context():
        values = {"name": name, "target_type": "local",
                  "connection_mode": "local", "os_arch": "linux/amd64"}
        values.update(overrides)
        row = Runner(**values)
        db.session.add(row)
        db.session.flush()
        runner_id = row.id
        db.session.commit()
        return runner_id


def test_runner_reason_refusals_oversized_reason_and_audit_content(app, client):
    login(client, "admin")
    runner_id = _runner(app)

    for data in ({}, {"reason": "   "}, {"reason": "short"}):
        response = client.post(
            f"/system/infrastructure/runners/{runner_id}/toggle",
            data=data, follow_redirects=False)
        assert response.status_code == 400
        with app.app_context():
            assert db.session.get(Runner, runner_id).enabled is True

    oversized = ("maintenance isolation " * 30).strip()
    response = client.post(
        f"/system/infrastructure/runners/{runner_id}/toggle",
        data={"reason": oversized}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        runner = db.session.get(Runner, runner_id)
        assert runner.enabled is False
        audit = AuditEvent.query.filter_by(event="runner.toggle").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.reason == oversized
        assert audit.event_code == "tm.object_status_changed"
        assert audit.object_type == "runner"
        assert audit.object_id == runner.id

    response = client.post(
        f"/system/infrastructure/runners/{runner_id}/remove",
        data={}, follow_redirects=False)
    assert response.status_code == 400
    with app.app_context():
        assert db.session.get(Runner, runner_id) is not None

    response = client.post(
        f"/system/infrastructure/runners/{runner_id}/remove",
        data={"reason": "decommissioned execution target"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(Runner, runner_id) is None
        audit = AuditEvent.query.filter_by(event="runner.removed").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.reason == "decommissioned execution target"


def test_runner_audit_write_failure_refuses_mutation_and_raises_alarm(
        app, client, monkeypatch):
    login(client, "admin")
    runner_id = _runner(app)

    def fail_allocation():
        raise RuntimeError("forced sequence failure")

    monkeypatch.setattr(foundation, "allocate_sequence", fail_allocation)
    response = client.post(
        f"/system/infrastructure/runners/{runner_id}/toggle",
        data={"reason": "maintenance window isolation"}, follow_redirects=False)
    assert response.status_code == 500
    with app.app_context():
        assert db.session.get(Runner, runner_id).enabled is True
        alarm = OperationalLog.query.filter_by(
            details="audit_write_failure").order_by(
            OperationalLog.id.desc()).first()
        assert alarm is not None
        assert alarm.severity == "critical"


def test_non_admin_cannot_use_security_sensitive_runner_actions(app, client):
    login(client, "tester")
    local_id = _runner(app, name="forbidden-local")
    worker_id = _runner(
        app, name="forbidden-worker", target_type="buildbot-worker",
        connection_mode="remote", bb_worker_name="bbw-forbidden",
        bb_credential_ref="buildbot-worker-bbw-forbidden")
    ssh_id = _runner(
        app, name="forbidden-ssh", target_type="ssh", connection_mode="remote",
        ssh_host="192.0.2.99", ssh_username="operator",
        ssh_credential_ref="ssh-forbidden", check_status="unverified",
        check_error="SHA256:Forbidden")

    for url in (
            f"/system/infrastructure/runners/{local_id}/toggle",
            f"/system/infrastructure/runners/{local_id}/remove",
            f"/system/infrastructure/runners/{worker_id}/issue-bb-secret",
            f"/system/infrastructure/runners/{ssh_id}/approve-hostkey"):
        response = client.post(
            url, data={"reason": "valid administrator reason"},
            follow_redirects=False)
        assert response.status_code in (302, 403)

    with app.app_context():
        assert db.session.get(Runner, local_id).enabled is True
        assert db.session.get(Runner, worker_id) is not None
        assert db.session.get(Runner, ssh_id).ssh_host_key_fingerprint == ""


def test_audit_write_failed_never_rethrows_fallback_telemetry_failure(
        app, monkeypatch):
    def broken_alarm(*args, **kwargs):
        raise RuntimeError("alarm store unavailable")

    def broken_emit(*args, **kwargs):
        raise RuntimeError("log store unavailable")

    monkeypatch.setattr("testorchestrator.alarms.raise_condition", broken_alarm)
    monkeypatch.setattr("testorchestrator.logs.emit", broken_emit)
    with app.app_context():
        foundation.audit_write_failed(None, ValueError("forced"))


def test_duplicate_reason_policy_add_is_idempotent_and_audited(app, client):
    login(client, "admin")
    for reason in ("initial risk acceptance", "duplicate policy review"):
        response = client.post("/system/audit-settings/reasons", data={
            "action": "add", "event_code": "result.recorded",
            "reason": reason}, follow_redirects=True)
        assert response.status_code == 200
    with app.app_context():
        assert AuditReasonPolicy.query.filter_by(
            event_code="result.recorded").count() == 1
        audits = AuditEvent.query.filter_by(
            event_code="audit.configuration_changed").count()
        assert audits >= 2


def test_runner_security_action_not_found_and_hostkey_fetch_failure(
        app, client, monkeypatch):
    login(client, "admin")
    for suffix in ("toggle", "remove", "issue-bb-secret", "approve-hostkey"):
        response = client.post(
            f"/system/infrastructure/runners/no-such-runner/{suffix}",
            data={"reason": "valid administrator reason"},
            follow_redirects=False)
        assert response.status_code == 404

    ssh_id = _runner(
        app, name="hostkey-fetch-failure", target_type="ssh",
        connection_mode="remote", ssh_host="192.0.2.100",
        ssh_username="operator", ssh_credential_ref="ssh-fetch-failure",
        check_status="unverified", check_error="SHA256:Displayed")

    def broken_probe(host, port):
        raise RuntimeError("network unreachable")

    monkeypatch.setattr("testorchestrator.ssh_check.probe_host_key", broken_probe)
    response = client.post(
        f"/system/infrastructure/runners/{ssh_id}/approve-hostkey",
        data={"fingerprint": "SHA256:Displayed",
              "reason": "verified host key out of band"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Could not fetch host key" in response.data
    with app.app_context():
        assert db.session.get(Runner, ssh_id).ssh_host_key_fingerprint == ""

    local_id = _runner(app, name="wrong-kind-hostkey")
    response = client.post(
        f"/system/infrastructure/runners/{local_id}/approve-hostkey",
        data={"fingerprint": "SHA256:Displayed",
              "reason": "verified host key out of band"},
        follow_redirects=False)
    assert response.status_code == 404
    response = client.post(
        f"/system/infrastructure/runners/{local_id}/issue-bb-secret",
        data={"reason": "valid administrator reason"},
        follow_redirects=False)
    assert response.status_code == 404


def test_write_audit_record_preserves_explicit_audit_write_error_type(
        app, monkeypatch):
    alarms = []

    def broken_write(*args, **kwargs):
        raise AuditWriteError("audit chain barrier failed")

    monkeypatch.setattr(foundation, "_write_audit_record", broken_write)
    monkeypatch.setattr(foundation, "audit_write_failed",
                        lambda row, exc: alarms.append((row, exc)))
    with app.app_context():
        with pytest.raises(AuditWriteError, match="audit chain barrier failed") as excinfo:
            write_audit_record(
                "admin", "settings.changed", "forced barrier failure",
                reason="valid administrator reason", enforce_reason=True)
        assert "Action refused" not in str(excinfo.value)
        assert len(alarms) == 1
        assert isinstance(alarms[0][1], AuditWriteError)
