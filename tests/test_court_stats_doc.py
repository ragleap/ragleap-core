"""docs/court-stats.md says what core/court/stats.py does: functions, error codes, limits, notes."""
import inspect
import pathlib
import re

from core.court import stats as S

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-stats.md").read_text()
SRC = inspect.getsource(S)
PUBLIC = sorted(n for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__)
CODES = ["bad_trials", "bad_successes", "bad_probability", "bad_alternative", "too_big", "bad_counts", "bad_groups", "bad_values", "too_many_splits", "bad_alpha",
         "bad_tests", "bad_method", "bad_pvalues", "bad_tests_tried", "bad_boundary", "bad_width", "no_p_values_near_the_boundary", "bad_confidence", "zero_cell",
         "bad_min_n", "too_few_values"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["adjust_p_values", "benford_first_digit", "binomial_test", "caliper_test", "family_wise_error", "fisher_exact", "permutation_test",
                             "risk_comparison", "wilson_interval"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_methods_alternatives_and_confidence_levels_are_the_ones_in_the_code():
    for word in S.METHODS + S.ALTERNATIVES:
        assert ("`%s`" % word) in DOC, word
    for level in S.Z:
        assert level in DOC, level
    assert "`90`, `95`, `99` or `99.9` percent" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (S.MAX_TRIALS, S.MAX_TABLE_TOTAL, S.MAX_COMBINATIONS, S.MAX_VALUES, S.MAX_PVALUES, S.MAX_TESTS, S.MIN_BENFORD, S.PRECISION, S.MAX_BITS, S.MAX_SHOWN_BITS) == (
        2000, 5000, 200000, 5000, 1000, 1000, 100, 60, 20000, 12000)
    assert ("At most 2000 trials, a 2 by 2 table of 5000 observations, 200000 splits, 5000 values, 1000 p-values, 1000 tests, and a size guard of 20000 bits for the "
            "exact probabilities") in DOC
    for text in ("computed with 60 digits", "more than 12000 bits", "more than 200000 splits", "At least 100 usable numbers", "0.05 with a width of 0.005", "p (1/2 unless given)", "8 degrees of freedom",
                 "`too large to show`"):
        assert text in DOC, text
    assert 'boundary="0.05", width="0.005"' in inspect.getsource(S.caliper_test).replace("'", '"') and 'p="1/2"' in inspect.getsource(S.binomial_test)


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC
    assert "A p-value is the chance of a result at least this extreme if the assumptions hold. It is not the chance that the hypothesis is true" in DOC
    assert "a small p-value does not show that an effect is large or important" in DOC
    assert "a float is refused because it is not exact" in DOC
    assert "tests that were run but not reported count against every finding" in DOC
    assert "It is a signal for a human, not proof." in DOC and "Nothing here decides anything about a person." in DOC
    assert S.NOTE_P.startswith("A p-value is the chance of a result at least this extreme if the assumptions hold.")
