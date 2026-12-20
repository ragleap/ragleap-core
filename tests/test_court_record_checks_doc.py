"""docs/court-record-checks.md says what core/court/record_checks.py does: functions, error codes, limits, privacy and what it does not do."""
import inspect
import pathlib
import re

from core.court import record_checks as R

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-record-checks.md").read_text()
SRC = inspect.getsource(R)
PUBLIC = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
CODES = ["no_entries", "too_big", "bad_entry", "bad_record", "bad_ref", "bad_kind", "bad_time", "bad_value", "bad_unit", "duplicate_ref",
         "bad_bounds", "bad_bound", "bad_bound_time", "duplicate_bound", "bad_rates", "bad_rate", "duplicate_rate", "mixed_zones", "bad_range",
         "bad_range_bounds", "bad_range_unit", "missing_range_source", "missing_population", "unit_mismatch", "bad_amount", "bad_duration",
         "bad_duration_unit", "bad_weight", "bad_weight_unit", "missing_divisor", "bad_reported", "bad_reported_unit", "reported_not_computable",
         "bad_bone", "bad_length", "bad_formula", "bone_mismatch", "bad_formula_unit", "bad_standard_error", "missing_formula_source", "bad_k"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_or_curly_quotes_in_the_page():
    assert not any(c in DOC for c in "\u2013\u2014\u2018\u2019\u201c\u201d")


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["dose_rate", "record_consistency", "reference_range", "stature_range"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | {c for pair in re.findall(r'"(bad_[a-z_]+)", "(bad_[a-z_]+)"\)', SRC) for c in pair}
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_choices_are_the_ones_in_the_code():
    for word in (*R.FINDINGS, *R.POSITIONS, *R.AMOUNT_UNITS, *R.TIME_UNITS, *R.WEIGHT_UNITS, *R.BONES):
        assert f"`{word}`" in DOC, word
    for key in (*R.ENTRY_KEYS, *R.BOUND_KEYS, *R.RATE_KEYS, *R.RANGE_KEYS, *R.REPORTED_KEYS, *R.FORMULA_KEYS):
        assert f'"{key}"' in DOC, key


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (R.MAX_ENTRIES, R.MAX_BOUNDS, R.MAX_RATES, R.MAX_FINDINGS, R.MAX_ID, R.MAX_UNIT, R.MAX_TEXT, R.MAX_BITS, R.MAX_SECONDS, R.MAX_WEIGHT_KG) == (
        2000, 100, 100, 200, 64, 32, 500, 256, 10 ** 9, 1000)
    assert (R.MAX_LENGTH_CM, R.MAX_COEFFICIENT, R.MAX_STANDARD_ERROR, R.MAX_K, R.DEFAULT_K) == (200, 1000, 50, 4, "2")
    assert ("Bone lengths above 0 and at most 200 cm, slopes above 0 and at most 1000, intercepts of at most 1000 either way, standard errors "
            "above 0 and at most 50 cm and k above 0 and at most 4.") in DOC
    assert ("Records of at most 2000 entries, at most 100 bounds and 100 rate limits, at most 200 findings shown in each list, ids of at most 64 "
            "characters, units of at most 32 characters, sources and labels of at most 500 characters, input numbers of at most 256 bits in "
            "numerator and denominator, durations and rate periods of at most 1000000000 seconds and weights of at most 1000 kg.") in DOC
    assert "at most 200 findings" in DOC and "a decimal with 12 places" in DOC


def test_the_page_says_what_it_does_not_do_and_the_privacy_rule():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never diagnoses.", "it does not identify a person or remains", "it does not match dental or skeletal records",
                 "it says nothing about a person's mental state or sanity", "it gives no recommended doses", "A reference range is not a diagnosis",
                 "It holds no medical reference values of its own.", "a float is refused because it is not exact", "private by default (#1849)",
                 "(#1996)", "Not built yet, on purpose", "invented records only"):
        assert text in DOC, text
    assert "not a diagnosis" in R.NOTE_NOT_DIAGNOSIS and "#1849" in R.NOTE_PRIVATE and "#1996" in R.NOTE_EXPERT
    assert "no recommended doses" in R.NOTE_DOSE and "not a diagnosis" in R.NOTE_RANGE


def test_the_stature_section_names_its_sources_and_says_why_there_is_no_table():
    for text in ("SWGANTH", "08/02/2012", "revision 1", "2026-12-20", "Jeong", "doi:10.1093/fsr/owad008", "prints no standard errors",
                 "the caller supplies the formula", "not a full prediction interval", "interval, not range", "No age correction is applied",
                 "medial malleolus", "does not identify a person or remains", "k is 2 unless given, a choice of this module"):
        assert text in DOC, text
    assert "08/02/2012" in R.STATURE_GUIDANCE["source_date"] and "2026-12-20" in R.STATURE_GUIDANCE["source_date"]
