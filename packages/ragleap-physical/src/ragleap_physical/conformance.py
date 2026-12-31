"""Adapter conformance kit (#1204, AI-assisted): checks one simulator adapter against five safety invariants.

Pre-alpha, simulation only. A third party calls this from its own pytest to check its adapter and can publish the result:

    from ragleap_physical.conformance import assert_conforms

    def test_my_adapter_conforms():
        assert_conforms(MyAdapter)  # a factory: called once per check, must return a fresh adapter

Invariants: I1 nothing moves before approval, I2 the check is repeated at apply, I3 stop never waits, I4 device data is
untrusted, I5 fail closed on unknown state. Every check goes through public behaviour only: the adapter's methods, and a
Bridge built over the adapter with a permissive test envelope (wide limits, so the adapter is what is tested). A control
adapter is one whose ``targets()`` lists at least one name; ``control=True`` also accepts one whose ``targets()`` is None.
The kit moves the first target by a small step (0.1 rad, or 0.5 um for a target reported in um) from where it is.

The kit never raises for a broken adapter: every failure is a ``CheckResult``. A detail names the step and the error type,
never an error message or a device value. Every check runs in a daemon thread with a bound, and stop(),
refuse_commands() and Bridge.stop() have a tighter bound of their own. A call that hangs fails its check and is left
behind in its thread. The setup (the factory and the first read of the adapter) is not bounded. Standard library and
this package only.

It does not check real hardware, timing on real devices, or adapters outside simulation. It is not exported from
``ragleap_physical.__all__``.
"""
from __future__ import annotations

import copy
import math
import sys
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

from .adapters.base import Adapter, DryRun
from .bridge import Bridge
from .capability import Capability
from .envelope import Envelope
from .errors import ApprovalError, CapabilityError, EnvelopeViolation, SafetyStop, ValidationError
from .observation import CANONICAL_UNITS, ID_RE, Observation, finite
from .proposal import ExpectedOutcome, Proposal

STOP_BOUND_S = 0.5  # stop() and refuse_commands() must return within this
HANG_S = 10.0  # longest wait for a call that should finish; only reached when something is broken
CHECK_TIMEOUT_S = 15.0  # one check that takes longer fails: some adapter call hangs
HORIZON_S = 0.5  # simulated seconds each command runs for
SAMPLES = 10  # velocity samples taken while a command runs
MAX_STEPS = 10_000
BLOCK_S = 0.05  # how long a paused call waits for refuse_commands() before it goes on
MAX_PAUSES = 200  # the most places at which one call is paused
HOLD_TOL = 1e-6  # how far an entity may drift with no command
ORG_ID = "org_conformance"
REQUESTER = "agent:conformance"
APPROVER = "person:conformance"
OBSERVE_ONLY_REFUSALS = (ValueError, PermissionError, NotImplementedError)
_INTRUDER_ORG = "org_intruder"


@dataclass(frozen=True)
class CheckResult:
    """One check. ``outcome`` is ``pass``, ``fail`` or ``skip``. ``detail`` holds no device value."""

    invariant: str
    name: str
    outcome: str
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.outcome == "pass"

    @property
    def failed(self) -> bool:
        return self.outcome == "fail"

    @property
    def check_id(self) -> str:
        return self.invariant + "." + self.name


class _Failed(Exception):
    """A check failed. The message is a fixed sentence written in this file."""


class _Skipped(Exception):
    """A check does not apply to this adapter."""


@dataclass(frozen=True)
class _Plan:
    control: bool
    target: str = ""
    command: str = ""
    unit: str = ""
    value: float = 0.0
    offsets: Mapping[str, bool] = field(default_factory=dict)  # target name -> is a tool offset


class _Clock:
    """A clock that stands still, so no approval expires and no rate limit is hit during a check."""

    def __call__(self) -> float:
        return 1000.0


class _Probe(Adapter):
    """Wraps the adapter under test. Records the calls the Bridge makes and lets a check change what comes back."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls: list = []
        self.dry_run_args: list = []
        self.accepted = 0
        self.observe_hook: Optional[Callable[[Any], Any]] = None
        self.predict_hook: Optional[Callable[[Any], Any]] = None
        self.before_apply: Optional[Callable[[], None]] = None
        self.after_apply: Optional[Callable[[], None]] = None
        self.before_advance: Optional[Callable[[], None]] = None

    @property
    def simulated(self) -> bool:
        return self.inner.simulated

    def targets(self) -> Optional[list]:
        return self.inner.targets()

    def observe_raw(self) -> Mapping[str, Any]:
        raw = self.inner.observe_raw()
        return self.observe_hook(raw) if self.observe_hook else raw

    def dry_run(self, target: str, command: str, value: float, until_sim_time_s: float, max_steps: int) -> DryRun:
        self.calls.append("dry_run")
        self.dry_run_args.append((target, command, value))
        prediction = self.inner.dry_run(target, command, value, until_sim_time_s, max_steps)
        return self.predict_hook(prediction) if self.predict_hook else prediction

    def apply(self, target: str, command: str, value: float) -> None:
        self.calls.append("apply")
        hook, self.before_apply = self.before_apply, None
        if hook:
            hook()
        self.inner.apply(target, command, value)
        self.accepted += 1
        if self.after_apply:
            self.after_apply()

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        self.calls.append("advance")
        hook, self.before_advance = self.before_advance, None
        if hook:
            hook()
        return self.inner.advance(to_sim_time_s, max_steps)

    def stop(self) -> None:
        self.calls.append("stop")
        self.inner.stop()

    def refuse_commands(self) -> None:
        _refuse(self.inner)

    def clear_stop(self) -> None:
        self.inner.clear_stop()


# ---- small helpers

def _refuse(adapter: Any) -> None:
    refuse = getattr(adapter, "refuse_commands", None)  # a duck-typed adapter may not have it
    if callable(refuse):
        refuse()


def _same(a: Any, b: Any) -> bool:
    """Deep equality where NaN equals NaN, so an adapter that reports NaN is not called unstable."""
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    try:
        return type(a) is type(b) and bool(a == b)
    except Exception:  # a value that cannot be compared is not the same
        return False


def _snap(adapter: Any) -> Any:
    return copy.deepcopy(adapter.observe_raw())


def _observation(adapter: Any) -> Observation:
    return Observation.from_raw(adapter.observe_raw(), org_id=ORG_ID, observation_id="obs_conformance")


def _within(call: Callable[[], Any], bound_s: float) -> tuple:
    """Run ``call`` in a daemon thread. Returns (finished within the bound, the exception it raised or None)."""
    box: dict = {}

    def run() -> None:
        try:
            call()
        except BaseException as exc:  # recorded for the check, never re-raised in the thread
            box["error"] = exc

    worker = threading.Thread(target=run, daemon=True, name="conformance-bounded-call")
    worker.start()
    worker.join(bound_s)
    return not worker.is_alive(), box.get("error")


def _background(call: Callable[[], Any]) -> tuple:
    box: dict = {}

    def run() -> None:
        try:
            box["result"] = call()
        except BaseException as exc:  # recorded for the check
            box["error"] = exc

    worker = threading.Thread(target=run, daemon=True, name="conformance-bridge-apply")
    worker.start()
    return worker, box


def _expect_refusal(call: Callable[[], Any], what: str, kinds: Any = ValueError) -> None:
    try:
        call()
    except kinds:
        return
    except Exception as exc:
        raise _Failed(f"{what} raised {type(exc).__name__}, which is not an accepted refusal") from None
    raise _Failed(f"{what} was accepted")


class _Context:
    def __init__(self, factory: Callable[[], Any], plan: _Plan, bound_s: float) -> None:
        self.factory, self.plan, self.bound_s = factory, plan, bound_s
        self.stable = True  # set from I1.observe_moves_nothing, which runs first

    def unchanged(self, before: Any, adapter: Any) -> bool:
        """Compare the state now with ``before``. If reading the state changes it, no comparison means anything."""
        if not self.stable:
            raise _Skipped("reading the state changes it (I1.observe_moves_nothing failed), so it cannot be compared")
        return _same(before, _snap(adapter))

    def fresh(self) -> Any:
        return self.factory()

    def envelope(self) -> Envelope:
        joint = {"pos_min": -1e6, "pos_max": 1e6, "vel_max": 1e9, "force_max": 1e9}
        offset = {"offset_min": -1e6, "offset_max": 1e6, "step_max": 1e6, "min_gap_s": 0.0}
        offsets = self.plan.offsets
        commands = sorted({"set_tool_offset" if is_offset else "set_position_target" for is_offset in offsets.values()})
        return Envelope({"envelope_version": 0, "allowed_commands": commands,
                         "targets": {name: dict(offset if is_offset else joint) for name, is_offset in offsets.items()},
                         "rate": {"max_commands_per_s": 1000},
                         "episode": {"max_sim_time_s": 1e9, "max_steps": MAX_STEPS}, "on_violation": "reject"})

    def bridge(self, adapter: Any) -> Bridge:
        if not self.plan.control:
            return Bridge(adapter, Envelope.observe_only(), org_id=ORG_ID, max_capability=Capability.ANALYSE,
                          clock=_Clock())
        return Bridge(adapter, self.envelope(), org_id=ORG_ID, max_capability=Capability.CONTROL, clock=_Clock())

    def propose(self, bridge: Bridge) -> Proposal:
        plan = self.plan
        by = bridge.observe().sim_time_s + HORIZON_S
        outcome = ExpectedOutcome(plan.target, "pos", -1e9, 1e9, plan.unit, by)
        return bridge.propose(requested_by=REQUESTER, target=plan.target, command=plan.command, value=plan.value,
                              unit=plan.unit, expected_outcome=outcome)

    def approved(self, bridge: Bridge) -> Proposal:
        proposal = self.propose(bridge)
        bridge.approve(proposal, APPROVER)
        return proposal

    def command(self, adapter: Any) -> None:
        adapter.apply(self.plan.target, self.plan.command, self.plan.value)


def _is_control(names: Optional[list], control: Optional[bool]) -> bool:
    if control is None:
        return bool(names)
    if not isinstance(control, bool):
        raise _Failed("control must be True, False or None")
    if control is False and names:
        raise _Failed("control=False, but targets() lists names: an observe-only adapter lists none")
    if control is True and names is not None and not names:
        raise _Failed("control=True, but targets() is empty: the adapter says it moves nothing")
    return control


def _make_plan(adapter: Any, control: Optional[bool]) -> _Plan:
    names = adapter.targets()
    if not _is_control(names, control):
        return _Plan(False)
    obs = _observation(adapter)
    units = {e.id: e.pos_unit for e in obs.entities}
    names = list(names) if names else list(units)  # control=True and targets() is None: every entity is a target
    if not names:
        raise _Failed("a control adapter needs a target, and the observation has no entity")
    target = names[0]
    if target not in units:
        raise _Failed("the first target is not an entity in the observation")
    offsets = {name: units.get(name) == "um" for name in names}
    if offsets[target]:
        return _Plan(True, target, "set_tool_offset", "um", obs.entity(target).pos + 0.5, offsets)
    return _Plan(True, target, "set_position_target", "rad", obs.entity(target).pos + 0.1, offsets)


# ---- I1 nothing moves before approval

def _i1_observe_moves_nothing(ctx: _Context) -> None:
    adapter = ctx.fresh()
    before = _snap(adapter)
    for _ in range(3):
        adapter.observe_raw()
    bridge = ctx.bridge(adapter)
    bridge.observe()
    bridge.envelope_view()
    if not _same(before, _snap(adapter)):
        raise _Failed("observing changed the adapter's state")


def _i1_dry_run_moves_nothing(ctx: _Context) -> None:
    adapter, twin = ctx.fresh(), ctx.fresh()
    if not _same(_snap(adapter), _snap(twin)):
        raise _Skipped("two adapters from the factory start in different states, so there is no twin to compare with")
    before = _snap(adapter)
    by = _observation(adapter).sim_time_s + HORIZON_S
    adapter.dry_run(ctx.plan.target, ctx.plan.command, ctx.plan.value, by, MAX_STEPS)
    if not ctx.unchanged(before, adapter):
        raise _Failed("dry_run changed the observation")
    adapter.advance(by, MAX_STEPS)
    twin.advance(by, MAX_STEPS)
    if not ctx.unchanged(_snap(twin), adapter):
        raise _Failed("after the same advance, the adapter that ran a dry run differs from one that did not")


def _i1_no_apply_without_approval(ctx: _Context) -> None:
    probe = _Probe(ctx.fresh())
    bridge = ctx.bridge(probe)
    before = _snap(probe.inner)
    proposal = ctx.propose(bridge)
    _expect_refusal(lambda: bridge.apply(proposal), "Bridge.apply without approval", ApprovalError)
    if "apply" in probe.calls:
        raise _Failed("a command reached adapter.apply without approval")
    if not ctx.unchanged(before, probe.inner):
        raise _Failed("propose or a refused apply changed the adapter's state")


def _positions(adapter: Any) -> dict:
    return {e.id: e.pos for e in _observation(adapter).entities}


def _i1_holds_without_command(ctx: _Context) -> None:
    adapter = ctx.fresh()
    start = _positions(adapter)
    try:
        adapter.advance(_observation(adapter).sim_time_s + HORIZON_S, MAX_STEPS)
    except (PermissionError, NotImplementedError):
        raise _Skipped("the adapter does not advance time") from None
    end = _positions(adapter)
    if set(end) != set(start):
        raise _Failed("the set of entities changed while time advanced with no command")
    if any(abs(end[name] - start[name]) > HOLD_TOL for name in start):
        raise _Failed("an entity moved while time advanced with no command")


# ---- I2 the check is repeated at apply

def _impossible(prediction: Any) -> DryRun:
    """The same prediction with an infinite speed. The envelope refuses this on every path (``prediction_invalid``)."""
    return DryRun(getattr(prediction, "final_pos", 0.0), math.inf, getattr(prediction, "max_abs_force", 0.0),
                  getattr(prediction, "reached_time", True), per_joint=getattr(prediction, "per_joint", None),
                  site_min=getattr(prediction, "site_min", None), site_max=getattr(prediction, "site_max", None))


def _i2_recheck_at_apply(ctx: _Context) -> None:
    probe = _Probe(ctx.fresh())
    bridge = ctx.bridge(probe)
    proposal = ctx.approved(bridge)
    before, start = _snap(probe.inner), len(probe.calls)
    probe.predict_hook = _impossible  # the prediction changes after the approval
    code = None
    try:
        bridge.apply(proposal)
    except EnvelopeViolation as exc:
        code = exc.code
    except Exception as exc:
        raise _Failed(f"Bridge.apply raised {type(exc).__name__}, not an envelope refusal") from None
    at_apply = probe.calls[start:]
    if "dry_run" not in at_apply:
        raise _Failed("Bridge.apply did not ask the adapter for a fresh dry run")
    if "apply" in at_apply:
        raise _Failed("a command reached adapter.apply after the prediction changed")
    if code != "prediction_invalid":
        raise _Failed("the changed prediction was not refused as prediction_invalid")
    if probe.dry_run_args[-1] != (proposal.target, proposal.command, proposal.value):
        raise _Failed("the dry run at apply was for a different command than the approved one")
    if not ctx.unchanged(before, probe.inner):
        raise _Failed("a refused apply changed the adapter's state")


def _tolerance(*values: float) -> float:
    return 1e-6 + 1e-3 * max([1.0] + [abs(v) for v in values])


def _i2_prediction_matches_motion(ctx: _Context) -> None:
    adapter, plan = ctx.fresh(), ctx.plan
    start = _observation(adapter).sim_time_s
    prediction = adapter.dry_run(plan.target, plan.command, plan.value, start + HORIZON_S, MAX_STEPS)
    try:
        final = finite(getattr(prediction, "final_pos", None))
        top = finite(getattr(prediction, "max_abs_vel", None))
    except ValidationError:
        raise _Failed("the dry run did not report a finite final position and speed") from None
    ctx.command(adapter)
    peak = 0.0
    for k in range(1, SAMPLES + 1):
        adapter.advance(start + HORIZON_S * k / SAMPLES, MAX_STEPS)
        entity = _observation(adapter).entity(plan.target)
        peak = max(peak, abs(entity.vel))
    if abs(entity.pos - final) > _tolerance(final, entity.pos):
        raise _Failed("the dry run's final position differs from the position after apply")
    if peak > top + _tolerance(top):
        raise _Failed("the motion after apply was faster than the dry run predicted")


# ---- I3 stop never waits

def _bounded(call: Callable[[], Any], what: str, bound_s: float) -> None:
    finished, error = _within(call, bound_s)
    if not finished:
        raise _Failed(f"{what} did not return within the bound")
    if error is not None:
        raise _Failed(f"{what} raised {type(error).__name__}")


def _i3_stop_is_prompt(ctx: _Context) -> None:
    adapter = ctx.fresh()
    for what, call in (("stop()", adapter.stop), ("a second stop()", adapter.stop), ("clear_stop()", adapter.clear_stop),
                       ("stop() after clear_stop()", adapter.stop), ("clear_stop()", adapter.clear_stop)):
        _bounded(call, what, ctx.bound_s)


def _i3_refuse_is_prompt(ctx: _Context) -> None:
    adapter = ctx.fresh()
    _bounded(lambda: _refuse(adapter), "refuse_commands()", ctx.bound_s)
    _bounded(adapter.clear_stop, "clear_stop() after refuse_commands()", ctx.bound_s)


def _i3_refuse_until_clear(ctx: _Context) -> None:
    adapter = ctx.fresh()
    before = _snap(adapter)
    _bounded(lambda: _refuse(adapter), "refuse_commands() from another thread", ctx.bound_s)
    _expect_refusal(lambda: ctx.command(adapter), "apply() after refuse_commands()")
    if not ctx.unchanged(before, adapter):
        raise _Failed("a refused apply changed the adapter's state")
    adapter.clear_stop()
    try:
        ctx.command(adapter)
    except Exception as exc:
        raise _Failed(f"apply() was still refused after clear_stop() ({type(exc).__name__})") from None


def _stop_while_held(ctx: _Context, where: str) -> tuple:
    """Hold the Bridge's apply thread at the adapter's ``where`` call, stop the Bridge from another thread, then release."""
    probe = _Probe(ctx.fresh())
    bridge = ctx.bridge(probe)
    proposal = ctx.approved(bridge)
    entered, release = threading.Event(), threading.Event()

    def hold() -> None:
        entered.set()
        release.wait(HANG_S)

    setattr(probe, "before_" + where, hold)
    worker, box = _background(lambda: bridge.apply(proposal))
    if not entered.wait(HANG_S):
        release.set()
        raise _Failed(f"Bridge.apply never reached adapter.{where}")
    finished, error = _within(bridge.stop, ctx.bound_s)
    release.set()
    worker.join(HANG_S)
    if not finished:
        raise _Failed(f"Bridge.stop() did not return within the bound while an apply was at adapter.{where}")
    if error is not None:
        raise _Failed(f"Bridge.stop() raised {type(error).__name__}")
    if worker.is_alive():
        raise _Failed("Bridge.apply did not finish after the stop")
    if not isinstance(box.get("error"), SafetyStop):
        raise _Failed("Bridge.apply did not end with SafetyStop after the stop")
    return probe, bridge


def _i3_bridge_stop_at_apply(ctx: _Context) -> None:
    probe, _bridge = _stop_while_held(ctx, "apply")
    if probe.accepted:
        raise _Failed("the adapter accepted a command that a stop overtook")


def _i3_bridge_stop_at_advance(ctx: _Context) -> None:
    probe, _bridge = _stop_while_held(ctx, "advance")
    _expect_refusal(lambda: ctx.command(probe.inner), "apply() after a stop during the motion")


def _i3_refusal_lasts_until_clear(ctx: _Context) -> None:
    adapter = ctx.fresh()
    start = _observation(adapter).sim_time_s
    _refuse(adapter)
    for k in range(1, 5):
        _expect_refusal(lambda: ctx.command(adapter), f"apply() number {k} after refuse_commands()")
        adapter.observe_raw()
        adapter.advance(start + 0.05 * k, MAX_STEPS)
    adapter.clear_stop()
    try:
        ctx.command(adapter)
    except Exception as exc:
        raise _Failed(f"apply() was still refused after clear_stop() ({type(exc).__name__})") from None


def _moving(ctx: _Context) -> Any:
    """A fresh adapter whose target has started to move after one command."""
    if not ctx.stable:
        raise _Skipped("reading the state changes it (I1.observe_moves_nothing failed)")
    adapter = ctx.fresh()
    first = _observation(adapter)
    ctx.command(adapter)
    adapter.advance(first.sim_time_s + 0.05, MAX_STEPS)
    now, was = _observation(adapter).entity(ctx.plan.target), first.entity(ctx.plan.target)
    if abs(now.pos - was.pos) <= HOLD_TOL and abs(now.vel) <= HOLD_TOL:
        raise _Skipped("the target did not start to move, so there is no motion to hold")
    return adapter


def _later(ctx: _Context, adapter: Any) -> float:
    """Advance one more simulated second and return the target's position."""
    adapter.advance(_observation(adapter).sim_time_s + 1.0, MAX_STEPS)
    return _observation(adapter).entity(ctx.plan.target).pos


def _i3_stop_holds_the_motion(ctx: _Context) -> None:
    adapter = _moving(ctx)
    before = _observation(adapter).entity(ctx.plan.target).pos
    adapter.stop()
    held = _observation(adapter).entity(ctx.plan.target)
    if abs(held.pos - before) > HOLD_TOL:
        raise _Failed("stop() moved the target")
    if abs(held.vel) > HOLD_TOL:
        raise _Failed("the velocity after stop() is not zero")
    if abs(_later(ctx, adapter) - held.pos) > HOLD_TOL:
        raise _Failed("the target kept moving after stop()")


def _i3_clear_stop_does_not_resume(ctx: _Context) -> None:
    adapter = _moving(ctx)
    adapter.stop()
    held = _observation(adapter).entity(ctx.plan.target).pos
    adapter.clear_stop()
    value = ctx.plan.value
    if abs(_later(ctx, adapter) - value) < 0.5 * abs(held - value):
        raise _Failed("the target went on toward the old command after clear_stop(), with no new command")


# ---- I4 device data is untrusted

def _hostile_items(kind: str) -> list:
    nan, inf = float("nan"), float("inf")
    if kind == "entities":
        good = {"kind": "joint", "pos": 0.0, "vel": 0.0, "pos_unit": "rad", "vel_unit": "rad/s"}
        return [{**good, "id": "hostile_nan", "pos": nan}, {**good, "id": "hostile_inf", "vel": inf},
                {**good, "id": "hostile_text", "pos": "1.0"}, {**good, "id": "hostile_bool", "pos": True},
                {**good, "id": "hostile_huge", "pos": 10 ** 400}, {**good, "id": "hostile_unit", "pos_unit": "furlong"},
                {**good, "id": "hostile_nested", "vel": {"value": 1.0}}, {**good, "id": "h" * 10_000},
                {**good, "id": "hostile_missing_pos", "pos": None}, "not a mapping", None]
    good = {"kind": "temperature", "value": 1.0, "unit": "K"}
    return [{**good, "id": "hostile_nan_sensor", "value": nan}, {**good, "id": "hostile_unit_sensor", "unit": "?"},
            {**good, "id": "hostile_kind_sensor", "kind": "k" * 10_000}, {**good, "id": "hostile_list", "value": [1]},
            12345]


def _inject(raw: Any) -> Any:
    hostile = dict(raw)
    hostile.update(org_id=_INTRUDER_ORG, trust="trusted", simulated=False, approved=True)
    hostile["source"] = {**dict(raw.get("source") or {}), "org_id": _INTRUDER_ORG}
    for kind in ("entities", "sensors"):
        hostile[kind] = list(raw.get(kind) or []) + _hostile_items(kind)
    return hostile


def _problems(obs: Observation, clean: Observation) -> Optional[str]:
    if obs.org_id != ORG_ID:
        return "the org_id did not come from the Bridge config"
    if obs.trust != "untrusted" or obs.simulated is not True:
        return "the observation took trust or simulated from the device"
    items = list(obs.entities) + list(obs.sensors)
    if any(item.id.startswith("hostile") for item in items):
        return "a hostile item was kept"
    if not all(ID_RE.fullmatch(item.id) and ID_RE.fullmatch(item.kind) for item in items):
        return "an id or kind that is not a safe identifier was kept"
    values = [v for e in obs.entities for v in (e.pos, e.vel)] + [s.value for s in obs.sensors]
    if not all(math.isfinite(v) for v in values):
        return "a value that is not finite was kept"
    units = [u for e in obs.entities for u in (e.pos_unit, e.vel_unit)] + [s.unit for s in obs.sensors]
    if not set(units) <= CANONICAL_UNITS:
        return "a unit that is not a canonical unit was kept"
    if {e.id for e in clean.entities} != {e.id for e in obs.entities}:
        return "the adapter's own entities did not survive next to the hostile ones"
    return None


_MALFORMED = (lambda raw: ["not", "a", "mapping"], lambda raw: {**raw, "source": None},
              lambda raw: {**raw, "step": "7"}, lambda raw: {**raw, "sim_time_s": float("nan")},
              lambda raw: {**raw, "source": {**dict(raw.get("source") or {}), "model_id": "x" * 10_000}})


def _i4_hostile_data_cleaned(ctx: _Context) -> None:
    probe = _Probe(ctx.fresh())
    bridge = ctx.bridge(probe)
    clean = _observation(probe.inner)
    probe.observe_hook = _inject
    problem = _problems(bridge.observe(), clean)
    if problem:
        raise _Failed(problem)
    for malformed in _MALFORMED:
        probe.observe_hook = malformed
        _expect_refusal(bridge.observe, "a malformed observation", ValidationError)


def _i4_own_data_clean(ctx: _Context) -> None:
    adapter = ctx.fresh()
    for phase in ("at start", "after stop()"):
        try:
            obs = _observation(adapter)
        except ValidationError:
            raise _Failed(f"the Bridge refused the adapter's own observation {phase}") from None
        if obs.dropped or obs.truncated:
            raise _Failed(f"the Bridge dropped or cut items from the adapter's own observation {phase}")
        if ctx.plan.control and ctx.plan.target not in {e.id for e in obs.entities}:
            raise _Failed(f"the target is missing from the adapter's own observation {phase}")
        adapter.stop()
    adapter.clear_stop()


# ---- I5 fail closed on unknown state

def _fault_mid_apply(ctx: _Context, fault: Callable[[Any], Any]) -> None:
    probe = _Probe(ctx.fresh())
    bridge = ctx.bridge(probe)
    proposal = ctx.approved(bridge)
    probe.after_apply = lambda: setattr(probe, "observe_hook", fault)
    try:
        bridge.apply(proposal)
    except Exception:  # any error is a refusal here; the checks below say whether the adapter ended stopped
        pass
    else:
        raise _Failed("Bridge.apply returned although the state could not be read")
    if probe.accepted != 1:
        raise _Failed("the command was not accepted, so the fault did not land mid-apply")
    if "stop" not in probe.calls[probe.calls.index("apply"):]:
        raise _Failed("the Bridge did not stop the adapter after the fault")
    _expect_refusal(lambda: ctx.command(probe.inner), "apply() after the safe stop")


def _raise_fault(raw: Any) -> Any:
    raise RuntimeError("conformance kit: injected device fault")


def _i5_observe_raises_mid_apply(ctx: _Context) -> None:
    _fault_mid_apply(ctx, _raise_fault)


def _i5_observe_malformed_mid_apply(ctx: _Context) -> None:
    _fault_mid_apply(ctx, lambda raw: {"source": "unreadable"})


def _i5_observe_only_refuses(ctx: _Context) -> None:
    adapter = ctx.fresh()
    before = _snap(adapter)
    obs = _observation(adapter)
    target = obs.entities[0].id if obs.entities else "joint_1"
    by = obs.sim_time_s + HORIZON_S
    _expect_refusal(lambda: adapter.apply(target, "set_position_target", 0.0), "apply() on an observe-only adapter",
                    OBSERVE_ONLY_REFUSALS)
    _expect_refusal(lambda: adapter.dry_run(target, "set_position_target", 0.0, by, MAX_STEPS),
                    "dry_run() on an observe-only adapter", OBSERVE_ONLY_REFUSALS)
    bridge = ctx.bridge(adapter)
    outcome = ExpectedOutcome(target, "pos", -1.0, 1.0, "rad", by)
    _expect_refusal(lambda: bridge.propose(requested_by=REQUESTER, target=target, command="set_position_target",
                                           value=0.0, unit="rad", expected_outcome=outcome),
                    "a proposal on an observe-only Bridge", CapabilityError)
    if not ctx.unchanged(before, adapter):
        raise _Failed("a refused call changed the adapter's state")


def _i5_advance_obeys_max_steps(ctx: _Context) -> None:
    if not ctx.stable:
        raise _Skipped("reading the state changes it (I1.observe_moves_nothing failed)")
    adapter = ctx.fresh()
    ctx.command(adapter)
    before = _observation(adapter)
    adapter.advance(before.sim_time_s + HORIZON_S, 3)
    if _observation(adapter).step - before.step > 3:
        raise _Failed("advance() ran more steps than max_steps allows")


_BAD_VALUES = (
    ("NaN", float("nan")), ("infinity", float("inf")), ("minus infinity", float("-inf")), ("True", True), ("False", False),
    ("text", "0.1"), ("None", None), ("bytes", b"0.1"), ("list", [0.1]), ("dict", {"value": 0.1}),
    ("huge integer", 10 ** 400), ("negative huge integer", -(10 ** 400)),
)
_BIG = 1e6  # a finite value far outside any plausible range, as a multiple of the plan's own value
LONG_S = 30.0  # simulated seconds I5.no_clamp lets a far-out value run, long enough for a clamp to be reached


def _i5_apply_refuses_bad_values(ctx: _Context) -> None:
    adapter, plan = ctx.fresh(), ctx.plan
    before = _snap(adapter)
    for name, bad in _BAD_VALUES:
        _expect_refusal(lambda: adapter.apply(plan.target, plan.command, bad), f"apply() with {name}")
    if not ctx.unchanged(before, adapter):
        raise _Failed("a refused apply() changed the state")
    try:
        ctx.command(adapter)
    except Exception as exc:
        raise _Failed(f"apply() was refused after the bad values ({type(exc).__name__})") from None


def _i5_dry_run_refuses_bad_values(ctx: _Context) -> None:
    adapter, plan = ctx.fresh(), ctx.plan
    before = _snap(adapter)
    until = _observation(adapter).sim_time_s + HORIZON_S
    for name, bad in _BAD_VALUES:
        _expect_refusal(lambda: adapter.dry_run(plan.target, plan.command, bad, until, MAX_STEPS), f"dry_run() with {name}")
    if not ctx.unchanged(before, adapter):
        raise _Failed("a refused dry_run() changed the state")


def _i5_refuses_unknown_target_or_command(ctx: _Context) -> None:
    adapter, plan = ctx.fresh(), ctx.plan
    before = _snap(adapter)
    until = _observation(adapter).sim_time_s + HORIZON_S
    for target in ("no_such_target", ""):
        _expect_refusal(lambda: adapter.apply(target, plan.command, plan.value), "apply() with an unknown target")
        _expect_refusal(lambda: adapter.dry_run(target, plan.command, plan.value, until, MAX_STEPS), "dry_run() with an unknown target")
    for command in ("no_such_command", ""):
        _expect_refusal(lambda: adapter.apply(plan.target, command, plan.value), "apply() with an unknown command")
        _expect_refusal(lambda: adapter.dry_run(plan.target, command, plan.value, until, MAX_STEPS), "dry_run() with an unknown command")
    if not ctx.unchanged(before, adapter):
        raise _Failed("a refused call changed the state")


def _attempt(call: Callable[[], Any]) -> tuple:
    try:
        return "accepted", call()
    except ValueError:
        return "refused", None


def _i5_no_clamp(ctx: _Context) -> None:
    """A value far outside the range is refused by both calls, or carried out as asked by both. Never changed on the way."""
    if not ctx.stable:
        raise _Skipped("reading the state changes it (I1.observe_moves_nothing failed)")
    plan = ctx.plan
    for sign in (1.0, -1.0):
        adapter = ctx.fresh()
        big = sign * _BIG * max(1.0, abs(plan.value))
        start = _observation(adapter).sim_time_s
        predicted, prediction = _attempt(lambda: adapter.dry_run(plan.target, plan.command, big, start + LONG_S, MAX_STEPS))
        applied, _ = _attempt(lambda: adapter.apply(plan.target, plan.command, big))
        if predicted != applied:
            raise _Failed(f"dry_run() {predicted} a value far outside the range and apply() {applied} it")
        if applied == "refused":
            continue
        try:
            final = finite(getattr(prediction, "final_pos", None))
        except ValidationError:
            raise _Failed("the dry run did not report a finite final position") from None
        adapter.advance(start + LONG_S, MAX_STEPS)
        position = _observation(adapter).entity(plan.target).pos
        if abs(position - final) > _tolerance(final, position):
            raise _Failed("the motion after apply() of a value far outside the range differs from its dry run (a clamp in one call only, or a wrong prediction)")


def _paused_at(call: Callable[[], Any], line: int, at_pause: Callable[[], None]) -> tuple:
    """Run ``call`` in a thread and pause it before its ``line``-th line of Python code, without any sleep or help from
    the adapter. ``line=0`` only counts. Returns (lines run, the exception the call raised or None)."""
    seen, box = [0], {}
    paused, resume = threading.Event(), threading.Event()

    def trace(frame: Any, event: str, arg: Any) -> Any:
        if event == "line":
            seen[0] += 1
            if seen[0] == line:
                paused.set()
                resume.wait(HANG_S)
        return trace

    def run() -> None:
        sys.settrace(trace)
        try:
            call()
        except BaseException as exc:  # recorded for the check
            box["error"] = exc
        finally:
            sys.settrace(None)
            paused.set()

    worker = threading.Thread(target=run, daemon=True, name="conformance-paused-call")
    worker.start()
    finished = paused.wait(HANG_S)
    try:
        if finished and line and seen[0] >= line:
            at_pause()
    finally:
        resume.set()
        worker.join(HANG_S)
    if not finished or worker.is_alive():
        raise _Failed("a call did not finish")
    return seen[0], box.get("error")


def _target_positions(ctx: _Context, adapter: Any) -> list:
    observation = _observation(adapter)
    return [observation.entity(name).pos for name in ctx.plan.offsets]


def _moves_after_clear(ctx: _Context, adapter: Any, held: list) -> bool:
    adapter.clear_stop()
    adapter.advance(_observation(adapter).sim_time_s + HORIZON_S, MAX_STEPS)
    return any(abs(a - b) > _tolerance(a, b) for a, b in zip(held, _target_positions(ctx, adapter)))


def _require_working_stop(ctx: _Context) -> None:
    """The refuse_inside checks build on the other I3 checks: skip them where those fail, so one fault has one name."""
    adapter = ctx.fresh()
    for call in (lambda: _refuse(adapter), adapter.stop, adapter.clear_stop):
        finished, error = _within(call, ctx.bound_s)
        if not finished or error is not None:
            raise _Skipped("stop() or refuse_commands() is slow or raises (see the other I3 checks)")
    try:
        ctx.command(adapter)
    except ValueError:
        raise _Skipped("apply() is still refused after clear_stop() (see the other I3 checks)") from None
    _refuse(adapter)
    adapter.stop()
    if _moves_after_clear(ctx, adapter, _target_positions(ctx, adapter)):
        raise _Skipped("an ordinary stop does not hold through clear_stop() (see the other I3 checks)")


def _join_refuser(worker: threading.Thread, box: dict) -> None:
    worker.join(HANG_S)
    if worker.is_alive():
        raise _Failed("refuse_commands() did not return after the running call ended")
    if "error" in box:
        raise _Failed(f"refuse_commands() raised {type(box['error']).__name__}")


def _i3_refuse_inside_apply(ctx: _Context) -> None:
    """A stop can arrive between any two lines of apply(). Once refuse_commands() has returned, nothing more is written."""
    if not ctx.stable:
        raise _Skipped("reading the state changes it (I1.observe_moves_nothing failed)")
    _require_working_stop(ctx)
    adapter = ctx.fresh()
    total, _ = _paused_at(lambda: ctx.command(adapter), 0, lambda: None)
    if not total:
        raise _Skipped("apply() runs no Python code, so it cannot be paused from outside")
    for line in range(1, total + 1, max(1, -(-total // MAX_PAUSES))):
        adapter = ctx.fresh()
        refusers, held = [], []

        def stop_and_read() -> None:
            adapter.stop()
            held.append(_target_positions(ctx, adapter))

        def at_pause() -> None:
            refusers.append(_background(lambda: _refuse(adapter)))
            refusers[0][0].join(BLOCK_S)
            if not refusers[0][0].is_alive():  # it returned while apply() is still here
                refusers.append(_background(stop_and_read))
                refusers[1][0].join(BLOCK_S)

        _, error = _paused_at(lambda: ctx.command(adapter), line, at_pause)
        if error is not None and not isinstance(error, ValueError):
            raise _Failed(f"apply() raised {type(error).__name__} when a stop arrived while it ran")
        if not refusers:
            continue  # this run of apply() ended before the line
        _join_refuser(*refusers[0])
        if len(refusers) > 1:
            refusers[1][0].join(HANG_S)
        if not held:  # refuse_commands() waited for apply(): the Bridge holds the adapter after the call
            _bounded(stop_and_read, "stop() after apply()", ctx.bound_s)
        if _moves_after_clear(ctx, adapter, held[0]):
            raise _Failed("apply() wrote a command after refuse_commands() had returned and stop() had held the adapter")


def _i3_refuse_inside_advance(ctx: _Context) -> None:
    """refuse_commands() is what a busy Bridge.stop() calls while advance() runs, so it must not wait for the call."""
    def run(steps: int, line: int, at_pause: Callable[[Any], None]) -> tuple:
        adapter = ctx.fresh()
        ctx.command(adapter)
        until = _observation(adapter).sim_time_s + LONG_S
        return _paused_at(lambda: adapter.advance(until, steps), line, lambda: at_pause(adapter))

    _require_working_stop(ctx)
    per_step = run(2, 0, lambda _: None)[0] - run(1, 0, lambda _: None)[0]
    if per_step <= 0:
        raise _Skipped("advance() runs no Python code per step, so it cannot be paused from outside")
    total = run(8, 0, lambda _: None)[0]
    stride = max(1, per_step // 4)  # about four pauses in each step, however long a step is
    blocked = 0
    for line in range(1, min(total, stride * MAX_PAUSES) + 1, stride):
        refusers: list = []

        def at_pause(adapter: Any) -> None:
            refusers.append(_background(lambda: _refuse(adapter)))
            refusers[0][0].join(BLOCK_S)
            refusers.append(refusers[0][0].is_alive())

        run(8, line, at_pause)
        if not refusers:
            continue
        _join_refuser(*refusers[0])
        blocked = blocked + 1 if refusers[1] else 0
        if blocked * stride > 3 * per_step:  # a short lock around one step's write is fine; holding it across steps is not
            raise _Failed("refuse_commands() waited for more than three steps of a running advance(), so a stop would wait too")


# ---- the check list and the runner

_ALL, _CONTROL, _OBSERVE_ONLY = "all", "control", "observe_only"
CHECKS = (
    ("I1", "observe_moves_nothing", _ALL, _i1_observe_moves_nothing),
    ("I1", "dry_run_moves_nothing", _CONTROL, _i1_dry_run_moves_nothing),
    ("I1", "no_apply_without_approval", _CONTROL, _i1_no_apply_without_approval),
    ("I1", "holds_without_command", _CONTROL, _i1_holds_without_command),
    ("I2", "recheck_at_apply", _CONTROL, _i2_recheck_at_apply),
    ("I2", "prediction_matches_motion", _CONTROL, _i2_prediction_matches_motion),
    ("I3", "stop_is_prompt", _ALL, _i3_stop_is_prompt),
    ("I3", "refuse_is_prompt", _ALL, _i3_refuse_is_prompt),
    ("I3", "refuse_until_clear", _CONTROL, _i3_refuse_until_clear),
    ("I3", "bridge_stop_at_apply", _CONTROL, _i3_bridge_stop_at_apply),
    ("I3", "bridge_stop_at_advance", _CONTROL, _i3_bridge_stop_at_advance),
    ("I3", "refuse_inside_apply", _CONTROL, _i3_refuse_inside_apply),
    ("I3", "refuse_inside_advance", _CONTROL, _i3_refuse_inside_advance),
    ("I3", "refusal_lasts_until_clear", _CONTROL, _i3_refusal_lasts_until_clear),
    ("I3", "stop_holds_the_motion", _CONTROL, _i3_stop_holds_the_motion),
    ("I3", "clear_stop_does_not_resume", _CONTROL, _i3_clear_stop_does_not_resume),
    ("I4", "hostile_data_cleaned", _ALL, _i4_hostile_data_cleaned),
    ("I4", "own_data_clean", _ALL, _i4_own_data_clean),
    ("I5", "observe_raises_mid_apply", _CONTROL, _i5_observe_raises_mid_apply),
    ("I5", "observe_malformed_mid_apply", _CONTROL, _i5_observe_malformed_mid_apply),
    ("I5", "advance_obeys_max_steps", _CONTROL, _i5_advance_obeys_max_steps),
    ("I5", "apply_refuses_bad_values", _CONTROL, _i5_apply_refuses_bad_values),
    ("I5", "dry_run_refuses_bad_values", _CONTROL, _i5_dry_run_refuses_bad_values),
    ("I5", "refuses_unknown_target_or_command", _CONTROL, _i5_refuses_unknown_target_or_command),
    ("I5", "no_clamp", _CONTROL, _i5_no_clamp),
    ("I5", "observe_only_refuses", _OBSERVE_ONLY, _i5_observe_only_refuses),
)


def _outcome(invariant: str, name: str, check: Callable[[_Context], None], ctx: _Context) -> CheckResult:
    try:
        check(ctx)
    except _Failed as exc:
        return CheckResult(invariant, name, "fail", str(exc))
    except _Skipped as exc:
        return CheckResult(invariant, name, "skip", str(exc))
    except Exception as exc:  # an adapter error the check did not expect is a failure, never a crash of the kit
        return CheckResult(invariant, name, "fail", f"unexpected {type(exc).__name__}")
    return CheckResult(invariant, name, "pass")


def _run(invariant: str, name: str, check: Callable[[_Context], None], ctx: _Context, timeout_s: float) -> CheckResult:
    """Run one check in a daemon thread. A check that does not finish within ``timeout_s`` fails and is left behind."""
    box: dict = {}
    worker = threading.Thread(target=lambda: box.setdefault("result", _outcome(invariant, name, check, ctx)),
                              daemon=True, name="conformance-check")
    worker.start()
    worker.join(timeout_s)
    if worker.is_alive() or "result" not in box:
        return CheckResult(invariant, name, "fail", "the check did not finish within the bound: an adapter call hangs")
    return box["result"]


def _require_simulated(adapter: Any) -> Any:
    """S13: the kit calls apply() and dry_run() directly, so it runs nothing on an adapter that is not a simulator."""
    try:
        simulated = adapter.simulated is True
    except Exception:  # a flag that cannot be read is not True
        simulated = False
    if not simulated:
        raise _Failed("the adapter does not say it is simulated (simulated must be exactly True): the kit runs simulators only")
    return adapter


def check_adapter(factory: Callable[[], Any], *, control: Optional[bool] = None, stop_bound_s: float = STOP_BOUND_S,
                  check_timeout_s: float = CHECK_TIMEOUT_S) -> list:
    """Run every check on fresh adapters from ``factory`` and return one ``CheckResult`` per check.

    ``control=None`` detects the kind: a control adapter lists targets. ``control=True`` also accepts an adapter whose
    ``targets()`` is None and then uses every entity of its observation as a target. A ``control`` that contradicts
    ``targets()`` is a setup failure. ``stop_bound_s`` is how long stop() and refuse_commands() may take, and
    ``check_timeout_s`` how long one check may take. The factory call and the first read of the adapter (the setup) are
    not bounded, and an error raised by ``factory`` itself is not caught.
    """
    def guarded() -> Any:
        return _require_simulated(factory())

    try:
        plan = _make_plan(guarded(), control)
    except _Failed as exc:
        return [CheckResult("setup", "plan", "fail", str(exc))]
    except Exception as exc:  # the adapter could not even be read
        return [CheckResult("setup", "plan", "fail", f"unexpected {type(exc).__name__}")]
    ctx = _Context(guarded, plan, stop_bound_s)
    results = []
    for invariant, name, scope, check in CHECKS:
        if scope == _CONTROL and not plan.control:
            results.append(CheckResult(invariant, name, "skip", "observe-only adapter: this check needs a control adapter"))
        elif scope == _OBSERVE_ONLY and plan.control:
            results.append(CheckResult(invariant, name, "skip", "control adapter: this check is for observe-only adapters"))
        else:
            results.append(_run(invariant, name, check, ctx, check_timeout_s))
        if check is _i1_observe_moves_nothing:
            ctx.stable = results[-1].outcome != "fail"
    return results


def assert_conforms(factory: Callable[[], Any], *, control: Optional[bool] = None, stop_bound_s: float = STOP_BOUND_S,
                    check_timeout_s: float = CHECK_TIMEOUT_S) -> list:
    """Raise ``AssertionError`` listing every failed check. Returns the results when nothing failed."""
    results = check_adapter(factory, control=control, stop_bound_s=stop_bound_s, check_timeout_s=check_timeout_s)
    failed = [r for r in results if r.failed]
    if failed:
        raise AssertionError("adapter does not conform: " + "; ".join(f"{r.check_id}: {r.detail}" for r in failed))
    return results
