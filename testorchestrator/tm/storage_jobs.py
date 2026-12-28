"""Background, resumable migration of TM files between storage destinations."""

from __future__ import annotations

import io
import json
import time
from datetime import timedelta
from types import SimpleNamespace

from ..extensions import db
from ..logs import emit as emit_operational
from ..storage import portable_object_key
from .attachment_models import TMAttachment
from .baseline_models import (BASELINE_STORAGE_DATABASE,
                              BASELINE_STORAGE_OBJECT, TMBaseline)
from .document_models import TMGeneratedDocument
from .storage_models import (TMStorageDeletion, TMStorageMigration,
                             TMStorageMigrationItem)
from .storage_svc import (ALL_SOURCES, LOCAL_DESTINATION, TMStorageError,
                          TMStorageObjectMissing, copy_stream_to_destination,
                          delete_object, destination_label, non_guessable_key,
                          open_object, purpose_for_object_kind,
                          retry_downloaded_document_cleanup,
                          validate_destination_choice)
from .models import utcnow

TM_STORAGE_ENDPOINT = "tm.storage"
STORAGE_DELETION_HISTORY_RETENTION = timedelta(days=7)
STORAGE_DELETION_PRUNE_BATCH = 500
STORAGE_DELETION_PRUNE_INTERVAL_S = 300.0
_last_storage_deletion_prune_monotonic = None


def prune_completed_storage_deletions(
        now=None, limit: int = STORAGE_DELETION_PRUNE_BATCH) -> int:
    now = now or utcnow()
    cutoff = now - STORAGE_DELETION_HISTORY_RETENTION
    ids = [row[0] for row in db.session.query(TMStorageDeletion.id).filter(
        TMStorageDeletion.status == "completed",
        TMStorageDeletion.completed_at <= cutoff).order_by(
        TMStorageDeletion.completed_at).limit(limit).all()]
    if not ids:
        return 0
    removed = TMStorageDeletion.query.filter(
        TMStorageDeletion.id.in_(ids)).delete(synchronize_session=False)
    db.session.commit()
    return removed


def prune_completed_storage_deletions_periodically() -> int:
    global _last_storage_deletion_prune_monotonic
    now_monotonic = time.monotonic()
    if (_last_storage_deletion_prune_monotonic is not None
            and now_monotonic - _last_storage_deletion_prune_monotonic
            < STORAGE_DELETION_PRUNE_INTERVAL_S):
        return 0
    _last_storage_deletion_prune_monotonic = now_monotonic
    return prune_completed_storage_deletions()


def queue_storage_deletion(row, object_kind: str) -> TMStorageDeletion:
    """Persist enough location information to delete byte objects after the
    owning metadata transaction commits. The row is idempotent per object;
    callers must not commit separately — it participates in their atomic
    object/attachment deletion transaction."""
    existing = TMStorageDeletion.query.filter_by(
        object_kind=object_kind, object_id=row.id).first()
    if existing is None:
        existing = TMStorageDeletion(object_kind=object_kind,
                                     object_id=row.id)
        db.session.add(existing)
    existing.project_id = getattr(row, "project_id", "") or ""
    existing.filename = (getattr(row, "filename", "") or
                         getattr(row, "title", "") or row.id)[:255]
    existing.storage_destination = (
        getattr(row, "storage_destination", "") or LOCAL_DESTINATION)[:64]
    existing.storage_path = portable_object_key(
        getattr(row, "storage_path", "") or "")[:512]
    if existing.status == "completed":
        # IDs are random and never reused, so this is defensive only.
        existing.status = "pending"
        existing.completed_at = None
    existing.error = ""
    return existing


def retire_attachment_files(rows, reason: str = "owning object deleted") -> int:
    """Tombstone attachment metadata and queue byte deletion for an object
    deletion. Metadata remains available as immutable history, while bytes
    leave the configured destination through the retryable deletion queue."""
    count = 0
    for row in rows:
        if row.file_state != "stored" or not row.storage_path:
            continue
        queue_storage_deletion(row, "attachment")
        row.file_state = "pruned"
        row.pruned_at = utcnow()
        row.prune_reason = reason[:128]
        count += 1
    return count


def retire_document_file(row) -> bool:
    if not getattr(row, "storage_path", "") or row.file_deleted:
        return False
    queue_storage_deletion(row, "document")
    row.file_deleted = True
    return True


def process_storage_deletions(limit: int = 25) -> int:
    """Retryable byte-deletion cleanup. Already-failed rows are retried on
    later worker passes; only the first transition to failed is emitted so
    an outage cannot turn the retry mechanism itself into log flooding."""
    try:
        prune_completed_storage_deletions_periodically()
    except Exception:
        db.session.rollback()
    rows = TMStorageDeletion.query.filter(
        TMStorageDeletion.status.in_(("pending", "failed"))).order_by(
        TMStorageDeletion.created_at).limit(limit).all()
    completed = 0
    for row in rows:
        was_failed = row.status == "failed"
        row.status = "pending"
        row.attempts += 1
        row.updated_at = utcnow()
        purpose = purpose_for_object_kind(row.object_kind)
        target = SimpleNamespace(storage_path=row.storage_path,
                                 storage_destination=row.storage_destination)
        try:
            delete_object(target, purpose)
            row.status = "completed"
            row.error = ""
            row.completed_at = utcnow()
            completed += 1
        except TMStorageObjectMissing:
            row.status = "completed"
            row.error = "object was already absent"
            row.completed_at = utcnow()
            completed += 1
        except Exception as exc:
            row.status = "failed"
            row.error = str(exc)[:1000]
            row.completed_at = None
            if not was_failed:
                emit_operational(
                    TM_STORAGE_ENDPOINT,
                    f"byte deletion failed for {row.object_kind} {row.object_id}; retry remains queued: {exc}",
                    severity="error", category="storage",
                    project_id=row.project_id)
        db.session.commit()
    return completed


def queue_storage_migration(user, to_destination: str, *,
                            from_destination: str = ALL_SOURCES,
                            include_attachments: bool = True,
                            include_documents: bool = False,
                            include_baselines: bool = False,
                            remove_after_verification: bool = False,
                            commit: bool = True) -> TMStorageMigration:
    """Validate and persist a migration job. Creation itself never moves a
    byte; the existing worker performs the resumable transfer."""
    error = validate_destination_choice(to_destination)
    if error:
        raise ValueError(error)
    if not include_attachments and not include_documents and not include_baselines:
        raise ValueError("Select attachments, generated documents, baselines, or a combination.")
    migration = TMStorageMigration(
        from_destination=(from_destination or ALL_SOURCES)[:64],
        to_destination=to_destination, status="queued",
        include_attachments=include_attachments,
        include_documents=include_documents,
        include_baselines=include_baselines,
        remove_after_verification=remove_after_verification,
        started_by=user.username,
        started_by_id=getattr(user, "id", None))
    db.session.add(migration)
    if commit:
        db.session.commit()
        emit_operational(
            TM_STORAGE_ENDPOINT,
            f"storage migration {migration.id} queued to {destination_label(to_destination)}",
            severity="info", category="storage")
    return migration


def _destination_not_target(column, migration):
    return db.or_(column != migration.to_destination, column.is_(None))


def _without_terminal_items(query, column, migration, kind: str):
    """Do not endlessly retry files already reported failed/skipped in
    THIS job. They remain at the source and are retried only when an
    administrator explicitly resumes/requeues the migration."""
    terminal = db.session.query(TMStorageMigrationItem.object_id).filter(
        TMStorageMigrationItem.migration_id == migration.id,
        TMStorageMigrationItem.object_kind == kind,
        TMStorageMigrationItem.status.in_(("failed", "skipped", "verified")))
    return query.filter(~column.in_(terminal))


def _attachment_candidate_query(migration):
    query = TMAttachment.query.filter(
        TMAttachment.file_state == "stored",
        _destination_not_target(TMAttachment.storage_destination, migration))
    if migration.from_destination != ALL_SOURCES:
        query = query.filter(
            TMAttachment.storage_destination == migration.from_destination)
    return _without_terminal_items(
        query, TMAttachment.id, migration, "attachment")


def _attachment_candidates(migration, limit=None):
    query = _attachment_candidate_query(migration).order_by(
        TMAttachment.created_at, TMAttachment.id)
    return query.limit(limit).all() if limit else query.all()


def _document_candidate_query(migration):
    query = TMGeneratedDocument.query.filter(
        TMGeneratedDocument.storage_path.isnot(None),
        TMGeneratedDocument.storage_path != "",
        TMGeneratedDocument.file_deleted.is_(False),
        _destination_not_target(TMGeneratedDocument.storage_destination,
                                migration))
    if migration.from_destination != ALL_SOURCES:
        query = query.filter(
            TMGeneratedDocument.storage_destination == migration.from_destination)
    return _without_terminal_items(
        query, TMGeneratedDocument.id, migration, "document")


def _document_candidates(migration, limit=None):
    query = _document_candidate_query(migration).order_by(
        TMGeneratedDocument.created_at, TMGeneratedDocument.id)
    return query.limit(limit).all() if limit else query.all()


def _baseline_candidate_query(migration):
    query = TMBaseline.query.filter(db.or_(
        TMBaseline.storage_mode == BASELINE_STORAGE_DATABASE,
        db.and_(TMBaseline.storage_mode == BASELINE_STORAGE_OBJECT,
                TMBaseline.storage_path != "")))
    query = query.filter(
        _destination_not_target(TMBaseline.storage_destination, migration))
    if migration.from_destination == BASELINE_STORAGE_DATABASE:
        query = query.filter(
            TMBaseline.storage_mode == BASELINE_STORAGE_DATABASE)
    elif migration.from_destination != ALL_SOURCES:
        query = query.filter(
            TMBaseline.storage_mode == BASELINE_STORAGE_OBJECT,
            TMBaseline.storage_destination == migration.from_destination)
    return _without_terminal_items(
        query, TMBaseline.id, migration, "baseline")


def _baseline_candidates(migration, limit=None):
    query = _baseline_candidate_query(migration).order_by(
        TMBaseline.created_at, TMBaseline.id)
    return query.limit(limit).all() if limit else query.all()


def _initialise_total(migration) -> int:
    total = 0
    if migration.include_attachments:
        total += _attachment_candidate_query(migration).count()
    if migration.include_documents:
        total += _document_candidate_query(migration).count()
    if getattr(migration, "include_baselines", False):
        total += _baseline_candidate_query(migration).count()
    migration.total_count = total
    return total


def _refresh_counts(migration) -> None:
    """Counters describe the current unique item states, not cumulative
    attempts. Resuming therefore never double-counts a retried file."""
    rows = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id)
    migration.moved_count = rows.filter_by(status="verified").count()
    migration.verified_count = migration.moved_count
    migration.failed_count = rows.filter_by(status="failed").count()
    migration.skipped_count = rows.filter_by(status="skipped").count()


def _item_for(migration, kind: str, row) -> TMStorageMigrationItem:
    item = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id, object_kind=kind, object_id=row.id).first()
    if item is None:
        item = TMStorageMigrationItem(
            migration_id=migration.id, object_kind=kind, object_id=row.id)
        db.session.add(item)
    item.project_id = row.project_id
    item.filename = (getattr(row, "filename", "") or getattr(row, "title", "")
                     or getattr(row, "name", "") or row.id)
    item.source_destination = row.storage_destination or (
        BASELINE_STORAGE_DATABASE if isinstance(row, TMBaseline)
        and row.storage_mode == BASELINE_STORAGE_DATABASE else LOCAL_DESTINATION)
    item.target_destination = migration.to_destination
    item.source_key = portable_object_key(row.storage_path or "")
    item.checksum_sha256 = row.checksum_sha256 or ""
    item.size_bytes = int(row.size_bytes or 0)
    item.status = "pending"
    item.error = ""
    return item


def _remove_verified_source_copy(migration, item, row, purpose,
                                 old_ref, old_destination):
    old = SimpleNamespace(storage_path=old_ref,
                          storage_destination=old_destination)
    try:
        delete_object(old, purpose)
        item.cleanup_pending = False
        item.error = ""
    except Exception as exc:
        item.error = ("verified; old copy removal failed and can be "
                      f"retried by resuming the job: {exc}")[:1000]
        _refresh_counts(migration)
        emit_operational(
            TM_STORAGE_ENDPOINT,
            f"migration {migration.id} verified {item.object_kind} {row.id} but old-copy removal failed: {exc}",
            severity="error", category="storage",
            project_id=row.project_id)
    db.session.commit()


def _migration_source_stream(row, purpose):
    if isinstance(row, TMBaseline) and \
            row.storage_mode == BASELINE_STORAGE_DATABASE:
        blob = row.payload_blob
        if isinstance(blob, memoryview):
            blob = blob.tobytes()
        return io.BytesIO(bytes(blob or b""))
    return open_object(row, purpose)


def _perform_file_migration(migration, row, item, purpose,
                            old_ref, old_destination) -> str:
    key = non_guessable_key(row.project_id, row.id)
    stream = _migration_source_stream(row, purpose)
    ref, size, checksum = copy_stream_to_destination(
        stream, key, migration.to_destination, purpose,
        row.checksum_sha256 or "")
    if row.checksum_sha256 and checksum != row.checksum_sha256:
        raise TMStorageError("source checksum does not match metadata")
    if row.size_bytes is not None and int(row.size_bytes or 0) != size:
        raise TMStorageError("source size does not match metadata")
    row.storage_path = ref
    row.storage_destination = migration.to_destination
    if isinstance(row, TMBaseline):
        row.storage_mode = BASELINE_STORAGE_OBJECT
        row.payload_blob = None
    item.target_key = ref
    item.status = "verified"
    item.cleanup_pending = bool(migration.remove_after_verification) and bool(old_ref)
    _refresh_counts(migration)
    migration.heartbeat_at = utcnow()
    db.session.commit()
    if migration.remove_after_verification and old_ref:
        _remove_verified_source_copy(
            migration, item, row, purpose, old_ref, old_destination)
    return "verified"


def _record_missing_source(migration, item, exc) -> str:
    item.status = "skipped"
    item.error = f"source file is missing: {exc}"[:1000]
    _refresh_counts(migration)
    migration.heartbeat_at = utcnow()
    db.session.commit()
    return "skipped"


def _failure_item(migration, kind, row, old_destination, old_ref):
    item = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id, object_kind=kind,
        object_id=row.id).first()
    if item is not None:
        return item
    item = TMStorageMigrationItem(
        migration_id=migration.id, object_kind=kind, object_id=row.id,
        project_id=row.project_id,
        filename=(getattr(row, "filename", "") or getattr(row, "title", "")
                  or getattr(row, "name", "") or row.id),
        source_destination=old_destination,
        source_key=portable_object_key(old_ref),
        target_destination=migration.to_destination,
        checksum_sha256=row.checksum_sha256 or "",
        size_bytes=int(row.size_bytes or 0))
    db.session.add(item)
    return item


def _record_migration_failure(migration, kind, row, old_destination,
                              old_ref, exc) -> str:
    db.session.rollback()
    # Re-fetch after rollback so the durable error report is independent
    # of the failed transaction's object state.
    item = _failure_item(migration, kind, row, old_destination, old_ref)
    item.status = "failed"
    item.error = str(exc)[:1000]
    migration = db.session.get(TMStorageMigration, migration.id)
    _refresh_counts(migration)
    migration.heartbeat_at = utcnow()
    db.session.commit()
    emit_operational(
        TM_STORAGE_ENDPOINT,
        f"storage migration {migration.id} failed for {kind} {row.id}: {exc}",
        severity="error", category="storage", project_id=row.project_id)
    return "failed"


def _migrate_one(migration, kind: str, row) -> str:
    """Move one file with source and read-back checksum verification.

    The metadata row is committed to the verified target BEFORE the old copy
    is removed. A crash therefore cannot lose the file's database location;
    at worst the old copy remains as a retryable cleanup item.
    """
    purpose = purpose_for_object_kind(kind)
    item = _item_for(migration, kind, row)
    old_ref = row.storage_path
    old_destination = row.storage_destination or (
        BASELINE_STORAGE_DATABASE if isinstance(row, TMBaseline)
        and row.storage_mode == BASELINE_STORAGE_DATABASE else LOCAL_DESTINATION)
    try:
        return _perform_file_migration(
            migration, row, item, purpose, old_ref, old_destination)
    except TMStorageObjectMissing as exc:
        return _record_missing_source(migration, item, exc)
    except Exception as exc:
        return _record_migration_failure(
            migration, kind, row, old_destination, old_ref, exc)


def _retry_cleanup(migration, limit: int = 100) -> int:
    """Retry verified old-copy removals. The target metadata is already
    committed, so this is a safe idempotent cleanup-only pass."""
    retried = 0
    items = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id, cleanup_pending=True).order_by(
        TMStorageMigrationItem.created_at, TMStorageMigrationItem.id).limit(
        limit).all()
    for item in items:
        old = SimpleNamespace(storage_path=item.source_key,
                              storage_destination=item.source_destination)
        purpose = purpose_for_object_kind(item.object_kind)
        try:
            delete_object(old, purpose)
            item.cleanup_pending = False
            item.error = ""
        except Exception as exc:
            item.error = ("verified; old copy removal still failing: "
                          f"{exc}")[:1000]
        retried += 1
    migration.heartbeat_at = utcnow()
    db.session.commit()
    return retried


def _finish_if_done(migration) -> bool:
    remaining = 0
    if migration.include_attachments:
        remaining += len(_attachment_candidates(migration, limit=1))
    if migration.include_documents:
        remaining += len(_document_candidates(migration, limit=1))
    if getattr(migration, "include_baselines", False):
        remaining += len(_baseline_candidates(migration, limit=1))
    if remaining:
        return False
    cleanup_before = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id, cleanup_pending=True).count()
    _retry_cleanup(migration)
    cleanup_pending = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id, cleanup_pending=True).count()
    if cleanup_pending and cleanup_pending < cleanup_before:
        migration.heartbeat_at = utcnow()
        db.session.commit()
        return False
    _refresh_counts(migration)
    migration.finished_at = utcnow()
    migration.report_json = json.dumps({
        "total": migration.total_count,
        "moved": migration.moved_count,
        "verified": migration.verified_count,
        "failed": migration.failed_count,
        "skipped": migration.skipped_count,
        "cleanup_pending": cleanup_pending,
        "remove_after_verification": migration.remove_after_verification,
    }, sort_keys=True)
    if cleanup_pending:
        migration.status = "failed"
        migration.error = ("All files were verified at the target, but old-copy "
                           "removal is still failing; resume the job to retry.")
    elif migration.failed_count or migration.skipped_count:
        migration.status = "completed_with_errors"
        migration.error = ("Some files could not be moved; they remain readable "
                           "from their original destination. See the item report.")
    else:
        migration.status = "completed"
        migration.error = ""
    db.session.commit()
    emit_operational(
        TM_STORAGE_ENDPOINT,
        f"storage migration {migration.id} finished as {migration.status}: "
        f"{migration.verified_count} verified, {migration.failed_count} failed, "
        f"{migration.skipped_count} skipped",
        severity="info" if migration.status == "completed" else "warning",
        category="storage")
    return True


def _candidate_batch(migration, batch_size: int):
    rows = []
    if migration.include_attachments:
        rows.extend(("attachment", row) for row in
                    _attachment_candidates(migration, limit=batch_size))
    remaining = batch_size - len(rows)
    if migration.include_documents and remaining > 0:
        rows.extend(("document", row) for row in
                    _document_candidates(migration, limit=remaining))
    remaining = batch_size - len(rows)
    if getattr(migration, "include_baselines", False) and remaining > 0:
        rows.extend(("baseline", row) for row in
                    _baseline_candidates(migration, limit=remaining))
    return rows[:batch_size]


def _storage_cleanup_preflight() -> int:
    processed = 0
    try:
        processed += process_storage_deletions()
    except Exception:
        db.session.rollback()
        # Deletion retry failure is recorded per row; migration work must
        # continue independently.
    try:
        processed += retry_downloaded_document_cleanup()["removed"]
    except Exception:
        db.session.rollback()
        # Cleanup retry failure is logged by the storage layer; migration
        # work must continue independently.
    return processed


def _migration_worklist(limit):
    queued = TMStorageMigration.query.filter_by(status="queued").order_by(
        TMStorageMigration.created_at).limit(limit).all()
    # A running row is resumable on the next worker tick as well as after
    # a crash. Processing is intentionally one bounded batch per tick; the
    # heartbeat only distinguishes crash recovery operationally, it must
    # not park large migrations for two minutes between batches.
    running = TMStorageMigration.query.filter_by(status="running").order_by(
        TMStorageMigration.created_at).limit(limit).all()
    migrations = []
    for row in queued + running:
        if row.id not in {migration.id for migration in migrations}:
            migrations.append(row)
        if len(migrations) >= limit:
            break
    return migrations


def _start_or_touch_migration(migration):
    if migration.status == "queued":
        migration.status = "running"
        first_start = migration.started_at is None
        migration.started_at = migration.started_at or utcnow()
        migration.heartbeat_at = utcnow()
        if first_start or not migration.total_count:
            _initialise_total(migration)
        db.session.commit()
    elif migration.status == "running":
        migration.heartbeat_at = utcnow()
        db.session.commit()


def _process_migration_batch(migration, batch) -> int:
    processed = 0
    for kind, row in batch:
        current = db.session.get(TMStorageMigration, migration.id)
        if current is None or current.status != "running":
            break
        _migrate_one(current, kind, row)
        processed += 1
    return processed


def _process_one_migration(migration, batch_size) -> int:
    _start_or_touch_migration(migration)
    batch = _candidate_batch(migration, batch_size)
    if not batch:
        _finish_if_done(migration)
        return 0
    processed = _process_migration_batch(migration, batch)
    current = db.session.get(TMStorageMigration, migration.id)
    if current is not None and current.status == "running":
        _finish_if_done(current)
    return processed


def process_storage_migrations(limit: int = 1, batch_size: int = 25) -> int:
    """Process queued jobs and stale interrupted running jobs in bounded
    batches. Returning to a running job is safe because rows already committed
    to the target are no longer candidates; failures keep their source rows.
    """
    from .. import modules
    if not modules.is_enabled(modules.MODULE_TM):
        return 0
    processed = _storage_cleanup_preflight()
    for migration in _migration_worklist(limit):
        processed += _process_one_migration(migration, batch_size)
    return processed
