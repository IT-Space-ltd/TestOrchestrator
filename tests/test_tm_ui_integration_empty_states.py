"""Honest empty-state regressions for integration binding pages (T72)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.ers_models import (SOURCE_GENERIC_REST,
                                            TMRequirementSourceConnection)
from testorchestrator.tm.issue_models import (TRACKER_LINK_ONLY,
                                              TMIssueTrackerConnection,
                                              TMIssueTrackerProjectMapping)
from testorchestrator.tm.models import (TMProject, TMProjectMember,
                                        TMRequirementSpecification)
from testorchestrator.tm.repo_models import (REPO_GITHUB,
                                             TMRepositoryConnection,
                                             TMRepositoryProjectBinding)
from tests.conftest import login

ADMIN = "admin"
TEST_MANAGER = "test_manager"
PROJECT_KEY = "project"
SPEC_KEY = "spec"
NO_ISSUE_CONNECTIONS = "No issue tracker connections yet"
CONNECTION_SELECT = '<select id="connection_id"'
ISSUE_SETTINGS_LINK = 'href="/tm/settings/issue-trackers"'
SAVE_MAPPING_ACTION = 'name="action" value="save"'
ERS_BIND_CONTROL = 'id="ers-bind-connection"'
ERS_SETTINGS_LINK = 'href="/tm/settings/requirement-sources"'
REPOSITORY_SETTINGS_LINK = 'href="/tm/settings/repositories"'
BIND_ACTION = 'name="action" value="bind"'
NO_REPOSITORY_CONNECTIONS = "No repository connections yet"
TM_PROJECTS_PATH = "/tm/projects/"
EMPTY_MAPPING_JSON = "{}"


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
def world(app):
    with app.app_context():
        project = TMProject(code="IES", name="Integration empty states",
                            owner=ADMIN, created_by=ADMIN)
        db.session.add(project)
        db.session.flush()
        manager = User.query.filter_by(username=TEST_MANAGER).one()
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=manager.id, added_by=ADMIN))
        spec = TMRequirementSpecification(
            project_id=project.id, title="Integration requirements",
            created_by=ADMIN)
        db.session.add(spec)
        db.session.commit()
        return {PROJECT_KEY: project.id, SPEC_KEY: spec.id}


def _issue_mapping_path(project_id):
    return f"{TM_PROJECTS_PATH}{project_id}/issue-tracker/mapping"


def _issue_mapping_page(client, project_id):
    response = client.get(_issue_mapping_path(project_id))
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _add_issue_connection(app, *, active=True, name="Tracker"):
    with app.app_context():
        connection = TMIssueTrackerConnection(
            name=name, tracker_type=TRACKER_LINK_ONLY,
            base_url="https://tracker.example",
            issue_url_template="/browse/{issue_id}",
            field_mapping_json=EMPTY_MAPPING_JSON, active=active, created_by=ADMIN)
        db.session.add(connection)
        db.session.commit()
        return connection.id


def test_issue_mapping_no_connections_guides_without_dead_required_select(
        client, world):
    project_id = world[PROJECT_KEY]
    login(client, ADMIN)
    html = _issue_mapping_page(client, project_id)

    assert NO_ISSUE_CONNECTIONS in html
    assert "No issue tracker connections exist yet, so there is no adapter capability" in html
    assert "A reusable issue tracker connection must be created centrally" in html
    assert ISSUE_SETTINGS_LINK in html
    assert "Open issue tracker administration" in html
    assert CONNECTION_SELECT not in html
    assert SAVE_MAPPING_ACTION not in html

    login(client, TEST_MANAGER)
    html = _issue_mapping_page(client, project_id)
    assert NO_ISSUE_CONNECTIONS in html
    assert "Ask a system administrator to create or activate a connection" in html
    assert ISSUE_SETTINGS_LINK not in html
    assert CONNECTION_SELECT not in html


def test_issue_mapping_inactive_only_is_distinct_from_no_connections(
        client, app, world):
    _add_issue_connection(app, active=False, name="Inactive tracker")
    login(client, ADMIN)

    html = _issue_mapping_page(client, world[PROJECT_KEY])

    assert "No active issue tracker connections" in html
    assert "Issue tracker connections exist, but every one is inactive" in html
    assert "none are active, so there is no adapter capability" in html
    assert NO_ISSUE_CONNECTIONS not in html
    assert CONNECTION_SELECT not in html
    assert SAVE_MAPPING_ACTION not in html


def test_issue_mapping_active_connection_binds_end_to_end(
        client, app, world):
    project_id = world[PROJECT_KEY]
    connection_id = _add_issue_connection(
        app, active=True, name="Bindable tracker")
    login(client, TEST_MANAGER)

    html = _issue_mapping_page(client, project_id)
    assert CONNECTION_SELECT in html
    assert "Bindable tracker — Link only" in html
    assert NO_ISSUE_CONNECTIONS not in html

    response = client.post(
        _issue_mapping_path(project_id), data={
            "action": "save", "connection_id": connection_id,
            "tracker_project": "", "issue_type": "",
            "field_mapping_json": EMPTY_MAPPING_JSON,
            "reason": "tracker binding review"}, follow_redirects=True)
    assert response.status_code == 200
    assert "Issue tracker connection binding saved." in response.get_data(as_text=True)
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        assert project.issue_tracker_connection_id == connection_id
        mapping = TMIssueTrackerProjectMapping.query.filter_by(
            project_id=project_id).one()
        assert mapping.connection_id == connection_id


def _add_requirement_source_connection(app, *, active=True,
                                       name="Requirements service"):
    with app.app_context():
        connection = TMRequirementSourceConnection(
            name=name, source_type=SOURCE_GENERIC_REST,
            base_url="https://requirements.example",
            list_url_template="/requirements?query={query}",
            field_mapping_json=EMPTY_MAPPING_JSON, active=active, created_by=ADMIN)
        db.session.add(connection)
        db.session.commit()
        return connection.id


def _requirement_sources_page(client, world):
    response = client.get(
        f"{TM_PROJECTS_PATH}{world[PROJECT_KEY]}/requirements/specifications/"
        f"{world[SPEC_KEY]}/sources")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def test_requirement_source_binding_empty_states_are_explicit_and_role_aware(
        client, app, world):
    login(client, ADMIN)
    html = _requirement_sources_page(client, world)
    assert "No requirement source connections yet" in html
    assert ERS_SETTINGS_LINK in html
    assert "Open requirement source administration" in html
    assert ERS_BIND_CONTROL not in html

    login(client, TEST_MANAGER)
    html = _requirement_sources_page(client, world)
    assert "Ask a system administrator to create or activate a requirement source connection" in html
    assert ERS_SETTINGS_LINK not in html

    inactive_name = "Inactive requirements service"
    _add_requirement_source_connection(
        app, active=False, name=inactive_name)
    login(client, ADMIN)
    html = _requirement_sources_page(client, world)
    assert "No active requirement source connections" in html
    assert "Requirement source connections exist, but every one is inactive" in html
    assert "No requirement source connections yet" not in html
    assert ERS_BIND_CONTROL not in html

    _add_requirement_source_connection(
        app, active=True, name="Active requirements service")
    html = _requirement_sources_page(client, world)
    assert ERS_BIND_CONTROL in html
    assert "Active requirements service — Generic REST" in html
    assert inactive_name not in html


def _add_repository_connection(app, *, active=True, name="Repository"):
    with app.app_context():
        connection = TMRepositoryConnection(
            name=name, repository_type=REPO_GITHUB,
            repository_url="https://repo.example/acme/project",
            default_ref="main", active=active, created_by=ADMIN)
        db.session.add(connection)
        db.session.commit()
        return connection.id


def _repository_page(client, project_id):
    response = client.get(f"{TM_PROJECTS_PATH}{project_id}/repository-connections")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def test_repository_binding_empty_states_cover_none_inactive_and_all_bound(
        client, app, world):
    project_id = world[PROJECT_KEY]
    login(client, ADMIN)
    html = _repository_page(client, project_id)
    assert NO_REPOSITORY_CONNECTIONS in html
    assert REPOSITORY_SETTINGS_LINK in html
    assert "Open repository administration" in html
    assert BIND_ACTION not in html

    login(client, TEST_MANAGER)
    html = _repository_page(client, project_id)
    assert "Ask a system administrator to create or activate a repository connection" in html
    assert REPOSITORY_SETTINGS_LINK not in html
    login(client, ADMIN)

    inactive_id = _add_repository_connection(
        app, active=False, name="Inactive repository")
    html = _repository_page(client, project_id)
    assert "No active repository connections" in html
    assert "Repository connections exist, but every one is inactive" in html
    assert NO_REPOSITORY_CONNECTIONS not in html

    active_id = _add_repository_connection(
        app, active=True, name="Bound repository")
    with app.app_context():
        db.session.add(TMRepositoryProjectBinding(
            project_id=project_id, connection_id=active_id,
            created_by=ADMIN))
        db.session.commit()
    html = _repository_page(client, project_id)
    assert "All active repository connections are already bound" in html
    assert "Bound repository" in html
    assert BIND_ACTION not in html

    with app.app_context():
        binding = TMRepositoryProjectBinding.query.filter_by(
            project_id=project_id, connection_id=active_id).one()
        db.session.delete(binding)
        inactive = db.session.get(TMRepositoryConnection, inactive_id)
        inactive.active = True
        db.session.commit()
    html = _repository_page(client, project_id)
    assert BIND_ACTION in html
    assert "Inactive repository — GitHub" in html


def test_xml_import_has_no_global_connection_dependency(client, world):
    login(client, ADMIN)
    response = client.get(f"{TM_PROJECTS_PATH}{world[PROJECT_KEY]}/xml-exchange")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert 'id="xmlfile"' in html
    assert '<select id="mapping_profile_id" name="mapping_profile_id">' in html
    assert '<option value="">canonical Arktos Drumlin XML</option>' in html
    assert "Manage mapping profiles" in html
    assert 'name="connection_id"' not in html
    assert "Choose a connection" not in html
