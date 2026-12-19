"""docs/court-tracks.md says what core/court/tracks.py does: functions, error codes, limits, choices and what it does not do."""
import inspect
import pathlib
import re

from core.court import tracks as T

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-tracks.md").read_text()
SRC = inspect.getsource(T)
PUBLIC = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
CODES = ["bad_fixes", "too_few_fixes", "too_big", "bad_fix", "bad_ref", "bad_time", "bad_latitude", "bad_longitude", "bad_speed", "bad_source",
         "bad_gap", "bad_order", "bad_hours", "bad_velocity", "geometry_refused"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["check_track", "drift_box", "gap_reach"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_checks_verdicts_and_corners_are_the_ones_in_the_code():
    for word in (*T.SPEED_CHECKS, *T.GAP_VERDICTS, *T.CORNERS, *T.FIX_KEYS, *T.INTERVAL_KEYS, *T.COMPONENT_KEYS):
        assert f"`{word}`" in DOC, word
    for key in ("out_of_order", "gaps", "too_fast", "unclear", "same_time", "speed_range_mps", "slack_m", "possible_area", "semi_major_m",
                "semi_minor_m_at_most", "nearest_m", "farthest_m", "would_narrow"):
        assert f"`{key}`" in DOC and re.search(rf'"{key}"|\b{key}=', SRC), key


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (T.MAX_FIXES, T.MAX_SECONDS, T.MAX_SPEED_MPS, T.MAX_HOURS, T.MAX_DRIFT_MPS, T.MAX_DISPLACEMENT_M, T.PRECISION) == (
        500, 10 ** 9, 10 ** 6, 720, 10, 500000, 70)
    assert ("At most 500 fixes in a track and at least 2. Speeds above 0 and at most 1000000 m/s. Gaps and legs of at most 1000000000 seconds. "
            "Drift of at most 720 hours, velocity components from -10 to 10 m/s, corners at most 500000 m from the start. "
            "Sources of at most 500 characters.") in DOC
    for text in ("radius 6371008.8 m", "70 digits", "half a percent", "12 places", "12000 bits"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("a float is refused because it is not exact", "a time without an offset is refused", "is a signal and not a conclusion",
                 "This does not say which.", "It says nothing about who was where", "a qualified human expert signs anything that names a cause, a person or a match",
                 "Nothing here identifies a person", "flight plan parsing, live feeds", "satellite and aerial imagery", "This is a bounding sketch.", "SAROPS",
                 "does not check that the source says what the caller claims", "Under these assumptions the calculation gives"):
        assert text in DOC, text
    assert T.NOTE_SIGNAL.endswith("This does not say which.") and "SAROPS" in T.NOTE_SKETCH
