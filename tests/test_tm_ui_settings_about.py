"""Regression tests for the Settings About page."""

import html as html_lib
import re

import pytest

from testorchestrator import modules
from testorchestrator.models import User
from tests.conftest import login


ACTOR = "test"
ADMIN = "admin"
ABOUT_PATH = "/system/about"
STORY_HEADING = "About Arktos Cryosphere"


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _enable_both_modules(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, ACTOR)
        modules.set_enabled(modules.MODULE_TO, True, ACTOR)
        modules.invalidate_cache()


def _visible_text(page_html):
    without_scripts = re.sub(
        r"<script\b[^>]*>.*?</script>", " ", page_html,
        flags=re.IGNORECASE | re.DOTALL)
    without_tags = re.sub(r"<[^>]+>", " ", without_scripts)
    return re.sub(r"\s+", " ", html_lib.unescape(without_tags))


def _about_html(client):
    page = client.get(ABOUT_PATH)
    assert page.status_code == 200
    return page.get_data(as_text=True)


def test_settings_hub_places_about_card_after_licence(client, app):
    _enable_both_modules(app)
    login(client, ADMIN)

    page = client.get("/system/settings")
    assert page.status_code == 200
    page_html = page.get_data(as_text=True)
    general_start = page_html.index('id="settings-section-general"')
    general_end = page_html.index('id="settings-section-drumlin"')
    general = page_html[general_start:general_end]

    licence = general.index("<h3>Licence</h3>")
    about = general.index("<h3>About</h3>")
    users = general.index("<h3>Users &amp; access</h3>")
    assert licence < about < users
    assert f'href="{ABOUT_PATH}"' in general
    assert "Current version and the story behind the suite and product names." in general


def test_settings_about_uses_brand_hero_and_dynamic_release_version(
        client, app):
    _enable_both_modules(app)
    login(client, ADMIN)
    sentinel_version = "9.9.0-settings-about-test"
    app.config["RELEASE_METADATA"]["version"] = sentinel_version

    page_html = _about_html(client)

    assert 'class="content wide"' in page_html
    assert '<div class="brand-hero">' in page_html
    assert '<h1>System &rarr; About</h1>' in page_html
    assert f"<dd>{sentinel_version}</dd>" in page_html
    assert "2.9.0" not in _visible_text(page_html)


def test_settings_about_renders_owner_product_story_verbatim(client, app):
    _enable_both_modules(app)
    login(client, ADMIN)

    text = _visible_text(_about_html(client))

    assert STORY_HEADING in text
    assert "The two products" in text
    for passage in (
        "Arktos Cryosphere is the name of our complete test suite. It combines two words, and each one tells part of the story.",
        "Arktos is the ancient Greek word for \"bear\". It also came to mean \"north\", because the constellation of the Great Bear (Ursa Major) points toward the North Star. That is why our logo shows a polar bear, a globe and the North Star's light.",
        "Cryosphere (pronounced KRY-oh-sfeer) is the Earth science term for all the frozen parts of our planet: glaciers, ice sheets, sea ice, snow and permafrost. It comes from the Greek kryos, meaning \"icy cold\", and sphaira, meaning \"sphere\".",
        "Put together, the name means roughly \"the bear's frozen world\". Arktos Cryosphere is the one place where both of our products live. You can switch between them in Settings, and each one works on its own or together with the other.",
        "The product names come from the same frozen landscape, and each one describes what the product does.",
        "Arktos Drumlin (DRUM-lin) is our test management product. A drumlin is a smooth hill that a moving glacier leaves behind. In the same way, Arktos Drumlin holds the lasting record of your testing: specifications, plans and results.",
        "Arktos Firn (pronounced like \"fern\") is our test orchestration product, also known as TestOrchestrator. Firn is the granular snow that gradually packs down into glacier ice. In the same way, Arktos Firn takes your work in motion, such as test runs and executions, and turns it into solid, reliable results.",
        "Both drumlins and firn are part of the cryosphere, so the product names fit naturally inside the suite name. Firn becomes ice, the ice moves, and the drumlin is what it leaves behind.",
    ):
        assert passage in text


def test_settings_about_renders_after_entering_both_workspaces(client, app):
    _enable_both_modules(app)
    login(client, ADMIN)

    assert client.get("/tm/").status_code == 200
    drumlin_html = _about_html(client)
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        assert admin.last_workspace == modules.MODULE_TM
    assert STORY_HEADING in _visible_text(drumlin_html)

    assert client.get("/").status_code == 200
    firn_html = _about_html(client)
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        assert admin.last_workspace == modules.MODULE_TO
    assert STORY_HEADING in _visible_text(firn_html)
    assert app.config["RELEASE_METADATA"]["version"] in firn_html


def test_settings_about_remains_admin_only(client, app):
    _enable_both_modules(app)
    login(client, "tester")

    assert client.get(ABOUT_PATH).status_code == 403
