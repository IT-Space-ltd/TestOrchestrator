"""Focused GX time-handling tests (UTC discipline, dual display, drift)."""

from datetime import datetime, timedelta, timezone

import pytest
from flask import render_template_string

from testorchestrator import modules, usertz
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import AuditEvent, TimeDriftCheck, User
from testorchestrator import settings as settings_mod
from testorchestrator.time_monitor import (
    MONITOR_INTERVAL_SECONDS, TimeSourceError, latest_check,
    perform_clock_check, process_due_time_monitor,
    validate_threshold_seconds, validate_time_source)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import (
    TMBuild, TMPlan, TMPlanEntry, TMPlanStatus, TMProject, TMStep,
    TMTestCase, TMTestCaseVersion, utcnow)

from tests.conftest import login


NTP_SOURCE = "ntp.example.com"
UTC_INSTANT_TEXT = "2026-11-22 10:30:05 +00:00 UTC"
BUDAPEST_INSTANT_TEXT = ("2026-11-22 11:30:05 +01:00 Europe/Budapest · "
                         "UTC 2026-11-22 10:30:05 +00:00")


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="time-handling-test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _execution_scenario():
    project = TMProject(code="TIMP", name="Time project", owner="admin",
                        created_by="admin")
    db.session.add(project)
    db.session.flush()
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title="case",
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    db.session.add(TMStep(version_id=version.id, order=0,
                          action="do", expected="done"))
    plan = TMPlan(project_id=project.id, identifier="TIMP-PLAN-1",
                  name="plan", status=TMPlanStatus.ACTIVE,
                  owner="admin", created_by="admin")
    db.session.add(plan)
    db.session.flush()
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=0)
    build = TMBuild(plan_id=plan.id, name="build", created_by="admin")
    db.session.add_all([entry, build])
    db.session.commit()
    return {"project": project.id, "case": case.id, "plan": plan.id,
            "entry": entry.id, "build": build.id, "version": version.id}


def test_fmt_instant_pairs_nonutc_zone_once_with_same_instant_in_utc(app):
    budapest = usertz.coerce_zone("Europe/Budapest")
    instant = datetime(2026, 11, 22, 10, 30, 5)  # naive storage value = UTC
    rendered = usertz.fmt_instant(instant, budapest)
    assert rendered == BUDAPEST_INSTANT_TEXT
    assert rendered.count("2026-11-22 11:30:05") == 1
    assert rendered.count("UTC 2026-11-22 10:30:05") == 1


def test_fmt_instant_utc_zone_renders_one_clean_timestamp(app):
    instant = datetime(2026, 11, 22, 10, 30, 5)  # naive storage value = UTC
    assert usertz.fmt_instant(instant, usertz.UTC, seconds=False) == (
        "2026-11-22 10:30 +00:00 UTC")
    assert usertz.fmt_instant(instant, usertz.coerce_zone("Etc/UTC")) == (
        "2026-11-22 10:30:05 +00:00 Etc/UTC")
    assert usertz.fmt_instant(instant, usertz.coerce_zone("Etc/GMT")) == (
        "2026-11-22 10:30:05 +00:00 Etc/GMT")
    assert "· UTC" in usertz.fmt_instant(
        instant, usertz.coerce_zone("Europe/London"))
    with app.test_request_context("/"):
        rendered = render_template_string("{{ value|localtime }}", value=instant)
    assert rendered == UTC_INSTANT_TEXT
    assert rendered.count("2026-11-22 10:30:05") == 1
    assert "· UTC" not in rendered


def test_export_time_columns_carry_local_utc_and_zone(app):
    from testorchestrator.tm.exec_routes import _export_time_values
    instant = datetime(2026, 11, 22, 10, 30, 5)
    with app.test_request_context("/"):
        assert _export_time_values(instant) == [
            "2026-11-22 10:30:05 +00:00",
            "2026-11-22T10:30:05+00:00", "UTC"]
    budapest = usertz.coerce_zone("Europe/Budapest")
    aware_local = datetime(2026, 11, 22, 11, 30, 5, tzinfo=budapest)
    assert usertz.utc_iso(aware_local) == "2026-11-22T10:30:05+00:00"


def test_generated_document_uses_zone_appropriate_printout_timestamp(app):
    import csv
    import io

    from testorchestrator.tm.document_exports import (
        _generated_display, export_table_csv)

    instant = datetime(2026, 11, 22, 10, 30, 5)
    with app.test_request_context("/"):
        assert _generated_display(instant) == UTC_INSTANT_TEXT
    assert _generated_display(
        instant, usertz.coerce_zone("Europe/Budapest")) == BUDAPEST_INSTANT_TEXT
    content = {"generated_at": instant, "timezone": "Europe/Budapest",
               "export_table": {"headers": ["case"], "rows": [["case-1"]]}}
    row = next(csv.DictReader(io.StringIO(
        export_table_csv(content).decode("utf-8"))))
    assert row["generated_at_local"] == "2026-11-22 11:30:05 +01:00"
    assert row["generated_at_utc"] == "2026-11-22T10:30:05+00:00"
    assert row["timezone"] == "Europe/Budapest"


def test_portal_execution_report_csv_has_dual_local_and_utc_columns():
    import csv
    import io
    from types import SimpleNamespace

    from testorchestrator.reporting.queries import execution_csv

    class Row(SimpleNamespace):
        def snapshot(self):
            return {}

    instant = datetime(2026, 11, 22, 10, 30, 5)
    row = Row(id="ex1", project_id="p1", suite_id=None, state="completed",
              outcome="passed", created_at=instant, started_at=instant,
              finished_at=instant, created_by="tester", runner_id=None,
              schedule_id=None, source_ref="", source_sha="", environment="",
              error_kind="", trigger_origin="manual")
    report = {"generated_at": instant, "timezone": "UTC", "rows": [row],
              "total": 1, "truncated": False, "max_rows": 5000,
              "filters": {}}
    parsed = next(csv.DictReader(io.StringIO(execution_csv(report))))
    assert parsed["created_at_utc"].startswith("2026-11-22T10:30:05")
    assert parsed["created_at_local"] == UTC_INSTANT_TEXT
    assert parsed["generated_at_local"] == UTC_INSTANT_TEXT
    assert parsed["tz"] == "UTC"


def test_time_source_validation_and_threshold_bounds():
    assert validate_time_source(NTP_SOURCE) == NTP_SOURCE
    assert validate_time_source("ntp.example.com:123") == NTP_SOURCE
    assert validate_time_source("ntp.example.com:124") == "ntp.example.com:124"
    assert validate_time_source("") == ""
    with pytest.raises(TimeSourceError):
        validate_time_source("https://ntp.example.com/path")
    assert validate_threshold_seconds("5") == 5.0
    with pytest.raises(TimeSourceError):
        validate_threshold_seconds(0)
    with pytest.raises(TimeSourceError):
        validate_threshold_seconds(90000)


def test_health_time_status_is_honestly_unconfigured(client):
    login(client, "admin")
    response = client.get("/system/health")
    assert response.status_code == 200
    assert b"time not monitored" in response.data
    assert b"Server clock" in response.data


def test_ui_configuration_is_validated_and_audited(client, app):
    login(client, "admin")
    response = client.post("/system/time-monitoring", data={
        "time_source": NTP_SOURCE, "drift_threshold_seconds": "2.5",
        "reason": "too short"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert settings_mod.get("time_monitor_source", "") == ""

    response = client.post("/system/time-monitoring", data={
        "time_source": NTP_SOURCE, "drift_threshold_seconds": "2.5",
        "reason": "configure approved clock source"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert settings_mod.get("time_monitor_source") == NTP_SOURCE
        assert settings_mod.get("time_drift_threshold_seconds") == 2.5
        event = AuditEvent.query.filter_by(
            object_type="time_configuration", object_id="clock-drift").one()
        assert event.reason == "configure approved clock source"
        from testorchestrator.audit_foundation import expanded_changes
        changes = {row["field"]: row for row in expanded_changes(event)}
        assert changes["time_source"]["new"] == NTP_SOURCE


def _measurement(drift):
    server = datetime.now(timezone.utc)
    return {"server_time_utc": server,
            "source_time_utc": server + timedelta(seconds=drift),
            "drift_seconds": drift,
            "round_trip_seconds": 0.01}


def test_clock_check_persists_drift_and_raises_only_transition_alarm(
        app, monkeypatch):
    with app.app_context():
        settings_mod.set("time_monitor_source", NTP_SOURCE)
        db.session.commit()
        monkeypatch.setattr("testorchestrator.time_monitor.probe_ntp",
                            lambda source: _measurement(6.25))
        row = perform_clock_check()
        assert row.status == "over_threshold"
        assert row.drift_seconds == pytest.approx(6.25)
        assert row.threshold_seconds == 5.0
        assert row.server_time_utc is not None
        assert row.source_time_utc is not None
        alarms = OperationalLog.query.filter_by(
            severity="critical", details="clock_drift_over_threshold").all()
        assert len(alarms) == 1
        assert "6.250" in alarms[0].message

        perform_clock_check()
        assert OperationalLog.query.filter_by(
            severity="critical",
            details="clock_drift_over_threshold").count() == 1
        assert TimeDriftCheck.query.count() == 2


def test_clock_check_records_source_error_and_due_probe_interval(
        app, monkeypatch):
    with app.app_context():
        settings_mod.set("time_monitor_source", NTP_SOURCE)
        db.session.commit()

        def fail(_source):
            raise TimeSourceError("NTP source unreachable: test outage")

        monkeypatch.setattr("testorchestrator.time_monitor.probe_ntp", fail)
        assert process_due_time_monitor() == 1
        row = latest_check()
        assert row.status == "error"
        assert "test outage" in row.error
        # A fresh row suppresses duplicate probing until the interval passes.
        assert process_due_time_monitor() == 0
        row.checked_at = datetime.now(timezone.utc) - timedelta(
            seconds=MONITOR_INTERVAL_SECONDS + 1)
        db.session.commit()
        assert process_due_time_monitor() == 1
        assert TimeDriftCheck.query.count() == 2


def test_time_monitor_rest_parity_and_openapi(client, app, monkeypatch):
    with app.app_context():
        headers = _api_token()
    response = client.get("/tm/api/v1/time/status", headers=headers)
    assert response.status_code == 200
    body = response.get_json()
    assert body["configured"] is False
    assert body["display_state"] == "time not monitored"
    assert body["threshold_seconds"] == 5.0

    response = client.post("/tm/api/v1/time/config", headers=headers, json={
        "time_source": NTP_SOURCE, "drift_threshold_seconds": 3,
        "reason": "configure approved clock source"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["configured"] is True

    monkeypatch.setattr("testorchestrator.time_monitor.probe_ntp",
                        lambda source: _measurement(0.25))
    response = client.post("/tm/api/v1/time/checks", headers=headers, json={})
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["status"] == "ok"
    assert response.get_json()["drift_seconds"] == pytest.approx(0.25)

    response = client.get("/tm/api/v1/time/checks", headers=headers)
    assert response.status_code == 200
    assert response.get_json()["items"][0]["source"] == NTP_SOURCE

    document = client.get("/tm/api/v1/openapi.json?download=1",
                          headers=headers).get_json()
    assert "/time/status" in document["paths"]
    assert "/time/checks" in document["paths"]
    assert "TimeDriftConfig" in document["components"]["schemas"]


def test_api_intake_preserves_source_time_but_server_assigns_recorded_at(client, app):
    with app.app_context():
        ids = _execution_scenario()
        headers = _api_token()
    payload = {"case_id": ids["case"], "build_id": ids["build"],
               "status": "passed",
               "executed_at": "2026-12-01T10:11:12Z"}
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=headers, json=payload)
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    # RES-04 preserves the external/source execution instant as content,
    # while GX-TIM's trusted ingestion timestamp is server-assigned and
    # clearly separate as recorded_at.
    assert body["executed_at"].startswith("2026-12-01T10:11:12")
    assert body["recorded_at"]
    assert not body["recorded_at"].startswith("2026-12-01T10:11:12")

    payload["recorded_at"] = "2026-12-01T10:11:12Z"
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=headers, json=payload)
    assert response.status_code == 400
    assert "server-assigned" in response.get_json()["error"]["message"]


def test_unconfigured_time_check_api_is_honest(client, app):
    with app.app_context():
        headers = _api_token()
    response = client.post("/tm/api/v1/time/checks", headers=headers, json={})
    assert response.status_code == 400
    assert response.get_json()["error"]["kind"] == "time_not_monitored"
    assert "time not monitored" in response.get_json()["error"]["message"]


def test_log_csv_schema_stays_stable_and_carries_local_time_and_zone():
    from testorchestrator.logexport import COLUMNS

    assert COLUMNS == [
        "event_id", "timestamp_utc", "log_type", "severity", "category",
        "event_name", "actor_id", "actor_name", "project_id",
        "execution_id", "parent_execution_id", "unit_id", "attempt_id",
        "target_id", "request_id", "outcome", "message", "details_json",
        "timestamp_local", "timezone"]


def test_jsonl_log_export_places_local_time_next_to_utc():
    from testorchestrator.logexport import event_with_local_fields

    instant = datetime(2026, 11, 22, 10, 30, 5)
    event = {"event_id": "op-1", "timestamp_utc": "2026-11-22T10:30:05.000Z",
             "log_type": "operational"}
    enriched = event_with_local_fields(event, instant, "Europe/Budapest")
    assert list(enriched) == [
        "event_id", "timestamp_utc", "timestamp_local", "timezone",
        "log_type"]
    assert enriched["timestamp_utc"] == event["timestamp_utc"]
    assert enriched["timestamp_local"] == "2026-11-22 11:30:05 +01:00"
    assert enriched["timezone"] == "Europe/Budapest"
