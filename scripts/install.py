#!/usr/bin/env python3
"""TestOrchestrator installer (§13) — native Linux path.

Provisions payload + persistent data/config areas
from settings, writes systemd units, and reports the ACTUAL accessible
local URL (never silently picks another port when 443 is occupied —
an explicit validated alternative is required).

Not claimed for Windows/SLES until separately validated (compatibility.md).

Usage: sudo python3 scripts/install.py --payload /opt/arktos-cryosphere \
         [--data /var/lib/arktos-cryosphere] [--config /etc/arktos-cryosphere]
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load_installer_module(module_name: str, filename: str):
    """Load a stdlib-only install contract module without importing the app."""
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        module_name, REPO / "testorchestrator" / filename)
    mod = ilu.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_install_identity():
    """Load the stdlib-only identity module without importing the Flask app."""
    return _load_installer_module("to_install_identity", "install_identity.py")


INSTALL_IDENTITY = _load_install_identity()
INSTALL_PAYLOAD = _load_installer_module(
    "to_install_payload", "install_payload.py")
WEB_SERVICE = INSTALL_IDENTITY.LINUX_WEB_SERVICE
WORKER_SERVICE = INSTALL_IDENTITY.LINUX_WORKER_SERVICE
SERVICE_USER = INSTALL_IDENTITY.LINUX_SERVICE_USER

# The supported installed payload is the complete manifest-covered release
# payload, not only the executable subset. Validation documentation, manuals,
# automated GX evidence tests, packaging download assets and the checksum
# manifest itself must remain present after installation so GX-VAL evidence
# is available and installation verification can pass on a normal install.
# Every name must exist at the package root; an absent source aborts the
# install instead of producing a half-complete payload. Vendored
# reporting-labs arrives via 3rdparty/reporting_labs inside "3rdparty".
PAYLOAD_ITEMS = list(INSTALL_PAYLOAD.PAYLOAD_ITEMS)
# Files that MUST be present in the payload after copying — checked
# before the install is allowed to proceed.
REQUIRED_PAYLOAD_FILES = tuple(INSTALL_PAYLOAD.REQUIRED_PAYLOAD_FILES)



def _active_to_units() -> list:
    """Names of active systemd units for current or legacy install identities.

    Empty when systemd is unavailable or nothing runs. Listing unfiltered
    units keeps the migration reliable: both testorchestrator-* survivors and
    already-renamed arktos-cryosphere-* units are stopped before payload writes.
    """
    if not shutil.which("systemctl"):
        return []
    r = subprocess.run(
        ["systemctl", "list-units", "--type=service", "--state=active",
         "--no-legend", "--no-pager"],
        capture_output=True, text=True, check=False)
    units = []
    prefixes = INSTALL_IDENTITY.LINUX_UNIT_PREFIXES
    for line in r.stdout.splitlines():
        parts = line.split()
        if parts and parts[0].startswith(prefixes):
            units.append(parts[0])
    return units


def _process_cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\0", b" ").decode(
                "utf-8", "replace").strip()
    except OSError:
        return ""


def _payload_path_hit(pid: int, needle: str, inside: str) -> bool:
    for pseudo in ("exe", "cwd"):
        try:
            target = os.readlink(f"/proc/{pid}/{pseudo}")
        except OSError:
            continue
        # cwd may sit exactly AT the payload root (a directory can
        # be a working directory but never an executable/script);
        # exe matches inside-only.
        if target.startswith(inside) or (
                pseudo == "cwd" and target == needle):
            return True
    return False


def _payload_processes(payload: Path) -> list:
    """Live processes whose executable or command line references the
    payload tree — survivors of a service stop, or never-managed strays.
    Returns (pid, cmdline) pairs, excluding this installer itself."""
    me = os.getpid()
    found = []
    needle = str(payload)
    inside = needle + os.sep
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid == me:
            continue
        cmd = _process_cmdline(pid)
        if not cmd:
            continue
        # A process is "running from the payload" only when a path INSIDE
        # the tree appears — the bare payload path alone must not match:
        # installer invocations legitimately carry it as an argument value
        # (``--payload <dir>``), and the invoking shell's cmdline would
        # otherwise false-positive the defense and block every install.
        hit = any(tok.startswith(inside) for tok in cmd.split())
        if not hit:
            hit = _payload_path_hit(pid, needle, inside)
        if hit:
            found.append((pid, cmd[:160]))
    return found


def stop_services_before_payload_copy(args, payload: Path,
                                      extra_payloads=()) -> None:
    """Upgrade defense (owner-mandated after the 2.6.0 cell: a survivor
    of an incomplete stop held python3.12 busy and the copy crashed
    mid-write, bricking the server). BEFORE anything is written:
    stop every active current/legacy install unit, then verify no process
    still references either payload tree — refusing to install rather than
    writing into a busy tree. No-op on fresh installs."""
    if args.dry_run:
        return
    if os.geteuid() == 0 and shutil.which("systemctl"):
        units = _active_to_units()
        if units:
            print(f"[install] stopping running services before the "
                  f"payload copy: {', '.join(units)}")
            subprocess.run(["systemctl", "stop", *units], check=False,
                           stdout=subprocess.DEVNULL)
            import time
            time.sleep(3)
    for root in dict.fromkeys((Path(payload), *(Path(p) for p in extra_payloads))):
        if not root.exists():
            continue
        left = _payload_processes(root)
        if left:
            detail = "; ".join(f"pid {p}: {c}" for p, c in left[:5])
            sys.exit(
                f"error: processes still reference {root} after the "
                f"service stop — refusing to overwrite a busy tree. "
                f"Stop them and re-run: {detail}")


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((host, port))
        return True
    except OSError:
        return False


def _parse_install_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", default=INSTALL_IDENTITY.LINUX_PAYLOAD_DIR)
    parser.add_argument("--data", default=INSTALL_IDENTITY.LINUX_DATA_DIR)
    parser.add_argument("--config", default=INSTALL_IDENTITY.LINUX_CONFIG_DIR)
    parser.add_argument("--https-port", type=int, default=443)
    parser.add_argument("--http-port", type=int, default=8080)
    parser.add_argument("--service-user", default=SERVICE_USER)
    parser.add_argument("--no-service-start", action="store_true",
                        help="provision files/units but do not enable "
                             "or start systemd services")
    parser.add_argument("--yes", action="store_true",
                        help="noninteractive — never prompt; fail "
                             "instead of asking")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-downgrade", action="store_true",
                        help="explicitly override the downgrade guard — "
                             "install even when the existing database is "
                             "newer than this payload or unverifiable. "
                             "The data may be unreadable by the older "
                             "code; restore-from-backup is the supported "
                             "rollback path instead")
    return parser.parse_args()


def _linux_rename_plan(payload: Path, data: Path, config: Path):
    """Canonical pre-rename layout migration plan for this invocation."""
    return INSTALL_IDENTITY.plan_linux_rename(payload, data, config)


def _refuse_rename_conflicts(plan) -> None:
    if plan.conflicts:
        sys.exit("error: cannot migrate pre-rename install paths: "
                 + "; ".join(plan.conflicts))


def _execute_linux_rename(plan, dry_run: bool) -> None:
    """Stop-service migration step: unregister old units, then move/link paths."""
    INSTALL_IDENTITY.unregister_legacy_systemd_units(dry_run=dry_run)
    if not plan.needed:
        return
    if dry_run:
        print("[install] pre-rename install layout detected; "
              "path migration would run")
    try:
        INSTALL_IDENTITY.execute_linux_rename(plan, dry_run=dry_run)
    except RuntimeError as exc:
        sys.exit(f"error: {exc}")


def _run_downgrade_guard(args, payload: Path, data: Path) -> None:
    """Run the stdlib-only downgrade guard before any mutation."""
    # Downgrade guard — BEFORE any mutation. The guard module is
    # stdlib-only by design and loaded by file path so this installer
    # never needs the application dependency stack importable.
    import importlib.util as _ilu0
    _spec = _ilu0.spec_from_file_location(
        "downgrade_guard",
        str(REPO / "testorchestrator" / "downgrade_guard.py"))
    _dg = _ilu0.module_from_spec(_spec)
    _spec.loader.exec_module(_dg)
    try:
        # The stamp must come from the database actually in use: on a
        # PostgreSQL-backed install the legacy SQLite artifact is stale
        # or absent, and absent must not read as "nothing to protect".
        # The pre-replacement payload's venv carries the database driver
        # — the guard runs BEFORE any mutation, so it is still intact.
        _v = _dg.check_install_allowed_active(
            data, REPO / "migrations",
            venv_python=payload / "venv" / "bin" / "python",
            allow_downgrade=args.allow_downgrade)
        print(f"[install] downgrade guard: {_v.verdict.value}"
              + (f" — {_v.detail}" if _v.detail else ""))
        if args.allow_downgrade:
            print("[install] WARNING: allow-downgrade override in effect"
                  " — the older payload may not read newer data; the"
                  " supported rollback path is restore-from-backup")
    except _dg.DowngradeRefused as e:
        print(f"[install] REFUSED: {e}")
        sys.exit(2)


def _license_code(args) -> str:
    code = os.environ.get("TO_LICENCE_CODE", "").strip()
    if not code and not args.yes and not args.dry_run:
        code = input("Licence code (optional — press Enter to skip): "
                     ).strip()
    return code


def _load_licensing_module() -> tuple:
    """Extract the crypto wheels and load licensing.py without requiring
    the application dependency stack."""
    # Licence check runs BEFORE deps install — extract the crypto
    # wheels (native .so can't zip-import) to a scratch dir.
    import sys as _s, zipfile as _zf, tempfile as _tf
    _wd = _tf.mkdtemp(prefix="lic-wheels-")
    for _w in (REPO / "3rdparty" / "python-wheels").glob("*.whl"):
        _n = _w.name.split("-")[0].lower()
        if _n in ("cryptography", "cffi", "pycparser"):
            _zf.ZipFile(_w).extractall(_wd)
    _s.path.insert(0, _wd)
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location(
        "to_licensing", REPO / "testorchestrator" / "licensing.py")
    _lic = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_lic)
    return _lic.parse, _lic.register_key


def _licence_problem(parsed) -> str | None:
    if isinstance(parsed, str):
        return f"rejected — {parsed}"
    import datetime as _dt
    _now = _dt.datetime.now(_dt.timezone.utc)
    if _now < parsed["_from"]:
        return (f"not yet valid "
                f"(starts {parsed['valid_from'][:10]} UTC)")
    if _now >= parsed["_until"]:
        return f"expired {parsed['valid_until'][:10]} UTC"
    return None


def _persist_licence(data_dir: str, parsed, code: str) -> None:
    lic = {k: parsed[k] for k in ("licence_id", "customer",
                                  "valid_from", "valid_until",
                                  "key_id")}
    lic["code"] = code
    os.makedirs(data_dir, exist_ok=True)
    import json as _j
    (Path(data_dir) / "licence.json").write_text(_j.dumps([lic]))


def _seed_application_license(args, code=None) -> None:
    """Validate/persist the optional informational licence seed."""
    # Port policy (v1.8 §3): occupied 443 -> explicit alternative required.
    # Optional licence seed — the application licence is informational
    # only (it never gates install or functionality). When a code is
    # supplied via TO_LICENCE_CODE (never logged) it is validated early
    # and persisted for the portal's status display; invalid or absent
    # codes never abort the install.
    if code is None:
        code = _license_code(args)
    if args.dry_run or not code:
        return
    parse, register_key = _load_licensing_module()
    # Application licences are informational only: install never
    # fails over licence state. A valid code is persisted so the
    # portal can report status; rejected/expired codes warn and the
    # installation proceeds without one.
    pub = (REPO / "release" / "licence_pubkey.pem")
    if not pub.exists():
        print("[licence] warn: verification key missing "
              "(release/licence_pubkey.pem) — continuing without "
              "a licence")
        return
    register_key("prod", pub.read_bytes())
    parsed = parse(code)
    bad = _licence_problem(parsed)
    if bad:
        print(f"[licence] warn: licence {bad} — continuing "
              "without a licence")
        return
    print(f"[licence] valid — {parsed['customer']} "
          f"({parsed['valid_from'][:10]} to "
          f"{parsed['valid_until'][:10]} UTC)")
    # persist for the installed app's status display
    _persist_licence(args.data, parsed, code)


def _validate_https_port(args) -> None:
    if not args.dry_run and not port_free(args.https_port):
        sys.exit(
            f"error: port {args.https_port} is occupied. Re-run with an "
            "explicit --https-port after validating the alternative."
        )


def _create_install_directories(args, payload: Path, data: Path,
                                config: Path) -> list:
    steps = [
        ("payload copy", payload, PAYLOAD_ITEMS),
        ("data dir", data, []),
        ("certs dir", data / "certs", []),
        ("config dir", config, []),
    ]
    for label, path, _ in steps:
        print(f"[install] {label}: {path}")
        if not args.dry_run:
            path.mkdir(parents=True, exist_ok=True)
    return steps


def _copy_payload(payload: Path, data: Path) -> None:
    for item in PAYLOAD_ITEMS:
        src, dst = REPO / item, payload / item
        if not src.exists():
            sys.exit(f"error: payload source missing: {item} — "
                     "incomplete package, refusing to install")
        if src.is_dir():
            copy_payload_tree(src, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    missing = [r for r in REQUIRED_PAYLOAD_FILES
               if not (payload / r).is_file()]
    if missing:
        sys.exit("error: payload incomplete after copy — "
                 f"missing: {', '.join(missing)}")
    os.chmod(data / "certs", 0o700)


def _remove_stale_payload_dirs(payload: Path) -> None:
    # Upgrade cleanup: 2.0 dropped bundled Allure/Node. The copy
    # above merges into an existing payload, so remove ONLY the
    # application-owned runtime dirs left over from a previous
    # install. System-wide node installations are untouched.
    for _stale in ("nodejs", "allure3"):
        _d = payload / "3rdparty" / _stale
        if _d.is_dir():
            shutil.rmtree(_d, ignore_errors=True)
            print(f"[install] removed stale {_d}")
    # reporting_labs moved to 3rdparty/reporting_labs: drop a stale
    # root-level copy (2.0.x payload or operator-applied workaround)
    # so the vendored package exists exactly once in the payload.
    _stale_rl = payload / "reporting_labs"
    if _stale_rl.is_dir():
        shutil.rmtree(_stale_rl, ignore_errors=True)
        print(f"[install] removed superseded {_stale_rl} "
              "(now at 3rdparty/reporting_labs)")


def _buildbot_python(payload: Path) -> str:
    bb_venv = payload / "buildbot-venv"
    bb_py = str(bb_venv / "bin" / "python3")
    # Rebuild when the venv is absent OR its interpreter resolves
    # outside the payload — a pre-fix install left the symlink (and
    # pyvenv.cfg home) on the installer's extraction path, which is
    # either already deleted or dangling state an upgrade must not
    # carry forward.
    if _buildbot_venv_ok(payload, bb_py):
        return bb_py
    bb_wheels = payload / "3rdparty" / "buildbot-wheels"
    if not bb_wheels.is_dir():
        return os.environ.get("TO_BUILDBOT_PYTHON") or ""
    # `python -m venv` does not rewrite existing bin/
    # symlinks — a symlink that still resolves (to an old
    # extraction dir) would silently survive the rebuild.
    # Remove the stale env before recreating it; the
    # helper refuses links/paths outside the payload.
    _remove_buildbot_venv(payload, bb_venv)
    print(f"[install] buildbot venv: {bb_venv} "
          f"(offline from {bb_wheels})")
    create_buildbot_venv_offline(payload, bb_wheels, bb_venv)
    return bb_py


def _provision_buildbot(args, payload: Path, data: Path,
                        config: Path) -> None:
    # Buildbot orchestrator (docs/orchestration-replacement.md) —
    # the sole execution backend. The stack needs its own
    # interpreter env (buildbot + paramiko): a bundled
    # buildbot-venv in packaged installs, or TO_BUILDBOT_PYTHON
    # on development hosts. Files + units are always staged;
    # --setup (basedir creation) needs the env.
    bb_home = data / "buildbot"
    bb_py = _buildbot_python(payload)
    sys.path.insert(0, str(REPO / "scripts"))
    import provision_buildbot
    bb_args = ["--home", str(bb_home),
               "--repo-root", str(REPO),
               "--service-user", args.service_user]
    if bb_py:
        bb_args += ["--python", bb_py, "--setup"]
    else:
        print("[install] buildbot files+units staged; "
              "basedirs NOT created — set TO_BUILDBOT_PYTHON "
              "to a python with buildbot installed and re-run "
              "provision_buildbot.py --setup")
    provision_buildbot.main(bb_args)
    for unit in (bb_home / "units").glob("*.service"):
        shutil.copy2(unit, config / unit.name)
    print(f"[install] buildbot provisioned: {bb_home}")


def _stage_service_units(args, payload: Path, data: Path,
                         config: Path) -> None:
    # Service units: web (Cheroot in-process tier), dispatch
    # worker, buildbot master + workers — full lifecycle wiring,
    # activation needs root on the target host.
    _stage_web_unit(config, payload, data, args.service_user)
    _write_web_env(config, data, args.https_port, args.http_port)
    (config / WORKER_SERVICE).write_text(
        f"[Unit]\nDescription=Arktos Cryosphere dispatch worker\n"
        f"After=network.target\n\n[Service]\nType=simple\n"
        f"User={args.service_user}\nGroup={args.service_user}\n"
        f"WorkingDirectory={payload}\n"
        f"EnvironmentFile={config}/web.env\n"
        f"Environment=FLASK_APP=wsgi:app\n"
        f"ExecStartPre={payload}/venv/bin/python "
        "-m testorchestrator db-upgrade\n"
        f"ExecStart={payload}/venv/bin/flask worker\n"
        f"Restart=on-failure\nRestartSec=5\n"
        f"NoNewPrivileges=true\nPrivateTmp=true\n"
        f"ProtectSystem=strict\nProtectHome=true\n"
        f"ReadWritePaths={data}\n\n"
        f"[Install]\nWantedBy=multi-user.target\n")


def _migrate_database(payload: Path, config: Path) -> None:
    # Migrate now so the first service start doesn't race an empty
    # DB (the web/worker units also carry ExecStartPre=db-upgrade).
    env = dict(os.environ)
    for line in (config / "web.env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v
    subprocess.check_call(
        [str(payload / "venv" / "bin" / "python"),
         "-m", "testorchestrator", "db-upgrade"],
        cwd=payload, env=env)
    print("[install] database migrated to head")


def _install_payload(args, payload: Path, data: Path,
                     config: Path) -> None:
    _copy_payload(payload, data)
    _remove_stale_payload_dirs(payload)

    # Bundled Buildbot-worker NSIS installer — the portal serves it as a
    # download; the tarball ships it under packaging/windows but the
    # app payload must hold it too.
    install_worker_installer_asset(REPO, payload)

    # Offline venv from the bundled runtime + vendored wheels —
    # no host python/pip and no network required.
    venv = create_venv_offline(payload)
    print(f"[install] venv: {venv}")

    _provision_buildbot(args, payload, data, config)
    _stage_service_units(args, payload, data, config)
    _migrate_database(payload, config)

    # The staged units run as User=<service-user>: the account must
    # exist (a fresh host fails 217/USER otherwise) and must own the
    # writable data tree — ReadWritePaths grants capability, not
    # ownership of a root-created directory.
    _ensure_service_user(args.service_user, data, args.dry_run)

    # Enable + start when authorized; --no-service-start or non-root
    # leaves units staged under config for manual activation.
    enable_services(args, config)


def _report_install_result(args, config: Path) -> None:
    print(f"[install] local URL: https://localhost"
          f"{'' if args.https_port == 443 else f':{args.https_port}'}/")
    print("[install] logs: journalctl "
          + " ".join(f"-u {unit}" for unit in INSTALL_IDENTITY.LINUX_UNIT_STEMS))
    if args.dry_run or not args.no_service_start and os.geteuid() == 0:
        ready = readiness_check(args)
        print(f"[install] readiness: {ready}")
        if not ready.startswith("ok"):
            print("[install] ACTION: service(s) not ready — inspect "
                  "logs above, then re-run install.sh (safe to repeat)",
                  file=sys.stderr)
            sys.exit(3)
    else:
        print("[install] next: copy units from "
              f"{config} to /etc/systemd/system, systemctl enable --now "
              f"{' '.join(_enabled_units(args))}; bootstrap "
              "Admin via local browser or `flask set-admin-password` "
              "(headless).")


def main() -> None:
    args = _parse_install_args()
    payload, data, config = (Path(args.payload), Path(args.data),
                             Path(args.config))
    rename_plan = _linux_rename_plan(payload, data, config)
    _refuse_rename_conflicts(rename_plan)
    # Inspect the pre-move data/payload when a canonical pre-rename install is
    # present. The guard must run before the migration mutates any path.
    _run_downgrade_guard(
        args,
        Path(rename_plan.source_path("payload", payload)),
        Path(rename_plan.source_path("data", data)))
    # Collect any interactive licence input before services are stopped;
    # validation/persistence still happens only after the path migration.
    licence_code = _license_code(args)
    stop_services_before_payload_copy(
        args, payload, rename_plan.legacy_paths("payload"))
    _execute_linux_rename(rename_plan, args.dry_run)
    _seed_application_license(args, licence_code)
    _validate_https_port(args)
    _create_install_directories(args, payload, data, config)
    if not args.dry_run:
        _install_payload(args, payload, data, config)
    _report_install_result(args, config)

def bundled_python(payload: Path) -> Path:
    rt = payload / "3rdparty" / "python-runtime" / "python" / "bin" / "python3"
    return rt if rt.exists() else None


# --- services + readiness ------------------------------------------------

UNITS = INSTALL_IDENTITY.LINUX_UNIT_STEMS[:2]


def _write_web_env(config: Path, data: Path,
                   https_port: int = 443,
                   http_port: int = 8080) -> None:
    """Write the EnvironmentFile the staged units require. Secret values
    already on disk are PRESERVED across reruns — regenerating
    TO_SECRET_KEY would silently invalidate every session and
    TO_INSTALL_ID identifies the install location, not the build."""
    env_file = config / "web.env"
    kept = {}
    operator_lines = []
    # Keys this installer generates: refreshed to the current invocation on
    # every rerun — never blindly preserved. Everything else in an existing
    # file is an operator addition (e.g. SSL_CERT_FILE for custom CA trust)
    # and must survive reinstall/upgrade.
    generated = {
        "TO_INSTANCE_DIR", "TO_CONFIG_DIR", "TO_SECURE_COOKIES",
        "TO_SECRET_KEY", "TO_INSTALL_ID", "TO_BUILDBOT_ENDPOINT",
        "TO_BUILDBOT_HOME", "TO_BUILDBOT_PIDFILE", "TO_BUILDBOT_PB_PORT",
        "TO_BUILDBOT_WWW_PORT", "TO_HTTPS_PORT", "TO_HTTP_PORT",
        # The unit file supplies the renamed default set. A preserved
        # pre-rename override would make the health/restart surface manage
        # removed units, so it is not carried forward blindly.
        "TO_SERVICE_UNITS",
    }
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            key, sep, val = line.partition("=")
            k = key.strip()
            if not sep or not k or k.startswith("#"):
                continue
            if k in ("TO_SECRET_KEY", "TO_INSTALL_ID", "TO_BUILDBOT_PB_PORT"):
                # Install-identity and first-boot-seed values: regenerating
                # the secrets would silently invalidate every session, and
                # rewriting a previously seeded PB port back to the default
                # makes the generated file contradict the provisioned master
                # (the database keeps the originally seeded value).
                kept[k] = val.strip()
            elif k not in generated:
                operator_lines.append(f"{k}={val.strip()}")
    preserved = "TO_SECRET_KEY" in kept
    kept.setdefault("TO_SECRET_KEY", os.urandom(24).hex())
    kept.setdefault("TO_INSTALL_ID", os.urandom(12).hex())
    pb_port = kept.get("TO_BUILDBOT_PB_PORT", "9989")
    rendered = (
        f"TO_INSTANCE_DIR={data}\n"
        f"TO_CONFIG_DIR={config}\n"
        "TO_SECURE_COOKIES=1\n"
        f"TO_SECRET_KEY={kept['TO_SECRET_KEY']}\n"
        f"TO_INSTALL_ID={kept['TO_INSTALL_ID']}\n"
        f"TO_BUILDBOT_ENDPOINT=http://127.0.0.1:8010\n"
        f"TO_BUILDBOT_HOME={data}/buildbot\n"
        f"TO_BUILDBOT_PIDFILE={data}/buildbot/master/twistd.pid\n"
        f"TO_BUILDBOT_PB_PORT={pb_port}\n"
        f"TO_BUILDBOT_WWW_PORT=8010\n"
        f"TO_HTTPS_PORT={https_port}\n"
        f"TO_HTTP_PORT={http_port}\n"
        + ("".join(line + "\n" for line in operator_lines)))
    rendered = INSTALL_IDENTITY.rewrite_path_references(
        rendered, INSTALL_IDENTITY.install_path_replacements(
            buildbot_home=f"{data}/buildbot"))
    env_file.write_text(rendered)
    os.chmod(env_file, 0o640)
    print(f"[install] web.env: {env_file} "
          f"(secrets {'preserved' if preserved else 'generated'})")


BB_UNITS = INSTALL_IDENTITY.LINUX_UNIT_STEMS[2:]


def _stage_web_unit(config: Path, payload: Path, data: Path,
                    service_user: str = SERVICE_USER) -> None:
    """Stage the web unit under its canonical name — the Cheroot
    in-process tier is the only shipped frontend. The deploy template
    carries the default /opt paths; substitute the requested dirs."""
    text = (REPO / "deploy" / WEB_SERVICE).read_text()
    text = (text
            .replace(INSTALL_IDENTITY.LINUX_PAYLOAD_DIR, str(payload))
            .replace(INSTALL_IDENTITY.LINUX_CONFIG_DIR, str(config))
            .replace(INSTALL_IDENTITY.LINUX_DATA_DIR, str(data))
            .replace(f"User={SERVICE_USER}", f"User={service_user}")
            .replace(f"Group={SERVICE_USER}", f"Group={service_user}")
            # Fresh install must not crash-loop the services on an
            # unmigrated DB — migrate before every web start (matches
            # the frozen toctl unit's ExecStartPre).
            .replace("ExecStart=",
                     f"ExecStartPre={payload}/venv/bin/python "
                     "-m testorchestrator db-upgrade\nExecStart=", 1))
    (config / WEB_SERVICE).write_text(text)


def _enabled_units(_args) -> tuple:
    """The shipped unit set: web + dispatch worker + buildbot
    master/local/ssh workers."""
    return UNITS + BB_UNITS


def _systemctl(*argv, check=True):
    return subprocess.run(["systemctl", *argv], check=check,
                          stdout=subprocess.DEVNULL)


def _ensure_service_user(user: str, data: Path, dry_run: bool) -> None:
    """The staged units run as ``User=<service-user>``; a fresh host has
    no such account, so ``systemctl --now`` fails 217/USER — and even an
    existing account cannot write a root-created data dir
    (ReadWritePaths grants capability, not ownership). Create a system
    account + matching group and chown the writable tree when root;
    otherwise warn so manually-activated units can't fail silently."""
    if user in ("", "root"):
        return
    import pwd
    try:
        pwd.getpwnam(user)
    except KeyError:
        if dry_run or os.geteuid() != 0 or not shutil.which("useradd"):
            print(f"[install] NOTE — service user {user!r} does not "
                  "exist; create it before the units can start")
            return
        subprocess.check_call(
            ["useradd", "--system", "--user-group", "--no-create-home",
             "--home-dir", str(data), "--shell", "/usr/sbin/nologin",
             user])
        print(f"[install] created service user {user}")
    if dry_run or os.geteuid() != 0:
        return
    subprocess.check_call(["chown", "-R", f"{user}:{user}",
                           str(data.resolve())])


def enable_services(args, config: Path) -> bool:
    """Install units and enable/start them — only when authorized
    (root + systemd present) and not --no-service-start. The web unit is
    restarted when its staged unit content changed."""
    if args.no_service_start or args.dry_run:
        return False
    if os.geteuid() != 0 or not shutil.which("systemctl"):
        print("[install] units staged only — enable manually when "
              "root/systemd is available")
        return False
    units = _enabled_units(args)
    staged_web = (config / WEB_SERVICE).read_bytes()
    installed_web = Path("/etc/systemd/system") / WEB_SERVICE
    web_changed = (not installed_web.exists()
                   or installed_web.read_bytes() != staged_web)
    for u in units:
        src = config / f"{u}.service"
        if src.exists():
            shutil.copy2(src, f"/etc/systemd/system/{u}.service")
        else:
            print(f"[install] WARNING: unit source missing for {u}")
    subprocess.check_call(["systemctl", "daemon-reload"])
    web_active = _systemctl("is-active", "--quiet",
                            INSTALL_IDENTITY.LINUX_UNIT_STEMS[0],
                            check=False).returncode == 0
    if web_active and web_changed:
        # Unit content changed (template update) —
        # enable --now alone never restarts a running service.
        subprocess.check_call(
            ["systemctl", "restart", INSTALL_IDENTITY.LINUX_UNIT_STEMS[0]])
    subprocess.check_call(["systemctl", "enable", "--now", *units])
    print(f"[install] services enabled+started: {', '.join(units)}")
    return True


def readiness_check(args) -> str:
    """Post-start probe, in order: every unit active -> app answers on
    loopback -> the configured PUBLIC HTTPS endpoint serves. A reachable
    login page alone is NOT readiness — workers,
    buildbot, and the TLS endpoint are each verified."""
    import time, urllib.request, ssl
    time.sleep(2)
    failed = [u for u in _enabled_units(args)
              if subprocess.run(["systemctl", "is-active", "--quiet", u]
                                ).returncode != 0]
    if failed:
        return (f"units not active: {', '.join(failed)} — "
                f"journalctl -u {failed[0]} -n 50 --no-pager")
    # Unit activity alone does not prove the Buildbot master survived
    # tac/config loading — a persisted legacy-path reference can leave
    # twistd crash-looping while systemd still reports the unit active
    # in the first seconds. Probe the real PB/WWW listener sockets.
    if str(REPO / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO / "scripts"))
    import check_buildbot_listeners as bbprobe
    pb_port, www_port = bbprobe.configured_ports(
        Path(args.data) / "buildbot" / "targets.json")
    missing = bbprobe.wait_for_listeners(
        "127.0.0.1", (pb_port, www_port), 30)
    if missing:
        return ("buildbot listeners not accepting connections on "
                + ", ".join(str(port) for port in missing)
                + f" — journalctl -u {INSTALL_IDENTITY.LINUX_BUILDBOT_MASTER_SERVICE} -n 50 --no-pager")
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:18080/login", timeout=5) as r:
            if r.status != 200:
                return f"app returned {r.status} on 18080"
    except Exception as exc:
        return f"app not answering on 18080: {exc}"
    local_ca = Path(args.data) / "certs" / "local-ca.pem"
    ctx = ssl.create_default_context(
        cafile=str(local_ca)) if local_ca.is_file() else ssl.create_default_context()
    url = f"https://localhost:{args.https_port}/login" \
        if args.https_port != 443 else "https://localhost/login"
    try:
        with urllib.request.urlopen(url, timeout=5, context=ctx) as r:
            if r.status != 200:
                return f"HTTPS endpoint returned {r.status} at {url}"
    except Exception as exc:
        return (f"HTTPS endpoint unreachable at {url}: {exc} — check "
                "the web unit (Cheroot frontend) + cert provisioning")
    return f"ok — all units active; app + HTTPS endpoint serving ({url})"


def copy_payload_tree(src: Path, dst: Path) -> None:
    """Idempotent payload copy: rerun-safe — existing files are
    overwritten, existing symlinks replaced (copytree chokes on them),
    symlinks preserved verbatim, never dereferenced."""
    dst.mkdir(parents=True, exist_ok=True)
    for member in src.rglob("*"):
        rel = member.relative_to(src)
        target = dst / rel
        if member.is_symlink():
            if target.exists() or target.is_symlink():
                target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(member.readlink())
        elif member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif member.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                target.unlink()
            shutil.copy2(member, target)


def install_worker_installer_asset(repo: Path, payload: Path) -> Path | None:
    """Install the bundled Buildbot-worker NSIS installer into the
    payload so the portal's /infrastructure/buildbot-worker-installer/
    download serves it — the package ships it, the installer must not
    strand it. Removes superseded versions left by an older install.
    A missing artifact warns (dev builds without GPL approval) — the
    release checklist verifies its presence."""
    src_dir = repo / "packaging" / "windows"
    exes = sorted(src_dir.glob(
        "Arktos-Cryosphere-Buildbot-Worker-Setup-*.exe"))
    dst_dir = payload / "packaging" / "windows"
    dst_dir.mkdir(parents=True, exist_ok=True)
    for pattern in (
            "Arktos-Cryosphere-Buildbot-Worker-Setup-*.exe",
            "TestOrchestrator-Buildbot-Worker-Setup-*.exe",
            "Arktos-Cryosphere-Buildbot-Sources-*.tar.gz",
            "TestOrchestrator-Buildbot-Sources-*.tar.gz",
            "Arktos-Cryosphere-Buildbot-Worker-*-linux-x86_64.tar.gz",
            "TestOrchestrator-Buildbot-Worker-*-linux-x86_64.tar.gz"):
        for stale in dst_dir.glob(pattern):
            stale.unlink()
    if not exes:
        print("[install] WARNING: no buildbot-worker installer in the "
              "package — Windows worker download will show the "
              "not-bundled error")
        return None
    dst = dst_dir / exes[-1].name
    shutil.copy2(exes[-1], dst)
    print(f"[install] worker installer asset: {dst.name}")
    # The corresponding-source archive must sit beside the .exe — the
    # Admin-UI download serves it from this same directory and the
    # §3(a) pairing is broken (404) if the installer strands it.
    for src in sorted(src_dir.glob(
            "Arktos-Cryosphere-Buildbot-Sources-*.tar.gz")):
        shutil.copy2(src, dst_dir / src.name)
        print(f"[install] corresponding-sources asset: {src.name}")
    # the self-contained Linux worker bundle (script + offline wheels)
    for src in sorted(src_dir.glob(
            "Arktos-Cryosphere-Buildbot-Worker-*-linux-x86_64.tar.gz")):
        shutil.copy2(src, dst_dir / src.name)
        print(f"[install] linux worker bundle asset: {src.name}")
    return dst


def _remove_buildbot_venv(payload: Path, bb_venv: Path) -> None:
    """Remove a stale buildbot-venv, strictly inside the payload.

    - A symlink (live or dangling) is unlinked as-is — its target is
      never touched, and rmtree refuses symlinks anyway.
    - A real directory is removed only when it resolves inside the
      payload; anything else is refused loudly.
    """
    if bb_venv.is_symlink():
        bb_venv.unlink()
        return
    if not bb_venv.exists():
        return
    root = payload.resolve()
    if root not in bb_venv.resolve().parents:
        raise SystemExit(
            f"[install] refusing to remove {bb_venv} — "
            f"resolves outside payload {root}")
    shutil.rmtree(bb_venv)


def _buildbot_venv_ok(payload: Path, bb_py: str) -> bool:
    """Existing buildbot venv usable? Only when its interpreter symlink
    resolves to a live file INSIDE the payload — a missing or
    outside-payload target means stale/upgraded-broken state."""
    try:
        resolved = Path(bb_py).resolve(strict=True)
    except OSError:
        return False
    return str(resolved).startswith(str(payload.resolve()) + os.sep)


def create_buildbot_venv_offline(payload: Path, bb_wheels: Path,
                                 bb_venv: Path) -> Path:
    """Create the buildbot orchestrator venv from the INSTALLED bundled
    runtime + vendored wheels. sys.executable is the .run EXTRACTION
    dir's python — its path dies with the temp dir, leaving the venv's
    interpreter symlink dangling and the master unable to restart
    (203/EXEC). Always base on the installed payload path."""
    base = bundled_python(payload) or Path(sys.executable)
    subprocess.check_call([str(base), "-m", "venv", str(bb_venv)])
    bb_py = str(bb_venv / "bin" / "python3")
    subprocess.check_call(
        [bb_py, "-m", "pip", "install", "--no-index",
         "--find-links", str(bb_wheels),
         "buildbot[bundled]", "buildbot-worker",
         "buildbot-www", "paramiko"])
    return bb_venv


def _app_venv_ok(payload: Path, venv: Path) -> bool:
    """Existing app venv usable after a payload-path move? The interpreter
    symlink must resolve to a live file inside the current payload; a venv
    carried from /opt/testorchestrator otherwise keeps dangling pre-rename
    paths and pip exits before the upgrade can rewrite the payload."""
    py = venv / "bin" / "python"
    try:
        resolved = py.resolve(strict=True)
    except OSError:
        return False
    return str(resolved).startswith(str(payload.resolve()) + os.sep)


def create_venv_offline(payload: Path) -> Path:
    """Create the app venv from the BUNDLED runtime + vendored wheels —
    no host python/pip and no network required."""
    import subprocess
    rt = bundled_python(payload)
    venv = payload / "venv"
    if rt is None:
        raise SystemExit("bundled runtime missing — package incomplete")
    if (venv.exists() or venv.is_symlink()) and not _app_venv_ok(payload, venv):
        print(f"[install] rebuilding relocated/stale venv: {venv}")
        _remove_buildbot_venv(payload, venv)
    if not venv.exists():
        subprocess.check_call([str(rt), "-m", "venv", str(venv)])
    subprocess.check_call([
        str(venv / "bin" / "pip"), "install", "--no-index",
        "--find-links", str(payload / "3rdparty" / "python-wheels"),
        "-r", str(payload / "requirements.txt")])
    return venv


if __name__ == "__main__":
    main()
