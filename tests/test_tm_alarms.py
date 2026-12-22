"""Focused Delta-3 system alarm-centre tests."""

import json
from collections import namedtuple
from datetime import datetime, timedelta, timezone

import pytest

from testorchestrator import dispatch
from testorchestrator.alarms import (
    CONDITION_ARCHIVE_RETENTION_FAILURE, CONDITION_AUDIT_WRITE_FAILURE,
    CONDITION_CLOCK_ANOMALY, CONDITION_CLOCK_DRIFT,
    CONDITION_EXTERNAL_LOG_OUTPUT_FAILING, CONDITION_EXTERNAL_SEAL_UNREACHABLE,
    CONDITION_INTEGRITY_FAILURE, CONDITION_LOG_STORAGE_FULL,
    CONDITION_SEAL_FAILURE, CONDITION_UNREVIEWED_AUDIT_OLD,
    acknowledge_alarm, active_alarm_count, evaluate_alarms, raise_condition)
from testorchestrator.audit_foundation import (AuditWriteError,
                                                 audit_write_failed)
from testorchestrator.execution import OutboxEvent, WebhookEndpoint
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog, OperationalLogArchive
from testorchestrator.models import (AuditEvent, AuditIntegrityRun, AuditSeal,
                                     SystemAlarm,
                                     TimeDriftCheck, User)
from testorchestrator import log_output
from testorchestrator import settings as settings_mod
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import utcnow
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    from testorchestrator import modules
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _aware(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name=f"alarm-test-{username}",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _silence_environment_detectors(monkeypatch):
    import testorchestrator.alarms as alarms
    monkeypatch.setattr(alarms, "_evaluate_log_storage", lambda: 0)
    monkeypatch.setattr(alarms, "_evaluate_unreviewed_audit",
                        lambda _now: 0)


def test_raise_writes_critical_log_and_durable_alarm_webhook(app):
    with app.app_context():
        endpoint = WebhookEndpoint(
            name="alarm-receiver", url="https://ci.example/alarms",
            events="alarm", enabled=True)
        db.session.add(endpoint)
        db.session.commit()

        alarm = raise_condition(
            CONDITION_CLOCK_DRIFT, "clock drift exceeds the configured threshold")
        db.session.refresh(alarm)
        assert alarm.state == "active"
        assert alarm.occurrence_count == 1
        entry = OperationalLog.query.filter_by(
            severity="critical", details=CONDITION_CLOCK_DRIFT,
            event_code="operational.critical").one()
        assert "clock drift" in entry.message
        outbox = OutboxEvent.query.filter_by(kind="alarm-webhook").one()
        payload = json.loads(outbox.payload_json)
        assert payload == {"endpoint_id": endpoint.id, "alarm_id": alarm.id}


def test_alarm_webhook_delivery_uses_system_alarm_payload(app, monkeypatch):
    calls = []

    def fake_post(url, body, headers, deadline):
        calls.append((url, json.loads(body.decode()), headers, deadline))
        return 202

    monkeypatch.setattr(dispatch, "_post_with_deadline", fake_post)
    with app.app_context():
        endpoint = WebhookEndpoint(
            name="alarm-receiver", url="https://ci.example/alarms",
            events="alarm", enabled=True)
        db.session.add(endpoint)
        db.session.commit()
        alarm = raise_condition(CONDITION_AUDIT_WRITE_FAILURE,
                                "audit write failed")
        dispatch._deliver_alarm_webhook(endpoint.id, alarm.id)
        assert len(calls) == 1
        _url, payload, headers, _deadline = calls[0]
        assert payload["event"] == "system.alarm"
        assert payload["alarm"]["id"] == alarm.id
        assert payload["alarm"]["condition"] == CONDITION_AUDIT_WRITE_FAILURE
        assert headers["X-TO-Event"] == "system.alarm"
        assert headers["X-TO-Alarm"] == alarm.id
        assert OutboxEvent.query.filter_by(kind="alarm-webhook").count() == 1


def test_acknowledgement_is_audited_and_persistent_condition_reraises(
        app, monkeypatch):
    _silence_environment_detectors(monkeypatch)
    with app.app_context():
        check = TimeDriftCheck(
            checked_at=datetime.now(timezone.utc), source="ntp.example",
            status="over_threshold",
            server_time_utc=datetime.now(timezone.utc),
            source_time_utc=datetime.now(timezone.utc) + timedelta(seconds=9),
            drift_seconds=9.0, round_trip_seconds=0.01,
            threshold_seconds=5.0)
        db.session.add(check)
        settings_mod.set("time_monitor_source", "ntp.example")
        db.session.commit()
        evaluate_alarms()
        alarm = SystemAlarm.query.filter_by(
            condition=CONDITION_CLOCK_DRIFT).one()
        assert alarm.state == "active"

        admin = User.query.filter_by(username="admin").one()
        with pytest.raises(ValueError, match="comment is required"):
            acknowledge_alarm(alarm, comment=" ", actor_key="admin",
                              actor_user=admin)
        acknowledge_alarm(alarm, comment="Investigating the clock source",
                          actor_key="admin", actor_user=admin)
        db.session.commit()
        assert alarm.state == "acknowledged"
        audit = AuditEvent.query.filter_by(
            event_code="audit.alarm_acknowledged").one()
        assert audit.actor_user_id == admin.id
        assert audit.reason == "Investigating the clock source"
        assert audit.object_id == alarm.id

        evaluate_alarms()
        db.session.refresh(alarm)
        assert alarm.state == "acknowledged"
        assert alarm.occurrence_count == 1

        alarm.acknowledgement_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()
        evaluate_alarms()
        db.session.refresh(alarm)
        assert alarm.state == "active"
        assert alarm.occurrence_count == 2
        assert OperationalLog.query.filter_by(
            severity="critical", details=CONDITION_CLOCK_DRIFT).count() == 2


def test_audit_write_failure_hook_raises_episodic_alarm(app):
    with app.app_context():
        audit_write_failed(None, AuditWriteError("simulated audit failure"))
        alarm = SystemAlarm.query.filter_by(
            condition=CONDITION_AUDIT_WRITE_FAILURE).one()
        assert alarm.state == "active"
        assert "refused and rolled back" in alarm.message


def test_evidence_detectors_cover_alarm_conditions(app, monkeypatch, tmp_path):
    import testorchestrator.alarms as alarms
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(alarms.shutil, "disk_usage",
                        lambda _path: Usage(100, 95, 5))
    monkeypatch.setattr(log_output, "status", lambda: {
        "buffered": 2, "persistent_last_error": "sink unavailable"})
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=40)
    with app.app_context():
        settings_mod.set("logs_json_enabled", True)
        settings_mod.set("alarm_external_seal_unreachable_hours", 24.0)
        settings_mod.set("audit_seal_external_path", str(tmp_path / "anchors.jsonl"))
        settings_mod.set("time_monitor_source", "ntp.example")
        log_output.reset_config_cache()
        db.session.add(AuditIntegrityRun(
            trigger_source="manual", started_at=now - timedelta(minutes=3),
            finished_at=now - timedelta(minutes=2), status="failed",
            first_failing_sequence=7, failure_nature="changed content",
            failure_message="hash mismatch", checked_count=8,
            last_sequence=8, last_hash="a" * 64, seal_count=0))
        db.session.add(AuditSeal(
            seal_type="daily", last_sequence=8, last_hash="a" * 64,
            record_count=8, sealed_at=now - timedelta(days=2),
            external_status="failed", external_error="anchor offline",
            seal_hash="b" * 64, created_by_key="system"))
        db.session.add(TimeDriftCheck(
            checked_at=now, source="ntp.example", status="over_threshold",
            server_time_utc=now, source_time_utc=now + timedelta(seconds=8),
            drift_seconds=8.0, round_trip_seconds=0.01,
            threshold_seconds=5.0))
        db.session.add(AuditEvent(
            occurred_at=now, username="system", event="audit.clock_anomaly",
            detail="clock anomaly", detail_full="server clock moved backwards",
            sequence_no=90, actor_key="system",
            event_code="audit.clock_anomaly", object_type="audit_clock",
            object_id="server-clock", outcome="failed", source="system"))
        db.session.add(AuditEvent(
            occurred_at=old, username="admin", event="legacy.event",
            detail="old unreviewed", detail_full="old unreviewed",
            actor_key="admin", event_code="system.operation",
            object_type="test", object_id="old", outcome="success",
            source="system", is_legacy=True))
        db.session.add(OperationalLogArchive(
            category="system", format_version="test-archive",
            first_sequence=1, last_sequence=2, row_count=2,
            row_ids_csv="1,2", first_occurred_at=old,
            last_occurred_at=now - timedelta(days=20),
            data_path="", manifest_path="", data_sha256="0" * 64,
            manifest_sha256="0" * 64, status="failed",
            verification_error="archive checksum mismatch"))
        db.session.commit()

        evaluate_alarms()
        conditions = {row.condition for row in SystemAlarm.query.all()}
        expected = {
            CONDITION_INTEGRITY_FAILURE,
            CONDITION_SEAL_FAILURE,
            CONDITION_EXTERNAL_SEAL_UNREACHABLE,
            CONDITION_CLOCK_DRIFT,
            CONDITION_CLOCK_ANOMALY,
            CONDITION_LOG_STORAGE_FULL,
            CONDITION_EXTERNAL_LOG_OUTPUT_FAILING,
            CONDITION_ARCHIVE_RETENTION_FAILURE,
            CONDITION_UNREVIEWED_AUDIT_OLD,
        }
        assert expected <= conditions
        assert active_alarm_count() >= len(expected)


def test_acknowledged_archive_failure_stays_resolved_until_new_failure(
        app, monkeypatch):
    _silence_environment_detectors(monkeypatch)
    now = datetime.now(timezone.utc)

    def failure_row(created_at, message):
        return OperationalLogArchive(
            category="system", format_version="test-archive",
            first_sequence=1, last_sequence=2, row_count=2,
            row_ids_csv="1,2", first_occurred_at=created_at,
            last_occurred_at=created_at, data_path="", manifest_path="",
            data_sha256="0" * 64, manifest_sha256="0" * 64,
            status="failed", verification_error=message,
            created_at=created_at)

    with app.app_context():
        db.session.add(failure_row(now - timedelta(minutes=5), "first failure"))
        db.session.commit()
        evaluate_alarms()
        alarm = SystemAlarm.query.filter_by(
            condition=CONDITION_ARCHIVE_RETENTION_FAILURE).one()
        admin = User.query.filter_by(username="admin").one()
        acknowledge_alarm(alarm, comment="Archive destination repair is underway",
                          actor_key="admin", actor_user=admin)
        db.session.commit()

        evaluate_alarms()
        db.session.refresh(alarm)
        assert alarm.state == "resolved"
        assert alarm.occurrence_count == 1
        evaluate_alarms()
        db.session.refresh(alarm)
        assert alarm.state == "resolved"
        assert alarm.occurrence_count == 1

        db.session.add(failure_row(now + timedelta(minutes=1), "new failure"))
        db.session.commit()
        evaluate_alarms()
        db.session.refresh(alarm)
        assert alarm.state == "active"
        assert alarm.occurrence_count == 2
        assert "new failure" in alarm.message


def test_health_page_banner_and_audited_ui_acknowledgement(app, client):
    with app.app_context():
        raise_condition(CONDITION_AUDIT_WRITE_FAILURE,
                        "audit write failed and the action was refused")
        alarm_id = SystemAlarm.query.filter_by(
            condition=CONDITION_AUDIT_WRITE_FAILURE).one().id
    login(client, "admin")
    response = client.get("/system/health")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "active system alarm" in html
    assert "System alarms" in html
    assert "audit write failed" in html
    assert "Acknowledgement comment" in html
    assert 'data-reason-title="Acknowledge system alarm"' in html
    assert 'placeholder="Required acknowledgement comment"' not in html

    empty = client.post(f"/system/alarms/{alarm_id}/acknowledge",
                        data={"comment": " "}, follow_redirects=True)
    assert empty.status_code == 200
    assert "acknowledgement comment is required" in empty.get_data(as_text=True)

    response = client.post(
        f"/system/alarms/{alarm_id}/acknowledge",
        data={"comment": "Operator acknowledged while repairing the database"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        alarm = db.session.get(SystemAlarm, alarm_id)
        assert alarm.state in ("acknowledged", "resolved")
        assert AuditEvent.query.filter_by(
            event_code="audit.alarm_acknowledged").count() == 1
    health = client.get("/system/health").get_data(as_text=True)
    assert "active system alarm" not in health

    login(client, "tester")
    response = client.get("/system/health")
    assert response.status_code in (302, 403)


def test_rest_alarm_parity_openapi_and_permissions(app, client, monkeypatch):
    _silence_environment_detectors(monkeypatch)
    with app.app_context():
        raise_condition(CONDITION_AUDIT_WRITE_FAILURE,
                        "audit write failed and the action was refused")
        alarm = SystemAlarm.query.filter_by(
            condition=CONDITION_AUDIT_WRITE_FAILURE).one()
        alarm_id = alarm.id
        admin_headers = _api_token("admin")
        manager_headers = _api_token("test_manager")

    forbidden = client.get("/tm/api/v1/alarms", headers=manager_headers)
    assert forbidden.status_code == 403
    response = client.get("/tm/api/v1/alarms", headers=admin_headers)
    assert response.status_code == 200
    assert response.get_json()["items"][0]["id"] == alarm_id

    empty = client.post(f"/tm/api/v1/alarms/{alarm_id}/acknowledge",
                        json={"comment": ""}, headers=admin_headers)
    assert empty.status_code == 400
    response = client.post(
        f"/tm/api/v1/alarms/{alarm_id}/acknowledge",
        json={"comment": "REST acknowledgement with operator comment"},
        headers=admin_headers)
    assert response.status_code == 200
    assert response.get_json()["state"] == "acknowledged"

    settings = client.get("/tm/api/v1/alarms/settings", headers=admin_headers)
    assert settings.status_code == 200
    assert settings.get_json()["acknowledgement_period_hours"] == 24.0
    invalid = client.put("/tm/api/v1/alarms/settings",
                         json={"acknowledgement_period_hours": 2,
                               "reason": "short"},
                         headers=admin_headers)
    assert invalid.status_code == 400
    saved = client.put(
        "/tm/api/v1/alarms/settings",
        json={"acknowledgement_period_hours": 2,
              "reason": "Align test alarm acknowledgement period"},
        headers=admin_headers)
    assert saved.status_code == 200
    assert saved.get_json()["acknowledgement_period_hours"] == 2.0
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event_code="settings.changed",
            object_type="alarm_configuration").count() == 1

    evaluation = client.post("/tm/api/v1/alarms/evaluate",
                             headers=admin_headers)
    assert evaluation.status_code == 200
    assert "active" in evaluation.get_json()

    document = client.get("/tm/api/v1/openapi.json",
                          headers=admin_headers).get_json()
    for path in ("/alarms", "/alarms/{alarm_id}/acknowledge",
                 "/alarms/settings", "/alarms/evaluate"):
        assert path in document["paths"]
    assert "SystemAlarm" in document["components"]["schemas"]
    read_schema = document["components"]["schemas"]["AlarmSettings"]
    write_schema = document["components"]["schemas"]["AlarmSettingsWrite"]
    assert "reason" not in read_schema["properties"]
    assert write_schema["required"] == ["reason"]
    acknowledgement = write_schema["properties"]["acknowledgement_period_hours"]
    assert acknowledgement["minimum"] == 0
    assert acknowledgement["exclusiveMinimum"] is True
    storage = write_schema["properties"]["log_storage_threshold_percent"]
    assert storage["maximum"] == 100
    assert storage["exclusiveMaximum"] is True
    request_schema = document["paths"]["/alarms/settings"]["put"]["requestBody"][
        "content"]["application/json"]["schema"]
    assert request_schema == {"$ref": "#/components/schemas/AlarmSettingsWrite"}
