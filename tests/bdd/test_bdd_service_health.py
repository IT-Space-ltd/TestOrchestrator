"""Operator-visible service-health state journeys."""

import re
import shutil
import types

import pytest
from pytest_bdd import given, scenarios, then, when

from tests.conftest import login

scenarios("features/service_health.feature")


RESPONSE_KEY = "response"


@pytest.fixture
def health_flow():
    return {RESPONSE_KEY: None}


@given("three managed user systemd services")
def managed_user_systemd_services(monkeypatch):
    monkeypatch.setenv(
        "TO_SERVICE_UNITS",
        "web.service,worker.service,missing.service")
    monkeypatch.setenv("TO_SERVICE_SCOPE", "user")


@given("systemd reports active inactive and not-installed states")
def systemd_state_boundary(monkeypatch):
    real_which = shutil.which

    def fake_which(tool):
        if tool == "systemctl":
            return "/usr/bin/systemctl"
        return real_which(tool)

    def fake_run(cmd, **_kwargs):
        unit = cmd[-1] if "is-active" in cmd else cmd[3]
        if "show" in cmd:
            unit = cmd[-4]
            stdout = "not-found\n" if unit == "missing.service" else "loaded\n"
            return types.SimpleNamespace(returncode=0, stdout=stdout, stderr="")
        if "is-active" in cmd:
            if unit == "web.service":
                return types.SimpleNamespace(
                    returncode=0, stdout="active\n", stderr="")
            return types.SimpleNamespace(
                returncode=1, stdout="inactive\n", stderr="")
        raise AssertionError(f"unexpected service-manager invocation: {cmd}")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr("subprocess.run", fake_run)


@when("an administrator opens service health")
def administrator_opens_service_health(client, health_flow):
    login(client, "admin")
    health_flow[RESPONSE_KEY] = client.get("/system/health")


def _service_row(html, unit, state):
    pattern = (r"<td>" + re.escape(unit) + r"</td>\s*"
               r"<td><span class=\"badge [^\"]*\">" +
               re.escape(state) + r"</span>")
    return re.search(pattern, html)


@then("the health page shows the web service as active")
def health_page_shows_web_active(health_flow):
    response = health_flow[RESPONSE_KEY]
    assert response.status_code == 200
    assert _service_row(response.get_data(as_text=True),
                        "web.service", "active")


@then("the health page shows the worker service as inactive")
def health_page_shows_worker_inactive(health_flow):
    html = health_flow[RESPONSE_KEY].get_data(as_text=True)
    assert _service_row(html, "worker.service", "inactive")


@then("the health page shows the missing service as not installed")
def health_page_shows_missing_service(health_flow):
    html = health_flow[RESPONSE_KEY].get_data(as_text=True)
    assert _service_row(html, "missing.service", "not installed")


@when("a tester opens service health")
def open_service_health_as_tester(client, health_flow):
    login(client, "tester")
    health_flow[RESPONSE_KEY] = client.get("/system/health")


@then("service health is forbidden")
def service_health_is_forbidden(health_flow):
    assert health_flow[RESPONSE_KEY].status_code == 403
