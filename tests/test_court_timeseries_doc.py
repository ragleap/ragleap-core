"""docs/court-timeseries.md says what core/court/timeseries.py does: functions, error codes, limits, notes."""
import inspect
import pathlib
import re

from core.court import timeseries as T

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-timeseries.md").read_text()
SRC = inspect.getsource(T)
PUBLIC = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
CODES = ["bad_values", "bad_base", "bad_min_segment", "bad_shuffles", "bad_seed", "bad_tests_tried", "bad_threshold", "bad_alternative",
         "no_spread", "too_big"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["anomalies", "change_point", "compare_periods"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert f"`{code}`" in DOC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (T.MIN_POINTS, T.MAX_POINTS, T.MAX_SHUFFLES, T.MAX_WORK, T.MAX_TESTS, T.MAX_SEED, T.DEFAULT_SHUFFLES, T.DEFAULT_SEED, T.DEFAULT_THRESHOLD) == (
        4, 2000, 5000, 2000000, 1000, 4294967296, 999, 1982, "3")
    assert ("At least 4 points in a series for `change_point` and in a base for `anomalies`, at most 2000 points, at most 5000 shuffles, at most "
            "1000 tests tried and a seed from 0 to 4294967296. The points times the shuffles may not exceed 2000000, and the shuffle tests refuse "
            "numbers whose common denominator has more than 20000 bits.") in DOC
    assert T.MAX_BITS == 20000 and "`too large to show`" in DOC and "more than 12000 bits" in DOC
    for text in ("(999 unless given)", "(1982 unless given)", "(2 unless given)", "(3 unless given)", "at most 200000 splits"):
        assert text in DOC, text
    assert "min_segment=2" in inspect.getsource(T.change_point)


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC
    assert "It does not say why, and it is not proof of any cause." in DOC and "does not say why, and it is not proof of any cause." in T.NOTE_WHY
    assert "a float is refused because it is not exact" in DOC
    assert "Nothing here decides anything about a person." in DOC
    assert "the same input always gives the same answer" in DOC
    assert "are in `core/court/trends.py` (see court-trends.md). Not built yet: seasonality (#1982)." in DOC
