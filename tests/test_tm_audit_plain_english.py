"""Focused T57 audit-trail plain-English detail contracts."""

import csv
import io

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, Role, User, record_audit
from testorchestrator.tm.models import TMProject, TMProjectMember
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


def test_page_view_details_are_plain_english_and_keep_event_type(client, app):
    login(client, "admin")
    assert client.get("/system/audit").status_code == 200
    assert client.get("/system/users").status_code == 200

    with app.app_context():
        audit_row = AuditEvent.query.filter_by(event="page.audit") \
            .order_by(AuditEvent.id.desc()).first()
        users_row = AuditEvent.query.filter_by(event="page.users") \
            .order_by(AuditEvent.id.desc()).first()
        assert audit_row.detail == "admin viewed the audit page."
        assert users_row.detail == "admin opened user administration."
        assert "/system/audit" not in audit_row.detail
        assert audit_row.event == "page.audit"
        assert users_row.event == "page.users"


def test_audit_csv_carries_the_same_plain_english_detail(client, app):
    login(client, "admin")
    assert client.get("/system/audit").status_code == 200

    response = client.get("/system/audit/export?event=page.audit")
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(
        response.data.decode("utf-8-sig"))))
    page_rows = [row for row in rows if row["event_name"] == "page.audit"]
    assert page_rows
    assert page_rows[0]["message"] == "admin viewed the audit page."
    assert "/system/audit" not in page_rows[0]["message"]


def test_project_member_add_detail_names_member_project_and_role(client, app):
    with app.app_context():
        project = TMProject(code="SHOP", name="Webshop", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        manager = User.query.filter_by(username="test_manager").one()
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=manager.id,
            project_role="test_manager", added_by="admin"))
        tester2 = User(username="tester2", role=Role.TESTER, tm_access=True)
        tester2.set_password("TestPassword-12345")
        db.session.add(tester2)
        db.session.commit()
        project_id = project.id

    login(client, "test_manager")
    response = client.post(
        f"/tm/projects/{project_id}/members",
        data={"action": "add", "username": "tester2",
              "project_role": "tester",
              "reason": "test coverage membership"}, follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        row = AuditEvent.query.filter_by(event="tm.member.added") \
            .order_by(AuditEvent.id.desc()).first()
        assert row.detail == "tester2 added to project SHOP as Tester."


def test_machine_event_details_become_sentences_without_losing_identifiers(app):
    with app.app_context():
        record_audit("admin", "tm.case.created", "SHOP-TC-0001")
        row = AuditEvent.query.filter_by(event="tm.case.created") \
            .order_by(AuditEvent.id.desc()).first()
        assert row.event == "tm.case.created"
        assert row.detail == "admin created the test case: SHOP-TC-0001."
        assert "SHOP-TC-0001" in row.detail


def test_opaque_operational_identifiers_remain_leading_correlation_keys(app):
    execution_id = "5fb35a1f363b40d19a2dfc5464708363"
    with app.app_context():
        record_audit("system", "execution.result_received", execution_id)
        row = AuditEvent.query.filter_by(
            event="execution.result_received").order_by(
            AuditEvent.id.desc()).first()
        assert row.detail.startswith(execution_id)
        assert "system received an execution result" in row.detail
        assert row.detail.endswith(".")
