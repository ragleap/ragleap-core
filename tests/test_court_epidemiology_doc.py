"""docs/court-epidemiology.md says what core/court/epidemiology.py does: functions, error codes, limits, band fields and what it does not do."""
import inspect
import pathlib
import re

from core.court import epidemiology as E

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-epidemiology.md").read_text()
SRC = inspect.getsource(E)
PUBLIC = sorted(n for n, f in inspect.getmembers(E, inspect.isfunction) if not n.startswith("_") and f.__module__ == E.__name__)
CODES = ["bad_cases", "bad_population", "cases_above_population", "bad_contacts", "bad_primary_cases", "bad_secondary_cases", "no_one_at_risk",
         "bad_deaths", "bad_still_ill", "deaths_above_cases", "still_ill_above_survivors", "bad_person_time", "bad_per", "bad_unit", "bad_observed",
         "bad_bands", "bad_band_entry", "bad_band", "bad_rate", "missing_source", "missing_source_date", "duplicate_band", "zero_expected",
         "bad_onsets", "no_onsets", "bad_onset", "bad_bin_days", "bad_start", "start_after_first_onset", "bad_confidence",
         "zero_population", "bad_standard", "bad_standard_name", "bad_weight", "zero_standard", "bands_do_not_match", "bad_rate_result",
         "different_standards", "zero_rate", "too_big"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_in_the_page():
    assert "\u2014" not in DOC and "\u2013" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["attack_rate", "case_fatality_ratio", "direct_standardized_rate", "epidemic_curve", "incidence_rate", "rate_ratio",
                             "secondary_attack_rate", "standardized_mortality_ratio"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | set(re.findall(r', "(bad_[a-z0-9_]+)"\)', SRC))   # codes handed to _count
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_band_fields_are_the_ones_in_the_code():
    assert E.BAND_FIELDS == ("band", "rate", "per", "population", "source", "source_date")
    for field in E.BAND_FIELDS + E.STUDY_FIELDS + E.STANDARD_FIELDS:
        assert f"- `{field}`:" in DOC, field
    assert E.STUDY_FIELDS == ("band", "cases", "population") and E.STANDARD_FIELDS == ("name", "source", "source_date", "bands")
    assert E.STANDARD_BAND_FIELDS == ("band", "weight") and "each with a `band` label and a `weight`" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (E.MAX_POPULATION, E.MAX_PERSON_TIME, E.MAX_PER, E.MAX_LABEL, E.MAX_SOURCE, E.MAX_BANDS, E.MAX_ONSETS, E.MAX_BIN_DAYS, E.MAX_BINS,
            E.MAX_INTERVAL_COUNT, E.PRECISION, E.LIMIT_PLACES) == (10 ** 12, 10 ** 15, 10 ** 12, 100, 500, 200, 100000, 366, 5000, 1000, 60, 10)
    assert ("Counts and populations of at most 1000000000000, person-time of at most 1000000000000000, `per` of at most 1000000000000, labels of at "
            "most 100 characters, sources of at most 500 characters, at most 200 bands (in a study group, a standard or a reference table), at most 100000 onsets, bins of 1 to 366 days, at most 5000 bins and counts of at most 1000 for an interval (the total over the bands for a standardized rate). "
            "Input numbers have at most 256 bits in numerator and denominator.") in DOC
    assert E.study_checks.MAX_BITS == 256


def test_the_interval_is_described_as_the_code_computes_it():
    for level in E.CONFIDENCE:
        assert f"`{level}`" in DOC, level
    assert str(E.BISECTION_WIDTH) == "1E-25"
    for text in ("Garwood", "computed with 60 significant digits, to within 1e-25, then rounded outward to 10 decimal places", "The definition is exact",
                 "`count_low`", "`low_exact`", "treated as known without error", "Hanley"):
        assert text in DOC or text in E.INTERVAL_METHOD, text
    assert "60 significant digits to within 1e-25, then rounded outward to 10 decimal places" in E.INTERVAL_METHOD


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never diagnoses and it never names a person.", "does not name the cause of a death or the source of an outbreak",
                 "aggregate counts and bare onset dates only", "a float is refused because it is not exact", "`stats.wilson_interval`",
                 "`study_checks.two_by_two`", "`stats.risk_comparison`", "right censoring", "A band without a source or a date is refused.",
                 "under these assumptions the calculation gives X"):
        assert text in DOC, text
    assert E.NOTE_SIGNAL == "Under these assumptions only. This is a signal for an epidemiologist: it names no one, makes no diagnosis and does not show a cause."


def test_the_page_describes_direct_standardization():
    assert ("Not built yet: an interval for the ratio of two standardized rates, transmission models (an SIR sketch, #1977), cluster tests "
            "and checks on how cases were found.") in DOC
    for text in ("the same shares band by band", "`different_standards`", "It recomputes each rate from the bands and the standard",
                 "`which`", "`reason`", "No interval is given for the ratio.", "cannot tell whether valid counts were changed"):
        assert text in DOC, text
    std = E.STANDARD_MILLION_1940
    assert "Curtin and Klein (NCHS, March 1995, appendix table II)" in DOC and std["name"] in DOC and "statnt06rv.pdf" in std["source"]
    assert std["source_date"] == "March 1995; read 2026-12-20" and len(std["bands"]) == 11 and "in 11 age bands" in DOC
    for text in ("only the shares matter", "`bands_do_not_match`", "`missing`", "`extra`", "A standard without a source or a date is refused",
                 "compare two such rates only when both use the same standard", "at least 25 deaths in total",
                 "NCHS rounds band rates to one decimal before weighting"):
        assert text in DOC, text
    assert E.NOTE_INDEX.startswith("A directly standardized rate is an index for comparison only") and "is an index for comparison only" in DOC


def test_the_gamma_interval_is_described_as_the_code_computes_it():
    assert "## The gamma interval for a standardized rate" in DOC and E.GAMMA_TAIL == E.Decimal("1e-60")
    for text in ("Fay and Feuer (Statistics in Medicine 1997; 16: 791-801)", "This interval is an approximation.", "shape y^2/v and scale v/y",
                 "shape (y + wM)^2/(v + wM^2) and scale (v + wM^2)/(y + wM)", "below 1e-60", "Chernoff bound", "to within 1e-25",
                 "rounded outward to 10 decimal places", "`variance_per_person`", "`largest_weight_per_person`", "at most 1000 cases in total"):
        assert text in DOC, text
    for text in ("Fay and Feuer (Statistics in Medicine 1997; 16: 791-801), an approximation", "shape y^2/v and scale v/y (0 when y is 0)",
                 "below 1e-60", "Chernoff bound", "to within 1e-25", "rounded outward to 10 decimal places"):
        assert text in E.GAMMA_METHOD, text
