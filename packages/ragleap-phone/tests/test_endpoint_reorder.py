"""The opt-in reorder buffer inside the endpoint (docs/design/jitter-buffer.md). Expected values were written down before the first run.
Hand-built packets and a fake clock: this shows self-consistency, not behaviour on a real network."""

import asyncio

import pytest

from ragleap_phone import rtp
from ragleap_phone.endpoint import EndpointConfig, RtpCall
from ragleap_phone.udp import RtpMediaEndpoint

SRC = ("10.0.0.5", 4000)
QUIET = b"\xff" * 160  # mu-law zero
LOUD = b"\x80" * 160  # mu-law, large positive


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class Transport:
    def sendto(self, datagram, remote):
        pass


def _cfg(**kw):
    base = dict(law="ulaw", remote_ip="10.0.0.5", remote_port=4000)
    base.update(kw)
    return EndpointConfig(**base)


def _p(seq, payload=QUIET, ssrc=7, pt=0):
    return rtp.build(pt, seq, 160 * seq, ssrc, payload)


async def _drain(call):
    return [f async for f in call.audio_in()]


def _samples(call):
    return [x for f in asyncio.run(_drain(call)) for x in f.to_samples()]


def _peak(samples):
    return max((abs(x) for x in samples), default=0)


def _play(depth, order):
    clk = Clock()
    call = RtpCall(_cfg(reorder_depth=depth), clock=clk)
    for s in order:
        call.on_datagram(_p(s, LOUD if s == 2 else QUIET), SRC)
    clk.t += 11  # past the idle timeout
    assert call.tick() is True
    return call, _samples(call)


def test_reorder_depth_is_checked():
    for bad in (-1, 11, True, 1.5, "2"):
        with pytest.raises(ValueError):
            _cfg(reorder_depth=bad)
    assert _cfg().reorder_depth == 0
    assert _cfg(reorder_depth=10).reorder_depth == 10


def test_depth_zero_adds_no_counters_and_poll_does_nothing():
    call = RtpCall(_cfg(), clock=Clock())
    call.on_datagram(_p(1), SRC)
    call.poll()
    assert not [k for k in call.counts if k.startswith("reorder_")]
    assert call.counts["accepted"] == 1


def test_a_reordered_stream_keeps_all_its_audio_with_a_buffer():
    call, samples = _play(3, (1, 3, 2))
    assert _peak(samples) > 0
    c = call.counts
    assert c["accepted"] == 3 and c["duplicate_or_late"] == 0 and c["reorder_reordered"] == 1


def test_without_a_buffer_the_reordered_packet_is_lost():
    call, samples = _play(0, (1, 3, 2))
    assert _peak(samples) == 0
    c = call.counts
    assert c["accepted"] == 2 and c["duplicate_or_late"] == 1
    _, with_buffer = _play(3, (1, 3, 2))
    assert len(samples) == len(with_buffer)


def test_an_overdue_packet_is_released_by_poll():
    clk = Clock()
    call = RtpCall(_cfg(reorder_depth=3), clock=clk)
    call.on_datagram(_p(1), SRC)
    call.on_datagram(_p(3), SRC)
    assert call.counts["accepted"] == 1 and call.counts["reorder_held"] == 1
    clk.t += 0.05
    call.poll()
    assert call.counts["accepted"] == 1
    clk.t += 0.02
    call.poll()
    assert call.counts["accepted"] == 2 and call.counts["reorder_gaps_given_up"] == 1


def test_ending_the_call_releases_held_packets():
    clk = Clock()
    call = RtpCall(_cfg(reorder_depth=3), clock=clk)
    call.on_datagram(_p(1), SRC)
    call.on_datagram(_p(3, LOUD), SRC)
    assert call.counts["accepted"] == 1
    clk.t += 11
    assert call.tick() is True
    samples = _samples(call)
    assert call.counts["accepted"] == 2
    assert _peak(samples) > 0


def test_a_bad_first_datagram_with_another_ssrc_turns_reordering_off_for_the_call():
    call = RtpCall(_cfg(reorder_depth=3), clock=Clock())
    call.on_datagram(_p(5, ssrc=99, pt=8), SRC)  # wrong payload type for ulaw, but it looks like RTP
    for s in (1, 3, 2):
        call.on_datagram(_p(s), SRC)
    c = call.counts
    assert c["wrong_payload_type"] == 1
    assert c["reorder_other_ssrc"] == 3
    assert c["accepted"] == 2 and c["duplicate_or_late"] == 1


def test_the_20_ms_step_releases_overdue_packets():
    clk = Clock()
    cfg = _cfg(reorder_depth=3)
    ep = RtpMediaEndpoint(cfg, clock=clk)
    call = RtpCall(cfg, clock=clk)
    ep.call = call
    ep._transport = Transport()
    call.on_datagram(_p(1), SRC)
    call.on_datagram(_p(3), SRC)
    assert call.counts["accepted"] == 1
    clk.t += 0.07
    ep.step()
    assert call.counts["accepted"] == 2
