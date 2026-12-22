"""Focused GX validation-support regression tests.

Covers GX-VAL-03, GX-VAL-04, GX-VAL-05, GX-VAL-06, GX-VAL-07 and
GX-VAL-08; GX-VAL-01/GX-VAL-02 are document-inspection requirements.
"""

import hashlib
import importlib.util
import json
import re
import types
import zipfile
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from testorchestrator import install_payload, modules
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLogIntegrityRun
from testorchestrator.models import (AuditEvent, AuditIntegrityRun, User,
                                     ValidationConfigurationBaseline,
                                     ValidationInstallationCheck,
                                     ValidationPeriodicReport,
                                     ValidationRestoreReport)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import utcnow
from testorchestrator.validation_svc import (baseline_content,
                                             compare_configuration_baseline,
                                             configuration_snapshot,
                                             create_configuration_baseline,
                                             content_hash,
                                             create_restore_report,
                                             generate_periodic_report,
                                             installation_manifest_path,
                                             restore_report_content,
                                             system_information,
                                             update_restore_report_verification,
                                             validation_pack_index,
                                             verify_installation)
from tests.conftest import login

PASSWORD = "TestPassword-12345"
REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENT_ID_PATTERN = r"GX-(?:G\d{2}|[A-Z]+-\d{2})"


def _load_script_module(module_name: str, relative_path: str):
    spec = importlib.util.spec_from_file_location(
        module_name, REPO_ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_minimal_release_package(package: Path) -> None:
    """Create an archive-shaped miniature payload using the shared layout contract."""
    for directory in install_payload.PAYLOAD_DIRECTORIES:
        (package / directory).mkdir(parents=True, exist_ok=True)
    for filename in install_payload.PAYLOAD_FILES:
        (package / filename).write_text(f"{filename}\n", encoding="utf-8")
    (package / "testorchestrator" / "__init__.py").write_text("", encoding="utf-8")
    (package / "release" / "release.json").write_text(
        json.dumps({"version": "test", "build": "test"}), encoding="utf-8")
    reporting = package / "3rdparty" / "reporting_labs"
    reporting.mkdir(parents=True, exist_ok=True)
    (reporting / "__init__.py").write_text("", encoding="utf-8")
    (reporting / "LICENSE").write_text("license\n", encoding="utf-8")
    for item in validation_pack_index():
        path = package / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {item['title']}\n", encoding="utf-8")
    for test_file in install_payload.GX_TEST_FILES:
        path = package / test_file
        path.parent.mkdir(parents=True, exist_ok=True)
        if test_file.endswith("gx_traceability.json"):
            path.write_text(json.dumps({"requirements": {}, "pending_evidence": {}}),
                            encoding="utf-8")
        else:
            path.write_text("# validation evidence test\n", encoding="utf-8")


def _write_package_manifest(package: Path) -> list[dict]:
    entries = []
    for path in sorted(package.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(package).as_posix()
        if rel == "release/installation-manifest.json":
            continue
        data = path.read_bytes()
        entries.append({
            "path": rel,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "type": "file",
        })
    manifest = {
        "format_version": 1,
        "kind": "arktos-cryosphere-installation-manifest",
        "path_semantics": "relative to installed payload root",
        "files": entries,
    }
    (package / "release" / "installation-manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    return entries


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        db.session.commit()
        modules.invalidate_cache()


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="validation tests",
        token_hash=TMAPIToken.digest(secret), read_only=False,
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _write_manifest(root: Path):
    target = root / "app.txt"
    target.write_text("expected", encoding="utf-8")
    (root / "release").mkdir(parents=True, exist_ok=True)
    manifest = {
        "format_version": 1,
        "files": [{"path": "app.txt",
                   "sha256": hashlib.sha256(b"expected").hexdigest(),
                   "size": 8}],
    }
    path = root / "release" / "installation-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_system_information_contains_required_identity(app):
    """GX-VAL-03: system information exposes version/build/db/runtime/modules/hash."""
    with app.app_context():
        info = system_information()
        assert info["product_version"]
        assert info["build"]
        assert info["database"]["type"] in {"sqlite", "postgresql"}
        assert info["database"]["version"]
        assert info["runtime"]["python"]
        assert {row["id"] for row in info["modules"]} == {"to", "tm"}
        assert any(row["id"] == "tm" and row["enabled"] for row in info["modules"])
        assert len(info["configuration_baseline_hash"]) == 64


def test_configuration_snapshot_is_canonical_and_secret_free(app):
    """GX-VAL-05: baseline export is stable, canonical and never serializes secrets."""
    with app.app_context():
        first = configuration_snapshot()
        second = configuration_snapshot()
        assert first["sha256"] == second["sha256"]
        users = first["tables"]["users"]["rows"]
        assert users
        for row in users.values():
            assert "password_hash" not in row
            assert not any("password" in field or "secret" in field
                           for field in row)


def test_configuration_baseline_compare_lists_every_difference(app):
    """GX-VAL-05: post-upgrade comparison detects added/removed/changed fields."""
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        baseline = create_configuration_baseline(admin, name="pre-upgrade")
        from testorchestrator import settings as settings_mod
        before = settings_mod.get("local_host")
        settings_mod.set("local_host", "validation-test-host")
        db.session.commit()
        comparison = compare_configuration_baseline(baseline, actor_user=admin)
        differences = json.loads(comparison.differences_json)
        matching = [row for row in differences
                    if row["table"] == "settings" and row["row"] == "local_host"
                    and row["field"] == "value"]
        assert matching
        # Settings values are stored as JSON text by the settings service.
        assert before in str(matching[0]["baseline"])
        assert "validation-test-host" in str(matching[0]["current"])
        assert comparison.difference_count == len(differences)
        assert AuditEvent.query.filter_by(
            event_code="validation.configuration_baseline_compared",
            object_id=comparison.id).count() == 1


def test_validation_evidence_tables_reject_mutation_on_sqlite(app):
    """GX validation evidence is immutable at the database barrier."""
    with app.app_context():
        if db.engine.dialect.name != "sqlite":
            pytest.skip("sqlite trigger inspection")
        admin = User.query.filter_by(username="admin").one()
        row = create_configuration_baseline(admin, name="immutable")
        row.name = "tampered"
        with pytest.raises((OperationalError, IntegrityError)):
            db.session.flush()
        db.session.rollback()


def test_installation_verification_pass_fail_and_audit(app, tmp_path):
    """GX-VAL-04: release-manifest verification records pass/fail in audit."""
    payload = tmp_path / "payload"
    payload.mkdir()
    manifest = _write_manifest(payload)
    with app.app_context():
        app.config["VALIDATION_INSTALL_ROOT"] = str(payload)
        app.config["VALIDATION_INSTALL_MANIFEST"] = str(manifest)
        assert installation_manifest_path() == manifest
        admin = User.query.filter_by(username="admin").one()
        passed = verify_installation(admin)
        assert passed.status == "pass"
        assert passed.checked_count == 1
        assert AuditEvent.query.filter_by(
            event_code="validation.installation_verified",
            object_id=passed.id, outcome="success").count() == 1

        # Python-runtime payloads legitimately contain relative symlinks.
        # A manifest entry therefore records the exact link target and the
        # checksum of the resolved in-payload file content.
        (payload / "linked.txt").symlink_to("app.txt")
        manifest_payload = json.loads(manifest.read_text(encoding="utf-8"))
        manifest_payload["files"].append({
            "path": "linked.txt",
            "sha256": hashlib.sha256(b"expected").hexdigest(),
            "size": 8, "type": "symlink", "link": "app.txt"})
        manifest.write_text(json.dumps(manifest_payload), encoding="utf-8")
        linked = verify_installation(admin)
        assert linked.status == "pass"
        assert linked.checked_count == 2
        (payload / "linked.txt").unlink()
        manifest_payload["files"] = manifest_payload["files"][:1]
        manifest.write_text(json.dumps(manifest_payload), encoding="utf-8")

        (payload / "app.txt").write_text("tampered", encoding="utf-8")
        failed = verify_installation(admin)
        assert failed.status == "fail"
        assert failed.mismatch_count == 1
        details = json.loads(failed.details_json)
        assert details["mismatches"][0]["path"] == "app.txt"
        assert AuditEvent.query.filter_by(
            event_code="validation.installation_verified",
            object_id=failed.id, outcome="failed").count() == 1


def test_release_payload_contract_covers_bundle_includes():
    """GX-VAL-01/04/08: archive contents and installer payload cannot diverge."""
    build_bundle = _load_script_module(
        "validation_build_bundle", "scripts/build_bundle.py")
    installer = _load_script_module(
        "validation_source_installer", "scripts/install.py")
    payload_items = set(installer.PAYLOAD_ITEMS)
    assert installer.PAYLOAD_ITEMS == list(install_payload.PAYLOAD_ITEMS)
    assert tuple(installer.REQUIRED_PAYLOAD_FILES) == tuple(
        install_payload.REQUIRED_PAYLOAD_FILES)
    assert "release/installation-manifest.json" in tuple(
        install_payload.REQUIRED_PAYLOAD_FILES)
    for required in ("docs", "tests", "packaging", "Manuals-Doc",
                     "assets", "README.md", "CHANGELOG.md", "install.sh"):
        assert required in payload_items

    uncovered_include_roots = []
    for item, _category in build_bundle.INCLUDE:
        first = item.split("/", 1)[0]
        if item not in payload_items and first not in payload_items:
            uncovered_include_roots.append(item)
    assert uncovered_include_roots == []

    covered_samples = [
        (None, "docs/validation-pack/README.md", "docs"),
        (None, "tests/gx_traceability.json", "gx-tests"),
        (None, "app/toctl", "frozen-app"),
    ]
    assert build_bundle.uncopied_manifest_paths(covered_samples) == []
    assert build_bundle.uncopied_manifest_paths([
        (None, "build-only artifact", "build")]) == ["build-only artifact"]

    complete_payload = []
    for item in install_payload.PAYLOAD_ITEMS:
        rel = item if item in install_payload.PAYLOAD_FILES else item + "/file"
        complete_payload.append((None, rel, "test"))
    assert build_bundle.missing_payload_roots(complete_payload) == []
    without_docs = [row for row in complete_payload
                    if not row[1].startswith("docs/")]
    assert build_bundle.missing_payload_roots(without_docs) == ["docs"]


def test_windows_payload_stages_validation_evidence_and_manifest(tmp_path, monkeypatch):
    """GX-VAL-04/08: the Windows controller payload follows the same evidence contract."""
    windows_build = _load_script_module(
        "validation_build_windows", "build-scripts/build_windows.py")
    for item in ("docs", "Manuals-Doc", "assets", "README.md",
                 "CHANGELOG.md", "install.sh"):
        assert item in windows_build.APP_COPY
    assert "release/installation-manifest.json" in windows_build.REQUIRED_PAYLOAD_PATHS
    for test_file in install_payload.GX_TEST_FILES:
        assert test_file in windows_build.REQUIRED_PAYLOAD_PATHS
    nsi = (REPO_ROOT / "packaging" / "windows" / "app-installer.nsi").read_text()
    for directory in ("docs", "Manuals-Doc", "assets", "tests", "tools"):
        assert f'RMDir /r "$INSTDIR\\{directory}"' in nsi

    payload = tmp_path / "payload"
    monkeypatch.setattr(windows_build, "PAYLOAD", payload)
    windows_build._copy_validation_test_evidence()
    for test_file in install_payload.GX_TEST_FILES:
        assert (payload / test_file).is_file()
    (payload / "release").mkdir(parents=True, exist_ok=True)
    (payload / "release" / "release.json").write_text(
        json.dumps({"version": "test", "build": "abc123"}), encoding="utf-8")

    count = windows_build.write_installation_manifest(
        payload, name="windows-test", version="test", build="abc123")
    manifest = json.loads((payload / "release" /
                           "installation-manifest.json").read_text(encoding="utf-8"))
    paths = {entry["path"] for entry in manifest["files"]}
    assert count == len(manifest["files"])
    assert manifest["kind"] == "arktos-cryosphere-installation-manifest"
    assert manifest["platform"] == "windows-amd64"
    assert "release/installation-manifest.json" not in paths
    assert set(install_payload.GX_TEST_FILES) <= paths
    stub = payload / "tests" / "bb_local_stub.py"
    entry = next(row for row in manifest["files"]
                 if row["path"] == "tests/bb_local_stub.py")
    assert entry["sha256"] == hashlib.sha256(stub.read_bytes()).hexdigest()


def test_windows_embedded_python_paths_are_build_deterministic(tmp_path):
    """The installer must not mutate payload files covered by the checksum manifest."""
    windows_build = _load_script_module(
        "validation_build_windows_pth", "build-scripts/build_windows.py")
    python_dir = tmp_path / "python"
    python_dir.mkdir()
    pth = python_dir / "python312._pth"
    pth.write_text("python312.zip\n.\n", encoding="utf-8")

    windows_build._finalise_embedded_python_paths(
        python_dir, ("..\\site-packages", ".."))
    first = pth.read_bytes()
    windows_build._finalise_embedded_python_paths(
        python_dir, ("..\\site-packages", ".."))

    assert pth.read_bytes() == first
    assert first.endswith(b"..\\site-packages\r\n..\r\n")


def test_source_installer_copy_supports_complete_manifest_verification(
        app, tmp_path, monkeypatch):
    """GX-VAL-04: a normal copied payload can pass the manifest it ships."""
    installer = _load_script_module(
        "validation_source_installer_copy", "scripts/install.py")
    package = tmp_path / "package"
    package.mkdir()
    _write_minimal_release_package(package)
    entries = _write_package_manifest(package)
    payload = tmp_path / "installed"
    data = tmp_path / "data"
    (data / "certs").mkdir(parents=True)
    monkeypatch.setattr(installer, "REPO", package)

    installer._copy_payload(payload, data)

    for item in validation_pack_index():
        assert (payload / item["path"]).is_file()
    assert (payload / "tests" / "gx_traceability.json").is_file()
    assert (payload / "release" / "installation-manifest.json").is_file()
    with app.app_context():
        app.config["VALIDATION_INSTALL_ROOT"] = str(payload)
        app.config.pop("VALIDATION_INSTALL_MANIFEST", None)
        admin = User.query.filter_by(username="admin").one()
        result = verify_installation(admin)
        assert result.status == "pass"
        assert result.checked_count == len(entries)
        assert result.missing_count == 0
        assert result.mismatch_count == 0


def test_frozen_installer_copy_uses_same_complete_payload_contract(tmp_path):
    """GX-VAL-01/04/08: the frozen installer does not strand evidence files."""
    package = tmp_path / "package"
    package.mkdir()
    _write_minimal_release_package(package)
    _write_package_manifest(package)
    app_src = package / "app"
    app_src.mkdir()
    (app_src / "toctl").write_text("binary\n", encoding="utf-8")
    payload = tmp_path / "installed"
    args = types.SimpleNamespace(dry_run=False, upgrade=False)

    from testorchestrator import cli
    cli._copy_install_payload(
        args, payload, tmp_path / "data", tmp_path / "config", app_src, package)

    assert (payload / "app" / "toctl").is_file()
    for item in validation_pack_index():
        assert (payload / item["path"]).is_file()
    assert (payload / "tests" / "gx_traceability.json").is_file()
    assert (payload / "release" / "installation-manifest.json").is_file()


def test_operational_verification_scripts_cover_every_gx_requirement():
    """GX-VAL-01: every Delta-3 requirement has a verification row."""
    spec = (REPO_ROOT / "docs" / "tm" /
            "TestManagement_Specification_Delta_3.md").read_text(encoding="utf-8")
    document = (REPO_ROOT / "docs" / "validation-pack" /
                "operational-verification.md").read_text(encoding="utf-8")
    requirement_pattern = re.compile(
        rf"^- ({REQUIREMENT_ID_PATTERN})\b", re.MULTILINE)
    row_pattern = re.compile(
        rf"^\| ({REQUIREMENT_ID_PATTERN}) \|", re.MULTILINE)
    required = set(requirement_pattern.findall(spec))
    scripted = set(row_pattern.findall(document))
    assert required
    assert scripted == required


def test_traceability_index_covers_every_gx_requirement_and_ships_references():
    """GX-VAL-08: the exact index is complete and every referenced test ships."""
    spec = (REPO_ROOT / "docs" / "tm" /
            "TestManagement_Specification_Delta_3.md").read_text(encoding="utf-8")
    required = set(re.findall(
        rf"^- ({REQUIREMENT_ID_PATTERN})\b", spec, re.MULTILINE))
    index = json.loads((REPO_ROOT / "tests" / "gx_traceability.json").read_text(
        encoding="utf-8"))
    indexed = set(index["requirements"]) | set(index.get("pending_evidence", {}))
    assert indexed == required

    build_bundle = _load_script_module(
        "validation_traceability_build_bundle", "scripts/build_bundle.py")
    shipped_files = {item for item, _category in build_bundle.INCLUDE}
    assert set(install_payload.GX_TEST_FILES) <= shipped_files
    assert "tests/bb_local_stub.py" in shipped_files
    assert set(install_payload.GX_TEST_FILES) <= set(
        install_payload.REQUIRED_PAYLOAD_FILES)
    for test_file in install_payload.GX_TEST_FILES:
        assert (REPO_ROOT / test_file).is_file()
    referenced = {node.split("::", 1)[0]
                  for entries in index["requirements"].values()
                  for node in entries}
    assert referenced <= shipped_files
    for node in {node for entries in index["requirements"].values()
                 for node in entries if "::" in node}:
        filename, test_name = node.split("::", 1)
        source = (REPO_ROOT / filename).read_text(encoding="utf-8")
        assert f"def {test_name}(" in source


def test_periodic_report_event_lists_are_not_truncated(app):
    """GX-VAL-06: a busy period does not silently drop change evidence."""
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=1)
        marker = "validation periodic completeness marker"
        rows = []
        for index in range(501):
            rows.append(AuditEvent(
                occurred_at=start + timedelta(seconds=index),
                username="admin", event="settings.changed",
                detail=f"{marker} {index}",
                detail_full=f"{marker} {index}",
                actor_key="admin", event_code="settings.changed",
                outcome="success", source="system"))
        db.session.add_all(rows)
        db.session.flush()
        report = generate_periodic_report(start, end + timedelta(seconds=1), admin)
        content = json.loads(report.content_json)
        matching = [row for row in content["configuration_changes"]
                    if str(row["detail"]).startswith(marker)]
        assert len(matching) == 501


def test_periodic_report_includes_classified_legacy_events(app):
    """GX-VAL-06: pre-chain rows are evidence too; blank immutable codes are classified."""
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=1)
        rows = [
            ("user.project_access", "legacy membership evidence"),
            ("settings.updated", "legacy configuration evidence"),
            ("backup.restore_applied", "legacy restore evidence"),
        ]
        for index, (event, detail) in enumerate(rows):
            db.session.add(AuditEvent(
                occurred_at=start + timedelta(seconds=index),
                username="admin", event=event, detail=detail,
                detail_full=detail, actor_key="admin", event_code="",
                outcome="success", source="system"))
        db.session.flush()
        report = generate_periodic_report(start, end + timedelta(seconds=1), admin)
        content = json.loads(report.content_json)
        assert any(row["detail"] == "legacy membership evidence"
                   for row in content["users_roles_and_access_changes"])
        assert any(row["detail"] == "legacy configuration evidence"
                   for row in content["configuration_changes"])
        assert any(row["detail"] == "legacy restore evidence"
                   for row in content["backup_restore_events"])


def test_periodic_report_content_and_signing_api(app, client):
    """GX-VAL-06: periodic report has required sections and is signable."""
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=7)
        db.session.add(OperationalLogIntegrityRun(
            id="periodic-operational-verification-test", trigger_source="scheduled",
            started_at=start + timedelta(hours=1),
            finished_at=start + timedelta(hours=1, seconds=2), status="verified",
            first_failing_sequence=None, failure_nature="", failure_message="",
            checked_count=3, last_sequence=3, last_hash="y" * 64,
            seal_count=1, external_status="not_configured",
            created_by_user_id=None, created_by_key="system"))
        db.session.flush()
        report = generate_periodic_report(start, end, admin)
        content = json.loads(report.content_json)
        for key in ("users_and_roles", "users_roles_and_access_changes", "configuration_changes",
                    "electronic_signature_counts", "audit_review_coverage",
                    "integrity_verification_history", "alarms_and_resolution",
                    "backup_restore_events", "open_exceptions", "system"):
            assert key in content
        assert any(row["chain"] == "operational_log"
                   and row["id"] == "periodic-operational-verification-test"
                   for row in content["integrity_verification_history"])
        report_id = report.id

    with app.app_context():
        headers = _token()
    response = client.post(
        f"/tm/api/v1/validation/periodic-reports/{report_id}/sign",
        json={"signature_password": PASSWORD,
              "signature_comment": "reviewed for validation"},
        headers=headers)
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["object_type"] == "validation_periodic_report"
    duplicate = client.post(
        f"/tm/api/v1/validation/periodic-reports/{report_id}/sign",
        json={"signature_password": PASSWORD}, headers=headers)
    assert duplicate.status_code == 409


def test_periodic_signing_ui_matches_authentication_method(app, client, monkeypatch):
    """GX-VAL-06/GX-SIG: browser signing offers password or IdP re-auth correctly."""
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        end = datetime.now(timezone.utc)
        report = generate_periodic_report(end - timedelta(days=1), end, admin)
        db.session.commit()
        report_id = report.id
    login(client, "admin")
    path = f"/system/validation/reports/periodic/{report_id}"

    local_html = client.get(path).get_data(as_text=True)
    assert 'name="signature_password"' in local_html
    assert "Re-authenticate with identity provider" not in local_html

    from testorchestrator.tm import signatures
    monkeypatch.setattr(signatures, "authentication_methods",
                        lambda _user: ("oidc",))
    monkeypatch.setattr(signatures, "external_signing_provider",
                        lambda _user: ("oidc", "identity-provider-1"))
    sso_html = client.get(path).get_data(as_text=True)
    assert 'name="signature_password"' not in sso_html
    assert "Re-authenticate with identity provider" in sso_html
    assert "/login/sso/signing/oidc/identity-provider-1" in sso_html
    assert "Fresh OIDC authentication within the last five minutes" in sso_html


def test_restore_report_links_post_restore_verification(app):
    """GX-VAL-07: restore evidence reports who/what/when and verification result."""
    with app.app_context():
        payload = {"manifest": {"created_utc": "2026-01-01T00:00:00+00:00",
                                "app_version": "2.9.0",
                                "db_revision": "abc123"},
                   "sections": {}}
        report = {"restored": {"settings": 3}, "skipped": [], "attention": []}
        row = create_restore_report(payload, report, "replace", "admin")
        db.session.commit()
        assert row.status == "pending"
        initial = restore_report_content(row)
        initial_payload = dict(initial)
        initial_hash = initial_payload.pop("content_hash")
        assert initial_hash == content_hash(initial_payload)
        run = AuditIntegrityRun(
            id="restore-verify-test", trigger_source="restore",
            started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc), status="verified",
            first_failing_sequence=0, failure_nature="", failure_message="",
            checked_count=1, last_sequence=1, last_hash="x" * 64,
            seal_count=0, external_status="not-configured",
            created_by_user_id=None, created_by_key="system")
        db.session.add(run)
        db.session.flush()
        update_restore_report_verification(run)
        db.session.commit()
        content = restore_report_content(db.session.get(ValidationRestoreReport, row.id))
        assert content["status"] == "pass"
        assert content["verification"]["status"] == "verified"
        assert content["verification"]["run_id"] == "restore-verify-test"
        assert content["sections"] == {"settings": 3}
        assert content["actor"] == "admin"
        verification_payload = dict(content)
        verification_hash = verification_payload.pop("content_hash")
        assert verification_hash == content_hash(verification_payload)


def test_apply_restore_writes_report_atomically(app):
    """GX-VAL-07: the restore transaction commits evidence with the restore."""
    from testorchestrator import backup as bk
    with app.app_context():
        before = ValidationRestoreReport.query.count()
        payload = bk.decrypt_backup(
            bk.create_backup(app, "backup-passphrase-123"),
            "backup-passphrase-123")
        report = bk.apply_restore(app, payload, "replace", "admin")
        assert report["restored"]
        rows = ValidationRestoreReport.query.all()
        assert len(rows) == before + 1
        row = rows[-1]
        assert row.status == "pending"
        content = restore_report_content(row)
        assert content["actor"] == "admin"
        assert content["mode"] == "replace"
        assert content["sections"]
        # The restore audit event and the report evidence are both durable
        # after the single restore transaction commits.
        event = db.session.get(AuditEvent, row.restore_audit_event_id)
        assert event is not None
        assert "restore" in (event.event or "")


def test_validation_browser_overview_and_pack_download(app, client):
    """GX-VAL-01/02/08: browser exposes pack and generated requirement/test list."""
    login(client, "admin")
    response = client.get("/system/validation")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    for text in ("System information", "Installation verification",
                 "Configuration baselines", "Periodic validation review",
                 "Restore evidence reports", "Validation pack"):
        assert text in html
    assert "build-generated release checksum manifest" in html
    assert "signed-release checksum manifest" not in html

    archive_response = client.get("/system/validation/pack.zip")
    assert archive_response.status_code == 200
    archive = zipfile.ZipFile(BytesIO(archive_response.data))
    names = set(archive.namelist())
    for item in validation_pack_index():
        assert item["path"] in names
    assert "docs/validation-pack/generated-event-catalogue.md" in names
    catalogue = archive.read(
        "docs/validation-pack/generated-event-catalogue.md").decode()
    assert "Severity guidance" in catalogue
    assert "`operational.clock_anomaly`" in catalogue
    assert "| operational |" in catalogue
    assert "| critical |" in catalogue
    trace = archive.read(
        "docs/validation-pack/generated-test-traceability.md").decode()
    assert "GX-VAL-03" in trace
    assert "tests/test_tm_validation_support.py" in trace
    assert "## GX-AUD-03" in trace
    assert ("tests/test_tm_audit_foundation.py::"
            "test_mandatory_reason_refusal_and_policy_extension") in trace
    assert "## GX-VAL-08" in trace
    assert "## GX-G01" in trace
    assert "No automated test entry is recorded" in trace
    assert "## GX-MIG-04" in trace
    assert ("tests/test_tm_delta3_acceptance.py::"
            "test_shipped_scale_evidence_meets_acceptance_thresholds") in trace
    assert "pending-scale-evidence" not in trace
    scale_evidence = json.loads(archive.read(
        "docs/tm/evidence/delta3-scale-performance.json").decode())
    assert scale_evidence["result"] == "pass"
    migration = scale_evidence["migration_rehearsal"]
    assert migration["generated_legacy_rows"] == 5_000_000
    assert migration["duration_seconds"] < (
        scale_evidence["thresholds"]["migration_maintenance_window_seconds"])


def test_validation_rest_parity_and_openapi(app, client):
    """GX-G04/GX-VAL: admin REST endpoints exist and OpenAPI describes them."""
    with app.app_context():
        headers = _token()
    info = client.get("/tm/api/v1/validation/system-info", headers=headers)
    assert info.status_code == 200
    assert len(info.get_json()["configuration_baseline_hash"]) == 64

    created = client.post("/tm/api/v1/validation/configuration-baselines",
                          json={"name": "api baseline"}, headers=headers)
    assert created.status_code == 201, created.get_json()
    baseline_id = created.get_json()["id"]
    compared = client.post(
        f"/tm/api/v1/validation/configuration-baselines/{baseline_id}/compare",
        json={}, headers=headers)
    assert compared.status_code == 201
    assert compared.get_json()["difference_count"] == 0

    periodic = client.post("/tm/api/v1/validation/periodic-reports",
                           json={"period_start": "2026-01-01",
                                 "period_end": "2026-01-31"}, headers=headers)
    assert periodic.status_code == 201
    assert "audit_review_coverage" in periodic.get_json()["content"]

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert openapi.status_code == 200
    document = openapi.get_json()
    for path in ("/validation/system-info", "/validation/installation/verify",
                 "/validation/configuration-baselines",
                 "/validation/periodic-reports", "/validation/restore-reports"):
        assert path in document["paths"]
    schemas = document["components"]["schemas"]
    for name in ("ValidationInstallationCheck", "ValidationConfigurationBaseline",
                 "ValidationConfigurationComparison", "ValidationPeriodicReport",
                 "ValidationRestoreReport"):
        assert name in schemas


def test_validation_detail_pages_render(app, client):
    """Browser detail/printable pages render generated comparison, periodic and restore evidence."""
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        baseline = create_configuration_baseline(admin, name="render")
        comparison = compare_configuration_baseline(baseline, actor_user=admin)
        end = datetime.now(timezone.utc)
        periodic = generate_periodic_report(end - timedelta(days=1), end, admin)
        restore = create_restore_report(
            {"manifest": {"created_utc": "2026-01-01T00:00:00+00:00"}},
            {"restored": {"settings": 1}, "skipped": [], "attention": []},
            "fresh", "admin")
        db.session.commit()
        ids = (comparison.id, periodic.id, restore.id)
    login(client, "admin")
    comparison_id, periodic_id, restore_id = ids
    for path in (f"/system/validation/comparisons/{comparison_id}",
                 f"/system/validation/reports/periodic/{periodic_id}",
                 f"/system/validation/restore-reports/{restore_id}"):
        response = client.get(path)
        assert response.status_code == 200, (path, response.status_code)
    periodic_html = client.get(
        f"/system/validation/reports/periodic/{periodic_id}").get_data(as_text=True)
    assert "Audit review coverage" in periodic_html
    assert "Signature evidence on printout" in periodic_html


def test_restore_report_update_barrier_is_terminal_state_machine(app):
    """GX-VAL-07: restore facts are immutable while the single verification update is allowed."""
    with app.app_context():
        row = create_restore_report(
            {"manifest": {"created_utc": "2026-01-01T00:00:00+00:00"}},
            {"restored": {"settings": 1}, "skipped": [], "attention": []},
            "fresh", "admin")
        db.session.commit()
        row.mode = "tampered"
        with pytest.raises((OperationalError, IntegrityError)):
            db.session.flush()
        db.session.rollback()

        row = db.session.get(ValidationRestoreReport, row.id)
        row.verification_status = "verified"
        row.status = "pass"
        row.content_hash = "0" * 64
        db.session.flush()
        db.session.commit()
        row.status = "tampered"
        with pytest.raises((OperationalError, IntegrityError)):
            db.session.flush()
        db.session.rollback()
