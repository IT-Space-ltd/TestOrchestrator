"""Target-side runner readiness checks (§2.6.0-3) for Node browser
runtimes (Playwright Test / Cypress).

'Check runner readiness' submits a tiny probe build on the target's
OWN builder — same account, same workspace path, same transport as a
real run. The staged source is only probe scripts; the probe never
installs software (npx --no-install) and never runs the test suite.

Outcome surfaces through the RuntimeConnection's last_diagnostic /
last_check_at fields: pending submissions are recorded there as
{"_probe": {...}} and reconciled on the next poll — durable across
restarts without a separate store. Credentials never appear in the
probe spec, log, or report.
"""
import json
import time
import uuid
from pathlib import Path

from .adapters import nodefw, pytestfw, robotfw
from .adapters.buildbot import BuildbotAdapter
from . import buildbot_cfg
from .extensions import db

PROBE_TXT = 'probe.txt'
WORKSPACE_NOT_WRITABLE = 'workspace not writable for the run account'


def _rid(runtime) -> str:
    return f"rdy-{runtime.id}-{uuid.uuid4().hex[:8]}"


def pending(runtime) -> dict:
    try:
        d = json.loads(runtime.last_diagnostic or "{}")
        return d.get("_probe") or {}
    except (ValueError, TypeError):
        return {}


def _probe_scripts(runtime, kind, kfw, app_url):
    if kfw:
        from .adapters import kre as kre_adapter
        return kre_adapter.probe_scripts(
            app_url.strip(),
            helper_dir=buildbot_cfg.kre_cred_helper_source().parent)
    if kind == pytestfw.KIND:
        return pytestfw.probe_scripts(app_url.strip())
    if kind == "behave":
        from .adapters import behavefw
        return behavefw.probe_scripts(app_url.strip())
    if kind == "gtest":
        from .adapters import gtestfw
        return gtestfw.probe_scripts(app_url.strip())
    if kind == "postman":
        from .adapters import postmanfw
        return postmanfw.probe_scripts(app_url.strip())
    if kind == "bruno":
        from .adapters import brunofw
        return brunofw.probe_scripts(app_url.strip())
    if kind == robotfw.KIND:
        return robotfw.probe_scripts(app_url.strip())
    return nodefw.probe_scripts(
        kind, app_url.strip(),
        exe=(runtime.executable_path or "").strip())


def _probe_env(runtime, kfw, pyfw, required_libs):
    env = {}
    if pyfw:
        env["PYBIN"] = (runtime.executable_path or "").strip()
        env["REQUIRED_LIBS"] = (required_libs or "").strip()
    if not kfw:
        return env
    env["KREBIN"] = (runtime.executable_path or "").strip()
    # Licensing-mode awareness: the probe reports the actual execution
    # identity + offline provisioning state — never attempts activation.
    env["TO_LIC_MODE"] = (
        getattr(runtime, "licensing_mode", "") or "online")
    license_refs = (getattr(runtime, "license_ref_names", None)
                    and runtime.license_ref_names()) or []
    if license_refs:
        env["TO_LIC_EXPECT"] = str(len(license_refs))
    return env


def _ssh_probe_spec(rid, runner, runtime, probe_env):
    buildbot_cfg.materialize_ssh_key(runner)

    class _Ex:  # write_ssh_run_spec only reads .id/.snapshot
        id = rid

        @staticmethod
        def snapshot():
            return {}

    spec_file = buildbot_cfg.write_ssh_run_spec(
        _Ex(), runner, runtime, ["probe.sh"], executable="sh",
        source_tar=str(buildbot_cfg.staging_dir() / f"{rid}.tar"),
        execution_id=rid,
        extra=dict(
            {"exec_subdir": "src",
             "report_rel": "proj/src/Reports",
             **({"env": probe_env} if probe_env else {})},
            **({"path_prefix": str(Path(runtime.executable_path).parent)}
               if runtime.executable_path
               and Path(runtime.executable_path).is_absolute()
               else {})))
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        None, python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / "to_ssh_exec.py"),
        spec_file=str(spec_file))


def _local_probe_spec(runner, kind, kfw, pyfw, probe_env):
    if kfw:
        from .adapters import kre as kre_adapter
        argv = kre_adapter.probe_argv(runner.os_arch)
    elif pyfw:
        argv = robotfw.probe_argv(runner.os_arch)
    elif kind == "gtest":
        from .adapters import gtestfw
        argv = gtestfw.probe_argv(runner.os_arch)
    elif kind == "postman":
        from .adapters import postmanfw
        argv = postmanfw.probe_argv(runner.os_arch)
    elif kind == "bruno":
        from .adapters import brunofw
        argv = brunofw.probe_argv(runner.os_arch)
    else:
        argv = nodefw.probe_argv(runner.os_arch)
    spec = {"executable": argv[0], "args": argv[1:],
            "exec_workdir": "build/src",
            "report_src": "src/Reports",
            "posix": not (runner.os_arch or "").lower().startswith("win")}
    if probe_env:
        spec["env"] = probe_env
    return spec


def submit(runtime, app_url: str = "",
           required_libs: str = "", *, commit: bool = True) -> tuple:
    """Stage + submit the probe. Returns (ok, message)."""
    original_kind = runtime.runtime_kind or "kre"
    kfw = original_kind == "kre"
    pyfw = original_kind in (robotfw.KIND, pytestfw.KIND, "behave")
    gtw = original_kind == "gtest"
    shfw = original_kind in ("postman", "bruno")   # POSIX script probes
    kind = original_kind if kfw or pyfw or gtw or shfw \
        or original_kind in nodefw.KINDS else "playwright"
    runner = runtime.runner
    rid = _rid(runtime)
    scripts = _probe_scripts(runtime, kind, kfw, app_url)
    buildbot_cfg.stage_probe_source(rid, scripts)
    probe_env = _probe_env(runtime, kfw, pyfw, required_libs)
    adapter = BuildbotAdapter.from_settings()
    try:
        if runner.target_type == "ssh":
            spec = _ssh_probe_spec(rid, runner, runtime, probe_env)
        else:
            spec = _local_probe_spec(runner, kind, kfw, pyfw, probe_env)
        builder = buildbot_cfg.builder_for(runner)
        brid = adapter.submit(
            builder, rid,
            {"exec_spec": BuildbotAdapter.encode_props(spec),
             # Buildbot may collapse queued requests only within this
             # logical runtime scope; probes for distinct runtimes are
             # independent measurements and must never supersede one
             # another merely because they share a builder.
             "to_probe_runtime_id": str(runtime.id)})
    except Exception as exc:
        return False, f"readiness submission failed: {exc}"
    runtime.last_diagnostic = json.dumps(
        {"_probe": {"rid": rid, "brid": int(brid), "kind": kind,
                    "transport": runner.target_type or "",
                    "at": time.time()}})
    if original_kind != "kre":
        runtime.readiness_state = "checking"
    from .execution import utcnow
    runtime.last_check_at = utcnow()
    if commit:
        db.session.commit()
    return True, rid


def _python_probe_summary(probe, kind):
    problems = []
    if probe.get("python", "missing").startswith("missing"):
        problems.append("configured Python interpreter not "
                        "runnable by this account")
    package = {"robot": "robotframework",
               "pytest": "pytest", "behave": "behave"}[kind]
    if probe.get(kind, "missing").startswith("missing"):
        problems.append(f"{kind} not importable — install "
                        f"{package} in the configured interpreter")
    for key, value in probe.items():
        if key.startswith("lib_") and value == "MISSING":
            problems.append(f"required library {key[4:]} not importable")
    if probe.get("workspace_write") not in (None, "ok"):
        problems.append(WORKSPACE_NOT_WRITABLE)
    if probe.get("app_url", "").startswith("UNREACHABLE"):
        problems.append("target cannot reach the application URL")
    versions = ", ".join(
        f"{key}={value}" for key, value in probe.items()
        if key in ("python", kind) and not value.startswith("missing"))
    return problems, versions


def _kre_probe_summary(probe):
    problems = []
    if probe.get("kre", "missing").startswith("missing"):
        problems.append("KRE executable not found/runnable at "
                        "the configured executable_path on the target")
    if probe.get("helper_exec") == "FAILED":
        problems.append("staged credential launcher cannot run "
                        "under the target-native shell (sh / powershell)")
    if probe.get("workspace_write") not in (None, "ok"):
        problems.append(WORKSPACE_NOT_WRITABLE)
    if probe.get("app_url", "").startswith("UNREACHABLE"):
        problems.append("target cannot reach the application URL")
    # Offline licensing: report provisioning state under the ACTUAL
    # execution account — file presence only; KRE's own acceptance can
    # only be proven by a real run (and the probe never activates).
    if probe.get("licensing_mode") == "offline":
        try:
            license_count = int(probe.get("license_files") or 0)
        except ValueError:
            license_count = 0
        license_dir = probe.get("license_dir", "")
        if license_dir.startswith("missing") or license_count == 0:
            problems.append(
                "offline licensing: no .lic files under the execution "
                "account's ~/.katalon/license — provision managed "
                "licenses (license-kind secrets) or place operator "
                "files on the target")
    versions = ", ".join(
        f"{key}={value}" for key, value in probe.items()
        if key in ("kre", "krever", "helper_launcher", "licensing_mode",
                   "exec_user", "license_dir", "license_files")
        and not value.startswith("missing")
        and not value.startswith("unprobeable"))
    return problems, versions


def _gtest_probe_summary(probe):
    problems = []
    if not any(probe.get(f"tool_{tool}") == "present"
               for tool in ("c++", "g++", "clang++")):
        problems.append("no C++ toolchain on this target "
                        "(g++/clang++ absent)")
    if probe.get("workspace_write") not in (None, "ok"):
        problems.append(WORKSPACE_NOT_WRITABLE)
    versions = ", ".join(
        f"{key[5:]}={value}" for key, value in probe.items()
        if key.startswith("tool_") and value == "present")
    return problems, versions


def _node_tool_problems(probe, kind):
    problems = []
    if probe.get("node", "missing") == "missing":
        problems.append("Node.js not on PATH for this account")
    if probe.get("npx", "missing") == "missing":
        problems.append("npx not on PATH for this account")
    if probe.get(kind, "missing").startswith("missing") and \
            probe.get("npm", "missing") == "missing":
        problems.append(f"{kind} not resolvable and npm absent — "
                        "install Node.js+npm on the target")
    invocation = probe.get("exec_invocation", "")
    if invocation.startswith("incompatible"):
        problems.append("configured executable cannot run the "
                        "npx-style invocation dispatch uses — " +
                        invocation.split("—", 1)[-1].strip()[:160])
    return problems


def _browser_runtime_problems(probe, kind):
    problems = []
    if kind == "cypress":
        binary = probe.get("cypress_binary", "")
        if binary and not binary.startswith("ok") and \
                not binary.startswith("unverified"):
            problems.append("Cypress binary not available to the worker "
                            "account")
    if kind == "playwright":
        browser = probe.get("playwright_browser", "")
        if browser.startswith("missing-or-incompatible"):
            detail = browser.split("(", 1)[-1].rstrip(")")
            problems.append("playwright browser required by the "
                            "configured execution is missing or "
                            "incompatible — " + detail)
    return problems


def _node_probe_summary(probe, kind):
    problems = _node_tool_problems(probe, kind)
    problems.extend(_browser_runtime_problems(probe, kind))
    if probe.get("workspace_write") not in (None, "ok"):
        problems.append(WORKSPACE_NOT_WRITABLE)
    if probe.get("app_url", "").startswith("UNREACHABLE"):
        problems.append("target/browser cannot reach the application URL")
    versions = ", ".join(
        f"{key}={value}" for key, value in probe.items()
        if key in ("node", "npx", kind, "playwright_browser",
                   "cypress_binary")
        and not value.startswith("missing"))
    return problems, versions


def _summarize(probe: dict, kind: str) -> str:
    if kind in (robotfw.KIND, pytestfw.KIND, "behave"):
        problems, versions = _python_probe_summary(probe, kind)
    elif kind == "kre":
        problems, versions = _kre_probe_summary(probe)
    elif kind == "gtest":
        problems, versions = _gtest_probe_summary(probe)
    else:
        problems, versions = _node_probe_summary(probe, kind)
    verdict = "ready" if not problems else "not ready"
    parts = [f"{kind} readiness: {verdict}"]
    if versions:
        parts.append(versions)
    if problems:
        parts.append("; ".join(problems))
    return " — ".join(parts)



def rt_is_framework(runtime) -> bool:
    return (runtime.runtime_kind or "kre") != "kre"


def _settle_inconclusive_probe(runtime, pend) -> None:
    # Inconclusive — the probe never executed. Settlement must not
    # strand the runtime in 'checking' forever: consume the pending
    # record, return readiness to a resubmittable non-condemning
    # state and say why. Nothing was measured, so no negative
    # classification is authorized; a replacement probe settles
    # independently (pending() only ever tracks the latest brid,
    # so an older late-completing build cannot overwrite it).
    runtime.last_diagnostic = (
        f"{pend['kind']} readiness: probe build superseded or "
        "cancelled before execution — nothing was measured; "
        "re-probe to check this target")
    if rt_is_framework(runtime) and \
            runtime.readiness_state == "checking":
        runtime.readiness_state = "not-checked"
    db.session.commit()
    buildbot_cfg.clear_staging(pend["rid"])


def _probe_log_text(adapter, pend) -> str:
    text = ""
    try:
        builds = adapter.builds_for_request(str(pend["brid"]))
        if builds:
            text += adapter.run_log(builds[0]["buildid"]) or ""
    except Exception:
        pass
    return text


def _pull_probe_marker_text(pend, text):
    # DirectoryUpload lands Reports/ contents at the artifact root —
    # same convention as run collection (probe.txt is the marker log).
    # artifact_dir() resolves attempt-<N>/ stamping (retry-safe).
    pulled = False
    adir = buildbot_cfg.artifact_dir(pend["rid"])
    for probe_txt in (
            adir / PROBE_TXT,
            adir / "Reports" / PROBE_TXT,
            adir / "src" / "Reports" / PROBE_TXT,
            # agentless SSH collection preserves the remote tree
            adir / "proj" / "src" / "Reports" / PROBE_TXT):
        try:
            if probe_txt.is_file():
                text += "\n" + probe_txt.read_text(errors="replace")
                pulled = True
                break
        except OSError:
            pass
    return text, pulled


def _apply_probe_result(runtime, pend, probe) -> None:
    if not probe.get("done"):
        runtime.last_diagnostic = (
            f"{pend['kind']} readiness: probe finished but produced "
            "no markers — inspect the build log")
        if (runtime.runtime_kind or "kre") != "kre":
            runtime.readiness_state = "target-unavailable"
        return
    runtime.last_diagnostic = _summarize(probe, pend["kind"])
    runtime.probe_json = json.dumps(
        dict(probe))
    # Structured state (M16): toolchain probe pass = ready for
    # discovery; project-dependent validation is a separate step
    # at collection/dispatch time. A fresh probe result revokes
    # previously stamped per-project execution evidence — it was
    # recorded against the prior toolchain.
    if (runtime.runtime_kind or "kre") != "kre":
        from . import execution_readiness
        execution_readiness.clear_evidence(runtime)
        runtime.readiness_state = (
            "ready-discovery"
            if "readiness: ready" in runtime.last_diagnostic
            else "missing-dependency")


def poll(runtime) -> bool:
    """Reconcile a pending probe. Returns True when a result landed."""
    pend = pending(runtime)
    if not pend:
        return False
    adapter = BuildbotAdapter.from_settings()
    try:
        br = adapter.buildrequest(str(pend["brid"]))
    except Exception:
        return False
    if not br.get("complete"):
        return False
    # Buildbot results: SUCCESS=0 WARNINGS=1 FAILURE=2 SKIPPED=3
    # EXCEPTION=4 RETRY=5 CANCELLED=6. Results >= SKIPPED mean the probe
    # never executed authoritatively — typically superseded/collapsed
    # when a newer probe for the same runtime was submitted before a
    # worker picked the older one up (observed live: re-probe rounds
    # mass-skipped the backlog; the skips were consumed as "finished
    # with no markers" and misclassified healthy targets as
    # target-unavailable). An inconclusive build authorizes nothing:
    # keep the pending record so a later settlement or re-probe
    # reconciles, and leave readiness untouched.
    if br.get("results") is not None and br.get("results", 0) >= 3:
        _settle_inconclusive_probe(runtime, pend)
        return True
    # Collect markers: step log over the API + the uploaded probe.txt.
    text = _probe_log_text(adapter, pend)
    text, pulled = _pull_probe_marker_text(pend, text)
    probe = nodefw.parse_probe(text)
    # For SSH targets the probe file itself arrived over SFTP —
    # retrieving it is the SFTP verification.
    if pulled and pend.get("transport") == "ssh":
        probe["sftp"] = "ok (artifact retrieved over SFTP)"
    _apply_probe_result(runtime, pend, probe)
    from .execution import utcnow
    runtime.last_check_at = utcnow()
    db.session.commit()
    buildbot_cfg.clear_staging(pend["rid"])
    return True


def poll_all_pending() -> int:
    """Called on infrastructure/run-form renders — cheap no-op when
    nothing is pending."""
    from .execution import RuntimeConnection
    done = 0
    for rt in RuntimeConnection.query.all():
        if pending(rt) and poll(rt):
            done += 1
    return done
