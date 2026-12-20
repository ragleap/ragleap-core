"""AI court mathematics: diffusion length and spread ranges (part of #1977, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Each input is an interval {low, high, unit, source} read through the same checks as
core/court/calculus.py: whole numbers, fractions or decimals written as text, never a float.

Bounds are exact fractions until the last step, then rounded outward to SIGNIFICANT significant digits, so the printed low is at or below the
exact value and the printed high at or above it. Square roots are bounded with exact integer square roots. pi is bounded by two exact
fractions 10^-PI_PLACES apart. Exponentials are computed with PRECISION digits and widened. A result is worded "under these assumptions the
calculation gives"; it never names a cause, a person or a match.
"""
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from fractions import Fraction
from math import isqrt

from core.court import calculus, dimensions

PRECISION = calculus.PRECISION
SIGNIFICANT = 12
SQRT_BITS = 80
PI_PLACES = 60
# pi to 60 decimal places, truncated. Checked against Machin's formula, pi = 16 arctan(1/5) - 4 arctan(1/239), in the tests.
PI_DIGITS = "3.141592653589793238462643383279502884197169399375105820974944"
PI_LOW = Fraction(PI_DIGITS)
PI_HIGH = PI_LOW + Fraction(1, 10 ** PI_PLACES)
# Area per time. The factors are exact: 1 cm = 1/100 m, 1 mm = 1/1000 m, 1 um = 1/1000000 m.
DIFFUSIVITY_UNITS = {"m^2/s": Fraction(1), "cm^2/s": Fraction(1, 10 ** 4), "mm^2/s": Fraction(1, 10 ** 6), "um^2/s": Fraction(1, 10 ** 12)}
# <x^2> = 2 D t along one axis (Einstein 1905); in n dimensions <r^2> = 2 n D t. MIT OCW 1.061 (Nepf, Transport Processes in the Environment,
# fall 2008, chapter 3) writes the cloud size as sigma = sqrt(2 D t). "erfc" is the length 2 sqrt(D t) in C = C0 erfc(x / (2 sqrt(D t))),
# the solution for a constant surface concentration (Crank, The Mathematics of Diffusion, 2nd edition 1975, section 3.3).
CONVENTIONS = {"rms_1d": 2, "rms_2d": 4, "rms_3d": 6, "erfc": 4}
CONVENTION_TEXT = {"rms_1d": "root mean square displacement along one axis, sqrt(2 D t)",
                   "rms_2d": "root mean square distance in a plane, sqrt(4 D t)",
                   "rms_3d": "root mean square distance in space, sqrt(6 D t)",
                   "erfc": "the length 2 sqrt(D t) = sqrt(4 D t) in the erfc solution for a constant surface concentration"}
NOTE_WORDING = calculus.NOTE_WORDING
NOTE_SCALE = ("The length is a scale, not an edge: material is found beyond it. About 32 percent of a one-dimensional Gaussian lies more than "
              "sqrt(2 D t) from the centre.")
NOTE_OUTWARD = (f"Bounds are exact until the last step, then rounded outward to {SIGNIFICANT} significant digits. Square roots use exact integer "
                f"square roots and pi is bounded by two fractions 10^-{PI_PLACES} apart.")

_fail = calculus._fail
_show = calculus._show


def _directed(value, side):
    """The value as a decimal string with SIGNIFICANT significant digits, rounded down for "low" and up for "high"."""
    value = Fraction(value)
    if value == 0:
        return "0"
    with localcontext() as ctx:
        ctx.prec, ctx.Emax, ctx.Emin = SIGNIFICANT, 10 ** 9, -10 ** 9
        ctx.rounding = ROUND_FLOOR if side == "low" else ROUND_CEILING
        return str(Decimal(value.numerator) / Decimal(value.denominator))


def _sqrt_interval(value):
    """Exact fractions (low, high) around sqrt(value) for value >= 0, at least SQRT_BITS bits apart in relative terms."""
    if value == 0:
        return Fraction(0), Fraction(0)
    shift = max(0, SQRT_BITS - (value.numerator.bit_length() - value.denominator.bit_length()) // 2)
    scaled = value * 4 ** shift
    floor = scaled.numerator // scaled.denominator
    low = isqrt(floor)
    high = low if low * low == scaled else low + 1
    return Fraction(low, 2 ** shift), Fraction(high, 2 ** shift)


def _range(low, high, unit):
    return {"low": _directed(low, "low"), "high": _directed(high, "high"), "unit": unit}


def _quantity(item, units):
    """({"low", "high", "echo"}, None) for an interval whose unit is a key of `units`, with low and high scaled to SI; else (None, refusal)."""
    low, high, source, bad = calculus._checked(item)
    if bad:
        return None, bad
    unit = item.get("unit")
    if type(unit) is not str or unit not in units:
        return None, _fail("bad_unit")
    if low <= 0:
        return None, _fail("not_positive")
    echo = {"low": str(low), "high": str(high), "unit": unit, "source": source}
    return {"low": low * units[unit], "high": high * units[unit], "echo": echo}, None


def _units(kind):
    return {u: scale for u, (k, scale) in dimensions._SIMPLE_UNITS.items() if k == kind}


LENGTH_UNITS = _units("length")
TIME_UNITS = _units("time")


# ---------------------------------------------------------------- diffusion length

def diffusion_length(diffusivity, time, convention="rms_1d") -> dict:
    """Length range L = sqrt(c * D * t) over an interval of D and an interval of t; c is 2, 4 or 6 by `convention`."""
    if type(convention) is not str or convention not in CONVENTIONS:
        return _fail("bad_convention")
    d, bad = _quantity(diffusivity, DIFFUSIVITY_UNITS)
    if bad:
        return bad
    t, bad = _quantity(time, TIME_UNITS)
    if bad:
        return bad
    factor = CONVENTIONS[convention]
    sq_lo, sq_hi = factor * d["low"] * t["low"], factor * d["high"] * t["high"]
    l_lo, l_hi = _sqrt_interval(sq_lo)[0], _sqrt_interval(sq_hi)[1]
    length = _range(l_lo, l_hi, "m")
    return {"ok": True, "length": length, "length_squared_m2": {"low": _show(sq_lo), "high": _show(sq_hi)},
            "convention": convention, "meaning": CONVENTION_TEXT[convention], "formula": f"L = sqrt({factor} * D * t)",
            "reading": (f"Under these assumptions the calculation gives a diffusion length between {length['low']} and {length['high']} m "
                        f"({CONVENTION_TEXT[convention]})."),
            "inputs": {"diffusivity": d["echo"], "time": t["echo"]},
            "assumptions": ["plain diffusion with one constant diffusivity D in the caller's interval, in a still medium with no flow",
                            "the medium is unbounded and uniform, so no wall, layer or reaction changes the spread",
                            "the diffusivity interval is supplied by the caller with its source and covers this substance, medium and temperature"],
            "notes": [NOTE_SCALE,
                      "No diffusivity table is pinned: the caller supplies D with its source.",
                      NOTE_OUTWARD, NOTE_WORDING]}
