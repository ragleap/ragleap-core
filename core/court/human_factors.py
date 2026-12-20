"""AI court checks for human factors and documents: alarm response, reaction-time bounds, checklist order and form arithmetic (part of
#1989, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Alarms, actions, recorded checklist steps, form lines and the form total each carry the
evidence item that records them (`ref`, a ledger id such as E3). Alarms and actions also carry a time in ISO 8601 with a zone offset, read
the same way as core/court/tracks.py reads a fix. Ranges and expected checklists carry a source text; a reference range and a checklist also
carry the date of their source. Times and durations are exact: whole microseconds, shown as exact fractions of a second. Numbers are whole
numbers, fractions or decimals written as text; a float is refused because it is not exact.

What this does and does not do: it puts alarms and operator actions on one clock and reports facts: which action came first, how long after
the alarm, which alarms have no matching action inside the window and how many alarms were active at once. Which action answers which alarm
is the caller's input, with the alarm record. It compares a response time with a perception-reaction range that the caller supplies with
its source and date; inside or outside that range is a signal, never a conclusion about a person. It aligns recorded checklist steps with
an expected checklist (with its source) and lists steps missing, extra, out of order or duplicated, with positions and refs. For document
checks it redoes the arithmetic on a form (quantity times unit price, and the sum of the lines against the stated total), exact.

Not built here: matching a bullet or a cartridge case to a weapon and handwriting or signature opinion stay with an examiner, and nothing
here is about making or using weapons. It never judges a person's competence, never assigns blame and never names a cause. A gap in
the record is not proof that nothing was done. Results say "under these assumptions the calculation gives X".
"""
from fractions import Fraction

from core.court import finance_checks, ledger, stats, timelines, tracks

MAX_ALARMS = 500
MAX_ACTIONS = 2000
MAX_ANSWERS = 50
MAX_SECONDS = 10 ** 6
MAX_STEPS = 500
MAX_STEP_TEXT = 200
MAX_SOURCE = 500
MAX_LINES = 2000
MAX_AMOUNT = 10 ** 15
MAX_BITS = finance_checks.MAX_BITS
US = timelines.US
ALARM_KEYS = {"id", "type", "at", "ref", "answered_by"}
ACTION_KEYS = {"id", "type", "at", "ref"}
INTERVAL_KEYS = tracks.INTERVAL_KEYS
REFERENCE_KEYS = INTERVAL_KEYS | {"source_date"}
CHECKLIST_KEYS = {"source", "source_date", "steps"}
STEP_KEYS = {"step", "ref"}
LINE_KEYS = {"line", "ref", "amount"}
PRICE_KEYS = {"quantity", "unit_price"}
TOTAL_KEYS = {"amount", "ref"}
STATUSES = {
    "response_within_window": "Under these assumptions the first matching action in the record came at or before the end of the window.",
    "first_response_after_window": "Under these assumptions the first matching action in the record came after the end of the window.",
    "no_matching_action_in_record": "Under these assumptions the record holds no matching action at or after the alarm.",
}
RELATIONS = {
    "inside": "Under these assumptions the response time lies inside the stated perception-reaction range.",
    "faster_than": "Under these assumptions the response time is shorter than the lowest value of the stated perception-reaction range.",
    "slower_than": "Under these assumptions the response time is longer than the highest value of the stated perception-reaction range.",
    "partly_inside": "Under these assumptions the calculation cannot settle it: the response interval is partly inside the stated range.",
}
NOTE_FACTS = ("These are facts of the record under the stated assumptions. They do not judge anyone's competence, assign blame or name a "
              "cause; a qualified human expert signs anything that does (#1996).")
NOTE_GAPS = ("A gap in the record is not proof that nothing was done: an action can be unrecorded, recorded under another type, or "
             "recorded on a clock that differs from the alarm clock.")
NOTE_WORKLOAD = ("The count of active alarms is a workload signal only. It counts alarms, not their urgency, and it does not show what the "
                 "operator could see or hear.")
NOTE_RANGE = ("A published perception-reaction range describes a tested group under stated conditions, such as alerted or surprised "
              "drivers. A time outside it is a signal for review, not a conclusion about this person.")
REACTION_ASSUMPTIONS = [
    "the response time is measured the same way as the reference range: from the onset of the signal to the start of the response",
    "the reference range applies to the task and the conditions of the case; whether it does is a question for a qualified expert",
    "both bounds of each range are included",
]
NOTE_ALIGNMENT = ("The alignment is a longest common subsequence, exact. Other alignments of the same length can exist; they label "
                  "different positions, but the counts of missing, extra, duplicated and out of order steps are the same for all of them.")
NOTE_CHECKLIST = ("A step missing from the record may have been done and not recorded, and a step out of order may have been done in order "
                  "and recorded afterwards. The expected checklist is the caller's input with its source; whether it applied is a question "
                  "for an expert.")
CHECKLIST_ASSUMPTIONS = [
    "the recorded order is the order of the list",
    "steps are compared as exact texts: the same step written two ways counts as two different steps",
    "on a tie between alignments of the same length, the expected step is set aside first, which keeps the earlier recorded step",
]
NOTE_FORM = ("A mismatch is a fact of the form, not proof that it was altered: rounding to cents, a discount, a tax or a line left off "
             "the copy can each explain one. It names no person and no cause.")
FORM_ASSUMPTIONS = [
    "all amounts are in one currency and unit",
    "quantity times unit price is the line amount, exact, with no rounding rule",
    "the stated total is the plain sum of the line amounts; a tax, discount or rounding line must be given as a line to count",
]
ALARM_ASSUMPTIONS = [
    "all times are on one clock; a clock offset between the alarm log and the action log would shift every response time",
    "an action answers an alarm when its type is in the alarm's answered_by list (the caller's input) and its time is at or after the alarm",
    "the first matching action is the earliest one; equal times are broken by id, so the result does not depend on the input order",
    "one action can be the first matching action for more than one alarm",
    ("an alarm counts as active from its own time until its first matching action, or to the end of the record when there is none; "
     "alarms at the same instant are active together, and an alarm answered at that instant is not"),
]


def _fail(code, **more):
    """A refusal: {"ok": False, "error": code} and any detail that is not None."""
    out = {"ok": False, "error": code}
    out.update((k, v) for k, v in more.items() if v is not None)
    return out


def _seconds(raw, low_open):
    """Microseconds for a number of seconds above 0 (or from 0 when low_open is False) up to MAX_SECONDS that is a whole number of
    microseconds, or None."""
    v = timelines._number(raw)
    if v is None or v > MAX_SECONDS or v < 0 or (low_open and v == 0) or (v * US).denominator != 1:
        return None
    return int(v * US)


def _record(raw, keys, where, index):
    """(record, None) for a valid alarm or action, else (None, refusal). Keys are checked as texts before any set is built."""
    if type(raw) is not dict or not all(type(k) is str for k in raw) or set(raw) != keys:
        return None, (_fail("bad_alarm", where=where, index=index) if where == "alarms" else _fail("bad_action", where=where, index=index))
    if not finance_checks._id(raw["id"]):
        return None, _fail("bad_id", where=where, index=index)
    if not finance_checks._id(raw["type"]):
        return None, _fail("bad_type", where=where, index=index)
    if not ledger._ref_ok(raw["ref"], "E"):
        return None, _fail("bad_ref", where=where, index=index)
    us = tracks._time(raw["at"])
    if us is None:
        return None, _fail("bad_time", where=where, index=index)
    out = {"index": index, "id": raw["id"], "type": raw["type"], "ref": raw["ref"], "at": raw["at"], "us": us}
    if "answered_by" in keys:
        answers = raw["answered_by"]
        if type(answers) not in (list, tuple) or not answers:
            return None, _fail("bad_answered_by", where=where, index=index)
        if len(answers) > MAX_ANSWERS:
            return None, _fail("too_big", where=where, index=index)
        if not all(finance_checks._id(a) for a in answers):
            return None, _fail("bad_answered_by", where=where, index=index)
        out["answered_by"] = set(answers)
    return out, None


def _records(raw, keys, where, limit):
    """(records, None) or (None, refusal) for a list of alarms or actions with unique ids; the caller has checked that it is a list."""
    if len(raw) > limit:
        return None, _fail("too_big", where=where)
    out, seen = [], set()
    for i, item in enumerate(raw):
        rec, bad = _record(item, keys, where, i)
        if bad:
            return None, bad
        if rec["id"] in seen:
            return None, _fail("duplicate_id", where=where, index=i)
        seen.add(rec["id"])
        out.append(rec)
    return out, None


def _cite(rec):
    return {"index": rec["index"], "id": rec["id"], "type": rec["type"], "ref": rec["ref"], "at": rec["at"]}


# ---------------------------------------------------------------- alarms and actions

def alarm_response(alarms, actions, window_s) -> dict:
    """For each alarm: the first matching action and the exact response time, whether it came inside the window, and the other alarms
    active at that moment. Alarms: {id, type, at, ref, answered_by}; actions: {id, type, at, ref}; window_s: seconds above 0."""
    if type(alarms) not in (list, tuple) or not alarms:
        return _fail("bad_alarms")
    if type(actions) not in (list, tuple):
        return _fail("bad_actions")
    alarm_list, bad = _records(alarms, ALARM_KEYS, "alarms", MAX_ALARMS)
    if bad:
        return bad
    action_list, bad = _records(actions, ACTION_KEYS, "actions", MAX_ACTIONS)
    if bad:
        return bad
    window = _seconds(window_s, True)
    if window is None:
        return _fail("bad_window")
    ordered_actions = sorted(action_list, key=lambda a: (a["us"], a["id"]))
    ordered = sorted(alarm_list, key=lambda a: (a["us"], a["id"]))
    first = {}
    for alarm in ordered:
        first[alarm["index"]] = next((a for a in ordered_actions if a["us"] >= alarm["us"] and a["type"] in alarm["answered_by"]), None)
    rows, shared, quiet, peak = [], {}, [], None
    for alarm in ordered:
        action = first[alarm["index"]]
        active = [b for b in ordered if b is not alarm and b["us"] <= alarm["us"]
                  and (first[b["index"]] is None or first[b["index"]]["us"] > alarm["us"])]
        row = {**_cite(alarm), "answered_by_types": sorted(alarm["answered_by"]), "first_matching_action": None, "response_s": None,
               "concurrent_active": len(active), "concurrent_active_ids": [b["id"] for b in active]}
        if action is None:
            status = "no_matching_action_in_record"
        else:
            delay = action["us"] - alarm["us"]
            status = "response_within_window" if delay <= window else "first_response_after_window"
            row.update(first_matching_action=_cite(action), response_s=stats._num(Fraction(delay, US)))
            shared.setdefault(action["id"], []).append(alarm["id"])
        if status != "response_within_window":
            quiet.append(alarm["id"])
        row.update(status=status, reading=STATUSES[status])
        if peak is None or len(active) > peak["concurrent_active"]:
            peak = {"alarm_id": alarm["id"], "at": alarm["at"], "concurrent_active": len(active)}
        rows.append(row)
    return {"ok": True, "window_s": stats._num(Fraction(window, US)), "alarms": rows,
            "no_recorded_response_in_window": quiet,
            "shared_actions": [{"action_id": i, "alarm_ids": ids} for i, ids in sorted(shared.items()) if len(ids) > 1],
            "peak_concurrent": peak, "counts": {"alarms": len(alarm_list), "actions": len(action_list),
                                                "no_recorded_response_in_window": len(quiet)},
            "assumptions": list(ALARM_ASSUMPTIONS), "notes": [NOTE_FACTS, NOTE_GAPS, NOTE_WORKLOAD]}


# ---------------------------------------------------------------- reaction time against a stated range

def _range(raw, keys):
    """(low, high, source, None) for a {low, high, source} range from 0 to MAX_SECONDS seconds, read through tracks._interval, with a
    printable source of at most MAX_SOURCE characters; else (None, None, None, refusal)."""
    part = {k: raw[k] for k in INTERVAL_KEYS} if keys == REFERENCE_KEYS else raw
    low, high, source, code = tracks._interval(part, Fraction(0), Fraction(MAX_SECONDS))
    if code == "bad_source" or not finance_checks._text(part["source"], MAX_SOURCE):
        return None, None, None, _fail("bad_source")
    if code is not None:
        return None, None, None, _fail("bad_bounds")
    return low, high, source, None


def _response(raw):
    """(low, high, source or None, None) for a response time: one number of seconds or a {low, high, source} interval; else a refusal last."""
    if type(raw) is dict:
        if not all(type(k) is str for k in raw) or set(raw) != INTERVAL_KEYS:
            return None, None, None, _fail("bad_response")
        return _range(raw, INTERVAL_KEYS)
    v = timelines._number(raw)
    if v is None or not 0 <= v <= MAX_SECONDS:
        return None, None, None, _fail("bad_response")
    return v, v, None, None


def reaction_bounds(response_s, perception_reaction) -> dict:
    """Compare a response time (seconds, or a {low, high, source} interval) with a perception-reaction range {low, high, source,
    source_date} supplied by the caller: inside, faster_than, slower_than or partly_inside, with the exact difference."""
    low, high, response_source, bad = _response(response_s)
    if bad:
        return bad
    ref = perception_reaction
    if type(ref) is not dict or not all(type(k) is str for k in ref) or set(ref) != REFERENCE_KEYS:
        return _fail("bad_reference")
    if finance_checks._day(ref["source_date"]) is None:
        return _fail("bad_source_date")
    ref_low, ref_high, ref_source, bad = _range(ref, REFERENCE_KEYS)
    if bad:
        return bad
    if high < ref_low:
        relation, difference = "faster_than", ref_low - high
    elif low > ref_high:
        relation, difference = "slower_than", low - ref_high
    elif ref_low <= low and high <= ref_high:
        relation, difference = "inside", None
    else:
        relation, difference = "partly_inside", None
    return {"ok": True, "relation": relation, "reading": RELATIONS[relation],
            "response_s": {"low": stats._num(low), "high": stats._num(high), "source": response_source},
            "perception_reaction_s": {"low": stats._num(ref_low), "high": stats._num(ref_high), "source": ref_source,
                                      "source_date": ref["source_date"]},
            "outside_by_s": None if difference is None else stats._num(difference),
            "assumptions": list(REACTION_ASSUMPTIONS), "notes": [NOTE_RANGE, NOTE_FACTS]}


# ---------------------------------------------------------------- checklist order

def _checklist(raw):
    """(source, source_date, steps, None) for an expected checklist, else (None, None, None, refusal)."""
    if type(raw) is not dict or not all(type(k) is str for k in raw) or set(raw) != CHECKLIST_KEYS:
        return None, None, None, _fail("bad_checklist")
    if not finance_checks._text(raw["source"], MAX_SOURCE):
        return None, None, None, _fail("bad_source")
    if finance_checks._day(raw["source_date"]) is None:
        return None, None, None, _fail("bad_source_date")
    steps = raw["steps"]
    if type(steps) not in (list, tuple) or not steps:
        return None, None, None, _fail("bad_checklist")
    if len(steps) > MAX_STEPS:
        return None, None, None, _fail("too_big", where="expected")
    for i, step in enumerate(steps):
        if not finance_checks._text(step, MAX_STEP_TEXT):
            return None, None, None, _fail("bad_step", where="expected", index=i)
    return raw["source"], raw["source_date"], list(steps), None


def _recorded(raw):
    """(steps, refs, None) for the recorded steps {step, ref}, else (None, None, refusal). An empty list is valid."""
    if type(raw) not in (list, tuple):
        return None, None, _fail("bad_steps")
    if len(raw) > MAX_STEPS:
        return None, None, _fail("too_big", where="recorded")
    steps, refs = [], []
    for i, item in enumerate(raw):
        if type(item) is not dict or not all(type(k) is str for k in item) or set(item) != STEP_KEYS:
            return None, None, _fail("bad_steps", where="recorded", index=i)
        if not finance_checks._text(item["step"], MAX_STEP_TEXT):
            return None, None, _fail("bad_step", where="recorded", index=i)
        if not ledger._ref_ok(item["ref"], "E"):
            return None, None, _fail("bad_ref", where="recorded", index=i)
        steps.append(item["step"])
        refs.append(item["ref"])
    return steps, refs, None


def _align(a, b):
    """Pairs (i, j) of one longest common subsequence of a and b, from a table of suffix lengths. On a tie the step of `a` is set aside."""
    n, m = len(a), len(b)
    table = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row, below = table[i], table[i + 1]
        for j in range(m - 1, -1, -1):
            row[j] = below[j + 1] + 1 if a[i] == b[j] else max(below[j], row[j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if a[i] == b[j]:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif table[i + 1][j] >= table[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def checklist_compare(expected_steps, recorded_steps) -> dict:
    """Align recorded steps [{step, ref}] with an expected checklist {source, source_date, steps} in order, and list the steps that are
    matched, missing, extra, out of order or duplicated, with 1-based positions and refs."""
    source, source_date, expected, bad = _checklist(expected_steps)
    if bad:
        return bad
    recorded, refs, bad = _recorded(recorded_steps)
    if bad:
        return bad
    pairs = _align(expected, recorded)
    aligned_e, aligned_r = {i for i, _ in pairs}, {j for _, j in pairs}
    loose_e, loose_r = {}, {}
    for i, step in enumerate(expected):
        if i not in aligned_e:
            loose_e.setdefault(step, []).append(i)
    for j, step in enumerate(recorded):
        if j not in aligned_r:
            loose_r.setdefault(step, []).append(j)
    missing, out_of_order, duplicated, extra = [], [], [], []
    for step, where in loose_e.items():
        others = loose_r.get(step, [])
        out_of_order.extend({"step": step, "expected_position": i + 1, "recorded_position": j + 1, "ref": refs[j]} for i, j in zip(where, others))
        missing.extend({"expected_position": i + 1, "step": step} for i in where[len(others):])
    in_list = set(expected)
    for step, where in loose_r.items():
        rest = where[len(loose_e.get(step, [])):]
        target = duplicated if step in in_list else extra
        target.extend({"recorded_position": j + 1, "step": step, "ref": refs[j]} for j in rest)
    missing.sort(key=lambda row: row["expected_position"])
    out_of_order.sort(key=lambda row: row["expected_position"])
    duplicated.sort(key=lambda row: row["recorded_position"])
    extra.sort(key=lambda row: row["recorded_position"])
    counts = {"expected": len(expected), "recorded": len(recorded), "matched_in_order": len(pairs), "missing": len(missing),
              "out_of_order": len(out_of_order), "duplicated": len(duplicated), "extra": len(extra)}
    return {"ok": True, "checklist": {"source": source, "source_date": source_date},
            "same_as_expected": len(pairs) == len(expected) == len(recorded),
            "matched": [{"expected_position": i + 1, "recorded_position": j + 1, "step": expected[i], "ref": refs[j]} for i, j in pairs],
            "missing": missing, "out_of_order": out_of_order, "duplicated": duplicated, "extra": extra, "counts": counts,
            "assumptions": list(CHECKLIST_ASSUMPTIONS), "notes": [NOTE_ALIGNMENT, NOTE_CHECKLIST, NOTE_FACTS]}


# ---------------------------------------------------------------- form arithmetic

def _amount(raw):
    """An exact number of magnitude and denominator at most MAX_AMOUNT, or None."""
    v = timelines._number(raw)
    if v is None or abs(v) > MAX_AMOUNT or v.denominator > MAX_AMOUNT:
        return None
    return v


def _line(raw, index):
    """(line, None) for a form line {line, ref, amount} with an optional pair quantity and unit_price, else (None, refusal)."""
    if type(raw) is not dict or not all(type(k) is str for k in raw) or set(raw) not in (LINE_KEYS, LINE_KEYS | PRICE_KEYS):
        return None, _fail("bad_line", where="lines", index=index)
    if not finance_checks._id(raw["line"]):
        return None, _fail("bad_id", where="lines", index=index)
    if not ledger._ref_ok(raw["ref"], "E"):
        return None, _fail("bad_ref", where="lines", index=index)
    out = {"index": index, "line": raw["line"], "ref": raw["ref"], "amount": _amount(raw["amount"])}
    if out["amount"] is None:
        return None, _fail("bad_amount", where="lines", index=index)
    if "quantity" in raw:
        out["quantity"], out["unit_price"] = _amount(raw["quantity"]), _amount(raw["unit_price"])
        if out["quantity"] is None:
            return None, _fail("bad_quantity", where="lines", index=index)
        if out["unit_price"] is None:
            return None, _fail("bad_unit_price", where="lines", index=index)
    return out, None


def form_arithmetic(lines, total) -> dict:
    """Redo the arithmetic of a form: each line's quantity times unit price against its amount, and the sum of the amounts against the
    stated total {amount, ref}. Lines: [{line, ref, amount, optional quantity and unit_price}]. Exact; every mismatch is listed."""
    if type(lines) not in (list, tuple) or not lines:
        return _fail("bad_lines")
    if len(lines) > MAX_LINES:
        return _fail("too_big", where="lines")
    rows, seen = [], set()
    for i, raw in enumerate(lines):
        row, bad = _line(raw, i)
        if bad:
            return bad
        if row["line"] in seen:
            return _fail("duplicate_id", where="lines", index=i)
        seen.add(row["line"])
        rows.append(row)
    if type(total) is not dict or not all(type(k) is str for k in total) or set(total) != TOTAL_KEYS or not ledger._ref_ok(total["ref"], "E"):
        return _fail("bad_total")
    stated = _amount(total["amount"])
    if stated is None:
        return _fail("bad_total")
    products = [r["quantity"] * r["unit_price"] for r in rows if "quantity" in r]
    if not finance_checks._bounded([r["amount"] for r in rows] + products + [stated]):
        return _fail("too_big", where="denominators")
    out_lines, mismatches = [], []
    for r in rows:
        item = {"index": r["index"], "line": r["line"], "ref": r["ref"], "amount": stats._num(r["amount"])}
        if "quantity" in r:
            computed = r["quantity"] * r["unit_price"]
            item.update(quantity=stats._num(r["quantity"]), unit_price=stats._num(r["unit_price"]), computed_amount=stats._num(computed),
                        difference=stats._num(r["amount"] - computed), line_matches=r["amount"] == computed)
            if r["amount"] != computed:
                mismatches.append({"kind": "line_amount", "index": r["index"], "line": r["line"], "ref": r["ref"]})
        out_lines.append(item)
    added = sum((r["amount"] for r in rows), Fraction(0))
    if added != stated:
        mismatches.append({"kind": "form_total", "ref": total["ref"]})
    return {"ok": True, "lines": out_lines, "sum_of_amounts": stats._num(added), "stated_total": {"amount": stats._num(stated), "ref": total["ref"]},
            "total_difference": stats._num(stated - added), "total_matches": added == stated, "mismatches": mismatches,
            "counts": {"lines": len(rows), "lines_with_price": len(products), "mismatches": len(mismatches)},
            "assumptions": list(FORM_ASSUMPTIONS), "notes": [NOTE_FORM, NOTE_FACTS]}
