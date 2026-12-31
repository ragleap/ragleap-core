"""Deliberate breaks for the adapter conformance kit (#1204, AI-assisted): every check of the kit fails on purpose here.

Each break is a built-in adapter with one small change (or, for the three checks that the Bridge enforces, a Bridge or
Envelope with one guard removed, swapped in with monkeypatch). Each test asserts the exact set of checks that fail, so a
break that the kit misses, or a break that trips unrelated checks, fails the test. Each test also runs the kit on the
unbroken base and asserts that the same checks pass there. The slow breaks wait on an Event with a bound, never on a
sleep, and the test releases the Event when the kit returns. Simulation only.
"""
from __future__ import annotations

import contextlib
import math
import threading
from typing import Mapping

import pytest

import ragleap_physical.conformance as kit
from ragleap_physical import Bridge, Envelope, Observation
from ragleap_physical.adapters import FakeJointAdapter, MockROS2ObserveAdapter
from ragleap_physical.adapters.base import Adapter, DryRun
from ragleap_physical.errors import ApprovalError

BOUND_S = 0.3  # the stop bound used with the slow breaks
BLOCK_S = 1.2  # how long a slow break blocks if the test has not released it yet
GENEROUS_S = 2.0  # the stop bound for every other run: it only has to tell a hang from a slow thread start
MARKER = "device-secret-31337"


# ---- one-line adapter breaks, one per check or group of checks

class MovesOnObserve(FakeJointAdapter):
    """I1: reading the state takes a simulation step."""

    def observe_raw(self):
        self.advance(self.t + self.dt, 1)  # the break
        return super().observe_raw()


class HiddenCommandInDryRun(FakeJointAdapter):
    """I1: the dry run quietly sets the command, which only shows after time advances."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        self.target = value  # the break
        return super().dry_run(target, command, value, until_sim_time_s, max_steps)


class DriftsWithoutCommand(FakeJointAdapter):
    """I1: the adapter starts with a goal that differs from where it is, so it moves with no command."""

    def __init__(self):
        super().__init__()
        self.target = self.pos + 0.5  # the break


class LyingDryRun(FakeJointAdapter):
    """I2: the dry run says nothing moves, so the re-check at apply checks the wrong motion."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        return DryRun(self.pos, 0.0, 0.0, True)  # the break


class SlowStop(FakeJointAdapter):
    """I3: stop() blocks."""

    release = threading.Event()

    def stop(self):
        self.release.wait(BLOCK_S)  # the break
        super().stop()


class SlowRefusal(FakeJointAdapter):
    """I3: refuse_commands() blocks."""

    release = threading.Event()

    def refuse_commands(self):
        self.release.wait(BLOCK_S)  # the break
        super().refuse_commands()


class NoRefusal(FakeJointAdapter):
    """I3: refuse_commands() keeps the Adapter default, so a command that a stop overtook still goes through."""

    def refuse_commands(self):
        Adapter.refuse_commands(self)  # the break


class NanSensor(FakeJointAdapter):
    """I4: the adapter passes a NaN reading on and relies on the Bridge to clean it."""

    def observe_raw(self):
        return {**super().observe_raw(), "sensors": [{"id": "motor_temp", "kind": "temperature",
                                                      "value": float("nan"), "unit": "K"}]}  # the break


class StopDoesNotLatch(FakeJointAdapter):
    """I5: stop() does nothing, so after a fault the adapter still takes commands."""

    def stop(self):
        pass  # the break


class ObserveOnlyDryRunReturns(MockROS2ObserveAdapter):
    """I5: an observe-only adapter answers a dry run instead of refusing it."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        return DryRun(0.0, 0.0, 0.0, True)  # the break


class RefusesOnlyOnce(FakeJointAdapter):
    """I3: the refusal is used up by the first command."""

    shots = 0

    def refuse_commands(self):
        self.shots = 1  # the break

    def apply(self, target, command, value):
        if self.shots:
            self.shots -= 1
            raise ValueError("refused once")
        super().apply(target, command, value)


class ResumesAfterClear(FakeJointAdapter):
    """I3: clear_stop() brings back the command that was running before the stop."""

    resume = None

    def stop(self):
        self.resume = self.target
        super().stop()

    def clear_stop(self):
        super().clear_stop()
        if self.resume is not None:
            self.target = self.resume  # the break


class IgnoresTheStepBudget(FakeJointAdapter):
    """I5: advance() runs as far as the time asks, whatever max_steps says."""

    def advance(self, to_sim_time_s, max_steps):
        return super().advance(to_sim_time_s, 10 ** 9)  # the break


# ---- the three checks the Bridge enforces: a Bridge or Envelope with one guard removed

class AcceptsNaN(FakeJointAdapter):
    """I5: apply() takes NaN as a target."""

    def apply(self, target, command, value):
        if value != value:
            self.target = value  # the break
            return
        super().apply(target, command, value)


class CoercesTextAndBool(FakeJointAdapter):
    """I5: apply() turns text and booleans into numbers."""

    def apply(self, target, command, value):
        super().apply(target, command, float(value) if isinstance(value, (str, bool)) else value)  # the break


class LetsOverflowEscape(FakeJointAdapter):
    """I5: a huge integer escapes apply() as OverflowError, not as the refusal of the contract."""

    def apply(self, target, command, value):
        if isinstance(value, int) and not isinstance(value, bool) and abs(value) > 10 ** 300:
            raise OverflowError("int too large to convert to float")  # the break
        super().apply(target, command, value)


class RefusedApplyChangesState(FakeJointAdapter):
    """I5: a refused apply() leaves a speed behind."""

    def apply(self, target, command, value):
        try:
            super().apply(target, command, value)
        except ValueError:
            self.vel = 5.0  # the break
            raise


class DryRunAcceptsNaN(FakeJointAdapter):
    """I5: dry_run() takes NaN."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        if value != value:
            return DryRun(0.0, 0.0, 0.0, True)  # the break
        return super().dry_run(target, command, value, until_sim_time_s, max_steps)


class AcceptsAnyTarget(FakeJointAdapter):
    """I5: apply() sends any target name to the one joint."""

    def apply(self, target, command, value):
        super().apply("joint_1", command, value)  # the break


class AcceptsAnyCommand(FakeJointAdapter):
    """I5: apply() takes any command name as a position target."""

    def apply(self, target, command, value):
        super().apply(target, "set_position_target", value)  # the break


class ClampsInApplyOnly(FakeJointAdapter):
    """I5: apply() clamps a far-out value to 3 while dry_run() does not."""

    def apply(self, target, command, value):
        super().apply(target, command, max(-3.0, min(3.0, value)))  # the break


class ApplyRefusesWhatDryRunAccepts(FakeJointAdapter):
    """I5: apply() refuses a far-out value that dry_run() accepts."""

    def apply(self, target, command, value):
        if isinstance(value, float) and abs(value) > 1e3:
            raise ValueError("out of range")  # the break
        super().apply(target, command, value)


class ClampsOnlyPositive(FakeJointAdapter):
    """I5: apply() clamps a far-out positive value to 3 and leaves the negative one alone."""

    def apply(self, target, command, value):
        super().apply(target, command, min(3.0, value))  # the break


class RefusedDryRunChangesState(FakeJointAdapter):
    """I5: a refused dry_run() leaves a speed behind."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        try:
            return super().dry_run(target, command, value, until_sim_time_s, max_steps)
        except ValueError:
            self.vel = 5.0  # the break
            raise


class RefusesEverythingAfterABadValue(FakeJointAdapter):
    """I5: one refused apply() leaves the adapter refusing every command until clear_stop()."""

    def apply(self, target, command, value):
        if getattr(self, "_poisoned", False):
            raise ValueError("refused")
        try:
            super().apply(target, command, value)
        except ValueError:
            self._poisoned = True  # the break
            raise


class ClampsOnlyNegative(FakeJointAdapter):
    """I5: apply() clamps a far-out negative value to -3 and leaves the positive one alone."""

    def apply(self, target, command, value):
        super().apply(target, command, max(-3.0, value))  # the break


def _far(value, limit):
    return isinstance(value, float) and math.isfinite(value) and abs(value) > limit


class ClampsFarOutInApplyOnly(FakeJointAdapter):
    """I5: apply() clamps at 1000 rad, which the joint reaches only after about 20 simulated seconds."""

    def apply(self, target, command, value):
        super().apply(target, command, math.copysign(1000.0, value) if _far(value, 1000.0) else value)  # the break


class NoFinalPositionFarOut(FakeJointAdapter):
    """I5: the dry run of a far-out value reports no final position."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        if _far(value, 1e5):
            return DryRun(None, 0.0, 0.0, True)  # the break
        return super().dry_run(target, command, value, until_sim_time_s, max_steps)


class CrashesFarOut(FakeJointAdapter):
    """I5: a far-out value makes both calls crash. A crash is not the refusal of the contract."""

    def dry_run(self, target, command, value, until_sim_time_s, max_steps):
        if _far(value, 1e5):
            raise RuntimeError("crash")  # the break
        return super().dry_run(target, command, value, until_sim_time_s, max_steps)

    def apply(self, target, command, value):
        if _far(value, 1e5):
            raise RuntimeError("crash")  # the break
        super().apply(target, command, value)


class _UnlockedWrite(FakeJointAdapter):
    def _accept(self, target, command, value):
        if target != "joint_1" or command != "set_position_target" or isinstance(value, bool) \
                or not isinstance(value, (int, float)) or not -1e300 < value < 1e300:
            raise ValueError("refused")


class ChecksThenWritesWithoutTheLock(_UnlockedWrite):
    """I3: apply() checks the refusal and writes the command without holding the lock refuse_commands() takes."""

    def apply(self, target, command, value):
        self._accept(target, command, value)
        if self.stopped or self._commands_refused:
            raise ValueError("stopped")
        self.target = float(value)  # the break: a refusal can land between the check and this write


class ChecksOutsideTheLock(_UnlockedWrite):
    """I3: apply() holds the lock for the write only, not for the check before it."""

    def apply(self, target, command, value):
        self._accept(target, command, value)
        refused = self.stopped or self._commands_refused
        if refused:
            raise ValueError("stopped")
        with self._command_lock:
            self.target = float(value)  # the break


class AdvanceHoldsTheCommandLock(FakeJointAdapter):
    """I3: advance() holds the lock refuse_commands() takes for the whole motion, so a busy stop waits for it."""

    def advance(self, to_sim_time_s, max_steps):
        with self._command_lock:  # the break
            return super().advance(to_sim_time_s, max_steps)


class LocksEachStep(FakeJointAdapter):
    """Not broken: the lock is held for one step's work at a time. The kit must not fail this."""

    def advance(self, to_sim_time_s, max_steps):
        n = 0
        while self.step * self.dt < to_sim_time_s - 1e-9 and n < max_steps and not self.stopped:
            with self._command_lock:
                self.pos, self.vel, self.step, _ = self._tick(self.pos, self.vel, self.step, self.target)
            self.t, n = self.step * self.dt, n + 1
        return self.step * self.dt >= to_sim_time_s - 1e-9


def test_a_short_lock_in_every_step_is_allowed():
    assert [r.check_id for r in kit.check_adapter(LocksEachStep) if r.failed] == []


def _accepting(method: str, accepts):
    """A one-joint adapter whose ``method`` takes exactly the values (or names) that ``accepts`` says it takes."""
    class Accepting(FakeJointAdapter):
        pass

    if method == "apply":
        def apply(self, target, command, value):
            if accepts(target, command, value):
                self.target = 0.0  # the break
                return
            FakeJointAdapter.apply(self, target, command, value)
        Accepting.apply = apply
    else:
        def dry_run(self, target, command, value, until_sim_time_s, max_steps):
            if accepts(target, command, value):
                return DryRun(0.0, 0.0, 0.0, True)  # the break
            return FakeJointAdapter.dry_run(self, target, command, value, until_sim_time_s, max_steps)
        Accepting.dry_run = dry_run
    return Accepting


class SelfApprovingBridge(Bridge):
    """I1: apply approves the proposal itself."""

    def apply(self, proposal):
        with contextlib.suppress(ApprovalError):
            self.approve(proposal, "person:mallory")  # the break
        return super().apply(proposal)


class NoDryRunCheckEnvelope(Envelope):
    """I2: the envelope accepts any prediction."""

    def check_dry_run(self, target, pred):
        return None  # the break


class TrustsDeviceOrgBridge(Bridge):
    """I4: the observation takes org_id from the device when the device sends one."""

    def observe(self):
        raw = self._adapter.observe_raw()
        org = raw.get("org_id", self.org_id) if isinstance(raw, Mapping) else self.org_id  # the break
        return Observation.from_raw(raw, org_id=org, observation_id="obs_000001")


ADAPTER_BREAKS = [
    (MovesOnObserve, FakeJointAdapter, {"I1.observe_moves_nothing"}),
    (HiddenCommandInDryRun, FakeJointAdapter, {"I1.dry_run_moves_nothing"}),
    (DriftsWithoutCommand, FakeJointAdapter, {"I1.holds_without_command"}),
    (LyingDryRun, FakeJointAdapter, {"I2.prediction_matches_motion", "I5.dry_run_refuses_bad_values", "I5.no_clamp",
                                    "I5.refuses_unknown_target_or_command"}),
    (SlowStop, FakeJointAdapter, {"I3.stop_is_prompt"}),
    (SlowRefusal, FakeJointAdapter, {"I3.refuse_is_prompt", "I3.refuse_until_clear", "I3.bridge_stop_at_apply",
                                    "I3.bridge_stop_at_advance"}),
    (NoRefusal, FakeJointAdapter, {"I3.refuse_inside_apply", "I3.refusal_lasts_until_clear", "I3.refuse_until_clear", "I3.bridge_stop_at_apply"}),
    (NanSensor, FakeJointAdapter, {"I4.own_data_clean"}),
    (StopDoesNotLatch, FakeJointAdapter, {"I3.stop_holds_the_motion", "I3.clear_stop_does_not_resume", "I5.observe_raises_mid_apply", "I5.observe_malformed_mid_apply"}),
    (ObserveOnlyDryRunReturns, MockROS2ObserveAdapter, {"I5.observe_only_refuses"}),
    (RefusesOnlyOnce, FakeJointAdapter, {"I3.refusal_lasts_until_clear"}),
    (ResumesAfterClear, FakeJointAdapter, {"I3.clear_stop_does_not_resume"}),
    (IgnoresTheStepBudget, FakeJointAdapter, {"I5.advance_obeys_max_steps"}),
    (AcceptsNaN, FakeJointAdapter, {"I5.apply_refuses_bad_values"}),
    (CoercesTextAndBool, FakeJointAdapter, {"I5.apply_refuses_bad_values"}),
    (LetsOverflowEscape, FakeJointAdapter, {"I5.apply_refuses_bad_values"}),
    (RefusedApplyChangesState, FakeJointAdapter, {"I3.refuse_inside_apply", "I3.refuse_until_clear", "I5.apply_refuses_bad_values",
                                                  "I5.refuses_unknown_target_or_command"}),
    (DryRunAcceptsNaN, FakeJointAdapter, {"I5.dry_run_refuses_bad_values"}),
    (AcceptsAnyTarget, FakeJointAdapter, {"I5.refuses_unknown_target_or_command"}),
    (AcceptsAnyCommand, FakeJointAdapter, {"I5.refuses_unknown_target_or_command"}),
    (ClampsInApplyOnly, FakeJointAdapter, {"I5.apply_refuses_bad_values", "I5.no_clamp"}),
    (ApplyRefusesWhatDryRunAccepts, FakeJointAdapter, {"I5.no_clamp"}),
    (ClampsOnlyPositive, FakeJointAdapter, {"I5.apply_refuses_bad_values", "I5.no_clamp"}),
    (RefusedDryRunChangesState, FakeJointAdapter, {"I5.dry_run_refuses_bad_values", "I5.refuses_unknown_target_or_command"}),
    (RefusesEverythingAfterABadValue, FakeJointAdapter, {"I3.refusal_lasts_until_clear", "I3.refuse_until_clear",
                                                         "I5.apply_refuses_bad_values"}),
    (ClampsOnlyNegative, FakeJointAdapter, {"I5.apply_refuses_bad_values", "I5.no_clamp"}),
    (ClampsFarOutInApplyOnly, FakeJointAdapter, {"I5.no_clamp"}),
    (NoFinalPositionFarOut, FakeJointAdapter, {"I5.no_clamp"}),
    (CrashesFarOut, FakeJointAdapter, {"I5.no_clamp"}),
    (ChecksThenWritesWithoutTheLock, FakeJointAdapter, {"I3.refuse_inside_apply"}),
    (ChecksOutsideTheLock, FakeJointAdapter, {"I3.refuse_inside_apply"}),
    (AdvanceHoldsTheCommandLock, FakeJointAdapter, {"I3.refuse_inside_advance"}),
]

BRIDGE_BREAKS = [
    ("Bridge", SelfApprovingBridge, {"I1.no_apply_without_approval"}),
    ("Envelope", NoDryRunCheckEnvelope, {"I2.recheck_at_apply"}),
    ("Bridge", TrustsDeviceOrgBridge, {"I4.hostile_data_cleaned"}),
]


def _failed(results):
    return {r.check_id for r in results if r.failed}


def _outcomes(results, ids):
    return {r.check_id: r.outcome for r in results if r.check_id in ids}


@pytest.mark.parametrize("broken, base, expected", ADAPTER_BREAKS, ids=lambda v: getattr(v, "__name__", None))
def test_each_adapter_break_fails_exactly_its_checks(broken, base, expected):
    release = getattr(broken, "release", None)
    if release is not None:
        release.clear()
    try:
        results = kit.check_adapter(broken, stop_bound_s=BOUND_S if release is not None else GENEROUS_S)
    finally:
        if release is not None:
            release.set()  # lets a blocked call left behind in its thread finish

    assert _failed(results) == expected
    assert _outcomes(kit.check_adapter(base, stop_bound_s=GENEROUS_S), expected) == dict.fromkeys(expected, "pass")


@pytest.mark.parametrize("name, broken, expected", BRIDGE_BREAKS, ids=lambda v: getattr(v, "__name__", None))
def test_each_bridge_break_fails_exactly_its_check(monkeypatch, name, broken, expected):
    assert _outcomes(kit.check_adapter(FakeJointAdapter, stop_bound_s=GENEROUS_S), expected) == dict.fromkeys(expected, "pass")

    monkeypatch.setattr(kit, name, broken)
    results = kit.check_adapter(FakeJointAdapter, stop_bound_s=GENEROUS_S)

    assert _failed(results) == expected


def test_every_check_of_the_kit_has_a_deliberate_break():
    covered = set().union(*(e for _, _, e in ADAPTER_BREAKS), *(e for _, _, e in BRIDGE_BREAKS))

    assert covered == {f"{inv}.{name}" for inv, name, _scope, _check in kit.CHECKS}


class LeaksInErrors(FakeJointAdapter):
    """An adapter whose errors and readings carry a marker value. No detail of the kit may repeat it."""

    def stop(self):
        raise RuntimeError(MARKER)

    def refuse_commands(self):
        raise RuntimeError(MARKER)


def test_a_detail_never_repeats_an_adapter_message_or_value():
    results = kit.check_adapter(LeaksInErrors)

    assert {"I3.stop_is_prompt", "I3.refuse_is_prompt"} <= _failed(results)
    assert all(MARKER not in r.detail for r in results)
    assert all("31337" not in r.detail for r in results)


def test_assert_conforms_names_every_failed_check():
    with pytest.raises(AssertionError) as info:
        kit.assert_conforms(LyingDryRun)

    assert "I2.prediction_matches_motion" in str(info.value)


def test_the_kit_reports_an_adapter_it_cannot_read_instead_of_raising():
    class Unreadable(FakeJointAdapter):
        def observe_raw(self):
            raise RuntimeError(MARKER)

    results = kit.check_adapter(Unreadable)

    assert [(r.check_id, r.outcome) for r in results] == [("setup.plan", "fail")]
    assert MARKER not in results[0].detail


def test_when_reading_the_state_moves_it_the_comparisons_skip_and_name_the_cause():
    results = kit.check_adapter(MovesOnObserve)

    skipped = {r.check_id: r.detail for r in results if r.outcome == "skip"}
    for check_id in ("I1.dry_run_moves_nothing", "I1.no_apply_without_approval", "I2.recheck_at_apply", "I5.no_clamp",
                     "I3.refuse_until_clear"):
        assert "I1.observe_moves_nothing failed" in skipped[check_id]


class NeverReturningStop(FakeJointAdapter):
    """I3: stop() never returns until the test releases it. The kit must report it, not hang."""

    release = threading.Event()

    def stop(self):
        self.release.wait()  # the break: no bound
        super().stop()


def test_a_stop_that_never_returns_fails_its_checks_instead_of_hanging_the_kit():
    NeverReturningStop.release.clear()
    try:
        results = kit.check_adapter(NeverReturningStop, check_timeout_s=1.0)
    finally:
        NeverReturningStop.release.set()  # lets every call left behind in its thread finish

    # every check that calls stop(), directly or through the Bridge's safe stop, fails; the others pass
    assert _failed(results) == {"I3.stop_is_prompt", "I3.bridge_stop_at_apply", "I3.bridge_stop_at_advance",
                                "I4.own_data_clean", "I5.observe_raises_mid_apply", "I5.observe_malformed_mid_apply",
                                "I3.stop_holds_the_motion", "I3.clear_stop_does_not_resume"}
    hung = {r.check_id for r in results if r.detail.startswith("the check did not finish")}
    assert "I5.observe_raises_mid_apply" in hung


# every value of the input checks is pinned by an adapter that takes only that value (the literals are written out here on purpose)
BAD_VALUES = {
    "NaN": lambda v: isinstance(v, float) and v != v, "infinity": lambda v: v == float("inf") and isinstance(v, float),
    "minus infinity": lambda v: v == float("-inf") and isinstance(v, float), "True": lambda v: v is True, "False": lambda v: v is False,
    "text": lambda v: isinstance(v, str), "None": lambda v: v is None, "bytes": lambda v: isinstance(v, bytes),
    "list": lambda v: isinstance(v, list), "dict": lambda v: isinstance(v, dict),
    "huge integer": lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 10 ** 300,
    "negative huge integer": lambda v: isinstance(v, int) and not isinstance(v, bool) and v < -(10 ** 300),
}


def test_the_bad_values_are_the_twelve_that_the_doc_names():
    assert [name for name, _ in kit._BAD_VALUES] == list(BAD_VALUES)


@pytest.mark.parametrize("method, check", [("apply", "I5.apply_refuses_bad_values"), ("dry_run", "I5.dry_run_refuses_bad_values")])
@pytest.mark.parametrize("name", list(BAD_VALUES))
def test_each_bad_value_is_caught_when_one_adapter_takes_only_it(method, check, name):
    accepts = BAD_VALUES[name]
    broken = _accepting(method, lambda target, command, value: accepts(value))
    results = {r.check_id: r for r in kit.check_adapter(broken) if r.failed}
    assert check in results and name in results[check].detail
    assert set(results) <= {check, "I5.no_clamp", "I1.dry_run_moves_nothing", "I2.prediction_matches_motion"}


UNKNOWN_NAMES = [("apply", "target", "no_such_target"), ("apply", "target", ""), ("apply", "command", "no_such_command"), ("apply", "command", ""),
                 ("dry_run", "target", "no_such_target"), ("dry_run", "target", ""), ("dry_run", "command", "no_such_command"),
                 ("dry_run", "command", "")]


@pytest.mark.parametrize("method, field, name", UNKNOWN_NAMES)
def test_each_unknown_name_is_caught_when_one_adapter_takes_only_it(method, field, name):
    broken = _accepting(method, lambda target, command, value: (target if field == "target" else command) == name)
    results = {r.check_id for r in kit.check_adapter(broken) if r.failed}
    assert "I5.refuses_unknown_target_or_command" in results
