"""Focused regression tests for the packaged-install minor-defect batch:

- /api/v1/ping exposes the stamped deployed revision (version + build)
  instead of empty strings on packaged installs.
- deployed_revision() falls back to release/release.json when the
  development-tree VERSION/BUILD marker files are absent.
- Generated certificate identity and the HTTP Server header use the
  Arktos Cryosphere product name.
- The Windows worker tray refresh loop survives the pre-visible
  startup phase instead of exiting before icon.run() (frozen red dot).
- The documented extension example ships inside the packaged payload
  contract on both operating systems.
"""

import importlib.util
import json
import sys
import threading
import types
from pathlib import Path

import pytest

from testorchestrator import deploy_info, install_payload
from testorchestrator.certs import generate_local, metadata_for
from tests.conftest import login

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script_module(module_name: str, relative_path: str):
    spec = importlib.util.spec_from_file_location(
        module_name, REPO_ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------- ping / revision

def test_ping_reports_release_version_and_build(client):
    login(client, "admin")
    resp = client.get("/api/v1/ping")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    meta = json.loads((REPO_ROOT / "release" / "release.json")
                      .read_text(encoding="utf-8"))
    assert body["version"] == meta["version"]
    assert body["version"].strip() != ""
    assert body["build"] == meta["build"]


def test_deployed_revision_falls_back_to_release_json(monkeypatch):
    monkeypatch.setattr(deploy_info, "_cache", None)
    rev = deploy_info.deployed_revision()
    meta = json.loads((REPO_ROOT / "release" / "release.json")
                      .read_text(encoding="utf-8"))
    assert rev["version_file"] == meta["version"]
    assert meta["build"] in rev["build_stamp"]


def test_release_json_is_part_of_installed_payload():
    assert "release/release.json" in install_payload.REQUIRED_PAYLOAD_FILES


# ------------------------------------------- certificate/server identity

def test_generated_certificate_uses_current_product_name(tmp_path):
    generate_local(["localhost"], tmp_path)
    from cryptography import x509
    chain = (tmp_path / "fullchain.pem").read_bytes()
    certs = x509.load_pem_x509_certificates(chain)
    leaf, ca = certs[0], certs[1]
    leaf_meta = metadata_for(leaf)
    ca_meta = metadata_for(ca)
    assert "Arktos Cryosphere" in leaf_meta.subject
    assert "TestOrchestrator" not in leaf_meta.subject
    assert ca_meta.subject == ca_meta.issuer
    assert "Arktos Cryosphere Local CA" in ca_meta.subject
    assert "TestOrchestrator" not in ca_meta.subject


def test_server_header_and_cert_defaults_drop_legacy_name():
    frontend = (REPO_ROOT / "testorchestrator" / "frontend.py") \
        .read_text(encoding="utf-8")
    certs = (REPO_ROOT / "testorchestrator" / "certs.py") \
        .read_text(encoding="utf-8")
    assert 'server_name="Arktos Cryosphere"' in frontend
    assert 'server_name="TestOrchestrator"' not in frontend
    assert '"TestOrchestrator Local CA"' not in certs
    assert 'COMMON_NAME, "TestOrchestrator"' not in certs


def test_certificate_rollover_documented_in_admin_manual():
    manual = (REPO_ROOT / "Manuals-Doc" / "Admin-Manual.md") \
        .read_text(encoding="utf-8")
    assert "Arktos Cryosphere Local CA" in manual
    assert "roll" in manual.lower()


# --------------------------------------------------------- tray lifecycle

@pytest.fixture
def tray_module():
    pytest.importorskip("PIL")
    sys.modules.setdefault("pystray", types.ModuleType("pystray"))
    spec = importlib.util.spec_from_file_location(
        "worker_tray_minor", REPO_ROOT / "packaging" / "windows" /
        "bb-worker-payload-src" / "worker-tray.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeIcon:
    """Minimal pystray.Icon stand-in: starts invisible exactly like the
    real icon before run(), then flips visible and finally invisible
    again when stopped."""

    def __init__(self):
        self.visible = False
        self.icon = None
        self.title = ""
        self.menu_updates = 0

    def update_menu(self):
        self.menu_updates += 1


def test_tray_refresh_survives_previsible_startup(tray_module, monkeypatch):
    """W17: the refresh thread starts before icon.run() sets visible —
    it must keep polling instead of exiting, or the dot freezes red
    while the worker runs."""
    from PIL import Image
    icon = _FakeIcon()
    base = Image.new("RGBA", (64, 64), (30, 90, 160, 255))
    states = iter(["stopped", "running", "running"])
    monkeypatch.setattr(tray_module, "_state", lambda: next(states, "running"))
    monkeypatch.setattr(tray_module, "_STATE", {"current": "stopped"})
    monkeypatch.setattr(tray_module, "POLL_SECONDS", 0)

    iterations = []

    original_state = tray_module._state

    def counted_state():
        iterations.append(1)
        # become visible on the second poll, stop on the sixth
        if len(iterations) == 2:
            icon.visible = True
        if len(iterations) >= 6:
            icon.visible = False
        return original_state()

    monkeypatch.setattr(tray_module, "_state", counted_state)
    tray_module._refresh_loop(icon, base)
    # the loop did NOT exit during the pre-visible first poll and did
    # process the running transition once visible
    assert len(iterations) >= 3
    assert tray_module._STATE["current"] == "running"


def test_tray_refresh_exits_after_visibility_lost(tray_module, monkeypatch):
    """Once the icon has been visible, losing it (Quit) ends the loop —
    the pre-visible exemption must not leak the thread past shutdown."""
    from PIL import Image
    icon = _FakeIcon()
    icon.visible = True
    base = Image.new("RGBA", (64, 64), (30, 90, 160, 255))
    monkeypatch.setattr(tray_module, "_state", lambda: "stopped")
    monkeypatch.setattr(tray_module, "_STATE", {"current": "stopped"})
    monkeypatch.setattr(tray_module, "POLL_SECONDS", 0)
    calls = []

    def one_poll_then_hide():
        calls.append(1)
        if len(calls) >= 2:
            icon.visible = False
        return "stopped"

    monkeypatch.setattr(tray_module, "_state", one_poll_then_hide)
    done = threading.Event()

    def run():
        tray_module._refresh_loop(icon, base)
        done.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert done.wait(timeout=5)


# ------------------------------------------------- extension example ship

def test_extension_example_in_payload_contract():
    assert "examples" in install_payload.PAYLOAD_DIRECTORIES
    assert "examples" in install_payload.PAYLOAD_ITEMS
    example = REPO_ROOT / "examples" / "extensions" / "tm_example_extension"
    assert (example / "pyproject.toml").is_file()
    assert (example / "tm_example_extension" / "__init__.py").is_file()


def test_extension_example_in_bundle_and_windows_staging():
    build_bundle = _load_script_module(
        "minor_regression_build_bundle", "scripts/build_bundle.py")
    include_items = {item for item, _category in build_bundle.INCLUDE}
    assert "examples" in include_items

    windows_build = _load_script_module(
        "minor_regression_build_windows", "build-scripts/build_windows.py")
    assert "examples" in windows_build.APP_COPY


def test_payload_contract_gates_cover_examples():
    """The hard build gates treat examples like every other payload
    root — an archive without it is refused, and the example files
    count as covered payload content."""
    build_bundle = _load_script_module(
        "minor_regression_build_bundle_gates", "scripts/build_bundle.py")
    rows = [(None, item if item in install_payload.PAYLOAD_FILES
             else item + "/file", "test")
            for item in install_payload.PAYLOAD_ITEMS]
    assert build_bundle.missing_payload_roots(rows) == []
    without_examples = [row for row in rows
                        if not row[1].startswith("examples/")]
    assert build_bundle.missing_payload_roots(without_examples) == ["examples"]
    covered = rows + [(None, "examples/extensions/tm_example_extension/"
                             "pyproject.toml", "docs")]
    assert build_bundle.uncopied_manifest_paths(covered) == []
