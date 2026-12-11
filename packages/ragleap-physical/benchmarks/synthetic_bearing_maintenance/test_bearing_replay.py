"""Integration tests against the real upstream CSV replay implementation."""
import pytest

from bearing_log import generate, make_replay, telemetry_csv
from ragleap_physical.adapters.csv_replay import CsvError, FakeCsvReplayAdapter
from ragleap_physical.observation import Observation


@pytest.mark.parametrize("scenario", ["healthy", "wear", "load_shift", "sensor_spike", "weak_wear"])
def test_every_row_replays(scenario):
    rows, _ = generate(7, scenario)
    replay = make_replay(telemetry_csv(rows))
    assert type(replay) is FakeCsvReplayAdapter
    assert replay.simulated and replay.targets() == []
    for i, row in enumerate(rows):
        assert replay.advance(row.t_s, 1)
        raw = replay.observe_raw()
        obs = Observation.from_raw(raw, org_id="benchmark", observation_id=f"row-{i}")
        assert obs.simulated and obs.trust == "untrusted"
        assert obs.step == i and obs.sim_time_s == row.t_s
        assert not obs.truncated and obs.dropped == 0 and not obs.entities
        assert {s.id: (s.value, s.unit) for s in obs.sensors} == {
            "vibration": (row.vibration_m_s, "m/s"), "load": (row.load, "1"), "data_age_s": (0.0, "s")}
    assert replay.advance(7200, 1)
    assert replay.observe_raw()["step"] == 119
    assert replay.observe_raw()["sensors"][-1]["value"] == 60


@pytest.mark.parametrize("column", ["wear", "maintenance", "positive"])
def test_replay_refuses_label_columns(column):
    data = f"t_s,vibration_m_s,load,{column}\n0,0.01,0.5,1\n".encode("ascii")
    with pytest.raises(CsvError, match="neither declared nor ignored"):
        make_replay(data)


def test_replay_row_cap():
    data = b"t_s,vibration_m_s,load\n" + b"".join(f"{i},0.01,0.5\n".encode("ascii") for i in range(121))
    with pytest.raises(CsvError, match="1 to 120 data rows"):
        make_replay(data)


def test_replay_has_no_command():
    rows, _ = generate(7, "wear")
    replay = make_replay(telemetry_csv(rows))
    before = replay.observe_raw()
    with pytest.raises(ValueError, match="observe-only"):
        replay.apply("vibration", "set", 0.01)
    with pytest.raises(ValueError, match="observe-only"):
        replay.dry_run("vibration", "set", 0.01, 60, 1)
    assert replay.observe_raw() == before
