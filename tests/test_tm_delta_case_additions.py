"""Delta 1 — D9: postconditions (SPEC-40), suite details (SPEC-41),
obsolete guard (SPEC-42), search criteria (SRC-03)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMPlan, TMProject, TMSuite,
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
def project(client, app):
    with app.app_context():
        p = TMProject(code="D9X", name="D9Proj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def test_postconditions_roundtrip(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Case with post", "postconditions": "clean up the cart",
        "execution_type": "manual"}, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        v = case.version_row()
        assert v.postconditions == "clean up the cart"
        cid = case.id
    r = client.get(f"/tm/projects/{project}/cases/{cid}")
    assert "clean up the cart" in r.get_data(as_text=True)


def test_suite_details_roundtrip(client, app, project):
    client.post(f"/tm/projects/{project}/suites/new",
                data={"name": "Checkout"}, follow_redirects=True)
    with app.app_context():
        suite = TMSuite.query.filter_by(project_id=project).one()
        sid = suite.id
    client.post(f"/tm/projects/{project}/suites/{sid}/edit",
                data={"name": "Checkout", "description": "short",
                      "details": "long-form details here"},
                follow_redirects=True)
    with app.app_context():
        suite = db.session.get(TMSuite, sid)
        assert suite.details == "long-form details here"
        assert suite.description == "short"
    r = client.get(f"/tm/projects/{project}/spec")
    assert "long-form details here" in r.get_data(as_text=True)


def test_obsolete_cases_not_added_to_plans(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Old case", "status": "obsolete",
        "execution_type": "manual"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "Plan X"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
    plan_id, case_id = plan.id, case.id
    client.post(f"/tm/projects/{project}/plans/{plan_id}/entries/add",
                data={"case_ids": [case_id]}, follow_redirects=True)
    with app.app_context():
        plan = db.session.get(TMPlan, plan_id)
        case = db.session.get(TMTestCase, case_id)
        assert case.status.value == "obsolete"
        assert len(plan.entries) == 0  # SPEC-42


def test_search_criteria_combinable(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Fast checkout", "importance": "high",
        "execution_type": "manual", "owner": "jane",
        "postconditions": "reset the session"},
        follow_redirects=True)
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Slow import", "importance": "low",
        "execution_type": "automated"}, follow_redirects=True)
    # text now covers postconditions
    r = client.get("/tm/search?q=reset+the+session")
    assert "Fast checkout" in r.get_data(as_text=True)
    # combinable filters: high importance only
    r = client.get("/tm/search?importance=high")
    body = r.get_data(as_text=True)
    assert "Fast checkout" in body
    assert "Slow import" not in body
    # combined: high importance + manual type
    r = client.get("/tm/search?importance=high&execution_type=automated")
    assert "Fast checkout" not in r.get_data(as_text=True)
    # owner filter
    r = client.get("/tm/search?owner=jane")
    assert "Fast checkout" in r.get_data(as_text=True)


def test_csv_export_includes_postconditions(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Csv case", "postconditions": "pc-text",
        "execution_type": "manual"}, follow_redirects=True)
    r = client.get(f"/tm/projects/{project}/spec/export")
    body = r.get_data(as_text=True)
    assert "postconditions" in body
    assert "pc-text" in body
