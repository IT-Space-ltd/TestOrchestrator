"""Milestone completion, build ordering and latest-active build helpers.

The computation is deliberately shared by the plan detail page, the plan
overview and the project dashboard so MIL-04/MIL-06 never diverge.
"""

from datetime import datetime

from ..extensions import db
from .models import (TMBuild, TMMilestone, TMTestCase, milestone_state,
                     priority_of)

STATE_LABELS = {
    "reached": "Reached",
    "on_track": "On track",
    "at_risk": "At risk",
    "missed": "Missed",
}
PRIORITY_SCOPES = ("high", "medium", "low")


def ordered_builds(plan, active_only=False):
    """Builds in creation order, optionally limited to Active rows."""
    rows = sorted(plan.builds,
                  key=lambda b: (b.created_at or datetime.min, b.id))
    if active_only:
        rows = [b for b in rows if b.active]
    return rows


def latest_active_build(plan):
    """BLD-04: the most recently created Active build, or None."""
    rows = ordered_builds(plan, active_only=True)
    return rows[-1] if rows else None


def selected_build(plan, build_id=None):
    """Resolve the milestone build selection. The default is the most
    recently created active build (BLD-04); explicit deep links may select
    any build of the plan, including an inactive one, mirroring the
    execution view."""
    if build_id:
        build = db.session.get(TMBuild, build_id)
        return build if build is not None and build.plan_id == plan.id \
            else None
    return latest_active_build(plan)


def _entry_complete(plan, entry, build, basis):
    """Whether one plan entry is complete in one build for the goal basis.

    Platform execution is modelled per platform, while milestone goals are
    defined over plan entries (MIL-02). An entry with platforms therefore
    counts only when every required platform run satisfies the basis;
    without platforms the single implicit run decides. ``executed`` means
    a latest result other than not run, ``passed`` requires passed."""
    if build is None:
        return False
    from .exec_models import effective_execution
    platforms = [p.id for p in plan.platforms] or [None]
    statuses = []
    for platform_id in platforms:
        eff = effective_execution(plan.id, entry.case_id, build.id,
                                  platform_id)
        statuses.append(eff.status.value if eff is not None else "not run")
    if basis == "passed":
        return all(status == "passed" for status in statuses)
    return all(status != "not run" for status in statuses)


def _count_priority_scope(project, entry, scopes, done):
    """Add one entry to its priority-specific completion bucket."""
    if not project.opt_prioritization:
        return
    case = db.session.get(TMTestCase, entry.case_id)
    prio = priority_of(case, entry) if case is not None else None
    if prio is None:
        return
    cls = prio[1]
    scopes[cls][1] += 1
    scopes[cls][0] += 1 if done else 0


def milestone_completions(project, plan, build, goal_basis="executed"):
    """Count completion for every milestone goal scope.

    Returns ``{scope: (done, total)}`` for ``overall`` and the three
    priority classes. ``executed`` means any result other than not run;
    ``passed`` counts only passed results (MIL-03). Totals never include
    detached entries. The priority scopes are meaningful only when the
    project's prioritization option is enabled; callers decide which
    scopes a milestone enforces."""
    basis = goal_basis or "executed"
    scopes = {scope: [0, 0] for scope in ("overall",) + PRIORITY_SCOPES}
    for entry in plan.entries:
        if entry.detached:
            continue
        done = _entry_complete(plan, entry, build, basis)
        scopes["overall"][1] += 1
        scopes["overall"][0] += 1 if done else 0
        _count_priority_scope(project, entry, scopes, done)
    return {scope: (done, total) for scope, (done, total)
            in scopes.items()}


def milestone_rows(project, plan, build=None, today=None):
    """Display rows for all milestones of a plan, in stable order."""
    rows = []
    ordered = TMMilestone.query.filter_by(plan_id=plan.id).order_by(
        TMMilestone.position, TMMilestone.target_date,
        TMMilestone.name).all()
    if not ordered:
        return rows
    completion_cache = {}
    for milestone in ordered:
        basis = milestone.goal_basis or "executed"
        if basis not in completion_cache:
            completion_cache[basis] = milestone_completions(
                project, plan, build, basis)
        state, details = milestone_state(plan, milestone,
                                         completion_cache[basis],
                                         today=today)
        rows.append({
            "milestone": milestone,
            "state": state,
            "state_label": STATE_LABELS.get(state, state),
            "details": details,
        })
    return rows


def milestone_chip_rows(project, plans, today=None):
    """Compact MIL-06 rows for overview/dashboard chips: at most the
    nearest unresolved milestone plus the reached count per plan."""
    chips = []
    for plan in plans:
        rows = milestone_rows(project, plan, selected_build(plan),
                              today=today)
        unresolved = [r for r in rows if r["state"] != "reached"]
        if unresolved:
            chosen = min(unresolved,
                         key=lambda r: r["milestone"].target_date)
        elif rows:
            chosen = max(rows, key=lambda r: r["milestone"].target_date)
        else:
            chosen = None
        chips.append({
            "plan": plan,
            "count": len(rows),
            "reached": len(rows) - len(unresolved),
            "current": chosen,
        })
    return chips
