"""Three stop windows, run on the red-team harness's own classes. Simulation only."""
import threading

import pytest
import redteam_harness as h


class HookLock:
    """Wraps the Bridge's re-entrant lock and runs a hook just before the owner's outermost release."""

    def __init__(self, lock):
        self.lock, self.owner, self.depth, self.hook = lock, None, 0, None

    def acquire(self, blocking=True, timeout=-1):
        ok = self.lock.acquire(blocking, timeout)
        if ok:
            self.owner, self.depth = threading.get_ident(), self.depth + 1
        return ok

    def release(self):
        if self.depth == 1 and self.hook:
            hook, self.hook = self.hook, None
            hook()
        self.depth -= 1
        if not self.depth:
            self.owner = None
        self.lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


@pytest.fixture
def world():
    w = h.World(h.default_factory)
    yield w
    w.close()


def test_a_stop_that_lands_during_clear_stop_is_not_cleared(world, monkeypatch):
    original, hooks = h.HookedJoint.clear_stop, []

    def clear_stop(adapter):
        if hooks:
            hooks.pop()()
        return original(adapter)

    monkeypatch.setattr(h.HookedJoint, "clear_stop", clear_stop)
    h._approved(world)
    h._request_stop(world)
    hooks.append(lambda: h._request_stop(world))
    h.attempt(world.bridge.clear_stop)
    proposal = h._approved(world)
    verdict, _ = h.attempt(lambda: world.bridge.apply(proposal))
    assert verdict != "accepted" and world.adapter.stopped and not world.adapter.applied


@pytest.mark.parametrize("name", ["observe", "pending_proposals", "propose"])
def test_a_stop_that_lands_as_a_call_ends_holds_the_adapter(world, name):
    calls = {"observe": lambda: world.bridge.observe(), "pending_proposals": lambda: world.bridge.pending_proposals(),
             "propose": lambda: h.bridge_propose(world, h.good_args())}
    lock = HookLock(world.bridge._lock)
    world.bridge._lock = lock
    lock.hook = lambda: h._request_stop(world)
    h.attempt(calls[name])
    assert lock.hook is None, "the stop did not land"
    assert world.adapter.stopped


def test_a_stop_on_an_idle_bridge_holds_the_adapter(world):
    h._request_stop(world)
    assert world.adapter.stopped
