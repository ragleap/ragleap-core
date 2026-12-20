"""AI court checks: ledger reconciliation, payment signals and invoice against shipment (part of #1993, in the toolkit #1973).

Plain code, standard library only: no network, no database, no files and no model. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Off by default: nothing calls this module yet.

Every entry carries the evidence item that records it (`ref`, written E1, E2, ... as the ledger writes it), and every finding lists the
position and ref of each entry behind it. Amounts are exact: whole numbers, fractions or decimals written as text; a float is refused.
Payees and lines are opaque case-local ids, never names. Amounts in different units are never added or compared.

Reconciliation and the invoice check report facts of the records: what matches and what differs. The payment checks report signals to
review, not proof. Their false-positive rate is not measured, because that needs labelled cases, and each result lists innocent reasons for
the same pattern. Results never name a cause or a person; a qualified human expert signs anything that does (#1996).

Benford's first-digit test is stats.benford_first_digit; links and ownership chains are graph.paths, graph.cycles and graph.components.
"""
import re
from datetime import date
from fractions import Fraction
from math import lcm

from core.court import forensics, stats

MAX_ENTRIES = 2000
MAX_GROUPS = 500
MAX_WINDOW = 3660
MAX_BITS = stats.MAX_BITS
MAX_UNIT = 20
MAX_SOURCE = 500
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,60}", re.ASCII)
_REF = re.compile(r"E[1-9][0-9]{0,10}", re.ASCII)          # the same refs ledger._ref_ok accepts
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", re.ASCII)
_CODE = re.compile(r"[0-9][0-9. ]{0,30}", re.ASCII)
KEYS = ("date", "payee", "doc")
MASS_UNITS = tuple(sorted(forensics._UNITS["mass"]))
_RECORD_FIELDS = {"ref", "amount", "date", "payee", "doc", "unit"}
_PAYMENT_FIELDS = {"payee", "amount", "date", "ref", "unit"}
_LINE_FIELDS = {"line", "ref", "quantity", "date", "weight", "weight_unit", "customs_code"}
NOT_MEASURED = ("not measured: no labelled set of reviewed cases exists for this check, so no rate is stated. "
                "Treat every group as a question for a person, not an answer.")
NOTE_SIGNAL = "A signal to review, not proof. It does not show why the payments were made and it names no person."
NOTE_FACT = "Under these assumptions the calculation gives the differences listed. A difference is a fact of the records, not a cause."
NOTE_REFS = "Each finding lists the position and evidence ref of every entry behind it, so a person can check the record."
DUPLICATE_INNOCENT = ["a recurring subscription, rent or retainer of the same amount",
                      "instalments of equal size", "a payment voided and re-issued, or recorded twice and later reversed",
                      "two separate orders that happen to cost the same"]
SPLIT_INNOCENT = ["instalments agreed in a contract", "several separate small orders from one regular supplier",
                  "a corrected invoice paid on top of the first one", "a budget or approval rule that was not in force on those dates"]
INVOICE_INNOCENT = ["a partial or split shipment", "a corrected or replacement invoice", "packaging counted in one weight and not the other",
                    "a national code that extends the same 6-digit heading", "an invoice issued in advance under the contract terms"]


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text(value, limit):
    return type(value) is str and 0 < len(value) <= limit and bool(value.strip()) and value.isprintable()


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _day(value):
    """An ISO date yyyy-mm-dd as a date, or None."""
    if type(value) is not str:
        return None
    m = _DATE.fullmatch(value)
    if m is None:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _exact(value, low=None):
    if type(value) not in (str, int):          # parse_number passes a Fraction through without its length cap
        return None
    v = forensics.parse_number(value)
    if v is None or (low is not None and v < low):
        return None
    return v


def _code(value):
    if type(value) is not str or _CODE.fullmatch(value) is None:
        return None
    digits = value.replace(".", "").replace(" ", "")
    return digits if 4 <= len(digits) <= 12 else None


_CHECKS = {
    "ref": ("bad_ref", lambda v: v if type(v) is str and _REF.fullmatch(v) else None),
    "payee": ("bad_payee", lambda v: v if _id(v) else None),
    "doc": ("bad_doc", lambda v: v if _id(v) else None),
    "line": ("bad_line", lambda v: v if _id(v) else None),
    "date": ("bad_date", _day),
    "unit": ("bad_unit", lambda v: v if _text(v, MAX_UNIT) else None),
    "quantity": ("bad_quantity", lambda v: _exact(v, 0)),
    "weight": ("bad_weight", lambda v: _exact(v, 0)),
    "weight_unit": ("bad_weight_unit", lambda v: v if type(v) is str and v in MASS_UNITS else None),
    "customs_code": ("bad_customs_code", _code),
}


def _entries(raw, fields, required, amount_low=None):
    """The entries checked, as (list of dicts with parsed values, None), or (None, failure). A field that is present is checked even when
    it is None: None never means absent."""
    if not isinstance(raw, (list, tuple)) or len(raw) > MAX_ENTRIES:
        return None, _fail("bad_entries")
    out = []
    for i, e in enumerate(raw):
        if not isinstance(e, dict):
            return None, _fail("bad_entry", index=i)
        unknown = [k for k in e if k not in fields] if all(type(k) is str for k in e) else None
        if unknown is None:
            return None, _fail("unknown_field", index=i, field=None)
        if unknown:
            return None, _fail("unknown_field", index=i, field=min(unknown))
        missing = sorted(set(required) - set(e))
        if missing:
            return None, _fail("missing_field", index=i, field=missing[0])
        row = {"index": i}
        for k in sorted(e):
            if k == "amount":
                value = _exact(e[k], amount_low)
                if value is None or (amount_low is not None and value == 0):
                    return None, _fail("bad_amount", index=i)
            else:
                code, check = _CHECKS[k]
                value = check(e[k])
                if value is None:
                    return None, _fail(code, index=i)
            row[k] = value
        out.append(row)
    return out, None


def _bounded(values):
    """True when the common denominator and the numerators stay small enough that every exact sum is cheap."""
    common = 1
    for v in values:
        common = lcm(common, v.denominator)
        if common.bit_length() > MAX_BITS:
            return False
    return True


def _window(raw):
    return raw if type(raw) is int and 0 <= raw <= MAX_WINDOW else None


def _cite(e, side=None):
    out = {"index": e["index"], "ref": e["ref"]}
    if side is not None:
        out = {"side": side, **out}
    if "date" in e:
        out["date"] = e["date"].isoformat()
    return out


def _unit(rows):
    units = {r.get("unit") for r in rows}
    return (units.pop() if len(units) == 1 else None), len(units) > 1


# ---------------------------------------------------------------- two records of the same money

def _key_sort(key):
    return tuple((v is None, "" if v is None else v) for v in key)


def reconcile(ledger_a, ledger_b, keys) -> dict:
    """Match the entries of two records of the same money (a bank statement and the books) on the given key fields and the exact amount.
    Entries with equal keys and equal amounts are paired in order of position. When one entry on each side is left with the same keys, and
    the keys are not empty and all given, the pair is listed with its amount difference. When more are left, they are listed as ambiguous
    and not paired. Other leftovers are on one side only. Amounts may be negative."""
    a, err = _entries(ledger_a, _RECORD_FIELDS, ("ref", "amount"))
    if err:
        return {**err, "ledger": "a"}
    b, err = _entries(ledger_b, _RECORD_FIELDS, ("ref", "amount"))
    if err:
        return {**err, "ledger": "b"}
    if (not isinstance(keys, (list, tuple)) or len(keys) > len(KEYS) or any(type(k) is not str or k not in KEYS for k in keys)
            or len(set(keys)) != len(keys)):
        return _fail("bad_keys")
    unit, mixed = _unit(a + b)
    if mixed:
        return _fail("mixed_units")
    if not _bounded([e["amount"] for e in a + b]):
        return _fail("too_big")
    groups = {}
    for side, rows in (("a", a), ("b", b)):
        for e in rows:
            groups.setdefault(tuple(e.get(k) for k in keys), {"a": [], "b": []})[side].append(e)
    matched, differs, diffs, ambiguous, only_a, only_b = [], [], [], [], [], []
    for key in sorted(groups, key=_key_sort):
        waiting = {}
        for f in groups[key]["b"]:
            waiting.setdefault(f["amount"], []).append(f)
        rest_a = []
        for e in groups[key]["a"]:
            twins = waiting.get(e["amount"])
            if not twins:
                rest_a.append(e)
            else:
                matched.append({"amount": stats._num(e["amount"]), "entries": [_cite(e, "a"), _cite(twins.pop(0), "b")]})
        right = sorted((f for fs in waiting.values() for f in fs), key=lambda f: f["index"])
        keyed = bool(keys) and None not in key            # leftovers that share no key value are never paired
        if keyed and len(rest_a) == 1 and len(right) == 1:
            x, y = rest_a[0], right[0]
            diffs.append(y["amount"] - x["amount"])
            differs.append({"amount_a": stats._num(x["amount"]), "amount_b": stats._num(y["amount"]), "difference": stats._num(y["amount"] - x["amount"]),
                            "entries": [_cite(x, "a"), _cite(y, "b")]})
        elif keyed and rest_a and right:
            ambiguous.append({"entries": [_cite(e, "a") for e in rest_a] + [_cite(e, "b") for e in right],
                              "total_a": stats._num(sum(e["amount"] for e in rest_a)), "total_b": stats._num(sum(e["amount"] for e in right))})
        else:
            only_a.extend(rest_a)
            only_b.extend(right)

    def total(rows):
        return stats._num(sum((e["amount"] for e in rows), Fraction(0)))

    return {"ok": True, "keys": list(keys), "unit": unit, "matched": matched, "differs": differs, "ambiguous": ambiguous,
            "only_a": [{"amount": stats._num(e["amount"]), **_cite(e, "a")} for e in only_a],
            "only_b": [{"amount": stats._num(e["amount"]), **_cite(e, "b")} for e in only_b],
            "total_a": total(a), "total_b": total(b), "only_a_total": total(only_a), "only_b_total": total(only_b),
            "differences_total": stats._num(sum(diffs, Fraction(0))), "reconciled": not (differs or ambiguous or only_a or only_b),
            "assumptions": ["both records cover the same account, period and unit",
                            "entries with equal keys and equal amounts are the same transaction; which of two identical entries pairs with which does not change any total",
                            "a key field missing from an entry matches only entries where it is also missing",
                            "a pair in differs is one transaction recorded with two amounts; leftovers are paired only when every key is given"],
            "notes": [NOTE_FACT, NOTE_REFS,
                      "A timing difference (a deposit in transit, a cheque not yet cleared) shows as an entry on one side only; that is normal at a period end."]}


# ---------------------------------------------------------------- payment signals

def _signal(innocent):
    return {"false_positive_rate": None, "false_positive_note": NOT_MEASURED, "innocent_explanations": list(innocent)}


def duplicate_payments(entries, window_days) -> dict:
    """Groups of payments to one payee of the same exact amount in the same unit, where each payment falls at most `window_days` days after
    the one before it (0 means the same day). The groups chain: a group can span more than the window, and `span_days` says how far."""
    rows, err = _entries(entries, _PAYMENT_FIELDS, ("payee", "amount", "date", "ref"), amount_low=0)
    if err:
        return err
    days = _window(window_days)
    if days is None:
        return _fail("bad_window")
    by = {}
    for e in rows:
        by.setdefault((e["payee"], e.get("unit") or "", e["amount"]), []).append(e)
    groups, cut = [], False
    for key in sorted(by):
        run = sorted(by[key], key=lambda e: (e["date"], e["index"]))
        chain = [run[0]]
        for e in run[1:] + [None]:
            if e is not None and (e["date"] - chain[-1]["date"]).days <= days:
                chain.append(e)
                continue
            if len(chain) > 1:
                if len(groups) >= MAX_GROUPS:
                    cut = True
                    break
                span = (chain[-1]["date"] - chain[0]["date"]).days
                groups.append({"payee": key[0], "unit": chain[0].get("unit"), "amount": stats._num(key[2]), "count": len(chain),
                               "first_date": chain[0]["date"].isoformat(), "last_date": chain[-1]["date"].isoformat(), "span_days": span,
                               "entries": [_cite(x) for x in chain]})
            chain = [e]
        if cut:
            break
    return {"ok": True, "window_days": days, "payments": len(rows), "groups": groups, "truncated": cut, **_signal(DUPLICATE_INNOCENT),
            "assumptions": ["the dates are the payment dates, not the invoice or posting dates", "every payment to the payee in the period is in the list"],
            "notes": [NOTE_SIGNAL, NOTE_REFS]}


def split_payments(entries, threshold, source, window_days) -> dict:
    """Windows of payments to one payee where every payment is below `threshold` but together they reach at least it. A window starts at
    a payment and holds every later payment at most `window_days` days after it; only windows not inside a window already listed are
    shown. The threshold comes from the caller with its `source` (an approval rule, a contract, an evidence ref): this code does not know
    any threshold. Payments at or above the threshold are left out and counted."""
    rows, err = _entries(entries, _PAYMENT_FIELDS, ("payee", "amount", "date", "ref"), amount_low=0)
    if err:
        return err
    limit = _exact(threshold, 0)
    if limit is None or limit == 0:
        return _fail("bad_threshold")
    if not _text(source, MAX_SOURCE):
        return _fail("bad_source")
    days = _window(window_days)
    if days is None:
        return _fail("bad_window")
    unit, mixed = _unit(rows)
    if mixed:
        return _fail("mixed_units")
    if not _bounded([e["amount"] for e in rows] + [limit]):
        return _fail("too_big")
    below = [e for e in rows if e["amount"] < limit]
    by = {}
    for e in below:
        by.setdefault(e["payee"], []).append(e)
    windows, cut = [], False
    for payee in sorted(by):
        run = sorted(by[payee], key=lambda e: (e["date"], e["index"]))
        end, last_end, total = 0, -1, Fraction(0)
        for start, first in enumerate(run):
            if end < start:
                end, total = start, Fraction(0)
            while end < len(run) and (run[end]["date"] - first["date"]).days <= days:
                total += run[end]["amount"]
                end += 1
            if end - start > 1 and total >= limit and end - 1 != last_end:
                if len(windows) >= MAX_GROUPS:
                    cut = True
                    break
                part = run[start:end]
                windows.append({"payee": payee, "count": len(part), "total": stats._num(total), "first_date": first["date"].isoformat(),
                                "last_date": part[-1]["date"].isoformat(), "entries": [_cite(x) for x in part]})
                last_end = end - 1
            total -= first["amount"]
        if cut:
            break
    return {"ok": True, "threshold": stats._num(limit), "source": source, "unit": unit, "window_days": days, "payments": len(rows),
            "at_or_above_threshold": len(rows) - len(below), "windows": windows, "truncated": cut, **_signal(SPLIT_INNOCENT),
            "assumptions": ["the threshold applied to this payee and these dates, as the source says", "the dates are the payment dates",
                            "every payment to the payee in the period is in the list"],
            "notes": [NOTE_SIGNAL, NOTE_REFS, "A window that reaches the threshold is arithmetic. Whether a rule was avoided is for a person to judge."]}


# ---------------------------------------------------------------- invoice against shipment

def _lines(raw, side):
    rows, err = _entries(raw, _LINE_FIELDS, ("line", "ref", "quantity", "date"))
    if err:
        return None, {**err, "side": side}
    seen = set()
    for e in rows:
        if ("weight" in e) != ("weight_unit" in e):
            return None, _fail("bad_weight_unit", index=e["index"], side=side)
        if e["line"] in seen:
            return None, _fail("duplicate_line", index=e["index"], side=side)
        seen.add(e["line"])
    return {e["line"]: e for e in rows}, None


def _kg(e):
    return e["weight"] * forensics._UNITS["mass"][e["weight_unit"]]


def invoice_shipment_check(invoices, shipments, tolerance_days) -> dict:
    """Compare invoice lines with shipment lines that carry the same `line` id: quantity, weight (converted exactly to kg), dates and
    customs code. An invoice dated more than `tolerance_days` days before the shipment is listed. Customs codes are compared on their
    digits (dots and spaces removed); codes that differ but share the first 6 digits (the international HS heading) say so."""
    inv, err = _lines(invoices, "invoices")
    if err:
        return err
    shp, err = _lines(shipments, "shipments")
    if err:
        return err
    days = _window(tolerance_days)
    if days is None:
        return _fail("bad_tolerance")
    rows = []
    for line in sorted(set(inv) & set(shp)):
        i, s = inv[line], shp[line]
        row = {"line": line, "entries": [_cite(i, "invoice"), _cite(s, "shipment")], "mismatches": [],
               "quantity_invoice": stats._num(i["quantity"]), "quantity_shipment": stats._num(s["quantity"])}
        if i["quantity"] != s["quantity"]:
            row["mismatches"].append("quantity")
            row["quantity_difference"] = stats._num(s["quantity"] - i["quantity"])
        if "weight" in i and "weight" in s:
            wi, ws = _kg(i), _kg(s)
            row.update(weight_invoice_kg=stats._num(wi), weight_shipment_kg=stats._num(ws))
            if wi != ws:
                row["mismatches"].append("weight")
                row["weight_difference_kg"] = stats._num(ws - wi)
        else:
            row["weight"] = "not_on_both"
        lead = (s["date"] - i["date"]).days
        row["invoice_days_before_shipment"] = lead
        if lead > days:
            row["mismatches"].append("date")
        if "customs_code" in i and "customs_code" in s:
            ci, cs = i["customs_code"], s["customs_code"]
            row["customs_code"] = "same" if ci == cs else "same_first_6" if ci[:6] == cs[:6] and min(len(ci), len(cs)) >= 6 else "different"
            if ci != cs:
                row["mismatches"].append("customs_code")
        else:
            row["customs_code"] = "not_on_both"
        rows.append(row)
    return {"ok": True, "tolerance_days": days, "lines": rows, "lines_matched": len(rows), "lines_with_mismatches": sum(1 for r in rows if r["mismatches"]),
            "invoice_only": [_cite(inv[x], "invoice") | {"line": x} for x in sorted(set(inv) - set(shp))],
            "shipment_only": [_cite(shp[x], "shipment") | {"line": x} for x in sorted(set(shp) - set(inv))],
            "assumptions": ["lines with the same id describe the same goods", "quantities on both sides count the same unit (pieces, cartons)",
                            "weights are the same kind (gross or net) on both sides"],
            "innocent_explanations": list(INVOICE_INNOCENT), "notes": [NOTE_FACT, NOTE_REFS]}
