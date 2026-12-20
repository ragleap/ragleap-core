"""docs/court-engineering-checks.md says what core/court/engineering_checks.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import engineering_checks as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-engineering-checks.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
CODES = ["bad_entries", "bad_entry", "unknown_field", "missing_field", "bad_name", "bad_ref", "bad_weight", "bad_arm", "bad_nominal",
         "bad_plus", "bad_minus", "bad_watts", "bad_direction", "bad_count", "bad_unit", "mixed_units", "bad_envelope", "bad_point",
         "envelope_not_simple", "bad_source", "bad_total_weight", "bad_voltage", "bad_rating", "bad_time", "bad_value",
         "bad_max_rate", "time_not_increasing", "too_big"]


def _codes_in_source():
    return set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | set(re.findall(r'\("(bad_[a-z_]+)", ', SRC))


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["electrical_load", "parameter_jumps", "tolerance_stack", "weight_and_balance"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    assert _codes_in_source() == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    bullets = [line.split(":", 1)[0] for line in section.splitlines() if line.startswith("- `")]
    listed = {code for head in bullets for code in re.findall(r"`([a-z_]+)`", head)}
    assert listed == set(CODES)


def test_fields_and_choices_are_the_ones_in_the_code():
    for field in sorted(set(C.ITEM_FIELDS) | set(C.ENVELOPE_FIELDS) | set(C.DIMENSION_FIELDS) | set(C.LOAD_FIELDS)
                        | set(C.SAMPLE_FIELDS) | set(C.RATE_FIELDS)):
        assert f"`{field}`" in DOC, field
    for word in (*C.POSITIONS, *C.STATUSES):
        assert f"`{word}`" in DOC, word
    assert C.DIRECTIONS == (1, -1) and "the whole number 1 (adds to the stack) or -1 (takes away)" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (C.MAX_ITEMS, C.MAX_DIMENSIONS, C.MAX_LOADS, C.MAX_POINTS, C.MAX_VALUE_BITS, C.MAX_BITS, C.MAX_COUNT, C.MAX_NAME, C.MAX_UNIT,
            C.MAX_SOURCE, C.BOUND_PLACES, C.MAX_SAMPLES, C.MAX_ROWS) == (500, 200, 200, 100, 256, 20000, 10000, 60, 20, 500, 12, 5000, 100)
    assert C.geometry.MAX_ABS == 10 ** 12
    assert ("At most 500 items, 200 dimensions, 200 loads and 5000 samples per list (2 samples at least), at most 100 jump rows (then `truncated` is true), and envelopes of 3 to 100 corners with coordinates of at most 10^12. "
            "Numbers with more than 256 bits are refused, and a list whose common denominator has more than 20000 bits is refused with `too_big`") in DOC
    assert "Names hold at most 60 characters, units 20 and sources 500." in DOC
    assert "a whole number from 1 to 10000" in DOC and "a bracket of two 12-place decimals" in DOC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("A float is refused because it is not exact", "This module holds no reference table and knows no limit of its own",
                 "never says what caused an accident, a failure or a fire", "never names a person", "never a person's name",
                 "`combine_intervals` in `core/court/intervals.py`", "`combine_dimensioned_intervals` in `core/court/dimensions.py`", "(#1996)",
                 "`point_in_polygon` and `polygon_area` in `core/court/geometry.py`", "`frame_timing` and `sampling_check` in `core/court/signals.py`",
                 "fatigue-life estimates from S-N data", "hardness, composition and fracture data", "indicator matching and hash checks",
                 "Nothing here tests, probes or reaches any system (#1999)", "The RSS range is an estimate, not a limit",
                 "counts as within it", "power factor 1", "does not say whether a fuse opened", "FAA-H-8083-1B, 2016",
                 "a signal and not a conclusion", "`check_track` in `core/court/tracks.py`"):
        assert text in DOC, text


def test_the_page_has_no_dashes_or_blaming_words():
    assert "\u2014" not in DOC and "\u2013" not in DOC and " -- " not in DOC
    low = DOC.lower()
    for word in ("the cause was", "guilty", "negligent", "to blame", "robust", "comprehensive", "leverage", "seamless"):
        assert word not in low, word
