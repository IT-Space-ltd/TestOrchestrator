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


def _rid(runtime) -> str:
    return f"rdy-{runtime.id}-{uuid.uuid4().hex[:8]}"


def pending(runtime) -> dict:
    try:
        d = json.loads(runtime.last_diagnostic or "{}")
        return d.get("_probe") or {}
    except (ValueError, TypeError):
        return {}


def submit(runtime, app_url: str = "",
           required_libs: str = "") -> tuple:
    """Stage + submit the probe. Returns (ok, message)."""
    kind = runtime.runtime_kind or "kre"
    kfw = kind == "kre"
    pyfw = kind in (robotfw.KIND, pytestfw.KIND, "behave")
    gtw = kind == "gtest"
    shfw = kind in ("postman", "bruno")   # POSIX script probes
    kind = kind if kfw or pyfw or gtw or shfw \
        or kind in nodefw.KINDS else "playwright"
    runner = runtime.runner
    rid = _rid(runtime)
    if kfw:
        from .adapters import kre as kre_adapter
        scripts = kre_adapter.probe_scripts(
            app_url.strip(),
            helper_dir=buildbot_cfg.kre_cred_helper_source().parent)
    elif kind == pytestfw.KIND:
        scripts = pytestfw.probe_scripts(app_url.strip())
    elif kind == "behave":
        from .adapters import behavefw
        scripts = behavefw.probe_scripts(app_url.strip())
    elif gtw:
        from .adapters import gtestfw
        scripts = gtestfw.probe_scripts(app_url.strip())
    elif kind == "postman":
        from .adapters import postmanfw
        scripts = postmanfw.probe_scripts(app_url.strip())
    elif kind == "bruno":
        from .adapters import brunofw
        scripts = brunofw.probe_scripts(app_url.strip())
    elif kind == robotfw.KIND:
        scripts = robotfw.probe_scripts(app_url.strip())
    else:
        scripts = nodefw.probe_scripts(
            kind, app_url.strip(),
            exe=(runtime.executable_path or "").strip())
    buildbot_cfg.stage_probe_source(rid, scripts)
    probe_env = {}
    if pyfw:
        probe_env["PYBIN"] = (runtime.executable_path or "").strip()
        probe_env["REQUIRED_LIBS"] = (required_libs or "").strip()
    if kfw:
        probe_env["KREBIN"] = (runtime.executable_path or "").strip()
        # Licensing-mode awareness: the probe reports the actual
        # execution identity + offline provisioning state — never
        # attempts activation.
        probe_env["TO_LIC_MODE"] = (
            getattr(runtime, "licensing_mode", "") or "online")
        _lrefs = (getattr(runtime, "license_ref_names", None)
                  and runtime.license_ref_names()) or []
        if _lrefs:
            probe_env["TO_LIC_EXPECT"] = str(len(_lrefs))
    adapter = BuildbotAdapter.from_settings()
    try:
        if runner.target_type == "ssh":
            buildbot_cfg.materialize_ssh_key(runner)

            class _Ex:  # write_ssh_run_spec only reads .id/.snapshot
                id = rid

                @staticmethod
                def snapshot():
                    return {}

            spec_file = buildbot_cfg.write_ssh_run_spec(
                _Ex(), runner, runtime, ["probe.sh"], executable="sh",
                source_tar=str(buildbot_cfg.staging_dir()
                               / f"{rid}.tar"),
                execution_id=rid,
                extra=dict(
                    {"exec_subdir": "src",
                     "report_rel": "proj/src/Reports",
                     **({"env": probe_env} if probe_env else {})},
                    **({"path_prefix":
                        str(Path(runtime.executable_path).parent)}
                       if runtime.executable_path
                       and Path(runtime.executable_path).is_absolute()
                       else {})))
            import sys as _sys
            spec = buildbot_cfg.ssh_exec_spec(
                None, python=_sys.executable,
                dispatcher_script=str(
                    Path(__file__).resolve().parent.parent / "scripts"
                    / "to_ssh_exec.py"),
                spec_file=str(spec_file))
        else:
            if kfw:
                argv = kre_adapter.probe_argv(runner.os_arch)
            elif pyfw:
                argv = robotfw.probe_argv(runner.os_arch)
            elif gtw:
                argv = gtestfw.probe_argv(runner.os_arch)
            elif kind == "postman":
                argv = postmanfw.probe_argv(runner.os_arch)
            elif kind == "bruno":
                argv = brunofw.probe_argv(runner.os_arch)
            else:
                argv = nodefw.probe_argv(runner.os_arch)
            spec = {"executable": argv[0], "args": argv[1:],
                    "exec_workdir": "build/src",
                    "report_src": "src/Reports",
                    "posix": not (runner.os_arch or "")
                    .lower().startswith("win")}
            if probe_env:
                spec["env"] = probe_env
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
    if (runtime.runtime_kind or "kre") != "kre":
        runtime.readiness_state = "checking"
    from .execution import utcnow
    runtime.last_check_at = utcnow()
    db.session.commit()
    return True, rid


def _summarize(probe: dict, kind: str) -> str:
    problems = []
    if probe.get("node", "missing") == "missing":
        problems.append("Node.js not on PATH for this account")
    if probe.get("npx", "missing") == "missing":
        problems.append("npx not on PATH for this account")
    if probe.get(kind, "missing").startswith("missing"):
        # The probe runs BEFORE any install — for npx-resolved kinds the
        # run-time prepare step (npm ci, default-on) installs project
        # deps at run time, so a missing framework is NOT fatal when
        # npm itself is present. The lockfile requirement is enforced
        # as an early refusal at dispatch.
        if probe.get("npm", "missing") == "missing":
            problems.append(f"{kind} not resolvable and npm absent — "
                            "install Node.js+npm on the target")
        # else: informational — npm ci will provide it at run time
    ei = probe.get("exec_invocation", "")
    if ei.startswith("incompatible"):
        problems.append("configured executable cannot run the "
                        "npx-style invocation dispatch uses — " +
                        ei.split("—", 1)[-1].strip()[:160])
    if kind == "cypress":
        cb = probe.get("cypress_binary", "")
        # Missing at probe time means the project package has not been
        # installed yet; like playwright's browser check, that is an
        # explicitly unverified runtime property — not a false negative
        # for a target whose run-time npm ci will provide the package.
        if cb and not cb.startswith("ok") and                 not cb.startswith("unverified"):
            problems.append("Cypress binary not available to the worker "
                            "account")
    if kind == "playwright":
        pb = probe.get("playwright_browser", "")
        if pb.startswith("missing-or-incompatible"):
            detail = pb.split("(", 1)[-1].rstrip(")")
            problems.append("playwright browser required by the "
                            "configured execution is missing or "
                            "incompatible — " + detail)
        # "unverified" is deliberately NOT a problem and never a
        # readiness promise: it surfaces verbatim in the versions
        # summary so the limitation is visible.
    if probe.get("workspace_write") not in (None, "ok"):
        problems.append("workspace not writable for the run account")
    if probe.get("app_url", "").startswith("UNREACHABLE"):
        problems.append("target/browser cannot reach the application "
                        "URL")
    if kind in (robotfw.KIND, pytestfw.KIND, "behave"):
        problems = []
        if probe.get("python", "missing").startswith("missing"):
            problems.append("configured Python interpreter not "
                            "runnable by this account")
        pkg = {"robot": "robotframework",
               "pytest": "pytest", "behave": "behave"}[kind]
        if probe.get(kind, "missing").startswith("missing"):
            problems.append(f"{kind} not importable — install "
                            f"{pkg} in the configured "
                            "interpreter")
        for k, v in probe.items():
            if k.startswith("lib_") and v == "MISSING":
                problems.append(f"required library {k[4:]} not "
                                "importable")
        if probe.get("workspace_write") not in (None, "ok"):
            problems.append("workspace not writable for the run "
                            "account")
        if probe.get("app_url", "").startswith("UNREACHABLE"):
            problems.append("target cannot reach the application "
                            "URL")
        versions = ", ".join(
            f"{k}={v}" for k, v in probe.items()
            if k in ("python", kind)
            and not v.startswith("missing"))
    elif kind == "kre":
        problems = []
        if probe.get("kre", "missing").startswith("missing"):
            problems.append("KRE executable not found/runnable at "
                            "the configured executable_path on the "
                            "target")
        if probe.get("helper_exec") == "FAILED":
            problems.append("staged credential launcher cannot run "
                            "under the target-native shell "
                            "(sh / powershell)")
        if probe.get("workspace_write") not in (None, "ok"):
            problems.append("workspace not writable for the run "
                            "account")
        if probe.get("app_url", "").startswith("UNREACHABLE"):
            problems.append("target cannot reach the application "
                            "URL")
        # Offline licensing: report provisioning state under the
        # ACTUAL execution account — file presence only; KRE's own
        # acceptance can only be proven by a real run (and the probe
        # never attempts activation).
        if probe.get("licensing_mode") == "offline":
            try:
                lic_n = int(probe.get("license_files") or 0)
            except ValueError:
                lic_n = 0
            lic_where = probe.get("license_dir", "")
            if lic_where.startswith("missing") or lic_n == 0:
                problems.append(
                    "offline licensing: no .lic files under the "
                    "execution account's ~/.katalon/license — "
                    "provision managed licenses (license-kind "
                    "secrets) or place operator files on the "
                    "target")
        versions = ", ".join(
            f"{k}={v}" for k, v in probe.items()
            if k in ("kre", "krever", "helper_launcher",
                     "licensing_mode", "exec_user", "license_dir",
                     "license_files")
            and not v.startswith("missing")
            and not v.startswith("unprobeable"))
    elif kind == "gtest":
        problems = []
        if not any(probe.get(f"tool_{t}") == "present"
                   for t in ("c++", "g++", "clang++")):
            problems.append("no C++ toolchain on this target "
                            "(g++/clang++ absent)")
        if probe.get("workspace_write") not in (None, "ok"):
            problems.append("workspace not writable for the run "
                            "account")
        versions = ", ".join(
            f"{k[5:]}={v}" for k, v in probe.items()
            if k.startswith("tool_") and v == "present")
    else:
        versions = ", ".join(
            f"{k}={v}" for k, v in probe.items()
            if k in ("node", "npx", kind, "playwright_browser",
                   "cypress_binary")
            and not v.startswith("missing"))
    verdict = "ready" if not problems else "not ready"
    parts = [f"{kind} readiness: {verdict}"]
    if versions:
        parts.append(versions)
    if problems:
        parts.append("; ".join(problems))
    return " — ".join(parts)



def rt_is_framework(runtime) -> bool:
    return (runtime.runtime_kind or "kre") != "kre"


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
        return True
    # Collect markers: step log over the API + the uploaded probe.txt.
    text = ""
    try:
        builds = adapter.builds_for_request(str(pend["brid"]))
        if builds:
            text += adapter.run_log(builds[0]["buildid"]) or ""
    except Exception:
        pass
    # DirectoryUpload lands Reports/ contents at the artifact root —
    # same convention as run collection (probe.txt is the marker log).
    # artifact_dir() resolves attempt-<N>/ stamping (retry-safe).
    pulled = False
    adir = buildbot_cfg.artifact_dir(pend["rid"])
    for probe_txt in (
            adir / "probe.txt",
            adir / "Reports" / "probe.txt",
            adir / "src" / "Reports" / "probe.txt",
            # agentless SSH collection preserves the remote tree
            adir / "proj" / "src" / "Reports" / "probe.txt"):
        try:
            if probe_txt.is_file():
                text += "\n" + probe_txt.read_text(errors="replace")
                pulled = True
                break
        except OSError:
            pass
    probe = nodefw.parse_probe(text)
    # For SSH targets the probe file itself arrived over SFTP —
    # retrieving it is the SFTP verification.
    if pulled and pend.get("transport") == "ssh":
        probe["sftp"] = "ok (artifact retrieved over SFTP)"
    if not probe.get("done"):
        runtime.last_diagnostic = (
            f"{pend['kind']} readiness: probe finished but produced "
            "no markers — inspect the build log")
        if (runtime.runtime_kind or "kre") != "kre":
            runtime.readiness_state = "target-unavailable"
    else:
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
