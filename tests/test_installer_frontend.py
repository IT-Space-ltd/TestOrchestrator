"""Web tier + unit wiring in the Linux installer (scripts/install.py).

The shipped release has exactly one frontend: the Cheroot in-process
web tier behind the canonical ``arktos-cryosphere-web.service`` unit.
Buildbot is the sole orchestrator — master + local worker + ssh
dispatcher units are always staged and enabled alongside the app
units; there is no backend-switch flag or orchestrator choice.
"""
import argparse
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import install as inst  # noqa: E402  scripts/install.py
import provision_buildbot as pb  # noqa: E402  scripts/provision_buildbot.py


def _args():
    return argparse.Namespace()


def test_enabled_units_are_buildbot_only():
    """The shipped unit set: web + dispatch worker + buildbot
    master/local/ssh — nothing Dagu or Caddy."""
    units = inst._enabled_units(_args())
    assert units == (
        "arktos-cryosphere-web",
        "arktos-cryosphere-worker",
        "arktos-cryosphere-buildbot-master",
        "arktos-cryosphere-buildbot-local",
        "arktos-cryosphere-buildbot-ssh",
    )
    for u in units:
        assert "dagu" not in u
        assert "caddy" not in u


def test_web_unit_template_ships_in_repo():
    """The canonical web unit exists in deploy/ — staging must never
    reference a missing source."""
    assert (REPO / "deploy" / "arktos-cryosphere-web.service").is_file()


def test_no_dagu_or_caddy_units_in_repo():
    """The Dagu-free/Caddy-free release ships no legacy units."""
    names = {p.name for p in (REPO / "deploy").glob("*.service")}
    assert not any("dagu" in n or "caddy" in n for n in names)


def test_buildbot_units_execstart_entrypoints(tmp_path):
    """Regression: generated Buildbot units must invoke the venv's
    console entry points (``python -m buildbot.scripts.runner`` has no
    __main__ guard and exits silently) — and ExecStart= must carry the
    absolute path directly, no leading whitespace."""
    pb.main(["--home", str(tmp_path / "bb"), "--repo-root", str(REPO),
             "--python", sys.executable])
    units = sorted((tmp_path / "bb" / "units").glob("*.service"))
    assert {u.name for u in units} == {
        "arktos-cryosphere-buildbot-master.service",
        "arktos-cryosphere-buildbot-local.service",
        "arktos-cryosphere-buildbot-ssh.service",
    }
    for u in units:
        es = [ln for ln in u.read_text().splitlines()
              if ln.startswith("ExecStart=")]
        assert len(es) == 1
        cmd = es[0][len("ExecStart="):]
        assert cmd
        assert cmd == cmd.lstrip()       # no leading space
        exe = cmd.split()[0]
        assert exe.startswith("/")
        assert exe.endswith(("/buildbot", "/buildbot-worker"))
        assert "-m " not in cmd                  # console entry point
        assert " --nodaemon " in cmd + " "


def test_stage_web_unit_writes_canonical_name(tmp_path):
    cfg, payload, data = (tmp_path / p for p in ("config", "payload", "data"))
    for d in (cfg, payload, data):
        d.mkdir()
    inst._stage_web_unit(cfg, payload, data)
    unit = cfg / "arktos-cryosphere-web.service"
    assert unit.is_file()
    text = unit.read_text()
    # requested dirs replace the deploy template's production paths,
    # and the unit re-migrates before every start
    assert str(payload) in text
    assert str(data) in text
    assert str(cfg) in text
    assert "/opt/testorchestrator" not in text
    assert "ExecStartPre=" in text
    assert "db-upgrade" in text


def test_web_env_written_with_buildbot_wiring(tmp_path):
    """The staged units require EnvironmentFile=web.env — it carries
    the loopback Buildbot settings the portal bootstrap seeds from,
    and a rerun preserves TO_SECRET_KEY + TO_INSTALL_ID rather than
    silently invalidating sessions and install identity."""
    cfg = tmp_path / "config"; cfg.mkdir()
    data = tmp_path / "data"
    inst._write_web_env(cfg, data)
    first = (cfg / "web.env").read_text()
    assert f"TO_INSTANCE_DIR={data}" in first
    assert f"TO_CONFIG_DIR={cfg}" in first
    assert "TO_SECRET_KEY=" in first
    assert "TO_INSTALL_ID=" in first
    # Buildbot loopback wiring — no backend switch required.
    assert "TO_BUILDBOT_ENDPOINT=http://127.0.0.1:8010" in first
    assert f"TO_BUILDBOT_HOME={data}/buildbot" in first
    assert "TO_BUILDBOT_PB_PORT=9989" in first
    assert "TO_BUILDBOT_WWW_PORT=8010" in first
    key1 = [l for l in first.splitlines()
            if l.startswith("TO_SECRET_KEY=")][0]
    inst._write_web_env(cfg, data)
    second = (cfg / "web.env").read_text()
    key2 = [l for l in second.splitlines()
            if l.startswith("TO_SECRET_KEY=")][0]
    assert key1 == key2
    assert oct((cfg / "web.env").stat().st_mode & 0o777) == "0o640"


def test_web_env_preserves_operator_additions_on_rerun(tmp_path):
    """Reinstall/upgrade must not silently discard administrator-added
    environment lines (e.g. SSL_CERT_FILE for custom CA trust) — generated
    keys refresh, operator keys survive. Regression: acceptance finding —
    custom CA trust disappeared on reinstall."""
    cfg = tmp_path / "config"; cfg.mkdir()
    data = tmp_path / "data"
    inst._write_web_env(cfg, data)
    env_file = cfg / "web.env"
    env_file.write_text(env_file.read_text()
                        + "SSL_CERT_FILE=/etc/ssl/acceptance-ca.pem\n"
                        + "REQUESTS_CA_BUNDLE=/etc/ssl/acceptance-ca.pem\n")
    inst._write_web_env(cfg, data)
    second = env_file.read_text()
    assert "SSL_CERT_FILE=/etc/ssl/acceptance-ca.pem" in second
    assert "REQUESTS_CA_BUNDLE=/etc/ssl/acceptance-ca.pem" in second
    # generated keys still regenerate coherently (not blindly preserved):
    assert f"TO_INSTANCE_DIR={data}" in second
    assert "TO_BUILDBOT_ENDPOINT=http://127.0.0.1:8010" in second


def test_web_env_preserves_pb_port_choice_on_rerun(tmp_path):
    """TO_BUILDBOT_PB_PORT is a first-boot seed: once an install carries a
    non-default value, rewriting it to the hardcoded default makes the
    generated file lie about the provisioned master. Preserve the existing
    per-install value on rerun."""
    cfg = tmp_path / "config"; cfg.mkdir()
    data = tmp_path / "data"
    inst._write_web_env(cfg, data)
    env_file = cfg / "web.env"
    env_file.write_text(env_file.read_text().replace(
        "TO_BUILDBOT_PB_PORT=9989", "TO_BUILDBOT_PB_PORT=19989"))
    inst._write_web_env(cfg, data)
    second = env_file.read_text()
    assert "TO_BUILDBOT_PB_PORT=19989" in second
    assert "TO_BUILDBOT_PB_PORT=9989" not in second


def test_web_env_generated_keys_refresh_to_new_paths(tmp_path):
    """The inverse guarantee: installer-generated path keys must follow the
    CURRENT invocation — stale paths must not survive a relocation install."""
    cfg = tmp_path / "config"; cfg.mkdir()
    data = tmp_path / "data"
    inst._write_web_env(cfg, data)
    data2 = tmp_path / "data-relocated"
    inst._write_web_env(cfg, data2)
    second = (cfg / "web.env").read_text()
    lines = dict(l.split("=", 1) for l in second.splitlines() if "=" in l)
    assert lines["TO_INSTANCE_DIR"] == str(data2)
