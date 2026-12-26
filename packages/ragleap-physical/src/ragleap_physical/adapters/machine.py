"""A simulated machine tool, standard library only: a cutting tool wears part by part.

The only thing the bridge can change is the tool offset (``set_tool_offset``, micrometres). Changing the tool itself
is a human action: ``replace_tool()`` exists for the operator side and is NOT reachable through any command.
It is a MODEL with invented numbers, not a physics engine and not a real machine. An optional
Taylor-style wear law is available only when its assumptions are supplied explicitly.

Time: one part takes one second of simulated time. Part error = wear + thermal bias - offset + scatter. Every
``measure_every`` parts the gauge reads the error with noise. A part is scrap if |error| > ``tol``. The optional thermal
bias is an invented linear term, not a physical temperature model, and is off by default.
"""
from __future__ import annotations

import math
import random
import threading
from typing import Any, Mapping

from .base import Adapter, DryRun

_SHA = "0" * 64


def _finite_value(value) -> float:
    """A command value must be a real, finite number: not a boolean, text, None, NaN or infinity."""
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("value must be a finite number")
    return float(value)


def _checked_time_target(value: float) -> float:
    """The target time of ``advance``: a finite, non-negative real number. An integer above the float range is refused here, not with an OverflowError."""
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("to_sim_time_s must be finite and not negative")
    return float(value)


def _setting(value, name: str, high: float | None = None):
    """A finite real number from zero up (to ``high`` if given). Returned unchanged, so valid settings behave as before."""
    try:
        valid = (not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
                 and value >= 0 and (high is None or value <= high))
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError(f"{name} must be a finite number from zero" + ("" if high is None else f" to {high}"))
    return value


def _whole(value, name: str, low: int | None = None) -> int:
    """An integer that is not a boolean, at least ``low`` if given."""
    if isinstance(value, bool) or not isinstance(value, int) or (low is not None and value < low):
        raise ValueError(f"{name} must be an integer" + ("" if low is None else f" of at least {low}"))
    return value


class _TaylorWearModel:
    """Opt-in Taylor tool-life curve; curve shape and wear-to-error conversion are assumptions.

    ``V``, ``C``, ``n`` and ``t_cut_min`` are required. The remaining defaults mirror
    the study notebook and are assumptions, not measured process parameters.
    """

    _REQUIRED = {"V", "C", "n", "t_cut_min"}
    _OPTIONAL_DEFAULTS = {
        "vb_limit_mm": 0.3,
        "clearance_deg": 7.0,
        "sigma": 0.25,
        "burst_prob": 0.004,
    }

    def __init__(self, config: Mapping[str, Any]) -> None:
        if not isinstance(config, Mapping):
            raise ValueError("taylor_wear must be a mapping")
        unknown = set(config) - self._REQUIRED - set(self._OPTIONAL_DEFAULTS)
        missing = self._REQUIRED - set(config)
        if unknown or missing:
            details = []
            if missing:
                details.append("missing " + ", ".join(sorted(missing)))
            if unknown:
                details.append("unknown " + ", ".join(sorted(str(key) for key in unknown)))
            raise ValueError("taylor_wear has " + " and ".join(details))

        values = dict(self._OPTIONAL_DEFAULTS)
        values.update(config)
        for name in ("V", "C", "n", "t_cut_min", "vb_limit_mm", "clearance_deg", "sigma", "burst_prob"):
            values[name] = _finite_value(values[name])
        if any(values[name] <= 0 for name in ("V", "C", "n", "t_cut_min", "vb_limit_mm")):
            raise ValueError("V, C, n, t_cut_min and vb_limit_mm must be above zero")
        if not 0 < values["clearance_deg"] <= 45:
            raise ValueError("clearance_deg must be above 0 and at most 45")
        if not 0 <= values["sigma"] < 1:
            raise ValueError("sigma must be at least 0 and below 1")
        if not 0 <= values["burst_prob"] <= 1:
            raise ValueError("burst_prob must be between 0 and 1")

        try:
            self.life_min = (values["C"] / values["V"]) ** (1.0 / values["n"])
            self.life_parts = self.life_min / values["t_cut_min"]
            self.limit_um = values["vb_limit_mm"] * math.tan(math.radians(values["clearance_deg"])) * 1000.0
        except (OverflowError, ZeroDivisionError, ValueError) as exc:
            raise ValueError("taylor_wear parameters produce an invalid tool life or wear limit") from exc
        if not all(math.isfinite(x) and x > 0 for x in (self.life_min, self.life_parts, self.limit_um)):
            raise ValueError("taylor_wear parameters produce an invalid tool life or wear limit")
        self.sigma = values["sigma"]
        self.burst_prob = values["burst_prob"]

    @staticmethod
    def shape(u: float) -> float:
        """Notebook's assumed fraction of end-of-life wear at age fraction ``u``."""
        return 0.15 * (1.0 - math.exp(-u / 0.05)) + 0.70 * u + 0.15 * u ** 4

    def increment(self, age_parts: int, rng: random.Random) -> float:
        try:
            start = self.limit_um * self.shape(age_parts / self.life_parts)
            end = self.limit_um * self.shape((age_parts + 1) / self.life_parts)
        except OverflowError as exc:
            raise ValueError("taylor_wear produced an invalid wear increment") from exc
        mean_increment = end - start
        if not math.isfinite(mean_increment) or mean_increment < 0:
            raise ValueError("taylor_wear produced an invalid wear increment")
        increment = mean_increment * rng.lognormvariate(0.0, self.sigma)
        if rng.random() < self.burst_prob:
            increment += rng.uniform(3.0, 8.0)
        if not math.isfinite(increment):
            raise ValueError("taylor_wear produced a non-finite wear increment")
        return increment


class FakeMachineToolAdapter(Adapter):
    """One tool, ``tool_1``. Observation: the offset as an entity (um) and a few sensors.

    By default it uses the original invented wear law. ``taylor_wear`` opts into the
    notebook's Taylor-style curve and requires explicit ``V``, ``C``, ``n`` and
    ``t_cut_min`` assumptions. It replaces, rather than combines with, the legacy
    ``base``, ``accel`` and ``burst_prob`` wear increments. The existing bridge
    envelope still controls offsets.
    """

    TARGET = "tool_1"

    def __init__(self, *, seed: int = 0, meas_sigma: float = 1.0, proc_sigma: float = 1.5, measure_every: int = 5,
                 base: float = 0.35, accel: float = 0.00035, burst_prob: float = 0.004, tol: float = 10.0,
                 thermal_drift_um_per_part: float = 0.0,
                 taylor_wear: Mapping[str, Any] | None = None) -> None:
        seed, measure_every = _whole(seed, "seed"), _whole(measure_every, "measure_every", 1)
        meas_sigma, proc_sigma = _setting(meas_sigma, "meas_sigma"), _setting(proc_sigma, "proc_sigma")
        base, accel, tol = _setting(base, "base"), _setting(accel, "accel"), _setting(tol, "tol")
        burst_prob = _setting(burst_prob, "burst_prob", 1)
        self._rng = random.Random(seed)
        self.seed, self.meas_sigma, self.proc_sigma, self.measure_every = seed, meas_sigma, proc_sigma, measure_every
        self.base, self.accel, self.burst_prob, self.tol = base, accel, burst_prob, tol
        self.thermal_drift_um_per_part = _finite_value(thermal_drift_um_per_part)
        self._taylor_wear = None if taylor_wear is None else _TaylorWearModel(taylor_wear)
        self.parts, self.t, self.wear, self.offset, self.tool_age, self.scrap = 0, 0.0, 0.0, 0.0, 0, 0
        self.thermal_drift_um = 0.0
        self.last_measurement, self.measurement_age, self.since_change = 0.0, 0, 1.0e6
        self.stopped = False; self.applied: list = []
        self._command_lock, self._commands_refused = threading.RLock(), False

    @property
    def simulated(self) -> bool:
        return True

    def targets(self):
        return [self.TARGET]

    def observe_raw(self) -> Mapping[str, Any]:
        return {
            "source": {"adapter": "fake", "adapter_version": "0.0.1", "engine_version": "none",
                       "model_id": "machine_tool_wear", "model_sha256": _SHA},
            "sim_time_s": self.t, "step": self.parts, "seed": self.seed,
            "entities": [{"id": self.TARGET, "kind": "offset", "pos": self.offset, "vel": 0.0,
                          "pos_unit": "um", "vel_unit": "1"}],
            "sensors": [
                {"id": "measured_error", "kind": "measurement", "value": self.last_measurement, "unit": "um"},
                {"id": "measurement_age", "kind": "count", "value": float(self.measurement_age), "unit": "1"},
                {"id": "tool_age", "kind": "count", "value": float(self.tool_age), "unit": "1"},
                {"id": "scrap_count", "kind": "count", "value": float(self.scrap), "unit": "1"},
                {"id": "since_change_s", "kind": "timer", "value": self.since_change, "unit": "s"},
            ],
        }

    def _make_part(self) -> None:
        if self._taylor_wear is None:
            rate = self.base * (1 + self.accel * self.wear ** 2) * self._rng.lognormvariate(0, 0.25)
            if self._rng.random() < self.burst_prob:
                rate += self._rng.uniform(3, 8)  # a chip or a hard spot
        else:
            rate = self._taylor_wear.increment(self.tool_age, self._rng)
        self.wear += rate
        self.thermal_drift_um += self.thermal_drift_um_per_part
        err = self.wear + self.thermal_drift_um - self.offset + self._rng.gauss(0, self.proc_sigma)
        self.parts += 1
        self.t = float(self.parts)
        self.tool_age += 1
        self.since_change += 1.0
        self.measurement_age += 1
        if abs(err) > self.tol:
            self.scrap += 1
        if self.parts % self.measure_every == 0:
            self.last_measurement = err + self._rng.gauss(0, self.meas_sigma)
            self.measurement_age = 0

    def dry_run(self, target: str, command: str, value: float, until_sim_time_s: float, max_steps: int) -> DryRun:
        if target != self.TARGET or command != "set_tool_offset":
            raise ValueError("unsupported target or command")
        value = _finite_value(value)
        _setting(until_sim_time_s, "until_sim_time_s")
        _whole(max_steps, "max_steps", 0)
        return DryRun(value, 0.0, 0.0, True, per_joint={})

    def apply(self, target: str, command: str, value: float) -> None:
        with self._command_lock:  # check and write under one lock, so a stop cannot land in between (#1339)
            if self.stopped or self._commands_refused:
                raise ValueError("the adapter is stopped: clear the stop first")
            if target != self.TARGET or command != "set_tool_offset":
                raise ValueError("unsupported target or command")
            value = _finite_value(value)  # checked before anything changes: a refused value leaves the adapter untouched
            self.offset, self.since_change = value, 0.0
            self.applied.append((target, command, value))

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        to_sim_time_s = _checked_time_target(to_sim_time_s)
        _whole(max_steps, "max_steps", 0)
        n = 0
        while self.t < to_sim_time_s - 1e-9 and n < max_steps and not self.stopped:
            self._make_part()
            n += 1
        return self.t >= to_sim_time_s - 1e-9

    def stop(self) -> None:
        self.stopped = True

    def refuse_commands(self) -> None:
        with self._command_lock:
            self._commands_refused = True

    def clear_stop(self) -> None:
        with self._command_lock:
            self.stopped = self._commands_refused = False

    def replace_tool(self) -> None:
        """Operator side (a human changes the tool). Machine thermal bias persists; this is not a bridge command."""
        self.wear, self.offset, self.tool_age, self.since_change = 0.0, 0.0, 0, 1.0e6
