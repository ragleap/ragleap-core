"""docs/court-study-checks.md says what core/court/study_checks.py does: functions, error codes, limits, the z table and what it does not do."""
import inspect
import pathlib
import re

from core.court import study_checks as S

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-study-checks.md").read_text()
SRC = inspect.getsource(S)
PUBLIC = sorted(n for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__)
CODES = ["bad_yes", "bad_no", "bad_missing", "empty_sample", "bad_counts", "empty_row", "bad_correction", "bad_margin", "bad_p", "bad_n",
         "bad_population", "bad_confidence", "bad_z", "missing_z", "missing_z_source", "z_and_confidence", "sample_larger_than_population", "too_big"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_in_the_page():
    assert "\u2014" not in DOC and "\u2013" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["margin_for_sample", "nonresponse_bounds", "sample_size_for_proportion", "two_by_two"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | set(re.findall(r', "(bad_[a-z0-9_]+)"\)', SRC))   # codes handed to _count
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_choices_and_reasons_are_the_ones_in_the_code():
    for word in (*S.CORRECTIONS, *S.Z_TABLE["values"], "unexposed_risk_zero", "both_risks_zero", "zero_cell"):
        assert f"`{word}`" in DOC, word
    for reason in ("unexposed_risk_zero", "both_risks_zero", "zero_cell"):
        assert f'"{reason}"' in SRC, reason


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (S.MAX_COUNT, S.MAX_POPULATION, S.MAX_SAMPLE, S.MAX_Z, S.MAX_BITS, S.BOUND_PLACES) == (10 ** 9, 10 ** 12, 10 ** 15, 10, 256, 12)
    assert ("Counts of at most 1000000000, populations of 2 to 1000000000000, sample sizes of at most 1000000000000000, z above 0 and at most 10, "
            "and input numbers of at most 256 bits in numerator and denominator.") in DOC
    assert "two decimals with 12 places that contain the root" in DOC


def test_the_z_table_source_and_date_are_in_the_page():
    for text in (S.Z_TABLE["name"], "version 1", "section 1.3.6.7.1", "2026-04-22", "2026-12-19", "1.645, 1.960 and 2.576", "three decimal places",
                 "that mapping is this module's"):
        assert text in DOC, text
    assert "1.3.6.7.1" in S.Z_TABLE["source"] and "2026-04-22" in S.Z_TABLE["source_date"] and "2026-12-19" in S.Z_TABLE["source_date"]


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never says a study proves anything.", "It does not profile offenders", "it does not detect lies", "it never names a person",
                 "a float is refused because it is not exact", "court-study-power.md", "`stats.fisher_exact`", "`stats.risk_comparison`",
                 "sampling error comes on top"):
        assert text in DOC, text
    assert "names no one" in S.NOTE_PROVES
