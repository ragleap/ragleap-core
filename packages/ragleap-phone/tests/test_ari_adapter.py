"""Tests of the Asterisk externalMedia adapter core (docs/design/asterisk-externalmedia-adapter.md). Fakes only: a fake REST object, a
fake event stream and a fake endpoint. They pin the sequence and the failure rules of the note and our assumptions about the event shapes
(taken from memory and secondary sources); they show self-consistency, not how Asterisk behaves. Expected values were written down before
the first run."""

import asyncio

import pytest

from ragleap_phone.adapter import Capabilities
from ragleap_phone.ari_adapter import AriExternalMediaAdapter
from ragleap_phone.udp import RtpMediaEndpoint

END = object()
SETTLE = 0.1


class Events:
    def __init__(self):
        self.q = asyncio.Queue()

    def put(self, item):
        self.q.put_nowait(item)

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.q.get()
        if item is END:
            raise StopAsyncIteration
        return item


class FakeRest:
    def __init__(self, variables=None, fail=None, delay=None):
        self.calls = []
        self.variables = {"UNICASTRTP_LOCAL_ADDRESS": "127.0.0.1", "UNICASTRTP_LOCAL_PORT": "12000"} if variables is None else variables
        self.fail = fail or {}
        self.delay = delay or {}

    async def _do(self, name, *args):
        self.calls.append((name,) + args)
        if name in self.delay:
            await asyncio.sleep(self.delay[name])
        if name in self.fail:
            raise self.fail[name]

    async def create_external_media(self, app, external_host, fmt):
        await self._do("create_external_media", app, external_host, fmt)
        return {"id": "ext-1"}

    async def get_channel_variable(self, channel_id, name):
        await self._do("get_channel_variable", channel_id, name)
        return self.variables.get(name)

    async def create_bridge(self):
        await self._do("create_bridge")
        return "bridge-1"

    async def add_to_bridge(self, bridge_id, channel_id):
        await self._do("add_to_bridge", bridge_id, channel_id)

    async def delete_bridge(self, bridge_id):
        await self._do("delete_bridge", bridge_id)

    async def delete_channel(self, channel_id):
        await self._do("delete_channel", channel_id)


class FakeCall:
    def __init__(self):
        self.ended = False

    async def hangup(self):
        self.ended = True


class FakeEndpoint:
    def __init__(self, address=("127.0.0.1", 40000)):
        self._address = address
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
        self.local_address = self._address
        handler = asyncio.create_task(on_call(self.call))
        while not self.closed and not handler.done():
            await asyncio.sleep(0.001)
        await self.call.hangup()
        await handler


def start(cid):
    return {"type": "StasisStart", "channel": {"id": cid}}


def end(cid, kind="StasisEnd"):
    return {"type": kind, "channel": {"id": cid}}


def make(finish=False, rest=None, **kw):
    rest = rest or FakeRest()
    events = Events()
    endpoints = []

    def factory():
        ep = FakeEndpoint()
        endpoints.append(ep)
        return ep

    adapter = AriExternalMediaAdapter(rest, events, "gabarial", endpoint_factory=factory, **kw)
    started = asyncio.Event()

    async def on_call(call):
        started.set()
        while not finish and not call.ended:
            await asyncio.sleep(0.001)

    return adapter, rest, events, endpoints, started, on_call


async def finish_run(task, events, adapter):
    await adapter.close()
    events.put(END)
    await asyncio.wait_for(task, 2)


def test_a_caller_gets_a_media_channel_a_remote_and_a_bridge_in_order():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make()
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("1700.1"))
        await asyncio.wait_for(started.wait(), 2)
        assert rest.calls == [
            ("create_external_media", "gabarial", "127.0.0.1:40000", "ulaw"),
            ("get_channel_variable", "ext-1", "UNICASTRTP_LOCAL_ADDRESS"),
            ("get_channel_variable", "ext-1", "UNICASTRTP_LOCAL_PORT"),
            ("create_bridge",),
            ("add_to_bridge", "bridge-1", "1700.1"),
            ("add_to_bridge", "bridge-1", "ext-1"),
        ]
        assert endpoints[0].expected == ("127.0.0.1", 12000)
        assert adapter.counts["calls_started"] == 1
        events.put(end("1700.1"))
        events.put(END)
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(task, 2)
        assert rest.calls[6:] == [("delete_bridge", "bridge-1"), ("delete_channel", "ext-1")]
        assert endpoints[0].closed and endpoints[0].call.ended
        assert adapter.counts["remote_ended"] == 1 and adapter.counts["stream_ended"] == 1
    asyncio.run(main())


def test_the_caller_is_hung_up_only_when_the_operator_asks():
    async def scenario(hangup_caller):
        adapter, rest, events, endpoints, started, on_call = make(finish=True, hangup_caller=hangup_caller)
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("1700.1"))
        await asyncio.wait_for(started.wait(), 2)
        await asyncio.sleep(SETTLE)
        tail = rest.calls[6:]
        await finish_run(task, events, adapter)
        return tail

    async def main():
        assert await scenario(False) == [("delete_bridge", "bridge-1"), ("delete_channel", "ext-1")]
        assert await scenario(True) == [("delete_bridge", "bridge-1"), ("delete_channel", "ext-1"), ("delete_channel", "1700.1")]
    asyncio.run(main())


def test_a_failed_media_channel_request_is_counted_and_nothing_is_cleaned_up():
    async def main():
        rest = FakeRest(fail={"create_external_media": OSError("secret detail")})
        adapter, rest, events, endpoints, started, on_call = make(rest=rest)
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("1700.1"))
        await asyncio.sleep(SETTLE)
        assert adapter.counts["setup_failed"] == 1 and adapter.last_error == "ari_request_failed"
        assert "secret" not in repr(adapter.counts) and "secret" not in adapter.last_error
        assert not started.is_set()
        assert rest.calls == [("create_external_media", "gabarial", "127.0.0.1:40000", "ulaw"), ("delete_channel", "1700.1")]
        await finish_run(task, events, adapter)
    asyncio.run(main())


def test_bad_media_addresses_are_refused_and_the_media_channel_deleted():
    good = {"UNICASTRTP_LOCAL_ADDRESS": "127.0.0.1", "UNICASTRTP_LOCAL_PORT": "12000"}
    variants = [
        {"UNICASTRTP_LOCAL_PORT": "12000"},
        dict(good, UNICASTRTP_LOCAL_ADDRESS="not-an-ip"),
        dict(good, UNICASTRTP_LOCAL_ADDRESS=" 127.0.0.1"),
        dict(good, UNICASTRTP_LOCAL_PORT="abc"),
        dict(good, UNICASTRTP_LOCAL_PORT="0"),
        dict(good, UNICASTRTP_LOCAL_PORT="70000"),
        dict(good, UNICASTRTP_LOCAL_PORT="\uff11\uff12"),
    ]

    async def main():
        for variables in variants:
            adapter, rest, events, endpoints, started, on_call = make(rest=FakeRest(variables=variables))
            task = asyncio.create_task(adapter.run(on_call))
            events.put(start("1700.1"))
            await asyncio.sleep(SETTLE)
            assert adapter.last_error == "bad_media_address", variables
            assert ("delete_channel", "ext-1") in rest.calls and ("create_bridge",) not in rest.calls, variables
            assert not started.is_set()
            await finish_run(task, events, adapter)
    asyncio.run(main())


def test_a_slow_request_times_out():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make(rest=FakeRest(delay={"get_channel_variable": 1.0}), request_timeout=0.05)
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("1700.1"))
        await asyncio.sleep(0.3)
        assert adapter.last_error == "ari_timeout" and adapter.counts["setup_failed"] == 1
        assert ("delete_channel", "ext-1") in rest.calls and ("create_bridge",) not in rest.calls
        await finish_run(task, events, adapter)
    asyncio.run(main())


def test_a_second_caller_and_other_channels_are_ignored_while_busy():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make()
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("a.1"))
        await asyncio.wait_for(started.wait(), 2)
        events.put(start("b.2"))
        events.put(end("zzz"))
        await asyncio.sleep(SETTLE)
        assert adapter.counts["ignored_while_busy"] == 1 and adapter.counts["remote_ended"] == 0
        assert len(endpoints) == 1 and not endpoints[0].call.ended
        events.put(end("a.1"))
        events.put(END)
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(task, 2)
        assert adapter.counts["remote_ended"] == 1
    asyncio.run(main())


def test_bad_ids_and_bad_events_are_counted_and_never_used():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make()
        for item in (start("../x"), start("a b"), start(5), {"type": "StasisStart"}, "text", 42, END):
            events.put(item)
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(adapter.run(on_call), 2)
        assert adapter.counts["bad_channel_id"] == 4 and adapter.counts["bad_event"] == 2
        assert rest.calls == [] and endpoints == []
    asyncio.run(main())


def test_the_stream_ending_raises_unless_the_adapter_was_closed():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make()
        events.put(END)
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(adapter.run(on_call), 2)
        assert adapter.counts["stream_ended"] == 1
        adapter, rest, events, endpoints, started, on_call = make()
        await adapter.close()
        events.put(END)
        assert await asyncio.wait_for(adapter.run(on_call), 2) is None
    asyncio.run(main())


def test_a_hangup_before_setup_skips_it():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make()
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("c.1"))
        events.put(end("c.1"))
        await asyncio.sleep(SETTLE)
        assert rest.calls == [] and not started.is_set()
        assert adapter.counts["remote_ended"] == 1 and adapter.counts["calls_started"] == 0 and adapter.counts["setup_failed"] == 0
        await finish_run(task, events, adapter)
    asyncio.run(main())


def test_an_error_in_the_call_handler_is_raised_by_run():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make()

        async def bad(call):
            raise KeyError("boom")

        task = asyncio.create_task(adapter.run(bad))
        events.put(start("d.1"))
        await asyncio.sleep(SETTLE)
        events.put(END)
        with pytest.raises(KeyError):
            await asyncio.wait_for(task, 2)
        assert rest.calls[-3:] == [("delete_bridge", "bridge-1"), ("delete_channel", "ext-1"), ("delete_channel", "d.1")]
    asyncio.run(main())


def test_name_and_capabilities():
    adapter = AriExternalMediaAdapter(FakeRest(), object(), "gabarial")
    assert adapter.name == "asterisk-externalmedia"
    assert adapter.capabilities == Capabilities("ari-externalmedia", ("ulaw", "alaw"), (16000,), False, True, 1)
    assert isinstance(adapter._factory(), RtpMediaEndpoint)


def test_arguments_are_validated():
    for kw in (dict(app=""), dict(app="a b"), dict(app=5), dict(app="x/y"), dict(law="mulaw"), dict(request_timeout=0),
               dict(request_timeout=True), dict(request_timeout="5"), dict(hangup_caller="yes")):
        args = dict(app="gabarial")
        args.update(kw)
        with pytest.raises(ValueError):
            AriExternalMediaAdapter(FakeRest(), object(), **args)
    AriExternalMediaAdapter(FakeRest(), object(), "gabarial", law="alaw", hangup_caller=True, request_timeout=1)


def test_the_caller_is_hung_up_by_default_when_our_side_ends():
    async def main():
        adapter, rest, events, endpoints, started, on_call = make(finish=True)
        task = asyncio.create_task(adapter.run(on_call))
        events.put(start("1700.1"))
        await asyncio.wait_for(started.wait(), 2)
        await asyncio.sleep(SETTLE)
        await finish_run(task, events, adapter)
        return rest.calls[6:]

    assert asyncio.run(main()) == [("delete_bridge", "bridge-1"), ("delete_channel", "ext-1"), ("delete_channel", "1700.1")]
