"""Administrator routes for TM storage destination selection and migration."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import tm_set_setting, tm_setting, utcnow
from .storage_jobs import queue_storage_migration
from .storage_models import TMStorageMigration, TMStorageMigrationItem
from .storage_svc import (ALL_SOURCES, DATABASE_DESTINATION, LOCAL_DESTINATION,
                          configured_destination, configured_storage_health,
                          probe_destination, selectable_destinations,
                          validate_baseline_destination_choice,
                          validate_destination_choice)

TM_STORAGE_SETTINGS_ENDPOINT = "tm.storage_settings"
TM_STORAGE_MIGRATION_DETAIL_ENDPOINT = "tm.storage_migration_detail"


def _admin_or_403():
    if not getattr(current_user, "is_admin", False):
        abort(403)


def _save_destination_settings():
    """Validate and persist destination selections, then redirect."""
    attachment_dest = (request.form.get("attachment_destination") or
                       LOCAL_DESTINATION).strip()
    document_dest = (request.form.get("document_destination") or "").strip()
    baseline_dest = (request.form.get("baseline_destination") or
                     DATABASE_DESTINATION).strip()
    errors = [validate_destination_choice(attachment_dest),
              validate_baseline_destination_choice(baseline_dest)]
    if document_dest:
        errors.append(validate_destination_choice(document_dest))
    errors = [error for error in errors if error]
    if errors:
        for error in errors:
            flash(error, "error")
    else:
        tm_set_setting("attachment.storage_destination", attachment_dest)
        tm_set_setting("document.storage_destination", document_dest)
        tm_set_setting("baseline.storage_destination", baseline_dest)
        db.session.commit()
        record_audit(
            current_user.username, "tm.storage.settings",
            f"attachments={attachment_dest} documents={document_dest or 'same as attachments'} baselines={baseline_dest}")
        flash("Storage destination settings saved. Existing files stay "
              "where they are; new files use the selected destination.",
              "info")
    return redirect(url_for(TM_STORAGE_SETTINGS_ENDPOINT))


def _start_storage_migration():
    """Validate, probe and queue one migration job, then redirect."""
    target = (request.form.get("target_destination") or "").strip()
    include_attachments = request.form.get("include_attachments") == "1"
    include_documents = request.form.get("include_documents") == "1"
    include_baselines = request.form.get("include_baselines") == "1"
    remove_after = request.form.get("remove_after_verification") == "1"
    error = validate_destination_choice(target)
    if error:
        flash(error, "error")
        return redirect(url_for(TM_STORAGE_SETTINGS_ENDPOINT))
    if include_attachments:
        probe_purpose = "attachment"
    elif include_documents:
        probe_purpose = "document"
    else:
        probe_purpose = "baseline"
    ok, message = probe_destination(target, probe_purpose)
    if not ok:
        flash(f"Migration refused — the target connection test failed: {message}",
              "error")
        return redirect(url_for(TM_STORAGE_SETTINGS_ENDPOINT))
    try:
        migration = queue_storage_migration(
            current_user, target, from_destination=ALL_SOURCES,
            include_attachments=include_attachments,
            include_documents=include_documents,
            include_baselines=include_baselines,
            remove_after_verification=remove_after)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for(TM_STORAGE_SETTINGS_ENDPOINT))
    record_audit(
        current_user.username, "tm.storage_migration.started",
        f"{migration.id} -> {target}; attachments={include_attachments} "
        f"documents={include_documents} baselines={include_baselines} "
        f"remove={remove_after}")
    flash("Storage migration queued. The worker moves files in bounded "
          "batches and verifies every checksum before changing metadata.",
          "info")
    return redirect(url_for(TM_STORAGE_MIGRATION_DETAIL_ENDPOINT,
                            migration_id=migration.id))


@tm_bp.route("/settings/storage", methods=["GET", "POST"])
@login_required
def storage_settings():
    """STO-02/03/05 system-wide destination selection and migration jobs."""
    _admin_or_403()
    if request.method == "POST":
        action = request.form.get("action") or "destinations"
        if action == "destinations":
            return _save_destination_settings()
        if action == "start_migration":
            return _start_storage_migration()
        abort(400)

    migrations = TMStorageMigration.query.order_by(
        TMStorageMigration.created_at.desc()).limit(50).all()
    return render_template(
        "tm/storage_settings.html",
        destinations=selectable_destinations(),
        attachment_destination=configured_destination("attachment"),
        document_setting=(tm_setting("document.storage_destination", "") or ""),
        document_destination=configured_destination("document"),
        baseline_destination=configured_destination("baseline"),
        migrations=migrations,
        health_rows=configured_storage_health(probe=False),
        last_storage_error=tm_setting("storage.last_error", ""))


@tm_bp.route("/settings/storage/migrations/<migration_id>")
@login_required
def storage_migration_detail(migration_id):
    _admin_or_403()
    migration = db.session.get(TMStorageMigration, migration_id)
    if migration is None:
        abort(404)
    items = TMStorageMigrationItem.query.filter_by(
        migration_id=migration.id).order_by(
        TMStorageMigrationItem.created_at).limit(1000).all()
    return render_template(
        "tm/storage_migration.html", migration=migration, items=items,
        report=migration.report())


@tm_bp.route("/settings/storage/migrations/<migration_id>/resume",
             methods=["POST"])
@login_required
def storage_migration_resume(migration_id):
    _admin_or_403()
    migration = db.session.get(TMStorageMigration, migration_id)
    if migration is None:
        abort(404)
    if migration.status not in ("failed", "completed_with_errors", "cancelled",
                                "running"):
        flash("Only failed, interrupted or partially completed migrations can be resumed.",
              "error")
        return redirect(url_for(TM_STORAGE_MIGRATION_DETAIL_ENDPOINT,
                                migration_id=migration.id))
    # Failed/skipped rows are deliberately terminal within one run so a
    # bad file cannot loop forever. An explicit resume is the retry
    # decision: return them to pending while verified rows stay untouched.
    for item in migration.items:
        if item.status in ("failed", "skipped"):
            item.status = "pending"
            item.error = ""
    migration.status = "queued"
    migration.error = ""
    migration.finished_at = None
    migration.resume_count += 1
    db.session.commit()
    record_audit(current_user.username, "tm.storage_migration.resumed",
                 migration.id)
    flash("Storage migration requeued; already verified files are not copied again.",
          "info")
    return redirect(url_for(TM_STORAGE_MIGRATION_DETAIL_ENDPOINT,
                            migration_id=migration.id))


@tm_bp.route("/settings/storage/migrations/<migration_id>/cancel",
             methods=["POST"])
@login_required
def storage_migration_cancel(migration_id):
    _admin_or_403()
    migration = db.session.get(TMStorageMigration, migration_id)
    if migration is None:
        abort(404)
    if migration.status not in ("queued", "running"):
        flash("Only queued or running migrations can be cancelled.", "error")
    else:
        migration.status = "cancelled"
        migration.error = "cancelled by administrator; already verified files remain at the target"
        migration.finished_at = migration.finished_at or utcnow()
        db.session.commit()
        record_audit(current_user.username, "tm.storage_migration.cancelled",
                     migration.id)
        flash("Migration cancelled at the next file boundary. Files already "
              "verified remain valid at the target; files not yet moved remain "
              "readable from their original destination.", "info")
    return redirect(url_for(TM_STORAGE_MIGRATION_DETAIL_ENDPOINT,
                            migration_id=migration.id))
