"""Delta-2 review workflow and plan-eligibility predicates.

The browser routes, bulk operations and REST API share this module so the
WFL transition table, author-approval restriction and approved-version edit
semantics cannot diverge. Role customization retained from Delta 1 may only
narrow the Delta-2 actor sets; it can never add Tester/Viewer actors or
change the transition graph.
"""

import json
from dataclasses import dataclass, field

from ..extensions import db
from ..modules import effective_tm_access
from .models import (TMMainStatus, TMProject, TMReviewComment,
                     TMTestCase, tm_setting)
from .permissions import role_in_project
from .versioning import (case_version_locked, copy_case_version,
                         initial_status_for_copied_case_version)

REVIEW_REQUIRED_SETTING = "review.require_approved"

# WFL-01 transition graph. Future may still be assigned when a case is
# created or imported; the Delta-2 table has no edge back into Future, so
# no extra defer transition is offered here.
DEFAULT_RULES = {
    "submit": {
        "from": ["draft", "rework"], "to": "ready_for_review",
        "roles": ["admin", "test_manager", "test_designer"],
    },
    "start_review": {
        "from": ["ready_for_review"], "to": "in_review",
        "roles": ["admin", "test_manager"],
    },
    "approve": {
        "from": ["in_review"], "to": "approved",
        "roles": ["admin", "test_manager"],
    },
    "rework": {
        "from": ["in_review"], "to": "rework",
        "roles": ["admin", "test_manager"],
    },
    "obsolete": {
        "from": ["draft", "ready_for_review", "in_review", "rework",
                 "approved", "future"],
        "to": "obsolete",
        "roles": ["admin", "test_manager"],
    },
    "restore_future": {
        "from": ["future"], "to": "draft",
        "roles": ["admin", "test_manager", "test_designer"],
    },
    "revive": {
        "from": ["obsolete"], "to": "draft",
        "roles": ["admin", "test_manager"], "copies_version": True,
    },
}

ACTION_LABELS = {
    "submit": "Submit for review",
    "start_review": "Start review",
    "approve": "Approve",
    "rework": "Send back to rework",
    "obsolete": "Mark obsolete",
    "restore_future": "Restore Future case to Draft",
    "revive": "Revive as a new Draft version",
}


class WorkflowError(ValueError):
    """Permission or state error raised before any transition mutation."""

    def __init__(self, message, status_code=403):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class TransitionOutcome:
    case: TMTestCase
    action: str
    old_status: TMMainStatus
    new_status: TMMainStatus
    comment: str = ""
    created_version_number: int | None = None
    adoption_runs: list[dict] = field(default_factory=list)

    @property
    def audit_detail(self) -> str:
        detail = (f"{self.case.identifier}: {self.old_status.value} -> "
                  f"{self.new_status.value}")
        if self.created_version_number is not None:
            detail += f" as new version v{self.created_version_number}"
        if self.comment:
            detail += f"; comment: {self.comment}"
        return detail


def transition_rules():
    """WFL-01 rules with any stored Delta-1 role customization narrowed.

    Invalid or widened stored roles are ignored fail-closed. Empty stored
    selections mean "use the default", matching the settings-page contract.
    """
    merged = {action: dict(rule) for action, rule in DEFAULT_RULES.items()}
    raw = tm_setting("review.rules", "")
    if not raw:
        return merged
    try:
        custom = json.loads(raw)
    except (ValueError, TypeError):
        return merged
    if not isinstance(custom, dict):
        return merged
    for action, override in custom.items():
        if action not in merged or not isinstance(override, dict):
            continue
        roles = override.get("roles")
        if not isinstance(roles, list) or not roles:
            continue
        narrowed = [role for role in roles
                    if role in merged[action]["roles"]]
        if narrowed:
            merged[action]["roles"] = sorted(set(narrowed))
    return merged


def review_required(project=None) -> bool:
    """Whether one project requires review before planning/editing.

    Delta 2 makes the review policy project-scoped. The Delta-1 module
    setting remains an installation-wide override so an upgraded site that
    deliberately enabled it does not silently lose enforcement: either the
    project switch or that legacy global switch makes review required.
    """
    if project is not None and getattr(project, "opt_review_required", False):
        return True
    return tm_setting(REVIEW_REQUIRED_SETTING, "0") == "1"


def project_for_case(case):
    """Return the already-loaded project for a case when available."""
    if case is None:
        return None
    return db.session.get(TMProject, case.project_id)


def content_copy_required(case, version, always_version=False,
                          project=None) -> bool:
    """WFL-03/VER-02 copy-on-edit predicate for test-case content."""
    if case_version_locked(version) or always_version:
        return True
    project = project if project is not None else project_for_case(case)
    return bool(review_required(project) and
                case.status == TMMainStatus.APPROVED)


def change_note_required(case, version, always_version=False,
                         project=None) -> bool:
    """Whether a content edit that copies must carry an explicit note."""
    return content_copy_required(case, version, always_version,
                                 project=project)


def plan_case_eligibility_error(case, project=None) -> str:
    """WFL-04/05 rejection text for adding a case to a plan, or empty."""
    if case.status == TMMainStatus.OBSOLETE:
        return "obsolete cases cannot be added to new plans"
    project = project if project is not None else project_for_case(case)
    if review_required(project):
        if case.status != TMMainStatus.APPROVED:
            return "only Approved cases may be added to plans when review is required"
    elif case.status == TMMainStatus.FUTURE:
        return "Future cases cannot be added to plans"
    return ""


def can_add_case_to_plan(case, project=None) -> bool:
    return not plan_case_eligibility_error(case, project=project)


def transition_action_for_status(from_status, to_status) -> str | None:
    """Resolve one exact WFL graph edge to its action name, if it exists."""
    from_value = getattr(from_status, "value", from_status)
    to_value = getattr(to_status, "value", to_status)
    for action, rule in DEFAULT_RULES.items():
        if from_value in rule["from"] and rule["to"] == to_value:
            return action
    return None


def _role_for_user(user, project):
    if not effective_tm_access(user):
        return None
    return role_in_project(user, project.id)


def _rule_for_action(action):
    rule = transition_rules().get(action)
    if rule is None:
        raise WorkflowError("unknown workflow transition", 400)
    return rule


def validate_case_transition(user, project, case, action):
    """Return the transition rule when state, actor and WFL-02 allow it."""
    if project.is_readonly:
        raise WorkflowError("closed and archived projects are read-only", 409)
    rule = _rule_for_action(action)
    role = _role_for_user(user, project)
    if role is None or role not in rule["roles"] or \
            case.status.value not in rule["from"]:
        raise WorkflowError("this workflow transition is not available", 403)
    if action == "approve" and \
            getattr(project, "opt_author_approval_disallowed", False):
        version = case.version_row()
        if version is not None and version.author == user.username:
            raise WorkflowError(
                "the author of this version may not approve it in this project",
                403)
    return rule


def allowed_actions(user, project, case):
    """Transition actions currently available to one user on one case."""
    out = []
    for action in DEFAULT_RULES:
        try:
            validate_case_transition(user, project, case, action)
        except WorkflowError:
            continue
        out.append(action)
    return out


def apply_case_transition(user, project, case, action, comment=""):
    """Validate and mutate one transition without committing.

    Obsolete revival copies the current content into a never-reused Draft
    version (WFL-01 + VER-02). Optional transition comments are stored as
    review comments attached to the resulting current version.
    """
    rule = validate_case_transition(user, project, case, action)
    old = case.status
    comment = (comment or "").strip()[:4000]
    created_number = None
    target_version = case.version_row()
    if target_version is None:
        raise WorkflowError("the case has no current version", 409)
    if rule.get("copies_version"):
        note = comment or (
            f"Revived from Obsolete version {target_version.version}")
        target_version = copy_case_version(
            case, target_version, user.username, note)
        created_number = target_version.version
    case.status = TMMainStatus(rule["to"])
    if rule.get("copies_version"):
        # Keep the central copied-version initial-state predicate in force
        # even though WFL-01 currently names Draft explicitly.
        case.status = initial_status_for_copied_case_version(project)
    if comment:
        db.session.add(TMReviewComment(
            case_id=case.id, version_id=target_version.id,
            author=user.username, text=comment))
    adoption_runs = []
    if case.status == TMMainStatus.APPROVED:
        # VER-26: approval-time adoption participates in the caller's
        # transaction; each opted-in open plan is one audited adoption run.
        from .version_adoption import auto_adopt_case_version
        adoption_runs = auto_adopt_case_version(project, case, user.username)
    return TransitionOutcome(
        case=case, action=action, old_status=old, new_status=case.status,
        comment=comment, created_version_number=created_number,
        adoption_runs=adoption_runs)


def perform_case_transition(user, project, case, action, comment="", reason=None):
    """Apply, sign when configured, commit and audit one workflow transition."""
    from ..audit_foundation import require_valid_reason, write_audit_record
    from .signatures import (case_version_content_hash, prepare_signature,
                             sign_object, signature_comment)
    validate_case_transition(user, project, case, action)
    signature_auth = prepare_signature(
        user, project, "case_approval",
        object_type="case", object_id=case.id) \
        if action == "approve" else None
    reason_text = require_valid_reason(
        "tm.object_status_changed", reason if reason is not None else comment)
    outcome = apply_case_transition(user, project, case, action, comment)
    write_audit_record(
        user.username, "tm.case.transition", outcome.audit_detail,
        actor_user=user, object_type="test_case", object_id=case.id,
        project_id=project.id, reason=reason_text,
        changes={"status": {"old": outcome.old_status.value,
                            "new": outcome.new_status.value}},
        enforce_reason=True)
    if signature_auth is not None:
        version = case.version_row()
        outcome.signature = sign_object(
            user, signature_auth, action="case_approval",
            object_type="case", object_id=case.id,
            object_version=version.version if version is not None else "",
            object_identifier=case.identifier,
            content_hash=case_version_content_hash(version),
            project_id=project.id, comment=signature_comment(),
            content_reference=f"tm.test_case_version/{version.id}"
            if version is not None else "")
    for run in outcome.adoption_runs:
        write_audit_record(user.username, "tm.plan.version_adoption",
                           run["audit_detail"], actor_user=user,
                           object_type="test_plan",
                           object_id=run["plan"].id if run.get("plan") is not None else "",
                           project_id=project.id)
    db.session.commit()
    return outcome
