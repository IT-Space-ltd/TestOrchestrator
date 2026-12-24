"""Scroll preservation for the persistent application sidebar."""

from pathlib import Path
import threading

import pytest
import werkzeug.serving

from testorchestrator import modules


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def test_sidebar_scroll_static_contract():
    base = (ROOT / "testorchestrator" / "templates" / "base.html").read_text(
        encoding="utf-8")
    assert 'js/scroll-memory.js' in base
    assert base.index('js/scroll-memory.js') < base.index('js/user-menu.js')
    assert base.index('js/scroll-memory.js') < base.index('js/test-tree.js')

    css = (ROOT / "testorchestrator" / "static" / "css" / "app.css").read_text(
        encoding="utf-8")
    assert ".sidebar > nav" in css
    assert "position: sticky" in css
    assert "overflow-y: auto" in css
    assert "--workspace-bar-height" in css

    script_path = (ROOT / "testorchestrator" / "static" / "js" /
                   "scroll-memory.js")
    script = script_path.read_text(encoding="utf-8")
    assert "sessionStorage" in script
    assert "pagehide" in script
    assert "scrollTop" in script
    assert "scrollLeft" in script
    assert "requestAnimationFrame" in script
    assert "removeItem" in script
    assert "window.scrollTo" not in script
    assert "scrollRestoration" not in script


def _available_chromium_executable(playwright_context):
    """Return an installed Chromium/Chrome executable for live-browser tests."""
    import os
    import shutil

    candidates = []
    explicit = os.environ.get("TO_TEST_BROWSER_EXECUTABLE")
    if explicit:
        candidates.append(Path(explicit))
    for command in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        resolved = shutil.which(command)
        if resolved:
            candidates.append(Path(resolved))
    candidates.append(Path(playwright_context.chromium.executable_path))
    cache = Path.home() / ".cache" / "ms-playwright"
    if cache.is_dir():
        candidates.extend(sorted(
            cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
        candidates.extend(sorted(
            cache.glob("chromium-*/chrome-linux/chrome"), reverse=True))
        candidates.extend(sorted(
            cache.glob(
                "chromium_headless_shell-*/chrome-headless-shell-linux*/"
                "chrome-headless-shell"),
            reverse=True))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _sidebar_metrics(page):
    return page.evaluate(
        """() => {
            const nav = document.querySelector('.sidebar > nav');
            const sidebar = document.querySelector('.sidebar');
            const workspaceBar = document.querySelector('.workspace-bar');
            return {
                windowX: window.scrollX,
                windowY: window.scrollY,
                navX: nav ? nav.scrollLeft : 0,
                navY: nav ? nav.scrollTop : 0,
                navClientH: nav ? nav.clientHeight : 0,
                navScrollH: nav ? nav.scrollHeight : 0,
                sidebarTop: sidebar ? sidebar.getBoundingClientRect().top : null,
                workspaceBottom: workspaceBar ?
                    workspaceBar.getBoundingClientRect().bottom : null
            };
        }""")


def test_browser_sidebar_navigation_restores_only_sidebar_scroll(app):
    """Live-browser regression for long Administration sidebar navigation."""
    pytest.importorskip("playwright.sync_api", reason="playwright not installed")
    from playwright.sync_api import sync_playwright

    server = werkzeug.serving.make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with sync_playwright() as playwright_context:
            executable = _available_chromium_executable(playwright_context)
            if not executable:
                pytest.skip("no Chromium/Chrome executable available")
            browser = playwright_context.chromium.launch(
                headless=True, executable_path=executable,
                args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1400, "height": 520})
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(error))
            try:
                page.goto(f"{base_url}/login")
                page.fill("input[name=username]", "admin")
                page.fill("input[name=password]", "TestPassword-12345")
                page.click("button[type=submit],input[type=submit]")
                page.wait_for_timeout(300)

                page.goto(f"{base_url}/system/settings")
                page.wait_for_load_state("networkidle")
                page.locator("details[data-nav-admin] > summary").click()
                page.locator("details[data-nav-settings] > summary").click()
                page.locator(
                    'details[data-nav-settings-group="drumlin"] > summary'
                ).click()

                target = page.locator(
                    '.sidebar nav a[href="/tm/settings/extensions"]').first
                target.scroll_into_view_if_needed()
                page.wait_for_timeout(100)
                page.evaluate(
                    """() => {
                        const maxY = Math.max(
                            0,
                            document.documentElement.scrollHeight -
                                window.innerHeight
                        );
                        window.scrollTo(0, Math.min(180, maxY));
                    }""")
                page.wait_for_timeout(80)
                before = _sidebar_metrics(page)
                assert before["navScrollH"] > before["navClientH"] + 100
                assert before["navY"] > 100, before
                assert before["windowY"] > 20, before
                if before["workspaceBottom"] is not None:
                    assert abs(
                        before["sidebarTop"] - before["workspaceBottom"]) <= 2

                box = target.bounding_box()
                assert box, "the deep sidebar link must be visible before clicking"
                assert 0 <= box["y"] < 520
                with page.expect_navigation(
                        wait_until="domcontentloaded", timeout=5000):
                    page.mouse.click(box["x"] + box["width"] / 2,
                                     box["y"] + box["height"] / 2)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(100)

                after = _sidebar_metrics(page)
                assert page.url.endswith("/tm/settings/extensions")
                assert abs(after["navY"] - before["navY"]) <= 2, (before, after)
                assert abs(after["navX"] - before["navX"]) <= 2, (before, after)
                assert after["windowY"] == 0, (before, after)
                assert page.locator(
                    'details[data-nav-settings-group="drumlin"][open]'
                ).count() == 1
                assert not page_errors
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
