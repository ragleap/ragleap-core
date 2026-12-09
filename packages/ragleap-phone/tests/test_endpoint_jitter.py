"""The arrival jitter estimate inside the endpoint (docs/design/jitter-buffer.md). Expected values were worked out by hand before the first
run. Hand-built packets and a fake clock: self-consistency, not behaviour on a real network."""

import pytest

from ragleap_phone import rtp
from ragleap_phone.endpoint import EndpointConfig, RtpCall

SRC = ("10.0.0.5", 4000)
PAYLOAD = b"\xff" * 160
BASE = 1000.0


class Clock:
    def __init__(self, t=BASE):
        self.t = t

    def __call__(self):
        return self.t


def _cfg(**kw):
    base = dict(law="ulaw", remote_ip="10.0.0.5", remote_port=4000)
    base.update(kw)
    return EndpointConfig(**base)


def _p(seq, ssrc=7, pt=0):
    return rtp.build(pt, seq, 160 * seq, ssrc, PAYLOAD)


def _run(call, clk, script, source=SRC):
    out = []
    for t, d in script:
        clk.t = BASE + t
        call.on_datagram(d, source)
        out.append(call.jitter_ms)
    return out


def test_jitter_follows_the_arrivals_with_a_late_packet():
    clk = Clock()
    call = RtpCall(_cfg(), clock=clk)
    out = _run(call, clk, [(0.0, _p(0)), (0.02, _p(1)), (0.05, _p(2)), (0.06, _p(3)), (0.08, _p(4))])
    assert out == pytest.approx([0.0, 0.0, 5.0 / 8, 9.6875 / 8, 9.08203125 / 8], abs=1e-6)


def test_jitter_is_measured_before_the_buffer():
    script = [(0.0, _p(0)), (0.02, _p(1)), (0.06, _p(3)), (0.061, _p(2)), (0.08, _p(4))]
    results = []
    for depth in (0, 3):
        clk = Clock()
        call = RtpCall(_cfg(reorder_depth=depth), clock=clk)
        results.append(_run(call, clk, script))
    assert results[0] == results[1]
    assert results[0][-1] > 0.0


def test_other_ssrc_other_payload_type_and_short_datagrams_are_not_counted():
    clk = Clock()
    call = RtpCall(_cfg(), clock=clk)
    out = _run(call, clk, [(0.0, _p(0)), (0.01, _p(5, ssrc=9)), (0.012, _p(6, pt=8)), (0.014, b"\x80"), (0.02, _p(1))])
    assert out[-1] == pytest.approx(0.0, abs=1e-6)


def test_a_packet_from_another_source_is_not_counted():
    clk = Clock()
    call = RtpCall(_cfg(), clock=clk)
    clk.t = BASE
    call.on_datagram(_p(0), SRC)
    clk.t = BASE + 0.01
    call.on_datagram(_p(5), ("10.0.0.6", 4000))
    clk.t = BASE + 0.02
    call.on_datagram(_p(1), SRC)
    assert call.jitter_ms == pytest.approx(0.0, abs=1e-6)
    assert call.counts["wrong_source"] == 1
