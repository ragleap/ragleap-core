"""A Gymnasium-style wrapper around the simulated machine tool, for experiments only. AI-assisted, MIT.

Simulation only. It sits outside the safety layer: every action becomes a Proposal that goes through
``Bridge.propose``, ``Bridge.approve`` and ``Bridge.apply``, so the envelope and a stop still decide. A refusal
or a stop comes back to the agent as information (a penalty and ``info``), never as a way around the bridge.

Approval: the wrapper takes a required ``approver``, a named person id such as ``person:alice``, and approves
every proposal the bridge has validated in that person's name. That is the person's standing approval of the whole
experiment, given once at the start. The wrapper checks only the form of the id; it cannot know that the person
agreed. It is acceptable only in simulation: the bridge refuses any adapter whose ``simulated`` flag is not exactly
True, and the wrapper builds a bridge when it is constructed, so a non-simulated adapter is refused before any
episode starts. The Bridge itself has no standing approval; do not copy this outside simulation.

Time: one step is one gauge period (5 parts, 5 s of simulated time). The parts are made by the machine's own clock
(``adapter.advance``), the same way ``benchmarks/thermal_drift_study.py`` runs the machine. No command reaches the
adapter except through ``Bridge.apply``. The API has the shape of Gymnasium (``reset`` and ``step``), with no
dependency on it.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ragleap_physical import (
    Bridge,
    Capability,
    ConfigError,
    Envelope,
    EnvelopeViolation,
    ExpectedOutcome,
    Observation,
    SafetyStop,
)
from ragleap_physical.adapters import FakeMachineToolAdapter
from ragleap_physical.errors import ValidationError
from ragleap_physical.observation import actor

PERSON_PREFIX = "person:"
REQUESTER_ID = "agent:policy"
ORG_ID = "org_experiment"
TARGET = "tool_1"
PERIOD_PARTS = 5  # one step = one gauge reading (the adapter measures every 5 parts by default)
APPLY_PARTS = 1  # an applied change is checked one part later, inside the period
DEFAULT_HORIZON = 40  # steps per episode (200 parts)
CLOCK_BASE_S = 1000.0
OUTCOME_TOLERANCE_UM = 0.01
ERROR_SCALE_UM = 10.0  # the adapter's default scrap tolerance, used only to scale the reward
SCRAP_PENALTY = 1.0
REFUSAL_PENALTY = 0.5
ENVELOPE_CONFIG = {
    "envelope_version": 0,
    "allowed_commands": ["set_tool_offset"],
    "targets": {TARGET: {"offset_min": -60.0, "offset_max": 60.0, "step_max": 4.0, "min_gap_s": 5.0}},
    "episode": {"max_sim_time_s": 100_000, "max_steps": 1_000_000},
    "rate": {"max_commands_per_s": 5},
    "on_violation": "reject",
}


@dataclass(frozen=True)
class Box:
    """A closed interval of real numbers with a unit, like a one-dimensional ``gymnasium.spaces.Box``."""

    low: float
    high: float
    unit: str

    def contains(self, x: Any) -> bool:
        return isinstance(x, float) and self.low <= x <= self.high

    def sample(self, rng: random.Random) -> float:
        return rng.uniform(self.low, self.high)


# The action is the requested change of the tool offset, in um. The box is wider than the envelope's step_max on
# purpose: the wrapper never clamps, the envelope refuses. An action of exactly 0.0 sends no command.
ACTION_SPACE = Box(-10.0, 10.0, "um")
OBSERVATION_SPACE = {
    "offset_um": Box(-60.0, 60.0, "um"),
    "measured_error_um": Box(-math.inf, math.inf, "um"),
    "measurement_age": Box(0.0, math.inf, "1"),
    "tool_age": Box(0.0, math.inf, "1"),
    "scrap_count": Box(0.0, math.inf, "1"),
    "since_change_s": Box(0.0, math.inf, "s"),
    "sim_time_s": Box(0.0, math.inf, "s"),
}


def check_approver(approver: Any) -> str:
    """Return ``approver`` if it is a named person id (``person:alice``), the rule the operator console applies."""
    try:
        actor(approver, "approver")
    except ValidationError:
        raise ConfigError("the approver must be a named person id such as person:alice") from None
    if not approver.startswith(PERSON_PREFIX) or len(approver) == len(PERSON_PREFIX):
        raise ConfigError("the approver must be a named person id such as person:alice")
    return approver


def default_adapter(seed: int) -> FakeMachineToolAdapter:
    return FakeMachineToolAdapter(seed=seed)


class _SimClock:
    """The bridge's clock follows simulated time, so the TTL, the rate limit and the audit times are repeatable."""

    def __init__(self, adapter: FakeMachineToolAdapter) -> None:
        self._adapter = adapter

    def __call__(self) -> float:
        return CLOCK_BASE_S + float(self._adapter.t)


def _build(factory: Callable[[int], FakeMachineToolAdapter], seed: int) -> tuple[FakeMachineToolAdapter, Bridge]:
    adapter = factory(seed)
    if not isinstance(adapter, FakeMachineToolAdapter):
        raise TypeError("the adapter factory must return a FakeMachineToolAdapter")
    bridge = Bridge(adapter, Envelope(ENVELOPE_CONFIG), org_id=ORG_ID, max_capability=Capability.CONTROL,
                    clock=_SimClock(adapter))  # the Bridge refuses an adapter that is not simulated
    return adapter, bridge


def to_dict(obs: Observation) -> dict:
    """The agent's observation: only values the bridge observed."""
    sensors = {s.id: s.value for s in obs.sensors}
    return {
        "offset_um": obs.entity(TARGET).pos,
        "measured_error_um": sensors["measured_error"],
        "measurement_age": sensors["measurement_age"],
        "tool_age": sensors["tool_age"],
        "scrap_count": sensors["scrap_count"],
        "since_change_s": sensors["since_change_s"],
        "sim_time_s": obs.sim_time_s,
    }


def reward(before: dict, after: dict, refused: bool) -> float:
    """Keep the gauge reading near zero and make no scrap. Only observed values are used."""
    new_scrap = after["scrap_count"] - before["scrap_count"]
    return (-abs(after["measured_error_um"]) / ERROR_SCALE_UM - SCRAP_PENALTY * new_scrap
            - REFUSAL_PENALTY * float(refused))


class MachineToolEnv:
    """reset(seed) -> (obs, info); step(action) -> (obs, reward, terminated, truncated, info).

    ``approver`` is required and has no default: the named person whose standing approval covers every proposal of
    this run.
    """

    action_space = ACTION_SPACE
    observation_space = OBSERVATION_SPACE

    def __init__(self, *, approver: str, horizon: int = DEFAULT_HORIZON,
                 adapter_factory: Callable[[int], FakeMachineToolAdapter] = default_adapter) -> None:
        self._approver = check_approver(approver)
        if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
            raise ValueError("horizon must be a positive whole number")
        self.horizon = horizon
        self._factory = adapter_factory
        self.adapter, self.bridge = _build(adapter_factory, 0)  # refuses a non-simulated adapter now
        self._seed: int | None = None
        self._steps = 0
        self._done = True
        self._stopped = False
        self._last: dict = {}

    @property
    def approver(self) -> str:
        return self._approver

    def reset(self, seed: int | None = None) -> tuple[dict, dict]:
        if self._stopped:
            raise SafetyStop("an operator stop ended this experiment; build a new environment")
        if seed is None:
            seed = 0 if self._seed is None else self._seed + 1
        self.adapter, self.bridge = _build(self._factory, seed)
        self._seed, self._steps, self._done = seed, 0, False
        self._last = to_dict(self.bridge.observe())
        return dict(self._last), {"seed": seed, "approver": self._approver, "simulated": True}

    def step(self, action: float) -> tuple[dict, float, bool, bool, dict]:
        if self._done:
            raise RuntimeError("the episode has ended: call reset()")
        if isinstance(action, bool) or not isinstance(action, (int, float)) or not math.isfinite(action):
            raise ValueError("action must be a finite number of micrometres")
        before = self._last
        info: dict = {"refused": False, "refusal_code": None, "applied": False, "outcome_ok": None,
                      "stopped": False}
        if action != 0.0:
            self._command(before, action, info)
        # The machine's own clock makes the parts. A held machine makes none, so a stop shows as time that did not pass.
        reached = self.adapter.advance(before["sim_time_s"] + PERIOD_PARTS, PERIOD_PARTS + 1)
        info["stopped"] = info["stopped"] or not reached
        after = to_dict(self.bridge.observe())
        self._last = after
        self._steps += 1
        terminated = info["stopped"]
        truncated = not terminated and self._steps >= self.horizon
        self._done = terminated or truncated
        self._stopped = self._stopped or terminated
        info["new_scrap"] = int(after["scrap_count"] - before["scrap_count"])
        return dict(after), reward(before, after, info["refused"]), terminated, truncated, info

    def _command(self, before: dict, action: float, info: dict) -> None:
        """One proposal through the bridge. Refusals and stops become information for the agent."""
        value = before["offset_um"] + action
        outcome = ExpectedOutcome(TARGET, "pos", value - OUTCOME_TOLERANCE_UM, value + OUTCOME_TOLERANCE_UM, "um",
                                  before["sim_time_s"] + APPLY_PARTS)
        try:
            proposal = self.bridge.propose(requested_by=REQUESTER_ID, target=TARGET, command="set_tool_offset",
                                           value=value, unit="um", expected_outcome=outcome,
                                           reason="automated experiment step, simulation only")
            self.bridge.approve(proposal, self._approver)
            result = self.bridge.apply(proposal)
        except EnvelopeViolation as exc:
            info["refused"], info["refusal_code"] = True, exc.code
        except SafetyStop:
            info["stopped"] = True
        else:
            info["applied"], info["outcome_ok"] = True, result.outcome_ok
