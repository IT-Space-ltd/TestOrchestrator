"""Delta 1 — D7: custom field validation + visibility (CF-01/02/03)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMBuild, TMCustomField,
                                        TMCustomFieldProject, TMPlan,
                                        TMProject, TMTestCase)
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
        p = TMProject(code="CF7", name="CfProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def _mkfield(app, project, **kw):
    with app.app_context():
        f = TMCustomField(name=kw.pop("name"), label=kw.pop("label", "L"),
                          type=kw.pop("type", "text"),
                          applies_to=kw.pop("applies_to", "case"), **kw)
        db.session.add(f)
        db.session.flush()
        db.session.add(TMCustomFieldProject(field_id=f.id,
                                            project_id=project))
        db.session.commit()
        return f.id


def _mkcase(client, project):
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "C1", "execution_type": "manual"},
                follow_redirects=True)
    return True


def _case_id(app, project):
    with app.app_context():
        return TMTestCase.query.filter_by(project_id=project).one().id


def test_text_length_limit_enforced(client, app, project):
    fid = _mkfield(app, project, name="short_txt")
    _mkcase(client, project)
    cid = _case_id(app, project)
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "x" * 300}, follow_redirects=True)
    assert "255" in r.get_data(as_text=True)


def test_multiline_default_cap_4000(client, app, project):
    fid = _mkfield(app, project, name="long_txt", type="multiline")
    _mkcase(client, project)
    cid = _case_id(app, project)
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "x" * 4001}, follow_redirects=True)
    assert "4000" in r.get_data(as_text=True)
    # exactly 4000 passes
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "x" * 4000}, follow_redirects=True)
    assert "limited" not in r.get_data(as_text=True)


def test_pattern_validation(client, app, project):
    fid = _mkfield(app, project, name="pat", validation_pattern=r"^ABC-\d+$")
    _mkcase(client, project)
    cid = _case_id(app, project)
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "wrong"}, follow_redirects=True)
    assert "format" in r.get_data(as_text=True)
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "ABC-123"}, follow_redirects=True)
    assert "format" not in r.get_data(as_text=True)


def test_number_min_max(client, app, project):
    fid = _mkfield(app, project, name="num", type="number",
                   min_value="1", max_value="10")
    _mkcase(client, project)
    cid = _case_id(app, project)
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "99"}, follow_redirects=True)
    assert "at most" in r.get_data(as_text=True)
    r = client.post(f"/tm/projects/{project}/cases/{cid}/custom-fields",
                    data={f"cf_{fid}": "5"}, follow_redirects=True)
    assert "at most" not in r.get_data(as_text=True)


def test_visibility_flags_hide_in_spec(client, app, project):
    fid = _mkfield(app, project, name="hidden_f", show_in_spec=False)
    _mkcase(client, project)
    cid = _case_id(app, project)
    r = client.get(f"/tm/projects/{project}/cases/{cid}")
    assert f"cf_{fid}" not in r.get_data(as_text=True)
    # visible when the flag is on
    with app.app_context():
        db.session.get(TMCustomField, fid).show_in_spec = True
        db.session.commit()
    r = client.get(f"/tm/projects/{project}/cases/{cid}")
    assert f"cf_{fid}" in r.get_data(as_text=True)


def test_execution_editable_field_in_run_panel(client, app, project):
    fid = _mkfield(app, project, name="exec_note", applies_to="execution",
                   editable_in_execution=True)
    client.post(f"/tm/projects/{project}/cases/new",
                data={"title": "C1", "execution_type": "manual"},
                follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "P"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    # the run panel renders the editable execution field
    r = client.get(f"/tm/projects/{project}/plans/{ids['plan']}/execute")
    assert f"cf_{fid}" in r.get_data(as_text=True)
    # recording with the value stores it on the execution object
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}"
                f"/execute/{ids['case']}/record",
                data={"build_id": ids["build"], "status": "passed",
                      "notes": "", f"cf_{fid}": "env x"},
                follow_redirects=True)
    from testorchestrator.tm.models import TMCustomFieldValue
    from testorchestrator.tm.exec_models import TMExecution
    with app.app_context():
        exe = TMExecution.query.one()
        row = TMCustomFieldValue.query.filter_by(
            field_id=fid, object_type="execution",
            object_id=exe.id).one()
        assert row.value == "env x"
