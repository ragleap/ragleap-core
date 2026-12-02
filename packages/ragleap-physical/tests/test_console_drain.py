"""Tests for the non-blocking drain in the fallback path of the operator console's busy refusal (issue 1336).

When every connection slot is taken the console answers 503 at once and hands the connection to a helper thread that runs the bounded lingering close.
When every helper thread is busy too (or none can start) the connection is closed at once; on Windows a client that has already sent its request can lose
the 503 then. The drain reads and discards what the client has ALREADY sent, without ever waiting, up to a cap, before that close. These tests call the
server's ``process_request`` directly with a real loopback connection, so the order of events is fixed and nothing depends on thread timing. The numbers
(32 slots, 8 helpers, a 4096-byte cap in the cap tests) are written out here, so a changed constant is caught instead of moving the test with it.
They show what Linux can show: the Windows effect can only be judged by the repeat workflow."""
import contextlib
import socket
import struct
import time

import pytest

from ragleap_physical import _linger, console

from helpers import make
from test_console import ALICE

try:
    import fcntl
    import termios
    HAVE_PROBE = hasattr(termios, "FIONREAD")
except ImportError:  # pragma: no cover - Windows
    HAVE_PROBE = False

SLOTS = 32  # connection slots of the console
HELPERS = 8  # the cap on helper threads
CAP = 4096  # the cap used by the cap tests
needs_probe = pytest.mark.skipif(not HAVE_PROBE, reason="the kernel's unread-byte probe (FIONREAD) does not exist on this platform")


def unread_bytes(sock):
    return struct.unpack("i", fcntl.ioctl(sock.fileno(), termios.FIONREAD, b"\0\0\0\0"))[0]


def wait_for(predicate, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def tcp_pair():
    """A connected pair on loopback: (client, the server's side of it)."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    client = socket.create_connection(listener.getsockname(), timeout=5)
    server_side, _ = listener.accept()
    listener.close()
    return client, server_side


def sent(client, server_side, data):
    """The client sends data and it has arrived at the server's side."""
    client.sendall(data)
    if HAVE_PROBE:
        assert wait_for(lambda: unread_bytes(server_side) >= len(data), 3.0), "the data did not arrive"
    else:
        time.sleep(0.2)


@contextlib.contextmanager
def full_console(helpers_busy=True):
    """A console that is not serving, with every connection slot taken (and, by default, every helper thread busy)."""
    b, _, _ = make()
    server = console.make_console(b, {ALICE: "person:alice"})
    for _ in range(SLOTS):
        assert server._slots.acquire(blocking=False)
    if helpers_busy:
        for _ in range(HELPERS):
            assert server._helpers.acquire(blocking=False)
    try:
        yield server
    finally:
        server.server_close()


def close_both(*socks):
    for s in socks:
        try:
            s.close()
        except OSError:
            pass


def test_drain_now_reads_what_has_arrived_and_returns_at_once():
    c, s = tcp_pair()
    try:
        s.settimeout(3.0)  # a drain that waited would sit here for the whole time
        start = time.monotonic()
        assert _linger.drain_now(s) == 0
        assert time.monotonic() - start < 0.75, "the drain waited for data that had not arrived"
        sent(c, s, b"y" * 1000)
        s.settimeout(3.0)
        assert _linger.drain_now(s) == 1000
    finally:
        close_both(c, s)


def test_drain_now_stops_at_the_cap(monkeypatch):
    monkeypatch.setattr(_linger, "DRAIN_MAX_BYTES", CAP)
    c, s = tcp_pair()
    try:
        sent(c, s, b"z" * (3 * CAP))
        s.settimeout(3.0)
        assert _linger.drain_now(s) == CAP
        s.setblocking(False)
        assert len(s.recv(65536)) == 2 * CAP  # the rest is still there: the drain did not take it
    finally:
        close_both(c, s)


def test_drain_now_copes_with_a_peer_that_closed_and_with_a_closed_socket():
    c, s = tcp_pair()
    try:
        c.sendall(b"w" * 10)
        c.close()
        time.sleep(0.2)
        s.settimeout(3.0)
        assert _linger.drain_now(s) == 10
        s.close()
        assert _linger.drain_now(s) == 0  # a closed socket is not an error
    finally:
        close_both(c, s)


def test_a_refusal_with_every_helper_busy_drains_what_the_client_sent():
    with full_console() as server:
        c, s = tcp_pair()
        try:
            sent(c, s, b"b" * 3000)
            server.process_request(s, ("127.0.0.1", 0))
            assert server.refused_busy == 1 and server.refused_unlingered == 1
            assert server.drained_in_accept_calls == 1 and server.drained_in_accept_bytes == 3000
            assert server.lingered_calls == 0  # no helper took it
        finally:
            close_both(c, s)


@needs_probe
def test_no_request_byte_is_left_unread_at_the_close_when_the_client_sent_less_than_the_cap():
    with full_console() as server:
        c, s = tcp_pair()
        seen = []
        real = server.shutdown_request

        def probe(request):
            seen.append(unread_bytes(request))
            real(request)
        server.shutdown_request = probe
        try:
            sent(c, s, b"q" * 3000)
            server.process_request(s, ("127.0.0.1", 0))
            assert seen == [0], seen
        finally:
            close_both(c, s)


def test_a_body_above_the_cap_is_drained_only_up_to_the_cap(monkeypatch):
    monkeypatch.setattr(_linger, "DRAIN_MAX_BYTES", CAP)
    with full_console() as server:
        c, s = tcp_pair()
        seen = []
        real = server.shutdown_request

        def probe(request):
            if HAVE_PROBE:
                seen.append(unread_bytes(request))
            real(request)
        server.shutdown_request = probe
        try:
            sent(c, s, b"r" * (3 * CAP))
            server.process_request(s, ("127.0.0.1", 0))
            assert server.drained_in_accept_bytes == CAP
            if HAVE_PROBE:
                assert seen == [2 * CAP], seen  # the part above the cap is left unread: a documented limit
        finally:
            close_both(c, s)


def test_a_refused_client_that_sent_nothing_is_not_waited_for():
    with full_console() as server:
        c, s = tcp_pair()
        try:
            start = time.monotonic()
            server.process_request(s, ("127.0.0.1", 0))
            assert time.monotonic() - start < 0.75, "the accept loop waited for a client that had sent nothing"
            assert server.drained_in_accept_calls == 1 and server.drained_in_accept_bytes == 0
        finally:
            close_both(c, s)


def test_the_helper_thread_path_is_unchanged_and_does_not_drain_in_the_accept_loop():
    with full_console(helpers_busy=False) as server:
        c, s = tcp_pair()
        try:
            sent(c, s, b"h" * 3000)
            server.process_request(s, ("127.0.0.1", 0))
            c.settimeout(3.0)
            assert c.recv(100).startswith(b"HTTP/1.0 503")  # a client reads the answer before it closes; closing with it unread would send a reset
            c.close()  # ends the helper's lingering early
            assert wait_for(lambda: server.lingered_calls == 1, 5.0)
            assert server.lingered_bytes == 3000
            assert server.drained_in_accept_calls == 0 and server.drained_in_accept_bytes == 0 and server.refused_unlingered == 0
        finally:
            close_both(c, s)


def test_a_drain_that_fails_does_not_skip_the_close(monkeypatch):
    def boom(request, *args):
        raise RuntimeError("the drain failed")
    monkeypatch.setattr(console, "drain_now", boom)
    with full_console() as server:
        c, s = tcp_pair()
        try:
            server.process_request(s, ("127.0.0.1", 0))  # must not raise
            assert s.fileno() == -1, "the connection was left open"
            assert server.drained_in_accept_calls == 0
        finally:
            close_both(c, s)


def test_the_503_is_sent_before_the_drain(monkeypatch):
    real = console.drain_now
    with full_console() as server:
        c, s = tcp_pair()
        got = []

        def spy(request, *args):
            c.settimeout(2.0)
            got.append(c.recv(100))  # what the client can read at the moment the drain runs
            return real(request, *args)
        monkeypatch.setattr(console, "drain_now", spy)
        try:
            sent(c, s, b"p" * 100)
            server.process_request(s, ("127.0.0.1", 0))
            assert len(got) == 1 and got[0].startswith(b"HTTP/1.0 503"), got
        finally:
            close_both(c, s)
