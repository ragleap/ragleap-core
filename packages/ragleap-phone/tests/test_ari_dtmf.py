"""Digits from ARI events (accept_dtmf). Fakes for Asterisk, a real loopback endpoint; the event shape is assumed, not seen."""

import asyncio

from ragleap_phone.ari_adapter import AriExternalMediaAdapter
from ragleap_phone.endpoint import EndpointConfig
from ragleap_phone.udp import RtpMediaEndpoint

from test_ari_adapter import END, Events, FakeRest


def digit(value, cid="caller-1"):
    return {"type": "ChannelDtmfReceived", "digit": value, "channel": {"id": cid}}


def run(sent, accept=True, config=None):
    async def main():
        events, got = Events(), []
        adapter = AriExternalMediaAdapter(FakeRest(), events, "app", accept_dtmf=accept,
                                          endpoint_factory=lambda: RtpMediaEndpoint(config or EndpointConfig(law="ulaw")))

        async def on_call(call):
            async for event in call.events:
                if event.kind == "dtmf":
                    got.append(event.data)

        task = asyncio.create_task(adapter.run(on_call))
        events.put({"type": "StasisStart", "channel": {"id": "caller-1"}})
        await asyncio.sleep(0.1)
        for item in sent:
            events.put(item)
        await asyncio.sleep(0.1)
        await adapter.close()
        events.put(END)
        await task
        return got, adapter

    return asyncio.run(main())


def test_digits_of_the_caller_become_events():
    got, adapter = run([digit("1"), digit("#"), digit("D")])
    assert got == ["1", "#", "D"]
    assert adapter.capabilities.dtmf is True


def test_the_option_is_off_by_default():
    got, adapter = run([digit("1")], accept=False)
    assert got == []
    assert adapter.capabilities.dtmf is False
    assert adapter.counts["dtmf_ignored"] == 0


def test_other_channels_and_bad_digits_are_ignored_and_counted():
    bad = [digit("1", "ext-1"), digit("1", "other"), digit(""), digit("12"), digit("E"), digit("a"), digit(5), digit(None)]
    got, adapter = run(bad)
    assert got == []
    assert adapter.counts["dtmf_ignored"] == len(bad)


def test_the_rate_limit_applies():
    got, _ = run([digit("2")] * 15)
    assert got == ["2"] * 10


def test_two_digit_sources_are_refused_at_setup():
    got, adapter = run([], config=EndpointConfig(law="ulaw", dtmf_payload_type=101))
    assert got == []
    assert adapter.last_error == "dtmf_two_sources"
