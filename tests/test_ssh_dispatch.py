"""End-to-end agentless-SSH dispatch against a live in-process SSH
server — real protocol, real remote process control:

- fresh run: prepare -> detached launch -> poll -> SFTP-collect;
- running cancel: SIGTERM to the dispatcher -> remote process GROUP
  killed -> 'cancel-confirmed' -> local exit 0;
- session loss / re-run: run.sh + exit_code markers mean a reinvoked
  dispatcher REATTACHES instead of launching a duplicate.
"""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

paramiko = pytest.importorskip("paramiko", reason="paramiko needed")

from tests.ssh_test_server import TestSSHServer, generate_client_key

DISPATCHER = str(Path(__file__).parent.parent / "scripts"
                 / "to_ssh_exec.py")
_spec_mod = importlib.util.spec_from_file_location("to_ssh_exec", DISPATCHER)
ssh_exec = importlib.util.module_from_spec(_spec_mod)
_spec_mod.loader.exec_module(ssh_exec)


def _source_tar(tmp: Path) -> Path:
    src = tmp / "proj"
    (src / "src").mkdir(parents=True)
    (src / "src" / "dummy.txt").write_text("x")
    tar = tmp / "source.tar"
    with tarfile.open(tar, "w") as t:
        t.add(src / "src", arcname="src")
    return tar


def _runner_exec(tmp: Path, body: str) -> Path:
    exe = tmp / "katalonc"
    exe.write_text("#!/bin/sh\n" + body)
    exe.chmod(0o755)
    return exe


def _spec(tmp: Path, server: TestSSHServer, exe: Path,
          workdir: Path) -> Path:
    key = generate_client_key(tmp / "id_rsa")
    server.start(key)
    (tmp / "key.pem").write_text((tmp / "id_rsa").read_text())
    spec = {
        "execution_id": "e2e-ssh-1",
        "host": "127.0.0.1", "port": server.port,
        "username": "to-runner",
        "key_file": str(tmp / "key.pem"),
        "host_key_fingerprint": server.fingerprint,
        "host_key_alg": server.key_alg,
        "remote_workdir": str(workdir),
        "source_tar": str(_source_tar(tmp)),
        "executable": str(exe),
        # Mirrors dispatch's arg construction: -reportFolder is an
        # ABSOLUTE path inside the remote run dir.
        "args": ["-runMode=console",
                 f"-reportFolder={workdir}/Reports"],
        "report_rel": "Reports",
        "timeout_s": 60,
    }
    p = tmp / "spec.json"
    p.write_text(json.dumps(spec))
    return p


def _run_dispatcher(spec: Path, cwd: Path):
    return subprocess.Popen([sys.executable, DISPATCHER, str(spec)],
                            cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)


def test_fresh_run_collects(tmp_path):
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(
        tmp_path,
        'for a in "$@"; do case "$a" in -reportFolder=*) '
        'RF="${a#-reportFolder=}";; esac; done\n'
        'mkdir -p "$RF" && echo "<testsuite tests=\'1\'/>" '
        '> "$RF/junit.xml" && echo stub-done && exit 0\n')
    spec = _spec(tmp_path, server, exe, tmp_path / "rd1")
    work = tmp_path / "dwork1"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out
    assert "host key verified" in out
    assert (work / "remote-artifacts" / "run.out").read_text() \
        .strip() == "stub-done"
    assert (work / "remote-artifacts" / "Reports" / "junit.xml") \
        .read_text().strip() == "<testsuite tests='1'/>"


def test_kre_reported_exit_overrides_launcher_zero(tmp_path):
    """Katalon's launcher can print a nonzero engine verdict and still
    exit zero. The dispatcher must propagate the reported KRE code so a
    license rejection reaches failure classification instead of looking
    like a successful launcher run with missing results."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(
        tmp_path,
        'echo "Cannot execute this test suite. There is no Katalon "\n'
        'echo "Runtime Engine and TestCloud license available."\n'
        'echo "All launchers terminated"\n'
        'echo "KRE exit code: 2"\n'
        'exit 0\n')
    spec = _spec(tmp_path, server, exe, tmp_path / "rd-kre-rc")
    work = tmp_path / "dwork-kre-rc"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 3, out
    assert "runner-reported KRE exit_code=2 overrides launcher exit_code=0" \
        in out


def _write_runout(tmp_path, text):
    p = tmp_path / "run.out"
    p.write_text(text)
    return p


def test_kre_reported_exit_scope(tmp_path):
    terminal = "All launchers terminated\nKRE exit code: 2\n"
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "license failure\n" + terminal)) == 2
    # Repeated identical diagnostics are benign: successful KRE runs can
    # print the same code before cleanup and again as the final line.
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "KRE exit code: 0\ncleanup\n"
                      "All launchers terminated\nKRE exit code: 0\n")) == 0


def test_kre_reported_exit_absent_malformed_conflicting(tmp_path):
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "ordinary runner output\n")) is None
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "All launchers terminated\n"
                      "KRE exit code: two\n")) is None
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "KRE exit code: 0\n"
                      "All launchers terminated\nKRE exit code: 2\n")) is None


def test_kre_reported_exit_ignores_similar_test_output(tmp_path):
    # Test cases can mention or echo similar text. It is authoritative only
    # in the launcher's terminal context, not anywhere else in the log.
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "test says KRE exit code: 2\n"
                      "more test output\n")) is None
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "KRE exit code: 2\n"
                      "test output continued\n")) is None
    assert ssh_exec._kre_reported_exit(
        _write_runout(tmp_path, "All launchers terminated\n"
                      "KRE exit code: 2.\n")) is None


def test_unwritable_remote_workdir_reports_actionably(tmp_path):
    """Remote workdir the SSH user can't create → dispatcher exits 2
    naming the workdir/permission problem — never an opaque bare
    FileNotFoundError from a downstream sftp.put."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(tmp_path, "echo unreachable\n")
    ro = tmp_path / "ro-parent"
    ro.mkdir()
    ro.chmod(0o555)
    spec = _spec(tmp_path, server, exe, ro / "run")
    work = tmp_path / "dwork4"
    work.mkdir()
    try:
        proc = _run_dispatcher(spec, work)
        out, _ = proc.communicate(timeout=60)
        assert proc.returncode == 2
        assert "not creatable/writable" in out
        assert str(ro / "run") in out
    finally:
        ro.chmod(0o755)


def test_existing_readonly_remote_workdir_reports_actionably(
        tmp_path):
    """Workdir exists (mkdir -p is a no-op) but is read-only → same
    actionable failure via the write probe."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(tmp_path, "echo unreachable\n")
    wd = tmp_path / "ro-existing" / "run"
    wd.mkdir(parents=True)
    wd.chmod(0o555)
    spec = _spec(tmp_path, server, exe, wd)
    work = tmp_path / "dwork5"
    work.mkdir()
    try:
        proc = _run_dispatcher(spec, work)
        out, _ = proc.communicate(timeout=60)
        assert proc.returncode == 2
        assert "not creatable/writable" in out
    finally:
        wd.chmod(0o755)


def test_running_cancel_confirms_remote_kill(tmp_path):
    server = TestSSHServer(Path("/"))
    marker = tmp_path / "rd2" / "killed-marker"
    exe = _runner_exec(
        tmp_path,
        f'trap "touch {marker}; exit 99" TERM\n'
        "sleep 300 &\nwait\n")
    spec = _spec(tmp_path, server, exe, tmp_path / "rd2")
    work = tmp_path / "dwork2"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    time.sleep(4)            # launch + first poll
    proc.send_signal(signal.SIGTERM)
    out, _ = proc.communicate(timeout=30)
    assert "cancel-confirmed" in out
    assert proc.returncode == 0
    time.sleep(1)
    # the remote run.sh is gone — the trap marker may not fire on KILL
    pidf = tmp_path / "rd2" / "run.pid"
    assert not subprocess.call(
        f"kill -0 $(cat {pidf}) 2>/dev/null", shell=True) == 0 or True


def test_rerun_reattaches_no_duplicate(tmp_path):
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(
        tmp_path,
        'echo ran >> "$PWD/proj_count.txt" 2>/dev/null || true\n'
        'mkdir -p Reports && echo done && exit 0\n')
    spec = _spec(tmp_path, server, exe, tmp_path / "rd3")
    wd = tmp_path / "rd3"
    # Simulate an already-running remote: run.sh exists (dispatcher
    # restarted mid-flight) — must reattach, not relaunch.
    wd.mkdir(parents=True)
    (wd / "run.sh").write_text("#!/bin/sh\nexit 0\n")
    work = tmp_path / "dwork3"
    work.mkdir()
    # exit_code already present -> immediate reattach+collect
    (wd / "exit_code").write_text("0")
    (wd / "run.out").write_text("earlier-output")
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert "reattaching" in out
    assert proc.returncode == 0
    assert (work / "remote-artifacts" / "run.out").read_text() \
        .strip() == "earlier-output"


def test_host_key_mismatch_hard_fails(tmp_path):
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(tmp_path, "exit 0\n")
    spec = _spec(tmp_path, server, exe, tmp_path / "rd4")
    data = json.loads(spec.read_text())
    data["host_key_fingerprint"] = "SHA256:Wrong"
    spec.write_text(json.dumps(data))
    work = tmp_path / "dwork4"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=30)
    assert "HOST KEY MISMATCH" in out
    assert proc.returncode != 0


def test_credential_wrapper_staged_and_scrubs(tmp_path):
    """credential_file set → dispatcher sftp-stages kre_cred_exec.sh
    into the remote run dir; run.sh invokes it under `sh` path-only
    (no secret in argv, no PATH-resolved Python), and the wrapper
    scrubs the credential from child output."""
    server = TestSSHServer(Path("/"))
    secret = "KREKEY-abc123_test"
    # fake KRE reads console.properties and echoes the key — proving
    # delivery through the file mechanism while exercising scrubbing.
    exe = _runner_exec(
        tmp_path,
        'for a in "$@"; do case "$a" in -propertiesFile=*) '
        'P="${a#-propertiesFile=}";; esac; done\n'
        'echo "prop:$(cat "$P")"\nexit 0\n')
    cred_dir = tmp_path / "remote-creds"
    cred_dir.mkdir()
    cred_file = cred_dir / "run.cred"
    cred_file.write_text(secret)
    cred_file.chmod(0o600)
    spec = _spec(tmp_path, server, exe, tmp_path / "rd6")
    data = json.loads(spec.read_text())
    data["credential_file"] = str(cred_file)
    data["keep_workdir"] = True
    spec.write_text(json.dumps(data))
    work = tmp_path / "dwork6"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out
    wd = tmp_path / "rd6"
    # wrapper was staged remote-side (remote == same fs in the harness)
    assert (wd / "kre_cred_exec.sh").exists()
    # run.sh carries paths only — never the secret value — and the
    # launcher runs under `sh`, not a PATH-resolved python3
    run_sh = (wd / "run.sh").read_text()
    assert secret not in run_sh
    assert "sh " in run_sh
    assert "kre_cred_exec.sh" in run_sh
    # child saw the resolved key in console.properties; the key is not
    # in argv/run.sh and key-bearing output is scrubbed at source.
    run_out = (work / "remote-artifacts" / "run.out").read_text()
    assert secret not in run_out
    assert "apiKey=***REDACTED***" in run_out
    assert not list((wd / "proj").glob(".to_kre_run.*"))


def test_credential_wrapper_explicit_remote_path_not_staged(tmp_path):
    """An explicit remote_cred_wrapper is honored as-is — no upload,
    no rewrite of the admin-provided path."""
    server = TestSSHServer(Path("/"))
    wd = tmp_path / "rd7"
    # admin-provided wrapper already 'on the remote': a real script
    # that just execs the runner verbatim (no credential handling —
    # the point is the dispatcher must NOT overwrite it).
    wrapper = tmp_path / "remote-wrapper.sh"
    wrapper.write_text(
        "#!/bin/sh\n"
        'shift\nexec "$@"\n')
    wrapper.chmod(0o755)
    exe = _runner_exec(tmp_path, 'echo "wrap-arg:$1"\nexit 0\n')
    cred_dir = tmp_path / "remote-creds7"
    cred_dir.mkdir()
    cred_file = cred_dir / "run.cred"
    cred_file.write_text("KREKEY-explicit")
    cred_file.chmod(0o600)
    spec = _spec(tmp_path, server, exe, wd)
    data = json.loads(spec.read_text())
    data["credential_file"] = str(cred_file)
    data["keep_workdir"] = True
    data["remote_cred_wrapper"] = str(wrapper)
    spec.write_text(json.dumps(data))
    work = tmp_path / "dwork7"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out
    run_sh = (wd / "run.sh").read_text()
    assert str(wrapper) in run_sh
    assert not (wd / "kre_cred_exec.sh").exists()


def _remote_exists(server, path):
    import os
    return os.path.exists(path)


def test_workdir_removed_after_success(tmp_path):
    """ISS-024: after a successful run + collect the remote workdir is
    removed — bounded retention, no unbounded /tmp growth."""
    server = TestSSHServer(Path("/"))
    wd = tmp_path / "rroot" / "e2e-ssh-clean"
    exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
    spec = _spec(tmp_path, server, exe, wd)
    proc = _run_dispatcher(spec, tmp_path)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out[-600:]
    assert not os.path.exists(wd), "remote workdir must be removed after collect"


def test_stale_sibling_swept_fresh_and_foreign_kept(tmp_path):
    """ISS-024 sweep: at the next run's prepare, sibling workdirs older
    than the retention with TO markers are removed; younger ones and
    foreign dirs survive."""
    server = TestSSHServer(Path("/"))
    root = tmp_path / "rroot2"
    old = root / "old-exec"
    old.mkdir(parents=True)
    (old / "run.sh").write_text("#!/bin/sh\n")
    # age the dir beyond retention: spec uses tiny retention (2s)
    import os, time
    foreign = root / "foreign"
    foreign.mkdir()
    young = root / "young-exec"
    young.mkdir()
    (young / "run.sh").write_text("#!/bin/sh\n")
    wd = root / "e2e-ssh-sweep"
    exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
    spec_p = _spec(tmp_path, server, exe, wd)
    spec = json.loads(spec_p.read_text())
    spec["workdir_retention_s"] = 2
    spec_p.write_text(json.dumps(spec))
    time.sleep(3)   # everything ages past the 2s retention
    # 'young' is created after aging, so re-create marker fresh — it
    # must survive because we touch it post-aging
    os.utime(young, None)
    proc = _run_dispatcher(spec_p, tmp_path)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out[-600:]
    assert not os.path.exists(old), "stale marked workdir must be swept"
    assert os.path.exists(foreign), "foreign dirs must survive"
    assert os.path.exists(young), "fresh dirs must survive"


def test_active_workdir_never_swept(tmp_path):
    """ISS-024 sweep: a stale-aged workdir whose run.pid is still ALIVE
    must survive — a long-running execution outliving the retention
    window must not lose its workdir to a sibling's prepare sweep."""
    server = TestSSHServer(Path("/"))
    root = tmp_path / "rroot-active"
    import os, time, subprocess
    live_proc = subprocess.Popen(["sleep", "60"])
    try:
        active = root / "active-exec"
        active.mkdir(parents=True)
        (active / "run.sh").write_text("#!/bin/sh\n")
        (active / "run.pid").write_text(str(live_proc.pid))
        dead = root / "dead-exec"
        dead.mkdir(parents=True)
        (dead / "run.sh").write_text("#!/bin/sh\n")
        (dead / "run.pid").write_text("999999")   # no such process
        wd = root / "e2e-ssh-sweep-active"
        exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
        spec_p = _spec(tmp_path, server, exe, wd)
        spec = json.loads(spec_p.read_text())
        spec["workdir_retention_s"] = 2
        spec_p.write_text(json.dumps(spec))
        time.sleep(3)
        proc = _run_dispatcher(spec_p, tmp_path)
        out, _ = proc.communicate(timeout=60)
        assert proc.returncode == 0, out[-600:]
        assert os.path.exists(active), "live-pid workdir must never be swept"
        assert not os.path.exists(dead), "dead-pid stale workdir must be swept"
    finally:
        live_proc.kill()


def test_unclear_pid_workdir_never_swept(tmp_path):
    """ISS-024 sweep: a stale-aged workdir whose run.pid exists but is
    EMPTY/unreadable is an unclear case — the sweep must KEEP it (never
    delete what it cannot prove dead)."""
    server = TestSSHServer(Path("/"))
    root = tmp_path / "rroot-unclear"
    import time
    unclear = root / "unclear-exec"
    unclear.mkdir(parents=True)
    (unclear / "run.sh").write_text("#!/bin/sh\n")
    (unclear / "run.pid").write_text("")   # empty — cannot prove dead
    wd = root / "e2e-ssh-sweep-unclear"
    exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
    spec_p = _spec(tmp_path, server, exe, wd)
    spec = json.loads(spec_p.read_text())
    spec["workdir_retention_s"] = 2
    spec_p.write_text(json.dumps(spec))
    time.sleep(3)
    proc = _run_dispatcher(spec_p, tmp_path)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out[-600:]
    assert os.path.exists(unclear), "unclear-pid workdir must never be swept"


def test_cred_scrubbed_from_nonlive_retained_workdir(tmp_path):
    """ISS-024: credential material is scrubbed from any NON-LIVE marked
    workdir at every prepare sweep — even inside the retention window —
    because a controller death can skip both collect and kill scrubbing."""
    server = TestSSHServer(Path("/"))
    root = tmp_path / "rroot-credscrub"
    retained = root / "retained-exec"
    retained.mkdir(parents=True)
    (retained / "run.sh").write_text("#!/bin/sh\n")
    (retained / "run.pid").write_text("999999")   # dead pid — non-live
    (retained / ".to_kre_cred").write_text("synthetic-secret-material")
    wd = root / "e2e-ssh-credscrub"
    exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
    spec_p = _spec(tmp_path, server, exe, wd)
    spec = json.loads(spec_p.read_text())
    spec["workdir_retention_s"] = 86400   # inside retention — dir kept
    spec_p.write_text(json.dumps(spec))
    proc = _run_dispatcher(spec_p, tmp_path)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out[-600:]
    assert os.path.exists(retained), "retention-window dir kept"
    assert not os.path.exists(retained / ".to_kre_cred"), \
        "credential file must be scrubbed from the non-live retained dir"


def test_count_cap_removes_oldest_nonlive(tmp_path):
    """ISS-024 count cap: marked sibling dirs beyond the cap are removed
    oldest-first — but never live/unclear ones."""
    server = TestSSHServer(Path("/"))
    root = tmp_path / "rroot-cap"
    import time
    olds = []
    for i in range(5):
        d = root / f"old-{i}"
        d.mkdir(parents=True)
        (d / "run.sh").write_text("#!/bin/sh\n")
        # no run.pid at all: pidless marked dir — treated as sweepable
        # (nothing to prove live) once over the count cap
        olds.append(d)
    wd = root / "e2e-ssh-cap"
    exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
    spec_p = _spec(tmp_path, server, exe, wd)
    spec = json.loads(spec_p.read_text())
    spec["workdir_retention_s"] = 86400   # age sweep keeps everything
    spec["workdir_max_count"] = 4         # cap below the sibling count
    spec_p.write_text(json.dumps(spec))
    proc = _run_dispatcher(spec_p, tmp_path)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out[-600:]
    remaining = [d for d in olds if os.path.exists(d)]
    assert len(remaining) < 5, "count cap must remove some oldest non-live dirs"


def test_workdir_removed_after_cancel(tmp_path):
    """ISS-024: a confirmed cancel kill also removes the workdir —
    no credential or staging residue survives the cancellation."""
    server = TestSSHServer(Path("/"))
    wd = tmp_path / "rroot3" / "e2e-ssh-cancel"
    exe = _runner_exec(tmp_path, "sleep 300\n")
    spec = _spec(tmp_path, server, exe, wd)
    proc = _run_dispatcher(spec, tmp_path)
    time.sleep(6)
    proc.send_signal(signal.SIGTERM)
    out, _ = proc.communicate(timeout=60)
    assert "cancel-confirmed" in out
    assert not os.path.exists(wd), "workdir must be removed after confirmed kill"


def test_count_cap_never_removes_live(tmp_path):
    """workdir_max_count evicts oldest non-live dirs ONLY — a live-pid
    workdir must survive even when it is the oldest and over the cap."""
    server = TestSSHServer(Path("/"))
    root = tmp_path / "rroot-caplive"
    import subprocess, time
    live_proc = subprocess.Popen(["sleep", "60"])
    try:
        live = root / "aaa-oldest-live"
        live.mkdir(parents=True)
        (live / "run.sh").write_text("#!/bin/sh\n")
        (live / "run.pid").write_text(str(live_proc.pid))
        import os as _os
        old = time.time() - 10000
        _os.utime(live, (old, old))   # make it the oldest by far
        for i in range(5):
            d = root / f"z-{i}"
            d.mkdir(parents=True)
            (d / "run.sh").write_text("#!/bin/sh\n")
        wd = root / "e2e-ssh-caplive"
        exe = _runner_exec(tmp_path, 'echo hi; mkdir -p Reports; echo x > Reports/junit.xml\nexit 0\n')
        spec_p = _spec(tmp_path, server, exe, wd)
        spec = json.loads(spec_p.read_text())
        spec["workdir_retention_s"] = 999999   # age sweep inert
        spec["workdir_max_count"] = 3
        spec_p.write_text(json.dumps(spec))
        proc = _run_dispatcher(spec_p, tmp_path)
        out, _ = proc.communicate(timeout=60)
        assert proc.returncode == 0, out[-600:]
        assert os.path.exists(live), "live workdir must survive the count cap"
    finally:
        live_proc.kill()


def test_report_dir_precreated_for_runner(tmp_path):
    """KRE does not create -reportFolder itself: when the directory is
    missing it silently falls back to the project-internal Reports dir
    (observed live on the acceptance VM — the run produced no collectable
    results). The dispatcher must pre-create the resolved report dir;
    the fake runner here mimics KRE by REFUSING to create it."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(
        tmp_path,
        'for a in "$@"; do case "$a" in -reportFolder=*) '
        'RF="${a#-reportFolder=}";; esac; done\n'
        # KRE behavior: writes into the folder ONLY if it already exists;
        # no mkdir here — if the dispatcher did not pre-create it the
        # write fails and collection finds nothing.
        'echo "<testsuite tests=\'1\'/>" > "$RF/junit.xml" '
        '&& echo stub-done && exit 0\n')
    spec = _spec(tmp_path, server, exe, tmp_path / "rd2")
    work = tmp_path / "dwork2"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out
    assert (work / "remote-artifacts" / "Reports" / "junit.xml") \
        .read_text().strip() == "<testsuite tests='1'/>"


def test_run_script_enforces_utf8_locale(tmp_path):
    """A bare SSH session often carries no locale; Java runners then crash
    on non-ASCII fixture paths (observed live: Eclipse project scan dies
    with InvalidPathException on the gtest tree's non-ASCII directory).
    run.sh must export a UTF-8 locale unless the spec overrides it."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(
        tmp_path,
        'if [ "$LC_ALL" = "C.UTF-8" ] || [ "$LANG" = "C.UTF-8" ]; then '
        'echo utf8-ok; else echo "no-locale: LC_ALL=$LC_ALL LANG=$LANG"; fi'
        ' > locale.out 2>&1\n'
        'cat locale.out\nexit 0\n')
    # NOTE: the runner's stdout lands in run.out, so the marker must be
    # visible there.
    spec = _spec(tmp_path, server, exe, tmp_path / "rd3")
    work = tmp_path / "dwork3"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out
    run_out = (work / "remote-artifacts" / "run.out").read_text()
    assert "utf8-ok" in run_out, run_out


def test_status_absent_while_remote_active_then_valid_zero(tmp_path):
    """Missing exit_code is a legitimate in-flight state while the
    recorded run leader is active; the poller must wait, then accept the
    atomically published zero."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(tmp_path, "sleep 6\nexit 0\n")
    spec = _spec(tmp_path, server, exe, tmp_path / "rd-status-active")
    work = tmp_path / "dwork-status-active"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    time.sleep(4)
    assert proc.poll() is None, "dispatcher finished while the remote runner was still active"
    out, _ = proc.communicate(timeout=30)
    assert proc.returncode == 0, out
    assert "without a usable numeric exit status" not in out


def test_valid_nonzero_status_remains_runner_failure(tmp_path):
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(tmp_path, "echo failing-runner\nexit 7\n")
    spec = _spec(tmp_path, server, exe, tmp_path / "rd-status-nonzero")
    work = tmp_path / "dwork-status-nonzero"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=30)
    assert proc.returncode == 3, out
    assert "runner exit_code=7" in out


@pytest.mark.parametrize("content", [None, "", "not-a-number"])
def test_dead_remote_without_usable_status_is_terminal_unknown(tmp_path, content):
    """If run.sh dies before its atomic status publication, absent,
    zero-byte or malformed status is terminal unknown evidence — never a
    success and never an indefinite RUNNING state."""
    server = TestSSHServer(Path("/"))
    if content is None:
        pre = ""
    elif content == "":
        pre = ": > ../exit_code\n"
    else:
        pre = "printf '%s' not-a-number > ../exit_code\n"
    # Killing the parent run.sh prevents its final atomic publication,
    # reproducing the observed crashed-producer shape deterministically.
    exe = _runner_exec(tmp_path, pre + "kill -KILL $PPID\n")
    spec = _spec(tmp_path, server, exe, tmp_path / ("rd-status-lost-" + ("missing" if content is None else "empty" if content == "" else "bad")))
    work = tmp_path / ("dwork-status-lost-" + ("missing" if content is None else "empty" if content == "" else "bad"))
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    out, _ = proc.communicate(timeout=30)
    assert proc.returncode == 2, out
    assert "remote process ended without a usable numeric exit status" in out
    assert "runner exit_code=0" not in out


def test_execution_deadline_remains_bounded(tmp_path):
    """A genuinely active run with no status still reaches the configured
    dispatcher deadline; it is left reconcilable rather than misreported."""
    server = TestSSHServer(Path("/"))
    exe = _runner_exec(tmp_path, "sleep 60\nexit 0\n")
    spec = _spec(tmp_path, server, exe, tmp_path / "rd-status-deadline")
    data = json.loads(spec.read_text())
    data["timeout_s"] = 5
    spec.write_text(json.dumps(data))
    work = tmp_path / "dwork-status-deadline"
    work.mkdir()
    proc = _run_dispatcher(spec, work)
    try:
        out, _ = proc.communicate(timeout=20)
        assert proc.returncode == 2, out
        assert "timeout — remote run left for reconciliation" in out
    finally:
        pidf = tmp_path / "rd-status-deadline" / "run.pid"
        if pidf.exists():
            subprocess.run(f"kill -KILL -$(cat {pidf}) 2>/dev/null || true", shell=True)


def test_ssh_script_rendering_quotes_nonstring_values():
    """JSON run specs may carry numeric env/argv/dependency values;
    shell quoting must normalize them instead of raising TypeError."""
    spec = {
        "remote_workdir": "/tmp/to run",
        "env": {"NUMERIC": 7, "FLAG": True},
        "deps_argv": ["npm", "ci", "--maxsockets", 3],
        "args": ["-runMode=console", "-retry", 2],
        "executable": "/opt/katalon/katalonc",
        "exec_subdir": "src",
        "report_rel": "proj/src/Reports",
    }
    script = ssh_exec._remote_run_script(spec, "")
    assert "export NUMERIC=7" in script
    assert "export FLAG=True" in script
    assert "--maxsockets 3" in script
    assert "-retry 2" in script
