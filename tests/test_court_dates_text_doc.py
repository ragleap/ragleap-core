"""docs/court-dates-text.md says what core/court/dates_text.py does: functions, conventions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import dates_text as T

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-dates-text.md").read_text()
SRC = inspect.getsource(T)
PUBLIC = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
CODES = ["bad_text", "bad_conventions", "unknown_form", "no_valid_reading", "bad_unit", "bad_marks", "too_big"]
FUNCTIONS = ["compare_texts", "normalize_date", "number_consistency"]
REASONS = ["two_digit_year_needs_pivot", "year_digits", "year_out_of_range", "month_digits", "month_out_of_range", "day_digits",
           "day_out_of_range", "ordinal_suffix_mismatch"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_or_curly_quotes():
    for text in (DOC, SRC):
        for mark in ("\u2013", "\u2014", "\u2018", "\u2019", "\u201c", "\u201d"):
            assert mark not in text, mark


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(FUNCTIONS)
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) - {"field", "a", "b", "unknown", "a_marks", "b_marks", "work", "compare_texts",
                                                          "number_consistency"} == in_source


def test_every_reason_field_and_choice_is_named_in_the_page():
    for reason in REASONS:
        assert f"`{reason}`" in DOC, reason
        assert f'"{reason}"' in SRC, reason
    for word in (*T.DATE_FIELDS, *T.ORDERS, *T.UNITS, *T.DECIMAL_MARKS, *T.MARK_FIELDS, *T.ORDINAL_SUFFIXES, "iso_8601", "numeric",
                 "month_name"):
        assert f"`{word}`" in DOC, word
    for word in ("form", "conventions", "readings", "dates", "count", "ambiguous", "dropped", "orders_not_tried", "signals", "summary",
                 "assumptions", "notes", "ambiguous_date", "two_digit_year", "days_in_month", "changes", "op", "inserted", "deleted",
                 "changed", "a_tokens", "b_tokens", "a_chars", "b_chars", "a_text", "b_text", "matched_tokens", "counts", "identical",
                 "identical_after_nfc", "ratio", "exact", "decimal", "marks", "a_numbers", "b_numbers", "distinct_values",
                 "matched_values", "differences", "value", "a_count", "b_count", "a_positions", "b_positions", "unreadable",
                 "number_mismatch", "unreadable_number"):
        assert f"`{word}`" in DOC, word
        assert f'"{word}"' in SRC, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (T.MAX_DATE_TEXT, T.MAX_SOURCE, T.MIN_PIVOT, T.MAX_PIVOT, T.MIN_YEAR, T.MAX_YEAR) == (64, 500, 1, 9900, 1, 9999)
    assert (T.MAX_TEXT, T.MAX_TOKENS, T.MAX_WORK, T.MAX_NUMBER_TEXT) == (200_000, 20_000, 50_000_000, 100)
    assert ("Date texts of at most 64 characters, sources of at most 500 characters, a pivot from 1 to 9900 and dates in the years 1 to "
            "9999. Texts of at most 200000 characters and at most 20000 tokens each. Before difflib runs, the work bound (3 times the tokens "
            "of a plus the pairs of equal tokens) times (the smallest of the tokens of a, the tokens of b and the pairs, plus 1) may not "
            "exceed 50000000") in DOC
    assert "A number longer than 100 characters is listed as unreadable." in DOC


def test_the_page_names_its_sources_and_examples():
    for text in ("https://www.w3.org/International/questions/qa-date-format", "latest edit 2016-01-22",
                 "https://www.rfc-editor.org/rfc/rfc3339.txt", "https://docs.python.org/3/library/difflib.html", "fetched on 2026-12-20",
                 "2003-04-02, 2002-04-03 and 2002-03-04", "The page states only 2003-04-02", "1900-02-29 and 2100-02-29",
                 "2.0*M / T", "`qabxcd` against `abycdf`", "ratio 1/4", "derived by the test, not published", "2/5 one way and 3/5 the other",
                 "The tests for this function are synthetic."):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for note in (T.NUMBER_NOTE, T.COMPARE_NOTE):
        assert note in DOC, note
    for text in ("It never guesses a locale", "It never names or identifies a person", "issue #1992, which is gated",
                 "name normalization", "authorship or style comparison", "dating a document by its spelling, units or coinage",
                 "translation checks beyond numbers", "under these stated conventions the calculation gives X", "None has a default",
                 "not a finding"):
        assert text in DOC, text
