"""Review workflow tests (spec §7.3.4)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMMainStatus, TMPlan, TMProject,
                                        TMReviewComment, TMTestCase,
                                        tm_set_setting)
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
def scenario(client, app):
    with app.app_context():
        p = TMProject(code="REV", name="RevProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Reviewable case", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        return {"project": pid,
                "case": TMTestCase.query.filter_by(project_id=pid).one().id}


def _trans(client, ids, action):
    return client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/transition",
        data={"action": action, "reason": "review workflow test reason"},
        follow_redirects=True)


def test_happy_path_draft_to_approved(client, app, scenario):
    _trans(client, scenario, "submit")
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.READY_FOR_REVIEW
    _trans(client, scenario, "start_review")
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.IN_REVIEW
    _trans(client, scenario, "approve")
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.APPROVED


def test_illegal_transition_rejected(client, app, scenario):
    # draft cannot be approved directly — the action is not offered
    resp = _trans(client, scenario, "approve")
    assert resp.status_code == 403
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.DRAFT


def test_rework_cycle_and_obsolete(client, app, scenario):
    _trans(client, scenario, "submit")
    _trans(client, scenario, "start_review")
    _trans(client, scenario, "rework")
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.REWORK
    _trans(client, scenario, "submit")
    _trans(client, scenario, "start_review")
    _trans(client, scenario, "approve")
    _trans(client, scenario, "obsolete")
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.OBSOLETE
    _trans(client, scenario, "revive")
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.DRAFT


def test_review_comments_stored(client, app, scenario):
    resp = client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/review-comment",
        data={"text": "Steps unclear in row 2"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        cm = TMReviewComment.query.one()
        assert cm.text == "Steps unclear in row 2"
        assert cm.author == "admin"
        case = db.session.get(TMTestCase, scenario["case"])
        assert cm.version_id == case.version_row().id  # stored with version


def test_require_approved_blocks_plan_addition(client, app, scenario):
    # create plan and try adding the draft case with the setting on
    with app.app_context():
        tm_set_setting("review.require_approved", "1")
        db.session.commit()
    client.post(f"/tm/projects/{scenario['project']}/plans/new",
                data={"name": "P"}, follow_redirects=True)
    with app.app_context():
        pid = TMPlan.query.one().id
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{pid}/entries/add",
        data={"case_ids": [scenario["case"]]}, follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        assert TMPlanEntry.query.count() == 0  # draft blocked (REV-03)
    # approve → addition works
    _trans(client, scenario, "submit")
    _trans(client, scenario, "start_review")
    _trans(client, scenario, "approve")
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{pid}/entries/add",
        data={"case_ids": [scenario["case"]]}, follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        assert TMPlanEntry.query.count() == 1
    with app.app_context():
        tm_set_setting("review.require_approved", "0")
        db.session.commit()


def test_tester_cannot_transition(client, app, scenario):
    with app.app_context():
        from testorchestrator.models import User
        from testorchestrator.tm.models import TMProjectMember
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=scenario["project"],
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
    login(client, "tester")
    resp = _trans(client, scenario, "submit")
    assert resp.status_code == 403
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.DRAFT
