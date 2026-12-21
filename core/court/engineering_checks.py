"""AI court checks for engineering: weight and balance, tolerance stacks, electrical loads and parameter rates (part of #1985, toolkit #1973).

Plain code, standard library only: no network, no database, no files and no model. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Off by default: nothing calls this module yet.

Every input number is an exact whole number, fraction or decimal written as text, or a Python whole number; a float is refused because it
is not exact. Every item carries the evidence item that records it (`ref`, written E1, E2, ... as the ledger writes it), and every limit
the caller supplies (an envelope, a supply voltage, a fuse or breaker rating, a largest rate) carries its `source`. This module holds no reference table and knows no limit of its own.

A result says what the calculation gives under the listed assumptions. It never says what caused an accident or a failure, and it never
names a person. Plane geometry is geometry.point_in_polygon and geometry.polygon_area. Sample timing (repeated, missing and off-grid
samples) is signals.frame_timing and aliasing is signals.sampling_check; parameter_jumps checks only the rate of change between samples.

Exact and approximate: weight and balance, the worst-case stack, the load currents and the rates of change are exact fractions. The root sum of squares (RSS) of a stack is a
square root, irrational in general: it is given as the exact sum of squares and a bracket of two 12-place decimals that contains the root
(study_checks._root_bracket), and the RSS range is widened outward to the bracket.
"""
import re
from itertools import pairwise
from math import lcm

from core.court import forensics, geometry, stats, study_checks

MAX_ITEMS = 500
MAX_DIMENSIONS = 200
MAX_LOADS = 200
MAX_COUNT = 10_000
MAX_SAMPLES = 5000
MAX_ROWS = 100
MAX_POINTS = 100
MAX_VALUE_BITS = 256
MAX_BITS = stats.MAX_BITS
MAX_NAME = 60
MAX_UNIT = 20
MAX_SOURCE = 500
_ID = re.compile(rf"[A-Za-z0-9_.:-]{{1,{MAX_NAME}}}", re.ASCII)            # the same opaque ids finance_checks accepts
_REF = re.compile(r"E[1-9][0-9]{0,10}", re.ASCII)          # the same refs ledger._ref_ok accepts
ITEM_FIELDS = ("name", "weight", "arm", "ref")
ENVELOPE_FIELDS = ("points", "source", "weight_unit", "arm_unit")
POSITIONS = ("inside", "boundary", "outside")
DIMENSION_FIELDS = ("name", "nominal", "plus", "minus", "unit", "ref", "direction")
DIMENSION_REQUIRED = ("name", "nominal", "plus", "minus", "unit", "ref")
DIRECTIONS = (1, -1)
LOAD_FIELDS = ("name", "watts", "ref", "count")
LOAD_REQUIRED = ("name", "watts", "ref")
STATUSES = ("below_rating", "at_rating", "above_rating")
SAMPLE_FIELDS = ("t", "value", "ref")
RATE_FIELDS = ("per_second", "unit", "source")
BOUND_PLACES = study_checks.BOUND_PLACES
NOTE_CAUSE = "Under these assumptions the calculation gives the numbers above. It does not say what caused anything and it names no person."
NOTE_INPUTS = "Every number is an input from the case file or the caller's stated source; this code only does the arithmetic."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text(value, limit):
    return type(value) is str and 0 < len(value) <= limit and bool(value.strip()) and value.isprintable()


def _exact(value, low=None):
    """An exact number, or None. Only text and whole numbers are read: a float, a bool, a Fraction object and anything longer than
    MAX_VALUE_BITS bits are refused, before the parser turns a large integer into text."""
    if type(value) is int:
        if value.bit_length() > MAX_VALUE_BITS:
            return None
    elif type(value) is not str:
        return None
    v = forensics.parse_number(value)
    if v is None or max(v.numerator.bit_length(), v.denominator.bit_length()) > MAX_VALUE_BITS:
        return None
    if low is not None and v < low:
        return None
    return v


def _bounded(values):
    """True when the common denominator stays small enough that every exact sum is cheap."""
    common = 1
    for v in values:
        common = lcm(common, v.denominator)
        if common.bit_length() > MAX_BITS:
            return False
    return True


def _str_keys(raw):
    return all(type(k) is str for k in raw)


def _record(raw, index, fields, required, checks):
    """One dict entry checked field by field: (dict of parsed values, None) or (None, failure). A field that is present is checked even
    when it is None: None never means absent. Keys that are not text are refused before any sort."""
    if not isinstance(raw, dict):
        return None, _fail("bad_entry", index=index)
    if not _str_keys(raw):
        return None, _fail("unknown_field", index=index, field=None)
    unknown = sorted(k for k in raw if k not in fields)
    if unknown:
        return None, _fail("unknown_field", index=index, field=unknown[0])
    missing = [k for k in required if k not in raw]
    if missing:
        return None, _fail("missing_field", index=index, field=missing[0])
    row = {"index": index}
    for k in fields:
        if k in raw:
            code, check = checks[k]
            value = check(raw[k])
            if value is None:
                return None, _fail(code, index=index)
            row[k] = value
    return row, None


def _entries(raw, high, fields, required, checks):
    if not isinstance(raw, (list, tuple)) or not 1 <= len(raw) <= high:
        return None, _fail("bad_entries")
    out = []
    for i, e in enumerate(raw):
        row, err = _record(e, i, fields, required, checks)
        if err:
            return None, err
        out.append(row)
    return out, None


def _ref(value):
    return value if type(value) is str and _REF.fullmatch(value) else None


def _name(value):
    """An opaque case-local id such as `fuel` or `part-2`: letters, digits and _ . : - only, so a person's name cannot be written in."""
    return value if type(value) is str and _ID.fullmatch(value) else None


def _cite(row):
    return {"index": row["index"], "ref": row["ref"], "name": row["name"]}


# ---------------------------------------------------------------- weight and balance

_ITEM_CHECKS = {
    "name": ("bad_name", _name),
    "ref": ("bad_ref", _ref),
    "weight": ("bad_weight", _exact),
    "arm": ("bad_arm", _exact),
}


def _corner(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    arm, weight = _exact(raw[0]), _exact(raw[1])
    if arm is None or weight is None or abs(arm) > geometry.MAX_ABS or abs(weight) > geometry.MAX_ABS:
        return None
    return arm, weight


def _envelope(raw):
    """(corners, source, weight_unit, arm_unit, None) or (None, ..., failure)."""
    nothing = (None, None, None, None)
    if not isinstance(raw, dict) or not _str_keys(raw) or set(raw) != set(ENVELOPE_FIELDS):
        return (*nothing, _fail("bad_envelope"))
    if not _text(raw["source"], MAX_SOURCE):
        return (*nothing, _fail("bad_source"))
    if not _text(raw["weight_unit"], MAX_UNIT) or not _text(raw["arm_unit"], MAX_UNIT):
        return (*nothing, _fail("bad_unit"))
    points = raw["points"]
    if not isinstance(points, (list, tuple)) or not 3 <= len(points) <= MAX_POINTS:
        return (*nothing, _fail("bad_envelope"))
    corners = []
    for i, p in enumerate(points):
        c = _corner(p)
        if c is None:
            return (*nothing, _fail("bad_point", index=i))
        corners.append(c)
    shape = geometry.polygon_area(corners)
    if shape.get("ok") is not True:
        return (*nothing, _fail("envelope_not_simple"))
    return corners, raw["source"], raw["weight_unit"], raw["arm_unit"], None


def _position(cg, weight, corners):
    """Where (cg, weight) lies against the envelope: a point outside the corners' bounding box is outside, so geometry is only asked
    about points inside its coordinate limit."""
    arms, weights = [c[0] for c in corners], [c[1] for c in corners]
    if not (min(arms) <= cg <= max(arms) and min(weights) <= weight <= max(weights)):
        return "outside"
    found = geometry.point_in_polygon((cg, weight), corners)
    return found["position"] if found.get("ok") is True and found.get("position") in POSITIONS else None


def weight_and_balance(items, envelope) -> dict:
    """Total weight, total moment and centre of gravity (CG = total moment / total weight, exact) of the listed items, and where the point
    (CG, total weight) lies against a CG envelope the caller supplies with its source. A point on the envelope's edge counts as within it.
    An item's weight may be negative (an item removed); the total must be above zero."""
    rows, err = _entries(items, MAX_ITEMS, ITEM_FIELDS, ITEM_FIELDS, _ITEM_CHECKS)
    if err:
        return err
    corners, source, weight_unit, arm_unit, err = _envelope(envelope)
    if err:
        return err
    if not _bounded([r["weight"] for r in rows] + [r["arm"] for r in rows]):
        return _fail("too_big")
    total_weight = sum(r["weight"] for r in rows)
    total_moment = sum(r["weight"] * r["arm"] for r in rows)
    if total_weight <= 0:
        return _fail("bad_total_weight")
    cg = total_moment / total_weight
    position = _position(cg, total_weight, corners)
    if position is None:
        return _fail("bad_envelope")
    within = position != "outside"
    place = {"inside": "inside", "boundary": "on the edge of", "outside": "outside"}[position]
    moment_unit = f"{weight_unit} x {arm_unit}"
    return {"ok": True, "weight_unit": weight_unit, "arm_unit": arm_unit, "moment_unit": moment_unit,
            "items": [{**_cite(r), "weight": stats._num(r["weight"]), "arm": stats._num(r["arm"]), "moment": stats._num(r["weight"] * r["arm"])}
                      for r in rows],
            "total_weight": stats._num(total_weight), "total_moment": stats._num(total_moment), "cg": stats._num(cg),
            "position": position, "within_envelope": within,
            "envelope": {"source": source, "corners": [[stats._num(a), stats._num(w)] for a, w in corners]},
            "reading": (f"Under these assumptions the calculation gives a total weight of {stats._num(total_weight)['decimal']} {weight_unit} "
                        f"and a CG {stats._num(cg)['decimal']} {arm_unit} from the datum, {place} the stated envelope."),
            "assumptions": ["every weight is in the envelope's weight unit and every arm in its arm unit, measured from the same datum",
                            "the list holds every item on board, including the empty weight, fuel, people and cargo",
                            "the envelope is the one that applies to this aircraft or machine and this phase (for example takeoff), as the source says",
                            "a point on the edge of the envelope counts as within it"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE,
                      "The CG is exact. A loading chart read by eye, or a CG rounded to two places, can differ from it in the last digits."]}


# ---------------------------------------------------------------- tolerance stack

def _unit(value):
    return value if _text(value, MAX_UNIT) else None


def _direction(value):
    return value if type(value) is int and value in DIRECTIONS else None


_DIMENSION_CHECKS = {
    "name": ("bad_name", _name),
    "ref": ("bad_ref", _ref),
    "unit": ("bad_unit", _unit),
    "nominal": ("bad_nominal", _exact),
    "plus": ("bad_plus", lambda v: _exact(v, 0)),
    "minus": ("bad_minus", lambda v: _exact(v, 0)),
    "direction": ("bad_direction", _direction),
}


def _band(r):
    """The lowest and highest value one dimension adds to the stack, with its direction applied."""
    low, high = r["nominal"] - r["minus"], r["nominal"] + r["plus"]
    return (low, high) if r.get("direction", 1) == 1 else (-high, -low)


def tolerance_stack(dimensions) -> dict:
    """A linear stack of dimensions, each a nominal size with a plus and a minus tolerance (both given as sizes at or above zero) and a
    direction (1 adds it, -1 takes it away; 1 unless given). The worst case adds every band at its limits and is exact. The root sum of
    squares (RSS) centres each band on its middle and adds the half widths as a root sum of squares; it is a statistical estimate, not a
    bound, and the root comes as a bracket of two decimals."""
    rows, err = _entries(dimensions, MAX_DIMENSIONS, DIMENSION_FIELDS, DIMENSION_REQUIRED, _DIMENSION_CHECKS)
    if err:
        return err
    units = {r["unit"] for r in rows}
    if len(units) != 1:
        return _fail("mixed_units")
    unit = units.pop()
    if not _bounded([v for r in rows for v in (r["nominal"], r["plus"], r["minus"])]):
        return _fail("too_big")
    bands = [_band(r) for r in rows]
    nominal = sum(r["nominal"] * r.get("direction", 1) for r in rows)
    worst_low, worst_high = sum(b[0] for b in bands), sum(b[1] for b in bands)
    centre = sum((b[0] + b[1]) / 2 for b in bands)
    squares = sum(((b[1] - b[0]) / 2) ** 2 for b in bands)
    root_low, root_high = study_checks._root_bracket(squares)
    widest = forensics.parse_number(root_high)
    return {"ok": True, "unit": unit, "dimensions": len(rows),
            "contributions": [{**_cite(r), "direction": r.get("direction", 1), "low": stats._num(b[0]), "high": stats._num(b[1])}
                              for r, b in zip(rows, bands)],
            "nominal": stats._num(nominal),
            "worst_case": {"low": stats._num(worst_low), "high": stats._num(worst_high), "width": stats._num(worst_high - worst_low)},
            "rss": {"centre": stats._num(centre), "sum_of_squares": stats._num(squares), "half_width_bracket": [root_low, root_high],
                    "half_width_exact": root_low == root_high, "low_at_least": stats._num(max(centre - widest, worst_low)),
                    "high_at_most": stats._num(min(centre + widest, worst_high)),
                    "assumptions": ["the dimensions vary independently of each other",
                                    "each dimension is centred on the middle of its tolerance band (an uneven band is shifted to its middle)",
                                    "each dimension is spread roughly like a normal distribution, with its tolerance the same number of standard deviations for every dimension (for example 3)"],
                    "note": "The RSS range is an estimate of where most assemblies fall under these assumptions, not a limit. The worst case is the limit."},
            "reading": (f"Under these assumptions the calculation gives a worst-case stack from {stats._num(worst_low)['decimal']} to "
                        f"{stats._num(worst_high)['decimal']} {unit}."),
            "assumptions": ["the stack is linear: each dimension adds or takes away along one line",
                            "every size and tolerance is in the one stated unit",
                            "the list holds every dimension in the chain"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE,
                      (f"The RSS half width lies within the bracket of two {BOUND_PLACES}-place decimals; low_at_least and high_at_most use its upper end, "
                       "so they are rounded outward, but never past the worst case: the exact RSS range always lies inside it.")]}


# ---------------------------------------------------------------- electrical load

def _count(value):
    v = _exact(value, 1)
    return int(v) if v is not None and v.denominator == 1 and v <= MAX_COUNT else None


_LOAD_CHECKS = {
    "name": ("bad_name", _name),
    "ref": ("bad_ref", _ref),
    "watts": ("bad_watts", lambda v: _exact(v, 0)),
    "count": ("bad_count", _count),
}


def _stated(raw, key):
    """(value above zero, source) from a dict {key: number, "source": text}, or (None, None)."""
    if not isinstance(raw, dict) or not _str_keys(raw) or set(raw) != {key, "source"} or not _text(raw["source"], MAX_SOURCE):
        return None, None
    value = _exact(raw[key], 0)
    return (value, raw["source"]) if value is not None and value > 0 else (None, None)


def electrical_load(loads, supply_voltage, fuse_rating) -> dict:
    """The current each load draws (I = count x P / V, exact) and their sum, compared with a fuse or breaker rating. The supply voltage is
    {"volts": number, "source": text} and the rating {"amps": number, "source": text}. The loads are taken as resistive (power factor 1),
    steady and all on at once. The margin is the rating minus the total current."""
    rows, err = _entries(loads, MAX_LOADS, LOAD_FIELDS, LOAD_REQUIRED, _LOAD_CHECKS)
    if err:
        return err
    volts, volts_source = _stated(supply_voltage, "volts")
    if volts is None:
        return _fail("bad_voltage")
    amps, amps_source = _stated(fuse_rating, "amps")
    if amps is None:
        return _fail("bad_rating")
    if not _bounded([r["watts"] for r in rows] + [volts, amps]):
        return _fail("too_big")
    currents = [r.get("count", 1) * r["watts"] / volts for r in rows]
    total = sum(currents)
    power = sum(r.get("count", 1) * r["watts"] for r in rows)
    margin = amps - total
    status = "below_rating" if margin > 0 else "at_rating" if margin == 0 else "above_rating"
    return {"ok": True, "supply_voltage": {"volts": stats._num(volts), "source": volts_source},
            "rating": {"amps": stats._num(amps), "source": amps_source},
            "loads": [{**_cite(r), "count": r.get("count", 1), "watts": stats._num(r["watts"]), "amps": stats._num(i)} for r, i in zip(rows, currents)],
            "total_watts": stats._num(power), "total_amps": stats._num(total), "margin_amps": stats._num(margin),
            "share_of_rating": stats._num(total / amps), "status": status,
            "reading": (f"Under these assumptions the calculation gives a total current of {stats._num(total)['decimal']} A against a stated "
                        f"rating of {stats._num(amps)['decimal']} A, a margin of {stats._num(margin)['decimal']} A."),
            "assumptions": ["every load is resistive: power factor 1, so the current is the power over the voltage",
                            "steady state: no start-up or inrush current",
                            "every listed load runs at its stated power at the same time",
                            "the stated voltage is the voltage at the loads (DC, or single-phase AC RMS)",
                            "every load is on the circuit that the rated fuse or breaker protects"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE,
                      "A fuse or breaker does not open at its rating at once: how long it carries a current depends on its time-current curve, which is not modelled here.",
                      "No derating rule (for example for continuous loads) is applied; a rule that applies must come from its own source.",
                      "This compares currents with a rating. It does not say whether a fuse opened, whether a wire overheated or what started a fire."]}


# ---------------------------------------------------------------- parameter rates

_SAMPLE_CHECKS = {
    "ref": ("bad_ref", _ref),
    "t": ("bad_time", _exact),
    "value": ("bad_value", _exact),
}


def _max_rate(raw):
    """(rate above zero, unit, source) from {"per_second": number, "unit": text, "source": text}, or (None, None, None)."""
    if not isinstance(raw, dict) or not _str_keys(raw) or set(raw) != set(RATE_FIELDS):
        return None, None, None
    if not _text(raw["unit"], MAX_UNIT) or not _text(raw["source"], MAX_SOURCE):
        return None, None, None
    rate = _exact(raw["per_second"], 0)
    return (rate, raw["unit"], raw["source"]) if rate is not None and rate > 0 else (None, None, None)


def parameter_jumps(samples, max_rate) -> dict:
    """Pairs of neighbouring samples of one recorded parameter whose rate of change (change in value over change in time, exact) is
    larger in size than a stated largest rate. A sample is {"t": seconds, "value": number, "ref": evidence ref}, in time order; times must
    increase. `max_rate` is {"per_second": number, "unit": the value's unit, "source": text}. Sample timing itself is not checked here: that
    is signals.frame_timing."""
    rows, err = _entries(samples, MAX_SAMPLES, SAMPLE_FIELDS, SAMPLE_FIELDS, _SAMPLE_CHECKS)
    if err:
        return err
    if len(rows) < 2:
        return _fail("bad_entries")
    limit, unit, source = _max_rate(max_rate)
    if limit is None:
        return _fail("bad_max_rate")
    for a, b in pairwise(rows):
        if b["t"] <= a["t"]:
            return _fail("time_not_increasing", index=b["index"])
    if not _bounded([v for r in rows for v in (r["t"], r["value"])] + [limit]):
        return _fail("too_big")
    jumps, count, largest, largest_at = [], 0, None, None
    for a, b in pairwise(rows):
        seconds, change = b["t"] - a["t"], b["value"] - a["value"]
        rate = change / seconds
        if largest is None or abs(rate) > largest:
            largest, largest_at = abs(rate), b["index"]
        if abs(rate) > limit:
            count += 1
            if len(jumps) < MAX_ROWS:              # rows past the cap are counted, not built
                jumps.append({"index": b["index"], "from": {"index": a["index"], "ref": a["ref"]}, "to": {"index": b["index"], "ref": b["ref"]},
                              "seconds": stats._num(seconds), "change": stats._num(change), "rate_per_second": stats._num(rate)})
    return {"ok": True, "samples": len(rows), "pairs": len(rows) - 1, "unit": unit,
            "max_rate": {"per_second": stats._num(limit), "source": source}, "jumps": jumps, "count": count, "truncated": count > MAX_ROWS,
            "largest_rate_per_second": stats._num(largest), "largest_at": largest_at,
            "reading": (f"Under these assumptions the calculation gives {count} of {len(rows) - 1} sample pairs changing faster than "
                        f"{stats._num(limit)['decimal']} {unit} per second."),
            "assumptions": ["the times are in seconds on one clock and the values in the stated unit",
                            "the stated largest rate applies to this parameter in this phase, as the source says",
                            "the rate between two samples is the straight line between them: the true rate in between can be larger"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE,
                      "A rate above the stated largest is a signal and not a conclusion: a sensor fault, a dropout, a recorder sync slip, a unit change or a real event can each give it.",
                      "Sample timing (repeated, missing and off-grid samples) is signals.frame_timing; comparing a recorder timeline with other sources is not built (#1990)."]}
