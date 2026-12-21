"""docs/court-human-factors.md says what core/court/human_factors.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import human_factors as H

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-human-factors.md").read_text()
SRC = inspect.getsource(H)
PUBLIC = sorted(n for n, f in inspect.getmembers(H, inspect.isfunction) if not n.startswith("_") and f.__module__ == H.__name__)
CODES = ["bad_alarms", "bad_alarm", "bad_actions", "bad_action", "bad_id", "bad_type", "bad_answered_by", "bad_ref", "bad_time",
         "duplicate_id", "too_big", "bad_window", "bad_response", "bad_reference", "bad_source", "bad_bounds", "bad_source_date",
         "bad_checklist", "bad_steps", "bad_step", "bad_lines", "bad_line", "bad_amount", "bad_quantity", "bad_unit_price", "bad_total"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_dashes_that_read_as_generated():
    for path in (DOC, SRC):
        assert "\u2013" not in path and "\u2014" not in path


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["alarm_response", "checklist_compare", "form_arithmetic", "reaction_bounds"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1].split("\n## ", 1)[0]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_statuses_and_relations_are_the_ones_in_the_code():
    for word in (*H.STATUSES, *H.RELATIONS):
        assert f"`{word}`" in DOC, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (H.MAX_ALARMS, H.MAX_ACTIONS, H.MAX_ANSWERS, H.MAX_SECONDS) == (500, 2000, 50, 1000000)
    assert (H.MAX_STEPS, H.MAX_STEP_TEXT, H.MAX_SOURCE, H.MAX_LINES, H.MAX_AMOUNT, H.MAX_BITS) == (500, 200, 500, 2000, 10 ** 15, 20000)
    assert ("At most 2000 form lines; each amount, quantity and unit price at most 1000000000000000 in size, with a denominator of at most "
            "1000000000000000; a form whose common denominator passes 20000 bits is refused as `too_big`.") in DOC
    assert "At most 500 expected steps and 500 recorded steps, step texts of at most 200 printable characters and sources of at most 500." in DOC
    assert "At most 500 alarms, 2000 actions and 50 action types in one `answered_by` list (more is refused as `too_big`). Windows of at most 1000000 seconds" in DOC
    assert "Response times and perception-reaction bounds from 0 to 1000000 seconds." in DOC


def test_result_keys_are_described():
    for key in ("matched", "out_of_order", "missing", "duplicated", "extra", "same_as_expected", "line_matches", "total_matches",
                "line_amount", "form_total"):
        assert f"`{key}`" in DOC, key


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("never judges a person's competence, never assigns blame and never names a cause", "A gap in the record is not proof",
                 "matching a bullet or a cartridge case to a weapon", "handwriting and signature opinion", "anything about making or using weapons",
                 "a float is refused because it is not exact", "none is taken from a published accident report",
                 "The module holds no range of its own.", "not a conclusion about this person", "it is not a published value",
                 "not proof that it was altered", "belong to #1977 and are not built here", "are not built yet"):
        assert text in DOC, text
