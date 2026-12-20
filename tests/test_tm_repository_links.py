"""Delta2 CTR code-repository connection and script-link tests."""

from datetime import timedelta
import io
import json

import pytest

from testorchestrator import modules
from testorchestrator.execution import DiscoveredItem, GitBinding, Project
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.secrets_store import store_secret
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.copy_engine import build_spec_copy_plan, execute_spec_copy
from testorchestrator.tm.issue_adapter_base import TIMEOUT
from testorchestrator.tm.link_models import LINK_ACTIVE, TMObjectLink, TMProjectLink
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMExecutionType, TMPlan,
                                        TMPlanStatus, TMProject,
                                        TMProjectMember, TMTestCase,
                                        TMTestCaseVersion, new_id, utcnow)
from testorchestrator.tm.repo_models import (CHECK_PRESENT,
                                             TMCaseScriptLink,
                                             TMRepositoryConnection,
                                             TMRepositoryProjectBinding)
from testorchestrator.tm.repo_svc import (RepositoryError, create_script_link,
                                          effective_connection_values,
                                          script_link_url)
from testorchestrator.tm.versioning import copy_case_version
from tests.conftest import login


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        if not modules.is_enabled(modules.MODULE_TO):
            modules.set_enabled(modules.MODULE_TO, True, "teardown")
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _case(project, title="Repository case", execution_type=TMExecutionType.MANUAL):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      execution_type=execution_type,
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title,
        execution_type=execution_type, author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


def _repository_world(app, *, bind=True):
    """One project/case plus one active GitHub-shaped connection."""
    with app.app_context():
        project = TMProject(code="CTR", name="Repository project",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        case, version = _case(project)
        connection = TMRepositoryConnection(
            name="Main repo", repository_type="github",
            repository_url="https://repo.example/acme/project",
            default_ref="main", created_by="admin")
        db.session.add(connection)
        db.session.flush()
        if bind:
            db.session.add(TMRepositoryProjectBinding(
                project_id=project.id, connection_id=connection.id,
                created_by="admin"))
        db.session.commit()
        return {"project": project.id, "case": case.id,
                "version": version.id, "connection": connection.id}


def _api_headers(username="admin", read_only=False, name="repository-test"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name=name,
                     token_hash=TMAPIToken.digest(secret),
                     read_only=read_only,
                     expires_at=utcnow() + timedelta(days=1))
    db.session.add(row)
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _manager_membership(project_id):
    user = User.query.filter_by(username="test_manager").one()
    db.session.add(TMProjectMember(project_id=project_id, user_id=user.id,
                                   added_by="admin"))
    db.session.commit()


def test_admin_connection_form_reuses_firn_values_without_secret_material(
        client, app):
    with app.app_context():
        automation = Project(name="Automation source", description="")
        db.session.add(automation)
        db.session.flush()
        store_secret(app, "firn-git", "git", "super-secret-token")
        binding = GitBinding(project_id=automation.id, name="firn repo",
                             url="https://git.example/acme automation".replace(" ", "-"),
                             ref="develop", credential_ref="firn-git")
        db.session.add(binding)
        db.session.commit()
        binding_id = binding.id
    login(client, "admin")
    response = client.post("/tm/settings/repositories", data={
        "reason": "test configuration change",
        "action": "create", "name": "Reused Firn repo",
        "repository_type": "github", "repository_url": "",
        "default_ref": "", "credential_ref": "",
        "firn_binding_id": binding_id, "file_url_template": "",
        "tls_verify": "1", "active": "1"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Reused Firn repo" in response.data
    assert b"super-secret-token" not in response.data
    with app.app_context():
        connection = TMRepositoryConnection.query.filter_by(
            name="Reused Firn repo").one()
        effective = effective_connection_values(connection)
        assert effective["repository_url"] == "https://git.example/acme-automation"
        assert effective["default_ref"] == "develop"
        assert effective["credential_ref"] == "firn-git"
        assert connection.tls_verify is True

    login(client, "test_manager")
    assert client.get("/tm/settings/repositories").status_code == 403


def test_manager_binds_connection_and_case_page_adds_repository_file_link(
        client, app):
    ids = _repository_world(app, bind=False)
    with app.app_context():
        _manager_membership(ids["project"])
    login(client, "test_manager")
    response = client.post(
        f"/tm/projects/{ids['project']}/repository-connections", data={
            "action": "bind", "connection_id": ids["connection"]},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Main repo" in response.data

    response = client.post(
        f"/tm/projects/{ids['project']}/cases/{ids['case']}/versions/1/script-links",
        data={"connection_id": ids["connection"],
              "path": "tests//login/test_login.py",
              "ref_type": "branch", "ref_value": ""},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Script link added" in response.data
    expected = ("https://repo.example/acme/project/blob/main/"
                "tests/login/test_login.py")
    assert expected.encode() in response.data
    with app.app_context():
        row = TMCaseScriptLink.query.one()
        assert row.path == "tests/login/test_login.py"
        assert row.ref_type == "branch"
        assert row.ref_value == "main"
        assert row.version_id == ids["version"]


def test_script_link_validation_bound_repository_safe_path_ref_and_duplicate(
        app):
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        payload = {"connection_id": ids["connection"],
                   "path": "tests/test_login.py", "ref_type": "branch",
                   "ref_value": "main"}
        create_script_link(project, case, version, payload, "admin")
        slashed = create_script_link(
            project, case, version,
            dict(payload, path="tests/test_slashed_branch.py",
                 ref_value="feature/login"), "admin")
        assert slashed.ref_value == "feature/login"
        assert script_link_url(slashed) == (
            "https://repo.example/acme/project/blob/feature/login/"
            "tests/test_slashed_branch.py")
        with pytest.raises(RepositoryError, match="already exists"):
            create_script_link(project, case, version, payload, "admin")
        with pytest.raises(RepositoryError, match="repository-relative"):
            create_script_link(
                project, case, version,
                dict(payload, path="../secret.py", ref_value="other"), "admin")
        with pytest.raises(RepositoryError, match="hexadecimal"):
            create_script_link(
                project, case, version,
                dict(payload, path="tests/other.py", ref_type="commit",
                     ref_value="not-a-sha"), "admin")

        other = TMRepositoryConnection(
            name="Unbound", repository_type="github",
            repository_url="https://repo.example/acme/other",
            created_by="admin")
        db.session.add(other)
        db.session.flush()
        with pytest.raises(RepositoryError, match="not bound"):
            create_script_link(
                project, case, version,
                dict(payload, connection_id=other.id,
                     path="tests/unbound.py"), "admin")


def test_new_case_versions_and_copy_engine_carry_script_links(app):
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        link = create_script_link(
            project, case, version,
            {"connection_id": ids["connection"],
             "path": "tests/test_copy.py", "ref_type": "tag",
             "ref_value": "v1.2"}, "admin")
        copied = copy_case_version(case, version, "admin", "content copy")
        assert copied.version == 2
        assert len(copied.script_links) == 1
        copied_link = copied.script_links[0]
        assert copied_link.id != link.id
        assert copied_link.path == "tests/test_copy.py"
        assert copied_link.ref_type == "tag"
        assert copied_link.ref_value == "v1.2"

        target = TMProject(code="CTT", name="Copy target", owner="admin",
                           created_by="admin")
        db.session.add(target)
        db.session.flush()
        user = User.query.filter_by(username="admin").one()
        options = {
            "target_project_id": target.id, "target_suite_id": "",
            "include_cases": "1", "status_filter": "", "keyword_filter": "",
            "wrapper_suite": "0", "keep_origin": "1", "version_mode": "latest",
            "status_mode": "keep", "keep_original_author": "0",
            "copy_attachments": "1", "keyword_missing": "create",
            "enable_custom_fields": "0", "already_copied": "reuse",
            "name_conflict": "suffix", "invalid_policy": "atomic",
            "match_links_by_title": "0", "copy_automation_links": "0",
        }
        plan = build_spec_copy_plan(user, project, target, [], [case.id], options)
        assert not plan["errors"]
        execute_spec_copy(plan)
        copied_case = TMTestCase.query.filter_by(project_id=target.id).one()
        copied_version = copied_case.version_row()
        assert len(copied_version.script_links) == 1
        assert copied_version.script_links[0].path == "tests/test_copy.py"
        assert copied_version.script_links[0].connection_id == ids["connection"]
        db.session.commit()


def test_csv_export_import_roundtrip_and_update_inheritance(client, app):
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        create_script_link(
            project, case, version,
            {"connection_id": ids["connection"],
             "path": "tests/test_csv.py", "ref_type": "branch",
             "ref_value": "main"}, "admin")
        db.session.commit()
    login(client, "admin")
    exported = client.get(f"/tm/projects/{ids['project']}/spec/export")
    assert exported.status_code == 200
    text = exported.get_data(as_text=True)
    assert "script_links" in text
    assert "tests/test_csv.py" in text

    from testorchestrator.tm.import_routes import (apply_import,
                                                   parse_cases_csv,
                                                   plan_import)
    with app.app_context():
        target = TMProject(code="CRI", name="CSV target", owner="admin",
                           created_by="admin")
        db.session.add(target)
        db.session.flush()
        # Connections are administrator-owned global objects; importing into a
        # second project reuses the same named connection through a binding.
        target_connection = db.session.get(TMRepositoryConnection,
                                           ids["connection"])
        db.session.add(TMRepositoryProjectBinding(
            project_id=target.id, connection_id=target_connection.id,
            created_by="admin"))
        db.session.flush()
        rows, errors = parse_cases_csv(text)
        assert errors == []
        created, _updated, _skipped = apply_import(
            target, plan_import(target, rows, "create"), "admin")
        assert created == 1
        imported_case = TMTestCase.query.filter_by(project_id=target.id).one()
        imported_version = imported_case.version_row()
        assert len(imported_version.script_links) == 1
        assert imported_version.script_links[0].path == "tests/test_csv.py"

        # An update row without the optional script_links column inherits the
        # current version's links; a present empty JSON array explicitly clears.
        rows, errors = parse_cases_csv(
            "identifier,title,steps\n"
            f"{imported_case.identifier},Updated,act | expect\n")
        assert errors == []
        apply_import(target, plan_import(target, rows, "update"), "admin")
        db.session.flush()
        db.session.expire(imported_case)
        assert imported_case.current_version == 2
        assert len(imported_case.version_row().script_links) == 1
        rows, errors = parse_cases_csv(
            "identifier,title,steps,script_links\n"
            f"{imported_case.identifier},Cleared,act | expect,[]\n")
        assert errors == []
        apply_import(target, plan_import(target, rows, "update"), "admin")
        db.session.flush()
        db.session.expire(imported_case)
        assert imported_case.current_version == 3
        current_version = imported_case.version_row()
        assert TMCaseScriptLink.query.filter_by(
            version_id=current_version.id).all() == []
        db.session.commit()


class _Response:
    def __init__(self, status_code):
        self.status_code = status_code
        self.content = b"{}"


def test_existence_check_uses_shared_security_timeout_tls_and_credentials(
        app, monkeypatch):
    ids = _repository_world(app)
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return _Response(405 if method == "HEAD" else 200)

    monkeypatch.setattr("testorchestrator.tm.repo_svc.requests.request",
                        fake_request)
    with app.app_context():
        store_secret(app, "repo-token", "git", "token-value")
        connection = db.session.get(TMRepositoryConnection, ids["connection"])
        connection.repository_type = "gitlab"
        connection.credential_ref = "repo-token"
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        link = create_script_link(
            project, case, version,
            {"connection_id": connection.id,
             "path": "tests/test_exists.py", "ref_type": "branch",
             "ref_value": "main"}, "admin")
        state, message = __import__(
            "testorchestrator.tm.repo_svc", fromlist=["check_script_link"]
        ).check_script_link(link)
        assert state == CHECK_PRESENT
        assert message == "path exists"
        assert [call[0] for call in calls] == ["HEAD", "GET"]
        assert calls[0][1].endswith("/-/blob/main/tests/test_exists.py")
        kwargs = calls[0][2]
        assert kwargs["timeout"] == TIMEOUT
        assert kwargs["verify"] is True
        assert kwargs["allow_redirects"] is False
        assert kwargs["headers"]["PRIVATE-TOKEN"] == "token-value"
        db.session.commit()


def test_private_loopback_target_is_refused_before_any_http_request(
        app, monkeypatch):
    ids = _repository_world(app)

    def forbidden_request(*_args, **_kwargs):
        raise AssertionError("private target must not be requested")

    monkeypatch.setattr("testorchestrator.tm.repo_svc.requests.request",
                        forbidden_request)
    with app.app_context():
        connection = db.session.get(TMRepositoryConnection, ids["connection"])
        connection.repository_url = "https://127.0.0.1/acme/project"
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        link = create_script_link(
            project, case, version,
            {"connection_id": connection.id,
             "path": "tests/test_private.py", "ref_type": "branch",
             "ref_value": "main"}, "admin")
        state, message = __import__(
            "testorchestrator.tm.repo_svc", fromlist=["check_script_link"]
        ).check_script_link(link)
        assert state == "error"
        assert "private, loopback or link-local" in message
        db.session.rollback()


def test_automation_discovered_item_reference_uses_existing_link_layer(app):
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        case.execution_type = TMExecutionType.AUTOMATED
        version.execution_type = TMExecutionType.AUTOMATED
        automation = Project(name="Automation", description="")
        db.session.add(automation)
        db.session.flush()
        binding = GitBinding(project_id=automation.id, name="automation repo",
                             url="https://repo.example/acme/project",
                             ref="main")
        db.session.add(binding)
        db.session.flush()
        item = DiscoveredItem(project_id=automation.id, binding_id=binding.id,
                              sha="abc123", kind="case",
                              path="tests/test_discovered.py",
                              name="test_discovered")
        db.session.add(item)
        connection = db.session.get(TMRepositoryConnection, ids["connection"])
        connection.firn_binding_id = binding.id
        project_link = TMProjectLink(
            id=new_id(), tm_project_id=project.id, to_project_id=automation.id,
            active_tm_key=project.id, active_to_key=automation.id,
            state=LINK_ACTIVE, created_by="admin")
        project_link.set_settings({})
        db.session.add(project_link)
        db.session.flush()
        object_link = TMObjectLink(
            id=new_id(), project_link_id=project_link.id, kind="case",
            tm_object_type="case", tm_object_id=case.id,
            to_object_type="discovered_item", to_object_id=item.id,
            state=LINK_ACTIVE, created_by="admin")
        db.session.add(object_link)
        db.session.flush()

        row = create_script_link(
            project, case, version,
            {"automation_link_id": object_link.id, "ref_type": "branch",
             "ref_value": ""}, "admin")
        assert row.connection_id == connection.id
        assert row.path == "tests/test_discovered.py"
        assert row.ref_value == "main"
        assert row.automation_link_id == object_link.id
        assert row.discovered_item_id == item.id
        db.session.commit()


def _lock_version_with_result(app, ids):
    with app.app_context():
        plan = TMPlan(project_id=ids["project"], identifier="CTR-PLAN-1",
                      name="CTR plan", status=TMPlanStatus.ACTIVE,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
        db.session.add(build)
        db.session.flush()
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=ids["case"], build_id=build.id,
            case_version_id=ids["version"], status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="admin"))
        db.session.commit()


def test_locked_version_script_link_edit_copies_and_requires_change_note(
        client, app):
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        create_script_link(
            project, case, version,
            {"connection_id": ids["connection"],
             "path": "tests/test_original.py", "ref_type": "branch",
             "ref_value": "main"}, "admin")
        db.session.commit()
    _lock_version_with_result(app, ids)
    login(client, "admin")

    url = (f"/tm/projects/{ids['project']}/cases/{ids['case']}"
           "/versions/1/script-links")
    response = client.post(url, data={
        "connection_id": ids["connection"],
        "path": "tests/test_added.py", "ref_type": "branch",
        "ref_value": "main"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"change note is required" in response.data
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.current_version == 1
        assert len(case.versions) == 1

    response = client.post(url, data={
        "connection_id": ids["connection"],
        "path": "tests/test_added.py", "ref_type": "branch",
        "ref_value": "main", "change_note": "update automation script"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"new version 2" in response.data
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.current_version == 2
        old_links = TMCaseScriptLink.query.filter_by(
            version_id=ids["version"]).all()
        assert [row.path for row in old_links] == ["tests/test_original.py"]
        new_version = case.version_row(2)
        new_paths = sorted(row.path for row in new_version.script_links)
        assert new_paths == ["tests/test_added.py", "tests/test_original.py"]
        assert new_version.change_note == "update automation script"


def test_copy_engine_reconnects_explicitly_copied_automation_link_reference(
        app):
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        case.execution_type = TMExecutionType.AUTOMATED
        version.execution_type = TMExecutionType.AUTOMATED
        automation = Project(name="Copy automation", description="")
        db.session.add(automation)
        db.session.flush()
        binding = GitBinding(project_id=automation.id, name="copy repo",
                             url="https://repo.example/acme/project",
                             ref="main")
        db.session.add(binding)
        db.session.flush()
        item = DiscoveredItem(project_id=automation.id, binding_id=binding.id,
                              sha="abc123", kind="case",
                              path="tests/test_copy_linked.py",
                              name="test_copy_linked")
        db.session.add(item)
        connection = db.session.get(TMRepositoryConnection, ids["connection"])
        connection.firn_binding_id = binding.id
        project_link = TMProjectLink(
            id=new_id(), tm_project_id=project.id, to_project_id=automation.id,
            active_tm_key=project.id, active_to_key=automation.id,
            state=LINK_ACTIVE, created_by="admin")
        project_link.set_settings({})
        db.session.add(project_link)
        db.session.flush()
        object_link = TMObjectLink(
            id=new_id(), project_link_id=project_link.id, kind="case",
            tm_object_type="case", tm_object_id=case.id,
            to_object_type="discovered_item", to_object_id=item.id,
            state=LINK_ACTIVE, created_by="admin")
        db.session.add(object_link)
        db.session.flush()
        script = create_script_link(
            project, case, version,
            {"automation_link_id": object_link.id, "ref_type": "branch",
             "ref_value": ""}, "admin")
        assert script.automation_link_id == object_link.id

        user = User.query.filter_by(username="admin").one()
        options = {
            "target_project_id": project.id, "target_suite_id": "",
            "include_cases": "1", "status_filter": "", "keyword_filter": "",
            "wrapper_suite": "0", "keep_origin": "1", "version_mode": "latest",
            "status_mode": "keep", "keep_original_author": "0",
            "copy_attachments": "1", "keyword_missing": "create",
            "enable_custom_fields": "0", "already_copied": "reuse",
            "name_conflict": "suffix", "invalid_policy": "atomic",
            "match_links_by_title": "0", "copy_automation_links": "1",
        }
        plan = build_spec_copy_plan(user, project, project, [], [case.id], options)
        assert not plan["errors"]
        execute_spec_copy(plan)
        copied_case = TMTestCase.query.filter(
            TMTestCase.project_id == project.id,
            TMTestCase.id != case.id).one()
        copied_script = copied_case.version_row().script_links[0]
        assert copied_script.automation_link_id is not None
        assert copied_script.automation_link_id != object_link.id
        copied_object_link = db.session.get(
            TMObjectLink, copied_script.automation_link_id)
        assert copied_object_link.tm_object_id == copied_case.id
        assert copied_object_link.to_object_id == item.id
        assert copied_script.discovered_item_id == item.id
        db.session.commit()


def test_rest_api_connection_binding_script_link_and_openapi(client, app):
    ids = _repository_world(app, bind=False)
    with app.app_context():
        headers = _api_headers()
    # Replace the directly-created fixture connection through the API so the
    # administrator write path itself is covered.
    response = client.post("/tm/api/v1/repository-connections", json={
        "reason": "test configuration change",
        "name": "API repo", "repository_type": "gitlab",
        "repository_url": "https://gitlab.example/acme/api",
        "default_ref": "main", "tls_verify": True,
        "allow_private_network": False, "active": True}, headers=headers)
    assert response.status_code == 201
    connection_id = response.get_json()["id"]
    response = client.post(
        f"/tm/api/v1/projects/{ids['project']}/repository-connections",
        json={"connection_id": connection_id}, headers=headers)
    assert response.status_code == 201
    binding_id = response.get_json()["id"]

    payload = {"connection_id": connection_id,
               "path": "tests/test_api.py", "ref_type": "commit",
               "ref_value": "abc1234"}
    response = client.post(
        f"/tm/api/v1/cases/{ids['case']}/versions/1/script-links",
        json=payload, headers=headers)
    assert response.status_code == 201
    link = response.get_json()
    assert link["url"].endswith("/-/commit/abc1234/tests/test_api.py") or \
        link["url"].endswith("/-/blob/abc1234/tests/test_api.py")

    response = client.get(f"/tm/api/v1/cases/{ids['case']}", headers=headers)
    assert response.status_code == 200
    detail = response.get_json()
    links = detail["versions"][0]["script_links"]
    assert len(links) == 1
    assert links[0]["path"] == "tests/test_api.py"

    response = client.put(
        f"/tm/api/v1/cases/{ids['case']}/versions/1/script-links",
        json={"script_links": []}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["items"] == []

    response = client.post(
        f"/tm/api/v1/cases/{ids['case']}/versions/1/script-links",
        json=payload, headers=headers)
    assert response.status_code == 201
    link_id = response.get_json()["id"]
    refused = client.delete(
        f"/tm/api/v1/cases/{ids['case']}/versions/1/script-links/{link_id}",
        headers=headers)
    assert refused.status_code == 400
    assert refused.get_json()["error"]["kind"] == "audit_reason_required"
    response = client.delete(
        f"/tm/api/v1/cases/{ids['case']}/versions/1/script-links/{link_id}",
        headers=headers, json={"reason": "test script link removal"})
    assert response.status_code == 200
    response = client.delete(
        f"/tm/api/v1/projects/{ids['project']}/repository-connections/{binding_id}",
        headers=headers)
    assert response.status_code == 200

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert openapi.status_code == 200
    document = openapi.get_json()
    assert "/repository-connections" in document["paths"]
    assert "/cases/{case_id}/versions/{version_number}/script-links" in document["paths"]
    assert "ScriptLinkInput" in document["components"]["schemas"]

    with app.app_context():
        readonly = _api_headers(read_only=True, name="repository-readonly")
    response = client.post("/tm/api/v1/repository-connections", json={
        "reason": "test configuration change",
        "name": "Forbidden", "repository_type": "github",
        "repository_url": "https://repo.example/x/y"}, headers=readonly)
    assert response.status_code == 403

def test_rest_api_locked_script_link_edit_copies_version(client, app):
    """API writes to locked content copy the version like browser edits."""
    ids = _repository_world(app)
    with app.app_context():
        project = db.session.get(TMProject, ids["project"])
        case = db.session.get(TMTestCase, ids["case"])
        version = db.session.get(TMTestCaseVersion, ids["version"])
        create_script_link(
            project, case, version,
            {"connection_id": ids["connection"],
             "path": "tests/test_original.py", "ref_type": "branch",
             "ref_value": "main"}, "admin")
        db.session.commit()
    _lock_version_with_result(app, ids)
    with app.app_context():
        headers = _api_headers()

    url = f"/tm/api/v1/cases/{ids['case']}/versions/1/script-links"
    payload = {"connection_id": ids["connection"],
               "path": "tests/test_added.py", "ref_type": "branch",
               "ref_value": "main"}
    response = client.post(url, json=payload, headers=headers)
    assert response.status_code == 400
    assert "change note is required" in response.get_json()["error"]["message"]
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.current_version == 1

    payload["change_note"] = "update automation script"
    response = client.post(url, json=payload, headers=headers)
    assert response.status_code == 201
    body = response.get_json()
    assert body["copied_to_version"] == 2
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert case.current_version == 2
        new_version = case.version_row(2)
        new_paths = sorted(row.path for row in new_version.script_links)
        assert new_paths == ["tests/test_added.py", "tests/test_original.py"]
        assert new_version.change_note == "update automation script"
        old_paths = [row.path for row in TMCaseScriptLink.query.filter_by(
            version_id=ids["version"]).all()]
        assert old_paths == ["tests/test_original.py"]

    # PUT replacement on the now-unlocked current version does not copy.
    response = client.put(
        f"/tm/api/v1/cases/{ids['case']}/versions/2/script-links",
        json={"script_links": []}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["copied_to_version"] is None


def test_import_route_accepts_script_links_cell(client, app):
    """Browser CSV upload smoke test: the optional JSON column is accepted."""
    ids = _repository_world(app)
    login(client, "admin")
    cell = json.dumps([{"connection": "Main repo",
                        "path": "tests/test_uploaded.py",
                        "ref_type": "branch", "ref_value": "main"}],
                      separators=(",", ":"))
    csv_text = (
        "identifier,suite,title,steps,importance,execution_type,script_links\n"
        f",Regression,Uploaded case,open | shown,high,manual,\"{cell.replace(chr(34), chr(34) * 2)}\"\n")
    preview = client.post(f"/tm/projects/{ids['project']}/spec/import", data={
        "stage": "preview", "policy": "create",
        "csvfile": (io.BytesIO(csv_text.encode()), "cases.csv")},
        content_type="multipart/form-data")
    assert preview.status_code == 200
    assert b"Uploaded case" in preview.data
    assert b"script_links must be a JSON array" not in preview.data
