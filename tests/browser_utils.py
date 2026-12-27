"""Deterministic Chromium launch helpers for optional browser regressions."""

import os
from pathlib import Path

import pytest

CHROMIUM_LAUNCH_ARGS = ("--no-sandbox",)
MISSING_BROWSER_MARKERS = (
    "Executable doesn't exist",
    "Please run playwright install",
    "Please run the following command to download new browsers",
)


def chromium_launch_options():
    """Return launch options independent of ambient system browser installs."""
    options = {"headless": True, "args": list(CHROMIUM_LAUNCH_ARGS)}
    explicit = os.environ.get("TO_TEST_BROWSER_EXECUTABLE", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            raise ValueError(
                "TO_TEST_BROWSER_EXECUTABLE must name an executable file: "
                f"{explicit}")
        options["executable_path"] = str(candidate)
    return options


def _missing_managed_browser(error):
    message = str(error)
    return any(marker in message for marker in MISSING_BROWSER_MARKERS)


def launch_chromium(playwright_context):
    """Launch Playwright's pinned Chromium or a controlled explicit override."""
    from playwright.sync_api import Error as PlaywrightError

    options = chromium_launch_options()
    try:
        return playwright_context.chromium.launch(**options)
    except PlaywrightError as error:
        if "executable_path" not in options and _missing_managed_browser(error):
            pytest.skip("Playwright-managed Chromium is not installed")
        raise
