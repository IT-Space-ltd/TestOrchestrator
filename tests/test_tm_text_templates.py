"""Delta2 TPL-01..06 scoped rich-text templates."""

from datetime import date, timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, Role, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.api_routes import copy_plan_json
from testorchestrator.tm.copy_engine import (build_spec_copy_plan,
                                             execute_spec_copy)
from testorchestrator.tm.models import (TMBuild, TMPlan, TMPlanEntry,
                                        TMPlanStatus, TMProject,
                                        TMProjectMember, TMProjectStatus,
                                        TMTestCase, TMTestCaseVersion,
                                        TMVisibility, utcnow)
from testorchestrator.tm.template_models import TMTextTemplate
from testorchestrator.tm.template_svc import (applicable_default,
                                              create_template,
                                              resolve_placeholders)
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


def _project(code="TPL", visibility=TMVisibility.PRIVATE):
    project = TMProject(code=code, name=f"{code} project", owner="admin",
                        created_by="admin", status=TMProjectStatus.ACTIVE,
                        visibility=visibility)
    db.session.add(project)
    db.session.flush()
    return project


def _case(project, title="Template case"):
    case = TMTestCase(project_id=project.id, created_by="admin")
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


def _template(user, scope, project, name, target, content, default=True):
    row = create_template(user, scope, project, name, target, content,
                          is_default=default)
    db.session.flush()
    return row


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="template-tests",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return secret


def _auth(secret):
    return {"Authorization": f"Bearer {secret}"}


def test_default_precedence_and_new_object_prefill(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project()
        user = User.query.filter_by(username="admin").one()
        _template(user, "global", None, "Global summary", "case_summary",
                  "global {project_code}")
        _template(user, "project", project, "Project summary", "case_summary",
                  "project {project_code}")
        personal = _template(
            user, "personal", None, "Personal summary", "case_summary",
            "personal {project_code} {today} {current_user} {identifier} {unknown}")
        for scope, target, text in (
                ("personal", "case_preconditions", "personal preconditions"),
                ("personal", "case_postconditions", "personal postconditions"),
                ("personal", "step_action", "personal step action"),
                ("personal", "step_expected", "personal step expected"),
                ("personal", "requirement_description", "personal requirement"),
                ("personal", "plan_description", "personal plan"),
                ("personal", "build_description", "personal build"),
                ("personal", "execution_notes", "personal execution")):
            _template(user, scope, None if scope != "project" else project,
                      f"{target} default", target, text)
        assert applicable_default(user, project, "case_summary").id == personal.id
        db.session.commit()
        pid = project.id

    page = client.get(f"/tm/projects/{pid}/cases/new")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    today = date.today().isoformat()
    assert f"personal TPL {today} admin" in text
    assert "{identifier}" in text  # no identifier exists before creation
    assert "{unknown}" in text
    assert "personal preconditions" in text
    assert "personal postconditions" in text
    assert "personal step action" in text
    assert "personal step expected" in text
    assert 'data-template-target="case_summary"' in text
    assert 'data-template-target="step_expected"' in text

    page = client.get(f"/tm/projects/{pid}/requirements/new")
    assert page.status_code == 200
    assert "personal requirement" in page.get_data(as_text=True)
    page = client.get(f"/tm/projects/{pid}/plans/new")
    assert page.status_code == 200
    assert "personal plan" in page.get_data(as_text=True)

    with app.app_context():
        project = db.session.get(TMProject, pid)
        case, version = _case(project)
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Template plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="Build 1", created_by="admin")
        db.session.add(build)
        db.session.add(TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                   pinned_version_id=version.id, position=1))
        db.session.commit()
        plan_id = plan.id

    page = client.get(f"/tm/projects/{pid}/plans/{plan_id}")
    assert page.status_code == 200
    assert "personal build" in page.get_data(as_text=True)
    page = client.get(f"/tm/projects/{pid}/plans/{plan_id}/execute")
    assert page.status_code == 200
    execute_text = page.get_data(as_text=True)
    assert "personal execution" in execute_text
    assert 'data-template-target="execution_notes"' in execute_text


def test_browser_management_scope_permissions_sanitising_and_audit(client, app):
    login(client, "admin")
    response = client.post("/tm/settings/templates", data={
        "reason": "test configuration change",
        "action": "create", "name": "Global execution note",
        "target_field": "execution_notes",
        "content": "line\x00control\n**bold**", "is_default": "1"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        row = TMTextTemplate.query.filter_by(
            scope="global", name="Global execution note").one()
        assert "\x00" not in row.content
        assert "**bold**" in row.content
        assert row.is_default is True
        first_default_id = row.id
        assert AuditEvent.query.filter_by(
            event="tm.template.created").first() is not None
        project = _project("PERM")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        po = User.query.filter_by(username="po").one()
        po.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=po.id,
            project_role="test_designer", added_by="admin"))
        db.session.commit()
        pid = project.id

    login(client, "admin")
    response = client.post("/tm/settings/templates", data={
        "reason": "test configuration change",
        "action": "create", "name": "Replacement execution note",
        "target_field": "execution_notes", "content": "replacement",
        "is_default": "1"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        first = db.session.get(TMTextTemplate, first_default_id)
        replacement = TMTextTemplate.query.filter_by(
            scope="global", name="Replacement execution note").one()
        assert first.is_default is False
        assert replacement.is_default is True

    login(client, "tester")
    assert client.get("/tm/templates/personal").status_code == 200
    assert client.get("/tm/settings/templates").status_code == 403
    assert client.get(f"/tm/projects/{pid}/templates").status_code == 403

    login(client, "po")
    page = client.get(f"/tm/projects/{pid}/templates")
    assert page.status_code == 200
    response = client.post(f"/tm/projects/{pid}/templates", data={
        "action": "create", "name": "Designer project template",
        "target_field": "case_summary", "content": "designer text"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert TMTextTemplate.query.filter_by(
            scope="project", project_id=pid,
            name="Designer project template").first() is not None
        project = db.session.get(TMProject, pid)
        db.session.delete(project)
        db.session.commit()
        assert TMTextTemplate.query.filter_by(project_id=pid).count() == 0

        temp_user = User(username="tpl-deleted-user", role=Role.TESTER,
                         tm_access=True)
        temp_user.set_password("TestPassword-12345")
        db.session.add(temp_user)
        db.session.flush()
        create_template(temp_user, "personal", None, "Owned personal",
                        "case_summary", "personal text")
        db.session.flush()
        temp_user_id = temp_user.id
        db.session.delete(temp_user)
        db.session.commit()
        assert TMTextTemplate.query.filter_by(
            user_id=temp_user_id).count() == 0


def test_insert_resolution_placeholders_visibility_and_independence(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("RES")
        user = User.query.filter_by(username="admin").one()
        row = _template(
            user, "project", project, "Resolution", "case_summary",
            "{project_code}|{today}|{current_user}|{identifier}|{unknown}")
        case, version = _case(project)
        db.session.commit()
        pid, template_id, case_id = project.id, row.id, case.id

    payload = client.get(
        f"/tm/projects/{pid}/templates/{template_id}/insert-text"
        f"?target_field=case_summary&identifier=TC-0007").get_json()
    assert payload["content"] == (
        f"RES|{date.today().isoformat()}|admin|TC-0007|{{unknown}}")
    assert client.get(
        f"/tm/projects/{pid}/templates/{template_id}/insert-text"
        "?target_field=plan_description").status_code == 400

    with app.app_context():
        row = db.session.get(TMTextTemplate, template_id)
        resolved = resolve_placeholders(
            row.content, db.session.get(TMProject, pid),
            User.query.filter_by(username="admin").one(), "TC-0007")
        case = db.session.get(TMTestCase, case_id)
        version = case.version_row()
        version.summary = resolved
        row.content = "changed template text"
        db.session.commit()
        assert "changed template text" not in case.version_row().summary
        db.session.delete(row)
        db.session.commit()
        assert case.version_row().summary == resolved


def test_template_rest_api_crud_resolution_and_openapi(client, app):
    with app.app_context():
        project = _project("TAPI")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        manager = User.query.filter_by(username="test_manager").one()
        db.session.commit()
        secret = _token()
        tester_secret = _token("tester")
        manager_secret = _token("test_manager")
        manager_id = manager.id
        pid = project.id
    headers = _auth(secret)

    response = client.post("/tm/api/v1/templates", headers=headers, json={
        "scope": "personal", "name": "API personal",
        "target_field": "case_summary", "content": "api {project_code}",
        "is_default": True})
    assert response.status_code == 201, response.get_json()
    personal = response.get_json()
    assert personal["scope"] == "personal"
    assert personal["is_default"] is True

    duplicate = client.post("/tm/api/v1/templates", headers=headers, json={
        "scope": "personal", "name": "API personal",
        "target_field": "case_summary", "content": "duplicate"})
    assert duplicate.status_code == 409

    response = client.post("/tm/api/v1/templates", headers=headers, json={
        "scope": "global", "name": "API global",
        "target_field": "execution_notes", "content": "global notes"})
    assert response.status_code == 201
    global_row = response.get_json()

    response = client.post("/tm/api/v1/templates", headers=headers, json={
        "scope": "project", "project_id": pid, "name": "API project",
        "target_field": "case_preconditions", "content": "project setup"})
    assert response.status_code == 201
    project_row = response.get_json()
    hidden = client.get(f"/tm/api/v1/templates/{project_row['id']}",
                        headers=_auth(tester_secret))
    assert hidden.status_code == 404
    assert hidden.get_json()["error"]["kind"] == "not_found"
    forbidden_create = client.post(
        "/tm/api/v1/templates", headers=_auth(manager_secret), json={
            "scope": "project", "project_id": pid, "name": "No sight",
            "target_field": "case_summary", "content": "hidden"})
    assert forbidden_create.status_code == 404
    with app.app_context():
        db.session.add(TMProjectMember(
            project_id=pid, user_id=manager_id,
            project_role="test_manager", added_by="admin"))
        db.session.commit()
    allowed_create = client.post(
        "/tm/api/v1/templates", headers=_auth(manager_secret), json={
            "scope": "project", "project_id": pid, "name": "Manager project",
            "target_field": "case_summary", "content": "managed"})
    assert allowed_create.status_code == 201

    response = client.patch(
        f"/tm/api/v1/templates/{personal['id']}", headers=headers,
        json={"content": "updated {current_user}", "is_default": False})
    assert response.status_code == 200
    assert response.get_json()["content"] == "updated {current_user}"
    assert response.get_json()["is_default"] is False

    response = client.get(
        f"/tm/api/v1/templates/{personal['id']}/resolve"
        f"?project_id={pid}&identifier=TC-0002", headers=headers)
    assert response.status_code == 200
    assert response.get_json()["content"] == "updated admin"

    response = client.get(
        "/tm/api/v1/templates?scope=personal&target_field=case_summary",
        headers=headers)
    body = response.get_json()
    assert body["pagination"]["total"] == 1
    assert body["items"][0]["id"] == personal["id"]

    response = client.get(
        f"/tm/api/v1/templates?project_id={pid}", headers=headers)
    ids = {row["id"] for row in response.get_json()["items"]}
    assert {personal["id"], global_row["id"], project_row["id"]} <= ids
    response = client.get(
        f"/tm/api/v1/templates?scope=project&project_id={pid}",
        headers=headers)
    project_ids = {row["id"] for row in response.get_json()["items"]}
    assert project_row["id"] in project_ids
    assert personal["id"] not in project_ids
    assert global_row["id"] not in project_ids

    response = client.delete(
        f"/tm/api/v1/templates/{global_row['id']}", headers=headers,
        json={"reason": "obsolete shared template"})
    assert response.status_code == 200
    assert response.get_json()["deleted"] is True

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers).get_json()
    for path in ("/templates", "/templates/{template_id}",
                 "/templates/{template_id}/resolve"):
        assert path in openapi["paths"]
    template_body = openapi["paths"]["/templates"]["post"]["requestBody"]
    assert template_body["required"] is True
    list_parameters = {row["name"] for row in
                       openapi["paths"]["/templates"]["get"]["parameters"]}
    assert {"page", "per_page", "scope", "target_field", "project_id"} <= \
        list_parameters
    assert "TextTemplate" in openapi["components"]["schemas"]


def test_project_templates_can_be_copied_and_existing_names_reused(client, app):
    login(client, "admin")
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        source = _project("CPS")
        target = _project("CPT")
        case, _version = _case(source)
        row = _template(user, "project", source, "Copy me", "case_summary",
                        "copied template text")
        existing = TMTextTemplate(
            name="Copy me", target_field="case_summary",
            content="target already had this", scope="project",
            project_id=target.id, scope_owner_key=f"project:{target.id}",
            created_by="admin", updated_by="admin")
        db.session.add(existing)
        db.session.commit()
        source_id, target_id, case_id, template_id = (
            source.id, target.id, case.id, row.id)

    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        source = db.session.get(TMProject, source_id)
        target = db.session.get(TMProject, target_id)
        plan = build_spec_copy_plan(
            user, source, target, [], [case_id], {"copy_templates": True})
        assert not plan["errors"]
        assert plan["counts"]["text_template"]["reused"] == 1
        preview_json = copy_plan_json(plan)
        assert preview_json["template_items"][0]["target_field"] == "case_summary"
        assert preview_json["template_items"][0]["outcome"] == "reused"
        run = execute_spec_copy(plan)
        copied_row = TMTextTemplate.query.filter_by(
            scope="project", project_id=target.id,
            target_field="case_summary", name="Copy me").one()
        assert copied_row.content == "target already had this"
        report = [item for item in run.items
                  if item.object_type == "text_template"]
        assert len(report) == 1
        assert report[0].outcome == "reused"

    # A distinct source name is copied instead of reused.
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        source = db.session.get(TMProject, source_id)
        target = db.session.get(TMProject, target_id)
        source_template = db.session.get(TMTextTemplate, template_id)
        source_template.name = "Copy me too"
        db.session.commit()
        plan = build_spec_copy_plan(
            user, source, target, [], [case_id], {"copy_templates": True})
        run = execute_spec_copy(plan)
        copied = TMTextTemplate.query.filter_by(
            scope="project", project_id=target.id,
            name="Copy me too").one()
        assert copied.content == "copied template text"
        assert copied.is_default is True
        assert any(item.object_type == "text_template" and
                   item.outcome == "copied" for item in run.items)

        # A further source default does not overwrite the target project's
        # existing default for the same field; it copies as a normal template.
        source_template.name = "Copy me three"
        db.session.commit()
        plan = build_spec_copy_plan(
            user, source, target, [], [case_id], {"copy_templates": True})
        assert "without default" in plan["template_items"][0]["note"]
        run = execute_spec_copy(plan)
        third = TMTextTemplate.query.filter_by(
            scope="project", project_id=target.id,
            name="Copy me three").one()
        assert third.is_default is False
        assert copied.is_default is True
        assert "without default" in [
            item.note for item in run.items
            if item.object_type == "text_template"][0]
