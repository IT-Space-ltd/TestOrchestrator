"""Custom fields tests (spec §7.6)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMCustomField, TMCustomFieldProject,
                                        TMCustomFieldValue, TMProject,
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
def scenario(client, app):
    with app.app_context():
        p = TMProject(code="CFD", name="CfProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "CF case", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        return {"project": pid,
                "case": TMTestCase.query.filter_by(project_id=pid).one().id}


def _mkfield(client, name="severity_note", ftype="text", applies=None):
    data = {"action": "create", "name": name, "label": "Severity note",
            "type": ftype, "applies_to": applies or ["case"]}
    client.post("/tm/settings/custom-fields", data=data,
                follow_redirects=True)


def test_create_enable_and_save_value(client, app, scenario):
    _mkfield(client)
    with app.app_context():
        f = TMCustomField.query.one()
        assert f.type == "text"
    # enable in project
    client.post(
        f"/tm/projects/{scenario['project']}/settings/custom-fields",
        data={"field_ids": [f.id], "reason": "test configuration change"}, follow_redirects=True)
    with app.app_context():
        assert TMCustomFieldProject.query.count() == 1
    # save value on the case
    client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/custom-fields",
        data={f"cf_{f.id}": "customer-facing"}, follow_redirects=True)
    with app.app_context():
        v = TMCustomFieldValue.query.one()
        assert v.value == "customer-facing"
        assert v.object_type == "case"
    # visible on the case page
    page = client.get(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}")
    assert b"customer-facing" in page.data


def test_type_change_blocked_once_values_exist(client, app, scenario):
    _mkfield(client)
    with app.app_context():
        f = TMCustomField.query.one()
        fid = f.id
    client.post(
        f"/tm/projects/{scenario['project']}/settings/custom-fields",
        data={"field_ids": [fid], "reason": "test configuration change"}, follow_redirects=True)
    client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/custom-fields",
        data={f"cf_{fid}": "x"}, follow_redirects=True)
    # try changing type → blocked (CF-05)
    client.post("/tm/settings/custom-fields", data={
        "reason": "test configuration change",
        "action": "edit", "field_id": fid, "label": "Severity note",
        "type": "number"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMCustomField, fid).type == "text"
    # without values type change would succeed — proven via second field
    _mkfield(client, name="second_field", ftype="text")
    with app.app_context():
        f2 = TMCustomField.query.filter_by(name="second_field").one()
    client.post("/tm/settings/custom-fields", data={
        "reason": "test configuration change",
        "action": "edit", "field_id": f2.id, "label": "x",
        "type": "number"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMCustomField, f2.id).type == "number"


def test_retire_hides_from_project_but_keeps_values(client, app, scenario):
    _mkfield(client)
    with app.app_context():
        fid = TMCustomField.query.one().id
    client.post(
        f"/tm/projects/{scenario['project']}/settings/custom-fields",
        data={"field_ids": [fid], "reason": "test configuration change"}, follow_redirects=True)
    client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/custom-fields",
        data={f"cf_{fid}": "kept"}, follow_redirects=True)
    client.post("/tm/settings/custom-fields", data={
        "reason": "test configuration change",
        "action": "retire", "field_id": fid}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMCustomField, fid).retired is True
        assert TMCustomFieldValue.query.count() == 1  # history kept
    # no longer rendered on the case page
    page = client.get(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}")
    assert b"Severity note" not in page.data


def test_required_and_number_validation(client, app, scenario):
    _mkfield(client, name="num_field", ftype="number")
    with app.app_context():
        f = TMCustomField.query.one()
        f.required = True
        db.session.commit()
        fid = f.id
    client.post(
        f"/tm/projects/{scenario['project']}/settings/custom-fields",
        data={"field_ids": [fid], "reason": "test configuration change"}, follow_redirects=True)
    # empty required → rejected
    client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/custom-fields", data={}, follow_redirects=True)
    # non-number → rejected
    client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/custom-fields",
        data={f"cf_{fid}": "abc"}, follow_redirects=True)
    with app.app_context():
        assert TMCustomFieldValue.query.count() == 0
    # valid number → stored
    client.post(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
        "/custom-fields",
        data={f"cf_{fid}": "42"}, follow_redirects=True)
    with app.app_context():
        assert TMCustomFieldValue.query.one().value == "42"


def test_non_admin_cannot_define_fields(client, app, scenario):
    login(client, "tester")
    resp = client.post("/tm/settings/custom-fields", data={
        "reason": "test configuration change",
        "action": "create", "name": "x", "type": "text"})
    assert resp.status_code == 403
