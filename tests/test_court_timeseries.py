"""Time series, change points and anomalies (#1982): plain code, synthetic series with a known answer."""

from fractions import Fraction

from core.court import timeseries as T

SHIFT = [str(10 + i % 3) for i in range(20)] + [str(20 + i % 3) for i in range(20)]
FLAT = [str(10 + (i * 7) % 5) for i in range(40)]


def frac(n):
    return Fraction(n["exact"])


def test_a_clear_shift_is_found_at_the_right_point():
    r = T.change_point(SHIFT)
    assert r["ok"] is True
    assert r["split"] == 20 and r["points_before"] == 20 and r["points_after"] == 20
    assert frac(r["difference"]) == 10
    assert frac(r["p_value"]) == Fraction(1, 1000)          # no shuffle beat it: the smallest value 999 shuffles can give


def test_a_series_without_a_shift_is_not_significant():
    r = T.change_point(FLAT)
    assert frac(r["p_value"]) > Fraction(1, 2)


def test_the_search_over_splits_is_counted_and_reported():
    r = T.change_point(SHIFT, min_segment=5)
    assert r["splits_tried"] == 40 - 2 * 5 + 1
    assert r["approximate"] is True and r["shuffles"] == T.DEFAULT_SHUFFLES and r["seed"] == T.DEFAULT_SEED


def test_the_same_input_gives_the_same_answer_and_the_seed_matters_only_a_little():
    assert T.change_point(FLAT) == T.change_point(FLAT)
    other = T.change_point(FLAT, seed=7)
    assert other["split"] == T.change_point(FLAT)["split"]


def test_windows_tried_and_not_reported_raise_the_p_value():
    one = T.change_point(SHIFT, tests_tried=1)
    many = T.change_point(SHIFT, tests_tried=20)
    assert frac(many["adjusted_p_value"]) == min(1, frac(one["p_value"]) * 20)
    assert frac(one["adjusted_p_value"]) == frac(one["p_value"])


def test_a_split_never_leaves_a_part_shorter_than_min_segment():
    xs = ["100"] + ["1"] * 9
    assert T.change_point(xs, min_segment=1)["split"] == 1
    assert T.change_point(xs, min_segment=3)["split"] >= 3


def test_exact_fractions_and_decimals_are_accepted():
    r = T.change_point(["1/2", "0.5", "1/2", "0.5", "3", "3", "3", "3"], min_segment=2, shuffles=99)
    assert r["split"] == 4 and frac(r["mean_before"]) == Fraction(1, 2)


def test_anomalies_flags_far_points_and_reports_the_false_alarm_rate():
    base = ["9", "10", "11", "10", "12", "8", "10", "30"]
    r = T.anomalies(["10", "11", "40"], base, threshold="3")
    assert [f["index"] for f in r["flagged"]] == [2]
    assert frac(r["base_median"]) == 10 and frac(r["base_spread"]) == 1
    assert frac(r["false_alarm_rate"]) == Fraction(1, 8)    # the same rule flags 30 inside the base itself
    assert frac(r["expected_false_alarms"]) == Fraction(3, 8)
    assert r["points_checked"] == 3


def test_anomalies_refuses_a_base_with_no_spread():
    assert T.anomalies(["1"], ["5", "5", "5", "5"])["error"] == "no_spread"


def test_compare_periods_is_exact_when_small():
    r = T.compare_periods(["1", "2", "3", "2"], ["5", "6", "7", "6"])
    assert r["method"] == "exact" and r["approximate"] is False
    assert frac(r["p_value"]) == Fraction(2, 70)
    assert frac(r["difference"]) == 4


def test_compare_periods_uses_shuffles_when_large_and_corrects_for_windows():
    base = [str(i % 5) for i in range(30)]
    period = [str(3 + i % 5) for i in range(30)]
    r = T.compare_periods(base, period, tests_tried=5, alternative="greater")
    assert r["method"] == "shuffles" and r["approximate"] is True and r["seed"] == T.DEFAULT_SEED
    assert frac(r["adjusted_p_value"]) == min(1, frac(r["p_value"]) * 5)
    assert frac(r["p_value"]) < Fraction(1, 100)
    assert frac(T.compare_periods(base, period, alternative="less")["p_value"]) > Fraction(9, 10)


def test_bad_input_is_refused_with_a_code_and_never_raises():
    assert T.change_point([1.0, 2, 3, 4])["error"] == "bad_values"         # a float is not exact
    assert T.change_point(["1", "2", "3"])["error"] == "bad_values"        # too short
    assert T.change_point("1234")["error"] == "bad_values"
    assert T.change_point(SHIFT, min_segment=0)["error"] == "bad_min_segment"
    assert T.change_point(SHIFT, min_segment=21)["error"] == "bad_min_segment"
    assert T.change_point(SHIFT, shuffles=0)["error"] == "bad_shuffles"
    assert T.change_point(SHIFT, seed=-1)["error"] == "bad_seed"
    assert T.change_point(SHIFT, tests_tried=0)["error"] == "bad_tests_tried"
    assert T.change_point(SHIFT, tests_tried=True)["error"] == "bad_tests_tried"
    assert T.change_point(["1"] * 2000, shuffles=T.MAX_SHUFFLES)["error"] == "too_big"
    assert T.anomalies(["x"], ["1", "2", "3", "4"])["error"] == "bad_values"
    assert T.anomalies(["1"], ["1", "2"])["error"] == "bad_base"
    assert T.anomalies(["1"], ["1", "2", "3", "4"], threshold="0")["error"] == "bad_threshold"
    assert T.compare_periods([], ["1"])["error"] == "bad_values"
    assert T.compare_periods(["1"], ["2"], alternative="up")["error"] == "bad_alternative"


def test_results_never_name_a_cause():
    for r in (T.change_point(SHIFT), T.anomalies(["40"], ["9", "10", "11", "10"]), T.compare_periods(["1", "2"], ["5", "6"])):
        assert T.NOTE_WHY in r["notes"]
        text = repr(r).lower()
        assert "caused by" not in text and "guilty" not in text and "fraud" not in text


def test_inputs_are_not_changed():
    given = list(SHIFT)
    T.change_point(given)
    T.compare_periods(given[:20], given[20:])
    assert given == SHIFT


def test_numbers_with_a_huge_common_denominator_are_refused_not_slow():
    xs = [f"1/{10_000_000 + i}" for i in range(1500)]
    assert T.change_point(xs, shuffles=1)["error"] == "too_big"
    assert T.compare_periods(xs[:750], xs[750:], shuffles=1)["error"] == "too_big"


def test_a_mean_too_long_to_print_is_shown_as_too_large_and_never_raises():
    xs = [f"1/{10_000_000 + i}" for i in range(900)] + ["5"] * 900       # a common denominator of 14088 bits
    r = T.change_point(xs, shuffles=1)
    assert r["ok"] is True and r["mean_before"]["exact"] == "too large to show"


def test_anomalies_does_not_ask_for_a_tests_tried_it_does_not_take():
    r = T.anomalies(["40"], ["9", "10", "11", "10"])
    assert T.NOTE_TRIED not in r["notes"]


def test_huge_int_values_are_refused_not_raised():
    huge = 10**5000
    assert T.change_point([huge, 1, 2, 3])["error"] == "bad_values"
    assert T.anomalies([huge], [1, 2, 3, 4])["error"] == "bad_values"
    assert T.compare_periods([huge, 1], [1, 2])["ok"] is False
