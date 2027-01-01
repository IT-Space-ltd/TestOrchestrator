import json

import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator.execution import GitBinding, OutboxEvent, Project
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from tests.conftest import login

scenarios("features/repository_sync.feature")


@pytest.fixture
def sync_flow(app, client):
    return {"app": app, "client": client, "response": None,
            "binding_id": "", "project_id": ""}


def _seed_binding(sync_flow, *, allowed):
    with sync_flow["app"].app_context():
        project = Project(name="Repository sync BDD")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(
            project_id=project.id, name="source",
            url="https://example.invalid/repository.git", ref="main")
        db.session.add(binding)
        db.session.flush()
        if allowed:
            user = User.query.filter_by(username="test_manager").one()
            user.set_assigned_projects([project.id])
        db.session.commit()
        sync_flow["binding_id"] = binding.id
        sync_flow["project_id"] = project.id
    response = login(sync_flow["client"], "test_manager")
    assert response.status_code == 200


@given("a test manager is signed in with access to a repository binding")
def manager_with_binding_access(sync_flow):
    _seed_binding(sync_flow, allowed=True)


@given("a test manager is signed in without access to a repository binding")
def manager_without_binding_access(sync_flow):
    _seed_binding(sync_flow, allowed=False)


@when("the operator requests repository synchronization")
def request_repository_sync(sync_flow):
    sync_flow["response"] = sync_flow["client"].post(
        f"/bindings/{sync_flow['binding_id']}/sync",
        follow_redirects=False)


@then("synchronization is queued durably for that binding")
def synchronization_is_queued(sync_flow):
    assert sync_flow["response"].status_code == 302
    with sync_flow["app"].app_context():
        event = OutboxEvent.query.filter_by(kind="git-sync").one()
        assert event.status == "pending"
        assert json.loads(event.payload_json) == {
            "binding_id": sync_flow["binding_id"]}


@then("the queue request is audited for the operator")
def queue_request_is_audited(sync_flow):
    with sync_flow["app"].app_context():
        row = AuditEvent.query.filter_by(
            event="binding.sync_queued").one()
        assert row.username == "test_manager"
        assert row.object_id == sync_flow["binding_id"]
        assert row.outcome == "success"


@then("the request is forbidden and no synchronization is queued")
def forbidden_request_queues_nothing(sync_flow):
    assert sync_flow["response"].status_code == 403
    with sync_flow["app"].app_context():
        assert OutboxEvent.query.filter_by(kind="git-sync").count() == 0
        assert AuditEvent.query.filter_by(
            event="binding.sync_queued").count() == 0


@when("the operator requests synchronization for an unknown binding")
def request_unknown_binding_sync(sync_flow):
    sync_flow["response"] = sync_flow["client"].post(
        "/bindings/binding-that-does-not-exist/sync",
        follow_redirects=False)


@then("the request is not found and no synchronization is queued")
def unknown_binding_queues_nothing(sync_flow):
    assert sync_flow["response"].status_code == 404
    with sync_flow["app"].app_context():
        assert OutboxEvent.query.filter_by(kind="git-sync").count() == 0
        assert AuditEvent.query.filter_by(
            event="binding.sync_queued").count() == 0
