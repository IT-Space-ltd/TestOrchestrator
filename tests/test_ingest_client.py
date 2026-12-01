"""Ingestion client auto-detection — fixture tests per CI mapping.
Each fixture: env-var dump → exactly one expected envelope (or a loud
error for ambiguity/absence)."""
import pytest

from tools.ingest_client_load import load_client

client = load_client()


JENKINS_ENV = {
    "JENKINS_URL": "https://jenkins.example/",
    "JOB_NAME": "demo/main",
    "BUILD_NUMBER": "42",
    "BUILD_URL": "https://jenkins.example/job/demo/job/main/42/",
    "GIT_COMMIT": "abc123def",
    "NODE_NAME": "agent-1",
}


def test_jenkins_detection_and_envelope():
    assert client.detect_ci(JENKINS_ENV) == "jenkins"
    env = client.build_envelope("jenkins", JENKINS_ENV)
    assert env["system"] == "jenkins"
    assert env["job"] == "demo/main"
    assert env["build_number"] == "42"
    assert env["attempt"] == 1
    assert env["url"].endswith("/42/")
    assert env["vcs_revision"] == "abc123def"


def test_matrix_axes_collected():
    env = dict(JENKINS_ENV, MATRIX_browser="firefox", MATRIX_os="linux")
    out = client.build_envelope("jenkins", env)
    assert out["extra"]["matrix"] == {"browser": "firefox", "os": "linux"}


def test_ambiguity_is_loud_error():
    env = dict(JENKINS_ENV, GITLAB_CI="true")
    with pytest.raises(SystemExit, match="ambiguous"):
        client.detect_ci(env)


def test_no_detection_is_loud_error():
    assert client.detect_ci({}) is None
    with pytest.raises(SystemExit, match="no CI detected"):
        client.main([])


def test_incomplete_jenkins_env_fails():
    with pytest.raises(SystemExit, match="incomplete"):
        client.build_envelope("jenkins", {"JENKINS_URL": "x"})


def test_detection_precedence_order():
    # jenkins precedes azure in the strict precedence table
    env = dict(JENKINS_ENV, TF_BUILD="true")
    with pytest.raises(SystemExit, match="ambiguous"):
        client.detect_ci(env)


def test_client_upload_roundtrip_against_real_endpoint(tmp_path):
    """The stdlib multipart encoding must satisfy the real server."""
    import hashlib
    import json as _json
    from tests.conftest import make_app
    from testorchestrator.extensions import db as _db
    app = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    with app.app_context():
        _db.create_all()
        from testorchestrator.execution import ApiToken, Project
        p = Project(name="rt")
        _db.session.add(p)
        raw = "to_rt123"
        _db.session.add(ApiToken(
            name="rt", scope="ingest", allowed_projects="[]",
            token_hash=hashlib.sha256(raw.encode()).hexdigest()))
        _db.session.commit()
        pid = p.id
    # drive upload() against the test server via monkeypatched urlopen
    import threading, werkzeug.serving
    srv = werkzeug.serving.make_server("127.0.0.1", 0, app)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        junit = b'<?xml version="1.0"?><testsuite name="s" tests="1"><testcase classname="a" name="b"/></testsuite>'
        rc = client.upload(f"http://127.0.0.1:{port}", raw, pid,
                           client.build_envelope("jenkins", JENKINS_ENV), junit)
        assert rc == 0
    finally:
        srv.shutdown()


def test_status_only_roundtrip_creates_no_execution(tmp_path):
    import hashlib
    from tests.conftest import make_app
    from testorchestrator.extensions import db as _db
    app = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    with app.app_context():
        _db.create_all()
        from testorchestrator.execution import ApiToken, Project
        p = Project(name="rt2")
        _db.session.add(p)
        raw = "to_rt456"
        _db.session.add(ApiToken(
            name="rt2", scope="ingest", allowed_projects="[]",
            token_hash=hashlib.sha256(raw.encode()).hexdigest()))
        _db.session.commit()
        pid = p.id
    import threading, werkzeug.serving
    srv = werkzeug.serving.make_server("127.0.0.1", 0, app)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        env = client.build_envelope("jenkins", JENKINS_ENV)
        env["status"] = "failed-before-publication"
        rc = client.upload(f"http://127.0.0.1:{port}", raw, pid, env, b"",
                           status_only=True)
        assert rc == 0
    finally:
        srv.shutdown()
    with app.app_context():
        from testorchestrator.execution import Execution
        assert Execution.query.count() == 0
        from testorchestrator.models import AuditEvent
        assert AuditEvent.query.filter(
            AuditEvent.event.like("ingest.status%")).count() == 1


def test_help_exits_zero_without_crash():
    """Regression: --help crashed with IndexError (the hand-rolled parser
    treated it as a value-taking option)."""
    import subprocess, sys
    from pathlib import Path
    client = Path(__file__).parent.parent / "tools" / "ingest-client" / "to_ingest.py"
    r = subprocess.run([sys.executable, str(client), "--help"],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"--help must exit 0, got {r.returncode}: {r.stderr[:200]}"
    assert "usage" in r.stdout.lower()


def test_value_option_without_argument_fails_cleanly():
    """A trailing value-expecting option must error cleanly, not IndexError."""
    import subprocess, sys
    from pathlib import Path
    client = Path(__file__).parent.parent / "tools" / "ingest-client" / "to_ingest.py"
    r = subprocess.run([sys.executable, str(client), "--server"],
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "requires a value" in (r.stderr + r.stdout)


def test_manual_overrides_feed_envelope_without_ci_env(monkeypatch):
    """--system/--job/--build must suffice outside any CI — dry-run testing
    must not require fabricating vendor variables."""
    for key in list(__import__("os").environ):
        if key.startswith(("JENKINS", "BUILD_", "JOB_")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("TO_CI_SYSTEM", raising=False)
    mod = load_client()
    env = {}
    envelope = mod.build_envelope("jenkins", env, {
        "job": "localtest", "build_number": "42", "attempt": 2})
    assert envelope["job"] == "localtest"
    assert envelope["build_number"] == "42"
    assert envelope["attempt"] == 2
    assert envelope["system"] == "jenkins"
