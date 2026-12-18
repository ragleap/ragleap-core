"""Tests of the REST half of the ARI client (docs/design/asterisk-externalmedia-adapter.md). A fake ARI server on 127.0.0.1 over real
sockets that sends only constant headers; no Asterisk. They pin the requests as read in the Asterisk reference pages and our assumptions
about the response fields (value, id), so they show self-consistency, not how Asterisk behaves. Expected values were written down before
the first run."""

import asyncio
import base64
import http.server
import json
import secrets
import socket
import threading
import time
import urllib.parse

import pytest

from ragleap_phone.ari_adapter import AriExternalMediaAdapter
from ragleap_phone.ari_client import MAX_RESPONSE, AriHttpClient, AriRequestError

USER = "gabarial"
PASSWORD = "pw-" + secrets.token_hex(8)
AUTH = "Basic " + base64.b64encode((USER + ":" + PASSWORD).encode()).decode()


def J(obj, status=200, delay=0):
    return (status, json.dumps(obj).encode(), delay)


class FakeAri:
    def __init__(self, routes):
        self.routes = routes
        self.log = []
        self.server = None
        self.port = None

    def __enter__(self):
        ari = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _serve(self):
                parts = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(parts.query))
                ari.log.append((self.command, parts.path, query, self.headers.get("Authorization")))
                route = ari.routes.get((self.command, parts.path))
                if callable(route):
                    route = route(query)
                status, body, delay = route if route else (404, b"{}", 0)
                if delay:
                    time.sleep(delay)
                if status == 302:
                    self.send_response(302)
                    self.send_header("Location", "/ari/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_DELETE = _serve

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def client(self, **kw):
        return AriHttpClient("http://127.0.0.1:%d/ari" % self.port, USER, PASSWORD, **kw)


def run(coro):
    return asyncio.run(coro)


def test_create_external_media_sends_the_documented_request(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    routes = {("POST", "/ari/channels/externalMedia"): J({"id": "ext-1", "name": "UnicastRTP/x"})}
    with FakeAri(routes) as ari:
        res = run(ari.client().create_external_media("gabarial", "127.0.0.1:40000", "ulaw"))
    assert res["id"] == "ext-1"
    assert ari.log == [("POST", "/ari/channels/externalMedia", {"app": "gabarial", "external_host": "127.0.0.1:40000", "format": "ulaw"}, AUTH)]


def test_channel_variable_gives_the_value_or_none():
    def variable(q):
        return J({"value": "127.0.0.1"}) if q.get("variable") == "UNICASTRTP_LOCAL_ADDRESS" else (404, b"{}", 0)

    routes = {("GET", "/ari/channels/ext-1/variable"): variable, ("GET", "/ari/channels/ext-2/variable"): J({"value": 5})}
    with FakeAri(routes) as ari:
        c = ari.client()
        assert run(c.get_channel_variable("ext-1", "UNICASTRTP_LOCAL_ADDRESS")) == "127.0.0.1"
        assert run(c.get_channel_variable("ext-1", "UNICASTRTP_LOCAL_PORT")) is None
        with pytest.raises(AriRequestError) as exc:
            run(c.get_channel_variable("ext-2", "X"))
        assert exc.value.code == "bad_response"
    assert ari.log[0][2] == {"variable": "UNICASTRTP_LOCAL_ADDRESS"}


def test_bridge_requests_and_deletes():
    routes = {
        ("POST", "/ari/bridges"): J({"id": "bridge-1"}),
        ("POST", "/ari/bridges/bridge-1/addChannel"): (204, b"", 0),
        ("DELETE", "/ari/bridges/bridge-1"): (204, b"", 0),
        ("DELETE", "/ari/channels/ext-1"): (204, b"", 0),
    }
    with FakeAri(routes) as ari:
        c = ari.client()
        assert run(c.create_bridge()) == "bridge-1"
        assert run(c.add_to_bridge("bridge-1", "1700.1")) is None
        assert run(c.delete_bridge("bridge-1")) is None
        assert run(c.delete_channel("ext-1")) is None
        assert run(c.delete_channel("gone-1")) is None
    assert [(m, p) for m, p, q, a in ari.log] == [
        ("POST", "/ari/bridges"), ("POST", "/ari/bridges/bridge-1/addChannel"), ("DELETE", "/ari/bridges/bridge-1"),
        ("DELETE", "/ari/channels/ext-1"), ("DELETE", "/ari/channels/gone-1")]
    assert ari.log[0][2] == {"type": "mixing"} and ari.log[1][2] == {"channel": "1700.1"}


def test_http_errors_are_short_codes_without_secrets():
    routes = {("POST", "/ari/bridges"): (500, b'{"message": "secret detail"}', 0)}
    with FakeAri(routes) as ari:
        with pytest.raises(AriRequestError) as exc:
            run(ari.client().create_bridge())
    assert exc.value.code == "http_500" and exc.value.args == ("http_500",)


@pytest.mark.parametrize("failure, code", [(ConnectionRefusedError, "network"), (TimeoutError, "timeout")])
def test_connection_errors_are_short_codes_without_secrets(monkeypatch, failure, code):
    # A closed loopback port may time out before the OS reports connection refused.
    # Keep the HTTP client and urllib's error handling, but choose the socket error.
    def fail_connect(*args, **kwargs):
        raise failure("secret detail 127.0.0.1 " + PASSWORD)

    monkeypatch.setattr(socket, "create_connection", fail_connect)
    with pytest.raises(AriRequestError) as exc:
        run(AriHttpClient("http://127.0.0.1:8088/ari", USER, PASSWORD, timeout=1.0).create_bridge())
    assert exc.value.code == code and exc.value.args == (code,)
    text = repr(exc.value) + str(exc.value)
    assert PASSWORD not in text and "127.0.0.1" not in text and "secret" not in text


def test_redirects_are_refused_and_not_followed():
    routes = {("POST", "/ari/bridges"): (302, b"", 0)}
    with FakeAri(routes) as ari:
        with pytest.raises(AriRequestError) as exc:
            run(ari.client().create_bridge())
    assert exc.value.code == "redirect"
    assert [p for m, p, q, a in ari.log] == ["/ari/bridges"]


def test_bad_responses_are_refused():
    routes = {
        ("POST", "/ari/bridges"): (200, b"x" * (MAX_RESPONSE + 1), 0),
        ("GET", "/ari/channels/c1/variable"): (200, b"not json", 0),
        ("POST", "/ari/channels/externalMedia"): J([1]),
    }
    with FakeAri(routes) as ari:
        c = ari.client()
        for call in (c.create_bridge(), c.get_channel_variable("c1", "X"), c.create_external_media("app", "127.0.0.1:1", "ulaw")):
            with pytest.raises(AriRequestError) as exc:
                run(call)
            assert exc.value.code == "bad_response"


def test_base_url_credentials_and_timeout_rules():
    for bad in ("ftp://127.0.0.1/ari", "http:///ari", "http://%s@127.0.0.1/ari" % "u:p", "http://127.0.0.1/ari?x=1",
                "http://127.0.0.1/ari#f", "127.0.0.1", 5, "http://127.0.0.1:99999/ari"):
        with pytest.raises(ValueError):
            AriHttpClient(bad, USER, PASSWORD)
    with pytest.raises(ValueError):
        AriHttpClient("http://10.0.0.5:8088/ari", USER, PASSWORD)
    with pytest.warns(RuntimeWarning):
        AriHttpClient("http://10.0.0.5:8088/ari", USER, PASSWORD, allow_non_loopback=True)
    for user, password in (("", PASSWORD), (USER, ""), ("a:b", PASSWORD), (None, PASSWORD), (USER, None), ("us\ner", PASSWORD)):
        with pytest.raises(ValueError):
            AriHttpClient("http://127.0.0.1:8088/ari", user, password)
    for bad in (0, -1, True, "5"):
        with pytest.raises(ValueError):
            AriHttpClient("http://127.0.0.1:8088/ari", USER, PASSWORD, timeout=bad)
    AriHttpClient("http://localhost:8088/ari", USER, PASSWORD)
    AriHttpClient("https://[::1]:8089/ari", USER, PASSWORD)


def test_ids_and_names_are_checked_before_any_request():
    with FakeAri({}) as ari:
        c = ari.client()
        for call in (c.delete_channel("../x"), c.delete_bridge("a b"), c.create_external_media("bad app", "127.0.0.1:1", "ulaw"),
                     c.create_external_media("app", "127.0.0.1:1", "u law"), c.create_external_media("app", "evil host:1", "ulaw"),
                     c.get_channel_variable("ok", "bad name"), c.add_to_bridge("b", "c/d")):
            with pytest.raises(ValueError):
                run(call)
    assert ari.log == []


def test_repr_hides_the_credentials():
    with FakeAri({}) as ari:
        c = ari.client()
        assert repr(c) == "<AriHttpClient http://127.0.0.1:%d/ari>" % ari.port
        assert PASSWORD not in repr(c)


def test_a_slow_server_times_out():
    routes = {("GET", "/ari/channels/c1/variable"): J({"value": "x"}, delay=0.8)}
    with FakeAri(routes) as ari:
        with pytest.raises(AriRequestError) as exc:
            run(ari.client(timeout=0.2).get_channel_variable("c1", "X"))
    assert exc.value.code == "timeout"


class Events:
    def __init__(self):
        self.q = asyncio.Queue()

    def put(self, item):
        self.q.put_nowait(item)

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.q.get()
        if item is None:
            raise StopAsyncIteration
        return item


class FakeCall:
    def __init__(self):
        self.ended = False

    async def hangup(self):
        self.ended = True


class FakeEndpoint:
    def __init__(self):
        self.local_address = None
        self.call = None
        self.expected = None
        self.closed = False

    def expect_remote(self, ip, port):
        self.expected = (ip, port)

    async def close(self):
        self.closed = True
        if self.call is not None:
            await self.call.hangup()

    async def run(self, on_call):
        self.call = FakeCall()
        self.local_address = ("127.0.0.1", 40000)
        handler = asyncio.create_task(on_call(self.call))
        while not self.closed and not handler.done():
            await asyncio.sleep(0.001)
        await self.call.hangup()
        await handler


def test_the_adapter_core_works_with_the_http_client_against_the_fake_server():
    values = {"UNICASTRTP_LOCAL_ADDRESS": "127.0.0.1", "UNICASTRTP_LOCAL_PORT": "12000"}
    routes = {
        ("POST", "/ari/channels/externalMedia"): J({"id": "ext-1"}),
        ("GET", "/ari/channels/ext-1/variable"): lambda q: J({"value": values[q["variable"]]}),
        ("POST", "/ari/bridges"): J({"id": "bridge-1"}),
        ("POST", "/ari/bridges/bridge-1/addChannel"): (204, b"", 0),
        ("DELETE", "/ari/bridges/bridge-1"): (204, b"", 0),
        ("DELETE", "/ari/channels/ext-1"): (204, b"", 0),
    }

    async def main(ari):
        events = Events()
        ep = FakeEndpoint()
        adapter = AriExternalMediaAdapter(ari.client(), events, "gabarial", endpoint_factory=lambda: ep)
        started = asyncio.Event()

        async def on_call(call):
            started.set()
            while not call.ended:
                await asyncio.sleep(0.001)

        task = asyncio.create_task(adapter.run(on_call))
        events.put({"type": "StasisStart", "channel": {"id": "1700.1"}})
        await asyncio.wait_for(started.wait(), 5)
        events.put({"type": "StasisEnd", "channel": {"id": "1700.1"}})
        events.put(None)
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(task, 5)
        return ep

    with FakeAri(routes) as ari:
        ep = run(main(ari))
    var = "/ari/channels/ext-1/variable"
    add = "/ari/bridges/bridge-1/addChannel"
    assert [(m, p) for m, p, q, a in ari.log] == [
        ("POST", "/ari/channels/externalMedia"), ("GET", var), ("GET", var), ("POST", "/ari/bridges"), ("POST", add), ("POST", add),
        ("DELETE", "/ari/bridges/bridge-1"), ("DELETE", "/ari/channels/ext-1")]
    assert all(a == AUTH for m, p, q, a in ari.log)
    assert ep.expected == ("127.0.0.1", 12000)
