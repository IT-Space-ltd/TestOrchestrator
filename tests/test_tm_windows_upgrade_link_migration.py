"""Windows rename-upgrade Buildbot filesystem-link migration regressions."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import provision_buildbot as pb  # noqa: E402

from testorchestrator import install_identity as ident  # noqa: E402


def _write_legacy_tac(home: Path, child: str) -> None:
    basedir = home / child
    basedir.mkdir(parents=True)
    (basedir / "buildbot.tac").write_text(
        f"basedir = '{basedir.as_posix()}'\n",
        encoding="utf-8")


def test_unassisted_upgrade_repairs_absolute_master_cfg_symlink_before_upgrade_master(
        tmp_path, monkeypatch):
    """Reproduce the 2.8.2 moved-data-tree shape: master/master.cfg is an
    absolute symlink into the legacy tree. Provisioning must repair it before
    invoking upgrade-master, with no administrator hand edit."""
    legacy_root = tmp_path / "TestOrchestrator"
    new_root = tmp_path / "Arktos Cryosphere"
    legacy_home = legacy_root / "buildbot"
    home = new_root / "buildbot"
    legacy_home.mkdir(parents=True)
    (legacy_home / "master.cfg").write_text("# legacy generated config\n",
                                            encoding="utf-8")
    buildbot = Path(sys.executable).parent / "buildbot"
    subprocess.run(
        [os.fspath(buildbot), "create-master",
         os.fspath(legacy_home / "master")],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for child in ("local", "dispatcher"):
        _write_legacy_tac(legacy_home, child)
    legacy_link = legacy_home / "master" / "master.cfg"
    legacy_link.symlink_to(legacy_home / "master.cfg")

    run_specs = legacy_home / "run-specs"
    run_specs.mkdir()
    (run_specs / "ex-1.json").write_text(json.dumps({
        "source_tar": (legacy_home / "staging" / "ex-1.tar").as_posix(),
        "key_file": (run_specs / "key-runner-1").as_posix(),
        "nested": {
            "credential_stage":
                (legacy_home / "staging" / "ex-1.cred").as_posix(),
        },
    }), encoding="utf-8")

    shutil.move(os.fspath(legacy_root), os.fspath(new_root))
    moved_link = home / "master" / "master.cfg"
    assert moved_link.is_symlink()
    assert not moved_link.exists()

    calls = []
    real_run = pb.subprocess.run

    def checked_run(argv, **kwargs):
        argv = list(argv)
        calls.append(argv)
        if "upgrade-master" in argv:
            assert moved_link.exists()
            assert moved_link.is_symlink()
            assert moved_link.resolve() == (home / "master.cfg").resolve()
            tac = (home / "master" / "buildbot.tac").read_text(
                encoding="utf-8")
            assert legacy_home.as_posix() not in tac
            assert (home / "master").as_posix() in tac
        return real_run(argv, **kwargs)

    monkeypatch.setattr(pb.subprocess, "run", checked_run)
    pb.main(["--home", os.fspath(home), "--repo-root", os.fspath(REPO),
             "--setup", "--no-units"])

    assert any("upgrade-master" in argv for argv in calls)
    assert moved_link.is_symlink()
    assert moved_link.resolve() == (home / "master.cfg").resolve()
    spec = json.loads((home / "run-specs" / "ex-1.json").read_text(
        encoding="utf-8"))
    assert spec["source_tar"] == (home / "staging" / "ex-1.tar").as_posix()
    assert spec["key_file"] == (
        home / "run-specs" / "key-runner-1").as_posix()
    assert spec["nested"]["credential_stage"] == (
        home / "staging" / "ex-1.cred").as_posix()
    assert legacy_home.as_posix() not in json.dumps(spec)


def test_windows_absolute_legacy_symlink_target_is_rewritten(tmp_path):
    """The exact Windows spelling from D-WIN-010 is rewritten as link text,
    including when the target is invisible to the Linux test host."""
    home = tmp_path / "Arktos Cryosphere" / "buildbot"
    link_dir = home / "master"
    link_dir.mkdir(parents=True)
    link = link_dir / "detached-master.cfg"
    legacy_target = r"C:\ProgramData\TestOrchestrator\buildbot\master.cfg"
    try:
        link.symlink_to(legacy_target)
    except OSError as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    replacements = ident.install_path_replacements(
        buildbot_home=os.fspath(home))
    changed = pb._rewrite_migrated_reparse_links(home, replacements)

    assert str(link.relative_to(home)) in changed
    assert os.readlink(link) == \
        r"C:\ProgramData\Arktos Cryosphere\buildbot\master.cfg"


def test_existing_master_cfg_shim_is_canonicalized_before_upgrade(tmp_path):
    """A pre-rename exec shim is also an absolute hardcoded config reference;
    an existing master gets the current home-level master.cfg instead."""
    legacy_root = tmp_path / "TestOrchestrator"
    new_root = tmp_path / "Arktos Cryosphere"
    legacy_home = legacy_root / "buildbot"
    home = new_root / "buildbot"
    master = legacy_home / "master"
    master.mkdir(parents=True)
    (legacy_home / "master.cfg").write_text("# legacy\n", encoding="utf-8")
    (master / "buildbot.tac").write_text(
        f"basedir = '{master.as_posix()}'\n", encoding="utf-8")
    (master / "master.cfg").write_text(
        "_real = " + repr((legacy_home / "master.cfg").as_posix()) + "\n"
        "exec(compile(open(_real, 'rb').read(), _real, 'exec'), {})\n",
        encoding="utf-8")
    shutil.move(os.fspath(legacy_root), os.fspath(new_root))

    pb._migrate_persisted_state_paths(
        home, home / "master", home / "local", home / "dispatcher",
        home / "targets.json")
    cfg = home / "master" / "master.cfg"
    assert cfg.is_symlink()
    assert cfg.resolve() == (home / "master.cfg").resolve()


def test_master_cfg_canonicalization_shim_fallback_contains_no_legacy_path(
        tmp_path, monkeypatch):
    """If Windows symlink creation is denied, the documented exec-shim fallback
    still points at the canonical migrated home-level configuration."""
    legacy_root = tmp_path / "TestOrchestrator"
    new_root = tmp_path / "Arktos Cryosphere"
    legacy_home = legacy_root / "buildbot"
    home = new_root / "buildbot"
    master = legacy_home / "master"
    master.mkdir(parents=True)
    (legacy_home / "master.cfg").write_text("# legacy\n", encoding="utf-8")
    (master / "buildbot.tac").write_text(
        f"basedir = '{master.as_posix()}'\n", encoding="utf-8")
    (master / "master.cfg").symlink_to(legacy_home / "master.cfg")
    shutil.move(os.fspath(legacy_root), os.fspath(new_root))

    def deny_symlink(self, target, target_is_directory=False):
        raise OSError("symbolic link privilege not held")

    monkeypatch.setattr(Path, "symlink_to", deny_symlink)
    pb._migrate_persisted_state_paths(
        home, home / "master", home / "local", home / "dispatcher",
        home / "targets.json")

    shim = (home / "master" / "master.cfg").read_text(encoding="utf-8")
    assert "exec(compile" in shim
    assert (home / "master.cfg").as_posix() in shim
    assert legacy_home.as_posix() not in shim
