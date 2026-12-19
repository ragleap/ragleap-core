"""docs/court-provenance.md says what core/court/provenance.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import provenance as P

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-provenance.md").read_text()
SRC = inspect.getsource(P)
PUBLIC = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
CODES = ["bad_object", "bad_entries", "too_big", "bad_entry", "bad_ref", "bad_holder", "bad_date", "bad_period"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["provenance_gaps"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) - {"index", "field", "from", "to"} == in_source


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (P.MAX_ENTRIES, P.MAX_REPORTED, P.MAX_ID, P.MIN_YEAR, P.MAX_YEAR) == (500, 1000, 64, 1, 9999)
    assert ("At most 500 entries, at most 1000 overlaps listed (all are counted), ids of at most 64 characters, and dates in the years 1 to 9999."
            in DOC)


def test_the_result_keys_and_kinds_are_named_in_the_page():
    for word in ("certain", "possible", "gaps", "gap_days", "overlaps", "overlaps_total", "overlaps_truncated", "inconsistent",
                 "entries_outside_period", "documented_days", "documented_share", "under_every_reading", "under_some_reading",
                 "shared_under_every_reading", "shared_under_some_reading", "summary", "assumptions", "notes", "ref", "holder", "from", "to"):
        assert f"`{word}`" in DOC, word
        assert f'"{word}"' in SRC, word


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It is a signal for a researcher, not evidence of theft, loss or wrongdoing.", "This code never names a person",
                 "a qualified human expert signs any finding that names a holder or a match (#1996)", "never a fixed value",
                 "statute and precedent citation checks", "deadline and limitation arithmetic", "radiocarbon",
                 "text comparison", "`timelines.solve_timeline` already does this", "One shared day between two holders is read as a hand-over",
                 "Each date of each entry is read on its own", "proleptic Gregorian"):
        assert text in DOC, text
    assert P.GAP_NOTE in DOC and P.OVERLAP_NOTE.split(" It")[0] in DOC.replace("; it", ". It")
    assert P.HOLDER_NOTE.startswith("Holders are opaque ids. This code never names a person")
