"""Issue 1339: a stop from another thread lands after the Bridge's last check, at the adapter call.

The Bridge holds its lock for the whole apply, and ``stop()`` never waits for that lock. So the stop has to reach
the adapter without it, and the adapter has to refuse the command. These tests force the interleaving with a
second thread that is started and joined at the entry of ``adapter.apply()``. There are no sleeps: the join
returns as soon as ``stop()`` returns, and ``stop()`` never waits for a running apply. Simulation only.
"""
from __future__ import annotations

import copy
import importlib
import inspect
import pkgutil
import threading

import pytest
import ragleap_physical.adapters as adapters_package
from helpers import cfg, make, outcome, propose
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.adapters.base import Adapter
from ragleap_physical.errors import SafetyStop
from test_adapter_conformance import CASES

PERSON = "person:alice"


def _stop_from_another_thread(bridge) -> None:
    stopper = threading.Thread(target=bridge.stop)
    stopper.start()
    stopper.join(5)
    assert not stopper.is_alive(), "stop() must not wait for the running apply"


class StopAtApplyEntry(FakeJointAdapter):
    """Calls ``bridge.stop()`` from another thread at the entry of ``apply()``, before the adapter's own check."""

    def __init__(self) -> None:
        super().__init__()
        self.bridge = None
        self.fired = False

    def apply(self, target, command, value):
        if not self.fired:
            self.fired = True
            _stop_from_another_thread(self.bridge)
        return super().apply(target, command, value)


def _approved_bridge(adapter):
    bridge, _adapter, _clock = make(adapter=adapter)
    adapter.bridge = bridge
    proposal = propose(bridge)
    bridge.approve(proposal, PERSON)
    return bridge, proposal


def test_no_command_reaches_the_adapter_when_a_stop_from_another_thread_lands_at_the_call():
    adapter = StopAtApplyEntry()
    bridge, proposal = _approved_bridge(adapter)
    before = adapter.observe_raw()["entities"][0]["pos"]

    with pytest.raises(SafetyStop):
        bridge.apply(proposal)

    assert adapter.fired, "the stop must land at the adapter call"
    assert adapter.applied == [], "the adapter accepted a command after the stop"
    assert adapter.target == before and adapter.stopped
    assert bridge.get_proposal(proposal.proposal_id) is proposal
    assert bridge._ledger[proposal.proposal_id]["state"] == "stopped"
    codes = [e.get("code") for e in bridge.audit if e["event"] == "rejected"]
    assert codes[-1] == "stopped_during_apply"


# ---- the same interleaving over every one-joint control adapter, through a Bridge

class StopAtCall(Adapter):
    """Wraps a real adapter and calls ``bridge.stop()`` from another thread at the entry of ``apply()``."""

    def __init__(self, inner) -> None:
        self.inner, self.bridge, self.fired, self.accepted = inner, None, False, False

    @property
    def simulated(self) -> bool:
        return self.inner.simulated

    def targets(self):
        return self.inner.targets()

    def observe_raw(self):
        return self.inner.observe_raw()

    def dry_run(self, *args):
        return self.inner.dry_run(*args)

    def apply(self, *args):
        if not self.fired:
            self.fired = True
            _stop_from_another_thread(self.bridge)
        self.inner.apply(*args)
        self.accepted = True

    def advance(self, *args):
        return self.inner.advance(*args)

    def stop(self):
        self.inner.stop()

    def refuse_commands(self):
        self.inner.refuse_commands()

    def clear_stop(self):
        self.inner.clear_stop()


class NoRefusal(StopAtCall):
    """Keeps the ``Adapter`` default for ``refuse_commands()``: shows the interleaving above really reaches the call."""

    def refuse_commands(self):
        Adapter.refuse_commands(self)


ONE_JOINT_CONTROL = [c for c in CASES if c.mode == "control" and c.targets == ("joint_1",)]
LOOSE = cfg(targets={"joint_1": {"pos_min": -3.1, "pos_max": 3.1, "vel_max": 1.0e3, "force_max": 1.0e6}})


def _race(case, wrapper):
    try:
        inner = case.factory()
    except ImportError as exc:
        pytest.skip(f"optional dependency unavailable: {exc}")
    adapter = wrapper(inner)
    bridge, _adapter, _clock = make(adapter=adapter, config=LOOSE)
    adapter.bridge = bridge
    proposal = propose(bridge, value=0.5, expected_outcome=outcome(by=1.0))
    bridge.approve(proposal, PERSON)
    with pytest.raises(SafetyStop):
        bridge.apply(proposal)
    assert adapter.fired, "the stop must land at the adapter call"
    return adapter


@pytest.mark.parametrize("case", ONE_JOINT_CONTROL, ids=lambda case: case.name)
def test_every_one_joint_control_adapter_refuses_a_command_a_stop_overtook(case):
    adapter = _race(case, StopAtCall)
    assert adapter.accepted is False


@pytest.mark.parametrize("case", ONE_JOINT_CONTROL[:1], ids=lambda case: case.name)
def test_without_adapter_refusal_the_command_still_goes_through(case):
    """The deliberate break, kept as a test: an adapter that keeps the default accepts the command."""
    adapter = _race(case, NoRefusal)
    assert adapter.accepted is True


class RaisingRefusal(StopAtCall):
    """An adapter whose ``refuse_commands()`` raises. The stop from another thread records what ``stop()`` raised."""

    def __init__(self, inner) -> None:
        super().__init__(inner)
        self.stop_raised: list = []

    def apply(self, *args):
        if not self.fired:
            self.fired = True
            stopper = threading.Thread(target=self._stop)
            stopper.start()
            stopper.join(5)
            assert not stopper.is_alive(), "stop() must not wait for the running apply"
        self.inner.apply(*args)
        self.accepted = True

    def _stop(self):
        try:
            self.bridge.stop()
        except Exception as exc:  # recorded, so the test sees it; a raise in the thread alone would be lost
            self.stop_raised.append(exc)

    def refuse_commands(self):
        raise RuntimeError("adapter fault in refuse_commands")


@pytest.mark.parametrize("case", ONE_JOINT_CONTROL[:1], ids=lambda case: case.name)
def test_an_adapter_whose_refuse_commands_raises_does_not_make_stop_raise(case):
    adapter = _race(case, RaisingRefusal)

    assert adapter.stop_raised == [], "stop() raised because of the adapter"
    bridge = adapter.bridge
    assert bridge._stop_flag.is_set()
    assert adapter.inner.stopped, "the apply must still end in the safe state"
    events = [e["event"] for e in bridge.audit]
    assert "refuse_commands_failed" in events and "stop_requested_while_busy" in events
    failed = next(e for e in bridge.audit if e["event"] == "refuse_commands_failed")
    assert failed["error"] == "RuntimeError"
    assert "adapter fault" not in repr(failed), "the audit names the error type, not the adapter's message"


class RaisingLookup(RaisingRefusal):
    """An adapter where even looking up ``refuse_commands`` raises (a property that fails)."""

    @property
    def refuse_commands(self):
        raise RuntimeError("adapter fault in the attribute lookup")


@pytest.mark.parametrize("case", ONE_JOINT_CONTROL[:1], ids=lambda case: case.name)
def test_an_adapter_whose_refuse_commands_lookup_raises_does_not_make_stop_raise(case):
    adapter = _race(case, RaisingLookup)

    assert adapter.stop_raised == [], "stop() raised because of the adapter"
    assert adapter.bridge._stop_flag.is_set()
    assert adapter.inner.stopped, "the apply must still end in the safe state"
    failed = next(e for e in adapter.bridge.audit if e["event"] == "refuse_commands_failed")
    assert failed["error"] == "RuntimeError"


# ---- the adapter side of the contract, for every control adapter in the package

CONTROL = [c for c in CASES if c.mode == "control"]


def _control_adapter(case):
    try:
        return case.factory()
    except ImportError as exc:
        pytest.skip(f"optional dependency unavailable: {exc}")


@pytest.mark.parametrize("case", CONTROL, ids=lambda case: case.name)
def test_refuse_commands_from_another_thread_blocks_apply_until_clear_stop(case):
    adapter = _control_adapter(case)
    before = copy.deepcopy(adapter.observe_raw())
    caller = threading.Thread(target=adapter.refuse_commands)
    caller.start()
    caller.join(5)
    assert not caller.is_alive()
    assert adapter.observe_raw() == before, "refuse_commands() must not change motion state"

    with pytest.raises(ValueError):
        adapter.apply(case.target, case.command, case.value)
    assert adapter.observe_raw() == before

    assert adapter.clear_stop() is None
    assert adapter.apply(case.target, case.command, case.value) is None


class _RefuseOnEnter:
    """Stands in for the adapter's command lock. The first time ``apply()`` takes it, a stop lands at once."""

    def __init__(self, adapter) -> None:
        self.adapter, self.real, self.entered, self.armed = adapter, threading.RLock(), 0, True

    def __enter__(self):
        self.real.acquire()
        self.entered += 1
        if self.armed:
            self.armed = False
            self.adapter.refuse_commands()  # re-enters this lock in the same thread
        return self

    def __exit__(self, *exc):
        self.real.release()
        return False


@pytest.mark.parametrize("case", CONTROL, ids=lambda case: case.name)
def test_apply_checks_the_stop_under_the_lock_that_refuse_commands_takes(case):
    """If ``apply()`` checked before taking the lock, the stop that lands as it takes the lock would be missed."""
    adapter = _control_adapter(case)
    gate = _RefuseOnEnter(adapter)
    adapter._command_lock = gate
    before = copy.deepcopy(adapter.observe_raw())

    with pytest.raises(ValueError):
        adapter.apply(case.target, case.command, case.value)

    assert gate.entered == 2, "apply() and refuse_commands() must both take the command lock"
    assert adapter.observe_raw() == before


# ---- every control adapter class in the package overrides refuse_commands()

# Observe-only adapters have no command to refuse. Each one is checked below to refuse apply() before it reads any
# state, so a control adapter cannot hide in this set. Every other adapter class found in the package is a control
# adapter and must override refuse_commands().
OBSERVE_ONLY = {"AI4IReplayAdapter", "FakeCsvReplayAdapter", "FakeEnergySiteAdapter", "FakeMTConnectAdapter",
                "FakeMessageFeedAdapter", "MockOPCUAObserveAdapter", "MockROS2ObserveAdapter", "MujocoAdapter",
                "SimRecordingReplayAdapter"}
NAMED_IN_REVIEW = {"FakeHydraulicRotaryActuatorAdapter", "FakeGearedJointAdapter", "FakeBacklashComplianceAxisAdapter",
                   "FakeGripperAdapter", "FakeMachineToolAdapter", "FakeJointAdapter", "FakeArmAdapter",
                   "FakeArm3Adapter", "MujocoServoAdapter"}


def _package_adapter_classes():
    found = {}
    for info in pkgutil.iter_modules(adapters_package.__path__):
        module = importlib.import_module(f"{adapters_package.__name__}.{info.name}")
        for _name, cls in inspect.getmembers(module, inspect.isclass):
            if (issubclass(cls, Adapter) and cls is not Adapter and not inspect.isabstract(cls)
                    and cls.__module__.startswith(adapters_package.__name__ + ".")):
                found[cls.__name__] = cls
    return found


ADAPTER_CLASSES = _package_adapter_classes()
CONTROL_CLASSES = sorted(name for name in ADAPTER_CLASSES if name not in OBSERVE_ONLY)


def test_the_package_scan_finds_every_adapter_class():
    assert OBSERVE_ONLY <= set(ADAPTER_CLASSES), "an observe-only name is no longer an adapter class in the package"
    assert NAMED_IN_REVIEW <= set(CONTROL_CLASSES)


@pytest.mark.parametrize("name", sorted(OBSERVE_ONLY))
def test_an_observe_only_adapter_refuses_apply_before_it_reads_any_state(name):
    with pytest.raises((ValueError, PermissionError, NotImplementedError)):
        ADAPTER_CLASSES[name].apply(object(), "joint_1", "set_position_target", 0.1)


@pytest.mark.parametrize("name", CONTROL_CLASSES)
def test_every_control_adapter_class_overrides_refuse_commands(name):
    assert ADAPTER_CLASSES[name].refuse_commands is not Adapter.refuse_commands
