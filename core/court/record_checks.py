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
MAX_WEIGHT_KG = 1000
AMOUNT_UNITS = {"mcg": ("mass", Fraction(1, 1000)), "mg": ("mass", Fraction(1)), "g": ("mass", Fraction(1000)),
                "mL": ("volume", Fraction(1)), "L": ("volume", Fraction(1000))}       # scale to mg or to mL
TIME_UNITS = dict(forensics._UNITS["time"])                                           # s, min, h, day: scale to seconds
WEIGHT_UNITS = dict(forensics._UNITS["mass"])                                         # kg, g, lb, oz: scale to kilograms
REPORTED_KEYS = ("value", "unit", "source")
BONES = ("femur", "tibia", "fibula", "humerus", "radius", "ulna")
FORMULA_KEYS = ("bone", "slope", "intercept", "standard_error", "unit", "population", "source", "source_date")
FORMULA_NEEDED = ("bone", "slope", "intercept", "standard_error", "unit", "population", "source")
MAX_LENGTH_CM = 200
MAX_COEFFICIENT = 1000
MAX_STANDARD_ERROR = 50
MAX_K = 4
DEFAULT_K = "2"
STATURE_GUIDANCE = {
    "name": "SWGANTH Stature Estimation",
    "source": "Scientific Working Group for Forensic Anthropology, Stature Estimation, https://www.nist.gov/document/swganthstatureestimationpdf",
    "source_date": "issue date 08/02/2012, revision 1; read 2026-12-20",
}
FINDINGS = ("out_of_order", "before_start", "after_end", "mixed_units", "duplicates", "conflicting_values", "fast_changes")
NOTE_NOT_DIAGNOSIS = ("This checks the record, not the patient. A finding is a fact about the entries as written. It is not a diagnosis and "
                      "says nothing about a cause, a person's identity or a person's state of mind.")
NOTE_PRIVATE = ("Health data is sensitive and private by default (#1849). The result carries only the opaque ids, refs, times and numbers the "
                "caller gave.")
NOTE_RANGE = ("A reference range is not a diagnosis. Ranges differ between laboratories, methods and populations, and a value outside a range "
              "also occurs in healthy people; a value inside a range does not show that a person is well.")
NOTE_DOSE = ("This is arithmetic on reported numbers. It does not say whether a dose or a rate is right, safe or usual, and it gives no "
             "recommended doses.")
NOTE_STATURE = ("An estimate plus or minus k standard errors describes the scatter of the reference sample about the formula. It is not a full "
                "prediction interval, which is wider away from the sample's mean bone length. SWGANTH asks for an explicit prediction interval and "
                "for the word interval, not range.")
NOTE_AGE = ("No age correction is applied. SWGANTH notes that regression formulas estimate a maximum living height and may overestimate "
            "height at death for older adults.")
NOTE_TIBIA = ("SWGANTH lists Trotter's tibia formulas without proper adjustment as unacceptable: her tibia measurement apparently left out the "
              "medial malleolus. Check how the formula's tibia length was measured.")
NOTE_NOT_ID = ("A stature interval narrows a search; it does not identify a person or remains. Comparison with a missing person's records is "
               "for a qualified expert.")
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


# ---------------------------------------------------------------- dose and rate arithmetic

def _divisor(raw, unit, units, limit, bad, bad_unit):
    """(value in the unit, scale of the unit, None), (None, None, None) when neither is given, or (None, None, refusal)."""
    if raw is None and unit is None:
        return None, None, None
    if type(unit) is not str or unit not in units:
        return None, None, _fail(bad_unit)
    v = _exact(raw)
    if v is None or v <= 0 or v * units[unit] > limit:
        return None, None, _fail(bad)
    return v, units[unit], None


def _reported_unit(text, dimension):
    """(amount unit, weight unit or None, time unit or None) from text such as mL/h, mg/kg or mcg/kg/min, or None."""
    parts = text.split("/") if type(text) is str and len(text) <= MAX_UNIT else []
    if not 2 <= len(parts) <= 3 or parts[0] not in AMOUNT_UNITS or AMOUNT_UNITS[parts[0]][0] != dimension:
        return None
    if len(parts) == 3:
        return (parts[0], parts[1], parts[2]) if parts[1] in WEIGHT_UNITS and parts[2] in TIME_UNITS else None
    if parts[1] in WEIGHT_UNITS:
        return parts[0], parts[1], None
    return (parts[0], None, parts[1]) if parts[1] in TIME_UNITS else None


def _in_unit(base, seconds, kilograms, amount_unit, weight_unit, time_unit):
    """The amount (in mg or mL) per weight and per time, in the named units."""
    value = base / AMOUNT_UNITS[amount_unit][1]
    if weight_unit is not None:
        value /= kilograms / WEIGHT_UNITS[weight_unit]
    if time_unit is not None:
        value /= seconds / TIME_UNITS[time_unit]
    return value


def _check_reported(reported, unit, base, seconds, kilograms):
    """(comparison, None) or (None, refusal)."""
    if not _dict(reported, REPORTED_KEYS, REPORTED_KEYS) or _exact(reported["value"]) is None or not _text(reported["source"]):
        return None, _fail("bad_reported")
    parsed = _reported_unit(reported["unit"], AMOUNT_UNITS[unit][0])
    if parsed is None:
        return None, _fail("bad_reported_unit")
    if (parsed[1] is not None and kilograms is None) or (parsed[2] is not None and seconds is None):
        return None, _fail("reported_not_computable")
    value, computed = _exact(reported["value"]), _in_unit(base, seconds, kilograms, *parsed)
    return {"value": _num(value), "unit": reported["unit"], "source": reported["source"], "computed": _num(computed),
            "matches": value == computed, "difference": _num(value - computed),
            "ratio": _num(value / computed) if computed else None}, None


def dose_rate(amount, unit, duration=None, duration_unit=None, weight=None, weight_unit=None, reported=None) -> dict:
    """Exact dose and rate arithmetic from reported numbers: amount per time (such as mL/h), amount per body weight (such as mg/kg) and both
    (such as mg/kg/h). Give a duration with its unit, a weight with its unit, or both. `reported` is an optional {"value", "unit", "source"}:
    a rate written in the record, compared with the computed one after an exact change of units."""
    a = _exact(amount)
    if a is None or a < 0:
        return _fail("bad_amount")
    if type(unit) is not str or unit not in AMOUNT_UNITS:
        return _fail("bad_unit")
    d, d_scale, refusal = _divisor(duration, duration_unit, TIME_UNITS, MAX_SECONDS, "bad_duration", "bad_duration_unit")
    if refusal:
        return refusal
    w, w_scale, refusal = _divisor(weight, weight_unit, WEIGHT_UNITS, MAX_WEIGHT_KG, "bad_weight", "bad_weight_unit")
    if refusal:
        return refusal
    if d is None and w is None:
        return _fail("missing_divisor")
    base = a * AMOUNT_UNITS[unit][1]
    seconds = None if d is None else d * d_scale
    kilograms = None if w is None else w * w_scale
    weights = [None] if w is None else [weight_unit, "kg"]
    times = [None] if d is None else [duration_unit, "h"]
    shapes = []
    for shape in ((unit, wu, tu) for wu in weights for tu in times):
        if shape not in shapes:
            shapes.append(shape)
    rates = [{"value": _num(_in_unit(base, seconds, kilograms, *shape)), "unit": "/".join(p for p in shape if p)} for shape in shapes]
    comparison = None
    if reported is not None:
        comparison, refusal = _check_reported(reported, unit, base, seconds, kilograms)
        if refusal:
            return refusal
    first = rates[0]
    return {"ok": True, "amount": _num(a), "unit": unit, "duration": None if d is None else {"value": _num(d), "unit": duration_unit},
            "weight": None if w is None else {"value": _num(w), "unit": weight_unit}, "rates": rates, "reported": comparison,
            "statement": f"Under these assumptions the calculation gives {first['value']['decimal']} {first['unit']}.",
            "assumptions": ["the amount is the total over the whole duration, given at a constant rate",
                            "the weight is the one the record states; nothing is estimated",
                            "units are changed with exact factors only; mass and volume are never mixed"],
            "notes": [NOTE_DOSE, "Reported figures are often rounded; a small difference from the computed value can be rounding.", NOTE_PRIVATE]}


# ---------------------------------------------------------------- stature interval

def _formula(formula, bone):
    """(slope, intercept, standard error, None) or (None, None, None, refusal)."""
    if not _dict(formula, FORMULA_KEYS, FORMULA_NEEDED):
        return None, None, None, _fail("bad_formula")
    if formula["bone"] != bone:
        return None, None, None, _fail("bone_mismatch")
    if formula["unit"] != "cm":
        return None, None, None, _fail("bad_formula_unit")
    slope, intercept, se = (_exact(formula[key]) for key in ("slope", "intercept", "standard_error"))
    if slope is None or intercept is None or not 0 < slope <= MAX_COEFFICIENT or abs(intercept) > MAX_COEFFICIENT:
        return None, None, None, _fail("bad_formula")
    if se is None or not 0 < se <= MAX_STANDARD_ERROR:
        return None, None, None, _fail("bad_standard_error")
    if not _text(formula["source"]):
        return None, None, None, _fail("missing_formula_source")
    if not _text(formula["population"]):
        return None, None, None, _fail("missing_population")
    if "source_date" in formula and not _text(formula["source_date"]):
        return None, None, None, _fail("bad_formula")
    return slope, intercept, se, None


def stature_range(bone, length_cm, formula, k=None) -> dict:
    """A stature estimate from one long-bone length with a caller-supplied regression formula {"bone", "slope", "intercept",
    "standard_error", "unit": "cm", "population", "source", optional "source_date"}: estimate = slope * length + intercept, and the interval
    estimate plus or minus k standard errors. k is 2 (DEFAULT_K, this module's choice) when None. The module holds no formulas of its own:
    the caller gives the published coefficients, the standard error, the population the formula was derived from and the source."""
    if type(bone) is not str or bone not in BONES:
        return _fail("bad_bone")
    length = _exact(length_cm)
    if length is None or not 0 < length <= MAX_LENGTH_CM:
        return _fail("bad_length")
    slope, intercept, se, refusal = _formula(formula, bone)
    if refusal:
        return refusal
    kv = _exact(DEFAULT_K if k is None else k)
    if kv is None or not 0 < kv <= MAX_K:
        return _fail("bad_k")
    estimate = slope * length + intercept
    low, high = estimate - kv * se, estimate + kv * se
    return {"ok": True, "bone": bone, "length_cm": _num(length), "estimate_cm": _num(estimate), "interval_low_cm": _num(low),
            "interval_high_cm": _num(high), "k": _num(kv), "k_given": k is not None,
            "formula": {"slope": _num(slope), "intercept": _num(intercept), "standard_error": _num(se), "unit": "cm",
                        "population": formula["population"], "source": formula["source"], "source_date": formula.get("source_date"),
                        "checked_by_this_module": False},
            "guidance": STATURE_GUIDANCE,
            "statement": (f"Under these assumptions the calculation gives a stature estimate of {forensics.decimal_string(estimate, 12)} cm, with an "
                          f"interval from {forensics.decimal_string(low, 12)} to {forensics.decimal_string(high, 12)} cm "
                          f"(the estimate plus or minus {forensics.decimal_string(kv, 12)} standard errors)."),
            "assumptions": ["the formula applies only to the population, sex and period it was derived from, as stated by the caller",
                            "the bone was measured the way the formula's authors measured it",
                            "the coefficients and the standard error are copied correctly from the source; this module does not check them"],
            "notes": [NOTE_STATURE, NOTE_AGE] + ([NOTE_TIBIA] if bone == "tibia" else []) + [NOTE_NOT_ID, NOTE_PRIVATE, NOTE_EXPERT]}
