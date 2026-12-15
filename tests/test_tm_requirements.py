"""Requirements tests (spec §7.4)."""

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
