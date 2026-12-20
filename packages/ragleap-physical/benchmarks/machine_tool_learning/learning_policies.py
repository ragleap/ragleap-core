"""Three fixed baseline policies for the machine-tool wrapper. No learning. AI-assisted, MIT."""
from __future__ import annotations

import random

from machine_tool_env import ACTION_SPACE

# Copied from benchmarks/thermal_drift_study.py (threshold 3 um, at most 4 um per change), not tuned here.
DEADBAND_UM = 3.0
MAX_CHANGE_UM = 4.0
GAIN = 1.0


class RandomPolicy:
    """Uniform over the whole action box. The box is wider than the envelope, so many actions are refused."""

    name = "random"

    def __init__(self, seed: int) -> None:
        self._rng = random.Random(seed)

    def __call__(self, obs: dict) -> float:
        return ACTION_SPACE.sample(self._rng)


class HoldPolicy:
    """Constant policy: never asks for a change (action 0.0 sends no command)."""

    name = "hold"

    def __init__(self, seed: int) -> None:
        del seed

    def __call__(self, obs: dict) -> float:
        return 0.0


class ProportionalPolicy:
    """Move the offset toward the fresh gauge reading, inside a deadband, at most MAX_CHANGE_UM per step."""

    name = "proportional"

    def __init__(self, seed: int) -> None:
        del seed

    def __call__(self, obs: dict) -> float:
        error = obs["measured_error_um"]
        if obs["measurement_age"] != 0 or abs(error) <= DEADBAND_UM:
            return 0.0
        return max(-MAX_CHANGE_UM, min(MAX_CHANGE_UM, GAIN * error))


POLICIES = (RandomPolicy, HoldPolicy, ProportionalPolicy)
