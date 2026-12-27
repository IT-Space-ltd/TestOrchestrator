"""Regression tests for deterministic live-browser executable selection."""

from pathlib import Path

import pytest

from tests.browser_utils import chromium_launch_options, launch_chromium


BROWSER_ENV = "TO_TEST_BROWSER_EXECUTABLE"
PLAYWRIGHT_MODULE = "playwright.sync_api"
PLAYWRIGHT_MISSING = "playwright not installed"
CONTROLLED_CHROMIUM = "controlled-chromium"
SHELL_STUB = "#!/bin/sh\n"


def test_default_chromium_launch_options_use_playwright_managed_browser(
        monkeypatch):
    monkeypatch.delenv(BROWSER_ENV, raising=False)

    options = chromium_launch_options()

    assert options["headless"] is True
    assert options["args"] == ["--no-sandbox"]
    assert "executable_path" not in options


def test_explicit_chromium_override_is_the_only_executable_selection(
        monkeypatch, tmp_path):
    browser = tmp_path / CONTROLLED_CHROMIUM
    browser.write_text(SHELL_STUB, encoding="utf-8")
    browser.chmod(0o755)
    monkeypatch.setenv(BROWSER_ENV, str(browser))

    options = chromium_launch_options()

    assert options["executable_path"] == str(browser)


def test_explicit_chromium_override_must_be_executable(monkeypatch, tmp_path):
    browser = tmp_path / "not-a-browser"
    browser.write_text("not executable\n", encoding="utf-8")
    monkeypatch.setenv(BROWSER_ENV, str(browser))

    with pytest.raises(ValueError, match=BROWSER_ENV):
        chromium_launch_options()


def test_launch_chromium_passes_no_executable_path_by_default(monkeypatch):
    pytest.importorskip(PLAYWRIGHT_MODULE, reason=PLAYWRIGHT_MISSING)
    monkeypatch.delenv(BROWSER_ENV, raising=False)
    launched = object()
    calls = []

    class Chromium:
        def launch(self, **kwargs):
            calls.append(kwargs)
            return launched

    class PlaywrightContext:
        chromium = Chromium()

    assert launch_chromium(PlaywrightContext()) is launched
    assert calls == [{"headless": True, "args": ["--no-sandbox"]}]


def test_launch_chromium_skips_only_a_missing_managed_browser(monkeypatch):
    playwright_module = pytest.importorskip(
        PLAYWRIGHT_MODULE, reason=PLAYWRIGHT_MISSING)
    monkeypatch.delenv(BROWSER_ENV, raising=False)

    class Chromium:
        def launch(self, **kwargs):
            raise playwright_module.Error(
                "Executable doesn't exist at /missing\n"
                "Please run playwright install")

    class PlaywrightContext:
        chromium = Chromium()

    playwright_context = PlaywrightContext()
    with pytest.raises(pytest.skip.Exception):
        launch_chromium(playwright_context)


def test_launch_chromium_does_not_skip_broken_explicit_override(
        monkeypatch, tmp_path):
    playwright_module = pytest.importorskip(
        PLAYWRIGHT_MODULE, reason=PLAYWRIGHT_MISSING)
    browser = tmp_path / CONTROLLED_CHROMIUM
    browser.write_text(SHELL_STUB, encoding="utf-8")
    browser.chmod(0o755)
    monkeypatch.setenv(BROWSER_ENV, str(browser))

    class Chromium:
        def launch(self, **kwargs):
            raise playwright_module.Error("Executable doesn't exist at /missing")

    class PlaywrightContext:
        chromium = Chromium()

    playwright_context = PlaywrightContext()
    with pytest.raises(playwright_module.Error):
        launch_chromium(playwright_context)


def test_browser_helper_does_not_scan_ambient_browser_installations():
    source = (Path(__file__).resolve().parent / "browser_utils.py").read_text(
        encoding="utf-8")

    assert "shutil.which" not in source
    assert "ms-playwright" not in source
    assert "chromium_headless_shell-" not in source
    assert "google-chrome" not in source
