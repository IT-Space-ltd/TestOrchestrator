"""Storage-destination integration for Test Management files (delta D19).

TM metadata rows stay in the TM schema, while file bytes are written only
through the existing Test Orchestrator storage backends.  ``local`` is the
product-data-directory default pseudo-destination; every other destination
identifier is an existing ``ArtifactStore`` row that was defined and tested
in the Orchestrator storage UI.  Secrets remain referenced by that row —
this module never handles credential values directly.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import tempfile
import time
from contextlib import closing
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..storage import (StoreError, backend_for, portable_object_key,
                       run_bounded)
from .models import tm_set_setting, tm_setting

LOCAL_DESTINATION = "local"
DATABASE_DESTINATION = "database"
PURPOSE_ATTACHMENT = "attachment"
PURPOSE_DOCUMENT = "document"
PURPOSE_BASELINE = "baseline"
ALL_SOURCES = "*"


class TMStorageError(RuntimeError):
    """Configured TM storage cannot be read or written right now."""


def purpose_for_object_kind(object_kind: str) -> str:
    if object_kind == PURPOSE_BASELINE:
        return PURPOSE_BASELINE
    if object_kind == PURPOSE_DOCUMENT:
        return PURPOSE_DOCUMENT
    return PURPOSE_ATTACHMENT


class TMStorageObjectMissing(FileNotFoundError):
    """The destination is reachable enough to determine the object is absent."""


def local_root(purpose: str) -> Path:
    if purpose == PURPOSE_DOCUMENT:
        name = "tm_generated_documents"
    elif purpose == PURPOSE_BASELINE:
        name = "tm_baselines"
    else:
        name = "tm_attachments"
    return Path(current_app.instance_path).resolve() / name


def configured_destination(purpose: str) -> str:
    """Effective system-wide destination id for one file purpose."""
    if purpose == PURPOSE_BASELINE:
        return ((tm_setting("baseline.storage_destination",
                            DATABASE_DESTINATION) or DATABASE_DESTINATION)
                .strip() or DATABASE_DESTINATION)
    attachments = (tm_setting("attachment.storage_destination",
                              LOCAL_DESTINATION) or LOCAL_DESTINATION).strip()
    if purpose == PURPOSE_DOCUMENT:
        return ((tm_setting("document.storage_destination", "") or "").strip()
                or attachments)
    return attachments or LOCAL_DESTINATION


def destination_store(destination_id: str):
    from ..execution import ArtifactStore
    if not destination_id or destination_id == LOCAL_DESTINATION:
        return None
    return db.session.get(ArtifactStore, destination_id)


def destination_label(destination_id: str) -> str:
    if not destination_id or destination_id == LOCAL_DESTINATION:
        return "Local product data directory"
    store = destination_store(destination_id)
    if store is None:
        return f"Missing destination {destination_id[:8]}"
    return f"{store.name} ({store.kind})"


def destination_error(destination_id: str, purpose: str, action: str,
                      exc) -> TMStorageError:
    label = destination_label(destination_id)
    return TMStorageError(
        f"The configured Arktos Drumlin {purpose} storage destination "
        f"{label!r} is unavailable while {action}: {exc}")


def selectable_destinations() -> list[dict]:
    """Defined and successfully tested destinations an administrator may
    select. Retired or never-probed rows are intentionally not selectable
    for new TM writes, although historical files remain readable through
    their recorded destination id."""
    from ..execution import ArtifactStore
    rows = [{
        "id": LOCAL_DESTINATION,
        "label": "Local product data directory (default)",
        "kind": "local", "project": "system", "validated_at": None,
        "last_error": "", "selectable": True,
    }]
    stores = ArtifactStore.query.order_by(
        ArtifactStore.project_id, ArtifactStore.name).all()
    for store in stores:
        rows.append({
            "id": store.id,
            "label": store.name,
            "kind": store.kind,
            "project": store.project_id,
            "validated_at": store.validated_at,
            "last_error": store.last_error,
            "selectable": bool(store.validated_at) and not store.retired,
        })
    return rows


def validate_destination_choice(destination_id: str) -> str:
    destination_id = (destination_id or LOCAL_DESTINATION).strip()
    if destination_id == LOCAL_DESTINATION:
        return ""
    store = destination_store(destination_id)
    if store is None:
        return "Choose an existing storage destination."
    if store.retired:
        return "Retired storage destinations cannot receive new files."
    if store.validated_at is None:
        return "The destination must pass its existing connection test before it can be selected."
    return ""


def validate_baseline_destination_choice(destination_id: str) -> str:
    """BSL-07 accepts the primary database plus normal object destinations."""
    destination_id = (destination_id or DATABASE_DESTINATION).strip()
    if destination_id == DATABASE_DESTINATION:
        return ""
    return validate_destination_choice(destination_id)


def backend_for_destination(destination_id: str, purpose: str):
    """Materialize the shared backend. The local default reuses the same
    filesystem backend implementation as Orchestrator evidence rather than
    implementing a parallel TM storage engine."""
    from ..storage import _FSStore  # shared implementation, not TM-owned
    destination_id = (destination_id or LOCAL_DESTINATION).strip()
    try:
        if destination_id == LOCAL_DESTINATION:
            return _FSStore(local_root(purpose))
        store = destination_store(destination_id)
        if store is None:
            raise StoreError("destination no longer exists")
        return backend_for(store)
    except Exception as exc:
        raise destination_error(destination_id, purpose, "connecting", exc) from exc


def _call_destination(destination_id: str, purpose: str, action: str, fn):
    backend = backend_for_destination(destination_id, purpose)
    try:
        return run_bounded(lambda: fn(backend)), backend
    except FileNotFoundError as exc:
        raise TMStorageObjectMissing(str(exc)) from exc
    except Exception as exc:
        response = getattr(exc, "response", {})
        code = str(response.get("Error", {}).get("Code", ""))
        if code in {"NoSuchKey", "404", "NotFound"}:
            raise TMStorageObjectMissing(str(exc)) from exc
        raise destination_error(destination_id, purpose, action, exc) from exc


def assert_writable_destination(destination_id: str) -> None:
    """Writes never go to retired, deleted or no-longer-tested stores even
    when that destination was selected earlier. Reads deliberately do not
    use this check so historical files remain retrievable."""
    error = validate_destination_choice(destination_id)
    if error:
        raise TMStorageError(error)


def put_file(src: Path, key: str, destination_id: str, purpose: str) -> str:
    """Store one already materialized file without a silent fallback."""
    assert_writable_destination(destination_id)
    result, _backend = _call_destination(
        destination_id, purpose, "writing",
        lambda backend: backend.put(src, key))
    return result


def open_object(row, purpose: str):
    destination_id = getattr(row, "storage_destination", "") or LOCAL_DESTINATION
    ref = getattr(row, "storage_path", "") or ""
    if not ref:
        raise TMStorageError("the file record has no storage reference")
    result, _backend = _call_destination(
        destination_id, purpose, "reading",
        lambda backend: backend.open(ref))
    return result


def delete_object(row, purpose: str) -> bool:
    destination_id = getattr(row, "storage_destination", "") or LOCAL_DESTINATION
    ref = getattr(row, "storage_path", "") or ""
    if not ref:
        return False
    result, _backend = _call_destination(
        destination_id, purpose, "deleting",
        lambda backend: backend.delete(ref))
    return bool(result)


def object_exists(row, purpose: str) -> bool:
    """Return whether the object can be opened. Zero-byte files are valid
    objects, so this must not confuse a clean EOF with absence; backends
    raise while opening when the object is missing."""
    stream = open_object(row, purpose)
    try:
        return True
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _hash_stream(stream, expected_size=None) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with closing(stream):
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    if expected_size is not None and size != expected_size:
        raise TMStorageError(
            f"read-back size mismatch ({size} != {expected_size})")
    return digest.hexdigest(), size


def verify_backend_object(backend, ref: str, checksum: str,
                          size_bytes: int | None = None) -> None:
    try:
        stream = backend.open(ref)
        digest, _size = _hash_stream(stream, size_bytes)
    except TMStorageError:
        raise
    except Exception as exc:
        raise TMStorageError(f"read-back verification failed: {exc}") from exc
    if digest != checksum:
        raise TMStorageError("read-back checksum mismatch")


TM_STORAGE_TEMP_MAX_AGE_S = 3600.0
TM_STORAGE_TEMP_PRUNE_INTERVAL_S = 300.0
TM_STORAGE_TEMP_PRUNE_BATCH = 100
_last_storage_temp_prune_monotonic = None


def prune_storage_temp_files(tmpdir: Path, now=None,
                             limit: int = TM_STORAGE_TEMP_PRUNE_BATCH) -> int:
    now = time.time() if now is None else now
    removed = 0
    try:
        for path in tmpdir.iterdir():
            if removed >= limit:
                break
            if not path.name.startswith(".tm-storage-"):
                continue
            try:
                if path.stat().st_mtime >= now - TM_STORAGE_TEMP_MAX_AGE_S:
                    continue
                path.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
    except OSError:
        pass
    return removed


def prune_storage_temp_files_periodically(tmpdir: Path) -> int:
    global _last_storage_temp_prune_monotonic
    now_monotonic = time.monotonic()
    if (_last_storage_temp_prune_monotonic is not None
            and now_monotonic - _last_storage_temp_prune_monotonic
            < TM_STORAGE_TEMP_PRUNE_INTERVAL_S):
        return 0
    _last_storage_temp_prune_monotonic = now_monotonic
    return prune_storage_temp_files(tmpdir)


def stream_to_temp(stream, expected_checksum: str = "") -> tuple[Path, int, str]:
    """Copy a stream to an instance-local temporary file in bounded chunks."""
    tmpdir = Path(current_app.instance_path).resolve() / "tm_storage_tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    prune_storage_temp_files_periodically(tmpdir)
    fd, name = tempfile.mkstemp(prefix=".tm-storage-", dir=tmpdir)
    path = Path(name)
    digest = hashlib.sha256()
    size = 0
    try:
        try:
            out = os.fdopen(fd, "wb")
        except Exception:
            os.close(fd)
            raise
        with out, closing(stream):
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        checksum = digest.hexdigest()
        if expected_checksum and checksum != expected_checksum:
            raise TMStorageError("source checksum mismatch; copy refused")
        return path, size, checksum
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def copy_stream_to_destination(stream, key: str, destination_id: str,
                               purpose: str, expected_checksum: str = ""):
    """Stream bytes through a bounded temporary file into a destination,
    then verify the stored object by checksum. Returns ref/size/checksum."""
    tmp = None
    try:
        tmp, size, checksum = stream_to_temp(stream, expected_checksum)
        assert_writable_destination(destination_id)
        backend = backend_for_destination(destination_id, purpose)
        try:
            ref = run_bounded(lambda: backend.put(tmp, key))
        except Exception as exc:
            raise destination_error(destination_id, purpose, "writing", exc) from exc
        try:
            verify_backend_object(backend, ref, checksum, size)
        except Exception:
            try:
                backend.delete(ref)
            except Exception:
                pass
            raise
        return ref, size, checksum
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def copy_attachment_file(source, target_project_id: str, new_attachment_id: str):
    """Create an independent copy of one attachment at the currently
    configured attachment destination. Same-destination copies use backend
    server-side copy when available; cross-destination copies stream in
    bounded chunks. The copied bytes are checksum-verified either way."""
    target_destination = configured_destination(PURPOSE_ATTACHMENT)
    assert_writable_destination(target_destination)
    key = non_guessable_key(target_project_id, new_attachment_id)
    source_destination = getattr(source, "storage_destination", "") or LOCAL_DESTINATION
    checksum = source.checksum_sha256
    if source_destination == target_destination:
        backend = backend_for_destination(target_destination, PURPOSE_ATTACHMENT)
        copier = getattr(backend, "copy", None)
        if copier is not None:
            try:
                ref = run_bounded(lambda: copier(source.storage_path, key))
                verify_backend_object(backend, ref, checksum, source.size_bytes)
                return ref, target_destination
            except Exception as exc:
                raise destination_error(
                    target_destination, PURPOSE_ATTACHMENT, "copying", exc) from exc
    stream = open_object(source, PURPOSE_ATTACHMENT)
    ref, size, copied_checksum = copy_stream_to_destination(
        stream, key, target_destination, PURPOSE_ATTACHMENT, checksum)
    if size != source.size_bytes or copied_checksum != checksum:
        raise TMStorageError("copied attachment metadata does not match the source")
    return ref, target_destination


def probe_destination(destination_id: str, purpose: str) -> tuple[bool, str]:
    try:
        backend = backend_for_destination(destination_id, purpose)
        return run_bounded(backend.probe)
    except Exception as exc:
        return False, str(exc)


def record_storage_failure(action: str, destination_id: str, purpose: str,
                           exc) -> None:
    """Operational-log/health persistence for STO-06. This is deliberately
    best-effort: logging must never replace the user-facing storage error."""
    message = str(exc)[:420]
    try:
        tm_set_setting("storage.last_error",
                       f"{purpose}/{destination_id}/{action}: {message}")
        db.session.commit()
    except Exception:
        db.session.rollback()
    try:
        from ..logs import emit as emit_operational
        emit_operational(
            "tm.storage",
            f"{purpose} storage {action} failed on {destination_label(destination_id)}: {message}",
            severity="error", category="storage")
    except Exception:
        pass


def configured_storage_health(probe: bool = False) -> list[dict]:
    """Health rows for the effective attachment/document/baseline destinations."""
    rows = []
    seen = set()
    purposes = (PURPOSE_ATTACHMENT, PURPOSE_DOCUMENT, PURPOSE_BASELINE)
    for purpose in purposes:
        destination = configured_destination(purpose)
        key = (purpose, destination)
        if key in seen:
            continue
        seen.add(key)
        if destination == DATABASE_DESTINATION:
            ok, message, label = True, "primary database", "Primary database"
        else:
            ok, message = True, "configured"
            if probe:
                ok, message = probe_destination(destination, purpose)
            label = destination_label(destination)
        rows.append({
            "purpose": purpose,
            "destination_id": destination,
            "label": label,
            "ok": ok,
            "message": message,
        })
    return rows


def non_guessable_key(project_id: str, object_id: str) -> str:
    """STO-07 key shape: grouped by project and never user-named. Both ids
    are server-generated random identifiers, not titles or filenames. The
    fixed ``tm`` second component also lets maintenance distinguish TM
    objects on shared artifact destinations without guessing user names."""
    safe_project = "".join(ch for ch in project_id if ch.isalnum())[:64]
    safe_object = "".join(ch for ch in object_id if ch.isalnum())[:64]
    if not safe_project or not safe_object:
        raise TMStorageError("invalid storage key identifiers")
    return f"{safe_project}/tm/{safe_object}"


def retry_downloaded_document_cleanup(limit: int = 50, *, commit: bool = True) -> dict:
    """Retry removal of one-shot generated documents whose first download
    happened but byte deletion previously failed. This is the TM part of
    STO-09's next-cleanup-run semantics; metadata/checksum rows remain."""
    from .document_models import TMGeneratedDocument
    rows = TMGeneratedDocument.query.filter(
        TMGeneratedDocument.status == "downloaded",
        TMGeneratedDocument.file_deleted.is_(False),
        TMGeneratedDocument.storage_path.isnot(None),
        TMGeneratedDocument.storage_path != "").order_by(
        TMGeneratedDocument.downloaded_at).limit(limit).all()
    out = {"eligible": len(rows), "removed": 0, "errors": 0,
           "failure_details": []}
    for row in rows:
        try:
            delete_object(row, PURPOSE_DOCUMENT)
            missing = False
        except TMStorageObjectMissing:
            missing = True
        except Exception as exc:
            out["errors"] += 1
            out["failure_details"].append({
                "destination": row.storage_destination,
                "message": str(exc)[:420]})
            continue
        # Filesystem delete returns False only when the object was already
        # absent; object stores either succeed or raise. Both terminal
        # states mean removal is complete. The key remains as metadata.
        row.file_deleted = True
        if missing:
            row.error = "downloaded; byte object was already absent"
        out["removed"] += 1
    if rows and commit:
        db.session.commit()
    if commit:
        # Operational failure bookkeeping owns a separate transaction and
        # must not commit successful cleanup rows ahead of a caller's audit.
        for failure in out["failure_details"]:
            record_storage_failure(
                "generated-file-delete-retry", failure["destination"],
                PURPOSE_DOCUMENT, failure["message"])
    return out


def _check_integrity_row(report, row, purpose, destination, ref):
    try:
        if not object_exists(row, purpose):
            report["records_missing_file"].append(
                {"kind": purpose, "id": row.id, "destination": destination,
                 "key": ref, "detail": "empty or absent object"})
    except TMStorageObjectMissing as exc:
        report["records_missing_file"].append(
            {"kind": purpose, "id": row.id, "destination": destination,
             "key": ref, "detail": str(exc)[:300]})
    except Exception as exc:
        report["unreachable"].append(
            {"kind": purpose, "id": row.id, "destination": destination,
             "key": ref, "detail": str(exc)[:300]})


def _collect_live_integrity_references(report):
    from .attachment_models import TMAttachment
    from .baseline_models import BASELINE_STORAGE_OBJECT, TMBaseline
    from .document_models import TMGeneratedDocument
    references = {}
    queries = (
        (TMAttachment.query.filter_by(file_state="stored"),
         PURPOSE_ATTACHMENT),
        (TMGeneratedDocument.query.filter(
            TMGeneratedDocument.storage_path.isnot(None),
            TMGeneratedDocument.storage_path != "",
            TMGeneratedDocument.file_deleted.is_(False)),
         PURPOSE_DOCUMENT),
        (TMBaseline.query.filter_by(
            storage_mode=BASELINE_STORAGE_OBJECT).filter(
            TMBaseline.storage_path != ""),
         PURPOSE_BASELINE),
    )
    from sqlalchemy.orm import lazyload
    for query, purpose in queries:
        for row in query.options(lazyload("*")).yield_per(500):
            destination = (getattr(row, "storage_destination", "")
                           or LOCAL_DESTINATION)
            ref = portable_object_key(
                getattr(row, "storage_path", "") or "")
            references.setdefault((destination, purpose), set()).add(ref)
            _check_integrity_row(report, row, purpose, destination, ref)
            db.session.expunge(row)
    return references


def _add_deletion_references(references):
    # Bytes queued for retryable deletion are expected orphans of metadata
    # for a short time; they are maintenance state, not unexplained files.
    try:
        from .storage_models import TMStorageDeletion
        deletion_rows = db.session.query(
            TMStorageDeletion.storage_destination,
            TMStorageDeletion.object_kind,
            TMStorageDeletion.storage_path).filter(
            TMStorageDeletion.status.in_(("pending", "failed"))).yield_per(500)
        for destination, object_kind, storage_path in deletion_rows:
            key = portable_object_key(storage_path)
            references.setdefault(
                (destination or LOCAL_DESTINATION,
                 purpose_for_object_kind(object_kind)), set()).add(key)
    except Exception:
        pass


def _add_verified_migration_references(references):
    # Verified migration source copies are likewise explained operational
    # state: either deliberately retained rollback copies (remove-after-
    # verification off) or cleanup-pending rows visible in the migration
    # report. They must not be reported as unexplained orphans.
    try:
        from .storage_models import TMStorageMigrationItem
        from .storage_models import TMStorageMigration
        migration_rows = db.session.query(
            TMStorageMigrationItem.source_destination,
            TMStorageMigrationItem.object_kind,
            TMStorageMigrationItem.source_key).join(
            TMStorageMigration,
            TMStorageMigrationItem.migration_id == TMStorageMigration.id).filter(
            TMStorageMigrationItem.status == "verified",
            db.or_(TMStorageMigrationItem.cleanup_pending.is_(True),
                   TMStorageMigration.remove_after_verification.is_(False))
            ).yield_per(500)
        for destination, object_kind, storage_path in migration_rows:
            key = portable_object_key(storage_path)
            references.setdefault(
                (destination or LOCAL_DESTINATION,
                 purpose_for_object_kind(object_kind)), set()).add(key)
    except Exception:
        pass


def _integrity_scan_targets(references):
    # Scan only destinations actually referenced by TM rows or currently
    # configured for future TM writes; never arbitrary artifact stores.
    scan_targets = set(references)
    scan_targets.add((configured_destination(PURPOSE_ATTACHMENT),
                      PURPOSE_ATTACHMENT))
    scan_targets.add((configured_destination(PURPOSE_DOCUMENT),
                      PURPOSE_DOCUMENT))
    baseline_destination = configured_destination(PURPOSE_BASELINE)
    if baseline_destination != DATABASE_DESTINATION:
        scan_targets.add((baseline_destination, PURPOSE_BASELINE))
    return scan_targets


def _keys_for_integrity_scan(report, destination, purpose):
    try:
        backend = backend_for_destination(destination, purpose)
        lister = getattr(backend, "list_keys", None)
        if lister is None:
            report["unsupported_listing"].append(
                {"destination": destination, "purpose": purpose,
                 "detail": "backend has no object-listing operation"})
            return None, None
        return backend, run_bounded(lambda lister=lister: lister())
    except Exception as exc:
        report["unreachable"].append(
            {"kind": purpose, "id": "", "destination": destination,
             "key": "", "detail": f"listing failed: {str(exc)[:280]}"})
        return None, None


def _known_integrity_keys(references, destination, purpose):
    if destination == LOCAL_DESTINATION:
        return references.get((destination, purpose), set())
    # Remote object stores have one namespace regardless of whether
    # attachments, generated documents, or both use the destination.
    return set().union(*(refs for (dest, _purpose), refs in
                         references.items() if dest == destination))


def _remote_logical_key(backend, key):
    logical = portable_object_key(key)
    prefix = (getattr(backend, "prefix", "") or "").strip("/")
    if prefix and logical.startswith(prefix + "/"):
        logical = logical[len(prefix) + 1:]
    return logical


def _remote_key_in_tm_scope(backend, key) -> bool:
    # Remote stores may legitimately be shared with Orchestrator evidence.
    # Only the fixed three-component TM key shape is eligible for the TM
    # orphan report; other keys are outside this maintenance scope, never
    # false positives.
    parts = _remote_logical_key(backend, key).split("/")
    return len(parts) == 3 and parts[1] == "tm"


def _record_unmatched_integrity_keys(report, references, backend,
                                     destination, purpose, keys):
    known = _known_integrity_keys(references, destination, purpose)
    for raw_key in keys:
        key = portable_object_key(raw_key)
        if destination != LOCAL_DESTINATION and \
                not _remote_key_in_tm_scope(backend, key):
            continue
        if key not in known:
            report["unmatched_file_candidates"].append(
                {"destination": destination, "purpose": purpose,
                 "key": key})


def _scan_integrity_destination(report, references, destination, purpose,
                                max_keys):
    backend, keys = _keys_for_integrity_scan(report, destination, purpose)
    if keys is None:
        return
    if len(keys) > max_keys:
        report["truncated"] = True
        keys = keys[:max_keys]
    report["scanned_files"] += len(keys)
    _record_unmatched_integrity_keys(
        report, references, backend, destination, purpose, keys)


def tm_storage_integrity_report(max_keys: int = 20000) -> dict:
    """Readiness/maintenance orphan check for STO-09.

    The report has two directions: live metadata rows whose object cannot
    be opened, and destination keys not referenced by live TM metadata.
    Keys on shared Orchestrator stores are reported as *unmatched
    candidates*, never automatically deleted, because the same destination
    may legitimately hold non-TM evidence.
    """
    report = {
        "records_missing_file": [], "unreachable": [],
        "unmatched_file_candidates": [], "unsupported_listing": [],
        "scanned_files": 0, "truncated": False,
    }
    references = _collect_live_integrity_references(report)
    _add_deletion_references(references)
    _add_verified_migration_references(references)
    remote_scanned = set()
    for destination, purpose in sorted(_integrity_scan_targets(references)):
        if destination != LOCAL_DESTINATION:
            if destination in remote_scanned:
                continue
            remote_scanned.add(destination)
        _scan_integrity_destination(
            report, references, destination, purpose, max_keys)
    return report
