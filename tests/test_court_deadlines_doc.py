"""docs/court-deadlines.md says what core/court/deadlines.py does: functions, conventions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import deadlines as D

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-deadlines.md").read_text()
SRC = inspect.getsource(D)
PUBLIC = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)
CODES = ["bad_date", "bad_amount", "bad_unit", "too_big", "bad_rules", "bad_weekend", "bad_holidays", "bad_holiday", "bad_range", "bad_period", "out_of_range"]
FUNCTIONS = ["add_period", "limitation_check", "working_days_between"]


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
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) - {"field", "index", "start", "a", "b", "unknown", "event_date", "filed_date"} == in_source


def test_every_convention_and_choice_is_named_in_the_page():
    for field in D.RULE_FIELDS:
        assert f"`{field}`" in DOC, field
    for choices in (*D.CHOICES.values(), D.UNITS, D.WEEKDAYS):
        for word in choices:
            assert f"`{word}`" in DOC, word
    for word in ("period_end", "result", "result_weekday", "rolled_days", "conventions", "steps", "summary", "assumptions", "notes",
                 "working_days", "both_ends_included", "start_excluded", "both_ends_excluded", "calendar_days", "weekend_days",
                 "holidays_on_working_days", "holidays_on_weekend_days", "last_day", "filing_position", "margin_days", "not_modelled"):
        assert f"`{word}`" in DOC, word
        assert f'"{word}"' in SRC, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert D.MAX_AMOUNT == {"days": 36600, "weeks": 5230, "months": 1200, "years": 100}
    assert (D.MAX_HOLIDAYS, D.MAX_SPAN_DAYS, D.MAX_SOURCE, D.MAX_NAME) == (1000, 36600, 500, 200)
    assert ("At most 36600 days, 5230 weeks, 1200 months or 100 years in a period, at most 1000 holidays, at most 36600 days from `a` to `b`, "
            "sources of at most 500 characters, holiday names of at most 200 characters, and dates in the years 1 to 9999.") in DOC


def test_the_page_names_its_sources_and_examples():
    for text in ("https://www.law.cornell.edu/rules/frcp/rule_6", "https://www.justice.gov.uk/courts/procedure-rules/civil/rules/part02",
                 "fetched on 2026-12-20", "Tuesday 4 September 2007", "Friday 31 August", "Tuesday 22 April", "Monday 21 April",
                 "Monday 16 October", "30 October", "16 October", "Tuesday 14 October", "the 14th day after a Monday is a Monday",
                 "Neither source states a month-end convention"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    assert D.NOTE_ADVICE in DOC
    for word in ("before", "on", "after"):
        assert f"`{word}`" in DOC, word
    for text in ("It is not legal advice; a lawyer decides.", "It has no built-in rule, calendar or holiday list",
                 "statute and precedent citation checks", "They need a source database", "It does not count hours",
                 "under these stated rules the calculation gives X", "None has a default", "It never says a claim can or cannot go ahead",
                 "tolling", "a discovery rule", "minority", "disability", "agreements between the parties"):
        assert text in DOC, text
