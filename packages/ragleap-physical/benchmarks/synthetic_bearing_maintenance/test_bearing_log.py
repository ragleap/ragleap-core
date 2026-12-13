"""Generator contract tests; all observations and labels are invented."""
from dataclasses import fields, replace

import pytest

from bearing_log import Evaluation, Sample, generate, telemetry_csv

SCENARIOS = ("healthy", "wear", "load_shift", "sensor_spike", "weak_wear")


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_repeatable_and_bounded(scenario):
    for seed in (0, 7, 2**32 - 1):
        rows, truth = generate(seed, scenario)
        assert generate(seed, scenario) == (rows, truth)
        assert telemetry_csv(rows) == telemetry_csv(generate(seed, scenario)[0])
        assert len(rows) == len(truth) == 120
        assert [r.t_s for r in rows] == [t.t_s for t in truth] == list(range(0, 7200, 60))
        assert all(0 <= r.vibration_m_s <= 0.1 and 0 <= r.load <= 1 for r in rows)
        assert all(0 <= t.wear <= 1 for t in truth)
        data = telemetry_csv(rows)
        lines = data.decode("ascii").splitlines()
        assert len(data) <= 5_000_000 and len(lines) == 121
        assert all(len(line) <= 4096 and len(line.split(",")) == 3 for line in lines)
        assert all(len(cell) <= 32 for line in lines for cell in line.split(","))
    assert generate(7, scenario) != generate(8, scenario)


@pytest.mark.parametrize("seed", [-1, True, 2**32, "1", 1.5])
def test_bad_seed(seed):
    with pytest.raises(ValueError, match="seed outside"):
        generate(seed, "wear")


def test_bad_scenario():
    with pytest.raises(ValueError, match="unknown scenario"):
        generate(7, "unknown")


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_truth_contract(scenario):
    _, truth = generate(7, scenario)
    if scenario in ("wear", "weak_wear"):
        assert truth[94].wear >= 0.65
        assert truth[95].wear == 0 and truth[95].maintenance
        assert sum(t.maintenance for t in truth) == 1
        assert any(t.positive for t in truth)
    else:
        assert all(t.wear == 0 and not t.maintenance for t in truth)
    assert all(t.wear == 0 for t in truth[95:])
    assert all(t.positive is None for t in truth[115:])
    for i in range(115):
        assert truth[i].positive is any(t.wear >= 0.65 for t in truth[i:i + 6])


def test_scenario_disturbances():
    healthy, _ = generate(7, "healthy")
    shifted, _ = generate(7, "load_shift")
    spike, _ = generate(7, "sensor_spike")
    wear, _ = generate(7, "wear")
    weak, _ = generate(7, "weak_wear")
    assert shifted[:45] == healthy[:45] and shifted[95:] == healthy[95:]
    assert shifted[45].load > healthy[45].load
    assert [i for i in range(120) if spike[i] != healthy[i]] == [35, 70, 71]
    assert wear[94].vibration_m_s > weak[94].vibration_m_s


def test_no_label_in_telemetry():
    rows, truth = generate(7, "wear")
    assert [f.name for f in fields(Sample)] == ["t_s", "vibration_m_s", "load"]
    assert [f.name for f in fields(Evaluation)] == ["t_s", "wear", "maintenance", "positive"]
    lines = telemetry_csv(rows).decode("ascii").splitlines()
    assert lines[0] == "t_s,vibration_m_s,load"
    assert lines[1:] == [f"{r.t_s},{r.vibration_m_s:.8f},{r.load:.8f}" for r in rows]
    with pytest.raises(ValueError, match="only telemetry"):
        telemetry_csv(truth)


@pytest.mark.parametrize("rows", [(), (Sample(0, 0.01, 0.5),) * 121])
def test_row_cap(rows):
    with pytest.raises(ValueError, match="row count"):
        telemetry_csv(rows)


@pytest.mark.parametrize("t", [-1, True, 7141, 0.5, "1"])
def test_bad_time(t):
    with pytest.raises(ValueError, match="invalid time"):
        telemetry_csv((Sample(t, 0.01, 0.5),))


def test_time_order():
    with pytest.raises(ValueError, match="invalid time"):
        telemetry_csv((Sample(60, 0.01, 0.5), Sample(60, 0.01, 0.5)))


@pytest.mark.parametrize("v", [float("nan"), float("inf"), -0.001, 0.101, False, "0.01"])
def test_bad_vibration(v):
    with pytest.raises(ValueError, match="invalid vibration"):
        telemetry_csv((Sample(0, v, 0.5),))


@pytest.mark.parametrize("v", [float("nan"), float("inf"), -0.01, 1.01, True, "0.5"])
def test_bad_load(v):
    with pytest.raises(ValueError, match="invalid load"):
        telemetry_csv((Sample(0, 0.01, v),))


def test_boundaries_inclusive():
    assert telemetry_csv((Sample(0, 0, 0), Sample(7140, 0.1, 1))) == (
        b"t_s,vibration_m_s,load\n0,0.00000000,0.00000000\n7140,0.10000000,1.00000000\n"
    )


def test_non_sequence():
    sample = Sample(0, 0.01, 0.5)
    stream = (row for row in (sample,))
    for rows in (None, 1, stream, {0: sample}, {sample}):
        with pytest.raises(ValueError, match="telemetry must be a sequence"):
            telemetry_csv(rows)
    assert next(stream) == sample  # invalid iterators are not consumed
    assert telemetry_csv([sample]) == telemetry_csv((sample,))
