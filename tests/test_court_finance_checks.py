"""core/court/finance_checks.py: known answers, one published case, and refusals that never raise.

Published case: the Feeter Plumbing Company bank reconciliation in OpenStax, Principles of Accounting, Volume 1: Financial Accounting
(Franklin, Graybeal and Cooper, 2019), section 8.6, https://openstax.org/books/principles-financial-accounting/pages/8-6-define-the-purpose-of-a-bank-reconciliation-and-prepare-a-bank-reconciliation-and-its-associated-journal-entries
(CC BY-NC-SA 4.0; only the figures are used here). The balances and reconciling amounts are the book's; the evidence refs, the document
ids of the bank-only items and the cleared cheque 5400 are synthetic. Every other test here is synthetic.
"""
import inspect
import json
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import finance_checks as F

# ---------------------------------------------------------------- published: Feeter Plumbing, July 31

FEETER_BOOK_BALANCE = 32760
FEETER_BANK_BALANCE = 77040
FEETER_ADJUSTED = 92040
FEETER_BANK_ERROR = 320          # the figure adds $320 back to the bank side as a bank error; the prose swaps 320 and 240
BOOKS = [
    {"ref": "E1", "amount": "34300", "doc": "night-deposit-0731"},   # deposit in transit
    {"ref": "E1", "amount": "-9620", "doc": "5523"},                 # outstanding
    {"ref": "E1", "amount": "-10000", "doc": "6547"},                # outstanding
    {"ref": "E1", "amount": "-1760", "doc": "5386"},                 # recorded for 1,760, written for 2,000
    {"ref": "E1", "amount": "-500", "doc": "5400"},                  # synthetic cleared cheque
]
BANK = [
    {"ref": "E2", "amount": "60000", "doc": "note-collected"},
    {"ref": "E2", "amount": "1800", "doc": "interest"},
    {"ref": "E2", "amount": "-2200", "doc": "nsf-return"},
    {"ref": "E2", "amount": "-80", "doc": "service-charge"},
    {"ref": "E2", "amount": "-320", "doc": "bank-error"},
    {"ref": "E2", "amount": "-2000", "doc": "5386"},
    {"ref": "E2", "amount": "-500", "doc": "5400"},
]


def test_feeter_reconciliation_gives_the_published_adjusted_balance():
    r = F.reconcile(BOOKS, BANK, ["doc"])
    assert r["ok"] is True and r["reconciled"] is False
    assert [m["entries"][0]["index"] for m in r["matched"]] == [4]
    assert r["differs"] == [{"amount_a": {"exact": "-1760", "decimal": "-1760"}, "amount_b": {"exact": "-2000", "decimal": "-2000"},
                             "difference": {"exact": "-240", "decimal": "-240"},
                             "entries": [{"side": "a", "index": 3, "ref": "E1"}, {"side": "b", "index": 5, "ref": "E2"}]}]
    only_a, only_b, diff = (int(r[k]["exact"]) for k in ("only_a_total", "only_b_total", "differences_total"))
    assert (only_a, only_b, diff) == (14680, 59200, -240)
    # bank side: balance + deposits in transit - outstanding cheques + the bank's own error
    assert FEETER_BANK_BALANCE + only_a + FEETER_BANK_ERROR == FEETER_ADJUSTED
    # book side: balance + the bank-only items the books must take up (not the bank's error) + the book's recording error
    assert FEETER_BOOK_BALANCE + (only_b + FEETER_BANK_ERROR) + diff == FEETER_ADJUSTED
    assert sorted(BOOKS[x["index"]]["doc"] for x in r["only_a"]) == ["5523", "6547", "night-deposit-0731"]
    assert sorted(BANK[x["index"]]["doc"] for x in r["only_b"]) == ["bank-error", "interest", "note-collected", "nsf-return", "service-charge"]


def test_reconcile_totals_obey_the_identity():
    r = F.reconcile(BOOKS, BANK, ["doc"])
    total_a, total_b = int(r["total_a"]["exact"]), int(r["total_b"]["exact"])
    assert total_a - total_b == int(r["only_a_total"]["exact"]) - int(r["only_b_total"]["exact"]) - int(r["differences_total"]["exact"])


# ---------------------------------------------------------------- reconcile, synthetic

def test_reconcile_exact_match_and_fractions():
    a = [{"ref": "E1", "amount": "10.10", "date": "2024-03-01", "payee": "p1"}, {"ref": "E2", "amount": "1/3", "date": "2024-03-02", "payee": "p2"}]
    b = [{"ref": "E3", "amount": "1/3", "date": "2024-03-02", "payee": "p2"}, {"ref": "E4", "amount": "10.1", "date": "2024-03-01", "payee": "p1"}]
    r = F.reconcile(a, b, ("date", "payee"))
    assert r["reconciled"] is True and len(r["matched"]) == 2
    assert r["total_a"] == {"exact": "313/30", "decimal": "10.433333333333"} == r["total_b"]


def test_reconcile_amount_only_and_ambiguous_leftovers():
    a = [{"ref": "E1", "amount": "5", "payee": "p1"}, {"ref": "E2", "amount": "7", "payee": "p1"}]
    b = [{"ref": "E3", "amount": "6", "payee": "p1"}, {"ref": "E4", "amount": "8", "payee": "p1"}]
    r = F.reconcile(a, b, ["payee"])
    assert r["differs"] == [] and len(r["ambiguous"]) == 1
    assert r["ambiguous"][0]["total_a"]["exact"] == "12" and r["ambiguous"][0]["total_b"]["exact"] == "14"
    r = F.reconcile(a, b, [])
    assert r["ambiguous"] == [] and r["differs"] == [] and len(r["only_a"]) == 2 and len(r["only_b"]) == 2
    r = F.reconcile(a, b, ["payee"])
    assert int(r["total_a"]["exact"]) - int(r["total_b"]["exact"]) == int(r["ambiguous"][0]["total_a"]["exact"]) - int(r["ambiguous"][0]["total_b"]["exact"])


def test_reconcile_never_pairs_leftovers_that_share_no_key():
    a, b = [{"ref": "E1", "amount": "-500"}], [{"ref": "E2", "amount": "-80"}]
    for keys in ([], ["doc"]):
        r = F.reconcile(a, b, keys)
        assert r["differs"] == [] and len(r["only_a"]) == 1 and len(r["only_b"]) == 1, keys
    r = F.reconcile([{"ref": "E1", "amount": "-500", "doc": "1"}], [{"ref": "E2", "amount": "-80", "doc": "1"}], ["doc", "date"])
    assert r["differs"] == [] and len(r["only_a"]) == 1


def test_reconcile_identical_entries_pair_in_order_of_position():
    a = [{"ref": "E1", "amount": "5"}, {"ref": "E2", "amount": "5"}]
    b = [{"ref": "E3", "amount": "5"}, {"ref": "E4", "amount": "5"}, {"ref": "E5", "amount": "5"}]
    r = F.reconcile(a, b, [])
    assert [[e["ref"] for e in m["entries"]] for m in r["matched"]] == [["E1", "E3"], ["E2", "E4"]]
    assert [e["ref"] for e in r["only_b"]] == ["E5"]


def test_reconcile_missing_key_matches_only_missing():
    r = F.reconcile([{"ref": "E1", "amount": "5"}], [{"ref": "E2", "amount": "5", "doc": "x"}], ["doc"])
    assert r["matched"] == [] and len(r["only_a"]) == 1 and len(r["only_b"]) == 1


def test_reconcile_refuses_mixed_units_and_bad_keys():
    assert F.reconcile([{"ref": "E1", "amount": "5", "unit": "EUR"}], [{"ref": "E2", "amount": "5", "unit": "USD"}], [])["error"] == "mixed_units"
    assert F.reconcile([{"ref": "E1", "amount": "5", "unit": "EUR"}], [{"ref": "E2", "amount": "5"}], [])["error"] == "mixed_units"
    for keys in (["amount"], ["doc", "doc"], "doc", None, [1], [["doc"]]):
        assert F.reconcile([], [], keys)["error"] == "bad_keys", keys
    out = F.reconcile([{"ref": "E1"}], [], [])
    assert out == {"ok": False, "error": "missing_field", "index": 0, "field": "amount", "ledger": "a"}


def test_reconcile_too_big():
    a = [{"ref": "E1", "amount": f"1/{p}"} for p in _primes(2000)]
    assert F.reconcile(a, [], [])["error"] == "too_big"


def _primes(n):
    out, k = [], 2
    while len(out) < n:
        if all(k % p for p in out if p * p <= k):
            out.append(k)
        k += 1
    return out


# ---------------------------------------------------------------- duplicate payments

def _pay(payee, amount, day, ref, **more):
    return {"payee": payee, "amount": amount, "date": day, "ref": ref, **more}


def test_duplicates_at_the_window_edge():
    rows = [_pay("p1", "4000", "2024-01-01", "E1"), _pay("p1", "4000.00", "2024-01-08", "E2")]
    assert F.duplicate_payments(rows, 6)["groups"] == []
    g = F.duplicate_payments(rows, 7)["groups"]
    assert len(g) == 1 and g[0]["count"] == 2 and g[0]["span_days"] == 7 and [e["ref"] for e in g[0]["entries"]] == ["E1", "E2"]


def test_duplicates_need_same_payee_amount_and_unit_and_chain():
    rows = [_pay("p1", "100", "2024-01-01", "E1"), _pay("p2", "100", "2024-01-01", "E2"), _pay("p1", "101", "2024-01-01", "E3"),
            _pay("p1", "100", "2024-01-01", "E4", unit="EUR"), _pay("p1", "100", "2024-01-03", "E5"), _pay("p1", "100", "2024-01-05", "E6")]
    r = F.duplicate_payments(rows, 2)
    assert [[e["index"] for e in g["entries"]] for g in r["groups"]] == [[0, 4, 5]]
    assert r["groups"][0]["span_days"] == 4 and r["false_positive_rate"] is None and "not measured" in r["false_positive_note"]
    assert any("subscription" in x for x in r["innocent_explanations"])


def test_duplicates_same_day_and_leap_day():
    rows = [_pay("p1", "1", "2024-02-28", "E1"), _pay("p1", "1", "2024-03-01", "E2")]
    assert F.duplicate_payments(rows, 1)["groups"] == []
    assert F.duplicate_payments(rows, 2)["groups"][0]["span_days"] == 2
    assert F.duplicate_payments(rows, 0)["groups"] == []
    assert len(F.duplicate_payments(rows[:1] * 2, 0)["groups"]) == 1


def test_duplicates_truncate_at_the_group_limit():
    rows = [_pay(f"p{i}", "1", "2024-01-01", "E1") for i in range(F.MAX_GROUPS + 1) for _ in range(2)]
    r = F.duplicate_payments(rows, 0)
    assert r["truncated"] is True and len(r["groups"]) == F.MAX_GROUPS


# ---------------------------------------------------------------- split payments

SOURCE = "approval rule in E9, version of 2024-01-01 (synthetic)"


def test_split_payments_each_below_sum_reaching_the_threshold():
    rows = [_pay("p1", "4999.99", "2024-01-01", "E1"), _pay("p1", "5000.01", "2024-01-05", "E2"), _pay("p1", "5000", "2024-01-05", "E3")]
    r = F.split_payments(rows[:2], "10000", SOURCE, 4)
    assert len(r["windows"]) == 1 and r["windows"][0]["total"]["exact"] == "10000" and r["source"] == SOURCE
    assert F.split_payments(rows[:2], "10000", SOURCE, 3)["windows"] == []
    assert F.split_payments(rows[:2], "10000.01", SOURCE, 4)["windows"] == []
    r = F.split_payments(rows, "5000", SOURCE, 10)
    assert r["at_or_above_threshold"] == 2 and r["windows"] == []


def test_split_payments_lists_only_maximal_windows():
    rows = [_pay("p1", "40", f"2024-01-0{d}", f"E{d}") for d in (1, 2, 3, 6)]
    r = F.split_payments(rows, "100", SOURCE, 2)
    assert [[e["ref"] for e in w["entries"]] for w in r["windows"]] == [["E1", "E2", "E3"]]
    r = F.split_payments(rows, "80", SOURCE, 3)
    assert [[e["ref"] for e in w["entries"]] for w in r["windows"]] == [["E1", "E2", "E3"], ["E3", "E6"]]
    assert r["false_positive_rate"] is None and any("instalments" in x for x in r["innocent_explanations"])


def test_split_payments_refusals():
    rows = [_pay("p1", "40", "2024-01-01", "E1")]
    for bad in ("0", "-1", 1.5, None, "x"):
        assert F.split_payments(rows, bad, SOURCE, 1)["error"] == "bad_threshold"
    for bad in ("", "   ", None, 7, "x" * 501, "line\nbreak"):
        assert F.split_payments(rows, "10", bad, 1)["error"] == "bad_source"
    for bad in (-1, F.MAX_WINDOW + 1, True, "3", 1.0):
        assert F.split_payments(rows, "10", SOURCE, bad)["error"] == "bad_window"
    assert F.split_payments(rows + [_pay("p1", "1", "2024-01-01", "E2", unit="EUR")], "10", SOURCE, 1)["error"] == "mixed_units"


# ---------------------------------------------------------------- invoice against shipment

def _line(line, ref, quantity, day, **more):
    return {"line": line, "ref": ref, "quantity": quantity, "date": day, **more}


def test_invoice_shipment_all_agree_with_exact_unit_conversion():
    inv = [_line("L1", "E1", "10", "2024-05-02", weight="1000", weight_unit="lb", customs_code="8471.30")]
    shp = [_line("L1", "E2", "10", "2024-05-01", weight="453.59237", weight_unit="kg", customs_code="847130")]
    r = F.invoice_shipment_check(inv, shp, 0)
    assert r["lines_with_mismatches"] == 0 and r["lines"][0]["customs_code"] == "same"
    assert r["lines"][0]["weight_invoice_kg"]["exact"] == "45359237/100000"
    assert r["lines"][0]["invoice_days_before_shipment"] == -1


def test_invoice_shipment_mismatches_are_listed_as_facts():
    inv = [_line("L1", "E1", "10", "2024-05-01", weight="100", weight_unit="kg", customs_code="8471.30.01"),
           _line("L2", "E1", "5", "2024-05-01", customs_code="0101"), _line("L3", "E1", "1", "2024-05-01")]
    shp = [_line("L1", "E2", "9", "2024-05-04", weight="99500", weight_unit="g", customs_code="8471.30.99"),
           _line("L2", "E2", "5", "2024-05-01", customs_code="0202"), _line("L4", "E2", "1", "2024-05-01")]
    r = F.invoice_shipment_check(inv, shp, 2)
    l1, l2 = r["lines"]
    assert l1["mismatches"] == ["quantity", "weight", "date", "customs_code"] and l1["customs_code"] == "same_first_6"
    assert l1["quantity_difference"]["exact"] == "-1" and l1["weight_difference_kg"]["exact"] == "-1/2"
    assert l2["mismatches"] == ["customs_code"] and l2["customs_code"] == "different" and l2["weight"] == "not_on_both"
    assert [x["line"] for x in r["invoice_only"]] == ["L3"] and [x["line"] for x in r["shipment_only"]] == ["L4"]
    assert F.invoice_shipment_check(inv, shp, 3)["lines"][0]["mismatches"] == ["quantity", "weight", "customs_code"]


def test_invoice_shipment_refusals():
    good = _line("L1", "E1", "1", "2024-05-01")
    assert F.invoice_shipment_check([good, good], [], 0) == {"ok": False, "error": "duplicate_line", "index": 1, "side": "invoices"}
    assert F.invoice_shipment_check([], [{**good, "weight": "1"}], 0)["error"] == "bad_weight_unit"
    assert F.invoice_shipment_check([{**good, "weight_unit": "stone", "weight": "1"}], [], 0)["error"] == "bad_weight_unit"
    for code in ("12", "84x7", "1234567890123", ""):
        assert F.invoice_shipment_check([{**good, "customs_code": code}], [], 0)["error"] == "bad_customs_code", code
    assert F.invoice_shipment_check([good], [], -1)["error"] == "bad_tolerance"


# ---------------------------------------------------------------- dates and fields

@pytest.mark.parametrize("day", ["2023-02-29", "2024-13-01", "2024-1-01", "20240101", "2024-01-01T00:00", " 2024-01-01", "２０２４-01-01", "0000-01-01"])
def test_bad_dates_are_refused(day):
    assert F.duplicate_payments([_pay("p1", "1", day, "E1")], 1)["error"] == "bad_date"


def test_unknown_and_odd_fields():
    assert F.duplicate_payments([{**_pay("p1", "1", "2024-01-01", "E1"), "name": "x"}], 1)["field"] == "name"
    assert F.duplicate_payments([{**_pay("p1", "1", "2024-01-01", "E1"), 1: "x"}], 1)["error"] == "unknown_field"
    assert F.duplicate_payments([{**_pay("p1", "1", "2024-01-01", "E1"), "unit": None}], 1)["error"] == "bad_unit"
    assert F.duplicate_payments([_pay("p1", "0", "2024-01-01", "E1")], 1)["error"] == "bad_amount"
    assert F.duplicate_payments([_pay("Jane Doe", "1", "2024-01-01", "E1")], 1)["error"] == "bad_payee"
    assert F.duplicate_payments([_pay("p1", "1", "2024-01-01", "E01")], 1)["error"] == "bad_ref"


# ---------------------------------------------------------------- never raises

BAD = [None, True, 0, [], {}, set(), 1.5, "", "x", "not an id!", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"a": []},
       {1: "x", "zz": 2}, Decimal("NaN"), float("nan"), Fraction(10 ** 5000), Fraction(1, 3 ** 20000), Fraction(1, 2), "E0", "2024-02-30", "1e999", "-5", "1/0"]
PAY = _pay("p1", "10", "2024-01-01", "E1", unit="EUR")
LINE = _line("L1", "E1", "1", "2024-01-01", weight="1", weight_unit="kg", customs_code="8471.30")
VALID = {
    "reconcile": ([{"ref": "E1", "amount": "5", "date": "2024-01-01", "payee": "p1", "doc": "d1", "unit": "EUR"}],
                  [{"ref": "E2", "amount": "5", "date": "2024-01-01", "payee": "p1", "doc": "d1", "unit": "EUR"}], ["doc"]),
    "duplicate_payments": ([PAY, PAY], 3),
    "split_payments": ([PAY, PAY], "15", SOURCE, 3),
    "invoice_shipment_check": ([LINE], [LINE], 0),
}
TEXT_OK = ("x", "not an id!", "E0", "2024-02-30", "1e999", "-5", "1/0")


def _may_succeed(name, position, bad):
    """A few values from BAD are valid in some positions: an empty list of entries or keys, a window of 0, and any text as a source."""
    if type(bad) is list and bad == []:
        return isinstance(VALID[name][position], list)
    if type(bad) is int and bad == 0:
        return position == len(VALID[name]) - 1
    return name == "split_payments" and position == 2 and bad in TEXT_OK


# a value that is a valid field in an entry: (field, value)
ID_OK = ("x", "E0", "2024-02-30", "1e999", "-5")              # opaque ids: letters, digits and _ . : -
FIELD_OK = ({(k, v) for k in ("payee", "doc", "line") for v in ID_OK} | {("unit", v) for v in TEXT_OK}
            | {("quantity", 0), ("weight", 0)})
SIGNED_OK = {("amount", 0), ("amount", "-5")}                     # a record line may be zero or negative; a payment may not
MUST_HAVE = {"reconcile": {"ref", "amount", "unit"},       # unit: the other ledger still has EUR, so mixed_units
             "duplicate_payments": {"payee", "amount", "date", "ref"},
             "split_payments": {"payee", "amount", "date", "ref"}, "invoice_shipment_check": {"line", "ref", "quantity", "date", "weight", "weight_unit"}}
PUBLIC = sorted(n for n, f in inspect.getmembers(F, inspect.isfunction) if not n.startswith("_") and f.__module__ == F.__name__)


def test_public_functions_are_the_ones_fuzzed():
    assert PUBLIC == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(F, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            out = getattr(F, name)(*trial)
            assert type(out) is dict and out["ok"] in (True, False), (name, position, bad)
            if not _may_succeed(name, position, bad):
                assert out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_entry_field_is_a_refusal(name):
    args = VALID[name]
    for position, entries in enumerate(args):
        if not isinstance(entries, list) or not isinstance(entries[0], dict):
            continue
        for key in entries[0]:
            for bad in BAD:
                trial = list(args)
                trial[position] = [{**entries[0], key: bad}] + entries[1:]
                out = getattr(F, name)(*trial)
                assert type(out) is dict and out["ok"] in (True, False), (name, position, key, bad)
                ok_here = FIELD_OK | (SIGNED_OK if name == "reconcile" else set())
                if not (type(bad) in (str, int) and (key, bad) in ok_here):
                    assert out["ok"] is False and isinstance(out["error"], str), (name, position, key, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_entries_that_are_not_dicts_or_lack_fields_are_refused(name):
    args = VALID[name]
    for position, entries in enumerate(args):
        if not isinstance(entries, list) or not isinstance(entries[0], dict):
            continue
        for bad in BAD:
            trial = list(args)
            trial[position] = [bad]
            assert getattr(F, name)(*trial)["ok"] is False, (name, position, bad)
        for key in entries[0]:
            trial = list(args)
            trial[position] = [{k: v for k, v in entries[0].items() if k != key}]
            out = getattr(F, name)(*trial)
            assert out["ok"] is (key not in MUST_HAVE[name]), (name, position, key)
        trial = list(args)
        trial[position] = [entries[0]] * (F.MAX_ENTRIES + 1)
        assert getattr(F, name)(*trial)["error"] == "bad_entries"


def test_wording_never_accuses():
    outputs = [json.dumps(getattr(F, name)(*args), default=str) for name, args in VALID.items()]
    outputs.append(json.dumps(F.reconcile(BOOKS, BANK, ["doc"])))
    source = inspect.getsource(F)
    for text in [*outputs, source]:
        low = text.lower()
        for word in ("fraud", "launder", "laundering", "suspicious", "guilty", "criminal", "this is a match", "the cause was"):
            assert word not in low, word
