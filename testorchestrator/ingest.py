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
import time
from collections import deque

from flask import Blueprint, abort, jsonify, request

from .execution import ApiToken, Execution, Outcome, utcnow
from .extensions import db
from .models import record_audit
from .results import JunitParseError, parse_junit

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
_attempts_lock = __import__("threading").Lock()


def _error(status, kind, message):
    return jsonify(error=kind, message=message), status


def _rate_limited(key: str) -> bool:
    now = time.monotonic()
    with _attempts_lock:
        dq = _attempts.setdefault(key, deque())
        while dq and now - dq[0] > RATE_LIMIT_WINDOW_S:
            dq.popleft()
        if len(dq) >= RATE_LIMIT_MAX_CALLS:
            return True
        dq.append(now)
    return False


def _auth():
    """Bearer ingest-scope gate. Returns (token_row, error_response)."""
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not token.startswith("to_"):
        return None, _error(401, "auth", "invalid or revoked token")
    row = ApiToken.query.filter_by(
        token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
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


@ingest_bp.route("/results", methods=["POST"])
def ingest_results():
    row, err = _auth()
    if err:
        return err
    if _rate_limited(row.id):
        record_audit("api", "ingest.rate_limited", row.name)
        return _error(429, "rate", "rate limit exceeded — retry later")
    project_id = request.args.get("project_id", "").strip()
    if not project_id or not row.project_allowed(project_id):
        record_audit("api", "ingest.denied",
                     f"token {row.name!r} outside project scope")
        return _error(403, "scope", "project outside token scope")
    from .execution import Project
    if db.session.get(Project, project_id) is None:
        return _error(404, "not-found", "unknown project")

    meta_file = request.files.get("metadata")
    if meta_file is None:
        return _error(400, "shape", "metadata part required")
    meta_raw = meta_file.read(MAX_METADATA_BYTES + 1)
    if len(meta_raw) > MAX_METADATA_BYTES:
        return _error(400, "shape", "metadata exceeds size cap")
    try:
        meta = json.loads(meta_raw)
    except ValueError:
        return _error(400, "shape", "metadata is not valid JSON")
    verr = _validate_envelope(meta)
    if verr:
        record_audit("api", "ingest.rejected", verr)
        return _error(400, "shape", verr)

    results_file = request.files.get("results")
    if results_file is None:
        return _error(400, "shape", "results part required")
    xml_bytes = results_file.read(MAX_XML_BYTES + 1)
    if len(xml_bytes) > MAX_XML_BYTES:
        record_audit("api", "ingest.rejected", "xml size cap")
        return _error(400, "shape", "results file exceeds size cap")

    # identity + dedup BEFORE parsing: exact re-push of the same
    # identity must never create a second execution.
    envelope = {k: meta.get(k) for k in
                ("system", "job", "build_number", "attempt", "url",
                 "vcs_revision", "extra")}
    envelope["attempt"] = int(meta.get("attempt", 1))
    matches = Execution.query.filter_by(
        project_id=project_id, origin="imported").all()
    prior = None
    for ex in matches:
        if not ex.provenance_json:
            continue
        try:
            prov = json.loads(ex.provenance_json)
        except ValueError:
            continue
        if _same_envelope(prov, envelope):
            prior = ex
            break

    content_hash = hashlib.sha256(xml_bytes).hexdigest()
    if prior is not None:
        if prior.content_hash == content_hash:
            record_audit("api", "ingest.duplicate",
                         f"{meta['system']}/{meta['job']}#{meta['build_number']}")
            return jsonify(verdict="duplicate", execution_id=prior.id)
        return _error(409, "ambiguous",
                      "same identity with different content — ambiguous, "
                      "needs review (push a new attempt instead)")
    try:
        import tempfile, os
        fd, tmp = tempfile.mkstemp(suffix=".xml")
        try:
            os.write(fd, xml_bytes)
        finally:
            os.close(fd)
        try:
            from pathlib import Path as _P
            parsed = parse_junit(_P(tmp))
        finally:
            os.unlink(tmp)
    except JunitParseError as exc:
        record_audit("api", "ingest.rejected", f"junit parse: {exc}")
        return _error(400, "shape", f"results are not valid junit: {exc}")
    except Exception as exc:
        record_audit("api", "ingest.rejected", f"junit error: {exc}")
        return _error(400, "shape", "results could not be parsed")

    ex = Execution(
        project_id=project_id, origin="imported", framework="ci-push",
        result_format="junit", content_hash=content_hash,
        provenance_json=json.dumps(envelope),
        imported_by=f"token:{row.name}", imported_at=utcnow(),
    )
    db.session.add(ex)
    db.session.commit()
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
    project_id = request.args.get("project_id", "").strip()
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
