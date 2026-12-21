"""Server-clock drift monitoring (Delta-3 GX-TIM-03).

The monitor uses a plaintext NTP host or host:port configured by an
administrator. No timestamp is accepted from a user: each check stores the
server-side measurement instants, the remote-source instant, the signed drift
and the threshold that applied. With no configured source the status is the
explicitly honest ``time not monitored`` state rather than a synthetic success.
"""

from __future__ import annotations

import math
import socket
import struct
import time
from datetime import datetime, timedelta, timezone

from . import audit_catalogue as audit_events
from . import settings as settings_mod
from .extensions import db
from .models import TimeDriftCheck

NTP_PORT = 123
NTP_UNIX_EPOCH_DELTA = 2_208_988_800
DEFAULT_THRESHOLD_SECONDS = 5.0
MIN_THRESHOLD_SECONDS = 0.1
MAX_THRESHOLD_SECONDS = 86_400.0
MONITOR_INTERVAL_SECONDS = 15 * 60
PROBE_TIMEOUT_SECONDS = 2.0


class TimeSourceError(ValueError):
    """The configured time source is syntactically invalid or unreachable."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt):
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _normalize_ntp_source_text(value: str) -> str:
    raw = (value or "").strip()
    if raw.lower().startswith("ntp://"):
        raw = raw[6:].strip()
    if not raw:
        raise TimeSourceError("time source host is empty")
    if len(raw) > 255 or any(ch.isspace() for ch in raw) or \
            any(ch in raw for ch in "/?#"):
        raise TimeSourceError(
            "time source must be an NTP host or host:port without a path")
    return raw


def _split_bracketed_ntp_source(raw: str) -> tuple[str, int]:
    closing = raw.find("]")
    if closing < 0:
        raise TimeSourceError("bracketed IPv6 time source is malformed")
    host = raw[1:closing]
    rest = raw[closing + 1:]
    if not rest:
        return host, NTP_PORT
    if not rest.startswith(":") or not rest[1:].isdigit():
        raise TimeSourceError("time source port must be numeric")
    return host, int(rest[1:])


def _split_unbracketed_ntp_source(raw: str) -> tuple[str, int]:
    if raw.count(":") != 1:
        return raw, NTP_PORT
    possible_host, possible_port = raw.rsplit(":", 1)
    if not possible_port.isdigit():
        raise TimeSourceError("time source port must be numeric")
    return possible_host, int(possible_port)


def _validate_ntp_host_port(host: str, port: int) -> None:
    if not host or len(host) > 253:
        raise TimeSourceError("time source host is empty or too long")
    if not 1 <= port <= 65535:
        raise TimeSourceError("time source port must be between 1 and 65535")


def _canonical_ntp_source(host: str, port: int) -> str:
    canonical_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return canonical_host if port == NTP_PORT else f"{canonical_host}:{port}"


def parse_ntp_source(value: str) -> tuple[str, int, str]:
    """Validate and normalize an NTP host[/port] string.

    Returns ``(host, port, canonical)``. Bracketed IPv6 literals with a port
    and bare IPv6 literals are accepted. No DNS lookup happens here, so saving
    configuration cannot block on the network.
    """
    raw = _normalize_ntp_source_text(value)
    if raw.startswith("["):
        host, port = _split_bracketed_ntp_source(raw)
    else:
        host, port = _split_unbracketed_ntp_source(raw)
    _validate_ntp_host_port(host, port)
    return host, port, _canonical_ntp_source(host, port)


def validate_time_source(value: str) -> str:
    """Canonical configured source, or ``""`` when monitoring is disabled."""
    if not (value or "").strip():
        return ""
    return parse_ntp_source(value)[2]


def validate_threshold_seconds(value) -> float:
    try:
        threshold = float(value)
    except (TypeError, ValueError):
        raise TimeSourceError("drift threshold must be a number of seconds") from None
    if not math.isfinite(threshold) or not \
            MIN_THRESHOLD_SECONDS <= threshold <= MAX_THRESHOLD_SECONDS:
        raise TimeSourceError(
            "drift threshold must be between 0.1 and 86400 seconds")
    return threshold


def time_configuration() -> dict:
    source_raw = str(settings_mod.get("time_monitor_source", "") or "")
    try:
        source = validate_time_source(source_raw)
        source_error = ""
    except TimeSourceError as exc:
        source = source_raw.strip()
        source_error = str(exc)
    try:
        threshold = validate_threshold_seconds(
            settings_mod.get("time_drift_threshold_seconds",
                             DEFAULT_THRESHOLD_SECONDS))
    except TimeSourceError:
        threshold = DEFAULT_THRESHOLD_SECONDS
    return {"source": source, "source_error": source_error,
            "threshold_seconds": threshold,
            "configured": bool(source)}


def _ntp_exchange(host: str, port: int, timeout: float):
    request = bytearray(48)
    request[0] = 0x1B  # First byte selects a version-3 client request.
    last_error = None
    for family, socktype, protocol, _canon, address in socket.getaddrinfo(
            host, port, type=socket.SOCK_DGRAM):
        sock = socket.socket(family, socktype, protocol)
        try:
            sock.settimeout(timeout)
            started = time.monotonic()
            client_before = utcnow()
            sock.connect(address)
            sock.send(bytes(request))
            payload = sock.recv(512)
            client_after = utcnow()
            return payload, client_before, client_after, time.monotonic() - started
        except OSError as exc:
            last_error = exc
        finally:
            sock.close()
    raise TimeSourceError(f"NTP source unreachable: {last_error}")


def probe_ntp(source: str, timeout: float = PROBE_TIMEOUT_SECONDS) -> dict:
    """Measure source time minus the local server's UDP midpoint time."""
    host, port, _canonical = parse_ntp_source(source)
    payload, client_before, client_after, round_trip = _ntp_exchange(
        host, port, timeout)
    if len(payload) < 48:
        raise TimeSourceError("NTP response is too short")
    if payload[0] & 0x07 != 4:
        raise TimeSourceError("NTP response is not a server response")
    if payload[1] == 0:
        raise TimeSourceError("NTP source returned an invalid stratum")
    seconds, fraction = struct.unpack("!II", payload[40:48])
    if seconds == 0:
        raise TimeSourceError("NTP response does not contain a transmit timestamp")
    source_time = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
        seconds=seconds - NTP_UNIX_EPOCH_DELTA + fraction / 2**32)
    server_midpoint = client_before + (client_after - client_before) / 2
    return {
        "server_time_utc": server_midpoint,
        "source_time_utc": source_time,
        "drift_seconds": (source_time - server_midpoint).total_seconds(),
        "round_trip_seconds": round_trip,
    }


def latest_check(source: str | None = None) -> TimeDriftCheck | None:
    query = TimeDriftCheck.query
    if source is not None:
        query = query.filter_by(source=source)
    return query.order_by(
        TimeDriftCheck.checked_at.desc(), TimeDriftCheck.id.desc()).first()


def perform_clock_check(commit: bool = True) -> TimeDriftCheck | None:
    """Perform and persist one comparison; None means honestly unconfigured."""
    config = time_configuration()
    if not config["configured"]:
        return None
    previous = latest_check(config["source"])
    checked_at = utcnow()
    try:
        if config["source_error"]:
            raise TimeSourceError(config["source_error"])
        measurement = probe_ntp(config["source"])
    except Exception as exc:
        message = str(exc)[:500]
        row = TimeDriftCheck(
            checked_at=checked_at, source=config["source"], status="error",
            threshold_seconds=config["threshold_seconds"], error=message)
    else:
        drift = float(measurement["drift_seconds"])
        row = TimeDriftCheck(
            checked_at=checked_at, source=config["source"],
            status=("over_threshold"
                    if abs(drift) > config["threshold_seconds"] else "ok"),
            server_time_utc=measurement["server_time_utc"],
            source_time_utc=measurement["source_time_utc"],
            drift_seconds=drift,
            round_trip_seconds=float(measurement["round_trip_seconds"]),
            threshold_seconds=config["threshold_seconds"])
    db.session.add(row)
    if commit:
        db.session.commit()
    if row.status == "over_threshold" and \
            (previous is None or previous.status != "over_threshold"):
        # The alarm centre owns acknowledgement and re-raise; the periodic
        # evaluator refreshes persistent drift, while this transition hook makes
        # a newly measured breach visible without waiting for the worker sweep.
        try:
            from .alarms import raise_condition
            raise_condition(
                "clock_drift_over_threshold",
                f"clock drift {row.drift_seconds:+.3f} seconds exceeds "
                f"threshold {row.threshold_seconds:.3f} seconds using "
                f"time source {row.source}")
        except Exception:
            db.session.rollback()
            # A mid-upgrade alarm-table gap must not break clock measurements;
            # the durable over-threshold row remains and the next evaluator
            # pass raises the alarm once the schema is current.
    return row


def check_json(row: TimeDriftCheck | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "checked_at": _aware(row.checked_at).isoformat(),
        "source": row.source,
        "status": row.status,
        "server_time_utc": (_aware(row.server_time_utc).isoformat()
                            if row.server_time_utc else None),
        "source_time_utc": (_aware(row.source_time_utc).isoformat()
                            if row.source_time_utc else None),
        "drift_seconds": row.drift_seconds,
        "round_trip_seconds": row.round_trip_seconds,
        "threshold_seconds": row.threshold_seconds,
        "error": row.error,
    }


def time_status() -> dict:
    config = time_configuration()
    row = latest_check(config["source"]) if config["configured"] else None
    if not config["configured"]:
        state = "time not monitored"
    elif config["source_error"]:
        state = "configuration_error"
    elif row is None:
        state = "not_checked"
    else:
        state = row.status
    return {
        "configured": config["configured"],
        "state": state,
        "display_state": state,
        "source": config["source"],
        "source_error": config["source_error"],
        "threshold_seconds": config["threshold_seconds"],
        "monitor_interval_seconds": MONITOR_INTERVAL_SECONDS,
        "latest_check": check_json(row),
    }


def process_due_time_monitor() -> int:
    """Worker-tick periodic comparison; durable state makes retries natural."""
    config = time_configuration()
    if not config["configured"]:
        return 0
    row = latest_check(config["source"])
    if row is not None:
        checked_at = _aware(row.checked_at)
        if checked_at is not None and \
                (utcnow() - checked_at).total_seconds() < MONITOR_INTERVAL_SECONDS:
            return 0
    perform_clock_check(commit=True)
    return 1


def save_time_configuration(*, actor_key: str, actor_user=None, source: str,
                            threshold_seconds, reason: str) -> dict:
    """Validate and stage source/threshold plus their mandatory audit row.

    The caller owns the commit so the settings mutation and audit record share
    exactly one transaction, matching the Delta-3 configuration-change rule.
    """
    from .audit_foundation import require_valid_reason, write_audit_record

    canonical_source = validate_time_source(source)
    threshold = validate_threshold_seconds(threshold_seconds)
    valid_reason = require_valid_reason(
        audit_events.AUDIT_EVENT_SETTINGS_CHANGED, reason)
    old = time_configuration()
    settings_mod.set("time_monitor_source", canonical_source)
    settings_mod.set("time_drift_threshold_seconds", threshold)
    write_audit_record(
        actor_key, "settings.time", "clock-drift monitoring configured",
        actor_user=actor_user,
        event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED,
        object_type="time_configuration", object_id="clock-drift",
        reason=valid_reason, enforce_reason=True,
        changes={
            "time_source": {"old": old["source"], "new": canonical_source},
            "drift_threshold_seconds": {
                "old": old["threshold_seconds"], "new": threshold},
        })
    return {"source": canonical_source, "threshold_seconds": threshold}
