"""Synthetic gauge readings differ from simulated part quality, not from hardware."""
import pytest

from ragleap_physical.adapters import FakeMachineToolAdapter
from ragleap_physical.adapters.machine_gauge import GaugeFakeMachineToolAdapter


def _sensors(adapter):
    return {s["id"]: s["value"] for s in adapter.observe_raw()["sensors"]}


def test_resolution_quantizes_the_reported_reading_only():
    opts = dict(seed=7, meas_sigma=0, measure_every=1, burst_prob=0)
    baseline = FakeMachineToolAdapter(**opts)
    quantum = 0.5
    gauge = GaugeFakeMachineToolAdapter(**opts, gauge_resolution_um=quantum)
    changed = False
    for part in range(1, 31):
        assert baseline.advance(part, 1) and gauge.advance(part, 1)
        before, after = _sensors(baseline), _sensors(gauge)
        assert after.pop("measured_error") == quantum * round(before["measured_error"] / quantum)
        changed |= gauge.last_measurement != baseline.last_measurement
        before.pop("measured_error")
        assert before == after
        assert gauge.wear == baseline.wear
    assert changed


def test_signed_drift_accumulates_across_gauge_samples_and_tool_replacement():
    opts = dict(seed=7, meas_sigma=0, measure_every=5, burst_prob=0)
    baseline = FakeMachineToolAdapter(**opts)
    gauge = GaugeFakeMachineToolAdapter(**opts, gauge_drift_um_per_part=-0.125)
    for part in (5, 6, 10):
        assert baseline.advance(part, 10) and gauge.advance(part, 10)
        readings = _sensors(gauge)
        last_sample = part - int(readings["measurement_age"])
        assert readings["measured_error"] == pytest.approx(
            baseline.last_measurement - last_sample * 0.125
        )
        if part == 6:
            baseline.replace_tool()
            gauge.replace_tool()
    assert gauge.scrap == baseline.scrap


def test_repeatability_noise_changes_reading_not_the_first_part():
    opts = dict(seed=7, measure_every=1, burst_prob=0)
    noiseless = GaugeFakeMachineToolAdapter(**opts, meas_sigma=0)
    noisy = GaugeFakeMachineToolAdapter(**opts, meas_sigma=1)
    assert noiseless.advance(1, 1) and noisy.advance(1, 1)
    assert _sensors(noisy)["measured_error"] != _sensors(noiseless)["measured_error"]
    assert noisy.wear == noiseless.wear and noisy.scrap == noiseless.scrap


def test_resolution_rounds_after_calibration_drift():
    opts = dict(seed=7, meas_sigma=0, proc_sigma=0, base=0, measure_every=1, burst_prob=0)
    gauge = GaugeFakeMachineToolAdapter(**opts, gauge_resolution_um=0.5, gauge_drift_um_per_part=0.375)
    assert gauge.advance(1, 1)
    assert _sensors(gauge)["measured_error"] == 0.5
    assert gauge.scrap == 0


@pytest.mark.parametrize(("name", "value"), [
    ("gauge_resolution_um", -0.01),
    ("gauge_resolution_um", True),
    ("gauge_resolution_um", float("inf")),
    ("gauge_resolution_um", 1e308),
    ("gauge_drift_um_per_part", 1e308),
    ("gauge_drift_um_per_part", -1e308),
    ("gauge_drift_um_per_part", float("nan")),
    ("gauge_drift_um_per_part", "0.5"),
])
def test_invalid_gauge_configuration_is_rejected(name, value):
    with pytest.raises(ValueError):
        GaugeFakeMachineToolAdapter(**{name: value})


def test_zero_resolution_and_drift_preserve_existing_readings():
    baseline = FakeMachineToolAdapter(seed=7)
    explicit = GaugeFakeMachineToolAdapter(seed=7, gauge_resolution_um=0, gauge_drift_um_per_part=0)
    assert baseline.advance(100, 100) and explicit.advance(100, 100)
    assert explicit.observe_raw() == baseline.observe_raw()


def test_subnormal_grid_step_keeps_the_representable_reading():
    opts = dict(seed=7, measure_every=1, burst_prob=0)
    baseline = FakeMachineToolAdapter(**opts)
    gauge = GaugeFakeMachineToolAdapter(**opts, gauge_resolution_um=1e-320)
    assert baseline.advance(2, 2) and gauge.advance(2, 2)
    assert gauge.observe_raw() == baseline.observe_raw()


def test_maximum_synthetic_drift_remains_finite_at_multiple_samples():
    gauge = GaugeFakeMachineToolAdapter(
        measure_every=1, meas_sigma=0, proc_sigma=0, base=0, burst_prob=0,
        gauge_resolution_um=1_000_000, gauge_drift_um_per_part=-1_000_000,
    )
    assert gauge.advance(2, 2)
    assert _sensors(gauge)["measured_error"] == -2_000_000
