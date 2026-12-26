"""The simulated machine tool refuses bad settings, end times and step budgets. Simulation only."""
import pytest

from ragleap_physical.adapters import FakeMachineToolAdapter

NAN, INF, HUGE = float("nan"), float("inf"), 10 ** 400
NUMBERS = ["meas_sigma", "proc_sigma", "base", "accel", "burst_prob", "tol"]


@pytest.mark.parametrize("name", NUMBERS)
@pytest.mark.parametrize("bad", [NAN, INF, -1.0, HUGE, True, "1", None], ids=["nan", "inf", "negative", "huge", "bool", "text", "none"])
def test_a_bad_number_setting_is_refused(name, bad):
    with pytest.raises(ValueError, match=name):
        FakeMachineToolAdapter(**{name: bad})


def test_a_burst_probability_above_one_is_refused():
    with pytest.raises(ValueError, match="burst_prob"):
        FakeMachineToolAdapter(burst_prob=1.5)


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, "5", None], ids=["zero", "negative", "fraction", "bool", "text", "none"])
def test_a_bad_measure_every_is_refused(bad):
    with pytest.raises(ValueError, match="measure_every"):
        FakeMachineToolAdapter(measure_every=bad)


@pytest.mark.parametrize("bad", [1.5, True, "1", None], ids=["fraction", "bool", "text", "none"])
def test_a_bad_seed_is_refused(bad):
    with pytest.raises(ValueError, match="seed"):
        FakeMachineToolAdapter(seed=bad)


@pytest.mark.parametrize("bad", [-1, True, 1.5, "3", None], ids=["negative", "bool", "fraction", "text", "none"])
def test_a_bad_step_budget_is_refused_and_nothing_changes(bad):
    adapter = FakeMachineToolAdapter()
    before = adapter.observe_raw()
    with pytest.raises(ValueError, match="max_steps"):
        adapter.advance(3.0, bad)
    with pytest.raises(ValueError, match="max_steps"):
        adapter.dry_run("tool_1", "set_tool_offset", 1.0, 3.0, bad)
    assert adapter.observe_raw() == before


@pytest.mark.parametrize("bad", [NAN, INF, -1.0, HUGE, True], ids=["nan", "inf", "negative", "huge", "bool"])
def test_a_bad_dry_run_end_time_is_refused(bad):
    with pytest.raises(ValueError, match="until_sim_time_s"):
        FakeMachineToolAdapter().dry_run("tool_1", "set_tool_offset", 1.0, bad, 10)


def test_zero_settings_and_a_very_large_budget_still_work():
    adapter = FakeMachineToolAdapter(meas_sigma=0, proc_sigma=0, base=0, accel=0, burst_prob=0, tol=0, measure_every=1)
    assert adapter.advance(3.0, 10 ** 100) is True
    assert adapter.parts == 3
