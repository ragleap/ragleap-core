"""Trends and lagged correlation (#1982): published tables and examples first, then synthetic series with a known answer.

Published sources:
- OEIS A008302, "Triangle of Mahonian numbers": T(n, k) is the number of permutations of 1..n with k inversions. https://oeis.org/A008302
- Helsel and Hirsch (2002), Statistical Methods in Water Resources, USGS TWRI book 4, chapter A3. Table B8 (p. 467): one-sided p-values
  Prob[S >= x] for Kendall's S, n = 3 to 10. Section 10.1, Example 1 (pp. 267 and 273-274): Theil slope, intercept and interval.
"""
import inspect
from decimal import Decimal
from fractions import Fraction
from itertools import permutations
from math import factorial

import pytest

from core.court import trends as R


def frac(n):
    return Fraction(n["exact"])


def tail(n, x):
    """P(S >= x) for n distinct values, from the exact counts (S = pairs - 2 * inversions)."""
    counts = R._inversion_counts((1,) * n)
    pairs = n * (n - 1) // 2
    return Fraction(sum(c for i, c in enumerate(counts) if pairs - 2 * i >= x), factorial(n))


# ---------------------------------------------------------------- published: the exact distribution of S

# OEIS A008302 b-file, rows n = 1 to 5 in full and the first 15 entries of row 6.
OEIS_A008302 = {1: [1], 2: [1, 1], 3: [1, 2, 2, 1], 4: [1, 3, 5, 6, 5, 3, 1], 5: [1, 4, 9, 15, 20, 22, 20, 15, 9, 4, 1]}
OEIS_ROW_6_START = [1, 5, 14, 29, 49, 71, 90, 101, 101, 90, 71, 49, 29, 14, 5]


def test_counts_by_inversions_match_oeis_a008302():
    for n, row in OEIS_A008302.items():
        assert list(R._inversion_counts((1,) * n)) == row, n
    assert list(R._inversion_counts((1,) * 6))[:15] == OEIS_ROW_6_START


# Helsel and Hirsch (2002), Table B8, one-sided p = Prob[S >= x], as printed. "<0.0001" is kept as text.
TABLE_B8 = {
    3: {1: "0.500", 3: "0.167"},
    4: {0: "0.625", 2: "0.375", 4: "0.167", 6: "0.042"},
    5: {0: "0.592", 2: "0.408", 4: "0.242", 6: "0.117", 8: "0.042", 10: "0.0083"},
    6: {1: "0.500", 3: "0.360", 5: "0.235", 7: "0.136", 9: "0.068", 11: "0.028", 13: "0.0083", 15: "0.0014"},
    7: {1: "0.500", 3: "0.386", 5: "0.281", 7: "0.191", 9: "0.119", 11: "0.068", 13: "0.035", 15: "0.015", 17: "0.0054", 19: "0.0014",
        21: "0.0002"},
    8: {0: "0.548", 2: "0.452", 4: "0.360", 6: "0.274", 8: "0.199", 10: "0.138", 12: "0.089", 14: "0.054", 16: "0.031", 18: "0.0156",
        20: "0.0071", 22: "0.0028", 24: "0.0009", 26: "0.0002", 28: "<0.0001"},
    9: {0: "0.540", 2: "0.460", 4: "0.381", 6: "0.306", 8: "0.238", 10: "0.179", 12: "0.130", 14: "0.090", 16: "0.060", 18: "0.038",
        20: "0.022", 22: "0.0124", 24: "0.0063", 26: "0.0029", 28: "0.0012", 30: "0.0004", 32: "0.0001", 34: "<0.0001", 36: "<0.0001"},
    10: {1: "0.500", 3: "0.431", 5: "0.364", 7: "0.300", 9: "0.242", 11: "0.190", 13: "0.146", 15: "0.108", 17: "0.078", 19: "0.054",
         21: "0.036", 23: "0.023", 25: "0.0143", 27: "0.0083", 29: "0.0046", 31: "0.0023", 33: "0.0011", 35: "0.0005", 37: "0.0002",
         39: "<0.0001", 41: "<0.0001", 43: "<0.0001", 45: "<0.0001"},
}


def test_exact_tails_match_helsel_hirsch_table_b8_to_the_printed_digits():
    for n, row in TABLE_B8.items():
        for x, printed in row.items():
            exact = tail(n, x)
            if printed.startswith("<"):
                assert exact < Fraction(printed[1:]), (n, x)
            else:
                half_unit = Fraction(1, 2 * 10 ** len(printed.split(".")[1]))
                assert abs(exact - Fraction(printed)) <= half_unit, (n, x, exact)


def test_mann_kendall_on_the_helsel_hirsch_example_1_values():
    ys = ["1", "2", "3", "4", "5", "16", "7"]                 # Example 1, p. 267: S = 21 - 2 * 1 = 19
    r = R.mann_kendall(ys, alternative="greater")
    assert r["ok"] is True and r["s"] == 19 and r["pairs"] == 21 and r["tied_pairs"] == 0
    assert frac(r["p_value"]) == Fraction(7, 5040)             # Table B8, n = 7, x = 19: 0.0014
    assert r["method"] == "exact" and r["approximate"] is False and r["orders_counted"] == 5040
    assert frac(R.mann_kendall(ys)["p_value"]) == Fraction(14, 5040)
    assert frac(R.mann_kendall(ys, alternative="less")["p_value"]) == 1 - Fraction(1, 5040)      # only S = 21 is above 19


# ---------------------------------------------------------------- synthetic: ties and the corrections

def brute_force_p(values, alternative):
    """Every order of the values, counted one by one (synthetic check of the exact counts with ties)."""
    def s_of(xs):
        return sum((y > x) - (y < x) for i, x in enumerate(xs) for y in xs[i + 1:])
    observed = s_of(values)
    keep = {"greater": lambda v: v >= observed, "less": lambda v: v <= observed}.get(alternative, lambda v: abs(v) >= abs(observed))
    orders = [s_of(p) for p in permutations(values)]
    return Fraction(sum(keep(v) for v in orders), len(orders))


def test_synthetic_ties_give_the_exact_permutation_p_value():
    cases = [[1, 1, 2, 3, 3, 3, 5], [2, 2, 2, 1, 1], [0, 1, 0, 1, 0, 1, 1, 2], [4, 4, 5, 4, 6, 6]]
    for values in cases:
        for alternative in ("two-sided", "greater", "less"):
            r = R.mann_kendall(values, alternative=alternative)
            assert frac(r["p_value"]) == brute_force_p([Fraction(v) for v in values], alternative), (values, alternative)


def test_synthetic_counts_with_ties_add_up_to_the_number_of_distinct_orders():
    for groups in [(2, 3), (1, 1, 4), (2, 2, 2), (3, 5)]:
        n = sum(groups)
        expected = factorial(n)
        for m in groups:
            expected //= factorial(m)
        assert sum(R._inversion_counts(groups)) == expected


def test_synthetic_tied_pairs_are_counted_and_reported():
    r = R.mann_kendall(["1", "1", "2", "3", "3", "3", "5"])
    assert r["tied_pairs"] == 1 + 3 and r["pairs"] == 21


def test_synthetic_a_falling_series_is_found_by_less_not_greater():
    xs = [str(20 - i) for i in range(12)]
    assert frac(R.mann_kendall(xs, alternative="less")["p_value"]) == Fraction(1, factorial(12))
    assert frac(R.mann_kendall(xs, alternative="greater")["p_value"]) == 1


def test_synthetic_tests_tried_raise_the_adjusted_p_value():
    xs = ["3", "1", "4", "1", "5", "9", "2", "6", "5", "3"]
    one, many = R.mann_kendall(xs, tests_tried=1), R.mann_kendall(xs, tests_tried=7)
    assert frac(one["adjusted_p_value"]) == frac(one["p_value"])
    assert frac(many["adjusted_p_value"]) == min(1, 7 * frac(many["p_value"]))
    assert R.NOTE_TRIED in many["notes"] and R.NOTE_WHY in many["notes"] and R.NOTE_LINKED in many["notes"]


def test_mann_kendall_refusals():
    assert R.mann_kendall(["5", "5", "5"])["error"] == "no_spread"
    assert R.mann_kendall([str(i) for i in range(200)])["error"] == "too_big"
    assert R.mann_kendall(["1", "2"])["error"] == "bad_values"
    assert R.mann_kendall(["1", "2", "3"], alternative="up")["error"] == "bad_alternative"
    assert R.mann_kendall(["1", "2", "3"], tests_tried=0)["error"] == "bad_tests_tried"


# ---------------------------------------------------------------- published: Theil-Sen, Helsel and Hirsch Example 1

EXAMPLE_1_Y = ["1", "2", "3", "4", "5", "16", "7"]
EXAMPLE_1_X = [1, 2, 3, 4, 5, 6, 7]


def test_theil_sen_matches_helsel_hirsch_example_1():
    r = R.theil_sen(EXAMPLE_1_Y, EXAMPLE_1_X)
    assert r["ok"] is True and r["pairs_used"] == 21 and r["pairs_skipped"] == 0
    assert frac(r["slope"]) == 1                              # p. 267: the 11th of 21 sorted slopes
    assert frac(r["intercept"]) == 0                          # p. 267: b0 = Ymed - b1 * Xmed = 4 - 1 * 4


def test_theil_sen_interval_matches_helsel_hirsch_example_1():
    iv = R.theil_sen(EXAMPLE_1_Y, EXAMPLE_1_X)["interval"]
    assert iv["critical_s"] == 15                             # p. 273: Xu = 15 (p = 0.015)
    assert (iv["rank_low"], iv["rank_high"]) == (4, 18)       # p. 273: Rl = 4, Ru = 18
    assert (frac(iv["low"]), frac(iv["high"])) == (1, Fraction(7, 2))   # p. 274: +1 <= b1 <= +3.5
    assert frac(iv["confidence"]) == 1 - 2 * Fraction(76, 5040)         # p. 274: alpha = 2 * 0.015 = 0.03
    assert frac(iv["confidence"]) >= frac(iv["confidence_asked"])


# ---------------------------------------------------------------- synthetic: Theil-Sen

def test_synthetic_times_default_to_the_position_in_the_list():
    r = R.theil_sen(EXAMPLE_1_Y)
    assert frac(r["slope"]) == 1 and frac(r["intercept"]) == 1    # times 0..6: the median time is 3, so 4 - 1 * 3
    assert r["times"].startswith("0, 1, 2")


def test_synthetic_uneven_and_fractional_times_give_an_exact_slope():
    r = R.theil_sen(["1/3", "2/3", "4/3", "2"], times=["0", "1/2", "3/2", "5/2"])
    assert frac(r["slope"]) == Fraction(2, 3)


def test_synthetic_pairs_with_equal_times_are_skipped_and_the_interval_is_withheld():
    r = R.theil_sen(["1", "2", "5", "6"], times=["0", "0", "1", "1"])
    assert r["pairs_used"] == 4 and r["pairs_skipped"] == 2
    assert r["interval"] is None and "times are equal" in r["interval_reason"]
    assert frac(r["slope"]) == 4                              # slopes 3, 4, 4, 5


def test_synthetic_too_few_points_for_the_confidence_gives_no_interval():
    r = R.theil_sen(["1", "2", "3"], confidence="0.95")    # the smallest two-sided level with 3 points is 2 / 6
    assert r["interval"] is None and r["interval_reason"] == "too few points to reach this confidence"
    assert R.theil_sen(["1", "2", "3"], confidence="0.5")["interval"] is not None


def test_synthetic_many_points_give_the_slope_without_an_interval():
    r = R.theil_sen([str(i % 7) for i in range(300)])
    assert r["ok"] is True and r["interval"] is None and "too many points" in r["interval_reason"]


def test_synthetic_tied_values_add_a_note_to_the_interval():
    r = R.theil_sen(["1", "1", "2", "3", "5", "5", "8", "9"])
    assert r["interval"] is not None and any("tied" in note for note in r["notes"])


def test_theil_sen_refusals():
    assert R.theil_sen(["1", "2", "3"], times=["1", "2"])["error"] == "bad_times"
    assert R.theil_sen(["1", "2", "3"], times=["4", "4", "4"])["error"] == "no_spread"
    assert R.theil_sen(["1", "2", "3"], confidence="1")["error"] == "bad_confidence"
    assert R.theil_sen(["1", "2", "3"], confidence="0")["error"] == "bad_confidence"
    assert R.theil_sen([str(i) for i in range(1000)])["error"] == "too_big"
    assert R.theil_sen([1.0, 2, 3])["error"] == "bad_values"


# ---------------------------------------------------------------- synthetic: lagged correlation

LEADER = [str((i * 37 + 11) % 23) for i in range(60)]
FOLLOWER = ["0", "0", "0"] + LEADER[:-3]                     # b[t + 3] = a[t]: b follows a by 3 steps


def test_synthetic_a_known_lag_is_found_with_r_squared_exactly_one():
    r = R.lagged_correlation(LEADER, FOLLOWER, 5)
    assert r["ok"] is True and r["best_lags"] == [3] and frac(r["best_r_squared"]) == 1
    row = next(x for x in r["rows"] if x["lag"] == 3)
    assert row["pairs"] == 57 and row["sign"] == 1 and row["r"] == "1.000000000000"
    assert r["lags_tried"] == 11 and frac(r["p_value"]) == Fraction(1, 1000)


def test_synthetic_the_lag_sign_follows_the_stated_convention():
    r = R.lagged_correlation(FOLLOWER, LEADER, 5)              # swapped: a now follows b, so the best lag is -3
    assert r["best_lags"] == [-3]


def test_synthetic_pearson_r_squared_is_exact_and_r_is_cut_to_12_places():
    r = R.lagged_correlation(["1", "2", "3", "4", "5"], ["2", "4", "5", "4", "5"], 0, shuffles=99)
    row = r["rows"][0]
    assert frac(row["r_squared"]) == Fraction(3, 5) and row["sign"] == 1     # 30 / sqrt(50 * 30)
    assert row["r"] == "0.774596669241"                                       # sqrt(0.6) = 0.77459666924148...
    neg = R.lagged_correlation(["1", "2", "3", "4", "5"], ["5", "4", "3", "2", "1"], 0, shuffles=9)["rows"][0]
    assert neg["sign"] == -1 and neg["r"] == "-1.000000000000"


def test_synthetic_tied_best_lags_are_all_listed():
    a = ["0", "1"] * 4
    b = ["1", "0"] * 4
    r = R.lagged_correlation(a, b, 1, shuffles=99)
    assert r["best_lags"] == [-1, 0, 1]


def test_synthetic_a_lag_with_a_constant_part_has_no_r():
    r = R.lagged_correlation(["5", "5", "5", "5", "1", "2", "3"], ["1", "3", "2", "5", "4", "6", "7"], 3, shuffles=99)
    row = next(x for x in r["rows"] if x["lag"] == 3)
    assert row["r"] is None and row["r_squared"] is None and row["sign"] is None


def test_synthetic_unrelated_series_are_not_significant_and_the_answer_is_repeatable():
    a = [str((i * 7) % 11) for i in range(40)]
    b = [str((i * i * 5 + 3) % 13) for i in range(40)]
    r = R.lagged_correlation(a, b, 4)
    assert frac(r["p_value"]) > Fraction(1, 20)
    assert r == R.lagged_correlation(a, b, 4)
    assert r["approximate"] is True and r["seed"] == R.DEFAULT_SEED and r["shuffles"] == R.DEFAULT_SHUFFLES


def test_synthetic_tests_tried_and_the_warnings_are_in_the_result():
    r = R.lagged_correlation(LEADER, FOLLOWER, 5, tests_tried=4)
    assert frac(r["adjusted_p_value"]) == min(1, 4 * frac(r["p_value"]))
    for note in (R.NOTE_WHY, R.NOTE_TRIED, R.NOTE_SPURIOUS, R.NOTE_SHUFFLE):
        assert note in r["notes"]


def test_lagged_correlation_refusals():
    assert R.lagged_correlation(["1", "2", "3"], ["1", "2", "3", "4"], 0)["error"] == "bad_lengths"
    assert R.lagged_correlation(["1", "2", "3", "4"], ["1", "2", "3", "4"], 2)["error"] == "bad_max_lag"
    assert R.lagged_correlation(["1", "2", "3", "4"], ["1", "2", "3", "4"], -1)["error"] == "bad_max_lag"
    assert R.lagged_correlation(["1", "1", "1"], ["1", "2", "3"], 0)["error"] == "no_spread"
    assert R.lagged_correlation(LEADER, FOLLOWER, 5, shuffles=0)["error"] == "bad_shuffles"
    assert R.lagged_correlation(LEADER, FOLLOWER, 5, seed=-1)["error"] == "bad_seed"
    assert R.lagged_correlation(LEADER, FOLLOWER, 5, tests_tried=True)["error"] == "bad_tests_tried"
    assert R.lagged_correlation(["1"] * 2000, ["2"] * 2000, 0, shuffles=R.MAX_SHUFFLES)["error"] == "too_big"


def test_inputs_are_not_changed():
    a, b = list(LEADER), list(FOLLOWER)
    R.lagged_correlation(a, b, 2, shuffles=9)
    R.mann_kendall(a)
    R.theil_sen(a)
    assert a == LEADER and b == FOLLOWER


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²", [1.5, 2, 3],
       [Fraction(1, 3 ** 4000)] * 3, ["1", "2", {}], ("1", "2", None)]
VALID = {
    "mann_kendall": (["3", "1", "4", "1", "5"], "greater", 2),
    "theil_sen": (["3", "1", "4", "1", "5"], ["0", "1", "2", "3", "4"], "0.9"),
    "lagged_correlation": (["3", "1", "4", "1", "5", "9"], ["2", "7", "1", "8", "2", "8"], 1, 2, 49, 7),
}
ALLOWED = {("theil_sen", 1): (None,)}                         # times=None means "use the position in the list"


def test_public_functions_are_the_ones_fuzzed():
    public = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(R, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            if any(bad is ok for ok in ALLOWED.get((name, position), ())):
                continue
            trial = list(args)
            trial[position] = bad
            out = getattr(R, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_a_bad_element_inside_a_valid_list_never_raises(name):
    args = VALID[name]
    for position, arg in enumerate(args):
        if not isinstance(arg, list):
            continue
        for bad in BAD:
            trial = list(args)
            trial[position] = [bad] + arg[1:]
            out = getattr(R, name)(*trial)
            assert type(out) is dict and isinstance(out["ok"], bool), (name, position, bad)


# ---------------------------------------------------------------- long numbers

LONG = [f"1/{10_000_000 + i}" for i in range(800)]           # a common denominator of about 18000 bits
LONG_B = [f"1/{20_000_000 + i}" for i in range(800)]


def test_long_numbers_count_as_more_work_and_are_refused_not_slow():
    r = R.lagged_correlation(LONG, LONG_B, 0, shuffles=100)
    assert r["error"] == "too_big" and r["work"] > R.MAX_WORK
    wide = [f"1/{10_000_000 + i}" for i in range(1500)]       # a common denominator of more than 20000 bits
    assert R.lagged_correlation(wide, wide[::-1], 0, shuffles=1)["error"] == "too_big"
    assert R.theil_sen([f"1/{10 ** 18 + i}" for i in range(600)])["error"] == "too_big"


def test_a_value_too_long_to_print_is_shown_as_too_large_and_never_raises():
    r = R.lagged_correlation(LONG, LONG_B, 0, shuffles=2)
    assert r["ok"] is True and r["best_r_squared"]["exact"] == "too large to show"
    assert R.theil_sen(LONG[:300])["ok"] is True


def test_a_single_number_too_long_is_refused():
    huge = Fraction(1, 3 ** 4000)
    assert R.mann_kendall([huge, 1, 2])["error"] == "bad_values"
    assert R.theil_sen([1, 2, 3], times=[huge, 1, 2])["error"] == "bad_times"
    assert R.lagged_correlation([1, 2, 3], [huge, 1, 2], 0)["error"] == "bad_values"
