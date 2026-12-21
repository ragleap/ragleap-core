"""Known-answer tests for direct standardization in core/court/epidemiology.py.

Published (each number below was recomputed here from the printed inputs):
- Curtin LR, Klein RJ. Direct standardization (age-adjusted death rates). Healthy People 2000 Statistical Notes, No. 6 Revised, National
  Center for Health Statistics, March 1995, https://www.cdc.gov/nchs/data/statnt/statnt06rv.pdf, read 2026-12-20. Table A and table B
  (hypothetical communities A and B, three age bands, standard 3,000, 3,000 and 4,000): age-adjusted rates 42 and 52 per 1,000. Appendix
  table II: the 1940 US standard million. Appendix table III (stroke in a hypothetical state, populations printed in thousands, band rates
  printed to one decimal): age-adjusted rates 33.0 (males) and 27.8 (females) per 100,000. The text on page 8 gives the female rate as 27.9;
  table III and the exact computation give 27.8. The source's own intervals use the normal approximation, a different method, and are not
  checked here.
- Fay MP, Feuer EJ. Confidence intervals for directly standardized rates: a method based on the gamma distribution. Statistics in Medicine
  1997; 16: 791-801 (PMID 9131766), PDF at https://wonder.cdc.gov/controller/pdf/FayFeuerConfidenceIntervals.pdf, read 2026-12-20. Table I:
  Down syndrome ("mongoloid" in the paper) births per 100,000 live births in Michigan, 1950 to 1964, by birth order, standardized to the
  maternal age distribution of all births, with 95 percent gamma intervals. Table II prints the counts and births for birth order 5+ and for all
  birth orders. The counts and births for birth orders 1 to 4 (Fleiss 1981, page 249) are as listed in the example of the R package epitools,
  ageadjust.direct, https://search.r-project.org/CRAN/refmans/epitools/html/ageadjust.direct.html (version 0.5-10.1), read 2026-12-20;
  their column sums equal the "all birth orders" column of table II.
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from fractions import Fraction

from core.court import epidemiology as E

# ---------------------------------------------------------------- the gamma quantile (synthetic)

def test_gamma_quantile_with_a_whole_shape_is_the_exact_poisson_limit_synthetic():
    # A gamma(k, 1) quantile is the Garwood limit for a count: the lower limit for k uses shape k, the upper limit uses shape k + 1.
    for k in (1, 2, 6, 30, 1000):
        for alpha in E.CONFIDENCE.values():
            low = E._gamma_quantile(Fraction(k), alpha / 2, False)
            high = E._gamma_quantile(Fraction(k + 1), 1 - alpha / 2, True)
            assert (low, high) == E._poisson_limits(k, alpha), (k, alpha)


def test_gamma_quantile_with_shape_one_is_a_closed_form_synthetic():
    # Shape 1 is the exponential distribution: the p quantile is -ln(1 - p). -ln(0.025) = 3.68887945411393..., -ln(0.975) = 0.02531780798428...
    assert E._gamma_quantile(Fraction(1), Fraction(39, 40), True) == Fraction("3.6888794542")
    assert E._gamma_quantile(Fraction(1), Fraction(1, 40), False) == Fraction("0.0253178079")


def test_gamma_quantile_rounds_outward_synthetic():
    # A cross-check, not a published value: R 4 qgamma(0.975, 9.978) prints 17.0559097881821.
    shape = Fraction(9978, 1000)
    low = E._gamma_quantile(shape, Fraction(39, 40), False)
    high = E._gamma_quantile(shape, Fraction(39, 40), True)
    assert high - low == Fraction(1, 10 ** 10)
    assert low == Fraction("17.0559097881")


# ---------------------------------------------------------------- direct standardization (published)

def frac(n):
    return Fraction(n["exact"])


SOURCE_NCHS = "Curtin LR, Klein RJ, Healthy People 2000 Statistical Notes No. 6 Revised, NCHS, tables A and B"
TABLE_B = {"name": "Curtin and Klein table B standard", "source": SOURCE_NCHS, "source_date": "March 1995; read 2026-12-20",
           "bands": [{"band": "0-34 years", "weight": 3000}, {"band": "35-64 years", "weight": 3000}, {"band": "65 years and over", "weight": 4000}]}
COMMUNITY_A = [{"band": "0-34 years", "cases": 20, "population": 1000}, {"band": "35-64 years", "cases": 120, "population": 3000},
               {"band": "65 years and over", "cases": 360, "population": 6000}]
COMMUNITY_B = [{"band": "0-34 years", "cases": 180, "population": 6000}, {"band": "35-64 years", "cases": 150, "population": 3000},
               {"band": "65 years and over", "cases": 70, "population": 1000}]


def test_nchs_table_b_communities():
    a = E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000)
    b = E.direct_standardized_rate(COMMUNITY_B, TABLE_B, 1000)
    assert a["ok"] and b["ok"]
    assert frac(a["rate"]) == 42 and frac(b["rate"]) == 52
    assert frac(a["crude_rate"]) == 50 and frac(b["crude_rate"]) == 40   # table A: the crude rates point the other way
    assert [frac(r["rate"]) for r in a["bands"]] == [20, 40, 60] and [frac(r["weighted_rate"]) for r in a["bands"]] == [6, 12, 24]
    assert a["statement"] == ("Under these assumptions the calculation gives a directly standardized rate of 42 per 1000 on the standard "
                              "Curtin and Klein table B standard.")


# Appendix table III: deaths and populations (printed in thousands) by age, and the band rates per 100,000 as printed (one decimal).
STROKE_MALES = [(1, 38, "2.6"), (0, 150, "0"), (1, 322, "0.3"), (2, 344, "0.6"), (8, 443, "1.8"), (21, 379, "5.5"), (46, 256, "18.0"),
                (103, 189, "54.5"), (254, 136, "186.8"), (371, 57, "650.9"), (212, 12, "1766.7")]
STROKE_FEMALES = [(1, 36, "2.8"), (0, 143, "0"), (1, 309, "0.3"), (2, 337, "0.6"), (7, 458, "1.5"), (21, 401, "5.2"), (41, 267, "15.4"),
                  (83, 208, "39.9"), (245, 178, "137.6"), (553, 100, "553.0"), (661, 34, "1944.1")]


def stroke(rows):
    labels = [b["band"] for b in E.STANDARD_MILLION_1940["bands"]]
    return [{"band": label, "cases": d, "population": p * 1000} for label, (d, p, _) in zip(labels, rows)]


def test_nchs_table_two_is_the_1940_standard_million():
    weights = [b["weight"] for b in E.STANDARD_MILLION_1940["bands"]]
    assert sum(weights) == 1000000 and weights[0] == 15343 and weights[-1] == 2770 and len(weights) == 11


def test_nchs_table_three_stroke_rates():
    for rows, published in ((STROKE_MALES, "33.0"), (STROKE_FEMALES, "27.8")):
        r = E.direct_standardized_rate(stroke(rows), E.STANDARD_MILLION_1940)
        assert r["ok"] and r["per"] == 100000
        assert round(frac(r["rate"]), 1) == Fraction(published)
        for row, (_, _, printed) in zip(r["bands"], rows):
            assert round(frac(row["rate"]), 1) == Fraction(printed), row["band"]
        assert r["standard"]["source"] == E.STANDARD_MILLION_1940["source"]


def test_results_carry_assumptions_and_notes():
    r = E.direct_standardized_rate(COMMUNITY_A, TABLE_B)
    assert r["assumptions"] and E.NOTE_SIGNAL in r["notes"] and E.NOTE_INDEX in r["notes"]
    assert r["statement"].startswith("Under these assumptions the calculation gives") and "prove" not in r["statement"]
    assert r == E.direct_standardized_rate(COMMUNITY_A, TABLE_B)


# ---------------------------------------------------------------- refusals (synthetic)

def test_bands_must_match_the_standard_exactly_synthetic():
    r = E.direct_standardized_rate(COMMUNITY_A[:2], TABLE_B)
    assert r["error"] == "bands_do_not_match" and r["missing"] == ["65 years and over"] and r["extra"] == []
    renamed = COMMUNITY_A[:2] + [dict(COMMUNITY_A[2], band="65+")]
    r = E.direct_standardized_rate(renamed, TABLE_B)
    assert r["error"] == "bands_do_not_match" and r["missing"] == ["65 years and over"] and r["extra"] == ["65+"]
    assert E.direct_standardized_rate(COMMUNITY_A + [dict(COMMUNITY_A[0])], TABLE_B)["error"] == "duplicate_band"


def test_study_band_refusals_synthetic():
    for field, value, code in (("population", 0, "zero_population"), ("cases", 1001, "cases_above_population"), ("cases", -1, "bad_cases"),
                               ("population", "1/2", "bad_population"), ("band", " ", "bad_band"), ("population", 10 ** 13, "too_big")):
        bands = [dict(COMMUNITY_A[0], **{field: value})] + COMMUNITY_A[1:]
        r = E.direct_standardized_rate(bands, TABLE_B)
        assert r["error"] == code and r.get("index", 0) == 0, field
    assert E.direct_standardized_rate([], TABLE_B)["error"] == "bad_bands"
    assert E.direct_standardized_rate([COMMUNITY_A[0]] * 201, TABLE_B)["error"] == "too_big"
    assert E.direct_standardized_rate([dict(COMMUNITY_A[0], source="x")], TABLE_B)["error"] == "bad_band_entry"
    assert E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 0)["error"] == "bad_per"


def test_standard_refusals_synthetic():
    def with_band(index, **change):
        bands = [dict(b) for b in TABLE_B["bands"]]
        bands[index].update(change)
        return dict(TABLE_B, bands=bands)
    assert E.direct_standardized_rate(COMMUNITY_A, dict(TABLE_B, source=" "))["error"] == "missing_source"
    assert E.direct_standardized_rate(COMMUNITY_A, dict(TABLE_B, source_date=None))["error"] == "missing_source_date"
    assert E.direct_standardized_rate(COMMUNITY_A, dict(TABLE_B, name=""))["error"] == "bad_standard_name"
    assert E.direct_standardized_rate(COMMUNITY_A, {k: v for k, v in TABLE_B.items() if k != "source"})["error"] == "bad_standard"
    assert E.direct_standardized_rate(COMMUNITY_A, dict(TABLE_B, version="1"))["error"] == "bad_standard"
    assert E.direct_standardized_rate(COMMUNITY_A, dict(TABLE_B, bands=[]))["error"] == "bad_bands"
    assert E.direct_standardized_rate(COMMUNITY_A, with_band(1, weight="-1"))["error"] == "bad_weight"
    assert E.direct_standardized_rate(COMMUNITY_A, with_band(1, weight=1.5))["error"] == "bad_weight"
    assert E.direct_standardized_rate(COMMUNITY_A, with_band(1, band="0-34 years"))["error"] == "duplicate_band"
    zero = dict(TABLE_B, bands=[dict(b, weight=0) for b in TABLE_B["bands"]])
    assert E.direct_standardized_rate(COMMUNITY_A, zero)["error"] == "zero_standard"


def test_only_the_shares_of_the_standard_matter_synthetic():
    shares = dict(TABLE_B, bands=[dict(b, weight=str(Fraction(b["weight"], 10000))) for b in TABLE_B["bands"]])
    assert E.direct_standardized_rate(COMMUNITY_A, shares)["rate"] == E.direct_standardized_rate(COMMUNITY_A, TABLE_B)["rate"]
    one_band = dict(TABLE_B, bands=[dict(b, weight=1 if i == 2 else 0) for i, b in enumerate(TABLE_B["bands"])])
    assert frac(E.direct_standardized_rate(COMMUNITY_A, one_band, 1000)["rate"]) == 60


# ---------------------------------------------------------------- the gamma interval (published)

MATERNAL_AGES = ["Under 20", "20-24", "25-29", "30-34", "35-39", "40 and over"]
# Live births and Down syndrome births by maternal age for birth orders 1 to 5+; the last column is "all birth orders" (Fay and Feuer table II).
BIRTHS = [[230061, 329449, 114920, 39487, 14208, 3052], [72202, 326701, 208667, 83228, 28466, 5375], [15050, 175702, 207081, 117300, 45026, 8660],
          [2293, 68800, 132424, 98301, 46075, 9834], [327, 30666, 123419, 149919, 104088, 34392]]
CASES = [[107, 141, 60, 40, 39, 25], [25, 150, 110, 84, 82, 39], [3, 71, 114, 103, 108, 75], [1, 26, 64, 89, 137, 96], [0, 8, 63, 112, 262, 295]]
ALL_BIRTHS = [319933, 931318, 786511, 488235, 237863, 61313]
ALL_CASES = [136, 396, 411, 428, 628, 530]
# Table I: age-adjusted rate per 100,000 live births and the 95 percent gamma interval, birth orders 1, 2, 3, 4 and 5+.
TABLE_I = [("92.3", "80.4", "105.8"), ("91.2", "82.4", "100.9"), ("85.1", "77.2", "94.2"), ("92.7", "80.0", "114.7"), ("75.5", "67.7", "188.3")]
MICHIGAN = {"name": "Michigan live births 1950-1964 by maternal age, all birth orders", "source": "Fay and Feuer 1997, table II",
            "source_date": "1997; read 2026-12-20", "bands": [{"band": a, "weight": n} for a, n in zip(MATERNAL_AGES, ALL_BIRTHS)]}


def birth_order(order):
    return [{"band": a, "cases": c, "population": n} for a, c, n in zip(MATERNAL_AGES, CASES[order], BIRTHS[order])]


def test_fay_feuer_data_add_up_to_table_two():
    assert [sum(column) for column in zip(*BIRTHS)] == ALL_BIRTHS and [sum(column) for column in zip(*CASES)] == ALL_CASES


def test_fay_feuer_table_one():
    for order, (rate, low, high) in enumerate(TABLE_I):
        r = E.direct_standardized_rate(birth_order(order), MICHIGAN, 100000, "95")
        i = r["interval"]
        assert round(frac(r["rate"]), 1) == Fraction(rate), order
        assert (round(Fraction(i["low"]), 1), round(Fraction(i["high"]), 1)) == (Fraction(low), Fraction(high)), order
        assert Fraction(i["low"]) <= frac(i["low_exact"]) < frac(r["rate"]) < frac(i["high_exact"]) <= Fraction(i["high"])
        assert E.NOTE_GAMMA in r["notes"] and E.POISSON_BANDS in r["assumptions"] and i["method"] == E.GAMMA_METHOD


def test_fay_feuer_largest_weight_for_birth_order_five():
    # The paper gives the weights for birth order 5+, youngest mothers first, as 34.63, 1.07, 0.23, 0.12, 0.08 and 0.06 (per 100,000 births).
    r = E.direct_standardized_rate(birth_order(4), MICHIGAN, 100000, "95")
    weights = [Fraction(n, sum(ALL_BIRTHS)) / b for n, b in zip(ALL_BIRTHS, BIRTHS[4])]
    printed = ["34.63", "1.07", "0.23", "0.12", "0.08", "0.06"]
    assert [round(w * 100000, 2) for w in weights] == [Fraction(x) for x in printed]
    assert frac(r["interval"]["largest_weight_per_person"]) == weights[0] == max(weights)


# ---------------------------------------------------------------- the gamma interval (synthetic)

def test_proportional_standard_gives_the_exact_poisson_interval_synthetic():
    # The standard is proportional to the study population, so every w_i is 1 / total population and the gamma interval is the Garwood
    # interval for the total count, divided by the total population.
    bands = [{"band": "a", "cases": 4, "population": 300}, {"band": "b", "cases": 2, "population": 200}]
    standard = {"name": "same as study", "source": "synthetic", "source_date": "2026", "bands": [{"band": "a", "weight": 3}, {"band": "b", "weight": 2}]}
    for confidence, alpha in E.CONFIDENCE.items():
        i = E.direct_standardized_rate(bands, standard, 1, confidence)["interval"]
        low, high = E._poisson_limits(6, alpha)
        assert (frac(i["low_exact"]), frac(i["high_exact"])) == (low / 500, high / 500), confidence


def test_zero_cases_give_a_lower_limit_of_zero_synthetic():
    bands = [{"band": "a", "cases": 0, "population": 10}, {"band": "b", "cases": 0, "population": 40}]
    standard = {"name": "s", "source": "synthetic", "source_date": "2026", "bands": [{"band": "a", "weight": 1}, {"band": "b", "weight": 1}]}
    i = E.direct_standardized_rate(bands, standard, 1, "95")["interval"]
    # The largest weight is (1/2) / 10 = 1/20; the upper limit is 1/20 x -ln(0.025), and -ln(0.025) rounds outward to 3.6888794542.
    assert i["low"] == "0" and frac(i["high_exact"]) == Fraction("3.6888794542") / 20


def test_interval_refusals_synthetic():
    assert E.direct_standardized_rate(COMMUNITY_A, TABLE_B)["interval"] is None
    assert E.POISSON_BANDS not in E.direct_standardized_rate(COMMUNITY_A, TABLE_B)["assumptions"]
    assert E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000, "97")["error"] == "bad_confidence"
    assert E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000, "95")["ok"]   # 500 cases
    exactly = [dict(b, cases=c) for b, c in zip(COMMUNITY_A, (334, 333, 333))]
    assert E.direct_standardized_rate(exactly, TABLE_B, 1000, "99.8")["ok"]
    over = [dict(b, cases=c) for b, c in zip(COMMUNITY_A, (334, 334, 333))]
    assert E.direct_standardized_rate(over, TABLE_B, 1000, "95")["error"] == "too_big"


# ---------------------------------------------------------------- rate ratio

def test_nchs_table_b_rate_ratio():
    # Not printed as a ratio in the source: it follows from the printed rates, 52 / 42 = 26 / 21.
    a = E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000)
    b = E.direct_standardized_rate(COMMUNITY_B, TABLE_B, 100000, "95")   # a different `per` and an interval change nothing
    r = E.rate_ratio(b, a)
    assert r["ok"] and frac(r["rate_ratio"]) == Fraction(26, 21) and frac(r["difference_per_person"]) == Fraction(1, 100)
    assert r["statement"] == ("Under these assumptions the calculation gives a rate ratio of 1.238095238095 (rate A over rate B, on the standard "
                              "Curtin and Klein table B standard).")
    assert E.NOTE_SIGNAL in r["notes"] and "No interval is given for the ratio." in r["notes"] and r == E.rate_ratio(b, a)


def test_rate_ratio_recomputes_and_ignores_an_edited_rate_synthetic():
    a = E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000)
    b = E.direct_standardized_rate(COMMUNITY_B, TABLE_B, 1000)
    forged = dict(b, rate={"exact": "1", "decimal": "1"}, rate_per_person={"exact": "1", "decimal": "1"})
    assert E.rate_ratio(forged, a)["rate_ratio"] == E.rate_ratio(b, a)["rate_ratio"]
    edited_cases = dict(b, bands=[dict(b["bands"][0], cases=b["bands"][0]["cases"] + 6000)] + b["bands"][1:])
    r = E.rate_ratio(edited_cases, a)
    assert r["error"] == "bad_rate_result" and r["which"] == "a" and r["reason"] == "cases_above_population"


def test_rate_ratio_refuses_different_standards_synthetic():
    a = E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000)
    for change in ({"name": "other"}, {"source": "other"}, {"source_date": "2025"},
                   {"bands": [dict(b, weight=1) for b in TABLE_B["bands"]]}):
        b = E.direct_standardized_rate(COMMUNITY_B, dict(TABLE_B, **change), 1000)
        assert b["ok"] and E.rate_ratio(a, b)["error"] == "different_standards", change
    shares = dict(TABLE_B, bands=[dict(b, weight=str(Fraction(b["weight"], 10000))) for b in reversed(TABLE_B["bands"])])
    assert frac(E.rate_ratio(E.direct_standardized_rate(COMMUNITY_B, shares), a)["rate_ratio"]) == Fraction(26, 21)


def test_rate_ratio_refusals_synthetic():
    a = E.direct_standardized_rate(COMMUNITY_A, TABLE_B, 1000)
    none = E.direct_standardized_rate([dict(b, cases=0) for b in COMMUNITY_A], TABLE_B)
    assert E.rate_ratio(a, none)["error"] == "zero_rate"
    assert frac(E.rate_ratio(none, a)["rate_ratio"]) == 0
    refused = E.direct_standardized_rate([], TABLE_B)
    assert E.rate_ratio(refused, a)["error"] == "bad_rate_result" and E.rate_ratio(a, refused)["which"] == "b"
    assert E.rate_ratio(dict(a, bands="x"), a)["error"] == "bad_rate_result"
    assert E.rate_ratio(dict(a, bands=[{"band": "0-34 years"}]), a)["error"] == "bad_rate_result"
    assert E.rate_ratio({k: v for k, v in a.items() if k != "standard"}, a)["error"] == "bad_rate_result"


def test_inputs_at_every_limit_work_and_round_trip_synthetic():
    # 200 bands, 255-bit weights, populations near the limit, 1000 cases in total, the largest `per` and the widest interval.
    standard = {"name": "limits", "source": "synthetic", "source_date": "2026",
                "bands": [{"band": f"b{i}", "weight": Fraction(2 ** 255 - 2 * i - 1, 2 ** 254 + 7 * i + 3)} for i in range(200)]}
    bands = [{"band": f"b{i}", "cases": 5, "population": 10 ** 12 - i} for i in range(200)]
    r = E.direct_standardized_rate(bands, standard, 10 ** 12, "99.8")
    assert r["ok"] and r["rate"]["exact"] == "too large to show"   # more than stats.MAX_SHOWN_BITS bits; the decimal is still given
    assert Fraction(r["interval"]["low"]) < Fraction(r["rate"]["decimal"]) < Fraction(r["interval"]["high"])
    ratio = E.rate_ratio(r, r)
    assert ratio["ok"] and frac(ratio["rate_ratio"]) == 1
