"""docs/court-study-power.md says what core/court/study_power.py does: functions, error codes, limits, sources and what it does not do."""
import inspect
import pathlib
import re

from core.court import study_power as P

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-study-power.md").read_text()
SRC = inspect.getsource(P)
PUBLIC = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
# codes returned by helpers of study_checks that this module reuses: _z for the significance level, _count for a group size over its limit
REUSED = {"bad_confidence", "bad_z", "missing_z", "missing_z_source", "z_and_confidence", "too_big"}
CODES = ["bad_z", "bad_p1", "bad_p2", "bad_n1", "bad_n2", "approximation_poor", "equal_proportions", "bad_confidence", "missing_z",
         "missing_z_source", "z_and_confidence", "bad_power", "bad_power_z", "missing_power_z", "missing_power_z_source", "power_z_and_power",
         "too_big"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_in_the_page_or_the_source():
    for text in (DOC, SRC):
        assert "—" not in text and "–" not in text


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["normal_cdf", "power_two_proportions", "sample_size_two_proportions"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | set(re.findall(r', "(bad_[a-z0-9_]+)"\)', SRC))   # codes handed to helpers
    assert in_source | REUSED == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == set(CODES)


def test_table_keys_and_names_are_the_ones_in_the_code():
    for word in (*P.POWER_Z_TABLE["values"], P.POWER_Z_TABLE["name"], "nist-sematech-normal-critical-values", "approximate: true", "clamped",
                 "n_exact", "n_low", "n_high", "power_low", "power_high", "sample_size"):
        assert f"`{word}`" in DOC or word in DOC, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (P.CDF_PLACES, P.GRID_PLACES, P.ROOT_PLACES, P.MAX_CDF_Z, P.MIN_EXPECTED) == (20, 40, 40, 10, 5)
    assert ("Group sizes of 1 to 1000000000, a sample size of at most 1000000000000000 per group, z above 0 and at most 10 for `alpha_z` and "
            "`power_z`, and input numbers of at most 256 bits in numerator and denominator.") in DOC
    for text in ("to 20 decimal places", "a grid of 40 decimal places", "bracketed with 40 places", "|z| above 10", "below 5",
                 "two decimals with 12 places"):
        assert text in DOC, text


def test_the_sources_and_dates_are_in_the_page():
    for text in ("Marsaglia", "doi:10.18637/jss.v011.i04", "2004-07-18", "[PSS-2] power twoproportions", "equations (1) and (2)",
                 "Fleiss, Levin and Paik (2003)", "2026-11-04", "OpenStax", "section 10.3", "2023-12-13", "read 2026-12-20",
                 "section 1.3.6.7.1", "1.282, 1.645 and 2.326", "2026-04-22", "that mapping is this module's", "is this module's choice"):
        assert text in DOC, text
    assert "10.18637" in P.SERIES_SOURCE["source"] and "2026-11-04" in P.FORMULA_SOURCE["source_date"]
    assert "2023-12-13" in P.RULE_SOURCE["source_date"]


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never says a study proves anything.", "It does not profile offenders", "it does not detect lies", "it never names a person",
                 "a float is refused because it is not exact", "Power is a planning number", "not the true power of the test",
                 "leaves out the far tail"):
        assert text in DOC, text
