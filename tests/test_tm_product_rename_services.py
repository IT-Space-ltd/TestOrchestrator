"""Product rename tier 2: service/path identity and upgrade migration."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import install as inst  # noqa: E402  # scripts/install.py
import provision_buildbot as pb  # noqa: E402

from testorchestrator import backup as bk  # noqa: E402
from testorchestrator import install_identity as ident  # noqa: E402
from testorchestrator.system import routes as system_routes  # noqa: E402


def test_linux_operational_identity_is_arktos():
    assert ident.LINUX_SERVICE_USER == "arktos-cryosphere"
    assert ident.LINUX_PAYLOAD_DIR == "/opt/arktos-cryosphere"
    assert ident.LINUX_DATA_DIR == "/var/lib/arktos-cryosphere"
    assert ident.LINUX_CONFIG_DIR == "/etc/arktos-cryosphere"
    assert ident.LINUX_UNIT_STEMS == (
        "arktos-cryosphere-web",
        "arktos-cryosphere-worker",
        "arktos-cryosphere-buildbot-master",
        "arktos-cryosphere-buildbot-local",
        "arktos-cryosphere-buildbot-ssh",
    )
    assert inst.SERVICE_USER == ident.LINUX_SERVICE_USER
    assert inst.UNITS == ident.LINUX_UNIT_STEMS[:2]
    assert inst.BB_UNITS == ident.LINUX_UNIT_STEMS[2:]
    pb_args = pb._provision_args(["--home", "bb"])
    assert pb_args.service_user == ident.LINUX_SERVICE_USER
    assert system_routes._DEFAULT_UNITS == ident.LINUX_SERVICE_FILES


def test_deploy_web_unit_uses_renamed_user_services_and_paths():
    unit = REPO / "deploy" / ident.LINUX_WEB_SERVICE
    assert unit.is_file()
    text = unit.read_text()
    assert "User=arktos-cryosphere" in text
    assert "Group=arktos-cryosphere" in text
    assert "WorkingDirectory=/opt/arktos-cryosphere" in text
    assert "EnvironmentFile=/etc/arktos-cryosphere/web.env" in text
    assert "ReadWritePaths=/var/lib/arktos-cryosphere" in text
    for service in ident.LINUX_SERVICE_FILES:
        assert service in text
    assert "testorchestrator-web.service" not in text


def test_cli_install_defaults_follow_renamed_linux_layout():
    source = (REPO / "testorchestrator" / "cli.py").read_text()
    assert 'default=install_identity.LINUX_PAYLOAD_DIR' in source
    assert 'default=install_identity.LINUX_DATA_DIR' in source
    assert 'default=install_identity.LINUX_CONFIG_DIR' in source
    assert 'default=install_identity.LINUX_SERVICE_USER' in source
    assert 'install_identity.LINUX_WEB_SERVICE' in source
    assert 'install_identity.LINUX_WORKER_SERVICE' in source




def test_cli_install_writes_renamed_unit_files(tmp_path):
    from testorchestrator import cli
    args = SimpleNamespace(service_user=ident.LINUX_SERVICE_USER)
    units, common = cli._install_unit_bodies(
        args, tmp_path / "payload", tmp_path / "data",
        tmp_path / "config" / "web.env", tmp_path / "payload" / "app" / "toctl")
    assert set(units) == {ident.LINUX_WEB_SERVICE, ident.LINUX_WORKER_SERVICE}
    assert f"User={ident.LINUX_SERVICE_USER}" in common




def test_cli_install_creates_renamed_service_user_and_chowns_data(
        tmp_path, monkeypatch):
    import os
    import pwd
    import shutil
    import subprocess
    from testorchestrator import cli

    calls = []
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(pwd, "getpwnam",
                        lambda _name: (_ for _ in ()).throw(KeyError()))
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/sbin/useradd")
    monkeypatch.setattr(subprocess, "check_call",
                        lambda argv: calls.append(argv))
    args = SimpleNamespace(service_user=ident.LINUX_SERVICE_USER,
                           dry_run=False)
    cli._ensure_install_service_user(args, tmp_path / "data")
    assert calls[0][:2] == ["useradd", "--system"]
    assert calls[0][-1] == ident.LINUX_SERVICE_USER
    assert calls[1][:3] == [
        "chown", "-R", f"{ident.LINUX_SERVICE_USER}:{ident.LINUX_SERVICE_USER}"]


def _patched_canonical_dirs(tmp_path, monkeypatch):
    values = {
        "LINUX_PAYLOAD_DIR": str(tmp_path / "opt" / "arktos-cryosphere"),
        "LINUX_DATA_DIR": str(tmp_path / "varlib" / "arktos-cryosphere"),
        "LINUX_CONFIG_DIR": str(tmp_path / "etc" / "arktos-cryosphere"),
        "LEGACY_LINUX_PAYLOAD_DIR": str(tmp_path / "opt" / "testorchestrator"),
        "LEGACY_LINUX_DATA_DIR": str(tmp_path / "varlib" / "testorchestrator"),
        "LEGACY_LINUX_CONFIG_DIR": str(tmp_path / "etc" / "testorchestrator"),
    }
    for name, value in values.items():
        monkeypatch.setattr(ident, name, value)
    return values


def test_linux_rename_plan_moves_legacy_defaults_with_compat_links(
        tmp_path, monkeypatch):
    values = _patched_canonical_dirs(tmp_path, monkeypatch)
    for key in ("LEGACY_LINUX_PAYLOAD_DIR", "LEGACY_LINUX_DATA_DIR",
                "LEGACY_LINUX_CONFIG_DIR"):
        path = Path(values[key])
        path.mkdir(parents=True)
        (path / "state.txt").write_text(key)
    plan = ident.plan_linux_rename(
        values["LINUX_PAYLOAD_DIR"], values["LINUX_DATA_DIR"],
        values["LINUX_CONFIG_DIR"])
    assert not plan.conflicts
    assert {entry.kind for entry in plan.entries} == {
        "payload", "data", "config"}
    moved = ident.execute_linux_rename(plan, log=lambda _msg: None)
    assert len(moved) == 3
    for key, new_key in (
            ("LEGACY_LINUX_PAYLOAD_DIR", "LINUX_PAYLOAD_DIR"),
            ("LEGACY_LINUX_DATA_DIR", "LINUX_DATA_DIR"),
            ("LEGACY_LINUX_CONFIG_DIR", "LINUX_CONFIG_DIR")):
        legacy = Path(values[key])
        new = Path(values[new_key])
        assert (new / "state.txt").read_text() == key
        assert legacy.is_symlink()
        assert legacy.resolve() == new.resolve()




def test_linux_rename_plan_leaves_custom_layouts_operator_owned(
        tmp_path, monkeypatch):
    values = _patched_canonical_dirs(tmp_path, monkeypatch)
    Path(values["LEGACY_LINUX_DATA_DIR"]).mkdir(parents=True)
    plan = ident.plan_linux_rename(
        str(tmp_path / "custom-payload"), str(tmp_path / "custom-data"),
        str(tmp_path / "custom-config"))
    assert not plan.entries
    assert not plan.conflicts


def test_linux_rename_plan_refuses_ambiguous_real_directories(
        tmp_path, monkeypatch):
    values = _patched_canonical_dirs(tmp_path, monkeypatch)
    for key in ("LEGACY_LINUX_DATA_DIR", "LINUX_DATA_DIR"):
        Path(values[key]).mkdir(parents=True)
    plan = ident.plan_linux_rename(
        values["LINUX_PAYLOAD_DIR"], values["LINUX_DATA_DIR"],
        values["LINUX_CONFIG_DIR"])
    assert plan.conflicts
    assert "both legacy" in plan.conflicts[0]
    with pytest.raises(RuntimeError, match="cannot migrate"):
        ident.execute_linux_rename(plan, log=lambda _msg: None)


def test_unregister_legacy_systemd_units_removes_only_legacy_files(
        tmp_path, monkeypatch):
    unit_dir = tmp_path / "systemd"
    unit_dir.mkdir()
    for name in ident.LEGACY_LINUX_SERVICE_FILES:
        (unit_dir / name).write_text("[Unit]\n")
    keeper = unit_dir / ident.LINUX_WEB_SERVICE
    keeper.write_text("[Unit]\n")
    calls = []
    monkeypatch.setattr(ident.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ident.shutil, "which", lambda _name: "/bin/systemctl")

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ident.subprocess, "run", fake_run)
    removed = ident.unregister_legacy_systemd_units(
        unit_dir=unit_dir, log=lambda _msg: None)
    assert set(removed) == set(ident.LEGACY_LINUX_SERVICE_FILES)
    assert keeper.exists()
    assert not any((unit_dir / name).exists()
                   for name in ident.LEGACY_LINUX_SERVICE_FILES)
    assert calls[0][:3] == ["systemctl", "disable", "--now"]
    assert all(name in calls[0] for name in ident.LEGACY_LINUX_SERVICE_FILES)
    assert ["systemctl", "daemon-reload"] in calls






def test_active_unit_scan_matches_current_and_legacy_prefixes(monkeypatch):
    monkeypatch.setattr(inst.shutil, "which", lambda _name: "/bin/systemctl")

    def fake_run(argv, **kwargs):
        return SimpleNamespace(stdout=(
            "arktos-cryosphere-web.service loaded active running web\n"
            "testorchestrator-buildbot-ssh.service loaded active running ssh\n"
            "unrelated.service loaded active running other\n"))

    monkeypatch.setattr(inst.subprocess, "run", fake_run)
    assert inst._active_to_units() == [
        "arktos-cryosphere-web.service",
        "testorchestrator-buildbot-ssh.service"]


def test_installer_drops_legacy_service_unit_env_override(tmp_path):
    cfg = tmp_path / "config"
    data = tmp_path / "data"
    cfg.mkdir()
    (cfg / "web.env").write_text(
        "TO_SERVICE_UNITS=testorchestrator-web.service\n"
        "SSL_CERT_FILE=/etc/ssl/operator-ca.pem\n")
    inst._write_web_env(cfg, data)
    text = (cfg / "web.env").read_text()
    assert "TO_SERVICE_UNITS=" not in text
    assert "SSL_CERT_FILE=/etc/ssl/operator-ca.pem" in text


def test_windows_tasks_are_renamed_and_legacy_tasks_unregistered_on_upgrade():
    text = (REPO / "packaging" / "windows" / "app-installer.nsi").read_text()
    assert system_routes is not None  # keep the runtime import explicit
    for task in ident.WINDOWS_TASKS:
        assert f'schtasks /Create /TN "{task}"' in text
        assert f'schtasks /Run /TN "{task}"' in text
        assert f'schtasks /Delete /TN "{task}" /F' in text
    migration = text.index("Arktos service rename migration")
    first_create = text.index('schtasks /Create /TN "ArktosCryosphereWeb"')
    assert migration < first_create
    migration_block = text[migration:first_create]
    for legacy in ident.LEGACY_WINDOWS_TASKS:
        assert f'schtasks /End /TN "{legacy}"' in migration_block
        assert f'schtasks /Delete /TN "{legacy}" /F' in migration_block


def test_runtime_windows_service_control_uses_new_task_names():
    assert system_routes._managed_config.__module__ == \
        "testorchestrator.system.routes"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TO_SERVICE_SCOPE", "schtasks")
        mp.setenv("TO_SERVICE_UNITS", "")
        cfg = system_routes._managed_config()
    assert cfg["units"] == list(ident.WINDOWS_TASKS[:3])


def test_backup_filename_uses_arktos_prefix_and_legacy_uploads_restore(
        app, client, login_as):
    fake_app = SimpleNamespace(config={"RELEASE_METADATA": {"version": "2.9.0"}})
    filename = bk.backup_filename(fake_app)
    assert filename.startswith("arktos-cryosphere-settings-2.9.0-")
    assert filename.endswith(".tobackup")
    assert not filename.startswith("testorchestrator-settings-")

    login_as("admin")
    with app.app_context():
        data = bk.create_backup(app, "backup-passphrase-123")
    assert data[:4] == b"TOBK"
    response = client.post("/system/backup/restore/stage", data={
        "backup_file": (io.BytesIO(data),
                        "testorchestrator-settings-2.8.2-20261201T000000Z.tobackup"),
        "passphrase": "backup-passphrase-123",
        "credential": "TestPassword-12345",
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    assert b'name="staged_id"' in response.data


# ---------- 2.8.2 -> 2.9.0 persisted-path migration regression ----------


def test_install_path_rewrites_cover_windows_escaping_and_linux_paths():
    new_home = r"C:\ProgramData\Arktos Cryosphere\buildbot"
    replacements = ident.install_path_replacements(buildbot_home=new_home)

    assert (r"C:\ProgramData\TestOrchestrator",
            r"C:\ProgramData\Arktos Cryosphere") in replacements
    tac_text = (
        "basedir = 'C:\\\\ProgramData\\\\TestOrchestrator"
        "\\\\buildbot\\\\master'\n")
    rewritten = ident.rewrite_path_references(tac_text, replacements)
    assert r"C:\\ProgramData\\Arktos Cryosphere\\buildbot\\master" in rewritten
    assert r"TestOrchestrator\\buildbot" not in rewritten

    plain = ident.rewrite_path_references(
        r"C:\ProgramData\TestOrchestrator\buildbot", replacements)
    assert plain == r"C:\ProgramData\Arktos Cryosphere\buildbot"

    value = {
        "home": "/var/lib/testorchestrator/buildbot",
        "nested": ["/opt/testorchestrator/bin", "/etc/testorchestrator/web.env"],
    }
    migrated = ident.rewrite_value_paths(value, replacements)
    assert migrated == {
        "home": "/var/lib/arktos-cryosphere/buildbot",
        "nested": ["/opt/arktos-cryosphere/bin",
                   "/etc/arktos-cryosphere/web.env"],
    }


def test_provision_rewrites_moved_buildbot_tac_and_targets_paths(tmp_path):
    legacy_root = tmp_path / "TestOrchestrator"
    new_root = tmp_path / "Arktos Cryosphere"
    home = new_root / "buildbot"
    legacy_home = legacy_root / "buildbot"
    for child in ("master", "local", "dispatcher"):
        target = home / child
        target.mkdir(parents=True)
        legacy_basedir = (legacy_home / child).as_posix()
        (target / "buildbot.tac").write_text(
            f"basedir = '{legacy_basedir}'\n"
            "workername = 'to-local'\n",
            encoding="utf-8")
    (home / "targets.json").write_text(json.dumps({
        "workers": [], "targets": [],
        "staging_dir": (legacy_home / "staging").as_posix(),
        "artifacts_dir": (legacy_home / "artifacts").as_posix(),
    }), encoding="utf-8")

    pb.main(["--home", str(home), "--repo-root", str(REPO), "--no-units"])

    for child in ("master", "local", "dispatcher"):
        body = (home / child / "buildbot.tac").read_text(encoding="utf-8")
        assert legacy_home.as_posix() not in body
        assert (home / child).as_posix() in body
    targets = json.loads((home / "targets.json").read_text(encoding="utf-8"))
    assert targets["staging_dir"] == (home / "staging").as_posix()
    assert targets["artifacts_dir"] == (home / "artifacts").as_posix()


def test_boot_settings_canonicalize_renamed_install_paths(app, monkeypatch):
    from testorchestrator import bootstrap
    from testorchestrator import settings as settings_mod

    legacy_home = r"C:\ProgramData\TestOrchestrator\buildbot"
    new_home = r"C:\ProgramData\Arktos Cryosphere\buildbot"
    monkeypatch.setenv("TO_BUILDBOT_HOME", new_home)
    with app.app_context():
        settings_mod.update({
            "buildbot_home": legacy_home,
            "buildbot_pidfile": legacy_home + r"\master\twistd.pid",
            "previous_good_config": {
                "worker": {"home": legacy_home},
                "linux_archive": "/var/lib/testorchestrator/log-archives",
            },
        })
        assert bootstrap.migrate_install_path_settings() is True
        assert settings_mod.get("buildbot_home") == new_home
        assert settings_mod.get("buildbot_pidfile") == \
            new_home + r"\master\twistd.pid"
        good = settings_mod.get("previous_good_config")
        assert good["worker"]["home"] == new_home
        assert good["linux_archive"] == \
            "/var/lib/arktos-cryosphere/log-archives"


def test_init_env_merge_canonicalizes_legacy_operator_paths(tmp_path):
    import init_env

    legacy_root = tmp_path / "TestOrchestrator"
    new_root = tmp_path / "Arktos Cryosphere"
    env = tmp_path / "testorchestrator.env"
    env.write_text(
        "TO_SECRET_KEY=keep-me\n"
        f"SSL_CERT_FILE={(legacy_root / 'certs' / 'operator.pem').as_posix()}\n",
        encoding="utf-8")
    merge = tmp_path / "installer.env"
    merge.write_text(
        f"TO_BUILDBOT_HOME={(new_root / 'buildbot').as_posix()}\n",
        encoding="utf-8")

    init_env.merge_env(env, merge)

    text = env.read_text(encoding="utf-8")
    assert legacy_root.as_posix() not in text
    assert (new_root / "certs" / "operator.pem").as_posix() in text
    assert "TO_SECRET_KEY=keep-me" in text


def test_windows_installer_verifies_buildbot_listeners_after_task_start():
    text = (REPO / "packaging" / "windows" / "app-installer.nsi").read_text()
    run_master = text.index('schtasks /Run /TN "ArktosCryosphereBuildbotMaster"')
    run_worker = text.index('schtasks /Run /TN "ArktosCryosphereWorker"')
    assert "check_buildbot_listeners.py" in text
    probe = text.index("check_buildbot_listeners.py")
    assert run_master < probe
    assert run_worker < probe
    assert "Buildbot listener verification failed" in text


def test_buildbot_listener_probe_parses_twisted_port_specs(tmp_path):
    import check_buildbot_listeners as probe

    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps({
        "pb_port": "tcp:19989:interface=0.0.0.0",
        "www_port": "tcp:18010:interface=127.0.0.1",
    }), encoding="utf-8")
    assert probe.configured_ports(targets) == (19989, 18010)


def test_buildbot_listener_probe_detects_open_and_closed_ports():
    import socket
    import check_buildbot_listeners as probe

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    open_port = listener.getsockname()[1]
    try:
        assert probe.wait_for_listeners(
            "127.0.0.1", (open_port,), 2) == ()
    finally:
        listener.close()
    missing = probe.wait_for_listeners("127.0.0.1", (open_port,), 0.3)
    assert missing == (open_port,)


def test_linux_readiness_probes_buildbot_listener_ports():
    text = (REPO / "scripts" / "install.py").read_text()
    readiness = text[text.index("def readiness_check"):]
    readiness = readiness[:readiness.index("\ndef ")]
    assert "check_buildbot_listeners" in readiness
    assert "targets.json" in readiness
    assert "wait_for_listeners" in readiness


def test_worker_setup_recreates_tac_on_basedir_rename_drift():
    src = (REPO / "packaging" / "windows" / "bb-worker-payload-src"
           / "setup-worker.py").read_text()
    assert '_field("basedir")' in src
    assert "basedir drift" in src
