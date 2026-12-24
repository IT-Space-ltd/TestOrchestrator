"""Service interface for the TM↔TO Link Bridge (MOD-04, spec §8).

Routes stay thin here: project membership, object ownership, state
transitions and health verification all live in one service so neither
workspace reaches across the boundary ad hoc. TO tables are read through
their existing models only for live display/verification; no data is
replicated (SYN-01).
"""

from __future__ import annotations

from dataclasses import dataclass

from flask import url_for

from ..extensions import db
from ..execution import (Collection, DiscoveredItem, Execution, GitBinding,
                         Plan, Project, Release, Suite)
from ..models import Role
from ..modules import both_enabled, effective_tm_access, effective_to_access
from .link_models import (LINK_ACTIVE, LINK_BROKEN, LINK_DETACHED,
                          LINK_KINDS, TMObjectLink, TMLinkEvent,
                          TMProjectLink)
from .models import (TMBuild, TMExecutionType, TMMainStatus, TMPlan,
                     TMProject, TMProjectStatus, TMSuite, TMTestCase,
                     new_id, plan_visible_to, utcnow)
from .exec_models import TMExecution, execution_order_clause
from .permissions import can, can_in_plan, can_view_project

LINKS_MANAGE_PERMISSION = "links.manage"


class LinkError(ValueError):
    """User-correctable link validation failure."""


@dataclass
class ResolvedObject:
    obj: object | None
    label: str
    project_id: str
    missing_reason: str = ""


def link_area_enabled(project: TMProject) -> bool:
    """STA-02/OPT-01: no link UI or reads unless both modules are on and
    the project opted into automation support."""
    return both_enabled() and bool(project.opt_automation)


def user_can_access_to_project(user, to_project_id: str) -> bool:
    """Counterpart permission gate used for pickers and labels (SYN-06)."""
    return effective_to_access(user) and user.project_allowed(to_project_id)


def active_project_link_for_tm(tm_project_id: str):
    return TMProjectLink.query.filter_by(
        tm_project_id=tm_project_id, state=LINK_ACTIVE).first()


def active_project_link_for_to(to_project_id: str):
    return TMProjectLink.query.filter_by(
        to_project_id=to_project_id, state=LINK_ACTIVE).first()


def latest_project_link_for_tm(tm_project_id: str):
    return TMProjectLink.query.filter_by(tm_project_id=tm_project_id).order_by(
        TMProjectLink.created_at.desc()).first()


def _event(project_link, event: str, actor: str, detail: str = "",
           object_link=None) -> None:
    db.session.add(TMLinkEvent(
        id=new_id(), project_link_id=project_link.id,
        object_link_id=object_link.id if object_link else None,
        event=event, actor=actor or "system", detail=detail[:512]))


def _to_project_or_error(user, to_project_id: str) -> Project:
    target = db.session.get(Project, to_project_id or "")
    if target is None:
        raise LinkError("Choose an existing Arktos Firn project.")
    if not effective_to_access(user) or not user.project_allowed(target.id):
        raise LinkError("You do not have access to that Arktos Firn project.")
    return target


def _validate_project_link_target(user, tm_project, to_project_id):
    if not link_area_enabled(tm_project):
        raise LinkError("The link layer is unavailable while either module is off "
                        "or automation support is disabled for this project.")
    if tm_project.is_readonly:
        raise LinkError("Read-only projects cannot be linked.")
    target = _to_project_or_error(user, to_project_id)
    if active_project_link_for_tm(tm_project.id) is not None:
        raise LinkError("This Arktos Drumlin project is already linked.")
    if active_project_link_for_to(target.id) is not None:
        raise LinkError("That Arktos Firn project is already linked.")
    return target


def _restore_object_links(prior, user) -> int:
    restored_objects = 0
    for obj in prior.object_links:
        if obj.state != LINK_DETACHED:
            continue
        obj.state = LINK_ACTIVE
        obj.reason = ""
        obj.detached_by = ""
        obj.detached_at = None
        verify_object_link(obj, actor=user.username)
        if obj.state == LINK_ACTIVE:
            restored_objects += 1
    return restored_objects


def _restore_project_link(prior, tm_project, target, user,
                          restore_detached):
    prior.state = LINK_ACTIVE
    prior.active_tm_key = tm_project.id
    prior.active_to_key = target.id
    prior.detached_by = ""
    prior.detached_at = None
    _event(prior, "project.restored", user.username,
           f"re-linked to TO project {target.name}", None)
    restored_objects = _restore_object_links(prior, user) \
        if restore_detached else 0
    return prior, True, restored_objects


def create_project_link(user, tm_project: TMProject, to_project_id: str,
                        *, restore_detached: bool = False) -> tuple[TMProjectLink, bool, int]:
    """Create or restore the one-to-one project bridge (LNK-10/13).

    Returns ``(link, restored_existing_row, restored_object_count)``. The
    caller commits and writes the audit event after validation errors can
    no longer occur.
    """
    target = _validate_project_link_target(user, tm_project, to_project_id)
    prior = TMProjectLink.query.filter_by(
        tm_project_id=tm_project.id, to_project_id=target.id,
        state=LINK_DETACHED).order_by(TMProjectLink.detached_at.desc()).first()
    if prior is not None:
        return _restore_project_link(
            prior, tm_project, target, user, restore_detached)

    link = TMProjectLink(id=new_id(), tm_project_id=tm_project.id,
                         to_project_id=target.id,
                         active_tm_key=tm_project.id,
                         active_to_key=target.id,
                         created_by=user.username)
    link.set_settings({})
    db.session.add(link)
    db.session.flush()
    _event(link, "project.created", user.username,
           f"linked to TO project {target.name}", None)
    return link, False, 0


def detach_project_link(user, project_link: TMProjectLink) -> int:
    """Unlink reversibly (LNK-12): objects stay, object links become
    detached history. Returns the number of active links detached."""
    if project_link.state != LINK_ACTIVE:
        raise LinkError("This project link is not active.")
    count = 0
    for obj in project_link.object_links:
        if obj.state == LINK_DETACHED:
            continue
        obj.state = LINK_DETACHED
        obj.reason = "project unlinked"
        obj.detached_by = user.username
        obj.detached_at = utcnow()
        _event(project_link, "object.detached", user.username,
               "project link removed", obj)
        count += 1
    project_link.state = LINK_DETACHED
    project_link.active_tm_key = None
    project_link.active_to_key = None
    project_link.detached_by = user.username
    project_link.detached_at = utcnow()
    _event(project_link, "project.detached", user.username,
           f"{count} object links detached", None)
    return count


def update_project_link_settings(project_link: TMProjectLink, form,
                                 *, actor: str = "system") -> None:
    current = project_link.settings()
    for key in ("link_releases", "link_plans", "link_cases",
                "link_executions", "run_automated", "copy_key_artifacts",
                "project_every_attempt"):
        current[key] = form.get(key) == "1"
    for key in ("manual_threshold", "automated_threshold"):
        try:
            value = int(form.get(key) or current.get(key) or 100)
        except (TypeError, ValueError):
            value = 100
        current[key] = min(100, max(0, value))
    for key, allowed in (
        ("release_mode", ("manual", "automatic")),
        ("plan_mode", ("manual", "automatic")),
        ("case_mode", ("manual", "automatic")),
        ("execution_mode", ("manual", "automatic")),
        ("result_precedence", ("automated", "manual", "latest", "worst")),
        ("user_mapping", ("system_actor", "triggering_user")),
        ("verdict_rule", ("all_must_pass", "thresholds", "manual_only",
                          "automated_only")),
        ("error_status", ("blocked", "failed")),
    ):
        value = (form.get(key) or "").strip()
        if value in allowed:
            current[key] = value
    project_link.set_settings(current)
    project_link.updated_at = utcnow()
    _event(project_link, "project.settings_changed", actor,
           "link settings updated", None)


# ---------- LNK-50: triggering the linked automated plan ----------


@dataclass
class AutomationTriggerState:
    """Display/service decision for the Drumlin-side automated trigger."""

    available: bool
    reason: str = ""
    project_link: TMProjectLink | None = None
    object_link: TMObjectLink | None = None
    to_plan: Plan | None = None


def user_can_run_to_project(user, to_project_id: str) -> bool:
    """Counterpart execution authorization required by LNK-50."""
    return user_can_access_to_project(user, to_project_id) and user.role in (
        Role.ADMIN, Role.TEST_MANAGER, Role.TESTER)


def _automation_plan_links(project_link: TMProjectLink,
                           tm_plan_id: str) -> list[TMObjectLink]:
    return TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="plan",
        tm_object_type="plan", tm_object_id=tm_plan_id,
        state=LINK_ACTIVE).all()


def automation_trigger_state(user, project: TMProject,
                             tm_plan: TMPlan) -> AutomationTriggerState:
    """Resolve and validate the single linked TO plan trigger target."""
    unavailable = AutomationTriggerState(False)
    if not link_area_enabled(project):
        unavailable.reason = "The automation link layer is unavailable."
        return unavailable
    if project.is_readonly or tm_plan.is_readonly:
        unavailable.reason = "Read-only projects and plans cannot trigger runs."
        return unavailable
    if not plan_visible_to(user, tm_plan) or \
            not can_in_plan(user, project, tm_plan, "execute"):
        unavailable.reason = "You do not hold execution rights in this Drumlin plan."
        return unavailable
    project_link = active_project_link_for_tm(project.id)
    if project_link is None:
        unavailable.reason = "This project is not linked to an Arktos Firn project."
        return unavailable
    unavailable.project_link = project_link
    settings = project_link.settings()
    if not settings.get("link_plans", True):
        unavailable.reason = "Plan links are disabled in the project link settings."
        return unavailable
    if not settings.get("run_automated", False):
        unavailable.reason = "Automated triggering is disabled in the project link settings."
        return unavailable
    if not user_can_run_to_project(user, project_link.to_project_id):
        unavailable.reason = "You do not hold execution rights in the linked Arktos Firn project."
        return unavailable
    links = _automation_plan_links(project_link, tm_plan.id)
    if not links:
        unavailable.reason = "No active Arktos Firn test plan is linked to this plan."
        return unavailable
    if len(links) > 1:
        unavailable.reason = "Several active Arktos Firn plans are linked; remove duplicates before triggering."
        return unavailable
    object_link = links[0]
    resolved = resolve_to_object("plan", object_link.to_object_type,
                                 object_link.to_object_id)
    if resolved.obj is None or not isinstance(resolved.obj, Plan):
        unavailable.reason = "The linked Arktos Firn test plan is unavailable."
        return unavailable
    if not resolved.obj.entries:
        unavailable.reason = "The linked Arktos Firn test plan has no executable entries."
        return unavailable
    return AutomationTriggerState(True, project_link=project_link,
                                  object_link=object_link,
                                  to_plan=resolved.obj)


def trigger_linked_plan_automation(user, project: TMProject,
                                   tm_plan: TMPlan) -> tuple[str, list[Execution], AutomationTriggerState]:
    """Queue the linked Firn plan through the unchanged execution queue.

    The executions carry a small immutable provenance reference back to the
    Drumlin plan link. Result projection itself remains governed by the
    normal manual/automatic intake mode; no result data is copied here.
    """
    state = automation_trigger_state(user, project, tm_plan)
    if not state.available:
        raise LinkError(state.reason)
    from .. import dispatch
    binding = GitBinding.query.filter_by(
        project_id=state.project_link.to_project_id).first()
    source_sha = binding.last_synced_sha if binding else ""
    provenance = {
        "tm_trigger": {
            "tm_project_id": project.id,
            "tm_plan_id": tm_plan.id,
            "tm_object_link_id": state.object_link.id,
        }
    }
    try:
        plan_run_id, executions = dispatch.queue_plan_executions(
            user.username, state.to_plan, binding=binding,
            source_sha=source_sha, trigger_origin="manual",
            extra_snapshot=provenance, commit=False)
    except dispatch.DispatchError as exc:
        raise LinkError(str(exc)) from exc
    if not executions:
        raise LinkError("The linked Arktos Firn test plan has no executable entries.")
    _event(state.project_link, "plan.triggered", user.username,
           f"triggered {len(executions)} execution(s) from TM plan {tm_plan.identifier}",
           state.object_link)
    return plan_run_id, executions, state


# ---------- typed object resolution ----------


def parse_object_ref(raw: str) -> tuple[str, str]:
    value = (raw or "").strip()
    if ":" not in value:
        raise LinkError("Choose an object from the list.")
    obj_type, obj_id = value.split(":", 1)
    if not obj_type or not obj_id:
        raise LinkError("Choose an object from the list.")
    return obj_type, obj_id


def _resolve_tm_build(obj_id):
    obj = db.session.get(TMBuild, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Drumlin build)", "", "Arktos Drumlin build missing")
    plan = db.session.get(TMPlan, obj.plan_id)
    return ResolvedObject(obj, f"{plan.identifier if plan else 'plan'} / {obj.name}",
                          plan.project_id if plan else "")


def _resolve_tm_plan(obj_id):
    obj = db.session.get(TMPlan, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Drumlin plan)", "", "Arktos Drumlin plan missing")
    return ResolvedObject(obj, f"{obj.identifier} — {obj.name}", obj.project_id)


def _resolve_tm_case(obj_id):
    obj = db.session.get(TMTestCase, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Drumlin test case)", "", "Arktos Drumlin test case missing")
    title = obj.version_row().title if obj.version_row() else obj.identifier
    return ResolvedObject(obj, f"{obj.identifier} — {title}", obj.project_id)


def _resolve_tm_suite(obj_id):
    obj = db.session.get(TMSuite, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Drumlin suite)", "", "Arktos Drumlin suite missing")
    return ResolvedObject(obj, obj.name, obj.project_id)


def _resolve_tm_execution(obj_id):
    obj = db.session.get(TMExecution, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Drumlin execution)", "", "Arktos Drumlin execution missing")
    plan = db.session.get(TMPlan, obj.plan_id)
    return ResolvedObject(obj, f"manual result {obj.id[:8]}",
                          plan.project_id if plan else "")


_TM_OBJECT_RESOLVERS = {
    ("release", "build"): _resolve_tm_build,
    ("plan", "plan"): _resolve_tm_plan,
    ("case", "case"): _resolve_tm_case,
    ("suite", "suite"): _resolve_tm_suite,
    ("execution", "execution"): _resolve_tm_execution,
}


def resolve_tm_object(kind: str, obj_type: str, obj_id: str) -> ResolvedObject:
    resolver = _TM_OBJECT_RESOLVERS.get((kind, obj_type))
    if resolver is None:
        return ResolvedObject(None, "(unsupported Arktos Drumlin object)", "", "unsupported Arktos Drumlin object type")
    return resolver(obj_id)


def _resolve_to_release(obj_id):
    obj = db.session.get(Release, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Firn release)", "", "Arktos Firn release missing")
    return ResolvedObject(obj, obj.name, obj.project_id)


def _resolve_to_plan(obj_id):
    obj = db.session.get(Plan, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Firn test plan)", "", "Arktos Firn test plan missing")
    return ResolvedObject(obj, obj.name, obj.project_id)


def _resolve_to_case_item(obj_id):
    obj = db.session.get(DiscoveredItem, obj_id)
    if obj is None or obj.kind != "case":
        return ResolvedObject(None, "(missing automated test)", "", "automation missing")
    label = obj.name or obj.path
    if obj.path and obj.path != label:
        label = f"{label} ({obj.path})"
    return ResolvedObject(obj, label, obj.project_id)


def _resolve_to_suite(obj_id):
    obj = db.session.get(Suite, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Firn suite)", "", "Arktos Firn suite missing")
    return ResolvedObject(obj, obj.name, obj.project_id)


def _resolve_to_collection(obj_id):
    obj = db.session.get(Collection, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Firn collection)", "", "Arktos Firn collection missing")
    return ResolvedObject(obj, obj.name, obj.project_id)


def _resolve_to_structure_item(obj_id):
    obj = db.session.get(DiscoveredItem, obj_id)
    if obj is None or obj.kind not in ("suite", "collection"):
        return ResolvedObject(None, "(missing Arktos Firn structure)", "", "Arktos Firn structure missing")
    return ResolvedObject(obj, obj.name or obj.path, obj.project_id)


def _resolve_to_execution(obj_id):
    obj = db.session.get(Execution, obj_id)
    if obj is None:
        return ResolvedObject(None, "(missing Arktos Firn execution)", "", "Arktos Firn execution missing")
    return ResolvedObject(obj, f"execution {obj.id[:8]}", obj.project_id)


_TO_OBJECT_RESOLVERS = {
    ("release", "release"): _resolve_to_release,
    ("plan", "plan"): _resolve_to_plan,
    ("case", "discovered_item"): _resolve_to_case_item,
    ("suite", "suite"): _resolve_to_suite,
    ("suite", "collection"): _resolve_to_collection,
    ("suite", "discovered_item"): _resolve_to_structure_item,
    ("execution", "execution"): _resolve_to_execution,
}


def resolve_to_object(kind: str, obj_type: str, obj_id: str) -> ResolvedObject:
    resolver = _TO_OBJECT_RESOLVERS.get((kind, obj_type))
    if resolver is None:
        return ResolvedObject(None, "(unsupported Arktos Firn object)", "", "unsupported Arktos Firn object type")
    return resolver(obj_id)


def _validate_object_link_context(user, project_link, kind):
    if kind not in LINK_KINDS:
        raise LinkError("Unsupported link kind.")
    if project_link.state != LINK_ACTIVE:
        raise LinkError("Object links require an active project link.")
    tm_project = db.session.get(TMProject, project_link.tm_project_id)
    if tm_project is None or not link_area_enabled(tm_project):
        raise LinkError("The link layer is unavailable for this project.")
    if not user_can_access_to_project(user, project_link.to_project_id):
        raise LinkError("You do not currently have access to the linked "
                        "Arktos Firn project.")
    settings = project_link.settings()
    setting_key = {"release": "link_releases", "plan": "link_plans",
                   "case": "link_cases", "execution": "link_executions"}.get(kind)
    if setting_key and not settings.get(setting_key, True):
        raise LinkError(f"{kind.capitalize()} links are disabled in the project link settings.")


def _resolved_object_pair(project_link, kind, tm_ref, to_ref):
    tm_type, tm_id = parse_object_ref(tm_ref)
    to_type, to_id = parse_object_ref(to_ref)
    tm_obj = resolve_tm_object(kind, tm_type, tm_id)
    to_obj = resolve_to_object(kind, to_type, to_id)
    if tm_obj.obj is None:
        raise LinkError(tm_obj.missing_reason or "The Arktos Drumlin object does not exist.")
    if to_obj.obj is None:
        raise LinkError(to_obj.missing_reason or "The Arktos Firn object does not exist.")
    if isinstance(to_obj.obj, DiscoveredItem) and not to_obj.obj.selectable:
        raise LinkError("Stale or removed Arktos Firn inventory items cannot be linked.")
    if tm_obj.project_id != project_link.tm_project_id or \
            to_obj.project_id != project_link.to_project_id:
        raise LinkError("Object links are only allowed inside the linked project pair.")
    return tm_type, tm_id, tm_obj, to_type, to_id, to_obj


def _validate_object_link_uniqueness(project_link, kind, tm_type, tm_id,
                                     to_type, to_id):
    duplicate = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind=kind,
        tm_object_type=tm_type, tm_object_id=tm_id,
        to_object_type=to_type, to_object_id=to_id).filter(
        TMObjectLink.state != LINK_DETACHED).first()
    if duplicate is not None:
        raise LinkError("These objects are already linked.")
    if kind != "suite":
        return
    # §8.3: structure links are the one object mapping with 1:1
    # cardinality. Automation/plan/release mappings deliberately stay
    # many-capable because they represent coverage, not identity.
    existing_side = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="suite").filter(
        TMObjectLink.state != LINK_DETACHED,
        ((TMObjectLink.tm_object_type == tm_type) &
         (TMObjectLink.tm_object_id == tm_id)) |
        ((TMObjectLink.to_object_type == to_type) &
         (TMObjectLink.to_object_id == to_id))).first()
    if existing_side is not None:
        raise LinkError("Suite structure links are one-to-one.")


def _write_object_link(user, project_link, kind, tm_type, tm_id, tm_obj,
                       to_type, to_id, to_obj):
    link = TMObjectLink(
        id=new_id(), project_link_id=project_link.id, kind=kind,
        tm_object_type=tm_type, tm_object_id=tm_id,
        to_object_type=to_type, to_object_id=to_id,
        state=LINK_ACTIVE, last_verified_at=utcnow(),
        created_by=user.username)
    db.session.add(link)
    db.session.flush()
    _event(project_link, "object.created", user.username,
           f"{kind}: {tm_obj.label} ↔ {to_obj.label}", link)
    if kind == "case" and hasattr(tm_obj.obj, "execution_type") and \
            tm_obj.obj.execution_type == TMExecutionType.MANUAL:
        # LNK-23 is a user decision, never silent. The UI offers the edit;
        # this hint is stored in history for visibility.
        _event(project_link, "object.hint", user.username,
               "Arktos Drumlin case is Manual; consider execution type Both or Automated",
               link)
    return link


def create_object_link(user, project_link: TMProjectLink, kind: str,
                       tm_ref: str, to_ref: str) -> TMObjectLink:
    """Validated object bridge. LNK-14 is hard: both object projects must
    be exactly the active project-link pair."""
    kind = (kind or "").strip()
    _validate_object_link_context(user, project_link, kind)
    tm_type, tm_id, tm_obj, to_type, to_id, to_obj = \
        _resolved_object_pair(project_link, kind, tm_ref, to_ref)
    _validate_object_link_uniqueness(
        project_link, kind, tm_type, tm_id, to_type, to_id)
    return _write_object_link(
        user, project_link, kind, tm_type, tm_id, tm_obj,
        to_type, to_id, to_obj)


def detach_object_link(user, link: TMObjectLink, *, reason: str = "unlinked") -> None:
    if link.state == LINK_DETACHED:
        return
    link.state = LINK_DETACHED
    link.reason = reason[:255]
    link.detached_by = user.username
    link.detached_at = utcnow()
    _event(link.project_link, "object.detached", user.username, reason, link)


def _tm_object_link_problems(link, tm_obj):
    problems = []
    if tm_obj.obj is None:
        problems.append(tm_obj.missing_reason or "Arktos Drumlin counterpart missing")
    elif link.kind == "case" and getattr(tm_obj.obj, "status", None) == TMMainStatus.OBSOLETE:
        problems.append("Arktos Drumlin test case obsolete")
    return problems


def _to_object_link_problems(link, to_obj):
    problems = []
    if to_obj.obj is None:
        problems.append(to_obj.missing_reason or "Arktos Firn counterpart missing")
    elif isinstance(to_obj.obj, DiscoveredItem) and not to_obj.obj.selectable:
        # LNK-24: preserved-but-nonselectable inventory is stale/removed,
        # not a healthy automation target.
        problems.append("automation missing" if link.kind == "case"
                        else "Arktos Firn structure stale or removed")
    return problems


def _apply_object_link_verification(link, problems, actor) -> bool:
    previous = link.state
    link.last_verified_at = utcnow()
    if problems:
        link.state = LINK_BROKEN
        link.reason = "; ".join(problems)[:255]
        if previous != LINK_BROKEN:
            _event(link.project_link, "object.broken", actor, link.reason, link)
        return False
    link.state = LINK_ACTIVE
    link.reason = ""
    link.ignored = False
    if previous == LINK_BROKEN:
        _event(link.project_link, "object.restored", actor,
               "counterparts verified", link)
    return True


def verify_object_link(link: TMObjectLink, *, actor: str = "system") -> bool:
    """Verify existence and project-pair consistency (LNK-05/SYN-03).
    Broken links become active again when their counterpart exists again;
    nothing is silently dropped."""
    if link.state == LINK_DETACHED:
        return False
    tm_obj = resolve_tm_object(link.kind, link.tm_object_type,
                               link.tm_object_id)
    to_obj = resolve_to_object(link.kind, link.to_object_type,
                               link.to_object_id)
    problems = _tm_object_link_problems(link, tm_obj)
    problems.extend(_to_object_link_problems(link, to_obj))
    if tm_obj.obj is not None and tm_obj.project_id != link.project_link.tm_project_id:
        problems.append("Arktos Drumlin object is outside the linked project")
    if to_obj.obj is not None and to_obj.project_id != link.project_link.to_project_id:
        problems.append("Arktos Firn object is outside the linked project")
    return _apply_object_link_verification(link, problems, actor)


def check_project_link_health(project_link: TMProjectLink, *, actor: str = "system") -> dict:
    counts = {"checked": 0, "active": 0, "broken": 0, "detached": 0}
    for link in project_link.object_links:
        if link.state == LINK_DETACHED:
            counts["detached"] += 1
            continue
        counts["checked"] += 1
        if verify_object_link(link, actor=actor):
            counts["active"] += 1
        else:
            counts["broken"] += 1
    return counts


# ---------- choices and display rows ----------


def tm_object_choices(project: TMProject, kind: str) -> list[dict]:
    rows = []
    if kind == "release":
        builds = TMBuild.query.join(TMPlan, TMBuild.plan_id == TMPlan.id).filter(
            TMPlan.project_id == project.id).order_by(TMBuild.name).all()
        rows = [{"value": f"build:{b.id}", "label": f"{b.plan.identifier} / {b.name}"}
                for b in builds]
    elif kind == "plan":
        rows = [{"value": f"plan:{p.id}", "label": f"{p.identifier} — {p.name}"}
                for p in TMPlan.query.filter_by(project_id=project.id).order_by(TMPlan.identifier)]
    elif kind == "case":
        rows = [{"value": f"case:{c.id}", "label": c.identifier}
                for c in TMTestCase.query.filter_by(project_id=project.id).order_by(TMTestCase.identifier)]
    elif kind == "suite":
        rows = [{"value": f"suite:{s.id}", "label": s.name}
                for s in TMSuite.query.filter_by(project_id=project.id).order_by(TMSuite.name)]
    elif kind == "execution":
        rows = [{"value": f"execution:{e.id}", "label": f"{e.id[:8]} — {e.status.value}"}
                for e in TMExecution.query.join(TMPlan, TMExecution.plan_id == TMPlan.id).filter(
                    TMPlan.project_id == project.id).order_by(*execution_order_clause(descending=True)).limit(200)]
    return rows


def to_object_choices(to_project_id: str, kind: str) -> list[dict]:
    rows = []
    if kind == "release":
        rows = [{"value": f"release:{r.id}", "label": r.name}
                for r in Release.query.filter_by(project_id=to_project_id).order_by(Release.name)]
    elif kind == "plan":
        rows = [{"value": f"plan:{p.id}", "label": p.name}
                for p in Plan.query.filter_by(project_id=to_project_id).order_by(Plan.name)]
    elif kind == "case":
        rows = [{"value": f"discovered_item:{i.id}",
                 "label": f"{i.name or i.path} — {i.path}"}
                for i in DiscoveredItem.query.filter_by(
                    project_id=to_project_id, kind="case",
                    selectable=True).order_by(DiscoveredItem.path).limit(1000)]
    elif kind == "suite":
        rows = [{"value": f"suite:{s.id}", "label": f"Suite — {s.name}"}
                for s in Suite.query.filter_by(project_id=to_project_id).order_by(Suite.name)]
        rows += [{"value": f"collection:{c.id}", "label": f"Collection — {c.name}"}
                 for c in Collection.query.filter_by(project_id=to_project_id).order_by(Collection.name)]
        rows += [{"value": f"discovered_item:{i.id}",
                  "label": f"Repository {i.kind} — {i.path}"}
                 for i in DiscoveredItem.query.filter(
                     DiscoveredItem.project_id == to_project_id,
                     DiscoveredItem.kind.in_(("suite", "collection")),
                     DiscoveredItem.selectable.is_(True)).order_by(
                     DiscoveredItem.path).limit(1000)]
    elif kind == "execution":
        rows = [{"value": f"execution:{e.id}", "label": f"{e.id[:8]} — {e.outcome.value}"}
                for e in Execution.query.filter_by(project_id=to_project_id).order_by(
                    Execution.created_at.desc()).limit(200)]
    return rows


def _safe_url(endpoint: str, **values) -> str:
    try:
        return url_for(endpoint, **values)
    except Exception:
        return ""


def _tm_url(project_link, link) -> str:
    project_id = project_link.tm_project_id
    if link.tm_object_type == "case":
        return _safe_url("tm.case_detail", project_id=project_id, case_id=link.tm_object_id)
    if link.tm_object_type == "plan":
        return _safe_url("tm.plan_detail", project_id=project_id, plan_id=link.tm_object_id)
    if link.tm_object_type == "build":
        build = db.session.get(TMBuild, link.tm_object_id)
        if build:
            return _safe_url("tm.plan_detail", project_id=project_id,
                             plan_id=build.plan_id, build=build.id)
    if link.tm_object_type == "suite":
        return _safe_url("tm.spec_tree", project_id=project_id)
    if link.tm_object_type == "execution":
        execution = db.session.get(TMExecution, link.tm_object_id)
        if execution:
            return _safe_url("tm.execute_view", project_id=project_id,
                             plan_id=execution.plan_id)
    return ""


def _to_url(link) -> str:
    if link.to_object_type == "release":
        return _safe_url("portal.release_detail", release_id=link.to_object_id)
    if link.to_object_type == "discovered_item":
        return _safe_url("portal.discovered_detail", item_id=link.to_object_id)
    if link.to_object_type == "suite":
        return _safe_url("portal.suite_detail", suite_id=link.to_object_id)
    if link.to_object_type == "collection":
        return _safe_url("portal.collection_detail", coll_id=link.to_object_id)
    if link.to_object_type == "execution":
        return _safe_url("portal.execution_detail", execution_id=link.to_object_id)
    if link.to_object_type == "plan":
        return _safe_url("portal.project_detail",
                         project_id=link.project_link.to_project_id, tab="test")
    return ""


def _to_live_meta(to_obj: ResolvedObject) -> dict:
    """Small live display projection for panels (SYN-01/LNK-20).

    This reads the existing Orchestrator execution rows at render time;
    no result data is copied into the link tables.
    """
    obj = to_obj.obj
    if obj is None:
        return {}
    query = Execution.query.filter_by(project_id=to_obj.project_id)
    if isinstance(obj, DiscoveredItem):
        query = query.filter(Execution.source_item_id == obj.id)
    elif isinstance(obj, Suite):
        query = query.filter(Execution.suite_id == obj.id)
    elif isinstance(obj, Collection):
        query = query.filter(Execution.collection_id == obj.id)
    elif isinstance(obj, Release):
        query = query.filter(Execution.release_id == obj.id)
    else:
        return {}
    latest = query.filter(Execution.finished_at.isnot(None)).order_by(
        Execution.finished_at.desc()).first()
    meta = {"path": getattr(obj, "path", "")}
    if latest is not None:
        outcome = getattr(latest.outcome, "value", str(latest.outcome or ""))
        state = getattr(latest.state, "value", str(latest.state or ""))
        meta.update({
            "last_result": outcome if outcome != "none" else state,
            "last_run_at": latest.finished_at,
            "execution_id": latest.id,
        })
    return meta


def object_link_row(user, link: TMObjectLink) -> dict:
    tm_obj = resolve_tm_object(link.kind, link.tm_object_type, link.tm_object_id)
    to_obj = resolve_to_object(link.kind, link.to_object_type, link.to_object_id)
    tm_project = link.project_link.tm_project
    tm_visible = tm_project is not None and can_view_project(user, tm_project)
    to_visible = user_can_access_to_project(
        user, link.project_link.to_project_id)
    return {
        "link": link,
        "tm_label": tm_obj.label if tm_visible else "No Arktos Drumlin access",
        "to_label": to_obj.label if to_visible else "No Arktos Firn access",
        "tm_url": _tm_url(link.project_link, link) if tm_visible else "",
        "to_url": _to_url(link) if to_visible else "",
        "tm_exists": tm_obj.obj is not None,
        "to_exists": to_obj.obj is not None,
        "to_meta": _to_live_meta(to_obj) if to_visible else {},
    }


def object_rows(user, project_link: TMProjectLink, *, include_detached=True) -> list[dict]:
    query = TMObjectLink.query.filter_by(project_link_id=project_link.id)
    if not include_detached:
        query = query.filter(TMObjectLink.state != LINK_DETACHED)
    return [object_link_row(user, link) for link in
            query.order_by(TMObjectLink.created_at).all()]


def detached_object_rows(user, project_link: TMProjectLink) -> list[dict]:
    """Detached object links remain inspectable history after unlink (LNK-12)."""
    return [row for row in object_rows(user, project_link, include_detached=True)
            if row["link"].state == LINK_DETACHED]


def unlinked_case_views(user, project_link: TMProjectLink) -> dict | None:
    """LNK-63 unlinked-object lists for the two automation inventories.

    Returns None when the user may not read the TO counterpart project; the
    template then shows the standard permission placeholder instead of
    object names (SYN-06).
    """
    if not user_can_access_to_project(user, project_link.to_project_id):
        return None
    linked = TMObjectLink.query.filter_by(
        project_link_id=project_link.id, kind="case").filter(
        TMObjectLink.state != LINK_DETACHED).all()
    linked_tm = {row.tm_object_id for row in linked}
    linked_to = {row.to_object_id for row in linked}
    tm_rows = []
    tm_count = 0
    tm_query = TMTestCase.query.filter(
        TMTestCase.project_id == project_link.tm_project_id,
        TMTestCase.status != TMMainStatus.OBSOLETE).order_by(
        TMTestCase.identifier)
    for case in tm_query.all():
        if case.id in linked_tm:
            continue
        tm_count += 1
        if len(tm_rows) < 50:
            tm_rows.append(case)
    to_rows = []
    to_count = 0
    to_query = DiscoveredItem.query.filter_by(
        project_id=project_link.to_project_id, kind="case",
        selectable=True).order_by(
        DiscoveredItem.path)
    for item in to_query.all():
        if item.id in linked_to:
            continue
        to_count += 1
        if len(to_rows) < 50:
            to_rows.append(item)
    return {"tm_rows": tm_rows, "tm_count": tm_count,
            "to_rows": to_rows, "to_count": to_count}


def _tm_project_link_counts(link):
    broken = detached = active = 0
    if not link:
        return active, broken, detached
    for obj in link.object_links:
        if obj.state == LINK_BROKEN and not obj.ignored:
            broken += 1
        elif obj.state == LINK_DETACHED:
            detached += 1
        else:
            active += 1
    return active, broken, detached


def _linked_release_rows(link):
    release_ids = []
    for object_link in TMObjectLink.query.filter_by(
            project_link_id=link.id, kind="release",
            state=LINK_ACTIVE).order_by(TMObjectLink.created_at).all():
        if object_link.to_object_id not in release_ids:
            release_ids.append(object_link.to_object_id)
    return [release for release in (
        db.session.get(Release, release_id) for release_id in release_ids)
        if release is not None]


def _latest_finished_execution(to_project_id):
    return Execution.query.filter(
        Execution.project_id == to_project_id,
        Execution.finished_at.isnot(None),
        Execution.role != "parent").order_by(
        Execution.finished_at.desc(), Execution.id.desc()).first()


def _tm_project_panel_execution_context(link, to_access):
    if not link or not to_access:
        return None, []
    return _latest_finished_execution(link.to_project_id), \
        _linked_release_rows(link)


def project_panel_tm(user, project: TMProject) -> dict | None:
    if not both_enabled() or not project.opt_automation:
        return None
    link = active_project_link_for_tm(project.id)
    active, broken, detached = _tm_project_link_counts(link)
    to_project = db.session.get(Project, link.to_project_id) if link else None
    to_access = bool(to_project and user_can_access_to_project(user, to_project.id))
    latest_execution, linked_releases = \
        _tm_project_panel_execution_context(link, to_access)
    return {"link": link, "active": active, "broken": broken,
            "detached": detached, "to_project": to_project if to_access else None,
            "to_access": to_access,
            "latest_execution": latest_execution,
            "linked_releases": linked_releases,
            "can_manage": can(user, project, LINKS_MANAGE_PERMISSION) and not project.is_readonly}


def object_panel_tm(user, project: TMProject, obj_type: str, obj_id: str) -> dict | None:
    if not both_enabled() or not project.opt_automation:
        return None
    link = active_project_link_for_tm(project.id)
    if link is None:
        return {"link": None, "rows": [], "can_manage": can(user, project, LINKS_MANAGE_PERMISSION) and not project.is_readonly}
    rows = [object_link_row(user, obj) for obj in TMObjectLink.query.filter_by(
        project_link_id=link.id, tm_object_type=obj_type,
        tm_object_id=obj_id).filter(TMObjectLink.state != LINK_DETACHED).all()]
    return {"link": link, "rows": rows,
            "can_manage": can(user, project, LINKS_MANAGE_PERMISSION) and not project.is_readonly}


def _to_project_link_counts(link):
    counts = {"active": 0, "broken": 0, "detached": 0}
    if not link:
        return counts
    for obj in link.object_links:
        if obj.state == LINK_BROKEN and obj.ignored:
            continue
        counts[obj.state if obj.state in counts else "active"] += 1
    return counts


def _tm_project_candidates(user):
    if not effective_tm_access(user):
        return []
    active_tm_ids = {row.tm_project_id for row in TMProjectLink.query.filter_by(
        state=LINK_ACTIVE).all()}
    candidates = []
    for candidate in TMProject.query.filter(
            TMProject.status == TMProjectStatus.ACTIVE).order_by(
            TMProject.name).all():
        if candidate.id in active_tm_ids or not candidate.opt_automation:
            continue
        if can(user, candidate, LINKS_MANAGE_PERMISSION):
            candidates.append(candidate)
    return candidates


def project_panel_to(user, to_project_id: str) -> dict | None:
    if not both_enabled():
        return None
    link = active_project_link_for_to(to_project_id)
    counts = _to_project_link_counts(link)
    tm_project = link.tm_project if link else None
    tm_visible = tm_project is not None and can_view_project(user, tm_project)
    candidates = _tm_project_candidates(user) if link is None else []
    can_create = effective_tm_access(user) and can(user, None, "project.create")
    return {"link": link, "tm_project": tm_project if tm_visible else None,
            "tm_visible": tm_visible, "counts": counts,
            "to_project_id": to_project_id,
            "tm_candidates": candidates, "can_create_tm": can_create}


def object_panel_to(user, to_object_type: str, obj) -> dict | None:
    """Compact TO-side panel data. Returns None when the layer is off."""
    panel = project_panel_to(user, obj.project_id)
    if panel is None:
        return None
    link = panel["link"]
    rows = []
    if link is not None:
        rows = [object_link_row(user, obj_link) for obj_link in
                TMObjectLink.query.filter_by(
                    project_link_id=link.id, to_object_type=to_object_type,
                    to_object_id=obj.id).filter(
                        TMObjectLink.state != LINK_DETACHED).all()]
    panel["rows"] = rows
    return panel
