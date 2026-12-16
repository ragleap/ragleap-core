"""Compare two simple next-part wear estimates on the invented machine simulator."""
from __future__ import annotations

from statistics import mean

from ragleap_physical.adapters.machine_vibration import VibratingFakeMachineToolAdapter


def study(*, accel: float, burst_prob: float) -> tuple[float, float]:
    """Return age-only and vibration-assisted MAE across ten reproducible simulated runs."""
    age_errors: list[float] = []
    vibration_errors: list[float] = []
    for seed in range(10):
        adapter = VibratingFakeMachineToolAdapter(seed=seed, accel=accel, burst_prob=burst_prob)
        for step in range(1, 101):
            sensors = {sensor["id"]: sensor["value"] for sensor in adapter.observe_raw()["sensors"]}
            # Both forecasts use the same nominal age trend. The vibration model's
            # invented calibration is already known; no ground truth goes in.
            age_prediction = 0.35 * (sensors["tool_age"] + 1.0)
            vibration_prediction = max(0.0, (sensors["vibration_rms"] - 0.002) / 0.0002) + 0.35
            adapter.advance(float(step), 1)
            age_errors.append(abs(adapter.wear - age_prediction))
            vibration_errors.append(abs(adapter.wear - vibration_prediction))
    return mean(age_errors), mean(vibration_errors)


if __name__ == "__main__":
    for name, accel, burst_prob in (("accelerating wear", 0.00035, 0.004), ("near-linear wear", 0.0, 0.0)):
        age_mae, vibration_mae = study(accel=accel, burst_prob=burst_prob)
        print(f"{name}: age-only {age_mae:.3f} um; vibration {vibration_mae:.3f} um")
