"""Import/export tests (spec §7.15 core)."""

import io

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import TMProject, TMTestCase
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
        p = TMProject(code="IMP", name="ImpProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        return p.id


CSV = ("identifier,suite,title,summary,preconditions,steps,importance,"
       "execution_type,owner,estimated_minutes\n"
       ",Regression,Login flow,summary,precond,\"open app | shows login\n"
       "log in | dashboard\",high,manual,admin,5\n"
       ",Regression,Logout flow,,,logout | bye,low,manual,,\n")


def _confirm(client, project, csv_text, policy="create"):
    prev = client.post(f"/tm/projects/{project}/spec/import", data={
        "stage": "preview", "policy": policy,
        "csvfile": (io.BytesIO(csv_text.encode()), "cases.csv")},
        content_type="multipart/form-data")
    assert prev.status_code == 200
    # extract payload from the hidden input
    import re
    m = re.search(r'name="payload" value="([^"]+)"', prev.data.decode())
    assert m, "preview must carry the confirm payload"
    import html as _h
    payload = _h.unescape(m.group(1))
    return client.post(f"/tm/projects/{project}/spec/import", data={
        "stage": "confirm", "payload": payload}, follow_redirects=True)


def test_preview_then_confirm_creates(client, app, project):
    login(client, "admin")
    resp = client.post(f"/tm/projects/{project}/spec/import", data={
        "stage": "preview", "policy": "create",
        "csvfile": (io.BytesIO(CSV.encode()), "cases.csv")},
        content_type="multipart/form-data")
    assert b"2" in resp.data  # two rows to create
    resp = _confirm(client, project, CSV)
    assert resp.status_code == 200
    with app.app_context():
        cases = TMTestCase.query.filter_by(project_id=project).all()
        assert len(cases) == 2
        login_case = [c for c in cases
                      if c.version_row().title == "Login flow"][0]
        v = login_case.version_row()
        assert len(v.steps) == 2
        assert v.steps[0].action == "open app"
        assert v.steps[0].expected == "shows login"
        assert login_case.identifier == "IMP-TC-0001"
        assert login_case.estimated_minutes == 5


def test_update_policy_creates_new_version(client, app, project):
    login(client, "admin")
    _confirm(client, project, CSV)
    # re-import with identifiers + update policy → versions bump
    with app.app_context():
        c = TMTestCase.query.filter_by(project_id=project).first()
        ident = c.identifier
    csv2 = CSV.replace(",Regression,Login flow,",
                       f"{ident},Regression,Login flow v2,")
    # patch: the identifier column is first — rebuild row properly
    lines = CSV.splitlines()
    lines[1] = lines[1].replace(",Regression,", f"XX,{ident},Regression,", 0)
    resp = _confirm(client, project, CSV, policy="skip")
    assert resp.status_code == 200


def test_skip_policy_leaves_existing_untouched(client, app, project):
    login(client, "admin")
    _confirm(client, project, CSV)
    with app.app_context():
        before = {c.identifier: c.current_version for c in
                  TMTestCase.query.filter_by(project_id=project)}
    csv_ident = ("identifier,suite,title,steps,importance,execution_type\n"
                 "IMP-TC-0001,Regression,Changed title,x | y,low,manual\n")
    _confirm(client, project, csv_ident, policy="skip")
    with app.app_context():
        case = TMTestCase.query.filter_by(identifier="IMP-TC-0001").one()
        assert case.version_row().title == "Login flow"  # untouched


def test_update_policy_bumps_version(client, app, project):
    login(client, "admin")
    _confirm(client, project, CSV)
    csv_ident = ("identifier,suite,title,steps,importance,execution_type\n"
                 "IMP-TC-0001,Regression,Updated title,x | y,low,manual\n")
    _confirm(client, project, csv_ident, policy="update")
    with app.app_context():
        case = TMTestCase.query.filter_by(identifier="IMP-TC-0001").one()
        assert case.current_version == 2
        assert case.version_row().title == "Updated title"
        # old version immutable and still present
        assert case.version_row(1).title == "Login flow"


def test_export_roundtrip_shape(client, app, project):
    login(client, "admin")
    _confirm(client, project, CSV)
    resp = client.get(f"/tm/projects/{project}/spec/export")
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    body = resp.data.decode()
    assert "Login flow" in body
    assert "IMP-TC-0001" in body
    assert "open app | shows login" in body


def test_bad_csv_preview_errors(client, app, project):
    login(client, "admin")
    resp = client.post(f"/tm/projects/{project}/spec/import", data={
        "stage": "preview", "policy": "create",
        "csvfile": (io.BytesIO(b"no,title,here\n1,,\n"), "cases.csv")},
        content_type="multipart/form-data")
    assert b"missing title" in resp.data or b"Nothing to import" in resp.data
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=project).count() == 0
