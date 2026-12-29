"""CI ingestion endpoint (2.8.0 — eight systems, Jenkins first).

POST /api/ingest/results — multipart: metadata JSON + result file(s).
POST /api/ingest/status  — tiny status-only JSON (never creates
executions). Design: docs/ci-ingestion-design.md.

Guardrails (owner decision 2026-11-30): write-only `ingest` scope,
per-token rate limit, size/member caps, idempotent identity on
(system, job, build_number, attempt) + project, instant revocation,
full audit trail. Auto-confirm: pushes never wait for human preview.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import deque

from flask import Blueprint, abort, g, jsonify, request

from .execution import (ApiToken, Artifact, CiIntegration, Execution, ExecutionState, Outcome, TestResult, utcnow)
from .extensions import db
from .models import User, record_audit
from .results import JunitParseError, parse_junit

INGEST_REJECTED = 'ingest.rejected'

ingest_bp = Blueprint("ingest", __name__, url_prefix="/api/ingest")

# D8 caps — server side, mirrored client-side for fast local failure.
MAX_METADATA_BYTES = 16 << 10
MAX_XML_BYTES = 64 << 20
MAX_PAYLOAD_BYTES = 128 << 20
RATE_LIMIT_WINDOW_S = 60
RATE_LIMIT_MAX_CALLS = 30
SYSTEMS = {"jenkins", "azure-devops", "github-actions", "gitlab-ci",
           "circleci", "teamcity", "bitbucket-pipelines", "harness"}
STATUSES = {"started", "completed-no-results", "failed-before-publication"}

_attempts: dict[str, deque] = {}
_attempts_lock = threading.Lock()
_attempts_next_prune = None
_RATE_KEYS_MAX = 4096


def _error(status, kind, message):
    return jsonify(error=kind, message=message), status


def _prune_attempts(now: float) -> None:
    expired_keys = []
    for existing_key, existing in _attempts.items():
        while existing and now - existing[0] > RATE_LIMIT_WINDOW_S:
            existing.popleft()
        if not existing:
            expired_keys.append(existing_key)
    for existing_key in expired_keys:
        _attempts.pop(existing_key, None)


def _attempt_bucket(key: str):
    dq = _attempts.get(key)
    if dq is not None:
        return dq
    if len(_attempts) >= _RATE_KEYS_MAX:
        return None
    dq = deque()
    _attempts[key] = dq
    return dq


def _rate_limited(key: str) -> bool:
    global _attempts_next_prune
    now = time.monotonic()
    with _attempts_lock:
        if _attempts_next_prune is None or now >= _attempts_next_prune:
            _prune_attempts(now)
            _attempts_next_prune = now + RATE_LIMIT_WINDOW_S
        dq = _attempt_bucket(key)
        if dq is None or len(dq) >= RATE_LIMIT_MAX_CALLS:
            return True
        dq.append(now)
    return False


def _set_audit_token_context(row):
    """Expose token id and owning individual to structured audit writes."""
    created_by = (row.created_by or "").strip()
    g.api_token = row
    g.api_token_owner = (User.query.filter_by(username=created_by).first()
                         if created_by else None)


def _auth():
    """Bearer ingest-scope gate. Returns (token_row, error_response)."""
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not token.startswith("to_"):
        return None, _error(401, "auth", "invalid or revoked token")
    row = ApiToken.query.filter_by(
        token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
    if row is not None:
        _set_audit_token_context(row)
    if row is None or row.revoked_at is not None:
        return None, _error(401, "auth", "invalid or revoked token")
    if row.expires_at is not None and row.expires_at < utcnow():
        return None, _error(401, "auth", "token expired")
    if row.scope != "ingest":
        record_audit("api", "api.auth.denied",
                     f"ingest attempted with {row.scope!r} scope token")
        return None, _error(403, "scope",
                            "token lacks the ingest scope")
    return row, None


def _validate_envelope(meta: dict):
    """Shape-check the CI-neutral provenance envelope. Returns error
    string or None. Client-reported values are display/identity data —
    never executable paths."""
    missing = [k for k in ("system", "job", "build_number")
               if not str(meta.get(k) or "").strip()]
    if missing:
        return f"metadata missing required field(s): {', '.join(missing)}" + \
               (" — system" if "system" in missing else "")
    if meta["system"] not in SYSTEMS:
        return f"unknown ci system {meta['system']!r}"
    try:
        attempt = int(meta.get("attempt", 1))
        if attempt < 1:
            return "attempt must be >= 1"
    except (TypeError, ValueError):
        return "attempt must be an integer"
    for k in ("job", "build_number", "url", "vcs_revision"):
        v = str(meta.get(k) or "")
        if len(v) > 1024 or "\x00" in v:
            return f"metadata field {k} invalid"
    return None


def _identity_key(project_id: str, meta: dict) -> str:
    raw = "|".join([project_id, meta["system"], str(meta["job"]),
                    str(meta["build_number"]), str(int(meta.get("attempt", 1)))])
    return hashlib.sha256(raw.encode()).hexdigest()


def _same_envelope(a: dict, b: dict) -> bool:
    keys = ("system", "job", "build_number", "attempt")
    return all(str(a.get(k) or "") == str(b.get(k) or "") for k in keys) or \
        all(int(a.get(k) or 1) == int(b.get(k) or 1) if k == "attempt"
            else str(a.get(k) or "") == str(b.get(k) or "") for k in keys)


def _record_receipt(binding, meta, verdict, *, commit: bool = True):
    """Best-effort ingestion status on the owning integration row —
    never lets status bookkeeping break the ingestion itself."""
    if binding is None:
        return
    try:
        binding.last_receipt_at = utcnow()
        binding.last_job = str(meta.get("job") or "")[:256]
        binding.last_build = str(meta.get("build_number") or "")[:128]
        binding.last_verdict = verdict
        if commit:
            db.session.commit()
    except Exception:
        if commit:
            db.session.rollback()


def _ingest_project(row):
    project_id = request.args.get("project_id", "").strip()
    if not project_id or not row.project_allowed(project_id):
        record_audit("api", "ingest.denied",
                     f"token {row.name!r} outside project scope")
        return None, _error(403, "scope", "project outside token scope")
    from .execution import Project
    if db.session.get(Project, project_id) is None:
        return None, _error(404, "not-found", "unknown project")
    return project_id, None


def _read_metadata():
    meta_file = request.files.get("metadata")
    if meta_file is None:
        return None, _error(400, "shape", "metadata part required")
    meta_raw = meta_file.read(MAX_METADATA_BYTES + 1)
    if len(meta_raw) > MAX_METADATA_BYTES:
        return None, _error(400, "shape", "metadata exceeds size cap")
    try:
        meta = json.loads(meta_raw)
    except ValueError:
        return None, _error(400, "shape", "metadata is not valid JSON")
    validation_error = _validate_envelope(meta)
    if validation_error:
        record_audit("api", INGEST_REJECTED, validation_error)
        return None, _error(400, "shape", validation_error)
    return meta, None


def _check_integration_binding(row, project_id, meta):
    binding = CiIntegration.query.filter_by(token_id=row.id).first()
    if binding is None:
        return binding, None
    if binding.project_id != project_id:
        record_audit("api", "ingest.denied",
                     f"token {row.name!r} bound to project "
                     f"{binding.project_id}, push attempted into {project_id}")
        return binding, _error(403, "scope",
                               "credential is bound to a different project")
    if meta["system"] != binding.system:
        record_audit("api", INGEST_REJECTED,
                     f"system mismatch: token bound to {binding.system}, "
                     f"push declared {meta['system']}")
        return binding, _error(
            403, "scope",
            f"credential is bound to {binding.system}; declared system "
            f"{meta['system']!r} rejected")
    return binding, None


def _read_results_xml():
    results_file = request.files.get("results")
    if results_file is None:
        return None, _error(400, "shape", "results part required")
    xml_bytes = results_file.read(MAX_XML_BYTES + 1)
    if len(xml_bytes) > MAX_XML_BYTES:
        record_audit("api", INGEST_REJECTED, "xml size cap")
        return None, _error(400, "shape", "results file exceeds size cap")
    return xml_bytes, None


def _ingest_envelope(meta):
    envelope = {k: meta.get(k) for k in
                ("system", "job", "build_number", "attempt", "url",
                 "vcs_revision", "extra")}
    envelope["attempt"] = int(meta.get("attempt", 1))
    return envelope


def _json_identity_fragments(value) -> list[str]:
    """Possible historical JSON spellings of one logical identity field.

    CI clients have legitimately sent numeric build numbers both as JSON
    numbers and as strings.  These fragments are only a database-side
    prefilter; `_same_envelope` remains the authoritative comparison.
    """
    candidates = [value, str(value or "")]
    if isinstance(value, str):
        try:
            candidates.append(int(value))
        except (TypeError, ValueError):
            pass
    values = []
    for candidate in candidates:
        encoded = json.dumps(candidate)
        if encoded not in values:
            values.append(encoded)
    return values


def _contains_literal(column, fragment):
    escaped = fragment.replace("/", "//").replace("%", "/%").replace("_", "/_")
    return column.like(f"%{escaped}%", escape="/")


def _identity_prefilter(query, envelope):
    for key in ("system", "job", "build_number"):
        fragments = _json_identity_fragments(envelope.get(key))
        query = query.filter(db.or_(*(
            _contains_literal(Execution.provenance_json, fragment)
            for fragment in fragments)))
    return query


def _find_prior_execution(project_id, envelope):
    # Imported execution history grows monotonically until retention.  The
    # exact identity comparison cannot be expressed portably inside the JSON
    # text column, but required system/job/build fragments narrow the scan
    # to the tiny collision candidate set instead of loading the project's
    # entire ingestion history into memory for every push.
    query = Execution.query.filter_by(
        project_id=project_id, origin="imported").filter(
        Execution.provenance_json.isnot(None))
    matches = _identity_prefilter(query, envelope).all()
    for execution in matches:
        try:
            provenance = json.loads(execution.provenance_json)
        except ValueError:
            continue
        if _same_envelope(provenance, envelope):
            return execution
    return None


def _parse_pushed_xml(xml_bytes):
    import tempfile
    import os
    fd, temporary = tempfile.mkstemp(suffix=".xml")
    try:
        os.write(fd, xml_bytes)
    finally:
        os.close(fd)
    try:
        from pathlib import Path as _Path
        return parse_junit(_Path(temporary))
    finally:
        os.unlink(temporary)


def _junit_timestamps(parsed):
    timestamps = []
    for suite in parsed.suites:
        value = (suite or {}).get("timestamp", "")
        if value:
            from .importer import _parse_ts
            parsed_ts = _parse_ts(value)
            if parsed_ts is not None:
                timestamps.append(parsed_ts)
    return timestamps


def _new_ingested_execution(project_id, row, envelope, content_hash, parsed):
    from .results import aggregate_outcome
    timestamps = _junit_timestamps(parsed)
    now = utcnow()
    return Execution(
        project_id=project_id, origin="imported", framework="ci-push",
        result_format="junit", content_hash=content_hash,
        provenance_json=json.dumps(envelope),
        imported_by=f"token:{row.name}", imported_at=utcnow(),
        state=ExecutionState.COMPLETED,
        outcome=Outcome(aggregate_outcome(parsed.cases, completed=True)),
        started_at=min(timestamps) if timestamps else now,
        finished_at=max(timestamps) if timestamps else now,
        exit_status=0,
        snapshot_json=json.dumps({
            "ingest": {
                "system": envelope["system"], "job": envelope["job"],
                "build_number": envelope["build_number"],
                "attempt": envelope["attempt"],
                "suite_names": sorted(
                    {(s or {}).get("name", "") for s in parsed.suites
                     if (s or {}).get("name")}),
            }}),
    )


def _write_ingest_evidence(ex, xml_bytes):
    from .importer import _evidence_dir_for
    from .results import build_evidence_manifest
    report_dir = _evidence_dir_for(ex.id)
    report_dir.mkdir(parents=True, exist_ok=True)
    xml_dest = report_dir / "results.xml"
    xml_dest.write_bytes(xml_bytes)
    ex.report_dir = str(report_dir)
    ex.workspace_path = str(report_dir.parent)
    for item in build_evidence_manifest(report_dir, {xml_dest}):
        db.session.add(Artifact(
            execution_id=ex.id, kind=item["kind"],
            rel_path=item["rel_path"], sha256=item["sha256"],
            size=item["size"], mime=item["mime"],
            mapped=item["kind"] == "junit"))


def _write_ingest_cases(ex, parsed):
    seen = {}
    for case in parsed.cases:
        key = (case.classname, case.name)
        seen[key] = seen.get(key, 0) + 1
        db.session.add(TestResult(
            execution_id=ex.id, case_ref=case.classname or case.name,
            case_name=case.name, classname=case.classname,
            iteration=case.iteration, attempt=seen[key],
            status=case.status, duration_s=case.duration_s,
            message=(case.message or "")[:4000],
            unresolved=parsed.discrepant))


@ingest_bp.route("/results", methods=["POST"])
def ingest_results():
    row, err = _auth()
    if err:
        return err
    if _rate_limited(row.id):
        record_audit("api", "ingest.rate_limited", row.name)
        return _error(429, "rate", "rate limit exceeded — retry later")
    project_id, err = _ingest_project(row)
    if err:
        return err
    meta, err = _read_metadata()
    if err:
        return err
    binding, err = _check_integration_binding(row, project_id, meta)
    if err:
        return err
    xml_bytes, err = _read_results_xml()
    if err:
        return err

    # identity + dedup BEFORE parsing: exact re-push of the same
    # identity must never create a second execution.
    envelope = _ingest_envelope(meta)
    prior = _find_prior_execution(project_id, envelope)
    content_hash = hashlib.sha256(xml_bytes).hexdigest()
    if prior is not None:
        if prior.content_hash == content_hash:
            _record_receipt(binding, meta, "duplicate", commit=False)
            record_audit("api", "ingest.duplicate",
                         f"{meta['system']}/{meta['job']}#{meta['build_number']}")
            return jsonify(verdict="duplicate", execution_id=prior.id)
        return _error(409, "ambiguous",
                      "same identity with different content — ambiguous, "
                      "needs review (push a new attempt instead)")
    try:
        parsed = _parse_pushed_xml(xml_bytes)
    except JunitParseError as exc:
        record_audit("api", INGEST_REJECTED, f"junit parse: {exc}")
        return _error(400, "shape", f"results are not valid junit: {exc}")
    except Exception as exc:
        record_audit("api", INGEST_REJECTED, f"junit error: {exc}")
        return _error(400, "shape", "results could not be parsed")

    # Materialize exactly like the import pipeline's confirm path: an
    # ingested junit is a finished run, not a queued husk.
    ex = _new_ingested_execution(
        project_id, row, envelope, content_hash, parsed)
    db.session.add(ex)
    db.session.flush()  # id before evidence write
    # Backfill guard: junit timestamps are build-time, not arrival-time.
    from .reporting.rollup import rewind_watermark_for
    rewind_watermark_for(ex.finished_at)
    _write_ingest_evidence(ex, xml_bytes)
    _write_ingest_cases(ex, parsed)
    db.session.flush()
    try:
        from . import reporting
        reporting.refresh_report_status(ex, commit=False)
    except Exception:
        pass
    _record_receipt(binding, meta, "accepted", commit=False)
    record_audit("api", "ingest.accepted",
                 f"{meta['system']}/{meta['job']}#{meta['build_number']} "
                 f"attempt {envelope['attempt']} -> {ex.id}")
    return jsonify(verdict="new", execution_id=ex.id)


@ingest_bp.route("/status", methods=["POST"])
def ingest_status():
    row, err = _auth()
    if err:
        return err
    if _rate_limited(row.id + ":status"):
        return _error(429, "rate", "rate limit exceeded")
    project_id = request.args.get("project_id", "").strip()  # NOSONAR — stable 2.x ingest API contract
    if not project_id or not row.project_allowed(project_id):
        return _error(403, "scope", "project outside token scope")
    body = request.get_json(silent=True) or {}
    verr = _validate_envelope(body)
    if verr:
        return _error(400, "shape", verr)
    if body.get("status") not in STATUSES:
        return _error(400, "shape",
                      f"status must be one of {sorted(STATUSES)}")
    # never creates executions — visibility-only audit row.
    record_audit("api", "ingest.status",
                 f"{body['system']}/{body['job']}#{body['build_number']}: "
                 f"{body['status']}")
    return jsonify(verdict="recorded")
