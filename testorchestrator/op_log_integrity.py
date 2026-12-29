"""Operational-log category-chain sealing and verification.

The operational log has independent hash chains per category while sharing one
installation-wide sequence series. Seal rows anchor the exact category tip;
verification reconstructs chained rows from the live database plus verified
open archives, because archive-first retention is a legitimate removal path.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .audit_integrity import (CHANGED_CONTENT_FAILURE, EXTERNAL_FAILED,
                              EXTERNAL_NOT_CONFIGURED, EXTERNAL_WRITTEN,
                              MISSING_RECORD_FAILURE, _write_file_anchor,
                              canonical_datetime, canonical_json,
                              external_anchor_path, sha256_text)
from .extensions import db
from .logs import (CHAIN_START_EVENT_CODE, CHAINED_CATEGORIES,
                   OperationalLog, OperationalLogArchive,
                   OperationalLogIntegrityRun, OperationalLogSeal, ZERO_HASH,
                   chain_payload, compute_record_hash, legacy_range_hash,
                   write_emitting_row)

SEAL_FORMAT = "operational-log-seal-sha256-v1"
CHAIN_OBJECT_TYPE = "operational_log_chain"


@dataclass(frozen=True)
class OperationalIntegrityEvaluation:
    status: str
    first_failing_sequence: int | None = None
    failure_nature: str = ""
    failure_message: str = ""
    checked_count: int = 0
    last_sequence: int | None = None
    last_hash: str = ""
    seal_count: int = 0
    external_status: str = EXTERNAL_NOT_CONFIGURED


@dataclass(frozen=True)
class CategoryScan:
    active: bool
    failure: tuple[int, str, str] | None = None
    checked: int = 0
    last_sequence: int | None = None
    last_hash: str = ""
    tip: dict | None = None
    chain_rows: tuple = ()


@dataclass(frozen=True)
class ChainRowsEvaluation:
    failure: OperationalIntegrityEvaluation | None
    tips: dict
    checked_count: int
    last_sequence: int | None
    last_hash: str
    rows_by_category: dict


class OperationalEvidenceError(Exception):
    """Archive/live chain evidence cannot be reconstructed."""

    def __init__(self, sequence: int | None, nature: str, message: str):
        super().__init__(message)
        self.sequence = sequence
        self.nature = nature
        self.message = message


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _evaluation(status: str, sequence=None, nature="", message="", checked=0,
                last_sequence=None, last_hash="", seal_count=0,
                external_status=EXTERNAL_NOT_CONFIGURED):
    return OperationalIntegrityEvaluation(
        status=status, first_failing_sequence=sequence,
        failure_nature=nature, failure_message=message,
        checked_count=checked, last_sequence=last_sequence,
        last_hash=last_hash or "", seal_count=seal_count,
        external_status=external_status)


def _archive_namespace(payload: dict) -> SimpleNamespace:
    keys = ("id", "sequence_no", "occurred_at", "severity", "component",
            "category", "project_id", "execution_id", "worker_id",
            "correlation_id", "source", "instance_id", "product_version",
            "event_code", "outcome", "actor_user_id", "message",
            "message_truncated", "message_full_hash", "details",
            "previous_hash", "record_hash")
    return SimpleNamespace(**{key: payload.get(key) for key in keys})


def _evidence_error(archive: OperationalLogArchive, nature: str,
                    message: str) -> OperationalEvidenceError:
    sequence = archive.last_sequence or archive.first_sequence or 0
    return OperationalEvidenceError(
        sequence, nature, f"archive {archive.id}: {message}")


def _parse_archive_payloads(archive: OperationalLogArchive, data: bytes,
                            manifest_bytes: bytes) -> tuple[dict, list[dict]]:
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        lines = data.splitlines()
        payloads = [json.loads(line.decode("utf-8")) for line in lines]
    except ValueError as exc:
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE, "archive JSON is unreadable") from exc
    if (not isinstance(manifest, dict) or
            any(not isinstance(payload, dict) for payload in payloads)):
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE,
            "archive JSON structure does not match the open format")
    return manifest, payloads


def _archive_ids_csv(archive: OperationalLogArchive, payloads: list[dict]) -> str:
    try:
        return ",".join(str(int(payload.get("id"))) for payload in payloads)
    except (TypeError, ValueError) as exc:
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE,
            "archive row identity inventory is incomplete") from exc


def _read_verified_archive(archive: OperationalLogArchive) -> list[SimpleNamespace]:
    try:
        data = Path(archive.data_path).read_bytes()
        manifest_bytes = Path(archive.manifest_path).read_bytes()
    except (OSError, TypeError) as exc:
        raise _evidence_error(
            archive, "missing record",
            f"archive evidence cannot be read: {exc}") from exc
    if _sha256_bytes(data) != archive.data_sha256:
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE, "archive data checksum does not match")
    if _sha256_bytes(manifest_bytes) != archive.manifest_sha256:
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE, "archive manifest checksum does not match")
    manifest, payloads = _parse_archive_payloads(archive, data, manifest_bytes)
    if (manifest.get("format_version") != archive.format_version or
            manifest.get("row_count") != archive.row_count or
            manifest.get("data_sha256") != archive.data_sha256 or
            len(payloads) != archive.row_count):
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE, "archive manifest content does not match")
    ids_csv = _archive_ids_csv(archive, payloads)
    if archive.row_ids_csv and (ids_csv != archive.row_ids_csv or
                                manifest.get("row_ids_csv") != archive.row_ids_csv):
        raise _evidence_error(
            archive, CHANGED_CONTENT_FAILURE,
            "archive row identity inventory does not match database evidence")
    rows = []
    for payload in payloads:
        if payload.get("category") != archive.category:
            raise _evidence_error(
                archive, CHANGED_CONTENT_FAILURE, "archive row category does not match")
        rows.append(_archive_namespace(payload))
    return rows


def _evidence_fingerprint(row) -> str:
    """Canonical semantic content used to detect live/archive divergence."""
    return canonical_json({
        "content": chain_payload(row),
        "previous_hash": getattr(row, "previous_hash", "") or "",
        "record_hash": getattr(row, "record_hash", "") or "",
    })


def _evidence_sequence_or_zero(row) -> int:
    try:
        return int(row.sequence_no) if row.sequence_no is not None else 0
    except (TypeError, ValueError):
        return 0


def _add_evidence_row(rows_by_key: dict, row) -> None:
    try:
        row_id = int(row.id)
    except (TypeError, ValueError) as exc:
        raise OperationalEvidenceError(
            _evidence_sequence_or_zero(row), CHANGED_CONTENT_FAILURE,
            "operational evidence row has no stable row id") from exc
    try:
        sequence = int(row.sequence_no) if row.sequence_no is not None else None
    except (TypeError, ValueError) as exc:
        raise OperationalEvidenceError(
            0, CHANGED_CONTENT_FAILURE,
            "operational evidence row has an unreadable sequence number") from exc
    error_sequence = sequence if sequence is not None else 0
    fingerprint = canonical_json({
        "id": row_id,
        "content_fingerprint": _evidence_fingerprint(row),
    })
    key = ("sequence", sequence) if sequence is not None else ("legacy", row_id)
    existing = rows_by_key.get(key)
    if existing is not None and existing[1] != fingerprint:
        raise OperationalEvidenceError(
            error_sequence, CHANGED_CONTENT_FAILURE,
            "conflicting live/archive evidence exists for one operational row")
    rows_by_key[key] = (row, fingerprint)


def evidence_rows_by_category() -> dict[str, list[object]]:
    """Reconstruct all operational evidence from verified archives plus live rows.

    Unchained rows are deliberately included. They are the pre-chain legacy
    evidence whose exact content is sealed by each documented chain-start
    record; dropping them would make alteration or deletion invisible.
    """
    rows_by_key: dict[tuple, tuple[object, str]] = {}
    archives = (OperationalLogArchive.query
                .filter(OperationalLogArchive.status == "verified",
                        OperationalLogArchive.category != "audit-trail")
                .order_by(OperationalLogArchive.created_at.asc(),
                          OperationalLogArchive.id.asc())
                .all())
    for archive in archives:
        for row in _read_verified_archive(archive):
            _add_evidence_row(rows_by_key, row)
    live_rows = OperationalLog.query.order_by(OperationalLog.id.asc()).all()
    for row in live_rows:
        _add_evidence_row(rows_by_key, row)

    grouped: dict[str, list[object]] = {}
    for row, _fingerprint in rows_by_key.values():
        grouped.setdefault(getattr(row, "category", "") or "system", []).append(row)
    return {
        category: sorted(rows, key=lambda row: (
            row.sequence_no is None, row.sequence_no or 0, int(row.id)))
        for category, rows in grouped.items()
    }


def chain_rows_by_category() -> dict[str, list[object]]:
    """Compatibility view of sequence-bearing hash rows by category."""
    return {
        category: [row for row in rows
                   if row.sequence_no is not None and row.record_hash]
        for category, rows in evidence_rows_by_category().items()
    }


def _chain_row_failure(row, previous_hash: str,
                       category: str) -> tuple[str, str] | None:
    if not row.previous_hash or not row.record_hash:
        return (CHANGED_CONTENT_FAILURE,
                "record does not carry complete hash-chain fields")
    if row.previous_hash != previous_hash:
        message = (f"category {category} previous hash does not match "
                   "the preceding chained record")
        return "broken link", message
    if compute_record_hash(row, row.previous_hash) != row.record_hash:
        return (CHANGED_CONTENT_FAILURE,
                "stored record hash does not match canonical content")
    return None


def _row_in_chain_scope(category: str, row) -> bool:
    return (category in CHAINED_CATEGORIES or
            (row.severity or "") == "critical" or
            (row.event_code or "") == CHAIN_START_EVENT_CODE or
            bool(row.previous_hash or row.record_hash))


def _chain_scope_rows(category: str, rows: list[object]) -> list[object]:
    return [row for row in rows if _row_in_chain_scope(category, row)]


def _sequence_rows(rows) -> list[object]:
    return sorted((row for row in rows if row.sequence_no is not None),
                  key=lambda row: (int(row.sequence_no), int(row.id)))


def _missing_start_failure(category: str, rows: list[object]) -> tuple[int, str, str]:
    sequence_rows = _sequence_rows(rows)
    if not sequence_rows:
        return (0, MISSING_RECORD_FAILURE,
                f"category {category} has chain-scope evidence but no documented "
                "operational.chain_started record")
    first = sequence_rows[0]
    if (first.previous_hash or "") == ZERO_HASH and (first.record_hash or ""):
        message = (f"category {category} begins with an ordinary ZERO-link head "
                   "row; a documented operational.chain_started record is required")
    else:
        message = (f"category {category} has sequence-bearing chain evidence but "
                   "no documented operational.chain_started record")
    return int(first.sequence_no), MISSING_RECORD_FAILURE, message


def _ordered_chain_starts(rows: list[object]) -> list[object]:
    starts = [row for row in rows
              if (row.event_code or "") == CHAIN_START_EVENT_CODE]
    return sorted(starts, key=lambda row: (
        row.sequence_no is None, row.sequence_no or 0, int(row.id)))


def _chain_start_selection_failure(category: str, starts: list[object]):
    if len(starts) <= 1:
        return None
    extra = starts[1]
    sequence = int(extra.sequence_no or 0)
    return (sequence, CHANGED_CONTENT_FAILURE,
            f"category {category} has multiple operational.chain_started records")


def _pre_chain_rows(start, rows: list[object]) -> list[object]:
    """Rows eligible for the starting record's unchained legacy proof.

    Legacy evidence is structural, not merely low-order: it must have neither
    a sequence number nor chain-hash metadata. A sequence-bearing row before
    the documented start is malformed chain evidence and is handled as a
    verification failure instead of being laundered into this legacy range.
    """
    return sorted(
        (row for row in rows
         if int(row.id) != int(start.id) and row.sequence_no is None and
         not (row.previous_hash or row.record_hash)),
        key=lambda row: int(row.id))


def _pre_start_sequence_failure(category: str, start, rows: list[object]):
    start_sequence = int(start.sequence_no)
    for row in _sequence_rows(rows):
        sequence = int(row.sequence_no)
        if sequence >= start_sequence:
            break
        if int(row.id) == int(start.id):
            continue
        return (sequence, MISSING_RECORD_FAILURE,
                f"category {category} sequence-bearing chain evidence precedes "
                "the documented operational.chain_started record")
    return None


def _unsequenced_chain_fragment_failure(category: str, start, rows: list[object]):
    for row in sorted(rows, key=lambda item: int(item.id)):
        if (int(row.id) != int(start.id) and row.sequence_no is None and
                bool(row.previous_hash or row.record_hash)):
            return (int(start.sequence_no or 0), CHANGED_CONTENT_FAILURE,
                    f"category {category} has an unsequenced row carrying "
                    "hash-chain fields")
    return None


def _legacy_proof_failure(category: str, start, rows: list[object]):
    sequence = int(start.sequence_no or 0)
    try:
        details = json.loads(start.details or "{}")
    except (TypeError, ValueError):
        return (sequence, CHANGED_CONTENT_FAILURE,
                "the chain-start record does not carry readable legacy evidence details")
    if not isinstance(details, dict):
        return (sequence, CHANGED_CONTENT_FAILURE,
                "the chain-start record does not document its legacy evidence range")
    expected_hash = details.get("legacy_range_sha256")
    expected_count = details.get("legacy_record_count")
    if (details.get("category") != category or
            not isinstance(expected_hash, str) or len(expected_hash) != 64 or
            not isinstance(expected_count, int) or expected_count < 0):
        return (sequence, CHANGED_CONTENT_FAILURE,
                "the chain-start record does not document its legacy evidence range")
    legacy_rows = _pre_chain_rows(start, rows)
    if len(legacy_rows) < expected_count:
        return (sequence, MISSING_RECORD_FAILURE,
                "pre-chain operational evidence is missing; the starting record's "
                "legacy range cannot be reconstructed")
    actual_hash = legacy_range_hash(legacy_rows)
    if len(legacy_rows) != expected_count or actual_hash != expected_hash:
        return (sequence, CHANGED_CONTENT_FAILURE,
                "the starting record's legacy-range hash no longer matches")
    return None


def _scan_linked_rows(category: str, rows: tuple):
    previous_hash = ZERO_HASH
    checked = 0
    last_sequence = None
    last_hash = ""
    for row in rows:
        sequence = int(row.sequence_no)
        failure = _chain_row_failure(row, previous_hash, category)
        if failure is not None:
            return (sequence,) + failure, checked, last_sequence, last_hash
        previous_hash = row.record_hash
        checked += 1
        last_sequence = sequence
        last_hash = row.record_hash
    return None, checked, last_sequence, last_hash


def _scan_category_rows(category: str, rows: list[object]) -> CategoryScan:
    """Validate one category's documented head, chain links and legacy proof."""
    scope_rows = _chain_scope_rows(category, rows)
    if not scope_rows:
        if category in CHAINED_CATEGORIES:
            return CategoryScan(active=True, failure=(
                0, MISSING_RECORD_FAILURE,
                f"category {category} has no documented "
                "operational.chain_started record"))
        return CategoryScan(active=False)
    starts = _ordered_chain_starts(scope_rows)
    if not starts:
        return CategoryScan(active=True, failure=_missing_start_failure(
            category, scope_rows))
    failures = []
    selection_failure = _chain_start_selection_failure(category, starts)
    if selection_failure is not None:
        failures.append(selection_failure)
    start = starts[0]
    if start.sequence_no is None:
        return CategoryScan(active=True, failure=(
            0, MISSING_RECORD_FAILURE,
            "the documented operational chain starting record has no sequence"))

    start_sequence = int(start.sequence_no)
    chained = tuple(_sequence_rows(
        row for row in scope_rows
        if row.sequence_no is not None and
        int(row.sequence_no) >= start_sequence))
    if not chained or int(chained[0].id) != int(start.id):
        return CategoryScan(active=True, failure=(
            start_sequence, MISSING_RECORD_FAILURE,
            "the documented operational.chain_started record is not the chain head"))
    chain_failure, checked, last_sequence, last_hash = _scan_linked_rows(
        category, chained)
    if chain_failure is not None:
        failures.append(chain_failure)
    pre_start_failure = _pre_start_sequence_failure(category, start, scope_rows)
    if pre_start_failure is not None:
        failures.append(pre_start_failure)
    fragment_failure = _unsequenced_chain_fragment_failure(
        category, start, scope_rows)
    if fragment_failure is not None:
        failures.append(fragment_failure)
    legacy_failure = _legacy_proof_failure(category, start, scope_rows)
    if legacy_failure is not None:
        failures.append(legacy_failure)
    if failures:
        return CategoryScan(
            active=True, failure=min(failures, key=lambda item: item[0]),
            checked=checked, last_sequence=last_sequence,
            last_hash=last_hash, chain_rows=chained)
    tip = _category_tip(list(chained))
    return CategoryScan(active=True, checked=checked,
                        last_sequence=last_sequence, last_hash=last_hash,
                        tip=tip, chain_rows=chained)

def _merge_latest(sequence, hash_value, last_sequence, last_hash):
    if sequence is not None and (last_sequence is None or sequence > last_sequence):
        return sequence, hash_value
    return last_sequence, last_hash


def _category_tip(rows: list[object]) -> dict:
    tip = rows[-1]
    return {
        "first_sequence": int(rows[0].sequence_no),
        "last_sequence": int(tip.sequence_no),
        "last_hash": tip.record_hash,
        "record_count": len(rows),
    }


def _evaluate_chain_rows(categories: dict[str, list[object]],
                         external_status: str) -> ChainRowsEvaluation:
    checked = 0
    last_sequence = None
    last_hash = ""
    tips = {}
    rows_by_category = {}
    failures = []
    scan_categories = sorted(set(categories) | set(CHAINED_CATEGORIES))
    for category in scan_categories:
        scan = _scan_category_rows(category, categories.get(category, []))
        if not scan.active:
            continue
        rows_by_category[category] = scan.chain_rows
        checked += scan.checked
        last_sequence, last_hash = _merge_latest(
            scan.last_sequence, scan.last_hash, last_sequence, last_hash)
        if scan.failure is not None:
            failures.append(scan.failure)
        elif scan.tip:
            tips[category] = scan.tip
    if failures:
        sequence, nature, message = min(failures, key=lambda item: item[0])
        failure = _evaluation(
            "failed", sequence, nature, message, checked,
            external_status=external_status)
        return ChainRowsEvaluation(
            failure, tips, checked, last_sequence, last_hash,
            rows_by_category)
    return ChainRowsEvaluation(
        None, tips, checked, last_sequence, last_hash, rows_by_category)


def operational_seal_payload(seal_type: str, category: str, first_sequence: int,
                             last_sequence: int, last_hash: str,
                             record_count: int, sealed_at: datetime,
                             external_status: str, external_reference: str,
                             created_by_user_id, created_by_key: str) -> dict:
    return {
        "format": SEAL_FORMAT,
        "seal_type": seal_type,
        "category": category,
        "first_sequence": first_sequence,
        "last_sequence": last_sequence,
        "last_hash": last_hash,
        "record_count": record_count,
        "sealed_at": canonical_datetime(sealed_at),
        "external_status": external_status,
        "external_reference": external_reference,
        "created_by_user_id": created_by_user_id,
        "created_by_key": created_by_key or "system",
    }


def compute_operational_seal_hash(payload: dict) -> str:
    return sha256_text(canonical_json(payload))


def _payload_and_anchor(path_text: str, payload_args: dict) -> tuple[dict, str, str, str, str]:
    """Write the external representation first; return payload/hash/status/ref/error."""
    if not path_text:
        payload = operational_seal_payload(
            **payload_args, external_status=EXTERNAL_NOT_CONFIGURED,
            external_reference="")
        return payload, compute_operational_seal_hash(payload), EXTERNAL_NOT_CONFIGURED, "", ""
    reference = f"file:{path_text}"
    payload = operational_seal_payload(
        **payload_args, external_status=EXTERNAL_WRITTEN,
        external_reference=reference)
    digest = compute_operational_seal_hash(payload)
    status, written_reference, error = _write_file_anchor(
        path_text, dict(payload, seal_hash=digest))
    if status != EXTERNAL_FAILED:
        return payload, digest, status, written_reference, error
    payload = operational_seal_payload(
        **payload_args, external_status=EXTERNAL_FAILED,
        external_reference="")
    return payload, compute_operational_seal_hash(payload), EXTERNAL_FAILED, "", error


def _create_one_seal(category: str, tip: dict, seal_type: str, sealed_at,
                     actor_user, actor_key: str) -> OperationalLogSeal:
    payload_args = {
        "seal_type": seal_type,
        "category": category,
        "first_sequence": tip["first_sequence"],
        "last_sequence": tip["last_sequence"],
        "last_hash": tip["last_hash"],
        "record_count": tip["record_count"],
        "sealed_at": sealed_at,
        "created_by_user_id": getattr(actor_user, "id", None),
        "created_by_key": actor_key or "system",
    }
    payload, digest, status, reference, error = _payload_and_anchor(
        external_anchor_path(), payload_args)
    # ``payload`` is the canonical database representation. The external line
    # is identical except for its trailing self-hash field.
    del payload
    return OperationalLogSeal(
        category=category, seal_type=seal_type[:16],
        first_sequence=tip["first_sequence"], last_sequence=tip["last_sequence"],
        last_hash=tip["last_hash"], record_count=tip["record_count"],
        sealed_at=sealed_at, external_status=status,
        external_reference=reference if status == EXTERNAL_WRITTEN else "",
        external_error=error, seal_hash=digest,
        created_by_user_id=getattr(actor_user, "id", None),
        created_by_key=(actor_key or "system")[:64])


def create_operational_log_seals(*, seal_type: str = "on_demand", actor_user=None,
                                 actor_key: str = "system", source: str = "system",
                                 commit: bool = False) -> list[OperationalLogSeal]:
    """Write one database/external seal for every operational category chain.

    Tips are captured before the sealing event itself is chained, matching the
    audit-chain rule that seal evidence refers to the pre-seal chain tip.
    """
    from .audit_foundation import write_audit_record

    try:
        categories = evidence_rows_by_category()
    except OperationalEvidenceError as exc:
        raise ValueError(f"operational chain evidence is unavailable: {exc}") from exc
    chain_evaluation = _evaluate_chain_rows(
        categories, operational_external_anchor_status()["status"])
    if chain_evaluation.failure is not None:
        failure = chain_evaluation.failure
        raise ValueError(
            f"refusing to seal a broken operational chain at sequence "
            f"{failure.first_failing_sequence}: {failure.failure_message}")
    tips = chain_evaluation.tips
    if not tips:
        return []

    sealed_at = utcnow()
    rows = [_create_one_seal(category, tips[category], seal_type, sealed_at,
                             actor_user, actor_key)
            for category in sorted(tips)]
    for row in rows:
        db.session.add(row)
    db.session.flush()

    categories_text = ",".join(sorted(tips))
    external_failed = any(row.external_status == EXTERNAL_FAILED for row in rows)
    outcome = "failed" if external_failed else "success"
    detail = (f"{seal_type} operational-log seal(s) written for "
              f"{categories_text}: {outcome}")
    content_hash = canonical_json({
        category: row.seal_hash for category, row in zip(sorted(tips), rows)
    })
    write_audit_record(
        actor_key or "system", "audit.sealed", detail,
        actor_user=actor_user, event_code="audit.sealed",
        object_type=CHAIN_OBJECT_TYPE, object_id=categories_text[:128],
        outcome=outcome, source=source,
        changes={"categories": {"old": None, "new": sorted(tips)},
                 "external_status": {"old": None, "new": outcome}},
        content_reference="operational-log-seals:" + ",".join(
            str(row.id) for row in rows),
        content_hash=sha256_text(content_hash))
    write_emitting_row(OperationalLog(
        component="operational-log", message=detail,
        severity="critical" if external_failed else "info",
        category="audit-system", source=source,
        event_code="operational.sealed", outcome=outcome,
        actor_user_id=getattr(actor_user, "id", None),
        details=canonical_json({"seal_type": seal_type,
                                "categories": sorted(tips),
                                "external_status": outcome})))
    if commit:
        db.session.commit()
    return rows


def operational_external_anchor_status() -> dict:
    path = external_anchor_path()
    latest = OperationalLogSeal.query.order_by(OperationalLogSeal.id.desc()).first()
    if not path:
        return {"configured": False, "status": EXTERNAL_NOT_CONFIGURED,
                "message": "external anchoring not configured",
                "path": "", "latest_seal": latest}
    if latest is not None and latest.external_status == EXTERNAL_FAILED:
        return {"configured": True, "status": EXTERNAL_FAILED,
                "message": latest.external_error or "external seal write failed",
                "path": path, "latest_seal": latest}
    return {"configured": True, "status": "configured",
            "message": "external anchoring configured",
            "path": path, "latest_seal": latest}


def _read_external_operational_seal_hashes(path_text: str) -> tuple[set[str], str]:
    hashes = set()
    if not path_text:
        return hashes, ""
    try:
        with open(Path(path_text), encoding="utf-8") as handle:
            for line in handle:
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                if payload.get("format") != SEAL_FORMAT:
                    continue
                digest = payload.get("seal_hash")
                core = {key: value for key, value in payload.items()
                        if key != "seal_hash"}
                if isinstance(digest, str) and compute_operational_seal_hash(core) == digest:
                    hashes.add(digest)
        return hashes, ""
    except Exception as exc:
        return hashes, str(exc)[:500]


def _seal_validation_failure(seal: OperationalLogSeal, rows: list[object],
                             external_hashes: set[str], external_error: str) -> str:
    by_sequence = {int(row.sequence_no): row for row in rows}
    covered = by_sequence.get(int(seal.last_sequence))
    if covered is None or covered.record_hash != seal.last_hash:
        return "seal tip hash does not match the reconstructed chain"
    covered_rows = [row for row in rows if int(row.sequence_no) <= int(seal.last_sequence)]
    if len(covered_rows) != int(seal.record_count):
        return "seal record count does not match the reconstructed chain"
    if not covered_rows or int(covered_rows[0].sequence_no) != int(seal.first_sequence):
        return "seal first sequence does not match the reconstructed chain"
    payload = operational_seal_payload(
        seal.seal_type, seal.category, int(seal.first_sequence),
        int(seal.last_sequence), seal.last_hash, int(seal.record_count),
        seal.sealed_at, seal.external_status, seal.external_reference,
        seal.created_by_user_id, seal.created_by_key)
    if compute_operational_seal_hash(payload) != seal.seal_hash:
        return "recomputed seal hash does not match the stored seal"
    if seal.external_status == EXTERNAL_WRITTEN:
        if external_error:
            return f"external seal destination cannot be read: {external_error}"
        if seal.seal_hash not in external_hashes:
            return "the external anchor does not contain this database seal"
    return ""


def evaluate_operational_integrity() -> OperationalIntegrityEvaluation:
    """Reconstruct chains from archive+live evidence and validate all seals."""
    external_state = operational_external_anchor_status()["status"]
    try:
        categories = evidence_rows_by_category()
    except OperationalEvidenceError as exc:
        return _evaluation("failed", exc.sequence, exc.nature, exc.message,
                           external_status=external_state)
    chain_evaluation = _evaluate_chain_rows(categories, external_state)
    checked = chain_evaluation.checked_count
    last_sequence = chain_evaluation.last_sequence
    last_hash = chain_evaluation.last_hash
    seal_count = OperationalLogSeal.query.count()
    if chain_evaluation.failure is not None:
        failure = chain_evaluation.failure
        return _evaluation(
            "failed", failure.first_failing_sequence, failure.failure_nature,
            failure.failure_message, checked, last_sequence, last_hash,
            seal_count, external_state)
    path_text = external_anchor_path()
    external_hashes, external_error = _read_external_operational_seal_hashes(path_text)
    seals = OperationalLogSeal.query.order_by(OperationalLogSeal.id.asc()).all()
    for seal in seals:
        failure_text = _seal_validation_failure(
            seal, chain_evaluation.rows_by_category.get(seal.category, ()),
            external_hashes, external_error)
        if failure_text:
            return _evaluation(
                "failed", int(seal.last_sequence), "seal mismatch", failure_text,
                checked, last_sequence, last_hash, seal_count, external_state)
    return _evaluation("verified", checked=checked, last_sequence=last_sequence,
                       last_hash=last_hash, seal_count=seal_count,
                       external_status=external_state)


def _verification_operational_event(evaluation, trigger_source: str,
                                    actor_user) -> OperationalLog:
    failed = evaluation.status != "verified"
    detail = (f"{trigger_source} operational-log verification {evaluation.status}; "
              f"checked {evaluation.checked_count} chained record(s)")
    if failed:
        detail += (f"; first failing sequence "
                   f"{evaluation.first_failing_sequence}: "
                   f"{evaluation.failure_nature} — {evaluation.failure_message}")
    return OperationalLog(
        component="operational-log", message=detail,
        severity="critical" if failed else "info", category="audit-system",
        source="system", event_code=("operational.integrity_failure" if failed
                                     else "operational.integrity_verified"),
        outcome="failed" if failed else "success",
        actor_user_id=getattr(actor_user, "id", None),
        details="integrity_failure" if failed else "")


def perform_operational_integrity_verification(
        *, trigger_source: str = "manual", actor_user=None,
        actor_key: str = "system", run_id: str | None = None) -> OperationalLogIntegrityRun:
    """Run verification synchronously and persist one terminal immutable report."""
    from .audit_foundation import write_audit_record

    started = utcnow()
    try:
        evaluation = evaluate_operational_integrity()
    except Exception as exc:
        evaluation = _evaluation(
            "error", nature="verification error", message=str(exc)[:1000],
            external_status=operational_external_anchor_status().get(
                "status", EXTERNAL_NOT_CONFIGURED))
    finished = utcnow()
    row = OperationalLogIntegrityRun(
        id=run_id or uuid.uuid4().hex, trigger_source=trigger_source[:16],
        started_at=started, finished_at=finished, status=evaluation.status,
        first_failing_sequence=evaluation.first_failing_sequence,
        failure_nature=evaluation.failure_nature,
        failure_message=evaluation.failure_message,
        checked_count=evaluation.checked_count,
        last_sequence=evaluation.last_sequence,
        last_hash=evaluation.last_hash or "", seal_count=evaluation.seal_count,
        external_status=evaluation.external_status,
        created_by_user_id=getattr(actor_user, "id", None),
        created_by_key=(actor_key or "system")[:64])
    db.session.add(row)
    db.session.flush()
    detail = (f"{trigger_source} operational-log integrity verification "
              f"{evaluation.status}; checked {evaluation.checked_count} chained record(s)")
    if evaluation.status != "verified":
        detail += (f"; first failing sequence "
                   f"{evaluation.first_failing_sequence}: "
                   f"{evaluation.failure_nature} — {evaluation.failure_message}")
    try:
        write_audit_record(
            actor_key or "system", "audit.integrity", detail,
            actor_user=actor_user, event_code="audit.integrity_verified",
            object_type=CHAIN_OBJECT_TYPE, object_id="integrity",
            outcome="success" if evaluation.status == "verified" else "failed",
            source="system", content_reference=f"operational-verification:{row.id}",
            content_hash=evaluation.last_hash or "")
        write_emitting_row(_verification_operational_event(
            evaluation, trigger_source, actor_user))
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        try:
            from .audit_integrity import _raise_integrity_alarm
            _raise_integrity_alarm(
                "audit_write_failure",
                "Operational-log verification result could not itself be audited: "
                f"{type(exc).__name__}")
        except Exception:
            pass
    if evaluation.status != "verified":
        try:
            from .audit_integrity import _raise_integrity_alarm
            _raise_integrity_alarm(
                "integrity_failure",
                "Operational-log integrity verification failed at sequence "
                f"{evaluation.first_failing_sequence}: {evaluation.failure_nature}. "
                f"{evaluation.failure_message}",
                source_key="operational_chain")
        except Exception:
            pass
    return row


_RUNNING_LOCK = threading.Lock()
_RUNNING: dict[str, dict] = {}
_FINISHED_STATE_TTL_S = 3600.0
_FINISHED_STATE_MAX = 100


def _prune_finished_running_states(now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    finished = []
    expired = []
    for key, state in _RUNNING.items():
        if state.get("status") == "running":
            continue
        finished_at = state.get("_finished_monotonic")
        if finished_at is None or now - finished_at >= _FINISHED_STATE_TTL_S:
            expired.append(key)
        else:
            finished.append((finished_at, key))
    for key in expired:
        _RUNNING.pop(key, None)
    overflow = len(finished) - _FINISHED_STATE_MAX
    if overflow > 0:
        for _finished_at, key in sorted(finished)[:overflow]:
            _RUNNING.pop(key, None)


def start_operational_integrity_verification(
        app, *, trigger_source="manual", actor_user_id=None,
        actor_key="system") -> tuple[str, bool]:
    """Start one non-blocking verification; returns (run id, started-new)."""
    run_id = uuid.uuid4().hex
    with _RUNNING_LOCK:
        _prune_finished_running_states()
        for existing, state in _RUNNING.items():
            if state.get("status") == "running":
                return existing, False
        _RUNNING[run_id] = {"status": "running", "started_at": utcnow().isoformat()}

    def work():
        status = "error"
        try:
            with app.app_context():
                try:
                    user = None
                    if actor_user_id:
                        from .models import User
                        user = db.session.get(User, actor_user_id)
                    perform_operational_integrity_verification(
                        trigger_source=trigger_source, actor_user=user,
                        actor_key=actor_key, run_id=run_id)
                    status = "finished"
                finally:
                    db.session.remove()
        except Exception as exc:
            with _RUNNING_LOCK:
                _RUNNING[run_id]["error"] = str(exc)[:500]
        finally:
            with _RUNNING_LOCK:
                if run_id in _RUNNING:
                    _RUNNING[run_id]["status"] = status
                    _RUNNING[run_id]["finished_at"] = utcnow().isoformat()
                    _RUNNING[run_id]["_finished_monotonic"] = time.monotonic()
                    _prune_finished_running_states()

    threading.Thread(target=work, name=f"op-log-verify-{run_id[:8]}",
                     daemon=True).start()
    return run_id, True


def running_verification(run_id: str) -> dict | None:
    with _RUNNING_LOCK:
        state = _RUNNING.get(run_id)
        if state is None:
            return None
        return {key: value for key, value in state.items()
                if not key.startswith("_")}


def latest_verification() -> OperationalLogIntegrityRun | None:
    return (OperationalLogIntegrityRun.query
            .order_by(OperationalLogIntegrityRun.finished_at.desc(),
                      OperationalLogIntegrityRun.id.desc())
            .first())


def verification_json(row: OperationalLogIntegrityRun) -> dict:
    return {
        "id": row.id,
        "trigger_source": row.trigger_source,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "status": row.status,
        "first_failing_sequence": row.first_failing_sequence,
        "failure_nature": row.failure_nature,
        "failure_message": row.failure_message,
        "checked_count": row.checked_count,
        "last_sequence": row.last_sequence,
        "last_hash": row.last_hash,
        "seal_count": row.seal_count,
        "external_status": row.external_status,
        "created_by_user_id": row.created_by_user_id,
        "created_by_key": row.created_by_key,
    }


def seal_json(row: OperationalLogSeal) -> dict:
    return {
        "id": row.id,
        "category": row.category,
        "seal_type": row.seal_type,
        "first_sequence": row.first_sequence,
        "last_sequence": row.last_sequence,
        "last_hash": row.last_hash,
        "record_count": row.record_count,
        "sealed_at": row.sealed_at.isoformat() if row.sealed_at else None,
        "external_status": row.external_status,
        "external_reference": row.external_reference,
        "external_error": row.external_error,
        "seal_hash": row.seal_hash,
        "created_by_user_id": row.created_by_user_id,
        "created_by_key": row.created_by_key,
    }


def _parse_iso_datetime(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def operational_integrity_status() -> dict:
    """Latest persisted integrity posture without running a new verification."""
    latest_run = latest_verification()
    latest_seals = (OperationalLogSeal.query
                    .order_by(OperationalLogSeal.id.desc())
                    .limit(50).all())
    anchor = operational_external_anchor_status()
    run_payload = (verification_json(latest_run)
                   if latest_run is not None else None)
    status = run_payload["status"] if run_payload else "unverified"
    return {
        "status": status,
        "first_failing_sequence": (run_payload or {}).get("first_failing_sequence"),
        "failure_nature": (run_payload or {}).get("failure_nature", ""),
        "failure_message": (run_payload or {}).get("failure_message", ""),
        "checked_count": (run_payload or {}).get("checked_count", 0),
        "last_sequence": (run_payload or {}).get("last_sequence"),
        "last_hash": (run_payload or {}).get("last_hash", ""),
        "seal_count": OperationalLogSeal.query.count(),
        "latest_verification": run_payload,
        "latest_seals": [seal_json(row) for row in latest_seals],
        "external_anchoring": {
            "configured": bool(anchor["configured"]),
            "status": anchor["status"],
            "message": anchor["message"],
        },
    }


def operational_integrity_display_status() -> dict:
    status = operational_integrity_status()
    latest = status.get("latest_verification")
    if latest:
        for field in ("started_at", "finished_at"):
            latest[field] = _parse_iso_datetime(latest.get(field))
    for row in status.get("latest_seals", []):
        row["sealed_at"] = _parse_iso_datetime(row.get("sealed_at"))
    return status


def process_due_operational_integrity(*, run_restore: bool = False,
                                      run_upgrade: bool = False) -> int:
    """Worker-tick daily/on-event operational-chain maintenance."""
    from . import settings as settings_mod

    actions = 0
    today = utcnow().date().isoformat()
    if run_restore:
        perform_operational_integrity_verification(trigger_source="restore")
        actions += 1
    if run_upgrade:
        perform_operational_integrity_verification(trigger_source="upgrade")
        actions += 1
    if settings_mod.get("operational_log_last_daily_seal_date", "") != today:
        try:
            seals = create_operational_log_seals(
                seal_type="daily", actor_key="scheduler", source="scheduler",
                commit=True)
        except Exception:
            db.session.rollback()
            seals = []
        if seals:
            settings_mod.set("operational_log_last_daily_seal_date", today)
            db.session.commit()
            actions += len(seals)
    if settings_mod.get("operational_log_last_scheduled_verification_date", "") != today:
        perform_operational_integrity_verification(trigger_source="scheduled")
        settings_mod.set("operational_log_last_scheduled_verification_date", today)
        db.session.commit()
        actions += 1
    return actions
