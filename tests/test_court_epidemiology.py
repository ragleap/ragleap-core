"""Known-answer tests for core/court/epidemiology.py.

Published (each number below was recomputed here from the printed inputs):
- CDC, Principles of Epidemiology in Public Health Practice, 3rd edition, Lesson 3, section 2 (morbidity frequency measures),
  https://archive.cdc.gov/www_cdc_gov/csels/dsepd/ss1978/lesson3/section2.html, read 2026-12-20:
  attack rates 100/189 = 52.9%, 30/99 = 30.3% (potato salad) and 18/1,000 = 1.8% (shigellosis); secondary attack rate
  17/(86 - 18) = 25.0%; person-time rates 16/6,400 = 2.5 per 1,000 person-years, 72/1,862 printed as 38.6 per 1,000 person-years (the
  exact value is 38.668..., so the page truncates rather than rounds), 511/36,653 = 13.9 per 1,000 person-years.
- CDC, same lesson, section 3 (mortality frequency measures), https://archive.cdc.gov/www_cdc_gov/csels/dsepd/ss1978/lesson3/section3.html,
  read 2026-12-20: case fatality 3/555 = 0.5% (hepatitis A).
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from fractions import Fraction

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
