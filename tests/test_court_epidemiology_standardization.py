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

def test_bands_must_match_the_standard_exactly():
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
