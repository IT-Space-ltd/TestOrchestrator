"""Scheduled saved-report generation (CSV, XLSX, PDF and DOCX)."""

import json
from datetime import timedelta
from pathlib import Path

from flask import current_app

from ..execution import utcnow
from ..dbcompat import datetime_bound
from ..extensions import db
from ..models import ReportDefinition, ReportRun, ReportSchedule, User, record_audit
from .. import usertz

DEFAULT_KEEP_COUNT = 30
DEFAULT_MAX_AGE_DAYS = 90
DEFAULT_TOTAL_CAP_BYTES = 2 * 1024 * 1024 * 1024


def _retention_limits():
    from .. import settings as settings_mod
    def _int(key, default):
        raw = settings_mod.get(key)
        if raw is None:
            return default
        try:
            return int(raw)
        except (TypeError, ValueError):
            return default
    keep = _int("report_files_keep_count", DEFAULT_KEEP_COUNT)
    age = _int("report_files_max_age_days", DEFAULT_MAX_AGE_DAYS)
    cap = _int("report_files_total_cap_bytes", DEFAULT_TOTAL_CAP_BYTES)
    return {"keep": max(1, keep), "age": max(0, age), "cap": max(0, cap)}


def generated_reports_disk_use():
    """Bytes currently held by generated report files on disk (truth is the
    directory, not the database rows)."""
    root = Path(current_app.instance_path) / "generated-reports"
    total = 0
    try:
        if root.is_dir():
            for entry in root.iterdir():
                try:
                    if entry.is_file() and not entry.name.endswith(".part"):
                        total += entry.stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


def report_files_cap_state():
    limits = _retention_limits()
    use = generated_reports_disk_use()
    return {"use_bytes": use, "cap_bytes": limits["cap"],
            "capped": 0 < limits["cap"] <= use}


def _config(definition):
    try:
        raw = json.loads(definition.config_json or "{}")
        return raw if isinstance(raw, dict) else {}
    except (TypeError, ValueError):
        return {}


def _report_and_csv(definition, owner):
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
    elif rtype == "custom":
        from .builder import compute_custom_report
        report, body, _figures = compute_custom_report(
            owner, filters, cfg.get("builder_sections") or [], tz=tz)
    elif rtype in mapping:
        report = mapping[rtype][0](owner, filters, tz=tz)
        body = mapping[rtype][1](report)
    else:
        raise ValueError("unsupported scheduled report type")
    return rtype, report, body, tz


def _figure_json(rtype, report):
    """Reconstruct the same server figure definitions used by the Reports UI."""
    from .builder import figure_json_for_report
    return figure_json_for_report(rtype, report)


def _output_payload(output_format, rtype, csv_body, report, figures,
                    tz, expected, chart_note):
    if output_format == "csv":
        return csv_body.encode("utf-8")
    if output_format == "xlsx":
        from .chart_render import render_plotly_pngs
        from .exports import build_xlsx
        rendered = render_plotly_pngs(figures) if figures else {}
        payload, _meta = build_xlsx(rtype, csv_body, report, figures,
                                    rendered, tz, expected_charts=expected)
        return payload
    if output_format in {"pdf", "docx"}:
        from .chart_render import render_plotly_pngs
        from .exports import build_docx, build_pdf
        rendered = render_plotly_pngs(figures) if figures else {}
        submissions = list(rendered.values())
        build = build_pdf if output_format == "pdf" else build_docx
        payload, _meta = build(rtype, csv_body, report, submissions, tz,
                               expected_charts=expected,
                               chart_note=chart_note)
        return payload
    raise ValueError("unsupported scheduled report format")


def _generate_output(definition, owner, run, output_format):
    rtype, report, csv_body, tz = _report_and_csv(definition, owner)
    suffix = output_format
    figures = _figure_json(rtype, report)
    expected = len(figures or {})
    report["title"] = rtype.replace("-", " ")
    has_chart_data = any(fig and fig != "null" for fig in (figures or {}).values())
    chart_note = ("No chart data matches the selected report filters. "
                  "The data table remains authoritative.") if figures and not has_chart_data else None
    payload = _output_payload(output_format, rtype, csv_body, report,
                              figures, tz, expected, chart_note)
    rel = Path("generated-reports") / f"{run.id}.{suffix}"
    root = Path(current_app.instance_path)
    (root / "generated-reports").mkdir(parents=True, exist_ok=True)
    path = root / rel
    part = path.with_name(path.name + ".part")
    try:
        part.write_bytes(payload)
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
    """Delete the file for a run already claimed with status='expiring'.

    A failed delete must not abort pruning: the claim is released back to
    'complete' so the next tick retries, and the error stays visible on the
    run row.
    """
    path = _run_file_path(run)
    try:
        if path is not None and path.is_file():
            path.unlink()
    except OSError as exc:
        run.status = "complete"
        run.error_text = f"retention delete failed (will retry): {exc}"[:1000]
        return False
    run.file_path = ""
    run.status = "expired"
    run.error_text = reason
    return True


def _claim_for_expiry(run_id):
    """Atomically move complete -> expiring. The row write lock is retained
    until the caller's audit transaction commits, so overlapping ticks cannot
    both delete the same file. True only for the winning tick."""
    updated = db.session.query(ReportRun).filter(
        ReportRun.id == run_id,
        ReportRun.status == "complete").update(
            {"status": "expiring"}, synchronize_session="evaluate")
    return bool(updated)


def _run_expiry_reasons(run, idx, limits, cutoff, now):
    reasons = []
    if idx >= limits["keep"]:
        reasons.append("count")
    created = run.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=now.tzinfo)
    if cutoff is not None and created is not None and created < cutoff:
        reasons.append("age")
    return reasons


def _prune_schedule_runs(sched, limits, cutoff, now):
    pruned = 0
    runs = ReportRun.query.filter_by(
        schedule_id=sched.id, status="complete").order_by(
            ReportRun.created_at.desc()).all()
    for idx, run in enumerate(runs):
        reasons = _run_expiry_reasons(run, idx, limits, cutoff, now)
        if not reasons:
            continue
        fname = Path(run.file_path).name if run.file_path else "(no file)"
        if not _claim_for_expiry(run.id):
            continue  # an overlapping tick owns this run
        label = "+".join(reasons)
        if _expire_file(run, f"retention pruning: {label} limit"):
            record_audit("system", "report_schedule.retention_pruned",
                         f"schedule={sched.id} file={fname} reason={label}",
                         event_code="system.retention_swept",
                         object_type="generated_report", object_id=str(run.id),
                         reason="scheduled report retention policy execution",
                         changes={"file_state": {"old": "stored", "new": "expired"}},
                         enforce_reason=True)
            db.session.commit()
            pruned += 1
        else:
            db.session.commit()
    return pruned


def _update_cap_warning() -> None:
    # Cap warning: audited once per transition into the capped state, never
    # silently, and cleared when usage drops below the cap again.
    from .. import settings as settings_mod
    state = report_files_cap_state()
    warned = bool(settings_mod.get("report_files_cap_warned", False))
    if state["capped"] and not warned:
        settings_mod.set("report_files_cap_warned", True)
        record_audit("system", "report_schedule.retention_cap_warning",
                     f"generated reports use {state['use_bytes']} bytes, "
                     f"cap {state['cap_bytes']} — scheduled generation paused")
        db.session.commit()
    elif not state["capped"] and warned:
        settings_mod.set("report_files_cap_warned", False)
        db.session.commit()


def prune_generated_report_files(now=None):
    """Worker-tick retention pruning for generated report files.

    Rules (admin-configurable, defaults newest 30 per schedule / 90 days /
    2 GiB total cap):

    - count: files beyond the newest ``keep`` per schedule are pruned;
    - age: files older than ``age`` days are pruned (0 disables age pruning);
    - cap: NEVER deletes to make room — reaching the cap stops new
      generation and raises a throttled admin warning instead.

    Only generated files and their run rows are touched; definitions and
    schedules are never modified. Every deletion writes an audit event with
    the schedule, file name, and reason (count/age).
    """
    now = now or utcnow()
    limits = _retention_limits()
    cutoff = (now - timedelta(days=limits["age"])) if limits["age"] > 0 else None
    pruned = 0
    for sched in ReportSchedule.query.all():
        pruned += _prune_schedule_runs(sched, limits, cutoff, now)
    _update_cap_warning()
    return pruned


REPORT_SCHEDULE_FIRE_BATCH = 25


def fire_due_report_schedules(now=None):
    """Fire due report schedules with atomic claims and durable failure rows."""
    now = now or utcnow()
    fired = 0
    due = (ReportSchedule.query.filter(
        ReportSchedule.enabled.is_(True),
        ReportSchedule.next_run_at <= datetime_bound(now))
        .order_by(ReportSchedule.next_run_at)
        .limit(REPORT_SCHEDULE_FIRE_BATCH).all())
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
            cap = report_files_cap_state()
            if cap["capped"]:
                raise ValueError(
                    "generated-report disk cap reached "
                    f"({cap['use_bytes']} of {cap['cap_bytes']} bytes) — "
                    "scheduled generation is paused until an administrator "
                    "frees space or raises the cap; no files were deleted "
                    "to make room")
            _generate_output(definition, owner, run, sched.format or "csv")
            run.status = "complete"
            run.completed_at = now
            record_audit("system", "report_schedule.generated", run.id)
        except Exception as exc:  # durable per-run failure, retried next interval
            run.status = "failed"
            run.error_text = str(exc)[:1000]
            run.completed_at = now
            record_audit("system", "report_schedule.failed", run.id)
        db.session.commit()
        fired += 1
    prune_generated_report_files(now=now)
    db.session.commit()
    return fired
