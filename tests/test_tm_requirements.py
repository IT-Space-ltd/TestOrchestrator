"""Requirements tests (spec §7.4)."""

import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMReqCaseLink, TMRequirement,
                                        TMRequirementStatus, TMProject,
                                        TMTestCase)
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
        p = TMProject(code="REQ", name="ReqProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        return p.id


def _mkreq(client, project, title="User can log in"):
    client.post(f"/tm/projects/{project}/requirements/new", data={
        "title": title, "description": "d", "type": "functional",
        "priority": "high"}, follow_redirects=True)


def test_create_requirement_with_identifier(client, app, project):
    login(client, "admin")
    client.post(f"/tm/projects/{project}/requirements/new", data={
        "title": "User can log in", "type": "functional"},
        follow_redirects=True)
    with app.app_context():
        req = TMRequirement.query.one()
        assert req.identifier == "REQ-REQ-0001"
        assert req.version_row().title == "User can log in"
        assert req.status == TMRequirementStatus.DRAFT


def test_draft_edits_in_place_non_draft_versions(client, app, project):
    login(client, "admin")
    _mkreq(client, project)
    with app.app_context():
        req = TMRequirement.query.one()
        rid = req.id
    # draft: in place
    client.post(f"/tm/projects/{project}/requirements/{rid}/edit", data={
        "title": "Changed", "type": "functional", "status": "draft"},
        follow_redirects=True)
    with app.app_context():
        req = db.session.get(TMRequirement, rid)
        assert req.current_version == 1
        assert req.version_row().title == "Changed"
    # move to valid without note → rejected
    client.post(f"/tm/projects/{project}/requirements/{rid}/edit", data={
        "title": "Changed", "type": "functional", "status": "valid"},
        follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMRequirement, rid).current_version == 1
    # with note → new version
    client.post(f"/tm/projects/{project}/requirements/{rid}/edit", data={
        "title": "Changed v2", "type": "functional", "status": "valid",
        "change_note": "reviewed"}, follow_redirects=True)
    with app.app_context():
        req = db.session.get(TMRequirement, rid)
        assert req.current_version == 2
        assert req.version_row().title == "Changed v2"
        assert req.version_row(1).title == "Changed"  # immutable history


def test_link_cases_both_directions_and_suite_bulk(client, app, project):
    login(client, "admin")
    _mkreq(client, project)
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Login happy path", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        req = TMRequirement.query.one()
        case = TMTestCase.query.one()
    # from requirement side
    client.post(
        f"/tm/projects/{project}/requirements/{req.id}/links",
        data={"case_ids": [case.id]}, follow_redirects=True)
    with app.app_context():
        assert TMReqCaseLink.query.count() == 1
    # from case side — uncheck everything removes the link
    client.post(f"/tm/projects/{project}/cases/{case.id}/requirements",
                data={"requirement_ids": []}, follow_redirects=True)
    with app.app_context():
        assert TMReqCaseLink.query.count() == 0
    # case side re-add
    client.post(f"/tm/projects/{project}/cases/{case.id}/requirements",
                data={"requirement_ids": [req.id]}, follow_redirects=True)
    with app.app_context():
        assert TMReqCaseLink.query.count() == 1


def test_coverage_counts_and_uncovered_filter(client, app, project):
    login(client, "admin")
    _mkreq(client, project, "Covered req")
    _mkreq(client, project, "Uncovered req")
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "X", "execution_type": "manual"}, follow_redirects=True)
    with app.app_context():
        reqs = TMRequirement.query.order_by(
            TMRequirement.identifier).all()
        case = TMTestCase.query.one()
    client.post(
        f"/tm/projects/{project}/requirements/{reqs[0].id}/links",
        data={"case_ids": [case.id]}, follow_redirects=True)
    page = client.get(f"/tm/projects/{project}/requirements/coverage")
    assert b"1 covered" in page.data
    assert b"1 uncovered" in page.data
    page2 = client.get(
        f"/tm/projects/{project}/requirements/coverage?coverage=uncovered")
    assert b"Uncovered req" in page2.data
    assert b"Covered req" not in page2.data


def test_generate_placeholder_cases(client, app, project):
    login(client, "admin")
    _mkreq(client, project)
    with app.app_context():
        rid = TMRequirement.query.one().id
    client.post(f"/tm/projects/{project}/requirements/generate",
                data={"requirement_ids": [rid]}, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.one()
        assert case.identifier == "REQ-TC-0001"
        assert case.version_row().title == "User can log in"
        assert TMReqCaseLink.query.count() == 1  # pre-linked


def _req_id(app, identifier):
    with app.app_context():
        return TMRequirement.query.filter_by(identifier=identifier).one().id


def test_new_requirement_belongs_to_default_specification(client, app, project):
    from testorchestrator.tm.models import TMRequirementSpecification

    login(client, "admin")
    _mkreq(client, project)
    with app.app_context():
        req = TMRequirement.query.one()
        spec = TMRequirementSpecification.query.filter_by(
            project_id=project).one()
        assert req.specification_id == spec.id
        assert spec.title == "Requirements"
    page = client.get(f"/tm/projects/{project}/requirements")
    assert b"Requirements" in page.data
    assert b"Specification statistics" in page.data


def test_specification_crud_and_scoped_groups(client, app, project):
    from testorchestrator.tm.models import (TMRequirementGroup,
                                            TMRequirementSpecification)

    login(client, "admin")
    client.post(f"/tm/projects/{project}/requirements/specifications/new",
                data={"title": "API requirements", "scope": "Backend API",
                      "type": "interface", "status": "draft"},
                follow_redirects=True)
    with app.app_context():
        spec = TMRequirementSpecification.query.filter_by(
            title="API requirements").one()
        assert spec.scope == "Backend API"
    client.post(f"/tm/projects/{project}/requirements/groups/new", data={
        "name": "Authentication", "specification_id": spec.id},
        follow_redirects=True)
    client.post(f"/tm/projects/{project}/requirements/new", data={
        "title": "Token login", "type": "functional",
        "specification_id": spec.id}, follow_redirects=True)
    with app.app_context():
        group = TMRequirementGroup.query.filter_by(
            name="Authentication").one()
        req = TMRequirement.query.filter_by(identifier="REQ-REQ-0001").one()
        assert group.specification_id == spec.id
        assert req.specification_id == spec.id
    page = client.get(f"/tm/projects/{project}/requirements")
    assert b"API requirements" in page.data
    assert b"Authentication" in page.data
    assert b"Token login" in page.data


def test_requirement_relations_are_typed_bidirectional_and_removable(
        client, app, project):
    from testorchestrator.tm.models import (TMRequirementRelation,
                                            TMRequirementRelationType)

    login(client, "admin")
    _mkreq(client, project, "Parent requirement")
    _mkreq(client, project, "Child requirement")
    with app.app_context():
        first, second = TMRequirement.query.order_by(
            TMRequirement.identifier).all()
        first_id, second_id = first.id, second.id
    client.post(
        f"/tm/projects/{project}/requirements/{first_id}/relations",
        data={"related_requirement_id": second_id,
              "relation_type": "parent_child"}, follow_redirects=True)
    with app.app_context():
        rel = TMRequirementRelation.query.one()
        rel_id = rel.id
        assert rel.relation_type == TMRequirementRelationType.PARENT_CHILD
        assert rel.requirement_id == first_id
        assert rel.related_requirement_id == second_id
    forward = client.get(
        f"/tm/projects/{project}/requirements/{first_id}")
    inverse = client.get(
        f"/tm/projects/{project}/requirements/{second_id}")
    assert b"parent of" in forward.data
    assert b"child of" in inverse.data
    client.post(
        f"/tm/projects/{project}/requirements/relations/{rel_id}/delete",
        follow_redirects=True)
    with app.app_context():
        assert TMRequirementRelation.query.count() == 0


def test_coverage_links_pin_requirement_revision_and_flag_outdated(
        client, app, project):
    login(client, "admin")
    _mkreq(client, project)
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Covering case", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        req = TMRequirement.query.one()
        case = TMTestCase.query.one()
    client.post(
        f"/tm/projects/{project}/requirements/{req.id}/links",
        data={"case_ids": [case.id]}, follow_redirects=True)
    with app.app_context():
        link = TMReqCaseLink.query.one()
        assert link.requirement_version == 1
    client.post(f"/tm/projects/{project}/requirements/{req.id}/edit", data={
        "title": "User can log in — revised", "type": "functional",
        "status": "valid", "change_note": "reviewed"},
        follow_redirects=True)
    with app.app_context():
        req = db.session.get(TMRequirement, req.id)
        link = TMReqCaseLink.query.one()
        assert req.current_version == 2
        assert link.requirement_version == 1
    page = client.get(f"/tm/projects/{project}/requirements/coverage")
    assert b"covered at revision 1, current revision 2" in page.data
    detail = client.get(
        f"/tm/projects/{project}/requirements/{req.id}")
    assert b"outdated revision" in detail.data


def test_generation_pins_current_requirement_revision(client, app, project):
    login(client, "admin")
    _mkreq(client, project)
    with app.app_context():
        req = TMRequirement.query.one()
    client.post(f"/tm/projects/{project}/requirements/{req.id}/edit", data={
        "title": "Reviewed", "type": "functional", "status": "valid",
        "change_note": "reviewed"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/requirements/generate",
                data={"requirement_ids": [req.id]}, follow_redirects=True)
    with app.app_context():
        assert TMReqCaseLink.query.one().requirement_version == 2


def test_specification_statistics_and_printable_document(client, app, project):
    login(client, "admin")
    _mkreq(client, project, "Documented requirement")
    with app.app_context():
        req = TMRequirement.query.one()
        spec = req.specification
    page = client.get(
        f"/tm/projects/{project}/requirements/specifications/{spec.id}")
    assert b"Counts by status" in page.data
    assert b"1 uncovered" in page.data
    doc = client.get(
        f"/tm/projects/{project}/requirements/specifications/{spec.id}/document")
    assert b"Documented requirement" in doc.data
    assert b"Requirement specification document" in doc.data


def test_version_comparison_page_shows_field_differences(client, app, project):
    login(client, "admin")
    _mkreq(client, project, "Original title")
    with app.app_context():
        req = TMRequirement.query.one()
    client.post(f"/tm/projects/{project}/requirements/{req.id}/edit", data={
        "title": "Revised title", "type": "functional", "status": "valid",
        "description": "new description", "change_note": "reviewed"},
        follow_redirects=True)
    page = client.get(
        f"/tm/projects/{project}/requirements/{req.id}/compare?from=1&to=2")
    assert page.status_code == 200
    text = re.sub(rb"<[^>]+>", b"", page.data)
    assert b"Original title" in text
    assert b"Revised title" in text
    assert b"new description" in text


def test_relation_permission_follows_test_designer_matrix(client, app, project):
    from testorchestrator.models import User
    from testorchestrator.tm.models import (TMProjectMember,
                                            TMRequirementRelation)

    login(client, "admin")
    _mkreq(client, project, "One")
    _mkreq(client, project, "Two")
    with app.app_context():
        first, second = TMRequirement.query.order_by(
            TMRequirement.identifier).all()
        first_id, second_id = first.id, second.id
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        tester.tm_role = "test_designer"
        tester_id = tester.id
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester_id, project_role="viewer",
            added_by="admin"))
        db.session.commit()
    login(client, "tester")
    denied = client.post(
        f"/tm/projects/{project}/requirements/{first_id}/relations",
        data={"related_requirement_id": second_id,
              "relation_type": "related"})
    assert denied.status_code == 403
    with app.app_context():
        member = TMProjectMember.query.filter_by(
            project_id=project, user_id=tester_id).one()
        member.project_role = "test_designer"
        db.session.commit()
    allowed = client.post(
        f"/tm/projects/{project}/requirements/{first_id}/relations",
        data={"related_requirement_id": second_id,
              "relation_type": "related"}, follow_redirects=True)
    assert allowed.status_code == 200
    with app.app_context():
        assert TMRequirementRelation.query.count() == 1


def test_project_creation_creates_default_requirement_specification(client, app):
    from testorchestrator.tm.models import TMRequirementSpecification

    login(client, "admin")
    client.post("/tm/projects/new", data={
        "name": "Specification project", "code": "spc",
        "visibility": "private"}, follow_redirects=True)
    with app.app_context():
        proj = TMProject.query.filter_by(code="SPC").one()
        spec = TMRequirementSpecification.query.filter_by(
            project_id=proj.id).one()
        assert spec.title == "Requirements"


def test_not_testable_requirement_is_separate_and_excluded_from_coverage(
        client, app, project):
    login(client, "admin")
    _mkreq(client, project, "Business rule note")
    with app.app_context():
        req = TMRequirement.query.one()
        req_id = req.id
        spec_id = req.specification_id
    client.post(f"/tm/projects/{project}/requirements/{req_id}/edit", data={
        "title": "Business rule note", "type": "functional",
        "status": "not_testable", "change_note": "not independently testable"},
        follow_redirects=True)
    page = client.get(f"/tm/projects/{project}/requirements/coverage")
    assert b"0 covered" in page.data
    assert b"0 uncovered" in page.data
    assert b"1 not testable" in page.data
    stats = client.get(
        f"/tm/projects/{project}/requirements/specifications/{spec_id}")
    assert b"0% of testable requirements covered" in stats.data
