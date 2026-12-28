"""A deterministic, simulation-only hinged gripper with a fixed contact angle."""
from __future__ import annotations

import hashlib
import json
import math
import threading
from typing import Any, Mapping

from .base import Adapter, DryRun


MAX_POSITION_RAD = 1.0
MAX_CONTACT_STIFFNESS_N_PER_RAD = 100_000_000.0
MAX_SPEED_RAD_S = 1.0
MIN_STEP_S = 1e-6
MAX_STEP_S = 1.0
MAX_ADVANCE_STEPS = 100_000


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


class FakeGripperAdapter(Adapter):
    """One hinged-jaw opening angle; contact force is predicted, never clamped."""

    TARGET = "gripper_1"
    _max_steps_per_call = MAX_ADVANCE_STEPS

    def __init__(
        self,
        *,
        seed: int = 0,
        contact_angle_rad: float = 0.4,
        stiffness_n_per_rad: float = 100.0,
        max_speed_rad_s: float = 0.2,
        dt_s: float = 0.01,
        position_rad: float = 0.8,
        position_min_rad: float = 0.0,
        position_max_rad: float = 1.0,
    ) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be an integer")
        contact = _finite_number(contact_angle_rad, "contact_angle_rad")
        stiffness = _finite_number(stiffness_n_per_rad, "stiffness_n_per_rad")
        speed = _finite_number(max_speed_rad_s, "max_speed_rad_s")
        dt = _finite_number(dt_s, "dt_s")
        position = _finite_number(position_rad, "position_rad")
        lower = _finite_number(position_min_rad, "position_min_rad")
        upper = _finite_number(position_max_rad, "position_max_rad")
        if not 0.0 <= contact <= MAX_POSITION_RAD:
            raise ValueError(f"contact_angle_rad must be from 0 to {MAX_POSITION_RAD:g}")
        if not 0.0 < stiffness <= MAX_CONTACT_STIFFNESS_N_PER_RAD:
            raise ValueError("stiffness_n_per_rad is outside the supported range")
        if not 0.0 < speed <= MAX_SPEED_RAD_S:
            raise ValueError(f"max_speed_rad_s must be above 0 and at most {MAX_SPEED_RAD_S:g}")
        if not MIN_STEP_S <= dt <= MAX_STEP_S:
            raise ValueError(f"dt_s must be from {MIN_STEP_S:g} to {MAX_STEP_S:g}")
        if (
            lower < 0.0
            or upper > MAX_POSITION_RAD
            or lower >= upper
            or not lower <= contact <= upper
            or not lower <= position <= upper
        ):
            raise ValueError("contact angle and initial position must be within the gripper travel")

        self.seed = seed
        self.contact_angle_rad = contact
        self.stiffness_n_per_rad = stiffness
        self.max_speed_rad_s = speed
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
        model = [contact, stiffness, speed, dt, position, lower, upper]
        self._model_sha = hashlib.sha256(json.dumps(model, separators=(",", ":")).encode("utf-8")).hexdigest()

    @property
    def simulated(self) -> bool:
        return True

    def targets(self) -> list[str]:
        return [self.TARGET]

    def _contact_force(self, position: float) -> float:
        compression_rad = max(0.0, self.contact_angle_rad - position)
        return self.stiffness_n_per_rad * compression_rad

    def observe_raw(self) -> Mapping[str, Any]:
        return {
            "source": {
                "adapter": "fake",
                "adapter_version": "0.0.1",
                "engine_version": "none",
                "model_id": "hinged_gripper",
                "model_sha256": self._model_sha,
            },
            "sim_time_s": self.t,
            "step": self.step,
            "seed": self.seed,
            "entities": [{
                "id": self.TARGET,
                "kind": "gripper",
                "pos": self.position,
                "vel": self.velocity,
                "pos_unit": "rad",
                "vel_unit": "rad/s",
            }],
            "sensors": [{
                "id": "contact_force",
                "kind": "force",
                "value": self._contact_force(self.position),
                "unit": "N",
            }],
        }

    def _position_target(self, target: str, command: str, value: Any) -> float:
        if target != self.TARGET or command != "set_position_target":
            raise ValueError("unsupported target or command")
        position = _finite_number(value, "value")
        if not self.position_min_rad <= position <= self.position_max_rad:
            raise ValueError("opening-angle target is outside gripper travel")
        return position

    @staticmethod
    def _time_target(value: Any, name: str) -> float:
        target = _finite_number(value, name)
        if target < 0.0:
            raise ValueError(f"{name} must not be negative")
        return target

    def _advance_position(self, position: float, target: float) -> tuple[float, float]:
        difference = target - position
        if abs(difference) <= 1e-12:
            return target, 0.0
        distance = min(abs(difference), self.max_speed_rad_s * self.dt_s)
        velocity = math.copysign(distance / self.dt_s, difference)
        return position + velocity * self.dt_s, velocity

    def dry_run(
        self,
        target: str,
        command: str,
        value: float,
        until_sim_time_s: float,
        max_steps: int,
    ) -> DryRun:
        opening_angle = self._position_target(target, command, value)
        until = self._time_target(until_sim_time_s, "until_sim_time_s")
        steps = _step_count(max_steps)
        position, time = self.position, self.t
        max_velocity = 0.0
        max_force = self._contact_force(position)
        count = 0
        while time < until - 1e-9 and count < steps:
            position, velocity = self._advance_position(position, opening_angle)
            max_velocity = max(max_velocity, abs(velocity))
            max_force = max(max_force, self._contact_force(position))
            time += self.dt_s
            count += 1
        return DryRun(position, max_velocity, max_force, time >= until - 1e-9)

    def apply(self, target: str, command: str, value: float) -> None:
        with self._command_lock:  # check and write under one lock, so a stop cannot land in between (#1339)
            if self.stopped or self._commands_refused:
                raise ValueError("the adapter is stopped: clear the stop first")
            opening_angle = self._position_target(target, command, value)
            self.target = opening_angle
            self.applied.append((target, command, opening_angle))

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        target_time = self._time_target(to_sim_time_s, "to_sim_time_s")
        steps = _step_count(max_steps)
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
