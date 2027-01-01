"""Defect-driven branch coverage for upgrade, updater and database migration."""

import json
import os
import sqlite3
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import (Boolean, Column, DateTime, Integer, LargeBinary,
                        MetaData, String, Table, create_engine, text)

import testorchestrator as package
from testorchestrator import downgrade_guard as dg
from testorchestrator import install_identity as ident
from testorchestrator import pgmigrate
from testorchestrator import settings as settings_mod
from testorchestrator import updater
from testorchestrator.backup import (_enter_maintenance, _exit_maintenance,
                                     maintenance_active)
from testorchestrator.execution import Execution, ExecutionState, Project
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent
from tests.conftest import login


# ---------------------------------------------------------------------------
# Downgrade guard and active-backend assessment
# ---------------------------------------------------------------------------


def _minimal_migration_chain(root):
    versions = root / "versions"
    versions.mkdir(parents=True)
    (versions / "0001_base.py").write_text(
        "revision = '0001'\ndown_revision = None\n", encoding="utf-8")
    (versions / "0002_next.py").write_text(
        "revision = '0002'\ndown_revision = '0001'\n", encoding="utf-8")
    return root


def test_down_revision_parser_accepts_alembic_spellings():
    import re
    cases = (
        ("", []),
        ("down_revision = None", []),
        ("down_revision = 'abc123'", ["abc123"]),
        ("down_revision = ('aa', 'bb')", ["aa", "bb"]),
        ("down_revision = ['aa', 'bb']", ["aa", "bb"]),
        ("down_revision = revision_lookup_missing", []),
    )
    for line, expected in cases:
        assert dg._parse_down_revisions(re, line) == expected


def test_migration_revisions_skips_unreadable_and_non_revision_files(
        tmp_path, monkeypatch):
    root = _minimal_migration_chain(tmp_path / "migrations")
    versions = root / "versions"
    (versions / "not_a_migration.py").write_text(
        "# no revision assignment\n", encoding="utf-8")
    unreadable = versions / "0003_unreadable.py"
    unreadable.write_text(
        "revision = '0003'\ndown_revision = '0002'\n", encoding="utf-8")
    real_read_text = Path.read_text

    def refusing_read_text(path, *args, **kwargs):
        if path == unreadable:
            raise OSError("permission denied")
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refusing_read_text)
    revisions = dg._migration_revisions(__import__("re"), root)
    assert revisions["0001"] == []
    assert revisions["0002"] == ["0001"]
    assert "0003" not in revisions
    assert "not_a_migration" not in revisions


def test_payload_chain_requires_at_least_one_revision(tmp_path):
    root = tmp_path / "empty-migrations"
    (root / "versions").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="no migration revisions"):
        dg._payload_chain(root)


def test_payload_chain_reports_multiple_heads_honestly(tmp_path):
    root = _minimal_migration_chain(tmp_path / "migrations")
    (root / "versions" / "0003_branch.py").write_text(
        "revision = '0003'\ndown_revision = '0001'\n", encoding="utf-8")
    heads, revisions = dg._payload_chain(root)
    assert heads == ["0002", "0003"]
    assert set(revisions) == {"0001", "0002", "0003"}


def test_read_stamp_returns_empty_for_unreadable_and_empty_tables(tmp_path):
    missing_parent = tmp_path / "missing" / "testorchestrator.db"
    assert dg._read_stamp(missing_parent) == ""
    database = tmp_path / "empty-stamp.db"
    conn = sqlite3.connect(database)
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
    conn.commit()
    conn.close()
    assert dg._read_stamp(database) == ""


def test_read_database_uri_read_failure_is_explicit_error(tmp_path):
    (tmp_path / "database.uri").mkdir()
    uri, error = dg._read_database_uri(tmp_path)
    assert uri == ""
    assert "database.uri unreadable" in error


def test_postgres_probe_timeout_is_unverifiable(tmp_path, monkeypatch):
    probe = tmp_path / "python"
    probe.write_text("#!/bin/sh\n", encoding="utf-8")

    def timeout_run(*args, **kwargs):
        import subprocess
        raise subprocess.TimeoutExpired(args[0], kwargs.get("timeout"))

    monkeypatch.setattr("subprocess.run", timeout_run)
    backend, stamp, error = dg._probe_postgres_stamp(
        "postgresql+psycopg://u:p@example/db", probe)
    assert backend == "postgresql"
    assert stamp == ""
    assert "did not answer within" in error


def test_read_active_stamp_rejects_unrecognized_backend(tmp_path):
    (tmp_path / "database.uri").write_text(
        "mysql://u:p@example/db", encoding="utf-8")
    backend, stamp, error = dg.read_active_stamp(tmp_path, None)
    assert backend == "unknown"
    assert stamp == ""
    assert "unrecognized backend" in error


def test_read_active_stamp_reads_sqlite_file_even_when_unstamped(tmp_path):
    database = tmp_path / "testorchestrator.db"
    sqlite3.connect(database).close()
    backend, stamp, error = dg.read_active_stamp(tmp_path, None)
    assert backend == "sqlite"
    assert stamp == ""
    assert error == ""


def test_check_install_allowed_active_reports_current_backend(tmp_path):
    root = _minimal_migration_chain(tmp_path / "migrations")
    data = tmp_path / "data"
    data.mkdir()
    database = data / "testorchestrator.db"
    conn = sqlite3.connect(database)
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
    conn.execute("INSERT INTO alembic_version VALUES ('0002')")
    conn.commit()
    conn.close()
    assessment = dg.check_install_allowed_active(data, root, None)
    assert assessment.verdict is dg.Verdict.CURRENT
    assert "sqlite" in assessment.detail


def test_check_install_allowed_active_reports_empty_active_database(tmp_path):
    root = _minimal_migration_chain(tmp_path / "migrations")
    data = tmp_path / "data"
    data.mkdir()
    sqlite3.connect(data / "testorchestrator.db").close()
    with pytest.raises(dg.DowngradeRefused, match="carries no readable"):
        dg.check_install_allowed_active(data, root, None)


# ---------------------------------------------------------------------------
# Install identity and rename execution
# ---------------------------------------------------------------------------


def test_path_join_preserving_separator_handles_empty_parent():
    assert ident._path_join_preserving_separator("", "child") == "child"
    assert ident._path_join_preserving_separator(
        r"C:\ProgramData", "child") == r"C:\ProgramData\child"
    assert ident._path_join_preserving_separator(
        "/var/lib", "child") == "/var/lib/child"


def test_dynamic_windows_data_pair_infers_only_canonical_buildbot_home():
    assert ident._dynamic_windows_data_pair(None) is None
    assert ident._dynamic_windows_data_pair(
        r"D:\ProgramData\Arktos Cryosphere\worker") is None
    assert ident._dynamic_windows_data_pair(
        r"D:\ProgramData\Other Product\buildbot") is None
    pair = ident._dynamic_windows_data_pair(
        "D:\\ProgramData\\Arktos Cryosphere\\buildbot\\")
    assert pair == (
        r"D:\ProgramData\TestOrchestrator",
        r"D:\ProgramData\Arktos Cryosphere")


def test_same_resolved_path_truth_table(tmp_path, monkeypatch):
    real = tmp_path / "real"
    real.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    assert ident._same_resolved_path(real, real) is True
    assert ident._same_resolved_path(real, other) is False

    def broken_resolve(self, strict=False):
        raise OSError("cannot resolve")

    monkeypatch.setattr(Path, "resolve", broken_resolve)
    assert ident._same_resolved_path(real, real) is False


def test_plan_path_rename_ignores_completed_compatibility_link(tmp_path):
    legacy = tmp_path / "legacy"
    new = tmp_path / "new"
    new.mkdir()
    legacy.symlink_to(new, target_is_directory=True)
    entry, conflict = ident.plan_path_rename("data", legacy, new)
    assert entry is None
    assert conflict == ""


def test_plan_path_rename_reports_two_real_directory_conflict(tmp_path):
    legacy = tmp_path / "legacy"
    new = tmp_path / "new"
    legacy.mkdir()
    new.mkdir()
    entry, conflict = ident.plan_path_rename("data", legacy, new)
    assert entry is None
    assert "both legacy" in conflict
    assert str(legacy) in conflict
    assert str(new) in conflict


def test_plan_path_rename_reports_unresolved_symlink_conflict(tmp_path):
    legacy = tmp_path / "legacy"
    target = tmp_path / "elsewhere"
    target.mkdir()
    legacy.symlink_to(target, target_is_directory=True)
    entry, conflict = ident.plan_path_rename(
        "data", legacy, tmp_path / "new")
    assert entry is None
    assert "is a symlink" in conflict


def test_plan_path_rename_treats_same_or_missing_legacy_as_noop(tmp_path):
    same = tmp_path / "same"
    same.mkdir()
    entry, conflict = ident.plan_path_rename("data", same, same)
    assert entry is None
    assert conflict == ""
    entry, conflict = ident.plan_path_rename(
        "data", tmp_path / "absent", tmp_path / "new")
    assert entry is None
    assert conflict == ""


def test_plan_path_rename_returns_move_for_real_legacy_layout(tmp_path):
    legacy = tmp_path / "legacy"
    new = tmp_path / "new"
    legacy.mkdir()
    entry, conflict = ident.plan_path_rename("data", legacy, new)
    assert entry == ident.PathRename("data", legacy, new)
    assert conflict == ""


def _linux_rename_constants(monkeypatch, tmp_path):
    root = tmp_path / "linux-paths"
    pairs = {
        "payload": (root / "legacy-opt", root / "opt"),
        "data": (root / "legacy-var", root / "var"),
        "config": (root / "legacy-etc", root / "etc"),
    }
    monkeypatch.setattr(ident, "LEGACY_LINUX_PAYLOAD_DIR", str(pairs["payload"][0]))
    monkeypatch.setattr(ident, "LINUX_PAYLOAD_DIR", str(pairs["payload"][1]))
    monkeypatch.setattr(ident, "LEGACY_LINUX_DATA_DIR", str(pairs["data"][0]))
    monkeypatch.setattr(ident, "LINUX_DATA_DIR", str(pairs["data"][1]))
    monkeypatch.setattr(ident, "LEGACY_LINUX_CONFIG_DIR", str(pairs["config"][0]))
    monkeypatch.setattr(ident, "LINUX_CONFIG_DIR", str(pairs["config"][1]))
    return pairs


def test_plan_linux_rename_skips_custom_layouts(monkeypatch, tmp_path):
    _linux_rename_constants(monkeypatch, tmp_path)
    plan = ident.plan_linux_rename(
        str(tmp_path / "custom-payload"), str(tmp_path / "custom-data"),
        str(tmp_path / "custom-config"))
    assert plan.entries == ()
    assert plan.conflicts == ()
    assert not plan.needed


def test_plan_linux_rename_collects_entries_and_conflicts(monkeypatch, tmp_path):
    pairs = _linux_rename_constants(monkeypatch, tmp_path)
    for kind in ("payload", "data"):
        pairs[kind][0].mkdir(parents=True)
    plan = ident.plan_linux_rename(
        str(pairs["payload"][1]), str(pairs["data"][1]), str(pairs["config"][1]))
    assert {entry.kind for entry in plan.entries} == {"payload", "data"}
    assert plan.conflicts == ()
    assert plan.needed
    assert plan.source_path("payload", pairs["payload"][1]) == pairs["payload"][0]
    assert plan.legacy_paths("config") == ()

    pairs["config"][0].mkdir(parents=True)
    pairs["config"][1].mkdir(parents=True)
    conflicted = ident.plan_linux_rename(
        str(pairs["payload"][1]), str(pairs["data"][1]), str(pairs["config"][1]))
    assert any("config" in conflict for conflict in conflicted.conflicts)


def test_execute_linux_rename_refuses_conflicts_before_moving(monkeypatch, tmp_path):
    pairs = _linux_rename_constants(monkeypatch, tmp_path)
    pairs["payload"][0].mkdir(parents=True)
    pairs["payload"][1].mkdir(parents=True)
    (pairs["payload"][0] / "legacy.txt").write_text("legacy", encoding="utf-8")
    (pairs["payload"][1] / "new.txt").write_text("new", encoding="utf-8")
    plan = ident.plan_linux_rename(
        str(pairs["payload"][1]), str(pairs["data"][1]), str(pairs["config"][1]))
    with pytest.raises(RuntimeError, match="cannot migrate") as excinfo:
        ident.execute_linux_rename(plan, log=lambda _msg: None)
    assert "payload" in str(excinfo.value)
    assert (pairs["payload"][0] / "legacy.txt").exists()
    assert (pairs["payload"][1] / "new.txt").exists()


def test_execute_linux_rename_moves_canonical_defaults(monkeypatch, tmp_path):
    pairs = _linux_rename_constants(monkeypatch, tmp_path)
    for kind, (legacy, _new) in pairs.items():
        legacy.mkdir(parents=True)
        (legacy / f"{kind}.txt").write_text(kind, encoding="utf-8")
    plan = ident.plan_linux_rename(
        str(pairs["payload"][1]), str(pairs["data"][1]), str(pairs["config"][1]))
    messages = []
    moved = ident.execute_linux_rename(plan, log=messages.append)
    assert {entry.kind for entry in moved} == {"payload", "data", "config"}
    for kind, (legacy, new) in pairs.items():
        assert (new / f"{kind}.txt").read_text(encoding="utf-8") == kind
        assert legacy.is_symlink()
    assert len(messages) == 3


def test_execute_path_renames_dry_run_leaves_layout_unchanged(tmp_path):
    legacy = tmp_path / "legacy"
    new = tmp_path / "new"
    legacy.mkdir()
    entry = ident.PathRename("data", legacy, new)
    messages = []
    moved = ident.execute_path_renames(
        (entry,), dry_run=True, log=messages.append)
    assert moved == ()
    assert legacy.is_dir()
    assert not new.exists()
    assert "would migrate data" in messages[0]


def test_execute_path_renames_moves_directory_and_leaves_link(tmp_path):
    legacy = tmp_path / "legacy"
    new = tmp_path / "renamed" / "new"
    legacy.mkdir()
    (legacy / "payload.txt").write_text("data", encoding="utf-8")
    entry = ident.PathRename("data", legacy, new)
    messages = []
    moved = ident.execute_path_renames((entry,), log=messages.append)
    assert moved == (entry,)
    assert (new / "payload.txt").read_text(encoding="utf-8") == "data"
    assert legacy.is_symlink()
    assert legacy.resolve() == new.resolve()
    assert "compatibility link" in messages[0]


def test_execute_path_renames_reports_compatibility_link_failure(
        tmp_path, monkeypatch):
    legacy = tmp_path / "legacy"
    new = tmp_path / "new"
    legacy.mkdir()
    entry = ident.PathRename("data", legacy, new)

    def deny_symlink(self, target, target_is_directory=False):
        raise OSError("privilege not held")

    monkeypatch.setattr(Path, "symlink_to", deny_symlink)
    with pytest.raises(RuntimeError, match="could not create"):
        ident.execute_path_renames((entry,), log=lambda _msg: None)
    assert new.exists()
    assert not legacy.exists()


def test_unregister_legacy_systemd_units_dry_run_reports_without_removal(
        tmp_path):
    first = tmp_path / ident.LEGACY_LINUX_SERVICE_FILES[0]
    first.write_text("[Unit]\n", encoding="utf-8")
    messages = []
    removed = ident.unregister_legacy_systemd_units(
        dry_run=True, unit_dir=tmp_path, log=messages.append)
    assert removed == ()
    assert first.exists()
    assert "would unregister" in messages[0]


def test_unregister_legacy_systemd_units_without_root_makes_no_claim(
        tmp_path, monkeypatch):
    first = tmp_path / ident.LEGACY_LINUX_SERVICE_FILES[0]
    first.write_text("[Unit]\n", encoding="utf-8")
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    messages = []
    removed = ident.unregister_legacy_systemd_units(
        unit_dir=tmp_path, log=messages.append)
    assert removed == ()
    assert first.exists()
    assert "manually" in messages[0]


def test_unregister_legacy_systemd_units_removes_files_and_survives_races(
        tmp_path, monkeypatch):
    names = ident.LEGACY_LINUX_SERVICE_FILES[:3]
    for name in names:
        (tmp_path / name).write_text("[Unit]\n", encoding="utf-8")
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(ident.shutil, "which", lambda _name: "/bin/systemctl")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0)

    real_unlink = Path.unlink

    def racing_unlink(path, *args, **kwargs):
        if path.name == names[0]:
            raise FileNotFoundError(path)
        if path.name == names[1]:
            raise OSError("remove denied")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(ident.subprocess, "run", fake_run)
    monkeypatch.setattr(Path, "unlink", racing_unlink)
    messages = []
    removed = ident.unregister_legacy_systemd_units(
        unit_dir=tmp_path, log=messages.append)
    assert removed == (names[2],)
    assert not (tmp_path / names[2]).exists()
    assert calls[0][:3] == ["systemctl", "disable", "--now"]
    assert calls[-1] == ["systemctl", "daemon-reload"]
    assert any("could not remove" in message for message in messages)
    assert any("unregistered legacy" in message for message in messages)


# ---------------------------------------------------------------------------
# Signed updater verification, drain, activation and recovery
# ---------------------------------------------------------------------------


def test_verify_bundle_requires_manifest_signature_files(tmp_path, keypair=None):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    with pytest.raises(updater.UpdateError, match="missing SHA256SUMS"):
        updater.verify_bundle(bundle, tmp_path / "missing-public.pem")


def _rsa_keypair(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = tmp_path / "update-public.pem"
    public.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo))
    return key, public


def _sign_update(key, payload):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    return key.sign(
        payload,
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.MAX_LENGTH),
        hashes.SHA256())


def _signed_bundle(tmp_path, key, files, manifest=None):
    import hashlib
    bundle = tmp_path / "bundle"
    bundle.mkdir(exist_ok=True)
    sums = ""
    for name, content in files.items():
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        sums += f"{hashlib.sha256(content).hexdigest()}  {name}\n"
    (bundle / "SHA256SUMS").write_text(sums, encoding="utf-8")
    (bundle / "SHA256SUMS.sig").write_bytes(_sign_update(key, sums.encode()))
    if manifest is not None:
        (bundle / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8")
    return bundle


def test_verify_bundle_accepts_valid_manifest_and_ignores_malformed_lines(
        tmp_path):
    key, public = _rsa_keypair(tmp_path)
    bundle = _signed_bundle(
        tmp_path, key, {"payload/app.txt": b"payload"},
        {"version": "2.9.0", "platform": updater._platform()})
    sums = bundle / "SHA256SUMS"
    updated = "not-a-digest-line\n" + sums.read_text(encoding="utf-8")
    sums.write_text(updated, encoding="utf-8")
    (bundle / "SHA256SUMS.sig").write_bytes(
        _sign_update(key, updated.encode()))
    verified = updater.verify_bundle(bundle, public)
    assert verified["digests"]["payload/app.txt"]
    assert verified["manifest"]["version"] == "2.9.0"
    assert "not-a-digest-line" not in verified["digests"]


def test_verify_bundle_rejects_missing_signed_payload_file(tmp_path):
    key, public = _rsa_keypair(tmp_path)
    bundle = _signed_bundle(tmp_path, key, {"payload/app.txt": b"payload"})
    (bundle / "payload" / "app.txt").unlink()
    with pytest.raises(updater.UpdateError, match="bundle file missing"):
        updater.verify_bundle(bundle, public)


def _tar_bytes(entries):
    import io
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, content in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return output.getvalue()


def test_apply_update_stages_signed_payload_and_records_checkpoint(app, tmp_path):
    key, public = _rsa_keypair(tmp_path)
    payload_archive = _tar_bytes({"payload/app.txt": b"new version"})
    bundle = _signed_bundle(
        tmp_path, key, {"update.tar.gz": payload_archive},
        {"version": "2.9.0"})
    stage = tmp_path / "stage"
    with app.app_context():
        result = updater.apply_update(
            app, bundle, bundle / "payload", public, stage)
        checkpoint = settings_mod.get("update_checkpoint")
        lock = settings_mod.get("update_lock")
    assert result["status"] == "staged"
    assert result["version"] == "2.9.0"
    assert Path(result["backup"]).exists()
    assert checkpoint["status"] == "staged"
    assert checkpoint["version"] == "2.9.0"
    assert lock is False
    assert (stage / "payload" / "app.txt").read_bytes() == b"new version"


def test_apply_update_rejects_foreign_platform_before_locking(
        app, tmp_path):
    key, public = _rsa_keypair(tmp_path)
    bundle = _signed_bundle(
        tmp_path, key, {"payload/app.txt": b"payload"},
        {"version": "2.9.0", "platform": "definitely-not-this-host"})
    with app.app_context(), pytest.raises(
            updater.UpdateError, match="bundle targets"):
        updater.apply_update(app, bundle, bundle / "payload", public,
                             tmp_path / "stage")
    with app.app_context():
        assert settings_mod.get("update_lock") is not True
        assert settings_mod.get("update_checkpoint") is None


def test_backup_state_skips_missing_paths_and_archives_external_path(tmp_path):
    backup_dir = tmp_path / "backups"
    external = tmp_path / "external-data"
    external.mkdir()
    (external / "state.txt").write_text("state", encoding="utf-8")
    archive = updater.backup_state(
        backup_dir, [tmp_path / "missing", external])
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert "external-data/state.txt" in names
    assert not any("missing" in name for name in names)


def test_prune_backups_removes_stale_partial_archives(tmp_path):
    stale = tmp_path / "backup-20260101T000000Z.tar.gz.part"
    stale.write_bytes(b"partial")
    removed = updater._prune_backups(tmp_path)
    assert removed == 0
    assert not stale.exists()


def test_prune_backups_retains_only_newest_complete_archives(tmp_path):
    for index in range(updater.BACKUP_RETENTION + 2):
        (tmp_path / f"backup-20260101T0000{index:02d}Z.tar.gz").write_bytes(
            b"complete")
    removed = updater._prune_backups(tmp_path)
    remaining = sorted(path.name for path in tmp_path.glob("backup-*.tar.gz"))
    assert removed == 2
    assert len(remaining) == updater.BACKUP_RETENTION
    assert "backup-20260101T000000Z.tar.gz" not in remaining
    assert "backup-20260101T000001Z.tar.gz" not in remaining
    assert "backup-20260101T000011Z.tar.gz" in remaining


def test_drain_times_out_while_execution_remains_active(app, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    with app.app_context():
        project = Project(name="update drain")
        db.session.add(project)
        db.session.flush()
        db.session.add(Execution(project_id=project.id,
                                 state=ExecutionState.RUNNING))
        db.session.commit()
        assert updater.drain(0.02) is False
        assert settings_mod.get("update_lock") is True
        settings_mod.set("update_lock", False)
        db.session.commit()


def test_health_check_reports_database_and_release_state(app, monkeypatch):
    with app.app_context():
        original = app.config.get("RELEASE_METADATA")
        app.config["RELEASE_METADATA"] = {"version": "2.9.0"}
        assert updater.health_check(app) is True
        app.config["RELEASE_METADATA"] = None
        assert updater.health_check(app) is False

        def failing_execute(*args, **kwargs):
            raise RuntimeError("database down")

        monkeypatch.setattr(updater.db.session, "execute", failing_execute)
        assert updater.health_check(app) is False
        app.config["RELEASE_METADATA"] = original


def test_activate_without_existing_live_directory_moves_stage(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "payload.txt").write_text("new", encoding="utf-8")
    result = updater.activate(stage, tmp_path / "live", tmp_path / "backups")
    assert (tmp_path / "live" / "payload.txt").read_text(
        encoding="utf-8") == "new"
    assert not stage.exists()
    assert result["activated"] == str(tmp_path / "live")
    assert not Path(result["retired"]).exists()


def test_activate_retires_existing_live_directory_before_switch(tmp_path):
    stage = tmp_path / "stage"
    live = tmp_path / "live"
    backups = tmp_path / "backups"
    stage.mkdir()
    live.mkdir()
    (stage / "payload.txt").write_text("new", encoding="utf-8")
    (live / "payload.txt").write_text("old", encoding="utf-8")
    result = updater.activate(stage, live, backups)
    retired = Path(result["retired"])
    assert (live / "payload.txt").read_text(encoding="utf-8") == "new"
    assert (retired / "payload.txt").read_text(encoding="utf-8") == "old"
    assert retired.parent == backups


def test_remove_stale_wal_file_tolerates_unlink_failure(tmp_path, monkeypatch):
    wal = tmp_path / "testorchestrator.db-wal"
    wal.write_bytes(b"foreign")

    def deny_unlink(path, *args, **kwargs):
        raise OSError("busy")

    monkeypatch.setattr(Path, "unlink", deny_unlink)
    updater._remove_stale_wal_file(wal)
    assert wal.exists()


def test_recover_rejects_empty_archive_before_extraction(tmp_path):
    archive = tmp_path / "empty.tar.gz"
    with tarfile.open(archive, "w:gz"):
        pass
    with pytest.raises(updater.UpdateError, match="empty or unreadable"):
        updater.recover(archive, tmp_path / "target")
    assert list((tmp_path / "target").iterdir()) == []


def test_recover_rejects_corrupt_archive_without_partial_payload(tmp_path):
    archive = tmp_path / "corrupt.tar.gz"
    archive.write_bytes(b"not a gzip tar archive")
    with pytest.raises(updater.UpdateError, match="unreadable/incomplete"):
        updater.recover(archive, tmp_path / "target")
    assert list((tmp_path / "target").iterdir()) == []


def test_recover_restores_payload_and_removes_foreign_wal_shadow(tmp_path):
    archive = tmp_path / "state.tar.gz"
    archive.write_bytes(_tar_bytes({
        "data/testorchestrator.db": b"SQLite image",
        "data/settings.json": b"{}",
    }))
    target = tmp_path / "target"
    data_dir = target / "data"
    data_dir.mkdir(parents=True)
    wal = data_dir / "testorchestrator.db-wal"
    shm = data_dir / "testorchestrator.db-shm"
    wal.write_bytes(b"foreign wal")
    shm.write_bytes(b"foreign shm")
    result = updater.recover(archive, target)
    assert result["members"] == 2
    assert (data_dir / "testorchestrator.db").read_bytes() == b"SQLite image"
    assert (data_dir / "settings.json").read_bytes() == b"{}"
    assert not wal.exists()
    assert not shm.exists()


def test_remove_db_wal_siblings_preserves_archived_siblings(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    archived_wal = data_dir / "archived.db-wal"
    foreign_shm = data_dir / "archived.db-shm"
    archived_wal.write_bytes(b"archived wal")
    foreign_shm.write_bytes(b"foreign shm")
    updater._remove_db_wal_siblings(
        "data/archived", {"data/archived.db-wal"}, tmp_path)
    assert archived_wal.read_bytes() == b"archived wal"
    assert not foreign_shm.exists()


def test_remove_foreign_wal_siblings_ignores_non_database_names(
        tmp_path, monkeypatch):
    calls = []
    original = updater._remove_db_wal_siblings

    def recording(base, member_set, target_dir):
        calls.append(base)
        return original(base, member_set, target_dir)

    monkeypatch.setattr(updater, "_remove_db_wal_siblings", recording)
    updater._remove_foreign_wal_siblings(
        ["data/app.db", "data/settings.json"], set(), tmp_path)
    assert calls == ["data/app"]


def test_resume_from_checkpoint_requires_recorded_checkpoint(app):
    with app.app_context(), pytest.raises(
            updater.UpdateError, match="no update checkpoint"):
        updater.resume_from_checkpoint(app)


def test_resume_from_checkpoint_reports_recorded_staged_payload(app):
    checkpoint = {"status": "staged", "version": "2.9.0", "backup": "backup.tar.gz"}
    with app.app_context():
        settings_mod.set("update_checkpoint", checkpoint)
        db.session.commit()
        resumed = updater.resume_from_checkpoint(app)
    assert resumed["checkpoint"] == checkpoint
    assert "activate or recover" in resumed["action"]


# ---------------------------------------------------------------------------
# PostgreSQL migration state, validation, connection and initialization
# ---------------------------------------------------------------------------


def test_migration_head_refuses_multiple_heads(monkeypatch):
    import alembic.script
    fake_script = SimpleNamespace(get_heads=lambda: ("head-one", "head-two"))
    monkeypatch.setattr(
        alembic.script.ScriptDirectory, "from_config",
        staticmethod(lambda _cfg: fake_script))
    with pytest.raises(pgmigrate.MigrationError, match="exactly one head") as excinfo:
        pgmigrate.migration_head()
    assert "head-one" in str(excinfo.value)
    assert "head-two" in str(excinfo.value)


def test_store_target_password_delegates_to_encrypted_store(app, monkeypatch):
    import testorchestrator.secrets_store as secrets_store
    seen = {}

    def store(app_obj, name, kind, value, metadata, internal, commit):
        seen.update({
            "app": app_obj, "name": name, "kind": kind, "value": value,
            "metadata": metadata, "internal": internal, "commit": commit})

    monkeypatch.setattr(secrets_store, "store_secret", store)
    with app.app_context():
        pgmigrate._store_target_password(app, "secret-password", commit=False)
    assert seen["app"] is app
    assert seen["name"] == pgmigrate.SECRET_REF
    assert seen["kind"] == "database"
    assert seen["value"] == "secret-password"
    assert seen["metadata"]["purpose"] == "PostgreSQL migration target"
    assert seen["internal"] is True
    assert seen["commit"] is False


def test_store_target_password_requires_or_preserves_existing_credential(app):
    from testorchestrator.execution import SecretRef
    with app.app_context():
        assert SecretRef.query.filter_by(name=pgmigrate.SECRET_REF).first() is None
        with pytest.raises(pgmigrate.MigrationError, match="password is required") as excinfo:
            pgmigrate._store_target_password(app, "")
        assert "first time" in str(excinfo.value)
        row = SecretRef(name=pgmigrate.SECRET_REF, kind="database", encrypted=b"encrypted")
        db.session.add(row)
        db.session.commit()
        pgmigrate._store_target_password(app, "")
        assert SecretRef.query.filter_by(name=pgmigrate.SECRET_REF).one().encrypted == b"encrypted"


def test_state_paths_json_roundtrip_and_chmod_failure_tolerance(
        app, tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(pgmigrate, "state_path", lambda _app: state_file)
    with app.app_context():
        written = pgmigrate.write_state(app, phase="configured", error="")
        assert written["phase"] == "configured"
        assert pgmigrate.read_state(app)["phase"] == "configured"
        assert state_file.stat().st_mode & 0o777 == 0o600

        def failing_chmod(*args, **kwargs):
            raise OSError("chmod unavailable")

        monkeypatch.setattr(os, "chmod", failing_chmod)
        pgmigrate.write_state(app, phase="tested")
        assert pgmigrate.read_state(app)["phase"] == "tested"


def test_paths_honor_instance_and_database_uri_environment(app, monkeypatch,
                                                           tmp_path):
    monkeypatch.setenv("TO_DATABASE_URI_FILE", str(tmp_path / "custom.uri"))
    assert pgmigrate.state_path(app).parent == Path(app.instance_path)
    assert pgmigrate.database_uri_path(app) == tmp_path / "custom.uri"
    assert pgmigrate.activation_path(app).parent == Path(app.instance_path)


@pytest.mark.parametrize(
    "form,message",
    (
        ({"host": "", "database": "db", "username": "u"},
         "host, database and username"),
        ({"host": "h", "database": "db", "username": "u", "port": "abc"},
         "must be an integer"),
        ({"host": "h", "database": "db", "username": "u", "port": "0"},
         "between 1 and 65535"),
        ({"host": "h", "database": "db", "username": "u",
          "sslmode": "invalid"}, "unsupported sslmode"),
    ))
def test_validated_target_fields_refuse_invalid_input(form, message):
    with pytest.raises(pgmigrate.MigrationError, match=message):
        pgmigrate._validated_target_fields(form)


def test_validated_target_fields_trim_and_default_values():
    host, database, username, sslmode, rootcert, port = \
        pgmigrate._validated_target_fields({
            "host": " pg.example ", "database": " appdb ",
            "username": " migration-user ", "port": "",
            "sslrootcert": " /etc/ssl/root.pem "})
    assert host == "pg.example"
    assert database == "appdb"
    assert username == "migration-user"
    assert sslmode == "require"
    assert rootcert == "/etc/ssl/root.pem"
    assert port == 5432


def test_target_url_rendering_query_options_and_failure_fallbacks(
        app, monkeypatch):
    with app.app_context():
        settings_mod.update({
            "pg_target_host": "pg.example",
            "pg_target_port": 5544,
            "pg_target_database": "appdb",
            "pg_target_username": "migrator",
            "pg_target_sslmode": "",
            "pg_target_sslrootcert": "",
        })
        monkeypatch.setattr("testorchestrator.secrets_store.read_secret",
                            lambda _app, _name: "secret")
        url = pgmigrate.target_url(app)
        assert url.host == "pg.example"
        assert url.port == 5544
        assert url.query == {}
        assert pgmigrate.target_uri(app).startswith(
            "postgresql+psycopg://migrator:secret@")
        assert pgmigrate.target_fingerprint(app)
        assert "***" in pgmigrate.redacted_target(app)

        settings_mod.update({
            "pg_target_sslmode": "verify-full",
            "pg_target_sslrootcert": "/etc/ssl/root.pem"})
        query = pgmigrate.target_url(app).query
        assert query["sslmode"] == "verify-full"
        assert query["sslrootcert"] == "/etc/ssl/root.pem"

        def broken_secret(_app, _name):
            raise RuntimeError("secret unreadable")

        monkeypatch.setattr("testorchestrator.secrets_store.read_secret",
                            broken_secret)
        assert pgmigrate.target_fingerprint(app) == ""
        assert pgmigrate.redacted_target(app) == ""


def test_target_url_secret_read_failure_is_migration_error(app, monkeypatch):
    with app.app_context():
        def broken_secret(_app, _name):
            raise RuntimeError("secret unreadable")

        monkeypatch.setattr("testorchestrator.secrets_store.read_secret",
                            broken_secret)
        with pytest.raises(pgmigrate.MigrationError,
                           match="secret unreadable"):
            pgmigrate.target_url(app)


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value

    def scalar(self):
        return self.value


class _FakeConnection:
    def __init__(self, results=None, exc=None):
        self.results = results or {}
        self.exc = exc
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, statement, params=None):
        self.executed.append((str(statement), params))
        if self.exc is not None:
            raise self.exc
        return _ScalarResult(self.results.get(str(statement), ""))


class _FakeEngine:
    def __init__(self, connection):
        self.connection = connection
        self.disposed = False

    def connect(self):
        return self.connection

    def dispose(self):
        self.disposed = True


def test_connection_success_is_redacted_and_persisted(app, monkeypatch):
    results = {
        "SELECT version()": "PostgreSQL 16.1",
        "SELECT current_user": "migrator",
        "SELECT current_database()": "appdb",
    }
    connection = _FakeConnection(results)
    engine = _FakeEngine(connection)
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
    monkeypatch.setattr(pgmigrate, "target_uri",
                        lambda _app: "postgresql+psycopg://u:secret@host/db")
    monkeypatch.setattr(pgmigrate, "target_url",
                        lambda _app: SimpleNamespace(password="secret"))
    monkeypatch.setattr(pgmigrate, "target_fingerprint", lambda _app: "fp")
    monkeypatch.setattr(pgmigrate, "redacted_target", lambda _app: "redacted")
    with app.app_context():
        result = pgmigrate.test_connection(app)
        state = pgmigrate.read_state(app)
    assert result["ok"] is True
    assert result["version"] == "PostgreSQL 16.1"
    assert result["user"] == "migrator"
    assert result["database"] == "appdb"
    assert state["phase"] == "tested"
    assert state["target"] == "redacted"
    assert engine.disposed is True


def test_connection_failure_sanitizes_password_before_persisting(
        app, monkeypatch):
    secret = "migration-secret-password"
    connection = _FakeConnection(exc=RuntimeError(f"password {secret} rejected"))
    engine = _FakeEngine(connection)
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
    monkeypatch.setattr(pgmigrate, "target_uri",
                        lambda _app: f"postgresql+psycopg://u:{secret}@host/db")
    monkeypatch.setattr(pgmigrate, "target_url",
                        lambda _app: SimpleNamespace(password=secret))
    monkeypatch.setattr(pgmigrate, "target_fingerprint", lambda _app: "fp")
    monkeypatch.setattr(pgmigrate, "redacted_target", lambda _app: "redacted")
    with app.app_context(), pytest.raises(
            pgmigrate.MigrationError, match="connection failed"):
        pgmigrate.test_connection(app)
    with app.app_context():
        state = pgmigrate.read_state(app)
    assert secret not in state["error"]
    assert "***" in state["error"]
    assert state["phase"] == "configured"


def _sqlite_shape_database(path, ddl=()):
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for statement in ddl:
            conn.execute(text(statement))
    engine.dispose()
    return engine


def test_target_shape_reports_empty_and_unmanaged_databases(tmp_path,
                                                            monkeypatch):
    empty_path = tmp_path / "empty.db"
    empty_engine = _sqlite_shape_database(empty_path)
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: empty_engine)
    shape = pgmigrate._target_shape("postgresql+psycopg://u:p@host/db")
    assert shape["empty"] is True
    assert shape["tables"] == []
    assert shape["populated_tables"] == []

    unmanaged_path = tmp_path / "unmanaged.db"
    unmanaged_engine = _sqlite_shape_database(
        unmanaged_path, ("CREATE TABLE operator_table (id INTEGER)",))
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: unmanaged_engine)
    shape = pgmigrate._target_shape("postgresql+psycopg://u:p@host/db")
    assert shape["empty"] is False
    assert shape["unmanaged_tables"] == ["operator_table"]


def test_target_shape_reads_revision_and_populated_tables(tmp_path,
                                                          monkeypatch):
    path = tmp_path / "shaped.db"
    engine = _sqlite_shape_database(path, (
        "CREATE TABLE alembic_version (version_num VARCHAR(32))",
        "INSERT INTO alembic_version VALUES ('head-rev')",
        "CREATE TABLE users (id INTEGER)",
        "INSERT INTO users VALUES (1)",
        "CREATE TABLE empty_table (id INTEGER)",
    ))
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
    shape = pgmigrate._target_shape("postgresql+psycopg://u:p@host/db")
    assert shape["alembic_version"] == "head-rev"
    assert shape["populated_tables"] == ["users"]
    assert shape["empty"] is False


def test_target_shape_marks_multiple_revision_rows_unusable(tmp_path,
                                                            monkeypatch):
    path = tmp_path / "multi.db"
    engine = _sqlite_shape_database(path, (
        "CREATE TABLE alembic_version (version_num VARCHAR(32))",
        "INSERT INTO alembic_version VALUES ('one')",
        "INSERT INTO alembic_version VALUES ('two')",
    ))
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
    shape = pgmigrate._target_shape("postgresql+psycopg://u:p@host/db")
    assert shape["alembic_version"] == "multiple"


def _stub_initialize_target(monkeypatch):
    monkeypatch.setattr(
        pgmigrate, "target_uri",
        lambda _app: "postgresql+psycopg://u:secret@host/db")
    monkeypatch.setattr(pgmigrate, "target_url",
                        lambda _app: SimpleNamespace(password="secret"))
    monkeypatch.setattr(pgmigrate, "target_fingerprint", lambda _app: "fp")
    monkeypatch.setattr(pgmigrate, "redacted_target", lambda _app: "redacted")
    monkeypatch.setattr(pgmigrate, "migration_head", lambda: "head-rev")


def test_initialize_schema_sanitizes_inspection_failure(app, monkeypatch):
    _stub_initialize_target(monkeypatch)

    def inspect_failure(_uri):
        raise RuntimeError("password secret visible")

    monkeypatch.setattr(pgmigrate, "_target_shape", inspect_failure)
    with app.app_context(), pytest.raises(
            pgmigrate.MigrationError, match="cannot inspect"):
        pgmigrate.initialize_schema(app)
    with app.app_context():
        state = pgmigrate.read_state(app)
    assert "secret" not in state["error"]
    assert "***" in state["error"]


@pytest.mark.parametrize(
    "shape,message",
    (
        ({"tables": ["users"], "alembic_version": "head-rev",
          "populated_tables": ["users"], "empty": False},
         "already contains application rows"),
        ({"tables": ["users"], "alembic_version": "old-rev",
          "populated_tables": [], "empty": False},
         "incompatible or partial Alembic revision"),
        ({"tables": ["operator"], "alembic_version": "",
          "populated_tables": [], "empty": False,
          "unmanaged_tables": ["operator"]},
         "not empty and is not managed"),
        ({"tables": ["unknown"], "alembic_version": "",
          "populated_tables": [], "empty": False},
         "target is not empty"),
    ))
def test_initialize_schema_refuses_unsafe_target_shapes(
        app, monkeypatch, shape, message):
    _stub_initialize_target(monkeypatch)
    monkeypatch.setattr(pgmigrate, "_target_shape", lambda _uri: shape)
    with app.app_context(), pytest.raises(
            pgmigrate.MigrationError, match=message):
        pgmigrate.initialize_schema(app)


def test_initialize_schema_reuses_empty_at_head_target(app, monkeypatch):
    _stub_initialize_target(monkeypatch)
    monkeypatch.setattr(pgmigrate, "_target_shape", lambda _uri: {
        "tables": ["users"], "alembic_version": "head-rev",
        "populated_tables": [], "empty": False})
    with app.app_context():
        result = pgmigrate.initialize_schema(app)
        state = pgmigrate.read_state(app)
    assert result["already_initialized"] is True
    assert result["alembic_head"] == "head-rev"
    assert state["phase"] == "initialized"
    assert state["target"] == "redacted"


class _DummyAppContext:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def app_context(self):
        return self


def _stub_successful_alembic(monkeypatch, verify_shape):
    shapes = iter(({
        "tables": [], "alembic_version": "", "populated_tables": [],
        "empty": True}, verify_shape))
    monkeypatch.setattr(pgmigrate, "_target_shape", lambda _uri: next(shapes))
    monkeypatch.setattr(package, "create_app", lambda _config: _DummyAppContext())
    calls = []

    def fake_upgrade(directory):
        calls.append(directory)

    monkeypatch.setattr("flask_migrate.upgrade", fake_upgrade)
    return calls


def test_initialize_schema_runs_real_chain_and_records_success(app,
                                                               monkeypatch):
    _stub_initialize_target(monkeypatch)
    calls = _stub_successful_alembic(monkeypatch, {
        "tables": ["users"], "alembic_version": "head-rev",
        "populated_tables": [], "empty": False})
    with app.app_context():
        result = pgmigrate.initialize_schema(app)
        state = pgmigrate.read_state(app)
    assert result["already_initialized"] is False
    assert result["alembic_head"] == "head-rev"
    assert calls == [pgmigrate.migrations_dir()]
    assert state["phase"] == "initialized"


def test_initialize_schema_refuses_post_upgrade_head_mismatch(app,
                                                              monkeypatch):
    _stub_initialize_target(monkeypatch)
    _stub_successful_alembic(monkeypatch, {
        "tables": ["users"], "alembic_version": "wrong-rev",
        "populated_tables": [], "empty": False})
    with app.app_context(), pytest.raises(
            pgmigrate.MigrationError, match="not the expected head"):
        pgmigrate.initialize_schema(app)


# ---------------------------------------------------------------------------
# PostgreSQL copy helpers, integrity comparison and recovery state
# ---------------------------------------------------------------------------


def test_operation_marker_noops_without_operation_or_settings_table():
    writes = []

    class Conn:
        def execute(self, statement, params=None):
            writes.append(params)
            return _ScalarResult(1)

    pgmigrate._write_operation_marker(Conn(), {}, "operation")
    pgmigrate._write_operation_marker(Conn(), {"settings": object()}, "")
    assert writes == []


def test_source_rows_yields_chunked_mappings():
    class Result:
        def __init__(self):
            self.calls = 0

        def fetchmany(self, size):
            self.calls += 1
            if self.calls == 1:
                return [SimpleNamespace(_mapping={"id": 1})]
            if self.calls == 2:
                return [SimpleNamespace(_mapping={"id": 2})]
            return []

    class Conn:
        def execute(self, _statement):
            return Result()

    table = SimpleNamespace(select=lambda: object())
    batches = list(pgmigrate._source_rows(Conn(), table, chunk_size=1))
    assert batches == [[{"id": 1}], [{"id": 2}]]


def test_datetime_and_value_adaptation_boundaries():
    aware = pgmigrate._parse_datetime_value("2026-12-31T23:59:58Z")
    assert aware.tzinfo is not None
    fractional = pgmigrate._parse_datetime_value("2026-12-31 23:59:58.123")
    assert fractional.microsecond == 123000
    seconds = pgmigrate._parse_datetime_value("2026-12-31 23:59:58")
    assert seconds.second == 58
    assert pgmigrate._parse_datetime_value(42) == 42

    bool_column = Column("flag", Boolean)
    dt_column = Column("created_at", DateTime)
    text_column = Column("name", String)
    assert pgmigrate._adapt_value(None, bool_column) is None
    assert pgmigrate._adapt_value(1, bool_column) is True
    assert pgmigrate._adapt_value("unchanged", text_column) == "unchanged"
    converted = pgmigrate._adapt_value("2026-12-31 23:59:58", dt_column)
    assert converted.tzinfo is timezone.utc
    assert pgmigrate._adapt_value(aware, dt_column) is aware

    invalid = pgmigrate._parse_datetime_value("not a date")
    assert invalid == "not a date"


def test_datetime_adapter_raises_with_column_context():
    dt_column = Column("created_at", DateTime)
    with pytest.raises(pgmigrate.MigrationError, match="created_at"):
        pgmigrate._adapt_value("not a date", dt_column)


def test_canonical_value_normalizes_cross_database_types():
    assert pgmigrate._canonical_value(None, String()) == "\x00null"
    assert pgmigrate._canonical_value("true", Boolean()) == "bool:1"
    assert pgmigrate._canonical_value(0, Boolean()) == "bool:0"
    naive = pgmigrate._canonical_value(
        "2026-12-31 23:59:58", DateTime())
    aware = pgmigrate._canonical_value(
        datetime(2026, 12, 31, 23, 59, 58, tzinfo=timezone.utc), DateTime())
    assert naive == aware
    assert pgmigrate._canonical_value("not a date", DateTime()).startswith(
        "ts-raw:")
    assert pgmigrate._canonical_value(b"\x00\xff", LargeBinary()) == "bin:00ff"
    assert pgmigrate._canonical_value("ab", LargeBinary()) == "bin:6162"
    assert pgmigrate._canonical_value(12, Integer()) == "val:12"


def test_table_content_hash_is_deterministic_and_excludes_operation_marker():
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    table = Table(
        "settings", metadata,
        Column("key", String(64), primary_key=True),
        Column("value", String(128)))
    metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(table.insert(), [
            {"key": "z", "value": "last"},
            {"key": "a", "value": "first"},
            {"key": "pg_migration_operation", "value": json.dumps("op")},
        ])
        first = pgmigrate._table_content_hash(conn, table, "sqlite")
        conn.execute(text(
            "DELETE FROM settings WHERE \"key\" = 'pg_migration_operation'"))
        second = pgmigrate._table_content_hash(conn, table, "sqlite")
    assert first == second
    assert len(first) == 64
    engine.dispose()


def test_content_integrity_check_reports_match_mismatch_and_error(
        app, tmp_path, monkeypatch):
    ddl = ("CREATE TABLE coverage_integrity_items "
           "(id INTEGER PRIMARY KEY, flag BOOLEAN, created_at DATETIME, "
           "payload BLOB, name VARCHAR(40))")
    with app.app_context():
        with db.engine.begin() as conn:
            conn.execute(text(ddl))
            conn.execute(text(
                "INSERT INTO coverage_integrity_items VALUES "
                "(1, 1, '2026-12-31 23:59:58', x'00ff', 'same')"))
        target_path = tmp_path / "target.db"
        target_engine = create_engine(f"sqlite:///{target_path}")
        with target_engine.begin() as conn:
            conn.execute(text(ddl))
            conn.execute(text(
                "INSERT INTO coverage_integrity_items VALUES "
                "(1, true, '2026-12-31T23:59:58+00:00', x'00ff', 'same')"))
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: target_engine)
        matched = pgmigrate.content_integrity_check(
            app, "postgresql+psycopg://u:p@example/db",
            tables=["coverage_integrity_items"])
        assert matched["checked"] == 1
        assert matched["mismatches"] == []
        assert matched["error"] == ""

        with target_engine.begin() as conn:
            conn.execute(text(
                "UPDATE coverage_integrity_items SET name = 'different' "
                "WHERE id = 1"))
        mismatched = pgmigrate.content_integrity_check(
            app, "postgresql+psycopg://u:p@example/db",
            tables=["coverage_integrity_items"])
        assert mismatched["mismatches"] == ["coverage_integrity_items"]

        def broken_hash(*args, **kwargs):
            raise RuntimeError("hash exploded")

        monkeypatch.setattr(pgmigrate, "_table_content_hash", broken_hash)
        errored = pgmigrate.content_integrity_check(
            app, "postgresql+psycopg://u:p@example/db",
            tables=["coverage_integrity_items"])
        assert "hash exploded" in errored["error"]
        target_engine.dispose()


def test_quote_sqlite_identifier_escapes_double_quotes():
    assert pgmigrate._quote_sqlite_ident('odd "table"') == \
        '"odd ""table"""'


def test_count_source_rows_uses_target_table_names():
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    table = Table("coverage_count", metadata,
                  Column("id", Integer, primary_key=True))
    metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(table.insert(), [{"id": 1}, {"id": 2}])
        counts, total = pgmigrate._count_source_rows(conn, [table])
    assert counts == {"coverage_count": {"source": 2, "target": 0}}
    assert total == 2
    engine.dispose()


def test_convert_batch_adapts_only_columns_present_in_row():
    metadata = MetaData()
    table = Table(
        "coverage_convert", metadata,
        Column("id", Integer, primary_key=True),
        Column("flag", Boolean),
        Column("created_at", DateTime),
        Column("missing", String))
    rows = pgmigrate._convert_batch([
        {"id": 1, "flag": 1, "created_at": "2026-12-31 23:59:58",
         "unknown": "ignored"}], table)
    assert rows[0]["id"] == 1
    assert rows[0]["flag"] is True
    assert rows[0]["created_at"].tzinfo is timezone.utc
    assert "unknown" not in rows[0]
    assert "missing" not in rows[0]


def test_copy_table_copies_batches_and_reports_progress(monkeypatch):
    metadata = MetaData()
    table = Table(
        "coverage_copy", metadata,
        Column("id", Integer, primary_key=True),
        Column("flag", Boolean),
        Column("created_at", DateTime))
    source_engine = create_engine("sqlite:///:memory:")
    target_engine = create_engine("sqlite:///:memory:")
    metadata.create_all(source_engine)
    metadata.create_all(target_engine)
    batches = [
        [{"id": 1, "flag": 1, "created_at": "2026-12-31 23:59:58"}],
        [{"id": 2, "flag": 0, "created_at": "2026-12-31 23:59:59"}],
    ]
    monkeypatch.setattr(pgmigrate, "_source_rows",
                        lambda _sconn, _table: iter(batches))
    events = []
    with source_engine.connect() as sconn, target_engine.connect() as dconn:
        copied, rows_copied = pgmigrate._copy_table(
            sconn, dconn, table, table, 1, 2, 0, 2,
            lambda **kw: events.append(kw))
        stored = dconn.execute(text("SELECT COUNT(*) FROM coverage_copy")).scalar_one()
        dconn.rollback()
    assert copied == 2
    assert rows_copied == 2
    assert stored == 2
    assert events[0]["rows_copied"] == 0
    assert events[-1]["rows_copied"] == 2
    source_engine.dispose()
    target_engine.dispose()


def test_reset_integer_sequences_updates_only_serial_sequences():
    metadata = MetaData()
    with_sequence = Table("with_sequence", metadata,
                          Column("id", Integer, primary_key=True))
    without_sequence = Table("without_sequence", metadata,
                             Column("id", Integer, primary_key=True))
    empty_sequence = Table("empty_sequence", metadata,
                           Column("id", Integer, primary_key=True))
    calls = []

    class Result:
        def __init__(self, value):
            self.value = value

        def scalar_one(self):
            return self.value

    class Conn:
        def execute(self, statement, params=None):
            sql = str(statement)
            calls.append((sql, params))
            if "pg_get_serial_sequence" in sql:
                if params["table_name"] == "without_sequence":
                    return Result(None)
                return Result(f"{params['table_name']}_seq")
            if "SELECT MAX" in sql:
                if "empty_sequence" in sql:
                    return Result(None)
                return Result(17)
            return Result(None)

    pgmigrate._reset_integer_sequences(
        Conn(), (with_sequence, without_sequence, empty_sequence))
    setvals = [params for sql, params in calls if "setval" in sql]
    assert setvals == [{"seq": "with_sequence_seq", "value": 17}]


def test_verify_row_counts_accepts_equal_counts_and_reports_mismatch():
    pgmigrate._verify_row_counts({"users": {"source": 2, "target": 2}})
    with pytest.raises(pgmigrate.MigrationError, match="row-count mismatch"):
        pgmigrate._verify_row_counts({"users": {"source": 2, "target": 1}})


def test_copy_all_tables_copies_rows_and_writes_operation_marker(
        app, monkeypatch):
    src_meta = MetaData()
    dst_meta = MetaData()
    columns = (
        Column("key", String(64), primary_key=True),
        Column("value", String(128)))
    src_table = Table("settings", src_meta, *columns)
    dst_table = Table(
        "settings", dst_meta,
        Column("key", String(64), primary_key=True),
        Column("value", String(128)))
    source_engine = create_engine("sqlite:///:memory:")
    target_engine = create_engine("sqlite:///:memory:")
    src_meta.create_all(source_engine)
    dst_meta.create_all(target_engine)
    monkeypatch.setattr(pgmigrate, "_reset_integer_sequences",
                        lambda _dconn, _tables: None)
    with source_engine.begin() as conn:
        conn.execute(src_table.insert(), [
            {"key": "a", "value": "1"}, {"key": "b", "value": "2"}])
    events = []
    with app.app_context():
        pgmigrate.write_state(app, operation_id="operation-copy")
        with source_engine.connect() as sconn, target_engine.connect() as dconn:
            row_counts = {"settings": {"source": 2, "target": 0}}
            copied = pgmigrate._copy_all_tables(
                app, sconn, dconn, src_meta, dst_meta, [dst_table],
                row_counts, 2, lambda **kw: events.append(kw))
            assert copied == 2
            assert row_counts["settings"]["target"] == 2
        with target_engine.connect() as check:
            rows = check.execute(text(
                "SELECT \"key\", \"value\" FROM settings ORDER BY \"key\"")).all()
    assert ("a", "1") in rows
    assert ("b", "2") in rows
    marker_values = [value for key, value in rows
                     if key == "pg_migration_operation"]
    assert json.loads(marker_values[0]) == "operation-copy"
    assert events
    source_engine.dispose()
    target_engine.dispose()


def _seed_copy_pair(app, tmp_path, source_rows=3, target_extra_ddl=()):
    ddl = ("CREATE TABLE coverage_copy_items "
           "(id INTEGER PRIMARY KEY, flag BOOLEAN, created_at DATETIME, "
           "payload BLOB, name VARCHAR(40))")
    with db.engine.begin() as conn:
        conn.execute(text(ddl))
        for index in range(1, source_rows + 1):
            conn.execute(text(
                "INSERT INTO coverage_copy_items "
                "(id, flag, created_at, payload, name) VALUES "
                "(:id, :flag, :created, :payload, :name)"),
                {"id": index, "flag": index % 2,
                 "created": "2026-12-31 23:59:5" + str(index % 10),
                 "payload": bytes([index]), "name": f"row-{index}"})
    target_path = tmp_path / "pg-target-copy.db"
    target_engine = create_engine(f"sqlite:///{target_path}")
    with target_engine.begin() as conn:
        conn.execute(text(ddl))
        for statement in target_extra_ddl:
            conn.execute(text(statement))
    return target_engine


def test_copy_data_copies_real_rows_and_leaves_source_writable(
        app, tmp_path, monkeypatch):
    with app.app_context():
        target_engine = _seed_copy_pair(app, tmp_path)
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: target_engine)
        monkeypatch.setattr(pgmigrate, "_reset_integer_sequences",
                            lambda _dconn, _tables: None)
        monkeypatch.setattr(pgmigrate, "state_path",
                            lambda _app: tmp_path / "copy-progress.json")
        result = pgmigrate._copy_data(
            app, "postgresql+psycopg://u:p@example/db",
            pgmigrate._progress_writer(app))
        assert result["row_count"] == 3
        assert result["table_count"] == 1
        assert result["mismatches"] == []
        assert result["content_integrity"]["mismatches"] == []
        assert result["tables"]["coverage_copy_items"] == {
            "source": 3, "target": 3}
        progress = pgmigrate.read_state(app)["progress"]
        assert progress["table"] == "coverage_copy_items"
        assert progress["rows_copied"] == 3
        with target_engine.connect() as conn:
            copied = conn.execute(text(
                "SELECT COUNT(*) FROM coverage_copy_items")).scalar_one()
        assert copied == 3
        with db.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO coverage_copy_items "
                "(id, flag, created_at, payload, name) VALUES "
                "(99, 0, '2027-01-01 00:00:00', x'63', 'after')"))
        target_engine.dispose()


def test_copy_data_refuses_missing_source_table(app, tmp_path, monkeypatch):
    with app.app_context():
        target_engine = _seed_copy_pair(
            app, tmp_path,
            target_extra_ddl=("CREATE TABLE target_only (id INTEGER)",))
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: target_engine)
        with pytest.raises(pgmigrate.MigrationError,
                           match="source is missing"):
            pgmigrate._copy_data(
                app, "postgresql+psycopg://u:p@example/db",
                lambda **kw: None)
        target_engine.dispose()


def test_copy_data_refuses_when_sqlite_write_lock_is_unavailable(
        app, tmp_path, monkeypatch):
    with app.app_context():
        target_engine = _seed_copy_pair(app, tmp_path)
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: target_engine)

        class BusyConnection:
            def execute(self, *_args):
                raise sqlite3.Error("database is locked")

            def close(self):
                pass

        monkeypatch.setattr(pgmigrate.sqlite3, "connect",
                            lambda *args, **kwargs: BusyConnection())
        with pytest.raises(pgmigrate.MigrationError,
                           match="cannot quiesce SQLite"):
            pgmigrate._copy_data(
                app, "postgresql+psycopg://u:p@example/db",
                lambda **kw: None)
        target_engine.dispose()


def test_copy_data_reports_content_integrity_failure(app, tmp_path,
                                                     monkeypatch):
    with app.app_context():
        target_engine = _seed_copy_pair(app, tmp_path)
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: target_engine)
        monkeypatch.setattr(pgmigrate, "_reset_integer_sequences",
                            lambda _dconn, _tables: None)
        monkeypatch.setattr(pgmigrate, "content_integrity_check",
                            lambda *args, **kwargs: {
                                "checked": 1,
                                "mismatches": ["coverage_copy_items"],
                                "error": "hash backend failed"})
        with pytest.raises(pgmigrate.MigrationError,
                           match="content integrity verification failed"):
            pgmigrate._copy_data(
                app, "postgresql+psycopg://u:p@example/db",
                lambda **kw: None)
        target_engine.dispose()


def test_copy_data_requires_active_sqlite_source(app, monkeypatch):
    original = app.config["SQLALCHEMY_DATABASE_URI"]
    app.config["SQLALCHEMY_DATABASE_URI"] = (
        "postgresql+psycopg://u:p@example/db")
    try:
        with app.app_context(), pytest.raises(
                pgmigrate.MigrationError,
                match="source must be the active SQLite"):
            pgmigrate._copy_data(app, "postgresql+psycopg://u:p@example/db",
                                 lambda **kw: None)
    finally:
        app.config["SQLALCHEMY_DATABASE_URI"] = original


def test_migration_worker_success_marks_migrated_and_keeps_maintenance(
        app, monkeypatch, tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "worker-state.json")
    verification = {"row_count": 5, "tables": {}, "mismatches": [],
                    "content_integrity": {"checked": 1, "mismatches": [],
                                          "error": ""}}
    monkeypatch.setattr(pgmigrate, "_copy_data",
                        lambda *_args: verification)
    with app.app_context():
        _enter_maintenance(app, operation="postgresql-migration")
        pgmigrate._migration_worker(
            app, "postgresql+psycopg://u:secret@example/db")
        state = pgmigrate.read_state(app)
        assert state["phase"] == "migrated"
        assert state["verification"]["row_count"] == 5
        assert state["progress"]["rows_copied"] == 5
        assert maintenance_active(app) is True
        _exit_maintenance(app)


def test_migration_worker_inspection_failure_is_not_marked_partial(
        app, monkeypatch, tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "worker-state.json")

    def copy_failure(*_args):
        raise RuntimeError("copy failed")

    def inspect_failure(_uri):
        raise RuntimeError("inspection unavailable")

    monkeypatch.setattr(pgmigrate, "_copy_data", copy_failure)
    monkeypatch.setattr(pgmigrate, "_target_shape", inspect_failure)
    with app.app_context():
        _enter_maintenance(app, operation="postgresql-migration")
        pgmigrate._migration_worker(
            app, "postgresql+psycopg://u:secret@example/db")
        state = pgmigrate.read_state(app)
        assert state["phase"] == "failed"
        assert state["target_partially_populated"] is False
        assert "copy failed" in state["error"]
        assert maintenance_active(app) is False


def _initialized_state(app, monkeypatch, tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "start-state.json")
    monkeypatch.setattr(pgmigrate, "target_fingerprint", lambda _app: "fp")
    monkeypatch.setattr(pgmigrate, "target_uri",
                        lambda _app: "postgresql+psycopg://u:p@example/db")
    pgmigrate.write_state(app, phase="initialized", target_fingerprint="fp")


def test_start_migration_rejects_non_sqlite_active_backend(app):
    original = app.config["SQLALCHEMY_DATABASE_URI"]
    app.config["SQLALCHEMY_DATABASE_URI"] = (
        "postgresql+psycopg://u:p@example/db")
    try:
        with app.app_context(), pytest.raises(
                pgmigrate.MigrationError,
                match="only available while SQLite"):
            pgmigrate.start_migration(app)
    finally:
        app.config["SQLALCHEMY_DATABASE_URI"] = original


def test_start_migration_rejects_changed_target_fingerprint(
        app, monkeypatch, tmp_path):
    with app.app_context():
        _initialized_state(app, monkeypatch, tmp_path)
        pgmigrate.write_state(app, target_fingerprint="old-fp")
        with pytest.raises(pgmigrate.MigrationError,
                           match="target changed"):
            pgmigrate.start_migration(app)


def test_start_migration_rejects_already_running_operation(
        app, monkeypatch, tmp_path):
    with app.app_context():
        _initialized_state(app, monkeypatch, tmp_path)
        fake = SimpleNamespace(is_alive=lambda: True)
        monkeypatch.setattr(pgmigrate, "MIGRATION_THREAD", fake)
        with pytest.raises(pgmigrate.MigrationError,
                           match="already running"):
            pgmigrate.start_migration(app)


def test_start_migration_rejects_existing_maintenance(
        app, monkeypatch, tmp_path):
    with app.app_context():
        _initialized_state(app, monkeypatch, tmp_path)
        _enter_maintenance(app, operation="postgresql-migration")
        try:
            with pytest.raises(pgmigrate.MigrationError,
                               match="maintenance mode is already active"):
                pgmigrate.start_migration(app)
        finally:
            _exit_maintenance(app)


def test_start_migration_enters_maintenance_and_starts_worker(
        app, monkeypatch, tmp_path):
    import threading as real_threading

    class FakeThread:
        def __init__(self, target, args, name, daemon):
            self.target = target
            self.args = args
            self.name = name
            self.daemon = daemon
            self.started = False

        def start(self):
            self.started = True

        def is_alive(self):
            return self.started

    monkeypatch.setattr(pgmigrate, "threading",
                        SimpleNamespace(Thread=FakeThread,
                                        Lock=real_threading.Lock))
    with app.app_context():
        _initialized_state(app, monkeypatch, tmp_path)
        pgmigrate.start_migration(app)
        state = pgmigrate.read_state(app)
        thread = pgmigrate.MIGRATION_THREAD
        assert state["phase"] == "migrating"
        assert state["operation_id"]
        assert state["progress"]["table"] == "starting"
        assert thread.started is True
        assert thread.name == "postgresql-migration"
        assert thread.daemon is True
        assert maintenance_active(app) is True
        monkeypatch.setattr(pgmigrate, "MIGRATION_THREAD", None)
        _exit_maintenance(app)


def test_table_counts_excludes_alembic_and_operation_marker(tmp_path,
                                                            monkeypatch):
    path = tmp_path / "counts.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        conn.execute(text("CREATE TABLE settings (\"key\" VARCHAR(32), \"value\" VARCHAR(32))"))
        conn.execute(text("INSERT INTO settings VALUES ('normal', '1')"))
        conn.execute(text(
            "INSERT INTO settings VALUES ('pg_migration_operation', '\"op\"')"))
        conn.execute(text("CREATE TABLE projects (id INTEGER)"))
        conn.execute(text("INSERT INTO projects VALUES (1)"))
    monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
    counts = pgmigrate._table_counts("postgresql+psycopg://u:p@example/db")
    assert counts == {"projects": 1, "settings": 1}


class _MarkerEngine:
    def __init__(self, value=None, exc=None):
        self.value = value
        self.exc = exc
        self.disposed = False

    def connect(self):
        engine_self = self

        class Context:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, *_args, **_kwargs):
                if engine_self.exc is not None:
                    raise engine_self.exc
                return _ScalarResult(engine_self.value)

        return Context()

    def dispose(self):
        self.disposed = True


def test_operation_marker_accepts_json_legacy_and_failure_shapes(
        app, monkeypatch):
    with app.app_context():
        monkeypatch.setattr(pgmigrate, "target_uri", lambda _app: "uri")
        engine = _MarkerEngine(json.dumps("operation"))
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
        assert pgmigrate._operation_marker(app) == "operation"
        assert engine.disposed is True

        engine = _MarkerEngine("legacy-operation")
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
        assert pgmigrate._operation_marker(app) == "legacy-operation"

        engine = _MarkerEngine(json.dumps({"not": "a string"}))
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
        assert pgmigrate._operation_marker(app) == ""

        engine = _MarkerEngine(exc=RuntimeError("database unavailable"))
        monkeypatch.setattr(pgmigrate, "_engine", lambda _uri: engine)
        assert pgmigrate._operation_marker(app) == ""
        assert engine.disposed is True


def test_recover_interrupted_migration_handles_inspection_failure(
        app, monkeypatch, tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "recover-state.json")
    monkeypatch.setattr(pgmigrate, "target_uri",
                        lambda _app: "postgresql+psycopg://u:p@example/db")

    def inspect_failure(_uri):
        raise RuntimeError("target socket closed")

    monkeypatch.setattr(pgmigrate, "_table_counts", inspect_failure)
    with app.app_context():
        pgmigrate.write_state(app, phase="migrating", operation_id="op")
        state = pgmigrate.recover_interrupted_migration(app)
        assert state["phase"] == "migrating"
        assert "could not be inspected" in state["error"]
        assert "target socket closed" in state["error"]


def test_migration_status_reports_running_and_recovers_stale_state(
        app, monkeypatch, tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "status-state.json")
    calls = []

    def recovery(_app):
        calls.append("recover")
        return pgmigrate.read_state(_app)

    monkeypatch.setattr(pgmigrate, "recover_interrupted_migration", recovery)
    with app.app_context():
        pgmigrate.write_state(app, phase="migrating", operation_id="op")
        monkeypatch.setattr(pgmigrate, "MIGRATION_THREAD", None)
        stale = pgmigrate.migration_status(app)
        assert calls == ["recover"]
        assert stale["running"] is False

        calls.clear()
        fake = SimpleNamespace(is_alive=lambda: True)
        monkeypatch.setattr(pgmigrate, "MIGRATION_THREAD", fake)
        running = pgmigrate.migration_status(app)
        assert calls == []
        assert running["running"] is True
        monkeypatch.setattr(pgmigrate, "MIGRATION_THREAD", None)


def test_activate_refuses_verification_mismatches(app, monkeypatch,
                                                  tmp_path):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "activate-state.json")
    with app.app_context():
        pgmigrate.write_state(
            app, phase="migrated",
            verification={"mismatches": ["users"],
                          "content_integrity": {"mismatches": [],
                                                "error": ""}})
        with pytest.raises(pgmigrate.MigrationError,
                           match="verification mismatches"):
            pgmigrate.activate(app)


def test_abandon_requires_waiting_operation(app, tmp_path, monkeypatch):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "abandon-state.json")
    with app.app_context(), pytest.raises(
            pgmigrate.MigrationError,
            match="no migration maintenance operation"):
        pgmigrate.abandon(app)


def test_abandon_failed_operation_exits_maintenance_and_preserves_target(
        app, tmp_path, monkeypatch):
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "abandon-state.json")
    with app.app_context():
        pgmigrate.write_state(app, phase="failed")
        _enter_maintenance(app, operation="postgresql-migration")
        pgmigrate.abandon(app)
        state = pgmigrate.read_state(app)
        assert state["phase"] == "abandoned"
        assert "preserved unchanged" in state["note"]
        assert maintenance_active(app) is False


def test_abandon_activation_pending_removes_restart_bound_files(
        app, tmp_path, monkeypatch):
    state_file = tmp_path / "abandon-state.json"
    uri_file = tmp_path / "database.uri"
    activation_file = tmp_path / "activation.json"
    monkeypatch.setattr(pgmigrate, "state_path", lambda _app: state_file)
    monkeypatch.setattr(pgmigrate, "database_uri_path", lambda _app: uri_file)
    monkeypatch.setattr(pgmigrate, "activation_path",
                        lambda _app: activation_file)
    uri_file.write_text("postgresql+psycopg://u:p@example/db\n",
                        encoding="utf-8")
    activation_file.write_text("{}", encoding="utf-8")
    with app.app_context():
        pgmigrate.write_state(app, phase="activation-pending-restart")
        _enter_maintenance(app, operation="postgresql-migration")
        pgmigrate.abandon(app)
        assert not uri_file.exists()
        assert not activation_file.exists()
        assert pgmigrate.read_state(app)["phase"] == "abandoned"
        assert maintenance_active(app) is False


def test_complete_activation_if_needed_noop_before_matching_restart(
        app, tmp_path, monkeypatch):
    activation = tmp_path / "activation.json"
    monkeypatch.setattr(pgmigrate, "activation_path", lambda _app: activation)
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "complete-state.json")
    with app.app_context():
        pgmigrate.complete_activation_if_needed(app)
        activation.write_text("not-json", encoding="utf-8")
        pgmigrate.complete_activation_if_needed(app)
        assert activation.exists()

        activation.write_text(json.dumps({"target_fingerprint": "fp"}),
                              encoding="utf-8")
        pgmigrate.complete_activation_if_needed(app)
        assert activation.exists()

        original = app.config["SQLALCHEMY_DATABASE_URI"]
        app.config["SQLALCHEMY_DATABASE_URI"] = (
            "postgresql+psycopg://u:p@example/other")
        try:
            pgmigrate.complete_activation_if_needed(app)
            assert activation.exists()
        finally:
            app.config["SQLALCHEMY_DATABASE_URI"] = original


def test_complete_activation_if_needed_clears_after_matching_restart(
        app, tmp_path, monkeypatch):
    activation = tmp_path / "activation.json"
    monkeypatch.setattr(pgmigrate, "activation_path", lambda _app: activation)
    monkeypatch.setattr(pgmigrate, "state_path",
                        lambda _app: tmp_path / "complete-state.json")
    uri = "postgresql+psycopg://u:p@example/db"
    import hashlib
    activation.write_text(json.dumps({
        "target_fingerprint": hashlib.sha256(uri.encode()).hexdigest()}),
        encoding="utf-8")
    original = app.config["SQLALCHEMY_DATABASE_URI"]
    app.config["SQLALCHEMY_DATABASE_URI"] = uri
    try:
        with app.app_context():
            _enter_maintenance(app, operation="postgresql-migration")
            pgmigrate.complete_activation_if_needed(app)
            state = pgmigrate.read_state(app)
            assert state["phase"] == "active"
            assert state["activated_at"]
            assert not activation.exists()
            assert maintenance_active(app) is False
    finally:
        app.config["SQLALCHEMY_DATABASE_URI"] = original


# ---------------------------------------------------------------------------
# Administrator database migration routes
# ---------------------------------------------------------------------------


def test_database_pg_save_success_is_audited_without_password(
        app, client, monkeypatch):
    login(client, "admin")
    seen = {}

    def save(app_obj, form, commit):
        seen["commit"] = commit
        seen["host"] = form.get("host")

    monkeypatch.setattr(pgmigrate, "save_target_config", save)
    monkeypatch.setattr(pgmigrate, "redacted_target",
                        lambda _app: "postgresql+psycopg://u:***@host/db")
    response = client.post("/system/database/postgresql/save", data={
        "host": "host", "port": "5432", "database": "db",
        "username": "u", "password": "secret", "sslmode": "require",
        "reason": "configure migration target"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"configuration saved" in response.data
    assert seen == {"commit": False, "host": "host"}
    with app.app_context():
        row = AuditEvent.query.filter_by(
            event="database.postgresql_configured").one()
        assert "secret" not in row.detail
        assert "***" in row.detail


def test_database_pg_save_failure_redirects_with_error(app, client,
                                                       monkeypatch):
    login(client, "admin")

    def failing_save(*_args, **_kwargs):
        raise pgmigrate.MigrationError("invalid target")

    monkeypatch.setattr(pgmigrate, "save_target_config", failing_save)
    response = client.post("/system/database/postgresql/save", data={},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b"invalid target" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="database.postgresql_configured").count() == 0


def test_database_pg_test_success_and_failure_audit_boundary(
        app, client, monkeypatch):
    login(client, "admin")
    monkeypatch.setattr(pgmigrate, "redacted_target",
                        lambda _app: "redacted-target")
    monkeypatch.setattr(pgmigrate, "test_connection",
                        lambda _app: {"user": "migrator", "database": "appdb"})
    response = client.post("/system/database/postgresql/test",
                           data={"reason": "verify migration target"},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b"migrator" in response.data
    with app.app_context():
        passed = AuditEvent.query.filter_by(
            event="database.postgresql_test_passed").one()
        assert "redacted-target" in passed.detail

    def failing_test(_app):
        raise pgmigrate.MigrationError("connection failed safely")

    monkeypatch.setattr(pgmigrate, "test_connection", failing_test)
    response = client.post("/system/database/postgresql/test",
                           data={"reason": "verify migration target"},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b"connection failed safely" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="database.postgresql_test_failed").count() == 1


def test_database_pg_initialize_messages_and_failure(app, client,
                                                     monkeypatch):
    login(client, "admin")
    monkeypatch.setattr(pgmigrate, "redacted_target",
                        lambda _app: "redacted-target")
    monkeypatch.setattr(pgmigrate, "initialize_schema",
                        lambda _app: {"already_initialized": True})
    response = client.post("/system/database/postgresql/initialize",
                           data={"reason": "prepare migration schema"},
                           follow_redirects=True)
    assert b"already initialized" in response.data

    monkeypatch.setattr(pgmigrate, "initialize_schema",
                        lambda _app: {"already_initialized": False})
    response = client.post("/system/database/postgresql/initialize",
                           data={"reason": "prepare migration schema"},
                           follow_redirects=True)
    assert b"Alembic migration chain" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="database.postgresql_initialized").count() == 2

    def failing_initialize(_app):
        raise pgmigrate.MigrationError("target unsafe")

    monkeypatch.setattr(pgmigrate, "initialize_schema", failing_initialize)
    response = client.post("/system/database/postgresql/initialize",
                           follow_redirects=True)
    assert b"target unsafe" in response.data


def test_database_pg_migrate_requires_confirmation_and_starts(
        app, client, monkeypatch):
    login(client, "admin")
    response = client.post("/system/database/postgresql/migrate", data={},
                           follow_redirects=True)
    assert b"explicit confirmation" in response.data

    started = []
    monkeypatch.setattr(pgmigrate, "start_migration",
                        lambda _app: started.append("started"))
    monkeypatch.setattr(pgmigrate, "redacted_target",
                        lambda _app: "redacted-target")
    response = client.post("/system/database/postgresql/migrate",
                           data={"confirm": "yes",
                                 "reason": "migration workflow action"},
                           follow_redirects=True)
    assert b"Migration started" in response.data
    assert started == ["started"]
    with app.app_context():
        row = AuditEvent.query.filter_by(
            event="database.postgresql_migration_started").one()
        assert "redacted-target" in row.detail


def test_database_pg_migrate_failure_redirects_without_audit(
        app, client, monkeypatch):
    login(client, "admin")

    def failing_start(_app):
        raise pgmigrate.MigrationError("initialize first")

    monkeypatch.setattr(pgmigrate, "start_migration", failing_start)
    response = client.post("/system/database/postgresql/migrate",
                           data={"confirm": "yes",
                                 "reason": "migration workflow action"},
                           follow_redirects=True)
    assert b"initialize first" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="database.postgresql_migration_started").count() == 0


def test_database_pg_activate_requires_confirmation_and_stages_restart(
        app, client, monkeypatch):
    login(client, "admin")
    response = client.post("/system/database/postgresql/activate", data={},
                           follow_redirects=True)
    assert b"explicit confirmation" in response.data

    activated = []
    monkeypatch.setattr(pgmigrate, "activate",
                        lambda _app: activated.append("activate"))
    response = client.post("/system/database/postgresql/activate",
                           data={"confirm": "yes",
                                 "reason": "migration workflow action"},
                           follow_redirects=True)
    assert b"activation staged" in response.data
    assert activated == ["activate"]


def test_database_pg_activate_failure_redirects_with_error(
        app, client, monkeypatch):
    login(client, "admin")

    def failing_activate(_app):
        raise pgmigrate.MigrationError("verification incomplete")

    monkeypatch.setattr(pgmigrate, "activate", failing_activate)
    response = client.post("/system/database/postgresql/activate",
                           data={"confirm": "yes",
                                 "reason": "migration workflow action"},
                           follow_redirects=True)
    assert b"verification incomplete" in response.data


def test_database_pg_abandon_requires_confirmation_and_is_audited(
        app, client, monkeypatch):
    login(client, "admin")
    response = client.post("/system/database/postgresql/abandon", data={},
                           follow_redirects=True)
    assert b"explicit confirmation" in response.data

    abandoned = []
    monkeypatch.setattr(pgmigrate, "abandon",
                        lambda _app: abandoned.append("abandon"))
    response = client.post("/system/database/postgresql/abandon",
                           data={"confirm": "yes",
                                 "reason": "migration workflow action"},
                           follow_redirects=True)
    assert b"Migration abandoned" in response.data
    assert abandoned == ["abandon"]
    with app.app_context():
        row = AuditEvent.query.filter_by(
            event="database.postgresql_migration_abandoned").one()
        assert "target preserved" in row.detail


def test_database_pg_abandon_failure_redirects_without_audit(
        app, client, monkeypatch):
    login(client, "admin")

    def failing_abandon(_app):
        raise pgmigrate.MigrationError("nothing waiting")

    monkeypatch.setattr(pgmigrate, "abandon", failing_abandon)
    response = client.post("/system/database/postgresql/abandon",
                           data={"confirm": "yes",
                                 "reason": "migration workflow action"},
                           follow_redirects=True)
    assert b"nothing waiting" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="database.postgresql_migration_abandoned").count() == 0


def test_database_migration_routes_require_administrator(client):
    login(client, "tester")
    response = client.post("/system/database/postgresql/save", data={})
    assert response.status_code == 403
