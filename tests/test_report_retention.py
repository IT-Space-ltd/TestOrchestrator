"""Retention pruning for generated scheduled-report files (owner-approved
policy: newest 30 per schedule, older than 90 days pruned, 2 GiB total cap
that pauses generation with a warning — never deletes for space)."""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from testorchestrator import settings as settings_mod
from testorchestrator.extensions import db
from testorchestrator.models import (AuditEvent, ReportDefinition,
                                     ReportRun, ReportSchedule)
from testorchestrator.reporting.scheduled import (
    fire_due_report_schedules, generated_reports_disk_use,
    prune_generated_report_files, report_files_cap_state)


def _mk_definition(owner="admin"):
    rd = ReportDefinition(
        id=uuid.uuid4().hex, name=f"d-{uuid.uuid4().hex[:6]}", owner_username=owner,
        report_type="execution-summary", scope="private", config_json="{}")
    db.session.add(rd)
    return rd


def _mk_schedule(rd, owner="admin"):
    sched = ReportSchedule(
        id=uuid.uuid4().hex, definition_id=rd.id, owner_username=owner,
        interval_minutes=15,
        next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    db.session.add(sched)
    return sched


def _mk_run(sched, age_days=0, size=10, status="complete"):
    from flask import current_app
    run = ReportRun(
        id=uuid.uuid4().hex, schedule_id=sched.id, definition_id=sched.definition_id,
        owner_username=sched.owner_username, status=status,
        created_at=datetime.now(timezone.utc) - timedelta(days=age_days))
    db.session.add(run)
    db.session.flush()
    root = Path(current_app.instance_path) / "generated-reports"
    root.mkdir(parents=True, exist_ok=True)
    rel = Path("generated-reports") / f"{run.id}.csv"
    (Path(current_app.instance_path) / rel).write_bytes(b"x" * size)
    run.file_path = str(rel)
    db.session.commit()
    return run


@pytest.fixture
def schedule(app):
    with app.app_context():
        rd = _mk_definition()
        db.session.flush()
        sched = _mk_schedule(rd)
        db.session.commit()
        yield sched.id


def _reset_retention_settings():
    for key, val in (("report_files_keep_count", 30),
                     ("report_files_max_age_days", 90),
                     ("report_files_total_cap_bytes", 2147483648),
                     ("report_files_cap_warned", False)):
        settings_mod.set(key, val)
    db.session.commit()


class TestCountLimit:
    def test_newest_kept_older_files_pruned_with_audit(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_keep_count", 3)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            runs = [_mk_run(sched, age_days=0) for _ in range(5)]
            # make creation order deterministic: newest last
            for i, r in enumerate(runs):
                r.created_at = datetime.now(timezone.utc) - timedelta(minutes=5 - i)
            db.session.commit()
            pruned = prune_generated_report_files()
            assert pruned == 2
            complete = ReportRun.query.filter_by(schedule_id=schedule, status="complete").all()
            expired = ReportRun.query.filter_by(schedule_id=schedule, status="expired").all()
            assert len(complete) == 3
            assert len(expired) == 2
            assert all(r.file_path == "" for r in expired)
            events = AuditEvent.query.filter_by(event="report_schedule.retention_pruned").all()
            assert len(events) == 2
            assert all("reason=count" in (e.detail or "") for e in events)
            assert all(f"schedule={schedule}" in (e.detail or "") for e in events)
            assert all(".csv" in (e.detail or "") for e in events)
            _reset_retention_settings()

    def test_definitions_and_schedules_never_touched(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_keep_count", 1)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            for _ in range(3):
                _mk_run(sched)
            prune_generated_report_files()
            assert db.session.get(ReportSchedule, schedule) is not None
            assert ReportDefinition.query.count() >= 1
            _reset_retention_settings()


class TestAgeLimit:
    def test_files_older_than_age_limit_pruned(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_max_age_days", 90)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            old = _mk_run(sched, age_days=91)
            young = _mk_run(sched, age_days=10)
            prune_generated_report_files()
            assert db.session.get(ReportRun, old.id).status == "expired"
            assert db.session.get(ReportRun, young.id).status == "complete"
            events = AuditEvent.query.filter_by(event="report_schedule.retention_pruned").all()
            assert any("reason=age" in (e.detail or "") for e in events)
            _reset_retention_settings()

    def test_age_zero_disables_age_pruning(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_max_age_days", 0)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            old = _mk_run(sched, age_days=3650)
            prune_generated_report_files()
            assert db.session.get(ReportRun, old.id).status == "complete"
            _reset_retention_settings()


class TestDiskCap:
    def test_cap_blocks_generation_with_clear_error_and_no_deletion(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_total_cap_bytes", 15)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            existing = _mk_run(sched, size=20)
            state = report_files_cap_state()
            assert state["capped"] is True
            fired = fire_due_report_schedules()
            assert fired == 1
            newest = (ReportRun.query.filter_by(schedule_id=schedule)
                      .order_by(ReportRun.created_at.desc()).first())
            assert newest.status == "failed"
            assert "disk cap" in newest.error_text
            # the pre-existing file must still be there — never deleted for space
            assert db.session.get(ReportRun, existing.id).status == "complete"
            from flask import current_app
            assert (Path(current_app.instance_path) / existing.file_path).exists()
            warnings = AuditEvent.query.filter_by(
                event="report_schedule.retention_cap_warning").all()
            assert warnings, "cap warning must be audited, never silent"
            _reset_retention_settings()

    def test_cap_warning_audited_once_per_transition(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_total_cap_bytes", 15)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            _mk_run(sched, size=20)
            prune_generated_report_files()
            prune_generated_report_files()
            warnings = AuditEvent.query.filter_by(
                event="report_schedule.retention_cap_warning").all()
            assert len(warnings) == 1
            _reset_retention_settings()

    def test_below_cap_generation_proceeds(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            state = report_files_cap_state()
            assert state["capped"] is False
            assert generated_reports_disk_use() >= 0
            _reset_retention_settings()


class TestOverlapSafety:
    def test_already_claimed_run_is_not_double_processed(self, app, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_keep_count", 1)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            runs = [_mk_run(sched) for _ in range(3)]
            # simulate overlapping tick: one run already claimed as expiring
            victim = sorted(runs, key=lambda r: r.created_at)[0]
            victim.status = "expiring"
            db.session.commit()
            prune_generated_report_files()
            # victim stays expiring (the other tick owns it); exactly one other expired
            assert db.session.get(ReportRun, victim.id).status == "expiring"
            expired = ReportRun.query.filter_by(status="expired").all()
            assert len(expired) == 1
            _reset_retention_settings()

    def test_failed_delete_does_not_abort_rest(self, app, schedule, monkeypatch):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_keep_count", 1)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            runs = [_mk_run(sched) for _ in range(3)]
            victim = sorted(runs, key=lambda r: r.created_at)[0]

            real_unlink = Path.unlink
            victim_name = f"{victim.id}.csv"

            def flaky(self, *a, **k):
                if self.name == victim_name:
                    raise OSError("simulated permission error")
                return real_unlink(self, *a, **k)

            monkeypatch.setattr(Path, "unlink", flaky)
            prune_generated_report_files()
            # victim claim released with visible error; the other run still pruned
            v = db.session.get(ReportRun, victim.id)
            assert v.status == "complete"
            assert "retention delete failed" in v.error_text
            expired = ReportRun.query.filter_by(status="expired").all()
            assert len(expired) == 1
            _reset_retention_settings()


class TestDownloadAfterPruning:
    def test_download_of_pruned_file_gives_clear_message(self, app, client, login_as, schedule):
        with app.app_context():
            _reset_retention_settings()
            settings_mod.set("report_files_keep_count", 1)
            db.session.commit()
            sched = db.session.get(ReportSchedule, schedule)
            runs = [_mk_run(sched) for _ in range(2)]
            oldest = sorted(runs, key=lambda r: r.created_at)[0]
            prune_generated_report_files()
            assert db.session.get(ReportRun, oldest.id).status == "expired"
            oldest_id = oldest.id
            _reset_retention_settings()
        login_as("admin")
        resp = client.get(f"/reports/runs/{oldest_id}/download", follow_redirects=True)
        assert resp.status_code == 200
        assert b"retention pruning" in resp.data
        assert b"404" not in resp.data[:200]


class TestAdminConfiguration:
    def test_settings_persist_and_validate(self, app, client, login_as):
        login_as("admin")
        resp = client.post("/system/reporting/save", data={
        "reason": "test configuration change",
            "retention_artifact_days": "0", "retention_metadata_days": "0",
            "report_files_keep_count": "12", "report_files_max_age_days": "45",
            "report_files_total_cap_bytes": "1073741824"}, follow_redirects=True)
        assert resp.status_code == 200
        with app.app_context():
            assert settings_mod.get("report_files_keep_count") == 12
            assert settings_mod.get("report_files_max_age_days") == 45
            assert settings_mod.get("report_files_total_cap_bytes") == 1073741824
            _reset_retention_settings()

    def test_reporting_page_shows_disk_use(self, app, client, login_as, schedule):
        with app.app_context():
            sched = db.session.get(ReportSchedule, schedule)
            _mk_run(sched, size=100)
        login_as("admin")
        resp = client.get("/system/reporting")
        assert resp.status_code == 200
        assert b"generated report files" in resp.data.lower()

    def test_health_page_shows_cap_state(self, app, client, login_as):
        login_as("admin")
        resp = client.get("/system/health")
        assert resp.status_code == 200
        assert b"Generated report files" in resp.data
