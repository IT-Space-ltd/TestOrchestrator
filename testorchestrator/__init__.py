"""TestOrchestrator — Flask application factory.

Architecture notes (v1.0–v1.6 foundation + v1.7 About/branding):

- Server-rendered Jinja2 templates, locally bundled CSS, minimal vanilla JS.
- Waitress is the production WSGI server bound to 127.0.0.1:8080; the Cheroot web tier is
  the public HTTPS reverse proxy. The Flask development server is never used
  in production.
- Integrations (Buildbot, reporting-labs, KRE, updater) live behind
  adapters in ``testorchestrator.adapters`` and run outside request handlers.
"""

import importlib.util
import os
import secrets
import sys
from datetime import timedelta
from pathlib import Path

from flask import Flask, render_template


# Vendored reporting-labs (MIT, 0.1.17) lives at
# <package-root>/3rdparty/reporting_labs in BOTH the source checkout and
# the installed payload (the installer copies 3rdparty/ wholesale). A
# scoped meta-path finder resolves only the ``reporting_labs`` name from
# there — no other 3rdparty directory becomes importable (they are not
# Python packages but could otherwise surface as namespace packages),
# and the vendored copy deterministically wins over any stray
# site-packages install. No PYTHONPATH or manual copy is ever required.
class _VendoredReportingLabs:
    _PKG = (Path(__file__).resolve().parent.parent
            / "3rdparty" / "reporting_labs")

    def find_spec(self, fullname, path=None, target=None):
        if fullname != "reporting_labs" \
                or not (self._PKG / "__init__.py").is_file():
            return None
        return importlib.util.spec_from_file_location(
            "reporting_labs", self._PKG / "__init__.py",
            submodule_search_locations=[str(self._PKG)])


sys.meta_path.insert(0, _VendoredReportingLabs())

from .config import BASE_DIR, Config, INSTANCE_DIR
from .extensions import csrf, db, login_manager, migrate
from .release import load_release_metadata
from .install_identity import LINUX_PAYLOAD_DIR
from .security import TrustedProxyFix, security_headers


def _configure_secret_key(app):
    if app.config["SECRET_KEY"]:
        return
    app.config["SECRET_KEY"] = secrets.token_hex(32)
    app.logger.warning(
        "TO_SECRET_KEY is not set; generated an ephemeral development key. "
        "Set TO_SECRET_KEY in the instance configuration for production."
    )


def _prepare_instance_storage(app):
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    cert_dir = Path(app.config["CERT_DIR"])
    cert_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(cert_dir, 0o700)


def _git_checkout_metadata():
    git_dir = Path(BASE_DIR) / ".git"
    if not git_dir.exists():
        return {}
    import subprocess
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short=8", "HEAD"], cwd=BASE_DIR,
            capture_output=True, text=True, timeout=5).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"], cwd=BASE_DIR,
            capture_output=True, text=True, timeout=5).stdout.strip())
    except Exception:
        return {}
    return {"dev_mode": True, "running_commit": commit,
            "tree_dirty": dirty} if commit else {}


def _configure_release_metadata(app):
    metadata = load_release_metadata(BASE_DIR)
    checkout = _git_checkout_metadata()
    app.config["RELEASE_METADATA"] = (dict(metadata, **checkout)
                                      if checkout else metadata)


def _configure_jinja_helpers(app):
    from datetime import datetime as datetime_class, timezone as timezone_class
    import re
    app.jinja_env.globals["now"] = datetime_class.now
    app.jinja_env.globals["today"] = (
        lambda: datetime_class.now(timezone_class.utc).date())
    css = Path(BASE_DIR) / "testorchestrator/static/css/app.css"
    app.jinja_env.globals["app_v"] = (
        str(int(css.stat().st_mtime)) if css.exists() else "0")
    js = Path(BASE_DIR) / "testorchestrator/static/js/case-selector.js"
    app.jinja_env.globals["js_v"] = (
        str(int(js.stat().st_mtime)) if js.exists() else "0")
    app.jinja_env.filters["regex_replace"] = (
        lambda value, pattern, replacement: re.sub(
            pattern, replacement, str(value)))

    # Delta D15: one server-side safe Markdown renderer shared by TM
    # pages, previews, print output and generated HTML documents.
    from .tm.rich_text import render_markdown, render_markdown_inline
    app.jinja_env.filters["rich_text"] = render_markdown
    app.jinja_env.filters["rich_text_inline"] = render_markdown_inline
    from .tm.execution_progress import execution_progress_chart
    app.jinja_env.filters["execution_progress_chart"] = execution_progress_chart


def _guard_report_definition_schema(app):
    with app.app_context():
        from sqlalchemy import inspect as sqlalchemy_inspect
        try:
            inspector = sqlalchemy_inspect(db.engine)
            if not inspector.has_table("report_definitions"):
                return
            columns = {column["name"] for column in inspector.get_columns(
                "report_definitions")}
            if "project_id" in columns:
                raise RuntimeError(
                    "Obsolete report_definitions schema detected: this "
                    "database applied the short-lived unreleased "
                    "project-scoped c5 migration. Restore the pre-upgrade "
                    "backup or export/recreate those definitions; the "
                    "application will not silently reinterpret or drop them.")
        except RuntimeError:
            raise
        except Exception:
            pass


def _startup_maintenance_cleanup(app):
    try:
        with app.app_context():
            from . import backup
            backup.cleanup_staging(app)
            backup.ensure_setup_token(app)
            import json
            try:
                operation = json.loads(
                    backup._maintenance_flag(app).read_text()).get(
                        "operation", "")
            except Exception:
                operation = "settings-restore"
            if operation != "postgresql-migration":
                backup._exit_maintenance(app)
            from . import pgmigrate
            pgmigrate.complete_activation_if_needed(app)
    except Exception:
        pass


def _register_licence_routes(app):
    @app.route("/licence", methods=["GET"])
    def licence_status_page():
        from . import licensing
        from .auth.forms import LicenceActivationForm
        status, best, _ = licensing.current_status()
        return render_template("auth/licence.html",
                               form=LicenceActivationForm(),
                               status=status, best=best)

    @app.route("/licence-activate", methods=["POST"])
    def licence_activate():
        from . import licensing
        from flask import redirect, request
        from .auth.forms import LicenceActivationForm
        from .bootstrap import rate_limit_exceeded
        from .models import record_audit
        ip = request.headers.get("X-Forwarded-For",
                                 request.remote_addr or "?")
        if rate_limit_exceeded(f"licence-activate:{ip}"):
            return "Too many attempts. Try again shortly.", 429
        form = LicenceActivationForm()
        if form.validate_on_submit() and not form.website.data:
            ok, _msg = licensing.add(form.licence_code.data,
                                     actor="licence-activate")
            record_audit("licence-activate",
                         "accepted" if ok else "rejected")
            if ok:
                return redirect("/login")
        return redirect("/licence")


def _register_user_loader():
    @login_manager.user_loader
    def load_user(user_id):
        from flask import session
        from . import models
        user = db.session.get(models.User, int(user_id))
        if user is None or not user.is_active:
            return None
        if session.get("session_version") != user.session_version:
            return None
        return user

def _register_blueprints(app):
    """Register UI, API and module blueprints in dependency order."""
    from . import models  # noqa: F401  (register models with SQLAlchemy)
    from . import sso  # noqa: F401  (register external_identities)
    # logs defines OperationalLog — it must register with the shared
    # metadata HERE, not lazily inside the logs routes: create_all
    # consumers (dev instances, tests, first-run setup) otherwise miss
    # the operational_logs table and the admin logs page 500s.
    from . import logs  # noqa: F401
    from .auth import auth_bp
    from .main import main_bp
    from .system import system_bp
    from .portal import portal_bp
    from .api import api_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(system_bp)
    from .sso_routes import bp as sso_bp
    app.register_blueprint(sso_bp)
    from .ingest import ingest_bp
    app.register_blueprint(ingest_bp)
    from . import ci_routes  # noqa: F401 — must import BEFORE
    # registering portal_bp: its routes attach to that blueprint.
    app.register_blueprint(portal_bp)
    app.register_blueprint(api_bp)
    csrf.exempt(api_bp)
    from .ingest import ingest_bp as _ingest_bp_csrf
    csrf.exempt(_ingest_bp_csrf)
    from .sso_admin import sso_admin_bp
    app.register_blueprint(sso_admin_bp)
    from .directory_routes import directory_bp
    app.register_blueprint(directory_bp)
    from .system.setup_routes import setup_bp
    app.register_blueprint(setup_bp)
    from .tm import tm_bp
    from .tm import routes as _tm_routes  # noqa: F401 — attach routes
    from .tm import spec_routes as _tm_spec  # noqa: F401
    from .tm import kw_routes as _tm_kw  # noqa: F401
    from .tm import plan_routes as _tm_plan  # noqa: F401
    from .tm import adoption_routes as _tm_adoption  # noqa: F401
    from .tm import exec_routes as _tm_exec  # noqa: F401
    from .tm import assign_routes as _tm_assign  # noqa: F401
    from .tm import report_routes as _tm_reports  # noqa: F401
    from .tm import workspace_report_routes as _tm_workspace_reports  # noqa: F401
    from .tm import import_routes as _tm_import  # noqa: F401
    from .tm import xml_routes as _tm_xml  # noqa: F401
    from .tm import req_routes as _tm_req  # noqa: F401
    from .tm import review_routes as _tm_review  # noqa: F401
    from .tm import audit_review_routes as _tm_audit_review  # noqa: F401
    from .tm import rel_routes as _tm_relations  # noqa: F401
    from .tm import watch_routes as _tm_watch  # noqa: F401
    from .tm import template_routes as _tm_templates  # noqa: F401
    from .tm import cf_routes as _tm_cf  # noqa: F401
    from .tm import inventory_routes as _tm_inventory  # noqa: F401
    from .tm import attachment_routes as _tm_attachments  # noqa: F401
    from .tm import copy_routes as _tm_copy  # noqa: F401
    from .tm import document_routes as _tm_documents  # noqa: F401
    from .tm import link_routes as _tm_links  # noqa: F401
    from .tm import intake_routes as _tm_intake  # noqa: F401
    from .tm import storage_routes as _tm_storage  # noqa: F401
    from .tm import baseline_routes as _tm_baselines  # noqa: F401
    from .tm import issue_routes as _tm_issues  # noqa: F401
    from .tm import repo_routes as _tm_repositories  # noqa: F401
    from .tm import ers_routes as _tm_requirement_sources  # noqa: F401
    from .tm import api_token_routes as _tm_api_tokens  # noqa: F401
    from .tm import api_routes as _tm_api_routes  # noqa: F401
    from .tm import baseline_api_routes as _tm_baseline_api  # noqa: F401
    from .tm import xml_api_routes as _tm_xml_api  # noqa: F401
    from .tm import extension_routes as _tm_extensions  # noqa: F401
    app.register_blueprint(tm_bp)
    app.register_blueprint(_tm_api_routes.tm_api_bp)
    csrf.exempt(_tm_api_routes.tm_api_bp)



def _module_gate():
    from .modules import module_gate_response
    return module_gate_response()


def _module_context():
    """Module state for templates, fail-closed to pre-module TO-only shape."""
    from . import modules as _modules
    try:
        return {"module_states": _modules.states(),
                "modules_enabled": _modules.is_enabled}
    except Exception:
        # Pre-migration/bootstrap states must never break rendering —
        # the pre-module product behaviour is TO-on/TM-off.
        return {"module_states": {"to": True, "tm": False},
                "modules_enabled": lambda m: m == "to"}


def _remember_workspace(response):  # NOSONAR — Flask after_request handlers must return the response object even when it is unchanged.
    """WS-03: remember the last workspace passively and best-effort."""
    from . import modules as _modules
    try:
        from flask import request as _req
        from flask_login import current_user as _cu
        if not _cu.is_authenticated:
            return response
        ws = _modules.workspace_for_path(_req.path)
        if ws and getattr(_cu, "last_workspace", "") != ws:
            _cu.last_workspace = ws
            db.session.commit()
    except Exception:
        pass  # remembering is best-effort, never breaks a response
    return response


def _workspace_context():
    """Workspace identity and access flags for the application shell."""
    from . import modules as _modules
    from flask import request as _req
    from flask_login import current_user as _cu
    try:
        ws = _modules.shell_workspace_for_path(_cu, _req.path)
        return {
            "current_workspace": ws,
            "home_workspace": ws or _modules.continuity_workspace(_cu),
            "nav_workspace": _modules.navigation_workspace_for_path(
                _cu, _req.path),
            "workspace_switch_visible": (
                _cu.is_authenticated and _modules.switch_visible(_cu)),
            "tm_access": _cu.is_authenticated
                and _modules.effective_tm_access(_cu),
            "to_access": _cu.is_authenticated
                and _modules.effective_to_access(_cu),
        }
    except Exception:
        return {"current_workspace": "to", "home_workspace": "to",
                "nav_workspace": "to",
                "workspace_switch_visible": False,
                "tm_access": False, "to_access": True}


def _healthz():
    """Install/instance identity probe for installer verification."""
    from flask import current_app, jsonify
    meta = current_app.config.get("RELEASE_METADATA", {})
    return jsonify({
        "status": "ok",
        "install_id": os.environ.get("TO_INSTALL_ID", ""),
        "version": meta.get("version", ""),
        "build": meta.get("build", ""),
    })


def _assign_audit_request_context():
    """Allocate correlation ids used by every structured audit row."""
    import uuid
    from flask import g, session
    from flask_login import current_user as _cu
    if not getattr(g, "audit_request_id", ""):
        g.audit_request_id = uuid.uuid4().hex
    if _cu.is_authenticated and not session.get("audit_session_id"):
        session["audit_session_id"] = uuid.uuid4().hex


def _alarm_banner_context():
    """Active installation alarms for administrator shell rendering.

    This context must fail closed before the alarm migration exists: setup,
    backup/restore and upgrade paths cannot be made unrenderable by the very
    alarm surface intended to report operational trouble.
    """
    empty = {"system_alarm_banner_items": [], "system_alarm_banner_count": 0}
    try:
        from flask_login import current_user as _cu
        if not _cu.is_authenticated or not getattr(_cu, "is_admin", False):
            return empty
        from .alarms import alarm_banner_context
        return alarm_banner_context()
    except Exception:
        return empty


def _register_module_and_workspace_hooks(app):
    """Register module gates, workspace context and the health probe."""
    app.before_request(_assign_audit_request_context)
    app.before_request(_module_gate)
    app.context_processor(_module_context)
    app.after_request(_remember_workspace)
    app.context_processor(_workspace_context)
    app.context_processor(_alarm_banner_context)
    app.route("/healthz", methods=["GET"])(_healthz)


def create_app(config_object=Config) -> Flask:
    app = Flask(__name__, instance_path=os.environ.get(
        "TO_INSTANCE_DIR", str(INSTANCE_DIR)))
    app.config.from_object(config_object)
    _configure_secret_key(app)
    app.permanent_session_lifetime = timedelta(
        hours=app.config["PERMANENT_SESSION_LIFETIME_HOURS"]
    )
    _prepare_instance_storage(app)
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    _configure_release_metadata(app)
    _configure_jinja_helpers(app)
    from .branding import (PRODUCT_DISPLAY_NAME, TM_DISPLAY_NAME,
                           TO_DISPLAY_NAME)
    from .settings_catalog import SETTINGS_GROUPS, settings_breadcrumb
    app.jinja_env.globals.update(
        product_display_name=PRODUCT_DISPLAY_NAME,
        tm_display_name=TM_DISPLAY_NAME,
        to_display_name=TO_DISPLAY_NAME,
        settings_nav_groups=SETTINGS_GROUPS,
        settings_breadcrumb=settings_breadcrumb,
    )
    # Per-user display zone: event instants render in the signed-in
    # user's saved IANA zone with a numeric offset and zone name; non-UTC
    # zones are paired once with the same instant in UTC (never a `Z`).
    from . import usertz as _utz
    app.jinja_env.filters["localtime"] = (
        lambda dt: _utz.fmt_instant(dt, _utz.request_tz()) or "—")
    app.jinja_env.filters["localtime_short"] = (
        lambda dt: _utz.fmt_instant(dt, _utz.request_tz(),
                                    seconds=False) or "—")
    app.jinja_env.filters["localtime_short_parts"] = (
        lambda dt: _utz.fmt_instant_parts(dt, _utz.request_tz(),
                                          seconds=False))
    app.jinja_env.filters["localdate"] = (
        lambda dt: _utz.fmt_local_date(dt, _utz.request_tz()) or "—")
    app.jinja_env.globals["TZ_NAME"] = _utz.request_tz_name
    app.jinja_env.globals["UTC_ISO"] = _utz.utc_iso

    app.wsgi_app = TrustedProxyFix(
        app.wsgi_app, app.config["TRUSTED_PROXY_IPS"]
    )
    app.after_request(security_headers)

    _register_blueprints(app)

    from .audit_foundation import (AuditReasonRequired, AuditWriteError,
                                   install_audit_change_tracking)
    install_audit_change_tracking()

    @app.errorhandler(AuditWriteError)
    def _audit_write_failed(exc):
        from flask import jsonify, request
        db.session.rollback()
        message = str(exc) or "Action refused because the audit record could not be written."
        if request.path.startswith("/tm/api/"):
            return jsonify({"error": {
                "kind": "audit_write_failed", "message": message,
                "details": {}}}), 500, {}
        return message, 500, {"Content-Type": "text/plain; charset=utf-8"}

    @app.errorhandler(AuditReasonRequired)
    def _audit_reason_required(exc):
        from flask import jsonify, request
        db.session.rollback()
        if request.path.startswith("/tm/api/"):
            return jsonify({"error": {
                "kind": "validation", "message": str(exc),
                "details": {"code": "audit_reason_required"}}}), 400, {}
        return str(exc), 400, {"Content-Type": "text/plain; charset=utf-8"}

    # Module registry gate (OFF-02): any endpoint owned by a switched-off
    # module answers with a clear "module disabled" response — never a
    # crash or a blank page, and no module data. Registered before the
    # bootstrap/network gates so disabled-module responses are consistent
    # in every installation state.
    _register_module_and_workspace_hooks(app)

    # Agent API is bearer-token authenticated, not session-based — CSRF
    # does not apply (no cookies honoured by this surface).

    # v1.8 bootstrap + network gates (loopback-only until setup completes and
    # external access is enabled; host allowlist; forced password change).
    # Provisioning happens inside the request gate, not here — a CLI/migration
    # invocation must never try to write users before the schema is current.
    # Migration consistency guard: the unreleased intermediate c5 revision
    # briefly used project-scoped definitions. That pushed shape must never be
    # silently reinterpreted as the final private/shared model.
    _guard_report_definition_schema(app)

    from .bootstrap import install_gates

    install_gates(app)

    # Log-export temp files from a previous life: mark stale jobs and
    # remove their files + orphaned .part fragments at startup, so a
    # crashed writer never leaves protected exports lying around.
    try:
        with app.app_context():
            from . import logexport
            logexport.purge_expired()
    except Exception:
        pass  # pre-migration DBs — next request retries anyway

    # Fresh-install restore token + staged-restore cleanup: the token is
    # issued only while the system has no users (one-time, local file,
    # time-limited); expired staged uploads are removed on boot so a
    # restart cannot leave them behind.
    _startup_maintenance_cleanup(app)

    # ---- licence status (informational only) ----
    # The application licence is NOT an enforcement gate: every route and
    # operation works regardless of licence state. The only visible effect
    # of an absent/invalid licence is the "This version is not supported"
    # notice rendered on the login page (auth/routes.py).
    # Bounded upload ceiling. Backup restore is the largest portal upload:
    # format v2 can contain Drumlin database rows plus small default-local
    # file objects, while backup.py enforces the same hard parse/payload cap.
    app.config.setdefault("MAX_CONTENT_LENGTH", 64 * 1024 * 1024)

    _register_licence_routes(app)


    _register_user_loader()

    register_cli(app)
    return app


def _seed_password(role, dev_defaults: bool, dev_passwords):
    env_name = f"TO_SEED_{role.name}_PASSWORD"
    password = os.environ.get(env_name)
    if not password and dev_defaults:
        password = dev_passwords[role]
    return env_name, password


def _upsert_seed_user(user_model, role, username: str, env_name: str,
                      password: str) -> None:
    import click
    if len(password) < 12:
        raise click.ClickException(
            f"{env_name}: password must be at least 12 characters"
        )
    user = user_model.query.filter_by(username=username).first()
    if user is None:
        user = user_model(username=username, role=role)
        db.session.add(user)
    user.set_password(password)
    db.session.commit()
    click.echo(f"seeded {username} ({role.label})")


def _run_seed_users(dev_defaults: bool) -> None:
    import click
    from .models import Role, User

    # The Admin account is owned by the v1.8 bootstrap flow
    # (Admin/Admin -> mandatory change); seeding only covers the
    # remaining roles.
    dev_passwords = {
        Role.TEST_MANAGER: "DevOnly-Manager!1",
        Role.TESTER: "DevOnly-Tester!1",
        Role.PO: "DevOnly-Po!1",
    }
    usernames = {
        Role.TEST_MANAGER: "manager",
        Role.TESTER: "tester",
        Role.PO: "po",
    }

    for role, username in usernames.items():
        env_name, password = _seed_password(
            role, dev_defaults, dev_passwords)
        if not password:
            click.echo(f"skip {username}: set {env_name} or --dev-defaults")
            continue
        _upsert_seed_user(User, role, username, env_name, password)

    if dev_defaults:
        click.echo(
            "WARNING: development-only passwords in use. Rotate before "
            "any real deployment."
        )


def _register_core_cli(app: Flask) -> None:
    import click

    @app.cli.command("seed-users")
    @click.option(
        "--dev-defaults",
        is_flag=True,
        help="Use documented development-only passwords (NOT for production).",
    )
    def seed_users(dev_defaults: bool) -> None:
        """Create the four role accounts.

        Passwords come from TO_SEED_<ROLE>_PASSWORD environment variables.
        --dev-defaults is a development convenience only.
        """
        _run_seed_users(dev_defaults)

    @app.cli.command("health")
    def health() -> None:
        """Exit 0 when the app and its database are reachable (installer use)."""
        db.session.execute(db.text("SELECT 1"))
        click.echo("ok")

    @app.cli.command("evidence-prune")
    @click.option("--apply", "apply_", is_flag=True,
                  help="Actually remove orphans (default: dry-run report).")
    def evidence_prune(apply_: bool) -> None:
        """Report/remove orphan evidence dirs under managed roots —
        dirs owned by no Execution row (confirm-crash remnants etc.).
        Dry-run by default; pass --apply to delete."""
        import json as _json
        from . import evidence
        report = evidence.prune_orphans(dry_run=not apply_)
        click.echo(_json.dumps(report, indent=2))

    @app.cli.command("worker")
    @click.option("--once", is_flag=True,
                  help="Process the durable outbox once and exit.")
    def worker(once: bool) -> None:
        """Durable dispatch/sync worker — runs OUTSIDE request handlers
        (handoff §7): outbox events, runner assignment, reconciliation."""
        from . import dispatch
        if once:
            click.echo(f"processed: {dispatch.worker_once()}")
        else:
            click.echo("worker loop started (Ctrl-C to stop)")
            dispatch.worker_loop()

    @app.cli.command("agent")
    @click.option("--portal", required=True, help="Portal base URL, e.g. https://tests.example.com")
    @click.option("--token", required=True, help="Issued agent bearer token (toa_...)")
    @click.option("--work-root", default=None, help="Agent workspace directory")
    @click.option("--once", is_flag=True)
    def agent(portal, token, work_root, once):
        """Remote runner agent (§6): polls for assigned executions and
        invokes the operator-installed KRE on this machine. Never installs
        or updates KRE itself."""
        from pathlib import Path
        from . import agent as agent_mod
        root = Path(work_root or INSTANCE_DIR / "agent-work")
        root.mkdir(parents=True, exist_ok=True)
        agent_mod.run(portal, token, root, once=once)


def _register_kre_cli(app: Flask) -> None:
    import click

    @app.cli.command("kre-smoke")
    @click.argument("executable")
    @click.option("--timeout", default=30, type=int)
    def kre_smoke(executable, timeout):
        """Probe an EXISTING KRE installation (§5, A01 prerequisite).

        Probe ONLY: runs ``<exe> -version`` and reports the detected
        version. It never starts project tests, never installs, and never
        licenses anything. For a real smoke execution use ``flask
        kre-exec`` with an explicitly selected suite.
        """
        from pathlib import Path
        from .adapters import kre as kre_adapter
        exe = str(Path(executable).resolve())
        try:
            version = kre_adapter.probe_version(exe, timeout=timeout)
            click.echo(f"probe: detected version {version}")
        except kre_adapter.KreError as exc:
            raise click.ClickException(str(exc))
        click.echo(
            "Verify the detected version matches the installed/licensed "
            "KRE before registering the runtime connection."
        )

    @app.cli.command("kre-exec")
    @click.argument("executable")
    @click.option("--project", required=True, help="Katalon project dir")
    @click.option("--suite", required=True,
                  help="Suite path, e.g. 'Test Suites/Smoke'")
    @click.option("--profile", default="default",
                  help="Execution profile name")
    @click.option("--browser", default="Chrome (headless)",
                  help="KRE browserType value")
    @click.option("--org-id", default="",
                  help="Numeric Katalon organization ID")
    @click.option("--timeout", default=300, type=int)
    def kre_exec(executable, project, suite, profile, browser, org_id,
                 timeout):
        """Direct smoke EXECUTION against an EXISTING KRE install (§5):
        one console invocation of the explicitly selected suite into an
        isolated report dir under the instance dir. Bypasses
        portal/Buildbot entirely — it is NOT the A01 acceptance run,
        only a CLI check of the console arguments against the installed
        KRE version. Example:

            flask kre-exec /opt/katalon/katalonc --project /srv/proj \\
                --suite "Test Suites/Smoke" --browser "Chrome (headless)"
        """
        from pathlib import Path
        from .adapters import kre as kre_adapter
        exe = str(Path(executable).resolve())
        work = Path(app.instance_path) / "kre-exec"
        work.mkdir(parents=True, exist_ok=True)
        report_dir = work / "Reports"
        args = kre_adapter.build_args(
            executable=exe, project_path=str(Path(project).resolve()),
            suite_path=suite, report_dir=str(report_dir),
            profile=profile, browser=browser, org_id=org_id)
        click.echo(f"argv: {' '.join(args)}")
        result = kre_adapter.run_invocation(args, work / "logs",
                                          timeout_s=timeout)
        reports = kre_adapter.discover_reports(report_dir)
        click.echo(f"exit={result.exit_status} canceled={result.canceled} "
                   f"timeout={result.timed_out}")
        click.echo(f"reports discovered: {[r.name for r in reports]}")
        click.echo("NOTE: pass/fail verdict requires real JUnit output; "
                   "this smoke run only proves invocation + collection.")


def _validate_buildbot_credential(app: Flask, credential_ref: str) -> None:
    import click
    from .secrets_store import read_secret
    try:
        read_secret(app, credential_ref)
    except Exception as exc:
        raise click.ClickException(
            f"credential reference unusable: {exc}")


def _buildbot_settings(endpoint, username, credential_ref, bb_home,
                       pidfile, pb_port, www_port):
    return {
        "buildbot_endpoint": endpoint.rstrip("/"),
        "buildbot_username": username,
        "buildbot_credential_ref": credential_ref,
        "buildbot_home": bb_home,
        "buildbot_pidfile": pidfile or str(
            Path(bb_home) / "master" / "twistd.pid"),
        "buildbot_pb_port": pb_port,
        "buildbot_www_port": www_port,
    }


def _check_buildbot_health() -> str:
    import click
    from .adapters.buildbot import BuildbotAdapter
    try:
        info = BuildbotAdapter.from_settings().health()
    except Exception as exc:
        raise click.ClickException(
            f"Buildbot health check failed: {exc}")
    return f"health: masters={info.get('masters')}"


def _run_buildbot_config(app: Flask, endpoint, username, credential_ref,
                         bb_home, pidfile, pb_port, www_port,
                         check) -> None:
    import click
    from . import settings as settings_mod
    _validate_buildbot_credential(app, credential_ref)
    settings_mod.update(_buildbot_settings(
        endpoint, username, credential_ref, bb_home, pidfile,
        pb_port, www_port))
    click.echo(f"saved buildbot_endpoint={endpoint.rstrip('/')} "
               f"home={bb_home}")
    if check:
        click.echo(_check_buildbot_health())


def _run_diag(root) -> None:
    import click
    import json as _json
    from . import deploy_info
    info = deploy_info.diagnose(Path(root) if root else None)
    click.echo(_json.dumps(info, indent=2))
    if info["mismatch"]:
        raise click.ClickException(
            "deployed-revision mismatch — running code is NOT the "
            "payload tree; sync both trees and restart before "
            "recording evidence")


def _run_network_rollback(app: Flask) -> None:
    import click
    from .netconf import rollback_config, NetApplyError
    try:
        result = rollback_config(app)
    except NetApplyError as exc:
        raise click.ClickException(str(exc))
    click.echo(f"rolled back: {result['restored']}")


def _run_set_admin_password(password: str) -> None:
    import click
    from .models import User
    from .settings import mark_setup_complete
    if len(password) < 12:
        raise click.ClickException("password must be >= 12 characters")
    admin = User.query.filter_by(username="Admin").first()
    if admin is None:
        raise click.ClickException("no bootstrap Admin exists")
    admin.set_password(password)
    admin.must_change_password = False
    admin.session_version += 1
    mark_setup_complete()
    from .settings import set as _set
    if password != "Admin":
        _set("admin_bootstrap_replaced", "yes")
    db.session.commit()
    click.echo("Admin password set; setup marked complete.")


def _run_git_restore(project_id: str) -> None:
    import click
    from . import gitsync
    try:
        restored = gitsync.restore_definitions(project_id)
    except Exception as exc:
        raise click.ClickException(str(exc))
    click.echo(f"restored: {restored}")


def _register_operational_cli(app: Flask) -> None:
    import click

    @app.cli.command("buildbot-config")
    @click.option("--endpoint", default="http://127.0.0.1:8010",
                help="loopback REST endpoint the adapter talks to")
    @click.option("--username", default="to-api")
    @click.option("--credential-ref", required=True,
                  help="SecretRef holding the REST API password")
    @click.option("--home", "bb_home", required=True,
                  help="master dir (master.cfg/secrets.json/staging/)")
    @click.option("--pidfile", default="",
                  help="twistd.pid used to signal reconfig")
    @click.option("--pb-port", type=int, default=9989)
    @click.option("--www-port", type=int, default=8010)
    @click.option("--check", is_flag=True,
                  help="Probe /api/v2/masters after saving")
    def buildbot_config(endpoint, username, credential_ref, bb_home,
                        pidfile, pb_port, www_port, check):
        """Point the portal at the Buildbot master. The REST API is
        loopback-only — the adapter is its sole client. The credential
        is referenced by SecretRef NAME only."""
        _run_buildbot_config(
            app, endpoint, username, credential_ref, bb_home,
            pidfile, pb_port, www_port, check)

    @app.cli.command("diag")
    @click.option("--root", default="",
                  help="install root to compare payload tree against "
                       "(default: cwd)")
    def diag(root):
        """Deployed-revision diagnostic: the exact code this process
        imported vs the payload tree deploys write to. Catches the
        stale-tree mismatch where a deployment is a no-op for the
        running services — run this before recording acceptance
        evidence."""
        _run_diag(root)

    @app.cli.command("network-rollback")
    def network_rollback():
        """Local recovery: restore the last known good network
        configuration when the UI is unreachable (staged-apply
        rollback — takes effect on the next service start)."""
        _run_network_rollback(app)

    @app.cli.command("set-admin-password")
    @click.argument("password")
    def set_admin_password(password):
        """Headless bootstrap: replace the Admin bootstrap credential from
        the local console (v1.8). Marks setup complete and revokes any
        bootstrap session."""
        _run_set_admin_password(password)

    @app.cli.command("git-restore")
    @click.argument("project_id")
    def git_restore(project_id):
        """Restore versioned definitions from the export repo (§11, A08)."""
        _run_git_restore(project_id)

def _register_update_cli(app: Flask) -> None:
    import click

    @app.cli.command("update-apply")
    @click.argument("bundle_dir")
    @click.option("--key", "pubkey", default=None,
                  help="trusted public key (default TO_UPDATE_KEY)")
    @click.option("--live", "live_dir", default=LINUX_PAYLOAD_DIR)
    @click.option("--drain-timeout", default=120, type=int)
    def update_apply(bundle_dir, pubkey, live_dir, drain_timeout):
        """Wired update lifecycle (§14): verify -> drain -> backup -> stage
        -> activate -> health check -> recover on failure. Local CLI, no
        web UI required."""
        import os
        from pathlib import Path
        from . import updater
        bundle = Path(bundle_dir)
        key = Path(pubkey or os.environ.get("TO_UPDATE_KEY", ""))
        if not key.exists():
            raise click.ClickException("trusted update key not found")
        try:
            updater.verify_bundle(bundle, key)
            click.echo("bundle signature+digests verified")
            from .audit_integrity import AUDIT_MIGRATION_MAINTENANCE_MESSAGE
            click.echo(AUDIT_MIGRATION_MAINTENANCE_MESSAGE)
            if not updater.drain(drain_timeout):
                raise updater.UpdateError("drain timeout — active runs remain")
            click.echo("drained")
            result = updater.apply_update(
                app, bundle, bundle / "payload", key,
                Path(INSTANCE_DIR) / "update-staged")
            click.echo(f"staged v{result['version']} (backup {result['backup']})")
            act = updater.activate(
                Path(INSTANCE_DIR) / "update-staged", Path(live_dir),
                Path(INSTANCE_DIR) / "backups")
            click.echo(f"activated; previous at {act['retired']}")
            if not updater.health_check(app):
                rec = updater.recover(Path(result["backup"]), Path(live_dir))
                click.echo(f"health check FAILED — recovered: {rec}")
                raise click.ClickException("health check failed; rolled back")
            click.echo("health check ok — update complete")
        except updater.UpdateError as exc:
            raise click.ClickException(str(exc))

    @app.cli.command("update-recover")
    @click.argument("backup_tar")
    @click.option("--into", "target", default=LINUX_PAYLOAD_DIR)
    def update_recover(backup_tar, target):
        """Offline recovery: restore a backup tarball without the web UI."""
        from pathlib import Path
        from . import updater
        click.echo(updater.recover(Path(backup_tar), Path(target)))


def register_cli(app: Flask) -> None:
    """Register operational command groups."""
    _register_core_cli(app)
    _register_kre_cli(app)
    _register_operational_cli(app)
    _register_update_cli(app)
