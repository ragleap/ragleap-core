"""Break tests for "hold a stop that lands as a call ends" (#2182, PR 2273).

A lock wrapper puts a stop() into the exact window: after a call's last check and before its final release of the bridge
lock. Another wrapper delays a stop() between its flag and its attempt to take the lock, to pin the order the fix relies on.
"""
import threading

import pytest
from helpers import make, propose
from test_break_it_approval_and_stop import (
    HANG_S, PERSON, approved, in_thread, joined)

from ragleap_physical import SafetyStop
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.errors import PhysicalError


class HookLock:
    """Wraps the bridge's RLock. Hooks: before the owner's outermost release; after a failed non-blocking try."""

    def __init__(self, lock):
        self._l, self.owner, self.depth = lock, None, 0
        self.before_outer_release, self.after_failed_try = None, None

    def acquire(self, blocking=True, timeout=-1):
        ok = self._l.acquire(blocking, timeout)
        me = threading.get_ident()
        if ok and (self.depth == 0 or self.owner == me):
            self.owner, self.depth = me, self.depth + 1
        elif not ok and not blocking and self.after_failed_try is not None:
            self.after_failed_try()
        return ok

    def release(self):
        me = threading.get_ident()
        if self.owner == me and self.depth == 1 and self.before_outer_release is not None:
            hook, self.before_outer_release = self.before_outer_release, None
            hook()
        if self.owner == me:
            self.depth -= 1
            if self.depth == 0:
                self.owner = None
        self._l.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


class PauseInObserve(FakeJointAdapter):
    """Once armed, the next observe_raw() pauses, so the call that made it keeps the bridge lock."""

    def __init__(self):
        super().__init__()
        self.armed, self.inside, self.go = False, threading.Event(), threading.Event()

    def observe_raw(self):
        if self.armed:
            self.armed = False
            self.inside.set()
            assert self.go.wait(HANG_S)
        return super().observe_raw()


class CountingStop(FakeJointAdapter):
    def __init__(self):
        super().__init__()
        self.stops = 0

    def stop(self):
        self.stops += 1
        super().stop()


class StopFails(FakeJointAdapter):
    def stop(self):
        raise RuntimeError("adapter fault during stop")


def stop_before_outer_release(bridge, hooklock):
    def inject():
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper), "stop() waited for the call that was finishing"
    hooklock.before_outer_release = inject


def scenario_table():
    return {
        "observe": lambda b: b.observe(),
        "envelope_view": lambda b: b.envelope_view(),
        "propose": lambda b: propose(b),
        "pending_proposals": lambda b: b.pending_proposals(),
        "approve": None,      # built below: needs a proposal made first
        "apply": None,
        "clear_stop": None,
    }


@pytest.mark.parametrize("name", ["observe", "envelope_view", "propose", "get_proposal", "pending_proposals", "approve", "apply",
                                  "clear_stop", "get_proposal_that_raises"])
def test_a_stop_that_lands_before_the_last_release_holds_the_device_for_every_locked_call(name):
    adapter = FakeJointAdapter()
    bridge, _, _ = make(adapter=adapter)
    hooklock = HookLock(bridge._lock)
    bridge._lock = hooklock
    if name == "approve":
        p = propose(bridge)
        call = lambda: bridge.approve(p, PERSON)
    elif name == "apply":
        p = approved(bridge)
        call = lambda: bridge.apply(p)
    elif name == "clear_stop":
        bridge.stop()
        assert adapter.stopped
        call = bridge.clear_stop
    elif name == "get_proposal":
        made = propose(bridge)
        call = lambda: bridge.get_proposal(made.proposal_id)
    elif name == "get_proposal_that_raises":
        call = lambda: bridge.get_proposal("p_does_not_exist")
    else:
        call = lambda: scenario_table()[name](bridge)
    stop_before_outer_release(bridge, hooklock)
    worker, box = in_thread(call)
    assert joined(worker)
    assert box[0][0] == "ok" or name == "get_proposal_that_raises", box
    assert adapter.stopped, f"{name}: stop() returned while the call ended, but the adapter was never told"
    assert bridge._stop_flag.is_set()
    with pytest.raises(SafetyStop):
        bridge.apply(approved(bridge))


def test_the_order_in_stop_is_flag_first_then_the_lock_attempt():
    # a stop() that tried the lock before it set its flag would lose the stop when the holder finishes in between
    adapter = PauseInObserve()
    adapter.armed = True
    bridge, _, _ = make(adapter=adapter)
    hooklock = HookLock(bridge._lock)
    bridge._lock = hooklock
    failed, worker_done, stopper_ident = threading.Event(), threading.Event(), []

    def after_failed_try():
        if threading.get_ident() in stopper_ident:
            failed.set()
            assert worker_done.wait(HANG_S)          # the holder finishes, releases and rechecks while stop() is between steps
    hooklock.after_failed_try = after_failed_try
    worker, _ = in_thread(bridge.observe)
    try:
        assert adapter.inside.wait(HANG_S)

        def stop_it():
            stopper_ident.append(threading.get_ident())
            bridge.stop()
        stopper, _ = in_thread(stop_it)
        assert failed.wait(HANG_S)
        adapter.go.set()
        assert joined(worker)
        worker_done.set()
        assert joined(stopper)
    finally:
        adapter.go.set()
        worker_done.set()
    assert adapter.stopped, "the stop was lost: the holder finished before the flag was set and nobody held the adapter"


def test_the_adapter_is_told_to_stop_once_while_held_not_on_every_call():
    adapter = CountingStop()
    bridge, _, _ = make(adapter=adapter)
    bridge.stop()
    for _ in range(10):
        bridge.observe()
        bridge.pending_proposals()
    assert adapter.stops == 1
    bridge.clear_stop()
    for _ in range(10):
        bridge.observe()
    assert adapter.stops == 1


def test_a_failing_adapter_stop_at_the_end_of_a_call_keeps_the_bridge_stopped_and_stop_returns():
    # characterisation: the call that finished fine reports the adapter's stop error (as before for the inner check)
    adapter = StopFails()
    bridge, _, _ = make(adapter=adapter)
    hooklock = HookLock(bridge._lock)
    bridge._lock = hooklock
    stop_before_outer_release(bridge, hooklock)
    worker, box = in_thread(bridge.observe)
    assert joined(worker)
    assert box[0][0] == "err" and isinstance(box[0][1], RuntimeError)
    assert bridge._stop_flag.is_set()
    stopper, sbox = in_thread(bridge.stop)
    assert joined(stopper) and sbox[0][0] == "err" and isinstance(sbox[0][1], RuntimeError)   # stop() reports the adapter's error
    assert bridge._stop_flag.is_set()
    adapter.stop = lambda: None                              # the adapter recovers
    bridge.observe()
    with pytest.raises(SafetyStop):
        bridge.apply(approved(bridge))


def test_no_stop_is_lost_in_a_storm_of_calls_stops_and_clears():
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
                except Exception as exc:
                    errors.append(repr(exc))
        return threading.Thread(target=run, daemon=True)

    threads = [storm(bridge.observe, 300), storm(bridge.pending_proposals, 300), storm(bridge.stop, 200), storm(bridge.clear_stop, 100),
               storm(lambda: bridge.get_proposal("p_none"), 200)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(HANG_S * 4)
    assert not any(t.is_alive() for t in threads) and errors == []
    bridge.stop()
    bridge.observe()
    assert bridge._stop_flag.is_set() and adapter.stopped
