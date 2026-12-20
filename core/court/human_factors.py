"""AI court checks for human factors: alarm response times and reaction-time bounds (part of #1989, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Every record carries the evidence item that records it (`ref`, a ledger id such as E3)
and a time in ISO 8601 with a zone offset, read the same way as core/court/tracks.py reads a fix. Times and durations are exact: whole
microseconds, shown as exact fractions of a second. Numbers are whole numbers, fractions or decimals written as text; a float is refused
because it is not exact.

What this does and does not do: it puts alarms and operator actions on one clock and reports facts: which action came first, how long after
the alarm, which alarms have no matching action inside the window and how many alarms were active at once. Which action answers which alarm
is the caller's input, with the alarm record. It compares a response time with a perception-reaction range that the caller supplies with
its source and date; inside or outside that range is a signal, never a conclusion about a person. It never judges a person's competence, never assigns blame and never names a cause. A gap in
the record is not proof that nothing was done. Results say "under these assumptions the calculation gives X".
"""
from fractions import Fraction

from core.court import finance_checks, ledger, stats, timelines, tracks

MAX_ALARMS = 500
MAX_ACTIONS = 2000
MAX_ANSWERS = 50
MAX_SECONDS = 10 ** 6
US = timelines.US
ALARM_KEYS = {"id", "type", "at", "ref", "answered_by"}
ACTION_KEYS = {"id", "type", "at", "ref"}
INTERVAL_KEYS = tracks.INTERVAL_KEYS
REFERENCE_KEYS = INTERVAL_KEYS | {"source_date"}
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
        if (type(answers) not in (list, tuple) or not 0 < len(answers) <= MAX_ANSWERS
                or not all(finance_checks._id(a) for a in answers)):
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
    """(low, high, source, None) for a {low, high, source} range from 0 to MAX_SECONDS seconds, read through tracks._interval, else
    (None, None, None, refusal)."""
    part = {k: raw[k] for k in INTERVAL_KEYS} if keys == REFERENCE_KEYS else raw
    low, high, source, code = tracks._interval(part, Fraction(0), Fraction(MAX_SECONDS))
    if code == "bad_source":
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
