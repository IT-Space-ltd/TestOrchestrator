import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator.execution import Runner
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent
from testorchestrator.secrets_store import read_secret, store_secret
from tests.conftest import login

scenarios("features/execution_target_audit_reasons.feature")

WORKER_REASON = "worker credential rotation approved"
HOSTKEY_REASON = "host key verified out of band"


@pytest.fixture
def target_flow(app, client):
    return {"app": app, "client": client, "runner_id": None,
            "response": None, "page": ""}


def _infrastructure_page(state):
    response = state["client"].get("/system/infrastructure")
    assert response.status_code == 200
    state["page"] = response.get_data(as_text=True)
    return state["page"]


@given("an administrator is signed in for target administration")
def administrator_signed_in(target_flow):
    response = login(target_flow["client"], "admin")
    assert response.status_code == 200


@given("a Buildbot worker target exists with a current password")
def buildbot_worker_target(target_flow):
    app = target_flow["app"]
    with app.app_context():
        runner = Runner(
            name="bdd-bb-worker", target_type="buildbot-worker",
            connection_mode="remote", os_arch="windows/amd64",
            bb_worker_name="bbw-bdd-audit",
            bb_credential_ref="buildbot-worker-bbw-bdd-audit")
        db.session.add(runner)
        db.session.flush()
        target_flow["runner_id"] = runner.id
        db.session.commit()
        store_secret(app, runner.bb_credential_ref, "buildbot",
                     "old-worker-password", internal=True)
    page = _infrastructure_page(target_flow)
    assert "Issue Buildbot worker password" in page
    assert 'name="reason"' in page
    assert "at least 10 characters" in page


@given("an SSH target is awaiting approval of its displayed host key")
def ssh_target_waiting(target_flow):
    with target_flow["app"].app_context():
        runner = Runner(
            name="bdd-ssh-target", target_type="ssh",
            connection_mode="remote", os_arch="linux/amd64",
            ssh_host="192.0.2.20", ssh_port=22, ssh_username="operator",
            ssh_credential_ref="ssh-bdd-audit",
            check_status="unverified", check_error="SHA256:Displayed")
        db.session.add(runner)
        db.session.flush()
        target_flow["runner_id"] = runner.id
        db.session.commit()
    page = _infrastructure_page(target_flow)
    assert "Approve SSH host key" in page
    assert 'name="reason"' in page
    assert "SHA256:Displayed" in page


@given("the current host-key probe returns the displayed fingerprint")
def host_key_probe_matches(monkeypatch):
    import testorchestrator.ssh_check as ssh_check
    monkeypatch.setattr(
        ssh_check, "probe_host_key",
        lambda host, port: ("ssh-ed25519", "SHA256:Displayed"))


@when("the administrator reissues the worker password with a valid reason")
def reissue_worker_password(target_flow):
    response = target_flow["client"].post(
        f"/system/infrastructure/runners/{target_flow['runner_id']}/issue-bb-secret",
        data={"reason": WORKER_REASON}, follow_redirects=True)
    target_flow["response"] = response
    target_flow["page"] = response.get_data(as_text=True)
    assert response.status_code == 200


@when("the administrator approves the displayed host key with a valid reason")
def approve_host_key(target_flow):
    response = target_flow["client"].post(
        f"/system/infrastructure/runners/{target_flow['runner_id']}/approve-hostkey",
        data={"fingerprint": "SHA256:Displayed", "reason": HOSTKEY_REASON},
        follow_redirects=True)
    target_flow["response"] = response
    target_flow["page"] = response.get_data(as_text=True)
    assert response.status_code == 200


@when("the administrator reissues the worker password without a reason")
def reissue_worker_password_without_reason(target_flow):
    response = target_flow["client"].post(
        f"/system/infrastructure/runners/{target_flow['runner_id']}/issue-bb-secret",
        data={}, follow_redirects=True)
    target_flow["response"] = response


@when("the administrator approves the displayed host key with a blank reason")
def approve_host_key_blank_reason(target_flow):
    response = target_flow["client"].post(
        f"/system/infrastructure/runners/{target_flow['runner_id']}/approve-hostkey",
        data={"fingerprint": "SHA256:Displayed", "reason": "   "},
        follow_redirects=True)
    target_flow["response"] = response


@then("the replacement password is shown once and stored encrypted")
def replacement_password_shown_once(target_flow):
    page = target_flow["page"]
    assert "Buildbot worker password reissued" in page
    assert "Worker password" in page
    assert "old-worker-password" not in page
    with target_flow["app"].app_context():
        runner = db.session.get(Runner, target_flow["runner_id"])
        replacement = read_secret(target_flow["app"], runner.bb_credential_ref)
        assert replacement != "old-worker-password"
        assert replacement in page


@then("the password reissue audit record carries the submitted reason")
def password_audit_carries_reason(target_flow):
    with target_flow["app"].app_context():
        audit = AuditEvent.query.filter_by(
            event="runner.bb_secret_issued").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.reason == WORKER_REASON
        assert audit.event_code == "settings.secret_changed"


@then("the displayed fingerprint is pinned")
def displayed_fingerprint_pinned(target_flow):
    with target_flow["app"].app_context():
        runner = db.session.get(Runner, target_flow["runner_id"])
        assert runner.ssh_host_key_alg == "ssh-ed25519"
        assert runner.ssh_host_key_fingerprint == "SHA256:Displayed"
        assert runner.check_status == ""


@then("the host-key approval audit record carries the submitted reason")
def hostkey_audit_carries_reason(target_flow):
    with target_flow["app"].app_context():
        audit = AuditEvent.query.filter_by(
            event="runner.hostkey_approved").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.reason == HOSTKEY_REASON


@then("the request is refused and the current password remains valid")
def missing_reason_refused_password(target_flow):
    assert target_flow["response"].status_code == 400
    with target_flow["app"].app_context():
        runner = db.session.get(Runner, target_flow["runner_id"])
        assert read_secret(target_flow["app"], runner.bb_credential_ref) == \
            "old-worker-password"


@then("the request is refused and no fingerprint is pinned")
def blank_reason_refused_hostkey(target_flow):
    assert target_flow["response"].status_code == 400
    with target_flow["app"].app_context():
        runner = db.session.get(Runner, target_flow["runner_id"])
        assert runner.ssh_host_key_fingerprint == ""
