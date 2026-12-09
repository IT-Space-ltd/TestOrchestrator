"""Frozen application command interface (§7) — one binary, all roles.

    toctl web [--listen HOST:PORT]   production WSGI (Waitress, loopback)
    toctl worker                     dispatch/outbox worker (flask worker)
    toctl db-upgrade                 alembic upgrade to head
    toctl readiness [--url URL]      app + units probe (exit 0/3)
    toctl backup --to DIR            state backup -> backup-*.tar.gz
    toctl recover --from FILE --into DIR
    toctl install-info               JSON of detected install context
    toctl evidence-prune [--apply]   dry-run/report orphan evidence dirs

Every entry point works in the frozen build — no external python, no
flask CLI, no venv. install.sh and systemd units call `toctl`.
"""

import argparse
import os
import sys
from pathlib import Path


def _app():
    from . import create_app
    return create_app()


def cmd_web(args) -> int:
    from . import frontend
    app = _app()
    if args.listen:
        # Explicit loopback override: bare Waitress probe listener,
        # no public tier (internal/diagnostic use).
        from waitress import serve
        serve(app, listen=args.listen)
    else:
        frontend.serve_production(app)
    return 0


def cmd_worker(args) -> int:
    # The worker is a registered flask CLI command — invoke it in-process.
    import traceback
    app = _app()
    res = app.test_cli_runner().invoke(
        args=["worker"] + list(args.extra or []))
    sys.stdout.write(res.output)
    if res.exception:
        traceback.print_exception(res.exception)
    return res.exit_code or 0


def _migrations_dir() -> str:
    """Alembic scripts path — inside _MEIPASS when frozen, repo root
    otherwise."""
    import sys
    from pathlib import Path
    base = Path(getattr(sys, "_MEIPASS",
                        Path(__file__).resolve().parent.parent))
    return str(base / "migrations")


def cmd_db_upgrade(args) -> int:
    app = _app()
    with app.app_context():
        from flask_migrate import upgrade
        upgrade(directory=_migrations_dir())
    return 0


def cmd_migrate_to_pg(args) -> int:
    """SQLite→PostgreSQL migration using the exact UI implementation.

    The CLI performs connection test + Alembic initialization + verified copy,
    then leaves the system in maintenance mode awaiting explicit activation.
    Activation remains a separate operator decision because it is restart-bound.
    """
    app = _app()
    with app.app_context():
        from sqlalchemy.engine import make_url
        from . import pgmigrate
        if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
            print("migration source is not SQLite", file=sys.stderr)
            return 2
        try:
            url = make_url(args.target)
        except Exception as exc:
            print(f"invalid target URI: {exc}", file=sys.stderr)
            return 2
        if not url.drivername.startswith("postgresql"):
            print("target must be a postgresql+psycopg URI", file=sys.stderr)
            return 2
        query = dict(url.query)
        form = {
            "host": url.host or "",
            "port": str(url.port or 5432),
            "database": url.database or "",
            "username": url.username or "",
            "password": url.password or "",
            "sslmode": query.get("sslmode", "require"),
            "sslrootcert": query.get("sslrootcert", ""),
        }
        try:
            pgmigrate.save_target_config(app, form)
            pgmigrate.test_connection(app)
            pgmigrate.initialize_schema(app)
            if not args.yes:
                print("refusing migration without --yes", file=sys.stderr)
                return 2
            from .backup import maintenance_active, _enter_maintenance
            if maintenance_active(app):
                print("maintenance mode is already active", file=sys.stderr)
                return 2
            _enter_maintenance(app, operation="postgresql-migration")
            import uuid as _uuid
            pgmigrate.write_state(app, phase="migrating", error="",
                                  operation_id=_uuid.uuid4().hex, progress={})

            def progress(**kw):
                table = kw.get("table", "")
                copied = kw.get("rows_copied", 0)
                total = kw.get("total_rows", 0)
                print(f"migrating {table}: {copied}/{total} rows", flush=True)
                pgmigrate.write_state(app, progress=kw)

            verification = pgmigrate._copy_data(
                app, pgmigrate.target_uri(app), progress)
            pgmigrate.write_state(
                app, phase="migrated", verification=verification,
                progress={"rows_copied": verification["row_count"],
                          "total_rows": verification["row_count"]}, error="")
            print("migration verified: "
                  f"{verification['table_count']} tables, "
                  f"{verification['row_count']} rows")
            print("maintenance remains active; activate explicitly in System → "
                  "Database or with the documented restart-bound activation path")
            if args.activate:
                pgmigrate.activate(app)
                print("activation staged — restart web and worker services")
            return 0
        except pgmigrate.MigrationError as exc:
            print(str(exc), file=sys.stderr)
            return 1



def cmd_evidence_prune(args) -> int:
    app = _app()
    res = app.test_cli_runner().invoke(
        args=["evidence-prune"] + (["--apply"] if args.apply else []))
    sys.stdout.write(res.output)
    if res.exception:
        import traceback
        traceback.print_exception(res.exception)
    return res.exit_code or 0


def cmd_readiness(args) -> int:
    import urllib.request
    url = args.url.rstrip("/") + "/login"
    try:
        with urllib.request.urlopen(url, timeout=5):
            pass  # status-only readiness probe; the response body is unused
    except Exception as exc:
        print(f"not ready — {url}: {exc}", file=sys.stderr)
        return 3
    print(f"ready — {url} -> 200")
    return 0


def _port_occupied(url: str, timeout: float = 2.0) -> bool:
    """Is something already listening on the configured app address?
    An occupied port means a fresh install cannot come up — only an
    --upgrade of that existing install may proceed."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    try:
        with socket.create_connection(
                (u.hostname or "127.0.0.1", u.port or 80), timeout=timeout):
            return True
    except OSError:
        return False


def _install_health(url: str, timeout: float = 5.0) -> dict:
    """GET <url>/healthz — returns {install_id, version} or {} when the
    service is not actually up."""
    import json as _json
    import urllib.request
    try:
        with urllib.request.urlopen(
                url.rstrip("/") + "/healthz", timeout=timeout) as r:
            return _json.loads(r.read().decode())
    except Exception:
        return {}


def _expected_build(payload_dir) -> str:
    """Build string the just-installed payload claims — from the payload's
    own release/release.json, not the running code."""
    import json as _json
    from pathlib import Path
    for rel in (("app", "release", "release.json"),
                ("release", "release.json")):
        try:
            return _json.loads(
                (Path(payload_dir) / Path(*rel))
                .read_text(encoding="utf-8")).get("build", "")
        except Exception:
            continue
    return ""


def _verify_install(args, install_id: str,
                    expected_build: str = "") -> int:
    """Readiness tied to THIS install AND THIS build: the health endpoint
    must answer with the install_id written into web.env AND the build
    stamped into the installed payload — a foreign listener or a stale
    process of the previous build can never satisfy verification."""
    health = _install_health(args.url)
    if not health:
        print("[install] INCOMPLETE — service did not start or is not "
              "reachable; units staged but readiness not verified "
              "(start the service, then re-run `toctl readiness`)",
              file=sys.stderr)
        return 4
    if not health.get("install_id") or not health.get("build"):
        print("[install] FAILED — health endpoint answered without "
              "install/build identity; refusing to treat it as this "
              "installation", file=sys.stderr)
        return 4
    if install_id and health.get("install_id") != install_id:
        print("[install] FAILED — a different TestOrchestrator instance "
              "answers on the configured port; refusing to claim its "
              "readiness for this install", file=sys.stderr)
        return 4
    if expected_build and health.get("build") != expected_build:
        print(f"[install] FAILED — the answering service runs build "
              f"{health.get('build')!r} but this install wrote build "
              f"{expected_build!r} — a stale process of the previous "
              "build is still bound; the new build is not active",
              file=sys.stderr)
        return 4
    print(f"[install] ready — install {install_id[:8]} "
          f"build {health.get('build', '?')}")
    return 0


def cmd_backup(args) -> int:
    from pathlib import Path
    app = _app()
    with app.app_context():
        from .updater import backup_state
        out = backup_state(Path(args.to),
                           [Path(app.instance_path),
                            app.config["CERT_DIR"]])
        print(out)
    return 0


def cmd_recover(args) -> int:
    from pathlib import Path
    from .updater import recover
    res = recover(Path(args.from_file), Path(args.into))
    print(res)
    return 0



def _run_toctl(cmd: list, env: dict, timeout: int = 900):
    """Re-execute this CLI for env-dependent steps — env is resolved
    at the CHILD's import time (module constants bind at import).
    Frozen: sys.executable IS toctl. Source: python toctl.py."""
    import subprocess
    if getattr(sys, "frozen", False):
        argv = [sys.executable, *cmd]
    else:
        argv = [sys.executable,
                str(Path(__file__).resolve().parent.parent / "toctl.py"),
                *cmd]
    return subprocess.run(argv, env=env, capture_output=True,
                          text=True, timeout=timeout)


def cmd_install_info(args) -> int:
    import json
    app = _app()
    print(json.dumps({"instance": app.instance_path,
                      "db": app.config["SQLALCHEMY_DATABASE_URI"],
                      "cert_dir": str(app.config["CERT_DIR"]),
                      "frozen": bool(getattr(sys, "frozen", False)),
                      "python": sys.executable}, indent=2))
    return 0


# ---------- frozen-package installation (no external python) ----------

def _app_dir() -> "Path":
    """The application payload dir — the onedir containing toctl when
    frozen, else the repo app dir."""
    from pathlib import Path
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent / "app"


def _write_unit(path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)



def _active_to_units() -> list:
    """Names of currently active systemd units matching testorchestrator-*.
    Empty when systemd is unavailable or nothing runs."""
    import shutil, subprocess
    if not shutil.which("systemctl"):
        return []
    r = subprocess.run(
        ["systemctl", "list-units", "--type=service", "--state=active",
         "--no-legend", "--no-pager", "testorchestrator-*"],
        capture_output=True, text=True, check=False)
    return [ln.split()[0] for ln in r.stdout.splitlines()
            if ln.split() and ln.split()[0].startswith("testorchestrator-")]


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


def _payload_processes(payload) -> list:
    """Live processes whose executable or command line references the
    payload tree — survivors of a service stop, or never-managed strays.
    Returns (pid, cmdline) pairs, excluding this installer itself."""
    me = os.getpid()
    found = []
    needle = str(payload)
    inside = needle + os.sep
    proc_root = "/proc"
    if not os.path.isdir(proc_root):
        return found
    for entry in os.listdir(proc_root):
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


def _stop_services_before_copy(payload, dry_run: bool) -> int:
    """Upgrade defense (owner-mandated after the 2.6.0 cell: a survivor
    of an incomplete stop held the payload python busy and the copy
    crashed mid-write, bricking the server). BEFORE anything is
    written: stop every active testorchestrator-* unit, then refuse
    to install while any process still references the payload tree.
    Returns 0 when safe to proceed."""
    import os, shutil, subprocess, time
    if dry_run:
        return 0
    if os.geteuid() == 0 and shutil.which("systemctl"):
        units = _active_to_units()
        if units:
            print(f"[install] stopping running services before the "
                  f"payload copy: {', '.join(units)}")
            subprocess.run(["systemctl", "stop", *units], check=False,
                           stdout=subprocess.DEVNULL)
            time.sleep(3)
    if payload.exists():
        left = _payload_processes(payload)
        if left:
            detail = "; ".join(f"pid {p}: {c}" for p, c in left[:5])
            print(f"[install] FAILED — processes still reference "
                  f"{payload} after the service stop; refusing to "
                  f"overwrite a busy tree. Stop them and re-run: "
                  f"{detail}", file=sys.stderr)
            return 2
    return 0


def cmd_install(args) -> int:
    """Install the frozen package — payload copy, dirs, web.env,
    migrations, unit staging/enable, readiness.

    NO external python, pip, flask CLI, or venv anywhere in this path.
    """
    import os, shutil, subprocess
    from pathlib import Path
    payload = Path(args.payload).resolve()
    data = Path(args.data).resolve()
    config = Path(args.config).resolve()
    app_src = _app_dir()              # the frozen onedir (or app/)
    pkg = app_src.parent              # package root: 3rdparty/deploy here
    toctl = payload / "app" / "toctl"

    # 0) Pre-flight: an occupied app port means a fresh install cannot
    #    come up — only an explicit --upgrade may reuse it. This blocks
    #    the "stale listener returns 200" false-success class entirely.
    if not args.dry_run and _port_occupied(args.url) and not args.upgrade:
        print(f"[install] FAILED — {args.url} already answers; a fresh "
              "install cannot start its service there. If this is an "
              "in-place upgrade pass --upgrade (its readiness is then "
              "verified against this install's id).", file=sys.stderr)
        return 2

    rc = _stop_services_before_copy(payload, args.dry_run)
    if rc:
        return rc

    if not args.dry_run:
        # 1) payload copy — rerun-safe (files overwrite, symlinks kept)
        if app_src.is_dir():          # the onedir -> payload/app
            _copy_tree(app_src, payload / "app")
        # packaging/ carries the downloadable worker assets (Windows
        # .exe, Linux worker tarball, corresponding sources) — without
        # it every frozen install rendered the not-bundled state and
        # the Admin-UI worker download 404'd.
        for item in ("3rdparty", "deploy", "packaging"):
            src = pkg / item
            if src.is_dir():
                _copy_tree(src, payload / item)
        if args.upgrade:
            # 2.0 removes Allure/Node — delete ONLY the app-owned
            # runtime dirs the old payload staged. Never touch
            # system-wide node or stored customer reports.
            for stale in (payload / "3rdparty" / "nodejs",
                          payload / "3rdparty" / "allure3"):
                shutil.rmtree(stale, ignore_errors=True)
        data.mkdir(parents=True, exist_ok=True)
        config.mkdir(parents=True, exist_ok=True)

    # 2) web.env — app-scoped config; writable data lives outside payload
    env_file = config / "web.env"
    # install_id persists across upgrades (it identifies the install
    # LOCATION, not the build) — an upgraded service must answer with
    # the same id but the NEW build; a stale old-build process is
    # detected via the build mismatch instead.
    install_id = ""
    if args.upgrade and env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("TO_INSTALL_ID="):
                install_id = line.split("=", 1)[1].strip()
    install_id = install_id or os.urandom(12).hex()
    env_lines = [
        f"TO_INSTANCE_DIR={data}",
        "TO_SECURE_COOKIES=1",
        f"TO_SECRET_KEY={args.secret_key or os.urandom(24).hex()}",
        f"TO_INSTALL_ID={install_id}",
        # Persisted unconditionally like the legacy installer: the env
        # bridge maps these onto the https_port/http_port settings on
        # first boot — dropping them silently reverts a custom-port
        # install to 443, which a non-root service cannot even bind.
        f"TO_HTTPS_PORT={args.https_port}",
    ]
    if not args.dry_run:
        env_file.write_text("\n".join(env_lines) + "\n")
        os.chmod(env_file, 0o640)

    # 3+4) migrations — as CHILD toctl
    #      processes so env (TO_INSTANCE_DIR) resolves at import.
    if not args.dry_run:
        env = dict(os.environ,
                   TO_INSTANCE_DIR=str(data),
                   TO_SECRET_KEY=env_lines[2].split("=", 1)[1])
        res = _run_toctl(["db-upgrade"], env)
        if res.returncode != 0:
            sys.stderr.write(res.stderr[-2000:])
            print("[install] migration failed", file=sys.stderr)
            return 2
        if res.stderr.strip():
            sys.stderr.write(res.stderr)


    # 5) systemd units — ExecStart on the frozen binary, never flask
    #    CLI or a venv.
    su = args.service_user
    unit_common = (f"[Unit]\nAfter=network.target\n\n"
                   f"[Service]\nType=simple\nUser={su}\nGroup={su}\n"
                   f"WorkingDirectory={payload}\n"
                   f"EnvironmentFile={env_file}\n"
                   f"Restart=on-failure\nRestartSec=5\n"
                   f"NoNewPrivileges=true\nPrivateTmp=true\n"
                   f"ProtectSystem=strict\nProtectHome=true\n"
                   f"ReadWritePaths={data}\n\n"
                   f"[Install]\nWantedBy=multi-user.target\n")
    units = {
        "testorchestrator-web.service":
            ("TestOrchestrator web",
             f"ExecStart={toctl} web\n"
             f"ExecStartPre={toctl} db-upgrade\n"),
        "testorchestrator-worker.service":
            ("TestOrchestrator dispatch worker",
             f"ExecStart={toctl} worker\n"),
    }
    if not args.dry_run:
        for name, (desc, exec_lines) in units.items():
            head = (f"[Unit]\nDescription={desc}\n")
            body = head + unit_common.split("[Unit]\n", 1)[1]
            # put ExecStartPre before ExecStart inside [Service]
            body = body.replace("[Service]\n",
                                "[Service]\n" + exec_lines, 1)
            _write_unit(config / name, body)

    # 6) enable/start when authorized
    if not args.dry_run and not args.no_service_start \
            and os.geteuid() == 0 and shutil.which("systemctl"):
        for name in units:
            shutil.copy2(config / name, f"/etc/systemd/system/{name}")
        subprocess.check_call(["systemctl", "daemon-reload"])
        subprocess.check_call(
            ["systemctl", "enable", "--now", *units.keys()])
        print(f"[install] services enabled+started: "
              f"{', '.join(units)}")
    elif not args.dry_run:
        print("[install] units staged in config — not started; enable "
              "as root when ready (staging ≠ enablement)")

    # 7) readiness — tied to THIS install via its install_id; a foreign
    #    listener can never satisfy it. Non-started installs get an
    #    explicit INCOMPLETE status, never a claimed-ready.
    if not args.dry_run:
        rc = _verify_install(args, install_id,
                             expected_build=_expected_build(payload))
        if rc != 0:
            return rc
    print(f"[install] done — URL https://localhost"
          f"{'' if args.https_port == 443 else ':' + str(args.https_port)}")
    return 0


def _copy_tree(src, dst) -> None:
    import shutil
    dst.mkdir(parents=True, exist_ok=True)
    for m in src.rglob("*"):
        rel = m.relative_to(src)
        t = dst / rel
        if m.is_symlink():
            if t.exists() or t.is_symlink():
                t.unlink()
            t.parent.mkdir(parents=True, exist_ok=True)
            t.symlink_to(m.readlink())
        elif m.is_dir():
            t.mkdir(parents=True, exist_ok=True)
        elif m.is_file():
            t.parent.mkdir(parents=True, exist_ok=True)
            if t.is_symlink():
                t.unlink()
            shutil.copy2(m, t)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Python-interpreter surrogate: dispatch passes sys.executable as
    # the "python" for helper scripts (to_ssh_exec.py et al.) — in the
    # frozen build sys.executable IS this binary, so `toctl script.py
    # args...` must behave like `python script.py args...` or every
    # agentless-SSH execution fails with an argparse usage error.
    if argv and argv[0].endswith(".py") and os.path.isfile(argv[0]):
        import runpy
        script = argv[0]
        sys.argv = [script] + argv[1:]
        runpy.run_path(script, run_name="__main__")
        return 0
    extra = []
    if argv and argv[0] == "worker":
        # forwarded verbatim to the flask worker command — argparse
        # must not consume its --flags
        extra, argv = argv[1:], argv[:1]
    ap = argparse.ArgumentParser(prog="toctl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("web").add_argument("--listen")
    sub.add_parser("worker",
                   help="dispatch/outbox worker (extra args forwarded)")
    sub.add_parser("db-upgrade")
    p = sub.add_parser(
        "migrate-to-pg",
        help="copy SQLite data to an empty PostgreSQL target using the "
             "same implementation as the administrator UI")
    p.add_argument("--target", required=True,
                   help="postgresql+psycopg URI; password is stored in the protected credential store")
    p.add_argument("--yes", action="store_true",
                   help="confirm write suspension and data migration")
    p.add_argument("--activate", action="store_true",
                   help="stage restart-bound PostgreSQL activation after verification")
    p = sub.add_parser(
        "evidence-prune",
        help="list (dry-run) or remove orphan evidence dirs under "
             "managed roots")
    p.add_argument("--apply", action="store_true")
    p = sub.add_parser("readiness"); p.add_argument("--url",
                                                  default="http://127.0.0.1:18080")
    p = sub.add_parser("backup"); p.add_argument("--to", required=True)
    p = sub.add_parser("recover"); p.add_argument("--from", dest="from_file",
                                                required=True)
    p.add_argument("--into", required=True)
    sub.add_parser("install-info")
    p = sub.add_parser(
        "install",
        help="install the frozen package — payload, config, "
             "migrations, services; no external python")
    p.add_argument("--payload", default="/opt/testorchestrator")
    p.add_argument("--data", default="/var/lib/testorchestrator")
    p.add_argument("--config", default="/etc/testorchestrator")
    p.add_argument("--https-port", type=int, default=443)
    p.add_argument("--service-user", default="testorchestrator")
    p.add_argument("--secret-key", default="")
    p.add_argument("--no-service-start", action="store_true")
    p.add_argument("--upgrade", action="store_true",
                   help="in-place upgrade: an occupied app port is "
                        "expected; readiness still verifies the new "
                        "install's own id")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--url", default="http://127.0.0.1:18080")
    p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    args.extra = extra if args.cmd == "worker" else []
    fn = {"web": cmd_web, "worker": cmd_worker, "db-upgrade": cmd_db_upgrade,
          "migrate-to-pg": cmd_migrate_to_pg,
          "evidence-prune": cmd_evidence_prune,
          "readiness": cmd_readiness, "backup": cmd_backup,
          "recover": cmd_recover, "install-info": cmd_install_info,
          "install": cmd_install}
    return fn[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
