"""Tests of the interarrival jitter estimate (docs/design/jitter-buffer.md). Expected values were worked out by hand before the first run."""

import pytest

from ragleap_phone.jitter import JitterEstimator


def feed(est, pairs):
    out = []
    for ts, t in pairs:
        est.observe(ts, t)
        out.append(est.samples)
    return out


def test_no_packets_give_zero():
    est = JitterEstimator()
    assert est.count == 0 and est.samples == 0.0 and est.milliseconds == 0.0
    est.observe(0, 0.0)
    assert est.count == 1 and est.samples == 0.0


def test_even_spacing_gives_zero():
    est = JitterEstimator()
    feed(est, [(160 * i, 0.02 * i) for i in range(20)])
    assert est.samples == pytest.approx(0.0, abs=1e-6)


def test_one_late_packet_follows_the_recipe():
    est = JitterEstimator()
    out = feed(est, [(0, 0.0), (160, 0.02), (320, 0.05), (480, 0.06), (640, 0.08)])
    assert out == pytest.approx([0.0, 0.0, 5.0, 9.6875, 9.08203125], abs=1e-6)


def test_a_constant_offset_is_ignored():
    est = JitterEstimator()
    feed(est, [(160 * i, 100.0 + 0.02 * i) for i in range(20)])
    assert est.samples == pytest.approx(0.0, abs=1e-6)


def test_timestamp_wrap_is_handled():
    est = JitterEstimator()
    feed(est, [(0xFFFFFF60, 0.0), (0x00000000, 0.02), (160, 0.04)])
    assert est.samples == pytest.approx(0.0, abs=1e-6)


def test_a_reordered_arrival_raises_the_estimate():
    est = JitterEstimator()
    out = feed(est, [(0, 0.0), (320, 0.04), (160, 0.0425)])
    assert out == pytest.approx([0.0, 0.0, 11.25], abs=1e-6)


def test_milliseconds_converts_from_timestamp_units():
    est = JitterEstimator()
    feed(est, [(0, 0.0), (160, 0.02), (320, 0.05), (480, 0.06)])
    assert est.milliseconds == pytest.approx(9.6875 / 8.0, abs=1e-6)
    assert JitterEstimator(16000).clock_rate == 16000
    for bad in (0, -1, True, 1.5, "8000"):
        with pytest.raises(ValueError):
            JitterEstimator(bad)


@pytest.mark.parametrize("timestamp", [-1, 0x100000000, True, 1.5, "1"])
def test_observe_rejects_invalid_rtp_timestamps_without_mutating_state(timestamp):
    est = JitterEstimator()
    est.observe(10, 0.0)
    with pytest.raises(ValueError, match="rtp_timestamp"):
        est.observe(timestamp, 0.02)
    assert est.count == 1 and est._prev == (10, 0.0) and est.samples == 0.0


@pytest.mark.parametrize("arrival", [float("nan"), float("inf"), float("-inf"), True, "0.02", 10**400])
def test_observe_rejects_non_finite_or_non_numeric_arrival_without_mutating_state(arrival):
    est = JitterEstimator()
    est.observe(10, 0.0)
    with pytest.raises(ValueError, match="arrival_seconds"):
        est.observe(170, arrival)
    assert est.count == 1 and est._prev == (10, 0.0) and est.samples == 0.0
