"""Manual execution records (spec §7.10).

An execution is immutable once written: re-execution appends a new
record and the latest one is the effective result (EXE-07/EXE-20).
Corrections within the grace period update the executor's own latest
record in place and are audited (EXE-08).
"""

import enum
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import event
from sqlalchemy.orm import validates

from ..extensions import db
from .models import new_id, tm_enum  # noqa: F401  (new_id re-exported for callers)
from .rich_text import sanitize_markdown_source


def utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TMResultStatus(str, enum.Enum):
    """EXE-03 base statuses; custom statuses map onto these categories."""

    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"

    @property
    def label(self):
        return self.value.capitalize()


class TMResultOrigin(str, enum.Enum):
    MANUAL = "manual"
    AUTOMATED = "automated"
    # XCH-06: imported historic executions are distinguishable from both
    # native manual recording and automated intake/projection.
    IMPORT = "import"

    @property
    def label(self):
        return self.value.capitalize()


NOT_RUN_STATUS = "not run"


class TMExecution(db.Model):
    """EXE-05: who, when, build, platform, case version, notes."""

    __tablename__ = "tm_executions"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    plan_id = db.Column(db.String(32), db.ForeignKey("tm_plans.id"),
                        nullable=False, index=True)
    case_id = db.Column(db.String(32), db.ForeignKey("tm_test_cases.id"),
                        nullable=False, index=True)
    build_id = db.Column(db.String(32), db.ForeignKey("tm_builds.id"),
                         nullable=False, index=True)
    # Null platform = the plan has no platforms (the single implicit run).
    platform_id = db.Column(db.String(32), db.ForeignKey("tm_platforms.id"),
                            nullable=True, index=True)
    # INV-03: optional "run on" test environment item. Kept when the item
    # is deactivated; referenced items cannot be deleted.
    inventory_item_id = db.Column(
        db.String(32), db.ForeignKey("tm_inventory_items.id"),
        nullable=True, index=True)
    case_version_id = db.Column(
        db.String(32), db.ForeignKey("tm_test_case_versions.id"),
        nullable=False)
    status = db.Column(tm_enum(TMResultStatus), nullable=False)
    origin = db.Column(tm_enum(TMResultOrigin), nullable=False,
                       default=TMResultOrigin.MANUAL)
    executor = db.Column(db.String(64), nullable=False)
    executed_at = db.Column(db.DateTime, nullable=False,
                            default=utcnow_naive)
    # RES-01/04: recorded_at is the immutable system ingestion time used
    # for result ordering. executed_at remains the source/execution time
    # and may be older for imported or projected results.
    recorded_at = db.Column(db.DateTime, nullable=False,
                            default=utcnow_naive, index=True)
    sequence = db.Column(db.Integer, nullable=False, unique=True,
                         server_default="0")
    duration_seconds = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=False, default="")
    corrections = db.Column(db.Integer, nullable=False, default=0)
    # LNK-43 automated projection provenance. The key is the stable
    # logical TO result identity inside the execution (plus the attempt in
    # every-attempt mode); metadata JSON carries attempt/time/runtime/
    # target/deep links without duplicating evidence.
    automation_key = db.Column(db.String(96), nullable=True, index=True)
    automation_json = db.Column(db.Text, nullable=False, default="{}")

    inventory_item = db.relationship("TMInventoryItem", lazy="joined")
    step_results = db.relationship("TMExecutionStep", backref="execution",
                                   cascade="all, delete-orphan",
                                   order_by="TMExecutionStep.position")

    def automation(self) -> dict:
        """LNK-43 provenance payload for automated projections."""
        try:
            return json.loads(self.automation_json or "{}")
        except ValueError:
            return {}


class TMExecutionSequence(db.Model):
    """Portable strictly increasing execution-record sequence counter."""

    __tablename__ = "tm_execution_sequence"

    id = db.Column(db.Integer, primary_key=True)
    value = db.Column(db.Integer, nullable=False, default=0)


def _allocate_execution_sequence(connection) -> int:
    """Atomically allocate the next global execution sequence number.

    SQLite and PostgreSQL — the two supported backends — implement this
    single-row upsert as one atomic statement, so concurrent creators
    cannot receive the same value.
    """
    result = connection.exec_driver_sql(
        "INSERT INTO tm_execution_sequence (id, value) VALUES (1, 1) "
        "ON CONFLICT(id) DO UPDATE SET value = "
        "tm_execution_sequence.value + 1 RETURNING value")
    return int(result.scalar_one())


@event.listens_for(TMExecution, "before_insert")
def _assign_execution_sequence(_mapper, connection, target):
    if target.recorded_at is None:
        target.recorded_at = utcnow_naive()
    # Backup/restore reinserts immutable historical rows with their exact
    # sequence already set. Normal product writes leave the column at its
    # zero/None default and allocate the next gap-free value here.
    if target.sequence:
        return
    target.sequence = _allocate_execution_sequence(connection)


class TMExecutionStep(db.Model):
    """EXE-04: per-step result with optional actual-result Markdown note."""

    __tablename__ = "tm_execution_steps"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    execution_id = db.Column(db.String(32), db.ForeignKey("tm_executions.id"),
                             nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(tm_enum(TMResultStatus), nullable=True)
    actual = db.Column(db.Text, nullable=False, default="")

    @validates("actual")
    def _sanitize_actual_markdown(self, _key, value):
        return sanitize_markdown_source(value)


# ---------- queries used across the module ----------


def _execution_time_key(value) -> float:
    if value is None:
        return 0.0
    if getattr(value, "tzinfo", None) is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def execution_order_key(row):
    """RES-01 ordering key: recorded time first, then sequence.

    The source execution timestamp is deliberately absent here. Imported
    and intake results retain it in ``executed_at`` while their position in
    result ordering is fixed at ingestion time and never moves afterwards.
    """
    return (_execution_time_key(getattr(row, "recorded_at", None)),
            getattr(row, "sequence", None) or 0)


def execution_order_clause(descending=True):
    """SQL ORDER BY clauses implementing the shared RES-01 ordering."""
    if descending:
        return (TMExecution.recorded_at.desc(), TMExecution.sequence.desc())
    return (TMExecution.recorded_at.asc(), TMExecution.sequence.asc())


RESULT_DEFINITION_CURRENT = (
    "Current result in a build: the latest result per case, build and "
    "platform, resolved as the effective record under the plan's configured "
    "result precedence; latest-wins ordering is recorded time then sequence.")
RESULT_DEFINITION_LATEST = (
    "Latest overall result: newest record for the case and platform across "
    "all builds of the plan, ordered by recorded time then sequence.")
RESULT_DEFINITION_EARLIER = (
    "Earlier-build result: informational only; never counted in the "
    "selected build's metrics.")
RESULT_DEFINITION_HISTORY = (
    "Execution history: every immutable record ordered by recorded time "
    "then sequence.")


def executions_for(plan_id, case_id, build_id, platform_id):
    q = TMExecution.query.filter_by(plan_id=plan_id, case_id=case_id,
                                    build_id=build_id)
    if platform_id:
        q = q.filter_by(platform_id=platform_id)
    else:
        q = q.filter(TMExecution.platform_id.is_(None))
    return q.order_by(*execution_order_clause(descending=True)).all()


def result_precedence_for_plan(plan_id) -> str:
    """Effective EXE-21 precedence for a plan.

    The installation setting is ``execution.result_precedence`` (default
    latest-wins). An active project bridge may override it through
    LNK-15. Unknown legacy values fail safe to latest-wins.
    """
    from .link_models import LINK_ACTIVE, TMProjectLink
    from .models import TMPlan, tm_setting

    value = (tm_setting("execution.result_precedence", "latest") or
             "latest").strip()
    plan = db.session.get(TMPlan, plan_id)
    if plan is not None:
        link = TMProjectLink.query.filter_by(
            tm_project_id=plan.project_id, state=LINK_ACTIVE).first()
        if link is not None:
            value = link.settings().get("result_precedence", value)
    return value if value in {"latest", "manual", "automated", "worst"} \
        else "latest"


def choose_effective_execution(rows, precedence: str = "latest"):
    """Choose the effective row according to EXE-21.

    Immutable re-execution history is first collapsed to the latest row
    per origin; manual/automated/worst therefore compare current facts,
    not stale superseded attempts. When only one origin exists it remains
    effective regardless of the preferred origin.
    """
    if not rows:
        return None
    precedence = precedence if precedence in {
        "latest", "manual", "automated", "worst"} else "latest"
    if precedence == "latest":
        return rows[0]
    latest_by_origin = {}
    for row in rows:
        origin = getattr(row.origin, "value", row.origin)
        if origin not in latest_by_origin:
            latest_by_origin[origin] = row  # input is latest-first
    manual = latest_by_origin.get(TMResultOrigin.MANUAL.value)
    automated = latest_by_origin.get(TMResultOrigin.AUTOMATED.value)
    if precedence == "manual":
        return manual or automated or rows[0]
    if precedence == "automated":
        return automated or manual or rows[0]
    rank = {TMResultStatus.FAILED: 4, TMResultStatus.BLOCKED: 3,
            TMResultStatus.SKIPPED: 2, TMResultStatus.PASSED: 1}
    best = None
    best_rank = -1
    for row in latest_by_origin.values():
        row_rank = rank.get(row.status, 0)
        if row_rank > best_rank:
            best, best_rank = row, row_rank
    return best or rows[0]


def effective_execution(plan_id, case_id, build_id, platform_id):
    """EXE-20/21 effective result with manual/automated precedence."""
    rows = executions_for(plan_id, case_id, build_id, platform_id)
    return choose_effective_execution(
        rows, result_precedence_for_plan(plan_id))


def effective_results_for_build(plan, build_id):
    """Latest-effective statuses for one build with bulk execution loading.

    The grouping and EXE-21 precedence are identical to repeated
    ``effective_execution`` calls, but executions for the build are loaded
    once. Dashboards and plan progress use this path because per-entry
    queries multiply quickly on large projects."""
    rows = TMExecution.query.filter_by(
        plan_id=plan.id, build_id=build_id).all()
    grouped = {}
    for row in rows:
        grouped.setdefault((row.case_id, row.platform_id), []).append(row)
    for group_rows in grouped.values():
        group_rows.sort(key=execution_order_key, reverse=True)
    precedence = result_precedence_for_plan(plan.id)
    out = {}
    platforms = [p.id for p in plan.platforms] or [None]
    for entry in plan.entries:
        if entry.detached:
            continue
        for pid in platforms:
            eff = choose_effective_execution(
                grouped.get((entry.case_id, pid), []), precedence)
            if eff is not None:
                out[(entry.case_id, pid)] = eff.status.value
    return out


def effective_results_for_plan(plan, build_id=None):
    """PLAN-07 support: {(case_id, platform_id): status-string} for the
    plan's non-detached entries, latest active build when not given.

    BLD-04 defines that default; callers needing an inactive historical
    build must pass its id explicitly.
    """
    if build_id is None:
        from .milestones import latest_active_build
        latest = latest_active_build(plan)
        if latest is None:
            return {}
        build_id = latest.id
    return effective_results_for_build(plan, build_id)


def current_result_in_build(plan_id, case_id, build_id, platform_id):
    """Shared RES-02 current-in-build definition."""
    return effective_execution(plan_id, case_id, build_id, platform_id)


def result_units_for_build(plan, case_id, build_id, requested_platform=None):
    """Canonical current-result units for one case in one build.

    A plan without platforms has one implicit unit. A plan with platforms
    has one unit per platform; an explicit valid platform filter narrows
    that set. Every unit resolves through the shared current-in-build
    definition, with no per-feature ordering or aggregation variant.
    """
    valid = {platform.id: platform for platform in plan.platforms}
    if requested_platform:
        ids = [requested_platform] if requested_platform in valid else []
    else:
        ids = [platform.id for platform in plan.platforms] or [None]
    units = []
    for platform_id in ids:
        execution = current_result_in_build(
            plan.id, case_id, build_id, platform_id) if build_id else None
        units.append({
            "platform_id": platform_id,
            "platform": valid.get(platform_id),
            "execution": execution,
            "status": execution.status.value if execution else NOT_RUN_STATUS,
        })
    return units


def result_counts_for_build(plan, build_id, entries=None):
    """Canonical current-in-build status counts per case/platform unit.

    This bulk path is intentionally the counting counterpart of
    ``result_units_for_build``: same platform units, same effective-row
    selection, no screen-specific status rollup.
    """
    counts = {NOT_RUN_STATUS: 0, "passed": 0, "failed": 0,
              "blocked": 0, "skipped": 0}
    entries = plan.entries if entries is None else entries
    results = effective_results_for_build(plan, build_id) if build_id else {}
    platforms = [platform.id for platform in plan.platforms] or [None]
    total = 0
    for entry in entries:
        if getattr(entry, "detached", False):
            continue
        for platform_id in platforms:
            status = results.get((entry.case_id, platform_id), NOT_RUN_STATUS)
            counts[status if status in counts else NOT_RUN_STATUS] += 1
            total += 1
    counts["total"] = total
    return counts


def entry_has_executions(entry) -> bool:
    return TMExecution.query.filter_by(
        plan_id=entry.plan_id, case_id=entry.case_id).count() > 0


def platform_has_executions(platform_id, plan_id) -> bool:
    return TMExecution.query.filter_by(
        plan_id=plan_id, platform_id=platform_id).count() > 0


def copy_assignments(_plan_id, entry_id_map):
    """PLAN-05 assignments copy — implemented with the assignments
    commit; present so plan copy already forwards correctly."""
    from .assign_models import copy_assignments_for_entries
    copy_assignments_for_entries(entry_id_map)


def grace_seconds() -> int:
    """EXE-08: configurable correction window, default 30 minutes."""
    return 1800


def within_grace(execution) -> bool:
    return utcnow_naive() - execution.recorded_at <= \
        timedelta(seconds=grace_seconds())


def previous_results(plan, build):
    """BLD-03: informational last result per case from the most recent
    earlier build, when the build opted into carry-forward."""
    if not build.carry_forward:
        return {}
    earlier = [b for b in plan.builds
               if b.created_at < build.created_at]
    if not earlier:
        return {}
    prev = max(earlier, key=lambda b: b.created_at)
    platforms = [p.id for p in plan.platforms] or [None]
    out = {}
    for entry in plan.entries:
        if entry.detached:
            continue
        for pid in platforms:
            eff = effective_execution(plan.id, entry.case_id, prev.id, pid)
            if eff is not None:
                out[(entry.case_id, pid)] = eff.status.value
    return out


def latest_results_before_build(plan, build, platform_id):
    """EXE-31: latest result per case from builds created before the
    selected build, for one platform. Returned rows are informational
    only and must never be counted in the selected build's metrics."""
    ordered = sorted(
        plan.builds,
        key=lambda b: (b.created_at or datetime.min, b.name or "", b.id))
    earlier_ids = []
    for row in ordered:
        if row.id == build.id:
            break
        earlier_ids.append(row.id)
    if not earlier_ids:
        return {}
    q = TMExecution.query.filter(
        TMExecution.plan_id == plan.id,
        TMExecution.build_id.in_(earlier_ids))
    if platform_id:
        q = q.filter(TMExecution.platform_id == platform_id)
    else:
        q = q.filter(TMExecution.platform_id.is_(None))
    rows = q.order_by(*execution_order_clause(descending=False)).yield_per(500)
    best = {}
    markers = {}
    for row in rows:
        marker = execution_order_key(row)
        if row.case_id not in markers or marker > markers[row.case_id]:
            markers[row.case_id] = marker
            best[row.case_id] = row
    return best


def latest_results_across_builds(plan, platform_id):
    """Latest execution record per case across all builds of a plan for
    one platform. This is the cross-build value used by the EXE-01
    latest-result filter; it is separate from EXE-31's earlier-build-only
    informational display."""
    q = TMExecution.query.filter(TMExecution.plan_id == plan.id)
    if platform_id:
        q = q.filter(TMExecution.platform_id == platform_id)
    else:
        q = q.filter(TMExecution.platform_id.is_(None))
    rows = q.order_by(*execution_order_clause(descending=True)).yield_per(500)
    out = {}
    for row in rows:
        if row.case_id not in out:
            out[row.case_id] = row
    return out


def latest_execution_across_builds(plan_id, case_id, platform_id):
    """Single-case variant of the cross-build latest-result query."""
    q = TMExecution.query.filter_by(plan_id=plan_id, case_id=case_id)
    if platform_id:
        q = q.filter(TMExecution.platform_id == platform_id)
    else:
        q = q.filter(TMExecution.platform_id.is_(None))
    return q.order_by(*execution_order_clause(descending=True)).first()


def latest_overall_result(plan_id, case_id, platform_id):
    """Shared RES-02 latest-overall definition."""
    return latest_execution_across_builds(plan_id, case_id, platform_id)
