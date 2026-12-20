"""AI court checks for medical records: consistency of entries, reference ranges, doses and rates, and stature intervals (part of #1986,
toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact. Every result is an exact fraction, shown with its exact form and a decimal.

What this does and does not do: it measures a record and does arithmetic on the numbers in it. It reports facts about the entries: times out
of order, entries outside a stated stay, one measurement written in two units, duplicates, two values for one measurement at one time, and
changes faster than a caller-supplied limit. It compares a value with a caller-supplied reference range and does dose and rate arithmetic.
It never diagnoses, never says what caused a death or an injury, never identifies a person or remains, never matches dental or skeletal
records and never says anything about a person's mental state. A qualified expert signs anything that names a cause, a person or a match
(#1996). Health data is sensitive and private by default (#1849): results carry only the opaque ids, refs and numbers the caller gave.
"""
from fractions import Fraction
from itertools import pairwise

from core.court import forensics, stats, timelines

MAX_ENTRIES = 2000
MAX_BOUNDS = 100
MAX_RATES = 100
MAX_FINDINGS = 200
MAX_ID = 64
MAX_UNIT = 32
MAX_TEXT = 500
MAX_BITS = 256
MAX_SECONDS = 10 ** 9
US = timelines.US
ENTRY_KEYS = ("record", "ref", "at", "kind", "value", "unit")
BOUND_KEYS = ("record", "start", "end", "label", "source")
RATE_KEYS = ("kind", "unit", "max_change", "per_seconds", "source")
RANGE_KEYS = ("low", "high", "unit", "source", "population", "source_date")
RANGE_NEEDED = ("low", "high", "unit", "source", "population")
POSITIONS = ("below", "at_low", "inside", "at_high", "above")
FINDINGS = ("out_of_order", "before_start", "after_end", "mixed_units", "duplicates", "conflicting_values", "fast_changes")
NOTE_NOT_DIAGNOSIS = ("This checks the record, not the patient. A finding is a fact about the entries as written. It is not a diagnosis and "
                      "says nothing about a cause, a person's identity or a person's state of mind.")
NOTE_PRIVATE = ("Health data is sensitive and private by default (#1849). The result carries only the opaque ids, refs, times and numbers the "
                "caller gave.")
NOTE_RANGE = ("A reference range is not a diagnosis. Ranges differ between laboratories, methods and populations, and a value outside a range "
              "also occurs in healthy people; a value inside a range does not show that a person is well.")
NOTE_EXPERT = "A qualified expert signs anything that names a cause, a person or a match (#1996)."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value):
    return stats._num(value)


def _exact(raw):
    """An exact number, or None. Floats, bools, other types, text that is not a number and anything with too many bits are refused."""
    if type(raw) not in (int, str, Fraction):
        return None
    if type(raw) is int and raw.bit_length() > MAX_BITS:
        return None
    value = forensics.parse_number(raw)
    if value is None or value.numerator.bit_length() > MAX_BITS or value.denominator.bit_length() > MAX_BITS:
        return None
    return value


def _text(raw, limit=MAX_TEXT):
    """Printable text of at most `limit` characters that is not blank."""
    return type(raw) is str and 0 < len(raw) <= limit and raw.isprintable() and raw.strip() != ""


def _unit(raw):
    """A unit label as written, such as mg/dL or mmol/L: 1 to 32 printable characters with no white space."""
    return type(raw) is str and 0 < len(raw) <= MAX_UNIT and raw.isprintable() and not any(c.isspace() for c in raw)


def _time(raw):
    """(microseconds from 0001-01-01T00:00, has a zone) or None. The shape is checked by hand first (timelines._shape)."""
    when = forensics._when(raw) if type(raw) is str and timelines._shape(raw) else None
    if when is None:
        return None
    aware = when.tzinfo is not None
    return timelines._micro(when - timelines._ORIGIN[aware]), aware


def _dict(raw, keys, needed):
    """True when raw is a dict whose keys are all text, all known and include the needed ones."""
    return type(raw) is dict and all(type(k) is str for k in raw) and set(raw) <= set(keys) and set(needed) <= set(raw)


# ---------------------------------------------------------------- record consistency

def _read_entries(entries):
    """(list of parsed entries, None) or (None, refusal)."""
    if type(entries) not in (list, tuple) or not entries:
        return None, _fail("no_entries")
    if len(entries) > MAX_ENTRIES:
        return None, _fail("too_big")
    out, refs = [], set()
    for i, e in enumerate(entries):
        if not _dict(e, ENTRY_KEYS, ENTRY_KEYS):
            return None, _fail("bad_entry", index=i)
        if not timelines._id(e["record"]):
            return None, _fail("bad_record", index=i)
        if not timelines._id(e["ref"]):
            return None, _fail("bad_ref", index=i)
        if not timelines._id(e["kind"]):
            return None, _fail("bad_kind", index=i)
        when = _time(e["at"])
        if when is None:
            return None, _fail("bad_time", index=i)
        value = _exact(e["value"])
        if value is None:
            return None, _fail("bad_value", index=i)
        if not _unit(e["unit"]):
            return None, _fail("bad_unit", index=i)
        if e["ref"] in refs:
            return None, _fail("duplicate_ref", index=i)
        refs.add(e["ref"])
        out.append({"index": i, "record": e["record"], "ref": e["ref"], "at": e["at"], "us": when[0], "aware": when[1], "kind": e["kind"],
                    "value": value, "unit": e["unit"]})
    return out, None


def _read_bounds(bounds):
    """({record: parsed bound}, None) or (None, refusal). None means no bounds."""
    if bounds is None:
        return {}, None
    if type(bounds) not in (list, tuple):
        return None, _fail("bad_bounds")
    if len(bounds) > MAX_BOUNDS:
        return None, _fail("too_big")
    out = {}
    for i, b in enumerate(bounds):
        if not _dict(b, BOUND_KEYS, ("record", "label", "source")) or not ("start" in b or "end" in b):
            return None, _fail("bad_bound", index=i)
        if not timelines._id(b["record"]) or not _text(b["label"]) or not _text(b["source"]):
            return None, _fail("bad_bound", index=i)
        times = {}
        for side in ("start", "end"):
            if side in b:
                times[side] = _time(b[side])
                if times[side] is None:
                    return None, _fail("bad_bound_time", index=i)
        if "start" in times and "end" in times and (times["start"][1] != times["end"][1] or times["start"][0] > times["end"][0]):
            return None, _fail("bad_bound_time", index=i)
        if b["record"] in out:
            return None, _fail("duplicate_bound", index=i)
        out[b["record"]] = {"record": b["record"], "label": b["label"], "source": b["source"], "times": times,
                            "written": {side: b[side] for side in times}}
    return out, None


def _read_rates(max_rates):
    """({(kind, unit): parsed limit}, None) or (None, refusal). None means no limits."""
    if max_rates is None:
        return {}, None
    if type(max_rates) not in (list, tuple):
        return None, _fail("bad_rates")
    if len(max_rates) > MAX_RATES:
        return None, _fail("too_big")
    out = {}
    for i, r in enumerate(max_rates):
        if not _dict(r, RATE_KEYS, RATE_KEYS) or not timelines._id(r["kind"]) or not _unit(r["unit"]) or not _text(r["source"]):
            return None, _fail("bad_rate", index=i)
        change, per = _exact(r["max_change"]), _exact(r["per_seconds"])
        if change is None or change < 0 or per is None or not 0 < per <= MAX_SECONDS:
            return None, _fail("bad_rate", index=i)
        key = (r["kind"], r["unit"])
        if key in out:
            return None, _fail("duplicate_rate", index=i)
        out[key] = {"kind": r["kind"], "unit": r["unit"], "max_change": change, "per_seconds": per, "source": r["source"]}
    return out, None


def _ref(e):
    return {"record": e["record"], "ref": e["ref"], "at": e["at"]}


def _order_findings(by_record):
    """Adjacent entries of one record, in the order given, where the later one has an earlier time."""
    found = []
    for rows in by_record.values():
        for prev, e in pairwise(rows):
            if e["us"] < prev["us"]:
                found.append({**_ref(e), "previous_ref": prev["ref"], "previous_at": prev["at"]})
    return found


def _bound_findings(by_record, bounds):
    before, after = [], []
    for record, rows in by_record.items():
        b = bounds.get(record)
        if b is None:
            continue
        for e in rows:
            if "start" in b["times"] and e["us"] < b["times"]["start"][0]:
                before.append({**_ref(e), "start": b["written"]["start"], "label": b["label"], "source": b["source"]})
            if "end" in b["times"] and e["us"] > b["times"]["end"][0]:
                after.append({**_ref(e), "end": b["written"]["end"], "label": b["label"], "source": b["source"]})
    return before, after


def _unit_findings(by_record):
    found = []
    for record, rows in by_record.items():
        kinds = {}
        for e in rows:
            kinds.setdefault(e["kind"], {}).setdefault(e["unit"], []).append(e["ref"])
        for kind, units in kinds.items():
            if len(units) > 1:
                found.append({"record": record, "kind": kind, "units": sorted(units), "refs_by_unit": {u: units[u] for u in sorted(units)}})
    return found


def _same_time_findings(by_record):
    """Duplicates: same record, time, kind, value and unit under different refs. Conflicts: same record, time, kind and unit, different values."""
    duplicates, conflicts = [], []
    for record, rows in by_record.items():
        groups = {}
        for e in rows:
            groups.setdefault((e["us"], e["kind"], e["unit"]), []).append(e)
        for (_, kind, unit), group in groups.items():
            if len(group) < 2:
                continue
            values = {}
            for e in group:
                values.setdefault(e["value"], []).append(e["ref"])
            for value, refs in values.items():
                if len(refs) > 1:
                    duplicates.append({"record": record, "at": group[0]["at"], "kind": kind, "unit": unit, "value": _num(value), "refs": refs})
            if len(values) > 1:
                conflicts.append({"record": record, "at": group[0]["at"], "kind": kind, "unit": unit,
                                  "values": [{"value": _num(v), "refs": refs} for v, refs in values.items()]})
    return duplicates, conflicts


def _rate_findings(by_record, rates):
    """Consecutive entries in time of one record, kind and unit whose change is faster than the caller's limit. Same-time pairs are left to
    the duplicate and conflict lists."""
    found = []
    for rows in by_record.values():
        series = {}
        for e in rows:
            if (e["kind"], e["unit"]) in rates:
                series.setdefault((e["kind"], e["unit"]), []).append(e)
        for key, group in series.items():
            limit = rates[key]
            group = sorted(group, key=lambda e: (e["us"], e["index"]))
            for prev, e in pairwise(group):
                dt, change = e["us"] - prev["us"], abs(e["value"] - prev["value"])
                if dt == 0 or change * US * limit["per_seconds"] <= limit["max_change"] * dt:
                    continue
                found.append({**_ref(e), "previous_ref": prev["ref"], "previous_at": prev["at"], "kind": e["kind"], "unit": e["unit"],
                              "change": _num(e["value"] - prev["value"]), "seconds": _num(Fraction(dt, US)),
                              "change_per_period": _num(change * US * limit["per_seconds"] / dt), "per_seconds": _num(limit["per_seconds"]),
                              "max_change": _num(limit["max_change"]), "source": limit["source"]})
    return found


def record_consistency(entries, bounds=None, max_rates=None) -> dict:
    """Facts about the entries of a medical record. Each entry is {"record", "ref", "at", "kind", "value", "unit"}. `bounds` is an optional
    list of {"record", "start" and/or "end", "label", "source"}, such as an admission and a discharge. `max_rates` is an optional list of
    {"kind", "unit", "max_change", "per_seconds", "source"}: a change faster than that limit is listed. The limits are the caller's, with
    their source; this module has none of its own."""
    rows, refusal = _read_entries(entries)
    if refusal:
        return refusal
    bound_map, refusal = _read_bounds(bounds)
    if refusal:
        return refusal
    rates, refusal = _read_rates(max_rates)
    if refusal:
        return refusal
    zones = {e["aware"] for e in rows} | {t[1] for b in bound_map.values() for t in b["times"].values()}
    if len(zones) > 1:
        return _fail("mixed_zones")
    by_record = {}
    for e in rows:
        by_record.setdefault(e["record"], []).append(e)
    before, after = _bound_findings(by_record, bound_map)
    duplicates, conflicts = _same_time_findings(by_record)
    lists = dict(zip(FINDINGS, (_order_findings(by_record), before, after, _unit_findings(by_record), duplicates, conflicts,
                                _rate_findings(by_record, rates))))
    counts = {name: len(found) for name, found in lists.items()}
    total = sum(counts.values())
    return {"ok": True, "entries": len(rows), "records": sorted(by_record), "consistent": total == 0,
            "findings": {name: found[:MAX_FINDINGS] for name, found in lists.items()}, "counts": counts,
            "truncated": sorted(name for name, n in counts.items() if n > MAX_FINDINGS),
            "records_without_bounds": sorted(r for r in by_record if r not in bound_map) if bound_map else [],
            "statement": f"Under these assumptions the calculation gives {total} finding" + ("" if total == 1 else "s") + " in the record.",
            "assumptions": ["the order of the entries is the order the record gives them in; out of order compares neighbours in that order",
                            "times are read as written; times with a zone are compared in UTC",
                            "units are compared as written labels; nothing is converted",
                            "a rate limit applies only to its own kind and unit, and only the caller's limits are used"],
            "notes": ["A duplicate or a conflict can be a copying error, a correction or two real measurements; the record alone does not say which.",
                      NOTE_NOT_DIAGNOSIS, NOTE_PRIVATE, NOTE_EXPERT]}


# ---------------------------------------------------------------- reference range

def reference_range(value, unit, range) -> dict:
    """Where a reported value lies against a caller-supplied reference range {"low", "high", "unit", "source", "population", optional
    "source_date"}: below, at_low, inside, at_high or above. The range is closed. The units must be written the same; nothing is converted."""
    v = _exact(value)
    if v is None:
        return _fail("bad_value")
    if not _unit(unit):
        return _fail("bad_unit")
    if not _dict(range, RANGE_KEYS, RANGE_NEEDED):
        return _fail("bad_range")
    low, high = _exact(range["low"]), _exact(range["high"])
    if low is None or high is None or low > high:
        return _fail("bad_range_bounds")
    if not _unit(range["unit"]):
        return _fail("bad_range_unit")
    if not _text(range["source"]):
        return _fail("missing_range_source")
    if not _text(range["population"]):
        return _fail("missing_population")
    if "source_date" in range and not _text(range["source_date"]):
        return _fail("bad_range")
    if range["unit"] != unit:
        return _fail("unit_mismatch")
    if v < low:
        position, gap = "below", low - v
    elif v > high:
        position, gap = "above", v - high
    else:
        position, gap = ("at_low" if v == low else "at_high" if v == high else "inside"), Fraction(0)
    return {"ok": True, "value": _num(v), "unit": unit, "position": position, "outside_by": _num(gap),
            "range": {"low": _num(low), "high": _num(high), "unit": range["unit"], "source": range["source"], "population": range["population"],
                      "source_date": range.get("source_date")},
            "statement": f"Under these assumptions the calculation gives a value {position.replace('_', ' ')} the reference range.",
            "assumptions": ["the range is closed: a value equal to a limit is at that limit, not outside",
                            "the range, its source and its population are the caller's; this module holds no ranges of its own",
                            "the value and the range use the same unit, written the same way; nothing is converted"],
            "notes": [NOTE_RANGE, NOTE_PRIVATE, NOTE_EXPERT]}
