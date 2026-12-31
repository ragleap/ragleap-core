"""The console must tell a failed audit record from a failed action, however the sink raises (#2412). Simulation only."""
import os

import pytest

from helpers import make, propose
from test_console import Running, call


def _chained(record):
    try:
        raise OSError("disk full")
    except OSError as error:
        raise RuntimeError("audit write failed") from error


def _implicit(record):
    try:
        raise OSError("disk full")
    except OSError:
        raise RuntimeError("audit write failed")


def _from_none(record):
    try:
        raise OSError("disk full")
    except OSError:
        raise RuntimeError("audit write failed") from None


SINKS = [_chained, _implicit, _from_none]


@pytest.mark.parametrize("sink", SINKS)
def test_stop_and_clear_report_the_real_state_when_the_sink_wraps_its_error(sink):
    token = os.urandom(16).hex()
    bridge, adapter, _ = make()
    with Running(bridge, {token: "person:alice"}) as console:
        bridge._sink = sink
        status, body = call(console.base, "/v1/stop", {}, token=token)
        assert adapter.stopped
        assert (status, body) == (200, {"stopped": True, "audit_recorded": False})
        status, body = call(console.base, "/v1/clear-stop", {}, token=token)
        assert not adapter.stopped
        assert (status, body) == (200, {"stopped": False, "audit_recorded": False})


@pytest.mark.parametrize("sink", SINKS)
def test_a_failed_stop_stays_an_error_when_the_sink_fails_too(sink):
    token = os.urandom(16).hex()
    bridge, adapter, _ = make()

    def broken():
        raise RuntimeError("device")

    with Running(bridge, {token: "person:alice"}) as console:
        bridge._sink = sink
        adapter.stop = broken
        assert call(console.base, "/v1/stop", {}, token=token)[0] == 500


def test_a_reused_sink_error_does_not_turn_a_failed_stop_into_success():
    token = os.urandom(16).hex()
    bridge, adapter, _ = make()
    shared = OSError("disk full")

    def sink(record):
        raise shared

    def broken():
        raise RuntimeError("device")

    with Running(bridge, {token: "person:alice"}) as console:
        bridge._sink = sink
        assert call(console.base, "/v1/stop", {}, token=token)[0] == 200
        assert call(console.base, "/v1/clear-stop", {}, token=token)[0] == 200
        adapter.stop = broken
        assert call(console.base, "/v1/stop", {}, token=token)[0] == 500


def test_an_interrupt_while_recording_an_approval_withdraws_it():
    bridge, _adapter, _ = make()
    proposal = propose(bridge)

    def sink(record):
        if record["event"] == "approved":
            raise KeyboardInterrupt

    bridge._sink = sink
    with pytest.raises(KeyboardInterrupt):
        bridge.approve(proposal, "person:alice")
    assert bridge._ledger[proposal.proposal_id]["state"] == "validated"
