"""A deterministic, simulation-only rotary axis with a gap and torsional spring."""
from __future__ import annotations

import hashlib
import json
import math
import threading
from typing import Any, Mapping

from .base import Adapter, DryRun


MAX_BACKLASH_RAD = 1.0
MAX_STIFFNESS_NM_PER_RAD = 1_000_000_000.0
MIN_STIFFNESS_NM_PER_RAD = 1e-3
MAX_TORQUE_NM = 1_000_000.0
MAX_SPEED_RAD_S = 1_000.0
MIN_STEP_S = 1e-6
MAX_STEP_S = 1.0
MAX_ADVANCE_STEPS = 100_000
MAX_POSITION_RAD = 1_000_000.0


def _finite_number(value: Any, name: str) -> float:
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _step_count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_ADVANCE_STEPS:
        raise ValueError(f"max_steps must be an integer from 0 to {MAX_ADVANCE_STEPS}")
    return value


class FakeBacklashComplianceAxisAdapter(Adapter):
    """A motor-side angle drives an output joint through backlash and finite torsional stiffness."""

    TARGET = "joint_1"
    _max_steps_per_call = MAX_ADVANCE_STEPS

    def __init__(
        self,
        *,
        seed: int = 0,
        backlash_rad: float = 0.02,
        stiffness_nm_per_rad: float = 100.0,
        load_torque_nm: float = 1.0,
        max_torque_nm: float = 100.0,
        motor_speed_rad_s: float = 1.0,
        output_speed_rad_s: float = 1.5,
        dt_s: float = 0.01,
        position_rad: float = 0.0,
        position_min_rad: float = -math.pi,
        position_max_rad: float = math.pi,
    ) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be an integer")
        backlash = _finite_number(backlash_rad, "backlash_rad")
        stiffness = _finite_number(stiffness_nm_per_rad, "stiffness_nm_per_rad")
        load = _finite_number(load_torque_nm, "load_torque_nm")
        torque_limit = _finite_number(max_torque_nm, "max_torque_nm")
        motor_speed = _finite_number(motor_speed_rad_s, "motor_speed_rad_s")
        output_speed = _finite_number(output_speed_rad_s, "output_speed_rad_s")
        dt = _finite_number(dt_s, "dt_s")
        position = _finite_number(position_rad, "position_rad")
        lower = _finite_number(position_min_rad, "position_min_rad")
        upper = _finite_number(position_max_rad, "position_max_rad")

        if not 0.0 <= backlash <= MAX_BACKLASH_RAD:
            raise ValueError(f"backlash_rad must be from 0 to {MAX_BACKLASH_RAD:g}")
        if not MIN_STIFFNESS_NM_PER_RAD <= stiffness <= MAX_STIFFNESS_NM_PER_RAD:
            raise ValueError("stiffness_nm_per_rad is outside the supported range")
        if not 0.0 < torque_limit <= MAX_TORQUE_NM:
            raise ValueError(f"max_torque_nm must be above 0 and at most {MAX_TORQUE_NM:g}")
        if not 0.0 <= load <= torque_limit:
            raise ValueError("load_torque_nm must be from 0 to max_torque_nm")
        if not 0.0 < motor_speed <= MAX_SPEED_RAD_S:
            raise ValueError(f"motor_speed_rad_s must be above 0 and at most {MAX_SPEED_RAD_S:g}")
        if not 0.0 < output_speed <= MAX_SPEED_RAD_S:
            raise ValueError(f"output_speed_rad_s must be above 0 and at most {MAX_SPEED_RAD_S:g}")
        if not MIN_STEP_S <= dt <= MAX_STEP_S:
            raise ValueError(f"dt_s must be from {MIN_STEP_S:g} to {MAX_STEP_S:g}")
        if (
            abs(lower) > MAX_POSITION_RAD
            or abs(upper) > MAX_POSITION_RAD
            or lower >= upper
            or not lower <= position <= upper
        ):
            raise ValueError("the initial position must be within the axis travel")

        self.seed = seed
        self.backlash_rad = backlash
        self.stiffness_nm_per_rad = stiffness
        self.load_torque_nm = load
        self.max_torque_nm = torque_limit
        self.motor_speed_rad_s = motor_speed
        self.output_speed_rad_s = output_speed
        self.dt_s = dt
        self.position_min_rad, self.position_max_rad = lower, upper
        self.position = position
        self.motor_position = position
        self.velocity = 0.0
        self.target = position
        self.t = 0.0
        self.step = 0
        self.stopped = False
        self.applied: list[tuple[str, str, float]] = []
        self._command_lock, self._commands_refused = threading.RLock(), False
        model = [backlash, stiffness, load, torque_limit, motor_speed, output_speed,
                 dt, position, lower, upper]
        self._model_sha = hashlib.sha256(json.dumps(model, separators=(",", ":")).encode("utf-8")).hexdigest()

    @property
    def simulated(self) -> bool:
        return True

    def targets(self) -> list[str]:
        return [self.TARGET]

    def _spring_state(self, motor_position: float, output_position: float) -> tuple[float, float]:
        relative = motor_position - output_position
        deflection = max(0.0, abs(relative) - self.backlash_rad / 2.0)
        torque = min(self.stiffness_nm_per_rad * deflection, self.max_torque_nm)
        return deflection, torque

    def observe_raw(self) -> Mapping[str, Any]:
        deflection, torque = self._spring_state(self.motor_position, self.position)
        return {
            "source": {
                "adapter": "fake",
                "adapter_version": "0.0.1",
                "engine_version": "none",
                "model_id": "backlash_compliance_axis",
                "model_sha256": self._model_sha,
            },
            "sim_time_s": self.t,
            "step": self.step,
            "seed": self.seed,
            "entities": [{
                "id": self.TARGET,
                "kind": "joint",
                "pos": self.position,
                "vel": self.velocity,
                "pos_unit": "rad",
                "vel_unit": "rad/s",
            }],
            "sensors": [
                {"id": "motor_position", "kind": "position", "value": self.motor_position, "unit": "rad"},
                {"id": "spring_deflection", "kind": "position", "value": deflection, "unit": "rad"},
                {"id": "transmitted_torque", "kind": "torque", "value": torque, "unit": "N*m"},
            ],
        }

    def _position_target(self, target: str, command: str, value: Any) -> float:
        if target != self.TARGET or command != "set_position_target":
            raise ValueError("unsupported target or command")
        position = _finite_number(value, "value")
        if abs(position) > MAX_POSITION_RAD or not self.position_min_rad <= position <= self.position_max_rad:
            raise ValueError("target position is outside axis travel")
        return position

    @staticmethod
    def _time_target(value: Any, name: str) -> float:
        target = _finite_number(value, name)
        if target < 0.0:
            raise ValueError(f"{name} must not be negative")
        return target

    @staticmethod
    def _move_towards(current: float, target: float, max_distance: float) -> float:
        difference = target - current
        if abs(difference) <= 1e-12:
            return target
        return current + math.copysign(min(abs(difference), max_distance), difference)

    def _tick(self, motor_position: float, output_position: float, target: float) -> tuple[float, float, float, float]:
        starting_output_position = output_position
        motor_position = self._move_towards(
            motor_position, target, self.motor_speed_rad_s * self.dt_s
        )
        _, torque_before = self._spring_state(motor_position, output_position)
        if torque_before > self.load_torque_nm + 1e-12:
            relative = motor_position - output_position
            direction = math.copysign(1.0, relative)
            equilibrium = motor_position - direction * (
                self.backlash_rad / 2.0 + self.load_torque_nm / self.stiffness_nm_per_rad
            )
            output_position = self._move_towards(
                output_position, equilibrium, self.output_speed_rad_s * self.dt_s
            )
        _, torque_after = self._spring_state(motor_position, output_position)
        velocity = (output_position - starting_output_position) / self.dt_s
        return motor_position, output_position, velocity, max(torque_before, torque_after)

    def dry_run(
        self,
        target: str,
        command: str,
        value: float,
        until_sim_time_s: float,
        max_steps: int,
    ) -> DryRun:
        output_target = self._position_target(target, command, value)
        until = self._time_target(until_sim_time_s, "until_sim_time_s")
        steps = _step_count(max_steps)
        motor_position, output_position, time = self.motor_position, self.position, self.t
        _, initial_torque = self._spring_state(motor_position, output_position)
        max_velocity, max_torque = 0.0, initial_torque
        count = 0
        while time < until - 1e-9 and count < steps:
            motor_position, output_position, velocity, torque = self._tick(
                motor_position, output_position, output_target
            )
            max_velocity = max(max_velocity, abs(velocity))
            max_torque = max(max_torque, torque)
            time += self.dt_s
            count += 1
        return DryRun(output_position, max_velocity, max_torque, time >= until - 1e-9)

    def apply(self, target: str, command: str, value: float) -> None:
        with self._command_lock:  # check and write under one lock, so a stop cannot land in between (#1339)
            if self.stopped or self._commands_refused:
                raise ValueError("the adapter is stopped: clear the stop first")
            motor_target = self._position_target(target, command, value)
            self.target = motor_target
            self.applied.append((target, command, motor_target))

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        target_time = self._time_target(to_sim_time_s, "to_sim_time_s")
        steps = _step_count(max_steps)
        count = 0
        while self.t < target_time - 1e-9 and count < steps and not self.stopped:
            self.motor_position, self.position, self.velocity, _ = self._tick(
                self.motor_position, self.position, self.target
            )
            self.step += 1
            self.t = self.step * self.dt_s  # not t += dt: the sum drifts from step * dt and the Bridge reads the drift as no progress
            count += 1
        return self.t >= target_time - 1e-9

    def stop(self) -> None:
        self.stopped = True
        self.target = self.motor_position
        self.velocity = 0.0

    def refuse_commands(self) -> None:
        with self._command_lock:
            self._commands_refused = True

    def clear_stop(self) -> None:
        with self._command_lock:
            self.stopped = self._commands_refused = False
