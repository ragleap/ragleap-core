"""Known-answer and correction tests for the invented part-temperature model."""
import pytest

from ragleap_physical.adapters.machine import FakeMachineToolAdapter
from ragleap_physical.adapters.thermal_machine import (
    ThermalFakeMachineToolAdapter,
    synthetic_part_expansion_um,
)


def _measurement(machine):
    return next(
        sensor["value"] for sensor in machine.observe_raw()["sensors"]
        if sensor["id"] == "measured_error"
    )


@pytest.mark.parametrize("delta_c, bias_um", [(-20, -5), (0, 0), (20, 5), (-100, -25), (100, 25)])
def test_measurement_applies_signed_bias_only_when_sampled(delta_c, bias_um):
    cold = FakeMachineToolAdapter(seed=17, measure_every=2)
    sample = ThermalFakeMachineToolAdapter(seed=17, measure_every=2, part_temperature_delta_c=delta_c)
    for step in (1, 2, 3, 4):
        assert cold.advance(step, 1) and sample.advance(step, 1)
        assert cold.scrap == sample.scrap
        assert cold.wear == sample.wear
        assert sample.measurement_age == cold.measurement_age
        expected = 0 if step == 1 else bias_um
        assert _measurement(sample) - _measurement(cold) == pytest.approx(expected)


@pytest.mark.parametrize(
    "temperature_estimate_c, expected_error_um",
    [(20, 0), (10, 2.5), (0, 5), (-20, 10)],
)
def test_correction_can_help_or_hurt_with_same_seed(temperature_estimate_c, expected_error_um):
    cold = FakeMachineToolAdapter(seed=17, measure_every=1)
    warm = ThermalFakeMachineToolAdapter(seed=17, measure_every=1, part_temperature_delta_c=20)
    assert cold.advance(1, 1) and warm.advance(1, 1)
    corrected = _measurement(warm) - synthetic_part_expansion_um(temperature_estimate_c)
    assert abs(corrected - _measurement(cold)) == pytest.approx(expected_error_um)


@pytest.mark.parametrize("invalid", [True, "20", None, float("nan"), float("inf"), -101, 101, 10**1000])
def test_out_of_scope_temperature_is_rejected_early(invalid):
    with pytest.raises(ValueError):
        ThermalFakeMachineToolAdapter(part_temperature_delta_c=invalid)



def test_bias_is_not_used_to_make_the_reference_temperature_scrap_decision():
    warm = ThermalFakeMachineToolAdapter(
        part_temperature_delta_c=20, base=0, burst_prob=0, proc_sigma=0,
        meas_sigma=0, measure_every=1, tol=1,
    )
    assert warm.advance(1, 1)
    assert _measurement(warm) == pytest.approx(5)
    assert warm.scrap == 0


def test_default_thermal_adapter_observation_matches_base():
    cold = FakeMachineToolAdapter(seed=91, measure_every=2)
    thermal = ThermalFakeMachineToolAdapter(seed=91, measure_every=2)
    for step in range(7):
        assert cold.advance(step, 1) and thermal.advance(step, 1)
        assert cold.observe_raw() == thermal.observe_raw()
