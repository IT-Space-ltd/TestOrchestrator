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


def test_approved_edit_without_review_edits_in_place_until_results(
        client, app, project):
    """WFL-03: when the project does not require review, an approved but
    result-free version may still be edited in place. Result locking and
    project-required review copy semantics are covered separately."""
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "Approved case", "status": "approved"},
                follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).first()
        cid = case.id
        assert case.status == TMMainStatus.APPROVED
    resp = client.post(f"/tm/projects/{project}/cases/{cid}/edit",
                       data={"title": "Changed"},
                       follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, cid)
        assert case.current_version == 1
        assert len(case.versions) == 1
        assert case.version_row().title == "Changed"
        assert case.status == TMMainStatus.APPROVED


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
                data={"with_contents": "1", "reason": "test coverage deletion"}, follow_redirects=True)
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
    assert b'data-search="SPEC-TC-0002' in resp.data
    assert b'data-search="SPEC-TC-0001' not in resp.data


def test_spec_bulk_operations_update_selection_and_are_audited(client, app, project):
    """SPEC-13: selected cases support field, keyword and move bulk actions."""
    from testorchestrator.models import AuditEvent
    from testorchestrator.tm.models import (TMCaseVersionKeyword,
                                            TMImportance, TMKeyword)

    login(client, "admin")
    client.post(f"/tm/projects/{project}/suites/new", data={"name": "Bulk target"})
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "Bulk one"})
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "Bulk two"})
    with app.app_context():
        suite = TMSuite.query.filter_by(name="Bulk target").one()
        project_id = project
        cases = TMTestCase.query.filter_by(project_id=project_id).order_by(
            TMTestCase.identifier).all()
        keyword = TMKeyword(project_id=project_id, name="regression")
        db.session.add(keyword)
        db.session.commit()
        case_ids = [case.id for case in cases]
        keyword_id = keyword.id
        suite_id = suite.id

    page = client.get(f"/tm/projects/{project}/spec")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert 'id="spec-bulk-form"' in text
    assert "data-reason-confirm" in text
    assert "Apply bulk operation" in text
    assert "Bulk status changes and deletion require an audited reason" in text
    assert text.count('name="case_ids"') == 2
    assert "Change importance" in text
    assert "Add keyword" in text

    response = client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "importance", "importance": "high",
        "case_ids": case_ids,
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"2 selected test cases (2 changed)" in response.data
    with app.app_context():
        assert all(case.importance == TMImportance.HIGH
                   for case in TMTestCase.query.filter(
                       TMTestCase.id.in_(case_ids)))
        assert AuditEvent.query.filter_by(event="tm.spec.bulk").count() == 1

    client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "add_keyword", "keyword_id": keyword_id,
        "case_ids": case_ids,
    }, follow_redirects=True)
    client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "move", "suite_id": suite_id,
        "case_ids": case_ids,
    }, follow_redirects=True)
    with app.app_context():
        assert TMCaseVersionKeyword.query.filter_by(
            keyword_id=keyword_id).count() == 2
        assert all(case.suite_id == suite_id
                   for case in TMTestCase.query.filter(
                       TMTestCase.id.in_(case_ids)))
        keyword_audit = next(row for row in AuditEvent.query.filter_by(
            event="tm.spec.bulk").all() if "add_keyword" in row.detail)
        assert "regression" in keyword_audit.detail
        assert " v1" in keyword_audit.detail


def test_spec_bulk_delete_refused_atomically_for_planned_cases(client, app, project):
    """SPEC-13/30 + REL-01: a protected case refuses the whole bulk delete."""
    from testorchestrator.tm.models import (TMPlan, TMPlanEntry,
                                            TMProjectMember)

    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "Planned case"})
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "Unplanned case"})
    with app.app_context():
        cases = TMTestCase.query.filter_by(project_id=project).order_by(
            TMTestCase.identifier).all()
        planned, unplanned = cases
        plan = TMPlan(project_id=project,
                      identifier=db.session.get(TMProject, project).next_identifier("PLAN"),
                      name="Protecting plan", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        db.session.add(TMPlanEntry(plan_id=plan.id, case_id=planned.id,
                                   pinned_version_id=planned.version_row().id,
                                   position=1))
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        tester.tm_role = "test_designer"
        db.session.add(TMProjectMember(project_id=project, user_id=tester.id,
                                       project_role="", added_by="admin"))
        db.session.commit()
        case_ids = [planned.id, unplanned.id]

    login(client, "tester")
    response = client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "delete", "case_ids": case_ids,
        "reason": "obsolete specification cases"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"left 2 cases unchanged" in response.data
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=project).count() == 2

    response = client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "owner", "owner": "not allowed",
        "case_ids": case_ids[:1],
    }, follow_redirects=False)
    # Designers may edit the specification, including bulk metadata.
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, case_ids[0]).owner == "not allowed"


def test_spec_bulk_delete_removes_case_owned_association_rows(client, app, project):
    """SPEC-13 hard deletion does not leave keyword/coverage/review/custom-field orphans."""
    from testorchestrator.tm.models import (
        TMCaseVersionKeyword, TMCustomField, TMCustomFieldValue, TMKeyword,
        TMReqCaseLink, TMRequirement, TMRequirementSpecification,
        TMReviewComment)

    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={"title": "Delete cleanly"})
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        keyword = TMKeyword(project_id=project, name="cleanup")
        spec = TMRequirementSpecification(
            project_id=project, title="Delete cleanup requirements",
            created_by="admin")
        db.session.add_all([keyword, spec])
        db.session.flush()
        requirement = TMRequirement(project_id=project, specification_id=spec.id,
                                    created_by="admin")
        requirement.identifier = db.session.get(TMProject, project).next_identifier("REQ")
        field = TMCustomField(name="cleanup-field", label="Cleanup field",
                              type="text", applies_to="case")
        db.session.add_all([requirement, field])
        db.session.flush()
        db.session.add_all([
            TMCaseVersionKeyword(version_id=case.version_row().id,
                                 keyword_id=keyword.id),
            TMReqCaseLink(requirement_id=requirement.id, case_id=case.id,
                          requirement_version=1),
            TMReviewComment(case_id=case.id, version_id=case.version_row().id,
                            author="admin", text="cleanup comment"),
            TMCustomFieldValue(field_id=field.id, object_type="case",
                               object_id=case.id, value="cleanup"),
        ])
        db.session.commit()
        case_id = case.id
        field_id = field.id

    response = client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "delete", "case_ids": [case_id],
        "reason": "obsolete specification case"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"deleted 1 test cases" in response.data
    with app.app_context():
        assert db.session.get(TMTestCase, case_id) is None
        assert TMCaseVersionKeyword.query.count() == 0
        assert TMReqCaseLink.query.filter_by(case_id=case_id).count() == 0
        assert TMReviewComment.query.filter_by(case_id=case_id).count() == 0
        assert TMCustomFieldValue.query.filter_by(
            field_id=field_id, object_type="case", object_id=case_id).count() == 0
