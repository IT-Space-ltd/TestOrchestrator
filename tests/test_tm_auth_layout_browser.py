"""Browser geometry regressions for the shared authentication layout."""

import threading

import pytest
import werkzeug.serving
from playwright.sync_api import sync_playwright

from tests.browser_utils import launch_chromium
from tests.conftest import make_app

PASSWORD = "TestPassword-12345"
VIEWPORT = {"width": 1366, "height": 850}
BRAND_PANEL_SELECTOR = ".login-brand-panel"
CHANGE_PASSWORD_PATH = "/change-password"
PASSWORD_REQUIREMENTS_SELECTOR = ".password-requirements"
FORM_SELECTOR = "form"
FLASH_SELECTOR = ".flash"


@pytest.fixture(scope="module")
def live_auth(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("auth-layout-browser")
    app = make_app(tmp)
    with app.app_context():
        from testorchestrator.extensions import db
        from testorchestrator.models import Role, User
        from testorchestrator.settings import mark_setup_complete
        db.create_all()
        user = User(username="admin", role=Role.ADMIN, is_active=True)
        user.set_password(PASSWORD)
        user.must_change_password = True
        db.session.add(user)
        db.session.commit()
        mark_setup_complete()
    server = werkzeug.serving.make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", app
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def auth_page(live_auth):
    url, _app = live_auth
    with sync_playwright() as playwright:
        browser = launch_chromium(playwright)
        page = browser.new_page(viewport=VIEWPORT)
        yield url, page
        browser.close()


def _set_forced_change(app, enabled):
    with app.app_context():
        from testorchestrator.extensions import db
        from testorchestrator.models import User
        user = User.query.filter_by(username="admin").one()
        user.must_change_password = enabled
        db.session.commit()


def _login(page, url):
    page.goto(f"{url}/login")
    page.fill("input[name=username]", "admin")
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle")


def _box(page, selector):
    box = page.locator(selector).bounding_box()
    assert box is not None, selector
    return box


def _right(box):
    return box["x"] + box["width"]


def _inject_flash(page, url, app, message):
    cookie_name = app.config.get("SESSION_COOKIE_NAME", "session")
    raw_cookie = next(
        cookie for cookie in page.context.cookies(url)
        if cookie["name"] == cookie_name)
    serializer = app.session_interface.get_signing_serializer(app)
    session_data = serializer.loads(raw_cookie["value"])
    session_data["_flashes"] = [("info", message)]
    page.context.clear_cookies()
    page.context.add_cookies([{
        "name": cookie_name,
        "value": serializer.dumps(session_data),
        "url": url,
    }])


def _bottom(box):
    return box["y"] + box["height"]


def test_sign_in_inputs_keep_clear_of_brand_panel(auth_page):
    url, page = auth_page

    for width in (1366, 800, 769):
        page.set_viewport_size({"width": width, "height": 850})
        page.goto(f"{url}/login")
        username = _box(page, "input[name=username]")
        password = _box(page, "input[name=password]")
        brand = _box(page, BRAND_PANEL_SELECTOR)

        assert _right(username) <= brand["x"] - 8
        assert _right(password) <= brand["x"] - 8


def test_change_password_layout_order_geometry_and_error_state(auth_page, live_auth):
    url, page = auth_page
    _url, app = live_auth
    _set_forced_change(app, True)

    _login(page, url)
    assert CHANGE_PASSWORD_PATH in page.url
    assert page.locator(BRAND_PANEL_SELECTOR).count() == 1

    heading = _box(page, "h1")
    intro = _box(page, ".password-change-copy")
    form = _box(page, FORM_SELECTOR)
    requirements = _box(page, PASSWORD_REQUIREMENTS_SELECTOR)
    brand = _box(page, BRAND_PANEL_SELECTOR)
    assert _bottom(heading) <= intro["y"]
    assert _bottom(intro) <= form["y"]
    assert _bottom(form) <= requirements["y"]

    inputs = page.locator(".field input[type=password]")
    assert inputs.count() == 3
    input_boxes = [inputs.nth(index).bounding_box() for index in range(3)]
    left_edges = {round(box["x"], 1) for box in input_boxes}
    assert len(left_edges) == 1
    assert all(_right(box) <= brand["x"] - 8 for box in input_boxes)

    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle")
    first_error = page.locator(".field .form-error").first
    assert first_error.count() == 1
    error_box = first_error.bounding_box()
    first_input = inputs.first.bounding_box()
    assert error_box["y"] >= _bottom(first_input)
    assert page.locator(PASSWORD_REQUIREMENTS_SELECTOR).bounding_box()["y"] >= _bottom(
        _box(page, FORM_SELECTOR))


def test_normal_change_password_uses_same_auth_shell_and_stacks_on_mobile(
        auth_page, live_auth):
    url, page = auth_page
    _url, app = live_auth
    _set_forced_change(app, False)

    _login(page, url)
    flash_message = "Password layout flash message."
    _inject_flash(page, url, app, flash_message)
    page.goto(f"{url}{CHANGE_PASSWORD_PATH}")
    assert page.locator(BRAND_PANEL_SELECTOR).count() == 1
    flash = _box(page, FLASH_SELECTOR)
    form_shell = _box(page, FORM_SELECTOR)
    brand = _box(page, BRAND_PANEL_SELECTOR)
    assert flash_message in page.locator(FLASH_SELECTOR).inner_text()
    assert _bottom(flash) <= form_shell["y"]
    assert _right(flash) <= brand["x"] - 8
    assert "Choose a new password for your account." in page.locator(
        ".password-change-copy").inner_text()
    assert "must differ from the current password" in page.locator(
        PASSWORD_REQUIREMENTS_SELECTOR).inner_text()

    page.set_viewport_size({"width": 390, "height": 760})
    page.goto(f"{url}{CHANGE_PASSWORD_PATH}")
    brand = _box(page, BRAND_PANEL_SELECTOR)
    form = _box(page, FORM_SELECTOR)
    current_input = _box(page, "input[name=current_password]")
    assert _bottom(brand) <= form["y"]
    assert _right(current_input) <= 390
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
