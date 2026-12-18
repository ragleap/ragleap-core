"""The optional synthetic vibration observation neither samples nor changes the wear process."""
import pytest

from ragleap_physical import Observation
from ragleap_physical.adapters import FakeMachineToolAdapter
from ragleap_physical.adapters.machine_vibration import VibratingFakeMachineToolAdapter


def _rms(adapter):
    observation = Observation.from_raw(adapter.observe_raw(), org_id="test", observation_id="sample")
    sensor, = (sensor for sensor in observation.sensors if sensor.id == "vibration_rms")
    assert (sensor.kind, sensor.unit) == ("vibration", "m/s")
    return sensor.value


def test_opt_in_sensor_survives_observation_validation():
    default = FakeMachineToolAdapter()
    assert all(sensor["id"] != "vibration_rms" for sensor in default.observe_raw()["sensors"])
    enabled = VibratingFakeMachineToolAdapter()
    assert 0.001 <= _rms(enabled) <= 0.003


def test_rms_tracks_wear_at_fixed_noise_and_saturates():
    adapter = VibratingFakeMachineToolAdapter(seed=8)
    baseline = _rms(adapter)
    adapter.wear = 20.0
    assert _rms(adapter) == pytest.approx(baseline + 0.004)
    adapter.wear = 1000.0
    assert _rms(adapter) == 0.1


def test_rereading_sensor_never_changes_the_simulated_trajectory():
    plain = FakeMachineToolAdapter(seed=43)
    enabled = VibratingFakeMachineToolAdapter(seed=43)
    for step in range(1, 81):
        assert plain.advance(float(step), 1) and enabled.advance(float(step), 1)
        assert enabled.wear == plain.wear
        assert _rms(enabled) == _rms(enabled)
        with_sensor = dict(enabled.observe_raw())
        with_sensor["sensors"] = [s for s in with_sensor["sensors"] if s["id"] != "vibration_rms"]
        source = dict(with_sensor["source"])
        assert source["model_id"] == "machine_tool_wear_vibration"
        source["model_id"] = "machine_tool_wear"
        with_sensor["source"] = source
        assert with_sensor == plain.observe_raw()
    enabled.replace_tool()
    assert 0.001 <= _rms(enabled) <= 0.003
