"""Regression checks for the 2.9.0 manual refresh."""

import ast
import hashlib
import os
import re
import subprocess
import sys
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


def _embedded_image_references():
    for manual_path in (USER_MANUAL, ADMIN_MANUAL):
        text = _text(manual_path)
        for ref in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text):
            yield manual_path.name, ref


def test_complete_manual_overhaul_provenance_covers_every_embedded_image():
    """T124: no pre-overhaul screenshot may remain embedded in either manual."""
    manifest_path = (ROOT / "Manuals-Doc" / "shots" /
                     "t124-manual-overhaul-manifest.json")
    assert manifest_path.is_file(), "complete-overhaul capture manifest missing"
    import json
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest.get("overhaul_id") == "2026-12-27-complete-manual-overhaul"
    from datetime import datetime
    captured_at = datetime.strptime(
        manifest.get("captured_at", ""), "%Y-%m-%dT%H:%M:%SZ")
    assert captured_at.strftime("%Y-%m-%dT%H:%M:%SZ") == manifest["captured_at"]
    refresh = manifest.get("refresh_history", [])[-1]
    assert refresh["id"] == "2026-12-28-auth-layout-refresh"
    assert set(refresh["frames"]) == {
        "Screenshot-Doc/admin/install-bootstrap.png",
        "Screenshot-Doc/user/login-unsupported.png",
        "Screenshot-Doc/user/login.png",
        "shots/um-first-run-02.png",
        "shots/um-first-run-03.png",
    }
    frames = {row.get("file"): row for row in manifest.get("frames", [])}
    references = set(_embedded_image_references())
    assert references, "manual image inventory unexpectedly empty"
    missing = sorted(ref for _manual, ref in references if ref not in frames)
    assert not missing, f"embedded images without overhaul provenance: {missing}"
    for _manual, ref in sorted(references):
        row = frames[ref]
        path = ROOT / "Manuals-Doc" / ref
        assert path.is_file(), ref
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert row.get("sha256") == digest, ref
        assert row.get("capture_kind") in {
            "browser", "generated-terminal", "generated-report",
            "generated-diagram-verified", "generated-illustration"}, (
            ref, row.get("capture_kind"))
        assert row.get("current_ui") is True, ref


def test_manual_overhaul_removes_stale_capture_and_version_claims():
    user = _text(USER_MANUAL)
    admin = _text(ADMIN_MANUAL)
    assert "running the 2.7.0 release codebase" not in user
    assert "2.9.0 complete manual overhaul" in user
    assert "current 2.9.0 interface" in user
    assert "pre-rename" not in user.lower()
    assert "old-version screenshot" not in admin.lower()
    for phrase in (
        "Arktos Firn", "Arktos Drumlin", "pytest", "Robot Framework",
        "Postman", "Bruno", "Jest", "workspace switcher",
    ):
        assert phrase in user


def test_dataflow_diagram_sources_embedded_and_pngs_indexed():
    admin = _text(ADMIN_MANUAL)
    index = _text(SCREENSHOT_INDEX)
    diagrams = {
        "dataflow-diagram": (
            "tm_project_links", "tm_result_intake_runs", "tm_executions",
            "manual execution", "tm_trigger"),
        "audit-integrity-flow": (
            "audit_events", "audit_seals", "audit_integrity_runs",
            "previous_hash", "external anchor", "first chain sequence"),
        "signature-flow": (
            "electronic_signatures", "content_hash", "five minutes",
            "audit.signature_failed", "one transaction"),
        "result-intake-flow": (
            "tm_result_intake_items", "automation_key", "latest wins",
            "signed interactive publication", "unmapped",
            "result.imported audit"),
        "report-export-flow": (
            "tm_generated_documents", "document background threshold",
            "workspace cross-project reports", "safe download",
            "tm.object_exported (workspace report)",
            "HTML / PDF / CSV / XLSX / DOCX / mailable HTML"),
    }
    for stem, phrases in diagrams.items():
        source_path = (ROOT / "Manuals-Doc" / "Screenshot-Doc" /
                       "admin" / f"{stem}.mmd")
        png_path = source_path.with_suffix(".png")
        assert source_path.is_file(), stem
        assert png_path.is_file(), stem
        assert png_path.stat().st_size > 1000, stem
        source = _text(source_path)
        for phrase in phrases:
            assert phrase in source, f"{stem}: {phrase}"
        assert f"```mermaid\n{source}\n```" in admin, stem
        assert f"Screenshot-Doc/admin/{stem}.png" in admin, stem
        assert f"Screenshot-Doc/admin/{stem}.mmd" in admin, stem
        row = next((line for line in index.splitlines()
                    if f"`{stem}.png`" in line), "")
        assert row, stem
        assert "generated asset" in row, stem
        assert f"`{stem}.mmd`" in row, stem
    assert "Mermaid 10.9.5" in index
    assert "Playwright" in index
    assert "mermaid-cli" not in index


def test_complete_overhaul_capture_pipeline_and_license_states_are_distinct():
    script = _text(ROOT / "Manuals-Doc" / "capture" /
                   "capture_manual_overhaul.py")
    for phrase in (
        "_capture_empty_instance", "_capture_populated_instance",
        "_seed_documentation_license", "Documentation-Capture-12345!",
        "capture=licensed", "capture=first-empty",
        "generated-diagram-verified", "generated-illustration",
        "t124-manual-overhaul-manifest.json",
    ):
        assert phrase in script


def test_overhaul_generated_terminal_examples_use_current_names_and_commands():
    script = _text(ROOT / "Manuals-Doc" / "capture" /
                   "capture_manual_overhaul.py")
    for phrase in (
        "arktos-cryosphere-2.9.0-linux-x86_64.tar.gz",
        "arktos-cryosphere-buildbot-ssh.service",
        "ArktosCryosphereBuildbotMaster",
        "toctl backup --to /var/backups/testorchestrator",
        "python -m testorchestrator evidence-prune",
        "not a captured installer log",
    ):
        assert phrase in script
    assert "arktos-cryosphere-2.9.0-linux-amd64" not in script
    assert "Arktos Cryosphere Portal              Running" not in script
    assert "--older-than 365d" not in script

    import json
    manifest = json.loads((ROOT / "Manuals-Doc" / "shots" /
                           "t124-manual-overhaul-manifest.json")
                          .read_text(encoding="utf-8"))
    frames = {row["file"]: row for row in manifest["frames"]}
    licensed = frames["Screenshot-Doc/user/login.png"]
    unsupported = frames["Screenshot-Doc/user/login-unsupported.png"]
    assert licensed["capture_kind"] == unsupported["capture_kind"] == "browser"
    assert licensed["sha256"] != unsupported["sha256"]
    assert frames["shots/um-first-run-02.png"]["sha256"] == licensed["sha256"]


def test_print_edition_rendering_omits_mermaid_source_dumps(tmp_path):
    """Print HTML remains derivable from source without ignored artifacts."""
    import importlib.util

    builder_path = ROOT / "Manuals-Doc" / "build_manual_pdfs.py"
    spec = importlib.util.spec_from_file_location("build_manual_pdfs", builder_path)
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    for stem in ("User-Manual", "Admin-Manual"):
        source_path = ROOT / "Manuals-Doc" / f"{stem}.md"
        output = tmp_path / f"{stem}.print.html"
        builder.render(source_path, output, stem)
        rendered = output.read_text(encoding="utf-8")
        source = _text(source_path)
        assert "2.9.0 complete manual overhaul" in rendered
        assert '<img' in rendered
        assert "current 2.9.0 interface" in rendered or stem == "Admin-Manual"
        # Mermaid diagram sources remain in Markdown for the web view but the
        # print edition carries their rendered PNG copies, not raw graph code.
        if "```mermaid" in source:
            assert "flowchart LR" not in rendered
            assert "flowchart TD" not in rendered


def test_print_builder_text_io_is_explicit_utf8():
    builder_path = ROOT / "Manuals-Doc" / "build_manual_pdfs.py"
    tree = ast.parse(_text(builder_path), filename=str(builder_path))
    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        name = node.func.attr
        if name not in {"read_text", "write_text", "check_output"}:
            continue
        encoding = next((kw.value for kw in node.keywords if kw.arg == "encoding"), None)
        if not (isinstance(encoding, ast.Constant) and encoding.value == "utf-8"):
            missing.append((name, node.lineno))
    assert not missing, f"locale-dependent text operations: {missing}"


def test_print_builder_handles_utf8_manuals_under_non_utf8_locale(tmp_path):
    source = tmp_path / "Unicode-Manual.md"
    output = tmp_path / "Unicode-Manual.print.html"
    source.write_bytes(
        "# Unicode — “print” ☃\n\nSnowman ☃ and emoji 💡.\n".encode("utf-8"))
    script = (
        "import importlib.util,sys;"
        "from pathlib import Path;"
        "spec=importlib.util.spec_from_file_location('build_manual_pdfs',sys.argv[3]);"
        "module=importlib.util.module_from_spec(spec);"
        "spec.loader.exec_module(module);"
        "module.render(Path(sys.argv[1]),Path(sys.argv[2]),'Locale regression');"
        "module.toc_titles(Path(sys.argv[1]))"
    )
    env = os.environ.copy()
    env.update({
        "LC_ALL": "C",
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONUTF8": "0",
    })
    result = subprocess.run(
        [sys.executable, "-c", script, str(source), str(output),
         str(ROOT / "Manuals-Doc" / "build_manual_pdfs.py")],
        capture_output=True, env=env, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    rendered = output.read_text(encoding="utf-8")
    assert "Unicode — “print” ☃" in rendered
    assert "Snowman ☃ and emoji 💡." in rendered
