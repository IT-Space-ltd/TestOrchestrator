"""Product rename tier 3: release artifacts, installers, and documentation."""

from pathlib import Path

from testorchestrator import install_identity as ident

REPO = Path(__file__).resolve().parent.parent
WORKER_TOKEN = "Arktos-Cryosphere-Buildbot-Worker"
SOURCES_TOKEN = "Arktos-Cryosphere-Buildbot-Sources"
LEGACY_WORKER_TOKEN = "TestOrchestrator-Buildbot-Worker"
LEGACY_SOURCES_TOKEN = "TestOrchestrator-Buildbot-Sources"


def _read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_artifact_identity_constants_are_arktos():
    assert ident.PACKAGE_FILE_PREFIX == "arktos-cryosphere"
    assert ident.ARTIFACT_PRODUCT_TOKEN == "Arktos-Cryosphere"
    assert ident.WINDOWS_WORKER_TASK == "ArktosCryosphereBuildbotWorker"
    assert ident.LEGACY_WINDOWS_WORKER_TASK == "TestOrchestratorBuildbotWorker"
    assert ident.WINDOWS_INSTALL_DIR_NAME == "Arktos Cryosphere"
    assert ident.WINDOWS_PROGRAMDATA_DIR_NAME == "Arktos Cryosphere"


def test_linux_release_pipeline_uses_renamed_package_names():
    bundle = _read("scripts/build_bundle.py")
    wrapper = _read("scripts/build_linux_installer.py")
    build = _read("build-scripts/build_linux.py")
    publish = _read("scripts/publish_release.sh")
    workflow = _read(".github/workflows/linux-package.yml")
    for text in (bundle, wrapper, build, publish, workflow):
        assert "arktos-cryosphere-" in text
    assert 'f"{PACKAGE_FILE_PREFIX}-' not in bundle  # documentation guard only
    assert "testorchestrator-{meta['version']}" not in bundle
    assert LEGACY_WORKER_TOKEN not in bundle
    assert "testorchestrator-${VER}-linux-x86_64" not in publish
    assert "testorchestrator-*-linux-x86_64" not in workflow


def test_worker_asset_pipeline_and_portal_use_renamed_file_names():
    common = _read("build-scripts/_common.py")
    build_windows = _read("build-scripts/build_windows.py")
    install = _read("scripts/install.py")
    validate = _read("scripts/validate_package.py")
    routes = _read("testorchestrator/system/routes.py")
    template = _read("testorchestrator/templates/system/infrastructure.html")
    workflow = _read(".github/workflows/linux-package.yml")
    for text in (common, build_windows, install, validate, routes, workflow):
        assert WORKER_TOKEN in text
        assert SOURCES_TOKEN in text or text is template
    assert LEGACY_WORKER_TOKEN not in common
    assert LEGACY_WORKER_TOKEN not in validate
    assert LEGACY_WORKER_TOKEN not in routes
    assert LEGACY_SOURCES_TOKEN not in common
    assert LEGACY_SOURCES_TOKEN not in routes
    assert f"{WORKER_TOKEN}-Setup-*.exe" in template


def test_windows_controller_installer_uses_renamed_identity():
    nsi = _read("packaging/windows/app-installer.nsi")
    assert '!define PRODUCT "Arktos Cryosphere"' in nsi
    assert 'OutFile "arktos-cryosphere-${VERSION}-windows-amd64-setup-UNSIGNED.exe"' in nsi
    assert 'InstallDir "$PROGRAMFILES64\\Arktos Cryosphere"' in nsi
    assert 'StrCpy $DATA_DIR "$DATA_DIR\\Arktos Cryosphere"' in nsi
    assert 'CreateShortCut "$DESKTOP\\Arktos Cryosphere.lnk"' in nsi
    assert "Uninstall\\ArktosCryosphere" in nsi
    assert "WriteRegStr HKLM \"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\TestOrchestrator" not in nsi
    assert 'add rule name="TestOrchestrator HTTPS"' not in nsi
    assert "Arktos Cryosphere HTTPS" in nsi
    # upgrades remove legacy user-facing registrations instead of leaving
    # duplicate old-brand entries beside the renamed install
    assert 'Delete "$DESKTOP\\TestOrchestrator.lnk"' in nsi
    assert 'DeleteRegKey HKLM "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\TestOrchestrator"' in nsi


def test_windows_worker_installer_and_payload_use_renamed_identity():
    nsi = _read("packaging/windows/buildbot-worker-installer.nsi")
    setup = _read("packaging/windows/bb-worker-payload-src/setup-worker.py")
    tray = _read("packaging/windows/bb-worker-payload-src/worker-tray.py")
    reconfigure = _read("packaging/windows/bb-worker-payload-src/reconfigure-worker.py")
    preinstall = _read("packaging/windows/bb-worker-payload-src/preinstall-stop.cmd")
    assert '!define PRODUCT "Arktos Cryosphere Buildbot Worker"' in nsi
    assert f'OutFile "{WORKER_TOKEN}-Setup-${{VERSION}}-UNSIGNED.exe"' in nsi
    assert 'InstallDir "$PROGRAMFILES64\\Arktos Cryosphere\\buildbot-worker"' in nsi
    assert 'StrCpy $DATA_DIR "$DATA_ROOT\\Arktos Cryosphere\\buildbot-worker"' in nsi
    assert "Uninstall\\ArktosCryosphereBuildbotWorker" in nsi
    assert 'TASK_NAME = "ArktosCryosphereBuildbotWorker"' in setup
    assert 'TASK = "ArktosCryosphereBuildbotWorker"' in tray
    assert 'TITLE = "Arktos Cryosphere Buildbot Worker"' in tray
    assert 'TASK = "ArktosCryosphereBuildbotWorker"' in reconfigure
    assert '"Arktos Cryosphere" / "buildbot-worker" / "worker"' in reconfigure
    assert 'schtasks /End /TN "ArktosCryosphereBuildbotWorker"' in preinstall
    # migration from pre-rename worker installs is explicit, while the
    # active registration is never the legacy task name
    assert 'schtasks /End /TN "TestOrchestratorBuildbotWorker"' in preinstall
    assert 'schtasks /Delete /TN "TestOrchestratorBuildbotWorker" /F' in preinstall
    assert "testorchestrator.local" not in nsi


def test_manual_pdf_outputs_use_release_brand_file_names():
    builder = _read("Manuals-Doc/build_manual_pdfs.py")
    assert "Arktos-Cryosphere-" in builder
    assert "TestOrchestrator-{_ver}-User-Manual.pdf" not in builder
    assert "TestOrchestrator {_ver}" not in builder


def test_docs_keep_pre_rename_artifact_evidence_honest():
    readme = _read("README.md")
    admin = _read("Manuals-Doc/Admin-Manual.md")
    assert "arktos-cryosphere-2.8.2" not in readme
    assert "arktos-cryosphere-2.7.0" not in admin
    assert "testorchestrator-2.8.2-linux-x86_64.tar.gz" in readme
    assert "testorchestrator-2.7.0-linux-x86_64.tar.gz" in admin
    assert "2.9.0 package-rename evidence boundary" in admin
    assert "arktos-cryosphere-2.9.0-linux-x86_64.tar.gz" in admin


def test_bundle_exclusion_rejects_legacy_worker_installer():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "to_build_bundle", REPO / "scripts" / "build_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    legacy = Path("packaging/windows") / \
        f"{LEGACY_WORKER_TOKEN}-Setup-4.3.0-UNSIGNED.exe"
    current = Path("packaging/windows") / \
        f"{WORKER_TOKEN}-Setup-4.3.0-UNSIGNED.exe"
    assert module._excluded(legacy)
    assert not module._excluded(current)
