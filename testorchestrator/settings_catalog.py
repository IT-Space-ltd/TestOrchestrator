"""Canonical grouped administrator settings catalog.

The settings overview and the administration sidebar both render from this
inventory so module-scope grouping cannot drift between the two surfaces.
Operational audit/log/changelog destinations that already live directly under
Administration remain overview-only children of the advanced diagnostics card;
actual settings destinations are the entries marked ``nav``.
"""

from .branding import TM_DISPLAY_NAME, TO_DISPLAY_NAME


TOKEN_DATABASE = "database"
TOKEN_MODULES = "modules"
TOKEN_REPORT = "report"
TOKEN_WRENCH = "wrench"


def _item(key, endpoint, label, description="", icon="", **options):
    return {
        "key": key,
        "endpoint": endpoint,
        "label": label,
        "sidebar_label": options.get("sidebar_label") or label,
        "description": description,
        "icon": icon,
        "fragment": options.get("fragment", ""),
        "nav": options.get("nav", True),
        "settings": options.get("settings", True),
        "children": options.get("children", ()),
    }


GENERAL_ENTRIES = (
    _item(
        TOKEN_MODULES, "system.modules_page", "Modules",
        "Switch the Arktos Drumlin and Arktos Firn modules on or off — data is always retained.",
        TOKEN_MODULES),
    _item(
        "network", "system.network", "Server & security",
        "Reachable address, HTTPS certificate, and ports — validated before apply.",
        "shield", sidebar_label="Network & certificates"),
    _item(
        TOKEN_DATABASE, "system.database_status", "Database",
        "Active backend status, PostgreSQL connection and migration — validated before any data moves.",
        TOKEN_DATABASE),
    _item(
        "backup", "system.backup_page", "Backup & restore",
        "Encrypted settings backups, restore validation and recovery reports.",
        "archive"),
    _item(
        "validation", "system.validation_overview", "Validation",
        "System information, installation verification, configuration baselines and validation evidence reports.",
        TOKEN_REPORT),
    _item(
        "licence", "system.licence_admin", "Licence",
        "Licence status, activation and customer validity information.",
        "licence"),
    _item(
        "about", "system.settings_about", "About",
        "Current version and the story behind the suite and product names.",
        "info"),
    _item(
        "users", "system.users", "Users & access",
        "Accounts, roles, activation, project access and module defaults.",
        "users", sidebar_label="Users"),
    _item(
        "sso", "sso_admin.providers", "SSO & authentication",
        "OIDC, SAML 2.0, and LDAP/Active Directory providers, group-to-role mapping, directory import.",
        "lock"),
    _item(
        "secrets", "system.secrets", "Credentials & secrets",
        "Named encrypted secrets referenced by source-control bindings, module integrations and runtimes — values never shown.",
        "key", sidebar_label="Credentials"),
    _item(
        "health", "system.system_health", "System health & services",
        "Status of application services, guarded restart, recovery guidance.",
        "health", sidebar_label="Health & services"),
    _item(
        "advanced-diagnostics", "system.audit_settings",
        "Advanced / diagnostics",
        "Audit, operational logs, changelog and third-party notices.",
        TOKEN_WRENCH, nav=False,
        children=(
            _item("audit", "main.audit", "Audit", nav=False,
                  settings=False),
            _item("audit-settings", "system.audit_settings",
                  "Audit settings"),
            _item("alarm-settings", "system.system_health",
                  "Alarm settings", fragment="#system-alarms"),
            _item("operational-logs", "system.operational_logs",
                  "Operational logs", nav=False, settings=False),
            _item("operational-log-retention",
                  "system.operational_log_retention",
                  "Operational log retention"),
            _item("changelog", "main.changelog", "Changelog", nav=False,
                  settings=False),
            _item("notices", "main.notices", "Notices & licences",
                  nav=False, settings=False),
        )),
)


DRUMLIN_ENTRIES = (
    _item(
        "attachments", "tm.attachment_settings", "Attachment settings",
        "Allowed attachment types and sizes, evidence retention and explicit pruning controls.",
        "attachment"),
    _item(
        "storage", "tm.storage_settings", "Storage destinations",
        "Attachment and generated-document destinations, migration jobs and connection-test state.",
        TOKEN_DATABASE),
    _item(
        "review", "tm.review_settings", "Review workflow",
        "Case review transitions, actor permissions and approved-only planning controls.",
        "workflow"),
    _item(
        "project-options", "tm.project_option_settings",
        "Project option defaults",
        "Feature defaults for new projects and priority-class limits.",
        TOKEN_MODULES),
    _item(
        "copy", "tm.copy_settings", "Copy settings",
        "Copy limits, background-job thresholds and administrator defaults.",
        "copy"),
    _item(
        "documents", "tm.document_settings", "Document settings",
        "Generated-document branding, header and footer text, confidentiality markings.",
        TOKEN_REPORT),
    _item(
        "home-page", "tm.home_settings", "Home page widgets",
        "Optional assignment and plan-progress widgets on the Arktos Drumlin home dashboard.",
        "home"),
    _item(
        "watching", "tm.watch_settings", "Watching",
        "Retention of in-app watched-change feed entries.",
        "watch"),
    _item(
        "custom-fields", "tm.cf_admin", "Custom fields",
        "System-level custom-field definitions, validation and visibility rules.",
        "fields"),
    _item(
        "issue-trackers", "tm.issue_tracker_settings", "Issue trackers",
        "Reusable tracker connections, capability checks and credential references.",
        "issue"),
    _item(
        "repositories", "tm.repository_settings", "Code repositories",
        "Reusable repository connections used by test-management automation links.",
        "repo"),
    _item(
        "requirement-sources", "tm.requirement_source_settings",
        "Requirement sources",
        "External requirement-source connections and synchronisation credentials.",
        "plug"),
    _item(
        "templates", "tm.global_text_templates", "Text templates",
        "Global reusable rich-text templates and per-field defaults.",
        TOKEN_REPORT),
    _item(
        "api", "tm.api_settings", "REST API settings",
        "API enablement, token expiry defaults and per-token rate limits.",
        "api"),
    _item(
        "extensions", "tm.extension_settings", "Extensions",
        "Installed extensions, compatibility state and administrator-controlled lifecycle.",
        "extensions"),
    _item(
        "audit-review", "tm.audit_review_settings",
        "Audit review settings",
        "Review procedure reference, unreviewed-age alarm limit and saved critical-event filters.",
        "lock"),
)


FIRN_ENTRIES = (
    _item(
        "infrastructure", "system.infrastructure",
        "Workers & Test Framework Runtimes",
        "Local and remote workers, agentless SSH targets, KRE and framework runtime registrations, installer downloads, status.",
        "workers", sidebar_label="Workers & runtimes"),
    _item(
        "integrations", "system.integrations_page",
        "Orchestrator integrations",
        "Git evidence export, CI API tokens and execution-notification webhooks.",
        "plug", sidebar_label="Infrastructure"),
    _item(
        "reporting", "system.reporting_page",
        "Reports, storage & retention",
        "Report generation (bundled JRE auto-detected), publication, storage and retention.",
        TOKEN_REPORT),
    _item(
        "reconciliation", "portal.reconciliation", "Reconciliation",
        "Ambiguous executions, held runner capacity and orphaned evidence requiring operator reconciliation.",
        TOKEN_WRENCH),
)


SETTINGS_GROUPS = (
    {
        "key": "general",
        "label": "General",
        "overview_label": "General",
        "module": "",
        "description": "Suite-wide platform configuration, access, protection and diagnostics.",
        "entries": GENERAL_ENTRIES,
    },
    {
        "key": "drumlin",
        "label": "Drumlin",
        "overview_label": TM_DISPLAY_NAME,
        "module": "tm",
        "description": "Test-management module configuration, integrations and administrator defaults.",
        "entries": DRUMLIN_ENTRIES,
    },
    {
        "key": "firn",
        "label": "Firn",
        "overview_label": TO_DISPLAY_NAME,
        "module": "to",
        "description": "Automation-orchestration runtime, integration and reporting configuration.",
        "entries": FIRN_ENTRIES,
    },
)


def _settings_items():
    for group in SETTINGS_GROUPS:
        for entry in group["entries"]:
            items = entry["children"] or (entry,)
            for item in items:
                if item["settings"]:
                    yield group, item


def _trail(group, item):
    return {
        "group_key": group["key"],
        "group_label": group["overview_label"],
        "entry_key": item["key"],
        "entry_label": item["sidebar_label"],
    }


def _path_within(path, base):
    if path == base:
        return True
    prefix = base if base.endswith("/") else base + "/"
    return path.startswith(prefix)


def settings_breadcrumb(endpoint, path=""):
    """Return the canonical settings group trail for a settings page.

    Exact endpoint matches cover the primary destinations. The path fallback
    keeps their server-rendered subflows (for example user access, storage
    migration details, provider editing and runtime wizards) in the same
    visible group without duplicating those implementation endpoints in the
    navigation inventory.
    """
    if endpoint:
        for group, item in _settings_items():
            if item["endpoint"] == endpoint:
                return _trail(group, item)
    if not path:
        return None
    from flask import url_for
    from werkzeug.routing import BuildError
    best = None
    best_length = -1
    for group, item in _settings_items():
        try:
            base = url_for(item["endpoint"])
        except BuildError:
            continue
        if len(base) > best_length and _path_within(path, base):
            best = (group, item)
            best_length = len(base)
    return _trail(*best) if best else None
