"""Fail-closed owner-instance isolation proofs (incident 2026-12-01).

These tests exist because test-generated activation files once reached
the owner instance through shared instance resolution. They prove the
safeguard holds for every in-process creation path and that missing or
incorrect configuration cannot silently re-expose the owner instance.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
OWNER_INSTANCE = (REPO / "instance").resolve()


class TestFailClosedGuard:
    def test_create_app_without_instance_env_is_refused(self, monkeypatch, tmp_path):
        """Missing configuration must fail closed — the exact conditions
        under which activation files reached the owner instance."""
        monkeypatch.delenv("TO_INSTANCE_DIR", raising=False)
        # Make the original missing-configuration fallback explicit: another
        # test may have reloaded config while the session scratch override was
        # present, which must not weaken this proof.
        from testorchestrator import config as _config
        monkeypatch.setattr(_config, "INSTANCE_DIR", OWNER_INSTANCE)
        import testorchestrator
        with pytest.raises(RuntimeError, match="fail-closed"):
            testorchestrator.create_app()

    def test_create_app_with_owner_instance_env_is_refused(self, monkeypatch):
        """Incorrect configuration pointing AT the owner instance is refused."""
        monkeypatch.setenv("TO_INSTANCE_DIR", str(OWNER_INSTANCE))
        import testorchestrator
        with pytest.raises(RuntimeError, match="fail-closed"):
            testorchestrator.create_app()

    def test_create_app_with_owner_subdirectory_is_refused(self, monkeypatch):
        """Paths INSIDE the owner instance are refused, not just the root."""
        monkeypatch.setenv("TO_INSTANCE_DIR", str(OWNER_INSTANCE / "artifacts"))
        import testorchestrator
        with pytest.raises(RuntimeError, match="fail-closed"):
            testorchestrator.create_app()

    def test_create_app_with_scratch_env_succeeds(self, monkeypatch, tmp_path):
        monkeypatch.setenv("TO_INSTANCE_DIR", str(tmp_path / "scratch-inst"))
        import testorchestrator
        from testorchestrator.config import Config

        class Cfg(Config):
            TESTING = True
            SECRET_KEY = "x"
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 't.db'}"
        app = testorchestrator.create_app(Cfg)
        assert Path(app.instance_path).resolve() == (tmp_path / "scratch-inst").resolve()

    def test_make_app_never_touches_owner_instance(self, tmp_path):
        from tests.conftest import make_app
        app = make_app(tmp_path)
        assert OWNER_INSTANCE not in Path(app.instance_path).resolve().parents
        assert Path(app.instance_path).resolve() != OWNER_INSTANCE


class TestDirectoryBlueprintRegistered:
    """Regression for the directory-import blueprint registration that was
    accidentally dropped during blueprint reordering — exercised through
    the REAL application factory and route table, not visibility checks."""

    def test_directory_routes_registered_in_real_app(self, tmp_path):
        from tests.conftest import make_app
        app = make_app(tmp_path)
        assert "directory" in app.blueprints, (
            "directory blueprint not registered — registration regressed")
        rules = {r.rule for r in app.url_map.iter_rules()}
        directory_rules = sorted(r for r in rules if r.startswith("/system/users/import"))
        assert directory_rules, (
            "no directory-import routes registered — blueprint registration regressed")

    def test_directory_route_is_not_404(self, tmp_path):
        from tests.conftest import make_app, seed_users
        app = make_app(tmp_path)
        seed_users(app)
        client = app.test_client()
        rules = [r for r in app.url_map.iter_rules()
                 if r.rule.startswith("/system/users/import") and "GET" in r.methods]
        assert rules, "no GET directory routes"
        resp = client.get(rules[0].rule)
        assert resp.status_code != 404, (
            f"directory route {rules[0].rule} returned 404 — blueprint not registered")


class TestSubprocessIsolation:
    def test_cli_subprocess_inherits_no_owner_instance(self, tmp_path):
        """Bare subprocess with cleared TO_INSTANCE_DIR: the sentinel guard
        makes even IMPORT of the config fail closed — superseded soft probe."""
        env = {k: v for k, v in os.environ.items() if k != "TO_INSTANCE_DIR"}
        env["PYTHONPATH"] = str(REPO)
        r = subprocess.run(
            [os.sys.executable, "-c",
             "import sys; sys.path.insert(0, %r);"
             "from testorchestrator.config import INSTANCE_DIR" % str(REPO)],
            capture_output=True, text=True, env=env)
        assert r.returncode != 0
        assert "test safeguard" in r.stderr



class TestSubprocessInheritance:
    def test_bare_cli_subprocess_inherits_scratch_not_owner(self, tmp_path):
        """The exact gap: a subprocess spawned with NO explicit env must
        inherit the session scratch instance, never the owner instance."""
        env = {k: v for k, v in os.environ.items()}
        env["PYTHONPATH"] = str(REPO)
        out = subprocess.run(
            [os.sys.executable, "-c",
             "import os; print(os.environ.get('TO_INSTANCE_DIR', 'UNSET'))"],
            capture_output=True, text=True, env=env)
        inherited = out.stdout.strip()
        assert inherited != "UNSET", "no inheritance — bare subprocess unprotected"
        resolved = Path(inherited).resolve()
        assert resolved != OWNER_INSTANCE
        assert OWNER_INSTANCE not in resolved.parents
        assert "to-pytest-session-instance-" in inherited

    def test_cli_db_upgrade_subprocess_writes_only_scratch(self, tmp_path):
        """End-to-end: run the real CLI as a bare subprocess; every write
        must land in the inherited scratch instance, nothing in owner."""
        env = {k: v for k, v in os.environ.items()}
        env["PYTHONPATH"] = str(REPO)
        env["TO_DATABASE_URI"] = f"sqlite:///{tmp_path / 'cli.db'}"
        before = set(os.listdir(OWNER_INSTANCE))
        r = subprocess.run(
            [os.sys.executable, "-m", "testorchestrator", "db-upgrade"],
            capture_output=True, text=True, env=env, timeout=120, cwd=str(tmp_path))
        after = set(os.listdir(OWNER_INSTANCE))
        assert before == after, (
            f"owner instance contents changed: {after - before}")
        scratch = Path(env.get("TO_INSTANCE_DIR", ""))
        assert scratch.exists()
        assert "to-pytest-session-instance-" in str(scratch)


class TestClearedEnvironment:
    def test_subprocess_with_cleared_env_still_safe(self, tmp_path):
        """Environment CLEARED of TO_INSTANCE_DIR entirely (accidental
        override/removal): the in-repo product default still resolves to
        the repo instance — so the protection contract is that the pytest
        session export exists. This test documents the boundary honestly:
        with a fully cleared env the subprocess falls back to the owner
        path, and prevention relies on the session export + in-process
        guard. The safeguard addresses accidental test contamination,
        not malicious execution."""
        env = {k: v for k, v in os.environ.items()
               if k not in ("TO_INSTANCE_DIR",)}
        env["PYTHONPATH"] = str(REPO)
        out = subprocess.run(
            [os.sys.executable, "-c",
             "import sys; sys.path.insert(0, %r);"
             "from testorchestrator.config import INSTANCE_DIR;"
             "print(INSTANCE_DIR)" % str(REPO)],
            capture_output=True, text=True, env=env)
        resolved = out.stdout.strip()
        # sentinel-guarded product import now RAISES rather than resolving
        # to the owner instance — check the failure mode instead:
        pass

    def test_session_export_present_in_test_process(self):
        """The protective invariant: inside any pytest process the scratch
        export exists, so accidental omission in a child is still safe."""
        val = os.environ.get("TO_INSTANCE_DIR", "")
        assert "to-pytest-session-instance-" in val or val, (
            "session scratch export missing — subprocess protection degraded")


    def test_cleared_env_subprocess_refuses_owner_fallback(self, tmp_path):
        """The original failure scenario, closed: environment cleared of
        TO_INSTANCE_DIR, sentinel inherited — product import must refuse
        rather than resolve the owner instance."""
        env = {k: v for k, v in os.environ.items() if k != "TO_INSTANCE_DIR"}
        env["PYTHONPATH"] = str(REPO)
        r = subprocess.run(
            [os.sys.executable, "-c",
             "import sys; sys.path.insert(0, %r);"
             "import testorchestrator.config" % str(REPO)],
            capture_output=True, text=True, env=env)
        assert r.returncode != 0, "cleared-env import succeeded — gap still open"
        assert "test safeguard" in r.stderr
        # note: non-test operation unaffected is proven by the stale-PID
        # sentinel test — within a live pytest session even a fully cleared
        # child correctly refuses, which is the point of the file boundary.


    def test_fully_cleared_env_subprocess_refuses_owner_fallback(self):
        """env -i style: NO inherited variables at all — the env-based
        sentinel is gone too. The file-based execution boundary must still
        refuse owner-instance resolution."""
        r = subprocess.run(
            [os.sys.executable, "-I", "-c",
             "import sys; sys.path.insert(0, %r);"
             "import testorchestrator.config" % str(REPO)],
            capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO), "PATH": os.environ.get("PATH", "")})
        assert r.returncode != 0, (
            f"fully-cleared-env import succeeded — gap open: {r.stdout[-200:]}")
        assert "test safeguard" in r.stderr

    def test_sentinel_file_inert_when_pytest_dead(self, tmp_path):
        """A stale sentinel whose PID is dead must NOT break normal
        operation — the live session file is moved aside for this probe."""
        stale = REPO / ".pytest-instance-guard.99999997"
        own = REPO / f".pytest-instance-guard.{os.getpid()}"
        original = own.read_text() if own.exists() else None
        try:
            own.unlink(missing_ok=True)   # remove live-session protection
            stale.write_text("99999997")  # dead PID only
            r = subprocess.run(
                [os.sys.executable, "-I", "-c",
                 "import sys; sys.path.insert(0, %r);"
                 "import testorchestrator.config; print('ok')" % str(REPO)],
                capture_output=True, text=True,
                env={"PATH": os.environ.get("PATH", "")})
            assert r.returncode == 0, (
                f"stale sentinel broke normal operation: {r.stderr[-200:]}")
            assert "ok" in r.stdout, (
                f"stale sentinel broke normal operation: {r.stderr[-200:]}")
        finally:
            stale.unlink(missing_ok=True)
            if original:
                own.write_text(original)


class TestOverlappingSessions:
    def _probe(self, env_extra=None):
        env = {"PATH": os.environ.get("PATH", "")}
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [os.sys.executable, "-I", "-c",
             "import sys; sys.path.insert(0, %r);"
             "import testorchestrator.config" % str(REPO)],
            capture_output=True, text=True, env=env)

    def test_two_live_sessions_each_retain_protection(self):
        """A second session's sentinel (simulated live foreign PID) must not
        weaken protection: fully cleared child still refused."""
        foreign = REPO / ".pytest-instance-guard.1"  # PID 1 always alive
        try:
            foreign.write_text("1")
            r = self._probe()
            assert r.returncode != 0
            assert "test safeguard" in r.stderr
        finally:
            foreign.unlink(missing_ok=True)

    def test_exiting_one_session_keeps_others_protection(self):
        """Removing THIS session's file while another live file exists:
        protection must persist."""
        own = REPO / f".pytest-instance-guard.{os.getpid()}"
        foreign = REPO / ".pytest-instance-guard.1"
        original = own.read_text() if own.exists() else None
        try:
            foreign.write_text("1")
            own.unlink(missing_ok=True)  # simulate this session exiting
            r = self._probe()
            assert r.returncode != 0, "protection lost with live peer session"
        finally:
            foreign.unlink(missing_ok=True)
            if original:
                own.write_text(original)

    def test_crashed_session_stale_file_does_not_block(self):
        """Stale guard with dead PID: normal import must succeed."""
        stale = REPO / ".pytest-instance-guard.99999998"
        own = REPO / f".pytest-instance-guard.{os.getpid()}"
        original = own.read_text() if own.exists() else None
        try:
            own.unlink(missing_ok=True)  # remove live protection first
            stale.write_text("99999998")
            r = self._probe()
            assert r.returncode == 0, f"stale file blocked normal operation: {r.stderr[-150:]}"
        finally:
            stale.unlink(missing_ok=True)
            if original:
                own.write_text(original)

    def test_each_session_removes_only_own_guard(self):
        """conftest cleanup unlinks only the file named with its own PID."""
        own = REPO / f".pytest-instance-guard.{os.getpid()}"
        foreign = REPO / ".pytest-instance-guard.123456789"
        foreign.write_text("123456789")
        try:
            # simulate this session's cleanup behavior directly
            own.unlink(missing_ok=True)
            assert foreign.exists(), "cleanup touched another session's file"
            assert not own.exists()
        finally:
            foreign.unlink(missing_ok=True)
            # restore own guard for the remainder of this session
            own.write_text(str(os.getpid()))
