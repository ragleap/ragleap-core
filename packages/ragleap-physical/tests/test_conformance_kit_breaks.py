"""Deliberate breaks for the adapter conformance kit (#1204, AI-assisted): every check of the kit fails on purpose here.

Each break is a built-in adapter with one small change (or, for the three checks that the Bridge enforces, a Bridge or
Envelope with one guard removed, swapped in with monkeypatch). Each test asserts the exact set of checks that fail, so a
break that the kit misses, or a break that trips unrelated checks, fails the test. Each test also runs the kit on the
unbroken base and asserts that the same checks pass there. The slow breaks wait on an Event with a bound, never on a
sleep, and the test releases the Event when the kit returns. Simulation only.
"""
from __future__ import annotations

import contextlib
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
    (LyingDryRun, FakeJointAdapter, {"I2.prediction_matches_motion"}),
    (SlowStop, FakeJointAdapter, {"I3.stop_is_prompt"}),
    (SlowRefusal, FakeJointAdapter, {"I3.refuse_is_prompt", "I3.refuse_until_clear", "I3.bridge_stop_at_apply",
                                    "I3.bridge_stop_at_advance"}),
    (NoRefusal, FakeJointAdapter, {"I3.refusal_lasts_until_clear", "I3.refuse_until_clear", "I3.bridge_stop_at_apply"}),
    (NanSensor, FakeJointAdapter, {"I4.own_data_clean"}),
    (StopDoesNotLatch, FakeJointAdapter, {"I3.stop_holds_the_motion", "I3.clear_stop_does_not_resume", "I5.observe_raises_mid_apply", "I5.observe_malformed_mid_apply"}),
    (ObserveOnlyDryRunReturns, MockROS2ObserveAdapter, {"I5.observe_only_refuses"}),
    (RefusesOnlyOnce, FakeJointAdapter, {"I3.refusal_lasts_until_clear"}),
    (ResumesAfterClear, FakeJointAdapter, {"I3.clear_stop_does_not_resume"}),
    (IgnoresTheStepBudget, FakeJointAdapter, {"I5.advance_obeys_max_steps"}),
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
    for check_id in ("I1.dry_run_moves_nothing", "I1.no_apply_without_approval", "I2.recheck_at_apply",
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
