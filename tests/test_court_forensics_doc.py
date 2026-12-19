"""docs/court-forensics.md describes every public checker, in the same terms as the code."""
import inspect
import pathlib

from core.court import forensics as f

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-forensics.md").read_text()
PUBLIC = [n for n, fn in inspect.getmembers(f, inspect.isfunction) if not n.startswith("_") and fn.__module__ == f.__name__]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_public_function_has_a_section_and_nothing_else_does():
    heads = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    named = [n for h in heads for n in h.split(" and ") if n in PUBLIC or "_" in n]
    assert sorted(set(named)) == sorted(PUBLIC), (named, PUBLIC)


def test_the_numbers_in_the_page_are_the_limits_in_the_code():
    for text in ("500 characters", "200 syntax nodes", "20000 bits", "400 characters", "-64 to 64", "30 places", "10000 values", "2000 events",
                 "5 million characters", "shorter than 8 characters", "exponent up to 30", "up to 20000 digits"):
        assert text in DOC, text
    assert (f.MAX_EXPRESSION, f.MAX_NODES, f.MAX_BITS, f.MAX_NUMBER_TEXT, f.MAX_EXPONENT, f.MAX_PLACES, f.MAX_VALUES, f.MAX_EVENTS,
            f.MAX_TEXT, f.MIN_QUOTE) == (500, 200, 20000, 400, 64, 30, 10000, 2000, 5_000_000, 8)
    assert f.MAX_RUN_DIGITS == 20000


def test_every_error_code_the_page_names_exists_in_the_code():
    for code in ("syntax_not_allowed", "function_not_allowed", "empty", "too_long", "too_complex", "too_big", "division_by_zero",
                 "exponent_not_allowed", "not_a_number", "not_an_expression", "dimension_mismatch", "unknown_unit", "unreadable_number"):
        assert ("`%s`" % code) in DOC and ('"%s"' % code) in inspect.getsource(f), code
    for code in ("duplicate_id", "bad_time", "end_before_start", "mixed_timezones", "overlap", "unknown_event", "bad_constraint", "order_violation"):
        assert "`%s`" % code in DOC and ('"%s"' % code) in inspect.getsource(f), code


def test_the_page_says_what_they_do_not_do_and_that_nothing_calls_them_yet():
    assert "no model, no network, no files" in DOC and "Nothing calls them yet" in DOC
    assert "They do not prove that an answer is right." in DOC
