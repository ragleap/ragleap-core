"""docs/court-timelines.md says what core/court/timelines.py does: functions, error codes, limits, answers, what it does not do."""
import inspect
import pathlib
import re

from core.court import timelines as T

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-timelines.md").read_text()
LOW = " ".join(DOC.lower().split())
SRC = inspect.getsource(T)
PUBLIC = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
CODES = ["no_events", "too_many_events", "bad_event", "duplicate_id", "bad_place", "bad_statements", "too_many_statements", "bad_statement", "bad_source",
         "unknown_event", "bad_time", "mixed_timezones", "bad_seconds", "bad_bounds", "bad_speed", "bad_travel", "out_of_range", "same_event"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["check_alibi", "solve_timeline"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
        assert ('"%s"' % code) in SRC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_status_words_open_kinds_and_verdicts_in_the_page_are_the_ones_in_the_code():
    for word in ("satisfiable", "unsatisfiable", "underdetermined", "order", "bound", "travel", "possible", "unclear", "impossible", "not_checked"):
        assert ("`%s`" % word) in DOC, word
        assert ('"%s"' % word) in SRC, word
    for kind in ("at", "duration", "gap", "same", "travel", "from_point", "to_point"):
        assert ("`%s`" % kind) in DOC, kind


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (T.MAX_EVENTS, T.MAX_STATEMENTS) == (100, 400)
    for text in ("%d events" % T.MAX_EVENTS, "%d statements" % T.MAX_STATEMENTS, "64 characters", "500 characters", "100 characters", "32 characters",
                 "1000000000 seconds"):
        assert text in DOC, text


def test_the_page_says_what_it_does_and_does_not_do():
    for text in (
        "library only, nothing calls it yet",
        "removing any one of them leaves a set that does not conflict",
        "not the smallest",
        "there may be other conflicts",
        "first in id order",
        "still open",
        "a float is refused",
        "microsecond",
        "leap seconds are not counted",
        "the speed limit is the caller's assumption",
        "never a conflict",
        "no built-in rule",
        "either-or",
        "it says nothing about who was where",
        "`check_timeline` is unchanged",
    ):
        assert text in LOW, text
    assert "`mixed_timezones`" in DOC and "zone" in LOW and "`underdetermined`" in DOC
    assert "different order of the same statements" not in LOW and "depends on input order" not in LOW


def test_the_page_says_how_journeys_windows_and_digits_are_handled():
    for text in (
        "other sets may exist",
        "computed with the shortest travel time",
        "near-identical places",
        "ascii only",
        "overlapping events at one place are `possible`",
    ):
        assert text in LOW, text
    assert "`forensics.parse_number`" in DOC and "`bad_travel`" in DOC


def test_the_page_never_judges_a_person():
    assert re.findall(r"\b(lied|liar|lying|guilty|innocent)\b", LOW) == []


def test_the_page_says_how_the_alibi_check_meets_one_place_and_the_calendar_edge():
    assert "every list in the result is in id order" not in LOW and "in id order" in LOW
    assert "`directions` is empty" in DOC
    unclear = [line for line in DOC.splitlines() if line.startswith("- `unclear`")]
    assert len(unclear) == 1 and "1 to 9999" in unclear[0]
    sentences = re.split(r"(?<=\.) ", LOW)
    assert any("`check_alibi`" in x and "`out_of_range`" in x for x in sentences)


def test_the_page_says_when_to_use_which_travel_check():
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    assert "When to use which travel check" in headings
    assert headings.index("What it is for") < headings.index("When to use which travel check") < headings.index("Events and statements")
    assert "(court-geometry.md)" in DOC
    for text in (
        "use `feasible_travel` when the evidence gives two places, one elapsed time in seconds and a speed limit",
        "it cannot name statements that conflict",
        "the journey goes one way",
        "it tries both orders",
        "none of them says who was where",
    ):
        assert text in LOW, text
    assert "exact travel time" not in LOW
    assert "geometry.feasible_travel(" in SRC
