"""Focused tier-one product display-name tests."""

import pytest

from testorchestrator import modules
from testorchestrator.licensing import PRODUCT
from testorchestrator.main.routes import APP_NAME
from tests.conftest import login


@pytest.fixture
def tm_module_enabled(app):
    """Enable TM for display assertions without leaking process-global
    module-cache state into the next test application."""
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def test_tier1_registry_and_suite_display_names():
    assert APP_NAME == "Arktos Cryosphere"
    assert modules.MODULES[modules.MODULE_TM]["name"] == "Arktos Drumlin"
    assert modules.MODULES[modules.MODULE_TO]["name"] == "Arktos Firn"
    assert PRODUCT == "TestOrchestrator"


def test_tier1_login_shell_and_workspace_display_names(client, tm_module_enabled):
    page = client.get("/login")
    assert page.status_code == 200
    assert b"Arktos Cryosphere" in page.data
    assert b"TestOrchestrator" not in page.data

    page = login(client, "admin")
    assert b"Arktos Cryosphere" in page.data
    assert b"Arktos Drumlin" in page.data
    assert b"Arktos Firn" in page.data
    assert b"Test Management" not in page.data
    assert b"Test Orchestrator" not in page.data

    about = client.get("/about")
    assert about.status_code == 200
    assert b"About Arktos Cryosphere" in about.data
    assert b"TestOrchestrator" not in about.data

    modules_page = client.get("/system/modules")
    assert modules_page.status_code == 200
    assert b"Arktos Drumlin" in modules_page.data
    assert b"Arktos Firn" in modules_page.data
    assert b"Test Management" not in modules_page.data
    assert b"Test Orchestrator" not in modules_page.data
