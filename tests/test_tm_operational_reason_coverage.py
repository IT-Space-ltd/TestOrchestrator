"""Focused mandatory-reason coverage for operational administration forms."""

import json
import re

import pytest

from testorchestrator import audit_foundation as foundation
from testorchestrator import modules
from testorchestrator import settings as settings_mod
from testorchestrator.audit_foundation import expanded_changes
from testorchestrator.execution import Execution, ExecutionState, Project
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.system import routes as system_routes
from tests.conftest import login

REASON = "documented operational change"
REASON_2 = "second documented operational change"
REASON_ERROR = b"at least 10 characters"


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _post_missing_blank_short(client, path, base_data):
    for reason in (None, "   ", "short"):
        data = dict(base_data)
        if reason is None:
            data.pop("reason", None)
        else:
            data["reason"] = reason
        response = client.post(path, data=data, follow_redirects=True)
        assert response.status_code == 200
        assert REASON_ERROR in response.data


def _break_audit_allocation(monkeypatch):
    def fail_allocation():
        raise RuntimeError("forced audit sequence failure")

    monkeypatch.setattr(foundation, "allocate_sequence", fail_allocation)


def _changes_by_field(audit_row):
    return {item["field"]: item for item in expanded_changes(audit_row)}


def _enable_tm(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "admin")
        modules.invalidate_cache()


def _tester_id(app):
    with app.app_context():
        return User.query.filter_by(username="tester").one().id


def _managed_status(units, *, managed=True, config_valid=True):
    return {
        "managed": managed,
        "scope": "user",
        "config_valid": config_valid,
        "services": [{"unit": unit, "state": "active"} for unit in units],
    }


def _restart_control(monkeypatch, tmp_path, *, units=("u1.service",),
                     scope="user", launch_result="helper.service"):
    monkeypatch.setattr(system_routes, "_service_status",
                        lambda: _managed_status(list(units)))
    monkeypatch.setattr(system_routes, "_active_work_count", lambda: 0)
    monkeypatch.setattr(system_routes, "_managed_config", lambda: {
        "units": list(units), "scope": scope, "valid": True})
    monkeypatch.setattr(system_routes, "_unit_invocations",
                        lambda unit_names, unit_scope: {
                            unit: "100" for unit in unit_names})
    marker = tmp_path / "restart-request.json"
    monkeypatch.setattr(system_routes, "_restart_marker", lambda: marker)
    launches = []

    def fake_launch(helper_path, launch_scope):
        launches.append((helper_path, launch_scope))
        return launch_result

    monkeypatch.setattr(system_routes, "_launch_restart_helper", fake_launch)
    return marker, launches


def _restart_post_data(reason=REASON):
    return {"reason": reason}


def test_operational_pages_render_reason_controls_and_non_admin_is_denied(
        app, client):
    login(client, "tester")
    assert client.get("/system/health").status_code == 403
    assert client.get("/system/modules").status_code == 403
    assert client.get("/system/users/1/access").status_code == 403
    for path in (
            "/system/alarm-settings",
            "/system/time-monitoring",
            "/system/services/restart",
            "/system/modules/tm/toggle",
            "/system/users/1/tm-settings"):
        assert client.post(path, data={}).status_code == 403

    login(client, "admin")
    health = client.get("/system/health")
    assert health.status_code == 200
    assert b"Save alarm settings" in health.data
    assert b"Save clock monitoring" in health.data
    assert b"Restart services" in health.data
    for action in ("/system/alarm-settings", "/system/time-monitoring",
                   "/system/services/restart"):
        pattern = (rb'action="' + action.encode() +
                   rb'"[\s\S]{0,5000}?name="reason"')
        assert re.search(pattern, health.data), action

    modules_page = client.get("/system/modules")
    assert modules_page.status_code == 200
    assert b"Reason for module change" in modules_page.data
    assert b'name="reason"' in modules_page.data

    _enable_tm(app)
    access = client.get(f"/system/users/{_tester_id(app)}/access")
    assert access.status_code == 200
    assert b"Save Arktos Cryosphere settings" in access.data
    assert b'name="reason"' in access.data


def test_alarm_settings_reason_validation_boundaries_persistence_and_audit(
        app, client):
    login(client, "admin")
    base = {
        "acknowledgement_period_hours": "12",
        "external_seal_unreachable_hours": "18",
        "log_storage_threshold_percent": "80",
        "unreviewed_audit_age_days": "45",
    }
    _post_missing_blank_short(client, "/system/alarm-settings", base)
    with app.app_context():
        assert settings_mod.get("alarm_acknowledgement_period_hours") == 24.0
        assert settings_mod.get("alarm_external_seal_unreachable_hours") == 24.0
        assert settings_mod.get("alarm_log_storage_threshold_percent") == 90.0
        assert settings_mod.get("alarm_unreviewed_audit_age_days") == 35.0
        assert AuditEvent.query.filter_by(event="settings.alarms").count() == 0

    invalid_posts = (
        {"acknowledgement_period_hours": "0"},
        {"external_seal_unreachable_hours": "721"},
        {"log_storage_threshold_percent": "49.9"},
        {"log_storage_threshold_percent": "100"},
        {"unreviewed_audit_age_days": "not-a-number"},
    )
    for override in invalid_posts:
        response = client.post("/system/alarm-settings", data={
            **base, **override, "reason": REASON}, follow_redirects=True)
        assert response.status_code == 200
    with app.app_context():
        assert settings_mod.get("alarm_acknowledgement_period_hours") == 24.0
        assert settings_mod.get("alarm_external_seal_unreachable_hours") == 24.0
        assert settings_mod.get("alarm_log_storage_threshold_percent") == 90.0
        assert settings_mod.get("alarm_unreviewed_audit_age_days") == 35.0
        assert AuditEvent.query.filter_by(event="settings.alarms").count() == 0

    response = client.post("/system/alarm-settings", data={
        **base, "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Alarm settings saved" in response.data
    with app.app_context():
        assert settings_mod.get("alarm_acknowledgement_period_hours") == 12.0
        assert settings_mod.get("alarm_external_seal_unreachable_hours") == 18.0
        assert settings_mod.get("alarm_log_storage_threshold_percent") == 80.0
        assert settings_mod.get("alarm_unreviewed_audit_age_days") == 45.0
        assert settings_mod.get("audit_review_alarm_age_days") == 45.0
        audit = AuditEvent.query.filter_by(event="settings.alarms").one()
        assert audit.event_code == "settings.changed"
        assert audit.object_type == "alarm_configuration"
        assert audit.object_id == "system-alarms"
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["acknowledgement_period_hours"]["old"] == 24.0
        assert changes["acknowledgement_period_hours"]["new"] == 12.0
        assert changes["log_storage_threshold_percent"]["new"] == 80.0
        assert changes["unreviewed_audit_age_days"]["new"] == 45.0


def test_alarm_settings_audit_failure_rolls_back_all_settings(
        app, client, monkeypatch):
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    response = client.post("/system/alarm-settings", data={
        "acknowledgement_period_hours": "12",
        "external_seal_unreachable_hours": "18",
        "log_storage_threshold_percent": "80",
        "unreviewed_audit_age_days": "45",
        "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"audit record could not be written" in response.data
    with app.app_context():
        assert settings_mod.get("alarm_acknowledgement_period_hours") == 24.0
        assert settings_mod.get("alarm_external_seal_unreachable_hours") == 24.0
        assert settings_mod.get("alarm_log_storage_threshold_percent") == 90.0
        assert settings_mod.get("alarm_unreviewed_audit_age_days") == 35.0
        assert settings_mod.get("audit_review_alarm_age_days") == 35.0
        assert AuditEvent.query.filter_by(event="settings.alarms").count() == 0


def test_time_monitoring_reason_validation_boundaries_persistence_and_audit(
        app, client):
    login(client, "admin")
    base = {"time_source": "ntp.example.com:124",
            "drift_threshold_seconds": "2.5"}
    _post_missing_blank_short(client, "/system/time-monitoring", base)
    with app.app_context():
        assert settings_mod.get("time_monitor_source") == ""
        assert settings_mod.get("time_drift_threshold_seconds") == 5.0
        assert AuditEvent.query.filter_by(event="settings.time").count() == 0

    invalid_posts = (
        {"time_source": "https://ntp.example.com/path"},
        {"time_source": "ntp.example.com:not-a-port"},
        {"drift_threshold_seconds": "0"},
        {"drift_threshold_seconds": "86401"},
        {"drift_threshold_seconds": "not-a-number"},
    )
    for override in invalid_posts:
        response = client.post("/system/time-monitoring", data={
            **base, **override, "reason": REASON}, follow_redirects=True)
        assert response.status_code == 200
    with app.app_context():
        assert settings_mod.get("time_monitor_source") == ""
        assert settings_mod.get("time_drift_threshold_seconds") == 5.0
        assert AuditEvent.query.filter_by(event="settings.time").count() == 0

    response = client.post("/system/time-monitoring", data={
        **base, "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Time monitoring configuration saved" in response.data
    with app.app_context():
        assert settings_mod.get("time_monitor_source") == "ntp.example.com:124"
        assert settings_mod.get("time_drift_threshold_seconds") == 2.5
        audit = AuditEvent.query.filter_by(event="settings.time").one()
        assert audit.event_code == "settings.changed"
        assert audit.object_type == "time_configuration"
        assert audit.object_id == "clock-drift"
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["time_source"]["old"] == ""
        assert changes["time_source"]["new"] == "ntp.example.com:124"
        assert changes["drift_threshold_seconds"]["old"] == 5.0
        assert changes["drift_threshold_seconds"]["new"] == 2.5

    disabled = client.post("/system/time-monitoring", data={
        "time_source": "", "drift_threshold_seconds": "5",
        "reason": REASON_2}, follow_redirects=True)
    assert disabled.status_code == 200
    with app.app_context():
        assert settings_mod.get("time_monitor_source") == ""
        latest = AuditEvent.query.filter_by(event="settings.time").order_by(
            AuditEvent.id.desc()).first()
        assert latest.reason == REASON_2


def test_time_monitoring_audit_failure_rolls_back_configuration(
        app, client, monkeypatch):
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    response = client.post("/system/time-monitoring", data={
        "time_source": "ntp.example.com:124",
        "drift_threshold_seconds": "2.5",
        "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"audit record could not be written" in response.data
    with app.app_context():
        assert settings_mod.get("time_monitor_source") == ""
        assert settings_mod.get("time_drift_threshold_seconds") == 5.0
        assert AuditEvent.query.filter_by(event="settings.time").count() == 0


def test_module_toggle_reason_validation_persistence_and_audit_content(
        app, client):
    login(client, "admin")
    _post_missing_blank_short(client, "/system/modules/tm/toggle",
                              {"enable": "1"})
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is False
        assert AuditEvent.query.filter_by(
            event="module.tm.toggled").count() == 0

    response = client.post("/system/modules/tm/toggle", data={
        "enable": "1", "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"module switched on" in response.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is True
        audit = AuditEvent.query.filter_by(event="module.tm.toggled").one()
        assert audit.event_code == "settings.module_switched"
        assert audit.object_type == "module"
        assert audit.object_id == "tm"
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["enabled"]["old"] is False
        assert changes["enabled"]["new"] is True


def test_module_toggle_noop_unknown_last_module_and_value_error_boundaries(
        app, client):
    login(client, "admin")
    noop = client.post("/system/modules/tm/toggle", data={"enable": "0"},
                       follow_redirects=True)
    assert noop.status_code == 200
    assert b"No change" in noop.data
    assert client.post("/system/modules/not-a-module/toggle", data={
        "enable": "1", "reason": REASON}).status_code == 404

    refused = client.post("/system/modules/to/toggle", data={
        "enable": "0", "reason": REASON}, follow_redirects=True)
    assert refused.status_code == 200
    assert b"last active module" in refused.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True


def test_module_toggle_active_execution_choice_and_cancel_branch(app, client):
    with app.app_context():
        project = Project(id="module-project", name="Module Project")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.QUEUED)
        db.session.add(execution)
        db.session.commit()
        execution_id = execution.id
    login(client, "admin")

    last_module = client.post("/system/modules/to/toggle", data={
        "enable": "0", "active_runs": "cancel", "reason": REASON},
        follow_redirects=True)
    assert last_module.status_code == 200
    assert b"last active module" in last_module.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True
        assert db.session.get(Execution, execution_id).state == (
            ExecutionState.QUEUED)
        assert AuditEvent.query.filter_by(
            event="module.to.cancel_runs").count() == 0

    _enable_tm(app)
    missing_choice = client.post("/system/modules/to/toggle", data={
        "enable": "0", "reason": REASON}, follow_redirects=True)
    assert missing_choice.status_code == 200
    assert b"choose explicitly" in missing_choice.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True
        assert db.session.get(Execution, execution_id).state == (
            ExecutionState.QUEUED)

    cancel = client.post("/system/modules/to/toggle", data={
        "enable": "0", "active_runs": "cancel", "reason": REASON_2},
        follow_redirects=True)
    assert cancel.status_code == 200
    assert b"module switched off" in cancel.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is False
        assert db.session.get(Execution, execution_id).state == (
            ExecutionState.CANCELED)
        cancellation = AuditEvent.query.filter_by(
            event="module.to.cancel_runs").one()
        assert cancellation.reason == REASON_2
        assert cancellation.event_code == "system.operation"
        assert cancellation.object_type == "execution"
        assert cancellation.object_id == execution_id
        cancellation_changes = _changes_by_field(cancellation)
        assert cancellation_changes["state"]["old"] == "queued"
        assert cancellation_changes["state"]["new"] == "canceled"
        toggle = AuditEvent.query.filter_by(event="module.to.toggled").one()
        assert toggle.reason == REASON_2


def test_module_toggle_audit_failure_rolls_back_state_change(
        app, client, monkeypatch):
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    response = client.post("/system/modules/tm/toggle", data={
        "enable": "1", "reason": REASON})
    assert response.status_code == 500
    assert b"audit record could not be written" in response.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TM) is False
        assert AuditEvent.query.filter_by(
            event="module.tm.toggled").count() == 0


def test_module_toggle_audit_failure_after_cancellation_rolls_back_executions(
        app, client, monkeypatch):
    with app.app_context():
        project = Project(id="module-rollback-project",
                          name="Module Rollback Project")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.QUEUED)
        db.session.add(execution)
        db.session.commit()
        execution_id = execution.id
    _enable_tm(app)
    login(client, "admin")
    real_allocate = foundation.allocate_sequence
    allocations = {"count": 0}

    def fail_second_allocation():
        allocations["count"] += 1
        if allocations["count"] == 1:
            return real_allocate()
        raise RuntimeError("forced toggle audit sequence failure")

    monkeypatch.setattr(foundation, "allocate_sequence",
                        fail_second_allocation)
    response = client.post("/system/modules/to/toggle", data={
        "enable": "0", "active_runs": "cancel", "reason": REASON})
    assert response.status_code == 500
    assert b"audit record could not be written" in response.data
    with app.app_context():
        modules.invalidate_cache()
        assert modules.is_enabled(modules.MODULE_TO) is True
        assert db.session.get(Execution, execution_id).state == (
            ExecutionState.QUEUED)
        assert AuditEvent.query.filter_by(
            event="module.to.cancel_runs").count() == 0
        assert AuditEvent.query.filter_by(
            event="module.to.toggled").count() == 0


def test_user_tm_settings_reason_validation_persistence_and_audit_content(
        app, client):
    _enable_tm(app)
    login(client, "admin")
    user_id = _tester_id(app)
    path = f"/system/users/{user_id}/tm-settings"
    base = {
        "tm_access": "1",
        "to_access": "1",
        "tm_role": "test_designer",
        "default_workspace": "tm",
        "notify_assignments": "none",
    }
    _post_missing_blank_short(client, path, base)
    with app.app_context():
        user = db.session.get(User, user_id)
        assert (user.tm_access, user.to_access, user.tm_role,
                user.default_workspace, user.notify_assignments) == (
                    False, True, "", "", "in-app")
        assert AuditEvent.query.filter_by(
            event="user.tm_settings").count() == 0

    response = client.post(path, data={**base, "reason": REASON},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b"settings for tester saved" in response.data
    with app.app_context():
        user = db.session.get(User, user_id)
        assert (user.tm_access, user.to_access, user.tm_role,
                user.default_workspace, user.notify_assignments) == (
                    True, True, "test_designer", "tm", "none")
        audit = AuditEvent.query.filter_by(event="user.tm_settings").one()
        assert audit.event_code == "user.membership_changed"
        assert audit.object_type == "user"
        assert audit.object_id == str(user_id)
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["workspace_access"]["old"] == [
            False, True, "", "", "in-app"]
        assert changes["workspace_access"]["new"] == [
            True, True, "test_designer", "tm", "none"]


def test_user_tm_settings_invalid_values_module_off_and_access_protection(
        app, client):
    _enable_tm(app)
    login(client, "admin")
    user_id = _tester_id(app)
    path = f"/system/users/{user_id}/tm-settings"

    invalid = client.post(path, data={
        "to_access": "1", "tm_role": "superuser",
        "default_workspace": "moon", "notify_assignments": "pigeon",
        "reason": REASON}, follow_redirects=True)
    assert invalid.status_code == 200
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.tm_access is False
        assert user.to_access is True
        assert user.tm_role == ""
        assert user.default_workspace == ""
        assert user.notify_assignments == "in-app"

    both_removed = client.post(path, data={"reason": REASON_2},
                               follow_redirects=True)
    assert both_removed.status_code == 200
    assert b"both workspaces" in both_removed.data
    with app.app_context():
        assert db.session.get(User, user_id).to_access is True

    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "admin")
        modules.invalidate_cache()
    module_off = client.post(path, data={
        "tm_access": "1", "to_access": "1", "reason": REASON},
        follow_redirects=True)
    assert module_off.status_code == 200
    assert b"module is off" in module_off.data
    with app.app_context():
        assert db.session.get(User, user_id).tm_access is False
    assert client.post("/system/users/999999/tm-settings", data={
        "reason": REASON}).status_code == 404


def test_user_tm_settings_audit_failure_rolls_back_preferences(
        app, client, monkeypatch):
    _enable_tm(app)
    login(client, "admin")
    user_id = _tester_id(app)
    _break_audit_allocation(monkeypatch)
    response = client.post(f"/system/users/{user_id}/tm-settings", data={
        "tm_access": "1", "to_access": "1", "tm_role": "tester",
        "default_workspace": "last", "notify_assignments": "none",
        "reason": REASON})
    assert response.status_code == 500
    assert b"audit record could not be written" in response.data
    with app.app_context():
        user = db.session.get(User, user_id)
        assert (user.tm_access, user.tm_role, user.default_workspace,
                user.notify_assignments) == (False, "", "", "in-app")
        assert AuditEvent.query.filter_by(
            event="user.tm_settings").count() == 0


def test_restart_invalid_form_aborts_before_reason_or_service_mutation(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(monkeypatch, tmp_path)

    def invalid_form(_form):
        return False

    monkeypatch.setattr(system_routes.ApplyForm, "validate_on_submit",
                        invalid_form)
    login(client, "admin")
    response = client.post("/system/services/restart",
                           data=_restart_post_data())
    assert response.status_code == 400
    assert launches == []
    assert not marker.exists()
    assert not (tmp_path / "restart-helper.py").exists()
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="services.restart_requested").count() == 0


def test_restart_requires_reason_before_any_service_or_file_mutation(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(monkeypatch, tmp_path)
    login(client, "admin")
    _post_missing_blank_short(client, "/system/services/restart", {})
    assert launches == []
    assert not marker.exists()
    assert not (tmp_path / "restart-helper.py").exists()
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="services.restart_requested").count() == 0


def test_restart_success_dispatches_controlled_helper_and_writes_audit(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(
        monkeypatch, tmp_path, units=("u1.service", "u2.service"),
        launch_result="arktos-cryosphere-restart-helper-test.service")
    login(client, "admin")
    response = client.post("/system/services/restart",
                           data=_restart_post_data(), follow_redirects=False)
    assert response.status_code in (301, 302)
    assert len(launches) == 1
    helper_path, scope = launches[0]
    assert scope == "user"
    assert helper_path == tmp_path / "restart-helper.py"
    assert marker.exists()
    record = json.loads(marker.read_text())
    assert record["result"] == "pending"
    assert record["units"] == ["u1.service", "u2.service"]
    assert record["scope"] == "user"
    assert record["pre_invocations"] == {"u1.service": "100",
                                         "u2.service": "100"}
    assert record["helper_unit"] == (
        "arktos-cryosphere-restart-helper-test.service")
    helper = helper_path.read_text()
    compile(helper, str(helper_path), "exec")
    assert "systemctl" in helper
    assert "'restart'" in helper or '"restart"' in helper
    with app.app_context():
        audit = AuditEvent.query.filter_by(
            event="services.restart_requested").one()
        assert audit.reason == REASON
        assert audit.object_type == "service_set"
        assert audit.object_id == "user"
        changes = _changes_by_field(audit)
        assert changes["units"]["new"] == ["u1.service", "u2.service"]
        assert changes["scope"]["new"] == "user"


def test_restart_launch_failure_rolls_back_audit_and_removes_request_files(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(
        monkeypatch, tmp_path, launch_result=False)
    login(client, "admin")
    response = client.post("/system/services/restart",
                           data=_restart_post_data(), follow_redirects=True)
    assert response.status_code == 200
    assert b"could not be dispatched" in response.data
    assert len(launches) == 1
    assert not marker.exists()
    assert not (tmp_path / "restart-helper.py").exists()
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="services.restart_requested").count() == 0


def test_restart_request_file_write_failure_rolls_back_audit_and_cleans_up(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(monkeypatch, tmp_path)
    original_write_text = type(marker).write_text

    def failing_write_text(path, *args, **kwargs):
        if path == marker:
            raise OSError("controlled marker write failure")
        return original_write_text(path, *args, **kwargs)

    monkeypatch.setattr(type(marker), "write_text", failing_write_text)
    login(client, "admin")
    post_data = _restart_post_data()
    with pytest.raises(OSError, match="controlled marker write failure"):
        client.post("/system/services/restart", data=post_data)
    assert launches == []
    assert not marker.exists()
    assert not (tmp_path / "restart-helper.py").exists()
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="services.restart_requested").count() == 0


def test_restart_launch_exception_rolls_back_audit_and_removes_files(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(monkeypatch, tmp_path)

    def exploding_launch(helper_path, launch_scope):
        launches.append((helper_path, launch_scope))
        raise RuntimeError("service-manager transport failed")

    monkeypatch.setattr(system_routes, "_launch_restart_helper",
                        exploding_launch)
    login(client, "admin")
    post_data = _restart_post_data()
    with pytest.raises(RuntimeError, match="service-manager transport"):
        client.post("/system/services/restart", data=post_data)
    assert len(launches) == 1
    assert not marker.exists()
    assert not (tmp_path / "restart-helper.py").exists()
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="services.restart_requested").count() == 0


def test_restart_audit_failure_prevents_marker_helper_and_launch(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(monkeypatch, tmp_path)
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    response = client.post("/system/services/restart",
                           data=_restart_post_data())
    assert response.status_code == 500
    assert b"audit record could not be written" in response.data
    assert launches == []
    assert not marker.exists()
    assert not (tmp_path / "restart-helper.py").exists()


def test_restart_guards_unmanaged_invalid_active_and_duplicate_requests(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(monkeypatch, tmp_path)
    login(client, "admin")

    monkeypatch.setattr(system_routes, "_service_status",
                        lambda: _managed_status(["u1.service"], managed=False))
    unmanaged = client.post("/system/services/restart",
                            data=_restart_post_data(), follow_redirects=True)
    assert unmanaged.status_code == 200
    assert b"No managed services" in unmanaged.data

    monkeypatch.setattr(system_routes, "_service_status",
                        lambda: _managed_status(["u1.service"],
                                                config_valid=False))
    invalid = client.post("/system/services/restart",
                          data=_restart_post_data(), follow_redirects=True)
    assert invalid.status_code == 200
    assert b"configuration invalid" in invalid.data

    monkeypatch.setattr(system_routes, "_service_status",
                        lambda: _managed_status(["u1.service"]))
    monkeypatch.setattr(system_routes, "_active_work_count", lambda: 2)
    active = client.post("/system/services/restart",
                         data=_restart_post_data(), follow_redirects=True)
    assert active.status_code == 200
    assert b"Restart deferred" in active.data

    monkeypatch.setattr(system_routes, "_active_work_count", lambda: 0)
    marker.write_text(json.dumps({
        "result": "pending", "requested_by": "admin",
        "requested_at": "2027-01-01T00:00:00+00:00"}))
    duplicate = client.post("/system/services/restart",
                            data=_restart_post_data(), follow_redirects=True)
    assert duplicate.status_code == 200
    assert b"already requested" in duplicate.data
    assert launches == []


def test_restart_schtasks_scope_generates_windows_commands_without_host_tasks(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(
        monkeypatch, tmp_path, units=("ArktosCryosphereWeb",),
        scope="schtasks",
        launch_result="ArktosCryosphere-RestartHelper-test")
    login(client, "admin")
    response = client.post("/system/services/restart",
                           data=_restart_post_data(), follow_redirects=False)
    assert response.status_code in (301, 302)
    assert launches == [(tmp_path / "restart-helper.py", "schtasks")]
    helper = (tmp_path / "restart-helper.py").read_text()
    compile(helper, str(tmp_path / "restart-helper.py"), "exec")
    assert "schtasks" in helper
    assert "/End" in helper
    assert "/Run" in helper
    record = json.loads(marker.read_text())
    assert record["scope"] == "schtasks"
    assert record["helper_unit"] == "ArktosCryosphere-RestartHelper-test"


def test_restart_system_scope_generates_systemctl_without_user_flag(
        app, client, monkeypatch, tmp_path):
    marker, launches = _restart_control(
        monkeypatch, tmp_path, units=("arktos-web.service",), scope="system",
        launch_result="arktos-cryosphere-restart-helper-system.service")
    login(client, "admin")
    response = client.post("/system/services/restart",
                           data=_restart_post_data(), follow_redirects=False)
    assert response.status_code in (301, 302)
    assert launches == [(tmp_path / "restart-helper.py", "system")]
    helper = (tmp_path / "restart-helper.py").read_text()
    compile(helper, str(tmp_path / "restart-helper.py"), "exec")
    assert "ctl=['systemctl']" in helper
    assert "--user" not in helper
    with app.app_context():
        audit = AuditEvent.query.filter_by(
            event="services.restart_requested").one()
        assert audit.object_id == "system"
    assert "'restart'" in helper or '"restart"' in helper
    record = json.loads(marker.read_text())
    assert record["scope"] == "system"
    assert record["helper_unit"] == (
        "arktos-cryosphere-restart-helper-system.service")
