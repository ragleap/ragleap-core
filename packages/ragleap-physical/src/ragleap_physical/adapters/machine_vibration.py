"""An optional, entirely synthetic RMS vibration observation for the fake machine."""
from __future__ import annotations

import random
from typing import Any, Mapping

from .machine import FakeMachineToolAdapter


class VibratingFakeMachineToolAdapter(FakeMachineToolAdapter):
    """The fake machine with a modeled vibration reading, not a change to its controls."""

    def observe_raw(self) -> Mapping[str, Any]:
        raw = dict(super().observe_raw())
        # Invented RMS velocity level, not a sampled waveform or real calibration.
        # Step-keyed noise is repeatable on reread and cannot change the wear RNG.
        rng = random.Random(f"vibration:{self.seed}:{self.parts}")
        level = min(0.1, max(0.0, 0.002 + 0.0002 * self.wear + rng.uniform(-0.001, 0.001)))
        raw["source"] = {**raw["source"], "model_id": "machine_tool_wear_vibration"}
        raw["sensors"] = [
            *raw["sensors"],
            {"id": "vibration_rms", "kind": "vibration", "value": level, "unit": "m/s"},
        ]
        return raw
