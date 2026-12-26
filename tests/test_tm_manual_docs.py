"""Regression checks for the 2.9.0 manual refresh."""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_MANUAL = ROOT / "Manuals-Doc" / "User-Manual.md"
ADMIN_MANUAL = ROOT / "Manuals-Doc" / "Admin-Manual.md"
SCREENSHOT_INDEX = ROOT / "Manuals-Doc" / "Screenshot-Doc" / "Screenshot-Index.md"
CAPTURE_SCRIPT = ROOT / "Manuals-Doc" / "capture" / "capture_tm_manual.py"

USER_FRAMES = (
    "um29-tm-home.png",
    "um29-tm-projects.png",
    "um29-tm-project-overview.png",
    "um29-tm-specification.png",
    "um29-tm-requirements.png",
    "um29-tm-plan-detail.png",
    "um29-tm-plan-add-cases.png",
    "um29-tm-execution.png",
    "um29-tm-workspace-reports.png",
    "um29-tm-project-reports.png",
    "um29-tm-settings-signatures.png",
    "um29-tm-audit-reviews.png",
    "um29-tm-baselines.png",
    "um29-tm-xml-exchange.png",
    "um29-tm-automation-link.png",
)

ADMIN_FRAMES = (
    "ad29-settings-groups.png",
    "ad29-tm-module-settings.png",
    "ad29-tm-storage-settings.png",
    "ad29-tm-audit-review-settings.png",
    "ad29-operational-logs.png",
    "ad29-validation.png",
)


def _text(path):
    return path.read_text(encoding="utf-8")


def test_drumlin_user_manual_covers_complete_290_surface():
    manual = _text(USER_MANUAL)
    required_phrases = (
        "workspace switcher",
        "General, Drumlin and Firn",
        "My account",
        "add-cases picker",
        "Drag a case",
        "Electronic signatures",
        "Audit review",
        "operational log integrity",
        "validation pack",
        "workspace-level **Reports**",
        "proportional stacked bar",
        "confirmation step",
    )
    for phrase in required_phrases:
        assert phrase in manual

    section = manual.split("## 19. Arktos Drumlin workspace", 1)[1]
    for phrase in (
        "project-independent",
        "automated part",
        "Baselines",
        "XML exchange",
        "Watched changes",
        "Text templates",
        "private projects",
    ):
        assert phrase.lower() in section.lower()


def test_drumlin_admin_manual_covers_module_operations():
    manual = _text(ADMIN_MANUAL)
    section = manual.split("## 33. Arktos Drumlin administration", 1)[1]
    for phrase in (
        "fixed permission matrix",
        "Electronic-signature operations",
        "Backup, restore, upgrade",
        "audit",
        "retention",
        "licensing mode",
        "REST API",
        "storage",
    ):
        assert phrase.lower() in section.lower()
    assert "Operational-log retention" in manual
    assert "structured-log" in manual or "structured log" in manual
    assert "validation pack" in manual


def test_manual_screenshots_exist_embedded_and_indexed_with_real_hashes():
    user = _text(USER_MANUAL)
    admin = _text(ADMIN_MANUAL)
    index = _text(SCREENSHOT_INDEX)
    for filename in USER_FRAMES:
        path = ROOT / "Manuals-Doc" / "shots" / filename
        assert path.is_file(), filename
        assert f"shots/{filename}" in user, filename
        row = next((line for line in index.splitlines()
                    if f"shots/{filename}" in line), "")
        assert row, filename
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest in row, filename
    for filename in ADMIN_FRAMES:
        path = ROOT / "Manuals-Doc" / "shots" / filename
        assert path.is_file(), filename
        assert f"shots/{filename}" in admin, filename
        row = next((line for line in index.splitlines()
                    if f"shots/{filename}" in line), "")
        assert row, filename
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest in row, filename


def test_manual_capture_script_drives_seeded_documentation_instance():
    script = _text(CAPTURE_SCRIPT)
    assert "make_server" in script
    assert "sync_playwright" in script
    assert "capture_test_manager" in script
    assert "tm-settings-signatures" in script
    assert "tm-workspace-reports" in script
    assert "operational-logs" in script
    assert "validation" in script
    assert re.search(r"PASSWORD\s*=\s*[\"']Documentation-Capture-12345![\"']", script)
    assert "os.environ" not in script.split("def _create_fixture_app", 1)[1].split("class CaptureConfig", 1)[0] or \
        "TO_INSTANCE_DIR" in script
