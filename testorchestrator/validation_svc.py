"""Validation-support services (GX-VAL).

This module owns the machine-readable evidence behind the validation pages:
system identity, installation checksum verification, canonical configuration
baselines/diffs, periodic review reports and restore evidence. The functions
are deliberately UI/API-neutral so browser and REST flows execute exactly the
same operation and write the same audit evidence.
"""
from __future__ import annotations

import enum
import hashlib
import json
import os
import platform
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, has_request_context
from flask_login import current_user
from sqlalchemy import func, text

from .audit_catalogue import canonical_event_code
from .audit_foundation import write_audit_record
from .extensions import db
from .models import (AuditEvent, AuditIntegrityRun, AuditReviewEntry,
                     AuditReview, AuditException, ElectronicSignature,
                     SystemAlarm, User, ValidationConfigurationBaseline,
                     ValidationConfigurationComparison,
                     ValidationInstallationCheck, ValidationPeriodicReport,
                     ValidationRestoreReport)

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


def canonical_json(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)


def content_hash(payload) -> str:
    if isinstance(payload, str):
        text_value = payload
    else:
        text_value = canonical_json(payload)
    return hashlib.sha256(text_value.encode("utf-8")).hexdigest()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    value = _aware(value)
    return value.isoformat() if value is not None else None


def _actor(actor_user=None) -> tuple[User | None, str]:
    if actor_user is not None:
        return actor_user, actor_user.username
    if has_request_context() and getattr(current_user, "is_authenticated", False):
        return current_user, current_user.username
    return None, "system"


def _audit_validation(actor_user, event_code: str, detail: str, *,
                      object_type: str, object_id: str,
                      outcome: str = "success", source: str | None = None,
                      reference: str = "", digest: str = "") -> AuditEvent:
    user, actor_key = _actor(actor_user)
    return write_audit_record(
        actor_key, event_code, detail, actor_user=user,
        event_code=event_code, object_type=object_type,
        object_id=str(object_id), outcome=outcome, source=source,
        content_reference=reference, content_hash=digest)


def release_metadata() -> dict:
    try:
        return dict(current_app.config.get("RELEASE_METADATA") or {})
    except RuntimeError:
        return {}


def database_information() -> dict:
    engine = db.engine
    dialect = engine.dialect.name
    version = "unknown"
    try:
        if dialect == "sqlite":
            version = db.session.execute(text("SELECT sqlite_version()")).scalar_one()
        elif dialect.startswith("postgres"):
            version = db.session.execute(text("SHOW server_version")).scalar_one()
        else:
            version = str(getattr(engine.dialect, "server_version_info", "") or "unknown")
    except Exception:
        db.session.rollback()
    return {"type": dialect, "version": str(version)}


def schema_revision() -> str:
    try:
        rows = db.session.execute(
            text("SELECT version_num FROM alembic_version")).scalars().all()
        return ",".join(sorted(str(row) for row in rows))
    except Exception:
        db.session.rollback()
        return ""


def enabled_modules() -> list[dict]:
    try:
        from .modules import MODULES, states
        state = states()
        return [
            {"id": module_id, "name": meta["name"],
             "enabled": bool(state.get(module_id))}
            for module_id, meta in MODULES.items()
        ]
    except Exception:
        return []


# Configuration-baseline scope. This is broader than the backup/restore core:
# it includes service, module, integration, audit and validation-relevant
# product configuration while excluding evidence/history and volatile runtime
# state. Secret payloads are never serialized — secret references carry only
# non-secret metadata.
CONFIGURATION_TABLES = (
    "settings",
    "users",
    "projects",
    "runners",
    "runtime_connections",
    "git_bindings",
    "suites",
    "suite_entries",
    "plans",
    "plan_entries",
    "releases",
    "release_items",
    "schedules",
    "artifact_stores",
    "ci_integrations",
    "collections",
    "collection_entries",
    "webhook_endpoints",
    "report_definitions",
    "report_schedules",
    "sso_providers",
    "secret_refs",
    "audit_reason_policies",
    "operational_log_retention_policies",
    "tm_module_settings",
    "tm_projects",
    "tm_project_members",
    "tm_keywords",
    "tm_platforms",
    "tm_custom_fields",
    "tm_custom_field_projects",
    "tm_text_templates",
    "tm_extensions",
    "tm_issue_tracker_connections",
    "tm_issue_tracker_project_mappings",
    "tm_repository_connections",
    "tm_repository_project_bindings",
    "tm_requirement_source_connections",
    "tm_requirement_source_bindings",
)

SENSITIVE_COLUMN_MARKERS = (
    "password", "secret", "token_hash", "encrypted", "credential",
    "private_key", "passphrase",
)
VOLATILE_COLUMNS = {
    "agent_version", "agent_capabilities", "health", "heartbeat_at",
    "last_seen_at", "last_error", "last_synced_sha", "last_run_at",
    "next_run_at", "discovered_sha", "discovery_status", "discovery_at",
    "discovery_error", "check_status", "check_error", "check_at",
    "detected_version", "last_diagnostic", "last_check_at", "probe_json",
    "readiness_state", "last_workspace", "session_version",
}


def _json_scalar(value):
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"__sha256__": hashlib.sha256(bytes(value)).hexdigest()}
    if isinstance(value, dict):
        return {str(key): _json_scalar(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_json_scalar(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _include_config_column(column) -> bool:
    name = column.name.lower()
    if name in VOLATILE_COLUMNS:
        return False
    return not any(marker in name for marker in SENSITIVE_COLUMN_MARKERS)


def _row_key(table, row: dict) -> str:
    primary = [column.name for column in table.primary_key.columns]
    if primary:
        return "|".join(str(row.get(name, "")) for name in primary)
    return canonical_json(row)


def configuration_snapshot() -> dict:
    """Canonical, secret-free configuration payload plus its stable hash."""
    tables = {}
    for table_name in CONFIGURATION_TABLES:
        table = db.metadata.tables.get(table_name)
        if table is None:
            continue
        columns = [column for column in table.columns
                   if _include_config_column(column)]
        rows = {}
        for result in db.session.execute(table.select()):
            raw = dict(result._mapping)
            row = {column.name: _json_scalar(raw.get(column.name))
                   for column in columns}
            rows[_row_key(table, raw)] = row
        if table_name == "settings":
            # Defaults are effective configuration even before a row has been
            # materialized. Include them so an upgrade/default-materialization
            # is not misreported as a brand-new operator value.
            try:
                from .settings import DEFAULTS
                for key, default in DEFAULTS.items():
                    rows.setdefault(key, {
                        "key": key,
                        "value": json.dumps(default, sort_keys=True),
                    })
            except Exception:
                pass
        tables[table_name] = {
            "columns": [column.name for column in columns],
            "rows": {key: rows[key] for key in sorted(rows)},
        }
    meta = release_metadata()
    payload = {
        "format_version": 1,
        "captured_at": _iso(utcnow()),
        "product_version": str(meta.get("version") or "dev"),
        "build": str(meta.get("build") or "dev"),
        "schema_revision": schema_revision(),
        "tables": tables,
    }
    # captured_at identifies the export instant but must not make two
    # identical configurations hash differently. Hash only the invariant body.
    hash_payload = dict(payload)
    hash_payload.pop("captured_at", None)
    payload["sha256"] = content_hash(hash_payload)
    return payload


def system_information() -> dict:
    snapshot = configuration_snapshot()
    meta = release_metadata()
    return {
        "product_version": str(meta.get("version") or "dev"),
        "build": str(meta.get("build") or "dev"),
        "source_revision": str(meta.get("source_rev") or meta.get("build") or ""),
        "built_at": str(meta.get("built_at") or ""),
        "database": database_information(),
        "schema_revision": schema_revision(),
        "runtime": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "platform": platform.platform(),
        },
        "modules": enabled_modules(),
        "configuration_baseline_hash": snapshot["sha256"],
    }


# ------------------------------------------------ installation verification

MANIFEST_NAME = "installation-manifest.json"
MAX_MANIFEST_BYTES = 16 * 1024 * 1024


def installation_root() -> Path:
    """Best-effort installed payload root used to resolve manifest paths."""
    configured = str(current_app.config.get("VALIDATION_INSTALL_ROOT") or "")
    if configured:
        return Path(configured).resolve()
    if getattr(sys, "frozen", False):
        # The release manifest uses archive/payload-root-relative paths. In a
        # frozen install toctl lives at <payload>/app/toctl; the embedded
        # <payload>/app/_internal/release directory is application data, not
        # the root against which docs/, tests/, scripts/ and app/ manifest
        # entries can be checked. Prefer an ancestor that actually carries
        # the generated manifest, then fall back to the structured app parent.
        executable = Path(sys.executable).resolve()
        for candidate in (executable.parent, *executable.parent.parents):
            if (candidate / "release" / MANIFEST_NAME).is_file():
                return candidate.resolve()
        if executable.parent.name == "app":
            return executable.parent.parent.resolve()
        return executable.parent.resolve()
    # Normal source/venv installation: testorchestrator/ sits at payload root.
    root = Path(current_app.root_path).resolve().parent
    if (root / "release").is_dir():
        return root
    return root


def installation_manifest_path() -> Path:
    configured = (os.environ.get("TO_INSTALLATION_MANIFEST") or
                  str(current_app.config.get("VALIDATION_INSTALL_MANIFEST") or ""))
    if configured:
        return Path(configured)
    root = installation_root()
    return root / "release" / MANIFEST_NAME


def _manifest_file_entries(manifest: dict) -> list[dict]:
    files = manifest.get("files")
    if isinstance(files, dict):
        return [{"path": path, **(entry if isinstance(entry, dict) else {})}
                for path, entry in files.items()]
    if isinstance(files, list):
        return [entry for entry in files if isinstance(entry, dict)]
    return []


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_manifest_relpath(value: str) -> Path | None:
    if not value or value.startswith(("/", "\\")) or "\x00" in value:
        return None
    path = Path(value)
    if any(part in ("", ".", "..") for part in path.parts):
        return None
    return path


def _read_installation_manifest(manifest_path: Path) -> tuple[list[dict], str]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"release manifest not found: {manifest_path}")
    if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("release manifest exceeds size bound")
    raw = manifest_path.read_bytes()
    manifest_sha = hashlib.sha256(raw).hexdigest()
    manifest = json.loads(raw.decode("utf-8"))
    entries = _manifest_file_entries(manifest)
    if not entries:
        raise ValueError("release manifest contains no file entries")
    return entries, manifest_sha


def _symlink_inside_root(target: Path, root: Path) -> bool:
    try:
        target.resolve(strict=True).relative_to(root)
    except (OSError, ValueError):
        return False
    return True


def _manifest_symlink_reason(target: Path, expected_link, root: Path) -> str:
    if expected_link is not None:
        if not target.is_symlink() or str(target.readlink()) != str(expected_link):
            return "symlink target changed"
        if not _symlink_inside_root(target, root):
            return "symlink escapes payload root"
    elif target.is_symlink():
        return "file replaced by symlink"
    return ""


def _verify_manifest_entry(root: Path, entry: dict) -> dict:
    raw_path = str(entry.get("path") or "")
    rel = _safe_manifest_relpath(raw_path)
    expected = str(entry.get("sha256") or "").lower()
    outcome = {"checked": 0, "mismatch": None, "missing": None}
    if rel is None or len(expected) != 64:
        outcome["mismatch"] = {"path": raw_path,
                               "reason": "invalid manifest entry"}
        return outcome

    target = root / rel
    try:
        link_reason = _manifest_symlink_reason(target, entry.get("link"), root)
        if link_reason:
            outcome["mismatch"] = {"path": str(rel), "reason": link_reason}
        elif not target.is_file():
            outcome["missing"] = str(rel)
        else:
            digest = _sha256_file(target)
            outcome["checked"] = 1
            if digest != expected:
                outcome["mismatch"] = {"path": str(rel), "expected": expected,
                                       "actual": digest}
    except OSError as exc:
        outcome["missing"] = f"{rel} ({exc.__class__.__name__})"
    return outcome


def _scan_manifest_entries(entries: list[dict], root: Path,
                           mismatches: list, missing: list) -> int:
    checked = 0
    for entry in entries:
        outcome = _verify_manifest_entry(root, entry)
        checked += outcome["checked"]
        if outcome["mismatch"] is not None:
            mismatches.append(outcome["mismatch"])
        if outcome["missing"] is not None:
            missing.append(outcome["missing"])
    return checked


def _installation_status(error: str, mismatches: list, missing: list) -> str:
    if error:
        return "error"
    if mismatches or missing:
        return "fail"
    return "pass"


def verify_installation(actor_user=None, *, source: str | None = None
                        ) -> ValidationInstallationCheck:
    """Verify installed files against the release manifest and audit the result.

    The result row and audit record share one transaction. ``pass`` means every
    manifest file exists and matches exactly; extra operator/log/data files are
    intentionally outside the installed payload manifest and do not affect it.
    """
    started = utcnow()
    manifest_path = installation_manifest_path()
    checked = 0
    mismatches, missing = [], []
    error = ""
    manifest_sha = ""
    details = {"mismatches": mismatches, "missing": missing,
               "extra_files_ignored": True}
    try:
        entries, manifest_sha = _read_installation_manifest(manifest_path)
        checked = _scan_manifest_entries(
            entries, installation_root().resolve(), mismatches, missing)
    except Exception as exc:
        error = str(exc)[:1000]
    finished = utcnow()
    status = _installation_status(error, mismatches, missing)
    details.update({
        "manifest_path": str(manifest_path),
        "checked_count": checked,
        "mismatch_count": len(mismatches),
        "missing_count": len(missing),
        "error": error,
    })
    user, actor_key = _actor(actor_user)
    row = ValidationInstallationCheck(
        id=uuid.uuid4().hex, started_at=started, finished_at=finished,
        status=status, manifest_path=str(manifest_path)[:512],
        manifest_sha256=manifest_sha, checked_count=checked,
        mismatch_count=len(mismatches), missing_count=len(missing),
        error=error, details_json=json.dumps(details, sort_keys=True),
        actor_user_id=getattr(user, "id", None),
        actor_key=actor_key, source=source or "system",
        created_at=finished)
    db.session.add(row)
    db.session.flush()
    detail = (f"installation verification {status}; checked {checked}; "
              f"missing {len(missing)}; mismatched {len(mismatches)}")
    if error:
        detail += f"; {error}"
    _audit_validation(
        actor_user, "validation.installation_verified", detail,
        object_type="validation_installation_check", object_id=row.id,
        outcome="success" if status == "pass" else "failed", source=source,
        reference=f"validation-installation-check:{row.id}",
        digest=content_hash(details))
    db.session.commit()
    return row


def installation_check_json(row: ValidationInstallationCheck) -> dict:
    try:
        details = json.loads(row.details_json or "{}")
    except ValueError:
        details = {}
    return {
        "id": row.id,
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "status": row.status,
        "manifest_path": row.manifest_path,
        "manifest_sha256": row.manifest_sha256,
        "checked_count": row.checked_count,
        "mismatch_count": row.mismatch_count,
        "missing_count": row.missing_count,
        "error": row.error,
        "details": details,
        "actor_key": row.actor_key,
        "source": row.source,
    }


# ---------------------------------------------------- configuration baselines

def create_configuration_baseline(actor_user=None, *, name: str = "",
                                    source: str | None = None
                                    ) -> ValidationConfigurationBaseline:
    snapshot = configuration_snapshot()
    meta = release_metadata()
    user, actor_key = _actor(actor_user)
    row = ValidationConfigurationBaseline(
        id=uuid.uuid4().hex, name=(name or "").strip()[:128],
        created_at=utcnow(), created_by_user_id=getattr(user, "id", None),
        created_by_key=actor_key,
        product_version=str(meta.get("version") or "dev")[:64],
        build=str(meta.get("build") or "dev")[:128],
        content_hash=snapshot["sha256"],
        content_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True))
    db.session.add(row)
    db.session.flush()
    _audit_validation(
        actor_user, "validation.configuration_baseline_exported",
        f"configuration baseline exported ({row.content_hash[:12]})",
        object_type="validation_configuration_baseline", object_id=row.id,
        source=source, reference=f"validation-configuration-baseline:{row.id}",
        digest=row.content_hash)
    db.session.commit()
    return row


def baseline_content(row: ValidationConfigurationBaseline) -> dict:
    return json.loads(row.content_json or "{}")


def _flatten_configuration(content: dict) -> dict:
    flat = {}
    for table_name, table in sorted((content.get("tables") or {}).items()):
        rows = table.get("rows") or {}
        for row_key, row in sorted(rows.items()):
            for field, value in sorted((row or {}).items()):
                flat[(table_name, row_key, field)] = value
    return flat


def configuration_differences(before: dict, current: dict) -> list[dict]:
    old_flat = _flatten_configuration(before)
    new_flat = _flatten_configuration(current)
    differences = []
    for key in sorted(set(old_flat) | set(new_flat)):
        old = old_flat.get(key)
        new = new_flat.get(key)
        if key not in old_flat:
            kind = "added"
        elif key not in new_flat:
            kind = "removed"
        else:
            kind = "changed"
        if old != new or kind != "changed":
            table, row_key, field = key
            differences.append({
                "table": table, "row": row_key, "field": field,
                "change": kind, "baseline": old if key in old_flat else None,
                "current": new if key in new_flat else None,
            })
    return differences


def compare_configuration_baseline(baseline: ValidationConfigurationBaseline | None,
                                   baseline_payload: dict | None = None,
                                   actor_user=None, *, label: str = "",
                                   source: str | None = None
                                   ) -> ValidationConfigurationComparison:
    if baseline is not None:
        baseline_payload = baseline_content(baseline)
        baseline_name = baseline.name or baseline.id
        baseline_id = baseline.id
    else:
        baseline_payload = baseline_payload or {}
        baseline_name = (label or "uploaded baseline")[:128]
        baseline_id = None
    current = configuration_snapshot()
    differences = configuration_differences(baseline_payload, current)
    baseline_hash = str(baseline_payload.get("sha256") or
                        content_hash({k: v for k, v in baseline_payload.items()
                                      if k != "sha256"}))
    user, actor_key = _actor(actor_user)
    report = {
        "format_version": 1,
        "baseline_name": baseline_name,
        "baseline_hash": baseline_hash,
        "current_hash": current["sha256"],
        "compared_at": _iso(utcnow()),
        "difference_count": len(differences),
        "differences": differences,
    }
    row = ValidationConfigurationComparison(
        id=uuid.uuid4().hex, baseline_id=baseline_id,
        baseline_name=baseline_name, baseline_hash=baseline_hash,
        current_hash=current["sha256"], compared_at=utcnow(),
        actor_user_id=getattr(user, "id", None), actor_key=actor_key,
        difference_count=len(differences),
        differences_json=json.dumps(differences, ensure_ascii=False, sort_keys=True),
        report_hash=content_hash(report))
    db.session.add(row)
    db.session.flush()
    _audit_validation(
        actor_user, "validation.configuration_baseline_compared",
        f"configuration comparison completed; differences {len(differences)}",
        object_type="validation_configuration_comparison", object_id=row.id,
        outcome="success", source=source,
        reference=f"validation-configuration-comparison:{row.id}",
        digest=row.report_hash)
    db.session.commit()
    return row


def baseline_json(row: ValidationConfigurationBaseline) -> dict:
    return {
        "id": row.id, "name": row.name, "created_at": _iso(row.created_at),
        "created_by_key": row.created_by_key,
        "product_version": row.product_version, "build": row.build,
        "content_hash": row.content_hash,
    }


def comparison_json(row: ValidationConfigurationComparison,
                    *, include_differences: bool = True) -> dict:
    payload = {
        "id": row.id, "baseline_id": row.baseline_id,
        "baseline_name": row.baseline_name,
        "baseline_hash": row.baseline_hash,
        "current_hash": row.current_hash,
        "compared_at": _iso(row.compared_at),
        "actor_key": row.actor_key,
        "difference_count": row.difference_count,
        "report_hash": row.report_hash,
    }
    if include_differences:
        try:
            payload["differences"] = json.loads(row.differences_json or "[]")
        except ValueError:
            payload["differences"] = []
    return payload


# --------------------------------------------------------- periodic reports

def _audit_event_summary(row: AuditEvent) -> dict:
    return {
        "id": row.id, "sequence": row.sequence_no,
        "occurred_at": _iso(row.occurred_at), "actor": row.actor_key or row.username,
        "event_code": row.event_code or row.event,
        "object_type": row.object_type, "object_id": row.object_id,
        "outcome": row.outcome, "detail": row.detail_full or row.detail,
    }



def periodic_report_content(period_start: datetime, period_end: datetime) -> dict:
    start, end = _aware(period_start), _aware(period_end)
    events_in_period = AuditEvent.query.filter(
        AuditEvent.occurred_at >= start, AuditEvent.occurred_at < end)
    epoch = datetime.min.replace(tzinfo=UTC)

    def report_event_code(row: AuditEvent) -> str:
        # Pre-chain rows intentionally keep a blank immutable event_code.
        # Classify their legacy key for report selection without rewriting
        # the row or presenting the inferred value as stored chain content.
        return row.event_code or canonical_event_code(row.event)

    def classified_period_events(query):
        rows = sorted(
            query.all(),
            key=lambda row: (row.sequence_no is not None,
                             row.sequence_no or 0,
                             _aware(row.occurred_at) or epoch,
                             row.id or 0))
        return [(row, report_event_code(row)) for row in rows]

    user_candidates = classified_period_events(events_in_period.filter(db.or_(
        AuditEvent.event_code.like("user.%"),
        AuditEvent.event.like("user.%"),
        AuditEvent.event.like("tm.member.%"))))
    user_events = [_audit_event_summary(row) for row, code in user_candidates
                   if code.startswith("user.")]

    # The broad legacy-key prefilter keeps the report scalable (it does not
    # scan every audit row into memory); canonical_event_code then applies
    # the exact fixed classifier before a row is treated as configuration.
    legacy_config_key = db.or_(
        AuditEvent.event.like("settings.%"),
        AuditEvent.event.like("module.%"),
        AuditEvent.event.like("network.%"),
        AuditEvent.event.like("database.%"),
        AuditEvent.event.like("capture_policy.%"),
        AuditEvent.event.like("artifact_store.%"),
        AuditEvent.event.contains("config"),
        AuditEvent.event.contains("secret"),
        AuditEvent.event.contains("credential"),
        AuditEvent.event.contains("storage"),
        AuditEvent.event.contains("retention"))
    config_candidates = classified_period_events(events_in_period.filter(db.or_(
        AuditEvent.event_code.like("settings.%"),
        AuditEvent.event_code == "audit.configuration_changed",
        legacy_config_key)))
    config_events = [_audit_event_summary(row) for row, code in config_candidates
                     if code.startswith("settings.")
                     or code == "audit.configuration_changed"]

    backup_candidates = classified_period_events(events_in_period.filter(db.or_(
        AuditEvent.event_code.in_(("system.backup_created", "system.backup_restored")),
        AuditEvent.event.like("backup.%"))))
    backup_events = [_audit_event_summary(row) for row, code in backup_candidates
                     if code in ("system.backup_created", "system.backup_restored")]

    signature_counts = dict(
        (meaning or "", count) for meaning, count in db.session.query(
            ElectronicSignature.meaning, func.count(ElectronicSignature.id))
        .filter(ElectronicSignature.signed_at >= start,
                ElectronicSignature.signed_at < end)
        .group_by(ElectronicSignature.meaning).all())

    total_events = events_in_period.count()
    reviewed_count = db.session.query(func.count(AuditReviewEntry.audit_event_id)) \
        .join(AuditEvent, AuditEvent.id == AuditReviewEntry.audit_event_id) \
        .filter(AuditEvent.occurred_at >= start, AuditEvent.occurred_at < end) \
        .scalar() or 0
    reviews = AuditReview.query.filter(
        AuditReview.created_at >= start, AuditReview.created_at < end).all()
    coverage = {
        "audit_events_in_period": total_events,
        "events_covered_by_review": int(reviewed_count),
        "coverage_percent": round((reviewed_count * 100.0 / total_events), 2)
                            if total_events else 100.0,
        "reviews_created": len(reviews),
        "reviews_completed": sum(1 for row in reviews if row.status == "completed"),
    }

    audit_integrity_runs = [{
        "id": row.id, "chain": "audit", "trigger_source": row.trigger_source,
        "started_at": _iso(row.started_at), "finished_at": _iso(row.finished_at),
        "status": row.status, "checked_count": row.checked_count,
        "first_failing_sequence": row.first_failing_sequence,
        "failure_nature": row.failure_nature,
    } for row in AuditIntegrityRun.query.filter(
        AuditIntegrityRun.started_at >= start,
        AuditIntegrityRun.started_at < end)
        .order_by(AuditIntegrityRun.started_at).all()]
    from .logs import OperationalLogIntegrityRun
    operational_integrity_runs = [{
        "id": row.id, "chain": "operational_log",
        "trigger_source": row.trigger_source,
        "started_at": _iso(row.started_at), "finished_at": _iso(row.finished_at),
        "status": row.status, "checked_count": row.checked_count,
        "first_failing_sequence": row.first_failing_sequence,
        "failure_nature": row.failure_nature,
    } for row in OperationalLogIntegrityRun.query.filter(
        OperationalLogIntegrityRun.started_at >= start,
        OperationalLogIntegrityRun.started_at < end)
        .order_by(OperationalLogIntegrityRun.started_at).all()]
    integrity_runs = sorted(
        audit_integrity_runs + operational_integrity_runs,
        key=lambda row: (row["started_at"] or "", row["chain"], row["id"]))

    alarms = [{
        "id": row.id, "condition": row.condition, "source_key": row.source_key,
        "state": row.state, "message": row.message,
        "first_raised_at": _iso(row.first_raised_at),
        "last_raised_at": _iso(row.last_raised_at),
        "occurrence_count": row.occurrence_count,
        "acknowledged_by": row.acknowledged_by_key,
        "acknowledged_at": _iso(row.acknowledged_at),
        "acknowledgement_comment": row.acknowledgement_comment,
        "resolved_at": _iso(row.resolved_at),
    } for row in SystemAlarm.query.filter(
        SystemAlarm.first_raised_at < end,
        db.or_(SystemAlarm.resolved_at.is_(None),
               SystemAlarm.resolved_at >= start))
        .order_by(SystemAlarm.first_raised_at).all()]

    open_exceptions = [{
        "id": row.id, "audit_event_id": row.audit_event_id,
        "review_id": row.review_id, "comment": row.comment,
        "owner": row.owner_username, "flagged_by": row.flagged_by,
        "flagged_at": _iso(row.flagged_at),
    } for row in AuditException.query.filter_by(status="open")
        .order_by(AuditException.flagged_at).all()]

    users_and_roles = [{
        "id": row.id, "username": row.username,
        "display_name": row.display_name or row.username,
        "role": getattr(row.role, "value", row.role),
        "active": bool(row.is_active),
        "tm_access": bool(row.tm_access), "to_access": bool(row.to_access),
        "tm_role": getattr(row.tm_role, "value", row.tm_role),
    } for row in User.query.order_by(User.username).all()]

    return {
        "format_version": 1,
        "period_start": _iso(start), "period_end": _iso(end),
        "generated_at": _iso(utcnow()),
        "system": system_information(),
        "users_and_roles": users_and_roles,
        "users_roles_and_access_changes": user_events,
        "configuration_changes": config_events,
        "electronic_signature_counts": signature_counts,
        "audit_review_coverage": coverage,
        "integrity_verification_history": integrity_runs,
        "alarms_and_resolution": alarms,
        "backup_restore_events": backup_events,
        "open_exceptions": open_exceptions,
    }


def generate_periodic_report(period_start: datetime, period_end: datetime,
                             actor_user=None, *, source: str | None = None
                             ) -> ValidationPeriodicReport:
    start, end = _aware(period_start), _aware(period_end)
    if start is None or end is None or end <= start:
        raise ValueError("period end must be after period start")
    content = periodic_report_content(start, end)
    digest = content_hash({k: v for k, v in content.items()
                           if k != "generated_at"})
    user, actor_key = _actor(actor_user)
    row = ValidationPeriodicReport(
        id=uuid.uuid4().hex, period_start=start, period_end=end,
        generated_at=utcnow(), generated_by_user_id=getattr(user, "id", None),
        generated_by_key=actor_key,
        content_json=json.dumps(content, ensure_ascii=False, sort_keys=True),
        content_hash=digest)
    db.session.add(row)
    db.session.flush()
    _audit_validation(
        actor_user, "validation.periodic_review_generated",
        f"periodic validation review report generated for {_iso(start)}..{_iso(end)}",
        object_type="validation_periodic_report", object_id=row.id,
        source=source, reference=f"validation-periodic-report:{row.id}",
        digest=digest)
    db.session.commit()
    return row


def periodic_report_json(row: ValidationPeriodicReport,
                         *, include_content: bool = False) -> dict:
    payload = {
        "id": row.id, "period_start": _iso(row.period_start),
        "period_end": _iso(row.period_end),
        "generated_at": _iso(row.generated_at),
        "generated_by_key": row.generated_by_key,
        "content_hash": row.content_hash,
    }
    if include_content:
        payload["content"] = json.loads(row.content_json or "{}")
    return payload


# ------------------------------------------------------------ restore report

def create_restore_report(payload: dict, report: dict, mode: str,
                          actor: str, restore_event: AuditEvent | None = None
                          ) -> ValidationRestoreReport:
    """Persist immutable restore facts immediately after a successful restore."""
    manifest = payload.get("manifest") or {}
    user = User.query.filter_by(username=actor).first() if actor else None
    now = utcnow()
    content = {
        "format_version": 1,
        "mode": mode,
        "actor": actor,
        "restored_at": _iso(now),
        "backup_created_at": str(manifest.get("created_utc") or ""),
        "backup_app_version": str(manifest.get("app_version") or ""),
        "backup_db_revision": str(manifest.get("db_revision") or ""),
        "sections": report.get("restored") or {},
        "skipped": report.get("skipped") or [],
        "attention": report.get("attention") or [],
        "verification": {"status": "pending"},
    }
    row = ValidationRestoreReport(
        id=uuid.uuid4().hex,
        restore_audit_event_id=getattr(restore_event, "id", None),
        mode=(mode or "")[:16], actor_user_id=getattr(user, "id", None),
        actor_key=(actor or "system")[:64], restored_at=now,
        backup_created_at=content["backup_created_at"][:64],
        backup_app_version=content["backup_app_version"][:64],
        backup_db_revision=content["backup_db_revision"][:128],
        sections_json=json.dumps(content["sections"], sort_keys=True),
        skipped_json=json.dumps(content["skipped"], sort_keys=True),
        attention_json=json.dumps(content["attention"], sort_keys=True),
        verification_run_id="", verification_status="pending",
        verification_message="", status="pending",
        content_hash="0" * 64, created_at=now,
        updated_at=now)
    canonical = dict(restore_report_content(row))
    canonical.pop("content_hash", None)
    row.content_hash = content_hash(canonical)
    db.session.add(row)
    db.session.flush()
    _audit_validation(
        user, "validation.restore_report_created",
        "restore evidence report created; post-restore verification pending",
        object_type="validation_restore_report", object_id=row.id,
        reference=f"validation-restore-report:{row.id}",
        digest=row.content_hash)
    return row


def update_restore_report_verification(run: AuditIntegrityRun) -> None:
    """Attach one terminal post-restore verification to every pending report.

    Normally exactly one report is pending. If two restores happen before the
    background scheduler obtains a worker slot, the same later whole-chain
    verification is valid evidence for both restore events because it covers
    the continuous chain containing both of them.
    """
    rows = (ValidationRestoreReport.query
            .filter_by(verification_status="pending")
            .order_by(ValidationRestoreReport.restored_at)
            .all())
    if not rows or run is None:
        return
    for row in rows:
        row.verification_run_id = run.id
        row.verification_status = run.status
        row.verification_finished_at = run.finished_at
        row.verification_message = (
            f"checked {run.checked_count}; status {run.status}"
            + (f"; first failing sequence {run.first_failing_sequence}: "
               f"{run.failure_nature}" if run.status != "verified" else ""))[:1000]
        row.status = "pass" if run.status == "verified" else "attention"
        row.updated_at = utcnow()
        content = dict(restore_report_content(row))
        content.pop("content_hash", None)
        row.content_hash = content_hash(content)
    db.session.flush()


def restore_report_content(row: ValidationRestoreReport) -> dict:
    def load(name):
        try:
            return json.loads(getattr(row, name) or ("{}" if name.endswith("sections_json") else "[]"))
        except ValueError:
            return {} if name.endswith("sections_json") else []
    return {
        "format_version": 1,
        "id": row.id,
        "restore_audit_event_id": row.restore_audit_event_id,
        "mode": row.mode,
        "actor": row.actor_key,
        "restored_at": _iso(row.restored_at),
        "backup_created_at": row.backup_created_at,
        "backup_app_version": row.backup_app_version,
        "backup_db_revision": row.backup_db_revision,
        "sections": load("sections_json"),
        "skipped": load("skipped_json"),
        "attention": load("attention_json"),
        "verification": {
            "run_id": row.verification_run_id,
            "status": row.verification_status,
            "finished_at": _iso(row.verification_finished_at),
            "message": row.verification_message,
        },
        "status": row.status,
        "content_hash": row.content_hash,
    }


def validation_pack_index() -> list[dict]:
    """Static validation-pack documents exposed by the product."""
    return [
        {"path": "docs/validation-pack/README.md",
         "title": "Validation pack guide"},
        {"path": "CHANGELOG.md",
         "title": "Release notes"},
        {"path": "docs/tm/TestManagement_Functional_Specification.md",
         "title": "Functional specification"},
        {"path": "docs/tm/TestManagement_Specification_Delta_3.md",
         "title": "Audit, log, signature and validation specification"},
        {"path": "docs/tm/DELTA3-ACCEPTANCE-MATRIX.md",
         "title": "Final acceptance evidence matrix"},
        {"path": "docs/tm/evidence/delta3-scale-performance.json",
         "title": "Measured audit scale and migration evidence"},
        {"path": "docs/validation-pack/intended-use.md",
         "title": "Intended use and operational environment"},
        {"path": "docs/validation-pack/risk-assessment.md",
         "title": "Risk assessment"},
        {"path": "docs/validation-pack/operational-verification.md",
         "title": "Installation and operational verification"},
        {"path": "docs/validation-pack/traceability-matrix.md",
         "title": "Requirement traceability matrix"},
        {"path": "docs/validation-pack/release-notes-impact.md",
         "title": "Release notes and change-impact classification"},
        {"path": "docs/validation-pack/known-issues.md",
         "title": "Known issues"},
        {"path": "docs/validation-pack/third-party-components.md",
         "title": "Third-party components"},
        {"path": "docs/validation-pack/supplier-statement.md",
         "title": "Supplier statement"},
        {"path": "docs/validation-pack/alcoa-plus.md",
         "title": "One-page ALCOA+ mapping"},
    ]
