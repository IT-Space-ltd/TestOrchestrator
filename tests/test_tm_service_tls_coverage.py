"""Focused service-state and Cheroot listener lifecycle coverage.

The tests use real WSGI callables, temporary certificate files and Flask
objects.  Only operating-system service managers, Cheroot's socket server and
the production process-exit boundary are substituted.
"""

import os
import ssl
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from testorchestrator import frontend as fe
from testorchestrator.system import routes as system_routes

WEB_SERVICE = "web.service"
WORKER_SERVICE = "worker.service"
HTTP_PORT_SETTING = "http_port"
HTTPS_PORT_SETTING = "https_port"
SUBPROCESS_RUN = "subprocess.run"
SYSTEM_SCOPE = "system"
SYSTEMCTL = "systemctl"
EXAMPLE_HOST = "example.test"
VALUE_FLAG = "--value"
EXTERNAL_ENABLED = "external_enabled"
EXTERNAL_HOST = "external_host"
PUBLIC_HOST = "public.example.test"
EXAMPLE_URL = "https://example.test/"
LOCALHOST = "localhost"
HTTP_HOST_KEY = "HTTP_HOST"
REDIRECT_MODE = "redirect"
USER_FLAG = "--user"
WAITRESS_LISTEN_KEY = "WAITRESS_LISTEN"
CAPTURE_OUTPUT_KEY = "capture_output"
SERVE_FUNCTION = "serve"
SCHTASKS = "schtasks"
DISABLED_MODE = "disabled"
HTTP_MODE_KEY = "http_mode"
MAINPID_KEY = "MainPID"


def _completed(returncode=0, stdout="", stderr=""):
    return MagicMock(returncode=returncode, stdout=stdout, stderr=stderr)


def test_frontend_enabled_requires_explicit_opt_out(monkeypatch):
    monkeypatch.delenv(fe.FRONTEND_ENV, raising=False)
    assert fe.enabled() is True

    monkeypatch.setenv(fe.FRONTEND_ENV, " CHEROOT ")
    assert fe.enabled() is True

    monkeypatch.setenv(fe.FRONTEND_ENV, "none")
    assert fe.enabled() is False


def test_allowed_hosts_include_configured_names_and_enabled_external_host():
    settings = {
        "local_host": "INTERNAL.example.test",
        EXTERNAL_ENABLED: False,
        EXTERNAL_HOST: PUBLIC_HOST,
    }
    assert fe._allowed_hosts(settings) == {
        LOCALHOST, "127.0.0.1", "::1", "internal.example.test"}

    settings[EXTERNAL_ENABLED] = True
    assert PUBLIC_HOST in fe._allowed_hosts(settings)

    settings[EXTERNAL_HOST] = ""
    assert PUBLIC_HOST not in fe._allowed_hosts(settings)


@pytest.mark.parametrize(("header", "expected"), [
    (EXAMPLE_HOST, True),
    ("EXAMPLE.test:444", True),
    ("[::1]:8443", True),
    ("::1", False),
    ("evil.example.test", False),
    ("", False),
])
def test_host_allowed_parses_plain_port_and_ipv6_forms(header, expected):
    assert fe._host_allowed(header, {EXAMPLE_HOST, "::1"}) is expected


def test_host_gate_rejects_unlisted_host_without_calling_application():
    called = []

    def app(environ, _start_response):
        called.append(environ)
        return [b"application"]

    responses = []

    def start_response(status, headers):
        responses.append((status, headers))

    gate = fe._HostGate(app, {EXAMPLE_HOST})
    body = gate({HTTP_HOST_KEY: "evil.example.test"}, start_response)

    assert body == [b"421 Misdirected Request"]
    assert responses == [("421 Misdirected Request",
                          [("Content-Type", "text/plain")])]
    assert called == []


def test_host_gate_delegates_listed_host_and_preserves_response():
    seen = []

    def app(environ, start_response):
        seen.append(environ[HTTP_HOST_KEY])
        start_response("200 OK", [])
        return [b"application"]

    statuses = []

    def start_response(status, _headers):
        statuses.append(status)

    gate = fe._HostGate(app, {EXAMPLE_HOST})
    body = gate({HTTP_HOST_KEY: "example.test:443"}, start_response)

    assert body == [b"application"]
    assert statuses == ["200 OK"]
    assert seen == ["example.test:443"]


@pytest.mark.parametrize(("path", "query", "location"), [
    ("/login", "next=%2Fprojects", "https://example.test/login?next=%2Fprojects"),
    ("/login", "", "https://example.test/login"),
    ("", "", EXAMPLE_URL),
])
def test_redirect_app_targets_configured_url_and_preserves_path_query(
        path, query, location):
    responses = []

    def start_response(status, headers):
        responses.append((status, headers))

    app = fe._redirect_app(EXAMPLE_URL)
    body = app({"PATH_INFO": path, "QUERY_STRING": query}, start_response)

    assert body == [b""]
    assert responses == [(
        "301 Moved Permanently",
        [("Location", location), ("Content-Length", "0")])]


def test_redirect_app_missing_path_defaults_to_root():
    responses = []
    app = fe._redirect_app("https://example.test")

    app({}, lambda status, headers: responses.append((status, headers)))

    assert responses[0][1][0] == ("Location", EXAMPLE_URL)


class _CertMutationStop:
    """Synchronous watch-loop control which mutates real certificate files."""

    def __init__(self, fullchain, key, saved_fullchain, saved_key):
        self.fullchain = fullchain
        self.key = key
        self.saved_fullchain = saved_fullchain
        self.saved_key = saved_key
        self.calls = 0

    def wait(self, _timeout):
        self.calls += 1
        if self.calls == 2:
            self.key.unlink()
        elif self.calls == 3:
            self.fullchain.write_bytes(b"not a certificate")
            self.key.write_bytes(b"not a private key")
        elif self.calls == 4:
            self.fullchain.write_bytes(self.saved_fullchain)
            self.key.write_bytes(self.saved_key)
        return self.calls >= 5


def test_watch_certs_tolerates_missing_bad_and_replaced_certificate_files(
        tmp_path):
    from testorchestrator.certs import generate_local

    generate_local([LOCALHOST], tmp_path)
    fullchain = tmp_path / "fullchain.pem"
    key = tmp_path / "private-key.pem"
    saved_fullchain = fullchain.read_bytes()
    saved_key = key.read_bytes()
    baseline = fe._cert_stamp(fullchain, key)
    original_context = object()
    server = MagicMock()
    server.ssl_adapter.context = original_context
    stop = _CertMutationStop(fullchain, key, saved_fullchain, saved_key)

    fe._watch_certs(server, fullchain, key, stop, baseline)

    assert stop.calls == 5
    assert server.ssl_adapter.context is not original_context
    assert isinstance(server.ssl_adapter.context, ssl.SSLContext)
    assert fullchain.read_bytes() == saved_fullchain
    assert key.read_bytes() == saved_key


def test_frontend_stop_sets_watch_event_and_stops_every_listener(caplog):
    stop_event = threading.Event()
    first = MagicMock()
    second = MagicMock()
    second.stop.side_effect = RuntimeError("listener close failed")
    handle = fe.Frontend([first, second], stop_event)

    handle.stop()

    assert stop_event.is_set()
    first.stop.assert_called_once_with()
    second.stop.assert_called_once_with()
    assert "error stopping a listener" in caplog.text


class _RecordingThread:
    instances = []

    def __init__(self, target=None, args=(), name=None, daemon=None):
        self.target = target
        self.args = args
        self.name = name
        self.daemon = daemon
        self.started = False
        self.__class__.instances.append(self)

    def start(self):
        self.started = True


class _FakeSSLAdapter:
    instances = []

    def __init__(self, fullchain, key):
        self.fullchain = fullchain
        self.key = key
        self.context = None
        self.__class__.instances.append(self)


def _fake_cheroot(monkeypatch, fail_prepare):
    import cheroot.ssl.builtin
    import cheroot.wsgi

    created = []

    class FakeWSGIServer:
        def __init__(self, bind, app, server_name=None, request_queue_size=None):
            self.bind = bind
            self.app = app
            self.server_name = server_name
            self.request_queue_size = request_queue_size
            self.prepare_calls = 0
            self.serve_calls = 0
            self.stop_calls = 0
            self.ConnectionClass = None
            self.ssl_adapter = None

        def prepare(self):
            self.prepare_calls += 1
            if fail_prepare(self.bind):
                raise OSError("simulated address in use")
            created.append(self)

        def serve(self):
            self.serve_calls += 1

        def stop(self):
            self.stop_calls += 1

    monkeypatch.setattr(cheroot.wsgi, "Server", FakeWSGIServer)
    monkeypatch.setattr(cheroot.ssl.builtin, "BuiltinSSLAdapter",
                        _FakeSSLAdapter)
    return created


def _fake_threading(monkeypatch):
    _RecordingThread.instances = []
    monkeypatch.setattr(fe.threading, "Thread", _RecordingThread)
    return _RecordingThread.instances


def _serve_settings(https_port=18443, http_port=18080, http_mode=DISABLED_MODE):
    return {
        HTTPS_PORT_SETTING: https_port,
        HTTP_PORT_SETTING: http_port,
        "local_host": LOCALHOST,
        EXTERNAL_ENABLED: False,
        EXTERNAL_HOST: "",
        HTTP_MODE_KEY: http_mode,
        "internal_app_host": "127.0.0.1",
        "internal_app_port": 18080,
    }


def _prepare_fake_frontend_serving(app, monkeypatch, fail_prepare):
    from testorchestrator.certs import generate_local

    cert_dir = Path(app.config["CERT_DIR"])
    cert_dir.mkdir(parents=True, exist_ok=True)
    generate_local([LOCALHOST], cert_dir)
    fullchain = cert_dir / "fullchain.pem"
    key = cert_dir / "private-key.pem"
    created = _fake_cheroot(monkeypatch, fail_prepare)
    threads = _fake_threading(monkeypatch)
    return fullchain, key, created, threads


def test_serve_falls_back_to_ipv4_and_constructs_listener_threads(
        app, monkeypatch):
    https_port = 18443
    fullchain, key, created, threads = _prepare_fake_frontend_serving(
        app, monkeypatch,
        lambda bind: bind == ("::", https_port))

    handle = fe.serve(app, _serve_settings(https_port=https_port))

    assert len(created) == 1
    server = created[0]
    assert server.bind == ("0.0.0.0", https_port)
    assert server.prepare_calls == 1
    assert server.server_name == "Arktos Cryosphere"
    assert server.request_queue_size == 128
    assert server.ConnectionClass is fe._AbortResilientHTTPConnection
    assert isinstance(server.ssl_adapter.context, ssl.SSLContext)
    assert isinstance(server.app, fe._HostGate)
    assert len(threads) == 2
    assert threads[0].target == server.serve
    assert threads[0].name == "frontend-serve"
    assert threads[0].daemon is True
    assert threads[0].started is True
    assert threads[1].target == fe._watch_certs
    assert threads[1].args[0] is server
    assert threads[1].args[1] == fullchain
    assert threads[1].args[2] == key
    assert threads[1].args[3] is handle._stop
    assert threads[1].name == "cert-watch"
    assert threads[1].started is True


def test_serve_raises_when_neither_https_address_can_bind(app, monkeypatch):
    _prepare_fake_frontend_serving(app, monkeypatch, lambda _bind: True)

    settings = _serve_settings()
    with pytest.raises(RuntimeError, match="could not bind HTTPS listener"):
        fe.serve(app, settings)

    assert _RecordingThread.instances == []


def test_serve_redirect_falls_back_to_ipv4_and_preserves_invocation_shape(
        app, monkeypatch):
    https_port = 18443
    http_port = 18080
    _fullchain, _key, created, threads = (
        _prepare_fake_frontend_serving(
            app, monkeypatch, lambda bind: bind == ("::", http_port)))

    handle = fe.serve(app, _serve_settings(
        https_port=https_port, http_port=http_port, http_mode=REDIRECT_MODE))

    assert len(created) == 2
    redirect = created[1]
    assert created[0].bind == ("::", https_port)
    assert redirect.bind == ("0.0.0.0", http_port)
    assert redirect.ConnectionClass is fe._AbortResilientHTTPConnection
    assert redirect.ssl_adapter is None
    assert len(threads) == 3
    assert threads[0].target == created[0].serve
    assert threads[1].target == redirect.serve
    assert threads[2].target == fe._watch_certs
    assert handle.servers == created


def test_serve_continues_without_redirect_when_redirect_bind_is_unavailable(
        app, monkeypatch):
    _fullchain, _key, created, threads = (
        _prepare_fake_frontend_serving(
            app, monkeypatch, lambda bind: bind[1] == 18080))

    handle = fe.serve(app, _serve_settings(http_mode=REDIRECT_MODE))

    assert len(created) == 1
    assert handle.servers == [created[0]]
    assert len(threads) == 2
    assert threads[0].target == created[0].serve
    assert threads[1].target == fe._watch_certs


def test_serve_redirect_first_try_success_stops_fallback_search(
        app, monkeypatch):
    _fullchain, _key, created, _threads = (
        _prepare_fake_frontend_serving(app, monkeypatch, lambda _bind: False))

    handle = fe.serve(app, _serve_settings(http_mode=REDIRECT_MODE))

    assert len(created) == 2
    assert created[1].bind == ("::", 18080)
    assert handle.servers == created


def _real_frontend_socket_boundary(app, monkeypatch):
    """Run the product serve orchestration with only network listeners faked."""
    from testorchestrator.certs import generate_local

    cert_dir = Path(app.config["CERT_DIR"])
    cert_dir.mkdir(parents=True, exist_ok=True)
    generate_local([LOCALHOST], cert_dir)
    created = _fake_cheroot(monkeypatch, lambda _bind: False)
    threads = _fake_threading(monkeypatch)
    return created, threads


def _waitress_recorder(monkeypatch):
    import waitress

    calls = []

    def fake_waitress(app, listen):
        calls.append((app, listen))

    monkeypatch.setattr(waitress, SERVE_FUNCTION, fake_waitress)
    return calls


def test_serve_production_loads_settings_before_binding_and_starts_waitress(
        app, monkeypatch):
    import testorchestrator.settings as settings_mod

    monkeypatch.setenv(fe.FRONTEND_ENV, fe.FRONTEND_CHEROOT)
    with app.app_context():
        settings_mod.update({
            HTTPS_PORT_SETTING: 18443,
            HTTP_PORT_SETTING: 18080,
            HTTP_MODE_KEY: DISABLED_MODE,
        })
    created, threads = _real_frontend_socket_boundary(app, monkeypatch)
    waitress_calls = _waitress_recorder(monkeypatch)

    fe.serve_production(app)

    assert len(created) == 1
    assert created[0].bind == ("::", 18443)
    assert created[0].ssl_adapter is not None
    assert len(threads) == 2
    assert threads[0].target == created[0].serve
    assert threads[1].target == fe._watch_certs
    assert waitress_calls == [(app, app.config[WAITRESS_LISTEN_KEY])]
    assert created[0].stop_calls == 0


def test_serve_production_uses_defaults_and_installer_ports_when_settings_fail(
        tmp_path, monkeypatch):
    from tests.conftest import make_app
    import testorchestrator.settings as settings_mod

    monkeypatch.setenv(fe.FRONTEND_ENV, fe.FRONTEND_CHEROOT)
    monkeypatch.setenv("TO_HTTPS_PORT", "9443")
    monkeypatch.delenv("TO_HTTP_PORT", raising=False)
    unmigrated_app = make_app(tmp_path, "unmigrated.db")
    created, _threads = _real_frontend_socket_boundary(
        unmigrated_app, monkeypatch)
    waitress_calls = _waitress_recorder(monkeypatch)

    fe.serve_production(unmigrated_app)

    assert len(created) == 2
    assert created[0].bind == ("::", 9443)
    assert created[1].bind == ("::", settings_mod.DEFAULTS[HTTP_PORT_SETTING])
    assert waitress_calls == [
        (unmigrated_app, unmigrated_app.config[WAITRESS_LISTEN_KEY])]


def test_serve_production_frontend_disabled_still_starts_waitress(
        app, monkeypatch):
    monkeypatch.setenv(fe.FRONTEND_ENV, "none")
    waitress_calls = _waitress_recorder(monkeypatch)

    fe.serve_production(app)

    assert waitress_calls == [(app, app.config[WAITRESS_LISTEN_KEY])]


def test_serve_production_backend_failure_without_frontend_is_reraised(
        app, monkeypatch):
    import waitress

    monkeypatch.setenv(fe.FRONTEND_ENV, "none")

    def fail_waitress(_app, listen):
        raise RuntimeError(f"loopback bind failed: {listen}")

    monkeypatch.setattr(waitress, SERVE_FUNCTION, fail_waitress)

    with pytest.raises(RuntimeError, match="loopback bind failed"):
        fe.serve_production(app)


class _ProcessExit(RuntimeError):
    pass


def test_serve_production_backend_failure_stops_frontend_and_exits(
        app, monkeypatch):
    import testorchestrator.settings as settings_mod
    import waitress

    monkeypatch.setenv(fe.FRONTEND_ENV, fe.FRONTEND_CHEROOT)
    with app.app_context():
        settings_mod.update({
            HTTPS_PORT_SETTING: 18443,
            HTTP_PORT_SETTING: 18080,
            HTTP_MODE_KEY: DISABLED_MODE,
        })
    created, _threads = _real_frontend_socket_boundary(app, monkeypatch)

    def fail_waitress(_app, listen):
        raise RuntimeError(f"backend crashed on {listen}")

    exits = []

    def fake_exit(status):
        exits.append(status)
        raise _ProcessExit(status)

    monkeypatch.setattr(waitress, SERVE_FUNCTION, fail_waitress)
    monkeypatch.setattr(os, "_exit", fake_exit)

    with pytest.raises(_ProcessExit):
        fe.serve_production(app)

    assert len(created) == 1
    assert created[0].stop_calls == 1
    assert exits == [1]


def test_systemd_state_reports_missing_unit_without_active_query(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _completed(stdout="not-found\n")

    monkeypatch.setattr(SUBPROCESS_RUN, fake_run)

    assert system_routes._systemd_state("user", "missing.service") == "not installed"
    assert calls == [([SYSTEMCTL, USER_FLAG, "show", "missing.service",
                       "-p", "LoadState", VALUE_FLAG],
                      {CAPTURE_OUTPUT_KEY: True, "text": True})]


@pytest.mark.parametrize(("scope", "prefix"), [
    ("user", [SYSTEMCTL, USER_FLAG]),
    (SYSTEM_SCOPE, [SYSTEMCTL]),
])
@pytest.mark.parametrize(("active_result", "expected"), [
    (_completed(returncode=0, stdout="active\n"), "active"),
    (_completed(returncode=0, stdout=" \n"), "unknown"),
    (_completed(returncode=1, stdout="activating\n"), "activating"),
    (_completed(returncode=1, stdout=""), "inactive"),
])
def test_systemd_state_preserves_manager_state_and_failure_honesty(
        monkeypatch, scope, prefix, active_result, expected):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        if "show" in cmd:
            return _completed(stdout="loaded\n")
        return active_result

    monkeypatch.setattr(SUBPROCESS_RUN, fake_run)

    assert system_routes._systemd_state(scope, WEB_SERVICE) == expected
    assert calls[0] == [*prefix, "show", WEB_SERVICE, "-p", "LoadState",
                        VALUE_FLAG]
    assert calls[1] == [*prefix, "is-active", WEB_SERVICE]


def test_schtasks_invocation_queries_verbose_list_and_uses_last_run_identity(
        monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _completed(stdout=(
            "HostName: WORKSTATION\n"
            "Last Run Time: 1/2/2027 10:11:12 AM\n"
            "Next Run Time: 1/3/2027 10:00:00 AM\n"))

    monkeypatch.setattr(SUBPROCESS_RUN, fake_run)

    ident = system_routes._schtasks_invocation("ArktosCryosphereWeb")

    assert ident == "1/2/2027 10:11:12 AM"
    assert calls == [([SCHTASKS, "/Query", "/TN", "ArktosCryosphereWeb",
                       "/FO", "LIST", "/V"],
                      {CAPTURE_OUTPUT_KEY: True, "text": True, "timeout": 10})]


def test_schtasks_invocation_without_last_run_is_missing(monkeypatch):
    monkeypatch.setattr(SUBPROCESS_RUN,
                        lambda _cmd, **_kwargs: _completed(stdout="TaskName: x\n"))

    assert system_routes._schtasks_invocation("Task") == "missing"


@pytest.mark.parametrize(("scope", "expected_command"), [
    ("user", [SYSTEMCTL, USER_FLAG, "show", WEB_SERVICE, "-p", MAINPID_KEY,
              VALUE_FLAG]),
    (SYSTEM_SCOPE, [SYSTEMCTL, "show", WEB_SERVICE, "-p", MAINPID_KEY,
                VALUE_FLAG]),
])
def test_systemd_invocation_uses_scope_correctly_and_returns_main_pid(
        monkeypatch, scope, expected_command):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _completed(stdout="4321\n")

    monkeypatch.setattr(SUBPROCESS_RUN, fake_run)

    assert system_routes._systemd_invocation(WEB_SERVICE, scope) == "4321"
    assert calls == [(expected_command,
                      {CAPTURE_OUTPUT_KEY: True, "text": True, "timeout": 10})]


def test_systemd_invocation_empty_main_pid_is_zero(monkeypatch):
    monkeypatch.setattr(SUBPROCESS_RUN,
                        lambda _cmd, **_kwargs: _completed(stdout=" \n"))

    assert system_routes._systemd_invocation(WEB_SERVICE, SYSTEM_SCOPE) == "0"


def test_unit_invocation_dispatches_to_schtasks_and_systemd(monkeypatch):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        if cmd[0] == SCHTASKS:
            return _completed(stdout="Last Run Time: 1/2/2027 10:11:12 AM\n")
        return _completed(stdout="4321\n")

    monkeypatch.setattr(SUBPROCESS_RUN, fake_run)

    assert system_routes._unit_invocation("Task", SCHTASKS) == (
        "1/2/2027 10:11:12 AM")
    assert system_routes._unit_invocation(WEB_SERVICE, "user") == "4321"
    assert calls[0][:3] == [SCHTASKS, "/Query", "/TN"]
    assert calls[1] == [SYSTEMCTL, USER_FLAG, "show", WEB_SERVICE, "-p",
                        MAINPID_KEY, VALUE_FLAG]


def test_unit_invocation_manager_failure_is_explicit_error(monkeypatch):
    def fail_run(_cmd, **_kwargs):
        raise TimeoutError("systemctl timed out")

    monkeypatch.setattr(SUBPROCESS_RUN, fail_run)

    assert system_routes._unit_invocation(WEB_SERVICE, SYSTEM_SCOPE) == "error"


def test_unit_invocations_returns_one_identity_per_unit(monkeypatch):
    pids = {WEB_SERVICE: "100", WORKER_SERVICE: "200"}
    calls = []

    def fake_run(cmd, **_kwargs):
        unit = cmd[cmd.index("show") + 1]
        calls.append(unit)
        return _completed(stdout=pids[unit] + "\n")

    monkeypatch.setattr(SUBPROCESS_RUN, fake_run)

    result = system_routes._unit_invocations(
        [WEB_SERVICE, WORKER_SERVICE], SYSTEM_SCOPE)

    assert result == pids
    assert calls == [WEB_SERVICE, WORKER_SERVICE]
