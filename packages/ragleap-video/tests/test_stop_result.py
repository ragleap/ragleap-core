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
