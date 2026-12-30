"""Cheroot TLS-abort socket-cleanup resilience regressions."""

import http.client
import logging
import socket
import ssl
import time
import urllib.request

import pytest


def _settings(**over):
    settings = {
        "https_port": 0,
        "http_port": 0,
        "local_host": "localhost",
        "external_enabled": False,
        "external_host": "",
        "http_mode": "disabled",
        "internal_app_host": "127.0.0.1",
        "internal_app_port": 18080,
    }
    settings.update(over)
    return settings


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _untrusted_tls_context():
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class _RecordingServer:
    peercreds_enabled = False
    peercreds_resolve_enabled = False

    def __init__(self):
        self.messages = []

    def error_log(self, msg="", level=logging.INFO, traceback=False):
        self.messages.append((msg, level, traceback))


class _CloseTrackedFile:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class _ShutdownFailingSocket:
    def __init__(self, failure):
        self.failure = failure
        self.shutdown_how = None
        self.closed = False

    def shutdown(self, how):
        self.shutdown_how = how
        raise self.failure

    def close(self):
        self.closed = True


def _windows_wsaeinvalid():
    failure = OSError(22, "An invalid argument was supplied")
    failure.winerror = 10022
    return failure


def _connection_for(server, sock):
    from testorchestrator.frontend import _AbortResilientHTTPConnection

    files = {"rb": _CloseTrackedFile(), "wb": _CloseTrackedFile()}

    def makefile(_sock, mode, _bufsize):
        return files[mode]

    conn = _AbortResilientHTTPConnection(server, sock, makefile)
    return conn, files


def test_windows_wsaeinvalid_shutdown_is_logged_and_close_completes():
    """The exact Windows post-abort TLS shutdown failure is ordinary cleanup:
    log it, close the socket, and never raise into Cheroot's worker finally."""
    server = _RecordingServer()
    sock = _ShutdownFailingSocket(_windows_wsaeinvalid())
    conn, files = _connection_for(server, sock)

    conn.close()

    assert sock.shutdown_how == socket.SHUT_RDWR
    assert sock.closed
    assert files["rb"].closed
    assert any("WinError 10022" in message
               for message, _level, _traceback in server.messages)


def test_unrelated_shutdown_errors_still_surface():
    """The integration does not blanket-hide unexpected socket implementation
    defects — only the evidenced client-abort close shape is absorbed."""
    server = _RecordingServer()
    unrelated = OSError(5, "simulated kernel error")
    sock = _ShutdownFailingSocket(unrelated)
    conn, _files = _connection_for(server, sock)

    with pytest.raises(OSError) as raised:
        conn.close()

    assert raised.value is unrelated


def test_simulated_windows_shutdown_failure_does_not_kill_accepting_server(
        app, monkeypatch):
    """Drive the real Cheroot worker/close path with the Windows WSAEINVAL
    shape: after one affected connection closes, a second HTTPS request must
    still be accepted and the server interrupt flag must remain clear."""
    from testorchestrator import frontend as fe

    def raising_shutdown(_self, _how):
        raise _windows_wsaeinvalid()

    monkeypatch.setattr(ssl.SSLSocket, "shutdown", raising_shutdown)
    https_port = _free_port()
    with app.app_context():
        frontend = fe.serve(app, _settings(https_port=https_port,
                                           http_port=_free_port()))
    try:
        server = frontend.servers[0]
        for _unused in range(2):
            conn = http.client.HTTPSConnection(
                "localhost", https_port, context=_untrusted_tls_context(),
                timeout=5)
            conn.request("GET", "/login", headers={"Connection": "close"})
            response = conn.getresponse()
            assert response.status == 200
            response.read()
            conn.close()
            time.sleep(0.2)
        assert not server.interrupt
    finally:
        frontend.stop()


def test_mid_handshake_tls_aborts_do_not_interrupt_live_server(app):
    """Partial handshakes followed by client disconnects are routine network
    events; afterwards the same listener must still answer a real request."""
    from testorchestrator import frontend as fe

    https_port = _free_port()
    with app.app_context():
        frontend = fe.serve(app, _settings(https_port=https_port,
                                           http_port=_free_port()))
    try:
        server = frontend.servers[0]
        assert server.ConnectionClass.__name__ == "_AbortResilientHTTPConnection"
        for _unused in range(4):
            raw = socket.create_connection(("127.0.0.1", https_port), timeout=2)
            try:
                raw.sendall(b"\x16\x03\x01\x00")
            finally:
                raw.close()

        response = urllib.request.urlopen(
            f"https://localhost:{https_port}/login",
            context=_untrusted_tls_context(), timeout=5)
        assert response.status == 200
        assert not server.interrupt
    finally:
        frontend.stop()
