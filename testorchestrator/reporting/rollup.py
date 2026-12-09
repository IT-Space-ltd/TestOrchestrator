"""Incremental per-logical-run rollup refresh for report performance.

Derived data only: executions/test results stay authoritative. The worker
tick notices terminal logical-role executions finished since the watermark,
resolves their full retry chains (backward + forward), and recomputes one
rollup row per chain — recomputation is state-based and idempotent, so
watermark overlap and partial batches can never corrupt rows, only delay
them.
"""
from datetime import datetime, timezone

from sqlalchemy import or_

from ..analytics import LOGICAL_ROLES, TERMINAL
from ..dbcompat import datetime_bound, json_text
from ..execution import Execution, TestResult
from ..extensions import db
from ..models import ReportRunRollup

BATCH_SIZE = 200
WATERMARK_KEY = "report_rollup_watermark"
WATERMARK_ID_KEY = "report_rollup_watermark_id"


def _enum_value(v):
    return getattr(v, "value", v)


def _snapshot_framework(ex):
    snap = ex.snapshot()
    st = snap.get("source_target") or {}
    framework = st.get("framework") or ""
    if framework:
        return framework[:20]
    if (st.get("binding_id") or st.get("kind") or st.get("path")
            or ex.suite_id or snap.get("suite_id")):
        return "katalon"
    return "unknown"


def _chain_members(ex):
    """(root, members) for the full retry chain around any member:
    backward via retry_of links, forward via snapshot extraction,
    cycle-guarded. The root is the deepest backward member — the same
    grouping key analytics.head_id uses — regardless of role."""
    members, seen = [], set()
    cur = ex
    root = ex
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        members.append(cur)
        root = cur
        rid = cur.snapshot().get("retry_of") or ""
        cur = db.session.get(Execution, rid) if rid else None
    frontier = list(members)
    while frontier:
        nxt = []
        for m in frontier:
            children = Execution.query.filter(
                json_text(Execution.snapshot_json, "retry_of") == m.id).all()
            for c in children:
                if c.id not in seen:
                    seen.add(c.id)
                    members.append(c)
                    nxt.append(c)
        frontier = nxt
    return root, members


def _attempt(e):
    try:
        return int(e.snapshot().get("attempt") or 1)
    except (TypeError, ValueError):
        return 1


def _rollup_result_sources(final):
    # Case counts mirror _logical_result_sources exactly: the final attempt
    # plus same-project partition units for parent finals.
    sources = [final]
    if (final.role or "") == "parent":
        sources += Execution.query.filter_by(
            parent_id=final.id, project_id=final.project_id).all()
    return sources


def _rollup_case_counts(sources):
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    if not sources:
        return counts
    rows = (TestResult.query
            .with_entities(TestResult.status, db.func.count(TestResult.id))
            .filter(TestResult.execution_id.in_([s.id for s in sources]))
            .group_by(TestResult.status).all())
    for status, n in rows:
        key = _enum_value(status)
        if key in counts:
            counts[key] += n
    return counts


def _execution_duration_seconds(final):
    if not (final.started_at and final.finished_at):
        return None
    started, finished = final.started_at, final.finished_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    secs = (finished - started).total_seconds()
    return secs if secs >= 0 else None


def _recompute_chain(root, members) -> int:
    """Upsert the chain's rollup row. Returns 1 when a row was written."""
    logical = [m for m in members if (m.role or "") in LOGICAL_ROLES]
    if not logical:
        return 0
    logical.sort(key=_attempt)
    terminal = [m for m in logical if m.state in TERMINAL and m.finished_at]
    if not terminal:
        # No terminal member yet: the chain is invisible to logical-run
        # reports, so it must not have a rollup row either.
        ReportRunRollup.query.filter_by(head_id=root.id).delete()
        return 0
    final = terminal[-1]
    counts = _rollup_case_counts(_rollup_result_sources(final))
    duration = _execution_duration_seconds(final)
    row = ReportRunRollup.query.filter_by(head_id=root.id).first()
    if row is None:
        row = ReportRunRollup(head_id=root.id)
        db.session.add(row)
    row.project_id = final.project_id
    row.framework = _snapshot_framework(final)
    row.final_execution_id = final.id
    row.finished_at = final.finished_at
    row.outcome = _enum_value(final.outcome) or "none"
    row.duration_s = duration
    row.case_passed = counts["passed"]
    row.case_failed = counts["failed"]
    row.case_error = counts["error"]
    row.case_skipped = counts["skipped"]
    row.updated_at = datetime.now(timezone.utc)
    return 1


def rewind_watermark_for(finished_at):
    """Rewind the rollup watermark when a terminal execution is written
    with a finish time EARLIER than the current watermark.

    CI ingestion and imports are backfill-capable: junit timestamps are
    build-time, not arrival-time, so a delayed push can carry a finish
    time the watermark already advanced past. Equality is hazardous too:
    execution ids are random hex, not insertion-ordered, so a row at the
    exact watermark timestamp can sort before the watermark id and be
    skipped. Without the rewind such rows would never match the watermark
    filter — reports would silently drop them forever, not just delay
    them. The rewind is therefore inclusive (<=, empty id sorts before
    every hex id) and safe: boundary rows are recomputed idempotently, so
    reprocessing never corrupts, only redoes work."""
    if finished_at is None:
        return
    from .. import settings as settings_mod
    wm = settings_mod.get(WATERMARK_KEY, "")
    if not wm:
        return
    try:
        wm_dt = datetime.fromisoformat(wm)
    except ValueError:
        return  # corrupt watermark already triggers a full rebuild
    fin = finished_at
    # compare like-for-like: sqlite strips tzinfo, postgres keeps it
    if (fin.tzinfo is None) != (wm_dt.tzinfo is None):
        fin = fin.replace(tzinfo=None) if fin.tzinfo else fin
        wm_dt = wm_dt.replace(tzinfo=None) if wm_dt.tzinfo else wm_dt
    if fin <= wm_dt:
        settings_mod.set(WATERMARK_KEY, fin.isoformat())
        settings_mod.set(WATERMARK_ID_KEY, "")
        db.session.commit()


def refresh_report_rollups(batch_size: int = BATCH_SIZE) -> int:
    """Process one bounded batch; safe to call every worker tick.

    The (finished_at, id) watermark advances monotonically. Boundary rows
    are matched inclusively and recomputed idempotently, so a batch cut
    inside one timestamp can neither skip nor corrupt rows."""
    from .. import settings as settings_mod
    wm = settings_mod.get(WATERMARK_KEY, "")
    wm_id = settings_mod.get(WATERMARK_ID_KEY, "")
    q = Execution.query.filter(
        Execution.role.in_(LOGICAL_ROLES),
        Execution.state.in_(tuple(TERMINAL)),
        Execution.finished_at.isnot(None))
    if wm:
        try:
            wm_dt = datetime_bound(datetime.fromisoformat(wm))
            q = q.filter(or_(Execution.finished_at > wm_dt,
                             ((Execution.finished_at == wm_dt)
                              & (Execution.id > wm_id))))
        except ValueError:
            pass  # corrupt watermark: rebuild from scratch rather than skip
    batch = (q.order_by(Execution.finished_at.asc(), Execution.id.asc())
             .limit(batch_size).all())
    if not batch:
        return 0   # fully caught up — every terminal execution noticed
    chains, seen_roots = [], set()
    for ex in batch:
        root, members = _chain_members(ex)
        if root.id in seen_roots:
            continue
        seen_roots.add(root.id)
        chains.append((root, members))
    for root, members in chains:
        _recompute_chain(root, members)
    last = batch[-1]
    settings_mod.set(WATERMARK_KEY, last.finished_at.isoformat())
    settings_mod.set(WATERMARK_ID_KEY, last.id)
    db.session.commit()
    # Return the batch size (not rows written): callers use zero as the
    # "fully caught up" signal, and deduplicated chains must not fake it.
    return len(batch)


def ensure_rollup_current(max_rounds: int = 25) -> bool:
    """Catch the rollup up synchronously; False when still behind.

    Report reads must never silently miss executions that finished after
    the background tick's watermark — completeness beats speed, so the
    caller falls back to the live path when this returns False. Bounded
    at max_rounds batches so a huge backlog cannot block a request."""
    try:
        for _ in range(max_rounds):
            if refresh_report_rollups() == 0:
                return True
    except Exception:
        db.session.rollback()
    return False
