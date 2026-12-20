"""Known-answer tests for core/court/study_checks.py.

Published:
- Sample size: OpenStax, Introductory Statistics 2e, section 8.3, Example 8.14 (90 percent confidence, z = 1.645, margin 0.03, p' = 0.5,
  n = 751.7, rounded up to 752). https://openstax.org/books/introductory-statistics-2e/pages/8-3-a-population-proportion
- 2 by 2 table: Bland JM, Altman DG. The odds ratio. BMJ 2000;320:1468 (PMC1127651), hay fever and eczema in 11 year old children:
  rows eczema yes and no, columns hay fever yes and no, cells 141, 420, 928, 13525. The article prints a total of 15 522 but the cells add up
  to 15014; only the four cells are used. The published figures are rounded: difference 0.187, relative risk 3.91, odds ratio 4.89, and
  read the other way round 0.102 and 4.38.
- z values: NIST/SEMATECH e-Handbook section 1.3.6.7.1 (1.645, 1.960, 2.576 for p = 0.950, 0.975, 0.995).
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import stats
from core.court import study_checks as S


def frac(n):
    return Fraction(n["exact"])


def rounded(n, places):
    return round(frac(n), places)


# ---------------------------------------------------------------- sample size (published)

def test_openstax_example_8_14_gives_752():
    r = S.sample_size_for_proportion("0.03", z="1.645", z_source="OpenStax Introductory Statistics 2e, Example 8.14")
    assert r["ok"] is True
    assert frac(r["n_exact"]) == Fraction("1.645") ** 2 * Fraction(1, 4) / Fraction("0.03") ** 2
    assert round(frac(r["n_exact"]), 1) == Fraction("751.7")
    assert r["sample_size"] == 752
    assert r["z"]["source"].startswith("OpenStax") and r["approximate"] is True


def test_openstax_example_through_the_nist_table():
    r = S.sample_size_for_proportion("0.03", confidence="90")
    assert r["sample_size"] == 752
    assert r["z"]["table"] == "nist-sematech-normal-critical-values" and r["z"]["version"] == "1"
    assert "1.3.6.7.1" in r["z"]["source"] and "2026-04-22" in r["z"]["source_date"]


def test_nist_table_values_are_the_published_three_place_values():
    assert S.Z_TABLE["values"] == {"90": "1.645", "95": "1.960", "99": "2.576"}
    assert S.Z_TABLE["places"] == 3


def test_sample_size_at_95_percent_synthetic():
    # synthetic: 1.96^2 * 0.25 / 0.05^2 = 384.16, rounded up to 385
    r = S.sample_size_for_proportion("0.05", confidence="95")
    assert frac(r["n_exact"]) == Fraction("384.16") and r["sample_size"] == 385


def test_finite_population_correction_synthetic():
    # synthetic: n0 = 384.16, N = 1000: n = 384.16 / (1 + 383.16 / 1000) = 384160 / 1383.16 = 277.74..., rounded up to 278
    r = S.sample_size_for_proportion("0.05", confidence="95", population=1000)
    assert frac(r["n_without_correction"]) == Fraction("384.16")
    assert frac(r["n_exact"]) == Fraction("384.16") / (1 + Fraction("383.16") / 1000)
    assert r["sample_size"] == 278 and r["population"] == 1000


def test_a_smaller_p_needs_a_smaller_sample_synthetic():
    worst = S.sample_size_for_proportion("0.05", confidence="95")["sample_size"]
    assert S.sample_size_for_proportion("0.05", confidence="95", p="0.1")["sample_size"] < worst


# ---------------------------------------------------------------- margin

def test_margin_for_the_openstax_sample_brackets_the_root():
    r = S.margin_for_sample(752, z="1.645", z_source="OpenStax Example 8.14")
    square = Fraction("1.645") ** 2 / 4 / 752
    assert frac(r["margin_squared"]) == square
    low, high = Fraction(r["margin_low"]), Fraction(r["margin_high"])
    assert low * low <= square <= high * high and high - low == Fraction(1, 10 ** 12)
    assert low < Fraction("0.03")          # 752 was rounded up, so the margin is just under 0.03


def test_margin_of_a_perfect_square_is_exact_synthetic():
    # synthetic: z = 2, p = 1/2, n = 100 gives a margin of exactly 2 * sqrt(1/400) = 1/10
    r = S.margin_for_sample(100, z="2", z_source="synthetic")
    assert r["margin_low"] == r["margin_high"] == "0.1"


def test_margin_with_population_correction_synthetic():
    # synthetic: z = 2, p = 1/2, n = 100, N = 199: square = 4 * 1/4 / 100 * 99 / 198 = 1/200
    r = S.margin_for_sample(100, z="2", z_source="synthetic", population=199)
    assert frac(r["margin_squared"]) == Fraction(1, 200)
    assert S.margin_for_sample(100, z="2", z_source="s", population=100)["margin_low"] == "0"
    assert S.margin_for_sample(101, z="2", z_source="s", population=100)["error"] == "sample_larger_than_population"


# ---------------------------------------------------------------- 2 by 2 (published)

def test_bland_altman_odds_ratio_table():
    r = S.two_by_two(141, 420, 928, 13525)
    assert r["ok"] is True
    assert frac(r["risk_exposed"]) == Fraction(141, 561) and frac(r["risk_unexposed"]) == Fraction(928, 14453)
    assert rounded(r["risk_difference"], 3) == Fraction("0.187")
    assert rounded(r["risk_ratio"], 2) == Fraction("3.91")
    assert rounded(r["odds_ratio"], 2) == Fraction("4.89")
    assert frac(r["odds_ratio"]) == Fraction(141 * 13525, 420 * 928)
    assert r["risk_ratio_refused"] is None and r["odds_ratio_refused"] is None


def test_bland_altman_table_read_the_other_way_round():
    r = S.two_by_two(141, 928, 420, 13525)
    assert rounded(r["risk_difference"], 3) == Fraction("0.102")
    assert rounded(r["risk_ratio"], 2) == Fraction("4.38")
    assert rounded(r["odds_ratio"], 2) == Fraction("4.89")          # the odds ratio does not change; the other two do


def test_exact_ratios_agree_with_stats_risk_comparison():
    ours, theirs = S.two_by_two(141, 420, 928, 13525), stats.risk_comparison(141, 420, 928, 13525)
    assert ours["risk_ratio"] == theirs["risk_ratio"] and ours["odds_ratio"] == theirs["odds_ratio"]


# ---------------------------------------------------------------- 2 by 2 zero cells (synthetic)

def test_zero_cells_are_refused_with_a_reason_not_infinity():
    r = S.two_by_two(5, 5, 0, 10)
    assert r["risk_ratio"] is None and r["risk_ratio_refused"] == "unexposed_risk_zero"
    assert r["odds_ratio"] is None and r["odds_ratio_refused"] == "zero_cell"
    assert frac(r["risk_difference"]) == Fraction(1, 2)
    assert r["correction_applied"] is False and r["corrected"] is None


def test_both_risks_zero():
    r = S.two_by_two(0, 5, 0, 7)
    assert r["risk_ratio_refused"] == "both_risks_zero" and frac(r["risk_difference"]) == 0


def test_a_zero_numerator_gives_a_ratio_of_zero():
    r = S.two_by_two(0, 5, 3, 7)
    assert frac(r["risk_ratio"]) == 0 and frac(r["odds_ratio"]) == 0


def test_add_half_is_used_only_when_asked_and_only_with_a_zero_cell():
    r = S.two_by_two(5, 5, 0, 10, "add_half")
    assert r["correction_applied"] is True
    assert frac(r["corrected"]["odds_ratio"]) == Fraction("5.5") * Fraction("10.5") / (Fraction("5.5") * Fraction("0.5"))
    assert frac(r["corrected"]["risk_ratio"]) == (Fraction("5.5") / 11) / (Fraction("0.5") / 11)
    assert r["odds_ratio"] is None                                    # the raw value stays refused
    plain = S.two_by_two(141, 420, 928, 13525, "add_half")
    assert plain["correction_applied"] is False and plain["corrected"] is None


def test_an_empty_row_is_refused():
    assert S.two_by_two(0, 0, 3, 4)["error"] == "empty_row"
    assert S.two_by_two(3, 4, 0, 0)["error"] == "empty_row"


# ---------------------------------------------------------------- nonresponse (synthetic)

def test_nonresponse_bounds_synthetic():
    r = S.nonresponse_bounds(40, 30, 30)
    assert frac(r["share_low"]) == Fraction(2, 5) and frac(r["share_high"]) == Fraction(7, 10)
    assert frac(r["width"]) == Fraction(3, 10) and frac(r["response_rate"]) == Fraction(7, 10)
    assert frac(r["share_among_respondents"]) == Fraction(4, 7)
    assert r["sampled"] == 100 and r["answered"] == 70
    assert r["statement"].startswith("Under these assumptions the calculation gives")


def test_nonresponse_with_no_missing_is_a_point():
    r = S.nonresponse_bounds(3, 1, 0)
    assert r["share_low"] == r["share_high"] and frac(r["width"]) == 0


def test_nonresponse_with_nobody_answering():
    r = S.nonresponse_bounds(0, 0, 10)
    assert r["share_among_respondents"] is None and frac(r["share_low"]) == 0 and frac(r["share_high"]) == 1
    assert S.nonresponse_bounds(0, 0, 0)["error"] == "empty_sample"


def test_counts_written_as_text_work():
    assert S.nonresponse_bounds("40", "30", "30")["share_high"]["exact"] == "7/10"


# ---------------------------------------------------------------- refusals

@pytest.mark.parametrize("kwargs, code", [
    ({"margin": "0"}, "bad_margin"), ({"margin": "1"}, "bad_margin"), ({"margin": 1.5}, "bad_margin"),
    ({"confidence": "95", "z": "1.96", "z_source": "s"}, "z_and_confidence"), ({"confidence": None}, "missing_z"),
    ({"confidence": "80"}, "bad_confidence"), ({"confidence": ["95"]}, "bad_confidence"),
    ({"confidence": None, "z": "1.96"}, "missing_z_source"), ({"confidence": None, "z": "1.96", "z_source": "  "}, "missing_z_source"),
    ({"confidence": None, "z": "0", "z_source": "s"}, "bad_z"), ({"confidence": None, "z": "11", "z_source": "s"}, "bad_z"),
    ({"p": "0"}, "bad_p"), ({"p": "1"}, "bad_p"), ({"population": 1}, "bad_population"), ({"population": 10 ** 13}, "too_big"),
    ({"population": None}, "bad_population"), ({"margin": "1e-30"}, "too_big"),
])
def test_sample_size_refusals(kwargs, code):
    args = {"margin": "0.05", "confidence": "95", **kwargs}
    assert S.sample_size_for_proportion(**args)["error"] == code


def test_count_limits():
    assert S.nonresponse_bounds(10 ** 9 + 1, 0, 0)["error"] == "too_big"
    assert S.nonresponse_bounds(10 ** 5000, 0, 0)["error"] == "too_big"
    assert S.sample_size_for_proportion("0.05", confidence="95", population=10 ** 100)["error"] == "too_big"
    assert S.nonresponse_bounds(-1, 0, 0)["error"] == "bad_yes"
    assert S.nonresponse_bounds(1, "1/2", 0)["error"] == "bad_no"
    assert S.two_by_two(10 ** 9 + 1, 1, 1, 1)["error"] == "too_big"
    assert S.margin_for_sample(10 ** 15 + 1, confidence="95")["error"] == "too_big"
    assert S.margin_for_sample(0, confidence="95")["error"] == "bad_n"
    assert S.two_by_two(1, 1, 1, 1, "haldane")["error"] == "bad_correction"


def test_results_carry_assumptions_and_never_say_proves():
    results = [S.nonresponse_bounds(4, 3, 3), S.two_by_two(1, 2, 3, 4), S.sample_size_for_proportion("0.05", confidence="95"),
               S.margin_for_sample(400, confidence="95")]
    for r in results:
        assert r["assumptions"] and S.NOTE_PROVES in r["notes"]
        assert "proves" not in r["statement"] and r["statement"].startswith("Under these assumptions the calculation gives")
    for r in results[1:]:
        assert "the units are independent of each other" in r["assumptions"]


def test_results_are_deterministic():
    assert S.two_by_two(141, 420, 928, 13525) == S.two_by_two(141, 420, 928, 13525)
    assert S.margin_for_sample(752, confidence="90") == S.margin_for_sample(752, confidence="90")


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²"]
VALID = {
    "nonresponse_bounds": (40, 30, 30),
    "two_by_two": (141, 420, 928, 13525, "add_half"),
    "sample_size_for_proportion": ("0.05", None, "1.96", "synthetic", "1/2", 1000),
    "margin_for_sample": (400, None, "1.96", "synthetic", "1/2", 1000),
}
TABLE_ROUTE = {
    "sample_size_for_proportion": ("0.05", "95"),
    "margin_for_sample": (400, "95"),
}
# position 1 is `confidence`: None there is the valid way to say "use z instead". Position 3 is `z_source`: any non-blank text is a valid source.
ALLOWED = {("sample_size_for_proportion", 1): (None,), ("margin_for_sample", 1): (None,)}
SOURCE_POSITION = 3


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in {**VALID, **{k + "_table": v for k, v in TABLE_ROUTE.items()}}.items():
        assert getattr(S, name.removesuffix("_table"))(*args)["ok"] is True, name


def _fuzz(name, args):
    for position in range(len(args)):
        for bad in BAD:
            if any(bad is ok for ok in ALLOWED.get((name, position), ())):
                continue
            if name in TABLE_ROUTE and position == SOURCE_POSITION and isinstance(bad, str) and bad.strip():
                continue
            trial = list(args)
            trial[position] = bad
            out = getattr(S, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    _fuzz(name, VALID[name])


@pytest.mark.parametrize("name", sorted(TABLE_ROUTE))
def test_every_bad_value_in_the_table_route_is_a_refusal(name):
    _fuzz(name, TABLE_ROUTE[name])
