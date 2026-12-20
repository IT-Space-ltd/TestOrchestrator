"""Module registry tests (spec §3.4, §6).

The registry is the single source of truth for the two switchable
modules. These tests pin: default state (TO on / TM off — CMP-01),
validated toggling with last-module protection (SET-03), audit entries
(SET-04), endpoint ownership and the disabled-module gate (OFF-02), and
navigation hiding (OFF-01).
"""

import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent
from tests.conftest import login


@pytest.fixture(autouse=True)
def _restore_module_states(app):
    """Module state is global — every test restores the default
    TO-on/TM-off combination so ordering cannot leak."""
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TO, True, "test-teardown")
        modules.set_enabled(modules.MODULE_TM, False, "test-teardown")
        modules.invalidate_cache()


def test_defaults_upgraded_installation_unchanged(app):
    """CMP-01: an existing installation upgrades with Arktos Drumlin
    off and Arktos Firn on — no functional or visual change."""
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True
        assert modules.is_enabled(modules.MODULE_TM) is False
        assert modules.only_module() == modules.MODULE_TO


def test_toggle_tm_on_and_off_audited(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is True
        modules.set_enabled(modules.MODULE_TM, False, "admin")
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is False
        rows = AuditEvent.query.filter_by(event="module.tm.toggled").all()
        assert len(rows) == 2
        assert "off->on" in rows[0].detail
        assert "on->off" in rows[1].detail


def test_last_active_module_cannot_be_switched_off(app):
    """SET-03: with TM already off, switching TO off is rejected."""
    with app.app_context():
        with pytest.raises(ValueError, match="last active module"):
            modules.set_enabled(modules.MODULE_TO, False, "admin")
        assert modules.is_enabled(modules.MODULE_TO) is True


def test_both_can_be_on_and_either_single_survives(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.invalidate_cache()
        assert modules.both_enabled() is True
        assert modules.only_module() is None
        # Now TO may be switched off — TM remains as the last module.
        modules.set_enabled(modules.MODULE_TO, False, "admin")
        modules.invalidate_cache()
        assert modules.only_module() == modules.MODULE_TM
        # And TM may not follow it.
        with pytest.raises(ValueError):
            modules.set_enabled(modules.MODULE_TM, False, "admin")


def test_endpoint_ownership_classification():
    assert modules.module_for_endpoint("portal.projects") == modules.MODULE_TO
    assert modules.module_for_endpoint("main.dashboard") == modules.MODULE_TO
    assert modules.module_for_endpoint("api.get_projects") == modules.MODULE_TO
    assert modules.module_for_endpoint("ingest.push") == modules.MODULE_TO
    assert modules.module_for_endpoint("tm.home") == modules.MODULE_TM
    # Platform endpoints are never module-owned.
    for ep in ("auth.login", "system.modules_page", "system.users",
               "main.audit", "main.about", "main.changelog",
               "sso_admin.providers", "healthz"):
        assert modules.module_for_endpoint(ep) is None, ep


def test_disabled_module_blocks_portal_pages(client, app):
    """OFF-02: direct URL access to a disabled module returns a clear
    'module disabled' response — not a crash, not a blank page."""
    login(client, "admin")
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.set_enabled(modules.MODULE_TO, False, "admin")
        modules.invalidate_cache()
    resp = client.get("/projects")
    assert resp.status_code == 403
    assert b"switched off" in resp.data
    assert b"Arktos Firn" in resp.data
    # Platform pages stay reachable in every combination.
    assert client.get("/system/modules").status_code == 200


def test_disabled_module_blocks_api_with_json(client, app):
    login(client, "admin")
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.set_enabled(modules.MODULE_TO, False, "admin")
        modules.invalidate_cache()
    resp = client.get("/api/v1/ping")
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "module_disabled"


def test_navigation_hides_disabled_module_entries(client, app):
    """OFF-01: navigation entries of a switched-off module are not
    rendered anywhere; settings continuity may still show the enabled
    module's navigation."""
    login(client, "admin")
    resp = client.get("/system/modules")
    nav = re.search(
        rb'<nav aria-label="Main navigation">(?P<nav>.*?)</nav>',
        resp.data, re.DOTALL)
    assert nav is not None
    assert b'href="/projects"' in nav.group("nav")
    assert b'href="/tm/projects"' not in nav.group("nav")
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.set_enabled(modules.MODULE_TO, False, "admin")
        modules.invalidate_cache()
    resp = client.get("/system/modules")
    nav = re.search(
        rb'<nav aria-label="Main navigation">(?P<nav>.*?)</nav>',
        resp.data, re.DOTALL)
    assert nav is not None
    nav_html = nav.group("nav")
    assert b">Dashboard</a>" not in nav_html
    assert b'href="/projects"' not in nav_html
    assert b'href="/executions"' not in nav_html
    assert b'href="/reports"' not in nav_html
    assert b'href="/tm/projects"' in nav_html


def test_tm_storage_surfaces_follow_module_visibility(client, app):
    """OFF-01: the TM storage hub/health affordance is hidden while TM is
    off; enabling the module exposes the administrator surface again."""
    login(client, "admin")
    settings = client.get("/system/settings")
    assert settings.status_code == 200
    assert b"/tm/settings/storage" not in settings.data
    health = client.get("/system/health")
    assert health.status_code == 200
    assert b"Arktos Drumlin storage" not in health.data
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.invalidate_cache()
    settings = client.get("/system/settings")
    assert b"/tm/settings/storage" in settings.data
    health = client.get("/system/health")
    assert b"Arktos Drumlin storage" in health.data


def test_modules_page_admin_only(client):
    """SET-05: module toggles are validated server-side; non-admin roles
    are rejected regardless of what the UI renders."""
    login(client, "admin")
    assert client.get("/system/modules").status_code == 200
    login(client, "tester")
    assert client.get("/system/modules").status_code == 403
    assert client.post("/system/modules/tm/toggle",
                       data={"enable": "1"}).status_code == 403


def test_toggle_route_validates_and_audits(client, app):
    login(client, "admin")
    refused = client.post("/system/modules/tm/toggle", data={"enable": "1"},
                          follow_redirects=True)
    assert b"at least 10 characters" in refused.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is False
    resp = client.post("/system/modules/tm/toggle",
                       data={"enable": "1",
                             "reason": "validation module activation"},
                       follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is True
        assert AuditEvent.query.filter_by(
            event="module.tm.toggled").count() == 1
    # Unknown module ids are a clean 404, never a crash.
    assert client.post("/system/modules/nope/toggle",
                       data={"enable": "1"}).status_code == 404


def test_last_module_protection_through_route(client, app):
    login(client, "admin")
    resp = client.post("/system/modules/to/toggle",
                       data={"enable": "0",
                             "reason": "validation module shutdown"},
                       follow_redirects=True)
    assert b"last active module" in resp.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True


def test_to_off_with_active_executions_requires_choice(client, app):
    """OFF-08: switching Arktos Firn off while executions are
    active requires an explicit consequence choice."""
    from testorchestrator.execution import Execution, ExecutionState, Project
    with app.app_context():
        p = Project(id="p-mod", name="p-mod")
        db.session.add(p)
        db.session.flush()
        ex = Execution(project_id=p.id, state=ExecutionState.QUEUED)
        db.session.add(ex)
        db.session.commit()
    login(client, "admin")
    client.post("/system/modules/tm/toggle",
                data={"enable": "1",
                      "reason": "validation module activation"},
                follow_redirects=True)
    resp = client.post("/system/modules/to/toggle",
                       data={"enable": "0",
                             "reason": "validation module shutdown"},
                       follow_redirects=True)
    assert b"choose explicitly" in resp.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True
    # Explicit finish choice performs the switch.
    resp = client.post("/system/modules/to/toggle",
                       data={"enable": "0", "active_runs": "finish",
                             "reason": "validation module shutdown"},
                       follow_redirects=True)
    assert b"switched off" in resp.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is False


def test_noop_toggle_is_honest(client, app):
    login(client, "admin")
    resp = client.post("/system/modules/tm/toggle", data={"enable": "0"},
                       follow_redirects=True)
    assert b"No change" in resp.data
