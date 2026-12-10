"""Tests of the event stream half of the ARI client (docs/design/asterisk-externalmedia-adapter.md). A fake connection for most
cases and, when the websockets extra is installed, a real websocket server on loopback. They pin our rules and our assumptions about the
event shapes (taken from memory and secondary sources), so they show self-consistency, not how Asterisk behaves. Expected values were
written down before the first run."""

import asyncio
import base64
import json
import logging
import secrets

import pytest

from ragleap_phone.ari_events import MAX_EVENT, AriEventError, AriEventSource, _check_signature

USER = "gabarial"
PASSWORD = "pw-" + secrets.token_hex(8)
AUTH = "Basic " + base64.b64encode((USER + ":" + PASSWORD).encode()).decode()
START = json.dumps({"type": "StasisStart", "channel": {"id": "a.1"}})
END = json.dumps({"type": "StasisEnd", "channel": {"id": "a.1"}})


class FakeConn:
    def __init__(self, messages, block=False, error=None):
        self.messages = list(messages)
        self.block = block
        self.error = error
        self.closed = asyncio.Event()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.messages:
            return self.messages.pop(0)
        if self.error is not None:
            raise self.error
        if self.block:
            await self.closed.wait()
        raise StopAsyncIteration

    async def close(self):
        self.closed.set()


class FakeConnect:
    def __init__(self, conn=None, error=None):
        self.conn = conn
        self.error = error
        self.calls = []

    def __call__(self, uri, **kwargs):
        self.calls.append((uri, kwargs))
        return self

    async def __aenter__(self):
        if self.error is not None:
            raise self.error
        return self.conn

    async def __aexit__(self, *exc):
        return False


def source(connect, **kw):
    return AriEventSource("ws://127.0.0.1:8088/ari/events", "gabarial", USER, PASSWORD, connect=connect, **kw)


async def collect(src):
    return [event async for event in src]


def test_events_are_parsed_and_the_connection_follows_our_rules():
    async def main():
        conn = FakeConn([START, END])
        connect = FakeConnect(conn=conn)
        events = await collect(source(connect))
        return events, connect.calls

    events, calls = asyncio.run(main())
    assert [e["type"] for e in events] == ["StasisStart", "StasisEnd"]
    uri, kw = calls[0]
    assert uri == "ws://127.0.0.1:8088/ari/events?app=gabarial" and PASSWORD not in uri
    assert kw["additional_headers"] == {"Authorization": AUTH}
    assert kw["proxy"] is None and kw["open_timeout"] == 5.0
    assert isinstance(kw["logger"], logging.Logger) and not kw["logger"].name.startswith("websockets")
    assert not kw["logger"].isEnabledFor(logging.CRITICAL)


def test_bad_messages_end_the_stream_with_a_short_code():
    cases = [(b"bytes", "bad_message"), ("not json", "bad_message"), ("[1]", "bad_message"), (5, "bad_message"),
             (json.dumps({"x": "y" * (MAX_EVENT + 10)}), "event_too_large")]

    async def one(message):
        src = source(FakeConnect(conn=FakeConn([START, message])))
        got = []
        with pytest.raises(AriEventError) as exc:
            async for event in src:
                got.append(event)
        return got, exc.value

    for message, code in cases:
        got, err = asyncio.run(one(message))
        assert len(got) == 1 and err.code == code and err.args == (code,)


def test_connection_failures_become_codes_without_secrets():
    async def one(error, messages=()):
        src = source(FakeConnect(conn=FakeConn(messages, error=error), error=None if messages else error))
        with pytest.raises(AriEventError) as exc:
            await collect(src)
        return exc.value

    for error, code in ((OSError("secret detail 127.0.0.1"), "connect_failed"), (asyncio.TimeoutError(), "connect_timeout"),
                        (TimeoutError(), "connect_timeout")):
        err = asyncio.run(one(error))
        assert err.code == code
        text = repr(err) + str(err)
        assert "secret" not in text and "127.0.0.1" not in text and PASSWORD not in text
    assert asyncio.run(one(OSError("boom"), messages=[START])).code == "closed"


def test_url_credential_and_timeout_rules():
    def make(url="ws://127.0.0.1:8088/ari/events", app="gabarial", user=USER, password=PASSWORD, **kw):
        return AriEventSource(url, app, user, password, **kw)

    for bad in ("http://127.0.0.1/ari/events", "ws:///ari/events", "ws://%s@127.0.0.1/ari/events" % "u:p", "ws://127.0.0.1/ari/events?x=1",
                "ws://127.0.0.1/ari/events#f", "127.0.0.1", 5, "ws://127.0.0.1:99999/ari/events", "ws://127.0.0.1:8088", "ws://127.0.0.1:8088/"):
        with pytest.raises(ValueError):
            make(url=bad)
    with pytest.raises(ValueError):
        make(url="ws://10.0.0.5:8088/ari/events")
    with pytest.warns(RuntimeWarning):
        make(url="ws://10.0.0.5:8088/ari/events", allow_non_loopback=True)
    for app in ("", "a b", 5, "x/y"):
        with pytest.raises(ValueError):
            make(app=app)
    for user, password in (("", PASSWORD), (USER, ""), ("a:b", PASSWORD), (None, PASSWORD), (USER, None), ("us\ner", PASSWORD)):
        with pytest.raises(ValueError):
            make(user=user, password=password)
    for bad in (0, -1, True, "5"):
        with pytest.raises(ValueError):
            make(open_timeout=bad)
    make(url="ws://localhost:8088/ari/events")
    make(url="wss://[::1]:8089/ari/events")


def test_repr_hides_the_credentials():
    src = source(FakeConnect(conn=FakeConn([])))
    assert repr(src) == "<AriEventSource ws://127.0.0.1:8088/ari/events>"
    assert PASSWORD not in repr(src)


def test_a_library_without_a_needed_option_is_refused():
    class Complete:
        def __init__(self, uri, additional_headers=None, proxy=None, logger=None, open_timeout=None):
            pass

    class NoLogger:
        def __init__(self, uri, additional_headers=None, proxy=None, open_timeout=None):
            pass

    assert _check_signature(Complete) is Complete
    with pytest.raises(AriEventError) as exc:
        _check_signature(NoLogger)
    assert exc.value.code == "unsupported_websockets"
    with pytest.raises(AriEventError) as exc:
        _check_signature(len)
    assert exc.value.code == "unsupported_websockets"


def test_close_ends_the_stream_without_an_error():
    async def main():
        conn = FakeConn([START], block=True)
        src = source(FakeConnect(conn=conn))
        got = []

        async def reader():
            async for event in src:
                got.append(event)

        task = asyncio.create_task(reader())
        for _ in range(400):
            if got:
                break
            await asyncio.sleep(0.005)
        await src.close()
        await asyncio.wait_for(task, 3)
        return got, conn

    got, conn = asyncio.run(main())
    assert len(got) == 1 and conn.closed.is_set()


def test_a_real_websocket_server_on_loopback_and_no_credentials_in_client_logs(caplog):
    pytest.importorskip("websockets.asyncio.client")
    server_mod = pytest.importorskip("websockets.asyncio.server")
    caplog.set_level(logging.DEBUG)
    seen = {}

    async def handler(ws):
        seen["auth"] = ws.request.headers.get("Authorization")
        seen["path"] = ws.request.path
        await ws.send(START)
        await ws.send(END)
        await ws.close()

    async def main():
        async with server_mod.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            src = AriEventSource("ws://127.0.0.1:%d/ari/events" % port, "gabarial", USER, PASSWORD)
            return await asyncio.wait_for(collect(src), 10)

    events = asyncio.run(main())
    assert [e["type"] for e in events] == ["StasisStart", "StasisEnd"]
    assert seen == {"auth": AUTH, "path": "/ari/events?app=gabarial"}
    b64 = AUTH.split(" ", 1)[1]
    leaks = [r.name for r in caplog.records
             if not r.name.startswith("websockets.server") and (PASSWORD in r.getMessage() or b64 in r.getMessage())]
    assert leaks == []
