"""AI court checks for structures and machines: stress, safety factor, S-N fatigue life and Miner damage (part of #1985, toolkit #1973).

Plain code, standard library only: no network, no database, no files and no model. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Off by default: nothing calls this module yet.

Every input number is an exact whole number, fraction or decimal written as text, or a Python whole number; a float is refused because it
is not exact. A force, area, moment or section modulus carries the evidence item that records it (`ref`, written E1, E2, ... as the ledger
writes it). A stress, a strength, an endurance limit and an S-N curve carry their `source`. This module holds no material table and knows no
strength or curve of its own; its only table is UNITS, the unit names and exact scales it accepts.

Units: two systems, never mixed in one call. SI: N and mm^2 give MPa (N/mm^2), N*mm and mm^3 give MPa. US customary: lbf and in^2 give psi,
lbf*in and in^3 give psi. Other units in UNITS are exact multiples of these. A call that mixes the systems is refused (mixed_unit_systems):
the module does not convert between them.

A result says what the calculation gives under the listed assumptions. It never says that a part failed, why it failed or that fatigue
caused anything, and it never names a person.

Exact and approximate: stresses, safety factors and endurance ratios are exact fractions. A fatigue life is exact when the curve's power is
a whole number. Otherwise it is a power with a fractional exponent, irrational in general: it is computed with PRECISION significant digits
through Decimal ln and exp, widened by a relative slack and rounded outward, so the printed range contains the exact life. Damage bounds are
rounded outward to PLACES decimal places before they are added up.
"""
import re
from fractions import Fraction
from math import ceil, floor

from core.court import forensics, stats

MAX_VALUE_BITS = 256
MAX_BITS = stats.MAX_BITS
MAX_BLOCKS = 500
MAX_EXPONENT = 100
MAX_LIFE_FACTOR = 1000
MAX_LOG10_CYCLES = 40
MAX_NAME = 60
MAX_SOURCE = 500
PRECISION = stats.PRECISION
SLACK_DIGITS = 10
PLACES = 40
BOUND_PLACES = 12
_ID = re.compile(rf"[A-Za-z0-9_.:-]{{1,{MAX_NAME}}}", re.ASCII)
_REF = re.compile(r"E[1-9][0-9]{0,10}", re.ASCII)
FORMS = ("basquin", "power")
POSITIONS = ("below_one", "spans_one", "above_one")
SN_FIELDS = ("form", "unit", "source", "curve", "band", "valid_cycles")
SN_REQUIRED = ("form", "unit", "source", "curve", "band")
CURVE_FIELDS = ("coefficient", "exponent")
BLOCK_FIELDS = ("name", "stress", "unit", "cycles", "ref")
SYSTEMS = {"si": "MPa", "us": "psi"}
ERRORS = ("bad_force", "bad_area", "bad_moment", "bad_section_modulus", "bad_stress", "bad_strength", "bad_unit",
          "mixed_unit_systems", "bad_sn", "bad_form", "bad_curve", "bad_band", "bad_life_factor", "bad_valid_cycles", "life_out_of_range",
          "bad_entries", "bad_entry", "unknown_field", "missing_field", "bad_name", "bad_ref", "bad_cycles")
UNITS = {
    "name": "court-fatigue-units",
    "version": "1",
    "source": ("NIST Guide to the SI (SP 811), Appendix B.9, https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors/"
               "nist-guide-si-appendix-b9: 1 kip = 1000 lbf, ksi is kip per square inch, foot 0.3048 m and inch 0.0254 m (so 1 ft = 12 in); "
               "SI prefixes k, M, G as powers of ten and 1 MPa = 1 N/mm^2"),
    "source_date": "page created 2016-02-01, updated 2025-08-18; read 2026-12-20",
    "force": {"N": ("si", 1), "kN": ("si", 1000), "MN": ("si", 10 ** 6), "lbf": ("us", 1), "kip": ("us", 1000)},
    "area": {"mm^2": ("si", 1), "cm^2": ("si", 100), "m^2": ("si", 10 ** 6), "in^2": ("us", 1)},
    "moment": {"N*mm": ("si", 1), "N*m": ("si", 1000), "kN*m": ("si", 10 ** 6), "lbf*in": ("us", 1), "kip*in": ("us", 1000),
               "lbf*ft": ("us", 12), "kip*ft": ("us", 12000)},
    "section_modulus": {"mm^3": ("si", 1), "cm^3": ("si", 1000), "m^3": ("si", 10 ** 9), "in^3": ("us", 1)},
    "stress": {"Pa": ("si", Fraction(1, 10 ** 6)), "kPa": ("si", Fraction(1, 1000)), "MPa": ("si", 1), "N/mm^2": ("si", 1), "GPa": ("si", 1000),
               "psi": ("us", 1), "ksi": ("us", 1000)},
}
NOTE_CAUSE = ("Under these assumptions the calculation gives the numbers above. It does not say that a part failed, why it failed or that "
              "fatigue caused anything, and it names no person.")
NOTE_INPUTS = "Every number is an input from the case file or the caller's stated source; this code only does the arithmetic."
NOTE_UNITS = "SI: N and mm^2 give MPa (N/mm^2). US customary: lbf and in^2 give psi. The two systems are never mixed or converted here."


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


def _positive(value):
    v = _exact(value)
    return v if v is not None and v > 0 else None


def _str_keys(raw):
    return all(type(k) is str for k in raw)


def _ref(value):
    return value if type(value) is str and _REF.fullmatch(value) else None


def _name(value):
    """An opaque case-local id such as `block-1`: letters, digits and _ . : - only, so a person's name cannot be written in."""
    return value if type(value) is str and _ID.fullmatch(value) else None


def _down(value, places=BOUND_PLACES):
    scale = 10 ** places
    return forensics.decimal_string(Fraction(floor(value * scale), scale), places)


def _up(value, places=BOUND_PLACES):
    scale = 10 ** places
    return forensics.decimal_string(Fraction(ceil(value * scale), scale), places)


# ---------------------------------------------------------------- quantities

def _quantity(raw, kind, tag):
    """(value, unit, system, scale, tag value) from {"value": number, "unit": text, tag: ref or source}, or a failure code last.
    The value is as given; value * scale is in the system's base unit (N, mm^2, N*mm, mm^3, MPa or lbf, in^2, lbf*in, in^3, psi)."""
    nothing = (None, None, None, None, None)
    if not isinstance(raw, dict) or not _str_keys(raw) or set(raw) != {"value", "unit", tag}:
        return (*nothing, f"bad_{kind}")
    table = UNITS[kind] if kind in ("force", "area", "moment", "section_modulus") else UNITS["stress"]
    unit = raw["unit"]
    if type(unit) is not str or unit not in table:
        return (*nothing, "bad_unit")
    label = _ref(raw[tag]) if tag == "ref" else raw[tag] if _text(raw[tag], MAX_SOURCE) else None
    value = _exact(raw["value"])
    if label is None or value is None:
        return (*nothing, f"bad_{kind}")
    system, scale = table[unit]
    return value, unit, system, scale, label, None


def _pair(first, second, kinds, tags, nonzero_second=True):
    """Two quantities in one system: ((value, unit, system, scale, label) x 2, None) or (None, None, failure)."""
    a = _quantity(first, kinds[0], tags[0])
    if a[-1]:
        return None, None, _fail(a[-1])
    b = _quantity(second, kinds[1], tags[1])
    if b[-1]:
        return None, None, _fail(b[-1])
    if nonzero_second and b[0] <= 0:
        return None, None, _fail(f"bad_{kinds[1]}")
    if a[2] != b[2]:
        return None, None, _fail("mixed_unit_systems")
    return a[:-1], b[:-1], None


def _shown(q, tag):
    return {"value": stats._num(q[0]), "unit": q[1], tag: q[4]}


def _section_stress(load, section, kinds, formula, symbol):
    a, b, err = _pair(load, section, kinds, ("ref", "ref"))
    if err:
        return err
    sigma = a[0] * a[3] / (b[0] * b[3])
    unit = SYSTEMS[a[2]]
    kind = "tension" if sigma > 0 else "compression" if sigma < 0 else "zero"
    return {"ok": True, "formula": formula, "stress": stats._num(sigma), "unit": unit, "sense": kind, "unit_system": a[2],
            "inputs": {kinds[0]: _shown(a, "ref"), kinds[1]: _shown(b, "ref")},
            "reading": f"Under these assumptions the calculation gives a {symbol} of {stats._num(sigma)['decimal']} {unit}.",
            "units_table": {"name": UNITS["name"], "version": UNITS["version"], "source": UNITS["source"], "source_date": UNITS["source_date"]}}


def axial_stress(force, area) -> dict:
    """Normal stress sigma = F / A, exact. `force` is {"value", "unit", "ref"} (a negative force is compression) and `area` is
    {"value", "unit", "ref"} with the area above zero. Both in one unit system; the stress comes in MPa (SI) or psi (US customary)."""
    out = _section_stress(force, area, ("force", "area"), "sigma = F / A", "normal stress")
    if out["ok"] is False:
        return out
    out["assumptions"] = ["the force acts along the axis through the centroid of the section, so the stress is spread evenly",
                          "the area is the net area of the section where the stress is wanted",
                          "the section is away from holes, notches, fillets and the points where load goes in: no stress concentration factor is applied",
                          "the force is static, or the stress is read at one instant of a changing load"]
    out["notes"] = [NOTE_INPUTS, NOTE_CAUSE, NOTE_UNITS, "A positive stress is tension and a negative one compression. Buckling of a part in compression is not checked."]
    return out


def bending_stress(moment, section_modulus) -> dict:
    """Bending stress at the outer fibre sigma = M / Z, exact. `moment` is {"value", "unit", "ref"} and `section_modulus` (the elastic
    section modulus Z = I / c about the bending axis) is {"value", "unit", "ref"} above zero. Both in one unit system."""
    out = _section_stress(moment, section_modulus, ("moment", "section_modulus"), "sigma = M / Z", "bending stress at the outer fibre")
    if out["ok"] is False:
        return out
    out["assumptions"] = ["the beam is straight and the material stays linear elastic (plane sections stay plane)",
                          "Z is the elastic section modulus of this section about the axis the moment bends it about",
                          "the stress is at the outer fibre, farthest from the neutral axis",
                          "no stress concentration factor is applied, and axial and shear stresses are not added"]
    out["notes"] = [NOTE_INPUTS, NOTE_CAUSE, NOTE_UNITS, "The sign follows the sign of the moment as the caller gives it; which face is in tension depends on that convention."]
    return out


def safety_factor(stress, strength) -> dict:
    """Safety factor n = strength / |stress|, exact. Both are {"value", "unit", "source"} in one unit system; the stress is not zero and the
    strength is above zero."""
    s, r, err = _pair(stress, strength, ("stress", "strength"), ("source", "source"))
    if err:
        return err
    if s[0] == 0:
        return _fail("bad_stress")
    s_base, r_base = abs(s[0]) * s[3], r[0] * r[3]
    factor = r_base / s_base
    unit = SYSTEMS[s[2]]
    return {"ok": True, "formula": "n = strength / |stress|", "factor": stats._num(factor), "stress_above_strength": s_base > r_base,
            "stress": {**_shown(s, "source"), "in_base_unit": stats._num(s_base)}, "strength": {**_shown(r, "source"), "in_base_unit": stats._num(r_base)},
            "base_unit": unit,
            "reading": f"Under these assumptions the calculation gives a safety factor of {stats._num(factor)['decimal']} (strength over stress).",
            "assumptions": ["the strength is the one that matches this stress: yield or ultimate, tension or shear, static or fatigue, as the source says",
                            "the strength holds for this material, temperature and size, as the source says",
                            "the stress is the largest at the point that matters, with any stress concentration already in it"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE, NOTE_UNITS,
                      "A factor above 1 does not show that a part is safe or fit for use: a required factor comes from a code or standard with its own source."]}
