"""Scale-conscious audit-trail search helpers.

Audit pages first resolve the small ordered primary-key page through covering
indexes, then fetch only those rows. Fetching wide audit records directly in a
large filtered scan makes SQLite choose timestamp range indexes and sort the
whole matching set; the two-phase shape preserves the documented deterministic
ordering without materialising that set.
"""

from sqlalchemy.orm import joinedload

from .extensions import db
from .models import AuditEvent


def audit_actor_expression():
    """Canonical actor identity: structured actor key with legacy username fallback."""
    return db.func.coalesce(
        db.func.nullif(AuditEvent.actor_key, db.literal_column("''")), AuditEvent.username)


def audit_sort_column(sort: str):
    columns = {
        "actor": audit_actor_expression(),
        "event": AuditEvent.event_code,
        "object": AuditEvent.object_type,
        "project": AuditEvent.project_id,
        "outcome": AuditEvent.outcome,
        "source": AuditEvent.source,
        "request_id": AuditEvent.request_id,
        "date": AuditEvent.occurred_at,
    }
    try:
        return columns[sort]
    except KeyError as exc:
        raise ValueError(
            "sort must be actor, event, object, project, outcome, source, "
            "request_id or date") from exc


def paginate_audit_query(query, page: int, per_page: int, sort: str,
                         direction: str):
    """Return ``(rows, total)`` for one deterministic audit-search page.

    The public tie-breaker remains the audit id in the requested direction.
    Only primary keys are ordered at scale; the wide row fetch is bounded by
    the page size. This also avoids one identity lazy-load per rendered row.
    """
    if direction not in {"asc", "desc"}:
        raise ValueError("direction must be asc or desc")
    page = max(1, int(page or 1))
    per_page = max(1, int(per_page or 1))
    base = query.order_by(None)
    total = int(base.count())
    ascending = direction == "asc"
    column = audit_sort_column(sort or "date")
    primary = column.asc() if ascending else column.desc()
    tiebreaker = AuditEvent.id.asc() if ascending else AuditEvent.id.desc()
    id_rows = (base.with_entities(AuditEvent.id)
               .order_by(primary, tiebreaker)
               .offset((page - 1) * per_page)
               .limit(per_page)
               .all())
    ids = [int(row[0]) for row in id_rows]
    if not ids:
        return [], total
    rows = (AuditEvent.query.options(joinedload(AuditEvent.identity))
            .filter(AuditEvent.id.in_(ids))
            .all())
    by_id = {int(row.id): row for row in rows}
    return [by_id[row_id] for row_id in ids if row_id in by_id], total
