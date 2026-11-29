"""Scheduled saved-report generation (CSV until export dependencies are approved)."""

import json
from datetime import timedelta
from pathlib import Path

from flask import current_app

from ..execution import utcnow
from ..extensions import db
from ..models import ReportDefinition, ReportRun, ReportSchedule, User, record_audit
from .. import usertz

MAX_RUN_FILES_PER_SCHEDULE = 10
MAX_GENERATED_REPORT_BYTES = 256 * 1024 * 1024


def _config(definition):
    try:
        raw = json.loads(definition.config_json or "{}")
        return raw if isinstance(raw, dict) else {}
    except (TypeError, ValueError):
        return {}


def _generate_csv(definition, owner, run):
    from . import queries as q
    cfg = _config(definition)
    filters = cfg.get("filters") or {}
    tz = usertz.user_zone(owner)
    rtype = cfg.get("report_type") or definition.report_type
    mapping = {
        "execution-summary": (q.execution_summary, q.execution_csv),
        "trends": (q.trend_report, q.trend_csv),
        "failures": (q.failure_report, q.failure_csv),
        "failure-analysis": (q.failure_analysis_report, q.failure_analysis_csv),
        "schedule-reliability": (q.schedule_reliability_report, q.schedule_reliability_csv),
        "utilization": (q.utilization_report, q.utilization_csv),
        "target-results": (q.target_results_report, q.target_results_csv),
        "framework-comparison": (q.framework_comparison_report, q.framework_comparison_csv),
        "audit-compliance": (q.audit_compliance_report, q.audit_compliance_csv),
        "traceability": (q.traceability_report, q.traceability_csv),
    }
    if rtype == "comparison":
        report = q.comparison_report(owner, filters, cfg.get("filters_b") or {}, tz=tz)
        body = q.comparison_csv(report)
    elif rtype in mapping:
        report = mapping[rtype][0](owner, filters, tz=tz)
        body = mapping[rtype][1](report)
    else:
        raise ValueError("unsupported scheduled report type")
    rel = Path("generated-reports") / f"{run.id}.csv"
    root = Path(current_app.instance_path)
    (root / "generated-reports").mkdir(parents=True, exist_ok=True)
    path = root / rel
    part = path.with_name(path.name + ".part")
    try:
        part.write_text(body, encoding="utf-8")
        part.replace(path)
    finally:
        if part.exists():
            part.unlink()
    run.file_path = str(rel)
    run.row_count = len(report.get("rows", []))




def _run_file_path(run):
    if not run.file_path:
        return None
    root = Path(current_app.instance_path).resolve()
    path = (root / run.file_path).resolve()
    if root not in path.parents:
        return None
    return path


def _expire_file(run, reason):
    path = _run_file_path(run)
    if path is not None and path.is_file():
        path.unlink()
    run.file_path = ""
    run.status = "expired"
    run.error_text = reason


def prune_generated_report_files():
    """Enforce disclosed file retention without deleting run metadata."""
    changed = False
    for sched in ReportSchedule.query.all():
        runs = ReportRun.query.filter_by(
            schedule_id=sched.id, status="complete").order_by(
                ReportRun.created_at.desc()).all()
        for run in runs[MAX_RUN_FILES_PER_SCHEDULE:]:
            _expire_file(run, "retention limit: latest 10 generated files per schedule")
            changed = True
    root = Path(current_app.instance_path).resolve()
    rows = []
    total = 0
    for run in ReportRun.query.filter_by(status="complete").order_by(
            ReportRun.created_at.desc()).all():
        path = _run_file_path(run)
        size = path.stat().st_size if path is not None and path.is_file() else 0
        rows.append((run, size)); total += size
    for run, size in rows:
        if total <= MAX_GENERATED_REPORT_BYTES:
            break
        _expire_file(run, "generated-report disk cap reached")
        total -= size; changed = True
    if changed:
        record_audit("system", "report_schedule.retention_pruned", "generated files")


def fire_due_report_schedules(now=None):
    """Fire due report schedules with atomic claims and durable failure rows."""
    now = now or utcnow()
    fired = 0
    due = ReportSchedule.query.filter(ReportSchedule.enabled.is_(True),
                                      ReportSchedule.next_run_at <= now).all()
    for sched in due:
        claimed = db.session.query(ReportSchedule).filter(
            ReportSchedule.id == sched.id,
            ReportSchedule.enabled.is_(True),
            ReportSchedule.next_run_at == sched.next_run_at).update(
                {"next_run_at": now + timedelta(minutes=sched.interval_minutes)}, synchronize_session=False)
        if not claimed:
            db.session.rollback(); continue
        definition = db.session.get(ReportDefinition, sched.definition_id)
        run = ReportRun(schedule_id=sched.id, definition_id=sched.definition_id,
                        owner_username=sched.owner_username)
        db.session.add(run); db.session.flush()
        try:
            if definition is None:
                raise ValueError("report definition no longer exists")
            owner = User.query.filter_by(username=sched.owner_username).first()
            if owner is None:
                raise ValueError("schedule owner no longer exists")
            if not owner.is_active:
                raise ValueError("schedule owner is disabled")
            _generate_csv(definition, owner, run)
            run.status = "complete"
            record_audit("system", "report_schedule.generated", run.id)
        except Exception as exc:  # durable per-run failure, retried next interval
            run.status = "failed"
            run.error_text = str(exc)[:1000]
            record_audit("system", "report_schedule.failed", run.id)
        run.completed_at = now
        db.session.commit()
        prune_generated_report_files()
        db.session.commit()
        fired += 1
    return fired
