"""Regression contracts for the shared About naming explanation."""

import html as html_lib
import re
from pathlib import Path

import pytest

from testorchestrator import modules
from tests.conftest import login


ABOUT_PATH = "/about"
NOTICES_PATH = "/about/notices"
NAMING_HEADING = "Product and module names"
ENABLED_STATE_TEXT = "currently enabled"
DISABLED_STATE_TEXT = "currently disabled"


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _about_naming_html(page_html):
    matches = re.findall(
        r'<section class="about-naming".*?</section>',
        page_html, flags=re.DOTALL)
    assert matches, "shared About naming section missing"
    return matches[0]


def _visible_text(page_html):
    without_scripts = re.sub(
        r"<script\b[^>]*>.*?</script>", " ", page_html,
        flags=re.IGNORECASE | re.DOTALL)
    without_tags = re.sub(r"<[^>]+>", " ", without_scripts)
    return re.sub(r"\s+", " ", html_lib.unescape(without_tags))


EXPECTED_NAME_FACTS = (
    "The complete self-hosted suite for manual, hybrid and automated testing.",
    'Arktos is the ancient Greek word for "bear" and can also mean '
    '"north"; the cryosphere is the frozen part of the Earth.',
    "Manual and hybrid test management: specification trees, test "
    "plans, builds, manual execution, requirements and coverage.",
    "A drumlin is a smooth hill left behind by a moving glacier — "
    "a fitting name for the module that keeps the lasting record of "
    "testing.",
    "Automated test orchestration: discovery from Git, runtimes "
    "and targets, executions, evidence and automation reports.",
    "Firn is snow gradually compacting into glacier ice — a fitting "
    "name for the module that turns test work in motion into solid "
    "results.",
)


def test_about_page_explains_product_and_module_names(client):
    login(client, "tester")

    page = client.get(ABOUT_PATH)
    assert page.status_code == 200
    text = _visible_text(page.get_data(as_text=True))

    assert NAMING_HEADING in text
    assert "Arktos Cryosphere" in text
    assert "Arktos Drumlin" in text
    assert "Arktos Firn" in text
    for fact in EXPECTED_NAME_FACTS:
        assert fact in text


def test_about_dialog_and_full_page_share_naming_content(client):
    login(client, "tester")

    shell = client.get("/")
    assert shell.status_code == 200
    shell_text = _visible_text(shell.get_data(as_text=True))
    assert NAMING_HEADING in shell_text
    for fact in EXPECTED_NAME_FACTS:
        assert fact in shell_text

    full_page = client.get(ABOUT_PATH)
    assert full_page.status_code == 200
    full_text = _visible_text(full_page.get_data(as_text=True))
    assert NAMING_HEADING in full_text
    for fact in EXPECTED_NAME_FACTS:
        assert fact in full_text


def test_about_module_enabled_states_are_explicit_and_current(client, app):
    login(client, "tester")

    initial = _about_naming_html(client.get("/").get_data(as_text=True))
    assert initial.count(ENABLED_STATE_TEXT) == 1
    assert initial.count(DISABLED_STATE_TEXT) == 1

    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test",
                            reason="enable Drumlin for about-state test")
        modules.invalidate_cache()

    enabled = _about_naming_html(client.get("/").get_data(as_text=True))
    assert enabled.count(ENABLED_STATE_TEXT) == 2
    assert DISABLED_STATE_TEXT not in enabled

    with app.app_context():
        modules.set_enabled(modules.MODULE_TO, False, "test",
                            reason="disable Firn for about-state test")
        modules.invalidate_cache()

    platform_page = client.get(NOTICES_PATH)
    assert platform_page.status_code == 200
    platform_html = _about_naming_html(platform_page.get_data(as_text=True))
    assert platform_html.count(ENABLED_STATE_TEXT) == 1
    assert platform_html.count(DISABLED_STATE_TEXT) == 1


def test_naming_copy_is_not_hardcoded_in_about_templates():
    shared = Path("testorchestrator/templates/main/_about_content.html").read_text(
        encoding="utf-8")
    settings = Path("testorchestrator/templates/system/about.html").read_text(
        encoding="utf-8")

    for template in (shared, settings):
        assert "Arktos" not in template
        assert "drumlin is" not in template.lower()
        assert "firn is" not in template.lower()
        assert "cryosphere" not in template.lower()
