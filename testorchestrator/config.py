"""Application configuration.

Persistent configuration, certificates, and application data live outside the
replaceable application binaries. Override any value through ``TO_*``
environment variables or an instance config file.
"""

import os
import sys
from pathlib import Path

from .install_identity import (
    DATABASE_FILENAME, LEGACY_LINUX_CONFIG_DIR,
    LEGACY_WINDOWS_PROGRAMDATA_DIR_NAME, LINUX_CONFIG_DIR,
    WINDOWS_PROGRAMDATA_DIR_NAME)


def _load_env_file():
    """Load the platform env file written by the installer.

    systemd sources ``/etc/arktos-cryosphere/web.env`` via ``EnvironmentFile=``;
    the pre-rename /etc/testorchestrator path remains a compatibility fallback.
    Task Scheduler has no equivalent, so Windows installs must load
    ``%ProgramData%\\Arktos Cryosphere\\testorchestrator.env`` themselves;
    the pre-rename TestOrchestrator directory remains a compatibility fallback.
    Real environment variables always win (setdefault) so the file only supplies
    values not already injected.
    """
    candidates = []
    if sys.platform.startswith("win"):
        pd = os.environ.get("ProgramData", r"C:\ProgramData")
        candidates.append(
            Path(pd) / WINDOWS_PROGRAMDATA_DIR_NAME / "testorchestrator.env")
        candidates.append(
            Path(pd) / LEGACY_WINDOWS_PROGRAMDATA_DIR_NAME /
            "testorchestrator.env")
    else:
        candidates.append(Path(LINUX_CONFIG_DIR) / "web.env")
        candidates.append(Path(LEGACY_LINUX_CONFIG_DIR) / "web.env")
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip())
        break


_load_env_file()

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = Path(os.environ.get("TO_INSTANCE_DIR", BASE_DIR / "instance"))

# Test-harness contamination safeguard: when the pytest session sentinel
# is present (exported by tests/conftest.py and inherited by every child
# process), instance resolution must never fall back to the checkout
# instance directory — that is the owner development instance. Normal
# operation is unaffected: the sentinel never exists outside test runs.
def _pytest_guard_active():
    """File-based execution boundary: each pytest session writes its own
    .pytest-instance-guard.<pid> file into the checkout root. The guard is
    active while ANY sentinel with a live PID exists — overlapping sessions
    therefore cannot remove each other's protection, and a crashed session's
    stale file goes inert with its PID instead of blocking normal operation.
    Unlike an environment variable, files survive fully cleared child
    environments (`env -i`): no test subprocess can resolve the owner
    instance while any session is alive. Normal operation is unaffected
    because no sentinel files exist outside test sessions."""
    try:
        candidates = list(BASE_DIR.glob(".pytest-instance-guard*"))
    except OSError:
        return False
    for sentinel in candidates:
        # accept both "<pid>" files and legacy ".pytest-instance-guard"
        try:
            pid = int(sentinel.read_text().strip())
        except (OSError, ValueError):
            continue
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            return True  # exists but owned by another user — still alive
        except (ProcessLookupError, OverflowError):
            continue
    return False


if "TO_PYTEST_INSTANCE_GUARD" in os.environ or _pytest_guard_active():
    _resolved = Path(os.environ.get("TO_INSTANCE_DIR", str(BASE_DIR / "instance"))).resolve()
    _owner = (BASE_DIR / "instance").resolve()
    if _resolved == _owner or _owner in _resolved.parents:
        raise RuntimeError(
            "test safeguard: instance resolution fell back to the checkout "
            "instance dir inside a pytest-instrumented process (environment "
            "cleared or overridden). Refusing to continue.")
    INSTANCE_DIR = _resolved


def _database_uri() -> str:
    """Resolve the configured database URI at process start.

    ``TO_DATABASE_URI`` always wins for service-manager controlled installs.
    Without it, the administrator-approved migration workflow may persist a
    restart-bound URI in ``instance/database.uri`` (mode 0600) or in
    ``TO_DATABASE_URI_FILE`` when overridden. The file is read only at boot —
    changing it never live-switches a running process.
    """
    env_uri = os.environ.get("TO_DATABASE_URI")
    if env_uri:
        return env_uri
    path = Path(os.environ.get(
        "TO_DATABASE_URI_FILE", str(INSTANCE_DIR / "database.uri")))
    try:
        stored = path.read_text(encoding="utf-8").strip()
    except OSError:
        stored = ""
    if stored:
        return stored
    # The database file name is intentionally stable across the product
    # rename; install_identity.DATABASE_FILENAME documents why.
    return f"sqlite:///{INSTANCE_DIR / DATABASE_FILENAME}"


class Config:
    """Base configuration suitable for local development."""

    # A random key is generated per process when TO_SECRET_KEY is unset, which
    # invalidates sessions on restart. Production deployments MUST set it via
    # the environment or instance config.
    SECRET_KEY = os.environ.get("TO_SECRET_KEY")

    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Session hardening. Cookies are Secure by default because production
    # traffic is always HTTPS through the frontend; local development over plain HTTP
    # sets TO_SECURE_COOKIES=0 explicitly.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("TO_SECURE_COOKIES", "1") == "1"
    PERMANENT_SESSION_LIFETIME_HOURS = int(
        os.environ.get("TO_SESSION_LIFETIME_HOURS", "8")
    )
    PREFERRED_URL_SCHEME = "https"

    # Waitress binds loopback only; the frontend is the sole public entry point.
    # v1.8: internal app port defaults to 18080 (public HTTP owns 8080).
    WAITRESS_LISTEN = os.environ.get("TO_WAITRESS_LISTEN", "127.0.0.1:18080")

    # Proxy handling: forwarding headers are honoured only from these peers
    # (the local frontend hop). Anything else is untrusted.
    TRUSTED_PROXY_IPS = tuple(
        ip.strip()
        for ip in os.environ.get("TO_TRUSTED_PROXIES", "127.0.0.1,::1").split(",")
        if ip.strip()
    )

    WTF_CSRF_TIME_LIMIT = None  # CSRF token lifetime is bound to the session.

    # Protected storage for imported/generated private keys (OS ACLs 0700,
    # keys 0600). Lives in application data, never in the repo, images, or
    # Git exports (CERT03).
    CERT_DIR = Path(
        os.environ.get("TO_CERT_DIR", str(INSTANCE_DIR / "certs"))
    )

    # Optional installer path (v1.8 §2): when set before first provisioning,
    # replaces the Admin/Admin bootstrap credential outright. >= 12 chars.
    ADMIN_INITIAL_PASSWORD = os.environ.get("TO_ADMIN_PASSWORD")

    # Login bootstrap rate limit (attempts per window, per username).
    LOGIN_RATE_LIMIT_ATTEMPTS = 5
    LOGIN_RATE_LIMIT_WINDOW_S = 60



_SUPPORTED_BACKENDS = ("sqlite", "postgresql")


def backend_name() -> str:
    """The configured database backend family ("sqlite" or "postgresql")."""
    return _validate_backend_uri(Config.SQLALCHEMY_DATABASE_URI)


def _validate_backend_uri(uri: str) -> str:
    """Validate the database URI's backend, loudly.

    SQLite is the default. PostgreSQL requires an explicit psycopg driver
    in the URI (postgresql+psycopg://) — a bare postgresql:// silently
    resolves to whatever SQLAlchemy picks up first, which is an operator
    surprise. Anything else is unsupported in 2.8.0.
    """
    scheme = uri.split(":", 1)[0]
    base = scheme.split("+", 1)[0]
    if base == "sqlite":
        return "sqlite"
    if base == "postgresql":
        if "+" not in scheme or "psycopg" not in scheme:
            raise ValueError(
                "postgresql backend requires an explicit psycopg driver in "
                "the URI, e.g. postgresql+psycopg://user:pass@host/db")
        return "postgresql"
    raise ValueError(
        f"unsupported database backend {base!r} — supported: "
        + ", ".join(_SUPPORTED_BACKENDS))


# Validate at import time: a misconfigured backend must fail fast at boot,
# not after migrations have partially run.
backend_name()
