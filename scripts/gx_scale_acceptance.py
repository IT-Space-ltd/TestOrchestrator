#!/usr/bin/env python3
"""Generate and measure the Delta-3 audit scale-acceptance evidence.

The script is intentionally sequential and self-contained. Fixture rows are
bulk-loaded only before measurement; every measured write/search/verification
uses the production application path against the migrated production schema.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

if not os.environ.get("TO_INSTANCE_DIR"):
    os.environ["TO_INSTANCE_DIR"] = tempfile.mkdtemp(prefix="gx-scale-instance-")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from testorchestrator import create_app  # noqa: E402
from testorchestrator.audit_integrity import (  # noqa: E402
    AUDIT_MIGRATION_MAINTENANCE_WINDOW_MINUTES, canonical_json,
    compute_record_hash, running_verification, start_integrity_verification)
from testorchestrator.config import Config  # noqa: E402
from testorchestrator.extensions import db  # noqa: E402

EVIDENCE_SCHEMA_VERSION = 1
DEFAULT_CHAIN_ROWS = 1_000_000
DEFAULT_SEARCH_ROWS = 5_000_000
DEFAULT_MIGRATION_ROWS = 5_000_000
DEFAULT_WRITE_SAMPLES = 200
DEFAULT_SEARCH_SAMPLES = 30
WRITE_P95_THRESHOLD_MS = 50.0
VERIFY_THRESHOLD_SECONDS = 600.0
SEARCH_P95_THRESHOLD_SECONDS = 5.0
MAINTENANCE_WINDOW_SECONDS = AUDIT_MIGRATION_MAINTENANCE_WINDOW_MINUTES * 60
MIGRATIONS_DIR = REPO_ROOT / "migrations"

CHAIN_COLUMNS = (
    "id", "occurred_at", "username", "event", "detail", "detail_full",
    "sequence_no", "actor_user_id", "actor_key", "event_code", "object_type",
    "object_id", "project_id", "outcome", "source", "request_id", "session_id",
    "token_id", "reason", "changes_json", "content_reference", "content_hash",
    "is_legacy", "previous_hash", "record_hash")
CHAIN_INSERT_SQL = (
    "INSERT INTO audit_events (" + ", ".join(CHAIN_COLUMNS) + ") VALUES (" +
    ", ".join("?" for _ in CHAIN_COLUMNS) + ")")
IDENTITY_INSERT_SQL = (
    "INSERT INTO audit_actor_identities (audit_event_id, user_id, actor_key, "
    "username, display_name, pseudonymised) VALUES (?, ?, ?, ?, ?, ?)")
LEGACY_INSERT_SQL = (
    "INSERT INTO audit_events (id, occurred_at, username, event, detail) "
    "VALUES (?, ?, ?, ?, ?)")

EVENT_PROFILE = (
    (42, "tm.object_changed", "test_case"),
    (24, "result.recorded", "execution_result"),
    (14, "tm.object_created", "requirement"),
    (7, "tm.object_status_changed", "test_plan"),
    (5, "tm.object_deleted", "test_case"),
    (4, "settings.changed", "setting"),
    (4, "audit.trail_read", "audit_trail"),
)
SOURCES = ("ui", "ui", "ui", "api", "api", "import", "worker", "system")
OUTCOMES = ("success", "success", "success", "success", "success",
            "success", "success", "denied", "failed", "success")
CHANGE_PAYLOADS = (
    "{}",
    canonical_json({"fields": [{
        "field": "status",
        "old": {"hash": hashlib.sha256(b"draft").hexdigest(), "inline": True,
                "value": "draft"},
        "new": {"hash": hashlib.sha256(b"ready").hexdigest(), "inline": True,
                "value": "ready"},
    }]}),
    canonical_json({"fields": [{
        "field": "result",
        "old": {"hash": hashlib.sha256(b"passed").hexdigest(), "inline": True,
                "value": "passed"},
        "new": {"hash": hashlib.sha256(b"failed").hexdigest(), "inline": True,
                "value": "failed"},
    }]}),
)


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1,
                      int((len(ordered) * fraction) + 0.999999) - 1))
    return ordered[rank]


def evidence_findings(evidence: dict) -> list[str]:
    findings = []
    thresholds = evidence.get("thresholds", {})
    performance = evidence.get("performance", {})
    write = performance.get("audit_write", {})
    verification = performance.get("verification", {})
    search = performance.get("audit_search", {})
    migration = evidence.get("migration_rehearsal", {})
    if write.get("row_count", 0) < DEFAULT_CHAIN_ROWS:
        findings.append("audit-write evidence uses fewer than 1,000,000 rows")
    if write.get("p95_ms", float("inf")) > thresholds.get(
            "audit_write_p95_ms", WRITE_P95_THRESHOLD_MS):
        findings.append("audit-write p95 exceeds the threshold")
    if verification.get("checked_count", 0) < DEFAULT_CHAIN_ROWS:
        findings.append("verification checked fewer than 1,000,000 rows")
    if verification.get("status") != "verified":
        findings.append("verification did not pass")
    if verification.get("duration_seconds", float("inf")) > thresholds.get(
            "verification_seconds", VERIFY_THRESHOLD_SECONDS):
        findings.append("verification exceeded ten minutes")
    if verification.get("concurrent_write_p95_ms", float("inf")) > thresholds.get(
            "audit_write_p95_ms", WRITE_P95_THRESHOLD_MS):
        findings.append("writes during verification exceeded the p95 threshold")
    if search.get("row_count", 0) < DEFAULT_SEARCH_ROWS:
        findings.append("audit-search evidence uses fewer than 5,000,000 rows")
    if search.get("slowest_seconds", float("inf")) > thresholds.get(
            "audit_search_seconds", SEARCH_P95_THRESHOLD_SECONDS):
        findings.append("an indexed audit search exceeded five seconds")
    if migration.get("row_count", 0) < DEFAULT_MIGRATION_ROWS:
        findings.append("migration rehearsal used fewer than 5,000,000 rows")
    if not migration.get("legacy_rows_marked"):
        findings.append("migration rehearsal did not mark every legacy row")
    if migration.get("verification_status") != "verified":
        findings.append("post-migration verification did not pass")
    if migration.get("duration_seconds", float("inf")) > thresholds.get(
            "migration_maintenance_window_seconds", MAINTENANCE_WINDOW_SECONDS):
        findings.append("migration exceeded the documented maintenance window")
    return findings


def _sqlite_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


def _parse_sqlite_instant(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path), timeout=60)
    connection.execute("PRAGMA busy_timeout=60000")
    return connection


def _fixture_pragmas(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("PRAGMA temp_store=MEMORY")
    connection.execute("PRAGMA cache_size=-200000")


def _finish_fixture_load(connection: sqlite3.Connection) -> None:
    connection.commit()
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()


def _dispose_app(app) -> None:
    with app.app_context():
        db.session.remove()
        engines = list(db.engines.values())
    for engine in engines:
        engine.dispose()


def create_scale_app(db_path: Path):
    class ScaleConfig(Config):
        TESTING = True
        SECRET_KEY = "gx-scale-acceptance-secret"
        WTF_CSRF_ENABLED = False
        SESSION_COOKIE_SECURE = False
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"

    return create_app(ScaleConfig)


def migrate_database(app, revision: str) -> None:
    from flask_migrate import upgrade
    with app.app_context():
        upgrade(directory=str(MIGRATIONS_DIR), revision=revision)
        db.session.remove()


def add_scale_users(app, count: int = 64) -> list[int]:
    from testorchestrator.models import Role, User
    with app.app_context():
        existing = User.query.count()
        if existing:
            return [row.id for row in User.query.order_by(User.id).all()]
        for index in range(count):
            role = Role.ADMIN if index == 0 else (
                Role.TEST_MANAGER if index % 5 == 0 else Role.TESTER)
            db.session.add(User(
                username=f"benchuser{index:02d}",
                display_name=f"Benchmark User {index:02d}",
                password_hash="scale-fixture-no-login",
                role=role, is_active=True, must_change_password=False,
                tm_access=True, to_access=True))
        db.session.commit()
        return [row.id for row in User.query.order_by(User.id).all()]


def _event_profile(sequence: int) -> tuple[str, str]:
    bucket = sequence % 100
    cumulative = 0
    for weight, event_code, object_type in EVENT_PROFILE:
        cumulative += weight
        if bucket < cumulative:
            return event_code, object_type
    return EVENT_PROFILE[0][1], EVENT_PROFILE[0][2]


def _chain_values(sequence: int, row_id: int, previous_hash: str,
                  occurred_at: datetime, user_ids: list[int]) -> tuple:
    event_code, object_type = _event_profile(sequence)
    project = f"PRJ-{sequence % 40:03d}"
    user_id = user_ids[sequence % len(user_ids)]
    actor = f"benchuser{sequence % len(user_ids):02d}"
    source = SOURCES[sequence % len(SOURCES)]
    outcome = OUTCOMES[sequence % len(OUTCOMES)]
    object_id = f"{object_type}-{sequence % 100000:06d}"
    request_id = f"scale-request-{sequence // 20:08d}"
    session_id = f"scale-session-{sequence % 5000:05d}" if source == "ui" else ""
    token_id = f"scale-token-{sequence % 80:03d}" if source == "api" else ""
    detail = (f"{event_code} for {object_id} in {project}; scale row "
              f"{sequence} exercised governed audit history")
    detail_full = (detail + "; before/after business content, correlation "
                   "metadata and actor attribution were captured without secrets")
    reason = ("scale mandatory operational reason" if event_code in {
        "tm.object_status_changed", "tm.object_deleted", "settings.changed"}
        else "")
    changes_json = CHANGE_PAYLOADS[sequence % len(CHANGE_PAYLOADS)]
    content_reference = ""
    content_hash = ""
    namespace = SimpleNamespace(
        sequence_no=sequence, occurred_at=occurred_at, actor_user_id=user_id,
        actor_key=actor, event_code=event_code, object_type=object_type,
        object_id=object_id, project_id=project, outcome=outcome,
        source=source, request_id=request_id, session_id=session_id,
        token_id=token_id, reason=reason, changes_json=changes_json,
        content_reference=content_reference, content_hash=content_hash,
        detail_full=detail_full, detail=detail[:256], is_legacy=False,
        previous_hash=previous_hash)
    record_hash = compute_record_hash(namespace, previous_hash)
    return (
        row_id, _sqlite_instant(occurred_at), actor, event_code, detail[:256],
        detail_full, sequence, user_id, actor, event_code, object_type,
        object_id, project, outcome, source, request_id, session_id, token_id,
        reason, changes_json, content_reference, content_hash, 0,
        previous_hash, record_hash)


def _insert_identity_batch(connection, rows: list[tuple], user_ids: list[int]) -> None:
    identities = []
    for row in rows:
        row_id = row[0]
        user_id = row[7]
        actor = row[8]
        identities.append((row_id, user_id, actor, actor,
                           f"Benchmark User {int(actor[-2:])}", 0))
    connection.executemany(IDENTITY_INSERT_SQL, identities)


def create_chain_fixture(app, db_path: Path, total_rows: int,
                         user_ids: list[int], batch_size: int = 5000) -> dict:
    started = time.perf_counter()
    connection = _connect(db_path)
    _fixture_pragmas(connection)
    connection.execute("BEGIN")
    base_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    start = connection.execute(
        "SELECT id, record_hash FROM audit_events "
        "WHERE event_code='audit.chain_started' AND sequence_no=0").fetchone()
    if start is None or int(start[0]) != 1:
        raise RuntimeError("migrated chain-start row missing or unexpected")
    previous_hash = start[1]
    inserted = 1
    while inserted < total_rows:
        batch = []
        identities_end = min(total_rows, inserted + batch_size)
        for sequence in range(inserted, identities_end):
            occurred = base_time + timedelta(milliseconds=250 * sequence)
            batch.append(_chain_values(
                sequence, sequence + 1, previous_hash, occurred, user_ids))
            previous_hash = batch[-1][-1]
        connection.executemany(CHAIN_INSERT_SQL, batch)
        _insert_identity_batch(connection, batch, user_ids)
        inserted = identities_end
        if inserted % 250000 < batch_size or inserted == total_rows:
            connection.commit()
            connection.execute("BEGIN")
            print(f"chain fixture: {inserted}/{total_rows} rows", flush=True)
    connection.execute(
        "UPDATE audit_sequence_state SET next_sequence = ? WHERE id = 1",
        (total_rows,))
    _finish_fixture_load(connection)
    return {"rows": total_rows,
            "generation_seconds": time.perf_counter() - started,
            "tip_hash": previous_hash}


def append_chain_fixture(db_path: Path, target_total: int, user_ids: list[int],
                         batch_size: int = 5000) -> dict:
    started = time.perf_counter()
    connection = _connect(db_path)
    _fixture_pragmas(connection)
    row = connection.execute(
        "SELECT COUNT(*), MAX(sequence_no), MAX(id) FROM audit_events").fetchone()
    count, max_sequence, max_id = int(row[0]), int(row[1]), int(row[2])
    previous_hash = connection.execute(
        "SELECT record_hash FROM audit_events WHERE sequence_no = ?",
        (max_sequence,)).fetchone()[0]
    occurred_text = connection.execute(
        "SELECT occurred_at FROM audit_events WHERE sequence_no = ?",
        (max_sequence,)).fetchone()[0]
    occurred = _parse_sqlite_instant(occurred_text)
    initial_count = count
    connection.execute("BEGIN")
    while count < target_total:
        batch = []
        end = min(target_total, count + batch_size)
        for _ in range(count, end):
            max_sequence += 1
            max_id += 1
            occurred += timedelta(milliseconds=250)
            batch.append(_chain_values(
                max_sequence, max_id, previous_hash, occurred, user_ids))
            previous_hash = batch[-1][-1]
        connection.executemany(CHAIN_INSERT_SQL, batch)
        _insert_identity_batch(connection, batch, user_ids)
        count = end
        if count % 250000 < batch_size or count == target_total:
            connection.commit()
            connection.execute("BEGIN")
            print(f"search fixture: {count}/{target_total} rows", flush=True)
    connection.execute(
        "UPDATE audit_sequence_state SET next_sequence = ? WHERE id = 1",
        (max_sequence + 1,))
    _finish_fixture_load(connection)
    return {"rows": target_total, "appended_rows": target_total - initial_count,
            "generation_seconds": time.perf_counter() - started,
            "tip_hash": previous_hash}


def measure_audit_writes(app, samples: int, warmup: int = 10) -> dict:
    from testorchestrator.audit_foundation import write_audit_record
    latencies = []
    warmup_values = []
    with app.app_context():
        total = samples + warmup
        for index in range(total):
            started = time.perf_counter()
            write_audit_record(
                "benchuser00", "system.operation",
                f"scale write sample {index}",
                event_code="system.operation", object_type="scale_probe",
                object_id=f"write-{index}", outcome="success", source="system")
            db.session.commit()
            elapsed_ms = (time.perf_counter() - started) * 1000
            if index < warmup:
                warmup_values.append(elapsed_ms)
            else:
                latencies.append(elapsed_ms)
        row_count = db.session.execute(
            db.text("SELECT COUNT(*) FROM audit_events")).scalar_one()
        db.session.remove()
    return {"samples": len(latencies), "row_count": int(row_count),
            "mean_ms": statistics.fmean(latencies),
            "p50_ms": percentile(latencies, 0.50),
            "p95_ms": percentile(latencies, 0.95),
            "max_ms": max(latencies),
            "warmup_mean_ms": statistics.fmean(warmup_values)}


def measure_concurrent_verification(app, samples: int) -> dict:
    from testorchestrator.audit_foundation import write_audit_record
    with app.app_context():
        initial_count = db.session.execute(
            db.text("SELECT COUNT(*) FROM audit_events")).scalar_one()
    started = time.perf_counter()
    run_id, started_new = start_integrity_verification(
        app, trigger_source="manual", actor_key="scale-acceptance")
    if not started_new:
        raise RuntimeError("a verification was already running")
    latencies = []
    with app.app_context():
        for index in range(samples):
            one_started = time.perf_counter()
            write_audit_record(
                "benchuser01", "system.operation",
                f"scale concurrent write sample {index}",
                event_code="system.operation", object_type="scale_probe",
                object_id=f"concurrent-write-{index}", outcome="success",
                source="system")
            db.session.commit()
            latencies.append((time.perf_counter() - one_started) * 1000)
        db.session.remove()
    samples_finished = time.perf_counter()
    while True:
        state = running_verification(run_id)
        if state and state.get("status") != "running":
            break
        time.sleep(0.25)
    finished = time.perf_counter()
    with app.app_context():
        from testorchestrator.models import AuditIntegrityRun
        row = db.session.get(AuditIntegrityRun, run_id)
        if row is None:
            raise RuntimeError("verification report row missing")
        status = row.status
        checked_count = int(row.checked_count)
        failure = row.failure_message
        db.session.remove()
    return {"run_id": run_id, "status": status, "checked_count": checked_count,
            "failure_message": failure,
            "duration_seconds": finished - started,
            "write_overlap_seconds": samples_finished - started,
            "concurrent_write_samples": len(latencies),
            "concurrent_write_mean_ms": statistics.fmean(latencies),
            "concurrent_write_p95_ms": percentile(latencies, 0.95),
            "concurrent_write_max_ms": max(latencies),
            "initial_chain_rows": int(initial_count)}


def create_api_token(app) -> str:
    from testorchestrator.models import User
    from testorchestrator.tm.api_models import TMAPIToken
    from testorchestrator.tm.models import utcnow
    with app.app_context():
        from testorchestrator.tm.api_token_routes import API_RATE_LIMIT_PER_MINUTE_SETTING
        from testorchestrator.tm.models import tm_set_setting
        tm_set_setting(API_RATE_LIMIT_PER_MINUTE_SETTING, "100000")
        user = User.query.filter_by(username="benchuser00").one()
        secret = TMAPIToken.new_secret()
        db.session.add(TMAPIToken(
            user_id=user.id, name="scale-acceptance",
            token_hash=TMAPIToken.digest(secret), read_only=True,
            expires_at=utcnow() + timedelta(days=1)))
        db.session.commit()
        db.session.remove()
        return secret


def measure_audit_search(app, samples_per_shape: int) -> dict:
    with app.app_context():
        from testorchestrator import modules
        modules.invalidate_cache()
        modules.set_enabled(
            modules.MODULE_TM, True, "scale-acceptance",
            reason="enable module for scale evidence")
        db.session.remove()
    client = app.test_client()
    secret = create_api_token(app)
    headers = {"Authorization": f"Bearer {secret}"}
    shapes = {
        "date_newest": "sort=date&direction=desc",
        "event_code_date": ("event_code=tm.object_changed&sort=event&direction=asc"
                            "&from=2025-01-01&to=2026-12-31"),
        "actor_date": "actor=benchuser07&sort=date&direction=desc",
        "object_exact": ("object_type=test_case&object_id=test_case-000042"
                         "&sort=date&direction=desc"),
        "project_outcome_source": ("project_id=PRJ-009&outcome=success&source=api"
                                   "&sort=project&direction=asc"),
        "request_exact": "request_id=scale-request-00001000&sort=date&direction=desc",
    }
    measurements = {}
    all_latencies = []
    with app.app_context():
        row_count = db.session.execute(
            db.text("SELECT COUNT(*) FROM audit_events")).scalar_one()
    for name, query in shapes.items():
        values = []
        for _ in range(samples_per_shape):
            started = time.perf_counter()
            response = client.get(f"/tm/api/v1/audit/events?per_page=50&{query}",
                                  headers=headers)
            elapsed = time.perf_counter() - started
            if response.status_code != 200:
                raise RuntimeError(
                    f"audit search {name} returned {response.status_code}: "
                    f"{response.get_data(as_text=True)[:300]}")
            values.append(elapsed)
            all_latencies.append(elapsed)
        measurements[name] = {
            "samples": len(values), "mean_seconds": statistics.fmean(values),
            "p95_seconds": percentile(values, 0.95), "max_seconds": max(values)}
    return {"row_count": int(row_count), "samples_per_shape": samples_per_shape,
            "shapes": measurements,
            "mean_seconds": statistics.fmean(all_latencies),
            "p95_seconds": percentile(all_latencies, 0.95),
            "slowest_seconds": max(all_latencies)}


def create_legacy_fixture(db_path: Path, rows: int, batch_size: int = 10000) -> dict:
    started = time.perf_counter()
    connection = _connect(db_path)
    _fixture_pragmas(connection)
    connection.execute("BEGIN")
    base_time = datetime(2024, 1, 1, tzinfo=timezone.utc)
    inserted = 0
    while inserted < rows:
        batch = []
        end = min(rows, inserted + batch_size)
        for row_id in range(inserted + 1, end + 1):
            occurred = _sqlite_instant(base_time + timedelta(milliseconds=300 * row_id))
            event = ("case.update" if row_id % 3 else
                     "execution.result" if row_id % 5 else "settings.update")
            detail = (f"legacy audit row {row_id}: operator activity retained "
                      "from the pre-chain database generation")
            batch.append((row_id, occurred, f"legacyuser{row_id % 200:03d}",
                          event, detail[:256]))
        connection.executemany(LEGACY_INSERT_SQL, batch)
        inserted = end
        if inserted % 250000 < batch_size or inserted == rows:
            connection.commit()
            connection.execute("BEGIN")
            print(f"legacy fixture: {inserted}/{rows} rows", flush=True)
    _finish_fixture_load(connection)
    return {"rows": rows, "generation_seconds": time.perf_counter() - started}


def migration_rehearsal(app, db_path: Path, rows: int) -> dict:
    migrate_database(app, "c77b92fbb6f1")
    _dispose_app(app)
    fixture = create_legacy_fixture(db_path, rows)
    timings = {}
    migration_started = time.perf_counter()
    for label, revision in (
            ("audit_foundation_seconds", "a81f3c5d7e92"),
            ("integrity_chain_seconds", "b92d4e6f8a10"),
            ("remaining_head_seconds", "head")):
        started = time.perf_counter()
        print(f"migration rehearsal: upgrading to {revision}", flush=True)
        migrate_database(app, revision)
        timings[label] = time.perf_counter() - started
    duration = time.perf_counter() - migration_started
    connection = _connect(db_path)
    row_count = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
    legacy_count = connection.execute(
        "SELECT COUNT(*) FROM audit_events WHERE is_legacy").fetchone()[0]
    blank_hash_count = connection.execute(
        "SELECT COUNT(*) FROM audit_events WHERE is_legacy AND record_hash != ''").fetchone()[0]
    start_count = connection.execute(
        "SELECT COUNT(*) FROM audit_events WHERE event_code='audit.chain_started'").fetchone()[0]
    connection.close()
    verify_started = time.perf_counter()
    from testorchestrator.audit_integrity import perform_integrity_verification
    with app.app_context():
        run = perform_integrity_verification(
            trigger_source="upgrade", actor_key="scale-acceptance")
        verification = {
            "status": run.status, "checked_count": int(run.checked_count),
            "failure": run.failure_message,
            "duration_seconds": time.perf_counter() - verify_started}
        db.session.remove()
    size = db_path.stat().st_size
    return {"row_count": int(row_count), "generated_legacy_rows": rows,
            "fixture_generation_seconds": fixture["generation_seconds"],
            "duration_seconds": duration, "phase_seconds": timings,
            "legacy_rows_marked": legacy_count == rows,
            "legacy_rows_with_chain_hashes": int(blank_hash_count),
            "chain_start_rows": int(start_count),
            "verification_status": verification["status"],
            "verification_checked_count": verification["checked_count"],
            "verification_failure": verification["failure"],
            "verification_seconds": verification["duration_seconds"],
            "database_bytes": int(size)}


def environment_information() -> dict:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.processor() or "unknown",
        "machine": platform.machine(),
        "sqlite": sqlite3.sqlite_version,
        "cpu_count": os.cpu_count(),
    }


def run_scale_evidence(args) -> dict:
    try:
        return _run_scale_evidence_in_process(args)
    finally:
        from testorchestrator import modules
        modules.invalidate_cache()


def _run_scale_evidence_in_process(args) -> dict:
    workdir = Path(args.workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    chain_db = workdir / "audit-scale-chain.db"
    migration_db = workdir / "audit-scale-migration.db"
    evidence = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generator": "scripts/gx_scale_acceptance.py",
        "environment": environment_information(),
        "thresholds": {
            "audit_write_p95_ms": WRITE_P95_THRESHOLD_MS,
            "verification_seconds": VERIFY_THRESHOLD_SECONDS,
            "audit_search_seconds": SEARCH_P95_THRESHOLD_SECONDS,
            "migration_maintenance_window_seconds": MAINTENANCE_WINDOW_SECONDS,
        },
        "requested_scale": {
            "chain_rows": args.chain_rows,
            "search_rows": args.search_rows,
            "migration_rows": args.migration_rows,
            "write_samples": args.write_samples,
            "search_samples": args.search_samples,
        },
    }
    print("preparing migrated chain database", flush=True)
    chain_app = create_scale_app(chain_db)
    migrate_database(chain_app, "head")
    user_ids = add_scale_users(chain_app)
    _dispose_app(chain_app)
    fixture = create_chain_fixture(
        chain_app, chain_db, args.chain_rows, user_ids)
    write = measure_audit_writes(chain_app, args.write_samples)
    print(f"audit write p95: {write['p95_ms']:.2f} ms", flush=True)
    verification = measure_concurrent_verification(chain_app, args.write_samples)
    print(f"1m-row verification: {verification['duration_seconds']:.2f} s "
          f"({verification['status']})", flush=True)
    search_fixture = {"rows": args.chain_rows, "appended_rows": 0,
                      "generation_seconds": 0.0}
    if args.search_rows > args.chain_rows:
        search_fixture = append_chain_fixture(
            chain_db, args.search_rows, user_ids)
    search = measure_audit_search(chain_app, args.search_samples)
    print(f"audit search slowest: {search['slowest_seconds']:.3f} s",
          flush=True)
    _dispose_app(chain_app)

    print("preparing legacy migration rehearsal", flush=True)
    migration_app = create_scale_app(migration_db)
    migration = migration_rehearsal(migration_app, migration_db, args.migration_rows)
    print(f"5m-row migration rehearsal: {migration['duration_seconds']:.2f} s",
          flush=True)
    _dispose_app(migration_app)

    evidence["fixtures"] = {
        "chain_generation": fixture,
        "search_extension_generation": search_fixture,
        "chain_database_bytes": chain_db.stat().st_size,
    }
    evidence["performance"] = {
        "audit_write": write,
        "verification": verification,
        "audit_search": search,
    }
    evidence["migration_rehearsal"] = migration
    evidence["findings"] = evidence_findings(evidence)
    evidence["result"] = "pass" if not evidence["findings"] else "fail"
    return evidence


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", required=True,
                        help="scratch directory for generated scale databases")
    parser.add_argument("--output", required=True,
                        help="JSON evidence artifact to write")
    parser.add_argument("--chain-rows", type=int, default=DEFAULT_CHAIN_ROWS)
    parser.add_argument("--search-rows", type=int, default=DEFAULT_SEARCH_ROWS)
    parser.add_argument("--migration-rows", type=int, default=DEFAULT_MIGRATION_ROWS)
    parser.add_argument("--write-samples", type=int, default=DEFAULT_WRITE_SAMPLES)
    parser.add_argument("--search-samples", type=int, default=DEFAULT_SEARCH_SAMPLES)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    evidence = run_scale_evidence(args)
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    print(f"evidence written to {output}: {evidence['result']}", flush=True)
    return 0 if evidence["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
