"""A deterministic joint model with explicit motor-side and output-side gearing."""
from __future__ import annotations

import hashlib
import json
import math
import threading
from typing import Any, Mapping

from .base import Adapter, DryRun


MAX_MOTOR_TORQUE_NM = 1_000_000.0
MAX_MOTOR_SPEED_RAD_S = 1_000.0
MAX_GEAR_RATIO = 1_000.0
MIN_STEP_S = 1e-6
MAX_STEP_S = 1.0
MAX_ADVANCE_STEPS = 100_000
MAX_POSITION_RAD = 1_000_000.0


def _finite(value: Any, name: str) -> float:
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_ADVANCE_STEPS:
        raise ValueError(f"max_steps must be an integer from 0 to {MAX_ADVANCE_STEPS}")
    return value


class FakeGearedJointAdapter(Adapter):
    """A simulation-only reduction gear; all movement and torque values are output-side."""

    TARGET = "joint_1"
    _max_steps_per_call = MAX_ADVANCE_STEPS

    def __init__(
        self,
        *,
        seed: int = 0,
        motor_torque_nm: float = 5.0,
        motor_speed_rad_s: float = 10.0,
        gear_ratio: float = 10.0,
        efficiency: float = 0.8,
        dt_s: float = 0.01,
        position_rad: float = 0.0,
        position_min_rad: float = -math.pi,
        position_max_rad: float = math.pi,
    ) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be an integer")
        torque = _finite(motor_torque_nm, "motor_torque_nm")
        speed = _finite(motor_speed_rad_s, "motor_speed_rad_s")
        ratio = _finite(gear_ratio, "gear_ratio")
        loss = _finite(efficiency, "efficiency")
        dt = _finite(dt_s, "dt_s")
        position = _finite(position_rad, "position_rad")
        lower = _finite(position_min_rad, "position_min_rad")
        upper = _finite(position_max_rad, "position_max_rad")
        if not 0.0 < torque <= MAX_MOTOR_TORQUE_NM:
            raise ValueError(f"motor_torque_nm must be above 0 and at most {MAX_MOTOR_TORQUE_NM:g}")
        if not 0.0 < speed <= MAX_MOTOR_SPEED_RAD_S:
            raise ValueError(f"motor_speed_rad_s must be above 0 and at most {MAX_MOTOR_SPEED_RAD_S:g}")
        if not 1.0 <= ratio <= MAX_GEAR_RATIO:
            raise ValueError(f"gear_ratio must be from 1 to {MAX_GEAR_RATIO:g}")
        if not 0.0 < loss < 1.0:
            raise ValueError("efficiency must be above 0 and below 1")
        if not MIN_STEP_S <= dt <= MAX_STEP_S:
            raise ValueError(f"dt_s must be from {MIN_STEP_S:g} to {MAX_STEP_S:g}")
        if (
            abs(lower) > MAX_POSITION_RAD
            or abs(upper) > MAX_POSITION_RAD
            or lower >= upper
            or not lower <= position <= upper
        ):
            raise ValueError("the initial position must be within the joint travel")

        self.seed = seed
        self.motor_torque_nm = torque
        self.motor_speed_rad_s = speed
        self.gear_ratio = ratio
        self.efficiency = loss
        self.dt_s = dt
        self.position_min_rad, self.position_max_rad = lower, upper
        self.position = position
        self.velocity = 0.0
        self.target = position
        self.t = 0.0
        self.step = 0
        self.stopped = False
        self.applied: list[tuple[str, str, float]] = []
        self._command_lock, self._commands_refused = threading.RLock(), False
        self._output_torque_nm = torque * ratio * loss
        self._output_speed_rad_s = speed / ratio
        model = [torque, speed, ratio, loss, dt, position, lower, upper]
        self._model_sha = hashlib.sha256(json.dumps(model, separators=(",", ":")).encode("utf-8")).hexdigest()

    @property
    def simulated(self) -> bool:
        return True

    def targets(self) -> list[str]:
        return [self.TARGET]

    def observe_raw(self) -> Mapping[str, Any]:
        return {
            "source": {
                "adapter": "fake",
                "adapter_version": "0.0.1",
                "engine_version": "none",
                "model_id": "geared_joint",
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
                {"id": "motor_torque_nm", "kind": "torque", "value": self.motor_torque_nm, "unit": "N*m"},
                {"id": "output_torque_capacity_nm", "kind": "torque",
                 "value": self._output_torque_nm, "unit": "N*m"},
                {"id": "motor_speed_rad_s", "kind": "speed",
                 "value": self.motor_speed_rad_s, "unit": "rad/s"},
                {"id": "output_speed_limit_rad_s", "kind": "speed",
                 "value": self._output_speed_rad_s, "unit": "rad/s"},
            ],
        }

    def _command(self, target: str, command: str, value: Any) -> float:
        if target != self.TARGET or command != "set_position_target":
            raise ValueError("unsupported target or command")
        position = _finite(value, "value")
        if abs(position) > MAX_POSITION_RAD or not self.position_min_rad <= position <= self.position_max_rad:
            raise ValueError("target position is outside joint travel")
        return position

    @staticmethod
    def _time(value: Any, name: str) -> float:
        target = _finite(value, name)
        if target < 0.0:
            raise ValueError(f"{name} must not be negative")
        return target

    def _advance_position(self, position: float, target: float) -> tuple[float, float]:
        difference = target - position
        if abs(difference) <= 1e-12:
            return target, 0.0
        distance = min(abs(difference), self._output_speed_rad_s * self.dt_s)
        velocity = math.copysign(distance / self.dt_s, difference)
        return position + velocity * self.dt_s, velocity

    def dry_run(self, target: str, command: str, value: float, until_sim_time_s: float, max_steps: int) -> DryRun:
        output_target = self._command(target, command, value)
        until = self._time(until_sim_time_s, "until_sim_time_s")
        steps = _count(max_steps)
        position, time = self.position, self.t
        max_velocity = max_output_torque = 0.0
        count = 0
        while time < until - 1e-9 and count < steps:
            position, velocity = self._advance_position(position, output_target)
            if velocity:
                max_velocity = max(max_velocity, abs(velocity))
                max_output_torque = max(max_output_torque, self._output_torque_nm)
            time += self.dt_s
            count += 1
        return DryRun(position, max_velocity, max_output_torque, time >= until - 1e-9)

    def apply(self, target: str, command: str, value: float) -> None:
        with self._command_lock:  # check and write under one lock, so a stop cannot land in between (#1339)
            if self.stopped or self._commands_refused:
                raise ValueError("the adapter is stopped: clear the stop first")
            output_target = self._command(target, command, value)
            self.target = output_target
            self.applied.append((target, command, output_target))

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        target_time = self._time(to_sim_time_s, "to_sim_time_s")
        steps = _count(max_steps)
        count = 0
        while self.t < target_time - 1e-9 and count < steps and not self.stopped:
            self.position, self.velocity = self._advance_position(self.position, self.target)
            self.step += 1
            self.t = self.step * self.dt_s  # not t += dt: the sum drifts from step * dt and the Bridge reads the drift as no progress
            count += 1
        return self.t >= target_time - 1e-9

    def stop(self) -> None:
        self.stopped = True
        self.target = self.position
        self.velocity = 0.0

    def refuse_commands(self) -> None:
        with self._command_lock:
            self._commands_refused = True

    def clear_stop(self) -> None:
        with self._command_lock:
            self.stopped = self._commands_refused = False
