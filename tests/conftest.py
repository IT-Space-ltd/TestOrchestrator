import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os as _early_os
import tempfile as _early_tempfile
if not _early_os.environ.get("TO_INSTANCE_DIR"):
    _early_os.environ["TO_INSTANCE_DIR"] = str(Path(_early_tempfile.mkdtemp(
        prefix="to-pytest-session-instance-")))

from testorchestrator import create_app
from testorchestrator.config import Config
from testorchestrator.extensions import db as _db
from testorchestrator.models import Role, User
from testorchestrator.settings import mark_setup_complete


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test-secret-key"
    WTF_CSRF_ENABLED = False  # CSRF exercised separately in browser QA.
    SESSION_COOKIE_SECURE = False


import os as _os
import pytest as _pytest

# SQLite-specific migration-inspection tests create their own sqlite
# engine file and assert on sqlite_master — they cannot run against
# PostgreSQL and are honestly skipped in PG verification mode rather
# than rewritten to fake portability.
sqlite_only = _pytest.mark.skipif(
    _os.environ.get("TO_TEST_DATABASE_URI", "").startswith("postgresql"),
    reason="sqlite-specific migration inspection — PG chain verified separately")


import types as _types

_pg_state = sys.modules.setdefault(
    "_to_pg_test_state",
    _types.SimpleNamespace(schemas={}, keys=set(), apps=[]))
_pg_schemas = _pg_state.schemas
_pg_schema_keys = _pg_state.keys
_pg_apps = _pg_state.apps


def _pg_connect(uri, autocommit=True):
    import psycopg
    from sqlalchemy.engine import make_url
    url = make_url(uri)
    return psycopg.connect(host=url.host, port=url.port or 5432,
                           dbname=url.database, user=url.username,
                           password=url.password, autocommit=autocommit)


def _pg_uri_for(tmp_path, db_name="test.db"):
    """PostgreSQL test isolation: one schema per test database inside the
    shared test database, selected through the connection search_path. Enabled
    only when TO_TEST_DATABASE_URI points at PostgreSQL — a test-
    environment facility approved for verification, never product code."""
    import os
    uri = os.environ.get("TO_TEST_DATABASE_URI", "")
    if not uri.startswith("postgresql"):
        return None
    key = str(tmp_path / db_name)
    schema = _pg_schemas.get(key)
    if schema is None:
        import hashlib
        import re
        digest = hashlib.sha256(key.encode()).hexdigest()[:12]
        stem = re.sub(r"[^a-z0-9]", "_", tmp_path.name.lower())[:44]
        schema = f"t_{digest}_{stem}"
        conn = _pg_connect(uri)
        try:
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        except Exception as exc:
            if (getattr(exc, "sqlstate", "") not in ("42P06", "23505")
                    and "already exists" not in str(exc)):
                raise
        finally:
            conn.close()
        _pg_schemas[key] = schema
    _pg_schema_keys.add(key)
    sep = "&" if "?" in uri else "?"
    return f"{uri}{sep}options=-csearch_path%3D{schema}"


@pytest.fixture(autouse=True)
def _pg_test_cleanup():
    _pg_schema_keys.clear()
    yield
    apps = []
    while _pg_apps:
        app = _pg_apps.pop()
        if app not in apps:
            apps.append(app)
    for application in apps:
        with application.app_context():
            _db.session.remove()
            engines = list(_db.engines.values())
        for engine in engines:
            engine.dispose()
    import os
    uri = os.environ.get("TO_TEST_DATABASE_URI", "")
    if uri.startswith("postgresql") and _pg_schema_keys:
        try:
            conn = _pg_connect(uri)
            conn.execute("SET lock_timeout = '5s'")
            conn.execute("SET statement_timeout = '15s'")
            for key in sorted(_pg_schema_keys):
                schema = _pg_schemas.pop(key, None)
                if schema:
                    conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            conn.close()
        except Exception as exc:
            print(f"PG test schema cleanup failed: {exc}")
    _pg_schema_keys.clear()


# ---------------------------------------------------------------------------
# Fail-closed owner-instance safeguard (incident 2026-12-01).
# The repository instance/ directory is the owner development instance.
# Before this guard, any test creating an app without explicit instance
# configuration silently shared it — activation files and create_all
# schema reached the owner database. Now app creation inside a pytest
# process REFUSES to resolve to the owner instance path, regardless of
# missing or incorrect configuration.
# ---------------------------------------------------------------------------
_OWNER_INSTANCE = (Path(__file__).resolve().parent.parent / "instance").resolve()

# Default-safe subprocess inheritance: a bare `python -m testorchestrator`
# spawned from a test inherits this process environment. Without a scratch
# value here it would resolve instance/ in the repo checkout — the owner
# instance. Exporting a session scratch dir makes missing configuration
# safe-by-inheritance; explicit per-test overrides still win inside
# make_app. Incorrect configuration pointing at the owner instance is
# refused by the in-process guard below for direct creation, and any
# subprocess carrying the owner path requires deliberate action.
import tempfile as _tempfile
if not _os.environ.get("TO_INSTANCE_DIR"):
    _SESSION_SCRATCH_INSTANCE = Path(_tempfile.mkdtemp(
        prefix="to-pytest-session-instance-"))
    _os.environ["TO_INSTANCE_DIR"] = str(_SESSION_SCRATCH_INSTANCE)
_os.environ["TO_PYTEST_INSTANCE_GUARD"] = "1"

# Per-session sentinel file: overlapping sessions each write their own,
# remove only their own, and protection persists while ANY live session
# remains. Fully cleared subprocess environments cannot bypass it.
_sentinel = (Path(__file__).resolve().parent.parent
             / f".pytest-instance-guard.{_os.getpid()}")
_sentinel.write_text(str(_os.getpid()))


@pytest.fixture(scope="session", autouse=True)
def _remove_instance_guard_sentinel():
    yield
    try:
        _sentinel.unlink()  # ONLY this session's own file
    except OSError:
        pass

import os as _os_guard
import testorchestrator as _to_pkg

_real_create_app = _to_pkg.create_app


def _resolve_instance_dir():
    env_dir = _os_guard.environ.get("TO_INSTANCE_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    from testorchestrator.config import INSTANCE_DIR as _cfg_inst
    return Path(_cfg_inst).resolve()


def _guarded_create_app(config_object=Config, *args, **kwargs):
    resolved = _resolve_instance_dir()
    if resolved == _OWNER_INSTANCE or _OWNER_INSTANCE in resolved.parents:
        raise RuntimeError(
            "fail-closed test safeguard: refusing to create an app whose "
            f"instance dir resolves into the owner instance ({resolved}). "
            "Set TO_INSTANCE_DIR to a test-owned scratch directory — "
            "make_app() does this automatically.")
    return _real_create_app(config_object, *args, **kwargs)


_to_pkg.create_app = _guarded_create_app
create_app = _guarded_create_app


import os as os
def _owner_instance_snapshot():
    """Inspectable owner-instance state used by the integrity guard."""
    import hashlib
    try:
        listing = sorted(os.listdir(_OWNER_INSTANCE))
    except OSError:
        return None
    snap = {"listing": listing, "files": {}}
    for name in ("testorchestrator.db", "secret.key", "s.key",
                 "last-backup.json", "restart-request.json",
                 "restart-helper.py", "app.db"):
        p = _OWNER_INSTANCE / name
        if p.exists() and p.stat().st_size < 64 * 1024 * 1024:
            snap["files"][name] = hashlib.sha256(p.read_bytes()).hexdigest()
        else:
            snap["files"][name] = "ABSENT"
    return snap


def _owner_instance_fingerprint(snapshot=None):
    """Integrity fingerprint of owner-instance state — database, config,
    keys and the instance root listing. Records additions and deletions
    as well as content changes (the root listing is part of the hash)."""
    import hashlib, json
    snapshot = _owner_instance_snapshot() if snapshot is None else snapshot
    if snapshot is None:
        return None
    return hashlib.sha256(json.dumps(
        snapshot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _owner_instance_diff(before, after):
    if before is None or after is None:
        return "owner instance unreadable"
    parts = []
    if before["listing"] != after["listing"]:
        added = sorted(set(after["listing"]) - set(before["listing"]))
        removed = sorted(set(before["listing"]) - set(after["listing"]))
        parts.append(f"root listing added={added} removed={removed}")
    changed = sorted(k for k in before["files"]
                     if before["files"][k] != after["files"].get(k))
    if changed:
        parts.append("changed tracked files=" + ",".join(changed))
    return "; ".join(parts) or "undetermined difference"


@pytest.fixture(scope="session", autouse=True)
def _owner_instance_integrity():
    before_snapshot = _owner_instance_snapshot()
    fingerprint = _owner_instance_fingerprint(before_snapshot)
    yield
    after_snapshot = _owner_instance_snapshot()
    problems = []
    for name in ("database.uri", "postgresql-activation-pending.json",
                 "postgresql-migration-state.json"):
        if (_OWNER_INSTANCE / name).exists():
            problems.append(f"contamination file present: instance/{name}")
    if (fingerprint is not None
            and _owner_instance_fingerprint(after_snapshot) != fingerprint):
        detail = _owner_instance_diff(before_snapshot, after_snapshot)
        problems.append(
            "owner instance state changed during test session "
            f"({detail})")
    if problems:
        raise AssertionError(
            "OWNER INSTANCE INTEGRITY VIOLATION: " + "; ".join(problems))


def make_app(tmp_path, db_name="test.db", **overrides):
    pg_uri = _pg_uri_for(tmp_path, db_name)
    if pg_uri:
        class Cfg(TestConfig):
            SQLALCHEMY_DATABASE_URI = pg_uri
    else:
        class Cfg(TestConfig):
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / db_name}"

    for key, value in overrides.items():
        setattr(Cfg, key, value)
    # Per-test instance isolation: without this, every scratch app shares
    # the repository instance dir — migration activation tests have already
    # written database.uri/activation markers into it once. Instance state
    # must never leak across tests or into the owner instance.
    import os as _os
    instance_dir = tmp_path / "instance"
    instance_dir.mkdir(exist_ok=True)
    prev = _os.environ.get("TO_INSTANCE_DIR")
    _os.environ["TO_INSTANCE_DIR"] = str(instance_dir)
    try:
        application = create_app(Cfg)
    finally:
        if prev is None:
            _os.environ.pop("TO_INSTANCE_DIR", None)
        else:
            _os.environ["TO_INSTANCE_DIR"] = prev
    _pg_apps.append(application)
    return application


def seed_users(app, setup_complete=True):
    with app.app_context():
        _db.create_all()
        for role in Role:
            user = User(username=role.value, role=role)
            user.set_password("TestPassword-12345")
            _db.session.add(user)
        _db.session.commit()
        if setup_complete:
            mark_setup_complete()


@pytest.fixture(autouse=True)
def _local_buildbot(tmp_path, monkeypatch):
    """Dispatch tests run the real state machine against a local
    subprocess stand-in for the Buildbot master — same submit/poll/
    cancel/collect contract, no live master needed. Tests that patch
    BuildbotAdapter.from_settings with their own probe still win."""
    from testorchestrator import buildbot_cfg
    from testorchestrator.adapters.buildbot import BuildbotAdapter
    from tests.bb_local_stub import LocalBuildbotStub
    home = tmp_path / "bb-stub"
    home.mkdir(exist_ok=True)
    stub = LocalBuildbotStub(home)
    monkeypatch.setattr(BuildbotAdapter, "from_settings",
                        classmethod(lambda cls: stub))
    monkeypatch.setattr(buildbot_cfg, "home", lambda: home)


@pytest.fixture(autouse=True)
def _isolated_secret_key(tmp_path, monkeypatch):
    """Each test gets its own secrets key — the bootstrap-provisioned
    buildbot-api credential is encrypted under the SAME key the test
    then reads with (a mid-test key swap would rightly surface as
    'cannot be decrypted')."""
    monkeypatch.setenv("TO_SECRET_KEY_FILE", str(tmp_path / "secret.key"))


@pytest.fixture()
def app(tmp_path):
    application = make_app(tmp_path)
    with application.app_context():
        _db.create_all()
        # Test mode: mandatory-orchestration off (no live backend in
        # CI) — the durable dispatch path is exercised directly instead.
        from testorchestrator import settings as _s
        _s.set("buildbot_mandatory", False)
        # Buildbot is the sole orchestrator — a test install always has
        # the loopback endpoint/home configured (the LocalBuildbotStub
        # autouse fixture stands in for the master).
        _s.update({"buildbot_endpoint": "http://bb-stub",
                   "buildbot_home": ""})
        _db.session.commit()
    seed_users(application)
    yield application


@pytest.fixture()
def fresh_app(tmp_path):
    """Simulates a fresh installation: empty DB, setup not completed."""
    from testorchestrator.bootstrap import ensure_bootstrap_admin

    application = make_app(tmp_path, "fresh.db")
    with application.app_context():
        _db.create_all()
        ensure_bootstrap_admin()  # installer provisioning path
    yield application


@pytest.fixture(autouse=True)
def _clear_rate_limiter():
    """The login rate limiter is process-global; reset between tests."""
    from testorchestrator.bootstrap import _attempts

    _attempts.clear()
    yield
    _attempts.clear()


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, username, password="TestPassword-12345", **kwargs):
    # A POST to /login while already authenticated is a no-op redirect, so
    # switching users requires logging out first.
    client.post("/logout")
    return client.post(
        "/login", data={"username": username, "password": password},
        follow_redirects=True, **kwargs,
    )


@pytest.fixture()
def login_as(client):
    def _login(role_value):
        return login(client, role_value)

    return _login


@pytest.fixture()
def ready_ops(app):
    """Satisfy launch-time operational prerequisites: an eligible
    worker, a verified engine on it, and a verified publishing repo.
    Tests asserting the *gate itself* must NOT use this fixture."""
    with app.app_context():
        from datetime import datetime, timezone
        from testorchestrator.execution import (Runner,
                                                RuntimeConnection)
        from testorchestrator.settings import set as _s
        from testorchestrator.extensions import db as _db
        from testorchestrator import readiness
        r = Runner(name="ops-worker", os_arch="linux/amd64",
                   heartbeat_at=datetime.now(timezone.utc))
        _db.session.add(r)
        _db.session.flush()
        rt = RuntimeConnection(name="ops-kre", runner_id=r.id,
                               executable_path="/opt/kre/katalonc",
                               detected_version="9.0.0")
        _db.session.add(rt)
        _db.session.flush()
        readiness.record_verified(f"engine_{rt.id}",
                                  readiness._engine_fp(rt))
        _s("publish_repo_url", "https://ops.example/repo.git")
        readiness.record_verified("publishing",
                                  readiness._pub_fp())
        _db.session.commit()


@pytest.fixture(autouse=True)
def _test_licence(monkeypatch):
    """Suite-wide licence-status stub — application licensing is
    informational (never gates behaviour); status handling itself is
    exercised in test_licensing.py / test_licence_enforcement.py
    against the real checks."""
    monkeypatch.setattr(
        "testorchestrator.licensing.usable", lambda *a, **k: True)
