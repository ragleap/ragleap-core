"""Known-answer tests for core/court/study_power.py.

Published:
- normal_cdf: the table "Area under the Normal Curve from 0 to X" in the NIST/SEMATECH e-Handbook, section 1.3.6.7.1,
  https://www.itl.nist.gov/div898/handbook/eda/section3/eda3671.htm (page Last-Modified 2026-04-22, read 2026-12-20). All 410 values are
  checked. The table gives Phi(x) - 1/2 to five places.
- normal_cdf: the true values Marsaglia prints next to his Phi function, Journal of Statistical Software 11(4), 2004, page 2
  (doi:10.18637/jss.v011.i04), for example Phi(0.1) = .539827837277028981... (obtained in Maple with 30 digits).
- power and sample size: Stata [PSS-2] power twoproportions, https://www.stata.com/manuals/pss-2powertwoproportions.pdf
  (Last-Modified 2026-11-04, read 2026-12-20). Example 6: p1 = 0.015, p2 = 0.001, 550 per group, two-sided 5 percent: power 0.7416.
  Example 1: the same proportions, power 0.8: 635 per group. Example 10: p1 = 0.0171, p2 = 0.0094, power 0.8: 3461 per group.
  Stata does not print the z values it uses. The tests pin z = 1.959964 and z = 0.8416 and check with normal_cdf that they give
  0.975 and 0.800 to the places shown. Examples 1 and 6 have fewer than 5 expected successes in one group, so the public functions refuse
  them; the formula is checked on them through the private helper.
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
import math
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import study_power as P

NIST_AREA = """\
0.0 0.00000 0.00399 0.00798 0.01197 0.01595 0.01994 0.02392 0.02790 0.03188 0.03586
0.1 0.03983 0.04380 0.04776 0.05172 0.05567 0.05962 0.06356 0.06749 0.07142 0.07535
0.2 0.07926 0.08317 0.08706 0.09095 0.09483 0.09871 0.10257 0.10642 0.11026 0.11409
0.3 0.11791 0.12172 0.12552 0.12930 0.13307 0.13683 0.14058 0.14431 0.14803 0.15173
0.4 0.15542 0.15910 0.16276 0.16640 0.17003 0.17364 0.17724 0.18082 0.18439 0.18793
0.5 0.19146 0.19497 0.19847 0.20194 0.20540 0.20884 0.21226 0.21566 0.21904 0.22240
0.6 0.22575 0.22907 0.23237 0.23565 0.23891 0.24215 0.24537 0.24857 0.25175 0.25490
0.7 0.25804 0.26115 0.26424 0.26730 0.27035 0.27337 0.27637 0.27935 0.28230 0.28524
0.8 0.28814 0.29103 0.29389 0.29673 0.29955 0.30234 0.30511 0.30785 0.31057 0.31327
0.9 0.31594 0.31859 0.32121 0.32381 0.32639 0.32894 0.33147 0.33398 0.33646 0.33891
1.0 0.34134 0.34375 0.34614 0.34849 0.35083 0.35314 0.35543 0.35769 0.35993 0.36214
1.1 0.36433 0.36650 0.36864 0.37076 0.37286 0.37493 0.37698 0.37900 0.38100 0.38298
1.2 0.38493 0.38686 0.38877 0.39065 0.39251 0.39435 0.39617 0.39796 0.39973 0.40147
1.3 0.40320 0.40490 0.40658 0.40824 0.40988 0.41149 0.41308 0.41466 0.41621 0.41774
1.4 0.41924 0.42073 0.42220 0.42364 0.42507 0.42647 0.42785 0.42922 0.43056 0.43189
1.5 0.43319 0.43448 0.43574 0.43699 0.43822 0.43943 0.44062 0.44179 0.44295 0.44408
1.6 0.44520 0.44630 0.44738 0.44845 0.44950 0.45053 0.45154 0.45254 0.45352 0.45449
1.7 0.45543 0.45637 0.45728 0.45818 0.45907 0.45994 0.46080 0.46164 0.46246 0.46327
1.8 0.46407 0.46485 0.46562 0.46638 0.46712 0.46784 0.46856 0.46926 0.46995 0.47062
1.9 0.47128 0.47193 0.47257 0.47320 0.47381 0.47441 0.47500 0.47558 0.47615 0.47670
2.0 0.47725 0.47778 0.47831 0.47882 0.47932 0.47982 0.48030 0.48077 0.48124 0.48169
2.1 0.48214 0.48257 0.48300 0.48341 0.48382 0.48422 0.48461 0.48500 0.48537 0.48574
2.2 0.48610 0.48645 0.48679 0.48713 0.48745 0.48778 0.48809 0.48840 0.48870 0.48899
2.3 0.48928 0.48956 0.48983 0.49010 0.49036 0.49061 0.49086 0.49111 0.49134 0.49158
2.4 0.49180 0.49202 0.49224 0.49245 0.49266 0.49286 0.49305 0.49324 0.49343 0.49361
2.5 0.49379 0.49396 0.49413 0.49430 0.49446 0.49461 0.49477 0.49492 0.49506 0.49520
2.6 0.49534 0.49547 0.49560 0.49573 0.49585 0.49598 0.49609 0.49621 0.49632 0.49643
2.7 0.49653 0.49664 0.49674 0.49683 0.49693 0.49702 0.49711 0.49720 0.49728 0.49736
2.8 0.49744 0.49752 0.49760 0.49767 0.49774 0.49781 0.49788 0.49795 0.49801 0.49807
2.9 0.49813 0.49819 0.49825 0.49831 0.49836 0.49841 0.49846 0.49851 0.49856 0.49861
3.0 0.49865 0.49869 0.49874 0.49878 0.49882 0.49886 0.49889 0.49893 0.49896 0.49900
3.1 0.49903 0.49906 0.49910 0.49913 0.49916 0.49918 0.49921 0.49924 0.49926 0.49929
3.2 0.49931 0.49934 0.49936 0.49938 0.49940 0.49942 0.49944 0.49946 0.49948 0.49950
3.3 0.49952 0.49953 0.49955 0.49957 0.49958 0.49960 0.49961 0.49962 0.49964 0.49965
3.4 0.49966 0.49968 0.49969 0.49970 0.49971 0.49972 0.49973 0.49974 0.49975 0.49976
3.5 0.49977 0.49978 0.49978 0.49979 0.49980 0.49981 0.49981 0.49982 0.49983 0.49983
3.6 0.49984 0.49985 0.49985 0.49986 0.49986 0.49987 0.49987 0.49988 0.49988 0.49989
3.7 0.49989 0.49990 0.49990 0.49990 0.49991 0.49991 0.49992 0.49992 0.49992 0.49992
3.8 0.49993 0.49993 0.49993 0.49994 0.49994 0.49994 0.49994 0.49995 0.49995 0.49995
3.9 0.49995 0.49995 0.49996 0.49996 0.49996 0.49996 0.49996 0.49996 0.49997 0.49997
4.0 0.49997 0.49997 0.49997 0.49997 0.49997 0.49997 0.49998 0.49998 0.49998 0.49998
"""

# Marsaglia also prints .999996602326875699... as the true value of Phi(4.5). The interval says 0.99999660232687526993, and the float library
# agrees (1 - erfc(4.5 / sqrt 2) / 2 = 0.9999966023268753): the printed digits after the fifteenth look wrong. That case is checked
# separately, to the fifteen places his own Phi(4.5) shows.
MARSAGLIA = [("0.1", "0.539827837277028981"), ("1.2", "0.884930329778291731"), ("2.3", "0.989275889978324194"),
             ("3.4", "0.999663070734323119"), ("5.6", "0.999999989282409741"),
             ("6.7", "0.999999999989579023"), ("7.8", "0.9999999999999969046"), ("-1.1", "0.1356660609463826751"),
             ("-3.3", "0.0004834241423837772"), ("-5.5", "0.0000000189895624658"), ("-7.7", "0.0000000000000068033")]
PI_50 = "3.14159265358979323846264338327950288419716939937510"


def bounds(r):
    return Fraction(r["low"]), Fraction(r["high"])


def cdf_mid(z):
    low, high = bounds(P.normal_cdf(z))
    return (low + high) / 2


# ---------------------------------------------------------------- normal_cdf (published)

def test_every_value_of_the_nist_area_table():
    # 409 of the 410 values match after rounding to five places. At x = 1.36 the page prints 0.41308; the interval says
    # Phi(1.36) - 1/2 = 0.4130850380529..., which rounds to 0.41309. The page is one unit off in the fifth place there.
    checked, off = 0, []
    for line in NIST_AREA.splitlines():
        head, *values = line.split()
        for column, printed in enumerate(values):
            x = Fraction(head) + Fraction(column, 100)
            low, high = bounds(P.normal_cdf(x))
            assert high - low <= Fraction(1, 10 ** 19)
            assert round(low - Fraction(1, 2), 5) == round(high - Fraction(1, 2), 5)
            if round(low - Fraction(1, 2), 5) != Fraction(printed):
                off.append(x)
                assert abs(round(low - Fraction(1, 2), 5) - Fraction(printed)) == Fraction(1, 10 ** 5)
            checked += 1
    assert checked == 410 and off == [Fraction("1.36")]


@pytest.mark.parametrize("z, truncated", MARSAGLIA)
def test_marsaglia_true_values_lie_in_the_interval(z, truncated):
    # Marsaglia prints the leading digits of the true value followed by "...": the true value is in [t, t + one unit in the last place].
    t = Fraction(truncated)
    unit = Fraction(1, 10 ** (len(truncated) - 2))
    low, high = bounds(P.normal_cdf(z))
    assert low <= t + unit and high >= t
    assert high - low <= Fraction(1, 10 ** 19)


def test_marsaglia_phi_4_5_to_fifteen_places():
    low, high = bounds(P.normal_cdf("4.5"))
    assert round(low, 15) == round(high, 15) == Fraction("0.999996602326875")
    assert abs(float(low) - (1 - math.erfc(4.5 / math.sqrt(2)) / 2)) < 1e-15


def test_nist_critical_values_through_normal_cdf():
    # 1.960 is the three-place value of z for p = 0.975 in the same NIST section
    low, high = bounds(P.normal_cdf("1.960"))
    assert round(low, 3) == round(high, 3) == Fraction("0.975")


# ---------------------------------------------------------------- normal_cdf (synthetic and checks)

def test_zero_is_exactly_one_half():
    r = P.normal_cdf(0)
    assert r["low"] == r["high"] == "0.50000000000000000000"


def test_symmetry_phi_z_plus_phi_minus_z_is_one():
    for z in ("0.3", "1/7", "2.5", "4", "9.99"):
        a, b = bounds(P.normal_cdf(z)), bounds(P.normal_cdf("-" + z))
        assert a[0] + b[0] <= 1 <= a[1] + b[1]


def test_agrees_with_math_erf_on_a_grid():
    # a check against the float library, not a source: the float erf is good to about 1e-16
    for i in range(-80, 81):
        z = Fraction(i, 10)
        expected = 0.5 * (1 + math.erf(i / 10 / math.sqrt(2)))
        assert abs(float(cdf_mid(z)) - expected) < 1e-15


def test_increasing_in_z():
    lows = [bounds(P.normal_cdf(Fraction(i, 4)))[0] for i in range(-40, 41)]
    assert lows == sorted(lows)


def test_large_z_is_clamped_not_refused():
    r = P.normal_cdf(11)
    assert r["ok"] is True and r["clamped"] is True and r["high"] == "1.00000000000000000000"
    assert r["low"] == "0.99999999999999999999" and P.NOTE_CLAMP in r["notes"]
    left = P.normal_cdf(-12)
    assert left["low"] == "0.00000000000000000000" and left["high"] == "0.00000000000000000001"
    assert P.normal_cdf(10)["clamped"] is False


def test_a_fraction_that_is_not_a_finite_decimal():
    low, high = bounds(P.normal_cdf("1/3"))
    assert 0 < high - low <= Fraction(1, 10 ** 19)
    assert abs(float(low) - 0.5 * (1 + math.erf(1 / 3 / math.sqrt(2)))) < 1e-15


def test_pi_bounds_hold_fifty_digits():
    low, high = P._pi_bounds()
    pi50 = Fraction(PI_50)
    assert low <= pi50 + Fraction(1, 10 ** 50) and high >= pi50 and high - low < Fraction(1, 10 ** 90)


def test_result_names_method_and_source():
    r = P.normal_cdf("1.5")
    assert "Marsaglia" in r["source"] and "2026-12-20" in r["source_date"] and r["places"] == 20
    assert "Machin" in r["method"] and r["clamped"] is False and P.NOTE_CDF in r["notes"]


# ---------------------------------------------------------------- power (published)

def test_the_pinned_z_values_are_right_to_the_places_shown():
    low, high = bounds(P.normal_cdf("1.959964"))
    assert round(low, 6) == round(high, 6) == Fraction("0.975")
    low, high = bounds(P.normal_cdf("0.8416"))
    assert round(low, 4) == round(high, 4) == Fraction("0.8")


def test_stata_example_6_through_the_formula():
    # the public function refuses this case (550 * 0.001 = 0.55 expected successes); the formula itself gives Stata's 0.7416
    _, low, high = P._power_bounds(Fraction("0.015"), Fraction("0.001"), 550, 550, Fraction("1.959964"))
    assert round(Fraction(low), 4) == round(Fraction(high), 4) == Fraction("0.7416")
    # with the three-place 1.960 of the NIST table the fourth place moves: the result depends on z
    _, low, high = P._power_bounds(Fraction("0.015"), Fraction("0.001"), 550, 550, Fraction("1.960"))
    assert round(Fraction(low), 4) == Fraction("0.7415")


def test_stata_example_6_is_refused_by_the_rule_of_five():
    r = P.power_two_proportions("0.015", "0.001", 550, 550, confidence="95")
    assert r["ok"] is False and r["error"] == "approximation_poor" and r["minimum"] == 5
    assert Fraction(r["expected_counts"][2]["exact"]) == Fraction("0.55")


def test_stata_example_10_power_crosses_0_8_between_3460_and_3461():
    args = {"alpha_z": "1.959964", "alpha_z_source": "Phi(1.959964) = 0.975000 to six places by normal_cdf"}
    at_3461 = P.power_two_proportions("0.0171", "0.0094", 3461, 3461, **args)
    at_3460 = P.power_two_proportions("0.0171", "0.0094", 3460, 3460, **args)
    assert Fraction(at_3461["power_low"]) > Fraction("0.8") > Fraction(at_3460["power_high"])
    assert at_3461["approximate"] is True and "PSS-2" in at_3461["source"] and "OpenStax" in at_3461["rule_source"]


# ---------------------------------------------------------------- power (synthetic)

def test_equal_proportions_give_power_alpha_synthetic():
    # synthetic: p1 = p2 makes both arguments -z, so the power is 2 Phi(-1.96)
    r = P.power_two_proportions("0.3", "0.3", 200, 200, confidence="95")
    tail_low, tail_high = bounds(P.normal_cdf("-1.96"))
    assert 2 * tail_low <= Fraction(r["power_low"]) and Fraction(r["power_high"]) <= 2 * tail_high + Fraction(2, 10 ** 20)
    assert round(Fraction(r["power_low"]), 4) == Fraction("0.05")


def test_power_grows_with_the_sample_synthetic():
    lows = [Fraction(P.power_two_proportions("0.3", "0.15", n, n, confidence="95")["power_low"]) for n in (40, 80, 120, 200, 400)]
    assert lows == sorted(lows) and lows[-1] > Fraction("0.99")


def test_pooled_p_is_weighted_by_group_size_synthetic():
    r = P.power_two_proportions("0.2", "0.4", 100, 300, confidence="95")
    assert Fraction(r["pooled_p"]["exact"]) == Fraction(100 * Fraction("0.2") + 300 * Fraction("0.4"), 400)


def test_power_bounds_are_tight_synthetic():
    r = P.power_two_proportions("0.3", "0.15", 120, 130, confidence="99")
    assert 0 <= Fraction(r["power_high"]) - Fraction(r["power_low"]) <= Fraction(1, 10 ** 18)


# ---------------------------------------------------------------- sample size (published)

def test_stata_example_10_gives_3461_per_group():
    r = P.sample_size_two_proportions("0.0171", "0.0094", confidence="95", power_z="0.8416",
                                      power_z_source="Phi(0.8416) = 0.8000 to four places by normal_cdf")
    assert r["ok"] is True and r["sample_size_per_group"] == 3461 and r["sample_size_total"] == 6922
    assert Fraction(r["n_low"]) <= Fraction(r["n_high"]) < 3461 and Fraction(r["n_low"]) > 3460
    assert r["z_alpha"]["table"] == "nist-sematech-normal-critical-values" and r["z_power"]["source"].startswith("Phi(0.8416)")


def test_stata_example_1_gives_635_but_is_refused_by_the_rule_of_five():
    r = P.sample_size_two_proportions("0.015", "0.001", confidence="95", power_z="0.8416", power_z_source="normal_cdf")
    assert r["ok"] is False and r["error"] == "approximation_poor" and r["sample_size"] == 635


def test_closed_form_n_reaches_the_power_it_was_asked_for():
    # at the returned n the first tail alone gives Phi(zb), so the full formula gives at least that
    r = P.sample_size_two_proportions("0.0171", "0.0094", confidence="95", power="90")
    n = r["sample_size_per_group"]
    power = P.power_two_proportions("0.0171", "0.0094", n, n, confidence="95")
    assert Fraction(power["power_low"]) >= bounds(P.normal_cdf("1.282"))[0]
    assert r["z_power"]["table"] == "nist-sematech-normal-power-values" and r["z_power"]["power"] == "90%"


# ---------------------------------------------------------------- sample size (synthetic)

def test_an_exact_whole_n_is_not_rounded_up_past_itself_synthetic():
    # synthetic: p1 = 1/10, p2 = 9/10, za = zb = 5: 2 p (1 - p) = 1/2, p1 q1 + p2 q2 = 9/50, sqrt of their product = 3/10, so
    # n = 25 (1/2 + 9/50 + 2 * 3/10) / (4/5)^2 = 25 * 1.28 / 0.64 = 50 exactly
    r = P.sample_size_two_proportions("1/10", "9/10", alpha_z="5", alpha_z_source="synthetic", power_z="5", power_z_source="synthetic")
    assert r["ok"] is True and r["sample_size_per_group"] == 50 and r["n_low"] == r["n_high"] == "50"


def test_an_exact_whole_n_that_fails_the_rule_synthetic():
    # synthetic: the same with za = zb = 2 gives n = 8 exactly; 8 * 1/10 = 0.8 expected successes is below 5
    r = P.sample_size_two_proportions("1/10", "9/10", alpha_z="2", alpha_z_source="synthetic", power_z="2", power_z_source="synthetic")
    assert r["error"] == "approximation_poor" and r["sample_size"] == 8


def test_order_of_p1_and_p2_does_not_matter_synthetic():
    a = P.sample_size_two_proportions("0.3", "0.15", confidence="95", power="90")
    b = P.sample_size_two_proportions("0.15", "0.3", confidence="95", power="90")
    assert a["sample_size_per_group"] == b["sample_size_per_group"]


def test_power_table_values_and_source():
    assert P.POWER_Z_TABLE["values"] == {"90": "1.282", "95": "1.645", "99": "2.326"} and P.POWER_Z_TABLE["places"] == 3
    assert "1.3.6.7.1" in P.POWER_Z_TABLE["source"] and "2026-04-22" in P.POWER_Z_TABLE["source_date"]
    for source in (P.SERIES_SOURCE, P.FORMULA_SOURCE, P.RULE_SOURCE):
        assert source["source"] and "read 2026-12-20" in source["source_date"]


# ---------------------------------------------------------------- refusals

@pytest.mark.parametrize("args, kwargs, code", [
    (("0", "0.2", 100, 100), {"confidence": "95"}, "bad_p1"), (("0.2", "1", 100, 100), {"confidence": "95"}, "bad_p2"),
    (("0.2", "0.3", 0, 100), {"confidence": "95"}, "bad_n1"), (("0.2", "0.3", 100, "1/2"), {"confidence": "95"}, "bad_n2"),
    (("0.2", "0.3", 10 ** 9 + 1, 100), {"confidence": "95"}, "too_big"), (("0.2", "0.3", 100, 100), {}, "missing_z"),
    (("0.2", "0.3", 100, 100), {"confidence": "80"}, "bad_confidence"), (("0.2", "0.3", 100, 100), {"alpha_z": "1.96"}, "missing_z_source"),
    (("0.2", "0.3", 100, 100), {"alpha_z": "0", "alpha_z_source": "s"}, "bad_z"),
    (("0.2", "0.3", 100, 100), {"confidence": "95", "alpha_z": "1.96", "alpha_z_source": "s"}, "z_and_confidence"),
    (("0.01", "0.3", 100, 100), {"confidence": "95"}, "approximation_poor"),
])
def test_power_refusals(args, kwargs, code):
    assert P.power_two_proportions(*args, **kwargs)["error"] == code


@pytest.mark.parametrize("kwargs, code", [
    ({"p1": "0.3", "p2": "0.3"}, "equal_proportions"), ({"p1": "1.5"}, "bad_p1"), ({"p2": 0.3}, "bad_p2"),
    ({"power": None}, "missing_power_z"), ({"power": "80"}, "bad_power"), ({"power": "90", "power_z": "1.282", "power_z_source": "s"}, "power_z_and_power"),
    ({"power": None, "power_z": "1.282"}, "missing_power_z_source"), ({"power": None, "power_z": "-1", "power_z_source": "s"}, "bad_power_z"),
    ({"p1": "0.5", "p2": "0.5000000001"}, "too_big"), ({"confidence": None}, "missing_z"),
])
def test_sample_size_refusals(kwargs, code):
    args = {"p1": "0.3", "p2": "0.15", "confidence": "95", "power": "90", **kwargs}
    assert P.sample_size_two_proportions(**args)["error"] == code


def test_results_carry_assumptions_and_never_say_proves():
    results = [P.power_two_proportions("0.3", "0.15", 200, 200, confidence="95"),
               P.sample_size_two_proportions("0.3", "0.15", confidence="95", power="90")]
    for r in results:
        assert "the two samples are independent of each other" in r["assumptions"]
        assert "the samples are large enough for the normal approximation" in r["assumptions"]
        assert P.NOTE_PROVES in r["notes"] and P.NOTE_POWER in r["notes"] and P.NOTE_RULE in r["notes"]
        assert "proves" not in r["statement"] and r["statement"].startswith("Under these assumptions the calculation gives")
    assert P.NOTE_CLOSED_FORM in results[1]["notes"]


def test_results_are_deterministic():
    assert P.normal_cdf("1/3") == P.normal_cdf("1/3")
    assert P.power_two_proportions("0.3", "0.15", 120, 130, confidence="95") == P.power_two_proportions("0.3", "0.15", 120, 130, confidence="95")
    assert P.sample_size_two_proportions("0.3", "0.15", confidence="95", power="90") == P.sample_size_two_proportions("0.3", "0.15", confidence="95", power="90")


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²"]
VALID = {
    "normal_cdf": ("1.5",),
    "power_two_proportions": ("0.3", "0.15", 200, 200, None, "1.96", "synthetic"),
    "sample_size_two_proportions": ("0.3", "0.15", None, "1.96", "synthetic", None, "1.282", "synthetic"),
}
TABLE_ROUTE = {
    "power_two_proportions": ("0.3", "0.15", 200, 200, "95"),
    "sample_size_two_proportions": ("0.3", "0.15", "95", None, None, "90"),
}
# normal_cdf takes any exact number, so -1 is valid there. None is the valid way to say "use the other route" for confidence (position 4
# of power, 2 of sample size) and for power (position 5 of sample size). Any non-blank text is a valid source. In the table route the z and
# its source are not used (study_checks._z reads them only when no confidence is given), so the source positions are not fuzzed there.
ALLOWED = {("normal_cdf", 0): (-1,), ("power_two_proportions", 4): (None,), ("sample_size_two_proportions", 2): (None,),
           ("sample_size_two_proportions", 5): (None,)}
SOURCE_POSITIONS = {"power_two_proportions": (6,), "sample_size_two_proportions": (4, 7)}


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in {**VALID, **{k + "_table": v for k, v in TABLE_ROUTE.items()}}.items():
        assert getattr(P, name.removesuffix("_table"))(*args)["ok"] is True, name


def _fuzz(name, args, table_route):
    for position in range(len(args)):
        for bad in BAD:
            if any(bad == ok and type(bad) is type(ok) for ok in ALLOWED.get((name, position), ())):
                continue
            if bad is None and args[position] is None:
                continue
            if position in SOURCE_POSITIONS.get(name, ()) and (table_route or (isinstance(bad, str) and bad.strip())):
                continue
            trial = list(args)
            trial[position] = bad
            out = getattr(P, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    _fuzz(name, VALID[name], False)


@pytest.mark.parametrize("name", sorted(TABLE_ROUTE))
def test_every_bad_value_in_the_table_route_is_a_refusal(name):
    _fuzz(name, TABLE_ROUTE[name], True)


def test_a_strict_ambient_decimal_context_does_not_make_it_raise():
    # every Decimal step uses its own context, so a caller with traps on and a low precision gets the same answers
    from decimal import Inexact, Rounded, localcontext
    expected = [P.normal_cdf("1.5"), P.power_two_proportions("0.3", "0.15", 200, 200, confidence="95"),
                P.sample_size_two_proportions("0.3", "0.15", confidence="95", power="90")]
    with localcontext() as ctx:
        ctx.prec = 3
        ctx.traps[Inexact] = ctx.traps[Rounded] = True
        got = [P.normal_cdf("1.5"), P.power_two_proportions("0.3", "0.15", 200, 200, confidence="95"),
               P.sample_size_two_proportions("0.3", "0.15", confidence="95", power="90")]
    assert got == expected
