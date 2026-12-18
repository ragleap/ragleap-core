"""AI court mathematics: statistics (core/court/stats.py). Pure code, no database."""
import inspect
import itertools
import math
import random
from fractions import Fraction

import pytest

from core.court import stats as S


def ex(d):
    return d["exact"]


def refuses(result, code):
    return result == {"ok": False, "error": code}


# ---------------------------------------------------------------- the exact tests against known values and a second, simple implementation

def test_the_binomial_test_matches_the_textbook_values():
    assert ex(S.binomial_test(8, 10)["p_value"]) == "7/64" and ex(S.binomial_test(8, 10, alternative="greater")["p_value"]) == "7/128"
    assert ex(S.binomial_test(8, 10, alternative="less")["p_value"]) == "1013/1024" and ex(S.binomial_test(5, 10)["p_value"]) == "1"
    r = S.binomial_test(3, 20, "1/10")
    assert ex(r["expected"]) == "2" and r["successes"] == 3 and r["trials"] == 20 and r["assumptions"] and S.NOTE_P in r["notes"]


@pytest.mark.parametrize("n,k,p", [(7, 2, "1/3"), (9, 9, "2/5"), (12, 0, "1/2"), (11, 4, "3/10"), (6, 3, "1/2")])
def test_the_binomial_test_against_a_plain_enumeration(n, k, p):
    q = Fraction(p)
    pmf = [math.comb(n, i) * q ** i * (1 - q) ** (n - i) for i in range(n + 1)]
    assert Fraction(S.binomial_test(k, n, p)["p_value"]["exact"]) == sum(x for x in pmf if x <= pmf[k])
    assert Fraction(S.binomial_test(k, n, p, "greater")["p_value"]["exact"]) == sum(pmf[k:])
    assert Fraction(S.binomial_test(k, n, p, "less")["p_value"]["exact"]) == sum(pmf[:k + 1])


def test_the_binomial_test_limits_and_errors():
    assert S.binomial_test(0, 1)["ok"] and S.binomial_test(2000, 2000)["ok"] and refuses(S.binomial_test(1, 2001), "bad_trials")
    for bad in (0, -1, "x", None, 1.5, True):
        assert refuses(S.binomial_test(0, bad), "bad_trials"), bad
    for bad in (11, -1, "x", None, 0.5):
        assert refuses(S.binomial_test(bad, 10), "bad_successes"), bad
    for bad in ("2", "-1/2", "x", 0.5, None):
        assert refuses(S.binomial_test(1, 10, bad), "bad_probability"), bad
    assert refuses(S.binomial_test(1, 10, "1/2", "both"), "bad_alternative") and refuses(S.binomial_test(1, 10, "1/2", None), "bad_alternative")
    assert S.binomial_test(0, 10, "0")["ok"] and S.binomial_test(10, 10, "1")["ok"]
    assert refuses(S.binomial_test(1, 2000, "1/1" + "0" * 3), "too_big") is False                       # 10 bits * 2000 trials = 20000: allowed
    assert refuses(S.binomial_test(1, 2000, "1/" + "9" * 4), "too_big") and S.binomial_test(1, 1000, "1/" + "9" * 4)["ok"]


def test_fisher_exact_on_the_tea_tasting_table():
    assert ex(S.fisher_exact(3, 1, 1, 3)["p_value"]) == "17/35" and ex(S.fisher_exact(3, 1, 1, 3, "greater")["p_value"]) == "17/70"
    assert ex(S.fisher_exact(3, 1, 1, 3, "less")["p_value"]) == "69/70" and ex(S.fisher_exact(3, 1, 1, 3)["odds_ratio"]) == "9"
    assert S.fisher_exact(4, 0, 0, 4)["odds_ratio"] == "undefined or infinite" and S.fisher_exact(3, 1, 1, 3)["table"] == [[3, 1], [1, 3]]


@pytest.mark.parametrize("table", [(2, 5, 4, 1), (0, 6, 6, 0), (5, 5, 5, 5), (1, 9, 11, 3), (7, 0, 2, 9)])
def test_fisher_exact_against_a_plain_enumeration(table):
    a, b, c, d = table
    n, r1, c1 = a + b + c + d, a + b, a + c
    prob = lambda x: Fraction(math.comb(r1, x) * math.comb(n - r1, c1 - x), math.comb(n, c1))
    xs = [x for x in range(0, r1 + 1) if 0 <= c1 - x <= n - r1]
    assert Fraction(S.fisher_exact(*table)["p_value"]["exact"]) == sum(prob(x) for x in xs if prob(x) <= prob(a))
    assert Fraction(S.fisher_exact(*table, "greater")["p_value"]["exact"]) == sum(prob(x) for x in xs if x >= a)
    assert Fraction(S.fisher_exact(*table, "less")["p_value"]["exact"]) == sum(prob(x) for x in xs if x <= a)


def test_fisher_exact_limits_and_errors():
    assert S.fisher_exact(2500, 0, 0, 2500)["ok"] and refuses(S.fisher_exact(2500, 0, 0, 2501), "bad_counts") and refuses(S.fisher_exact(0, 0, 0, 0), "bad_counts")
    for bad in (-1, "x", None, 1.5, 5001, True):
        assert refuses(S.fisher_exact(bad, 1, 1, 1), "bad_counts"), bad
    assert refuses(S.fisher_exact(1, 1, 1, 1, "x"), "bad_alternative") and S.fisher_exact(0, 0, 0, 1)["ok"]


def test_the_permutation_test_on_the_smallest_cases_and_against_a_plain_enumeration():
    assert ex(S.permutation_test(["1", "2", "3"], ["4", "5", "6"])["p_value"]) == "1/10" and S.permutation_test(["1", "2", "3"], ["4", "5", "6"])["splits"] == 20
    assert ex(S.permutation_test(["1", "2", "3"], ["4", "5", "6"], "less")["p_value"]) == "1/20" and ex(S.permutation_test(["1", "2", "3"], ["4", "5", "6"], "greater")["p_value"]) == "1"
    assert ex(S.permutation_test(["5"], ["5"])["p_value"]) == "1"
    rng = random.Random(4)
    for _ in range(6):
        a = [rng.randint(0, 9) for _ in range(rng.randint(1, 4))]
        b = [rng.randint(0, 9) for _ in range(rng.randint(1, 4))]
        pool = a + b
        mean = lambda xs: Fraction(sum(xs), len(xs))
        obs = mean(a) - mean(b)
        diffs = []
        for chosen in itertools.combinations(range(len(pool)), len(a)):
            ga = [pool[i] for i in chosen]
            gb = [pool[i] for i in range(len(pool)) if i not in chosen]
            diffs.append(mean(ga) - mean(gb))
        r = S.permutation_test(a, b)
        assert Fraction(r["p_value"]["exact"]) == Fraction(sum(abs(x) >= abs(obs) for x in diffs), len(diffs)) and ex(r["observed_difference"]) == str(obs).replace("/", "/") and r["splits"] == len(diffs)
        assert Fraction(S.permutation_test(a, b, "greater")["p_value"]["exact"]) == Fraction(sum(x >= obs for x in diffs), len(diffs))
        assert Fraction(S.permutation_test(a, b, "less")["p_value"]["exact"]) == Fraction(sum(x <= obs for x in diffs), len(diffs))


def test_the_permutation_test_limits_and_errors():
    assert S.permutation_test(list(range(9)), list(range(9, 19)))["splits"] == 92378
    big = S.permutation_test(list(range(10)), list(range(10, 21)))
    assert big == {"ok": False, "error": "too_many_splits", "splits": math.comb(21, 10)}
    assert S.permutation_test(list(range(10)), list(range(10, 20)))["splits"] == math.comb(20, 10) == 184756 <= S.MAX_COMBINATIONS < math.comb(21, 10)
    for bad in (None, "ab", 5, [], ([], [1]), ([1], [])):
        r = S.permutation_test(*bad) if isinstance(bad, tuple) else S.permutation_test(bad, [1])
        assert refuses(r, "bad_groups"), bad
    for a, b in ((["x"], [1]), ([1], [None]), ([1.5], [1]), ([True], [1])):
        assert refuses(S.permutation_test(a, b), "bad_values"), (a, b)
    assert refuses(S.permutation_test([1], [2], "x"), "bad_alternative")


# ---------------------------------------------------------------- many comparisons

def test_the_chance_of_a_false_alarm_grows_with_the_number_of_tests():
    assert ex(S.family_wise_error("1/10", 2)["chance_of_at_least_one_false_alarm"]) == "19/100" and ex(S.family_wise_error("0.05", 1)["chance_of_at_least_one_false_alarm"]) == "1/20"
    assert S.family_wise_error("0.05", 20)["chance_of_at_least_one_false_alarm"]["decimal"] == "0.641514077591" and "count every test tried" in S.family_wise_error("0.05", 2)["notes"][0]
    assert ex(S.family_wise_error("0", 5)["chance_of_at_least_one_false_alarm"]) == "0" and ex(S.family_wise_error("1", 5)["chance_of_at_least_one_false_alarm"]) == "1"
    assert refuses(S.family_wise_error("2", 5), "bad_alpha") and refuses(S.family_wise_error("x", 5), "bad_alpha") and refuses(S.family_wise_error("0.05", 0), "bad_tests")
    assert S.family_wise_error("0.05", 1000)["ok"] and refuses(S.family_wise_error("0.05", 1001), "bad_tests") and refuses(S.family_wise_error("1/" + "9" * 20, 1000), "too_big")
    big = S.family_wise_error("1/12345", 1000)
    assert big["ok"] and big["chance_of_at_least_one_false_alarm"]["exact"] == "too large to show" and 0.07 < float(big["chance_of_at_least_one_false_alarm"]["decimal"]) < 0.08


def adjusted(ps, method, **kw):
    return [r["adjusted"]["exact"] for r in S.adjust_p_values(ps, method, **kw)["rows"]]


def test_the_three_adjustments_on_a_worked_example():
    ps = ["0.01", "0.04", "0.03"]
    assert adjusted(ps, "bonferroni") == ["3/100", "3/25", "9/100"]
    assert adjusted(ps, "holm") == ["3/100", "3/50", "3/50"]
    assert adjusted(ps, "benjamini_hochberg") == ["3/100", "1/25", "1/25"]
    r = S.adjust_p_values(ps, "holm")
    assert [x["significant"] for x in r["rows"]] == [True, False, False] and r["significant_count"] == 1 and r["tests_tried"] == 3 and r["method"] == "holm" and ex(r["alpha"]) == "1/20"
    assert S.adjust_p_values(ps, "benjamini_hochberg", alpha="0.035")["significant_count"] == 1 and S.adjust_p_values(ps, "benjamini_hochberg", alpha="0.04")["significant_count"] == 3
    assert S.adjust_p_values(ps, "holm", alpha="0.03")["significant_count"] == 1 and S.adjust_p_values(ps, "holm", alpha="0.029")["significant_count"] == 0


def test_tests_that_were_run_but_not_reported_count_against_every_finding():
    assert adjusted(["0.01"], "bonferroni", tests_tried=10) == ["1/10"] and adjusted(["0.01"], "holm", tests_tried=10) == ["1/10"] and adjusted(["0.01"], "benjamini_hochberg", tests_tried=10) == ["1/10"]
    r = S.adjust_p_values(["0.001"], "bonferroni", tests_tried=100)
    assert r["tests_tried"] == 100 and ex(r["rows"][0]["adjusted"]) == "1/10" and r["rows"][0]["significant"] is False and "run but not reported" in r["notes"][0]
    assert S.adjust_p_values(["0.001"], "bonferroni", tests_tried=1)["rows"][0]["significant"] is True


def test_adjusted_values_are_never_below_the_raw_value_never_above_one_and_ordered_for_holm():
    rng = random.Random(8)
    for _ in range(200):
        ps = ["%d/1000" % rng.randint(0, 1000) for _ in range(rng.randint(1, 8))]
        for method in S.METHODS:
            rows = S.adjust_p_values(ps, method)["rows"]
            for raw, row in zip(ps, rows):
                a = Fraction(row["adjusted"]["exact"])
                assert Fraction(raw) <= a <= 1
            if method != "bonferroni":
                order = sorted(range(len(ps)), key=lambda i: Fraction(ps[i]))
                values = [Fraction(rows[i]["adjusted"]["exact"]) for i in order]
                assert values == sorted(values)
        h, b = adjusted(ps, "holm"), adjusted(ps, "bonferroni")
        assert all(Fraction(x) <= Fraction(y) for x, y in zip(h, b))


def test_adjustment_limits_and_errors():
    assert refuses(S.adjust_p_values(["0.1"], "x"), "bad_method") and refuses(S.adjust_p_values(["0.1"], None), "bad_method")
    for bad in ([], (), None, "0.1", ["2"], ["x"], [None], ["0.1"] * 1001, [0.5]):
        assert refuses(S.adjust_p_values(bad), "bad_pvalues"), bad
    assert S.adjust_p_values(["0.1"] * 1000)["ok"] and refuses(S.adjust_p_values(["0.1"], alpha="2"), "bad_alpha")
    for bad in (0, 1, 1001, "x", 1.5, True):
        assert refuses(S.adjust_p_values(["0.1"] * 2, tests_tried=bad), "bad_tests_tried"), bad
    assert S.adjust_p_values(["0.1"] * 2, tests_tried=2)["ok"] and S.adjust_p_values(["0.1"], tests_tried=1000)["ok"]


def test_the_caliper_test_counts_just_below_and_just_above_the_threshold():
    r = S.caliper_test(["0.049"] * 8 + ["0.051"] * 2 + ["0.5", "0.9"])
    assert (r["just_below"], r["just_above"]) == (8, 2) and ex(r["p_value"]) == "7/64" and "not proof" in r["notes"][0]
    edges = S.caliper_test(["0.045", "0.0451", "0.05", "0.055", "0.0551"])
    assert (edges["just_below"], edges["just_above"]) == (2, 1)
    wide = S.caliper_test(["0.031", "0.03", "0.06", "0.07", "0.0701"], "0.05", "0.02")
    assert (wide["just_below"], wide["just_above"]) == (1, 2)
    assert refuses(S.caliper_test(["0.5"]), "no_p_values_near_the_boundary") and refuses(S.caliper_test([]), "bad_pvalues") and refuses(S.caliper_test(["2"]), "bad_pvalues")
    assert refuses(S.caliper_test(["0.05"], "x"), "bad_boundary") and refuses(S.caliper_test(["0.05"], "2"), "bad_boundary")
    for width in ("0", "-1/100", "x", "0.06", None):
        assert refuses(S.caliper_test(["0.05"], "0.05", width), "bad_width"), width
    assert S.caliper_test(["0.05"], "0.05", "0.05")["ok"] and refuses(S.caliper_test(["0.9"], "0.95", "0.06"), "bad_width") and S.caliper_test(["0.93"], "0.95", "0.05")["ok"] and refuses(S.caliper_test(["0.9"], "0.95", "0.05"), "no_p_values_near_the_boundary")


# ---------------------------------------------------------------- approximate results

def test_the_wilson_interval_matches_published_values():
    r = S.wilson_interval(8, 10)
    assert (r["low"], r["high"]) == ("0.490162471537", "0.943317848546") and ex(r["proportion"]) == "4/5" and r["confidence"] == "95%" and "approximate" in r["method"]
    z = S.wilson_interval(0, 20, "99")
    assert z["low"] == "0" and 0.17 < float(z["high"]) < 0.30
    full = S.wilson_interval(20, 20, "90")
    assert float(full["high"]) == 1.0 and float(full["low"]) > 0.8
    wide, narrow = S.wilson_interval(50, 100, "99.9"), S.wilson_interval(50, 100, "90")
    assert float(wide["low"]) < float(narrow["low"]) < float(narrow["high"]) < float(wide["high"])
    assert refuses(S.wilson_interval(1, 2, "80"), "bad_confidence") and refuses(S.wilson_interval(1, 2, 95), "bad_confidence") and refuses(S.wilson_interval(3, 2), "bad_successes")
    assert refuses(S.wilson_interval(1, 0), "bad_trials") and refuses(S.wilson_interval(-1, 2), "bad_successes") and S.wilson_interval(10 ** 9, 10 ** 9)["ok"] and refuses(S.wilson_interval(1, 10 ** 9 + 1), "bad_trials")
    assert S.Z == {"90": "1.6448536269514722", "95": "1.959963984540054", "99": "2.5758293035489004", "99.9": "3.2905267314919255"}


def test_the_risk_comparison():
    r = S.risk_comparison(20, 80, 10, 90)
    assert ex(r["risk_ratio"]) == "2" and ex(r["odds_ratio"]) == "9/4" and r["risk_ratio_interval"] == ["0.986563206732", "4.05447919880"]
    assert float(r["odds_ratio_interval"][0]) < 2.25 < float(r["odds_ratio_interval"][1]) and r["confidence"] == "95%"
    assert refuses(S.risk_comparison(0, 5, 3, 4), "zero_cell") and refuses(S.risk_comparison(1, 5, 3, 0), "zero_cell") and refuses(S.risk_comparison(1, 0, 3, 4), "zero_cell")
    for bad in (-1, "x", None, 1.5, 10 ** 9 + 1):
        assert refuses(S.risk_comparison(bad, 1, 1, 1), "bad_counts"), bad
    assert refuses(S.risk_comparison(1, 1, 1, 1, "50"), "bad_confidence") and S.risk_comparison(1, 1, 1, 1)["ok"] and ex(S.risk_comparison(1, 1, 1, 1)["risk_ratio"]) == "1"


def digits(counts):
    return [str(d) + "5" for d, c in enumerate(counts, start=1) for _ in range(c)]


def test_benford_on_conforming_and_uniform_digits():
    expected = [round(1000 * math.log10(1 + 1 / d)) for d in range(1, 10)]
    ok = S.benford_first_digit(digits(expected))
    assert ok["mad_band"] == "close conformity" and ok["numbers_used"] == sum(expected) and ok["degrees_of_freedom"] == 8 and ok["counts"] == expected and float(ok["p_value"]) > 0.9
    flat = S.benford_first_digit(digits([100] * 9))
    assert flat["mad_band"] == "nonconformity" and float(flat["p_value"]) < 1e-10 and "not proof" in flat["notes"][0]
    n = 900
    chi = sum((100 - n * math.log10(1 + 1 / d)) ** 2 / (n * math.log10(1 + 1 / d)) for d in range(1, 10))
    assert float(flat["chi_square"]) == pytest.approx(chi, rel=1e-9) and float(S.benford_first_digit(digits([100] * 9))["mean_absolute_deviation"]) > 0.015


def test_benford_reads_the_first_significant_digit_of_any_written_number():
    values = ["1234", "0.00123", "-1.9", "9.99e5", "1/3", "0", "0.0", "700", "0.8"] * 12
    r = S.benford_first_digit(values, 1)
    assert r["counts"] == [36, 0, 12, 0, 0, 0, 12, 12, 12]
    assert r["zero_values_skipped"] == 24 and r["numbers_used"] == 84
    assert [S._first_digit(Fraction(x)) for x in ("1", "9", "10", "99", "1/10", "9/100", "123456789", "1/1000000", "0")] == [1, 9, 1, 9, 1, 9, 1, 1, None]
    assert S._first_digit(Fraction(-5, 2)) == 2


def test_the_benford_bands_are_at_the_published_thresholds():
    def mad_for(first_digit_shift):
        base = [round(1000 * math.log10(1 + 1 / d)) for d in range(1, 10)]
        base[0] -= first_digit_shift
        base[8] += first_digit_shift
        return S.benford_first_digit(digits(base), 1)
    seen = {}
    for shift in (0, 20, 40, 60, 80, 120):
        r = mad_for(shift)
        seen.setdefault(r["mad_band"], []).append(float(r["mean_absolute_deviation"]))
    assert list(seen) == ["close conformity", "acceptable conformity", "marginal conformity", "nonconformity"]
    assert max(seen["close conformity"]) <= 0.006 < min(seen["acceptable conformity"]) and max(seen["acceptable conformity"]) <= 0.012 < min(seen["marginal conformity"])
    assert max(seen["marginal conformity"]) <= 0.015 < min(seen["nonconformity"])


def test_benford_limits_and_errors():
    short = S.benford_first_digit(["1"] * 99)
    assert short == {"ok": False, "error": "too_few_values", "usable": 99, "needed": 100} and S.benford_first_digit(["1"] * 100)["ok"]
    assert S.benford_first_digit(["1"] * 99 + ["0"])["error"] == "too_few_values" and S.benford_first_digit(["1"] * 5, 5)["ok"] and refuses(S.benford_first_digit(["1"], 0), "bad_min_n")
    for bad in (None, "123", [], ["1"] * 5001, 5):
        assert refuses(S.benford_first_digit(bad), "bad_values"), bad
    assert refuses(S.benford_first_digit(["x"] * 100), "bad_values") and refuses(S.benford_first_digit(["1"], "x"), "bad_min_n") and refuses(S.benford_first_digit(["1"], 5001), "bad_min_n")
    assert S.benford_first_digit(["1"] * 5000, 1)["ok"]


# ---------------------------------------------------------------- the module as a whole

def test_nothing_raises_on_random_input():
    rng = random.Random(5)
    pool = ["0", "1", "2", "1/2", "0.05", "0.5", "-1", "x", "", None, True, 0, 1, 3, 10, 0.5, "\u00b2", "9" * 30, [], {}, "1/0", Fraction(1, 3), 10 ** 20, float("inf"), "95", "holm", "two-sided", "less", "greater"]
    funcs = {n: f for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__}
    assert sorted(funcs) == ["adjust_p_values", "benford_first_digit", "binomial_test", "caliper_test", "family_wise_error", "fisher_exact", "permutation_test", "risk_comparison", "wilson_interval"]
    for _ in range(1500):
        for f in funcs.values():
            n = len([p for p in inspect.signature(f).parameters.values() if p.default is p.empty])
            args = [rng.choice(pool) if rng.random() < 0.7 else [rng.choice(pool) for _ in range(rng.randint(0, 5))] for _ in range(n)]
            r = f(*args)
            assert isinstance(r, dict) and isinstance(r["ok"], bool) and (r["ok"] or isinstance(r["error"], str))


def test_the_limits_are_the_ones_in_the_code():
    assert (S.MAX_TRIALS, S.MAX_TABLE_TOTAL, S.MAX_COMBINATIONS, S.MAX_VALUES, S.MAX_PVALUES, S.MAX_TESTS, S.MIN_BENFORD, S.PRECISION, S.MAX_BITS) == (2000, 5000, 200000, 5000, 1000, 1000, 100, 60, 20000)
    assert S.ALTERNATIVES == ("two-sided", "greater", "less") and S.METHODS == ("bonferroni", "holm", "benjamini_hochberg")


def test_the_module_is_plain_code():
    src = inspect.getsource(S)
    for word in ("requests", "urllib", "socket", "subprocess", "import random", "float(", "ev" + "al(", "os.environ", "numpy", "scipy"):
        assert word not in src, word


def test_a_number_too_long_to_print_is_shown_as_such():
    assert S._num(Fraction(2 ** 12000 - 1, 2 ** 12000 - 3))["exact"] != "too large to show"
    assert S._num(Fraction(2 ** 12000 + 1, 2 ** 12000 - 3))["exact"] == "too large to show" and S._num(Fraction(2 ** 12000 - 1, 2 ** 12000 + 3))["exact"] == "too large to show"
    assert S._num(Fraction(2 ** 12000))["exact"] == "too large to show" and S._num(Fraction(2 ** 11999))["exact"] != "too large to show" and S.MAX_SHOWN_BITS == 12000


def test_the_split_limit_is_exact_at_the_boundary(monkeypatch):
    monkeypatch.setattr(S, "MAX_COMBINATIONS", math.comb(6, 3))                 # 20 splits
    at = S.permutation_test([1, 2, 3], [4, 5, 6])
    assert at["ok"] is True and at["splits"] == 20
    assert S.permutation_test([1, 2, 3], [4, 5, 6, 7]) == {"ok": False, "error": "too_many_splits", "splits": 35}


def closed_form(x):
    return math.exp(-x / 2) * sum((x / 2) ** k / math.factorial(k) for k in range(4))


def test_the_chi_square_p_value_for_eight_degrees_of_freedom():
    assert closed_form(15.50731) == pytest.approx(0.05, abs=1e-5) and closed_form(20.0902) == pytest.approx(0.01, abs=1e-5) and closed_form(5.0705) == pytest.approx(0.75, abs=1e-4)
    base = [round(1000 * math.log10(1 + 1 / d)) for d in range(1, 10)]
    for noise in ([12, -9, 5, -14, 8, -3, 10, -7, -2], [30, -25, 10, 12, -20, 8, -5, 6, -16], [-6, 4, 0, -3, 5, -2, 3, -4, 3], [40, -30, 20, -25, 15, -35, 25, -15, 5]):
        counts = [b + x for b, x in zip(base, noise)]
        r = S.benford_first_digit(digits(counts), 1)
        n = sum(counts)
        chi = sum((c - n * math.log10(1 + 1 / d)) ** 2 / (n * math.log10(1 + 1 / d)) for d, c in enumerate(counts, start=1))
        assert 1 < chi < 80 and float(r["chi_square"]) == pytest.approx(chi, rel=1e-9, abs=0)
        assert float(r["p_value"]) == pytest.approx(closed_form(chi), rel=1e-9, abs=0) and 1e-12 < float(r["p_value"]) < 1


def test_every_benford_band_follows_the_thresholds_for_a_whole_range_of_deviations():
    def classify(mad):
        return "close conformity" if mad <= 0.006 else "acceptable conformity" if mad <= 0.012 else "marginal conformity" if mad <= 0.015 else "nonconformity"
    seen = set()
    for shift in range(0, 150):
        base = [round(1000 * math.log10(1 + 1 / d)) for d in range(1, 10)]
        base[0] -= shift
        base[8] += shift
        r = S.benford_first_digit(digits(base), 1)
        mad = float(r["mean_absolute_deviation"])
        direct = sum(abs(c / sum(base) - math.log10(1 + 1 / d)) for d, c in enumerate(base, start=1)) / 9
        assert mad == pytest.approx(direct, rel=1e-9)
        if min(abs(mad - t) for t in (0.006, 0.012, 0.015)) > 1e-9:
            assert r["mad_band"] == classify(mad), (shift, mad)
            seen.add(r["mad_band"])
    assert len(seen) == 4


def test_the_factorial_helper():
    assert [S._fact(k) for k in range(7)] == [1, 1, 2, 6, 24, 120, 720]


def test_a_table_of_values_is_limited_in_total_not_only_by_the_number_of_splits():
    assert S.permutation_test([1], list(range(4999)))["splits"] == 5000
    assert refuses(S.permutation_test([1], list(range(5000))), "bad_groups")


@pytest.mark.parametrize("table", [(20, 80, 10, 90), (5, 15, 12, 8), (30, 10, 22, 40), (3, 97, 9, 91)])
def test_the_risk_ratio_and_odds_ratio_intervals_against_an_independent_calculation(table):
    a, b, c, d = table
    z = 1.959963984540054
    rr, orr = (a / (a + b)) / (c / (c + d)), (a * d) / (b * c)
    se_rr = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    se_or = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    r = S.risk_comparison(*table)
    for got, centre, se in ((r["risk_ratio_interval"], rr, se_rr), (r["odds_ratio_interval"], orr, se_or)):
        assert float(got[0]) == pytest.approx(math.exp(math.log(centre) - z * se), rel=1e-9) and float(got[1]) == pytest.approx(math.exp(math.log(centre) + z * se), rel=1e-9)
    z99 = 2.5758293035489004
    r99 = S.risk_comparison(*table, "99")
    assert float(r99["odds_ratio_interval"][1]) == pytest.approx(math.exp(math.log(orr) + z99 * se_or), rel=1e-9)


@pytest.mark.parametrize("k,n", [(8, 10), (1, 7), (0, 30), (30, 30), (45, 100), (3, 1000)])
def test_the_wilson_interval_against_an_independent_calculation(k, n):
    z = 1.959963984540054
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    r = S.wilson_interval(k, n)
    assert float(r["low"]) == pytest.approx(max(0, centre - half), rel=1e-9, abs=1e-12) and float(r["high"]) == pytest.approx(min(1, centre + half), rel=1e-9, abs=1e-12)


def test_the_size_guards_are_exact_at_the_boundary(monkeypatch):
    monkeypatch.setattr(S, "MAX_BITS", 10)
    assert S.binomial_test(1, 5, "1/3")["ok"] and refuses(S.binomial_test(1, 6, "1/3"), "too_big")           # 2 bits * 5 = 10 is allowed
    assert S.family_wise_error("1/3", 5)["ok"] and refuses(S.family_wise_error("1/3", 6), "too_big")
    assert S.MAX_SHOWN_BITS == 12000


def test_whole_numbers_are_whole():
    for bad in ("3/2", "1.5", "2.0000001", "1e-1"):
        assert refuses(S.binomial_test(0, bad), "bad_trials"), bad
        assert refuses(S.binomial_test(bad, 10), "bad_successes"), bad
        assert refuses(S.fisher_exact(bad, 1, 1, 1), "bad_counts"), bad
        assert refuses(S.family_wise_error("0.05", bad), "bad_tests"), bad
        assert refuses(S.wilson_interval(bad, 10), "bad_successes"), bad
    assert S.binomial_test("2", "10")["ok"] and S.binomial_test("4/2", "20/2")["ok"] and S.binomial_test("2e0", "1e1")["ok"]
