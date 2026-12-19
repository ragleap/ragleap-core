"""AI court mathematics: integrals, roots, differential equations, sensitivity and two worked models (part of #1977, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

The caller passes the function to solve as a Python callable. It gets exact fractions and must return a whole number, a Fraction, a Decimal
or a number written as text. A callable that raises, or returns a float, a bool, None or anything else, gives function_failed.

Exact and approximate: bisection brackets are exact fractions. Integrals and differential equations are approximations: function values and
states are rounded to PLACES decimal places, and each result carries a step size and an error estimate (an estimate, not a bound). The two
models give ranges: square roots are bounded with exact integer square roots, logarithms are computed with PRECISION digits and widened, and
both are rounded outward so the printed bounds contain the exact values. A result is worded "under these assumptions the calculation gives";
it never names a cause, a person or a match, and it is not a time of death.
"""
from decimal import Decimal
from fractions import Fraction

from core.court import forensics, stats

MAX_BITS = stats.MAX_BITS // 4
MAX_MAGNITUDE = 10 ** 60
MAX_EVALUATIONS = 100_000
MAX_STEPS = 10_000
MAX_ITERATIONS = 200
MAX_DEPTH = 40
MAX_DIMENSION = 10
MAX_INPUTS = 20
MAX_PERCENT = 100
PLACES = 40
PRECISION = stats.PRECISION
DEFAULT_TOLERANCE = "1/1000000000"
DEFAULT_INTERVALS = 64
DEFAULT_STEPS = 100
DEFAULT_PERCENT = "5"
INTEGRATION_METHODS = ("adaptive_simpson", "simpson")
ODE_METHODS = ("rk4", "rk4_doubling")
_GRID = 10 ** PLACES
NOTE_ESTIMATE = "The error estimate compares two approximations. It is an estimate, not a bound: a function with sharp features between the sample points can fool it."
NOTE_WORDING = "Under these assumptions only. This does not name a cause, a person or a match; a qualified human expert signs anything that does (#1996)."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _bits(value):
    return value.numerator.bit_length() + value.denominator.bit_length()


def _exact(raw):
    """An exact input number, or None. Floats, bools, huge numbers and anything not a number are refused."""
    if isinstance(raw, (bool, float)) or (type(raw) is int and raw.bit_length() > MAX_BITS):
        return None
    try:
        value = forensics.parse_number(raw)
    except (ValueError, OverflowError, TypeError):
        return None
    return value if value is not None and _bits(value) <= MAX_BITS else None


def _whole(raw, low, high):
    return raw if type(raw) is int and low <= raw <= high else None


def _returned(raw):
    """A callable's return value as an exact Fraction, or None."""
    if isinstance(raw, Decimal):
        if not raw.is_finite() or abs(raw.adjusted()) > 100:
            return None
        raw = Fraction(raw)
    value = _exact(raw)
    return value if value is not None and abs(value) <= MAX_MAGNITUDE else None


def _call(func, *args, **kwargs):
    """Calls the caller's function. Returns (value, None) or (None, refusal); never raises."""
    try:
        raw = func(*args, **kwargs)
    except Exception:  # noqa: BLE001  the caller's function may raise anything; the contract is a refusal, never a raise
        return None, _fail("function_failed", reason="raised")
    value = _returned(raw)
    if value is None:
        return None, _fail("function_failed", reason="not_an_exact_number")
    return value, None


def _round(value):
    return Fraction(round(value * _GRID), _GRID)


def _show(value):
    return stats._num(value)


# ---------------------------------------------------------------- integration

def _simpson(fa, fm, fb, width):
    return width / 6 * (fa + 4 * fm + fb)


def _composite(func, a, b, n):
    h = (b - a) / n
    values = []
    for i in range(n + 1):
        v, bad = _call(func, a + i * h)
        if bad:
            return None, bad
        values.append(_round(v))
    odd, even = sum(values[1:-1:2]), sum(values[2:-1:2])
    return h / 3 * (values[0] + 4 * odd + 2 * even + values[-1]), values


def _fixed_simpson(func, a, b, n):
    total, values = _composite(func, a, b, n)
    if total is None:
        return values
    half = (b - a) / (n // 2) / 3 * (values[0] + 4 * sum(values[2:-1:4]) + 2 * sum(values[4:-1:4]) + values[-1])
    return {"value": total, "error_estimate": abs(total - half) / 15, "evaluations": n + 1, "subintervals": n, "smallest_step": (b - a) / n,
            "largest_step": (b - a) / n}


def _adaptive_simpson(func, a, b, tolerance):
    ends = []
    for x in (a, (a + b) / 2, b):
        v, bad = _call(func, x)
        if bad:
            return bad
        ends.append(_round(v))
    stack = [(a, b, *ends, _simpson(*ends, b - a), tolerance, 0)]
    total, error, evaluations, pieces, widths = Fraction(0), Fraction(0), 3, 0, []
    while stack:
        lo, hi, flo, fmid, fhi, whole, tol, depth = stack.pop()
        mid = (lo + hi) / 2
        quarter = []
        for x in ((lo + mid) / 2, (mid + hi) / 2):
            v, bad = _call(func, x)
            if bad:
                return bad
            quarter.append(_round(v))
        evaluations += 2
        if evaluations > MAX_EVALUATIONS:
            return _fail("too_big")
        left, right = _simpson(flo, quarter[0], fmid, mid - lo), _simpson(fmid, quarter[1], fhi, hi - mid)
        delta = left + right - whole
        if abs(delta) <= 15 * tol:
            total += left + right + delta / 15
            error += abs(delta) / 15
            pieces += 2
            widths.append(mid - lo)
        elif depth >= MAX_DEPTH:
            return _fail("not_converged")
        else:
            stack.append((mid, hi, fmid, quarter[1], fhi, right, tol / 2, depth + 1))
            stack.append((lo, mid, flo, quarter[0], fmid, left, tol / 2, depth + 1))
    return {"value": total, "error_estimate": error, "evaluations": evaluations, "subintervals": pieces, "smallest_step": min(widths),
            "largest_step": max(widths)}


def integrate(func, a, b, method="adaptive_simpson", tolerance=DEFAULT_TOLERANCE, intervals=DEFAULT_INTERVALS) -> dict:
    """The integral of func from a to b by adaptive Simpson (to a tolerance) or composite Simpson (with a number of intervals divisible by 4)."""
    if not callable(func):
        return _fail("bad_function")
    low, high = _exact(a), _exact(b)
    if low is None or high is None or low >= high:
        return _fail("bad_limits")
    if type(method) is not str or method not in INTEGRATION_METHODS:
        return _fail("bad_method")
    tol = _exact(tolerance)
    if tol is None or tol <= 0:
        return _fail("bad_tolerance")
    n = _whole(intervals, 4, MAX_EVALUATIONS - 1)
    if n is None or n % 4:
        return _fail("bad_intervals")
    out = _adaptive_simpson(func, low, high, tol) if method == "adaptive_simpson" else _fixed_simpson(func, low, high, n)
    if out.get("ok") is False:
        return out
    return {"ok": True, "method": method, "value": _show(out["value"]),
            "error_estimate": _show(out["error_estimate"]),
            "evaluations": out["evaluations"], "subintervals": out["subintervals"],
            "smallest_step": _show(out["smallest_step"]), "largest_step": _show(out["largest_step"]),
            "assumptions": ["func is smooth on [a, b] (Simpson's rule assumes four continuous derivatives)",
                            f"function values are rounded to {PLACES} decimal places"],
            "notes": [NOTE_ESTIMATE, NOTE_WORDING]}


# ---------------------------------------------------------------- root finding

def find_root(func, low, high, tolerance=DEFAULT_TOLERANCE) -> dict:
    """Bisection: an exact bracket [low, high], at most `tolerance` wide, where func changes sign. A value of exactly 0 is an exact root."""
    if not callable(func):
        return _fail("bad_function")
    lo, hi = _exact(low), _exact(high)
    if lo is None or hi is None or lo >= hi:
        return _fail("bad_bracket")
    tol = _exact(tolerance)
    if tol is None or tol <= 0:
        return _fail("bad_tolerance")
    if (hi - lo) / tol > 2 ** MAX_ITERATIONS:
        return _fail("too_big")
    f_lo, bad = _call(func, lo)
    f_hi, bad = (None, bad) if bad else _call(func, hi)
    if bad:
        return bad
    roots = [x for x, fx in ((lo, f_lo), (hi, f_hi)) if fx == 0]
    if not roots and (f_lo > 0) == (f_hi > 0):
        return _fail("no_sign_change")
    iterations = 0
    while not roots and hi - lo > tol:
        mid = (lo + hi) / 2
        f_mid, bad = _call(func, mid)
        if bad:
            return bad
        iterations += 1
        if f_mid == 0:
            roots.append(mid)
        elif (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    if roots:
        lo = hi = roots[0]
    return {"ok": True, "exact_root": bool(roots), "low": _show(lo), "high": _show(hi), "width": _show(hi - lo), "iterations": iterations,
            "evaluations": iterations + 2,
            "assumptions": ["func is continuous on the starting bracket, so a sign change means a root lies inside"],
            "notes": ["The bracket is exact. There may be other roots in the starting bracket; bisection finds one of them.",
                      "If func jumps (for example 1/x across 0), the sign change can be a jump, not a root."]}


# ---------------------------------------------------------------- differential equations

def _derivative(func, t, y, vector):
    raw_y = list(y) if vector else y[0]
    try:
        raw = func(t, raw_y)
    except Exception:  # noqa: BLE001  the caller's function may raise anything; the contract is a refusal, never a raise
        return None, _fail("function_failed", reason="raised")
    items = raw if vector and type(raw) in (list, tuple) else [raw] if not vector else None
    if items is None or len(items) != len(y):
        return None, _fail("function_failed", reason="wrong_shape")
    values = [_returned(v) for v in items]
    if any(v is None for v in values):
        return None, _fail("function_failed", reason="not_an_exact_number")
    return values, None


def _rk4_step(func, t, y, h, vector):
    k1, bad = _derivative(func, t, y, vector)
    if bad:
        return None, bad
    k2, bad = _derivative(func, t + h / 2, [a + h / 2 * k for a, k in zip(y, k1)], vector)
    if bad:
        return None, bad
    k3, bad = _derivative(func, t + h / 2, [a + h / 2 * k for a, k in zip(y, k2)], vector)
    if bad:
        return None, bad
    k4, bad = _derivative(func, t + h, [a + h * k for a, k in zip(y, k3)], vector)
    if bad:
        return None, bad
    new = [_round(a + h / 6 * (p + 2 * q + 2 * r + s)) for a, p, q, r, s in zip(y, k1, k2, k3, k4)]
    if any(abs(v) > MAX_MAGNITUDE for v in new):
        return None, _fail("too_big")
    return new, None


def _rk4_run(func, t0, y0, t1, n, vector):
    h, y = (t1 - t0) / n, y0
    for i in range(n):
        y, bad = _rk4_step(func, t0 + i * h, y, h, vector)
        if bad:
            return None, bad
    return y, None


def _rk4_fixed(func, t0, y0, t1, n, vector):
    if 3 * n > MAX_STEPS:
        return _fail("too_big")
    coarse, bad = _rk4_run(func, t0, y0, t1, n, vector)
    fine, bad = (None, bad) if bad else _rk4_run(func, t0, y0, t1, 2 * n, vector)
    if bad:
        return bad
    h = (t1 - t0) / n
    return {"value": coarse, "error_estimate": max(abs(c - f) for c, f in zip(coarse, fine)) * 16 / 15, "steps": n, "rejected_steps": 0,
            "smallest_step": h, "largest_step": h}


def _rk4_doubling(func, t0, y0, t1, n, tol, vector):
    t, y, h, span = t0, y0, (t1 - t0) / n, t1 - t0
    accepted, rejected, error, sizes = 0, 0, Fraction(0), []
    while t < t1:
        h = min(h, t1 - t)
        if accepted + rejected >= MAX_STEPS:
            return _fail("too_big")
        if h < span / 2 ** MAX_DEPTH:
            return _fail("not_converged")
        whole, bad = _rk4_step(func, t, y, h, vector)
        half, bad = (None, bad) if bad else _rk4_step(func, t, y, h / 2, vector)
        both, bad = (None, bad) if bad else _rk4_step(func, t + h / 2, half, h / 2, vector)
        if bad:
            return bad
        local = max(abs(a - b) for a, b in zip(whole, both)) / 15
        if local > tol * h / span:
            rejected, h = rejected + 1, h / 2
            continue
        t, y, error, accepted = t + h, both, error + local, accepted + 1
        sizes.append(h)
        if local * 32 < tol * h / span:
            h *= 2
    return {"value": y, "error_estimate": error, "steps": accepted, "rejected_steps": rejected, "smallest_step": min(sizes),
            "largest_step": max(sizes)}


def solve_ode(func, t0, y0, t1, method="rk4", steps=DEFAULT_STEPS, tolerance=DEFAULT_TOLERANCE) -> dict:
    """y' = func(t, y) from t0 to t1 with y(t0) = y0 (a number, or a list for a system), by fixed-step RK4 or RK4 with step doubling."""
    if not callable(func):
        return _fail("bad_function")
    start, end = _exact(t0), _exact(t1)
    if start is None or end is None or start >= end:
        return _fail("bad_times")
    vector = type(y0) in (list, tuple)
    raw = list(y0) if vector else [y0]
    state = [_exact(v) for v in raw] if 1 <= len(raw) <= MAX_DIMENSION else [None]
    if any(v is None or abs(v) > MAX_MAGNITUDE for v in state):
        return _fail("bad_initial_value")
    if type(method) is not str or method not in ODE_METHODS:
        return _fail("bad_method")
    n = _whole(steps, 1, MAX_STEPS)
    if n is None:
        return _fail("bad_steps")
    tol = _exact(tolerance)
    if tol is None or tol <= 0:
        return _fail("bad_tolerance")
    state = [_round(v) for v in state]
    out = _rk4_fixed(func, start, state, end, n, vector) if method == "rk4" else _rk4_doubling(func, start, state, end, n, tol, vector)
    if out.get("ok") is False:
        return out
    value = [_show(v) for v in out["value"]]
    return {"ok": True, "method": method, "t": _show(end), "value": value if vector else value[0], "error_estimate": _show(out["error_estimate"]),
            "steps": out["steps"], "rejected_steps": out["rejected_steps"], "smallest_step": _show(out["smallest_step"]),
            "largest_step": _show(out["largest_step"]),
            "assumptions": ["func is smooth near the solution, so RK4's local error shrinks like the fifth power of the step",
                            f"the state is rounded to {PLACES} decimal places after each step"],
            "notes": ["rk4: the error estimate is 16/15 of the difference from a second run with half the step (Richardson).",
                      "rk4_doubling: each step is taken once whole and once as two halves; the error estimate adds up the local estimates.",
                      NOTE_ESTIMATE, NOTE_WORDING]}


# ---------------------------------------------------------------- sensitivity

def sensitivity(func, inputs, percent=DEFAULT_PERCENT) -> dict:
    """How much func(**inputs) changes when each input alone moves down and up by `percent` percent."""
    if not callable(func):
        return _fail("bad_function")
    if (type(inputs) is not dict or not 1 <= len(inputs) <= MAX_INPUTS
            or not all(type(k) is str and k.isidentifier() and len(k) <= 40 for k in inputs)):
        return _fail("bad_inputs")
    values = {k: _exact(v) for k, v in inputs.items()}
    if any(v is None for v in values.values()):
        return _fail("bad_inputs")
    p = _exact(percent)
    if p is None or not 0 < p <= MAX_PERCENT:
        return _fail("bad_percent")
    base, bad = _call(func, **values)
    if bad:
        return bad
    rows, outputs = [], [base]
    for name, value in values.items():
        row = {"input": name, "value": _show(value)}
        for side, factor in (("down", 1 - p / 100), ("up", 1 + p / 100)):
            out, bad = _call(func, **{**values, name: value * factor})
            if bad:
                return bad
            outputs.append(out)
            row[side] = {"input": _show(value * factor), "output": _show(out), "change": _show(out - base),
                         "change_percent": _show((out - base) / base * 100) if base else "undefined, the base output is 0"}
        rows.append(row)
    return {"ok": True, "percent": _show(p), "base_output": _show(base), "rows": rows,
            "output_low": _show(min(outputs)), "output_high": _show(max(outputs)), "evaluations": len(outputs),
            "assumptions": ["each input moves alone; the others stay at their given values"],
            "notes": ["Only the two end points of each input are tried. If func is not monotonic, or inputs move together, the output can leave this range.",
                      NOTE_WORDING]}
