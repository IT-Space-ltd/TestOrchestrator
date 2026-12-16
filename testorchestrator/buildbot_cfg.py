"""Portal-side Buildbot configuration (docs/orchestration-replacement.md).

The portal owns the buildmaster's dynamic surface: every Admin-UI target
change rewrites ``targets.json`` (routing/builders, no secrets) and
``secrets.json`` (0600, API + worker passwords) under the master dir,
then signals ``buildbot reconfig`` via the recorded pidfile. Saved
settings take effect with no manual controller configuration and no
restart — master.cfg re-reads both files on SIGHUP.

Secrets discipline: secrets.json is the only file carrying resolved
credential values; it is written 0600 inside the protected master dir.
SSH key material stays in the secrets store — run specs reference the
0600 key FILE the portal materializes, never key bytes.
"""

import json
import os
import tarfile
from pathlib import Path

from flask import current_app

from . import settings as settings_mod
from .execution import Runner
from .install_identity import (
    LINUX_BUILDBOT_MASTER_SERVICE, WINDOWS_TASK_BUILDBOT_MASTER)
from .secrets_store import read_secret

LOCAL_WORKER = "to-local"
SSH_DISPATCHER = "to-ssh-dispatcher"


# ---------- paths ----------

def home() -> Path:
    h = settings_mod.get("buildbot_home") or ""
    if h:
        return Path(h)
    return Path(current_app.instance_path) / "buildbot"


def staging_dir() -> Path:
    return home() / "staging"


def artifacts_dir() -> Path:
    return home() / "artifacts"


def artifact_dir(execution_id: str) -> Path:
    """Artifact root for one execution. Builds upload under
    attempt-<buildnumber>/ so a buildrequest retried after worker
    loss preserves each attempt separately — resolve the newest
    attempt dir, falling back to the legacy flat layout for
    executions uploaded before attempt stamping."""
    base = artifacts_dir() / execution_id
    try:
        attempts = [d for d in base.iterdir()
                    if d.is_dir() and d.name.startswith("attempt-")]
    except OSError:
        attempts = []
    if attempts:
        def _n(p):
            try:
                return int(p.name.split("-", 1)[1])
            except (ValueError, IndexError):
                return -1
        return max(attempts, key=_n)
    return base


def run_specs_dir() -> Path:
    return home() / "run-specs"


def _write_json(path: Path, data: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.chmod(tmp, mode)
    tmp.replace(path)


# ---------- naming ----------

# A (builder, worker) pair runs ONE build at a time — WorkerForBuilder
# reports busy until the build finishes and the builddir is shared. To
# run a runner's admitted slots truly concurrently we emit one builder
# per slot, all bound to the same worker; each gets its own builddir.
MAX_SLOT_BUILDERS = 8


def slot_count(runner: Runner) -> int:
    """Number of slot-builders emitted for this runner (>=1) — mirrors
    dispatch.capacity_limit (min of hardware slots and licence seats),
    bounded to keep targets.json small."""
    try:
        slots = int(runner.max_slots or 1)
    except (TypeError, ValueError):
        slots = 1
    if runner.license_slots:
        try:
            slots = min(slots, int(runner.license_slots))
        except (TypeError, ValueError):
            pass
    return max(1, min(slots, MAX_SLOT_BUILDERS))


def builder_for(runner: Runner, slot: int = 0) -> str:
    base = (f"to-ssh-{runner.id}" if runner.target_type == "ssh"
            else f"to-target-{runner.id}")
    return base if slot <= 0 else f"{base}-s{slot + 1}"


def worker_for(runner: Runner) -> str:
    if runner.target_type == "ssh":
        return SSH_DISPATCHER
    if runner.target_type == "buildbot-worker":
        return runner.bb_worker_name
    return LOCAL_WORKER


def ensure_worker_name(runner: Runner) -> str:
    """Deterministic unique workername for a buildbot-worker target —
    identity survives edit/reinstall (reinstall must not duplicate)."""
    if not runner.bb_worker_name:
        runner.bb_worker_name = f"bbw-{runner.id}"
    return runner.bb_worker_name


# ---------- secrets ----------

def _api_secret() -> str:
    ref = settings_mod.get("buildbot_credential_ref") or ""
    return read_secret(current_app._get_current_object(), ref) if ref \
        else ""


def _worker_secret(runner: Runner) -> str:
    return (read_secret(current_app._get_current_object(),
                        runner.bb_credential_ref)
            if runner.bb_credential_ref else "")


def write_targets_config(_app=None) -> dict:
    """Enumerate portal targets -> targets.json + secrets.json. Called
    after every target create/edit/enable/disable/remove."""
    targets, workers = [], {}
    # The two controller-local workers always exist — local KRE
    # dispatch and the SSH dispatcher both need them registered.
    workers[LOCAL_WORKER] = {"name": LOCAL_WORKER}
    workers[SSH_DISPATCHER] = {"name": SSH_DISPATCHER}
    passwords = {}
    for ref, val in _internal_worker_passwords().items():
        passwords[ref] = val

    for r in Runner.query.filter(Runner.target_type != "",
                                 Runner.enabled.is_(True)).all():
        if r.target_type == "buildbot-worker":
            name = ensure_worker_name(r)
            workers[name] = {"name": name,
                             "max_builds": slot_count(r)}
            sec = _worker_secret(r)
            if sec:
                passwords[name] = sec
        targets.append({
            "id": r.id,
            "builder": builder_for(r),
            "worker": worker_for(r),
            "kind": ("ssh" if r.target_type == "ssh" else "kre"),
            "slots": slot_count(r),
            "enabled": True,
        })
    _write_json(home() / "targets.json", {
        "workers": list(workers.values()),
        "targets": targets,
        "staging_dir": str(staging_dir()),
        "artifacts_dir": str(artifacts_dir()),
        "pb_port": f"tcp:{settings_mod.get('buildbot_pb_port', 9989)}"
                   ":interface=0.0.0.0",
        "www_port": f"tcp:{settings_mod.get('buildbot_www_port', 8010)}"
                    ":interface=127.0.0.1",
    })
    _write_json(home() / "secrets.json", {
        "api_user": settings_mod.get("buildbot_username") or "to-api",
        "api_password": _api_secret(),
        "worker_passwords": passwords,
    })
    return {"workers": len(workers), "targets": len(targets)}


def _internal_worker_passwords() -> dict:
    """Controller-local worker credentials — generated once, kept in the
    secrets store under fixed refs so reruns preserve them (same rule
    as the coordinator credential)."""
    app = current_app._get_current_object()
    from .secrets_store import SecretError
    from .extensions import db
    import secrets as _secrets
    out = {}
    for name in (LOCAL_WORKER, SSH_DISPATCHER):
        ref = f"buildbot-worker-{name}"
        try:
            out[name] = read_secret(app, ref)
        except SecretError:
            from .secrets_store import store_secret
            val = "bb-" + _secrets.token_urlsafe(24)
            store_secret(app, ref, "buildbot", val,
                         {"purpose": f"internal worker {name}",
                          "auto": True})
            out[name] = val
    db.session.commit()
    return out


def trigger_reconfig() -> bool:
    """Make the master re-read targets/secrets.

    POSIX: SIGHUP the recorded master pid (no restart).
    Windows: SIGHUP does not exist — end + run the master Scheduled
    Task instead. A brief restart on a rare admin action is the only
    correct reconfig mechanism there."""
    import signal
    if os.name == "nt":
        import subprocess
        try:
            subprocess.run(
                ["schtasks", "/End", "/TN",
                 WINDOWS_TASK_BUILDBOT_MASTER],
                capture_output=True, timeout=30)
            import time
            time.sleep(2)
            r = subprocess.run(
                ["schtasks", "/Run", "/TN",
                 WINDOWS_TASK_BUILDBOT_MASTER],
                capture_output=True, timeout=30)
            return r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    pidfile = settings_mod.get("buildbot_pidfile") or ""
    pid = _master_pid(pidfile)
    if pid is None:
        return False
    try:
        os.kill(pid, signal.SIGHUP)
        return True
    except OSError:
        return False


def _pidfile_master_pid(pidfile: str):
    if not pidfile:
        return None
    try:
        pid = int(Path(pidfile).read_text().strip())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def _systemd_master_pid() -> int | None:
    import subprocess
    for unit in (LINUX_BUILDBOT_MASTER_SERVICE,):
        for scope in ("--user", ""):
            try:
                out = subprocess.run(
                    ["systemctl", *([scope] if scope else []),
                     "show", "-p", "MainPID", "--value", unit],
                    capture_output=True, text=True, timeout=5)
                pid = int(out.stdout.strip() or 0)
                if pid > 0:
                    return pid
            except (OSError, ValueError, subprocess.TimeoutExpired):
                continue
    return None


def _proc_master_pid(master: str) -> int | None:
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    for p in proc.iterdir():
        if not p.name.isdigit():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(
                b"\0", b" ").decode(errors="replace")
            if "buildbot" in cmd and master in cmd:
                return int(p.name)
        except (OSError, ValueError):
            continue
    return None


def _master_pid(pidfile: str) -> int | None:
    """Resolve the running master pid. twistd only writes its pidfile
    when daemonizing — the shipped unit runs ``--nodaemon`` under
    systemd, so fall back to the service manager's MainPID, then a
    /proc scan for a process whose cmdline names the master dir."""
    pid = _pidfile_master_pid(pidfile)
    if pid is not None:
        return pid
    pid = _systemd_master_pid()
    if pid is not None:
        return pid
    home = settings_mod.get("buildbot_home") or ""
    if home:
        return _proc_master_pid(str(Path(home) / "master"))
    return None


def sync() -> dict:
    """Rewrite config files + signal reconfig — the single call every
    target mutation makes."""
    info = write_targets_config()
    info["reconfigured"] = trigger_reconfig()
    return info


# ---------- staging & specs ----------

def stage_source(ex, source_dir: Path,
                 scripts: dict = None) -> Path:
    """Tar the resolved source for a buildrequest — FileDownload pushes
    it to the worker; nothing on the remote needs git. ``scripts``
    injects extra files (e.g. the native collector) into the tar at
    src/<name> WITHOUT writing into the live worktree."""
    import io
    staging_dir().mkdir(parents=True, exist_ok=True)
    dest = staging_dir() / f"{ex.id}.tar"
    tmp = dest.with_suffix(".tar.tmp")
    # Binding-less suite runs have no worktree — same tolerance as
    # kre_adapter.prepare_workspace: an empty project root, not a
    # submission failure.
    empty = None
    if not source_dir.exists():
        import tempfile
        empty = Path(tempfile.mkdtemp(prefix="bb-empty-"))
        (empty / "src").mkdir()
        source_dir = empty / "src"
    with tarfile.open(tmp, "w") as tar:
        tar.add(source_dir, arcname="src")
        for name, content in (scripts or {}).items():
            data = content.encode()
            info = tarfile.TarInfo(name=f"src/{name}")
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    tmp.replace(dest)
    return dest


def clear_staging(execution_id: str) -> None:
    for p in (staging_dir() / f"{execution_id}.tar",
              staging_dir() / f"{execution_id}.cred",
              staging_dir() / f"{execution_id}.tar.tmp"):
        try:
            p.unlink()
        except OSError:
            pass


def _retry_policy(ex, posix: bool = True) -> dict:
    """Explicit retry policy from run_config — rendered into every
    exec spec so the worker-side prep step can enforce it. Attempt
    attribution (bb_attempts) makes retries OBSERVABLE; these two
    fields make them CONFIGURED:

    - ``retry_enabled`` (default true): when false, a resubmitted
      buildrequest refuses at prep — the run goes UNKNOWN for
      reconciliation instead of relaunching.
    - ``max_attempts`` (default 3): total launches including the
      original — the prep counter hard-caps Buildbot's automatic
      resubmit chain.

    ``posix=False`` (Windows workers): confirmed orphan-termination is
    not implemented there, so automatic relaunch is DISABLED
    server-side regardless of run_config — an interrupted run goes
    UNKNOWN for reconciliation. This cannot be overridden: a silent
    unconditional relaunch is exactly what the policy forbids."""
    if not posix:
        return {"max_attempts": 1, "retry_enabled": False}
    rc = (ex.snapshot().get("run_config") or {}) if ex is not None \
        else {}
    try:
        max_attempts = int(rc.get("max_attempts") or 3)
    except (TypeError, ValueError):
        max_attempts = 3
    return {"max_attempts": max(1, max_attempts),
            "retry_enabled": bool(rc.get("retry_enabled", True))}


# Name the credential resolver is staged under inside the exec source
# tar (src/<name> — stage_source "scripts" injection). The worker runs
# the staged copy under the target-native shell — sh on POSIX,
# powershell on Windows — never a PATH-resolved Python; nothing on
# the worker resolves controller-host paths.
KRE_CRED_HELPER_POSIX = ".to_kre_cred_exec.sh"
KRE_CRED_HELPER_WIN = ".to_kre_cred_exec.ps1"


def kre_cred_helper_name(win: bool) -> str:
    return KRE_CRED_HELPER_WIN if win else KRE_CRED_HELPER_POSIX


def kre_cred_helper_source(win: bool = False) -> Path:
    """Controller-side location of the credential resolver that gets
    staged into the exec tar for every credentialed KRE run —
    platform-selected: sh script for POSIX targets, PowerShell for
    Windows. Both are target-native shells; no interpreter install
    is required specifically for KRE."""
    return (Path(__file__).resolve().parent.parent / "scripts"
            / ("kre_cred_exec.ps1" if win else "kre_cred_exec.sh"))


def kre_exec_spec(ex, runtime, args: list,
                  credential_file: str = "",
                  credential_mastersrc: str = "",
                  licenses: dict = None,
                  posix: bool = True,
                  helper_launch: list = None,
                  helper_sha256: str = "") -> dict:
    """Validated runner spec for local + remote worker targets — argv
    only, never a shell string and never secrets. ``credential_file``
    is a PATH: worker-local for remote targets, a portal-written 0600
    file under staging for the controller-local worker.
    ``credential_mastersrc`` names a master-side staging file a
    FileDownload step delivers to the worker builddir (mode 0600)
    before exec — how a portal-side credential_ref reaches a remote
    worker without entering the source archive, properties, or argv.
    ``posix=False`` (Windows workers) skips the pidfile wrapper — no
    sh there. The credential resolver travels inside the exec tar as
    src/.to_kre_cred_exec.{sh,ps1} and runs under ``credential_launch``
    — the target-native shell argv prefix (``sh`` / ``powershell
    -NoProfile -ExecutionPolicy Bypass -File``); remote workers must
    never resolve controller-host paths or PATH-found Pythons."""
    spec = {
        "executable": runtime.executable_path,
        "args": list(args),
        # ShellCommand.workdir resolves relative to the worker BASEDIR
        # (its default is "build") — the staged tar unpacks src/ under
        # the builddir, so the exec workdir must say "build/src".
        "exec_workdir": "build/src",
        # DirectoryUpload.workersrc resolves relative to the BUILDDIR.
        "report_src": "src/Reports",
        "posix": posix,
    }
    if credential_file:
        spec["credential_wrapper"] = kre_cred_helper_name(not posix)
        spec["credential_file"] = credential_file
        if credential_mastersrc:
            spec["credential_mastersrc"] = credential_mastersrc
        if helper_launch:
            spec["credential_launch"] = list(helper_launch)
        if helper_sha256:
            spec["helper_sha256"] = helper_sha256
    # Managed offline licenses: {mastersrc, files:[{name,sha256}]}
    # — the pack is FileDownloaded into the restricted .to_lic drop
    # dir, then a target-native step installs each file into the
    # execution account's ~/.katalon/license — where it PERSISTS
    # (offline licenses are durable machine-bound state, not
    # per-run material like .to_kre_cred). Only to-* names are
    # ever installed; operator files are never overwritten or
    # removed.
    if licenses:
        spec["license_install"] = dict(licenses)
    spec.update(_retry_policy(ex, posix=posix))
    return spec


def write_run_credential(execution_id: str, value: str) -> str:
    """Controller-local runs (to-local worker): portal resolves the
    runtime credential to a per-run 0600 file the wrapper reads — the
    value never enters properties/argv/logs. Mode is applied at
    creation (umask-independent) so secret bytes are never written
    to a readable file."""
    sd = staging_dir()
    sd.mkdir(parents=True, exist_ok=True)
    os.chmod(sd, 0o700)
    path = sd / f"{execution_id}.cred"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)
    return str(path)


def write_run_license_pack(execution_id: str,
                           items: list) -> tuple:
    """Master-side staging for managed Katalon .lic files — one tar
    archive holding every .lic for this run, under names that carry
    the content digest (``to-<sha12>.lic``). 0600, same contract as
    write_run_credential. Returns (staging_path, file_entries) where
    file_entries is [{name, sha256}] for the spec's install step.

    The to-* naming is the ownership contract: TestOrchestrator only
    ever writes files under its own prefix, so an operator-owned
    .lic can never be overwritten, and a re-delivery of identical
    bytes is a content-addressed no-op."""
    import hashlib
    import io
    entries = []
    sd = staging_dir()
    sd.mkdir(parents=True, exist_ok=True)
    os.chmod(sd, 0o700)
    path = sd / f"{execution_id}.licpack.tar"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tf:
        for value in items:
            digest = hashlib.sha256(value).hexdigest()
            name = f"to-{digest[:12]}.lic"
            info = tarfile.TarInfo(name)
            info.size = len(value)
            info.mode = 0o600
            tf.addfile(info, io.BytesIO(value))
            entries.append({"name": name, "sha256": digest})
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw.getvalue())
    return str(path), entries


def node_exec_spec(ex, executable: str, args: list,
                   env: dict = None, deps_argv: list = None,
                   posix: bool = True, workdir: str = "") -> dict:
    """Validated runner spec for Node.js browser-test runtimes
    (playwright/cypress). Same contract as kre_exec_spec — argv list
    only, no shell, no secrets — plus an explicit env map (e.g.
    PLAYWRIGHT_JUNIT_OUTPUT_FILE) rendered into the ShellCommand.
    No credential wrapper: these frameworks need no TO licence key.
    ``deps_argv`` is an optional pre-exec step (``npm ci`` — the
    project's pinned dependencies into the isolated workspace)."""
    eff_workdir = workdir or "build/src"
    # Reports are written relative to the EXECUTION workdir — when a
    # framework runs from a subdirectory (bruno executes from the
    # collection root), the upload source must follow it or nothing
    # is ever collected (matrix defect D-ARTIFACT-SUBDIR).
    # exec_workdir is builddir-relative ("build/src[/...]"); the
    # upload workersrc is builddir-relative without the leading
    # "build/".
    sub = eff_workdir[len("build/"):] if eff_workdir.startswith(
        "build/") else "src"
    spec = {
        "executable": executable,
        "args": list(args),
        # tar unpacks the project to <builddir>/src — the framework
        # CLI runs inside it (project-pinned deps via npx). Bruno
        # executes from the collection root (workdir override).
        "exec_workdir": eff_workdir,
        "report_src": f"{sub}/Reports",
        "posix": posix,
    }
    if env:
        spec["env"] = dict(env)
    if deps_argv:
        spec["deps_argv"] = list(deps_argv)
        spec["deps_timeout"] = int(
            (((ex.snapshot().get("run_config") or {}).get("deps_timeout"))
             if ex else 0) or 600)
    spec.update(_retry_policy(ex, posix=posix))
    return spec


def stage_probe_source(ex_id: str, scripts: dict) -> Path:
    """Stage a readiness-probe run source: only the probe scripts —
    staged under src/ like a project so the same fetch/unpack/exec
    factory runs them under the target's account. Never installs."""
    import tempfile
    staging_dir().mkdir(parents=True, exist_ok=True)
    dest = staging_dir() / f"{ex_id}.tar"
    tmpdir = Path(tempfile.mkdtemp(prefix="bb-probe-")) / "src"
    tmpdir.mkdir(parents=True)
    for name, content in scripts.items():
        # Exact bytes: on Windows text mode would translate LF in POSIX
        # probe scripts to CRLF, which dash rejects before any marker.
        (tmpdir / name).write_bytes(content.encode("utf-8"))
    tmp = dest.with_suffix(".tar.tmp")
    with tarfile.open(tmp, "w") as tar:
        tar.add(tmpdir, arcname="src")
    tmp.replace(dest)
    return dest


def ssh_exec_spec(ex, python: str, dispatcher_script: str,
                  spec_file: str) -> dict:
    spec = {"python": python, "dispatcher_script": dispatcher_script,
            "spec_file": spec_file}
    # posix describes the CONTROLLER-side dispatcher worker here, not
    # the POSIX SSH target protocol. On a Windows controller the worker
    # cannot run sh/rm prep and has no confirmed orphan-termination
    # contract, so Windows steps apply and automatic relaunch is blocked.
    controller_posix = os.name != "nt"
    spec["posix"] = controller_posix
    spec.update(_retry_policy(ex, posix=controller_posix))
    return spec


def write_ssh_run_spec(ex, runner: Runner, runtime, args: list,
                       credential_file: str = "",
                       credential_stage: str = "",
                       licenses: dict = None,
                       extra: dict = None,
                       executable: str = None,
                       source_tar: str = "",
                       execution_id: str = None) -> Path:
    """Per-run dispatcher spec (0600): connection + validated runner
    argv + remote paths + the staged source archive. Key material is
    referenced by the materialized key FILE path only. ``extra``
    carries node-runner fields (exec_subdir/env/report_rel); the
    keyword overrides let the readiness probe reuse this writer."""
    eid = execution_id or ex.id
    run_specs_dir().mkdir(parents=True, exist_ok=True)
    spec = {
        "execution_id": eid,
        "host": runner.ssh_host,
        "port": runner.ssh_port or 22,
        "username": runner.ssh_username,
        "key_file": str(run_specs_dir() / f"key-{runner.id}"),
        "host_key_fingerprint": runner.ssh_host_key_fingerprint,
        "host_key_alg": runner.ssh_host_key_alg,
        "remote_workdir": (runner.ssh_workdir.rstrip("/")
                           + "/" + eid),
        "source_tar": source_tar or str(staging_dir() / f"{eid}.tar"),
        "executable": executable or runtime.executable_path,
        "args": list(args),
        "credential_file": credential_file,
        # Master-side staging file the dispatcher SFTP-puts to the
        # remote workdir (0600) before launch — how a portal-side
        # credential_ref reaches an agentless target. Path only, never
        # a value; cleared by clear_staging at finalize.
        "credential_stage": credential_stage,
        # Managed offline licenses: {stage, files:[{name,sha256}]}
        # — the dispatcher SFTP-installs each into the login
        # account's ~/.katalon/license (0600), where they persist
        # across runs.
        "license_install": dict(licenses or {}),
        "report_rel": "Reports",
        "timeout_s": int((ex.snapshot().get("run_config") or {})
                         .get("timeout_seconds") or 3600),
    }
    spec.update(extra or {})
    path = run_specs_dir() / f"{eid}.json"
    _write_json(path, spec)
    return path


def materialize_ssh_key(runner: Runner) -> str:
    """Write the stored SSH private key to a 0600 file the dispatcher
    reads — key bytes live only in the secrets store and this file."""
    from .secrets_store import read_secret as _read
    if not runner.ssh_credential_ref:
        return ""
    value = _read(current_app._get_current_object(),
                  runner.ssh_credential_ref)
    run_specs_dir().mkdir(parents=True, exist_ok=True)
    path = run_specs_dir() / f"key-{runner.id}"
    path.write_text(value)
    os.chmod(path, 0o600)
    return str(path)
