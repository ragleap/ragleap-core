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
MAX_EXPONENT = 10_000
DIMENSIONS = (1, 2, 3)
# pi to 60 decimal places, truncated. Checked against Machin's formula, pi = 16 arctan(1/5) - 4 arctan(1/239), in the tests.
PI_DIGITS = "3.141592653589793238462643383279502884197169399375105820974944"
PI_LOW = Fraction(PI_DIGITS)
PI_HIGH = PI_LOW + Fraction(1, 10 ** PI_PLACES)
# Area per time. The factors are exact: 1 cm = 1/100 m, 1 mm = 1/1000 m, 1 um = 1/1000000 m.
DIFFUSIVITY_UNITS = {"m^2/s": Fraction(1), "cm^2/s": Fraction(1, 10 ** 4), "mm^2/s": Fraction(1, 10 ** 6), "um^2/s": Fraction(1, 10 ** 12)}
# <x^2> = 2 D t along one axis (Einstein 1905); in n dimensions <r^2> = 2 n D t. MIT OCW 1.061 (Nepf, Transport Processes in the Environment,
# fall 2008, chapter 3) writes the cloud size as sigma = sqrt(2 D t). "erfc" is the length 2 sqrt(D t) in C = C0 erfc(x / (2 sqrt(D t))),
# the solution for a constant surface concentration (Crank, The Mathematics of Diffusion, 2nd edition 1975; section not checked against a copy).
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
MASS_UNITS = _units("mass")
AMOUNT_UNITS = {"mol": Fraction(1), "mmol": Fraction(1, 1000)}
# dims 3: a mass or amount; dims 2: per unit length of a line source; dims 1: per unit area of a plane source (MIT 1.061 chapter 3 divides by
# L_z and by A_yz the same way). Every result is a concentration per cubic metre.
RELEASE_UNITS = {
    3: {**MASS_UNITS, **AMOUNT_UNITS},
    2: {f"{m}/{x}": ms / xs for m, ms in {**MASS_UNITS, **AMOUNT_UNITS}.items() for x, xs in LENGTH_UNITS.items()},
    1: {f"{m}/{x}^2": ms / xs ** 2 for m, ms in {**MASS_UNITS, **AMOUNT_UNITS}.items() for x, xs in LENGTH_UNITS.items()},
}
RELEASE_TEXT = {3: "the mass or amount released at a point", 2: "the mass or amount per unit length of a line source",
                1: "the mass or amount per unit area of a plane source"}
# Litre = 1 dm^3 exactly (12th CGPM, 1964); US gallon = 231 cubic inches exactly, with the inch exactly 0.0254 m (NIST Handbook 44, appendix C).
VOLUME_UNITS = {"m^3": Fraction(1), "L": Fraction(1, 1000), "mL": Fraction(1, 10 ** 6), "cm^3": Fraction(1, 10 ** 6),
                "gal": 231 * Fraction(254, 10000) ** 3}
NOTE_SPILL = ("A bounding sketch, not a spill model. Slopes, gutters, cracks and drains shape the spill and can carry liquid far beyond this "
              "radius; absorption into the surface, evaporation and clean-up remove liquid, and a spill still spreading covers less. It makes no "
              "claim about harm to people or the environment.")
NOTE_GAUSSIAN = ("The point-source solution is an idealisation. Real releases take time, have a size, meet walls, floors and currents, and many "
                 "substances react, settle, evaporate or are absorbed. Air and water movement usually spreads material much faster than "
                 "molecular diffusion; a diffusivity for that is an effective value, and its interval must say so.")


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


# ---------------------------------------------------------------- point source

def _exp_interval(q):
    """Exact fractions (low, high) around exp(-q) for q >= 0, and whether q was above MAX_EXPONENT (then low is 0)."""
    capped = q > MAX_EXPONENT
    use = Fraction(MAX_EXPONENT) if capped else q
    with localcontext() as ctx:
        ctx.prec, ctx.Emax, ctx.Emin = PRECISION, 10 ** 9, -10 ** 9
        value = Fraction((-(Decimal(use.numerator) / Decimal(use.denominator))).exp())
    slack = value / 10 ** (PRECISION - 10)
    return (Fraction(0) if capped else value - slack), value + slack, capped


def _spread_interval(s, dims, side):
    """A bound on (4 pi s)^(dims / 2): the low bound for side "low", the high bound for "high"."""
    base = 4 * (PI_LOW if side == "low" else PI_HIGH) * s
    root = _sqrt_interval(base)[0 if side == "low" else 1]
    return root if dims == 1 else base if dims == 2 else base * root


def _density(s, r, dims, side):
    """A bound on (4 pi s)^(-dims / 2) * exp(-r^2 / (4 s)), with whether the exponent was capped."""
    low, high, capped = _exp_interval(r * r / (4 * s))
    if side == "low":
        return low / _spread_interval(s, dims, "high"), capped
    return high / _spread_interval(s, dims, "low"), capped


def point_source_concentration(mass, diffusivity, distance, time, dims=3) -> dict:
    """Concentration range C = M / (4 pi D t)^(dims / 2) * exp(-r^2 / (4 D t)) at distance r and time t after an instantaneous release."""
    if type(dims) is not int or dims not in DIMENSIONS:
        return _fail("bad_dims")
    m, bad = _quantity(mass, RELEASE_UNITS[dims])
    if bad:
        return bad
    d, bad = _quantity(diffusivity, DIFFUSIVITY_UNITS)
    if bad:
        return bad
    r_lo, r_hi, r_source, bad = calculus._checked(distance)
    if bad:
        return bad
    r_unit, r_scale = calculus._unit_scale(distance, "length")
    if r_unit is None:
        return _fail("bad_unit")
    if r_lo < 0:
        return _fail("negative_distance")
    t, bad = _quantity(time, TIME_UNITS)
    if bad:
        return bad
    r_lo, r_hi = r_lo * r_scale, r_hi * r_scale
    s_lo, s_hi = d["low"] * t["low"], d["high"] * t["high"]
    peak = r_lo * r_lo / (2 * dims)
    s_best = min(max(peak, s_lo), s_hi)
    top, capped_top = _density(s_best, r_lo, dims, "high")
    bottoms = [_density(s, r_hi, dims, "low") for s in (s_lo, s_hi)]
    bottom = min(b for b, _ in bottoms)
    base = "mol" if mass["unit"].split("/")[0] in AMOUNT_UNITS else "kg"
    conc = _range(m["low"] * bottom, m["high"] * top, f"{base}/m^3")
    peak_lo, peak_hi = r_lo * r_lo / (2 * dims * d["high"]), r_hi * r_hi / (2 * dims * d["low"])
    return {"ok": True, "concentration": conc, "dims": dims,
            "peak_time_at_distance": _range(peak_lo, peak_hi, "s"),
            "formula": f"C = M / (4 pi D t)^({dims}/2) * exp(-r^2 / (4 D t))",
            "reading": (f"Under these assumptions the calculation gives a concentration between {conc['low']} and {conc['high']} {conc['unit']} "
                        "at that distance and time."),
            "exponent_capped": capped_top or any(c for _, c in bottoms),
            "inputs": {"mass": {**m["echo"], "meaning": RELEASE_TEXT[dims]}, "diffusivity": d["echo"],
                       "distance": {"low": str(r_lo / r_scale), "high": str(r_hi / r_scale), "unit": r_unit, "source": r_source},
                       "time": t["echo"]},
            "assumptions": ["all the material was released at one instant at one point (dims 3), along one line (dims 2) or across one plane (dims 1)",
                            "the medium is infinite, uniform and still, with one constant diffusivity D in the caller's interval",
                            "nothing is lost or made: no reaction, decay, settling, evaporation or absorption",
                            "the mass, distance and time lie in their intervals"],
            "notes": [(f"In D * t the concentration at a fixed distance rises and then falls; it peaks when D * t = r^2 / {2 * dims}. The high bound "
                      "uses the smallest distance and the D * t in range closest to that peak; the low bound uses the largest distance and the "
                      "smaller of the two end values of D * t."),
                      (f"The exponential is computed with {PRECISION} digits and widened. An exponent above {MAX_EXPONENT} is capped: the low "
                      f"bound is then 0 and the high bound uses exp(-{MAX_EXPONENT})."),
                      NOTE_GAUSSIAN, NOTE_OUTWARD, NOTE_WORDING]}


# ---------------------------------------------------------------- spill

def spill_radius(volume, thickness) -> dict:
    """Largest area A = V / h and radius r = sqrt(A / pi) for a volume V of liquid spread on a flat surface to a film no thinner than h."""
    v, bad = _quantity(volume, VOLUME_UNITS)
    if bad:
        return bad
    h, bad = _quantity(thickness, LENGTH_UNITS)
    if bad:
        return bad
    a_lo, a_hi = v["low"] / h["high"], v["high"] / h["low"]
    area = _range(a_lo, a_hi, "m^2")
    radius = _range(_sqrt_interval(a_lo / PI_HIGH)[0], _sqrt_interval(a_hi / PI_LOW)[1], "m")
    return {"ok": True, "max_area": area, "max_area_exact_m2": {"low": _show(a_lo), "high": _show(a_hi)}, "max_radius": radius,
            "formula": "A = V / h, r = sqrt(A / pi)",
            "reading": (f"Under these assumptions the calculation gives a wetted area of at most {area['low']} to {area['high']} m^2, a circle of "
                        f"radius {radius['low']} to {radius['high']} m, if the whole volume stays on the surface as a film at least the given thickness."),
            "inputs": {"volume": v["echo"], "thickness": h["echo"]},
            "assumptions": ["the whole volume stays on the surface: none soaks in, evaporates, drains away or is cleaned up",
                            "the film is nowhere thinner than the thickness interval, which the caller supplies with its source for this liquid and surface",
                            "for the radius only: the surface is flat and level and the spill is one circle"],
            "notes": [("The area bound holds for any shape while its assumptions hold; the radius is the radius of a circle with that area, not how "
                       "far the liquid can run."),
                      "No film thickness table is pinned: the caller supplies the minimum thickness with its source.",
                      NOTE_SPILL, NOTE_OUTWARD, NOTE_WORDING]}
