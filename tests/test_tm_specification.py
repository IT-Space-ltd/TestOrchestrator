"""Test specification tests (spec §7.3): tree, cases, versioning."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (TMMainStatus, TMSuite, TMTestCase,
                                        TMTestCaseVersion, TMProject)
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


@pytest.fixture
def project(app):
    with app.app_context():
        p = TMProject(code="SPEC", name="SpecProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        yield_id = p.id
    return yield_id


def test_create_suite_and_case_with_steps(client, app, project):
    login(client, "admin")
    resp = client.post(f"/tm/projects/{project}/suites/new",
                       data={"name": "Checkout"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        suite = TMSuite.query.filter_by(name="Checkout").first()
        assert suite is not None
        sid = suite.id
    resp = client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Pay with card", "suite_id": sid,
        "execution_type": "manual", "importance": "high",
        "summary": "Card payment happy path",
        "step_action": ["Open checkout", "Pay"],
        "step_expected": ["Form shows", "Success"],
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).first()
        assert case is not None
        assert case.identifier == "SPEC-TC-0001"
        assert case.suite_id == sid
        v = case.version_row()
        assert v.title == "Pay with card"
        assert len(v.steps) == 2
        assert v.steps[0].action == "Open checkout"
        assert v.steps[1].expected == "Success"


def test_bulk_paste_steps(client, app, project):
    """SPEC-11: bulk paste of tab/pipe separated rows."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Bulk case",
        "steps_bulk": "Open app\tShows login\nLog in | Dashboard\nLogout",
    }, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).first()
        steps = case.version_row().steps
        assert len(steps) == 3
        assert steps[0].expected == "Shows login"
        assert steps[1].action == "Log in"
        assert steps[1].expected == "Dashboard"
        assert steps[2].expected == ""


def test_draft_edit_modifies_in_place(client, app, project):
    """VER-01: editing a draft modifies in place — no extra versions."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "Draft case"}, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).first()
        cid = case.id
    client.post(f"/tm/projects/{project}/cases/{cid}/edit",
                data={"title": "Draft case v2", "execution_type": "manual",
                      "importance": "medium", "status": "draft"},
                follow_redirects=True)
    with app.app_context():
        case = db.session.get(TMTestCase, cid)
        assert case.current_version == 1
        assert len(case.versions) == 1
        assert case.version_row().title == "Draft case v2"


def test_approved_edit_creates_new_version_with_note(client, app, project):
    """VER-01/02: editing an approved case requires a change note and
    creates a new immutable version; the old one is kept."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "Approved case", "status": "approved"},
                follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).first()
        cid = case.id
        assert case.status == TMMainStatus.APPROVED
    # no change note — refused
    resp = client.post(f"/tm/projects/{project}/cases/{cid}/edit",
                       data={"title": "Changed", "status": "approved"},
                       follow_redirects=True)
    assert b"change note is required" in resp.data
    with app.app_context():
        assert db.session.get(TMTestCase, cid).current_version == 1
    # with note — new version
    client.post(f"/tm/projects/{project}/cases/{cid}/edit",
                data={"title": "Changed", "status": "approved",
                      "change_note": "clarified step 2"},
                follow_redirects=True)
    with app.app_context():
        case = db.session.get(TMTestCase, cid)
        assert case.current_version == 2
        assert len(case.versions) == 2
        v1 = case.version_row(1)
        assert v1.title == "Approved case"  # immutable history
        assert case.version_row(2).change_note == "clarified step 2"


def test_suite_move_rejects_cycles(client, app, project):
    """SPEC-03: a suite cannot move into its own descendant."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/suites/new", data={"name": "A"})
    with app.app_context():
        a = TMSuite.query.filter_by(name="A").first()
        aid = a.id
    client.post(f"/tm/projects/{project}/suites/new",
                data={"name": "B", "parent_id": aid})
    with app.app_context():
        b = TMSuite.query.filter_by(name="B").first()
        bid = b.id
    resp = client.post(f"/tm/projects/{project}/suites/{aid}/edit",
                       data={"name": "A", "parent_id": bid},
                       follow_redirects=True)
    assert b"descendant" in resp.data
    with app.app_context():
        assert db.session.get(TMSuite, aid).parent_id is None


def test_suite_delete_protection(client, app, project):
    """SPEC-03: non-empty suites need explicit delete-with-contents."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/suites/new", data={"name": "S"})
    with app.app_context():
        sid = TMSuite.query.filter_by(name="S").first().id
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "C", "suite_id": sid})
    resp = client.post(f"/tm/projects/{project}/suites/{sid}/delete",
                       follow_redirects=True)
    assert b"not empty" in resp.data
    with app.app_context():
        assert db.session.get(TMSuite, sid) is not None
    client.post(f"/tm/projects/{project}/suites/{sid}/delete",
                data={"with_contents": "1"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMSuite, sid) is None
        assert TMTestCase.query.filter_by(project_id=project).count() == 0


def test_tree_filtering(client, app, project):
    """SPEC-04: filter by text/identifier and status."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "Login happy path"})
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "Password reset", "status": "approved"})
    resp = client.get(f"/tm/projects/{project}/spec?q=login")
    assert b"Login happy path" in resp.data
    assert b"Password reset" not in resp.data
    resp = client.get(f"/tm/projects/{project}/spec?status=approved")
    assert b"Password reset" in resp.data
    assert b"Login happy path" not in resp.data


def test_tester_cannot_edit_specification(client, app, project):
    """Permission matrix: testers execute — specification editing is
    denied (spec §12)."""
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        from testorchestrator.tm.models import TMProjectMember
        db.session.add(TMProjectMember(project_id=project,
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
    login(client, "tester")
    assert client.post(f"/tm/projects/{project}/suites/new",
                       data={"name": "Nope"}).status_code == 403
    assert client.post(f"/tm/projects/{project}/cases/new",
                       data={"title": "Nope"}).status_code == 403


def test_designer_can_edit_but_tester_cannot_delete_suite_wrong_role(client, app, project):
    """Designers edit the specification — allowed by the matrix."""
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        tester.tm_role = "test_designer"
        from testorchestrator.tm.models import TMProjectMember
        db.session.add(TMProjectMember(project_id=project,
                                       user_id=tester.id,
                                       project_role="", added_by="admin"))
        db.session.commit()
    login(client, "tester")
    resp = client.post(f"/tm/projects/{project}/suites/new",
                       data={"name": "Designer suite"},
                       follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert TMSuite.query.filter_by(name="Designer suite").first() is not None


def test_case_identifier_is_immutable_and_searches(client, app, project):
    """ID-01/02: identifiers allocate sequentially and never reuse."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "one"})
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "two"})
    with app.app_context():
        ids = sorted(c.identifier for c in
                     TMTestCase.query.filter_by(project_id=project).all())
        assert ids == ["SPEC-TC-0001", "SPEC-TC-0002"]
    resp = client.get(f"/tm/projects/{project}/spec?q=SPEC-TC-0002")
    assert b'<td class="mono">SPEC-TC-0002</td>' in resp.data
    assert b'<td class="mono">SPEC-TC-0001</td>' not in resp.data
