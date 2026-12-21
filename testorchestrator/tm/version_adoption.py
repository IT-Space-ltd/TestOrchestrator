"""Delta-2 VER-20..27 shared newest-version adoption predicates/services."""

from dataclasses import dataclass

from ..extensions import db
from .adoption_models import TMAdoptionRun, TMAdoptionRunEntry
from .signatures import object_has_signature
from .models import (TMBuildState, TMMainStatus, TMPlan, TMPlanEntry,
                     TMPlanStatus, TMSuite, TMTestCase, TMTestCaseVersion)
from .versioning import newest_case_version

OUTDATED_KEY = "outdated"


@dataclass
class AdoptionCandidate:
    """One outdated active plan entry and its pinned/newest versions."""

    entry: TMPlanEntry
    case: TMTestCase
    pinned_version: TMTestCaseVersion
    newest_version: TMTestCaseVersion

    @property
    def case_identifier(self) -> str:
        return self.case.identifier if self.case else ""


def newest_eligible_version(case, project=None):
    """VER-20: highest case version the project currently allows in plans.

    Workflow state is case-level in the current TM model, so the eligibility
    state of the case governs its newest immutable content version. When a
    project requires review only Approved cases are eligible; otherwise every
    state except Obsolete and Future is eligible.
    """
    if case is None:
        return None
    if project is None:
        from .workflow import project_for_case
        project = project_for_case(case)
    from .workflow import review_required
    if review_required(project):
        if case.status != TMMainStatus.APPROVED:
            return None
    elif case.status in (TMMainStatus.OBSOLETE, TMMainStatus.FUTURE):
        return None
    return newest_case_version(case)


def entry_adoption_state(entry, project=None) -> dict:
    """Shared pinned/newest/health state for one plan entry."""
    case = db.session.get(TMTestCase, entry.case_id) if entry is not None else None
    pinned = db.session.get(TMTestCaseVersion, entry.pinned_version_id) \
        if entry is not None else None
    latest = newest_case_version(case) if case is not None else None
    newest = newest_eligible_version(case, project) if case is not None else None
    outdated = bool(pinned is not None and newest is not None
                    and pinned.version < newest.version)
    obsolete = bool(case is not None and case.status == TMMainStatus.OBSOLETE)
    return {"entry": entry, "case": case, "pinned_version": pinned,
            "latest_version": latest, "newest_version": newest,
            OUTDATED_KEY: outdated, "pinned_obsolete": obsolete}


def adoption_candidates(plan, project=None, entries=None) -> list[AdoptionCandidate]:
    """Return the active plan entries that can move to a newer version."""
    rows = sorted(entries if entries is not None else plan.entries,
                  key=lambda row: (row.position, row.id))
    candidates = []
    for entry in rows:
        if entry.detached:
            continue
        state = entry_adoption_state(entry, project)
        if state[OUTDATED_KEY]:
            candidates.append(AdoptionCandidate(
                entry=entry, case=state["case"],
                pinned_version=state["pinned_version"],
                newest_version=state["newest_version"]))
    return candidates


def _suite_and_descendant_ids(project, suite_id) -> set[str]:
    suite = db.session.get(TMSuite, suite_id or "")
    if suite is None or suite.project_id != project.id:
        return set()
    rows = TMSuite.query.filter_by(project_id=project.id).all()
    children = {}
    for row in rows:
        children.setdefault(row.parent_id, []).append(row.id)
    found = set()
    stack = [suite.id]
    while stack:
        current = stack.pop()
        if current in found:
            continue
        found.add(current)
        stack.extend(children.get(current, []))
    return found


def _entry_scoped_candidates(candidates, scope, entry_ids):
    ordered = []
    for value in entry_ids:
        text = str(value) if value else ""
        if text and text not in ordered:
            ordered.append(text)
    if scope == "entry":
        ordered = ordered[:1]
    wanted = set(ordered)
    return [row for row in candidates if row.entry.id in wanted]


def select_adoption_candidates(plan, project, scope="all", entry_ids=(),
                               suite_id=None) -> list[AdoptionCandidate]:
    """Resolve VER-22's one/selection/suite/all scopes server-side."""
    candidates = adoption_candidates(plan, project)
    scope = (scope or "all").strip()
    if scope == "all":
        return candidates
    if scope in {"entry", "selection"}:
        return _entry_scoped_candidates(candidates, scope, entry_ids)
    if scope == "suite":
        suite_ids = _suite_and_descendant_ids(project, suite_id)
        return [row for row in candidates
                if row.case is not None and row.case.suite_id in suite_ids]
    raise ValueError("unknown adoption scope")


def adoption_comparison_url(case_id, from_version, to_version) -> str:
    return (f"/tm/api/v1/cases/{case_id}/versions/compare"
            f"?from={from_version}&to={to_version}")


def apply_adoption(candidates) -> list[dict]:
    """Mutate pinned versions for confirmed candidates without committing.

    Execution rows, assignments, positions and urgency intentionally remain
    untouched: adoption changes only the entry's future pinned content.
    """
    changes = []
    for row in candidates:
        entry = row.entry
        if entry.pinned_version_id == row.newest_version.id:
            continue
        before = row.pinned_version.version if row.pinned_version else None
        entry.pinned_version_id = row.newest_version.id
        changes.append({
            "entry_id": entry.id, "case_id": row.case.id,
            "case_identifier": row.case.identifier,
            "from_version_id": row.pinned_version.id,
            "from_version": before,
            "to_version_id": row.newest_version.id,
            "to_version": row.newest_version.version,
            "comparison_url": adoption_comparison_url(
                row.case.id, before, row.newest_version.version),
        })
    return changes


def persist_adoption_run(plan, project, changes, actor, source) -> TMAdoptionRun:
    """Persist the complete VER-25 operation list without committing.

    The global audit event is intentionally only a short operation marker:
    ``AuditEvent.detail`` is capped at 256 characters, so in realistic plans it
    cannot be the complete list. These parent/child rows are the durable,
    complete list and the audit detail references the parent run id.
    """
    run = TMAdoptionRun(
        project_id=project.id, plan_id=plan.id,
        plan_identifier=plan.identifier, actor=actor or "", source=source,
        entry_count=len(changes))
    db.session.add(run)
    db.session.flush()
    for position, row in enumerate(changes, start=1):
        db.session.add(TMAdoptionRunEntry(
            adoption_run_id=run.id, position=position,
            plan_entry_id=row["entry_id"], case_id=row["case_id"],
            case_identifier=row["case_identifier"],
            from_version_id=row["from_version_id"],
            from_version=row["from_version"],
            to_version_id=row["to_version_id"],
            to_version=row["to_version"],
            comparison_url=row["comparison_url"]))
    db.session.flush()
    return run


def adoption_audit_detail(plan, changes, run) -> str:
    """Short audit-operation marker joining to the complete VER-25 run."""
    count = len(changes)
    noun = "entry" if count == 1 else "entries"
    return (f"{plan.identifier}: {count} {noun} adopted in adoption run "
            f"{run.id}; the run record lists every changed entry; "
            "assignments kept")


def adoption_run_payload(plan, changes, run) -> dict:
    return {"plan": plan, "changes": changes, "run": run,
            "run_id": run.id,
            "audit_detail": adoption_audit_detail(plan, changes, run)}


def auto_adopt_case_version(project, case, actor_username) -> list[dict]:
    """VER-26 approval-time adoption into open opted-in plans.

    Open plans are Draft or Active. Completed/Archived plans are read-only
    and are never mutated automatically. The caller owns the surrounding
    workflow transaction and records one audit event per returned plan run.
    """
    newest = newest_eligible_version(case, project)
    if newest is None:
        return []
    plans = TMPlan.query.filter(
        TMPlan.project_id == project.id,
        TMPlan.auto_adopt_newer_versions.is_(True),
        TMPlan.status.in_([TMPlanStatus.DRAFT, TMPlanStatus.ACTIVE])).all()
    runs = []
    for plan in plans:
        if object_has_signature("plan", plan.id):
            continue
        entries = TMPlanEntry.query.filter_by(
            plan_id=plan.id, case_id=case.id, detached=False).all()
        changes = apply_adoption(adoption_candidates(
            plan, project, entries=entries))
        if changes:
            run = persist_adoption_run(
                plan, project, changes, actor_username, "approval")
            runs.append(adoption_run_payload(plan, changes, run))
    return runs


def result_is_earlier_version(execution, pinned_version, build) -> bool:
    """VER-24 display/count predicate for results predating the pin.

    Closed builds are frozen for adoption purposes, so the operational flag
    is only produced for open builds; the immutable execution itself remains
    untouched either way.
    """
    if execution is None or pinned_version is None or build is None:
        return False
    if build.state != TMBuildState.OPEN:
        return False
    executed_version = db.session.get(
        TMTestCaseVersion, execution.case_version_id)
    return bool(executed_version is not None
                and executed_version.version < pinned_version.version)


def entry_result_needs_retest(entry, execution, build) -> bool:
    pinned = db.session.get(TMTestCaseVersion, entry.pinned_version_id) \
        if entry is not None else None
    return result_is_earlier_version(execution, pinned, build)


def plan_health_rows(plan, project=None) -> list[dict]:
    """VER-27 plan-health rows for entries needing version attention."""
    rows = []
    for entry in sorted(plan.entries, key=lambda row: (row.position, row.id)):
        if entry.detached:
            continue
        state = entry_adoption_state(entry, project)
        reasons = []
        if state["pinned_obsolete"]:
            reasons.append("pinned version obsolete")
        if state[OUTDATED_KEY]:
            reasons.append("newer version available")
        if reasons:
            rows.append({**state, "reasons": reasons})
    return rows


def outdated_count(plan, project=None) -> int:
    return len(adoption_candidates(plan, project))
