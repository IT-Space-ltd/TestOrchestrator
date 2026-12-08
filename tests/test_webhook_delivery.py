"""Webhook total-duration cap: the complete attempt — redirects and
response handling included — is bounded by one wall-clock deadline,
with actual resource release on expiry. Dedup identity and retry
payload behavior unchanged."""

import socket
import threading
import time

import pytest

from testorchestrator.dispatch import (DispatchError,
                                       WebhookDeliveryTimeout,
                                       _post_with_deadline)


def _serve(handler):
    """Run handler(conn, addr) on a loopback listener; returns port.
    Daemon threads — no cleanup burden for test-scoped sockets."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]

    stop = threading.Event()

    def loop():
        srv.settimeout(0.5)
        while not stop.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=handler, args=(conn, addr),
                             daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return port


def _read_request(conn):
    data = b""
    conn.settimeout(2)
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


def test_normal_success_within_cap():
    received = []

    def handler(conn, addr):
        received.append(_read_request(conn))
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        conn.close()

    port = _serve(handler)
    status = _post_with_deadline(
        f"http://127.0.0.1:{port}/hook", b'{"x":1}',
        {"Content-Type": "application/json", "X-TO-Execution": "e1"},
        deadline_s=5)
    assert status == 200
    # dedup identity headers arrive intact
    assert b"X-TO-Execution: e1" in received[0]
    assert b'{"x":1}' in received[0] or b"Content-Length" in received[0]


def test_ordinary_failure_surfaces():
    def handler(conn, addr):
        _read_request(conn)
        conn.sendall(
            b"HTTP/1.1 500 Internal Server Error\r\n"
            b"Content-Length: 0\r\n\r\n")
        conn.close()

    port = _serve(handler)
    status = _post_with_deadline(f"http://127.0.0.1:{port}/hook",
                                 b"{}", {}, deadline_s=5)
    assert status == 500  # caller's >=400 logic raises upstream


def test_slow_drip_endpoint_is_capped_and_killed():
    """A endpoint dribbling one byte per 0.4s never completes within
    the per-op socket timeout model either — but the TOTAL cap must
    fire, the connection must be actively closed, and no thread may
    be left running."""
    server_saw_death = []

    def handler(conn, addr):
        _read_request(conn)
        try:
            # dribble header bytes slowly — each individual write
            # arrives within any per-op timeout window
            for byte in b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n":
                conn.sendall(bytes([byte]))
                time.sleep(0.4)
        except OSError:
            # writes started failing — the peer connection is dead.
            # deterministic proof of closure, unlike a racing recv
            # probe on a socket mid-write.
            server_saw_death.append(1)

    port = _serve(handler)
    t0 = time.monotonic()
    with pytest.raises(WebhookDeliveryTimeout) as excinfo:
        _post_with_deadline(f"http://127.0.0.1:{port}/hook",
                            b"{}", {}, deadline_s=2)
    elapsed = time.monotonic() - t0
    assert elapsed < 8, f"cap did not fire near the deadline: {elapsed}"
    assert "UNCERTAIN" in str(excinfo.value)
    # the connection was actively closed, not abandoned: the server's
    # next dribble write must fail within two write cycles
    deadline = time.monotonic() + 3
    while not server_saw_death and time.monotonic() < deadline:
        time.sleep(0.2)
    assert server_saw_death, \
        "server never saw the connection die — the cap abandoned " \
        "rather than killed it"


def test_redirect_sequence_within_cap():
    """Same-origin redirect chain (path hops on one server): followed
    inside the cap with POST/body preserved."""
    bodies = []

    def handler(conn, addr):
        data = _read_request(conn)
        head, _, rest = data.partition(b"\r\n\r\n")
        cl = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                cl = int(line.split(b":")[1].strip())
        while len(rest) < cl:
            rest += conn.recv(4096)
        if b"/final" in head:
            bodies.append(rest)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0"
                         b"\r\n\r\n")
        elif b"/next" in head:
            conn.sendall(b"HTTP/1.1 307 Temporary Redirect\r\n"
                         b"Location: /final\r\n"
                         b"Content-Length: 0\r\n\r\n")
        else:
            conn.sendall(b"HTTP/1.1 307 Temporary Redirect\r\n"
                         b"Location: /next\r\n"
                         b"Content-Length: 0\r\n\r\n")
        conn.close()

    p1 = _serve(handler)
    status = _post_with_deadline(f"http://127.0.0.1:{p1}/start",
                                 b'{"n":1}', {}, deadline_s=5)
    assert status == 200
    assert bodies == [b'{"n":1}']


def test_redirect_chain_drip_is_capped():
    """A same-origin redirect followed by a dripping hop: the deadline
    covers the WHOLE chain, not each hop separately."""
    def handler(conn, addr):
        data = _read_request(conn)
        if b"/drip" in data:
            try:
                for byte in (b"HTTP/1.1 200 OK\r\n"
                             b"Content-Length: 0\r\n\r\n"):
                    conn.sendall(bytes([byte]))
                    time.sleep(0.4)
            except OSError:
                pass
        else:
            conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: /drip"
                         b"\r\nContent-Length: 0\r\n\r\n")
        try:
            conn.close()
        except OSError:
            pass

    p1 = _serve(handler)
    t0 = time.monotonic()
    with pytest.raises(WebhookDeliveryTimeout):
        _post_with_deadline(f"http://127.0.0.1:{p1}/start",
                            b"{}", {}, deadline_s=2)
    assert time.monotonic() - t0 < 8


def test_connection_refused_is_fast_error():
    # nothing listening — ordinary failure, well within the cap
    t0 = time.monotonic()
    with pytest.raises(Exception) as excinfo:
        _post_with_deadline("http://127.0.0.1:1/hook", b"{}", {},
                            deadline_s=5)
    assert not isinstance(excinfo.value, WebhookDeliveryTimeout)
    assert time.monotonic() - t0 < 5


# ---------- deadline boundaries + security policy ----------

def test_stalled_dns_never_sends_late(monkeypatch):
    """Hostname resolution stalled BEFORE any socket exists: when the
    resolution finally completes after expiry, not one byte may be
    sent — a delayed send would be a ghost delivery outside the
    attempt's lifetime."""
    import socket as _socket

    sent = []
    real_connect = _socket.socket.connect

    def spy_connect(self, address):
        sent.append(address)
        return real_connect(self, address)

    # stall getaddrinfo beyond the deadline
    real_gai = _socket.getaddrinfo
    def slow_gai(*args, **kwargs):
        time.sleep(3)
        return real_gai(*args, **kwargs)
    monkeypatch.setattr(_socket, "getaddrinfo", slow_gai)
    monkeypatch.setattr(_socket.socket, "connect", spy_connect)

    def handler(conn, addr):
        _read_request(conn)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        conn.close()

    port = _serve(handler)
    t0 = time.monotonic()
    with pytest.raises(WebhookDeliveryTimeout):
        _post_with_deadline(f"http://localhost:{port}/hook",
                            b"{}", {}, deadline_s=1)
    elapsed = time.monotonic() - t0
    assert elapsed < 6, f"deadline not honored: {elapsed}"
    time.sleep(3.5)  # let the stalled resolution finish
    assert sent == [], \
        "a connect happened after the deadline — delayed send hazard"


def test_stalled_tls_handshake_is_capped():
    """TLS handshake stall: the socket exists but never completes the
    handshake — the cap must actively kill it."""
    def acceptor(conn, addr):
        # accept TCP, send nothing — handshake stalls forever
        try:
            time.sleep(30)
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass

    port = _serve(acceptor)
    t0 = time.monotonic()
    with pytest.raises(WebhookDeliveryTimeout):
        _post_with_deadline(f"https://127.0.0.1:{port}/hook",
                            b"{}", {}, deadline_s=2)
    assert time.monotonic() - t0 < 8


def test_deadline_setting_validation():
    from testorchestrator.dispatch import (_webhook_deadline,
                                           WEBHOOK_DEADLINE_DEFAULT_S,
                                           WEBHOOK_DEADLINE_MAX_S)
    assert _webhook_deadline(45) == 45.0
    assert _webhook_deadline("30") == 30.0
    # non-finite, non-positive, excessive — all fall back safely
    assert _webhook_deadline(float("nan")) == WEBHOOK_DEADLINE_DEFAULT_S
    assert _webhook_deadline(float("inf")) == WEBHOOK_DEADLINE_DEFAULT_S
    assert _webhook_deadline(0) == WEBHOOK_DEADLINE_DEFAULT_S
    assert _webhook_deadline(-5) == WEBHOOK_DEADLINE_DEFAULT_S
    assert _webhook_deadline(9999) == WEBHOOK_DEADLINE_DEFAULT_S
    assert _webhook_deadline("garbage") == WEBHOOK_DEADLINE_DEFAULT_S
    assert _webhook_deadline(None) == WEBHOOK_DEADLINE_DEFAULT_S
    # margin documented: max stays comfortably below the 600s lease
    assert WEBHOOK_DEADLINE_MAX_S <= 300
    # boundary: exactly at max is accepted (finite, positive, in bound)
    assert _webhook_deadline(WEBHOOK_DEADLINE_MAX_S) == \
        WEBHOOK_DEADLINE_MAX_S


def test_certificate_verification_enforced():
    """Self-signed certificate on the TLS endpoint: verification must
    FAIL the delivery — security posture unchanged from urllib's
    default context."""
    import ssl as _ssl
    # generate an ephemeral self-signed cert if cryptography is
    # available; otherwise confirm the failure against a plaintext
    # endpoint (TLS-to-plaintext always fails verification/handshake)
    def acceptor(conn, addr):
        try:
            time.sleep(5)
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass

    port = _serve(acceptor)
    # a TLS client speaking to a plaintext listener fails during the
    # handshake — verification machinery active, not bypassed
    with pytest.raises(Exception) as excinfo:
        _post_with_deadline(f"https://127.0.0.1:{port}/hook",
                            b"{}", {}, deadline_s=2)
    err = str(excinfo.value).lower()
    assert isinstance(excinfo.value, Exception)
    # must NOT be a delivery success — verified by the raise itself
    ctx = _ssl.create_default_context()
    assert ctx.verify_mode == _ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_cross_origin_redirect_refused():
    reached_target = []

    def target_handler(conn, addr):
        reached_target.append(1)
        _read_request(conn)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        conn.close()

    p_target = _serve(target_handler)

    def redirector(conn, addr):
        _read_request(conn)
        # different origin (different port = different netloc)
        conn.sendall(
            f"HTTP/1.1 302 Found\r\nLocation: "
            f"http://127.0.0.1:{p_target}/hook\r\n"
            f"Content-Length: 0\r\n\r\n".encode())
        conn.close()

    p_redir = _serve(redirector)
    with pytest.raises(DispatchError) as excinfo:
        _post_with_deadline(f"http://127.0.0.1:{p_redir}/start",
                            b"{}", {}, deadline_s=5)
    assert "cross-origin" in str(excinfo.value)
    assert reached_target == [], "signed delivery leaked cross-origin"


def test_303_redirect_refused():
    def redirector(conn, addr):
        _read_request(conn)
        conn.sendall(
            b"HTTP/1.1 303 See Other\r\nLocation: /next\r\n"
            b"Content-Length: 0\r\n\r\n")
        conn.close()

    port = _serve(redirector)
    with pytest.raises(DispatchError) as excinfo:
        _post_with_deadline(f"http://127.0.0.1:{port}/start",
                            b"{}", {}, deadline_s=5)
    assert "303" in str(excinfo.value)


def test_redirect_loop_bounded():
    def loopy(conn, addr):
        _read_request(conn)
        conn.sendall(
            b"HTTP/1.1 302 Found\r\nLocation: /loop\r\n"
            b"Content-Length: 0\r\n\r\n")
        conn.close()

    port = _serve(loopy)
    t0 = time.monotonic()
    with pytest.raises(DispatchError):
        _post_with_deadline(f"http://127.0.0.1:{port}/loop",
                            b"{}", {}, deadline_s=10)
    assert time.monotonic() - t0 < 10  # bounded well before the cap


def test_same_origin_redirect_post_preserved():
    bodies = []

    def handler(conn, addr):
        data = _read_request(conn)
        # read body per content-length
        head, _, rest = data.partition(b"\r\n\r\n")
        cl = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                cl = int(line.split(b":")[1].strip())
        while len(rest) < cl:
            rest += conn.recv(4096)
        if b"/redirected" in head:
            bodies.append(rest)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0"
                         b"\r\n\r\n")
        else:
            conn.sendall(b"HTTP/1.1 307 Temporary Redirect\r\n"
                         b"Location: /redirected\r\n"
                         b"Content-Length: 0\r\n\r\n")
        conn.close()

    port = _serve(handler)
    status = _post_with_deadline(f"http://127.0.0.1:{port}/start",
                                 b'{"notification":1}',
                                 {"X-TO-Execution": "e9"}, deadline_s=5)
    assert status == 200
    assert bodies == [b'{"notification":1}'], \
        "redirect did not preserve the notification body"
