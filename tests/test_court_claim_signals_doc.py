"""docs/court-claim-signals.md says what core/court/claim_signals.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import claim_signals as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-claim-signals.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
CODES = ["bad_entries", "bad_entry", "unknown_field", "missing_field", "bad_ref", "bad_claim", "bad_policy", "bad_claimant", "bad_address",
         "bad_bank_account", "bad_phone", "bad_repairer", "bad_provider", "bad_date", "bad_amount", "bad_unit", "bad_event", "duplicate_claim",
         "duplicate_start", "duplicate_cancel", "missing_start", "bad_policy_dates", "bad_keys", "bad_min_claims", "bad_limit", "bad_band",
         "mixed_units", "too_big", "bad_window", "bad_source"]


def _codes_in_source():
    return set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | set(re.findall(r'\("(bad_[a-z_]+)", ', SRC))


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["amount_patterns", "claim_timing", "repeated_claimants", "typology_signals"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    assert _codes_in_source() == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    bullets = [line.split(":", 1)[0] for line in section.splitlines() if line.startswith("- `")]
    listed = {code for head in bullets for code in re.findall(r"`([a-z_]+)`", head)}
    assert listed == set(CODES)


def test_fields_and_events_are_the_ones_in_the_code():
    for field in sorted(C._CLAIM_FIELDS | C._POLICY_FIELDS):
        assert f"`{field}`" in DOC, field
    assert "from `claimant`, `address`, `bank_account`, `phone`, `repairer` and `provider`" in DOC
    assert C.CLAIM_KEYS == ("claimant", "address", "bank_account", "phone", "repairer", "provider")
    for event in C.EVENTS:
        assert f"`{event}`" in DOC, event


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (C.MAX_ENTRIES, C.MAX_GROUPS, C.MAX_WINDOW, C.MAX_SOURCE, C.F.MAX_BITS) == (2000, 500, 3660, 500, 20000)
    assert ("At most 2000 records per list, at most 500 items in each result list (then `truncated` is true), and windows of 0 to 3660 days. "
            "Amounts whose common denominator has more than 20000 bits are refused with `too_big`, so every exact sum stays cheap. "
            "A source is printable text of 1 to 500 characters.") in DOC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("a signal to review, not proof", "`false_positive_rate` set to `None`", '"not measured"', "A made-up rate would look like evidence",
                 "never names a person", "A float is refused because it is not exact", "This module holds no reference table and knows no threshold",
                 "(#1996)", "is a fact of the records"):
        assert text in DOC, text
    assert "not measured" in C.NOT_MEASURED and C.NOTE_SIGNAL.startswith("A signal to review, not proof.")


def test_every_typology_and_source_is_on_the_page():
    signals = C.typology_signals()["signals"]
    rows = [line for line in DOC.split("## typology_signals", 1)[1].split("## Sources", 1)[0].splitlines() if line.startswith("| `")]
    assert [re.match(r"\| `([a-z_]+)`", line)[1] for line in rows] == [t["id"] for t in signals]
    for t in signals:
        row = next(line for line in rows if line.startswith(f"| `{t['id']}`"))
        for check in t["checks"]:
            assert f"`{check}`" in row, (t["id"], check)
        if not t["checks"]:
            assert row.endswith("| not built |"), t["id"]
    sources = DOC.split("## Sources", 1)[1].split("## Limits", 1)[0]
    for source in C.SOURCES.values():
        assert source["title"] in sources and source["url"] in sources, source["title"]
    assert "fetched and read on 2026-12-20" in sources and "sha256 `670b80270b33354b17263d44393cd65386a96bdb1a171365f217048e7cca6afb`" in sources
    assert "Neither gives a false-positive rate." in sources


def test_the_page_has_no_dashes_or_accusing_words():
    assert "\u2014" not in DOC and "\u2013" not in DOC and " -- " not in DOC
    text = DOC
    for source in C.SOURCES.values():          # titles and urls are cited as published
        text = text.replace(source["title"], "").replace(source["url"], "")
    low = text.lower()
    for word in ("fraud", "launder", "suspicious", "guilty", "criminal"):
        assert word not in low, word
