"""Break tests for the clear_stop() change (#2181, PR 2230).

Threads are ordered with events and the parked-thread helper of the break-it file, never by sleeping.
"""
import threading

import pytest
from helpers import make
from test_break_it_approval_and_stop import (
    HANG_S, Gate, approved, in_thread, joined, parked_thread, watch_lock, codes)

from ragleap_physical import SafetyStop
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.errors import PhysicalError


class GateThenRaise(Gate):
    """Pauses in advance(), then fails: the apply ends in the generic adapter-error branch."""

    def advance(self, *a, **kw):
        self._gate("advance")
        raise RuntimeError("adapter fault in a slice")


class ClearRaises(FakeJointAdapter):
    def clear_stop(self):
        raise RuntimeError("adapter fault during clear_stop")


def still_stopped(bridge, adapter):
    """The bridge refuses the next approved apply and the adapter is held."""
    p = approved(bridge)
    with pytest.raises(SafetyStop):
        bridge.apply(p)
    return adapter.stopped


def test_a_stop_that_lands_while_clear_stop_waits_for_the_lock_is_not_lost():
    # the clear began, and is parked on the bridge lock; the stop arrives after that; the PR snapshots before waiting
    adapter = Gate("advance")
    bridge, _, _ = make(adapter=adapter)
    watch_lock(bridge)
    p = approved(bridge)
    worker, _ = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        clearer, _, parked = parked_thread(bridge, bridge.clear_stop)
        assert parked.wait(HANG_S)
        bridge.stop()
    finally:
        adapter.go.set()
    assert joined(worker) and joined(clearer)
    assert still_stopped(bridge, adapter), "the stop that landed while clear_stop waited was cleared"
    assert len(adapter.applied) == 1


def test_a_safe_stop_after_an_adapter_error_is_not_cleared_by_a_clear_that_was_already_waiting():
    # Regression (a sibling of #2181): _safe_stop() set the stop flag directly, without the generation bump that
    # stop() makes, so a clear_stop() that began before the adapter error clears the bridge's own safe stop
    adapter = GateThenRaise("advance")
    bridge, _, _ = make(adapter=adapter)
    watch_lock(bridge)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        clearer, _, parked = parked_thread(bridge, bridge.clear_stop)
        assert parked.wait(HANG_S)
    finally:
        adapter.go.set()
    assert joined(worker) and joined(clearer)
    assert box[0][0] == "err" and isinstance(box[0][1], RuntimeError)
    assert ("safe_stop", None) in codes(bridge)
    assert bridge._stop_flag.is_set(), f"the safe stop after the adapter error was cleared; audit tail {codes(bridge)[-5:]!r}"


def test_clear_stop_with_an_adapter_that_raises_leaves_the_bridge_stopped():
    adapter = ClearRaises()
    bridge, _, _ = make(adapter=adapter)
    bridge.stop()
    with pytest.raises(RuntimeError):
        bridge.clear_stop()
    assert still_stopped(bridge, adapter)


def test_a_clear_that_overlaps_a_stop_keeps_the_revocation_and_ends_held():
    adapter = Gate("clear_stop")
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)               # approved before the first stop
    bridge.stop()
    clearer, _ = in_thread(bridge.clear_stop)
    try:
        assert adapter.inside.wait(HANG_S)
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper)
    finally:
        adapter.go.set()
    assert joined(clearer)
    events = [e["event"] for e in bridge.audit]
    assert "approval_revoked_by_stop" in events                    # the first stop's approvals are still revoked
    assert adapter.stopped and bridge._stop_flag.is_set()
    assert "stop_clear_overtaken" in events and "stop_cleared" not in events      # an overtaken clear is not recorded as cleared (ec9e309d)
    assert events[-1] == "safe_stop"                                              # the trail ends with the hold
    with pytest.raises(PhysicalError):
        bridge.apply(p)


def test_a_storm_of_stops_clears_and_applies_does_not_deadlock_and_a_last_stop_holds():
    adapter = FakeJointAdapter()
    bridge, _, _ = make(adapter=adapter)
    errors = []

    def storm(fn, n):
        def run():
            for _ in range(n):
                try:
                    fn()
                except PhysicalError:
                    pass
                except Exception as exc:  # anything else is a failure
                    errors.append(repr(exc))
        return threading.Thread(target=run, daemon=True)

    def apply_once():
        bridge.apply(approved(bridge))

    threads = [storm(bridge.stop, 150), storm(bridge.stop, 150), storm(bridge.clear_stop, 150), storm(bridge.clear_stop, 150),
               storm(apply_once, 40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(HANG_S * 4)
    assert not any(t.is_alive() for t in threads), "deadlock"
    assert errors == []
    bridge.stop()
    assert still_stopped(bridge, adapter)
