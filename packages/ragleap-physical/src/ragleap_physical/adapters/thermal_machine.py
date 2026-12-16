"""Opt-in, invented temperature bias for the simulated machine-tool gauge."""
from __future__ import annotations

from typing import Any

from .machine import FakeMachineToolAdapter, _finite_value

# Toy-model values, not a material coefficient or operating limit.
_SYNTHETIC_EXPANSION_UM_PER_C = 0.25
_SYNTHETIC_MAX_ABS_DELTA_C = 100.0


def synthetic_part_expansion_um(temperature_delta_c: float) -> float:
    """Return invented gauge bias (µm) relative to the reference-temperature part."""
    try:
        delta_c = _finite_value(temperature_delta_c)
    except ValueError:
        raise ValueError("temperature delta must be a finite number") from None
    if abs(delta_c) > _SYNTHETIC_MAX_ABS_DELTA_C:
        raise ValueError("temperature delta must be within the synthetic range [-100, 100] °C")
    return _SYNTHETIC_EXPANSION_UM_PER_C * delta_c


class ThermalFakeMachineToolAdapter(FakeMachineToolAdapter):
    """Run the existing simulated machine, adding a fixed bias to fresh gauge readings."""

    def __init__(self, *, part_temperature_delta_c: float = 0.0, **machine_options: Any) -> None:
        self._part_expansion_um = synthetic_part_expansion_um(part_temperature_delta_c)
        super().__init__(**machine_options)

    def _make_part(self) -> None:
        super()._make_part()
        # A fresh reading has age zero. Do not alter a carried-forward reading.
        if self.measurement_age == 0 and self._part_expansion_um:
            self.last_measurement += self._part_expansion_um
