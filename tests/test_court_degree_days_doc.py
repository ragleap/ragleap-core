"""docs/court-degree-days.md says what core/court/degree_days.py does: functions, error codes, limits, sources and what it does not do."""
import inspect
import pathlib
import re

from core.court import degree_days as D

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-degree-days.md").read_text()
SRC = inspect.getsource(D)
PUBLIC = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)
CODES = ["bad_temperatures", "empty_series", "too_big", "bad_record", "bad_ref", "bad_date", "bad_temperature", "min_above_max", "not_consecutive",
         "bad_method", "bad_unit", "bad_base", "upper_not_used", "bad_upper", "bad_scale", "bad_required_add", "unit_mismatch", "missing_source",
         "bad_by_date", "date_not_in_series", "bad_observed", "bad_reference", "empty_list", "bad_name"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["accumulated_degree_days", "development_window", "list_compare"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name
    for heading in ("What it does not do", "Exact and approximate results", "Sources", "Limits", "Error codes"):
        assert heading in headings, heading


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_choices_are_the_ones_in_the_code():
    for word in (*D.METHODS, *D.UNITS, *D.SCALES, *D.FIELDS, *D.REQUIRED_FIELDS):
        assert f"`{word}`" in DOC or f"{word}," in DOC or f"{word}}}" in DOC, word
    for name, formula in (("average", "max(0, (max + min) / 2 - base)"), ("single_triangle", "horizontal cutoff")):
        assert formula in D.FORMULAS[name] and formula in DOC, name


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (D.MAX_DAYS, D.MAX_TEMPERATURE, D.MAX_BITS, D.MAX_REQUIRED, D.MAX_SOURCE, D.MAX_TAXA, D.MAX_NAME, D.HOURS_PER_DAY) == (
        1000, 200, 64, 100000, 500, 5000, 200, 24)
    assert ("At most 1000 days, temperatures, bases and thresholds of at most 200 in size, numbers of at most 64 bits in numerator and denominator, "
            "required degree days of at most 100000, sources of at most 500 characters, and at most 5000 taxon names of at most 200 characters "
            "each per list.") in DOC
    assert "24 times the day's degree days" in DOC


def test_sources_are_named_with_their_date():
    for text in ("https://extension.usu.edu/pests/research/degree-days", "https://ipm.ucanr.edu/WEATHER/ddconcepts.html",
                 "https://hopper.science.oregonstate.edu/CalcMethods.html", "Each page was read on 2026-12-20.", "Marion Murray, March 2020"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never gives a time of death.", "It does not identify a species, and it holds no species table",
                 "does not model the heat a larval mass makes", "It never names a person", "a float is refused because it is not exact",
                 "It does not call genotypes or compute allele frequencies.", "the triangle tests are synthetic"):
        assert text in DOC, text
    assert "Under these assumptions the development could have started between" in SRC
    assert not re.search(r"\bmatch", DOC.lower())
