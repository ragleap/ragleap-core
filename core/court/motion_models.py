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
