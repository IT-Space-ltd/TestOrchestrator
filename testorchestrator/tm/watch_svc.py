"""In-app watching services and change-feed projection (Delta2 MON).

The projection is deliberately database-local and in-app only. SQLAlchemy
flush inspection is used for the immutable object/version/link/relation
lifecycles so browser, copy, import, workflow and REST paths share one
implementation; no outbound notification machinery exists here.
"""

from __future__ import annotations

import time
from datetime import timedelta

from flask import g, has_request_context, url_for
from flask_login import current_user
from sqlalchemy import event, inspect as sa_inspect, or_

from ..extensions import db
from ..models import User
from ..modules import effective_tm_access
from .models import (TMProject, TMProjectMember, TMReqCaseLink, TMRequirement,
                     TMRequirementRelation, TMRequirementSpecification,
                     TMRequirementStatus, TMReviewComment, TMTestCase,
                     TMTestCaseRelation, TMTestCaseVersion,
                     TMRequirementVersion, TMVisibility, new_id, tm_setting, utcnow)
from .permissions import MATRIX, can_view_project, role_in_project
from .watch_models import (DEFAULT_RETENTION_DAYS, MAX_WATCHES_PER_USER,
                           TMWatch, TMWatchFeedEntry, WATCH_EVENT_TYPES,
                           WATCH_OBJECT_TYPES)

WATCHING_CAPABILITY = "watching"
OBJECT_CASE = "case"
OBJECT_REQUIREMENT = "requirement"
REQUIREMENT_SPECIFICATION_TYPE = "requirement_specification"
EVENT_NEW_VERSION = "new_version"
EVENT_STATUS_CHANGE = "status_change"
EVENT_LINK = "link"
EVENT_UNLINK = "unlink"
EVENT_COVERAGE_CHANGE = "coverage_change"
EVENT_REMOVAL = "removal"
ACTION_ADDED = "added"
ACTION_REMOVED = "removed"
FIELD_OWNER = "owner"
FIELD_STATUS = "status"
KEY_OBJECT_TYPE = "object_type"
KEY_OBJECT_ID = "object_id"
KEY_UNREAD = "unread"
SESSION_SCANNING_KEY = "tm_watch_scanning"


def status_change_summary(old, new) -> str:
    return (f"Status changed from {_enum_value(old) or 'none'} "
            f"to {_enum_value(new)}")


def coverage_change_summary(before: str, after: str) -> str:
    return (f"Coverage changed from {before.replace('_', ' ')} "
            f"to {after.replace('_', ' ')}")


def removal_summary(kind: str, label: str) -> str:
    return f"{kind} {label} was removed"


class WatchError(ValueError):
    """User-correctable watch operation failure."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def current_actor() -> str:
    """Best-effort actor for request, token API and worker-originated rows."""
    try:
        if has_request_context():
            api_user = getattr(g, "tm_api_user", None)
            if api_user is not None:
                return api_user.username
            if current_user.is_authenticated:
                return current_user.username
    except Exception:
        pass
    return "system"


def watch_object_row(object_type: str, object_id: str):
    if object_type == OBJECT_CASE:
        return db.session.get(TMTestCase, object_id or "")
    if object_type == OBJECT_REQUIREMENT:
        return db.session.get(TMRequirement, object_id or "")
    if object_type == REQUIREMENT_SPECIFICATION_TYPE:
        return db.session.get(TMRequirementSpecification, object_id or "")
    return None


def object_identity(object_type: str, obj) -> tuple[str, str]:
    """Identifier plus display title copied onto feed rows."""
    if obj is None:
        return "", ""
    if object_type == REQUIREMENT_SPECIFICATION_TYPE:
        return obj.title or "", obj.title or ""
    identifier = getattr(obj, "identifier", "") or ""
    title = ""
    try:
        version = obj.version_row()
        title = version.title if version is not None else ""
    except Exception:
        title = ""
    return identifier, title


def object_url(object_type: str, project_id: str, object_id: str) -> str:
    """Browser URL for an existing object; empty for removals."""
    try:
        if object_type == OBJECT_CASE:
            return url_for("tm.case_detail", project_id=project_id,
                           case_id=object_id)
        if object_type == OBJECT_REQUIREMENT:
            return url_for("tm.req_detail", project_id=project_id,
                           req_id=object_id)
        if object_type == REQUIREMENT_SPECIFICATION_TYPE:
            return url_for("tm.req_spec_detail", project_id=project_id,
                           spec_id=object_id)
    except Exception:
        return ""
    return ""


def can_watch_project_object(user, project) -> bool:
    """MON-01 + fixed matrix: any role with view rights may watch.

    Internal projects are read-only visible to non-members; those users are
    treated as viewers for watching because the matrix grants Watch objects
    to every TM role, including Viewer.
    """
    if project is None or not effective_tm_access(user):
        return False
    if not can_view_project(user, project):
        return False
    if getattr(user, "is_admin", False):
        return True
    role = role_in_project(user, project.id)
    if role is not None:
        return role in MATRIX.get(WATCHING_CAPABILITY, set())
    return project.visibility == TMVisibility.INTERNAL


def active_watch_count(user) -> int:
    return TMWatch.query.filter_by(user_id=user.id, active=True).count()


def _validate_watch_target(user, object_type: str, object_id: str,
                           obj=None):
    if object_type not in WATCH_OBJECT_TYPES:
        raise WatchError("Unsupported watch object type.", 400)
    obj = obj if obj is not None else watch_object_row(object_type, object_id)
    if obj is None:
        raise WatchError("Watched object not found.", 404)
    project = db.session.get(TMProject, obj.project_id)
    if project is None or not can_watch_project_object(user, project):
        raise WatchError("Watched object not found.", 404)
    return obj, project


def watch_object(user, object_type: str, object_id: str, *,
                 automatic: bool = False, obj=None):
    """Create or reactivate one watch; enforce the MON-05 1,000-object cap.

    Returns ``(watch, changed)``. Automatic watching never reactivates a row
    the user deliberately unwatched; manual watching does.
    """
    obj, project = _validate_watch_target(user, object_type, object_id, obj)
    row = TMWatch.query.filter_by(
        user_id=user.id, object_type=object_type, object_id=obj.id).first()
    if row is not None:
        if row.active:
            return row, False
        if automatic:
            return row, False
        if active_watch_count(user) >= MAX_WATCHES_PER_USER:
            raise WatchError(
                f"You already watch {MAX_WATCHES_PER_USER} objects.", 409)
        row.active = True
        row.project_id = project.id
        row.updated_at = utcnow()
        return row, True
    if active_watch_count(user) >= MAX_WATCHES_PER_USER:
        raise WatchError(
            f"You already watch {MAX_WATCHES_PER_USER} objects.", 409)
    row = TMWatch(id=new_id(), user_id=user.id, object_type=object_type,
                  object_id=obj.id, project_id=project.id,
                  active=True, automatic=automatic)
    db.session.add(row)
    return row, True


def active_watch_for(user, object_type: str, object_id: str):
    return TMWatch.query.filter_by(
        user_id=user.id, object_type=object_type, object_id=object_id,
        active=True).first()


def unwatch_row(user, row) -> bool:
    """Deactivate one watch and clear its personal unread backlog."""
    if row is None or row.user_id != user.id or not row.active:
        return False
    row.active = False
    row.updated_at = utcnow()
    now = utcnow()
    rows = TMWatchFeedEntry.query.filter_by(
        watch_id=row.id, read_at=None).all()
    for entry in rows:
        entry.read_at = now
    return True


def _pending_watches(session, object_type: str, object_id: str):
    return [row for row in session.new if isinstance(row, TMWatch)
            and row.object_type == object_type
            and row.object_id == object_id and row.active]


def publish_change(object_type: str, object_id: str, project_id: str,
                   event_type: str, summary: str, *, actor: str = "",
                   obj=None, session=None) -> int:
    """Append one feed row to every current active watcher.

    The function never commits: it participates in the domain operation's
    transaction, so a rolled-back edit cannot leave a phantom feed entry.
    """
    if object_type not in WATCH_OBJECT_TYPES or \
            event_type not in WATCH_EVENT_TYPES:
        return 0
    session = session or db.session
    watches = TMWatch.query.filter_by(
        object_type=object_type, object_id=object_id, active=True).all()
    seen = {row.id for row in watches}
    for row in _pending_watches(session, object_type, object_id):
        if row.id not in seen:
            watches.append(row)
            seen.add(row.id)
    if not watches:
        return 0
    obj = obj if obj is not None else watch_object_row(object_type, object_id)
    identifier, title = object_identity(object_type, obj)
    actor_name = actor or current_actor()
    created = 0
    for watch in watches:
        session.add(TMWatchFeedEntry(
            watch_id=watch.id, user_id=watch.user_id,
            project_id=project_id, object_type=object_type,
            object_id=object_id, object_identifier=identifier[:128],
            object_title=title[:255], event_type=event_type,
            summary=(summary or "")[:512], actor=actor_name[:64]))
        created += 1
    return created


def _label_for_case(case_id: str) -> str:
    case = db.session.get(TMTestCase, case_id)
    return case.identifier if case is not None else case_id[:8]


def _label_for_requirement(req_id: str) -> str:
    req = db.session.get(TMRequirement, req_id)
    return req.identifier if req is not None else req_id[:8]


def publish_req_case_link(link, action: str, *, actor: str = "") -> None:
    """Publish link/unlink entries on both traceability endpoints."""
    event_type = EVENT_LINK if action == EVENT_LINK else EVENT_UNLINK
    req_label = _label_for_requirement(link.requirement_id)
    case_label = _label_for_case(link.case_id)
    actor = actor or current_actor()
    publish_change(
        OBJECT_REQUIREMENT, link.requirement_id, link_requirement_project_id(link),
        event_type,
        f"{'Linked to' if event_type == 'link' else 'Unlinked from'} test case {case_label}",
        actor=actor)
    publish_change(
        OBJECT_CASE, link.case_id, link_case_project_id(link), event_type,
        f"{'Linked to' if event_type == 'link' else 'Unlinked from'} requirement {req_label}",
        actor=actor)


def link_requirement_project_id(link) -> str:
    req = db.session.get(TMRequirement, link.requirement_id)
    return req.project_id if req is not None else ""


def link_case_project_id(link) -> str:
    case = db.session.get(TMTestCase, link.case_id)
    return case.project_id if case is not None else ""


def publish_bulk_req_case_link_removal(links, *, actor: str = "") -> None:
    """Explicit projection for legacy bulk-delete paths that bypass ORM events."""
    rows = list(links)
    if not rows:
        return
    actor = actor or current_actor()
    by_req = {}
    for link in rows:
        publish_req_case_link(link, EVENT_UNLINK, actor=actor)
        by_req.setdefault(link.requirement_id, 0)
        by_req[link.requirement_id] += 1
    for req_id, removed in by_req.items():
        req = db.session.get(TMRequirement, req_id)
        if req is None:
            continue
        before_count = TMReqCaseLink.query.filter_by(requirement_id=req_id).count()
        before = _coverage_bucket(req.status, before_count)
        after = _coverage_bucket(req.status, max(0, before_count - removed))
        if before != after:
            publish_change(
                OBJECT_REQUIREMENT, req.id, req.project_id, EVENT_COVERAGE_CHANGE,
                coverage_change_summary(before, after),
                actor=actor, obj=req)


def publish_relation_change(row, action: str, *, actor: str = "") -> None:
    """Publish one case-relation addition/removal to both endpoints."""
    actor = actor or current_actor()
    source = _label_for_case(row.case_id)
    target = _label_for_case(row.related_case_id)
    verb = ACTION_ADDED if action == ACTION_ADDED else ACTION_REMOVED
    for case_id in {row.case_id, row.related_case_id}:
        case = db.session.get(TMTestCase, case_id)
        if case is None:
            continue
        publish_change(
            OBJECT_CASE, case_id, case.project_id, "relation_change",
            f"Relation {verb}: {source} {row.relation_type.value} {target}",
            actor=actor, obj=case)


def publish_bulk_case_relation_removal(rows, *, actor: str = "") -> None:
    for row in rows:
        publish_relation_change(row, ACTION_REMOVED, actor=actor)


def _enum_value(value) -> str:
    return getattr(value, "value", value or "")


def _coverage_bucket(status, linked_count: int) -> str:
    if status == TMRequirementStatus.NOT_TESTABLE:
        return "not_testable"
    return "covered" if linked_count else "uncovered"


def _status_history(obj, attribute: str):
    try:
        history = sa_inspect(obj).attrs[attribute].history
    except Exception:
        return None, None, False
    if not history.has_changes():
        return None, None, False
    old = history.deleted[0] if history.deleted else None
    new = getattr(obj, attribute)
    if old == new:
        return None, None, False
    return old, new, True


def _watch_user_by_username(username: str):
    if not username:
        return None
    return User.query.filter_by(username=username).first()


def _auto_watch_for_user(user, object_type: str, obj) -> None:
    if user is None or not getattr(user, "tm_auto_watch", False):
        return
    # Python-side identifier defaults are normally populated by the INSERT
    # itself. The watch row is written in the same flush, so materialize the
    # object's identifier explicitly before referencing it as a foreign target.
    if getattr(obj, "id", None) is None:
        obj.id = new_id()
    try:
        watch_object(user, object_type, obj.id, automatic=True, obj=obj)
    except WatchError:
        pass  # automatic watching is a preference, never a write blocker


def _auto_watch_owner_changed(obj, object_type: str) -> None:
    _old, new, changed = _status_history(obj, FIELD_OWNER)
    if not changed or not new:
        return
    user = _watch_user_by_username(str(new))
    _auto_watch_for_user(user, object_type, obj)


def _process_new_versions(rows, actor: str) -> None:
    for row in rows:
        if isinstance(row, TMTestCaseVersion) and row.version > 1:
            case = db.session.get(TMTestCase, row.case_id)
            if case is not None:
                publish_change(
                    OBJECT_CASE, case.id, case.project_id, EVENT_NEW_VERSION,
                    f"New version v{row.version} created: {row.change_note or row.title}",
                    actor=actor, obj=case)
        elif isinstance(row, TMRequirementVersion) and row.version > 1:
            req = db.session.get(TMRequirement, row.requirement_id)
            if req is not None:
                publish_change(
                    OBJECT_REQUIREMENT, req.id, req.project_id, EVENT_NEW_VERSION,
                    f"New version v{row.version} created: {row.change_note or row.title}",
                    actor=actor, obj=req)


def _process_new_comments(rows, actor: str) -> None:
    for row in rows:
        if not isinstance(row, TMReviewComment):
            continue
        case = db.session.get(TMTestCase, row.case_id)
        if case is not None:
            publish_change(
                OBJECT_CASE, case.id, case.project_id, "review_comment",
                f"New review comment by {row.author}: {row.text[:180]}",
                actor=actor, obj=case)


def _process_req_case_links(new_rows, deleted_rows, actor: str) -> set[str]:
    links_new = [row for row in new_rows if isinstance(row, TMReqCaseLink)]
    links_deleted = [row for row in deleted_rows if isinstance(row, TMReqCaseLink)]
    req_ids = {row.requirement_id for row in links_new + links_deleted}
    for row in links_new:
        publish_req_case_link(row, EVENT_LINK, actor=actor)
    for row in links_deleted:
        publish_req_case_link(row, EVENT_UNLINK, actor=actor)
    for req_id in req_ids:
        req = db.session.get(TMRequirement, req_id)
        if req is None:
            continue
        base_count = TMReqCaseLink.query.filter_by(requirement_id=req_id).count()
        added = sum(1 for row in links_new if row.requirement_id == req_id)
        removed = sum(1 for row in links_deleted if row.requirement_id == req_id)
        after_count = max(0, base_count + added - removed)
        old_status, _, status_changed = _status_history(req, FIELD_STATUS)
        before_status = old_status if status_changed else req.status
        before = _coverage_bucket(before_status, base_count)
        after = _coverage_bucket(req.status, after_count)
        if before != after:
            publish_change(
                OBJECT_REQUIREMENT, req.id, req.project_id, EVENT_COVERAGE_CHANGE,
                coverage_change_summary(before, after),
                actor=actor, obj=req)
    return req_ids


def _process_case_relations(new_rows, deleted_rows, actor: str) -> None:
    for row in new_rows:
        if isinstance(row, TMTestCaseRelation):
            publish_relation_change(row, ACTION_ADDED, actor=actor)
    for row in deleted_rows:
        if isinstance(row, TMTestCaseRelation):
            publish_relation_change(row, ACTION_REMOVED, actor=actor)


def _process_requirement_relations(new_rows, deleted_rows, actor: str) -> None:
    rows = [row for row in new_rows + deleted_rows
            if isinstance(row, TMRequirementRelation)]
    for row in rows:
        action = ACTION_ADDED if row in new_rows else ACTION_REMOVED
        source = _label_for_requirement(row.requirement_id)
        target = _label_for_requirement(row.related_requirement_id)
        for req_id in {row.requirement_id, row.related_requirement_id}:
            req = db.session.get(TMRequirement, req_id)
            if req is not None:
                publish_change(
                    OBJECT_REQUIREMENT, req_id, req.project_id, "relation_change",
                    f"Relation {action}: {source} {row.relation_type.value} {target}",
                    actor=actor, obj=req)


def _publish_status_if_changed(object_type: str, row, actor: str):
    old, new, changed = _status_history(row, FIELD_STATUS)
    if not changed:
        return None
    publish_change(
        object_type, row.id, row.project_id, EVENT_STATUS_CHANGE,
        status_change_summary(old, new), actor=actor, obj=row)
    return old, new


def _publish_status_coverage_change(row, old, new, actor: str) -> None:
    count = TMReqCaseLink.query.filter_by(requirement_id=row.id).count()
    before = _coverage_bucket(old, count)
    after = _coverage_bucket(new, count)
    if before == after:
        return
    publish_change(
        OBJECT_REQUIREMENT, row.id, row.project_id, EVENT_COVERAGE_CHANGE,
        coverage_change_summary(before, after), actor=actor, obj=row)


def _process_dirty_requirement(row, actor: str, coverage_req_ids: set[str]) -> None:
    status_change = _publish_status_if_changed(OBJECT_REQUIREMENT, row, actor)
    if status_change is None or row.id in coverage_req_ids:
        return
    old, new = status_change
    _publish_status_coverage_change(row, old, new, actor)


def _process_dirty_objects(rows, actor: str, coverage_req_ids: set[str]) -> None:
    for row in rows:
        if isinstance(row, TMTestCase):
            _publish_status_if_changed(OBJECT_CASE, row, actor)
        elif isinstance(row, TMRequirement):
            _process_dirty_requirement(row, actor, coverage_req_ids)
        elif isinstance(row, TMRequirementSpecification):
            _publish_status_if_changed(
                REQUIREMENT_SPECIFICATION_TYPE, row, actor)


def _process_removals(rows, actor: str) -> None:
    for row in rows:
        if isinstance(row, TMTestCase):
            publish_change(OBJECT_CASE, row.id, row.project_id, EVENT_REMOVAL,
                           removal_summary("Test case", row.identifier),
                           actor=actor, obj=row)
        elif isinstance(row, TMRequirement):
            publish_change(OBJECT_REQUIREMENT, row.id, row.project_id, EVENT_REMOVAL,
                           removal_summary("Requirement", row.identifier),
                           actor=actor, obj=row)
        elif isinstance(row, TMRequirementSpecification):
            publish_change(
                REQUIREMENT_SPECIFICATION_TYPE, row.id, row.project_id,
                EVENT_REMOVAL,
                removal_summary("Requirement specification", row.title),
                actor=actor, obj=row)


def _created_object_type(row) -> str:
    if isinstance(row, TMTestCase):
        return OBJECT_CASE
    if isinstance(row, TMRequirement):
        return OBJECT_REQUIREMENT
    if isinstance(row, TMRequirementSpecification):
        return REQUIREMENT_SPECIFICATION_TYPE
    return ""


def _created_object_candidates(rows, actor: str):
    candidates = []
    usernames = set()
    for row in rows:
        object_type = _created_object_type(row)
        if not object_type:
            continue
        candidates.append((object_type, row))
        usernames.update(
            username for username in (
                getattr(row, "created_by", "") or actor,
                getattr(row, FIELD_OWNER, "") or "")
            if username)
    return candidates, usernames


def _auto_watch_created_candidates(candidates, users, actor: str) -> None:
    for object_type, row in candidates:
        creator = getattr(row, "created_by", "") or actor
        _auto_watch_for_user(users.get(creator), object_type, row)
        owner = getattr(row, FIELD_OWNER, "") or ""
        if owner and owner != creator:
            _auto_watch_for_user(users.get(owner), object_type, row)


def _process_created_objects(rows, actor: str) -> None:
    candidates, usernames = _created_object_candidates(rows, actor)
    if not candidates or not usernames:
        return
    users = {user.username: user for user in User.query.filter(
        User.username.in_(sorted(usernames)),
        User.tm_auto_watch.is_(True)).all()}
    _auto_watch_created_candidates(candidates, users, actor)



def _process_owner_changes(rows) -> None:
    for row in rows:
        if isinstance(row, TMTestCase):
            _auto_watch_owner_changed(row, OBJECT_CASE)
        elif isinstance(row, TMRequirement):
            _auto_watch_owner_changed(row, OBJECT_REQUIREMENT)


def _watch_relevant_row(row) -> bool:
    return isinstance(row, (
        TMTestCase, TMRequirement, TMRequirementSpecification,
        TMTestCaseVersion, TMRequirementVersion, TMReviewComment,
        TMReqCaseLink, TMTestCaseRelation, TMRequirementRelation))


def _has_any_watches(session) -> bool:
    pending_or_dirty = list(session.new) + list(session.dirty)
    if any(isinstance(row, TMWatch) and row.active
           for row in pending_or_dirty):
        return True
    return db.session.query(TMWatch.id).filter(
        TMWatch.active.is_(True)).first() is not None


def _before_flush(session, _flush_context, _instances) -> None:
    """Project domain mutations into per-watcher rows atomically."""
    if session.info.get(SESSION_SCANNING_KEY):
        return
    session.info[SESSION_SCANNING_KEY] = True
    try:
        with session.no_autoflush:
            new_rows = list(session.new)
            dirty_rows = list(session.dirty)
            deleted_rows = list(session.deleted)
            actor = current_actor()
            _process_created_objects(new_rows, actor)
            _process_owner_changes(dirty_rows)
            if not any(_watch_relevant_row(row)
                       for row in new_rows + dirty_rows + deleted_rows):
                return
            if not _has_any_watches(session):
                return
            _process_new_versions(new_rows, actor)
            _process_new_comments(new_rows, actor)
            coverage_req_ids = _process_req_case_links(
                new_rows, deleted_rows, actor)
            _process_case_relations(new_rows, deleted_rows, actor)
            _process_requirement_relations(new_rows, deleted_rows, actor)
            _process_dirty_objects(dirty_rows, actor, coverage_req_ids)
            _process_removals(deleted_rows, actor)
    finally:
        session.info[SESSION_SCANNING_KEY] = False


def register_watch_events() -> None:
    """Attach the shared flush listener once per Python process."""
    if getattr(register_watch_events, "registered", False):
        return
    event.listen(db.Session, "before_flush", _before_flush)
    register_watch_events.registered = True


def watch_retention_days() -> int:
    try:
        value = int(tm_setting("watch.retention_days",
                               str(DEFAULT_RETENTION_DAYS)))
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_DAYS
    return min(3650, max(1, value))


WATCH_FEED_PRUNE_BATCH = 500
WATCH_FEED_PRUNE_INTERVAL_S = 300.0
_last_watch_feed_prune_monotonic = None


def prune_expired_watch_entries(
        now=None, limit: int = WATCH_FEED_PRUNE_BATCH) -> int:
    """MON-05 retention sweep in one bounded batch."""
    now = now or utcnow()
    cutoff = now - timedelta(days=watch_retention_days())
    ids = [row[0] for row in db.session.query(TMWatchFeedEntry.id).filter(
        TMWatchFeedEntry.created_at < cutoff).order_by(
        TMWatchFeedEntry.created_at).limit(limit).all()]
    if not ids:
        return 0
    count = TMWatchFeedEntry.query.filter(
        TMWatchFeedEntry.id.in_(ids)).delete(synchronize_session=False)
    if count:
        from ..audit_foundation import write_audit_record
        write_audit_record(
            "system", "tm.watch.retention_pruned",
            f"pruned {count} watched-change entries",
            event_code="system.retention_swept",
            object_type="watch_feed", object_id="expired",
            reason="scheduled watched-change retention policy execution",
            changes={"entries_pruned": {"old": 0, "new": int(count)}},
            enforce_reason=True)
        db.session.commit()
    return int(count or 0)


def prune_expired_watch_entries_periodically() -> int:
    global _last_watch_feed_prune_monotonic
    now_monotonic = time.monotonic()
    if (_last_watch_feed_prune_monotonic is not None
            and now_monotonic - _last_watch_feed_prune_monotonic
            < WATCH_FEED_PRUNE_INTERVAL_S):
        return 0
    _last_watch_feed_prune_monotonic = now_monotonic
    return prune_expired_watch_entries()


def visible_project_ids(user) -> set[str]:
    """Project ids currently visible without per-project membership queries."""
    if getattr(user, "is_admin", False):
        return {row.id for row in TMProject.query.with_entities(TMProject.id)}
    if not effective_tm_access(user):
        return set()
    ids = {row.id for row in TMProject.query.with_entities(TMProject.id).filter_by(
        visibility=TMVisibility.INTERNAL)}
    ids.update(row.project_id for row in TMProjectMember.query.with_entities(
        TMProjectMember.project_id).filter_by(user_id=user.id))
    return ids


def feed_query(user, filters=None):
    filters = filters or {}
    project_ids = visible_project_ids(user)
    query = db.session.query(TMWatchFeedEntry).join(
        TMWatch, TMWatchFeedEntry.watch_id == TMWatch.id).filter(
        TMWatchFeedEntry.user_id == user.id,
        TMWatch.active.is_(True),
        TMWatchFeedEntry.project_id.in_(project_ids or {""}))
    object_type = (filters.get(KEY_OBJECT_TYPE) or "").strip()
    if object_type in WATCH_OBJECT_TYPES:
        query = query.filter(TMWatchFeedEntry.object_type == object_type)
    event_type = (filters.get("event_type") or "").strip()
    if event_type in WATCH_EVENT_TYPES:
        query = query.filter(TMWatchFeedEntry.event_type == event_type)
    unread = (filters.get(KEY_UNREAD) or "").strip()
    if unread == "1":
        query = query.filter(TMWatchFeedEntry.read_at.is_(None))
    object_text = (filters.get("object") or "").strip()
    if object_text:
        pattern = f"%{object_text}%"
        query = query.filter(or_(
            TMWatchFeedEntry.object_identifier.ilike(pattern),
            TMWatchFeedEntry.object_title.ilike(pattern),
            TMWatchFeedEntry.object_id.ilike(pattern)))
    object_id = (filters.get(KEY_OBJECT_ID) or "").strip()
    if object_id:
        query = query.filter(TMWatchFeedEntry.object_id == object_id)
    return query.order_by(TMWatchFeedEntry.created_at.desc(),
                          TMWatchFeedEntry.id.desc())


def unread_count(user) -> int:
    return feed_query(user, {KEY_UNREAD: "1"}).count()


def entry_visible_to(user, entry) -> bool:
    if entry is None or entry.user_id != user.id:
        return False
    if entry.watch is None or not entry.watch.active:
        return False
    project = db.session.get(TMProject, entry.project_id)
    return project is not None and can_view_project(user, project)


def mark_entry_read(user, entry) -> bool:
    if not entry_visible_to(user, entry):
        return False
    if entry.read_at is None:
        entry.read_at = utcnow()
    return True


def mark_all_read(user, filters=None) -> int:
    rows = feed_query(user, filters).filter(
        TMWatchFeedEntry.read_at.is_(None)).all()
    now = utcnow()
    for row in rows:
        row.read_at = now
    return len(rows)


def watch_json(row) -> dict:
    obj = watch_object_row(row.object_type, row.object_id)
    identifier, title = object_identity(row.object_type, obj)
    return {
        "id": row.id, KEY_OBJECT_TYPE: row.object_type,
        KEY_OBJECT_ID: row.object_id, "project_id": row.project_id,
        "object_identifier": identifier, "object_title": title,
        "active": row.active, "automatic": row.automatic,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def feed_entry_json(row) -> dict:
    return {
        "id": row.id, "project_id": row.project_id,
        KEY_OBJECT_TYPE: row.object_type, KEY_OBJECT_ID: row.object_id,
        "object_identifier": row.object_identifier,
        "object_title": row.object_title,
        "event_type": row.event_type, "summary": row.summary,
        "actor": row.actor,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "read_at": row.read_at.isoformat() if row.read_at else None,
        KEY_UNREAD: row.read_at is None,
    }


register_watch_events()
