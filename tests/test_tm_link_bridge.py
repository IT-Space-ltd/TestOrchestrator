"""Link Bridge phase 1 tests (main spec §8 / LNK-10, LNK-14, LNK-60..64)."""

import pytest

from testorchestrator import modules
from testorchestrator.execution import (DiscoveredItem, Execution,
                                        ExecutionState, GitBinding, Outcome,
                                        Plan, Project, Release, Suite)
from testorchestrator.execution import utcnow as execution_utcnow
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.link_models import (LINK_ACTIVE, LINK_BROKEN,
                                             LINK_DETACHED, TMObjectLink,
                                             TMLinkEvent, TMProjectLink)
from testorchestrator.tm.models import (TMBuild, TMMainStatus, TMPlan,
                                        TMProject, TMProjectMember, TMSuite,
                                        TMTestCase, TMTestCaseVersion)
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        if not modules.is_enabled(modules.MODULE_TO):
            modules.set_enabled(modules.MODULE_TO, True, "teardown")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _make_world():
    tm = TMProject(code="LINK", name="Linked management", owner="admin",
                   created_by="admin")
    to = Project(name="Automation project", description="")
    db.session.add_all([tm, to])
    db.session.flush()
    binding = GitBinding(project_id=to.id, name="repo", url="/tmp/repo",
                         ref="main")
    db.session.add(binding)
    db.session.flush()
    item = DiscoveredItem(project_id=to.id, binding_id=binding.id,
                          sha="abc123", kind="case",
                          path="tests/test_login.py", name="test_login")
    db.session.add(item)
    case = TMTestCase(project_id=tm.id, identifier="LINK-TC-0001",
                      suite_id=None, status=TMMainStatus.DRAFT,
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    db.session.add(TMTestCaseVersion(case_id=case.id, version=1,
                                     title="Login", author="admin"))
    db.session.commit()
    return tm.id, to.id, item.id, case.id


def _link_projects(client, tm_id, to_id):
    return client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "create", "to_project_id": to_id,
    }, follow_redirects=True)


def _link_case(client, tm_id, item_id, case_id):
    return client.post(f"/tm/projects/{tm_id}/links/objects", data={
        "kind": "case", "tm_ref": f"case:{case_id}",
        "to_ref": f"discovered_item:{item_id}",
    }, follow_redirects=True)


def test_project_link_is_one_to_one_and_audited(client, app):
    with app.app_context():
        tm_id, to_id, _item_id, _case_id = _make_world()
    login(client, "admin")
    resp = _link_projects(client, tm_id, to_id)
    assert resp.status_code == 200
    assert b"Project link created" in resp.data
    with app.app_context():
        link = TMProjectLink.query.filter_by(tm_project_id=tm_id).one()
        assert link.state == LINK_ACTIVE
        assert link.to_project_id == to_id
        assert link.active_tm_key == tm_id
        assert link.active_to_key == to_id
        assert link.settings()["result_precedence"] == "automated"
        assert TMLinkEvent.query.filter_by(
            project_link_id=link.id, event="project.created").count() == 1
        assert AuditEvent.query.filter_by(
            event="tm.link.project.created").count() >= 1

    resp = client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "settings", "link_releases": "1", "link_plans": "1",
        "link_executions": "1", "result_precedence": "manual",
        "user_mapping": "triggering_user", "verdict_rule": "thresholds",
        "error_status": "failed", "reason": "test configuration change",
    }, follow_redirects=True)
    assert b"Link settings saved" in resp.data
    with app.app_context():
        link = TMProjectLink.query.filter_by(tm_project_id=tm_id).one()
        assert link.settings()["link_cases"] is False
        assert link.settings()["result_precedence"] == "manual"
        assert link.settings()["user_mapping"] == "triggering_user"
        assert TMLinkEvent.query.filter_by(
            project_link_id=link.id,
            event="project.settings_changed").count() == 1

        other_tm = TMProject(code="OTHER", name="Other", owner="admin",
                             created_by="admin")
        db.session.add(other_tm)
        db.session.commit()
        other_id = other_tm.id
    resp = _link_projects(client, other_id, to_id)
    assert b"already linked" in resp.data
    with app.app_context():
        assert TMProjectLink.query.filter_by(
            tm_project_id=other_id, state=LINK_ACTIVE).count() == 0


def test_object_link_requires_linked_project_pair(client, app):
    with app.app_context():
        tm_id, to_id, item_id, case_id = _make_world()
    login(client, "admin")
    # No project bridge yet: LNK-14 rejects object-level links outright.
    resp = client.post(f"/tm/projects/{tm_id}/links/objects", data={
        "kind": "case", "tm_ref": f"case:{case_id}",
        "to_ref": f"discovered_item:{item_id}",
    })
    assert resp.status_code == 404
    _link_projects(client, tm_id, to_id)
    resp = client.get(f"/tm/projects/{tm_id}/links")
    assert b"Arktos Drumlin cases without automation link (1)" in resp.data
    assert b"Arktos Firn tests without Arktos Drumlin case (1)" in resp.data
    resp = _link_case(client, tm_id, item_id, case_id)
    assert b"Object link created" in resp.data
    assert b"Arktos Drumlin cases without automation link (0)" in resp.data
    assert b"Arktos Firn tests without Arktos Drumlin case (0)" in resp.data
    with app.app_context():
        obj = TMObjectLink.query.one()
        assert obj.kind == "case"
        assert obj.state == LINK_ACTIVE
        assert obj.project_link.tm_project_id == tm_id

        # An automated test in a different TO project can never be linked
        # into this pair, even though both object IDs exist (LNK-14).
        other_to = Project(name="Other automation", description="")
        db.session.add(other_to)
        db.session.flush()
        binding = GitBinding(project_id=other_to.id, name="otherrepo",
                             url="/tmp/other", ref="main")
        db.session.add(binding)
        db.session.flush()
        foreign = DiscoveredItem(project_id=other_to.id, binding_id=binding.id,
                                 sha="def456", kind="case", path="tests/x.py",
                                 name="test_x")
        db.session.add(foreign)
        db.session.commit()
        foreign_id = foreign.id
    resp = _link_case(client, tm_id, foreign_id, case_id)
    assert b"Object links are only allowed inside the linked project pair." in resp.data
    with app.app_context():
        assert TMObjectLink.query.filter_by(to_object_id=foreign_id).count() == 0


def test_release_plan_and_suite_object_links(client, app):
    """The phase-1 object bridge covers the structural mappings, not only
    automation-case links. Result-projection links remain phase 2."""
    with app.app_context():
        tm_id, to_id, _item_id, _case_id = _make_world()
        tm_plan = TMPlan(project_id=tm_id, identifier="LINK-PLAN-0001",
                         name="Manual regression", created_by="admin")
        db.session.add(tm_plan)
        db.session.flush()
        tm_build = TMBuild(plan_id=tm_plan.id, name="Build 1",
                           created_by="admin")
        tm_suite = TMSuite(project_id=tm_id, name="Checkout")
        to_plan = Plan(project_id=to_id, name="Automated regression")
        to_release = Release(project_id=to_id, name="Release 1")
        to_suite = Suite(project_id=to_id, name="Checkout suite")
        db.session.add_all([tm_build, tm_suite, to_plan, to_release, to_suite])
        db.session.commit()
        ids = (tm_plan.id, tm_build.id, tm_suite.id,
               to_plan.id, to_release.id, to_suite.id)
    login(client, "admin")
    _link_projects(client, tm_id, to_id)
    tm_plan_id, tm_build_id, tm_suite_id, to_plan_id, to_release_id, to_suite_id = ids
    posts = [
        ("release", f"build:{tm_build_id}", f"release:{to_release_id}"),
        ("plan", f"plan:{tm_plan_id}", f"plan:{to_plan_id}"),
        ("suite", f"suite:{tm_suite_id}", f"suite:{to_suite_id}"),
    ]
    for kind, tm_ref, to_ref in posts:
        resp = client.post(f"/tm/projects/{tm_id}/links/objects", data={
            "kind": kind, "tm_ref": tm_ref, "to_ref": to_ref,
        }, follow_redirects=True)
        assert b"Object link created" in resp.data
    with app.app_context():
        assert TMObjectLink.query.count() == 3
        assert {row.kind for row in TMObjectLink.query.all()} == {
            "release", "plan", "suite"}
        second_tm_suite = TMSuite(project_id=tm_id, name="Second structure")
        second_to_suite = Suite(project_id=to_id, name="Second suite")
        db.session.add_all([second_tm_suite, second_to_suite])
        db.session.commit()
        second_tm_suite_id = second_tm_suite.id
    # Structure links are the exception to the many-capable mappings:
    # §8.3 defines them as one-to-one, so reusing either side is rejected.
    resp = client.post(f"/tm/projects/{tm_id}/links/objects", data={
        "kind": "suite", "tm_ref": f"suite:{second_tm_suite_id}",
        "to_ref": f"suite:{to_suite_id}",
    }, follow_redirects=True)
    assert b"one-to-one" in resp.data
    with app.app_context():
        assert TMObjectLink.query.filter_by(kind="suite").count() == 1


def test_health_check_marks_missing_automation_broken_and_health_view_repair_actions(client, app):
    with app.app_context():
        tm_id, to_id, item_id, case_id = _make_world()
    login(client, "admin")
    _link_projects(client, tm_id, to_id)
    _link_case(client, tm_id, item_id, case_id)
    with app.app_context():
        item = db.session.get(DiscoveredItem, item_id)
        db.session.delete(item)
        db.session.commit()
    resp = client.post(f"/tm/projects/{tm_id}/links/check", data={},
                       follow_redirects=True)
    assert b"0 active, 1 broken" in resp.data
    with app.app_context():
        obj = TMObjectLink.query.one()
        assert obj.state == LINK_BROKEN
        assert "automation missing" in obj.reason
        assert TMLinkEvent.query.filter_by(
            object_link_id=obj.id, event="object.broken").count() == 1
        object_id = obj.id
    resp = client.get(f"/tm/projects/{tm_id}/links/health")
    assert b"automation missing" in resp.data
    resp = client.post(f"/tm/projects/{tm_id}/links/health", data={
        "object_link_ids": [object_id], "bulk_action": "ignore",
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert db.session.get(TMObjectLink, object_id).ignored is True


def test_stale_discovered_automation_breaks_as_automation_missing(client, app):
    """LNK-24: preserved non-selectable inventory is stale, not healthy."""
    with app.app_context():
        tm_id, to_id, item_id, case_id = _make_world()
    login(client, "admin")
    _link_projects(client, tm_id, to_id)
    _link_case(client, tm_id, item_id, case_id)
    with app.app_context():
        item = db.session.get(DiscoveredItem, item_id)
        item.selectable = False
        item.warnings = "removed-from-source@abc123"
        db.session.commit()
    client.post(f"/tm/projects/{tm_id}/links/check", data={},
                follow_redirects=True)
    with app.app_context():
        obj = TMObjectLink.query.one()
        assert obj.state == LINK_BROKEN
        assert obj.reason == "automation missing"


def test_project_unlink_detaches_objects_and_relink_can_restore(client, app):
    with app.app_context():
        tm_id, to_id, item_id, case_id = _make_world()
    login(client, "admin")
    _link_projects(client, tm_id, to_id)
    _link_case(client, tm_id, item_id, case_id)
    # The confirmation is deliberately exact: it is the count of object
    # links that will become detached history (LNK-12).
    resp = client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "unlink", "confirm_count": "0",
    }, follow_redirects=True)
    assert b"Type 1" in resp.data
    resp = client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "unlink", "confirm_count": "1",
    }, follow_redirects=True)
    assert b"1 object links are detached" in resp.data
    with app.app_context():
        old_link = TMProjectLink.query.filter_by(tm_project_id=tm_id).one()
        assert old_link.state == LINK_DETACHED
        assert old_link.active_tm_key is None
        assert old_link.active_to_key is None
        obj = TMObjectLink.query.one()
        assert obj.state == LINK_DETACHED
        assert obj.reason == "project unlinked"
    resp = client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "create", "to_project_id": to_id, "restore_detached": "1",
    }, follow_redirects=True)
    assert b"Project link restored; 1 object links resumed" in resp.data
    with app.app_context():
        assert TMProjectLink.query.count() == 1  # same pair resumed as history-aware row
        assert db.session.get(TMProjectLink, old_link.id).active_tm_key == tm_id
        assert db.session.get(TMObjectLink, obj.id).state == LINK_ACTIVE


def test_case_panel_shows_live_automation_result_and_run_time(client, app):
    """LNK-20 panel data is a live read-through projection, not copied rows."""
    with app.app_context():
        tm_id, to_id, item_id, case_id = _make_world()
        db.session.add(Execution(
            project_id=to_id, source_item_id=item_id,
            state=ExecutionState.COMPLETED, outcome=Outcome.PASSED,
            finished_at=execution_utcnow()))
        db.session.commit()
    login(client, "admin")
    _link_projects(client, tm_id, to_id)
    _link_case(client, tm_id, item_id, case_id)
    resp = client.get(f"/tm/projects/{tm_id}/cases/{case_id}")
    assert resp.status_code == 200
    assert b"Automation" in resp.data
    assert b"tests/test_login.py" in resp.data
    assert b"last result passed" in resp.data
    assert b"last run" in resp.data


def test_link_management_requires_tm_permission(client, app):
    with app.app_context():
        tm_id, to_id, _item_id, _case_id = _make_world()
        po = User.query.filter_by(username="po").first()
        po.tm_access = True
        po.tm_role = "viewer"
        db.session.add(TMProjectMember(project_id=tm_id, user_id=po.id,
                                       project_role="viewer", added_by="admin"))
        db.session.commit()
    login(client, "po")
    resp = client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "create", "to_project_id": to_id,
    })
    assert resp.status_code == 403


def test_link_area_disappears_when_orchestrator_module_is_off(client, app):
    with app.app_context():
        tm_id, to_id, _item_id, _case_id = _make_world()
        modules.set_enabled(modules.MODULE_TO, False, "test")
        modules.invalidate_cache()
    login(client, "admin")
    assert client.get(f"/tm/projects/{tm_id}/links").status_code == 404
    resp = client.post(f"/tm/projects/{tm_id}/links/project", data={
        "action": "create", "to_project_id": to_id,
    })
    assert resp.status_code == 404
    with app.app_context():
        modules.set_enabled(modules.MODULE_TO, True, "test")
        modules.invalidate_cache()


def test_to_project_panel_can_link_existing_management_project(client, app):
    with app.app_context():
        tm_id, to_id, _item_id, _case_id = _make_world()
    login(client, "admin")
    resp = client.post(f"/projects/{to_id}/tm-link", data={
        "action": "link_existing", "tm_project_id": tm_id,
        "restore_detached": "1",
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert b"Arktos Drumlin project linked" in resp.data
    with app.app_context():
        link = TMProjectLink.query.filter_by(tm_project_id=tm_id).one()
        assert link.to_project_id == to_id
        assert link.state == LINK_ACTIVE


def test_to_project_panel_and_create_linked_management_project(client, app):
    with app.app_context():
        to = Project(name="Bridge source", description="")
        db.session.add(to)
        db.session.commit()
        to_id = to.id
    login(client, "admin")
    resp = client.get(f"/projects/{to_id}")
    assert resp.status_code == 200
    assert b"Arktos Drumlin link" in resp.data
    assert b"Not linked" in resp.data
    resp = client.post(f"/projects/{to_id}/tm-link", data={
        "action": "create_new",
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        tm = TMProject.query.filter_by(name="Bridge source").one()
        assert tm.opt_automation is True
        link = TMProjectLink.query.filter_by(tm_project_id=tm.id).one()
        assert link.state == LINK_ACTIVE
        assert link.to_project_id == to_id
    resp = client.get(f"/projects/{to_id}")
    assert b"Linked" in resp.data
    assert b"Bridge source" in resp.data
