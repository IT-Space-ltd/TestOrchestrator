"""Test Management permission matrix (spec §12).

Fixed role matrix — there are no custom roles and no permission editor
in version 1 (ACC-02). The effective role in a project is the
project-specific membership role when set, else the user's default TM
role (ACC-01); system Admins always act as full admins. Project
visibility (ACC-05) gates sight before the matrix gates action:
private projects are members-only, internal projects are read-only
visible to any user with Test Management access.
"""

from ..modules import effective_tm_access, effective_tm_role
from .models import TMProjectMember, TMVisibility

# capability -> roles allowed (fixed matrix, spec §12). "own" markers
# are resolved by the caller where ownership matters.
MATRIX = {
    "project.create": {"admin", "test_manager"},
    "project.edit": {"admin", "test_manager"},
    "project.archive": {"admin", "test_manager"},
    "project.delete": {"admin"},
    "members.manage": {"admin", "test_manager"},
    "spec.edit": {"admin", "test_manager", "test_designer"},
    "requirements.manage": {"admin", "test_manager", "test_designer"},
    "keywords.manage": {"admin", "test_manager", "test_designer"},
    "platforms.manage": {"admin", "test_manager"},
    "plans.edit": {"admin", "test_manager"},
    "plans.adopt_versions": {"admin", "test_manager"},
    "relations.manage": {"admin", "test_manager", "test_designer"},
    "dependencies.override": {"admin", "test_manager"},
    "milestones.manage": {"admin", "test_manager"},
    "baselines.create": {"admin", "test_manager"},
    "baselines.delete": {"admin"},
    "inventory.manage": {"admin", "test_manager"},
    "assignments.manage": {"admin", "test_manager"},
    "execute": {"admin", "test_manager", "tester"},
    "results.correct_own": {"admin", "test_manager", "tester"},
    "results.correct_others": {"admin", "test_manager"},
    "results.delete": {"admin"},
    "issues.link": {"admin", "test_manager", "tester"},
    "connections.define": {"admin"},
    "connections.bind": {"admin", "test_manager"},
    "view": {"admin", "test_manager", "test_designer", "tester", "viewer"},
    # MON-01: every role with view rights may watch objects in-app.
    "watching": {"admin", "test_manager", "test_designer", "tester", "viewer"},
    # TPL-02 (Delta 2): template management is scope-dependent. Personal
    # templates are user-owned; the scope service additionally requires TM
    # access because personal rows have no project context for can().
    "templates.global": {"admin"},
    "templates.project": {"admin", "test_manager", "test_designer"},
    "templates.personal": {"admin", "test_manager", "test_designer", "tester", "viewer"},
    "import_export": {"admin", "test_manager"},
    "links.manage": {"admin", "test_manager"},
    "api.tokens": {"admin", "test_manager", "test_designer", "tester"},
    # Delta section 4 copy-operation rows. Designers/testers may cancel
    # only their own jobs; that ownership exception is enforced by the
    # cancel route rather than encoded as a broad capability here.
    "copy.history": {"admin", "test_manager", "test_designer"},
    "copy.cancel": {"admin", "test_manager"},
    # PLG-08 (Delta 2): extension lifecycle and configuration are
    # administrator-only; there is no project-scoped grant.
    "extensions.manage": {"admin"},
    # Delta-3 section 9 governance capabilities. Project history itself uses
    # the ordinary view right; these rows govern installation-level review,
    # exception resolution, verification runs and audit/log export work.
    "audit.review": {"admin", "test_manager"},
    "audit.exceptions.resolve": {"admin", "test_manager"},
    "audit.export": {"admin", "test_manager"},
    "audit.integrity.run": {"admin", "test_manager"},
    "audit.history": {
        "admin", "test_manager", "test_designer", "tester", "viewer"},
}


def role_in_project(user, project_id) -> str | None:
    """Effective TM role of the user in one project, or None when the
    user is not a member. Admins are never membership-bound."""
    if getattr(user, "is_admin", False):
        return "admin"
    row = TMProjectMember.query.filter_by(
        project_id=project_id, user_id=user.id).first()
    if row is None:
        return None
    return row.project_role or effective_tm_role(user)


def can_view_project(user, project) -> bool:
    """Sight gate (ACC-05): members see their projects; internal projects
    are read-only visible to any TM-access user; admins see all."""
    if getattr(user, "is_admin", False):
        return True
    if not effective_tm_access(user):
        return False
    if project.visibility == TMVisibility.INTERNAL:
        return True
    return role_in_project(user, project.id) is not None


def can(user, project, capability: str) -> bool:
    """Full permission check: sight first, then the fixed matrix.
    Internal-visibility non-members are always read-only regardless of
    their role elsewhere."""
    if project is not None and not can_view_project(user, project):
        return False
    allowed = MATRIX.get(capability, set())
    if getattr(user, "is_admin", False):
        return "admin" in allowed
    if not effective_tm_access(user):
        return False
    if capability == "project.create":
        return effective_tm_role(user) in allowed
    if project is None:
        return False
    role = role_in_project(user, project.id)
    if role is None:
        return False  # internal-visibility non-member: read-only at most
    return role in allowed


def can_in_plan(user, project, plan, capability: str) -> bool:
    """Plan-scoped fixed-matrix check.

    ACC-31 makes the per-plan override the effective role for objects in
    that plan while preserving the project sight gate and read-only
    internal-visibility non-member behavior from ``can()``.
    """
    if project is None or plan is None or not can(user, project, "view"):
        return False
    allowed = MATRIX.get(capability, set())
    if getattr(user, "is_admin", False):
        return "admin" in allowed
    if not effective_tm_access(user):
        return False
    from .models import role_in_plan
    role = role_in_plan(user, plan, role_in_project(user, project.id))
    return role in allowed


def can_any_active_project(user, capability: str) -> bool:
    """Whether the user holds a capability in at least one Active project.
    Copy entry points use this because the source project only needs read
    access while the create check belongs to the chosen target project."""
    from .models import TMProject, TMProjectStatus
    rows = TMProject.query.filter_by(status=TMProjectStatus.ACTIVE).all()
    return any(can(user, row, capability) for row in rows)


def audit_governance_capable(user, capability: str) -> bool:
    """Installation-level fixed-matrix governance capability.

    Audit review is not owned by any one project. A default-role Test Manager
    qualifies directly; a user whose Test Manager role is project-specific is
    also an authorised reviewer because the same fixed matrix grants that
    capability wherever the role applies. Administrators follow the matrix as
    everywhere else. No custom role or permission editor is involved.
    """
    allowed = MATRIX.get(capability, set())
    if getattr(user, "is_admin", False):
        return "admin" in allowed
    if not effective_tm_access(user):
        return False
    if effective_tm_role(user) in allowed:
        return True
    rows = TMProjectMember.query.filter_by(user_id=user.id).all()
    return any((row.project_role or effective_tm_role(user)) in allowed
               for row in rows)


def membership_role_choices():
    from ..modules import TM_ROLE_LABELS, TM_ROLES
    return [(r, TM_ROLE_LABELS[r]) for r in TM_ROLES]
