"""docs/court-graph.md says what core/court/graph.py does: functions, error codes, limits, notes."""
import inspect
import pathlib
import re

from core.court import graph as G

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-graph.md").read_text()
SRC = inspect.getsource(G)
PUBLIC = sorted(n for n, f in inspect.getmembers(G, inspect.isfunction) if not n.startswith("_") and f.__module__ == G.__name__)
CODES = ["bad_edges", "bad_edge", "unknown_field", "bad_item", "bad_ref", "bad_amount", "bad_unit", "bad_directed", "bad_max_length", "bad_limit",
         "unknown_item", "missing_amount", "mixed_units", "bad_expected"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["components", "cycles", "flow_balance", "paths"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert f"`{code}`" in DOC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_fields_and_numbers_in_the_page_are_the_ones_in_the_code():
    for field in sorted(G._FIELDS):
        assert f"`{field}`" in DOC, field
    assert (G.MAX_EDGES, G.MAX_RESULTS, G.MAX_LENGTH, G.MAX_STEPS, G.MAX_UNIT) == (2000, 100, 12, 200000, 20)
    assert ("At most 2000 links, 100 results per list, 12 steps per path or loop, and 200000 search steps; a search that reaches the step "
            "limit stops and says it was truncated. A unit is at most 20 characters.") in DOC
    assert "(12 unless given)" in DOC and "(100 unless given)" in DOC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC
    for note in (G.NOTE_LINK, G.NOTE_HUB, G.NOTE_LOOP):
        assert note in DOC, note
    assert "never reads across cases (#1936)" in DOC
    assert "no centrality, no communities and no link prediction" in DOC
    assert "Nothing here decides anything about a person." in DOC
    assert "a float is refused because it is not exact" in DOC.lower()


def test_the_page_says_how_long_numbers_are_shown():
    assert "`too large to show`" in DOC and "more than 12000 bits" in DOC
