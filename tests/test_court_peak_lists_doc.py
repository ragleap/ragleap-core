"""docs/court-peak-lists.md says what core/court/peak_lists.py does: functions, inputs, the matching rule, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import peak_lists as P

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-peak-lists.md").read_text()
SRC = inspect.getsource(P)
PUBLIC = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
CODES = ["bad_peak_list", "unknown_unit", "missing_source", "bad_reference_label", "bad_peaks", "empty_peaks", "bad_peak", "bad_position",
         "bad_intensity", "unit_mismatch", "bad_tolerance", "relative_tolerance_on_ppm", "bad_intensity_check", "bad_references",
         "empty_references", "duplicate_reference", "too_big"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_in_the_page_or_the_module():
    for text in (DOC, SRC):
        assert "\u2014" not in text and "\u2013" not in text


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["compare_peaks", "rank_references"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) - {"argument", "index", "reference_index"} == in_source


def test_units_and_kinds_are_the_ones_in_the_code():
    assert P.UNITS == ("m/z", "cm^-1", "nm", "ppm") and P.TOLERANCE_KINDS == ("absolute", "relative")
    for word in (*P.UNITS, *P.TOLERANCE_KINDS, "no_intensity"):
        assert f"`{word}`" in DOC, word


def test_the_matching_rule_in_the_page_is_the_one_in_the_code():
    section = " ".join(DOC.split("## Matching rule", 1)[1].split("## Functions", 1)[0].split())
    for sentence in P.MATCHING_RULE.split(". "):
        assert sentence.rstrip(".") in section, sentence
    assert P.ORDER_RULE.replace("Higher", "higher") in DOC and "A high share is not an identification." in DOC
    assert "Closest first is not a maximum matching." in DOC and "not a maximum matching" in P.NOTE_GREEDY


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (P.MAX_PEAKS, P.MAX_REFERENCES, P.MAX_PAIRS, P.MAX_BITS, P.MAX_LABEL, P.MAX_SOURCE) == (200, 20, 100_000, 256, 240, 500)
    assert ("Lists of 1 to 200 peaks, 1 to 20 reference lists in a ranking, at most 100000 candidate pairs within tolerance in one call "
            "(added up over all references in a ranking), position, intensity and tolerance numbers of at most 256 bits in numerator and "
            "denominator, labels of at most 240 characters and sources of at most 500 characters.") in DOC
    assert "must be printable text without line breaks or control characters" in DOC


def test_the_published_tables_are_named_with_source_and_date():
    for text in ("NIST MS number 118507", "NIST MS number 7", "NIST Standard Reference Database 69", "2026-12-20", "synthetic"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never says what a substance is, and it never says two spectra match.", "Agreement on peaks is not an identification",
                 "A qualified expert signs anything that names a substance match (#1996)", "peak picking from raw spectra",
                 "library downloads", "no synthesis routes and no quantities for making any substance (#1999)",
                 "a float is refused because it is not exact", "not a score"):
        assert text in DOC, text
    assert "#1996" in P.NOTE_NOT_ID and "#1999" in SRC
