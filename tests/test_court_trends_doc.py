"""docs/court-trends.md says what core/court/trends.py does: functions, error codes, limits, notes."""
import inspect
import pathlib
import re

from core.court import trends as R

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-trends.md").read_text()
SRC = inspect.getsource(R)
PUBLIC = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
CODES = ["bad_values", "bad_times", "bad_lengths", "bad_max_lag", "bad_confidence", "bad_alternative", "bad_shuffles", "bad_seed",
         "bad_tests_tried", "no_spread", "too_big"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["lagged_correlation", "mann_kendall", "theil_sen"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert f"`{code}`" in DOC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (R.MIN_POINTS, R.MAX_POINTS, R.MAX_PAIRS, R.MAX_WORK, R.MAX_SHUFFLES, R.MAX_TESTS, R.MAX_SEED, R.MAX_BITS, R.MAX_VALUE_BITS,
            R.MIN_OVERLAP, R.R_PLACES, R.DEFAULT_CONFIDENCE, R.DEFAULT_SHUFFLES, R.DEFAULT_SEED) == (
        3, 2000, 200000, 2000000, 5000, 1000, 4294967296, 20000, 2000, 3, 12, "0.95", 999, 1982)
    assert ("At least 3 points in every series and at most 2000. A single number may not have more than 2000 bits in its numerator or "
            "denominator. The exact distribution of S is used only while 2 times the points times the untied pairs is at most 2000000, which "
            "is 126 points without ties;") in DOC
    assert ("`theil_sen` takes at most 200000 pairs, which is 632 points. At most 5000 shuffles, at most 1000 tests tried and a seed from 0 "
            "to 4294967296. In `lagged_correlation` every lag keeps at least 3 pairs, and the shuffles times the pairs over all lags times the "
            "size of the numbers may not exceed 2000000. The size is 1 plus the bits of the longest number, written as a whole number over the "
            "common denominator, divided by 64 and rounded down, so long numbers allow fewer shuffles. Numbers whose common denominator has "
            "more than 20000 bits are refused.") in DOC
    assert "1 + max(v.bit_length() for v in xi + yi) // 64" in SRC
    for text in ("(999 unless given)", "(1982 unless given)", "(0.95 unless given)", "cut, not rounded, to 12 decimal places"):
        assert text in DOC, text


def test_the_point_counts_in_the_page_are_the_edges_of_the_limits():
    def kendall_ok(n):
        return R._kendall_work(n, n * (n - 1) // 2) <= R.MAX_WORK
    assert kendall_ok(126) and not kendall_ok(127)
    assert 632 * 631 // 2 <= R.MAX_PAIRS < 633 * 632 // 2
    assert R.mann_kendall([str(i) for i in range(126)])["ok"] is True
    assert R.mann_kendall([str(i) for i in range(127)])["error"] == "too_big"


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC
    assert "It does not say why, and it is not proof of any cause." in DOC and "does not say why, and it is not proof of any cause." in R.NOTE_WHY
    assert "a float is refused because it is not exact" in DOC
    assert "Nothing here decides anything about a person." in DOC
    assert "the same input always gives the same answer" in DOC
    assert "No normal approximation is used." in DOC
    assert "Not built yet: seasonality" in DOC
    assert "cross-correlations can indicate spurious relationships because of autocorrelation" in DOC and R.NOTE_SPURIOUS.endswith(
        "cross-correlations can indicate spurious relationships because of autocorrelation.")


def test_the_sources_are_named():
    for text in ("OEIS A008302", "D.R. Helsel and R.M. Hirsch (2002)", "Table B8 (p. 467)", "Example 1 (pp. 267 and 273-274)",
                 "doi:10.3758/s13428-015-0611-2"):
        assert text in DOC, text
