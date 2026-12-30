"""Tests of the StopResult record."""

import dataclasses

import pytest
from ragleap_video.stop_result import CLEAN, FORCED, StopResult


def make(**overrides):
    base = {
        "outcome": CLEAN,
        "withdrawn_at": 10.0,
        "gate_closed_at": 10.001,
        "stopped_at": 10.05,
        "stop_bound": 0.5,
        "frames_delivered": 3,
        "frames_dropped_after_withdrawal": 0,
    }
    return StopResult(**{**base, **overrides})


def test_stop_seconds_runs_from_withdrawal_to_stop():
    assert make().stop_seconds == pytest.approx(0.05)


def test_emitted_after_withdrawal_is_zero_without_a_late_frame():
    assert make().emitted_after_withdrawal_seconds == 0.0
    assert make(last_frame_emitted_at=9.9).emitted_after_withdrawal_seconds == 0.0


def test_emitted_after_withdrawal_measures_a_late_frame():
    assert make(last_frame_emitted_at=10.03).emitted_after_withdrawal_seconds == pytest.approx(0.03)


def test_in_flight_sink_call_may_finish_after_the_gate_closes():
    item = make(last_frame_delivered_at=10.02)
    assert item.last_frame_delivered_at > item.gate_closed_at
    assert item.last_frame_delivered_at <= item.stopped_at


def test_outcome_flags():
    assert make().is_clean
    assert not make(outcome=FORCED).is_clean


def test_unknown_outcome_is_refused():
    with pytest.raises(ValueError):
        make(outcome="stopped")


def test_times_out_of_order_are_refused():
    with pytest.raises(ValueError):
        make(stopped_at=9.0)
    with pytest.raises(ValueError):
        make(gate_closed_at=9.0)
    with pytest.raises(ValueError):
        make(gate_closed_at=11.0)


def test_record_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        make().frames_delivered = 4


@pytest.mark.parametrize("name", ["frames_delivered", "frames_dropped_after_withdrawal"])
@pytest.mark.parametrize("value", [-1, True, 1.5, "1"])
def test_frame_counts_must_be_nonnegative_integers(name, value):
    with pytest.raises(ValueError, match="non-negative integer"):
        make(**{name: value})


@pytest.mark.parametrize("name", ["withdrawn_at", "gate_closed_at", "stopped_at", "stop_bound"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_required_times_and_bound_must_be_finite(name, value):
    with pytest.raises(ValueError):
        make(**{name: value})


@pytest.mark.parametrize("name", ["last_frame_delivered_at", "last_frame_emitted_at"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_optional_frame_times_must_be_finite(name, value):
    with pytest.raises(ValueError, match="finite or None"):
        make(**{name: value})


@pytest.mark.parametrize("name,value", [
    ("stop_bound", 0),
    ("stop_bound", -1),
    ("last_frame_delivered_at", 10.06),
    ("last_frame_emitted_at", 10.06),
])
def test_invalid_bound_and_frame_time_ordering_are_refused(name, value):
    with pytest.raises(ValueError):
        make(**{name: value})


def test_zero_frame_counts_are_valid():
    item = make(frames_delivered=0, frames_dropped_after_withdrawal=0)
    assert item.frames_delivered == item.frames_dropped_after_withdrawal == 0
