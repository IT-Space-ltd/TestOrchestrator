"""Delta-2 final acceptance cross-cutting checks.

The feature-specific acceptance behaviors live in their focused Delta-2 test
modules.  This file pins the release-wide negative criteria, module-state
invisibility, fixed-matrix additions, naming corrections and the keyboard-safe
shape of the new interface controls so the final acceptance pass cannot regress
into documentation-only assertions.
"""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.settings_catalog import SETTINGS_GROUPS
from testorchestrator.tm.permissions import MATRIX
from tests.conftest import login

ROOT = Path(__file__).resolve().parents[1]
TM_DIR = ROOT / "testorchestrator" / "tm"
TEMPLATE_DIR = TM_DIR / "templates" / "tm"


@pytest.fixture(autouse=True)
def _tm_off_after_test(app):
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def test_delta2_fixed_permission_matrix_additions_are_exact():
    """G-06/§15: every added capability is fixed-matrix only."""
    expected = {
        "plans.adopt_versions": {"admin", "test_manager"},
        "relations.manage": {"admin", "test_manager", "test_designer"},
        "dependencies.override": {"admin", "test_manager"},
        "watching": {"admin", "test_manager", "test_designer", "tester", "viewer"},
        "templates.global": {"admin"},
        "templates.project": {"admin", "test_manager", "test_designer"},
        "templates.personal": {"admin", "test_manager", "test_designer", "tester", "viewer"},
        "connections.define": {"admin"},
        "connections.bind": {"admin", "test_manager"},
        "baselines.create": {"admin", "test_manager"},
        "baselines.delete": {"admin"},
        "extensions.manage": {"admin"},
        "import_export": {"admin", "test_manager"},
    }
    for capability, roles in expected.items():
        assert MATRIX[capability] == roles
    # Version comparison deliberately has no separate capability: §15 grants it
    # to every role, which is the existing read-only "view" capability.
    assert MATRIX["view"] == {"admin", "test_manager", "test_designer", "tester", "viewer"}
    assert "roles.custom" not in MATRIX
    assert "permissions.edit" not in MATRIX


def test_delta2_out_of_scope_negative_static_proof():
    """§0/§17-10: no user-group/custom-role schema or routes, no outbound
    user-notification implementation, and no direct-database tracker adapters."""
    production_py = [
        path.read_text(encoding="utf-8")
        for root_name in ("testorchestrator", "migrations")
        for path in (ROOT / root_name).rglob("*.py")
        if "__pycache__" not in path.parts
    ]
    schema_or_model = re.compile(
        r"class\s+(?:UserGroup|CustomRole)\b|"
        r"__tablename__\s*=\s*[\"'](?:user_groups|custom_roles)[\"']")
    assert not any(schema_or_model.search(text) for text in production_py)

    forbidden_routes = re.compile(
        r"@[A-Za-z_]+\.route\([^\n]*(?:user-group|custom-role|permission-editor)",
        re.IGNORECASE)
    assert not any(forbidden_routes.search(text) for text in production_py)

    tm_py = [
        path.read_text(encoding="utf-8")
        for path in TM_DIR.rglob("*.py")
        if "__pycache__" not in path.parts
    ]
    outbound_notification = re.compile(
        r"\b(?:smtplib|flask_mail|sendmail|send_email|mail\.send)\b",
        re.IGNORECASE)
    assert not any(outbound_notification.search(text) for text in tm_py)

    user_access = (ROOT / "testorchestrator" / "templates" / "system" /
                   "user_access.html").read_text(encoding="utf-8")
    assert "in-app+email" not in user_access
    system_routes = (ROOT / "testorchestrator" / "system" / "routes.py").read_text(
        encoding="utf-8")
    assert '("in-app", "none")' in system_routes
    assert '"in-app+email"' not in system_routes

    adapter_files = []
    for pattern in ("issue_*.py", "ers_*.py", "repo_*.py"):
        adapter_files.extend(TM_DIR.glob(pattern))
    direct_database_driver = re.compile(
        r"^\s*(?:import|from)\s+"
        r"(?:sqlite3|psycopg|pymysql|mysql|pyodbc|cx_Oracle|oracledb)\b",
        re.MULTILINE)
    assert adapter_files
    for path in adapter_files:
        assert not direct_database_driver.search(path.read_text(encoding="utf-8")), path


def test_delta2_assignment_notification_options_are_in_app_only(client, app):
    """§17-10 behavior proof: the legacy e-mail choice is neither offered nor
    accepted; a stored legacy value renders as the equivalent in-app choice."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
        user = User.query.filter_by(username="tester").first()
        user.tm_access = True
        user.to_access = True
        user.notify_assignments = "in-app+email"
        db.session.commit()
        user_id = user.id
    login(client, "admin")

    page = client.get(f"/system/users/{user_id}/access")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "In-app + e-mail" not in html
    assert 'value="in-app+email"' not in html
    assert 'value="in-app" selected' in html

    response = client.post(
        f"/system/users/{user_id}/tm-settings",
        data={"tm_access": "1", "to_access": "1",
              "notify_assignments": "in-app+email",
              "reason": "workspace access review"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(User, user_id).notify_assignments == "in-app"


def test_delta2_module_off_invisibility_and_route_gate(client, app):
    """§17-9/G-02: with Drumlin off, new navigation/settings entries vanish
    and browser/API URLs answer with the controlled module-disabled shape."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "test")
        modules.invalidate_cache()
    login(client, "admin")

    dashboard = client.get("/")
    assert dashboard.status_code == 200
    dashboard_text = dashboard.get_data(as_text=True)
    assert "Watched changes" not in dashboard_text
    assert "My templates" not in dashboard_text
    assert "Arktos Drumlin</a>" not in dashboard_text

    settings = client.get("/system/settings")
    assert settings.status_code == 200
    settings_text = settings.get_data(as_text=True)
    assert "/tm/settings/storage" not in settings_text
    assert "/tm/settings/templates" not in settings_text

    browser = client.get("/tm/home")
    assert browser.status_code == 403
    assert "switched off" in browser.get_data(as_text=True)
    api = client.get("/tm/api/v1/projects")
    assert api.status_code == 403
    assert api.get_json()["error"]["kind"] == "module_disabled"

    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    assert client.get("/tm/home").status_code == 200
    enabled_settings = client.get("/system/settings").get_data(as_text=True)
    assert "/tm/settings/storage" in enabled_settings
    assert "/tm/settings/templates" in enabled_settings


def test_delta2_interface_controls_keep_keyboard_accessible_native_shape():
    """UI-01..06 structural contract for the cross-cutting new controls."""
    compare = (TEMPLATE_DIR / "version_compare.html").read_text(encoding="utf-8")
    assert 'role="group" aria-label="Comparison layout"' in compare
    assert "Side-by-side" in compare
    assert "Unified" in compare
    assert "version-compare-grid" in compare
    assert "<a class=\"button" in compare  # native focusable links, not divs

    adopt = (TEMPLATE_DIR / "adopt_versions.html").read_text(encoding="utf-8")
    assert "Nothing will change yet" in adopt
    assert "Compare versions" in adopt
    assert 'type="radio" name="scope"' in adopt
    assert 'type="checkbox" name="entry_ids"' in adopt
    assert 'button type="submit" class="button primary"' in adopt

    execute = (TEMPLATE_DIR / "execute.html").read_text(encoding="utf-8")
    assert "<dt>Dependencies</dt>" in execute
    assert "result is for an earlier version" in execute
    assert "execution-issues" in execute
    assert "extension_panels" in execute
    assert "dependency-override-comment" in execute

    issues = (TEMPLATE_DIR / "_issues.html").read_text(encoding="utf-8")
    assert "link.status" in issues
    assert "link.sync_label" in issues

    base = (ROOT / "testorchestrator" / "templates" / "base.html").read_text(
        encoding="utf-8")
    assert "Watched changes" in base
    assert "My templates" in base
    assert "settings_nav_groups" in base
    assert any(entry["endpoint"] == "tm.global_text_templates"
               for group in SETTINGS_GROUPS
               for entry in group["entries"])

    script = (ROOT / "testorchestrator" / "static" / "js" / "ui-inline.js").read_text(
        encoding="utf-8")
    for expected in (
            'document.createElement("button")',
            'document.createElement("select")',
            'toggle.setAttribute("aria-expanded"',
            'status.setAttribute("aria-live", "polite")',
            "select.focus()",
    ):
        assert expected in script

    extension_panels = (TEMPLATE_DIR / "_extension_panels.html").read_text(
        encoding="utf-8")
    assert '<script src=' in extension_panels
    assert "onerror=" not in extension_panels


def test_delta2_system_generated_automation_actor_uses_product_name():
    """G-07: newly projected Firn evidence is labelled with the current
    user-facing module name rather than the pre-rename Orchestrator label."""
    source = (TM_DIR / "intake_svc.py").read_text(encoding="utf-8")
    assert "from ..branding import TO_DISPLAY_NAME" in source
    assert "TO_DISPLAY_NAME" in source
    assert '"Orchestrator"' not in source
    assert '"orchestrator"' not in source
