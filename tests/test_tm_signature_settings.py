"""Project electronic-signature settings regressions (GX-SIG-04)."""

from datetime import timedelta

import pytest
from werkzeug.datastructures import MultiDict

from testorchestrator import modules
from testorchestrator.audit_foundation import expanded_changes
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, ElectronicSignature, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import (PROJECT_OPTIONS, TMMainStatus,
                                        TMProject, TMProjectMember,
                                        TMTestCase, TMTestCaseVersion, TMStep,
                                        utcnow)
from testorchestrator.tm.signatures import (SIGNABLE_ACTION_CHOICES,
                                            SIGNABLE_ACTIONS,
                                            SIGNATURE_OPTION_KEYS)
from tests.conftest import login

PASSWORD = "TestPassword-12345"
REASON = "compliance rollout for signatures"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        db.session.commit()
        modules.invalidate_cache()


def _token(username="admin", read_only=False):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="signature settings tests",
        token_hash=TMAPIToken.digest(secret), read_only=read_only,
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def project(app):
    with app.app_context():
        row = TMProject(code="SIGS", name="Signature settings",
                        owner="admin", created_by="admin")
        db.session.add(row)
        db.session.commit()
        return row.id


def _case(project, title="Signed case"):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      status=TMMainStatus.IN_REVIEW, created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title, summary="summary",
        author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    db.session.add(TMStep(version_id=version.id, order=0,
                          action="do", expected="done"))
    db.session.flush()
    return case, version


def _settings_form(enabled=(), reason=REASON):
    entries = []
    enabled = set(enabled)
    for action in SIGNABLE_ACTION_CHOICES:
        entries.append((f"sign_{action}", "0"))
        if action in enabled:
            entries.append((f"sign_{action}", "1"))
    entries.append(("reason", reason))
    return MultiDict(entries)


def _settings_url(project_id):
    return f"/tm/projects/{project_id}/settings/signatures"


def _api_settings_url(project_id):
    return f"/tm/api/v1/projects/{project_id}/settings/signatures"


def test_browser_settings_are_discoverable_labelled_reasoned_and_audited(
        client, app, project):
    login(client, "admin")

    settings = client.get(f"/tm/projects/{project}/settings")
    assert settings.status_code == 200
    settings_html = settings.get_data(as_text=True)
    assert "Electronic signatures" in settings_html
    assert _settings_url(project) in settings_html

    page = client.get(_settings_url(project))
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    for action in SIGNABLE_ACTION_CHOICES:
        assert SIGNABLE_ACTIONS[action]["label"] in html
        assert f'name="sign_{action}"' in html
    assert html.count('type="checkbox"') == len(SIGNABLE_ACTION_CHOICES)
    assert "Audit review completion" in html
    assert "Audit exception resolution" in html

    for reason in ("", "short"):
        response = client.post(
            _settings_url(project),
            data=_settings_form({"case_approval"}, reason=reason))
        assert response.status_code == 302
        with app.app_context():
            row = db.session.get(TMProject, project)
            assert row.opt_sign_case_approval is False
            assert AuditEvent.query.filter_by(
                event="tm.project.signature_settings").count() == 0

    response = client.post(
        _settings_url(project),
        data=_settings_form({"case_approval", "result_correction"}))
    assert response.status_code == 302
    with app.app_context():
        row = db.session.get(TMProject, project)
        assert row.opt_sign_case_approval is True
        assert row.opt_sign_result_correction is True
        assert row.opt_sign_requirement_approval is False
        event = AuditEvent.query.filter_by(
            event="tm.project.signature_settings").one()
        assert event.event_code == "settings.changed"
        assert event.reason == REASON
        assert event.object_type == "project"
        assert event.object_id == project
        assert event.project_id == project
        changes = {row["field"]: row for row in expanded_changes(event)}
        assert changes["opt_sign_case_approval"]["old"] is False
        assert changes["opt_sign_case_approval"]["new"] is True
        assert changes["opt_sign_result_correction"]["old"] is False
        assert changes["opt_sign_result_correction"]["new"] is True


def test_rest_settings_parity_reason_permissions_and_openapi(client, app, project):
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()
        admin_headers = _token("admin")
        tester_headers = _token("tester")
        outsider_headers = _token("test_manager")

    response = client.get(_api_settings_url(project), headers=admin_headers)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["project_id"] == project
    assert sorted(body["options"]) == sorted(SIGNABLE_ACTION_CHOICES)
    assert all(value is False for value in body["options"].values())
    labels = {row["action"]: row["label"] for row in body["actions"]}
    assert labels == {action: SIGNABLE_ACTIONS[action]["label"]
                      for action in SIGNABLE_ACTION_CHOICES}
    always = {row["action"] for row in body["always_required_actions"]}
    assert {"audit_review_completion", "audit_exception_resolution"} <= always

    assert client.get(_api_settings_url(project), headers=tester_headers) \
        .status_code == 403
    assert client.get(_api_settings_url(project), headers=outsider_headers) \
        .status_code == 404

    options = {action: action in {"case_approval", "result_correction"}
               for action in SIGNABLE_ACTION_CHOICES}
    response = client.put(_api_settings_url(project), headers=admin_headers,
                          json={"options": options})
    assert response.status_code == 400
    with app.app_context():
        assert db.session.get(TMProject, project).opt_sign_case_approval is False

    response = client.put(
        _api_settings_url(project), headers=tester_headers,
        json={"options": options, "reason": REASON})
    assert response.status_code == 403

    response = client.put(
        _api_settings_url(project), headers=admin_headers,
        json={"options": options, "reason": REASON})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["options"]["case_approval"] is True
    assert body["options"]["result_correction"] is True
    assert body["options"]["requirement_approval"] is False
    with app.app_context():
        row = db.session.get(TMProject, project)
        assert row.opt_sign_case_approval is True
        assert row.opt_sign_result_correction is True
        event = AuditEvent.query.filter_by(
            event="tm.api.project.signature_settings").one()
        assert event.event_code == "settings.changed"
        assert event.reason == REASON
        changes = {row["field"]: row for row in expanded_changes(event)}
        assert changes["opt_sign_case_approval"]["new"] is True

    incomplete = dict(options)
    incomplete.pop("case_approval")
    response = client.put(
        _api_settings_url(project), headers=admin_headers,
        json={"options": incomplete, "reason": REASON})
    assert response.status_code == 400

    openapi = client.get("/tm/api/v1/openapi.json", headers=admin_headers)
    assert openapi.status_code == 200
    operation = openapi.get_json()["paths"][
        "/projects/{project_id}/settings/signatures"]["put"]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert "options" in schema["required"]
    assert "reason" in schema["required"]
    assert "case_approval" in schema["properties"]["options"]["properties"]

    login(client, "tester")
    assert client.get(_settings_url(project)).status_code == 403
    login(client, "test_manager")
    assert client.get(_settings_url(project)).status_code == 404


def test_generic_project_edit_and_project_patch_cannot_bypass_reason(
        client, app, project):
    login(client, "admin")
    page = client.get(f"/tm/projects/{project}/edit")
    assert page.status_code == 200
    assert 'name="optform_opt_sign_' not in page.get_data(as_text=True)

    entries = [
        ("name", "Signature settings"), ("code", "SIGS"),
        ("description", ""), ("visibility", "private"),
        ("issue_tracker_connection_id", ""), ("start_date", ""),
        ("end_date", ""), ("optform_tester_assigned", "0"),
    ]
    for key, _label in PROJECT_OPTIONS:
        if key in SIGNATURE_OPTION_KEYS:
            continue
        entries.append((f"optform_{key}", "0"))
    entries.extend([
        ("optform_opt_sign_case_approval", "0"),
        ("optform_opt_sign_case_approval", "1"),
    ])
    response = client.post(f"/tm/projects/{project}/edit",
                           data=MultiDict(entries))
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMProject, project).opt_sign_case_approval is False
        headers = _token("admin")

    response = client.patch(
        f"/tm/api/v1/projects/{project}", headers=headers,
        json={"opt_sign_case_approval": True, "reason": REASON})
    assert response.status_code == 400
    assert "settings/signatures" in response.get_json()["error"]["message"]
    with app.app_context():
        assert db.session.get(TMProject, project).opt_sign_case_approval is False


def test_default_off_allows_unsigned_and_enabled_setting_enforces_signature(
        client, app, project):
    login(client, "admin")
    with app.app_context():
        project_row = db.session.get(TMProject, project)
        first, _version = _case(project_row, "Unsigned default approval")
        db.session.commit()
        first_id = first.id

    response = client.post(
        f"/tm/projects/{project}/cases/{first_id}/transition",
        data={"action": "approve", "comment": "approval",
              "reason": "default unsigned approval"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, first_id).status == TMMainStatus.APPROVED
        assert ElectronicSignature.query.count() == 0

    with app.app_context():
        project_row = db.session.get(TMProject, project)
        second, _version = _case(project_row, "Configured signed approval")
        db.session.commit()
        second_id = second.id

    response = client.post(
        _settings_url(project), data=_settings_form({"case_approval"}))
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMProject, project).opt_sign_case_approval is True

    response = client.post(
        f"/tm/projects/{project}/cases/{second_id}/transition",
        data={"action": "approve", "comment": "approval",
              "reason": "configured signed approval"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, second_id).status == TMMainStatus.IN_REVIEW
        assert ElectronicSignature.query.count() == 0
        assert AuditEvent.query.filter_by(
            event="audit.signature_failed").count() == 1

    response = client.post(
        f"/tm/projects/{project}/cases/{second_id}/transition",
        data={"action": "approve", "comment": "approval",
              "reason": "configured signed approval",
              "signature_password": PASSWORD,
              "signature_comment": "approval witnessed"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMTestCase, second_id).status == TMMainStatus.APPROVED
        signature = ElectronicSignature.query.one()
        assert signature.action == "case_approval"
        assert signature.meaning == "Approved"
        assert signature.comment == "approval witnessed"
