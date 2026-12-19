"""AI court checks on tracks: gaps, implied speeds, reach in a gap and drift bounds (part of #1990, extends #1847 C12, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. A fix is a time-stamped position from the evidence ledger: {ref, at, lat, lon}, where ref
is a ledger id such as E3, at is an ISO 8601 time with a zone offset and lat and lon are exact numbers (text, whole numbers or fractions; a
float is refused because it is not exact). Durations, reach radii and drift displacements are exact fractions. Distances, bearings and the
positions they lead to come from core/court/geometry.py: a sphere of radius 6371008.8 m, 70 digits, approximate, within half a percent.

What this does and does not do: it does arithmetic on positions, times and speeds it is given. A speed limit or a drift velocity is the
caller's input, with its source. An implied speed above the stated maximum is a signal, not a conclusion: a clock error, a position error,
spoofed broadcasts or two vessels under one identity are all possible, and this code does not say which. It does not read imagery, parse
flight plans, follow live feeds or identify anyone. Results say "under these assumptions the calculation gives X", never a cause or a match.
"""
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import pairwise

from core.court import forensics, geometry, intervals, ledger, stats, timelines

MAX_FIXES = 500
MAX_SECONDS = 10 ** 9
MAX_SPEED_MPS = 10 ** 6
MAX_HOURS = 720
MAX_DRIFT_MPS = 10
MAX_DISPLACEMENT_M = 500_000
PRECISION = geometry.PRECISION
US = 10 ** 6
FIX_KEYS = {"ref", "at", "lat", "lon"}
INTERVAL_KEYS = {"low", "high", "source"}
COMPONENT_KEYS = {"east", "north"}
CORNERS = ("south_west", "south_east", "north_east", "north_west")
SPEED_CHECKS = ("above_stated_maximum", "within_stated_maximum", "unclear", "same_time_same_place", "same_time_different_place")
GAP_VERDICTS = {
    "outside_reach": "Under these assumptions the next fix lies outside the reach of the last fix: even the shortest possible distance is "
                     "longer than the highest stated speed times the gap.",
    "within_reach": "Under these assumptions the next fix lies within the reach of the last fix: even the longest possible distance can be "
                    "covered at the lowest stated speed in the gap.",
    "unclear": "Under these assumptions the calculation cannot settle whether the next fix lies within reach: it depends on the speed "
               "interval or on the half percent model error of the Earth.",
}
_ZERO = {"low": "0", "high": "0", "source": "zero"}
_ORIGIN = timelines._ORIGIN[True]
NOTE_SIGNAL = ("An implied speed above the stated maximum, or two places at one time, is a signal and not a conclusion: a clock error, a "
               "position error, spoofed broadcasts or two vessels under one identity are all possible. This does not say which.")
NOTE_INPUTS = ("The positions, times and speeds are inputs from the case file; this code only does the arithmetic. It says nothing about "
               "who was where, and a qualified human expert signs anything that names a cause, a person or a match.")
NOTE_ROUTE = ("The distance between two fixes is the great circle, the shortest route on the sphere. A real route is never shorter, so a "
              "real average speed is at least the implied speed.")
NOTE_SKETCH = ("This is a bounding sketch. Real search planning (for example the US Coast Guard's SAROPS) uses stochastic drift models "
               "with many simulated drifters, leeway categories and currents and winds that change in time and place.")
NOTE_REACH = ("The reach is the stated speed times the gap, exact. Slack is the reach minus the distance, as a range from the lowest reach "
              "and the longest distance to the highest reach and the shortest distance, approximate.")
NOTE_OUTSIDE = ("The object can lie outside the box if the current or the wind changed, if the start is wrong, or if the leeway was not a "
                "constant velocity.")
WOULD_NARROW = ["measured current and wind for the area and the hours of the drift", "a later fix, sighting or recovery position and time",
                "the leeway category of the object and the published leeway rate for it", "a tighter start position or start time"]


def _fail(code, **more):
    """A refusal: {"ok": False, "error": code} and any detail that is not None."""
    out = {"ok": False, "error": code}
    out.update((k, v) for k, v in more.items() if v is not None)
    return out


def _keys(raw, wanted) -> bool:
    """A plain dict whose keys are exactly the texts in `wanted` (mixed-type keys are refused before any set is built)."""
    return type(raw) is dict and all(type(k) is str for k in raw) and set(raw) == wanted


def _time(raw):
    """Microseconds from 0001-01-01T00:00 UTC for an ISO 8601 time with a zone offset, or None."""
    when = forensics._when(raw) if type(raw) is str and timelines._shape(raw) else None
    if when is None or when.tzinfo is None:
        return None
    return timelines._micro(when - _ORIGIN)


def _fix(raw, index):
    """(fix, None) for a valid fix, else (None, refusal). The fix keeps its input index, ref and time text."""
    if not _keys(raw, FIX_KEYS):
        return None, _fail("bad_fix", index=index)
    if not ledger._ref_ok(raw["ref"], "E"):
        return None, _fail("bad_ref", index=index)
    us = _time(raw["at"])
    if us is None:
        return None, _fail("bad_time", index=index)
    lat, lon = timelines._number(raw["lat"]), timelines._number(raw["lon"])
    if lat is None or not -90 <= lat <= 90:
        return None, _fail("bad_latitude", index=index)
    if lon is None or not -180 <= lon <= 180:
        return None, _fail("bad_longitude", index=index)
    return {"index": index, "ref": raw["ref"], "at": raw["at"], "us": us, "lat": lat, "lon": lon}, None


def _interval(raw, low, high):
    """(low, high, source, None) for a {low, high, source} interval inside [low, high], read through intervals.combine_intervals; else a
    refusal code last ("bad_source" or "bad_bounds")."""
    if not _keys(raw, INTERVAL_KEYS):
        return None, None, None, "bad_bounds"
    r = intervals.combine_intervals(raw, _ZERO, "+")
    if not r["ok"]:
        return None, None, None, "bad_source" if r["error"] == "bad_source" else "bad_bounds"
    lo, hi = Fraction(r["inputs"][0]["low"]), Fraction(r["inputs"][0]["high"])
    if not low <= lo <= hi <= high:
        return None, None, None, "bad_bounds"
    return lo, hi, r["inputs"][0]["source"], None


def _speed(raw):
    """(low, high, source, None) for a speed interval above 0 and at most 1000000 m/s, else a refusal last."""
    lo, hi, source, code = _interval(raw, Fraction(0), Fraction(MAX_SPEED_MPS))
    if code == "bad_source":
        return None, None, None, _fail("bad_source")
    if code is not None or lo <= 0:
        return None, None, None, _fail("bad_speed")
    return lo, hi, source, None


def _seconds(us) -> Fraction:
    return Fraction(us, US)


def _point(f) -> dict:
    return {"index": f["index"], "ref": f["ref"], "at": f["at"]}


def _speed_echo(lo, hi, source) -> dict:
    return {"low": stats._num(lo), "high": stats._num(hi), "unit": "m/s", "source": source}


def _travel(a, b, us, lo, hi):
    """feasible_travel at the highest and the lowest stated speed: (check, result at the highest speed) or (None, refusal)."""
    fast = geometry.feasible_travel(a["lat"], a["lon"], b["lat"], b["lon"], _seconds(us), hi)
    slow = geometry.feasible_travel(a["lat"], a["lon"], b["lat"], b["lon"], _seconds(us), lo)
    if not fast.get("ok") or not slow.get("ok"):
        return None, _fail("geometry_refused", detail=fast.get("error") or slow.get("error"))
    if fast["verdict"] == "impossible":
        return "above_stated_maximum", fast
    return ("within_stated_maximum" if slow["verdict"] == "possible" else "unclear"), fast


def _leg(a, b, lo, hi, max_gap):
    """One leg between fixes that are next to each other in time."""
    us = b["us"] - a["us"]
    row = {"from": _point(a), "to": _point(b), "seconds": stats._num(_seconds(us)), "gap": _seconds(us) > max_gap}
    if us == 0:
        r = geometry.great_circle(a["lat"], a["lon"], b["lat"], b["lon"])
        if not r.get("ok"):
            return None, _fail("geometry_refused", detail=r.get("error"))
        same = Decimal(r["distance_m"]) == 0
        row.update(distance_m=r["distance_m"], speed_mps=None, speed_range_mps=None,
                   speed_check="same_time_same_place" if same else "same_time_different_place")
        return row, None
    check, r = _travel(a, b, us, lo, hi)
    if check is None:
        return None, r
    with localcontext() as ctx:
        ctx.prec = PRECISION
        implied = Decimal(r["distance_m"]) / (Decimal(us) / US)
    row.update(distance_m=r["distance_m"], speed_mps=geometry._dec(implied), speed_range_mps=r["speed_needed_mps"], speed_check=check)
    return row, None


def _read_track(fixes):
    """(fixes in input order, None) or (None, refusal)."""
    if type(fixes) not in (list, tuple):
        return None, _fail("bad_fixes")
    if len(fixes) > MAX_FIXES:
        return None, _fail("too_big")
    if len(fixes) < 2:
        return None, _fail("too_few_fixes")
    out = []
    for i, raw in enumerate(fixes):
        f, bad = _fix(raw, i)
        if bad:
            return None, bad
        out.append(f)
    return out, None


def _track(fixes, max_speed_mps, max_gap_s):
    """The result of check_track."""
    track, bad = _read_track(fixes)
    if bad:
        return bad
    lo, hi, source, bad = _speed(max_speed_mps)
    if bad:
        return bad
    max_gap = timelines._number(max_gap_s)
    if max_gap is None or not 0 < max_gap <= MAX_SECONDS:
        return _fail("bad_gap")
    out_of_order = [{"index": b["index"], "ref": b["ref"], "at": b["at"], "previous": _point(a)}
                    for a, b in pairwise(track) if b["us"] < a["us"]]
    timed = sorted(track, key=lambda f: (f["us"], f["index"]))           # our own whole numbers only: never a caller's value
    legs = []
    for a, b in pairwise(timed):
        if b["us"] - a["us"] > MAX_SECONDS * US:
            return _fail("too_big", index=b["index"], detail="two fixes next to each other in time are more than 1000000000 seconds apart")
        row, bad = _leg(a, b, lo, hi, max_gap)
        if bad:
            return bad
        legs.append(row)
    numbered = list(enumerate(legs))
    gaps = [{"leg": k, "from": r["from"], "to": r["to"], "seconds": r["seconds"]} for k, r in numbered if r["gap"]]
    too_fast = [k for k, r in numbered if r["speed_check"] in ("above_stated_maximum", "same_time_different_place")]
    unclear = [k for k, r in numbered if r["speed_check"] == "unclear"]
    same_time = [k for k, r in numbered if r["speed_check"].startswith("same_time")]
    summary = (f"Under these assumptions the calculation gives {len(legs)} legs between {len(track)} fixes: {len(too_fast)} with an implied "
               f"speed above the stated maximum or two places at one time, {len(unclear)} unclear, {len(gaps)} gaps longer than "
               f"{stats._num(max_gap)['decimal']} seconds, {len(same_time)} pairs of fixes at the same time and {len(out_of_order)} fixes "
               f"earlier than the fix before them in the input.")
    return {"ok": True, "fixes": len(track), "in_input_order": not out_of_order, "out_of_order": out_of_order, "legs": legs, "gaps": gaps,
            "too_fast": too_fast, "unclear": unclear, "same_time": same_time, "max_speed_mps": _speed_echo(lo, hi, source),
            "max_gap_seconds": stats._num(max_gap), "summary": summary,
            "assumptions": ["the stated maximum speed is the caller's input, with its source", "the times are as recorded, with their offsets",
                            "the positions are as recorded", "the Earth is a sphere within half a percent",
                            "the route between two fixes is not shorter than the great circle"],
            "notes": [NOTE_SIGNAL, NOTE_ROUTE, NOTE_INPUTS]}


def check_track(fixes, max_speed_mps, max_gap_s) -> dict:
    """Facts about a track of 2 to 500 fixes. `out_of_order` lists fixes that are earlier than the fix before them in the input. The legs join
    fixes next to each other in time (ties keep input order); each has its duration (exact), its great-circle distance and implied speed
    (approximate) and a `speed_check` against `max_speed_mps`, an interval {low, high, source} in m/s: `above_stated_maximum`,
    `within_stated_maximum`, `unclear` (it depends on the interval or the model error), `same_time_same_place` or
    `same_time_different_place`. A leg longer than `max_gap_s` seconds is listed in `gaps`."""
    return _track(fixes, max_speed_mps, max_gap_s)


def _reach(fix_before, fix_after, max_speed_mps):
    """The result of gap_reach."""
    a, bad = _fix(fix_before, 0)
    if bad:
        return bad
    b, bad = _fix(fix_after, 1)
    if bad:
        return bad
    lo, hi, source, bad = _speed(max_speed_mps)
    if bad:
        return bad
    us = b["us"] - a["us"]
    if us <= 0:
        return _fail("bad_order")
    if us > MAX_SECONDS * US:
        return _fail("too_big", detail="the gap is more than 1000000000 seconds")
    check, r = _travel(a, b, us, lo, hi)
    if check is None:
        return r
    verdict = {"above_stated_maximum": "outside_reach", "within_stated_maximum": "within_reach", "unclear": "unclear"}[check]
    t = _seconds(us)
    reach_lo, reach_hi = lo * t, hi * t
    with localcontext() as ctx:
        ctx.prec = PRECISION
        shortest, longest = Decimal(r["shortest_possible_m"]), Decimal(r["longest_possible_m"])
        slack = [geometry._as_decimal(reach_lo) - longest, geometry._as_decimal(reach_hi) - shortest]
        half = geometry._as_decimal(reach_hi) / 2
        minor = (half * half - shortest * shortest / 4).sqrt() if half > shortest / 2 else None
    area = None
    if verdict != "outside_reach":
        area = {"rule": "every place whose distance from the last fix plus its distance to the next fix is at most the highest reach",
                "semi_major_m": stats._num(reach_hi / 2),
                "semi_minor_m_at_most": geometry._dec(minor) if minor is not None else "0",
                "method": "an ellipse with the two fixes as foci; the semi-minor axis is from plane geometry with the shortest possible "
                          "distance, approximate"}
    return {"ok": True, "verdict": verdict, "summary": GAP_VERDICTS[verdict], "from": _point(a), "to": _point(b),
            "seconds": stats._num(t), "reach_m": {"low": stats._num(reach_lo), "high": stats._num(reach_hi)},
            "distance_m": r["distance_m"], "shortest_possible_m": r["shortest_possible_m"], "longest_possible_m": r["longest_possible_m"],
            "slack_m": [geometry._dec(s) for s in slack], "speed_needed_mps": r["speed_needed_mps"], "possible_area": area,
            "max_speed_mps": _speed_echo(lo, hi, source),
            "assumptions": ["the stated speed interval is the caller's input, with its source", "the times and positions are as recorded",
                            "the Earth is a sphere within half a percent", "the route is not shorter than the great circle",
                            "land, traffic, currents and obstacles are not considered: the reach is open water at the stated speed"],
            "notes": [NOTE_REACH, NOTE_SIGNAL, NOTE_INPUTS]}


def gap_reach(fix_before, fix_after, max_speed_mps) -> dict:
    """What was possible in a gap between two fixes: the reach (speed times gap, exact), whether the next fix lies within it (through
    geometry.feasible_travel, at the highest and lowest stated speed), the slack and the area every position in the gap must lie in. The second
    fix must be later (`bad_order`)."""
    return _reach(fix_before, fix_after, max_speed_mps)


def _velocity(raw):
    """((east low, east high), (north low, north high), sources) of a {east, north} pair of intervals in m/s, or a refusal last."""
    if not _keys(raw, COMPONENT_KEYS):
        return None, _fail("bad_velocity")
    parts = []
    for name in ("east", "north"):
        lo, hi, source, code = _interval(raw[name], Fraction(-MAX_DRIFT_MPS), Fraction(MAX_DRIFT_MPS))
        if code == "bad_source":
            return None, _fail("bad_source")
        if code is not None:
            return None, _fail("bad_velocity")
        parts.append({"low": str(lo), "high": str(hi), "source": source})
    return parts, None


def _corner(start, east, north):
    """The place reached from the start by one great-circle leg of length sqrt(east^2 + north^2) on bearing atan2(east, north)."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        e, n = geometry._as_decimal(east), geometry._as_decimal(north)
        dist = (e * e + n * n).sqrt()
        bearing = geometry._wrap(geometry._degrees(geometry._atan2(e, n)), Decimal(0), Decimal(360))
    r = geometry.destination(start["lat"], start["lon"], Fraction(bearing), Fraction(dist))       # exact values: a tiny text such as 1e-32 would be refused
    if not r.get("ok"):
        return None, _fail("geometry_refused", detail=r.get("error"))
    return {"east_m": stats._num(east), "north_m": stats._num(north), "distance_m": geometry._dec(dist), "bearing_degrees": geometry._dec(bearing),
            "latitude": r["latitude"], "longitude": r["longitude"]}, None


def _nearest(lo, hi) -> Fraction:
    """The value of [lo, hi] closest to 0."""
    return Fraction(0) if lo <= 0 <= hi else lo if lo > 0 else hi


def _drift_summary(box, hours) -> str:
    e_lo, e_hi, n_lo, n_hi, h = (stats._num(v)["decimal"] for v in (*box, hours))
    return f"Under these assumptions the calculation gives a drift of {e_lo} to {e_hi} m east and {n_lo} to {n_hi} m north of the start after {h} hours."


def _drift(start, hours, current, leeway):
    """The result of drift_box."""
    s, bad = _fix(start, 0)
    if bad:
        return bad
    h = timelines._number(hours)
    if h is None or not 0 < h <= MAX_HOURS:
        return _fail("bad_hours")
    cur, bad = _velocity(current)
    if bad:
        return bad
    lee, bad = _velocity(leeway)
    if bad:
        return bad
    total = [intervals.combine_intervals(c, w, "+") for c, w in zip(cur, lee)]
    if not all(r["ok"] for r in total):
        return _fail("bad_velocity")
    (e_lo, e_hi), (n_lo, n_hi) = ((Fraction(r["low"]), Fraction(r["high"])) for r in total)
    t = h * 3600
    box = (e_lo * t, e_hi * t, n_lo * t, n_hi * t)
    far = max(abs(box[0]), abs(box[1])) ** 2 + max(abs(box[2]), abs(box[3])) ** 2
    if far > MAX_DISPLACEMENT_M ** 2:
        return _fail("too_big", detail="a corner of the box is more than 500000 m from the start")
    corners = {}
    for name, (east, north) in zip(CORNERS, ((box[0], box[2]), (box[1], box[2]), (box[1], box[3]), (box[0], box[3]))):
        row, bad = _corner(s, east, north)
        if bad:
            return bad
        corners[name] = row
    near = _nearest(box[0], box[1]) ** 2 + _nearest(box[2], box[3]) ** 2
    with localcontext() as ctx:
        ctx.prec = PRECISION
        near_m, far_m = geometry._as_decimal(near).sqrt(), geometry._as_decimal(far).sqrt()
    return {"ok": True, "start": _point(s), "hours": stats._num(h), "seconds": stats._num(t),
            "velocity_mps": {"east": {"low": stats._num(e_lo), "high": stats._num(e_hi)}, "north": {"low": stats._num(n_lo), "high": stats._num(n_hi)}},
            "displacement_m": {"east": {"low": stats._num(box[0]), "high": stats._num(box[1])},
                               "north": {"low": stats._num(box[2]), "high": stats._num(box[3])}},
            "box_area_m2": stats._num((box[1] - box[0]) * (box[3] - box[2])), "corners": corners,
            "nearest_m": geometry._dec(near_m), "farthest_m": geometry._dec(far_m),
            "summary": _drift_summary(box, h),
            "inputs": {"current": {"east": cur[0], "north": cur[1]}, "leeway": {"east": lee[0], "north": lee[1]}},
            "method": "each corner is one great-circle leg from the start (geometry.destination) of length sqrt(east^2 + north^2) on bearing "
                      "atan2(east, north); the displacement box, its area and the nearest and farthest distances are flat east and north metres",
            "assumptions": ["the current and the leeway are constant for the whole drift, each inside its stated interval",
                            "the drift velocity is the current plus the leeway, both supplied by the caller with their sources",
                            "the start position and time are as recorded",
                            "the Earth is a sphere for the corners; the box is flat east and north metres, so its edges and area are approximate"],
            "would_narrow": list(WOULD_NARROW),
            "notes": [NOTE_SKETCH, NOTE_OUTSIDE, NOTE_INPUTS]}


def drift_box(start, hours, current, leeway) -> dict:
    """A bounding box for straight drift from a start fix over `hours` (above 0, at most 720): `current` and `leeway` are {east, north} pairs
    of {low, high, source} intervals in m/s (each component within 10 m/s). The drift velocity is their sum; the displacement box is the
    velocity box times the time, exact; the four corners are placed with geometry.destination. A corner more than 500000 m from the start is
    refused (`too_big`)."""
    return _drift(start, hours, current, leeway)
