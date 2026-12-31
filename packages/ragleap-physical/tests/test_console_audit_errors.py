"""The console must tell a failed audit record from a failed action, however the sink raises (#2412). Simulation only."""
import threading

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
    bridge, adapter, _ = make()
    with Running(bridge) as console:
        bridge._sink = sink
        status, body = call(console.base, "/v1/stop", {})
        assert adapter.stopped
        assert (status, body) == (200, {"stopped": True, "audit_recorded": False})
        status, body = call(console.base, "/v1/clear-stop", {})
        assert not adapter.stopped
        assert (status, body) == (200, {"stopped": False, "audit_recorded": False})


@pytest.mark.parametrize("sink", SINKS)
def test_a_failed_stop_stays_an_error_when_the_sink_fails_too(sink):
    bridge, adapter, _ = make()

    def broken():
        raise RuntimeError("device")

    with Running(bridge) as console:
        bridge._sink = sink
        adapter.stop = broken
        assert call(console.base, "/v1/stop", {})[0] == 500


def test_a_reused_sink_error_does_not_turn_a_failed_stop_into_success():
    bridge, adapter, _ = make()
    shared = OSError("disk full")

    def sink(record):
        raise shared

    def broken():
        raise RuntimeError("device")

    with Running(bridge) as console:
        bridge._sink = sink
        assert call(console.base, "/v1/stop", {})[0] == 200
        assert call(console.base, "/v1/clear-stop", {})[0] == 200
        adapter.stop = broken
        assert call(console.base, "/v1/stop", {})[0] == 500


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


class SecondStopBeforeUnlock:
    """The Bridge lock, plus one extra stop() from another thread just before the first owner releases it."""

    def __init__(self, bridge):
        self.bridge, self.lock, self.fired = bridge, bridge._lock, False

    def acquire(self, *args, **kwargs):
        return self.lock.acquire(*args, **kwargs)

    def release(self):
        if not self.fired:
            self.fired = True

            def second_stop():
                try:
                    self.bridge.stop()  # finds the lock busy, so it only records; the sink raises the same object
                except OSError:
                    pass

            thread = threading.Thread(target=second_stop)
            thread.start()
            thread.join(5.0)
        self.lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def test_a_failed_stop_stays_an_error_when_a_second_stop_reuses_the_sink_error():
    bridge, adapter, _ = make()
    shared = OSError("disk full")

    def sink(record):
        raise shared

    def broken():
        raise RuntimeError("device")

    with Running(bridge) as console:
        bridge._sink = sink
        adapter.stop = broken
        bridge._lock = SecondStopBeforeUnlock(bridge)
        assert call(console.base, "/v1/stop", {})[0] == 500
