"""docs/court-finance-checks.md says what core/court/finance_checks.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import finance_checks as F

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-finance-checks.md").read_text()
SRC = inspect.getsource(F)
PUBLIC = sorted(n for n, f in inspect.getmembers(F, inspect.isfunction) if not n.startswith("_") and f.__module__ == F.__name__)
CODES = ["bad_entries", "bad_entry", "unknown_field", "missing_field", "bad_ref", "bad_amount", "bad_date", "bad_payee", "bad_doc", "bad_line",
         "bad_unit", "bad_quantity", "bad_weight", "bad_weight_unit", "bad_customs_code", "duplicate_line", "bad_keys", "mixed_units",
         "bad_threshold", "bad_source", "bad_window", "bad_tolerance", "too_big"]


def _codes_in_source():
    return set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | set(re.findall(r'\("(bad_[a-z_]+)", ', SRC))


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["duplicate_payments", "invoice_shipment_check", "reconcile", "split_payments"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    assert _codes_in_source() == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    bullets = [line.split(":", 1)[0] for line in section.splitlines() if line.startswith("- `")]
    listed = {code for head in bullets for code in re.findall(r"`([a-z_]+)`", head)}
    assert listed == set(CODES)


def test_fields_keys_and_units_are_the_ones_in_the_code():
    for field in sorted(F._RECORD_FIELDS | F._PAYMENT_FIELDS | F._LINE_FIELDS):
        assert f"`{field}`" in DOC, field
    for key in F.KEYS:
        assert f"`{key}`" in DOC, key
    assert F.MASS_UNITS == ("g", "kg", "lb", "oz") and "(`kg`, `g`, `lb`, `oz`)" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (F.MAX_ENTRIES, F.MAX_GROUPS, F.MAX_WINDOW, F.MAX_BITS, F.MAX_SOURCE) == (2000, 500, 3660, 20000, 500)
    assert ("At most 2000 entries per list, at most 500 groups or windows (then `truncated` is true), and windows and tolerances of 0 to 3660 days. "
            "Amounts whose common denominator has more than 20000 bits are refused with `too_big`") in DOC
    assert "printable text of 1 to 500 characters" in DOC and "4 to 12 digits" in DOC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("signals to review, not proof", "`false_positive_rate` set to `None`", '"not measured"', "A made-up rate would look like evidence",
                 "`benford_first_digit` in `core/court/stats.py`", "`paths`, `cycles`, `components` and `flow_balance` in `core/court/graph.py`",
                 "Not built yet (#1993): a round-number test (the toolkit has none yet).", "`typology_signals` there",
                 "`claim_timing`, `repeated_claimants` and `amount_patterns` in `core/court/claim_signals.py`", "never names a person",
                 "A float is refused because it is not exact", "this module holds no reference table and knows no threshold", "(#1996)"):
        assert text in DOC, text
    assert "not measured" in F.NOT_MEASURED and F.NOTE_SIGNAL.startswith("A signal to review, not proof.")


def test_the_page_has_no_dashes_or_accusing_words():
    assert "\u2014" not in DOC and "\u2013" not in DOC and " -- " not in DOC
    low = DOC.lower()
    for word in ("fraud", "launder", "suspicious", "guilty"):
        assert word not in low, word
