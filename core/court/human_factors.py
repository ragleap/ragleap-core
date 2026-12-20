"""AI court checks for human factors: alarm response times from a timeline (part of #1989, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Every record carries the evidence item that records it (`ref`, a ledger id such as E3)
and a time in ISO 8601 with a zone offset, read the same way as core/court/tracks.py reads a fix. Times and durations are exact: whole
microseconds, shown as exact fractions of a second. Numbers are whole numbers, fractions or decimals written as text; a float is refused
because it is not exact.

What this does and does not do: it puts alarms and operator actions on one clock and reports facts: which action came first, how long after
the alarm, which alarms have no matching action inside the window and how many alarms were active at once. Which action answers which alarm
is the caller's input, with the alarm record. It never judges a person's competence, never assigns blame and never names a cause. A gap in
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
STATUSES = {
    "response_within_window": "Under these assumptions the first matching action in the record came at or before the end of the window.",
    "first_response_after_window": "Under these assumptions the first matching action in the record came after the end of the window.",
    "no_matching_action_in_record": "Under these assumptions the record holds no matching action at or after the alarm.",
}
NOTE_FACTS = ("These are facts of the record under the stated assumptions. They do not judge anyone's competence, assign blame or name a "
              "cause; a qualified human expert signs anything that does (#1996).")
NOTE_GAPS = ("A gap in the record is not proof that nothing was done: an action can be unrecorded, recorded under another type, or "
             "recorded on a clock that differs from the alarm clock.")
NOTE_WORKLOAD = ("The count of active alarms is a workload signal only. It counts alarms, not their urgency, and it does not show what the "
                 "operator could see or hear.")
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
