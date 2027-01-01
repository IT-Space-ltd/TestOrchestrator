"""Behavior-focused release artifact and package-completeness coverage.

The release builders are operator tooling rather than interactive product UI.
These tests therefore use real temporary archives, file trees, wheel ZIPs and
checksum manifests while substituting only network access, package-manager
invocations, pip downloads and the final NSIS/compiler subprocess boundaries.
"""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "build-scripts"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import _common  # noqa: E402
import build_bundle  # noqa: E402
import build_linux  # noqa: E402
import build_linux_installer  # noqa: E402
import build_windows  # noqa: E402
import validate_package  # noqa: E402

UTF8 = "utf-8"
GET_PIP = "get-pip.py"
WORKER_VERSION = "4.3.0"
LINUX_WORKER_TAR = (
    f"Arktos-Cryosphere-Buildbot-Worker-{WORKER_VERSION}-linux-x86_64.tar.gz")
WORKER_SOURCES_TAR = (
    f"Arktos-Cryosphere-Buildbot-Sources-{WORKER_VERSION}.tar.gz")
WORKER_SETUP_EXE = (
    f"Arktos-Cryosphere-Buildbot-Worker-Setup-{WORKER_VERSION}-UNSIGNED.exe")


def _completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        [], returncode, stdout=stdout, stderr=stderr)


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_path(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _Response:
    def __init__(self, data):
        self._stream = io.BytesIO(data)

    def read(self, *args):
        return self._stream.read(*args)

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        return False


@pytest.fixture
def log_factory(tmp_path, monkeypatch):
    monkeypatch.setattr(_common, "RELEASE_DIR", tmp_path / "release-logs")
    created = []

    def factory(platform_name="test"):
        log = _common.Log(platform_name)
        created.append(log)
        return log

    yield factory
    for log in created:
        log.close()


class _FakeLog:
    instances = []

    def __init__(self, platform_name):
        self.platform_name = platform_name
        self.messages = []
        self.steps = []
        self.closed = False
        self.path = Path(f"{platform_name}.log")
        self.__class__.instances.append(self)

    def write(self, message=""):
        self.messages.append(message)

    def step(self, message):
        self.steps.append(message)
        self.write(message)

    def close(self):
        self.closed = True

    @classmethod
    def reset(cls):
        cls.instances = []

    @classmethod
    def latest(cls):
        return cls.instances[-1]


def _write_wheel(path, package="demo", license_text="license text"):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{package}/__init__.py", "# package\n")
        archive.writestr(
            f"{package}-1.0.dist-info/METADATA", "Metadata-Version: 2.1\n")
        archive.writestr(
            f"{package}-1.0.dist-info/LICENSE", license_text)


def _write_valid_get_pip(repo):
    target = repo / "3rdparty" / GET_PIP
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"offline pip bootstrap")
    return target


def _common_assets(repo):
    get_pip = repo / "3rdparty" / GET_PIP
    get_pip_sha = _sha256_path(get_pip) if get_pip.is_file() else "0" * 64
    return {
        "get_pip": {"sha256": get_pip_sha},
        "python_embed_windows": {
            "url": "https://example.test/python.zip",
            "sha256": "0" * 64,
            "version": "3.12.11",
        },
        "buildbot_worker": {"version": WORKER_VERSION},
        "pip_wheel": {"version": "26.3.1"},
    }


def test_requirements_pin_reads_exact_pin_and_rejects_missing(
        tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text(
        " # comment\nparamiko==3.1.0\nflask>=3\n", encoding=UTF8)
    monkeypatch.setattr(_common, "REPO", tmp_path)

    assert _common._requirements_pin("paramiko") == "3.1.0"
    with pytest.raises(ValueError, match="not pinned"):
        _common._requirements_pin("missing-package")


def test_build_log_persists_messages_and_steps(log_factory, capsys):
    log = log_factory("linux-test")

    log.write("plain message")
    log.step("stage artifacts")
    log.close()

    content = log.path.read_text(encoding=UTF8)
    assert "plain message" in content
    assert "=== stage artifacts ===" in content
    assert "plain message" in capsys.readouterr().out


def test_run_merges_environment_logs_output_and_returns_requested_stream(
        tmp_path, monkeypatch, log_factory):
    calls = []

    def fake_run(cmd, cwd, env, capture_output, text):
        calls.append({"cmd": cmd, "cwd": cwd, "env": env,
                      "capture_output": capture_output, "text": text})
        return _completed(stdout="stdout\n", stderr="stderr\n")

    monkeypatch.setattr(_common.subprocess, "run", fake_run)
    monkeypatch.setenv("TO_RELEASE_TEST_ENV", "base")
    log = log_factory()

    combined = _common.run(["python", "-V"], log, cwd=tmp_path,
                           env={"EXTRA": "yes"})
    captured = _common.run(["python", "-m", "pip"], log, capture=True)

    assert combined == "stdout\nstderr\n"
    assert captured == "stdout\n"
    assert calls[0]["cmd"] == ["python", "-V"]
    assert calls[0]["cwd"] == tmp_path
    assert calls[0]["env"]["TO_RELEASE_TEST_ENV"] == "base"
    assert calls[0]["env"]["EXTRA"] == "yes"
    assert calls[0]["capture_output"] is True
    assert calls[0]["text"] is True
    log.close()
    assert "$ python -V" in log.path.read_text(encoding=UTF8)
    assert "stderr" in log.path.read_text(encoding=UTF8)


def test_run_failure_raises_actionable_tail(log_factory, monkeypatch):
    output = "".join(f"line-{number}\n" for number in range(20))

    def fake_run(*_args, **_kwargs):
        return _completed(returncode=7, stdout=output)

    monkeypatch.setattr(_common.subprocess, "run", fake_run)
    log = log_factory()

    with pytest.raises(_common.BuildError, match="command failed") as excinfo:
        _common.run(["compiler"], log)

    message = str(excinfo.value)
    assert "exit 7" in message
    assert "line-19" in message
    assert "line-04" not in message


def test_sha256_file_streams_expected_digest(tmp_path):
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"abc" * 700000)

    assert _common.sha256_file(payload) == _sha256_path(payload)


def test_fetch_reuses_valid_cached_artifact(tmp_path, monkeypatch, log_factory):
    data = b"cached artifact"
    dest = tmp_path / "downloads" / "artifact.bin"
    dest.parent.mkdir()
    dest.write_bytes(data)

    def forbidden_urlopen(_url, timeout):
        raise AssertionError(f"network fetch attempted despite cache: {timeout}")

    monkeypatch.setattr(_common.urllib.request, "urlopen", forbidden_urlopen)

    result = _common.fetch(
        "https://example.test/artifact", dest, _sha256_bytes(data), log_factory())

    assert result == dest
    assert dest.read_bytes() == data


def test_fetch_replaces_stale_cache_and_verifies_successful_download(
        tmp_path, monkeypatch, log_factory):
    data = b"fresh artifact"
    dest = tmp_path / "artifact.bin"
    dest.write_bytes(b"stale")
    monkeypatch.setattr(
        _common.urllib.request, "urlopen",
        lambda _url, timeout: _Response(data))
    log = log_factory()

    result = _common.fetch(
        "https://example.test/artifact", dest, _sha256_bytes(data), log)

    assert result == dest
    assert dest.read_bytes() == data
    assert not dest.with_suffix(".bin.part").exists()
    log.close()
    assert "verified artifact.bin" in log.path.read_text(encoding=UTF8)


def test_fetch_download_failure_removes_partial_file(
        tmp_path, monkeypatch, log_factory):
    dest = tmp_path / "artifact.bin"

    def failing_urlopen(_url, timeout):
        raise OSError("network unavailable")

    monkeypatch.setattr(_common.urllib.request, "urlopen", failing_urlopen)
    log = log_factory()

    with pytest.raises(_common.BuildError, match="download failed"):
        _common.fetch("https://example.test/artifact", dest, "0" * 64, log)
    assert not dest.with_suffix(".bin.part").exists()


def test_fetch_checksum_mismatch_removes_untrusted_download(
        tmp_path, monkeypatch, log_factory):
    dest = tmp_path / "artifact.bin"
    monkeypatch.setattr(
        _common.urllib.request, "urlopen",
        lambda _url, timeout: _Response(b"untrusted"))
    log = log_factory()

    with pytest.raises(_common.BuildError, match="checksum mismatch"):
        _common.fetch("https://example.test/artifact", dest, "0" * 64, log)
    assert not dest.exists()
    assert not dest.with_suffix(".bin.part").exists()


def test_read_pin_file_accepts_pairs_bare_digest_and_ignores_malformed(
        tmp_path):
    pins = tmp_path / "pins.txt"
    pins.write_text(
        "# comment\n\nabc123  artifact.whl\nmalformed line ignored\ndef456\n",
        encoding=UTF8)

    assert _common.read_pin_file(pins) == {
        "artifact.whl": "abc123", "pins": "def456"}


def test_git_info_reports_commit_branch_and_dirty_state(monkeypatch):
    def fake_run(cmd, cwd, capture_output, text):
        if cmd == ["git", "rev-parse", "HEAD"]:
            return _completed(stdout="abcdef1234567890\n")
        if cmd == ["git", "status", "--porcelain"]:
            return _completed(stdout=" M file\n")
        return _completed(stdout="feature/2.9.0\n")

    monkeypatch.setattr(_common.subprocess, "run", fake_run)

    assert _common.git_info() == {
        "commit": "abcdef1234567890", "short": "abcdef123456",
        "dirty": True, "branch": "feature/2.9.0"}


def test_git_info_marks_missing_commit_unknown(monkeypatch):
    def fake_run(cmd, cwd, capture_output, text):
        return _completed(stdout="")

    monkeypatch.setattr(_common.subprocess, "run", fake_run)

    info = _common.git_info()
    assert info["commit"] == "unknown"
    assert info["short"] == "unknown"
    assert info["dirty"] is False


def test_release_version_reads_single_authoritative_metadata(
        tmp_path, monkeypatch):
    release = tmp_path / "release"
    release.mkdir()
    (release / "release.json").write_text(
        json.dumps({"version": "2.9.0"}), encoding=UTF8)
    monkeypatch.setattr(_common, "REPO", tmp_path)

    assert _common.release_version() == "2.9.0"


def test_venv_python_reuses_existing_interpreter(tmp_path, monkeypatch,
                                                 log_factory):
    python = tmp_path / "build" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n", encoding=UTF8)

    def forbidden_builder(*_args, **_kwargs):
        raise AssertionError("venv recreated despite reusable interpreter")

    monkeypatch.setattr(_common.venv, "EnvBuilder", forbidden_builder)

    assert _common.venv_python(tmp_path / "build", log_factory()) == python


def test_venv_python_falls_back_to_pipless_venv_when_ensurepip_unavailable(
        tmp_path, monkeypatch, log_factory):
    modes = []

    class FakeBuilder:
        def __init__(self, with_pip=False, clear=False):
            self.with_pip = with_pip
            self.clear = clear

        def create(self, path):
            modes.append((self.with_pip, self.clear))
            if self.with_pip:
                raise SystemExit(1)
            Path(path).mkdir(parents=True)

    monkeypatch.setattr(_common.venv, "EnvBuilder", FakeBuilder)
    log = log_factory()

    python = _common.venv_python(tmp_path / "build", log)

    assert python == tmp_path / "build" / "venv" / "bin" / "python"
    assert modes == [(True, False), (False, False)]
    log.close()
    assert "ensurepip unavailable" in log.path.read_text(encoding=UTF8)


def test_stage_get_pip_requires_pin_and_vendored_file(
        tmp_path, monkeypatch, log_factory):
    monkeypatch.setattr(_common, "ASSETS", {})
    log = log_factory()
    with pytest.raises(_common.BuildError, match="no get-pip pin"):
        _common.stage_get_pip(tmp_path / GET_PIP, log)

    monkeypatch.setattr(_common, "ASSETS", {"get_pip": {"sha256": "0" * 64}})
    monkeypatch.setattr(_common, "REPO", tmp_path)
    log = log_factory()
    with pytest.raises(_common.BuildError, match="vendored pip bootstrap missing"):
        _common.stage_get_pip(tmp_path / GET_PIP, log)


def test_stage_get_pip_rejects_wrong_hash_and_copies_valid_bootstrap(
        tmp_path, monkeypatch, log_factory):
    vendored = _write_valid_get_pip(tmp_path)
    monkeypatch.setattr(_common, "REPO", tmp_path)
    monkeypatch.setattr(
        _common, "ASSETS", {"get_pip": {"sha256": "0" * 64}})
    log = log_factory()
    with pytest.raises(_common.BuildError, match="does not match"):
        _common.stage_get_pip(tmp_path / "copy" / GET_PIP, log)

    monkeypatch.setattr(
        _common, "ASSETS", {"get_pip": {"sha256": _sha256_path(vendored)}})
    dest = tmp_path / "copy" / GET_PIP
    result = _common.stage_get_pip(dest, log_factory())

    assert result == dest
    assert dest.read_bytes() == vendored.read_bytes()


def test_ensure_pip_returns_when_venv_already_has_pip(monkeypatch, log_factory):
    monkeypatch.setattr(
        _common.subprocess, "run",
        lambda *args, **kwargs: _completed(stdout="pip 26\n"))

    def forbidden_stage(_dest, _log):
        raise AssertionError("pip bootstrap staged although pip exists")

    monkeypatch.setattr(_common, "stage_get_pip", forbidden_stage)
    _common.ensure_pip(Path("venv-python"), log_factory())


def test_ensure_pip_bootstraps_with_verified_get_pip(
        tmp_path, monkeypatch, log_factory):
    monkeypatch.setattr(
        _common.subprocess, "run",
        lambda *args, **kwargs: _completed(returncode=1))
    monkeypatch.setattr(_common, "BUILD_ROOT", tmp_path)
    bootstrap = tmp_path / "downloads" / GET_PIP
    monkeypatch.setattr(
        _common, "stage_get_pip",
        lambda dest, log: bootstrap if dest == bootstrap else dest)
    commands = []
    monkeypatch.setattr(
        _common, "run", lambda cmd, log: commands.append(cmd) or "")

    _common.ensure_pip(Path("venv-python"), log_factory())

    assert commands == [[str(Path("venv-python")), str(bootstrap)]]


def test_local_makensis_prefers_user_space_extracted_copy(
        tmp_path, monkeypatch):
    extracted = tmp_path / "nsis" / "usr" / "bin" / "makensis"
    extracted.parent.mkdir(parents=True)
    extracted.write_text("#!/bin/sh\n", encoding=UTF8)
    monkeypatch.setattr(_common, "_LOCAL_NSIS", tmp_path / "nsis")

    assert _common._extracted_makensis() == str(extracted)
    assert _common._local_makensis() == str(extracted)


def test_ensure_makensis_uses_existing_path_without_install(
        monkeypatch, log_factory):
    monkeypatch.setattr(
        _common.shutil, "which",
        lambda name: "/usr/bin/makensis" if name == "makensis" else None)

    assert _common.ensure_makensis(log_factory()) == "/usr/bin/makensis"


def test_ensure_makensis_linux_sudo_failure_uses_user_space_extraction(
        tmp_path, monkeypatch, log_factory):
    local = tmp_path / "nsis"
    extracted = local / "usr" / "bin" / "makensis"
    monkeypatch.setattr(_common, "_LOCAL_NSIS", local)
    monkeypatch.setattr(_common.sys, "platform", "linux")

    def which(name):
        return "/usr/bin/apt-get" if name == "apt-get" else None

    def fake_run(cmd, log, cwd=None):
        if cmd[:2] == ["sudo", "-n"]:
            raise _common.BuildError("sudo unavailable")
        raise AssertionError(f"unexpected install command {cmd}")

    def fake_extract(log):
        extracted.parent.mkdir(parents=True, exist_ok=True)
        extracted.write_text("#!/bin/sh\n", encoding=UTF8)

    monkeypatch.setattr(_common.shutil, "which", which)
    monkeypatch.setattr(_common, "run", fake_run)
    monkeypatch.setattr(_common, "_extract_nsis_debs", fake_extract)
    monkeypatch.delenv("NSISDIR", raising=False)

    result = _common.ensure_makensis(log_factory())

    assert result == str(extracted)
    assert os.environ["NSISDIR"] == str(local / "usr" / "share" / "nsis")


def test_ensure_makensis_reports_actionable_error_when_unavailable(
        monkeypatch, log_factory):
    monkeypatch.setattr(_common.shutil, "which", lambda _name: None)
    monkeypatch.setattr(_common, "_local_makensis", lambda: None)
    monkeypatch.setattr(_common.sys, "platform", "linux")
    log = log_factory()

    with pytest.raises(_common.BuildError, match="makensis .*required"):
        _common.ensure_makensis(log)


def test_extract_nsis_debs_downloads_extracts_and_enables_local_tool(
        tmp_path, monkeypatch, log_factory):
    local = tmp_path / "nsis"
    monkeypatch.setattr(_common, "_LOCAL_NSIS", local)
    monkeypatch.setattr(_common, "BUILD_ROOT", tmp_path / "build")
    monkeypatch.setattr(
        _common.shutil, "which",
        lambda name: f"/usr/bin/{name}" if name in {"apt-get", "dpkg"} else None)
    commands = []

    def fake_run(cmd, log, cwd=None):
        commands.append((cmd, cwd))
        if cmd[:2] == ["apt-get", "download"]:
            (cwd / "nsis.deb").write_bytes(b"deb")
        if cmd[0] == "dpkg":
            target = local / "usr" / "bin" / "makensis"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("#!/bin/sh\n", encoding=UTF8)

    monkeypatch.setattr(_common, "run", fake_run)

    _common._extract_nsis_debs(log_factory())

    assert commands[0][0][:2] == ["apt-get", "download"]
    assert commands[1][0][0] == "dpkg"
    assert _common._local_makensis() is not None


def test_extract_nsis_debs_returns_after_download_failure(
        tmp_path, monkeypatch, log_factory):
    monkeypatch.setattr(_common, "BUILD_ROOT", tmp_path / "build")
    monkeypatch.setattr(
        _common.shutil, "which",
        lambda name: f"/usr/bin/{name}" if name in {"apt-get", "dpkg"} else None)

    def failing_run(*_args, **_kwargs):
        raise _common.BuildError("download failed")

    monkeypatch.setattr(_common, "run", failing_run)
    log = log_factory()

    _common._extract_nsis_debs(log)

    log.close()
    assert "cannot provision NSIS" in log.path.read_text(encoding=UTF8)


def test_extract_nsis_debs_noops_without_debian_tools(monkeypatch, log_factory):
    monkeypatch.setattr(_common.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        _common, "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("apt/dpkg invoked without host tools")))

    _common._extract_nsis_debs(log_factory())


def test_stage_buildbot_worker_payload_stages_runtime_scripts_wheels_and_notices(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    payload_src = repo / "packaging" / "windows" / "bb-worker-payload-src"
    payload_src.mkdir(parents=True)
    for name in ("setup-worker.py", "worker-tray.py", "stop-tray.cmd",
                 "start-tray.cmd", "reconfigure-worker.py",
                 "reconfigure-worker.cmd", "preinstall-stop.cmd"):
        (payload_src / name).write_text(f"{name}\n", encoding=UTF8)
    (repo / "packaging" / "windows" / "it.ico").write_bytes(b"icon")
    _write_valid_get_pip(repo)
    (repo / "3rdparty" / "CORRESPONDING-SOURCES.txt").write_text(
        "sources\n", encoding=UTF8)
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))

    embed = tmp_path / "python-embed.zip"
    with zipfile.ZipFile(embed, "w") as archive:
        archive.writestr("python.exe", "embedded")
    monkeypatch.setattr(_common, "fetch", lambda *_args: embed)
    monkeypatch.setattr(_common, "venv_python", lambda *_args: Path("vpy"))
    monkeypatch.setattr(_common, "ensure_pip", lambda *_args: None)

    def fake_pip_download(cmd, log):
        wheel_dir = Path(cmd[cmd.index("-d") + 1])
        _write_wheel(wheel_dir / "buildbot_worker-4.3.0-py3-none-any.whl",
                     package="buildbot_worker")
        (wheel_dir / "broken.whl").write_bytes(b"not a zip")

    monkeypatch.setattr(_common, "run", fake_pip_download)
    log = log_factory()

    out = _common.stage_buildbot_worker_payload(tmp_path / "build", log)

    assert (out / "python-embed" / "python.exe").is_file()
    assert (out / GET_PIP).read_bytes() == (repo / "3rdparty" / GET_PIP).read_bytes()
    assert (out / "setup-worker.py").is_file()
    assert (out / "worker-tray.py").is_file()
    assert (out / "it.ico").read_bytes() == b"icon"
    licenses = out / "licenses"
    assert (licenses / "CORRESPONDING-SOURCES.txt").is_file()
    assert (licenses / "buildbot_worker-LICENSE").read_text(encoding=UTF8) == \
        "license text"
    assert len(list((out / "wheels").glob("*.whl"))) == 2
    log.close()
    text = log.path.read_text(encoding=UTF8)
    assert "bb worker payload staged" in text


def test_fetch_buildbot_linux_wheels_downloads_pinned_closure_and_licenses(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))
    monkeypatch.setattr(_common, "venv_python", lambda *_args: Path("vpy"))
    monkeypatch.setattr(_common, "ensure_pip", lambda *_args: None)
    commands = []

    def fake_run(cmd, log):
        commands.append(cmd)
        wheel_dir = Path(cmd[cmd.index("-d") + 1])
        _write_wheel(wheel_dir / "buildbot-4.3.0-py3-none-any.whl",
                     package="buildbot")

    monkeypatch.setattr(_common, "run", fake_run)

    out = _common.fetch_buildbot_linux_wheels(tmp_path / "build", log_factory())

    assert out == repo / "3rdparty" / "buildbot-wheels"
    assert (out / "buildbot-4.3.0-py3-none-any.whl").is_file()
    assert (repo / "3rdparty" / "licenses" / "buildbot-LICENSE").is_file()
    command = commands[0]
    assert "--platform" not in command
    assert f"buildbot[bundled]=={WORKER_VERSION}" in command
    assert f"paramiko=={_common.PARAMIKO_VERSION}" in command


def test_extract_wheel_licenses_copies_license_family_and_warns_on_bad_wheel(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(_common, "REPO", repo)
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    _write_wheel(wheels / "alpha-1.0-py3-none-any.whl", package="alpha")
    with zipfile.ZipFile(wheels / "beta-2.0-py3-none-any.whl", "w") as archive:
        archive.writestr("beta-2.0.dist-info/NOTICE", "notice")
        archive.writestr("beta-2.0.dist-info/METADATA", "metadata")
    (wheels / "broken-1.0.whl").write_bytes(b"broken")
    log = log_factory()

    count = _common.extract_wheel_licenses(wheels, log)

    license_dir = repo / "3rdparty" / "licenses"
    assert count == 2
    assert (license_dir / "alpha-LICENSE").is_file()
    assert (license_dir / "beta-NOTICE").read_text(encoding=UTF8) == "notice"
    log.close()
    text = log.path.read_text(encoding=UTF8)
    assert "WARN unreadable wheel" in text
    assert "extracted 2 license files" in text


def test_build_linux_worker_bundle_archives_offline_versions_and_copy(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "install_linux_worker.sh").write_text(
        "#!/bin/sh\n", encoding=UTF8)
    (repo / "packaging" / "windows").mkdir(parents=True)
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))
    bootstrap = tmp_path / "bootstrap" / GET_PIP
    bootstrap.parent.mkdir()
    bootstrap.write_bytes(b"bootstrap")
    monkeypatch.setattr(
        _common, "stage_get_pip", lambda dest, log: bootstrap)
    monkeypatch.setattr(_common, "venv_python", lambda *_args: Path("vpy"))
    monkeypatch.setattr(_common, "ensure_pip", lambda *_args: None)
    build_dir = tmp_path / "build"
    stale = build_dir / LINUX_WORKER_TAR
    build_dir.mkdir()
    stale.write_bytes(b"stale")
    commands = []

    def fake_run(cmd, log):
        commands.append(cmd)
        wheel_dir = Path(cmd[cmd.index("-d") + 1])
        wheel_dir.mkdir(parents=True, exist_ok=True)
        if "--python-version" in cmd:
            version = cmd[cmd.index("--python-version") + 1].replace(".", "")
            _write_wheel(
                wheel_dir / f"buildbot_worker-{WORKER_VERSION}-cp{version}-none-any.whl",
                package="buildbot_worker")
        else:
            _write_wheel(wheel_dir / "pip-26.3.1-py3-none-any.whl",
                         package="pip")

    monkeypatch.setattr(_common, "run", fake_run)

    out = _common.build_linux_worker_bundle(build_dir, log_factory())

    assert out == build_dir / LINUX_WORKER_TAR
    assert out.read_bytes() != b"stale"
    with tarfile.open(out, "r:gz") as archive:
        names = set(archive.getnames())
    assert "install_linux_worker.sh" in names
    assert GET_PIP in names
    assert any(name.startswith("bb-wheels/buildbot_worker-") for name in names)
    assert any(name.startswith("bb-wheels/pip-") for name in names)
    assert (repo / "packaging" / "windows" / LINUX_WORKER_TAR).is_file()
    python_versions = [
        cmd[cmd.index("--python-version") + 1]
        for cmd in commands if "--python-version" in cmd]
    assert python_versions == ["3.10", "3.11", "3.12"]


def test_build_corresponding_sources_fetches_exact_sdists_and_build_scripts(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    script_sources = [
        ("scripts/provision_buildbot.py", "provision"),
        ("deploy/buildbot/master.cfg", "master"),
        ("scripts/install_linux_worker.sh", "linux"),
        ("packaging/windows/bb-worker-payload-src/setup-worker.py", "setup"),
        ("packaging/windows/buildbot-worker-installer.nsi", "worker"),
        ("packaging/windows/app-installer.nsi", "app"),
        ("scripts/init_env.py", "init"),
    ]
    for relative, marker in script_sources:
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{marker}\n", encoding=UTF8)
    (repo / "3rdparty").mkdir(parents=True, exist_ok=True)
    (repo / "3rdparty" / "CORRESPONDING-SOURCES.txt").write_text(
        "sources\n", encoding=UTF8)
    (repo / "packaging" / "windows").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))
    monkeypatch.setattr(_common, "PARAMIKO_VERSION", "3.5.1")
    metadata_urls = []
    downloads = []

    def fake_urlopen(url, timeout):
        metadata_urls.append(url)
        package = url.split("/pypi/", 1)[1].split("/", 1)[0]
        version = "3.5.1" if package == "paramiko" else WORKER_VERSION
        filename = f"{package}-{version}.tar.gz"
        payload = json.dumps({"urls": [{
            "packagetype": "sdist", "filename": filename,
            "url": f"https://files.example.test/{filename}"}]}).encode()
        return _Response(payload)

    def fake_run(cmd, log):
        downloads.append(cmd)
        target = Path(cmd[cmd.index("-o") + 1])
        target.write_bytes(f"source for {target.name}".encode())

    monkeypatch.setattr(_common.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(_common, "run", fake_run)
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    (build_dir / WORKER_SOURCES_TAR).write_bytes(b"stale")

    out = _common.build_corresponding_sources(build_dir, log_factory())

    assert out == build_dir / WORKER_SOURCES_TAR
    assert any(f"/paramiko/{'3.5.1'}/json" in url for url in metadata_urls)
    assert all(any(f"/{pkg}/{WORKER_VERSION}/json" in url for url in metadata_urls)
               for pkg in ("buildbot", "buildbot-worker", "buildbot-www"))
    assert len(downloads) == 4
    with tarfile.open(out, "r:gz") as archive:
        names = set(archive.getnames())
        assert "sdists/buildbot-4.3.0.tar.gz" in names
        assert "sdists/paramiko-3.5.1.tar.gz" in names
        assert "build-and-install/provision_buildbot.py" in names
        assert "build-and-install/master.cfg" in names
        assert "build-and-install/setup-worker.py" in names
        assert "CORRESPONDING-SOURCES.txt" in names
    assert (repo / "packaging" / "windows" / WORKER_SOURCES_TAR).is_file()
    assert out.read_bytes() != b"stale"


def test_build_buildbot_worker_installer_removes_stale_outputs_and_requires_result(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    win = repo / "packaging" / "windows"
    win.mkdir(parents=True)
    stale = win / "Arktos-Cryosphere-Buildbot-Worker-old.exe"
    stale.write_bytes(b"stale")
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))
    monkeypatch.setattr(_common, "ensure_makensis", lambda _log: "makensis")
    staged = []
    monkeypatch.setattr(
        _common, "stage_buildbot_worker_payload",
        lambda build_dir, log: staged.append(build_dir) or Path("payload"))
    commands = []

    def fake_makensis(cmd, log, cwd=None):
        commands.append((cmd, cwd))
        (cwd / WORKER_SETUP_EXE).write_bytes(b"installer")

    monkeypatch.setattr(_common, "run", fake_makensis)

    result = _common.build_buildbot_worker_installer(
        tmp_path / "build", log_factory())

    assert result == win / WORKER_SETUP_EXE
    assert not stale.exists()
    assert staged == [tmp_path / "build"]
    assert commands == [([
        "makensis", "-V2", f"-DVERSION={WORKER_VERSION}",
        "buildbot-worker-installer.nsi"], win)]


def test_build_buildbot_worker_installer_fails_when_compiler_produces_nothing(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    (repo / "packaging" / "windows").mkdir(parents=True)
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))
    monkeypatch.setattr(_common, "ensure_makensis", lambda _log: "makensis")
    monkeypatch.setattr(
        _common, "stage_buildbot_worker_payload", lambda *_args: Path("payload"))
    monkeypatch.setattr(_common, "run", lambda *args, **kwargs: "")
    log = log_factory()

    with pytest.raises(_common.BuildError, match="produced no buildbot worker"):
        _common.build_buildbot_worker_installer(tmp_path / "build", log)


def test_safe_extract_and_unzip_safely_extract_valid_archives(tmp_path):
    tar_path = tmp_path / "valid.tar.gz"
    payload = b"tar payload"
    with tarfile.open(tar_path, "w:gz") as archive:
        info = tarfile.TarInfo("root/file.txt")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    tar_dest = tmp_path / "tar-out"
    with tarfile.open(tar_path, "r:gz") as archive:
        _common.safe_extract(archive, tar_dest)
    assert (tar_dest / "root" / "file.txt").read_bytes() == payload

    zip_path = tmp_path / "valid.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("root/zip.txt", "zip payload")
    zip_dest = tmp_path / "zip-out"
    _common.unzip_safely(zip_path, zip_dest)
    assert (zip_dest / "root" / "zip.txt").read_text(encoding=UTF8) == \
        "zip payload"


def test_unzip_safely_rejects_traversal_before_extraction(tmp_path):
    archive_path = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../escape.txt", "bad")

    with pytest.raises(_common.BuildError, match="unsafe path"):
        _common.unzip_safely(archive_path, tmp_path / "dest")
    assert not (tmp_path / "escape.txt").exists()


def test_write_checksums_records_sizes_and_digests(tmp_path, log_factory):
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"first")
    second.write_bytes(b"second-longer")
    dest = tmp_path / "SHA256SUMS.txt"

    sums = _common.write_checksums([first, second], dest, log_factory())

    assert sums["first.bin"] == {
        "sha256": _sha256_path(first), "size": 5}
    assert sums["second.bin"]["size"] == len(b"second-longer")
    lines = dest.read_text(encoding=UTF8).splitlines()
    assert lines[0].endswith("  first.bin")
    assert len(lines) == 2


def test_clean_release_dir_replaces_only_requested_platform(
        tmp_path, monkeypatch):
    monkeypatch.setattr(_common, "RELEASE_DIR", tmp_path)
    linux = tmp_path / "linux"
    windows = tmp_path / "windows"
    linux.mkdir(parents=True)
    windows.mkdir()
    (linux / "old").write_text("old", encoding=UTF8)
    (windows / "keep").write_text("keep", encoding=UTF8)

    _common.clean_release_dir("linux")

    assert linux.is_dir()
    assert not (linux / "old").exists()
    assert (windows / "keep").is_file()


def test_finalise_places_artifacts_checksums_and_machine_manifest(
        tmp_path, monkeypatch, log_factory):
    monkeypatch.setattr(_common, "RELEASE_DIR", tmp_path / "release")
    monkeypatch.setattr(_common, "release_version", lambda: "2.9.0")
    monkeypatch.setattr(
        _common, "tool_versions", lambda: {"python": "3.12", "makensis": "absent"})
    out = tmp_path / "release" / "linux"
    out.mkdir(parents=True)
    already = out / "already.bin"
    already.write_bytes(b"already")
    external = tmp_path / "external.bin"
    external.write_bytes(b"external")
    git = {"commit": "abcdef", "short": "abcdef", "dirty": False,
           "branch": "main"}
    log = log_factory()

    result = _common.finalise(
        log, "linux", git, [already, external], {"extra": True},
        [{"name": "check", "ok": True}])

    assert result == out
    assert (out / "already.bin").read_bytes() == b"already"
    assert (out / "external.bin").read_bytes() == b"external"
    manifest = json.loads((out / "build-manifest.json").read_text(encoding=UTF8))
    assert manifest["version"] == "2.9.0"
    assert manifest["platform"] == "linux"
    assert manifest["source"]["commit"] == "abcdef"
    assert manifest["tools"]["makensis"] == "absent"
    assert manifest["artifacts"]["external.bin"]["sha256"] == \
        _sha256_bytes(b"external")
    assert manifest["validations"] == [{"name": "check", "ok": True}]
    assert manifest["extra"] is True
    checksum_lines = (out / "SHA256SUMS.txt").read_text(encoding=UTF8)
    assert "already.bin" in checksum_lines
    assert "external.bin" in checksum_lines


def test_tool_versions_reports_available_and_absent_tools(monkeypatch):
    monkeypatch.setattr(_common.shutil, "which", lambda _name: "/usr/bin/makensis")
    monkeypatch.setattr(
        _common.subprocess, "run",
        lambda *args, **kwargs: _completed(stdout="v3.10\n"))
    versions = _common.tool_versions()
    assert versions["makensis"] == "v3.10"
    assert versions["buildbot_worker"] == WORKER_VERSION
    assert versions["python_embed_windows"]

    monkeypatch.setattr(_common.shutil, "which", lambda _name: None)
    monkeypatch.setattr(_common, "_local_makensis", lambda: None)
    assert _common.tool_versions()["makensis"] == "absent"


def test_require_raises_only_for_false_condition():
    _common.require(True, "not raised")
    with pytest.raises(_common.BuildError, match="explain requirement"):
        _common.require(False, "explain requirement")


def _tar_bytes(root_name, files=None):
    files = files or {"install.sh": "#!/bin/sh\n"}
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for relative, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(f"{root_name}/{relative}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return output.getvalue()


def _write_validation_package(tarball, root_name):
    tarball.write_bytes(_tar_bytes(root_name))


def test_validate_release_package_checks_extracted_package_and_run_roundtrip(
        tmp_path, monkeypatch, log_factory):
    root = "arktos-cryosphere-2.9.0-linux-x86_64"
    tarball = tmp_path / f"{root}.tar.gz"
    _write_validation_package(tarball, root)
    embedded = _tar_bytes(root)
    marker = b"__TO_ARCHIVE_BELOW__\n"
    run_sh = tmp_path / f"{root}.run"
    run_sh.write_bytes(b"#!/bin/sh\n" + marker + embedded)
    commands = []
    monkeypatch.setattr(
        build_linux, "run", lambda cmd, log: commands.append(cmd) or "")

    checks = build_linux._validate_release_package(
        Path("vpy"), log_factory(), tarball, run_sh)

    assert [check["name"] for check in checks] == [
        "validate_package", "run-payload-roundtrip"]
    assert all(check["ok"] for check in checks)
    assert commands[0][:2] == [Path("vpy"), "scripts/validate_package.py"]
    assert commands[0][2].endswith(root)


def test_validate_release_package_refuses_missing_run_marker(
        tmp_path, monkeypatch, log_factory):
    root = "arktos-cryosphere-2.9.0-linux-x86_64"
    tarball = tmp_path / f"{root}.tar.gz"
    _write_validation_package(tarball, root)
    run_sh = tmp_path / "broken.run"
    run_sh.write_bytes(b"#!/bin/sh\nno marker\n")
    monkeypatch.setattr(build_linux, "run", lambda *_args: "")
    vpy = Path("vpy")
    log = log_factory()

    with pytest.raises(_common.BuildError, match="missing __TO_ARCHIVE_BELOW__"):
        build_linux._validate_release_package(vpy, log, tarball, run_sh)


def test_validate_release_package_refuses_mismatched_embedded_root(
        tmp_path, monkeypatch, log_factory):
    root = "arktos-cryosphere-2.9.0-linux-x86_64"
    tarball = tmp_path / f"{root}.tar.gz"
    _write_validation_package(tarball, root)
    embedded = _tar_bytes("different-root")
    run_sh = tmp_path / "broken.run"
    run_sh.write_bytes(b"x\n__TO_ARCHIVE_BELOW__\n" + embedded)
    monkeypatch.setattr(build_linux, "run", lambda *_args: "")
    vpy = Path("vpy")
    log = log_factory()

    with pytest.raises(_common.BuildError, match="payload root mismatch"):
        build_linux._validate_release_package(vpy, log, tarball, run_sh)


def _prepare_linux_main(monkeypatch, tmp_path, commit="abcdef123456"):
    repo = tmp_path / "repo"
    (repo / "dist").mkdir(parents=True, exist_ok=True)
    build_root = tmp_path / "build"
    monkeypatch.setattr(build_linux, "REPO", repo)
    monkeypatch.setattr(build_linux, "BUILD_ROOT", build_root)
    monkeypatch.setattr(build_linux, "Log", _FakeLog)
    monkeypatch.setattr(
        build_linux, "git_info",
        lambda: {"commit": commit, "short": commit[:12], "dirty": False,
                 "branch": "feature"})
    monkeypatch.setattr(build_linux, "release_version", lambda: "2.9.0")
    monkeypatch.setattr(build_linux, "clean_release_dir", lambda _platform: None)
    monkeypatch.setattr(
        build_linux, "venv_python", lambda *_args: Path("build-python"))
    monkeypatch.setattr(
        build_linux, "_validate_release_package",
        lambda *_args: [{"name": "package", "ok": True}])
    _FakeLog.reset()
    return repo, build_root


def test_build_linux_main_without_gpl_approval_builds_core_artifacts(
        tmp_path, monkeypatch):
    repo, _build_root = _prepare_linux_main(monkeypatch, tmp_path)
    monkeypatch.delenv("TO_BUILDBOT_GPL_APPROVED", raising=False)
    monkeypatch.delenv("TO_BUILDBOT_INTERNAL_BUILD", raising=False)
    tarball = repo / "dist" / "arktos-cryosphere-2.9.0-linux-x86_64.tar.gz"
    run_sh = repo / "dist" / "arktos-cryosphere-2.9.0-linux-x86_64.run"
    run_calls = []

    def fake_run(cmd, log):
        run_calls.append(cmd)
        if "scripts/build_bundle.py" in cmd:
            tarball.write_bytes(b"tar")
        if "scripts/build_linux_installer.py" in cmd:
            run_sh.write_bytes(b"run")

    monkeypatch.setattr(build_linux, "run", fake_run)
    finalised = []
    monkeypatch.setattr(
        build_linux, "finalise",
        lambda *args: finalised.append(args) or repo / "release")

    result = build_linux.main()

    assert result == 0
    assert len(run_calls) == 2
    args = finalised[0]
    assert [path.name for path in args[3]] == [tarball.name, run_sh.name]
    extra = args[4]
    worker = extra["buildbot_worker_assets"]
    assert worker["windows_installer_inside_package"] is None
    assert worker["gpl_approved"] is False
    assert worker["internal_test_build"] is False
    assert worker["corresponding_sources"] is None
    assert args[5] == [{"name": "package", "ok": True}]
    assert _FakeLog.latest().closed is True


def test_build_linux_main_gpl_path_includes_worker_and_corresponding_sources(
        tmp_path, monkeypatch):
    repo, build_root = _prepare_linux_main(monkeypatch, tmp_path)
    monkeypatch.setenv("TO_BUILDBOT_GPL_APPROVED", "1")
    monkeypatch.delenv("TO_BUILDBOT_INTERNAL_BUILD", raising=False)
    tarball = repo / "dist" / "arktos-cryosphere-2.9.0-linux-x86_64.tar.gz"
    run_sh = repo / "dist" / "arktos-cryosphere-2.9.0-linux-x86_64.run"

    def fake_run(cmd, log):
        if "scripts/build_bundle.py" in cmd:
            tarball.write_bytes(b"tar")
        if "scripts/build_linux_installer.py" in cmd:
            run_sh.write_bytes(b"run")

    worker = tmp_path / WORKER_SETUP_EXE
    sources = tmp_path / WORKER_SOURCES_TAR
    calls = []
    monkeypatch.setattr(build_linux, "run", fake_run)
    monkeypatch.setattr(
        build_linux, "build_buildbot_worker_installer",
        lambda path, log: calls.append(("installer", path)) or worker)
    monkeypatch.setattr(
        build_linux, "fetch_buildbot_linux_wheels",
        lambda path, log: calls.append(("wheels", path)) or Path("wheels"))
    monkeypatch.setattr(
        build_linux, "build_linux_worker_bundle",
        lambda path, log: calls.append(("linux-worker", path)) or Path("bundle"))
    monkeypatch.setattr(
        build_linux, "build_corresponding_sources",
        lambda path, log: calls.append(("sources", path)) or sources)
    finalised = []
    monkeypatch.setattr(
        build_linux, "finalise",
        lambda *args: finalised.append(args) or repo / "release")

    assert build_linux.main() == 0

    assert [name for name, _path in calls] == [
        "installer", "wheels", "linux-worker", "sources"]
    assert all(path == build_root / "linux" for _name, path in calls)
    args = finalised[0]
    assert [path.name for path in args[3]] == [
        tarball.name, run_sh.name, sources.name]
    worker_meta = args[4]["buildbot_worker_assets"]
    assert worker_meta["windows_installer_inside_package"] == \
        f"packaging/windows/{worker.name}"
    assert worker_meta["gpl_approved"] is True
    assert worker_meta["internal_test_build"] is False
    assert sources.name in worker_meta["corresponding_sources"]


def test_build_linux_main_returns_failure_codes_for_build_errors_and_interrupt(
        tmp_path, monkeypatch):
    _prepare_linux_main(monkeypatch, tmp_path, commit="unknown")
    assert build_linux.main() == 1
    assert "not a git checkout" in "\n".join(_FakeLog.latest().messages)

    _prepare_linux_main(monkeypatch, tmp_path)
    monkeypatch.setattr(
        build_linux, "venv_python",
        lambda *_args: (_ for _ in ()).throw(_common.BuildError("venv failed")))
    assert build_linux.main() == 1
    assert "venv failed" in "\n".join(_FakeLog.latest().messages)

    _prepare_linux_main(monkeypatch, tmp_path)
    monkeypatch.setattr(
        build_linux, "venv_python",
        lambda *_args: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert build_linux.main() == 130
    assert "interrupted" in "\n".join(_FakeLog.latest().messages)


def test_windows_embedded_python_staging_fetches_and_extracts_pinned_archive(
        tmp_path, monkeypatch, log_factory):
    archive = tmp_path / "python.zip"
    calls = []
    monkeypatch.setattr(
        build_windows, "fetch",
        lambda url, dest, sha, log: calls.append((url, dest, sha)) or archive)
    monkeypatch.setattr(
        build_windows, "unzip_safely",
        lambda source, dest: calls.append(("extract", source, dest)))

    build_windows._stage_embedded_python(
        tmp_path / "python", tmp_path / "downloads", log_factory())

    assert calls[0][1:] == (
        tmp_path / "downloads" / "python-embed.zip",
        build_windows.ASSETS["python_embed_windows"]["sha256"])
    assert calls[1] == ("extract", archive, tmp_path / "python")


def test_wheels_to_site_packages_downloads_extracts_and_cleans(
        tmp_path, monkeypatch, log_factory):
    work = tmp_path / "work"
    wheels = work / "wheels"
    extracted = []

    def fake_run(cmd, log):
        wheels.mkdir(parents=True, exist_ok=True)
        (wheels / "b.whl").write_bytes(b"b")
        (wheels / "a.whl").write_bytes(b"a")

    monkeypatch.setattr(build_windows, "run", fake_run)
    monkeypatch.setattr(
        build_windows, "unzip_safely",
        lambda wheel, dest: extracted.append((wheel.name, dest)))
    site_packages = tmp_path / "site-packages"

    build_windows._wheels_to_site_packages(
        Path("vpy"), ["-r", "requirements.txt"], site_packages, work,
        log_factory())

    assert extracted == [
        ("a.whl", site_packages), ("b.whl", site_packages)]
    assert not wheels.exists()


def test_copy_application_source_copies_policy_and_ignores_caches(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    payload = tmp_path / "payload"
    (repo / "appdir" / "__pycache__").mkdir(parents=True)
    (repo / "appdir" / "keep.py").write_text("keep", encoding=UTF8)
    (repo / "appdir" / "__pycache__" / "drop.pyc").write_text(
        "drop", encoding=UTF8)
    (repo / "file.txt").write_text("file", encoding=UTF8)
    payload.mkdir()
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(build_windows, "APP_COPY", ["appdir", "file.txt"])

    build_windows._copy_application_source()

    assert (payload / "appdir" / "keep.py").is_file()
    assert not (payload / "appdir" / "__pycache__").exists()
    assert (payload / "file.txt").read_text(encoding=UTF8) == "file"


def test_copy_application_source_refuses_missing_policy_item(
        tmp_path, monkeypatch):
    monkeypatch.setattr(build_windows, "REPO", tmp_path / "repo")
    monkeypatch.setattr(build_windows, "PAYLOAD", tmp_path / "payload")
    monkeypatch.setattr(build_windows, "APP_COPY", ["missing"])

    with pytest.raises(_common.BuildError, match="payload source missing"):
        build_windows._copy_application_source()


def test_copy_validation_test_evidence_copies_exact_release_evidence(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    payload = tmp_path / "payload"
    evidence = repo / "tests" / "test_tm_validation_support.py"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("# evidence\n", encoding=UTF8)
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(
        build_windows, "INSTALL_PAYLOAD",
        type("PayloadContract", (), {
            "GX_TEST_FILES": ("tests/test_tm_validation_support.py",)}))

    build_windows._copy_validation_test_evidence()

    assert (payload / "tests" / "test_tm_validation_support.py").read_text(
        encoding=UTF8) == "# evidence\n"


def test_copy_validation_test_evidence_refuses_missing_evidence(
        tmp_path, monkeypatch):
    monkeypatch.setattr(build_windows, "REPO", tmp_path / "repo")
    monkeypatch.setattr(build_windows, "PAYLOAD", tmp_path / "payload")
    monkeypatch.setattr(
        build_windows, "INSTALL_PAYLOAD",
        type("PayloadContract", (), {"GX_TEST_FILES": ("tests/missing.py",)}))

    with pytest.raises(_common.BuildError, match="validation evidence test missing"):
        build_windows._copy_validation_test_evidence()


def test_finalise_embedded_python_paths_appends_unique_entries_with_crlf(
        tmp_path):
    python_dir = tmp_path / "python"
    python_dir.mkdir()
    pth = python_dir / "python312._pth"
    pth.write_text("python312.zip\n.\n", encoding=UTF8)

    build_windows._finalise_embedded_python_paths(
        python_dir, ("..\\site-packages", ".", ".."))

    lines = pth.read_text(encoding=UTF8).splitlines()
    assert lines == ["python312.zip", ".", "..\\site-packages", ".."]
    assert b"\r\n" in pth.read_bytes()


def test_finalise_embedded_python_paths_requires_embedded_path_file(tmp_path):
    with pytest.raises(_common.BuildError, match="path file missing"):
        build_windows._finalise_embedded_python_paths(tmp_path, ("x",))


def test_write_installation_manifest_hashes_files_and_records_symlinks(
        tmp_path):
    payload = tmp_path / "payload"
    (payload / "release").mkdir(parents=True)
    (payload / "app").mkdir()
    (payload / "app" / "file.txt").write_bytes(b"payload")
    (payload / "release" / "installation-manifest.json").write_text(
        "stale", encoding=UTF8)
    (payload / "app" / "linked.txt").symlink_to("file.txt")

    count = build_windows.write_installation_manifest(
        payload, name="test-installer", version="2.9.0", build="abcdef")

    assert count == 2
    manifest = json.loads((payload / "release" / "installation-manifest.json").read_text(
        encoding=UTF8))
    assert manifest["kind"] == "arktos-cryosphere-installation-manifest"
    assert manifest["platform"] == "windows-amd64"
    assert manifest["name"] == "test-installer"
    entries = {entry["path"]: entry for entry in manifest["files"]}
    file_entry = entries["app/file.txt"]
    assert file_entry["sha256"] == _sha256_bytes(b"payload")
    assert file_entry["size"] == len(b"payload")
    assert file_entry["category"] == "app"
    assert file_entry["type"] == "file"
    link_entry = entries["app/linked.txt"]
    assert link_entry["type"] == "symlink"
    assert link_entry["link"] == "file.txt"
    assert "release/installation-manifest.json" not in entries


def test_stamp_payload_release_json_records_build_identity(
        tmp_path, monkeypatch, log_factory):
    payload = tmp_path / "payload"
    release = payload / "release"
    release.mkdir(parents=True)
    (release / "release.json").write_text(
        json.dumps({"version": "2.9.0", "build": "development"}),
        encoding=UTF8)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(
        build_windows, "git_info",
        lambda: {"commit": "abcdef1234567890", "short": "abcdef123456"})

    build_windows._stamp_payload_release_json(log_factory())

    metadata = json.loads((release / "release.json").read_text(encoding=UTF8))
    assert metadata["version"] == "2.9.0"
    assert metadata["build"] == "abcdef123456"
    assert metadata["source_rev"] == "abcdef123456"
    assert metadata["built_at"].endswith("+00:00")


def test_copy_vendored_reporting_assets_copies_source_licenses_and_notices(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    payload = tmp_path / "payload"
    reporting = repo / "3rdparty" / "reporting_labs"
    reporting.mkdir(parents=True)
    (reporting / "__init__.py").write_text("# vendored\n", encoding=UTF8)
    (reporting / "__pycache__").mkdir()
    (reporting / "__pycache__" / "drop.pyc").write_text("drop", encoding=UTF8)
    for relative, content in (
            ("3rdparty/licenses/demo.txt", "license"),
            ("3rdparty/corresponding-sources/demo.tar.gz", "source"),
            ("3rdparty/CORRESPONDING-SOURCES.txt", "sources")):
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding=UTF8)
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)

    build_windows._copy_vendored_reporting_assets()

    assert (payload / "3rdparty" / "reporting_labs" / "__init__.py").is_file()
    assert not (payload / "3rdparty" / "reporting_labs" / "__pycache__").exists()
    assert (payload / "3rdparty" / "licenses" / "demo.txt").is_file()
    assert (payload / "3rdparty" / "corresponding-sources" / "demo.tar.gz").is_file()
    assert (payload / "3rdparty" / "CORRESPONDING-SOURCES.txt").is_file()


def test_copy_vendored_reporting_assets_refuses_missing_required_tree(
        tmp_path, monkeypatch):
    monkeypatch.setattr(build_windows, "REPO", tmp_path / "repo")
    monkeypatch.setattr(build_windows, "PAYLOAD", tmp_path / "payload")

    with pytest.raises(_common.BuildError, match="payload source missing"):
        build_windows._copy_vendored_reporting_assets()


def test_copy_worker_download_assets_requires_exactly_one_of_each_asset(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    payload = tmp_path / "payload"
    source = repo / "packaging" / "windows"
    source.mkdir(parents=True)
    for name in (WORKER_SETUP_EXE, LINUX_WORKER_TAR, WORKER_SOURCES_TAR):
        (source / name).write_bytes(name.encode())
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)

    build_windows._copy_worker_download_assets()

    target = payload / "packaging" / "windows"
    for name in (WORKER_SETUP_EXE, LINUX_WORKER_TAR, WORKER_SOURCES_TAR):
        assert (target / name).read_bytes() == name.encode()


def test_copy_worker_download_assets_rejects_missing_or_duplicate_asset(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    payload = tmp_path / "payload"
    source = repo / "packaging" / "windows"
    source.mkdir(parents=True)
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)

    with pytest.raises(_common.BuildError, match="expected exactly one"):
        build_windows._copy_worker_download_assets()

    duplicate = source / (
        f"Arktos-Cryosphere-Buildbot-Worker-Setup-{WORKER_VERSION}-copy.exe")
    duplicate.write_bytes(b"duplicate")
    (source / WORKER_SETUP_EXE).write_bytes(b"first")
    with pytest.raises(_common.BuildError, match="found"):
        build_windows._copy_worker_download_assets()


def test_stage_buildbot_runtime_unpacks_python_wheels_and_pywin32_dlls(
        tmp_path, monkeypatch, log_factory):
    payload = tmp_path / "payload"
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    staged_python = []
    wheel_specs = []
    finalized = []

    def fake_stage_python(dest, dl, log):
        staged_python.append((dest, dl))
        dest.mkdir(parents=True, exist_ok=True)

    def fake_wheels(vpy, specs, sp_dir, work, log):
        wheel_specs.append((vpy, specs, sp_dir, work))
        dll_dir = sp_dir / "pywin32_system32"
        dll_dir.mkdir(parents=True, exist_ok=True)
        for name in ("pythoncom312.dll", "pywintypes312.dll"):
            (dll_dir / name).write_bytes(name.encode())

    monkeypatch.setattr(build_windows, "_stage_embedded_python", fake_stage_python)
    monkeypatch.setattr(build_windows, "_wheels_to_site_packages", fake_wheels)
    monkeypatch.setattr(
        build_windows, "_finalise_embedded_python_paths",
        lambda path, entries: finalized.append((path, entries)))
    downloads = tmp_path / "downloads"

    build_windows._stage_buildbot_runtime(
        Path("vpy"), downloads, log_factory())

    bb_python = payload / "buildbot-py" / "python"
    assert staged_python == [(bb_python, downloads)]
    specs = wheel_specs[0][1]
    assert f"buildbot[bundled]=={WORKER_VERSION}" in specs
    assert f"paramiko=={build_windows.PARAMIKO_VERSION}" in specs
    assert "pywin32" in specs
    assert (bb_python / "pythoncom312.dll").read_bytes() == b"pythoncom312.dll"
    assert (bb_python / "pywintypes312.dll").read_bytes() == b"pywintypes312.dll"
    assert finalized == [(bb_python, (
        "..\\site-packages", "..\\site-packages\\win32",
        "..\\site-packages\\win32\\lib"))]


def test_stage_buildbot_runtime_refuses_missing_pywin32_payload_dll(
        tmp_path, monkeypatch, log_factory):
    payload = tmp_path / "payload"
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(
        build_windows, "_stage_embedded_python",
        lambda dest, dl, log: dest.mkdir(parents=True, exist_ok=True))

    def incomplete_wheels(_vpy, _specs, sp_dir, _work, _log):
        (sp_dir / "pywin32_system32").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(build_windows, "_wheels_to_site_packages", incomplete_wheels)
    vpy = Path("vpy")
    log = log_factory()

    with pytest.raises(_common.BuildError, match="pywin32 payload DLL missing"):
        build_windows._stage_buildbot_runtime(vpy, tmp_path, log)


def test_stage_app_payload_replaces_tree_stages_components_and_writes_manifest(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "stale.marker").write_text("stale", encoding=UTF8)
    (repo / "packaging" / "windows").mkdir(parents=True)
    (repo / "packaging" / "windows" / "it.ico").write_bytes(b"icon")
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(build_windows, "release_version", lambda: "2.9.0")
    monkeypatch.setattr(
        build_windows, "git_info",
        lambda: {"commit": "abcdef123456", "short": "abcdef123456"})
    calls = []

    def record(name, result=None):
        return lambda *args: calls.append((name, args)) or result

    monkeypatch.setattr(build_windows, "_stage_embedded_python", record("python"))
    monkeypatch.setattr(
        build_windows, "_finalise_embedded_python_paths", record("paths"))
    monkeypatch.setattr(build_windows, "_copy_application_source", record("app"))
    monkeypatch.setattr(
        build_windows, "_copy_validation_test_evidence", record("evidence"))
    monkeypatch.setattr(
        build_windows, "_stamp_payload_release_json", record("stamp"))
    monkeypatch.setattr(
        build_windows, "_copy_vendored_reporting_assets", record("vendored"))
    monkeypatch.setattr(
        build_windows, "_copy_worker_download_assets", record("worker-assets"))
    monkeypatch.setattr(build_windows, "_wheels_to_site_packages", record("wheels"))
    monkeypatch.setattr(build_windows, "_stage_buildbot_runtime", record("runtime"))
    monkeypatch.setattr(
        build_windows, "write_installation_manifest",
        lambda root, name, version, build: calls.append((
            "manifest", (root, name, version, build))) or 17)
    downloads = tmp_path / "downloads"

    build_windows.stage_app_payload(Path("vpy"), downloads, log_factory())

    assert not (payload / "stale.marker").exists()
    assert (payload / "python").is_dir()
    assert (payload / "site-packages").is_dir()
    assert (payload / "buildbot-py").is_dir()
    assert (payload / "it.ico").read_bytes() == b"icon"
    names = [name for name, _args in calls]
    assert names == [
        "python", "paths", "app", "evidence", "stamp", "vendored",
        "worker-assets", "wheels", "runtime", "manifest"]
    manifest_call = calls[-1][1]
    assert manifest_call[0] == payload
    assert manifest_call[1] == "arktos-cryosphere-2.9.0-windows-amd64"
    assert manifest_call[2:] == ("2.9.0", "abcdef123456")
    wheel_call = next(args for name, args in calls if name == "wheels")
    assert wheel_call[1] == ["-r", str(repo / "requirements.txt")]
    assert wheel_call[2] == payload / "site-packages"


def test_requirement_names_ignores_comments_and_strips_install_selectors(
        tmp_path, monkeypatch):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "requirements.txt").write_text(
        "# comment\nflask==3.1.2\npsycopg[binary]==3.2.13\n"
        "typing_extensions>=4.15\n\n--index-url example\n",
        encoding=UTF8)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)

    assert build_windows._requirement_names() == [
        "flask", "psycopg", "typing_extensions"]


def test_windows_package_name_normalization_covers_distribution_shapes():
    assert build_windows._canonical_package_name("Flask-Cors.ext") == \
        "flask_cors_ext"
    assert build_windows._site_package_artifact_name(
        "jaraco.functools-4.6.0.dist-info") == "jaraco_functools"
    assert build_windows._site_package_artifact_name(
        "typing_extensions.py") == "typing_extensions"
    assert build_windows._site_package_artifact_name(
        "argon2-cffi-25.1.0.dist-info") == "argon2"


def test_site_package_names_include_top_level_and_namespace_children(tmp_path):
    site = tmp_path / "site"
    (site / "jaraco" / "functools").mkdir(parents=True)
    (site / "jaraco" / "data.bin").write_bytes(b"bin")
    (site / "argon2").mkdir()
    (site / "argon2_cffi-25.1.0.dist-info").mkdir()
    (site / "typing_extensions.py").write_text("# module\n", encoding=UTF8)
    (site / "ignored.data").mkdir()

    names = build_windows._site_package_names(site)

    assert "jaraco" in names
    assert "jaraco/functools" in names
    assert "jaraco/data.bin" not in names
    assert "argon2" in names
    assert "argon2_cffi-25.1.0.dist-info" in names
    assert "typing_extensions.py" in names
    assert build_windows._site_package_names(tmp_path / "missing") == set()


def test_missing_python_packages_matches_real_installed_shapes():
    site_names = {
        "jaraco", "jaraco/functools", "jaraco.functools-4.6.0.dist-info",
        "argon2", "argon2_cffi-25.1.0.dist-info", "typing_extensions.py"}
    requirements = ["jaraco.functools", "argon2-cffi", "typing_extensions"]

    assert build_windows._missing_python_packages(site_names, requirements) == []
    assert build_windows._missing_python_packages(
        site_names, requirements + ["missing-package"]) == ["missing-package"]
    assert build_windows._missing_python_packages(
        {"flask_cors-1.0.dist-info"}, ["Flask"], prefix="site-packages:") == [
            "site-packages:Flask"]


def _write_complete_gate_payload(payload):
    (payload / "python").mkdir(parents=True)
    (payload / "python" / "python.exe").write_bytes(b"python")
    (payload / "app").mkdir()
    (payload / "app" / "module.py").write_text("# app\n", encoding=UTF8)
    worker = payload / "packaging" / "windows"
    worker.mkdir(parents=True)
    (worker / "worker-1.exe").write_bytes(b"worker")
    (payload / "requirements.txt").write_text(
        "flask==3.1.2\npsycopg[binary]==3.2.13\n", encoding=UTF8)
    site = payload / "site-packages"
    (site / "flask").mkdir(parents=True)
    (site / "psycopg").mkdir()
    bb_site = payload / "buildbot-py" / "site-packages"
    for name in ("buildbot", "buildbot_worker", "buildbot_www", "paramiko"):
        (bb_site / name).mkdir(parents=True, exist_ok=True)


def test_check_payload_reports_complete_manifest_gate(
        tmp_path, monkeypatch, log_factory):
    payload = tmp_path / "payload"
    _write_complete_gate_payload(payload)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(
        build_windows, "REQUIRED_PAYLOAD_PATHS",
        ("python/python.exe", "app/module.py"))
    monkeypatch.setattr(
        build_windows, "REQUIRED_PAYLOAD_PATTERNS",
        ("packaging/windows/worker-*.exe",))

    result = build_windows.check_payload(log_factory())

    assert result["name"] == "payload-completeness"
    assert result["ok"] is True
    assert "2 requirement packages" in result["detail"]
    assert "buildbot runtime present" in result["detail"]


def test_check_payload_aggregates_missing_paths_patterns_packages_and_forbidden(
        tmp_path, monkeypatch, log_factory):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "requirements.txt").write_text(
        "flask==3.1.2\n", encoding=UTF8)
    (payload / "caddy-config").write_text("legacy", encoding=UTF8)
    monkeypatch.setattr(build_windows, "PAYLOAD", payload)
    monkeypatch.setattr(
        build_windows, "REQUIRED_PAYLOAD_PATHS", ("python/python.exe",))
    monkeypatch.setattr(
        build_windows, "REQUIRED_PAYLOAD_PATTERNS",
        ("packaging/windows/worker-*.exe",))
    log = log_factory()

    with pytest.raises(_common.BuildError, match="app payload incomplete") as excinfo:
        build_windows.check_payload(log)

    message = str(excinfo.value)
    assert "python/python.exe" in message
    assert "packaging/windows/worker-*.exe" in message
    assert "buildbot-py/site-packages:buildbot" in message
    assert "buildbot-py/site-packages:paramiko" in message
    assert "site-packages:flask" in message
    assert "caddy-config" in message


def _prepare_windows_main(monkeypatch, tmp_path, commit="abcdef123456"):
    repo = tmp_path / "repo"
    win = repo / "packaging" / "windows"
    win.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(build_windows, "REPO", repo)
    monkeypatch.setattr(build_windows, "BUILD_ROOT", tmp_path / "build")
    monkeypatch.setattr(build_windows, "Log", _FakeLog)
    monkeypatch.setattr(
        build_windows, "git_info",
        lambda: {"commit": commit, "short": commit[:12], "dirty": False,
                 "branch": "feature"})
    monkeypatch.setattr(build_windows, "release_version", lambda: "2.9.0")
    monkeypatch.setattr(build_windows, "clean_release_dir", lambda _platform: None)
    monkeypatch.setattr(
        build_windows, "venv_python", lambda *_args: Path("build-python"))
    monkeypatch.setattr(build_windows, "ensure_makensis", lambda _log: "makensis")
    monkeypatch.setattr(build_windows, "stage_app_payload", lambda *_args: None)
    monkeypatch.setattr(
        build_windows, "check_payload",
        lambda _log: {"name": "payload", "ok": True})
    _FakeLog.reset()
    return repo, win


def test_build_windows_main_refuses_unapproved_gpl_payload(
        tmp_path, monkeypatch):
    _prepare_windows_main(monkeypatch, tmp_path)
    monkeypatch.delenv("TO_BUILDBOT_GPL_APPROVED", raising=False)
    monkeypatch.delenv("TO_BUILDBOT_INTERNAL_BUILD", raising=False)

    assert build_windows.main() == 1
    assert "TO_BUILDBOT_GPL_APPROVED" in "\n".join(_FakeLog.latest().messages)


def test_build_windows_main_packages_payload_and_publishes_unsigned_installer(
        tmp_path, monkeypatch):
    repo, win = _prepare_windows_main(monkeypatch, tmp_path)
    monkeypatch.setenv("TO_BUILDBOT_GPL_APPROVED", "1")
    monkeypatch.delenv("TO_BUILDBOT_INTERNAL_BUILD", raising=False)
    worker_exe = win / WORKER_SETUP_EXE
    worker_exe.write_bytes(b"worker")
    sources_tar = tmp_path / WORKER_SOURCES_TAR
    calls = []
    monkeypatch.setattr(
        build_windows, "build_buildbot_worker_installer",
        lambda path, log: calls.append("worker") or worker_exe)
    monkeypatch.setattr(
        build_windows, "build_corresponding_sources",
        lambda path, log: calls.append("sources") or sources_tar)
    monkeypatch.setattr(
        build_windows, "build_linux_worker_bundle",
        lambda path, log: calls.append("linux-worker") or Path("bundle"))
    version = "2.9.0"
    stale = win / f"arktos-cryosphere-{version}-windows-amd64-old.exe"
    stale.write_bytes(b"stale")
    older = win / "arktos-cryosphere-2.8.0-windows-amd64-setup-UNSIGNED.exe"
    older.write_bytes(b"older")
    makensis_calls = []

    def fake_makensis(cmd, log, cwd=None):
        makensis_calls.append((cmd, cwd))
        (cwd / f"arktos-cryosphere-{version}-windows-amd64-setup-UNSIGNED.exe").write_bytes(
            b"app installer")

    monkeypatch.setattr(build_windows, "run", fake_makensis)
    finalised = []
    monkeypatch.setattr(
        build_windows, "finalise",
        lambda *args: finalised.append(args) or repo / "release")

    result = build_windows.main()

    assert result == 0
    assert calls == ["worker", "sources", "linux-worker"]
    assert not stale.exists()
    assert older.is_file()
    assert makensis_calls[0][0] == [
        "makensis", "-V2", f"-DVERSION={version}", "app-installer.nsi"]
    args = finalised[0]
    artifacts = args[3]
    assert artifacts[0].name == \
        f"arktos-cryosphere-{version}-windows-amd64-setup-UNSIGNED.exe"
    assert artifacts[1] == sources_tar
    metadata = args[4]
    assert metadata["gpl_redistribution"] == "approved"
    assert metadata["worker_assets"]["bundled_worker_installer"] == worker_exe.name
    assert [check["name"] for check in args[5]] == [
        "payload", "worker-version-alignment", "no-legacy-components"]


def test_build_windows_main_fails_when_worker_version_is_misaligned(
        tmp_path, monkeypatch):
    _repo, win = _prepare_windows_main(monkeypatch, tmp_path)
    monkeypatch.setenv("TO_BUILDBOT_GPL_APPROVED", "1")
    bad_worker = win / "Arktos-Cryosphere-Buildbot-Worker-Setup-0.0.1-UNSIGNED.exe"
    monkeypatch.setattr(
        build_windows, "build_buildbot_worker_installer",
        lambda *_args: bad_worker)
    monkeypatch.setattr(
        build_windows, "build_corresponding_sources", lambda *_args: Path("sources"))
    monkeypatch.setattr(
        build_windows, "build_linux_worker_bundle", lambda *_args: Path("bundle"))

    def fake_makensis(cmd, log, cwd=None):
        (cwd / "arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe").write_bytes(b"app")

    monkeypatch.setattr(build_windows, "run", fake_makensis)

    assert build_windows.main() == 1
    assert "not aligned" in "\n".join(_FakeLog.latest().messages)


def test_build_windows_main_returns_interrupt_and_unknown_checkout_codes(
        tmp_path, monkeypatch):
    _prepare_windows_main(monkeypatch, tmp_path, commit="unknown")
    assert build_windows.main() == 1
    assert "not a git checkout" in "\n".join(_FakeLog.latest().messages)

    _prepare_windows_main(monkeypatch, tmp_path)
    monkeypatch.setattr(
        build_windows, "venv_python",
        lambda *_args: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert build_windows.main() == 130
    assert "interrupted" in "\n".join(_FakeLog.latest().messages)


@pytest.mark.parametrize(("relative", "expected"), [
    ("src/__pycache__/module.pyc", True),
    ("src/.pytest_cache/v/cache", True),
    ("src/instance/config.db", True),
    ("dist/output.tar.gz", True),
    ("nested/dist/module.py", False),
    ("src/module.pyc", True),
    ("src/pkg.egg-info/PKG-INFO", True),
    ("packaging/windows/arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe", True),
    ("packaging/windows/Arktos-Cryosphere-Buildbot-Worker-Setup-4.3.0-UNSIGNED.exe", False),
    ("packaging/windows/other.tar.gz", True),
    ("packaging/windows/Arktos-Cryosphere-Buildbot-Sources-4.3.0.tar.gz", False),
    ("packaging/windows/Arktos-Cryosphere-Buildbot-Worker-4.3.0-linux-x86_64.tar.gz", False),
    ("3rdparty/python/runtime.tar.gz", False),
    ("docs/User-Manual.md", False),
])
def test_bundle_exclusion_policy_preserves_required_payload_archives(
        relative, expected):
    assert build_bundle._excluded(Path(relative)) is expected


def test_candidate_includes_frozen_swaps_runtime_for_onedir_and_examples_ship():
    standard = dict(build_bundle.candidate_includes(frozen=False))
    frozen = dict(build_bundle.candidate_includes(frozen=True))

    assert standard["3rdparty/python-runtime"] == "python-runtime"
    assert standard["examples"] == "docs"
    assert frozen["dist/testorchestrator"] == "frozen-app"
    assert "3rdparty/python-runtime" not in frozen
    assert "3rdparty/python-wheels" not in frozen
    assert frozen["examples"] == "docs"


def test_required_list_frozen_replaces_python_runtime_with_toctl():
    standard = build_bundle.required_list(frozen=False)
    frozen = build_bundle.required_list(frozen=True)

    assert "3rdparty/python-runtime/python/bin/python3" in standard
    assert "3rdparty/python-runtime/python/bin/python3" not in frozen
    assert "dist/testorchestrator/toctl" in frozen


def _write_frozen_repo(root, embedded_build, repo_build):
    (root / "release").mkdir(parents=True)
    (root / "release" / "release.json").write_text(
        json.dumps({"version": "2.9.0", "build": repo_build}), encoding=UTF8)
    embedded = root / "dist" / "testorchestrator" / "_internal" / "release"
    embedded.mkdir(parents=True)
    (embedded / "release.json").write_text(
        json.dumps({"version": "2.9.0", "build": embedded_build}),
        encoding=UTF8)


def test_check_frozen_fresh_accepts_matching_embedded_build(
        tmp_path, monkeypatch):
    _write_frozen_repo(tmp_path, "abc123", "abc123")
    monkeypatch.setattr(build_bundle, "REPO", tmp_path)

    assert build_bundle.check_frozen_fresh() is None


@pytest.mark.parametrize(("embedded", "repo", "match"), [
    ("old-build", "new-build", "stale frozen build"),
    ("{not json", "new-build", "cannot read embedded/repo"),
])
def test_check_frozen_fresh_rejects_stale_or_unreadable_metadata(
        tmp_path, monkeypatch, embedded, repo, match):
    if embedded == "{not json":
        _write_frozen_repo(tmp_path, "same", repo)
        target = (tmp_path / "dist" / "testorchestrator" / "_internal" /
                  "release" / "release.json")
        target.write_text(embedded, encoding=UTF8)
    else:
        _write_frozen_repo(tmp_path, embedded, repo)
    monkeypatch.setattr(build_bundle, "REPO", tmp_path)

    result = build_bundle.check_frozen_fresh()

    assert result is not None
    assert match in result


def test_collect_tree_maps_frozen_app_and_applies_exclusion_policy(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    source = repo / "dist" / "testorchestrator"
    (source / "_internal").mkdir(parents=True)
    (source / "toctl").write_text("binary", encoding=UTF8)
    (source / "_internal" / "lib.py").write_text("# lib\n", encoding=UTF8)
    (source / "_internal" / "drop.pyc").write_text("drop", encoding=UTF8)
    monkeypatch.setattr(build_bundle, "REPO", repo)

    frozen_files = build_bundle._collect_tree(source, "frozen-app")
    standard_files = build_bundle._collect_tree(source, "app")

    frozen_rels = {rel for _src, rel, _cat in frozen_files}
    assert "app/toctl" in frozen_rels
    assert "app/_internal/lib.py" in frozen_rels
    assert all(category == "frozen-app" for _src, _rel, category in frozen_files)
    assert standard_files == []


def test_collect_reports_missing_required_items_and_collects_files(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "input").mkdir(parents=True)
    (repo / "input" / "keep.txt").write_text("keep", encoding=UTF8)
    (repo / "input" / "__pycache__").mkdir()
    (repo / "input" / "__pycache__" / "drop.pyc").write_text(
        "drop", encoding=UTF8)
    (repo / "file.txt").write_text("file", encoding=UTF8)
    monkeypatch.setattr(build_bundle, "REPO", repo)
    monkeypatch.setattr(
        build_bundle, "INCLUDE",
        [("input", "app"), ("file.txt", "app"), ("absent.txt", "app")])
    monkeypatch.setattr(
        build_bundle, "REQUIRED",
        ["input/keep.txt", "file.txt", "absent.txt", "missing-required"])

    files, missing = build_bundle.collect(frozen=False)

    rels = {rel for _src, rel, _cat in files}
    assert rels == {"input/keep.txt", "file.txt"}
    assert "absent.txt" in missing
    assert "missing-required" in missing


def test_missing_payload_roots_and_uncopied_manifest_paths_are_explicit(monkeypatch):
    contract = ("testorchestrator", "requirements.txt", "examples")
    files = [
        (Path("x"), "testorchestrator/__init__.py", "app"),
        (Path("x"), "requirements.txt", "app"),
        (Path("x"), "examples/extension/README.md", "docs"),
        (Path("x"), "app/toctl", "frozen-app"),
    ]
    monkeypatch.setattr(build_bundle, "INSTALL_PAYLOAD_ITEMS", contract)

    assert build_bundle.missing_payload_roots(files) == []
    assert build_bundle.uncopied_manifest_paths(files) == []
    assert build_bundle.uncopied_manifest_paths(
        files + [(Path("x"), "outside/file.txt", "docs")]) == [
            "outside/file.txt"]
    assert build_bundle.missing_payload_roots(files[1:]) == [
        "testorchestrator"]


def _prepare_minimal_bundle_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    out = tmp_path / "out"
    (repo / "testorchestrator").mkdir(parents=True)
    (repo / "testorchestrator" / "__init__.py").write_text(
        "# app\n", encoding=UTF8)
    (repo / "testorchestrator" / "linked.py").symlink_to("__init__.py")
    (repo / "release").mkdir()
    (repo / "release" / "release.json").write_text(
        json.dumps({"version": "2.9.0", "build": "development"}),
        encoding=UTF8)
    (repo / "requirements.txt").write_text("flask==3.1.2\n", encoding=UTF8)
    (repo / "examples" / "extension").mkdir(parents=True)
    (repo / "examples" / "extension" / "README.md").write_text(
        "# example\n", encoding=UTF8)
    monkeypatch.setattr(build_bundle, "REPO", repo)
    monkeypatch.setattr(build_bundle, "OUT", out)
    monkeypatch.setattr(
        build_bundle, "INCLUDE",
        [("testorchestrator", "app"), ("release", "app"),
         ("requirements.txt", "app"), ("examples", "docs")])
    monkeypatch.setattr(
        build_bundle, "REQUIRED",
        ["testorchestrator/__init__.py", "release/release.json",
         "requirements.txt"])
    monkeypatch.setattr(
        build_bundle, "INSTALL_PAYLOAD_ITEMS",
        ("testorchestrator", "release", "requirements.txt", "examples"))
    monkeypatch.setattr(build_bundle.platform, "system", lambda: "Linux")
    monkeypatch.setattr(build_bundle.platform, "machine", lambda: "x86_64")
    def fake_git(cmd, *_args, **_kwargs):
        stdout = "abcdef1\n" if "--short=8" in cmd else "abcdef1234567890\n"
        return _completed(stdout=stdout)

    monkeypatch.setattr(build_bundle.subprocess, "run", fake_git)
    return repo, out


def test_build_bundle_main_writes_consistent_archive_manifests_and_inventory(
        tmp_path, monkeypatch, capsys):
    repo, out = _prepare_minimal_bundle_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["build_bundle.py"])

    build_bundle.main()

    name = "arktos-cryosphere-2.9.0-linux-x86_64"
    bundle = out / f"{name}.tar.gz"
    assert bundle.is_file()
    with tarfile.open(bundle, "r:gz") as archive:
        names = set(archive.getnames())
        assert f"{name}/testorchestrator/__init__.py" in names
        assert f"{name}/examples/extension/README.md" in names
        assert f"{name}/release/installation-manifest.json" in names
        release_member = archive.extractfile(f"{name}/release/release.json")
        stamped = json.loads(release_member.read().decode(UTF8))
        manifest_member = archive.extractfile(
            f"{name}/release/installation-manifest.json")
        installation_manifest = json.loads(manifest_member.read().decode(UTF8))
    assert stamped["build"] == "abcdef1"
    assert stamped["source_rev"] == "abcdef1"
    assert stamped["built_at"]
    files = {entry["path"]: entry for entry in installation_manifest["files"]}
    release_entry = files["release/release.json"]
    assert release_entry["size"] > 0
    assert len(release_entry["sha256"]) == 64
    assert files["testorchestrator/linked.py"]["type"] == "symlink"
    assert files["testorchestrator/linked.py"]["link"] == "__init__.py"
    assert files["examples/extension/README.md"]["category"] == "docs"
    inventory = json.loads((out / f"{name}.inventory.json").read_text(encoding=UTF8))
    inventory_paths = {row["path"] for row in inventory["files"]}
    assert "examples/extension/README.md" in inventory_paths
    assert "release/installation-manifest.json" in inventory_paths
    outer = json.loads((out / f"{name}.manifest.json").read_text(encoding=UTF8))
    assert outer["source_commit"] == "abcdef1234567890"
    assert outer["categories"]["docs"]["files"] == 1
    assert outer["dependencies"]["kre"]["requirement"].startswith(
        "operator-installed")
    assert "examples" in outer["includes"]
    assert outer["bundled"]["python-runtime"].startswith("python-build-standalone")
    assert not (repo / "dist").exists()
    assert "extracted" in capsys.readouterr().out


def _prepare_bundle_failure(monkeypatch, tmp_path, argv):
    repo, _out = _prepare_minimal_bundle_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", argv)
    return repo


def test_build_bundle_main_refuses_stale_frozen_build_before_archiving(
        tmp_path, monkeypatch):
    _prepare_bundle_failure(monkeypatch, tmp_path, ["build_bundle.py", "--frozen"])
    monkeypatch.setattr(
        build_bundle, "check_frozen_fresh", lambda: "stale frozen build")

    with pytest.raises(SystemExit, match="stale frozen build"):
        build_bundle.main()


def test_build_bundle_main_refuses_missing_required_payload(
        tmp_path, monkeypatch):
    _prepare_bundle_failure(monkeypatch, tmp_path, ["build_bundle.py"])
    monkeypatch.setattr(build_bundle, "collect", lambda frozen: ([], ["missing"]))

    with pytest.raises(SystemExit, match="required files missing"):
        build_bundle.main()


def test_build_bundle_main_refuses_archive_without_installer_payload_root(
        tmp_path, monkeypatch):
    _prepare_bundle_failure(monkeypatch, tmp_path, ["build_bundle.py"])
    monkeypatch.setattr(
        build_bundle, "collect",
        lambda frozen: ([(Path("x"), "outside/file.txt", "docs")], []))
    monkeypatch.setattr(
        build_bundle, "missing_payload_roots", lambda _files: ["testorchestrator"])

    with pytest.raises(SystemExit, match="payload roots absent"):
        build_bundle.main()


def test_build_bundle_main_refuses_files_installer_cannot_copy(
        tmp_path, monkeypatch):
    _prepare_bundle_failure(monkeypatch, tmp_path, ["build_bundle.py"])
    monkeypatch.setattr(
        build_bundle, "collect",
        lambda frozen: ([(Path("x"), "outside/file.txt", "docs")], []))
    monkeypatch.setattr(build_bundle, "missing_payload_roots", lambda _files: [])
    monkeypatch.setattr(
        build_bundle, "uncopied_manifest_paths",
        lambda _files: [f"outside/{number}.txt" for number in range(25)])

    with pytest.raises(SystemExit, match="outside the installed-payload"):
        build_bundle.main()


def test_linux_installer_wrapper_embeds_payload_and_marks_result_executable(
        tmp_path):
    root = "arktos-cryosphere-2.9.0-linux-x86_64"
    tarball = tmp_path / f"{root}.tar.gz"
    tarball.write_bytes(_tar_bytes(root))
    out = tmp_path / f"{root}.run"

    result = build_linux_installer.build(tarball, out)

    assert result == out
    data = out.read_bytes()
    marker = b"__TO_ARCHIVE_BELOW__\n"
    assert data.startswith(b"#!/bin/sh")
    assert marker in data
    embedded = data[data.index(marker) + len(marker):]
    with tarfile.open(fileobj=io.BytesIO(embedded), mode="r:gz") as archive:
        assert f"{root}/install.sh" in archive.getnames()
    assert out.stat().st_mode & 0o100
    assert out.stat().st_mode & 0o010


def test_linux_installer_wrapper_refuses_missing_payload(tmp_path):
    with pytest.raises(SystemExit, match="missing payload"):
        build_linux_installer.build(
            tmp_path / "missing.tar.gz", tmp_path / "out.run")


def _tar_file_with_names(path, names):
    with tarfile.open(path, "w:gz") as archive:
        for name in names:
            data = f"{name}\n".encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def _write_valid_worker_package(pkg):
    windows = pkg / "packaging" / "windows"
    windows.mkdir(parents=True)
    (windows / WORKER_SETUP_EXE).write_bytes(b"worker installer")
    wheels = pkg / "3rdparty" / "buildbot-wheels"
    wheels.mkdir(parents=True)
    for name in (
            f"buildbot-{WORKER_VERSION}-py3-none-any.whl",
            f"buildbot_worker-{WORKER_VERSION}-py3-none-any.whl",
            f"buildbot_www-{WORKER_VERSION}-py3-none-any.whl",
            "paramiko-3.5.1-py3-none-any.whl"):
        (wheels / name).write_bytes(b"wheel")
    _tar_file_with_names(windows / WORKER_SOURCES_TAR, ["sdists/buildbot.tar.gz"])
    _tar_file_with_names(windows / LINUX_WORKER_TAR, [
        "install_linux_worker.sh",
        "bb-wheels/buildbot_worker-4.3.0-py3-none-any.whl",
        "bb-wheels/twisted-24.11.0-py3-none-any.whl"])
    licenses = pkg / "3rdparty" / "licenses"
    licenses.mkdir(parents=True)
    (licenses / "buildbot-LICENSE").write_text("GPL\n", encoding=UTF8)
    (licenses / "paramiko-LICENSE").write_text("LGPL\n", encoding=UTF8)


def test_worker_asset_gate_accepts_complete_version_aligned_assets(tmp_path):
    pkg = tmp_path / "pkg"
    _write_valid_worker_package(pkg)

    validate_package._worker_assets(pkg)


def _mutate_worker_package(pkg, case):
    windows = pkg / "packaging" / "windows"
    wheels = pkg / "3rdparty" / "buildbot-wheels"
    licenses = pkg / "3rdparty" / "licenses"
    if case == "missing-installer":
        (windows / WORKER_SETUP_EXE).unlink()
    elif case == "duplicate-installer":
        (windows / WORKER_SETUP_EXE.replace("UNSIGNED", "copy")).write_bytes(b"copy")
    elif case == "unrecognised-installer":
        (windows / WORKER_SETUP_EXE).rename(
            windows / "Arktos-Cryosphere-Buildbot-Worker-Setup-custom.exe")
    elif case == "missing-wheels-dir":
        shutil.rmtree(wheels)
    elif case == "missing-versioned-buildbot":
        (wheels / f"buildbot-{WORKER_VERSION}-py3-none-any.whl").rename(
            wheels / "buildbot-0.0.1-py3-none-any.whl")
    elif case == "missing-worker-wheel":
        (wheels / f"buildbot_worker-{WORKER_VERSION}-py3-none-any.whl").unlink()
    elif case == "missing-www-wheel":
        (wheels / f"buildbot_www-{WORKER_VERSION}-py3-none-any.whl").unlink()
    elif case == "missing-paramiko-wheel":
        (wheels / "paramiko-3.5.1-py3-none-any.whl").unlink()
    elif case == "duplicate-sources":
        (windows / WORKER_SOURCES_TAR.replace("4.3.0", "copy")).write_bytes(b"copy")
    elif case == "missing-linux-bundle":
        (windows / LINUX_WORKER_TAR).unlink()
    elif case in {"linux-no-script", "linux-no-worker", "linux-no-twisted"}:
        names = [
            "install_linux_worker.sh",
            "bb-wheels/buildbot_worker-4.3.0-py3-none-any.whl",
            "bb-wheels/twisted-24.11.0-py3-none-any.whl"]
        remove = {
            "linux-no-script": "install_linux_worker.sh",
            "linux-no-worker": "bb-wheels/buildbot_worker-4.3.0-py3-none-any.whl",
            "linux-no-twisted": "bb-wheels/twisted-24.11.0-py3-none-any.whl",
        }[case]
        (windows / LINUX_WORKER_TAR).unlink()
        _tar_file_with_names(
            windows / LINUX_WORKER_TAR, [name for name in names if name != remove])
    elif case == "missing-license":
        (licenses / "buildbot-LICENSE").unlink()
    else:
        raise AssertionError(f"unknown mutation case {case}")


@pytest.mark.parametrize(("case", "match"), [
    ("missing-installer", "installer missing"),
    ("duplicate-installer", "multiple worker installers"),
    ("unrecognised-installer", "unrecognised installer"),
    ("missing-wheels-dir", "controller wheels missing"),
    ("missing-versioned-buildbot", "no buildbot=="),
    ("missing-worker-wheel", "buildbot-worker wheel missing"),
    ("missing-www-wheel", "buildbot-www wheel missing"),
    ("missing-paramiko-wheel", "paramiko wheel missing"),
    ("duplicate-sources", "corresponding-source archive missing/dup"),
    ("missing-linux-bundle", "linux worker bundle missing/dup"),
    ("linux-no-script", "lacks the install script"),
    ("linux-no-worker", "lacks the buildbot-worker wheel"),
    ("linux-no-twisted", "lacks twisted"),
    ("missing-license", "no license text bundled"),
])
def test_worker_asset_gate_rejects_incomplete_or_ambiguous_assets(
        tmp_path, case, match):
    pkg = tmp_path / "pkg"
    _write_valid_worker_package(pkg)
    _mutate_worker_package(pkg, case)

    with pytest.raises(AssertionError, match=match):
        validate_package._worker_assets(pkg)


def test_validate_package_main_runs_offline_install_dependency_and_asset_gates(
        tmp_path, monkeypatch, capsys):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    monkeypatch.setattr(sys, "argv", ["validate_package.py", str(pkg)])
    calls = []
    worker_checks = []

    def fake_run(cmd, check=False, capture_output=False, text=False, cwd=None):
        calls.append({
            "cmd": cmd, "check": check, "capture_output": capture_output,
            "text": text, "cwd": cwd})
        if "-c" in cmd:
            return _completed(stdout="0.1.17\n")
        return _completed()

    monkeypatch.setattr(validate_package.subprocess, "run", fake_run)
    monkeypatch.setattr(
        validate_package, "_worker_assets",
        lambda path: worker_checks.append(path))

    validate_package.main()

    embedded_python = pkg / "3rdparty" / "python-runtime" / "python" / "bin" / "python3"
    assert calls[0]["cmd"][:3] == [str(embedded_python), "-m", "venv"]
    install = calls[1]["cmd"]
    assert "--no-index" in install
    assert "--no-cache-dir" in install
    assert str(pkg / "3rdparty" / "python-wheels") in install
    assert str(pkg / "requirements.txt") in install
    assert calls[2]["cmd"][-1] == "check"
    probe = calls[3]
    assert probe["capture_output"] is True
    assert probe["text"] is True
    assert probe["cwd"] == pkg
    assert "reporting_labs" in probe["cmd"][-1]
    assert worker_checks == [pkg]
    assert "GATE OK" in capsys.readouterr().out


def test_validate_package_main_rejects_failed_reporting_labs_probe(
        tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    monkeypatch.setattr(sys, "argv", ["validate_package.py", str(pkg)])

    def fake_run(cmd, **_kwargs):
        if "-c" in cmd:
            return _completed(returncode=1, stderr="import error")
        return _completed()

    monkeypatch.setattr(validate_package.subprocess, "run", fake_run)
    monkeypatch.setattr(validate_package, "_worker_assets", lambda _path: None)

    with pytest.raises(AssertionError, match="reporting_labs import failed"):
        validate_package.main()


def test_validate_package_main_rejects_wrong_reporting_labs_version(
        tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    monkeypatch.setattr(sys, "argv", ["validate_package.py", str(pkg)])

    def fake_run(cmd, **_kwargs):
        if "-c" in cmd:
            return _completed(stdout="0.1.16\n")
        return _completed()

    monkeypatch.setattr(validate_package.subprocess, "run", fake_run)
    monkeypatch.setattr(validate_package, "_worker_assets", lambda _path: None)

    with pytest.raises(AssertionError, match="0\\.1\\.16"):
        validate_package.main()


def test_ensure_makensis_existing_user_space_copy_sets_nsisdir(
        tmp_path, monkeypatch, log_factory):
    local = tmp_path / "nsis"
    extracted = local / "usr" / "bin" / "makensis"
    extracted.parent.mkdir(parents=True)
    extracted.write_text("#!/bin/sh\n", encoding=UTF8)
    monkeypatch.setattr(_common, "_LOCAL_NSIS", local)
    monkeypatch.setattr(
        _common.shutil, "which",
        lambda name: str(extracted) if name == "makensis" else None)
    monkeypatch.delenv("NSISDIR", raising=False)

    assert _common.ensure_makensis(log_factory()) == str(extracted)
    assert os.environ["NSISDIR"] == str(local / "usr" / "share" / "nsis")


def test_ensure_makensis_windows_choco_install_then_discovers_local_copy(
        monkeypatch, log_factory):
    monkeypatch.setattr(_common.sys, "platform", "win32")
    monkeypatch.setattr(
        _common.shutil, "which",
        lambda name: {"choco": "choco"}.get(name))
    local_states = [None, "C:/NSIS/makensis.exe"]
    monkeypatch.setattr(
        _common, "_local_makensis", lambda: local_states.pop(0))
    commands = []
    monkeypatch.setattr(
        _common, "run", lambda cmd, log: commands.append(cmd) or "")

    result = _common.ensure_makensis(log_factory())

    assert result == "C:/NSIS/makensis.exe"
    assert commands == [["choco", "install", "nsis", "-y", "--no-progress"]]


def test_fetch_buildbot_linux_wheels_replaces_stale_output_tree(
        tmp_path, monkeypatch, log_factory):
    repo = tmp_path / "repo"
    out = repo / "3rdparty" / "buildbot-wheels"
    out.mkdir(parents=True)
    (out / "stale.whl").write_bytes(b"stale")
    monkeypatch.setattr(_common, "REPO", repo)
    monkeypatch.setattr(_common, "ASSETS", _common_assets(repo))
    monkeypatch.setattr(_common, "venv_python", lambda *_args: Path("vpy"))
    monkeypatch.setattr(_common, "ensure_pip", lambda *_args: None)
    monkeypatch.setattr(_common, "run", lambda *_args: "")

    result = _common.fetch_buildbot_linux_wheels(tmp_path / "build", log_factory())

    assert result == out
    assert not (out / "stale.whl").exists()


def test_clean_release_dir_creates_missing_platform_directory(
        tmp_path, monkeypatch):
    monkeypatch.setattr(_common, "RELEASE_DIR", tmp_path)

    _common.clean_release_dir("windows")

    assert (tmp_path / "windows").is_dir()


def test_tool_versions_reports_unavailable_when_version_probe_fails(monkeypatch):
    monkeypatch.setattr(_common.shutil, "which", lambda _name: "/usr/bin/makensis")

    def failing_run(*_args, **_kwargs):
        raise OSError("makensis probe failed")

    monkeypatch.setattr(_common.subprocess, "run", failing_run)

    assert _common.tool_versions()["makensis"] == "unavailable"
