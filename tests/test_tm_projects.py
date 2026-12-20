"""Arktos Drumlin projects + membership tests (spec §7.1, §7.2, §12)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.models import (TMProject, TMProjectMember,
                                        TMProjectStatus, TMVisibility)
from testorchestrator.tm.permissions import can, can_view_project
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _create_project(code="SHOP", name="Webshop"):
    p = TMProject(code=code, name=name, owner="admin", created_by="admin")
    db.session.add(p)
    db.session.flush()
    return p


def test_create_project_happy_path(client, app):
    """PRJ-01/02: a project is created in TM with no automation anything;
    the creator becomes its first member."""
    login(client, "admin")
    resp = client.post("/tm/projects/new", data={
        "name": "Webshop", "code": "shop", "description": " storefront ",
        "visibility": "private", "start_date": "2026-01-05",
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        p = TMProject.query.filter_by(code="SHOP").first()
        assert p is not None
        assert p.name == "Webshop"
        assert p.status == TMProjectStatus.ACTIVE
        assert p.owner == "admin"
        member = TMProjectMember.query.filter_by(project_id=p.id).first()
        assert member.project_role == "test_manager"
        assert AuditEvent.query.filter_by(
            event="tm.project.created").count() == 1


def test_create_validates_code_format_and_uniqueness(client, app):
    login(client, "admin")
    resp = client.post("/tm/projects/new", data={
        "name": "Bad", "code": "x",  # too short per default pattern
    }, follow_redirects=True)
    assert b"format" in resp.data
    with app.app_context():
        _create_project()
        db.session.commit()
    resp = client.post("/tm/projects/new", data={
        "name": "Other", "code": "SHOP",
    }, follow_redirects=True)
    assert b"already in use" in resp.data
    resp = client.post("/tm/projects/new", data={
        "name": "Webshop", "code": "OTHER",
    }, follow_redirects=True)
    assert b"already exists" in resp.data


def test_tester_cannot_create_projects(client, app):
    """Permission matrix §12: testers execute, they do not create
    projects."""
    login(client, "tester")
    assert client.get("/tm/projects/new").status_code == 403
    assert client.post("/tm/projects/new", data={
        "name": "X", "code": "XX"}).status_code == 403


def test_private_project_invisible_to_non_members(client, app):
    """ACC-05: private projects are members-only — invisible means 404,
    never a leak."""
    with app.app_context():
        p = _create_project()
        db.session.commit()
        pid = p.id
    login(client, "test_manager")  # TM access through role, but not a member
    assert client.get(f"/tm/projects/{pid}").status_code == 404
    resp = client.get("/tm/projects")
    assert b"Webshop" not in resp.data


def test_internal_project_readonly_visible(client, app):
    """ACC-05: internal projects are read-only visible to any TM-access
    user — visible, but the matrix still blocks writes."""
    with app.app_context():
        p = _create_project()
        p.visibility = TMVisibility.INTERNAL
        db.session.commit()
        pid = p.id
        tm = User.query.filter_by(username="test_manager").first()
        assert can_view_project(tm, p) is True
        assert can(tm, p, "spec.edit") is False  # non-member: read-only
    login(client, "test_manager")
    assert client.get(f"/tm/projects/{pid}").status_code == 200
    assert client.get(f"/tm/projects/{pid}/edit").status_code == 403


def test_member_role_override(client, app):
    """ACC-01: a project-specific role overrides the default role in
    that project only."""
    with app.app_context():
        p = _create_project()
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=p.id, user_id=tester.id,
            project_role="test_designer", added_by="admin"))
        db.session.commit()
        assert can(tester, p, "spec.edit") is True   # designer may
        assert can(tester, p, "plans.edit") is False  # but not manage plans


def test_status_lifecycle_and_readonly(client, app):
    """PRJ-03: closing makes the project read-only; archiving hides it
    from default lists; restoring brings it back."""
    with app.app_context():
        p = _create_project()
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/status", data={"status": "closed", "reason": "project lifecycle test reason"},
                follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMProject, pid).status == TMProjectStatus.CLOSED
    resp = client.get(f"/tm/projects/{pid}/edit", follow_redirects=True)
    assert b"read-only" in resp.data
    client.post(f"/tm/projects/{pid}/status", data={"status": "archived", "reason": "project lifecycle test reason"},
                follow_redirects=True)
    resp = client.get("/tm/projects")
    assert b"Webshop" not in resp.data
    resp = client.get("/tm/projects?archived=1")
    assert b"Webshop" in resp.data
    client.post(f"/tm/projects/{pid}/status", data={"status": "active", "reason": "project lifecycle test reason"},
                follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMProject, pid).status == TMProjectStatus.ACTIVE


def test_delete_requires_archive_and_code(client, app):
    """PRJ-09: deletion needs archived status + typing the code; audited."""
    with app.app_context():
        p = _create_project()
        db.session.commit()
        pid = p.id
    login(client, "admin")
    resp = client.post(f"/tm/projects/{pid}/delete",
                       data={"confirm_code": "SHOP"}, follow_redirects=True)
    assert b"archived" in resp.data
    client.post(f"/tm/projects/{pid}/status", data={"status": "archived", "reason": "project lifecycle test reason"})
    resp = client.post(f"/tm/projects/{pid}/delete",
                       data={"confirm_code": "WRONG"}, follow_redirects=True)
    assert b"Type the project code" in resp.data
    resp = client.post(f"/tm/projects/{pid}/delete",
                       data={"confirm_code": "SHOP", "reason": "permanent deletion test reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMProject, pid) is None
        assert AuditEvent.query.filter_by(
            event="tm.project.deleted").count() == 1


def test_membership_management(client, app):
    """ACC-04: a Test Manager member manages membership without being a
    system administrator; only TM-access users can be added."""
    with app.app_context():
        p = _create_project()
        tm = User.query.filter_by(username="test_manager").first()
        db.session.add(TMProjectMember(
            project_id=p.id, user_id=tm.id,
            project_role="test_manager", added_by="admin"))
        db.session.commit()
        pid = p.id
    login(client, "test_manager")
    # tester has no TM access yet — refused with guidance
    resp = client.post(f"/tm/projects/{pid}/members",
                       data={"action": "add", "username": "tester",
                             "reason": "test coverage membership"},
                       follow_redirects=True)
    assert b"no Arktos Drumlin access" in resp.data
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        db.session.commit()
    resp = client.post(f"/tm/projects/{pid}/members",
                       data={"action": "add", "username": "tester",
                             "project_role": "tester",
                             "reason": "test coverage membership"},
                       follow_redirects=True)
    assert b"added to the project" in resp.data
    with app.app_context():
        row = TMProjectMember.query.filter_by(
            project_id=pid,
            user_id=User.query.filter_by(username="tester").first().id
        ).first()
        assert row is not None
        mid = row.id
    resp = client.post(f"/tm/projects/{pid}/members",
                       data={"action": "remove", "member_id": mid,
                             "reason": "test coverage removal"},
                       follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMProjectMember, mid) is None


def test_identifier_sequences_never_reused(app):
    """ID-01: identifiers are monotonically increasing per project."""
    with app.app_context():
        p = _create_project()
        first = p.next_identifier("TC")
        second = p.next_identifier("TC")
        third = p.next_identifier("PLAN")
        assert first == "SHOP-TC-0001"
        assert second == "SHOP-TC-0002"
        assert third == "SHOP-PLAN-0001"
        db.session.rollback()


def test_readonly_project_blocks_mutations(client, app):
    with app.app_context():
        p = _create_project()
        p.status = TMProjectStatus.CLOSED
        db.session.commit()
        pid = p.id
    login(client, "admin")
    resp = client.post(f"/tm/projects/{pid}/members",
                       data={"action": "add", "username": "tester",
                             "reason": "test coverage membership"},
                       follow_redirects=True)
    assert b"frozen" in resp.data
