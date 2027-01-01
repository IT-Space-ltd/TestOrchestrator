"""Operator-visible unassisted rename-upgrade journey."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import provision_buildbot as pb  # noqa: E402

scenarios("features/operator_upgrade.feature")


@pytest.fixture
def upgrade_flow(tmp_path):
    legacy_root = tmp_path / "TestOrchestrator"
    new_root = tmp_path / "Arktos Cryosphere"
    legacy_home = legacy_root / "buildbot"
    home = new_root / "buildbot"
    legacy_home.mkdir(parents=True)
    (legacy_home / "master.cfg").write_text(
        "# legacy generated config\n", encoding="utf-8")
    return {
        "tmp_path": tmp_path,
        "legacy_root": legacy_root,
        "new_root": new_root,
        "legacy_home": legacy_home,
        "home": home,
        "calls": [],
    }


@given("a buildbot home migrated from the legacy product path")
def migrated_buildbot_home(upgrade_flow):
    legacy_home = upgrade_flow["legacy_home"]
    buildbot = Path(sys.executable).parent / "buildbot"
    subprocess.run(
        [os.fspath(buildbot), "create-master",
         os.fspath(legacy_home / "master")],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for child in ("local", "dispatcher"):
        basedir = legacy_home / child
        basedir.mkdir(parents=True)
        (basedir / "buildbot.tac").write_text(
            f"basedir = '{basedir.as_posix()}'\n", encoding="utf-8")


@given("the master configuration link still points into the legacy path")
def legacy_master_config_link(upgrade_flow):
    legacy_home = upgrade_flow["legacy_home"]
    link = legacy_home / "master" / "master.cfg"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(legacy_home / "master.cfg")
    shutil.move(os.fspath(upgrade_flow["legacy_root"]),
                os.fspath(upgrade_flow["new_root"]))
    moved = upgrade_flow["home"] / "master" / "master.cfg"
    assert moved.is_symlink()
    assert not moved.exists()


@given("a persisted run specification contains legacy paths")
def persisted_run_spec(upgrade_flow):
    legacy_home = upgrade_flow["legacy_home"]
    run_specs = upgrade_flow["home"] / "run-specs"
    run_specs.mkdir(exist_ok=True)
    spec_path = run_specs / "ex-1.json"
    spec_path.write_text(json.dumps({
        "source_tar": (legacy_home / "staging" / "ex-1.tar").as_posix(),
        "nested": {
            "credential_stage":
                (legacy_home / "staging" / "ex-1.cred").as_posix(),
        },
    }), encoding="utf-8")
    assert spec_path.exists()


@when("the operator reruns buildbot provisioning unassisted")
def rerun_provisioning(upgrade_flow, monkeypatch):
    home = upgrade_flow["home"]
    moved_link = home / "master" / "master.cfg"
    real_run = pb.subprocess.run

    def checked_run(argv, **kwargs):
        argv = list(argv)
        upgrade_flow["calls"].append(argv)
        if "upgrade-master" in argv:
            assert moved_link.exists()
            assert moved_link.is_symlink()
            assert moved_link.resolve() == (home / "master.cfg").resolve()
        return real_run(argv, **kwargs)

    monkeypatch.setattr(pb.subprocess, "run", checked_run)
    pb.main(["--home", os.fspath(home), "--repo-root", os.fspath(REPO),
             "--setup", "--no-units"])


@then("upgrade-master runs only after the master configuration link is canonical")
def upgrade_master_ran_with_canonical_link(upgrade_flow):
    home = upgrade_flow["home"]
    moved_link = home / "master" / "master.cfg"
    assert any("upgrade-master" in argv for argv in upgrade_flow["calls"])
    assert moved_link.is_symlink()
    assert moved_link.resolve() == (home / "master.cfg").resolve()
    tac = (home / "master" / "buildbot.tac").read_text(encoding="utf-8")
    assert upgrade_flow["legacy_home"].as_posix() not in tac
    assert (home / "master").as_posix() in tac


@then("the persisted run specification uses the renamed home")
def run_spec_uses_renamed_home(upgrade_flow):
    home = upgrade_flow["home"]
    spec = json.loads((home / "run-specs" / "ex-1.json").read_text(
        encoding="utf-8"))
    assert spec["source_tar"] == (home / "staging" / "ex-1.tar").as_posix()
    assert spec["nested"]["credential_stage"] == (
        home / "staging" / "ex-1.cred").as_posix()
    assert upgrade_flow["legacy_home"].as_posix() not in json.dumps(spec)
