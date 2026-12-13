"""Integration tests against the real upstream CSV replay implementation."""
import pytest

from bearing_log import generate, make_replay, telemetry_csv
from ragleap_physical.adapters.csv_replay import CsvError, FakeCsvReplayAdapter
from ragleap_physical.observation import Observation


# Pin the upstream replay contract here, shared with the score-parity tests.
AGE_SENSOR = "data_age_s"
AGE_UNIT = "s"
EMPTY_TARGETS = []
REFUSAL = "observe-only"


def replay_values(obs, age_s=0.0):
    assert obs.simulated and obs.trust == "untrusted"
    assert not obs.truncated and obs.dropped == 0 and not obs.entities
    sensors = {s.id: (s.value, s.unit) for s in obs.sensors}
    assert set(sensors) == {"vibration", "load", AGE_SENSOR}
    assert sensors[AGE_SENSOR] == (age_s, AGE_UNIT)
    assert sensors["vibration"][1] == "m/s" and sensors["load"][1] == "1"
    return sensors["vibration"][0], sensors["load"][0]


@pytest.mark.parametrize("scenario", ["healthy", "wear", "load_shift", "sensor_spike", "weak_wear"])
def test_every_row_replays(scenario):
    rows, _ = generate(7, scenario)
    replay = make_replay(telemetry_csv(rows))
    assert type(replay) is FakeCsvReplayAdapter
    assert replay.simulated and replay.targets() == EMPTY_TARGETS
    for i, row in enumerate(rows):
        assert replay.advance(row.t_s, 1)
        raw = replay.observe_raw()
        obs = Observation.from_raw(raw, org_id="benchmark", observation_id=f"row-{i}")
        assert obs.step == i and obs.sim_time_s == row.t_s
        assert replay_values(obs) == (row.vibration_m_s, row.load)
    assert replay.advance(7200, 1)
    end = Observation.from_raw(replay.observe_raw(), org_id="benchmark", observation_id="end")
    assert end.step == 119 and end.sim_time_s == 7200
    assert replay_values(end, age_s=60) == (rows[-1].vibration_m_s, rows[-1].load)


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
    with pytest.raises(ValueError, match=REFUSAL):
        replay.apply("vibration", "set", 0.01)
    with pytest.raises(ValueError, match=REFUSAL):
        replay.dry_run("vibration", "set", 0.01, 60, 1)
    assert replay.observe_raw() == before
