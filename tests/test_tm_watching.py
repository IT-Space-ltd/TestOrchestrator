"""Delta2 MON-01..06 in-app watching of changes."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import (TMCaseRelationType, TMMainStatus, TMProject,
                                        TMProjectMember, TMProjectStatus,
                                        TMReqCaseLink, TMRequirement,
                                        TMRequirementSpecification,
                                        TMRequirementSpecificationStatus,
                                        TMRequirementSpecificationType,
                                        TMRequirementStatus, TMReviewComment,
                                        TMTestCase, TMTestCaseRelation,
                                        TMTestCaseVersion, TMVisibility,
                                        tm_set_setting, utcnow)
from testorchestrator.tm.watch_models import (MAX_WATCHES_PER_USER, TMWatch,
                                              TMWatchFeedEntry)
from testorchestrator.tm.watch_svc import (prune_expired_watch_entries,
                                           unread_count, unwatch_row)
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


def _project(code="MON", visibility=TMVisibility.PRIVATE):
    project = TMProject(code=code, name=f"{code} project", owner="admin",
                        created_by="admin", status=TMProjectStatus.ACTIVE,
                        visibility=visibility)
    db.session.add(project)
    db.session.flush()
    return project


def _case(project, title="Watched case", created_by="admin"):
    case = TMTestCase(project_id=project.id, created_by=created_by)
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author=created_by, change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


def _requirement(project, title="Watched requirement"):
    req = TMRequirement(project_id=project.id, created_by="admin")
    req.identifier = project.next_identifier("REQ")
    db.session.add(req)
    db.session.flush()
    from testorchestrator.tm.models import TMRequirementVersion
    db.session.add(TMRequirementVersion(
        requirement_id=req.id, version=1, title=title,
        author="admin", change_note="initial"))
    db.session.flush()
    return req


def _specification(project, title="Requirements"):
    spec = TMRequirementSpecification(
        project_id=project.id, title=title, scope="scope",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by="admin")
    db.session.add(spec)
    db.session.flush()
    return spec


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="watch-tests",
                     token_hash=TMAPIToken.digest(secret),
                     expires_at=utcnow() + timedelta(days=1))
    db.session.add(row)
    db.session.commit()
    return secret


def _auth(secret):
    return {"Authorization": f"Bearer {secret}"}


def _watch_post(client, project_id, object_type, object_id):
    return client.post(
        f"/tm/projects/{project_id}/watch/{object_type}/{object_id}",
        follow_redirects=True)


def test_browser_watch_feed_filters_read_state_and_event_types(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project()
        case, version = _case(project)
        other, _other_version = _case(project, "Other case")
        req = _requirement(project)
        db.session.commit()
        ids = (project.id, case.id, other.id, req.id, version.id)
    pid, case_id, other_id, req_id, _version_id = ids

    page = client.get(f"/tm/projects/{pid}/cases/{case_id}")
    assert b"Watch" in page.data
    response = _watch_post(client, pid, "case", case_id)
    assert response.status_code == 200
    with app.app_context():
        assert TMWatch.query.filter_by(object_type="case",
                                       object_id=case_id,
                                       active=True).count() == 1

    with app.app_context():
        case = db.session.get(TMTestCase, case_id)
        case.status = TMMainStatus.APPROVED
        db.session.add(TMTestCaseVersion(
            case_id=case.id, version=2, title="Second version",
            author="admin", change_note="watch me"))
        case.current_version = 2
        db.session.add(TMReviewComment(
            case_id=case.id, version_id=version.id,
            author="admin", text="Please tighten the expected result"))
        db.session.add(TMTestCaseRelation(
            project_id=pid, case_id=case.id, related_case_id=other_id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin"))
        db.session.add(TMReqCaseLink(
            requirement_id=req_id, case_id=case.id, requirement_version=1))
        db.session.commit()

    home = client.get("/tm/")
    home_text = home.get_data(as_text=True)
    assert '<span class="metric-num">5</span>' in home_text
    assert "Watched changes" in home_text
    page = client.get("/tm/watched-changes")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "5 unread" in text
    for expected in ("Status changed", "New version v2",
                     "New review comment", "Relation added", "Linked to requirement"):
        assert expected in text
    unread_page = client.get("/tm/watched-changes?unread=1&event_type=status_change")
    unread_text = unread_page.get_data(as_text=True)
    assert "Status changed" in unread_text
    assert "New version v2" not in unread_text
    object_page = client.get(f"/tm/watched-changes?object={case_id[:8]}")
    assert "Status changed" in object_page.get_data(as_text=True)

    with app.app_context():
        first = TMWatchFeedEntry.query.filter_by(
            event_type="status_change").one()
        entry_id = first.id
    response = client.post(f"/tm/watched-changes/{entry_id}/read",
                           follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMWatchFeedEntry, entry_id).read_at is not None
    response = client.post("/tm/watched-changes/read-all",
                           follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert TMWatchFeedEntry.query.filter_by(read_at=None).count() == 0
        assert AuditEvent.query.filter_by(
            event="tm.watch.feed_read_all").first() is not None


def test_requirement_link_unlink_and_coverage_change_feed(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("COV")
        case, _version = _case(project)
        req = _requirement(project)
        db.session.commit()
        pid, case_id, req_id = project.id, case.id, req.id

    _watch_post(client, pid, "requirement", req_id)
    with app.app_context():
        db.session.add(TMReqCaseLink(
            requirement_id=req_id, case_id=case_id, requirement_version=1))
        db.session.commit()
        events = [row.event_type for row in TMWatchFeedEntry.query.all()]
        assert sorted(events) == ["coverage_change", "link"]

    client.post("/tm/watched-changes/read-all", follow_redirects=True)
    with app.app_context():
        link = TMReqCaseLink.query.filter_by(requirement_id=req_id).one()
        db.session.delete(link)
        db.session.commit()
        rows = TMWatchFeedEntry.query.filter_by(read_at=None).all()
        assert sorted(row.event_type for row in rows) == [
            "coverage_change", "unlink"]
        assert any("uncovered" in row.summary for row in rows)


def test_watch_unwatch_and_requirement_specification_removal(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("RMSP")
        spec = _specification(project)
        db.session.commit()
        pid, spec_id = project.id, spec.id

    response = _watch_post(client, pid, "requirement_specification", spec_id)
    assert response.status_code == 200
    page = client.get(f"/tm/projects/{pid}/requirements/specifications/{spec_id}")
    assert b"Watching" in page.data
    client.post(f"/tm/projects/{pid}/unwatch/requirement_specification/{spec_id}",
                data={"reason": "watch no longer needed"},
                follow_redirects=True)
    with app.app_context():
        assert TMWatch.query.filter_by(active=True).count() == 0

    _watch_post(client, pid, "requirement_specification", spec_id)
    with app.app_context():
        spec = db.session.get(TMRequirementSpecification, spec_id)
        db.session.delete(spec)
        db.session.commit()
        entry = TMWatchFeedEntry.query.filter_by(
            event_type="removal").one()
        assert entry.object_type == "requirement_specification"
        assert entry.object_title == "Requirements"
    page = client.get("/tm/watched-changes")
    assert b"was removed" in page.data


def test_case_delete_with_link_and_relation_projects_bulk_removal_events(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("CDEL")
        case, _version = _case(project)
        other, _other_version = _case(project, "Related other")
        req = _requirement(project)
        db.session.add(TMReqCaseLink(
            requirement_id=req.id, case_id=case.id, requirement_version=1))
        db.session.add(TMTestCaseRelation(
            project_id=project.id, case_id=case.id, related_case_id=other.id,
            relation_type=TMCaseRelationType.RELATED_TO, created_by="admin"))
        db.session.commit()
        pid, case_id = project.id, case.id

    _watch_post(client, pid, "case", case_id)
    response = client.post(f"/tm/projects/{pid}/cases/{case_id}/delete",
                           data={"reason": "obsolete test case removal"},
                           follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        rows = TMWatchFeedEntry.query.all()
        assert sorted(row.event_type for row in rows) == [
            "relation_change", "removal", "unlink"]
        assert any(row.summary.endswith("was removed") for row in rows)


def test_view_rights_filter_feed_and_internal_nonmember_can_watch(client, app):
    with app.app_context():
        project = _project("VIS")
        case, _version = _case(project)
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()
        pid, case_id = project.id, case.id

    login(client, "tester")
    assert client.get(f"/tm/projects/{pid}/cases/{case_id}").status_code == 404
    with app.app_context():
        user = User.query.filter_by(username="tester").one()
        db.session.add(TMProjectMember(
            project_id=pid, user_id=user.id, project_role="viewer",
            added_by="admin"))
        db.session.commit()
    response = _watch_post(client, pid, "case", case_id)
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, case_id)
        case.status = TMMainStatus.APPROVED
        db.session.commit()
        user = User.query.filter_by(username="tester").one()
        assert unread_count(user) == 1
        membership = TMProjectMember.query.filter_by(
            project_id=pid, user_id=user.id).one()
        db.session.delete(membership)
        db.session.commit()
        assert unread_count(user) == 0

    with app.app_context():
        project = db.session.get(TMProject, pid)
        project.visibility = TMVisibility.INTERNAL
        db.session.commit()
    response = _watch_post(client, pid, "case", case_id)
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(username="tester").one()
        watch = TMWatch.query.filter_by(user_id=user.id, active=True).one()
        assert watch.object_id == case_id


def test_auto_watch_created_and_owned_objects_and_unwatch_is_durable(app):
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        admin.tm_auto_watch = True
        project = _project("AUTO")
        db.session.commit()
        pid = project.id

    with app.app_context():
        project = db.session.get(TMProject, pid)
        case, _version = _case(project, "Created by admin")
        db.session.commit()
        admin = User.query.filter_by(username="admin").one()
        watch = TMWatch.query.filter_by(
            user_id=admin.id, object_id=case.id, active=True).one()
        assert watch.automatic is True

        assert unwatch_row(admin, watch) is True
        db.session.commit()
        case = db.session.get(TMTestCase, case.id)
        case.owner = "admin"
        db.session.commit()
        watch = TMWatch.query.filter_by(
            user_id=admin.id, object_id=case.id).one()
        assert watch.active is False

        owned, _owned_version = _case(project, "Owned later", created_by="system")
        db.session.commit()
        owned = db.session.get(TMTestCase, owned.id)
        owned.owner = "admin"
        db.session.commit()
        watches = TMWatch.query.filter_by(
            user_id=admin.id, object_id=owned.id, active=True).all()
        assert len(watches) == 1
        assert watches[0].automatic is True

        initially_owned, _initially_owned_version = _case(
            project, "Owned at creation", created_by="system")
        initially_owned.owner = "admin"
        db.session.commit()
        watches = TMWatch.query.filter_by(
            user_id=admin.id, object_id=initially_owned.id,
            active=True).all()
        assert len(watches) == 1
        assert watches[0].automatic is True


def test_account_auto_watch_preference_is_opt_in_and_audited(client, app):
    login(client, "admin")
    page = client.get("/account")
    assert b"Automatically watch Arktos Drumlin objects" in page.data
    with app.app_context():
        assert User.query.filter_by(username="admin").one().tm_auto_watch is False

    response = client.post("/account", data={
        "timezone": "UTC", "tm_auto_watch_present": "1",
        "tm_auto_watch": "y"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(username="admin").one().tm_auto_watch is True
        assert AuditEvent.query.filter_by(
            event="user.tm_auto_watch").first() is not None

    response = client.post("/account", data={
        "timezone": "UTC", "tm_auto_watch_present": "1"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(username="admin").one().tm_auto_watch is False


def test_retention_sweep_and_watch_cap(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("RET")
        case, _version = _case(project)
        db.session.commit()
        pid, case_id = project.id, case.id
    _watch_post(client, pid, "case", case_id)

    with app.app_context():
        case = db.session.get(TMTestCase, case_id)
        case.status = TMMainStatus.APPROVED
        db.session.commit()
        entry = TMWatchFeedEntry.query.one()
        entry.created_at = utcnow() - timedelta(days=100)
        tm_set_setting("watch.retention_days", "90")
        db.session.commit()
        assert prune_expired_watch_entries() == 1
        assert TMWatchFeedEntry.query.count() == 0

    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        project = db.session.get(TMProject, pid)
        other, _other_version = _case(project, "Cap target")
        for index in range(MAX_WATCHES_PER_USER):
            db.session.add(TMWatch(
                user_id=user.id, object_type="case",
                object_id=f"missing-{index}", project_id=pid,
                active=True))
        db.session.commit()
        other_id = other.id
    response = _watch_post(client, pid, "case", other_id)
    assert b"already watch 1000 objects" in response.data


def test_watch_settings_page(client, app):
    login(client, "admin")
    response = client.post("/tm/settings/watching", data={"retention_days": "45", "reason": "retention window adjustment"},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b"45" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="tm.settings.watching").first() is not None
    response = client.post("/tm/settings/watching", data={"retention_days": "0", "reason": "retention window adjustment"},
                           follow_redirects=True)
    assert b"between 1 and 3650" in response.data


def test_watching_rest_api_and_openapi(client, app):
    with app.app_context():
        project = _project("WAPI")
        case, _version = _case(project)
        db.session.commit()
        secret = _token()
        pid, case_id = project.id, case.id
    headers = _auth(secret)

    response = client.post("/tm/api/v1/watches", headers=headers, json={
        "object_type": "case", "object_id": case_id})
    assert response.status_code == 201, response.get_json()
    watch = response.get_json()
    assert watch["object_type"] == "case"
    duplicate = client.post("/tm/api/v1/watches", headers=headers, json={
        "object_type": "case", "object_id": case_id})
    assert duplicate.status_code == 200

    with app.app_context():
        row = db.session.get(TMTestCase, case_id)
        row.status = TMMainStatus.APPROVED
        db.session.commit()
    response = client.get("/tm/api/v1/watched-changes/unread-count",
                          headers=headers)
    assert response.get_json()["unread_count"] == 1
    response = client.get("/tm/api/v1/watched-changes?unread=true",
                          headers=headers)
    body = response.get_json()
    assert body["pagination"]["total"] == 1
    entry = body["items"][0]
    assert entry["event_type"] == "status_change"
    response = client.post(
        f"/tm/api/v1/watched-changes/{entry['id']}/read", headers=headers)
    assert response.status_code == 200
    assert response.get_json()["unread"] is False

    response = client.put("/tm/api/v1/watching/preferences", headers=headers,
                          json={"auto_watch": True})
    assert response.status_code == 200
    assert response.get_json()["auto_watch"] is True
    response = client.put("/tm/api/v1/watching/settings", headers=headers,
                          json={"retention_days": 30, "reason": "retention window adjustment"})
    assert response.status_code == 200
    assert response.get_json()["retention_days"] == 30

    response = client.get("/tm/api/v1/watches", headers=headers)
    assert response.get_json()["pagination"]["total"] == 1
    response = client.delete(f"/tm/api/v1/watches/{watch['id']}",
                             headers=headers,
                             json={"reason": "watch no longer needed"})
    assert response.status_code == 200
    assert response.get_json()["deleted"] is True

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers).get_json()
    for path in ("/watches", "/watches/{watch_id}", "/watched-changes",
                 "/watched-changes/unread-count", "/watching/preferences",
                 "/watching/settings"):
        assert path in openapi["paths"]
    feed_params = {row["name"] for row in
                   openapi["paths"]["/watched-changes"]["get"].get("parameters", [])}
    assert {"page", "per_page", "object_type", "object", "object_id",
            "event_type", "unread"} <= feed_params
    watch_body = openapi["paths"]["/watches"]["post"]["requestBody"]
    assert watch_body["required"] is True


def test_private_project_watch_api_is_indistinguishable_from_missing(client, app):
    with app.app_context():
        project = _project("PRIV")
        case, _version = _case(project)
        db.session.commit()
        secret = _token("test_manager")
        case_id = case.id
    response = client.post("/tm/api/v1/watches", headers=_auth(secret), json={
        "object_type": "case", "object_id": case_id})
    assert response.status_code == 404
    assert response.get_json()["error"]["kind"] == "not_found"

    with app.app_context():
        admin_secret = _token("admin")
    response = client.post("/tm/api/v1/watches", headers=_auth(admin_secret), json={
        "object_type": "case", "object_id": case_id})
    assert response.status_code == 201
    response = client.get("/tm/api/v1/watches", headers=_auth(secret))
    assert response.get_json()["pagination"]["total"] == 0
