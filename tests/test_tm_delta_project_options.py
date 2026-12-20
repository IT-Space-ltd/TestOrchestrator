"""Delta 1 — D4 project options + D3 priority calculation."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMBuild, TMPlan, TMProject,
                                        TMTestCase, priority_of)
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
        p = TMProject(code="OPX", name="OptProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def test_admin_defaults_shape():
    from testorchestrator.tm.models import OPTION_DEFAULTS
    # OPT-02 mandated defaults
    assert OPTION_DEFAULTS["opt_requirements"] is True
    assert OPTION_DEFAULTS["opt_assignments"] is True
    assert OPTION_DEFAULTS["opt_prioritization"] is False
    assert OPTION_DEFAULTS["opt_platforms"] is False


def test_option_toggle_hides_area(client, app, project):
    # everything on by default for existing-style projects
    r = client.get(f"/tm/projects/{project}/requirements")
    assert r.status_code == 200
    with app.app_context():
        p = db.session.get(TMProject, project)
        p.opt_requirements = False
        db.session.commit()
    r = client.get(f"/tm/projects/{project}/requirements")
    assert r.status_code == 404  # OPT-03
    # tab disappears from the project page
    body = client.get(f"/tm/projects/{project}").get_data(as_text=True)
    assert "Requirements</a>" not in body
    # and restoring brings everything back — nothing deleted
    with app.app_context():
        p = db.session.get(TMProject, project)
        p.opt_requirements = True
        db.session.commit()
    assert client.get(f"/tm/projects/{project}/requirements").status_code == 200


def test_priority_calculation(app):
    with app.app_context():
        class C:
            class importance:
                value = "high"

        class E:
            urgency = "high"

        val, cls = priority_of(C(), E())
        assert val == 9
        assert cls == "high"

        class E2:
            urgency = "low"

        val, cls = priority_of(C(), E2())
        assert val == 3
        assert cls == "medium"

        class C2:
            class importance:
                value = "low"

        val, cls = priority_of(C2(), E2())
        assert val == 1
        assert cls == "low"


def test_class_limits_configurable(client, app):
    login(client, "admin")
    r = client.post("/tm/settings/project-options", data={
        "reason": "test configuration change",
        "form": "limits", "high_min": "8", "medium_min": "4"},
        follow_redirects=True)
    assert r.status_code == 200
    with app.app_context():
        class C:
            class importance:
                value = "high"

        class E:
            urgency = "medium"

        # 3 × 2 = 6 → medium under the new limits (was high at ≥6)
        val, cls = priority_of(C(), E())
        assert val == 6
        assert cls == "medium"
    # invalid ranges rejected
    r = client.post("/tm/settings/project-options", data={
        "reason": "test configuration change",
        "form": "limits", "high_min": "2", "medium_min": "8"},
        follow_redirects=True)
    assert "2 ≤" in r.get_data(as_text=True) or "limits" in \
        r.get_data(as_text=True).lower()


def test_urgency_edit_and_priority_display(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Pc", "importance": "high", "execution_type": "manual"},
        follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "P"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    with app.app_context():
        entry = db.session.get(TMPlan, ids["plan"]).entries[0]
        eid = entry.id
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}"
                f"/entries/{eid}/urgency", data={"urgency": "high"},
                follow_redirects=True)
    with app.app_context():
        plan = db.session.get(TMPlan, ids["plan"])
        assert plan.entries[0].urgency == "high"
    body = client.get(f"/tm/projects/{project}/plans/{ids['plan']}") \
        .get_data(as_text=True)
    assert "high (9)" in body  # importance high × urgency high = 9


def test_urgency_hidden_when_prioritization_off(client, app, project):
    with app.app_context():
        p = db.session.get(TMProject, project)
        p.opt_prioritization = False
        db.session.commit()
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Q", "execution_type": "manual"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "P2"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    with app.app_context():
        eid = db.session.get(TMPlan, ids["plan"]).entries[0].id
    r = client.post(f"/tm/projects/{project}/plans/{ids['plan']}"
                    f"/entries/{eid}/urgency", data={"urgency": "high"})
    assert r.status_code == 404  # PRI-05
