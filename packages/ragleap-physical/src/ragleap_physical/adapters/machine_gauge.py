"""Optional synthetic gauge model for the fake machine tool. No hardware."""

from __future__ import annotations

import math
from typing import Any

from .machine import FakeMachineToolAdapter, _finite_value

# A metre per part is already far beyond this micrometre-scale toy model.
_MAX_GAUGE_SETTING = 1_000_000.0


class GaugeFakeMachineToolAdapter(FakeMachineToolAdapter):
    """Add resolution and calibration drift without changing part quality."""

    def __init__(
        self,
        *,
        gauge_resolution_um: float = 0.0,
        gauge_drift_um_per_part: float = 0.0,
        **machine_options: Any,
    ) -> None:
        self.gauge_resolution_um = _finite_value(gauge_resolution_um)
        if not 0 <= self.gauge_resolution_um <= _MAX_GAUGE_SETTING:
            raise ValueError("gauge_resolution_um must be between 0 and 1000000")
        self.gauge_drift_um_per_part = _finite_value(gauge_drift_um_per_part)
        if abs(self.gauge_drift_um_per_part) > _MAX_GAUGE_SETTING:
            raise ValueError("gauge_drift_um_per_part must be between -1000000 and 1000000")
        super().__init__(**machine_options)

    def _make_part(self) -> None:
        super()._make_part()
        if self.measurement_age != 0:
            return  # the previous sample already has its gauge effects
        if self.gauge_drift_um_per_part:
            self.last_measurement += self.parts * self.gauge_drift_um_per_part
        # Treat steps at or below one floating-point spacing as no extra precision.
        if self.gauge_resolution_um > math.ulp(self.last_measurement):
            self.last_measurement = self.gauge_resolution_um * round(
                self.last_measurement / self.gauge_resolution_um
            )
