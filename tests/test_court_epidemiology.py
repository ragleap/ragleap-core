"""Known-answer tests for core/court/epidemiology.py.

Published (each number below was recomputed here from the printed inputs):
- CDC, Principles of Epidemiology in Public Health Practice, 3rd edition, Lesson 3, section 2 (morbidity frequency measures),
  https://archive.cdc.gov/www_cdc_gov/csels/dsepd/ss1978/lesson3/section2.html, read 2026-12-20:
  attack rates 100/189 = 52.9%, 30/99 = 30.3% (potato salad) and 18/1,000 = 1.8% (shigellosis); secondary attack rate
  17/(86 - 18) = 25.0%; person-time rates 16/6,400 = 2.5 per 1,000 person-years, 72/1,862 printed as 38.6 per 1,000 person-years (the
  exact value is 38.668..., so the page truncates rather than rounds), 511/36,653 = 13.9 per 1,000 person-years.
- CDC, same lesson, section 3 (mortality frequency measures), https://archive.cdc.gov/www_cdc_gov/csels/dsepd/ss1978/lesson3/section3.html,
  read 2026-12-20: case fatality 3/555 = 0.5% (hepatitis A).
- Pennsylvania Department of Health, Standardized Mortality Ratio (page undated, read 2026-12-20): male lung cancer, Scranton city, 1975 to
  1985, 18 age bands, expected 430.98, observed 481, SMR 1.12, excess 50.02. Every band's expected count matches the page to 2 places.
- Hanley JA, exact confidence limits for the mean of a Poisson variable, course notes (McGill, PDF dated 2007-01-04, page 20),
  https://jhanley.biostat.mcgill.ca/c634/rates/ExactPoissonCI.pdf, read 2026-12-20: limits to 2 places for counts 0 to 30 at 99.8, 99, 98, 95,
  90 and 80 percent; the worked example is a count of 6 with 95 percent limits 2.20 and 13.06. The tests use the whole 95 percent column and
  every level for counts 0, 1, 6, 10 and 30. Two closed forms check more places: for a count of 0 the upper limit is ln(1 / tail), and for a count
  of 1 the lower limit is -ln(1 - tail).
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import epidemiology as E


def frac(n):
    return Fraction(n["exact"])


# ---------------------------------------------------------------- attack rates (published)

def test_cdc_attack_rates():
    r = E.attack_rate(100, 189)
    assert r["ok"] and frac(r["attack_rate"]) == Fraction(100, 189) and round(frac(r["percent"]), 1) == Fraction("52.9")
    assert round(frac(E.attack_rate(30, 99)["percent"]), 1) == Fraction("30.3")
    r = E.attack_rate("18", "1000")
    assert frac(r["percent"]) == Fraction("1.8") and r["statement"] == "Under these assumptions the calculation gives an attack rate of 0.018 (1.8 percent)."


def test_cdc_secondary_attack_rate():
    r = E.secondary_attack_rate(17, 86, 18)
    assert r["ok"] and r["at_risk"] == 68 and frac(r["secondary_attack_rate"]) == Fraction(1, 4) and frac(r["percent"]) == 25


def test_attack_rate_refusals_synthetic():
    assert E.attack_rate(0, 10)["ok"] and frac(E.attack_rate(0, 10)["attack_rate"]) == 0
    assert E.attack_rate(11, 10)["error"] == "cases_above_population"
    assert E.attack_rate(1, 0)["error"] == "bad_population"
    assert E.attack_rate(-1, 10)["error"] == "bad_cases"
    assert E.attack_rate("1/2", 10)["error"] == "bad_cases"
    assert E.attack_rate(1, 10 ** 12 + 1)["error"] == "too_big"
    assert E.attack_rate(10 ** 5000, 10)["error"] == "too_big"
    assert E.secondary_attack_rate(1, 5, 5)["error"] == "no_one_at_risk"
    assert E.secondary_attack_rate(5, 5, 1)["error"] == "cases_above_population"
    assert E.secondary_attack_rate(1, 0, 0)["error"] == "bad_contacts"
    assert E.secondary_attack_rate(1, 5, -1)["error"] == "bad_primary_cases"
    assert E.secondary_attack_rate(1.0, 5, 1)["error"] == "bad_secondary_cases"


# ---------------------------------------------------------------- case fatality (published)

def test_cdc_case_fatality():
    r = E.case_fatality_ratio(3, 555)
    assert r["ok"] and frac(r["case_fatality_ratio"]) == Fraction(1, 185) and round(frac(r["percent"]), 1) == Fraction("0.5")
    assert r["bounds_if_still_ill_resolve"] is None
    assert any("right censoring" in n for n in r["notes"])


def test_case_fatality_bounds_synthetic():
    r = E.case_fatality_ratio(2, 10, 3)
    assert frac(r["bounds_if_still_ill_resolve"]["low"]) == Fraction(1, 5) and frac(r["bounds_if_still_ill_resolve"]["high"]) == Fraction(1, 2)
    assert E.case_fatality_ratio(11, 10)["error"] == "deaths_above_cases"
    assert E.case_fatality_ratio(8, 10, 3)["error"] == "still_ill_above_survivors"
    assert E.case_fatality_ratio(1, 0)["error"] == "bad_cases"
    assert E.case_fatality_ratio(-1, 10)["error"] == "bad_deaths"
    assert E.case_fatality_ratio(1, 10, "x")["error"] == "bad_still_ill"


# ---------------------------------------------------------------- incidence rate (published)

def test_cdc_person_time_rates():
    r = E.incidence_rate(16, 6400, 1000)
    assert r["ok"] and frac(r["rate_per_unit"]) == Fraction("0.0025") and frac(r["rate"]) == Fraction("2.5")
    assert r["rate_text"] == "2.5 cases per 1000 person-years"
    r = E.incidence_rate(72, "1862", 1000)
    assert frac(r["rate"]) == Fraction(72000, 1862) and int(frac(r["rate"]) * 10) == 386      # printed 38.6: truncated, the value is 38.668...
    assert round(frac(E.incidence_rate(511, 36653, 1000)["rate"]), 1) == Fraction("13.9")


def test_incidence_rate_synthetic():
    r = E.incidence_rate(3, "1/2", 1, "person-days")
    assert frac(r["rate"]) == 6 and r["unit"] == "person-days"
    assert E.incidence_rate(0, 10)["ok"] and frac(E.incidence_rate(0, 10)["rate"]) == 0
    assert E.incidence_rate(1, 0)["error"] == "bad_person_time"
    assert E.incidence_rate(1, "-3")["error"] == "bad_person_time"
    assert E.incidence_rate(1, 10 ** 15 + 1)["error"] == "too_big"
    assert E.incidence_rate(1, 10 ** 5000)["error"] == "too_big"
    assert E.incidence_rate(1, 10, 0)["error"] == "bad_per"
    assert E.incidence_rate(1, 10, 10 ** 13)["error"] == "too_big"
    assert E.incidence_rate(1, 10, 1, " ")["error"] == "bad_unit"
    assert E.incidence_rate(1, 10, 1, "x" * 101)["error"] == "bad_unit"


# ---------------------------------------------------------------- SMR (published)

PA_SOURCE = ("Pennsylvania Department of Health, Understanding Health Statistics, Tools of the Trade, Standardized Mortality Ratio, "
             "https://pa.gov/agencies/health/health-statistics/statistical-resources/understanding-health-statistics/tools-of-the-trade/standardized-mortality-ratio")
PA_DATE = "page undated; read 2026-12-20"
# Male lung cancer, Scranton city, 1975 to 1985: 11-year state rates per 100,000, local population, published expected and observed deaths.
# The page labels the fourth band "15 to 9"; it is 15 to 19.
PA_ROWS = [("0-4", "0.26", 2531, "0.01", 0), ("5-9", "0.00", 2491, "0.00", 0), ("10-14", "0.00", 3067, "0.00", 0), ("15-19", "0.73", 3877, "0.03", 0),
           ("20-24", "0.96", 3918, "0.04", 0), ("25-29", "3.63", 3221, "0.12", 0), ("30-34", "16.82", 2518, "0.42", 1), ("35-39", "61.06", 1920, "1.17", 1),
           ("40-44", "217.01", 1718, "3.73", 4), ("45-49", "541.73", 1736, "9.40", 14), ("50-54", "1019.55", 2353, "23.99", 31),
           ("55-59", "1764.28", 2511, "44.30", 53), ("60-64", "2847.98", 2583, "73.56", 76), ("65-69", "3860.44", 2277, "87.90", 93),
           ("70-74", "4960.76", 1739, "86.27", 95), ("75-79", "5547.40", 1026, "56.92", 64), ("80-84", "5231.93", 552, "28.88", 32),
           ("85+", "4139.12", 344, "14.24", 17)]


def pa_bands():
    return [{"band": b, "rate": r, "per": 100000, "population": n, "source": PA_SOURCE, "source_date": PA_DATE} for b, r, n, _, _ in PA_ROWS]


def test_pennsylvania_smr():
    observed = sum(row[4] for row in PA_ROWS)
    assert observed == 481
    r = E.standardized_mortality_ratio(observed, pa_bands())
    assert r["ok"]
    for row, published in zip(r["bands"], PA_ROWS):
        assert round(frac(row["expected"]), 2) == Fraction(published[3]), row["band"]
    assert round(frac(r["expected"]), 2) == Fraction("430.98") and round(frac(r["smr"]), 2) == Fraction("1.12")
    assert round(frac(r["excess"]), 2) == Fraction("50.02")
    assert r["sources"] == [[PA_SOURCE, PA_DATE]]
    assert frac(r["smr"]) == 481 / sum(Fraction(rate) * n / 100000 for _, rate, n, _, _ in PA_ROWS)


def test_smr_refusals_synthetic():
    good = {"band": "all", "rate": "1/100", "per": 1, "population": 100, "source": "synthetic", "source_date": "2026"}
    assert frac(E.standardized_mortality_ratio(2, [good])["smr"]) == 2
    assert E.standardized_mortality_ratio(2, [])["error"] == "bad_bands"
    assert E.standardized_mortality_ratio(2, {"a": good})["error"] == "bad_bands"
    assert E.standardized_mortality_ratio(2, [good] * 201)["error"] == "too_big"
    assert E.standardized_mortality_ratio(2, [good, good])["error"] == "duplicate_band"
    assert E.standardized_mortality_ratio(2, [dict(good, rate="0")])["error"] == "zero_expected"
    assert E.standardized_mortality_ratio(-1, [good])["error"] == "bad_observed"
    missing = {k: v for k, v in good.items() if k != "source"}
    r = E.standardized_mortality_ratio(2, [good, missing])
    assert r["error"] == "bad_band_entry" and r["index"] == 1
    assert E.standardized_mortality_ratio(2, [dict(good, extra=1)])["error"] == "bad_band_entry"
    for field, value, code in (("band", "", "bad_band"), ("rate", "-1", "bad_rate"), ("per", 0, "bad_per"), ("population", -1, "bad_population"),
                               ("source", "  ", "missing_source"), ("source_date", None, "missing_source_date"), ("per", 10 ** 13, "too_big")):
        r = E.standardized_mortality_ratio(2, [dict(good, **{field: value})])
        assert r["error"] == code and r["index"] == 0, field


# ---------------------------------------------------------------- epidemic curve (synthetic)

def test_epidemic_curve_daily_synthetic():
    r = E.epidemic_curve(["2024-03-03", "2024-03-01", "2024-03-01", "2024-03-06"])
    assert r["ok"] and r["cases"] == 4 and r["first_onset"] == "2024-03-01" and r["last_onset"] == "2024-03-06" and r["span_days"] == 6
    assert [b["count"] for b in r["bins"]] == [2, 0, 1, 0, 0, 1]
    assert r["gaps"] == [{"from": "2024-03-02", "to": "2024-03-02", "empty_bins": 1}, {"from": "2024-03-04", "to": "2024-03-05", "empty_bins": 2}]
    assert E.epidemic_curve(["2024-03-06", "2024-03-01", "2024-03-03", "2024-03-01"]) == r


def test_epidemic_curve_weeks_from_a_monday_synthetic():
    # 2024-02-26 is a Monday. Onsets on Wednesday 28 Feb, Sunday 3 Mar, Monday 4 Mar and Monday 18 Mar (29 Feb exists in 2024).
    r = E.epidemic_curve(["2024-02-28", "2024-03-03", "2024-03-04", "2024-03-18"], 7, "2024-02-26")
    assert [(b["start"], b["end"], b["count"]) for b in r["bins"]] == [
        ("2024-02-26", "2024-03-03", 2), ("2024-03-04", "2024-03-10", 1), ("2024-03-11", "2024-03-17", 0), ("2024-03-18", "2024-03-24", 1)]
    assert r["gaps"] == [{"from": "2024-03-11", "to": "2024-03-17", "empty_bins": 1}] and r["anchor"] == "2024-02-26"


def test_epidemic_curve_leading_empty_bins_are_not_gaps_synthetic():
    r = E.epidemic_curve(["2024-01-10"], 1, "2024-01-08")
    assert [b["count"] for b in r["bins"]] == [0, 0, 1] and r["gaps"] == []


def test_epidemic_curve_refusals_synthetic():
    assert E.epidemic_curve([])["error"] == "no_onsets"
    assert E.epidemic_curve("2024-01-01")["error"] == "bad_onsets"
    r = E.epidemic_curve(["2024-01-01", "2023-02-29"])
    assert r["error"] == "bad_onset" and r["index"] == 1
    for bad in ("2024-1-01", "2024/01/01", "２０２４-01-01", "2024-01-01T00:00", {"date": "2024-01-01", "name": "x"}, 20240101):
        assert E.epidemic_curve([bad])["error"] == "bad_onset", bad
    assert E.epidemic_curve(["2024-01-01"], 0)["error"] == "bad_bin_days"
    assert E.epidemic_curve(["2024-01-01"], 367)["error"] == "too_big"
    assert E.epidemic_curve(["2024-01-01"], 1, "2024-01-02")["error"] == "start_after_first_onset"
    assert E.epidemic_curve(["2024-01-01"], 1, "monday")["error"] == "bad_start"
    assert E.epidemic_curve(["0001-01-01", "9999-12-31"])["error"] == "too_big"
    assert E.epidemic_curve(["2024-01-01"] * 100_001)["error"] == "too_big"


def test_epidemic_curve_at_the_end_of_the_calendar_synthetic():
    r = E.epidemic_curve(["9999-12-31"], 7, "9999-12-30")
    assert r["ok"] and r["bins"] == [{"start": "9999-12-30", "end": "9999-12-31", "count": 1}]


# ---------------------------------------------------------------- exact Poisson limits (published)

HANLEY_95 = [("0.00", "3.69"), ("0.03", "5.57"), ("0.24", "7.22"), ("0.62", "8.77"), ("1.09", "10.24"), ("1.62", "11.67"), ("2.20", "13.06"),
             ("2.81", "14.42"), ("3.45", "15.76"), ("4.12", "17.08"), ("4.80", "18.39"), ("5.49", "19.68"), ("6.20", "20.96"), ("6.92", "22.23"),
             ("7.65", "23.49"), ("8.40", "24.74"), ("9.15", "25.98"), ("9.90", "27.22"), ("10.67", "28.45"), ("11.44", "29.67"), ("12.22", "30.89"),
             ("13.00", "32.10"), ("13.79", "33.31"), ("14.58", "34.51"), ("15.38", "35.71"), ("16.18", "36.90"), ("16.98", "38.10"),
             ("17.79", "39.28"), ("18.61", "40.47"), ("19.42", "41.65"), ("20.24", "42.83")]
HANLEY_LEVELS = {
    "99.8": {0: ("0.00", "6.91"), 1: ("0.00", "9.23"), 6: ("1.11", "18.06"), 10: ("2.96", "24.13"), 30: ("15.87", "51.08")},
    "99": {0: ("0.00", "5.30"), 1: ("0.01", "7.43"), 6: ("1.54", "15.66"), 10: ("3.72", "21.40"), 30: ("17.77", "47.21")},
    "98": {0: ("0.00", "4.61"), 1: ("0.01", "6.64"), 6: ("1.79", "14.57"), 10: ("4.13", "20.14"), 30: ("18.74", "45.40")},
    "90": {0: ("0.00", "3.00"), 1: ("0.05", "4.74"), 6: ("2.61", "11.84"), 10: ("5.43", "16.96"), 30: ("21.59", "40.69")},
    "80": {0: ("0.00", "2.30"), 1: ("0.11", "3.89"), 6: ("3.15", "10.53"), 10: ("6.22", "15.41"), 30: ("23.23", "38.32")},
}


def limits(count, confidence):
    r = E.incidence_rate(count, 1, 1, "person-years", confidence)["interval"]
    return round(Fraction(r["count_low"]), 2), round(Fraction(r["count_high"]), 2)


def test_hanley_95_percent_column():
    for count, (low, high) in enumerate(HANLEY_95):
        assert limits(count, "95") == (Fraction(low), Fraction(high)), count


def test_hanley_other_levels():
    for confidence, rows in HANLEY_LEVELS.items():
        for count, (low, high) in rows.items():
            assert limits(count, confidence) == (Fraction(low), Fraction(high)), (confidence, count)


def test_closed_forms_to_ten_places_synthetic():
    # ln 40 = 3.68887945411393..., -ln 0.975 = 0.02531780798428...; the limits are rounded outward at 10 places.
    assert E.incidence_rate(0, 1, 1, "person-years", "95")["interval"]["count_high"] == "3.6888794542"
    assert E.incidence_rate(1, 1, 1, "person-years", "95")["interval"]["count_low"] == "0.0253178079"
    assert E.incidence_rate(0, 1, 1, "person-years", "95")["interval"]["count_low"] == "0"


def test_rate_interval_scales_the_count_limits_synthetic():
    r = E.incidence_rate(6, 2000, 1000, "person-years", "95")
    i = r["interval"]
    assert Fraction(i["low_exact"]["exact"]) == Fraction(i["count_low"]) / 2 and Fraction(i["high_exact"]["exact"]) == Fraction(i["count_high"]) / 2
    assert Fraction(i["low"]) <= Fraction(i["low_exact"]["exact"]) and Fraction(i["high"]) >= Fraction(i["high_exact"]["exact"])
    assert E.POISSON in r["assumptions"] and i["method"] == E.INTERVAL_METHOD and i["confidence"] == "95%"
    assert E.incidence_rate(6, 2000, 1000)["interval"] is None and E.POISSON not in E.incidence_rate(6, 2000, 1000)["assumptions"]
    assert E.incidence_rate(6, 2000, 1000, "person-years", "97")["error"] == "bad_confidence"
    assert E.incidence_rate(1001, 2000, 1000, "person-years", "95")["error"] == "too_big"
    assert E.incidence_rate(1000, 2000, 1000, "person-years", "99.8")["ok"]


def test_smr_interval_divides_the_count_limits_by_expected():
    r = E.standardized_mortality_ratio(481, pa_bands(), "95")
    i, expected = r["interval"], frac(r["expected"])
    assert Fraction(i["low_exact"]["exact"]) == Fraction(i["count_low"]) / expected
    assert Fraction(i["low"]) < frac(r["smr"]) < Fraction(i["high"])
    assert "the expected count is treated as known without error" in r["assumptions"]
    assert E.standardized_mortality_ratio(481, pa_bands(), "x")["error"] == "bad_confidence"


def test_results_carry_assumptions_and_never_say_proves():
    results = [E.attack_rate(18, 1000), E.secondary_attack_rate(17, 86, 18), E.case_fatality_ratio(3, 555, 2),
               E.incidence_rate(16, 6400, 1000, "person-years", "95"), E.standardized_mortality_ratio(481, pa_bands(), "95"),
               E.epidemic_curve(["2024-01-03", "2024-01-01"])]
    for r in results:
        assert r["ok"] and r["assumptions"] and E.NOTE_SIGNAL in r["notes"]
        assert r["statement"].startswith("Under these assumptions the calculation gives") and "prove" not in r["statement"]
        assert "cause" not in r["statement"] and "diagnos" not in r["statement"]
    assert "the person-time is treated as known without error" in results[3]["assumptions"]
    assert E.attack_rate(18, 1000) == E.attack_rate(18, 1000) and E.incidence_rate(6, 1, 1, "x", "95") == E.incidence_rate(6, 1, 1, "x", "95")


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²", [{}], [None]]
GOOD_BAND = {"band": "all", "rate": "1/100", "per": 1000, "population": 100, "source": "synthetic", "source_date": "2026"}
GOOD_STUDY = {"band": "all", "cases": 3, "population": 100}
GOOD_STANDARD = {"name": "synthetic", "source": "synthetic", "source_date": "2026",
                 "bands": [{"band": "all", "weight": 3}, {"band": "other", "weight": "1/2"}]}
GOOD_RESULT = E.direct_standardized_rate([GOOD_STUDY, dict(GOOD_STUDY, band="other")], GOOD_STANDARD)
VALID = {
    "attack_rate": (18, 1000),
    "secondary_attack_rate": (17, 86, 18),
    "case_fatality_ratio": (3, 555, 2),
    "incidence_rate": (16, 6400, 1000, "person-years", "95"),
    "standardized_mortality_ratio": (1, [GOOD_BAND, dict(GOOD_BAND, band="other")], "95"),
    "epidemic_curve": (["2024-01-03", "2024-01-01"], 2, "2024-01-01"),
    "direct_standardized_rate": ([GOOD_STUDY, dict(GOOD_STUDY, band="other")], GOOD_STANDARD, 1000, "95"),
    "rate_ratio": (GOOD_RESULT, GOOD_RESULT),
}
# None is the valid way to leave `start` or `confidence` out; a label (unit) may be any non-blank text.
ALLOWED = {("epidemic_curve", 2): (None,), ("incidence_rate", 4): (None,), ("standardized_mortality_ratio", 2): (None,),
           ("direct_standardized_rate", 3): (None,)}
LABELS = {("incidence_rate", 3)}
LABEL_FIELDS = ("band", "source", "source_date")


def _refused(out, where):
    assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), where


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(E, inspect.isfunction) if not n.startswith("_") and f.__module__ == E.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(E, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            if any(bad is ok for ok in ALLOWED.get((name, position), ())):
                continue
            if (name, position) in LABELS and isinstance(bad, str) and bad.strip():
                continue
            trial = list(args)
            trial[position] = bad
            _refused(getattr(E, name)(*trial), (name, position, bad))


@pytest.mark.parametrize("field", E.BAND_FIELDS)
def test_every_bad_value_in_every_field_of_a_band_is_a_refusal(field):
    for bad in BAD:
        if field in LABEL_FIELDS and isinstance(bad, str) and bad.strip():
            continue
        for index in (0, 1):
            bands = [dict(GOOD_BAND), dict(GOOD_BAND, band="other")]
            bands[index][field] = bad
            _refused(E.standardized_mortality_ratio(1, bands), (field, index, bad))
    without = {k: v for k, v in GOOD_BAND.items() if k != field}
    _refused(E.standardized_mortality_ratio(1, [without]), (field, "missing"))


def test_every_bad_band_entry_and_bad_onset_is_a_refusal():
    for bad in BAD + [GOOD_BAND.copy() | {1: 2}, list(GOOD_BAND.items())]:
        _refused(E.standardized_mortality_ratio(1, [GOOD_BAND, bad]), ("entry", bad))
        _refused(E.epidemic_curve(["2024-01-01", bad]), ("onset", bad))


@pytest.mark.parametrize("field", E.STUDY_FIELDS)
def test_every_bad_value_in_every_field_of_a_study_band_is_a_refusal(field):
    for bad in BAD:
        if field == "band" and isinstance(bad, str) and bad.strip():
            continue
        for index in (0, 1):
            bands = [dict(GOOD_STUDY), dict(GOOD_STUDY, band="other")]
            bands[index][field] = bad
            _refused(E.direct_standardized_rate(bands, GOOD_STANDARD), (field, index, bad))
    without = {k: v for k, v in GOOD_STUDY.items() if k != field}
    _refused(E.direct_standardized_rate([without, dict(GOOD_STUDY, band="other")], GOOD_STANDARD), (field, "missing"))


@pytest.mark.parametrize("field", E.STANDARD_FIELDS)
def test_every_bad_value_in_every_field_of_a_standard_is_a_refusal(field):
    study = [GOOD_STUDY, dict(GOOD_STUDY, band="other")]
    for bad in BAD:
        if field != "bands" and isinstance(bad, str) and bad.strip():
            continue
        _refused(E.direct_standardized_rate(study, dict(GOOD_STANDARD, **{field: bad})), (field, bad))
    _refused(E.direct_standardized_rate(study, {k: v for k, v in GOOD_STANDARD.items() if k != field}), (field, "missing"))


@pytest.mark.parametrize("field", E.STANDARD_BAND_FIELDS)
def test_every_bad_value_in_every_field_of_a_standard_band_is_a_refusal(field):
    study = [GOOD_STUDY, dict(GOOD_STUDY, band="other")]
    for bad in BAD:
        if field == "band" and isinstance(bad, str) and bad.strip():
            continue
        for index in (0, 1):
            bands = [dict(b) for b in GOOD_STANDARD["bands"]]
            bands[index][field] = bad
            _refused(E.direct_standardized_rate(study, dict(GOOD_STANDARD, bands=bands)), (field, index, bad))


def test_every_bad_study_band_and_standard_band_entry_is_a_refusal():
    study = [GOOD_STUDY, dict(GOOD_STUDY, band="other")]
    for bad in BAD + [GOOD_STUDY.copy() | {1: 2}, list(GOOD_STUDY.items())]:
        _refused(E.direct_standardized_rate([GOOD_STUDY, bad], GOOD_STANDARD), ("study entry", bad))
        _refused(E.direct_standardized_rate(study, dict(GOOD_STANDARD, bands=[GOOD_STANDARD["bands"][0], bad])), ("standard entry", bad))


@pytest.mark.parametrize("position", (0, 1))
def test_every_bad_value_in_every_field_of_a_rate_result_is_a_refusal(position):
    def trial(result):
        args = [GOOD_RESULT, GOOD_RESULT]
        args[position] = result
        _refused(E.rate_ratio(*args), (position, result))
    for bad in BAD:
        for key in ("ok", "bands", "standard"):
            if key == "ok" and bad is True:   # the valid value
                continue
            trial(dict(GOOD_RESULT, **{key: bad}))
        for field in E.STUDY_FIELDS:
            if field == "band" and isinstance(bad, str) and bad.strip():
                continue
            trial(dict(GOOD_RESULT, bands=[dict(GOOD_RESULT["bands"][0], **{field: bad})] + GOOD_RESULT["bands"][1:]))
        for field in E.STANDARD_FIELDS:
            if field != "bands" and isinstance(bad, str) and bad.strip():
                continue
            trial(dict(GOOD_RESULT, standard=dict(GOOD_RESULT["standard"], **{field: bad})))
        for field in E.STANDARD_BAND_FIELDS:
            if field == "band" and isinstance(bad, str) and bad.strip():
                continue
            bands = [dict(GOOD_RESULT["standard"]["bands"][0], **{field: bad})] + GOOD_RESULT["standard"]["bands"][1:]
            trial(dict(GOOD_RESULT, standard=dict(GOOD_RESULT["standard"], bands=bands)))
        trial(dict(GOOD_RESULT, bands=[GOOD_RESULT["bands"][0], bad]))
    for key in ("ok", "bands", "standard"):
        trial({k: v for k, v in GOOD_RESULT.items() if k != key})
    # Fields other than ok, bands and standard are not read, so extra keys of any type change nothing.
    assert E.rate_ratio(GOOD_RESULT | {1: 2, ("x",): 3}, GOOD_RESULT)["ok"] is True
