"""Scheduled saved-report generation (CSV until export dependencies are approved)."""

import json
from datetime import timedelta
from pathlib import Path

from flask import current_app

from ..execution import utcnow
from ..extensions import db
from ..models import ReportDefinition, ReportRun, ReportSchedule, User, record_audit
from .. import usertz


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
            _generate_csv(definition, owner, run)
            run.status = "complete"
            record_audit("system", "report_schedule.generated", run.id)
        except Exception as exc:  # durable per-run failure, retried next interval
            run.status = "failed"
            run.error_text = str(exc)[:1000]
            record_audit("system", "report_schedule.failed", run.id)
        run.completed_at = now
        db.session.commit()
        fired += 1
    return fired
