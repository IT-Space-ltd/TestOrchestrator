"""Browser routes for in-app watched changes (Delta2 MON-01..05)."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .. import audit_catalogue as audit_events
from ..extensions import db
from ..models import record_audit
from . import tm_bp
from .models import tm_set_setting
from .routes import _get_project_or_404
from .watch_models import (DEFAULT_RETENTION_DAYS, TMWatchFeedEntry,
                           WATCH_EVENT_LABELS, WATCH_EVENT_TYPES,
                           WATCH_OBJECT_LABELS, WATCH_OBJECT_TYPES)
from .watch_svc import (WatchError, active_watch_for, feed_query,
                        mark_all_read, mark_entry_read, object_url,
                        unread_count, unwatch_row, watch_object,
                        watch_object_row, watch_retention_days)

WATCHED_CHANGES_ENDPOINT = "tm.watched_changes"
WATCH_SETTINGS_ENDPOINT = "tm.watch_settings"
PROJECT_DETAIL_ENDPOINT = "tm.project_detail"
FILTER_KEYS = ("object_type", "object", "event_type", "unread")


def _safe_return_to(default_endpoint=WATCHED_CHANGES_ENDPOINT, **values):
    target = request.form.get("return_to") or request.args.get("return_to") or ""
    if target.startswith("/") and not target.startswith("//"):
        return target
    return url_for(default_endpoint, **values)


def _watch_filters():
    return {key: (request.args.get(key) or "").strip()
            for key in FILTER_KEYS}


@tm_bp.route("/watched-changes")
@login_required
def watched_changes():
    """MON-03 newest-first personal feed with object/type/unread filters."""
    filters = _watch_filters()
    rows = feed_query(current_user, filters).limit(200).all()
    items = []
    for row in rows:
        exists = watch_object_row(row.object_type, row.object_id) is not None
        items.append({
            "entry": row,
            "url": object_url(row.object_type, row.project_id, row.object_id)
            if exists else "",
        })
    return render_template(
        "tm/watched_changes.html", items=items, filters=filters,
        unread_total=unread_count(current_user),
        event_types=WATCH_EVENT_TYPES, event_labels=WATCH_EVENT_LABELS,
        object_types=WATCH_OBJECT_TYPES, object_labels=WATCH_OBJECT_LABELS)


@tm_bp.route("/watched-changes/<entry_id>/read", methods=["POST"])
@login_required
def watched_change_read(entry_id):
    entry = db.session.get(TMWatchFeedEntry, entry_id or "")
    if entry is None or not mark_entry_read(current_user, entry):
        abort(404)
    record_audit(current_user.username, "tm.watch.feed_read",
                 f"{entry.object_type}:{entry.object_identifier}")
    return redirect(_safe_return_to())


@tm_bp.route("/watched-changes/read-all", methods=["POST"])
@login_required
def watched_changes_read_all():
    filters = {
        key: (request.form.get(key) or "").strip()
        for key in FILTER_KEYS
    }
    count = mark_all_read(current_user, filters)
    record_audit(current_user.username, "tm.watch.feed_read_all",
                 f"{count} entries")
    flash(f"Marked {count} watched change{'s' if count != 1 else ''} as read.",
          "info")
    return redirect(_safe_return_to())


def _object_in_project_or_404(project, object_type, object_id):
    obj = watch_object_row(object_type, object_id)
    if obj is None or obj.project_id != project.id:
        abort(404)
    return obj


@tm_bp.route("/projects/<project_id>/watch/<object_type>/<object_id>",
             methods=["POST"])
@login_required
def watch_object_route(project_id, object_type, object_id):
    project = _get_project_or_404(project_id)
    obj = _object_in_project_or_404(project, object_type, object_id)
    try:
        _row, changed = watch_object(current_user, object_type, obj.id, obj=obj)
        if changed:
            record_audit(current_user.username, "tm.watch.created",
                         f"{object_type}:{object_id}")
    except WatchError as exc:
        db.session.rollback()
        flash(exc.message, "error")
        return redirect(_safe_return_to(PROJECT_DETAIL_ENDPOINT, project_id=project.id))
    if changed:
        flash("Watching this object. Changes will appear in Watched changes.",
              "info")
    else:
        flash("You are already watching this object.", "info")
    return redirect(_safe_return_to(PROJECT_DETAIL_ENDPOINT, project_id=project.id))


@tm_bp.route("/projects/<project_id>/unwatch/<object_type>/<object_id>",
             methods=["POST"])
@login_required
def unwatch_object_route(project_id, object_type, object_id):
    project = _get_project_or_404(project_id)
    obj = _object_in_project_or_404(project, object_type, object_id)
    row = active_watch_for(current_user, object_type, obj.id)
    if unwatch_row(current_user, row):
        record_audit(current_user.username, "tm.watch.removed",
                     f"{object_type}:{object_id}")
        flash("Stopped watching this object.", "info")
    else:
        flash("You are not watching this object.", "info")
    return redirect(_safe_return_to(PROJECT_DETAIL_ENDPOINT, project_id=project.id))


@tm_bp.route("/settings/watching", methods=["GET", "POST"])
@login_required
def watch_settings():
    """MON-05 administrator retention setting; the worker performs cleanup."""
    if not getattr(current_user, "is_admin", False):
        abort(403)
    if request.method == "POST":
        try:
            days = int(request.form.get("retention_days") or 0)
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= 3650:
            flash("Watched-change retention must be between 1 and 3650 days.",
                  "error")
            return redirect(url_for(WATCH_SETTINGS_ENDPOINT))
        from ..audit_foundation import (AuditReasonRequired,
                                        require_submitted_reason,
                                        write_audit_record)
        try:
            reason = require_submitted_reason(audit_events.AUDIT_EVENT_SETTINGS_CHANGED)
        except AuditReasonRequired as exc:
            flash(str(exc), "error")
            return redirect(url_for(WATCH_SETTINGS_ENDPOINT))
        before = watch_retention_days()
        tm_set_setting("watch.retention_days", str(days))
        write_audit_record(
            current_user.username, "tm.settings.watching",
            f"retention {before} -> {days} days",
            event_code=audit_events.AUDIT_EVENT_SETTINGS_CHANGED, object_type="settings",
            object_id="tm.watching", reason=reason,
            changes={"retention_days": {"old": str(before), "new": str(days)}},
            enforce_reason=True)
        db.session.commit()
        flash("Watched-change settings saved.", "info")
        return redirect(url_for(WATCH_SETTINGS_ENDPOINT))
    return render_template(
        "tm/watch_settings.html", retention_days=watch_retention_days(),
        default_retention_days=DEFAULT_RETENTION_DAYS)


@tm_bp.context_processor
def _watching_context():
    """Unread count plus lazy per-object watch state for TM templates.

    Missing pre-migration tables must never break the application shell; a
    schema that predates MON simply has no watches.
    """
    try:
        if not current_user.is_authenticated or \
                not (request.endpoint or "").startswith("tm."):
            return {}
        def _state(object_type, object_id):
            try:
                return active_watch_for(current_user, object_type, object_id)
            except Exception:
                return None
        try:
            count = unread_count(current_user)
        except Exception:
            db.session.rollback()
            count = 0
        return {"tm_watch_unread_count": count,
                "tm_watch_state": _state}
    except Exception:
        return {}
