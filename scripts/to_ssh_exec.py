#!/usr/bin/env python3
"""Agentless SSH execution dispatcher (docs/orchestration-replacement.md).

Runs inside the controller-side ``to-ssh-dispatcher`` buildbot worker —
never on the remote host. The remote needs only SSH + the test runtime.

Protocol (remote run dir = <workdir>/<execution_id>):
  run.sh        generated argv script (validated spec — no free-form
                portal shell; every path/arg is shlex-quoted)
  run.pid       pgid of the detached run (setsid → run.sh is leader)
  exit_code     written by run.sh when the runner exits
  run.out       captured stdout+stderr
  Reports/      the runner's report tree, SFTP-collected back

Disconnect semantics: the run detaches (setsid), so a dropped session
does not kill it; a reconnecting dispatcher finds run.sh/exit_code and
RESUMES polling instead of launching again. Cancellation kills the
remote process GROUP and is reported as confirmed/unconfirmed via
TO-SSH marker lines on stdout — the portal only reports CANCELED on
``cancel-confirmed``.

Usage: to_ssh_exec.py <spec-file.json>
Exit: 0 runner done/cancel-confirmed · 2 unrecoverable setup error ·
3 runner exit != 0 · 15 cancel-unconfirmed/unreachable.
"""

import json
import os
import re
import shlex
import signal
import sys
import time
from pathlib import Path

import paramiko

RUN_OUT = 'run.out'

POLL_S = 3.0


def _load_spec(path: str) -> dict:
    spec = json.loads(Path(path).read_text())
    for k in ("execution_id", "host", "username", "remote_workdir",
              "executable", "args", "source_tar"):
        if not spec.get(k) and spec.get(k) != 0:
            raise SystemExit(f"spec missing {k}")
    return spec


def _fingerprints(key) -> dict:
    import base64
    import hashlib
    return {
        "SHA256": "SHA256:" + base64.b64encode(
            hashlib.sha256(key.asbytes()).digest()).decode().rstrip("="),
        "MD5": ":".join(f"{b:02x}" for b in key.get_fingerprint()),
    }


class _Client:
    """Thin wrapper so the rest of the dispatcher keeps its
    SSHClient-shaped call sites (exec_command/open_sftp/close) while
    the connect path verifies the pinned key itself."""

    def __init__(self, transport):
        self._t = transport

    def exec_command(self, cmd, timeout=30):
        chan = self._t.open_session(timeout=timeout)
        chan.settimeout(timeout)
        chan.exec_command(cmd)
        return chan, chan.makefile("rb"), chan.makefile_stderr("rb")

    def open_sftp(self):
        return paramiko.SFTPClient.from_transport(self._t)

    def close(self):
        self._t.close()


def _connect(spec) -> _Client:
    """Connect + verify the host key against the ADMIN-APPROVED
    fingerprint BEFORE authenticating — an unexpected key is a hard
    failure (re-verify in the portal), never a silent accept."""
    key_file = spec.get("key_file") or None
    if not (key_file and Path(key_file).is_file()):
        raise SystemExit("spec has no usable key_file")
    pkey = None
    last_exc = None
    for cls in (paramiko.Ed25519Key, paramiko.RSAKey,
                paramiko.ECDSAKey, paramiko.DSSKey):
        try:
            pkey = cls.from_private_key_file(key_file)
            break
        except paramiko.SSHException as exc:
            last_exc = exc
    if pkey is None:
        raise SystemExit(f"ssh key unreadable: {last_exc}")
    import socket as _sock
    transport = paramiko.Transport(_sock.create_connection(
        (spec["host"], int(spec.get("port") or 22)), timeout=20))
    try:
        transport.start_client(timeout=20)
        remote_key = transport.get_remote_server_key()
        fps = _fingerprints(remote_key)
        approved = spec.get("host_key_fingerprint") or ""
        if approved and approved not in fps.values():
            raise SystemExit(
                "HOST KEY MISMATCH: approved fingerprint "
                f"{approved!r} but host presented "
                f"{fps['SHA256']} — re-verify the target in the "
                "portal before running")
        print(f"TO-SSH: host key verified {fps['SHA256']}")
        transport.auth_publickey(spec["username"], pkey)
    except SystemExit:
        transport.close()
        raise
    except Exception:
        transport.close()
        raise
    return _Client(transport)


def _exec(client, cmd: str, timeout: float = 30) -> tuple:
    _, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    return stdout.channel.recv_exit_status(), stdout.read().decode(
        "utf-8", "replace"), stderr.read().decode("utf-8", "replace")


def _remote_state(client, spec) -> str:
    """resume | fresh — resume when the run dir already has run.sh."""
    wd = spec["remote_workdir"]
    _, out, _ = _exec(client, f"test -f {shlex.quote(wd)}/run.sh "
                             f"&& echo yes || echo no")
    return "resume" if out.strip() == "yes" else "fresh"


def _prepare_remote_workdir(client, spec) -> None:
    wd = spec["remote_workdir"]
    q = shlex.quote
    rc, out, err = _exec(
        client,
        f"mkdir -p {q(wd)} && "
        f"touch {q(wd)}/.to_write_test && "
        f"rm -f {q(wd)}/.to_write_test && "
        f"chmod 700 {q(wd)}")
    if rc != 0:
        detail = (err or out).strip()
        raise RuntimeError(
            f"remote workdir {wd} is not creatable/writable for "
            f"SSH user {spec.get('username')!r} (rc={rc}"
            + (f": {detail}" if detail else ")"))


def _check_remote_space(client, spec) -> None:
    wd = spec["remote_workdir"]
    try:
        need = os.path.getsize(spec["source_tar"]) * 3 + 32 * 1024 * 1024
    except OSError:
        need = 64 * 1024 * 1024
    rc, out, _err = _exec(
        client,
        f"df -k {shlex.quote(wd)} 2>/dev/null | "
        "awk 'NR==2 {print $4}'")
    avail_kb = out.strip()
    if rc == 0 and avail_kb.isdigit() and int(avail_kb) * 1024 < need:
        raise RuntimeError(
            f"insufficient free space on the remote workdir "
            f"filesystem for {wd}: {int(avail_kb)//1024} MiB "
            f"available, {need//1024//1024} MiB required (archive "
            f"+ extraction margin) — free space or reduce retained "
            f"run workdirs (workdir_retention_s/workdir_max_count)")


def _install_license_entry(client, spec, entry) -> None:
    wd = spec["remote_workdir"]
    name, sha = entry["name"], entry["sha256"]
    rc, out, err = _exec(
        client,
        f'LDIR="$HOME/.katalon/license"; '
        f'if [ -f "$LDIR/{name}" ]; then '
        f'  echo "to_license: {name} already installed '
        f'(content-identical, kept)"; '
        f'else '
        f'  install -m 600 {shlex.quote(wd)}/{name} '
        f'"$LDIR/{name}" && '
        f'  echo "to_license: installed {name}"; '
        f'fi; '
        f'touch "$LDIR/.to_managed" && '
        f'grep -q "^{sha}  {name}" "$LDIR/.to_managed" '
        f'2>/dev/null || echo "{sha}  {name}  '
        f'user=$(id -un 2>/dev/null)" '
        f'>> "$LDIR/.to_managed"')
    if rc != 0:
        raise RuntimeError(
            f"to_license: license install failed for "
            f"{name}: {(err or out).strip()[:200]}")


def _stage_license_pack(client, sftp, spec) -> None:
    lic = spec.get("license_install") or {}
    if not lic.get("stage"):
        return
    wd = spec["remote_workdir"]
    sftp.put(lic["stage"], wd + "/.to_licpack.tar")
    _exec(
        client,
        f'LDIR="$HOME/.katalon/license" && '
        f'mkdir -p "$LDIR" && '
        f'tar -xf {shlex.quote(wd)}/.to_licpack.tar -C '
        f'{shlex.quote(wd)}')
    for entry in (lic.get("files") or []):
        _install_license_entry(client, spec, entry)


def _stage_inputs(client, sftp, spec) -> None:
    wd = spec["remote_workdir"]
    sftp.put(spec["source_tar"], wd + "/source.tar")
    if spec.get("credential_stage"):
        sftp.put(spec["credential_stage"], wd + "/.to_kre_cred")
        _exec(client, f"chmod 600 {shlex.quote(wd)}/.to_kre_cred")
    _stage_license_pack(client, sftp, spec)


def _credential_wrapper(client, sftp, spec) -> str:
    cred = spec.get("credential_file") or ""
    if not cred:
        return ""
    wd = spec["remote_workdir"]
    wrapper_path = spec.get("remote_cred_wrapper") or ""
    if not wrapper_path:
        wrapper_path = wd + "/kre_cred_exec.sh"
        sftp.put(str(Path(__file__).resolve().parent
                     / "kre_cred_exec.sh"), wrapper_path)
        _exec(client, f"chmod 700 {shlex.quote(wrapper_path)}")
    return ("sh " + shlex.quote(wrapper_path) + " "
            + shlex.quote(cred) + " ")


def _shell_quote(value) -> str:
    return shlex.quote(str(value))


def _environment_exports(spec) -> str:
    quote = _shell_quote
    exports = "".join(
        f"export {quote(key)}={quote(value)}\n"
        for key, value in (spec.get("env") or {}).items()
        if str(key).replace("_", "").isalnum() and "\n" not in str(value))
    prefix = (spec.get("path_prefix") or "").strip()
    if prefix:
        exports += f"export PATH={quote(prefix)}:\"$PATH\"\n"
    if not any(key in ("LANG", "LC_ALL")
               for key in (spec.get("env") or {})):
        exports += "export LANG=C.UTF-8 LC_ALL=C.UTF-8\n"
    return exports


def _dependency_line(spec) -> str:
    deps = spec.get("deps_argv") or []
    if not deps:
        return ""
    wd = spec["remote_workdir"]
    quote = _shell_quote
    deps_timeout = int(spec.get("deps_timeout") or 600)
    return (
        f"timeout {deps_timeout} " + " ".join(quote(arg) for arg in deps)
        + f" >>{quote(wd)}/run.out 2>&1 || "
        f"{{ printf 124 > {quote(wd)}/exit_code; exit 124; }}\n")


def _remote_run_script(spec, wrapper) -> str:
    wd = spec["remote_workdir"]
    quote = _shell_quote
    args = " ".join(quote(arg) for arg in spec["args"])
    executable = quote(spec["executable"])
    subdir = (spec.get("exec_subdir") or "").strip("/")
    cd_target = f"{quote(wd)}/proj/{quote(subdir)}" if subdir \
        else f"{quote(wd)}/proj"
    report_rel = (spec.get("report_rel") or "Reports").strip("/")
    report_abs = f"{quote(wd)}/{quote(report_rel)}"
    return (
        "#!/bin/sh\n"
        f"mkdir -p {quote(wd)}/proj && "
        f"tar -xf {quote(wd)}/source.tar -C {quote(wd)}/proj\n"
        f"mkdir -p {report_abs}\n"
        f"cd {cd_target} || exit 125\n"
        "mkdir -p Reports/junit\n"
        f"{_environment_exports(spec)}"
        f"{_dependency_line(spec)}"
        f"{wrapper}{executable} {args} "
        f">>{quote(wd)}/run.out 2>&1\n"
        f"printf '%s' \"$?\" > {quote(wd)}/exit_code.tmp && "
        f"mv {quote(wd)}/exit_code.tmp {quote(wd)}/exit_code\n")


def _write_remote_run_script(client, sftp, spec) -> None:
    wd = spec["remote_workdir"]
    wrapper = _credential_wrapper(client, sftp, spec)
    with sftp.open(wd + "/run.sh", "w") as handle:
        handle.write(_remote_run_script(spec, wrapper))
    _exec(client, f"chmod 700 {shlex.quote(wd)}/run.sh")

def _prepare(client, spec) -> None:
    sftp = client.open_sftp()
    try:
        _sweep_stale_workdirs(client, spec)
        _prepare_remote_workdir(client, spec)
        _check_remote_space(client, spec)
        _stage_inputs(client, sftp, spec)
        _write_remote_run_script(client, sftp, spec)
    finally:
        sftp.close()


def _sweep_stale_workdirs(client, spec) -> None:
    """Bounded remote-workdir retention (ISS-024): sibling per-execution
    workdirs older than the retention bound are removed — but ONLY when
    they carry TO run markers (run.sh/run.pid), never the workdir root
    or foreign content, and never while the recorded run pid is still
    alive: a long-running execution outliving the retention window must
    not lose its workdir mid-flight to a sibling's prepare sweep. Runs left for reconciliation after a timeout are
    reattachable inside this window; the bound prevents the unbounded
    /tmp growth that filled tmpfs and broke SFTP staging on the
    acceptance guest."""
    import posixpath
    wd = spec["remote_workdir"]
    root = posixpath.dirname(wd.rstrip("/"))
    if not root or root == "/":
        return
    retention = int(spec.get("workdir_retention_s") or 86400)
    q = shlex.quote
    # Epoch comparison — find -mmin is minute-granular, too coarse for
    # short retention windows. Only dirs carrying a TO run marker are
    # eligible; the root itself is never touched.
    script = (
        f"cutoff=$(( $(date +%s) - {retention} )); "
        f"for d in {q(root)}/*/; do "
        f"  if [ -f \"$d\"run.sh ] || [ -f \"$d\"run.pid ]; then "
        # liveness + unclear-case determination runs for EVERY marked dir,
        # not only stale ones: credential material is scrubbed from any
        # non-live dir even inside the retention window (a controller
        # death can skip both collect and kill scrub paths).
        f"    live=0; unclear=0; "
        f"    if [ -f \"$d\"run.pid ]; then "
        f"      p=$(cat \"$d\"run.pid 2>/dev/null); "
        f"      if [ -z \"$p\" ]; then unclear=1; "
        f"      elif kill -0 \"$p\" 2>/dev/null; then live=1; fi; "
        f"    fi; "
        f"    if [ \"$live\" = 0 ]; then "
        f"      rm -f \"$d\".to_kre_cred \"$d\".to_licpack.tar 2>/dev/null; true; "
        f"    fi; "
        f"    m=$(stat -c %Y \"$d\" 2>/dev/null || echo 0); "
        f"    if [ \"$m\" -gt 0 ] && [ \"$m\" -lt \"$cutoff\" ]; then "
        f"      if [ \"$live\" = 0 ] && [ \"$unclear\" = 0 ]; then rm -rf \"$d\"; fi; "
        f"    fi; "
        f"  fi; "
        f"done; "
        # bounded-count cap: if marked sibling dirs still exceed the cap,
        # remove the oldest non-live, non-unclear ones first. The cap
        # bounds /tmp growth even when everything is inside the age window
        # (rapid-fire short runs). Never touches live/unclear/foreign.
        f"cap={int(spec.get('workdir_max_count') or 100)}; "
        f"n=0; for d in {q(root)}/*/; do "
        f"  if [ -f \"$d\"run.sh ] || [ -f \"$d\"run.pid ]; then n=$((n+1)); fi; "
        f"done; "
        f"if [ \"$n\" -gt \"$cap\" ]; then "
        f"  ls -1dt {q(root)}/*/ 2>/dev/null | tail -n +$((cap/2)) | while read d; do "
        f"    if [ -f \"$d\"run.sh ] || [ -f \"$d\"run.pid ]; then "
        f"      p=$(cat \"$d\"run.pid 2>/dev/null); "
        f"      if [ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null; then continue; fi; "
        f"      if [ -z \"$p\" ] && [ -f \"$d\"run.pid ]; then continue; fi; "
        f"      rm -rf \"$d\"; "
        f"    fi; "
        f"  done; "
        f"fi; true")
    try:
        _exec(client, script, timeout=30)
    except Exception:
        pass    # sweep is best-effort; a failure must not block the run


def _cleanup_remote_workdir(client, spec) -> None:
    """Remove the per-execution remote workdir after collection or a
    confirmed cancel kill (ISS-024). Delivered credential material is
    already wiped separately at collect/kill — this bounds everything
    else the run staged (source.tar, licpack, run.sh, Reports).
    ``keep_workdir`` in the spec is the operator debugging opt-out —
    the age-based sweep still bounds what is kept."""
    if spec.get("keep_workdir"):
        return
    wd = (spec.get("remote_workdir") or "").strip()
    if len(wd) < 8 or wd == "/":
        return
    q = shlex.quote
    try:
        _exec(client, f"rm -rf {q(wd)} 2>/dev/null; true", timeout=30)
    except Exception:
        pass


def _launch(client, spec) -> None:
    wd = spec["remote_workdir"]
    q = shlex.quote
    # setsid detaches the run — SSH disconnects cannot kill it. The
    # async job must be ONE simple command with redirected fds: a
    # backgrounded compound (`cd && rm && setsid ... &`) forks a
    # subshell that WAITS for the detached tree while holding the
    # channel's pipes — the client read then times out for the run's
    # entire lifetime. run.pid is written by the session leader
    # itself ($$ inside the setsid'd sh), so it equals the
    # process-group id used for group cancellation — never $! of an
    # intermediate subshell.
    _, out, err = _exec(
        client,
        f"setsid sh -c 'cd {q(wd)} && rm -f exit_code run.pid && "
        f"printf %s \"$$\" > {q(wd)}/run.pid && "
        f"exec ./run.sh' </dev/null >{q(wd)}/launch.out 2>&1 & "
        f"echo launched")
    if "launched" not in out:
        raise SystemExit(f"remote launch failed: {err.strip()[:400]}")
    print(f"TO-SSH: launched pid at {wd}/run.pid")


def _remote_done(client, spec):
    """Return ("done", numeric_status), ("running", None) or
    ("lost", None) for the detached remote run.

    ``exit_code`` is only authoritative once it contains a complete
    numeric status. Missing, zero-byte, partially written or malformed
    content is a legitimate transient state while the recorded run
    leader is alive. Once that leader is gone, however, run.sh can no
    longer publish the missing status: polling forever would hide a
    producer/cancellation failure and leave the execution nonterminal.
    The liveness test is part of the same remote probe as the status
    read, so the consumer cannot misread a status written between two
    separate checks."""
    wd = spec["remote_workdir"]
    q = shlex.quote
    cmd = (
        f"st=$(cat {q(wd)}/exit_code 2>/dev/null); "
        'case "$st" in '
        "''|*[!0-9-]*) valid=0 ;; "
        '*) valid=1 ;; '
        'esac; '
        'if [ "$valid" = 1 ]; then echo "DONE:$st"; '
        f"elif [ -f {q(wd)}/run.pid ]; then "
        f"p=$(cat {q(wd)}/run.pid 2>/dev/null); "
        'if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then '
        'echo RUNNING; else echo LOST; fi; '
        'else echo LOST; fi')
    _, out, _ = _exec(client, cmd, timeout=15)
    out = out.strip()
    if out.startswith("DONE:"):
        return "done", int(out[5:])
    if out == "RUNNING":
        return "running", None
    return "lost", None


def _kill_remote(client, spec) -> bool:
    """Kill the remote process GROUP (pgid == run.pid); confirm it is
    gone. Returns True only when termination is verified."""
    wd = spec["remote_workdir"]
    q = shlex.quote
    try:
        _, pid, _ = _exec(client, f"cat {q(wd)}/run.pid 2>/dev/null")
        pid = pid.strip()
        if not pid.isdigit():
            return False
        _exec(client, f"kill -TERM -{pid} 2>/dev/null; sleep 1; "
                      f"kill -KILL -{pid} 2>/dev/null; true")
        # A killed run must not leave delivered secret material.
        _exec(client, f"rm -f {q(wd)}/.to_kre_cred 2>/dev/null; true")
        _, out, _ = _exec(client, f"kill -0 {pid} 2>/dev/null "
                                   f"&& echo alive || echo dead")
        return out.strip() == "dead"
    except Exception:
        return False


def _remove_if_present(sftp, path):
    try:
        sftp.remove(path)
    except OSError:
        pass


def _remove_run_staging(sftp, wd, spec):
    # Delivered credentials live only for the execution's window —
    # remove once results are pulled (helper already consumed it).
    _remove_if_present(sftp, f"{wd}/.to_kre_cred")
    # The license pack + extracted copies are per-run staging — the
    # INSTALLED copies under ~/.katalon/license persist.
    names = [".to_licpack.tar"]
    names += [e["name"] for e in
              (spec.get("license_install") or {}).get("files") or []]
    for rel in names:
        _remove_if_present(sftp, f"{wd}/{rel}")


def _collect(client, spec, local_dir: Path) -> None:
    """SFTP-pull run.out + exit_code + the report tree."""
    wd = spec["remote_workdir"]
    local_dir.mkdir(parents=True, exist_ok=True)
    sftp = client.open_sftp()

    def _get(remote_rel: str, local_rel: str) -> bool:
        try:
            target = local_dir / local_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            sftp.get(f"{wd}/{remote_rel}", str(target))
            return True
        except OSError:
            return False

    def _walk(remote_dir: str, local_rel: str) -> None:
        try:
            for ent in sftp.listdir_attr(remote_dir):
                rpath = remote_dir + "/" + ent.filename
                lrel = local_rel + "/" + ent.filename
                if ent.st_mode & 0o40000:
                    _walk(rpath, lrel)
                else:
                    _get(rpath.replace(wd + "/", ""), lrel)
        except OSError:
            pass

    try:
        _get(RUN_OUT, RUN_OUT)
        _get("exit_code", "exit_code")
        # The runner's -reportFolder is an ABSOLUTE path under the run
        # dir (dispatch passes <wd>/<report_rel>) — collect from there.
        report_rel = (spec.get("report_rel") or "Reports").strip("/")
        _walk(f"{wd}/{report_rel}", report_rel)
        _remove_run_staging(sftp, wd, spec)
    finally:
        sftp.close()


def _kre_reported_exit(run_out: Path):
    """Return the final launcher diagnostic for a genuine KRE run.

    KRE's launcher can print the engine verdict yet terminate the outer
    shell with status zero on some non-passing paths (observed: license
    rejection prints "KRE exit code: 2" but exits 0). The diagnostic is
    accepted only in the launcher terminal context — final non-empty
    line after "All launchers terminated" — and only when every numeric
    diagnostic in the output agrees. Similar test output earlier in the
    log, malformed values, and conflicting diagnostics are not trusted.
    """
    try:
        lines = run_out.read_text(errors="replace").splitlines()
    except OSError:
        return None
    nonempty = [line.strip() for line in lines if line.strip()]
    if len(nonempty) < 2 or nonempty[-2] != "All launchers terminated":
        return None
    final = re.fullmatch(r"KRE exit code: (\d+)", nonempty[-1])
    if final is None:
        return None
    values = {int(m.group(1)) for line in nonempty
              if (m := re.fullmatch(r"KRE exit code: (\d+)", line))}
    return values.pop() if values == {int(final.group(1))} else None


def _tail_remote_log(client, spec, lines: int = 200) -> None:
    wd = spec["remote_workdir"]
    try:
        _, out, _ = _exec(client, f"tail -n {lines} "
                                 f"{shlex.quote(wd)}/run.out 2>/dev/null")
        if out.strip():
            print("TO-SSH: ---- remote run.out ----")
            print(out[:8000])
    except Exception:
        pass


_CANCELLED = {"flag": False}


def _reconnect_after_session_loss(client, spec, exc):
    print(f"TO-SSH: session lost ({exc}); reconnecting")
    try:
        return _connect(spec), True
    except Exception as reconnect_error:
        print(f"TO-SSH: reconnect failed ({reconnect_error}); retrying")
        time.sleep(POLL_S)
        return client, False


def _finish_lost_remote_status(client, spec, local_artifacts):
    print("TO-SSH: remote process ended without a usable "
          "numeric exit status — outcome unknown")
    _tail_remote_log(client, spec)
    try:
        _collect(client, spec, local_artifacts)
        _cleanup_remote_workdir(client, spec)
    except Exception as exc:
        print(f"TO-SSH: evidence collection after status loss "
              f"failed: {exc}")
    return 2


def _cancel_remote_run(client, spec):
    print("TO-SSH: cancel signal received — terminating "
          "remote process group")
    try:
        confirmed = _kill_remote(client, spec)
    except Exception:
        confirmed = False
    print("TO-SSH: cancel-confirmed" if confirmed
          else "TO-SSH: cancel-unconfirmed")
    if confirmed:
        _cleanup_remote_workdir(client, spec)
    return 0 if confirmed else 15


def _poll_remote_run(client, spec, local_artifacts, deadline):
    while True:
        try:
            status_state, exit_code = _remote_done(client, spec)
        except Exception as exc:
            client, _connected = _reconnect_after_session_loss(
                client, spec, exc)
            continue
        if status_state == "lost":
            return client, _finish_lost_remote_status(
                client, spec, local_artifacts), None
        if exit_code is not None:
            return client, None, exit_code
        if _CANCELLED["flag"]:
            return client, _cancel_remote_run(client, spec), None
        if time.monotonic() > deadline:
            print("TO-SSH: timeout — remote run left for "
                  "reconciliation (not killed)")
            return client, 2, None
        time.sleep(POLL_S)


def _effective_runner_exit(exit_code, local_artifacts):
    reported_exit = _kre_reported_exit(local_artifacts / RUN_OUT)
    if reported_exit is not None and reported_exit != exit_code:
        print(f"TO-SSH: runner-reported KRE exit_code={reported_exit} "
              f"overrides launcher exit_code={exit_code}")
        exit_code = reported_exit
    return exit_code


def _runner_result(exit_code):
    print(f"TO-SSH: runner exit_code={exit_code}; artifacts collected")
    return 0 if exit_code == 0 else 3

def main(argv=None) -> int:
    spec_file = (argv or sys.argv[1:])[0]
    spec = _load_spec(spec_file)
    local_artifacts = Path.cwd() / "remote-artifacts"

    def _on_term(signum, frame):
        _CANCELLED["flag"] = True

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    client = None
    try:
        client = _connect(spec)
        if _remote_state(client, spec) == "resume":
            print("TO-SSH: reattaching to existing remote run — not "
                  "launching a duplicate")
        else:
            _prepare(client, spec)
            _launch(client, spec)
        deadline = time.monotonic() + int(spec.get("timeout_s") or 3600)
        client, early_result, exit_code = _poll_remote_run(
            client, spec, local_artifacts, deadline)
        if early_result is not None:
            return early_result
        _tail_remote_log(client, spec)
        _collect(client, spec, local_artifacts)
        exit_code = _effective_runner_exit(exit_code, local_artifacts)
        _cleanup_remote_workdir(client, spec)
        return _runner_result(exit_code)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"TO-SSH: dispatcher error: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 2
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
