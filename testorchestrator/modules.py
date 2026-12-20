"""Module registry — the two switchable product modules (spec §3.4, §6).

The product consists of exactly two modules:

- **Test Orchestrator** (``to``) — the automation product as it exists
  today: projects, discovery, executions, runtimes, reports.
- **Test Management** (``tm``) — the manual/hybrid test-management
  capability: specification trees, plans, builds, manual execution,
  requirements.

The registry is the single source of truth for module state (MOD-02):
navigation, permissions, settings pages, report types and API route
groups all consult it, and a module that is off renders none of its
entries anywhere. State is stored in the existing settings store and
cached in-process; a change takes effect on the next request without
restart (MOD-03). The modules interact only through documented service
interfaces (the link layer), never by reading each other's tables
directly (MOD-04).

Module state defaults: Test Orchestrator **on** (the product before this
specification), Test Management **off** — an upgraded installation sees
no functional or visual change until an administrator turns the module
on explicitly (CMP-01).
"""

from __future__ import annotations

import time

from flask import render_template, request

from .extensions import db
from . import settings as _settings
from .branding import TM_DISPLAY_NAME, TO_DISPLAY_NAME

MAIN_DASHBOARD_ENDPOINT = "main.dashboard"

MODULE_TO = "to"
MODULE_TM = "tm"

MODULES = {
    MODULE_TO: {
        "name": TO_DISPLAY_NAME,
        "description": "Automated test orchestration: discovery from Git, "
                       "runtimes and targets, executions, evidence and "
                       "automation reports.",
    },
    MODULE_TM: {
        "name": TM_DISPLAY_NAME,
        "description": "Manual and hybrid test management: specification "
                       "trees, test plans, builds, manual execution, "
                       "requirements and coverage.",
    },
}

# Setting keys. Defaults: TO on (unchanged product), TM off (CMP-01 —
# upgrades see no change until an administrator enables the module).
ENABLED_KEY = {MODULE_TO: "module_to_enabled", MODULE_TM: "module_tm_enabled"}

# In-process cache — the settings store is hit at most once per few
# seconds per process; toggling writes through and resets the cache, so
# the next request observes the new state (MOD-03).
_cache: dict = {}
_cache_at = 0.0
_CACHE_TTL = 5.0


def _load() -> dict:
    return {
        MODULE_TO: bool(_settings.get(ENABLED_KEY[MODULE_TO], True)),
        MODULE_TM: bool(_settings.get(ENABLED_KEY[MODULE_TM], False)),
    }


def states() -> dict:
    """Current enabled-state of both modules, cached briefly."""
    global _cache, _cache_at
    now = time.monotonic()
    if not _cache or now - _cache_at > _CACHE_TTL:
        _cache = _load()
        _cache_at = now
    return dict(_cache)


def invalidate_cache() -> None:
    global _cache, _cache_at
    _cache, _cache_at = {}, 0.0


def is_enabled(module: str) -> bool:
    return states().get(module, False)


def both_enabled() -> bool:
    s = states()
    return s[MODULE_TO] and s[MODULE_TM]


def only_module() -> str | None:
    """The single active module when exactly one is on — used to decide
    whether the workspace switch renders at all (WS-05)."""
    s = states()
    if s[MODULE_TO] and not s[MODULE_TM]:
        return MODULE_TO
    if s[MODULE_TM] and not s[MODULE_TO]:
        return MODULE_TM
    return None


def set_enabled(module: str, enabled: bool, username: str,
                reason: str | None = None) -> None:
    """Validated state change (SET-03/04/05). Raises ValueError when the
    change would switch off the last active module. Writes Audit trail
    and Operational log entries. When the administrator-supplied reason is
    present, the settings change and strict audit row share one commit."""
    from .logs import emit
    from .models import record_audit

    if module not in MODULES:
        raise ValueError(f"unknown module {module!r}")
    current = states()
    if current[module] == enabled:
        return
    if not enabled and not current[MODULE_TO if module == MODULE_TM
                                    else MODULE_TM]:
        raise ValueError(
            "at least one module must remain active — the last active "
            "module cannot be switched off")
    _settings.set(ENABLED_KEY[module], enabled)
    name = MODULES[module]["name"]
    old_new = "off->on" if enabled else "on->off"
    if reason is None:
        # Internal legacy callers retain the compatibility path; the helper
        # commit still covers the setting mutation because it is already pending.
        record_audit(username, f"module.{module}.toggled",
                     f"{name} {old_new}")
    else:
        from .audit_foundation import write_audit_record
        write_audit_record(
            username, f"module.{module}.toggled", f"{name} {old_new}",
            event_code="settings.module_switched", object_type="module",
            object_id=module, reason=reason,
            changes={"enabled": {"old": not enabled, "new": enabled}},
            enforce_reason=True)
        db.session.commit()
    invalidate_cache()
    emit("modules", f"{name} module switched {'on' if enabled else 'off'} "
                    f"by {username}",
         severity="info" if enabled else "warning")


# ---------- endpoint ownership (OFF-01/OFF-02) ----------
#
# Every endpoint belongs to exactly one of: the TO module, the TM module,
# or the shared platform (always available — authentication, system
# settings, user administration, audit/logs, backup, licensing). The
# platform must stay reachable in every module combination: switching
# Test Orchestrator off must never lock the administrator out of the
# system pages, and the module pages themselves are platform pages.

_PLATFORM_BLUEPRINTS = {
    "auth", "system", "sso", "sso_admin", "directory", "setup",
}
_PLATFORM_ENDPOINTS = {
    "healthz",
    # main blueprint is mixed: dashboard is the TO module's home, the
    # informational/audit pages are platform-level.
    "main.about", "main.notices", "main.thirdparty_file",
    "main.changelog", "main.audit", "main.audit_export",
}
_TO_ENDPOINTS = {
    MAIN_DASHBOARD_ENDPOINT, "main.dashboard_analytics", "main.dashboard_data",
}


def module_for_endpoint(endpoint: str | None) -> str | None:
    """Owning module id for an endpoint, or None for the platform."""
    if not endpoint:
        return None
    if endpoint in _PLATFORM_ENDPOINTS:
        return None
    if endpoint in _TO_ENDPOINTS:
        return MODULE_TO
    bp = endpoint.split(".", 1)[0]
    if bp in _PLATFORM_BLUEPRINTS:
        return None
    if bp in ("tm", "tm_api"):
        return MODULE_TM
    if bp in ("portal", "api", "ingest"):
        return MODULE_TO
    # Unknown/unregistered endpoints (404s) are never module-gated.
    return None


def module_gate_response():
    """OFF-02: direct URL/API access to a disabled module returns a
    clear 'module disabled' response — never a crash, never a blank
    page, and no module data. JSON for API paths, a rendered page for
    browser requests."""
    owner = module_for_endpoint(request.endpoint)
    if owner is None or is_enabled(owner):
        return None
    name = MODULES[owner]["name"]
    if request.path.startswith("/tm/api/"):
        from flask import jsonify
        return jsonify({
            "error": {
                "kind": "module_disabled",
                "message": f"The {name} module is currently switched off by "
                           "your administrator.",
                "details": {},
            },
        }), 403
    if request.path.startswith(("/api/", "/ingest/")):
        from flask import jsonify
        return jsonify({
            "error": "module_disabled",
            "message": f"The {name} module is currently switched off by "
                       "your administrator.",
        }), 403
    return render_template(
        "system/module_disabled.html", module_name=name), 403


def data_summary(module: str) -> str:
    """One-line data summary for the modules page (SET-01). Kept
    defensive — a half-migrated schema must never break the page."""
    try:
        if module == MODULE_TO:
            from .execution import Execution, Project
            projects = db.session.query(Project).count()
            executions = db.session.query(Execution).count()
            return f"{projects} projects, {executions} executions"
        # Test Management — tables arrive with the module itself; count
        # defensively so early states report honestly.
        from .tm.models import TMProject, TMTestCase
        projects = db.session.query(TMProject).count()
        cases = db.session.query(TMTestCase).count()
        return f"{projects} projects, {cases} test cases"
    except Exception:
        return "no data yet" if module == MODULE_TM else "unavailable"


def to_active_run_counts() -> dict:
    """OFF-08: counts for the Test-Orchestrator-off confirmation dialog —
    executions currently active or scheduled. Defensive: the dialog must
    render even when tables are mid-migration."""
    try:
        from .execution import Execution, ExecutionState
        active = db.session.query(Execution).filter(
            Execution.state.in_([ExecutionState.QUEUED,
                                 ExecutionState.DISPATCHED,
                                 ExecutionState.RUNNING])).count()
    except Exception:
        active = 0
    try:
        from .execution import Schedule
        schedules = db.session.query(Schedule).filter_by(enabled=True).count()
    except Exception:
        schedules = 0
    return {"active": active, "schedules": schedules}


# ---------- workspaces (spec §4) ----------

TM_ROLES = ("test_manager", "test_designer", "tester", "viewer")
TM_ROLE_LABELS = {
    "test_manager": "Test Manager",
    "test_designer": "Test Designer",
    "tester": "Tester",
    "viewer": "Viewer",
}


def effective_tm_access(user) -> bool:
    """Whether the user may enter the Test Management workspace (7.2.2).
    The Admin role implies access to both workspaces; the existing Test
    Manager role maps into TM automatically so existing users need no
    extra work."""
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_admin", False):
        return True
    if getattr(user, "role", None) is not None and user.role.value == "test_manager":
        return True
    return bool(getattr(user, "tm_access", False))


def effective_to_access(user) -> bool:
    """Whether the user may enter the Test Orchestrator workspace.
    Defaults yes for existing users; admins always."""
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_admin", False):
        return True
    return bool(getattr(user, "to_access", True))


def effective_tm_role(user) -> str:
    """The user's default Test Management role (ACC-01): the stored
    value, or the derivation rule for the pre-spec roles."""
    stored = getattr(user, "tm_role", "") or ""
    if stored in TM_ROLES:
        return stored
    role = getattr(getattr(user, "role", None), "value", "")
    if role in ("admin", "test_manager"):
        return "test_manager"
    if role in ("tester",):
        return "tester"
    return "viewer"


def workspace_access(user) -> dict:
    """Both effective access flags in one call — drives WS-02/WS-06."""
    return {"tm": effective_tm_access(user), "to": effective_to_access(user)}


def workspace_for_path(path: str) -> str | None:
    """The workspace a URL belongs to. Deep links therefore always open
    in the correct workspace regardless of the remembered one (WS-07)."""
    if path == "/tm" or path.startswith("/tm/"):
        return MODULE_TM
    if path.startswith(("/static", "/system", "/login", "/logout", "/account",
                        "/about", "/sso", "/setup", "/healthz", "/auth")):
        return None  # platform chrome — workspace-neutral
    return MODULE_TO


def _workspace_endpoint(workspace: str) -> str:
    return "tm.home" if workspace == MODULE_TM else MAIN_DASHBOARD_ENDPOINT


def _default_workspace_preference(user) -> str:
    want = (getattr(user, "default_workspace", "") or "").strip()
    if want == "last":
        want = (getattr(user, "last_workspace", "") or "").strip()
    if want:
        return want
    from . import settings as _settings
    want = _settings.get("default_workspace", "")
    if want == "last":
        want = (getattr(user, "last_workspace", "") or "").strip()
    return want


def _usable_workspaces(user) -> list[str]:
    """Workspace ids the user may enter right now — access flags AND the
    current module switches together. Never use stored preferences to
    widen either half of that rule."""
    access = workspace_access(user)
    state = states()
    usable = []
    if access["tm"] and state[MODULE_TM]:
        usable.append(MODULE_TM)
    if access["to"] and state[MODULE_TO]:
        usable.append(MODULE_TO)
    return usable


def _preferred_workspace(user) -> str | None:
    usable = _usable_workspaces(user)
    if not usable:
        return None
    want = _default_workspace_preference(user)
    if want in usable:
        return want
    return usable[0]


def shell_workspace_for_path(user, path: str) -> str | None:
    """Active workspace identity for shell chrome on a request.

    Only workspace-owned URLs have an active workspace. Platform pages are
    workspace-neutral: they may use the remembered workspace as a return
    target, but they are not themselves inside either workspace (WS-05).
    Disabled or inaccessible workspaces never become active through a
    deep-link attempt.
    """
    owned = workspace_for_path(path)
    if owned and owned in _usable_workspaces(user):
        return owned
    return None


def continuity_workspace(user) -> str | None:
    """Workspace to use for return/home affordances on neutral pages.

    Continuity prefers the last workspace actually remembered for the
    user, but only while both module state and workspace access still
    permit it. Otherwise it falls back to the normal landing preference.
    """
    if not getattr(user, "is_authenticated", False):
        return None
    remembered = (getattr(user, "last_workspace", "") or "").strip()
    if remembered in _usable_workspaces(user):
        return remembered
    return _preferred_workspace(user)


def _settings_navigation_path(path: str) -> bool:
    """Whether a platform path belongs to the settings/administration area.

    System settings are suite-wide rather than workspace-owned, but entering
    them is not a workspace switch: their sidebar continues showing the
    workspace navigation the user came from. Workspace-owned module settings
    (notably ``/tm/settings/...``) are already classified by
    ``workspace_for_path`` and do not need this neutral-page rule.
    """
    return path == "/system" or path.startswith("/system/")


def navigation_workspace_for_path(user, path: str) -> str | None:
    """Workspace whose module navigation is rendered for a request.

    Workspace-owned pages render their own navigation only when that
    module is enabled and accessible. Settings/administration pages remain
    workspace-neutral for identity and deep-link ownership, but keep the
    access-aware continuity workspace's navigation so primary entries never
    vanish while configuring the product. Other neutral platform pages render
    no workspace-owned navigation while the workspace system is active; when
    Test Management is off they retain the pre-workspace Test Orchestrator
    navigation exactly as upgraded installations expect (CMP-01/WS-02).
    """
    if not getattr(user, "is_authenticated", False):
        return None
    usable = _usable_workspaces(user)
    owned = workspace_for_path(path)
    if owned:
        return owned if owned in usable else None
    if _settings_navigation_path(path):
        return continuity_workspace(user)
    if not states().get(MODULE_TM) and MODULE_TO in usable:
        return MODULE_TO
    return None


def landing_endpoint(user) -> str:
    """Where a user is placed after sign-in or when hitting the product
    root (WS-03/WS-06): their default workspace if it is usable, else the
    single workspace they have, else the product dashboard."""
    chosen = _preferred_workspace(user)
    if chosen is None:
        return MAIN_DASHBOARD_ENDPOINT  # nothing usable — the gate explains
    return _workspace_endpoint(chosen)


def switch_visible(user) -> bool:
    """WS-02/WS-06: the workspace switch renders only when both modules
    are on AND the user may enter both workspaces."""
    return both_enabled() and effective_tm_access(user) and effective_to_access(user)
