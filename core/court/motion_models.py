"""AI court mathematics: motion, decay and epidemic models with stated ranges (part of #1977, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are intervals {low, high, unit, source} of exact numbers (whole numbers, fractions or
decimals written as text); a float is refused because it is not exact. It reuses the solvers and helpers in core/court/calculus.py.

Exact and approximate: free_fall and projectile take the launch velocity as horizontal and vertical components, so no sine or cosine is
needed; apex height and the square of the impact speed are exact fractions, and times, ranges and speeds are bounded with exact integer square
roots, rounded outward. decay_time bounds its logarithms the same way. projectile_with_drag and sir_epidemic step a differential equation with
calculus.solve_ode, report the step size and an error estimate, and give the smallest and largest result over the corners of the input
intervals; for a nonlinear model the corners need not bound the true range. A result is worded "under these assumptions the calculation gives";
it never names a cause or a person, and a decay result is a model elapsed time, not a calibrated date.
"""
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import product

from core.court import calculus, forensics, reference_tables

_fail, _show, _checked, _exact, _whole = calculus._fail, calculus._show, calculus._checked, calculus._exact, calculus._whole
PRECISION = calculus.PRECISION
BOUND_PLACES = calculus.BOUND_PLACES
MAX_CHUNKS = 200
MAX_CHUNK_STEPS = 50
MAX_WORK = 100_000
MAX_COVERAGE = 3
DEFAULT_CHUNKS = 20
DEFAULT_SIR_CHUNKS = 40
DEFAULT_CHUNK_STEPS = 4
DRAG_MODELS = ("linear", "quadratic")
DRAG_UNITS = {"linear": "1/s", "quadratic": "1/m"}
SPEED_UNITS = dict(forensics._UNITS["speed"])
TIME_UNITS = (*forensics._UNITS["time"], "y")
ROOT_SHARE = 2 ** 30
REFINE_PASSES = 4
with localcontext() as _ctx:
    _ctx.prec = PRECISION
    _LN2 = Fraction(Decimal(2).ln())
LN2_LOW, LN2_HIGH = _LN2 - Fraction(1, 10 ** (PRECISION - 5)), _LN2 + Fraction(1, 10 ** (PRECISION - 5))
NOTE_CORNERS = ("The range is the smallest and largest result over the corners of the input intervals. The model is nonlinear, so the corners "
                "need not bound it: a value inside the intervals can give a result outside this range.")
NOTE_SIR = ("This is a model sketch with large uncertainty: one well-mixed population, constant rates, no births, deaths, travel or changes in "
            "behaviour. It is not a claim about any real outbreak, and it does not say who infected whom.")
NOTE_DECAY = "This is a model elapsed time under the stated half-life, not a calibrated date. Radiocarbon ages need a calibration curve, which this does not apply."
NOTE_WORDING = calculus.NOTE_WORDING


def _floor(value):
    scale = 10 ** BOUND_PLACES
    scaled = value * scale
    return forensics.decimal_string(Fraction(scaled.numerator // scaled.denominator, scale), BOUND_PLACES)


def _ceil(value):
    scale = 10 ** BOUND_PLACES
    scaled = value * scale
    return forensics.decimal_string(Fraction(-((-scaled.numerator) // scaled.denominator), scale), BOUND_PLACES)


def _sqrt_range(low, high):
    """Exact fractions below sqrt(low) and above sqrt(high), from calculus._sqrt_bounds."""
    return Fraction(calculus._sqrt_bounds(low)[0]), Fraction(calculus._sqrt_bounds(high)[1])


def _unit_interval(item, units):
    """(low, high, unit, source) scaled to SI for an interval whose unit is a key of `units`, or a refusal last."""
    low, high, source, bad = _checked(item)
    if bad:
        return None, bad
    unit = item.get("unit")
    if type(unit) is not str or unit not in units:
        return None, _fail("bad_unit")
    return (low * units[unit], high * units[unit], unit, source), None


def _gravity(table, version):
    ref = reference_tables.lookup(table, version, "g_n")
    g = _exact(ref.get("exact")) if ref["ok"] and ref["unit"] == "m/s^2" else None
    return (g, ref["table"]) if g else (None, None)


def _launch(horizontal, vertical, height):
    """Parsed launch intervals in m/s and m, or a refusal."""
    vx, bad = _unit_interval(horizontal, SPEED_UNITS)
    vy, bad = (None, bad) if bad else _unit_interval(vertical, SPEED_UNITS)
    if bad:
        return None, bad
    length = calculus.dimensions._SIMPLE_UNITS
    h, bad = _unit_interval(height, {u: s for u, (kind, s) in length.items() if kind == "length"})
    if bad:
        return None, bad
    if vx[0] < 0:
        return None, _fail("bad_direction")
    return (vx, vy, h), None


def _lands(vy_lo, h_lo, g):
    """True when every launch in the box reaches the landing level after leaving it: from above, or rising high enough to come back down."""
    return h_lo > 0 or (vy_lo > 0 and vy_lo * vy_lo + 2 * g * h_lo >= 0)


def _flight(vx, vy, h, g):
    """Closed-form vacuum flight over the box: exact where possible, else outward-rounded bounds."""
    (vx_lo, vx_hi), (vy_lo, vy_hi), (h_lo, h_hi) = vx[:2], vy[:2], h[:2]
    root_lo, root_hi = _sqrt_range(vy_lo * vy_lo + 2 * g * h_lo, vy_hi * vy_hi + 2 * g * h_hi)
    t_lo, t_hi = (vy_lo + root_lo) / g, (vy_hi + root_hi) / g
    vy2_lo = 0 if vy_lo <= 0 <= vy_hi else min(vy_lo * vy_lo, vy_hi * vy_hi)
    v2_lo = vx_lo * vx_lo + vy2_lo + 2 * g * h_lo
    v2_hi = vx_hi * vx_hi + max(vy_lo * vy_lo, vy_hi * vy_hi) + 2 * g * h_hi
    s_lo, s_hi = _sqrt_range(v2_lo, v2_hi)
    up_lo, up_hi = max(vy_lo, 0), max(vy_hi, 0)
    return {"time_s": {"low": _floor(t_lo), "high": _ceil(t_hi)}, "range_m": {"low": _floor(vx_lo * t_lo), "high": _ceil(vx_hi * t_hi)},
            "impact_speed_m_s": {"low": _floor(s_lo), "high": _ceil(s_hi)},
            "impact_speed_squared_m2_s2": {"low": _show(v2_lo), "high": _show(v2_hi)},
            "apex_above_launch_m": {"low": _show(up_lo * up_lo / (2 * g)), "high": _show(up_hi * up_hi / (2 * g))},
            "apex_time_s": {"low": _show(up_lo / g), "high": _show(up_hi / g)}}


def _echo(name, parsed):
    low, high, unit, source = parsed
    return {name: {"low_si": _show(low), "high_si": _show(high), "unit_given": unit, "source": source}}


VACUUM_ASSUMPTIONS = ["no air resistance, no wind and no spin", "g is standard gravity, the same everywhere on the path; local gravity differs by up to about 0.3 percent",
                      "the ground is flat and level: the landing point is `height` below the launch point (negative means above)",
                      "the launch velocity components lie in their intervals"]


def free_fall(height, vertical, table="standard-gravity", version="1") -> dict:
    """Fall time and impact speed for a drop or vertical throw from `height` above the ground, vertical speed upward positive, no drag."""
    zero = {"low": "0", "high": "0", "unit": "m/s", "source": "free fall: no horizontal speed"}
    parsed, bad = _launch(zero, vertical, height)
    if bad:
        return bad
    g, ref = _gravity(table, version)
    if g is None:
        return _fail("bad_reference_table")
    _, vy, h = parsed
    if not _lands(vy[0], h[0], g):
        return _fail("never_lands")
    out = _flight(parsed[0], vy, h, g)
    out.pop("range_m")
    t, v = out["time_s"], out["impact_speed_m_s"]
    return {"ok": True, **out, "formula": "t = (vy + sqrt(vy^2 + 2 g h)) / g, v = sqrt(vy^2 + 2 g h)",
            "reading": f"Under these assumptions the calculation gives a fall time between {t['low']} and {t['high']} s and an impact speed between {v['low']} and {v['high']} m/s.",
            "inputs": {**_echo("vertical", vy), **_echo("height", h)}, "reference": ref,
            "assumptions": VACUUM_ASSUMPTIONS,
            "notes": [f"Times and speeds are bounded with exact integer square roots and rounded outward to {BOUND_PLACES} decimal places; the apex and v^2 are exact.",
                      "Air resistance slows a real fall, so a real fall from a height takes longer and lands slower than this.", NOTE_WORDING]}


def projectile(horizontal, vertical, height, table="standard-gravity", version="1") -> dict:
    """Time of flight, range and impact speed of a projectile without drag, from intervals of the launch velocity components and launch height."""
    parsed, bad = _launch(horizontal, vertical, height)
    if bad:
        return bad
    g, ref = _gravity(table, version)
    if g is None:
        return _fail("bad_reference_table")
    vx, vy, h = parsed
    if not _lands(vy[0], h[0], g):
        return _fail("never_lands")
    out = _flight(vx, vy, h, g)
    t, x, v = out["time_s"], out["range_m"], out["impact_speed_m_s"]
    return {"ok": True, **out, "formula": "t = (vy + sqrt(vy^2 + 2 g h)) / g, x = vx t, v = sqrt(vx^2 + vy^2 + 2 g h)",
            "reading": (f"Under these assumptions the calculation gives a time of flight between {t['low']} and {t['high']} s, a horizontal range "
                        f"between {x['low']} and {x['high']} m and an impact speed between {v['low']} and {v['high']} m/s."),
            "inputs": {**_echo("horizontal", vx), **_echo("vertical", vy), **_echo("height", h)}, "reference": ref,
            "assumptions": VACUUM_ASSUMPTIONS + ["the velocity is given as components, so no angle and no sine or cosine enters the calculation"],
            "notes": [f"Times, ranges and speeds are bounded with exact integer square roots and rounded outward to {BOUND_PLACES} decimal places.",
                      ("The time grows with vy and with h, so the end points give the bounds; the impact speed uses the smallest vy^2 in the "
                       "interval, which is 0 when the interval contains 0."), NOTE_WORDING]}


# ---------------------------------------------------------------- stepping helpers

def _hermite_root(t0, t1, y0, y1, d0, d1, target):
    """An exact bracket for where the cubic Hermite interpolant of (y, y') on [t0, t1] meets `target`, found with calculus.find_root."""
    span = t1 - t0

    def cubic(t):
        s = (t - t0) / span
        return ((2 * s ** 3 - 3 * s ** 2 + 1) * y0 + (s ** 3 - 2 * s ** 2 + s) * span * d0
                + (-2 * s ** 3 + 3 * s ** 2) * y1 + (s ** 3 - s ** 2) * span * d1 - target)
    return calculus.find_root(cubic, t0, t1, tolerance=span / ROOT_SHARE)


def _step(func, t0, state, t1, steps):
    """One calculus.solve_ode chunk: (state, error estimate, None) or (None, None, refusal)."""
    r = calculus.solve_ode(func, t0, state, t1, method="rk4", steps=steps)
    if not r["ok"]:
        return None, None, r
    return [Fraction(v["exact"]) for v in r["value"]], Fraction(r["error_estimate"]["exact"]), None


def _march(func, state, chunk, chunks_max, steps, crossed):
    """Steps chunk by chunk until crossed(state) holds. Returns (t0, before, t1, after, error) or a refusal dict."""
    t, error = Fraction(0), Fraction(0)
    for _ in range(chunks_max):
        after, local, bad = _step(func, t, state, t + chunk, steps)
        if bad:
            return bad
        error += local
        if crossed(after):
            return t, state, t + chunk, after, error
        t, state = t + chunk, after
    return None


# ---------------------------------------------------------------- drag

def _speed(vx, vy):
    """sqrt(vx^2 + vy^2) as an exact Fraction of a Decimal square root with PRECISION digits."""
    square = vx * vx + vy * vy
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return Fraction((Decimal(square.numerator) / Decimal(square.denominator)).sqrt())


def _drag_func(k, g, model):
    def slope(t, s):
        factor = k if model == "linear" else k * _speed(s[2], s[3])
        return [s[2], s[3], -factor * s[2], -g - factor * s[3]]
    return slope


def _crossing(func, found, index, target, steps):
    """Narrows a chunk [t0, t1] around where state[index] meets `target`: the root of a Hermite cubic, the state there from solve_ode, then the
    half with the sign change, REFINE_PASSES times. Returns ((t, state, error, miss, time_error), None) or (None, refusal)."""
    t0, before, t1, after, error = found
    t, state = t0, before
    for _ in range(REFINE_PASSES):
        root = _hermite_root(t0, t1, before[index], after[index], func(t0, before)[index], func(t1, after)[index], target)
        if not root["ok"]:
            return None, root
        t = Fraction(root["low"]["exact"])
        if t == t0:
            state = before
            break
        state, local, bad = _step(func, t0, before, t, steps)
        if bad:
            return None, bad
        error += local
        if state[index] == target:
            break
        if (state[index] > target) == (before[index] > target):
            t0, before = t, state
        else:
            t1, after = t, state
    slope, miss = func(t, state)[index], state[index] - target
    if slope == 0:
        return None, _fail("not_converged")
    return (t, state, error, miss, abs(miss / slope)), None


def _drag_corner(corner, g, model, chunks, steps):
    vx, vy, h, k = corner
    func = _drag_func(k, g, model)
    chunk = (vy + Fraction(calculus._sqrt_bounds(vy * vy + 2 * g * h)[1])) / g / chunks
    found = _march(func, [Fraction(0), Fraction(0), vx, vy], chunk, min(MAX_CHUNKS, 10 * chunks), steps, lambda s: s[1] + h <= 0)
    if found is None:
        return _fail("not_landed")
    if isinstance(found, dict):
        return found
    if found[1][1] + h == 0:
        return _fail("chunk_too_long")
    landed, bad = _crossing(func, found, 1, -h, steps)
    if bad:
        return bad
    t, land, error, miss, time_error = landed
    return {"inputs": {"horizontal_m_s": _show(vx), "vertical_m_s": _show(vy), "height_m": _show(h), "drag": _show(k)},
            "time_s": t, "time_error": time_error, "range_m": land[0], "impact_speed_m_s": _speed(land[2], land[3]),
            "error_estimate": error, "residual_m": miss, "step_s": chunk / steps}


def _span(rows, key):
    values = [r[key] for r in rows]
    return {"low": _show(min(values)), "high": _show(max(values))}


def projectile_with_drag(horizontal, vertical, height, drag, model="quadratic", chunks=DEFAULT_CHUNKS, steps=DEFAULT_CHUNK_STEPS,
                         table="standard-gravity", version="1") -> dict:
    """Projectile with linear (a = -k v) or quadratic (a = -k |v| v) drag, stepped with calculus.solve_ode at each corner of the intervals."""
    parsed, bad = _launch(horizontal, vertical, height)
    if bad:
        return bad
    if type(model) is not str or model not in DRAG_MODELS:
        return _fail("bad_method")
    k, bad = _unit_interval(drag, {DRAG_UNITS[model]: 1})
    if bad:
        return bad
    n, m = _whole(chunks, 4, MAX_CHUNKS), _whole(steps, 1, MAX_CHUNK_STEPS)
    if n is None or m is None:
        return _fail("bad_steps")
    g, ref = _gravity(table, version)
    if g is None:
        return _fail("bad_reference_table")
    vx, vy, h = parsed
    if k[0] < 0:
        return _fail("bad_drag")
    if h[0] < 0:
        return _fail("landing_above_launch")
    if not _lands(vy[0], h[0], g):
        return _fail("never_lands")
    corners = list(dict.fromkeys(product(vx[:2], vy[:2], h[:2], k[:2])))
    if len(corners) * min(MAX_CHUNKS, 10 * n) * (3 * m + 3) > MAX_WORK:
        return _fail("too_big")
    rows = []
    for corner in corners:
        row = _drag_corner(corner, g, model, n, m)
        if row.get("ok") is False:
            return row
        rows.append(row)
    t, x = _span(rows, "time_s"), _span(rows, "range_m")
    return {"ok": True, "model": model, "time_s": t, "range_m": x, "impact_speed_m_s": _span(rows, "impact_speed_m_s"),
            "step_s": _span(rows, "step_s"), "error_estimate": _show(max(r["error_estimate"] for r in rows)),
            "landing_time_error_s": _show(max(r["time_error"] for r in rows)), "landing_residual_m": _show(max(abs(r["residual_m"]) for r in rows)),
            "corners": [{**r["inputs"], **{key: _show(r[key]) for key in ("time_s", "range_m", "impact_speed_m_s", "error_estimate", "residual_m")}}
                        for r in rows],
            "reading": (f"Under these assumptions the calculation gives a time of flight between {t['low']['decimal']} and {t['high']['decimal']} s "
                        f"and a horizontal range between {x['low']['decimal']} and {x['high']['decimal']} m at the corners of the inputs."),
            "inputs": {**_echo("horizontal", vx), **_echo("vertical", vy), **_echo("height", h), **_echo("drag", k)}, "reference": ref,
            "assumptions": ["drag per unit mass is k v (linear, k in 1/s) or k |v| v (quadratic, k in 1/m), with k in the caller's interval",
                            "no wind and no spin; standard gravity; flat ground with the landing point `height` below the launch point",
                            f"the speed |v| in quadratic drag is a square root computed with {PRECISION} digits"],
            "notes": ["Each chunk is one calculus.solve_ode run with fixed-step rk4; the error estimate adds up the chunk estimates (Richardson).",
                      ("The landing time is found on a cubic Hermite curve through the chunk ends with calculus.find_root, then narrowed "
                       f"{REFINE_PASSES} times with solve_ode; the residual is the height above the ground the solver gives at that time, and "
                       "landing_time_error_s is the residual divided by the vertical speed there."),
                      NOTE_CORNERS, calculus.NOTE_ESTIMATE, NOTE_WORDING]}


# ---------------------------------------------------------------- decay

def _half_life(item):
    """(low, high, unit, source, reference) for a half-life interval or a {table, version, coverage} reference, or a refusal last."""
    if isinstance(item, dict) and "table" in item:
        name, version, k = item.get("table"), item.get("version"), _whole(item.get("coverage"), 1, MAX_COVERAGE)
        value, spread = reference_tables.lookup(name, version, "half_life"), reference_tables.lookup(name, version, "uncertainty")
        if k is None:
            return None, _fail("bad_coverage")
        if not value["ok"] or not spread["ok"] or value["unit"] != spread["unit"] or value["unit"] not in TIME_UNITS:
            return None, _fail("bad_reference_table")
        centre, u = Fraction(value["exact"]), k * Fraction(spread["exact"])
        source = f"{value['table']['name']} v{value['table']['version']}, value plus or minus {k} standard uncertainties"
        return (centre - u, centre + u, value["unit"], source, value["table"]), None
    low, high, source, bad = _checked(item)
    if bad:
        return None, bad
    unit = item.get("unit")
    if type(unit) is not str or unit not in TIME_UNITS:
        return None, _fail("bad_unit")
    return (low, high, unit, source, None), None


def decay_time(fraction, half_life) -> dict:
    """Elapsed time range for N(t) = N0 * 2^(-t / T), solved as t = T * log2(1 / f), from intervals of the remaining fraction f and half-life T."""
    f_lo, f_hi, f_source, bad = _checked(fraction)
    if bad:
        return bad
    if not 0 < f_lo or f_hi > 1:
        return _fail("bad_fraction")
    parsed, bad = _half_life(half_life)
    if bad:
        return bad
    t_lo, t_hi, unit, source, ref = parsed
    if t_lo <= 0:
        return _fail("not_positive")
    low = calculus._ln_bounds(1 / f_hi, LN2_HIGH / t_lo, "low")
    low = "0" if Fraction(low) < 0 else low
    high = calculus._ln_bounds(1 / f_lo, LN2_LOW / t_hi, "high")
    return {"ok": True, "elapsed": {"low": low, "high": high, "unit": unit}, "formula": "t = T * ln(1 / f) / ln 2",
            "reading": f"Under these assumptions the calculation gives an elapsed time between {low} and {high} {unit} since the fraction was 1.",
            "inputs": {"fraction": {"low": str(f_lo), "high": str(f_hi), "source": f_source},
                       "half_life": {"low": str(t_lo), "high": str(t_hi), "unit": unit, "source": source}},
            "reference": ref,
            "assumptions": ["one isotope or substance decays by first-order kinetics with a constant half-life in the given interval",
                            "nothing was added or removed except by decay, and the starting fraction was exactly 1",
                            "the measured fraction lies in its interval"],
            "notes": [f"The logarithms are computed with {PRECISION} digits, widened and rounded outward to {BOUND_PLACES} decimal places.",
                      "A table half-life comes with a standard uncertainty; value plus or minus `coverage` uncertainties is not a hard bound.",
                      NOTE_DECAY, NOTE_WORDING]}
