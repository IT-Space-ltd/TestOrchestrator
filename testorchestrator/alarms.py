"""System alarm centre for audit, operational-log, clock and storage conditions.

The durable row is current operator-facing control state, not editable audit
evidence: raises are critical operational-log entries, acknowledgements are
hash-chained audit records, and configured webhook delivery is durable outbox
work. Detectors are deliberately evidence-based — a condition clears only when
newer contrary evidence exists, never merely because a row is old.
"""

from __future__ import annotations

import math
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import current_app
from sqlalchemy.exc import IntegrityError

from . import settings as settings_mod
from .extensions import db
from .models import (AuditEvent, AuditIntegrityRun, AuditSeal, SystemAlarm,
                     TimeDriftCheck)

CONDITION_AUDIT_WRITE_FAILURE = "audit_write_failure"
CONDITION_INTEGRITY_FAILURE = "integrity_failure"
CONDITION_SEAL_FAILURE = "seal_failure"
CONDITION_EXTERNAL_SEAL_UNREACHABLE = "external_seal_unreachable"
CONDITION_CLOCK_DRIFT = "clock_drift_over_threshold"
CONDITION_CLOCK_ANOMALY = "clock_anomaly"
CONDITION_LOG_STORAGE_FULL = "log_storage_nearly_full"
CONDITION_EXTERNAL_LOG_OUTPUT_FAILING = "external_log_output_failing"
CONDITION_ARCHIVE_RETENTION_FAILURE = "archive_retention_failure"
CONDITION_UNREVIEWED_AUDIT_OLD = "unreviewed_audit_entries_old"

CONDITION_LABELS = {
    CONDITION_AUDIT_WRITE_FAILURE: "Audit write failure",
    CONDITION_INTEGRITY_FAILURE: "Integrity verification failure",
    CONDITION_SEAL_FAILURE: "Seal failure",
    CONDITION_EXTERNAL_SEAL_UNREACHABLE: "External seal destination unreachable",
    CONDITION_CLOCK_DRIFT: "Clock drift over threshold",
    CONDITION_CLOCK_ANOMALY: "Clock anomaly",
    CONDITION_LOG_STORAGE_FULL: "Log storage nearly full",
    CONDITION_EXTERNAL_LOG_OUTPUT_FAILING: "External log output failing",
    CONDITION_ARCHIVE_RETENTION_FAILURE: "Archive or retention failure",
    CONDITION_UNREVIEWED_AUDIT_OLD: "Unreviewed audit entries over limit",
}

# These are point-in-time failures. Acknowledgement completes operator handling
# of that occurrence; a later occurrence raises the same condition/source again.
EPISODIC_CONDITIONS = frozenset({
    CONDITION_AUDIT_WRITE_FAILURE,
    CONDITION_ARCHIVE_RETENTION_FAILURE,
})

ACTIVE_STATES = ("active", "acknowledged")
ALARM_WORKER_INTERVAL_SECONDS = 60.0
_last_worker_evaluation_monotonic = 0.0


class AlarmError(ValueError):
    """Alarm input or state transition is invalid."""


class AlarmConfigurationError(ValueError):
    """Alarm configuration input is invalid."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _iso(value):
    value = aware(value)
    return value.isoformat() if value is not None else None


def condition_label(condition: str) -> str:
    return CONDITION_LABELS.get(condition, condition.replace("_", " "))


def alarm_configuration() -> dict:
    return {
        "acknowledgement_period_hours": float(settings_mod.get(
            "alarm_acknowledgement_period_hours", 24.0)),
        "external_seal_unreachable_hours": float(settings_mod.get(
            "alarm_external_seal_unreachable_hours", 24.0)),
        "log_storage_threshold_percent": float(settings_mod.get(
            "alarm_log_storage_threshold_percent", 90.0)),
        "unreviewed_audit_age_days": float(settings_mod.get(
            "audit_review_alarm_age_days", settings_mod.get(
                "alarm_unreviewed_audit_age_days", 35.0))),
    }


def _validate_positive_hours(value, field: str, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise AlarmConfigurationError(f"{field} must be a number") from None
    if not math.isfinite(number) or not 0 < number <= maximum:
        raise AlarmConfigurationError(
            f"{field} must be greater than 0 and at most {maximum:g}")
    return number


def validate_alarm_configuration(values: dict) -> dict:
    ack_hours = _validate_positive_hours(
        values.get("acknowledgement_period_hours", 24.0),
        "acknowledgement period hours", 24 * 30)
    unreachable_hours = _validate_positive_hours(
        values.get("external_seal_unreachable_hours", 24.0),
        "external seal unreachable hours", 24 * 30)
    review_days = _validate_positive_hours(
        values.get("unreviewed_audit_age_days", 35.0),
        "unreviewed audit age days", 3650)
    try:
        storage_percent = float(values.get("log_storage_threshold_percent", 90.0))
    except (TypeError, ValueError):
        raise AlarmConfigurationError(
            "log storage threshold percent must be a number") from None
    if not math.isfinite(storage_percent) or not 50 <= storage_percent < 100:
        raise AlarmConfigurationError(
            "log storage threshold percent must be at least 50 and below 100")
    return {
        "acknowledgement_period_hours": ack_hours,
        "external_seal_unreachable_hours": unreachable_hours,
        "log_storage_threshold_percent": storage_percent,
        "unreviewed_audit_age_days": review_days,
    }


def save_alarm_configuration(values: dict, *, actor_key: str, actor_user=None,
                             reason: str) -> dict:
    """Stage validated alarm settings and their mandatory audit record.

    The caller owns the commit so the settings mutation and audit record share
    exactly one transaction, as required for configuration changes.
    """
    from . import audit_catalogue as audit_events
    from .audit_foundation import require_valid_reason, write_audit_record

    validated = validate_alarm_configuration(values)
    valid_reason = require_valid_reason(
        audit_events.AUDIT_EVENT_SETTINGS_CHANGED, reason)
    old = alarm_configuration()
    settings_mod.set("alarm_acknowledgement_period_hours",
                     validated["acknowledgement_period_hours"])
    settings_mod.set("alarm_external_seal_unreachable_hours",
                     validated["external_seal_unreachable_hours"])
    settings_mod.set("alarm_log_storage_threshold_percent",
                     validated["log_storage_threshold_percent"])
    settings_mod.set("alarm_unreviewed_audit_age_days",
                     validated["unreviewed_audit_age_days"])
    settings_mod.set("audit_review_alarm_age_days",
                     validated["unreviewed_audit_age_days"])
    write_audit_record(
        actor_key or "system", "settings.alarms",
        "alarm acknowledgement and detection settings changed",
        actor_user=actor_user,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="alarm_configuration", object_id="system-alarms",
        reason=valid_reason, enforce_reason=True,
        changes={key: {"old": old[key], "new": validated[key]}
                 for key in validated})
    return validated


def _query_alarm(condition: str, source_key: str):
    return SystemAlarm.query.filter_by(
        condition=condition, source_key=source_key).first()


def _new_alarm(condition: str, source_key: str, now: datetime) -> SystemAlarm:
    import uuid
    return SystemAlarm(
        id=uuid.uuid4().hex, condition=condition, source_key=source_key,
        state="active", first_raised_at=now, last_raised_at=now,
        last_detected_at=now, occurrence_count=0)


def _clear_acknowledgement(row: SystemAlarm) -> None:
    row.acknowledged_by_user_id = None
    row.acknowledged_by_key = ""
    row.acknowledged_at = None
    row.acknowledgement_comment = ""
    row.acknowledgement_expires_at = None


def _transition_for_detection(row: SystemAlarm, now: datetime) -> bool:
    """Apply current-condition state; True means a raise notification is owed."""
    if row.state == "resolved":
        row.state = "active"
        row.resolved_at = None
        _clear_acknowledgement(row)
        row.occurrence_count += 1
        return True
    if row.state != "acknowledged":
        return row.occurrence_count == 0
    expires = aware(row.acknowledgement_expires_at)
    episodic_recurrence = row.condition in EPISODIC_CONDITIONS
    if not episodic_recurrence and (expires is None or expires > now):
        return False
    row.state = "active"
    _clear_acknowledgement(row)
    row.occurrence_count += 1
    return True


def _enqueue_alarm_webhooks(row: SystemAlarm) -> int:
    """Durable fan-out to endpoints explicitly subscribed to ``alarm``.

    Existing webhook endpoints are execution-scoped by default; system alarms
    therefore require the explicit ``alarm`` event token rather than being
    implicitly sent to every execution subscriber. Project scope is not applied
    because installation alarms are not project evidence.
    """
    import json
    from .execution import OutboxEvent, WebhookEndpoint

    count = 0
    for endpoint in WebhookEndpoint.query.filter_by(enabled=True).all():
        if "alarm" not in endpoint.event_set():
            continue
        db.session.add(OutboxEvent(
            kind="alarm-webhook",
            payload_json=json.dumps({"endpoint_id": endpoint.id,
                                     "alarm_id": row.id})))
        count += 1
    return count


def _emit_alarm_operational_entry(row: SystemAlarm) -> None:
    from .logs import emit

    label = condition_label(row.condition)
    occurrence = "re-raised" if row.occurrence_count > 1 else "raised"
    category = ("config" if row.condition == CONDITION_AUDIT_WRITE_FAILURE
                else "system")
    emit("alarm-centre", f"{label} alarm {occurrence}: {row.message}",
         severity="critical", category=category, details=row.condition,
         source="system", event_code="operational.critical", outcome="failed")


def _raise_condition_once(condition: str, message: str, *, source_key: str = "",
                          details: str = "", commit: bool = True) -> SystemAlarm:
    """Raise or refresh one condition and durably fan out its notification.

    Repeated detection while active only refreshes the message/time. While
    acknowledged it stays quiet until the acknowledgement period expires; when
    the condition is still present then, the same row re-enters ``active`` and
    the critical operational-log/webhook notifications are emitted again.
    """
    condition = (condition or "").strip()
    if condition not in CONDITION_LABELS:
        raise AlarmError(f"unknown alarm condition: {condition}")
    source_key = (source_key or condition)[:128]
    message = str(message or condition_label(condition))[:4000]
    now = utcnow()
    row = _query_alarm(condition, source_key)
    created = row is None
    if created:
        row = _new_alarm(condition, source_key, now)
        db.session.add(row)
    notify = _transition_for_detection(row, now)
    row.message = message
    row.details = str(details or "")[:4000]
    row.last_detected_at = now
    row.updated_at = now
    if notify:
        if created:
            row.occurrence_count = 1
        row.last_raised_at = now
        _enqueue_alarm_webhooks(row)
        # ``emit`` intentionally owns this commit: the alarm row and durable
        # webhook outbox rows are already pending in the same session, so the
        # raise state, critical log evidence and delivery work commit together.
        _emit_alarm_operational_entry(row)
    elif commit:
        db.session.commit()
    return row


def raise_condition(condition: str, message: str, *, source_key: str = "",
                    details: str = "", commit: bool = True) -> SystemAlarm:
    """Race-safe public raise entry point for worker and request processes."""
    try:
        return _raise_condition_once(
            condition, message, source_key=source_key,
            details=details, commit=commit)
    except IntegrityError:
        # Health-page and worker evaluators may concurrently observe the same
        # first breach. The unique condition/source key is the serialization
        # contract: roll back the losing insert, read the winner, and refresh
        # it rather than duplicating or losing the alarm.
        db.session.rollback()
        return _raise_condition_once(
            condition, message, source_key=source_key,
            details=details, commit=commit)


def resolve_condition(condition: str, *, source_key: str = "",
                      commit: bool = True) -> bool:
    """Clear current operator attention when contrary evidence exists."""
    source_key = (source_key or condition)[:128]
    row = _query_alarm(condition, source_key)
    if row is None or row.state == "resolved":
        return False
    row.state = "resolved"
    row.resolved_at = utcnow()
    row.updated_at = row.resolved_at
    if commit:
        db.session.commit()
    return True


def acknowledge_alarm(row: SystemAlarm, *, comment: str, actor_key: str,
                      actor_user=None) -> SystemAlarm:
    """Acknowledge with mandatory comment and audited actor attribution.

    The caller owns the commit so the mutable state transition and immutable
    audit record succeed or roll back together.
    """
    from .audit_foundation import write_audit_record

    if row.state not in ACTIVE_STATES:
        raise AlarmError("only an active or already acknowledged alarm can be acknowledged")
    comment = (comment or "").strip()
    if not comment:
        raise AlarmError("acknowledgement comment is required")
    if len(comment) > 1000:
        raise AlarmError("acknowledgement comment must be at most 1000 characters")
    now = utcnow()
    old_state = row.state
    old_comment = row.acknowledgement_comment
    old_expires = _iso(row.acknowledgement_expires_at)
    period_hours = alarm_configuration()["acknowledgement_period_hours"]
    row.state = "acknowledged"
    row.acknowledged_by_user_id = getattr(actor_user, "id", None)
    row.acknowledged_by_key = (actor_key or "system")[:64]
    row.acknowledged_at = now
    row.acknowledgement_comment = comment
    row.acknowledgement_expires_at = now + timedelta(hours=period_hours)
    row.updated_at = now
    write_audit_record(
        actor_key or "system", "audit.alarm_acknowledged",
        f"{condition_label(row.condition)} alarm acknowledged",
        actor_user=actor_user, event_code="audit.alarm_acknowledged",
        object_type="system_alarm", object_id=row.id,
        reason=comment,
        changes={"state": {"old": old_state, "new": "acknowledged"},
                 "acknowledgement_comment": {"old": old_comment,
                                             "new": comment},
                 "acknowledgement_expires_at": {
                     "old": old_expires,
                     "new": row.acknowledgement_expires_at.isoformat()}},
        content_reference=f"alarm:{row.id}")
    return row


def alarm_json(row: SystemAlarm) -> dict:
    return {
        "id": row.id,
        "condition": row.condition,
        "condition_label": condition_label(row.condition),
        "source_key": row.source_key,
        "state": row.state,
        "message": row.message,
        "details": row.details,
        "first_raised_at": _iso(row.first_raised_at),
        "last_raised_at": _iso(row.last_raised_at),
        "last_detected_at": _iso(row.last_detected_at),
        "occurrence_count": row.occurrence_count,
        "acknowledged_by_user_id": row.acknowledged_by_user_id,
        "acknowledged_by_key": row.acknowledged_by_key,
        "acknowledged_at": _iso(row.acknowledged_at),
        "acknowledgement_comment": row.acknowledgement_comment,
        "acknowledgement_expires_at": _iso(row.acknowledgement_expires_at),
        "resolved_at": _iso(row.resolved_at),
    }


def alarm_query(state: str = "", condition: str = ""):
    query = SystemAlarm.query
    if state:
        query = query.filter(SystemAlarm.state == state)
    if condition:
        query = query.filter(SystemAlarm.condition == condition)
    return query.order_by(SystemAlarm.state.asc(),
                          SystemAlarm.last_raised_at.desc(),
                          SystemAlarm.id.desc())


def current_alarms(include_acknowledged: bool = True):
    states = ACTIVE_STATES if include_acknowledged else ("active",)
    return (SystemAlarm.query.filter(SystemAlarm.state.in_(states))
            .order_by(SystemAlarm.last_raised_at.desc(), SystemAlarm.id.desc())
            .all())


def active_alarm_count() -> int:
    return SystemAlarm.query.filter_by(state="active").count()


def alarm_banner_context(limit: int = 3) -> dict:
    rows = current_alarms(include_acknowledged=False)
    return {"system_alarm_banner_items": rows[:limit],
            "system_alarm_banner_count": len(rows)}


def _resolve_episodic_acknowledgements() -> int:
    count = 0
    rows = SystemAlarm.query.filter(
        SystemAlarm.condition == CONDITION_AUDIT_WRITE_FAILURE,
        SystemAlarm.state == "acknowledged").all()
    for row in rows:
        count += int(resolve_condition(
            row.condition, source_key=row.source_key, commit=False))
    return count


def _apply_presence(condition: str, present: bool, message: str, *,
                    source_key: str = "", details: str = "") -> int:
    if present:
        raise_condition(condition, message, source_key=source_key,
                        details=details, commit=False)
        return 1
    return int(resolve_condition(condition, source_key=source_key,
                                 commit=False))


def _latest_integrity_failure(model, chain_name: str) -> tuple[bool, str]:
    latest = model.query.order_by(model.finished_at.desc(), model.id.desc()).first()
    failed = latest is not None and latest.status != "verified"
    if not failed:
        return False, ""
    return True, (f"{chain_name} integrity verification is {latest.status}; "
                  f"first failing sequence {latest.first_failing_sequence}: "
                  f"{latest.failure_nature} — {latest.failure_message}")


def _evaluate_integrity_failures() -> int:
    transitions = 0
    present, message = _latest_integrity_failure(AuditIntegrityRun, "audit-chain")
    transitions += _apply_presence(
        CONDITION_INTEGRITY_FAILURE, present, message,
        source_key="audit_chain")
    from .logs import OperationalLogIntegrityRun
    present, message = _latest_integrity_failure(
        OperationalLogIntegrityRun, "operational-log-chain")
    transitions += _apply_presence(
        CONDITION_INTEGRITY_FAILURE, present, message,
        source_key="operational_chain")
    return transitions


def _latest_time_pair(model, success_status: str, failure_status: str):
    latest_success = (model.query.filter_by(external_status=success_status)
                      .order_by(model.sealed_at.desc(), model.id.desc()).first())
    failures = (model.query.filter_by(external_status=failure_status)
                .order_by(model.sealed_at.asc(), model.id.asc()).all())
    return latest_success, failures


def _seal_failure_state(model, chain_name: str) -> tuple[bool, str, datetime | None]:
    success, failures = _latest_time_pair(model, "written", "failed")
    success_at = aware(success.sealed_at) if success is not None else None
    unresolved = [row for row in failures
                  if success_at is None or aware(row.sealed_at) > success_at]
    if not unresolved:
        return False, "", None
    row = unresolved[-1]
    message = (f"{chain_name} seal external anchor write failed at "
               f"{_iso(row.sealed_at)}: "
               f"{row.external_error or 'write failed'}")
    return True, message, aware(row.sealed_at)


def _apply_episodic_evidence(condition: str, present: bool, message: str,
                             happened_at, *, source_key: str) -> int:
    """Apply point-in-time evidence without re-raising an acknowledged occurrence."""
    if not present:
        return int(resolve_condition(condition, source_key=source_key,
                                     commit=False))
    row = _query_alarm(condition, source_key)
    if row is not None:
        acknowledged_at = aware(row.acknowledged_at)
        if (acknowledged_at is not None and happened_at is not None
                and happened_at <= acknowledged_at):
            # Resolution deliberately preserves the last acknowledgement as
            # operator history. It also identifies the covered occurrence:
            # without this check the next sweep would treat the same still
            # unresolved evidence row as a brand-new resolved->active raise.
            return int(resolve_condition(condition, source_key=source_key,
                                         commit=False))
        if row.state == "acknowledged":
            row.acknowledgement_expires_at = utcnow()
            db.session.flush()
    return _apply_presence(condition, True, message, source_key=source_key)


def _evaluate_one_seal_failure(model, chain_name: str, source_key: str) -> int:
    present, message, happened_at = _seal_failure_state(model, chain_name)
    return _apply_episodic_evidence(
        CONDITION_SEAL_FAILURE, present, message, happened_at,
        source_key=source_key)


def _evaluate_seal_failures() -> int:
    transitions = _evaluate_one_seal_failure(
        AuditSeal, "audit-chain", "audit_chain")
    from .logs import OperationalLogSeal
    transitions += _evaluate_one_seal_failure(
        OperationalLogSeal, "operational-log-chain", "operational_chain")
    return transitions


def _anchor_failure_times() -> list[datetime]:
    from .logs import OperationalLogSeal
    times = []
    for model in (AuditSeal, OperationalLogSeal):
        success, failures = _latest_time_pair(model, "written", "failed")
        success_at = aware(success.sealed_at) if success is not None else None
        times.extend(aware(row.sealed_at) for row in failures
                     if success_at is None or aware(row.sealed_at) > success_at)
    return times


def _evaluate_external_anchor_unreachable(now: datetime) -> int:
    configured = bool(str(settings_mod.get("audit_seal_external_path", "") or "").strip())
    failure_times = _anchor_failure_times() if configured else []
    if not failure_times:
        return int(resolve_condition(
            CONDITION_EXTERNAL_SEAL_UNREACHABLE, commit=False))
    oldest = min(failure_times)
    hours = alarm_configuration()["external_seal_unreachable_hours"]
    present = (now - oldest).total_seconds() >= hours * 3600
    message = (f"external seal destination has been unreachable since "
               f"{oldest.isoformat()} ({hours:g} hour limit)")
    return _apply_presence(CONDITION_EXTERNAL_SEAL_UNREACHABLE, present,
                           message)


def _evaluate_clock_drift() -> int:
    from .time_monitor import latest_check, time_configuration
    config = time_configuration()
    if not config["configured"]:
        return int(resolve_condition(CONDITION_CLOCK_DRIFT, commit=False))
    row = latest_check(config["source"])
    if row is None or row.status == "error":
        # Loss of the time source is measurement uncertainty, not evidence
        # that previously measured drift disappeared. Keep the prior alarm
        # state until an in-threshold comparison or monitoring removal.
        return 0
    if row.status != "over_threshold":
        return int(resolve_condition(CONDITION_CLOCK_DRIFT, commit=False))
    message = (f"clock drift {row.drift_seconds:+.3f} seconds exceeds "
               f"threshold {row.threshold_seconds:.3f} seconds using "
               f"time source {row.source}")
    return _apply_presence(CONDITION_CLOCK_DRIFT, True, message)


def _evaluate_clock_anomaly() -> int:
    latest = (AuditEvent.query.filter_by(event_code="audit.clock_anomaly")
              .order_by(AuditEvent.sequence_no.desc(), AuditEvent.id.desc())
              .first())
    if latest is None:
        return int(resolve_condition(CONDITION_CLOCK_ANOMALY,
                                     source_key="server_clock", commit=False))
    message = latest.detail_full or latest.detail or "server clock anomaly recorded"
    return _apply_episodic_evidence(
        CONDITION_CLOCK_ANOMALY, True, message, aware(latest.occurred_at),
        source_key="server_clock")


def _evaluate_external_log_output() -> int:
    from . import log_output
    output_config = log_output._config()
    enabled = bool(output_config.get("json_enabled") or
                   output_config.get("stdout_enabled"))
    status = log_output.status() if enabled else {}
    error = str(status.get("persistent_last_error") or "")
    buffered = int(status.get("buffered") or 0)
    present = enabled and bool(error or buffered)
    if not present:
        return int(resolve_condition(CONDITION_EXTERNAL_LOG_OUTPUT_FAILING,
                                     commit=False))
    message = (f"external structured log output is failing; "
               f"{buffered} event(s) buffered for retry. {error}".strip())
    return _apply_presence(CONDITION_EXTERNAL_LOG_OUTPUT_FAILING, True,
                           message)


def _existing_probe_path(raw: str) -> Path:
    path = Path(raw).expanduser()
    if path.suffix and not path.exists():
        path = path.parent
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _storage_probe_paths() -> list[Path]:
    paths = [Path(current_app.instance_path)]
    archive = str(settings_mod.get("operational_log_archive_path", "") or "").strip()
    if archive:
        paths.append(_existing_probe_path(archive))
    unique = []
    seen = set()
    for path in paths:
        key = str(path.resolve()) if path.exists() else str(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _evaluate_log_storage() -> int:
    threshold = alarm_configuration()["log_storage_threshold_percent"]
    worst = (0.0, "", 0, 0)
    try:
        for path in _storage_probe_paths():
            usage = shutil.disk_usage(path)
            percent = usage.used / usage.total * 100 if usage.total else 0.0
            if percent >= worst[0]:
                worst = (percent, str(path), usage.used, usage.total)
    except OSError as exc:
        worst = (100.0, f"storage probe failed: {exc}", 0, 0)
    percent, label, used, total = worst
    present = percent >= threshold
    if not present:
        return int(resolve_condition(CONDITION_LOG_STORAGE_FULL, commit=False))
    message = (f"log storage is {percent:.1f}% full at {label} "
               f"({used} of {total} bytes used; alarm threshold "
               f"{threshold:g}%)")
    return _apply_presence(CONDITION_LOG_STORAGE_FULL, True, message)


def _evaluate_archive_retention() -> int:
    from .logs import OperationalLogArchive
    transitions = 0
    categories = [row[0] for row in db.session.query(
        OperationalLogArchive.category).distinct().all()]
    for category in categories:
        failures = (OperationalLogArchive.query
                    .filter_by(category=category, status="failed")
                    .order_by(OperationalLogArchive.created_at.asc()).all())
        success = (OperationalLogArchive.query
                   .filter_by(category=category, status="verified")
                   .order_by(OperationalLogArchive.created_at.desc(),
                             OperationalLogArchive.id.desc()).first())
        success_at = aware(success.created_at) if success is not None else None
        unresolved = [row for row in failures
                      if success_at is None or aware(row.created_at) > success_at]
        present = bool(unresolved)
        message = ""
        happened_at = None
        if present:
            row = unresolved[-1]
            happened_at = aware(row.created_at)
            message = (f"archive or retention action for category {category} "
                       f"failed at {_iso(row.created_at)}: "
                       f"{row.verification_error or 'archive verification failed'}")
        transitions += _apply_episodic_evidence(
            CONDITION_ARCHIVE_RETENTION_FAILURE, present, message,
            happened_at, source_key=f"category:{category}")
    return transitions


def _evaluate_unreviewed_audit(now: datetime) -> int:
    from .audit_review import oldest_unreviewed
    oldest = oldest_unreviewed()
    days = alarm_configuration()["unreviewed_audit_age_days"]
    if oldest is None:
        return int(resolve_condition(CONDITION_UNREVIEWED_AUDIT_OLD,
                                     commit=False))
    oldest_at = aware(oldest.occurred_at)
    age_days = (now - oldest_at).total_seconds() / 86400
    present = age_days >= days
    if not present:
        return int(resolve_condition(CONDITION_UNREVIEWED_AUDIT_OLD,
                                     commit=False))
    message = (f"oldest unreviewed audit entry is {age_days:.1f} days old "
               f"({oldest_at.isoformat()}), exceeding the {days:g} day limit")
    return _apply_presence(CONDITION_UNREVIEWED_AUDIT_OLD, True, message)


def evaluate_alarms() -> dict:
    """Evaluate evidence-backed conditions once and return transition counts."""
    now = utcnow()
    counts = {"episodic_resolved": _resolve_episodic_acknowledgements()}
    counts["integrity"] = _evaluate_integrity_failures()
    counts["seals"] = _evaluate_seal_failures()
    counts["external_anchor"] = _evaluate_external_anchor_unreachable(now)
    counts["clock_drift"] = _evaluate_clock_drift()
    counts["clock_anomaly"] = _evaluate_clock_anomaly()
    counts["external_output"] = _evaluate_external_log_output()
    counts["log_storage"] = _evaluate_log_storage()
    counts["archive_retention"] = _evaluate_archive_retention()
    counts["unreviewed_audit"] = _evaluate_unreviewed_audit(now)
    db.session.commit()
    counts["active"] = active_alarm_count()
    counts["open"] = len(current_alarms(include_acknowledged=True))
    return counts


def process_due_alarms() -> int:
    """Periodic worker-tick evaluation, bounded independently of tick rate."""
    global _last_worker_evaluation_monotonic
    now = time.monotonic()
    if now - _last_worker_evaluation_monotonic < ALARM_WORKER_INTERVAL_SECONDS:
        return 0
    _last_worker_evaluation_monotonic = now
    result = evaluate_alarms()
    return int(result.get("active", 0))
