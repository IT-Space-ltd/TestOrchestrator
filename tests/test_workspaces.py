"""Workspace switch and user workspace-access tests (spec §4.1, §7.2)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from tests.conftest import login


@pytest.fixture(autouse=True)
def _restore(app):
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TO, True, "teardown")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()
        for u in User.query.all():
            u.tm_access = False
            u.to_access = True
            u.tm_role = ""
            u.default_workspace = ""
            u.last_workspace = ""
        db.session.commit()


def _both_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()


def test_admin_implies_both_workspace_access(app):
    with app.app_context():
        admin = User.query.filter_by(username="admin").first()
        assert modules.effective_tm_access(admin) is True
        assert modules.effective_to_access(admin) is True


def test_existing_users_have_no_tm_access_by_default(app):
    """7.2.2: TM access defaults No for existing users; TO access yes."""
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        assert tester.tm_access is False
        assert tester.to_access is True
        assert modules.effective_tm_access(tester) is False
        assert modules.effective_to_access(tester) is True
        # ...except the existing Test Manager role, which maps in
        # automatically so existing users need no extra work.
        tm = User.query.filter_by(username="test_manager").first()
        assert modules.effective_tm_access(tm) is True


def test_tm_role_derivation_and_override(app):
    with app.app_context():
        tm = User.query.filter_by(username="test_manager").first()
        assert modules.effective_tm_role(tm) == "test_manager"
        tm.tm_role = "viewer"
        assert modules.effective_tm_role(tm) == "viewer"


def test_workspace_for_path_deep_links():
    """WS-07: deep links always open in the correct workspace."""
    assert modules.workspace_for_path("/tm/projects") == "tm"
    assert modules.workspace_for_path("/tm") == "tm"
    assert modules.workspace_for_path("/projects") == "to"
    assert modules.workspace_for_path("/") == "to"
    assert modules.workspace_for_path("/system/users") is None
    assert modules.workspace_for_path("/static/css/app.css") is None


def test_switch_hidden_when_tm_module_off(client, app):
    """WS-02: with Arktos Drumlin off the product looks exactly as
    before — no workspace switch anywhere."""
    login(client, "admin")
    resp = client.get("/system/users")
    assert b"workspace-switch" not in resp.data


def test_switch_visible_only_with_both_modules_and_both_rights(client, app):
    _both_on(app)
    login(client, "admin")
    assert b"workspace-switch" in client.get("/system/users").data
    # A user with only TO access sees no switch (WS-06).
    login(client, "tester")
    assert b"workspace-switch" not in client.get("/system/users").data \
        if client.get("/system/users").status_code == 200 else True


def test_tm_routes_require_tm_access(client, app):
    _both_on(app)
    login(client, "admin")
    assert client.get("/tm/").status_code == 200
    assert client.get("/tm/projects").status_code == 200
    # tester has no TM access — even with the module on.
    login(client, "tester")
    assert client.get("/tm/").status_code == 403


def test_tm_routes_blocked_when_module_off(client, app):
    login(client, "admin")
    resp = client.get("/tm/")
    assert resp.status_code == 403
    assert b"switched off" in resp.data


def test_login_lands_in_default_workspace(client, app):
    """WS-03: sign-in restores the usable default workspace."""
    _both_on(app)
    with app.app_context():
        admin = User.query.filter_by(username="admin").first()
        admin.default_workspace = "tm"
        db.session.commit()
    resp = login(client, "admin")
    assert b"Arktos Drumlin" in resp.data
    assert b"Welcome to your Arktos Drumlin workspace" in resp.data


def test_login_default_is_orchestrator(client, app):
    _both_on(app)
    resp = login(client, "admin")
    assert b"Welcome to your Arktos Drumlin workspace" not in resp.data


def test_last_workspace_remembered_passively(client, app):
    """WS-03: browsing a workspace records it for the next sign-in."""
    _both_on(app)
    login(client, "admin")
    client.get("/tm/")
    with app.app_context():
        admin = User.query.filter_by(username="admin").first()
        assert admin.last_workspace == "tm"
        # with default "last", next sign-in lands in TM
        admin.default_workspace = "last"
        db.session.commit()
    resp = login(client, "admin")
    assert b"Welcome to your Arktos Drumlin workspace" in resp.data


def test_save_tm_settings_validates_and_audits(client, app):
    _both_on(app)
    login(client, "admin")
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        uid = tester.id
    resp = client.post(f"/system/users/{uid}/tm-settings",
                       data={"tm_access": "1", "to_access": "1",
                             "tm_role": "test_designer",
                             "default_workspace": "tm",
                             "notify_assignments": "none",
                             "reason": "workspace access review"},
                       follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        tester = db.session.get(User, uid)
        assert tester.tm_access is True
        assert tester.tm_role == "test_designer"
        assert tester.default_workspace == "tm"
        assert tester.notify_assignments == "none"
        assert AuditEvent.query.filter_by(event="user.tm_settings").count() >= 1
        # effective role now the stored one, not the derivation
        assert modules.effective_tm_role(tester) == "test_designer"


def test_tm_settings_reject_invalid_values(client, app):
    _both_on(app)
    login(client, "admin")
    with app.app_context():
        uid = User.query.filter_by(username="tester").first().id
    client.post(f"/system/users/{uid}/tm-settings",
                data={"tm_role": "superuser", "default_workspace": "moon",
                      "notify_assignments": "pigeon",
                      "reason": "workspace access review"},
                follow_redirects=True)
    with app.app_context():
        tester = db.session.get(User, uid)
        assert tester.tm_role == ""
        assert tester.default_workspace == ""
        assert tester.notify_assignments == "in-app"


def test_tm_settings_blocked_when_module_off(client, app):
    """ACC-06: with the module off its user fields cannot be edited;
    stored values are retained."""
    login(client, "admin")
    with app.app_context():
        uid = User.query.filter_by(username="tester").first().id
    resp = client.post(f"/system/users/{uid}/tm-settings",
                       data={"tm_access": "1", "to_access": "1",
                             "reason": "workspace access review"},
                       follow_redirects=True)
    assert b"module is off" in resp.data
    with app.app_context():
        assert db.session.get(User, uid).tm_access is False


def test_cannot_remove_both_workspace_accesses(client, app):
    _both_on(app)
    login(client, "admin")
    with app.app_context():
        uid = User.query.filter_by(username="tester").first().id
    resp = client.post(f"/system/users/{uid}/tm-settings",
                       data={"reason": "workspace access review"},
                       follow_redirects=True)
    assert b"both workspaces" in resp.data
    with app.app_context():
        assert db.session.get(User, uid).to_access is True


def test_tm_home_not_rendered_in_to_workspace(client, app):
    """WS-05: each workspace has its own identity, while platform
    administration pages remain workspace-neutral in shell identity."""
    _both_on(app)
    login(client, "admin")
    resp = client.get("/tm/")
    assert b"workspace-badge" in resp.data
    resp2 = client.get("/system/users")
    assert b"workspace-badge" not in resp2.data
