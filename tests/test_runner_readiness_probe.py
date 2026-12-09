"""Probe spec must flag posix=False for Windows workers — the factory
selects sh vs powershell/cmd steps from it, so a missing flag silently
runs `sh -c` on Windows and the probe can never produce markers."""
import json

from testorchestrator import runner_readiness
from testorchestrator.extensions import db
from testorchestrator.execution import Runner, RuntimeConnection


class _StubAdapter:
    captured = None

    def submit(self, builder_name, execution_id, properties=None):
        _StubAdapter.captured = (builder_name, execution_id, properties)
        return 4242


def _mk(app, os_arch):
    with app.app_context():
        r = Runner(name="w", os_arch=os_arch, connection_mode="remote",
                   target_type="buildbot-worker", enabled=True)
        db.session.add(r)
        db.session.flush()
        rt = RuntimeConnection(
            name="rt", runner_id=r.id, transport="buildbot-worker",
            executable_path="C:\\Python312\\python.exe",
            runtime_kind="jest")
        db.session.add(rt)
        db.session.commit()
        return rt.id


def _submit(app, monkeypatch, tmp_path, os_arch):
    from testorchestrator import buildbot_cfg
    rtid = _mk(app, os_arch)
    monkeypatch.setattr(buildbot_cfg, "stage_probe_source",
                        lambda rid, scripts: None)
    monkeypatch.setattr(buildbot_cfg, "builder_for",
                        lambda runner: "b1")
    monkeypatch.setattr(buildbot_cfg, "staging_dir", lambda: tmp_path)
    monkeypatch.setattr(runner_readiness.BuildbotAdapter,
                        "from_settings", classmethod(lambda cls:
                                                     _StubAdapter()))
    with app.app_context():
        rt = db.session.get(RuntimeConnection, rtid)
        ok, msg = runner_readiness.submit(rt)
        assert ok, msg
    _, _, props = _StubAdapter.captured
    return json.loads(props["exec_spec"])


def test_probe_source_tar_preserves_exact_script_bytes(app, monkeypatch, tmp_path):
    """POSIX probe scripts must remain LF even when the portal stages
    them on Windows. Path.write_text newline conversion turns them
    into CRLF there, and dash aborts at `set +e\r` before any marker.
    Windows .cmd content intentionally carries CRLF and is preserved
    byte-exact as well."""
    import tarfile
    from testorchestrator import buildbot_cfg
    monkeypatch.setattr(buildbot_cfg, "staging_dir", lambda: tmp_path)
    with app.app_context():
        dest = buildbot_cfg.stage_probe_source(
            "probe-bytes", {"probe.sh": "#!/bin/sh\nset +e\n",
                            "probe.cmd": "@echo off\r\nexit /b 0\r\n"})
    with tarfile.open(dest) as tf:
        sh = tf.extractfile("src/probe.sh").read()
        cmd = tf.extractfile("src/probe.cmd").read()
    assert sh == b"#!/bin/sh\nset +e\n"
    assert b"\r\n" not in sh
    assert cmd == b"@echo off\r\nexit /b 0\r\n"
    # Static platform-independent pin: the staging implementation must
    # not use text-mode newline translation at all.
    import inspect
    assert "write_bytes(content.encode" in inspect.getsource(
        buildbot_cfg.stage_probe_source)


def test_probe_spec_posix_linux(app, monkeypatch, tmp_path):
    spec = _submit(app, monkeypatch, tmp_path, "linux-x86_64")
    assert spec["posix"] is True
    assert spec["executable"] == "sh"


def test_probe_spec_posix_windows(app, monkeypatch, tmp_path):
    spec = _submit(app, monkeypatch, tmp_path, "windows-x86_64")
    assert spec["posix"] is False
    assert spec["executable"] == "cmd"


def test_probe_submission_carries_runtime_collapse_scope(
        app, monkeypatch, tmp_path):
    _submit(app, monkeypatch, tmp_path, "linux-x86_64")
    _, rid, props = _StubAdapter.captured
    assert props["to_probe_runtime_id"] == rid.split("-")[1]


def test_worker_loop_processes_probe_completions(app, monkeypatch):
    """Unattended installs must not depend on a UI render to advance
    probe completion — the worker maintenance loop calls
    poll_all_pending itself (D-PROBE-UI-RENDER)."""
    from testorchestrator import dispatch
    calls = []
    monkeypatch.setattr(runner_readiness, "poll_all_pending",
                        lambda: calls.append(1) or 0)
    with app.app_context():
        dispatch.worker_once()
    assert calls, "worker_once never polled probe completions"


def test_local_python_runtime_can_use_target_readiness(
        app, client, monkeypatch):
    """Controller-local non-KRE runtimes still execute on the embedded
    local Buildbot worker; refusing readiness submission would make
    them impossible to validate through the supported path."""
    from tests.conftest import login
    login(client, "admin")
    with app.app_context():
        r = Runner(name="local-win", os_arch="windows/amd64",
                   connection_mode="local", target_type="local",
                   enabled=True)
        db.session.add(r)
        db.session.flush()
        rt = RuntimeConnection(
            name="pytest-local", runner_id=r.id, transport="local",
            executable_path="C:\\Python312\\python.exe",
            runtime_kind="pytest")
        db.session.add(rt)
        db.session.commit()
        rtid = rt.id
    calls = []
    monkeypatch.setattr(runner_readiness, "submit",
                        lambda rt, *a, **kw: calls.append(rt.id)
                        or (True, "rid"))
    resp = client.post(f"/system/infrastructure/runtimes/{rtid}/readiness",
                       follow_redirects=True)
    assert resp.status_code == 200
    assert calls == [rtid]


class _PollAdapter:
    """Buildrequest-level stub for poll() — parametrized completion
    state, results code, log text."""
    br = None
    log = ""

    def buildrequest(self, brid):
        return dict(_PollAdapter.br or {})

    def builds_for_request(self, brid):
        return [{"buildid": 1}] if _PollAdapter.br else []

    def run_log(self, buildid):
        return _PollAdapter.log


def _pending_runtime(app, monkeypatch, tmp_path):
    """Runtime with a live pending probe record, poll dependencies
    stubbed. Returns the runtime id."""
    from testorchestrator import buildbot_cfg
    rtid = _mk(app, "linux-x86_64")
    monkeypatch.setattr(buildbot_cfg, "artifact_dir",
                        lambda rid: tmp_path / "nope")
    monkeypatch.setattr(buildbot_cfg, "clear_staging", lambda rid: None)
    monkeypatch.setattr(runner_readiness.BuildbotAdapter,
                        "from_settings", classmethod(lambda cls:
                                                     _PollAdapter()))
    with app.app_context():
        rt = db.session.get(RuntimeConnection, rtid)
        rt.last_diagnostic = json.dumps({"_probe": {
            "brid": 99, "rid": "rdy-x", "kind": "jest",
            "transport": "buildbot-worker"}})
        db.session.commit()
    return rtid


def test_poll_skipped_probe_settles_inconclusive_not_checking(
        app, monkeypatch, tmp_path):
    """Terminal-disposition contract: a probe that never executed must
    not strand the runtime in 'checking' forever. Settlement means: the
    pending record is consumed, readiness returns to a resubmittable
    non-condemning state (never target-unavailable — nothing was
    measured), and the diagnostic says why. A replacement probe can
    then be submitted and settle normally."""
    rtid = _pending_runtime(app, monkeypatch, tmp_path)
    monkeypatch.setattr(_PollAdapter, "br", {"complete": True, "results": 3})  # SKIPPED
    monkeypatch.setattr(_PollAdapter, "log", "")
    with app.app_context():
        rt = db.session.get(RuntimeConnection, rtid)
        rt.readiness_state = "checking"
        db.session.commit()
        runner_readiness.poll(rt)
        db.session.refresh(rt)
        assert rt.readiness_state != "target-unavailable"
        assert rt.readiness_state != "checking", \
            "skipped probe stranded the runtime in checking"
        assert not runner_readiness.pending(rt), \
            "inconclusive probe must not stay pending forever"
        assert "superseded" in (rt.last_diagnostic or "") or \
               "never executed" in (rt.last_diagnostic or "")


def test_poll_older_result_cannot_overwrite_newer_probe(
        app, monkeypatch, tmp_path):
    """Ordering isolation: pending() tracks the LATEST submitted brid —
    an older probe build completing (even successfully) is never
    matched against it, so a stale result cannot overwrite newer
    authoritative readiness."""
    rtid = _pending_runtime(app, monkeypatch, tmp_path)
    # the pending record points at brid 99; buildrequest() is only ever
    # called with that brid — an older brid is structurally invisible.
    monkeypatch.setattr(_PollAdapter, "br", {"complete": False, "results": None})
    with app.app_context():
        rt = db.session.get(RuntimeConnection, rtid)
        assert not runner_readiness.poll(rt)
        db.session.refresh(rt)
        assert rt.probe_json in (None, ""), \
            "incomplete newer probe must not be overwritten by anything"


def test_poll_superseded_probe_is_not_target_unavailable(
        app, monkeypatch, tmp_path):
    """Live evidence (acceptance 2.8.0): re-probe rounds collapse in
    buildbot — older buildrequests are SKIPPED (results=3) without ever
    running. poll() consumed them as 'finished with no markers' and
    stamped target-unavailable on runtimes whose probe never executed.
    A non-executed or interrupted build (SKIPPED/CANCELLED/EXCEPTION/
    RETRY) is inconclusive: it must not authorize a negative readiness
    classification, and the pending record must survive so a later
    settlement or re-probe can reconcile."""
    rtid = _pending_runtime(app, monkeypatch, tmp_path)
    for skipped in (3, 4, 5, 6):  # SKIPPED EXCEPTION RETRY CANCELLED
        monkeypatch.setattr(_PollAdapter, "br", {"complete": True, "results": skipped})
        monkeypatch.setattr(_PollAdapter, "log", "")
        with app.app_context():
            rt = db.session.get(RuntimeConnection, rtid)
            rt.last_diagnostic = json.dumps({"_probe": {
                "brid": 99, "rid": "rdy-x", "kind": "jest",
                "transport": "buildbot-worker"}})
            rt.readiness_state = "checking"
            db.session.commit()
            runner_readiness.poll(rt)
            db.session.refresh(rt)
            assert rt.readiness_state != "target-unavailable", \
                f"results={skipped} misclassified as target-unavailable"
            assert not runner_readiness.pending(rt), \
                f"results={skipped} stranded the pending record — the " \
                "inconclusive probe must settle, not poll forever"


def test_poll_failure_without_markers_classifies_negative(
        app, monkeypatch, tmp_path):
    """A probe that actually RAN (SUCCESS/FAILURE) but produced no
    markers is a genuine anomaly — the negative classification is
    intended and unchanged."""
    rtid = _pending_runtime(app, monkeypatch, tmp_path)
    monkeypatch.setattr(_PollAdapter, "br", {"complete": True, "results": 2})
    monkeypatch.setattr(_PollAdapter, "log", "")
    with app.app_context():
        rt = db.session.get(RuntimeConnection, rtid)
        runner_readiness.poll(rt)
        db.session.refresh(rt)
        assert rt.readiness_state == "target-unavailable"


# --- playwright browser-compatibility readiness (1148-vs-1255 class) ---
# Regression: the probe reported ready on a target whose ms-playwright
# cache held chromium_headless_shell-1148 while the project-pinned
# playwright required -1255 — every execution errored at launch while
# readiness claimed green. The probe now resolves the required browser
# install location from the playwright version ITSELF (--dry-run,
# never downloads) and the evaluation must be honest in all three cases.

def test_playwright_browser_missing_is_not_ready():
    probe = {"node": "v20", "npx": "10", "playwright": "Version 1.65.1",
             "playwright_browser":
             "missing-or-incompatible (required: /home/u/.cache/ms-playwright/chromium-1255 — install with the project-pinned playwright: npx playwright install chromium)"}
    out = runner_readiness._summarize(probe, "playwright")
    assert "not ready" in out
    assert "missing or incompatible" in out
    assert "chromium-1255" in out  # actionable detail preserved


def test_playwright_browser_compatible_is_ready():
    probe = {"node": "v20", "npx": "10", "playwright": "Version 1.65.1",
             "playwright_browser":
             "ok (/home/u/.cache/ms-playwright/chromium-1255)"}
    out = runner_readiness._summarize(probe, "playwright")
    assert "not ready" not in out


def test_playwright_browser_unverified_is_not_a_promise():
    """Framework not resolvable at probe time (deps install at run
    time): readiness must carry the limitation visibly — never an
    unconditional green."""
    probe = {"node": "v20", "npx": "10", "npm": "10",
             "playwright_browser":
             "unverified (playwright not resolvable at probe time — the run-time npm ci selects the version)"}
    out = runner_readiness._summarize(probe, "playwright")
    assert "unverified" in out  # the limitation is visible verbatim
    assert "not ready" not in out  # but it is not a false negative either


def test_probe_script_carries_browser_check():
    """The posix probe script itself must perform the dry-run-based
    resolution — regression against accidental removal."""
    from testorchestrator.adapters import nodefw
    assert "install --dry-run chromium" in nodefw.PROBE_SH
    assert "playwright_browser=" in nodefw.PROBE_SH


def test_cypress_binary_unverified_is_not_a_false_negative():
    probe = {"node": "v20", "npx": "10", "npm": "10",
             "cypress": "missing (npx --no-install cypress version failed)",
             "cypress_binary":
             "unverified (cypress not resolvable at probe time — the run-time npm ci selects the version)"}
    out = runner_readiness._summarize(probe, "cypress")
    assert "not ready" not in out
    assert "unverified" in out


def test_cypress_binary_unavailable_is_not_ready():
    probe = {"node": "v20", "npx": "10", "npm": "10",
             "cypress": "Cypress package version: 16.3.0",
             "cypress_binary": "unavailable to this account"}
    out = runner_readiness._summarize(probe, "cypress")
    assert "not ready" in out
    assert "Cypress binary" in out
