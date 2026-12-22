"""Optional structured event output — vendor-neutral NDJSON sink.

One structured representation (logschema) feeds every sink:

    structured events ── local DB + admin pages (authoritative)
                      ── CSV export
                      └─ optional NDJSON file / stdout
                            → customer-managed collector → log server

Design rules (docs/external-logging.md):

- Disabled until configured — ``logs_json_enabled`` / ``logs_stdout_enabled``
  (settings, or TO_LOGS_JSON_ENABLED / TO_LOGS_STDOUT env for installers).
- Local DB storage remains authoritative; a sink failure NEVER raises back
  into emit() and never weakens audit persistence. Delivery failures are
  persisted in the bounded store-and-forward buffer and retried; the
  authoritative database history is never dropped. Failures go to the stdlib
  logger — never back through emit(),
  which is what prevents recursive logging-failure loops.
- Multi-process safe: events are written with a single O_APPEND write;
  rotated names carry timestamp+pid so two portal workers cannot clobber
  each other's rotation. A contended rotation may produce an extra file —
  bounded by max_files + purge-on-rotate. Retried delivery can duplicate an
  event at a sink after a partial outage; stable ``event_id``/``sequence_no``
  fields are the collector's deduplication and gap-detection keys.
- Bounded active files: file size cap, rotated-file count cap, retention
  deletes the oldest. The durable retry buffer is explicitly capped so a
  prolonged sink outage cannot exhaust database storage; when full, newest
  external-copy events are dropped and counted while the authoritative
  local database history remains intact.
"""

import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

_std = logging.getLogger("testorchestrator.log_output")

_STATE = {"written": 0, "dropped": 0, "rotated": 0, "forwarded": 0,
          "overflow_dropped": 0, "last_error": "", "last_write_at": None}
_rotate_seq = 0
_lock = threading.Lock()
_cfg_cache = {"at": 0.0, "cfg": None}
_CFG_TTL_S = 5.0

_ACTIVE = "events.jsonl"
_FLUSH_BATCH = 200


class SinkDeliveryError(RuntimeError):
    pass


def _truthy(v) -> bool:
    return v in (True, "1", "true", "yes", "on")


def _utcnow():
    return datetime.now(timezone.utc)


def _config() -> dict:
    """Sink configuration — settings DB with env override for installers;
    cached briefly so emit hot paths don't query per event."""
    now = time.monotonic()
    if _cfg_cache["cfg"] is not None and \
            now - _cfg_cache["at"] < _CFG_TTL_S:
        return _cfg_cache["cfg"]
    from . import settings as settings_mod
    from .config import INSTANCE_DIR

    def _get(key, default):
        try:
            return settings_mod.get(key, default)
        except Exception:
            return default

    cfg = {
        "json_enabled": _truthy(os.environ.get("TO_LOGS_JSON_ENABLED",
                                _get("logs_json_enabled", False))),
        "stdout_enabled": _truthy(os.environ.get("TO_LOGS_STDOUT_ENABLED",
                                  _get("logs_stdout_enabled", False))),
        "dir": Path(os.environ.get("TO_LOGS_JSON_DIR")
                    or _get("logs_json_dir", "")
                    or (INSTANCE_DIR / "logs")),
        "max_bytes": int(_get("logs_json_max_bytes", 10 * 1024 * 1024)),
        "max_files": int(_get("logs_json_max_files", 5)),
        "buffer_max_events": max(
            1, int(_get("logs_json_buffer_max_events", 10000))),
    }
    _cfg_cache.update(at=now, cfg=cfg)
    return cfg


def reset_config_cache() -> None:
    """Tests: force the next publish() to re-read settings."""
    _cfg_cache.update(at=0.0, cfg=None)


def _persistent_state(create=True):
    try:
        from sqlalchemy.exc import IntegrityError
        from .extensions import db
        from .logs import OperationalLogOutputState
        row = db.session.get(OperationalLogOutputState, 1)
        if row is None and create:
            try:
                row = OperationalLogOutputState(id=1)
                db.session.add(row)
                db.session.flush()
            except IntegrityError:
                # Another portal worker created the singleton first. The row
                # itself is the serialization point; re-read rather than
                # turning a successful sink write into a logging failure.
                db.session.rollback()
                row = db.session.get(OperationalLogOutputState, 1)
        return row
    except Exception:
        return None


def _record_persistent_success(sinks) -> None:
    try:
        from .extensions import db
        row = _persistent_state(create=True)
        if row is None:
            return
        row.last_success_at = _utcnow()
        row.last_success_sink = "+".join(sinks)[:32]
        row.last_error = ""
        row.updated_at = _utcnow()
        db.session.commit()
    except Exception:
        try:
            from .extensions import db
            db.session.rollback()
        except Exception:
            pass


def _record_persistent_error(error: str) -> None:
    try:
        from .extensions import db
        row = _persistent_state(create=True)
        if row is None:
            return
        row.last_error = error[:1000]
        row.updated_at = _utcnow()
        db.session.commit()
    except Exception:
        try:
            from .extensions import db
            db.session.rollback()
        except Exception:
            pass


def status() -> dict:
    """Output health — process counters plus durable retry-buffer state."""
    result = dict(_STATE)
    result.update({
        "buffered": 0, "buffered_total": 0, "buffer_limit": None,
        "last_success_at": None,
        "last_success_sink": "", "persistent_last_error": "",
        "store_forward": "unavailable",
    })
    try:
        from .extensions import db
        from .logs import (OperationalLogOutputBuffer,
                           OperationalLogOutputState)
        result["buffered"] = OperationalLogOutputBuffer.query.count()
        result["buffered_total"] = result["buffered"]
        row = db.session.get(OperationalLogOutputState, 1)
        if row is not None:
            result["last_success_at"] = row.last_success_at
            result["last_success_sink"] = row.last_success_sink or ""
            result["persistent_last_error"] = row.last_error or ""
        result["buffer_limit"] = _config()["buffer_max_events"]
        result["store_forward"] = "ok" if result["buffered"] == 0 else "retrying"
    except Exception as exc:
        result["persistent_last_error"] = str(exc)[:256]
    return result


def _rotate(path: Path, cfg: dict) -> None:
    """Rename the active file aside when it reached the size cap, then
    delete the oldest rotated files beyond max_files. The suffix is
    timestamp-to-nanoseconds + pid + a per-process sequence — two
    rotations inside one second (burst writes) must NEVER collide and
    clobber a file full of events."""
    import time as _t
    global _rotate_seq
    _rotate_seq += 1
    rotated = path.with_name(
        f"{path.stem}-{_t.strftime('%Y%m%dT%H%M%S')}-{_t.time_ns() % 10**12}"
        f"-{os.getpid()}-{_rotate_seq}.jsonl")
    try:
        if rotated.exists():
            return  # defensive: never overwrite a rotated file
        path.rename(rotated)
        _STATE["rotated"] += 1
    except OSError:
        return  # another process may have rotated first — keep appending
    files = sorted(path.parent.glob(f"{path.stem}-*.jsonl"),
                   key=lambda p: p.name)
    for stale in files[:-cfg["max_files"]]:
        try:
            stale.unlink()
        except OSError:
            pass


def _write_file(line: str, cfg: dict) -> None:
    path = cfg["dir"] / _ACTIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and path.stat().st_size >= cfg["max_bytes"]:
            _rotate(path, cfg)
    except OSError:
        pass
    # O_APPEND + a single write() call keeps each line atomic across the
    # portal's multiple processes; a partial write is completed in-loop.
    data = line.encode("utf-8", "replace")
    if not data.endswith(b"\n"):
        data += b"\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)


def _deliver_line(line: str, cfg: dict) -> list[str]:
    errors = []
    sinks = []
    if cfg["json_enabled"]:
        try:
            _write_file(line, cfg)
            sinks.append("json")
        except Exception as exc:
            errors.append(f"json: {exc}")
    if cfg["stdout_enabled"]:
        try:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
            sinks.append("stdout")
        except Exception as exc:
            errors.append(f"stdout: {exc}")
    if errors:
        raise SinkDeliveryError("; ".join(errors))
    return sinks


def _buffer_line(line: str, event_id: str, max_events: int) -> str:
    """Persist one undelivered event for retry within the configured cap."""
    try:
        from .extensions import db
        from .logs import OperationalLogOutputBuffer
        existing = OperationalLogOutputBuffer.query.filter_by(
            event_id=event_id).first()
        if existing is None:
            if OperationalLogOutputBuffer.query.count() >= max_events:
                return "overflow"
            db.session.add(OperationalLogOutputBuffer(
                event_id=event_id[:96], payload_json=line,
                next_retry_at=_utcnow()))
            db.session.commit()
        return "buffered"
    except Exception as exc:
        try:
            from .extensions import db
            db.session.rollback()
        except Exception:
            pass
        _std.warning("structured log output buffering failed: %s", exc)
        return "unavailable"


def publish(ev: dict) -> None:
    """Send one schema event to the configured sinks. Fail-open at the API
    boundary: errors are buffered/counted and stdlib-logged, never raised
    into the caller — the DB row already committed is authoritative."""
    from .logschema import to_json_line
    try:
        cfg = _config()
    except Exception as exc:  # settings table mid-migration etc.
        with _lock:
            _STATE["dropped"] += 1
            _STATE["last_error"] = f"config: {exc}"
        return
    if not cfg["json_enabled"] and not cfg["stdout_enabled"]:
        return
    try:
        line = to_json_line(ev)
    except Exception as exc:
        with _lock:
            _STATE["dropped"] += 1
            _STATE["last_error"] = f"serialize: {exc}"[:256]
        return
    with _lock:
        try:
            sinks = _deliver_line(line, cfg)
            _STATE["written"] += 1
            _STATE["last_write_at"] = ev.get("timestamp_utc")
            _STATE["last_error"] = ""
        except Exception as exc:
            error = str(exc)[:256]
            _STATE["last_error"] = error
            buffered = _buffer_line(line, str(ev.get("event_id") or ""),
                                    cfg["buffer_max_events"])
            if buffered == "overflow":
                _STATE["dropped"] += 1
                _STATE["overflow_dropped"] += 1
                error = (error + "; retry buffer full — external event copy "
                         "dropped")[:256]
            elif buffered == "unavailable":
                _STATE["dropped"] += 1
            _std.warning("structured log output failed: %s", exc)
            _record_persistent_error(error)
            return
    _record_persistent_success(sinks)


def _retry_at(attempts: int):
    seconds = min(300, 5 * (2 ** min(max(attempts, 0), 6)))
    return _utcnow() + timedelta(seconds=seconds)


def flush_buffer(limit: int = _FLUSH_BATCH) -> dict:
    """Retry due buffered events once. Successful rows are removed only
    after delivery; failed rows stay buffered with exponential backoff."""
    from .dbcompat import datetime_bound
    from .extensions import db
    from .logs import OperationalLogOutputBuffer
    summary = {"attempted": 0, "forwarded": 0, "failed": 0, "disabled": 0}
    try:
        cfg = _config()
    except Exception as exc:
        summary["error"] = str(exc)
        return summary
    if not cfg["json_enabled"] and not cfg["stdout_enabled"]:
        count = OperationalLogOutputBuffer.query.count()
        summary["disabled"] = count
        return summary
    now = _utcnow()
    rows = (OperationalLogOutputBuffer.query
            .filter(OperationalLogOutputBuffer.next_retry_at <= datetime_bound(now))
            .order_by(OperationalLogOutputBuffer.id.asc())
            .limit(limit).all())
    for row in rows:
        summary["attempted"] += 1
        try:
            event = json.loads(row.payload_json)
            sinks = _deliver_line(row.payload_json, cfg)
            db.session.delete(row)
            summary["forwarded"] += 1
            with _lock:
                _STATE["forwarded"] += 1
                _STATE["written"] += 1
                _STATE["last_write_at"] = event.get("timestamp_utc")
                _STATE["last_error"] = ""
            row.last_error = ""
            _record_persistent_success(sinks)
        except Exception as exc:
            row.attempts = int(row.attempts or 0) + 1
            row.last_attempt_at = now
            row.next_retry_at = _retry_at(row.attempts)
            row.last_error = str(exc)[:1000]
            summary["failed"] += 1
            with _lock:
                _STATE["last_error"] = str(exc)[:256]
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        summary["error"] = str(exc)
        return summary
    if summary["failed"]:
        row = OperationalLogOutputBuffer.query.order_by(
            OperationalLogOutputBuffer.last_attempt_at.desc()).first()
        _record_persistent_error((row.last_error if row is not None else
                                  "buffered event delivery failed")[:1000])
    return summary


def reset_stats() -> None:
    """Tests: reset health counters."""
    with _lock:
        _STATE.update(written=0, dropped=0, rotated=0, forwarded=0,
                      overflow_dropped=0, last_error="", last_write_at=None)
