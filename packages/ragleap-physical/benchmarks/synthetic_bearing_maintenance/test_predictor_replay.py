"""Check score parity through the real, observe-only upstream adapter."""
import pytest

from bearing_log import Sample, generate, make_replay, telemetry_csv
from predictors import scores
from test_bearing_replay import replay_values
from ragleap_physical.observation import Observation


@pytest.mark.parametrize("scenario", ["healthy", "wear", "load_shift", "sensor_spike", "weak_wear"])
def test_scores_match_real_replay(scenario):
    samples, _ = generate(100, scenario)
    for trend in (False, True):
        replay = make_replay(telemetry_csv(samples))
        def replay_samples():
            for sample in samples:
                assert replay.advance(sample.t_s, 1)
                obs = Observation.from_raw(replay.observe_raw(), org_id="benchmark", observation_id=f"row-{sample.t_s}")
                vibration, load = replay_values(obs)
                yield Sample(int(obs.sim_time_s), vibration, load)
        assert list(scores(replay_samples(), trend=trend)) == list(scores(samples, trend=trend))
