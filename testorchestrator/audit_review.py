"""Audit-review, coverage, exception and record-history services (GX-REV).

The module is deliberately storage-first: review completion, coverage linkage,
signature evidence and the audit record share one transaction. A failure in
any part rolls the whole completion back rather than leaving an unsigned
coverage claim.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select

from . import settings as settings_mod
from .audit_foundation import write_audit_record
from .dbcompat import datetime_bound
from .extensions import db
from .models import (AuditEvent, AuditException, AuditReview,
                     AuditReviewEntry, User)

REVIEW_OPEN = "open"
REVIEW_COMPLETED = "completed"
REVIEW_RESULTS = (
    "reviewed_no_exceptions",
    "reviewed_exceptions_noted",
    "follow_up_required",
)
REVIEW_RESULT_LABELS = {
    "reviewed_no_exceptions": "Reviewed, no exceptions",
    "reviewed_exceptions_noted": "Reviewed, exceptions noted",
    "follow_up_required": "Follow-up required",
}

AUDIT_CONFIGURATION_CHANGED_EVENT = "audit.configuration_changed"

# GX-REV-01 critical-event groups. Keys are stable because administrators may
# save a subset as the default critical filter; codes remain the canonical
# machine filter after legacy event names are classified at write time.
CRITICAL_EVENT_GROUPS = {
    "deletions": {
        "label": "Deletions",
        "codes": (
            "tm.object_deleted", "tm.baseline_deleted",
            "tm.attachment_deleted", "result.deleted", "user.deleted"),
    },
    "role_membership": {
        "label": "Role and membership changes",
        "codes": ("user.role_changed", "user.membership_changed"),
    },
    "result_corrections": {
        "label": "Result corrections",
        "codes": ("result.corrected",),
    },
    "configuration": {
        "label": "Configuration changes",
        "codes": (
            "settings.changed", "settings.secret_changed",
            "settings.storage_changed", AUDIT_CONFIGURATION_CHANGED_EVENT),
    },
    "module_switches": {
        "label": "Module switches",
        "codes": ("settings.module_switched",),
    },
    "signin_failures": {
        "label": "Failed and locked sign-ins",
        "codes": ("auth.signin.failure", "auth.lockout"),
    },
    "audit_exports": {
        "label": "Audit exports",
        "codes": ("audit.exported",),
    },
    "restores": {
        "label": "Restores",
        "codes": ("system.backup_restored",),
    },
    "retention": {
        "label": "Retention actions",
        "codes": ("settings.retention_changed", "system.retention_swept"),
    },
    "administrator_overrides": {
        "label": "Administrator overrides",
        "codes": ("security.admin_override",),
    },
}
DEFAULT_CRITICAL_FILTERS = tuple(CRITICAL_EVENT_GROUPS)

EVENT_CATEGORIES = {
    "security": {
        "label": "Security and users",
        "legacy_prefixes": ("auth.", "user.", "security.", "login.", "logout"),
        "object_types": ("user", "api_token"),
    },
    "configuration": {
        "label": "Configuration",
        "legacy_prefixes": ("settings.", "config."),
        "object_types": ("settings", "secret", "audit_configuration",
                         "project_configuration"),
    },
    "audit": {
        "label": "Audit system",
        "legacy_prefixes": ("audit.", "logs.export", "page.audit"),
        "object_types": ("audit_trail", "audit_export", "audit_review",
                         "audit_exception"),
    },
    "test_cases": {
        "label": "Test cases",
        "legacy_prefixes": ("tm.case", "tm.api.case", "tm.spec",
                            "tm.suite", "tm.api.suite"),
        "object_types": ("case", "test_case", "test_case_version",
                         "test_suite", "step", "case_relation"),
    },
    "requirements": {
        "label": "Requirements",
        "legacy_prefixes": ("tm.requirement", "tm.api.requirement", "tm.req"),
        "object_types": ("requirement", "requirement_version",
                         "requirement_specification", "requirement_group",
                         "requirement_source"),
    },
    "plans": {
        "label": "Plans, builds and executions",
        "legacy_prefixes": ("tm.plan", "tm.api.plan", "tm.build",
                            "tm.api.build", "tm.execution", "result."),
        "object_types": ("plan", "test_plan", "plan_entry", "build",
                         "execution", "execution_result", "execution_step",
                         "baseline", "milestone"),
    },
    "system": {
        "label": "System operations",
        "legacy_prefixes": ("system.", "backup.", "storage."),
        "object_types": ("system", "storage", "backup"),
    },
}

SETTINGS_PROCEDURE = "audit_review_procedure_reference"
SETTINGS_ALARM_DAYS = "audit_review_alarm_age_days"
SETTINGS_CRITICAL = "audit_review_critical_filters"


class AuditReviewError(ValueError):
    """Safe validation/authorisation failure for browser and REST callers."""


class SelfReviewError(AuditReviewError):
    pass


def utcnow():
    return datetime.now(timezone.utc)


def _iso(value):
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def parse_datetime(value, field: str, *, end=False):
    raw = (str(value or "").strip())
    if not raw:
        raise AuditReviewError(f"{field} is required")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AuditReviewError(f"{field} must be an ISO date or datetime") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if end and len(raw) == 10:
        parsed = parsed + timedelta(days=1) - timedelta(microseconds=1)
    return parsed.astimezone(timezone.utc)


def review_settings() -> dict:
    try:
        alarm_days = float(settings_mod.get(
            SETTINGS_ALARM_DAYS, settings_mod.get(
                "alarm_unreviewed_audit_age_days", 35.0)))
    except (TypeError, ValueError):
        alarm_days = 35.0
    try:
        critical = settings_mod.get(SETTINGS_CRITICAL,
                                    list(DEFAULT_CRITICAL_FILTERS))
    except Exception:
        critical = list(DEFAULT_CRITICAL_FILTERS)
    if not isinstance(critical, list):
        critical = list(DEFAULT_CRITICAL_FILTERS)
    critical = [key for key in critical if key in CRITICAL_EVENT_GROUPS]
    return {
        "procedure_reference": str(settings_mod.get(
            SETTINGS_PROCEDURE, "") or "")[:255],
        "alarm_age_days": max(1.0, min(alarm_days, 3650.0)),
        "critical_filters": critical or list(DEFAULT_CRITICAL_FILTERS),
    }


def save_review_settings(*, procedure_reference: str, alarm_age_days: float,
                         critical_filters, actor: User, reason: str) -> dict:
    from .audit_foundation import require_valid_reason
    reason = require_valid_reason(AUDIT_CONFIGURATION_CHANGED_EVENT, reason)
    old = review_settings()
    try:
        alarm_age_days = float(alarm_age_days)
    except (TypeError, ValueError) as exc:
        raise AuditReviewError("alarm age limit must be numeric") from exc
    if not 1 <= alarm_age_days <= 3650:
        raise AuditReviewError("alarm age limit must be between 1 and 3650 days")
    unknown = sorted(set(critical_filters or []) - set(CRITICAL_EVENT_GROUPS))
    if unknown:
        raise AuditReviewError("unknown critical-event filter: " + ", ".join(unknown))
    new = {
        "procedure_reference": (procedure_reference or "").strip()[:255],
        "alarm_age_days": alarm_age_days,
        "critical_filters": list(
            DEFAULT_CRITICAL_FILTERS if critical_filters is None
            else critical_filters),
    }
    settings_mod.set(SETTINGS_PROCEDURE, new["procedure_reference"])
    settings_mod.set(SETTINGS_ALARM_DAYS, new["alarm_age_days"])
    settings_mod.set(SETTINGS_CRITICAL, new["critical_filters"])
    settings_mod.set("alarm_unreviewed_audit_age_days", new["alarm_age_days"])
    write_audit_record(
        actor.username, "audit.review_settings.updated",
        "audit review settings updated", actor_user=actor,
        event_code=AUDIT_CONFIGURATION_CHANGED_EVENT,
        object_type="audit_configuration", object_id="review-settings",
        reason=reason, enforce_reason=True,
        changes={
            "procedure_reference": {
                "old": old["procedure_reference"],
                "new": new["procedure_reference"]},
            "alarm_age_days": {
                "old": old["alarm_age_days"], "new": new["alarm_age_days"]},
            "critical_filters": {
                "old": old["critical_filters"], "new": new["critical_filters"]},
        })
    return new


def critical_codes(filters=None) -> tuple[str, ...]:
    selected = tuple(DEFAULT_CRITICAL_FILTERS if filters is None else filters)
    codes = []
    for key in selected:
        meta = CRITICAL_EVENT_GROUPS.get(key)
        if meta:
            codes.extend(meta["codes"])
    return tuple(dict.fromkeys(codes))


def critical_predicate(filters=None):
    codes = critical_codes(filters)
    if not codes:
        return AuditEvent.id < 0
    return AuditEvent.event_code.in_(codes)


def category_predicate(category: str):
    """Category predicate that does not confuse object-neutral canonical codes.

    Delta-3 deliberately uses shared codes such as ``tm.object_changed``; the
    structured object type is therefore authoritative for new rows. Historical
    rows may have no object type, so their legacy free-form event key is used
    only as a fallback rather than as an additional broadening clause.
    """
    meta = EVENT_CATEGORIES.get((category or "").strip())
    if meta is None:
        return None
    clauses = []
    if meta["object_types"]:
        clauses.append(AuditEvent.object_type.in_(meta["object_types"]))
    legacy_clauses = [AuditEvent.event.like(prefix + "%")
                      for prefix in meta["legacy_prefixes"]]
    if legacy_clauses:
        clauses.append(and_(AuditEvent.object_type == "",
                            or_(*legacy_clauses)))
    return or_(*clauses) if clauses else AuditEvent.id < 0


def _object_scope_clause(plan_id="", build_id=""):
    """Object narrowing for plan/build review scopes.

    UUID coordinates are globally unique across TM object tables. Matching
    object_id therefore absorbs the singular/test-prefixed object-type drift
    in historical rows while still using the structured index rather than
    free-text detail matching.
    """
    ids = []
    if build_id:
        from .tm.models import TMBuild
        build = db.session.get(TMBuild, build_id)
        ids = ([str(build_id)] + _object_scope_ids_for_plan(
            build.plan_id, build_id=build_id)) if build is not None else []
    elif plan_id:
        ids = _object_scope_ids_for_plan(plan_id)
    ids = sorted(set(ids))
    return AuditEvent.object_id.in_(ids) if ids else AuditEvent.id < 0

def review_scope_query(review: AuditReview):
    query = AuditEvent.query.filter(
        AuditEvent.occurred_at >= datetime_bound(review.scope_start),
        AuditEvent.occurred_at <= datetime_bound(review.scope_end))
    if review.project_id:
        query = query.filter(AuditEvent.project_id == review.project_id)
    if review.build_id:
        query = query.filter(_object_scope_clause(build_id=review.build_id))
    elif review.plan_id:
        query = query.filter(_object_scope_clause(plan_id=review.plan_id))
    if review.event_category:
        predicate = category_predicate(review.event_category)
        if predicate is not None:
            query = query.filter(predicate)
    if review.critical_only:
        try:
            filters = json.loads(review.critical_filters or "[]")
        except ValueError:
            filters = []
        query = query.filter(critical_predicate(filters))
    return query


def _validate_review_project(project_id):
    if not project_id:
        return
    from .tm.models import TMProject
    if db.session.get(TMProject, project_id) is None:
        raise AuditReviewError("review project not found")


def _validate_review_plan(plan_id, project_id):
    if not plan_id:
        return
    from .tm.models import TMPlan
    plan = db.session.get(TMPlan, plan_id)
    if plan is None:
        raise AuditReviewError("review plan not found")
    if project_id and plan.project_id != project_id:
        raise AuditReviewError("the selected plan does not belong to the review project")


def _validate_review_build(build_id, plan_id, project_id):
    if not build_id:
        return
    from .tm.models import TMBuild, TMPlan
    build = db.session.get(TMBuild, build_id)
    if build is None:
        raise AuditReviewError("review build not found")
    plan = db.session.get(TMPlan, build.plan_id)
    if plan_id and build.plan_id != plan_id:
        raise AuditReviewError("the selected build does not belong to the selected plan")
    if project_id and plan is not None and plan.project_id != project_id:
        raise AuditReviewError("the selected build does not belong to the review project")


def validate_review_scope(*, scope_start, scope_end, project_id="",
                          plan_id="", build_id="", event_category=""):
    if scope_end < scope_start:
        raise AuditReviewError("the review end must not precede its start")
    if event_category and event_category not in EVENT_CATEGORIES:
        raise AuditReviewError("unknown event category")
    _validate_review_project(project_id)
    _validate_review_plan(plan_id, project_id)
    _validate_review_build(build_id, plan_id, project_id)


def create_review(actor: User, *, scope_start, scope_end, project_id="",
                  plan_id="", build_id="", event_category="",
                  critical_only=False, critical_filters=None,
                  comment="") -> AuditReview:
    validate_review_scope(
        scope_start=scope_start, scope_end=scope_end, project_id=project_id,
        plan_id=plan_id, build_id=build_id, event_category=event_category)
    selected = list(review_settings()["critical_filters"]
                    if critical_filters is None else critical_filters)
    unknown = sorted(set(selected) - set(CRITICAL_EVENT_GROUPS))
    if unknown:
        raise AuditReviewError("unknown critical-event filter: " + ", ".join(unknown))
    review = AuditReview(
        scope_start=scope_start, scope_end=scope_end,
        project_id=project_id or "", plan_id=plan_id or "",
        build_id=build_id or "", event_category=event_category or "",
        critical_only=bool(critical_only),
        critical_filters=json.dumps(selected),
        comment=(comment or "").strip()[:4000],
        procedure_reference=review_settings()["procedure_reference"],
        created_by_user_id=actor.id, created_by=actor.username)
    db.session.add(review)
    db.session.flush()
    write_audit_record(
        actor.username, "audit.review.created",
        f"audit review {review.id} created for {_iso(scope_start)}..{_iso(scope_end)}",
        actor_user=actor, event_code="audit.review_created",
        object_type="audit_review", object_id=review.id,
        project_id=project_id or "",
        changes={
            "scope_start": _iso(scope_start), "scope_end": _iso(scope_end),
            "project_id": project_id or "", "plan_id": plan_id or "",
            "build_id": build_id or "", "event_category": event_category or "",
            "critical_only": bool(critical_only),
            "critical_filters": selected,
        })
    return review


def _batch_items(iterable, size=500):
    batch = []
    for item in iterable:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _is_own_entry(row: AuditEvent, user: User) -> bool:
    if row.actor_user_id and row.actor_user_id == user.id:
        return True
    return not row.actor_user_id and user.username in {
        row.actor_key, row.username}


class _CanonicalIdListDigest:
    """Streaming SHA-256 of a canonical JSON integer-id array.

    Review scopes can be installation-wide. Keeping every signed event id in
    Python memory merely to serialize one JSON array would make large reviews
    needlessly memory-bound; the comma-separated fixed ordering is instead
    canonicalized incrementally and the payload records this digest.
    """

    def __init__(self):
        self._digest = hashlib.sha256()
        self._digest.update(b"[")
        self._count = 0

    def add(self, value: int) -> None:
        if self._count:
            self._digest.update(b",")
        self._digest.update(str(int(value)).encode("ascii"))
        self._count += 1

    def hexdigest(self) -> str:
        clone = self._digest.copy()
        clone.update(b"]")
        return clone.hexdigest()


def _canonical_review_payload(review: AuditReview, result: str,
                              event_ids_digest: str, event_id_count: int,
                              exceptions) -> dict:
    return {
        "id": review.id,
        "scope_start": _iso(review.scope_start),
        "scope_end": _iso(review.scope_end),
        "project_id": review.project_id,
        "plan_id": review.plan_id,
        "build_id": review.build_id,
        "event_category": review.event_category,
        "critical_only": bool(review.critical_only),
        "critical_filters": json.loads(review.critical_filters or "[]"),
        "result": result,
        "comment": review.comment,
        "procedure_reference": review.procedure_reference,
        "event_ids_sha256": event_ids_digest,
        "event_id_count": event_id_count,
        "exceptions": [
            {"id": row.id, "audit_event_id": row.audit_event_id,
             "comment": row.comment, "status": row.status,
             "owner_username": row.owner_username}
            for row in sorted(exceptions, key=lambda item: item.id)],
    }


def review_content_hash(review: AuditReview, result: str,
                        event_ids_digest: str, event_id_count: int,
                        exceptions) -> str:
    payload = _canonical_review_payload(
        review, result, event_ids_digest, event_id_count, exceptions)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def complete_review(actor: User, review: AuditReview, *, result: str,
                    auth=None, comment=""):
    """Complete and sign a review atomically.

    Entries generated by ``actor`` are counted but deliberately not linked as
    covered. They remain visible to coverage queries until a different
    authorised reviewer completes an overlapping review (GX-REV-04).
    """
    from .tm.signatures import sign_object
    if auth is None:
        raise AuditReviewError("audit review completion requires an electronic signature")
    if review.status != REVIEW_OPEN:
        raise AuditReviewError("completed audit reviews cannot be edited")
    if result not in REVIEW_RESULTS:
        raise AuditReviewError("invalid review result")
    exceptions = AuditException.query.filter_by(review_id=review.id).order_by(
        AuditException.flagged_at, AuditException.id).all()
    open_count = sum(1 for row in exceptions if row.status == "open")
    if result == "reviewed_no_exceptions" and exceptions:
        raise AuditReviewError(
            "reviewed/no-exceptions cannot be selected while exceptions are flagged")

    query = review_scope_query(review).order_by(AuditEvent.id)
    entry_count = 0
    signed_count = 0
    signed_ids_digest = _CanonicalIdListDigest()
    own_count = 0
    covered_now = 0
    for batch in _batch_items(query.yield_per(500)):
        ids = [row.id for row in batch]
        already = set(db.session.query(AuditReviewEntry.audit_event_id).filter(
            AuditReviewEntry.audit_event_id.in_(ids)).all())
        already = {row[0] for row in already}
        for row in batch:
            entry_count += 1
            if _is_own_entry(row, actor):
                own_count += 1
                continue
            signed_count += 1
            signed_ids_digest.add(row.id)
            if row.id in already:
                continue
            db.session.add(AuditReviewEntry(
                audit_event_id=row.id, review_id=review.id))
            covered_now += 1

    # Bind the signature to the complete in-scope event-id list and exception
    # state. Coverage rows are inserted in the same transaction; a signature
    # or audit-write failure therefore cannot leave partial reviewed coverage.
    digest = review_content_hash(
        review, result, signed_ids_digest.hexdigest(), signed_count,
        exceptions)
    signature = sign_object(
        actor, auth, action="audit_review_completion",
        object_type="audit_review", object_id=review.id,
        object_version="1", object_identifier=f"Audit review {review.id[:8]}",
        content_hash=digest, project_id=review.project_id,
        comment=comment, content_reference=f"audit.review/{review.id}")
    now = utcnow()
    review.status = REVIEW_COMPLETED
    review.result = result
    review.entry_count = entry_count
    review.signed_entry_count = signed_count
    review.own_entry_count = own_count
    review.completed_by_user_id = actor.id
    review.completed_by = actor.username
    review.completed_at = now
    review.signature_id = signature.id if signature is not None else ""
    write_audit_record(
        actor.username, "audit.review.completed",
        f"audit review {review.id} completed as {result}; "
        f"{signed_count} entries signed off, {own_count} own entries left open",
        actor_user=actor, event_code="audit.reviewed",
        object_type="audit_review", object_id=review.id,
        project_id=review.project_id,
        changes={
            "status": {"old": REVIEW_OPEN, "new": REVIEW_COMPLETED},
            "result": {"old": "", "new": result},
            "entry_count": entry_count,
            "signed_entry_count": signed_count,
            "own_entry_count": own_count,
            "newly_covered_entries": covered_now,
            "open_exceptions": open_count,
            "content_sha256": digest,
        })
    return review


def flag_exception(actor: User, review: AuditReview, audit_event_id: int,
                   *, comment: str, owner_username="") -> AuditException:
    if review.status != REVIEW_OPEN:
        raise AuditReviewError("completed audit reviews cannot be edited")
    comment = (comment or "").strip()
    if not comment:
        raise AuditReviewError("an exception comment is required")
    row = review_scope_query(review).filter(
        AuditEvent.id == int(audit_event_id)).first()
    if row is None:
        raise AuditReviewError("the audit entry is outside this review scope")
    existing = AuditException.query.filter_by(
        review_id=review.id, audit_event_id=row.id, status="open").first()
    if existing is not None:
        raise AuditReviewError("that audit entry already has an open exception in this review")
    owner = None
    if owner_username:
        owner = User.query.filter_by(username=owner_username.strip()).first()
        if owner is None:
            raise AuditReviewError("exception owner user not found")
    exception = AuditException(
        audit_event_id=row.id, review_id=review.id, comment=comment[:4000],
        owner_user_id=owner.id if owner else actor.id,
        owner_username=(owner.username if owner else actor.username),
        flagged_by_user_id=actor.id, flagged_by=actor.username)
    db.session.add(exception)
    db.session.flush()
    write_audit_record(
        actor.username, "audit.exception.flagged",
        f"audit event {row.id} flagged as exception in review {review.id}",
        actor_user=actor, event_code="audit.exception_flagged",
        object_type="audit_exception", object_id=exception.id,
        project_id=review.project_id,
        changes={"audit_event_id": row.id, "review_id": review.id,
                 "owner_username": exception.owner_username,
                 "comment": comment[:4000]})
    return exception


def exception_content_hash(exception: AuditException, resolution_comment: str) -> str:
    payload = {
        "id": exception.id,
        "audit_event_id": exception.audit_event_id,
        "review_id": exception.review_id,
        "comment": exception.comment,
        "owner_username": exception.owner_username,
        "resolution_comment": resolution_comment,
    }
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def resolve_exception(actor: User, exception: AuditException, *,
                      resolution_comment: str, auth=None, signature_comment=""):
    from .tm.signatures import sign_object
    if auth is None:
        raise AuditReviewError("audit exception resolution requires an electronic signature")
    if exception.status != "open":
        raise AuditReviewError("resolved audit exceptions cannot be edited")
    resolution_comment = (resolution_comment or "").strip()
    if not resolution_comment:
        raise AuditReviewError("a resolution comment is required")
    digest = exception_content_hash(exception, resolution_comment)
    signature = sign_object(
        actor, auth, action="audit_exception_resolution",
        object_type="audit_exception", object_id=exception.id,
        object_version="1",
        object_identifier=f"Audit exception {exception.id[:8]}",
        content_hash=digest, project_id="",
        comment=signature_comment,
        content_reference=f"audit.exception/{exception.id}")
    now = utcnow()
    exception.status = "resolved"
    exception.resolution_comment = resolution_comment[:4000]
    exception.resolved_by_user_id = actor.id
    exception.resolved_by = actor.username
    exception.resolved_at = now
    exception.resolution_signature_id = signature.id if signature is not None else ""
    write_audit_record(
        actor.username, "audit.exception.resolved",
        f"audit exception {exception.id} resolved",
        actor_user=actor, event_code="audit.exception_resolved",
        object_type="audit_exception", object_id=exception.id,
        changes={
            "status": {"old": "open", "new": "resolved"},
            "resolution_comment": resolution_comment[:4000],
            "content_sha256": digest,
        })
    return exception


def _uncovered_clause():
    return AuditEvent.id.notin_(select(AuditReviewEntry.audit_event_id))


def unreviewed_query(*, project_id="", start=None, end=None,
                     business_only=False):
    query = AuditEvent.query.filter(_uncovered_clause())
    if project_id:
        query = query.filter(AuditEvent.project_id == project_id)
    if start is not None:
        query = query.filter(AuditEvent.occurred_at >= datetime_bound(start))
    if end is not None:
        query = query.filter(AuditEvent.occurred_at <= datetime_bound(end))
    if business_only:
        # Plan/build informational counts are about the records under review,
        # not the recursive act of reviewing itself. Review/signature events
        # remain part of installation-wide coverage for later reviewers.
        query = query.filter(
            ~AuditEvent.event_code.in_([
                "audit.reviewed", "audit.review_created",
                "audit.exception_flagged", "audit.exception_resolved",
                "audit.signature_applied", "audit.signature_failed"]),
            ~AuditEvent.object_type.in_(["audit_review", "audit_exception"]))
    return query


def unreviewed_count(project_id="", *, start=None, end=None,
                     business_only=False) -> int:
    return unreviewed_query(
        project_id=project_id, start=start, end=end,
        business_only=business_only).count()


def oldest_unreviewed(project_id=""):
    return unreviewed_query(project_id=project_id).order_by(
        AuditEvent.occurred_at, AuditEvent.id).first()


def coverage_summary(limit=100) -> dict:
    oldest = oldest_unreviewed()
    now = utcnow()
    age_days = 0.0
    if oldest is not None:
        occurred = oldest.occurred_at
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (now - occurred).total_seconds() / 86400)
    day = func.date(AuditEvent.occurred_at)
    rows = db.session.query(
        day.label("day"), AuditEvent.project_id.label("project_id"),
        func.count(AuditEvent.id).label("count"),
        func.min(AuditEvent.occurred_at).label("oldest")).filter(
        _uncovered_clause()).group_by(day, AuditEvent.project_id).order_by(
        func.min(AuditEvent.occurred_at)).limit(limit).all()
    settings = review_settings()
    return {
        "oldest_unreviewed_at": _iso(oldest.occurred_at) if oldest else "",
        "oldest_unreviewed_age_days": round(age_days, 3),
        "alarm_age_days": settings["alarm_age_days"],
        "alarm_exceeded": age_days > settings["alarm_age_days"],
        "unreviewed_total": unreviewed_query().count(),
        "periods": [
            {"date": str(row.day), "project_id": row.project_id or "",
             "count": row.count, "oldest_at": _iso(row.oldest)}
            for row in rows],
    }


def project_unreviewed_count(project_id, *, start=None, end=None) -> int:
    return unreviewed_count(project_id, start=start, end=end,
                            business_only=True)


def object_unreviewed_count(object_ids, *, start=None, end=None) -> int:
    ids = sorted({str(value) for value in object_ids if value})
    if not ids:
        return 0
    return unreviewed_query(start=start, end=end, business_only=True).filter(
        AuditEvent.object_id.in_(ids)).count()


def plan_unreviewed_count(plan) -> int:
    return object_unreviewed_count(
        _object_scope_ids_for_plan(plan.id), start=plan.created_at)


def build_unreviewed_count(build) -> int:
    return object_unreviewed_count(
        _ids_for_build(build), start=build.created_at)


def build_close_review_blocker(build) -> str:
    """Empty when review coverage permits closure; otherwise display-safe text."""
    from .tm.models import TMPlan
    plan = db.session.get(TMPlan, build.plan_id)
    if plan is None:
        return "the build plan is missing"
    from .tm.models import TMProject
    project = db.session.get(TMProject, plan.project_id)
    if project is None or not getattr(
            project, "opt_require_audit_review_before_build_close", False):
        return ""
    until = utcnow()
    count = object_unreviewed_count(
        _ids_for_build(build), start=build.created_at, end=until)
    if count:
        return (f"{count} audit entries in this build's period are not covered "
                "by a completed signed review; complete an audit review before "
                "closing the build")
    return ""


# ---------- history of this record (GX-REV-09) ----------


def _attachment_ids(project_id, pairs):
    """Collect attachment/evidence row ids for exact typed object pairs."""
    from .tm.attachment_models import TMAttachment
    grouped = {}
    for object_type, object_ids in pairs.items():
        values = sorted({str(value) for value in object_ids if value})
        if values:
            grouped[object_type] = values
    ids = []
    for object_type, values in grouped.items():
        for pos in range(0, len(values), 500):
            ids.extend(row.id for row in TMAttachment.query.filter_by(
                project_id=project_id, object_type=object_type).filter(
                TMAttachment.object_id.in_(values[pos:pos + 500])).all())
    return ids


def _object_link_ids(project_id, object_ids):
    """Collect bridge-link row ids whose TM side is one of these objects."""
    try:
        from .tm.link_models import TMObjectLink, TMProjectLink
    except Exception:
        return []
    values = sorted({str(value) for value in object_ids if value})
    if not values:
        return []
    link_ids = [row.id for row in TMProjectLink.query.filter_by(
        tm_project_id=project_id).all()]
    if not link_ids:
        return []
    ids = []
    for pos in range(0, len(values), 500):
        ids.extend(row.id for row in TMObjectLink.query.filter(
            TMObjectLink.project_link_id.in_(link_ids),
            TMObjectLink.tm_object_id.in_(values[pos:pos + 500])).all())
    return ids


def _ids_for_case(case):
    from .tm.models import TMTestCaseVersion, TMStep
    ids = [case.id]
    versions = TMTestCaseVersion.query.filter_by(case_id=case.id).all()
    ids.extend(row.id for row in versions)
    # Structured writes have used both the version row id and the stable
    # case-id:version-number reference. Both are aliases for the same child.
    ids.extend(f"{case.id}:{row.version}" for row in versions)
    ids.extend(f"case:{case.id}:{row.version}" for row in versions)
    step_ids = []
    if versions:
        step_ids = [row.id for row in TMStep.query.filter(
            TMStep.version_id.in_([row.id for row in versions])).all()]
    ids.extend(step_ids)
    ids.extend(_attachment_ids(case.project_id, {
        "case": [case.id], "step": step_ids}))
    ids.extend(_object_link_ids(case.project_id, ids))
    return sorted(set(ids))


def _ids_for_requirement(requirement):
    from .tm.models import TMRequirementVersion
    ids = [requirement.id]
    versions = TMRequirementVersion.query.filter_by(
        requirement_id=requirement.id).all()
    ids.extend(row.id for row in versions)
    ids.extend(f"{requirement.id}:{row.version}" for row in versions)
    ids.extend(f"requirement:{requirement.id}:{row.version}" for row in versions)
    ids.extend(_attachment_ids(requirement.project_id, {
        "requirement": [requirement.id]}))
    ids.extend(_object_link_ids(requirement.project_id, ids))
    return sorted(set(ids))


def _ids_for_plan(plan):
    ids = sorted(set(_object_scope_ids_for_plan(plan.id)))
    from .tm.exec_models import TMExecution, TMExecutionStep
    from .tm.models import TMBuild
    execution_ids = [row.id for row in TMExecution.query.filter_by(plan_id=plan.id).all()]
    step_ids = []
    if execution_ids:
        step_ids = [row.id for row in TMExecutionStep.query.filter(
            TMExecutionStep.execution_id.in_(execution_ids)).all()]
    build_ids = [row.id for row in TMBuild.query.filter_by(plan_id=plan.id).all()]
    ids.extend(_attachment_ids(plan.project_id, {
        "plan": [plan.id], "build": build_ids,
        "execution": execution_ids, "execution_step": step_ids}))
    ids.extend(_object_link_ids(plan.project_id, ids))
    return sorted(set(ids))


def _version_object_ids(case_id, version) -> list[str]:
    """All persisted coordinate spellings for one case-version child."""
    return [str(version.id), f"{case_id}:{version.version}",
            f"case:{case_id}:{version.version}"]


def _object_scope_ids_for_plan(plan_id, build_id=""):
    """Object coordinates governed by a plan or one build within it.

    Plan narrowing would be nearly meaningless if it covered only the plan row:
    the audited content users review is the pinned cases/versions/steps,
    entries, builds, executions and execution-step evidence. Resolving those
    immutable UUID coordinates once keeps review scopes and coverage badges
    semantically identical while still using indexed object_id equality.
    """
    from .tm.exec_models import TMExecution, TMExecutionStep
    from .tm.models import (TMBuild, TMPlanEntry, TMStep, TMTestCaseVersion)
    ids = [str(plan_id)]
    build_query = TMBuild.query.filter_by(plan_id=plan_id)
    if build_id:
        build_query = build_query.filter_by(id=build_id)
    build_ids = [row.id for row in build_query.all()]
    entries = TMPlanEntry.query.filter_by(plan_id=plan_id).all()
    execution_query = TMExecution.query.filter_by(plan_id=plan_id)
    if build_id:
        execution_query = execution_query.filter_by(build_id=build_id)
    executions = execution_query.all()
    execution_ids = [row.id for row in executions]
    ids.extend(build_ids)
    ids.extend(row.id for row in entries)
    ids.extend(execution_ids)
    if execution_ids:
        ids.extend(row.id for row in TMExecutionStep.query.filter(
            TMExecutionStep.execution_id.in_(execution_ids)).all())

    case_ids = sorted({row.case_id for row in entries if row.case_id} |
                      {row.case_id for row in executions if row.case_id})
    ids.extend(case_ids)
    version_ids = {row.pinned_version_id for row in entries
                   if row.pinned_version_id}
    version_ids.update(row.case_version_id for row in executions
                       if row.case_version_id)
    versions = []
    if version_ids:
        versions = TMTestCaseVersion.query.filter(
            TMTestCaseVersion.id.in_(sorted(version_ids))).all()
    # Older audits sometimes referenced a version only through its case and
    # number, not the row UUID. Include those aliases for pinned versions.
    for version in versions:
        ids.extend(_version_object_ids(version.case_id, version))
    step_version_ids = [row.id for row in versions]
    if step_version_ids:
        ids.extend(row.id for row in TMStep.query.filter(
            TMStep.version_id.in_(step_version_ids)).all())
    return sorted({str(value) for value in ids if value})

def _ids_for_build(build):
    from .tm.exec_models import TMExecution, TMExecutionStep
    from .tm.models import TMPlan
    plan = db.session.get(TMPlan, build.plan_id)
    ids = _object_scope_ids_for_plan(build.plan_id, build_id=build.id)
    execution_ids = [row.id for row in TMExecution.query.filter_by(
        build_id=build.id).all()]
    step_ids = []
    if execution_ids:
        step_ids = [row.id for row in TMExecutionStep.query.filter(
            TMExecutionStep.execution_id.in_(execution_ids)).all()]
    if plan is not None:
        ids.extend(_attachment_ids(plan.project_id, {
            "build": [build.id], "execution": execution_ids,
            "execution_step": step_ids}))
        ids.extend(_object_link_ids(plan.project_id, ids))
    return sorted(set(ids))

def _ids_for_execution(execution):
    from .tm.exec_models import TMExecutionStep
    from .tm.models import TMPlan
    ids = [execution.id]
    step_ids = [row.id for row in TMExecutionStep.query.filter_by(
        execution_id=execution.id).all()]
    ids.extend(step_ids)
    plan = db.session.get(TMPlan, execution.plan_id)
    if plan is not None:
        ids.extend(_attachment_ids(plan.project_id, {
            "execution": [execution.id], "execution_step": step_ids}))
        ids.extend(_object_link_ids(plan.project_id, ids))
    return sorted(set(ids))


HISTORY_OBJECT_TYPES = {
    "case": {
        "", "case", "test_case", "testcase", "case_version",
        "test_case_version", "step", "test_step", "case_step",
        "attachment", "attachment_evidence", "object_link",
        "tm_object_link", "req_case_link",
    },
    "requirement": {
        "", "requirement", "test_requirement", "requirement_version",
        "test_requirement_version", "attachment", "attachment_evidence",
        "object_link", "tm_object_link", "req_case_link",
    },
    "plan": {
        "", "plan", "test_plan", "plan_entry", "test_plan_entry",
        "build", "test_build", "execution", "execution_result",
        "test_execution", "step_result", "execution_step",
        "test_execution_step", "baseline", "attachment",
        "attachment_evidence", "object_link", "tm_object_link",
    },
    "build": {
        "", "build", "test_build", "execution", "execution_result",
        "test_execution", "step_result", "execution_step",
        "test_execution_step", "attachment", "attachment_evidence",
        "object_link", "tm_object_link",
    },
    "execution": {
        "", "execution", "execution_result", "test_execution",
        "step_result", "execution_step", "test_execution_step",
        "attachment", "attachment_evidence", "object_link",
        "tm_object_link",
    },
}

def history_target(project, object_type: str, object_id: str):
    """Resolve and authorise-independent target metadata.

    Route callers perform the project sight gate before this function. The
    object must belong to that project; otherwise it is indistinguishable from
    missing and returns None.
    """
    from .tm.exec_models import TMExecution
    from .tm.models import (TMBuild, TMPlan, TMRequirement, TMTestCase)
    kind = (object_type or "").strip().lower()
    if kind in {"result", "execution_result"}:
        kind = "execution"
    loaders = {
        "case": (TMTestCase, lambda obj: obj.project_id == project.id,
                 lambda obj: obj.identifier, _ids_for_case),
        "requirement": (TMRequirement, lambda obj: obj.project_id == project.id,
                        lambda obj: obj.identifier, _ids_for_requirement),
        "plan": (TMPlan, lambda obj: obj.project_id == project.id,
                 lambda obj: obj.identifier, _ids_for_plan),
        "build": (TMBuild, lambda obj: obj.plan is not None and obj.plan.project_id == project.id,
                  lambda obj: obj.name, _ids_for_build),
        "execution": (TMExecution,
                      lambda obj: db.session.get(TMPlan, obj.plan_id) is not None
                      and db.session.get(TMPlan, obj.plan_id).project_id == project.id,
                      lambda obj: f"result {obj.sequence}", _ids_for_execution),
    }
    if kind not in loaders:
        return None
    model, belongs, labeler, ids_fn = loaders[kind]
    obj = db.session.get(model, object_id)
    if obj is None or not belongs(obj):
        return None
    return {"kind": kind, "object": obj, "label": labeler(obj),
            "object_ids": ids_fn(obj)}


def record_history_query(project, object_type: str, object_id: str, filters=None):
    target = history_target(project, object_type, object_id)
    if target is None:
        return None, None
    query = AuditEvent.query.filter(
        AuditEvent.object_id.in_(target["object_ids"]),
        AuditEvent.object_type.in_(sorted(
            HISTORY_OBJECT_TYPES.get(target["kind"], {""}))))
    filters = filters or {}
    actor = (filters.get("actor") or "").strip()
    if actor:
        query = query.filter(or_(AuditEvent.actor_key == actor,
                                 AuditEvent.username == actor))
    for key, column in (
        ("event_code", AuditEvent.event_code),
        ("outcome", AuditEvent.outcome),
        ("source", AuditEvent.source),
        ("request_id", AuditEvent.request_id),
    ):
        value = (filters.get(key) or "").strip()
        if value:
            query = query.filter(column == value)
    start = (filters.get("from") or "").strip()
    end = (filters.get("to") or "").strip()
    if start:
        query = query.filter(AuditEvent.occurred_at >= datetime_bound(
            parse_datetime(start, "from")))
    if end:
        query = query.filter(AuditEvent.occurred_at <= datetime_bound(
            parse_datetime(end, "to", end=True)))
    ascending = (filters.get("order") or "asc") != "desc"
    query = query.order_by(
        AuditEvent.occurred_at.asc() if ascending else AuditEvent.occurred_at.desc(),
        AuditEvent.id.asc() if ascending else AuditEvent.id.desc())
    return target, query
