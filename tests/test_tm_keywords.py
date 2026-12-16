"""Keywords (§7.5) and TM search (§7.16) tests."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (TMCaseKeyword, TMKeyword,
                                        TMProjectMember, TMProject, TMTestCase)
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
        p = TMProject(code="KWT", name="KWProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        yield_id = p.id
    return yield_id


@pytest.fixture
def case(client, app, project):
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Login with valid credentials", "importance": "high",
        "execution_type": "manual",
        "step_action": "open login", "step_expected": "login form"},
        follow_redirects=True)
    with app.app_context():
        return TMTestCase.query.filter_by(project_id=project).first().id


def _create_keyword(client, project, name, description=""):
    return client.post(f"/tm/projects/{project}/keywords", data={
        "action": "create", "name": name, "description": description},
        follow_redirects=True)


def test_keyword_create_rename_delete(client, app, project):
    login(client, "admin")
    _create_keyword(client, project, "smoke", "fast")
    with app.app_context():
        kw = TMKeyword.query.filter_by(project_id=project).one()
        assert kw.name == "smoke"
        kid = kw.id
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "rename", "keyword_id": kid, "name": "smoke-v2"},
        follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMKeyword, kid).name == "smoke-v2"
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "delete", "keyword_id": kid}, follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.count() == 0


def test_keyword_duplicate_rejected(client, app, project):
    login(client, "admin")
    _create_keyword(client, project, "smoke")
    _create_keyword(client, project, "smoke")
    with app.app_context():
        assert TMKeyword.query.count() == 1


def test_assign_and_filter_tree(client, app, project, case):
    _create_keyword(client, project, "regression")
    with app.app_context():
        kw = TMKeyword.query.one()
        kid = kw.id
    resp = client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                       data={"keyword_ids": [kid]}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert TMCaseKeyword.query.filter_by(case_id=case).count() == 1
    page = client.get(f"/tm/projects/{project}/spec?keyword={kid}")
    assert b"Login with valid credentials" in page.data
    page2 = client.get(f"/tm/projects/{project}/spec?keyword=nope")
    assert b"Login with valid credentials" not in page2.data


def test_delete_used_keyword_needs_confirmation(client, app, project, case):
    _create_keyword(client, project, "x")
    with app.app_context():
        kid = TMKeyword.query.one().id
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"keyword_ids": [kid]})
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "delete", "keyword_id": kid}, follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.count() == 1  # usage not confirmed
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "delete", "keyword_id": kid, "confirm_uses": "1"},
        follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.count() == 0
        assert TMCaseKeyword.query.count() == 0


def test_merge_keywords(client, app, project, case):
    _create_keyword(client, project, "aaa")
    _create_keyword(client, project, "bbb")
    with app.app_context():
        a = TMKeyword.query.filter_by(name="aaa").one().id
        b = TMKeyword.query.filter_by(name="bbb").one().id
    client.post(f"/tm/projects/{project}/cases/{case}/keywords",
                data={"keyword_ids": [a]})
    client.post(f"/tm/projects/{project}/keywords", data={
        "action": "merge", "keyword_id": a, "merge_into": b},
        follow_redirects=True)
    with app.app_context():
        assert TMKeyword.query.filter_by(name="aaa").count() == 0
        rows = TMCaseKeyword.query.filter_by(case_id=case).all()
        assert len(rows) == 1
        assert rows[0].keyword_id == b


def test_search_finds_by_title_and_identifier(client, app, project, case):
    with app.app_context():
        ident = db.session.get(TMTestCase, case).identifier
    resp = client.get("/tm/search?q=valid+credentials")
    assert ident.encode() in resp.data
    resp = client.get(f"/tm/search?q={ident}")
    assert b"Login with valid credentials" in resp.data
    resp = client.get("/tm/search?q=zzz-nothing")
    assert ident.encode() not in resp.data


def test_search_respects_project_visibility(client, app, project, case):
    login(client, "tester")
    with app.app_context():
        ident = db.session.get(TMTestCase, case).identifier
    resp = client.get("/tm/search?q=credentials")
    assert ident.encode() not in resp.data
    # grant membership → visible
    with app.app_context():
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=project,
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
    resp = client.get("/tm/search?q=credentials")
    assert ident.encode() in resp.data
