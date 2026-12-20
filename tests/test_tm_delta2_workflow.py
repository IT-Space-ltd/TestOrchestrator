"""Delta 2 review workflow (WFL-01..06) focused tests."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import (TMMainStatus, TMPlan, TMPlanEntry,
                                        TMProject, TMProjectMember,
                                        TMReviewComment, TMTestCase,
                                        TMTestCaseVersion, tm_set_setting,
                                        utcnow)
from testorchestrator.tm.workflow import (WorkflowError,
                                          validate_case_transition)
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        tm_set_setting("review.require_approved", "0")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        db.session.commit()
        modules.invalidate_cache()


def _case_row(project, title="Workflow case", status=TMMainStatus.DRAFT,
              author="admin"):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      status=status, created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title, summary="summary",
        preconditions="pre", postconditions="post", author=author,
        change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


@pytest.fixture
def scenario(app):
    with app.app_context():
        project = TMProject(code="WFL", name="Workflow", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        case, version = _case_row(project)
        _add_project_members(project.id)
        db.session.commit()
        return {"project": project.id, "case": case.id,
                "version": version.id}


def _add_project_members(project_id):
    designer = User.query.filter_by(username="po").one()
    tester = User.query.filter_by(username="tester").one()
    designer.tm_access = True
    designer.tm_role = "test_designer"
    tester.tm_access = True
    for username, role in (("test_manager", "test_manager"),
                           ("po", "test_designer"),
                           ("tester", "tester")):
        user = User.query.filter_by(username=username).one()
        db.session.add(TMProjectMember(
            project_id=project_id, user_id=user.id, project_role=role,
            added_by="admin"))


def _set_status(app, ids, status):
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        case.status = status
        db.session.commit()


def _transition(client, ids, action, comment=""):
    return client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/transition",
        data={"action": action, "comment": comment,
              "reason": "workflow test justification"})


@pytest.mark.parametrize(("start", "action", "end"), [
    (TMMainStatus.DRAFT, "submit", TMMainStatus.READY_FOR_REVIEW),
    (TMMainStatus.READY_FOR_REVIEW, "start_review", TMMainStatus.IN_REVIEW),
    (TMMainStatus.IN_REVIEW, "approve", TMMainStatus.APPROVED),
    (TMMainStatus.IN_REVIEW, "rework", TMMainStatus.REWORK),
    (TMMainStatus.REWORK, "submit", TMMainStatus.READY_FOR_REVIEW),
    (TMMainStatus.APPROVED, "obsolete", TMMainStatus.OBSOLETE),
    (TMMainStatus.DRAFT, "obsolete", TMMainStatus.OBSOLETE),
    (TMMainStatus.READY_FOR_REVIEW, "obsolete", TMMainStatus.OBSOLETE),
    (TMMainStatus.IN_REVIEW, "obsolete", TMMainStatus.OBSOLETE),
    (TMMainStatus.REWORK, "obsolete", TMMainStatus.OBSOLETE),
    (TMMainStatus.FUTURE, "obsolete", TMMainStatus.OBSOLETE),
    (TMMainStatus.FUTURE, "restore_future", TMMainStatus.DRAFT),
])
def test_wfl01_transition_table_rows(client, app, scenario,
                                     start, action, end):
    login(client, "admin")
    _set_status(app, scenario, start)
    response = _transition(client, scenario, action)
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == end


@pytest.mark.parametrize(("role_username", "status", "action", "allowed"), [
    ("po", TMMainStatus.DRAFT, "submit", True),
    ("test_manager", TMMainStatus.DRAFT, "submit", True),
    ("tester", TMMainStatus.DRAFT, "submit", False),
    ("po", TMMainStatus.READY_FOR_REVIEW, "start_review", False),
    ("test_manager", TMMainStatus.READY_FOR_REVIEW, "start_review", True),
    ("po", TMMainStatus.IN_REVIEW, "approve", False),
    ("test_manager", TMMainStatus.IN_REVIEW, "approve", True),
    ("po", TMMainStatus.IN_REVIEW, "rework", False),
    ("test_manager", TMMainStatus.IN_REVIEW, "rework", True),
    ("po", TMMainStatus.REWORK, "submit", True),
    ("po", TMMainStatus.APPROVED, "obsolete", False),
    ("test_manager", TMMainStatus.APPROVED, "obsolete", True),
    ("po", TMMainStatus.FUTURE, "restore_future", True),
    ("test_manager", TMMainStatus.FUTURE, "restore_future", True),
    ("po", TMMainStatus.OBSOLETE, "revive", False),
    ("test_manager", TMMainStatus.OBSOLETE, "revive", True),
])
def test_wfl01_exact_actor_table(app, scenario,
                                 role_username, status, action, allowed):
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        case = db.session.get(TMTestCase, scenario["case"])
        user = User.query.filter_by(username=role_username).one()
        case.status = status
        db.session.commit()
        if allowed:
            validate_case_transition(user, project, case, action)
        else:
            with pytest.raises(WorkflowError):
                validate_case_transition(user, project, case, action)


@pytest.mark.parametrize(("start", "action"), [
    (TMMainStatus.DRAFT, "approve"),
    (TMMainStatus.READY_FOR_REVIEW, "approve"),
    (TMMainStatus.READY_FOR_REVIEW, "rework"),
    (TMMainStatus.FUTURE, "submit"),
    (TMMainStatus.OBSOLETE, "restore_future"),
])
def test_wfl01_rejects_edges_outside_table(client, app, scenario,
                                           start, action):
    login(client, "admin")
    _set_status(app, scenario, start)
    response = _transition(client, scenario, action)
    assert response.status_code == 403
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == start


def test_wfl01_has_no_extra_transition_back_into_future(
        client, app, scenario):
    login(client, "admin")
    response = _transition(client, scenario, "defer")
    assert response.status_code == 400
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.DRAFT


def test_obsolete_revive_creates_new_draft_version_with_version_comment(
        client, app, scenario):
    login(client, "admin")
    _set_status(app, scenario, TMMainStatus.OBSOLETE)
    response = _transition(client, scenario, "revive",
                           comment="revived for regression")
    assert response.status_code == 302
    with app.app_context():
        case = db.session.get(TMTestCase, scenario["case"])
        old = case.version_row(1)
        new = case.version_row(2)
        assert case.status == TMMainStatus.DRAFT
        assert case.current_version == 2
        assert case.version_seq == 2
        assert new is not None
        assert old is not None
        assert new.title == old.title == "Workflow case"
        assert new.change_note == "revived for regression"
        comment = TMReviewComment.query.filter_by(
            text="revived for regression").one()
        assert comment.version_id == new.id
        assert comment.version_id != old.id
        audit = AuditEvent.query.filter_by(
            event="tm.case.transition").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert "obsolete -> draft" in audit.detail
        assert "new version v2" in audit.detail
        assert "revived for regression" in audit.detail


def test_wfl02_author_approval_option_blocks_only_the_version_author(
        client, app, scenario):
    login(client, "admin")
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_author_approval_disallowed = True
        db.session.commit()
    _set_status(app, scenario, TMMainStatus.IN_REVIEW)
    response = _transition(client, scenario, "approve")
    assert response.status_code == 403
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.IN_REVIEW

    login(client, "test_manager")
    response = _transition(client, scenario, "approve")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.APPROVED


def test_wfl02_author_may_approve_when_option_off(client, app, scenario):
    login(client, "admin")
    _set_status(app, scenario, TMMainStatus.IN_REVIEW)
    response = _transition(client, scenario, "approve")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).status == \
            TMMainStatus.APPROVED


def _edit_case(client, ids, title, note=""):
    return client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/edit",
        data={"title": title, "execution_type": "manual",
              "importance": "medium", "change_note": note},
        follow_redirects=True)


def test_wfl03_without_project_review_approved_content_edits_in_place(
        client, app, scenario):
    login(client, "admin")
    _set_status(app, scenario, TMMainStatus.APPROVED)
    response = _edit_case(client, scenario, "Edited in place")
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, scenario["case"])
        assert case.current_version == 1
        assert len(case.versions) == 1
        assert case.version_row().title == "Edited in place"
        assert case.status == TMMainStatus.APPROVED


def test_wfl03_project_review_required_copies_approved_edit_to_draft(
        client, app, scenario):
    login(client, "admin")
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_review_required = True
        db.session.commit()
    _set_status(app, scenario, TMMainStatus.APPROVED)

    response = _edit_case(client, scenario, "Missing note")
    assert b"change note is required" in response.data
    with app.app_context():
        assert db.session.get(TMTestCase, scenario["case"]).current_version == 1

    response = _edit_case(client, scenario, "Copied approved edit",
                          note="reviewed clarification")
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, scenario["case"])
        assert case.current_version == 2
        assert len(case.versions) == 2
        assert case.version_row(1).title == "Workflow case"
        assert case.version_row(2).title == "Copied approved edit"
        assert case.version_row(2).change_note == "reviewed clarification"
        assert case.status == TMMainStatus.DRAFT


def _add_case_to_plan(client, ids, plan_id, case_id):
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{plan_id}/entries/add",
        data={"case_ids": [case_id]}, follow_redirects=True)


def test_wfl04_project_review_required_controls_plan_addition(
        client, app, scenario):
    login(client, "admin")
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_review_required = True
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Reviewed plan", created_by="admin")
        future_case, _future_version = _case_row(
            project, title="Future case", status=TMMainStatus.FUTURE)
        db.session.add(plan)
        db.session.commit()
        plan_id = plan.id
        future_id = future_case.id

    _add_case_to_plan(client, scenario, plan_id, scenario["case"])
    with app.app_context():
        assert TMPlanEntry.query.filter_by(plan_id=plan_id).count() == 0

    _set_status(app, scenario, TMMainStatus.APPROVED)
    _add_case_to_plan(client, scenario, plan_id, scenario["case"])
    with app.app_context():
        assert TMPlanEntry.query.filter_by(
            plan_id=plan_id, case_id=scenario["case"]).count() == 1

    # With project review off, Draft is allowed but Future remains excluded.
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_review_required = False
        draft_case, _draft_version = _case_row(project, title="Second draft")
        db.session.commit()
        draft_id = draft_case.id
    _add_case_to_plan(client, scenario, plan_id, draft_id)
    _add_case_to_plan(client, scenario, plan_id, future_id)
    with app.app_context():
        assert TMPlanEntry.query.filter_by(
            plan_id=plan_id, case_id=draft_id).count() == 1
        assert TMPlanEntry.query.filter_by(
            plan_id=plan_id, case_id=future_id).count() == 0


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    token = TMAPIToken(
        user_id=user.id, name="workflow-test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1))
    db.session.add(token)
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_review_project_options_are_project_scoped_and_api_visible(
        client, app, scenario):
    login(client, "admin")
    body = client.get(f"/tm/projects/{scenario['project']}/edit") \
        .get_data(as_text=True)
    assert "Review required before planning" in body
    assert "Authors may not approve their own version" in body

    with app.app_context():
        headers = _api_token()
        project = db.session.get(TMProject, scenario["project"])
        assert project.opt_review_required is False
        assert project.opt_author_approval_disallowed is False
    response = client.patch(
        f"/tm/api/v1/projects/{scenario['project']}", headers=headers,
        json={"opt_review_required": True,
              "opt_author_approval_disallowed": True})
    assert response.status_code == 200, response.get_json()
    options = response.get_json()["options"]
    assert options["opt_review_required"] is True
    assert options["opt_author_approval_disallowed"] is True
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        assert project.opt_review_required is True
        assert project.opt_author_approval_disallowed is True


def test_wfl06_api_transition_comment_audit_and_status_patch_guard(
        client, app, scenario):
    with app.app_context():
        headers = _api_token()
    response = client.post(
        f"/tm/api/v1/cases/{scenario['case']}/transition", headers=headers,
        json={"action": "submit", "comment": "ready for review"})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["transition"]["from"] == "draft"
    assert body["transition"]["to"] == "ready_for_review"
    assert body["transition"]["comment"] == "ready for review"

    response = client.patch(
        f"/tm/api/v1/cases/{scenario['case']}", headers=headers,
        json={"status": "approved"})
    assert response.status_code == 409
    assert "transition" in response.get_json()["error"]["message"]

    with app.app_context():
        case = db.session.get(TMTestCase, scenario["case"])
        comment = TMReviewComment.query.filter_by(
            text="ready for review").one()
        assert comment.version_id == case.version_row().id
        audit = AuditEvent.query.filter_by(
            event="tm.case.transition").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert "ready for review" in audit.detail


def test_review_project_options_can_be_selected_on_project_create(
        client, app):
    """Browser creation posts hidden zeroes before checked boxes; the last
    value is the deliberate override for the new WFL project options."""
    login(client, "admin")
    response = client.post("/tm/projects/new", data={
        "name": "Created review project", "code": "CRWF",
        "visibility": "private",
        "optform_opt_review_required": ["0", "1"],
        "optform_opt_author_approval_disallowed": ["0", "1"],
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        project = TMProject.query.filter_by(code="CRWF").one()
        assert project.opt_review_required is True
        assert project.opt_author_approval_disallowed is True
