"""Manual execution records (spec §7.10).

An execution is immutable once written: re-execution appends a new
record and the latest one is the effective result (EXE-07/EXE-20).
Corrections within the grace period update the executor's own latest
record in place and are audited (EXE-08).
"""

import enum
import uuid
from datetime import datetime, timedelta

from ..extensions import db
from .models import new_id  # noqa: F401  (re-exported for callers)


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

    @property
    def label(self):
        return self.value.capitalize()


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
    status = db.Column(db.Enum(TMResultStatus), nullable=False)
    origin = db.Column(db.Enum(TMResultOrigin), nullable=False,
                       default=TMResultOrigin.MANUAL)
    executor = db.Column(db.String(64), nullable=False)
    executed_at = db.Column(db.DateTime, nullable=False,
                            default=datetime.utcnow)
    duration_seconds = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=False, default="")
    corrections = db.Column(db.Integer, nullable=False, default=0)

    inventory_item = db.relationship("TMInventoryItem", lazy="joined")
    step_results = db.relationship("TMExecutionStep", backref="execution",
                                   cascade="all, delete-orphan",
                                   order_by="TMExecutionStep.position")


class TMExecutionStep(db.Model):
    """EXE-04: per-step result with optional actual-result note."""

    __tablename__ = "tm_execution_steps"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    execution_id = db.Column(db.String(32), db.ForeignKey("tm_executions.id"),
                             nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.Enum(TMResultStatus), nullable=True)
    actual = db.Column(db.Text, nullable=False, default="")


# ---------- queries used across the module ----------


def executions_for(plan_id, case_id, build_id, platform_id):
    q = TMExecution.query.filter_by(plan_id=plan_id, case_id=case_id,
                                    build_id=build_id)
    if platform_id:
        q = q.filter_by(platform_id=platform_id)
    else:
        q = q.filter(TMExecution.platform_id.is_(None))
    return q.order_by(TMExecution.executed_at.desc(),
                      TMExecution.id.desc()).all()


def effective_execution(plan_id, case_id, build_id, platform_id):
    """EXE-20/21: the most recent record is effective; the precedence
    setting applies when automated intake exists (manual-only today)."""
    rows = executions_for(plan_id, case_id, build_id, platform_id)
    return rows[0] if rows else None


def effective_results_for_plan(plan, build_id=None):
    """PLAN-07 support: {(case_id, platform_id): status-string} for the
    plan's non-detached entries, latest build when not given."""
    from .models import TMBuild
    builds = TMBuild.query.filter_by(plan_id=plan.id).order_by(
        TMBuild.created_at.desc()).all()
    if build_id is None:
        if not builds:
            return {}
        build_id = builds[0].id
    out = {}
    platforms = [p.id for p in plan.platforms] or [None]
    for entry in plan.entries:
        if entry.detached:
            continue
        for pid in platforms:
            eff = effective_execution(plan.id, entry.case_id, build_id, pid)
            if eff is not None:
                out[(entry.case_id, pid)] = eff.status.value
    return out


def entry_has_executions(entry) -> bool:
    return TMExecution.query.filter_by(
        plan_id=entry.plan_id, case_id=entry.case_id).count() > 0


def platform_has_executions(platform_id, plan_id) -> bool:
    return TMExecution.query.filter_by(
        plan_id=plan_id, platform_id=platform_id).count() > 0


def copy_assignments(plan_id, entry_id_map):
    """PLAN-05 assignments copy — implemented with the assignments
    commit; present so plan copy already forwards correctly."""
    from .assign_models import copy_assignments_for_entries
    copy_assignments_for_entries(entry_id_map)


def grace_seconds() -> int:
    """EXE-08: configurable correction window, default 30 minutes."""
    return 1800


def within_grace(execution) -> bool:
    return datetime.utcnow() - execution.executed_at <= \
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
    rows = q.order_by(TMExecution.executed_at.asc(),
                      TMExecution.id.asc()).yield_per(500)
    rank = {bid: index for index, bid in enumerate(earlier_ids)}
    best = {}
    markers = {}
    for row in rows:
        marker = (rank.get(row.build_id, -1),
                  row.executed_at or datetime.min, row.id)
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
    rows = q.order_by(TMExecution.executed_at.desc(),
                      TMExecution.id.desc()).yield_per(500)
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
    return q.order_by(TMExecution.executed_at.desc(),
                      TMExecution.id.desc()).first()
