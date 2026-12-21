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
from decimal import Decimal, DecimalException, localcontext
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
STATUSES = ("below_limit", "at_limit", "above_limit")
POSITIONS = ("below_one", "spans_one", "above_one")
SN_FIELDS = ("form", "unit", "source", "curve", "band", "valid_cycles")
SN_REQUIRED = ("form", "unit", "source", "curve", "band")
CURVE_FIELDS = ("coefficient", "exponent")
BLOCK_FIELDS = ("name", "stress", "unit", "cycles", "ref")
SYSTEMS = {"si": "MPa", "us": "psi"}
ERRORS = ("bad_force", "bad_area", "bad_moment", "bad_section_modulus", "bad_stress", "bad_strength", "bad_endurance_limit", "bad_unit",
          "mixed_unit_systems", "bad_sn", "bad_form", "bad_curve", "bad_band", "bad_life_factor", "bad_valid_cycles", "life_out_of_range",
          "bad_entries", "bad_entry", "unknown_field", "missing_field", "bad_name", "bad_ref", "bad_cycles")
UNITS = {
    "name": "court-fatigue-units",
    "version": "1",
    "source": ("NIST Guide to the SI (SP 811), Appendix B.9, https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors/"
               "nist-guide-si-appendix-b9: 1 kip = 1000 lbf, ksi is kip per square inch, foot 0.3048 m and inch 0.0254 m (so 1 ft = 12 in). "
               "The SI prefixes k, M and G (10^3, 10^6, 10^9) and 1 MPa = 1 N/mm^2 are SI definitions, not rows of that page"),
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


# ---------------------------------------------------------------- S-N curves

def _curve(raw, form):
    """(coefficient, exponent) of one curve, or None. basquin: S = coefficient * N^exponent with exponent below 0 and |1/exponent| at most
    MAX_EXPONENT. power: N = coefficient * S^(-exponent) with 0 < exponent <= MAX_EXPONENT. The coefficient is above zero."""
    if not isinstance(raw, dict) or not _str_keys(raw) or set(raw) != set(CURVE_FIELDS):
        return None
    k, e = _positive(raw["coefficient"]), _exact(raw["exponent"])
    if k is None or e is None:
        return None
    if form == "basquin" and (e >= 0 or 1 / -e > MAX_EXPONENT):
        return None
    if form == "power" and not 0 < e <= MAX_EXPONENT:
        return None
    return k, e


def _band(raw, form):
    """("factor", F, None) or ("curves", [lower, upper], None) or (None, None, failure code)."""
    if not isinstance(raw, dict) or not _str_keys(raw):
        return None, None, "bad_band"
    if set(raw) == {"life_factor"}:
        f = _exact(raw["life_factor"], 1)
        return ("factor", f, None) if f is not None and f <= MAX_LIFE_FACTOR else (None, None, "bad_life_factor")
    if set(raw) == {"lower", "upper"}:
        curves = [_curve(raw["lower"], form), _curve(raw["upper"], form)]
        return ("curves", curves, None) if None not in curves else (None, None, "bad_curve")
    return None, None, "bad_band"


def _valid_cycles(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    low, high = _positive(raw[0]), _positive(raw[1])
    return (low, high) if low is not None and high is not None and low < high else None


def _sn(raw):
    """The parsed S-N curve as a dict, or (None, failure code)."""
    if not isinstance(raw, dict) or not _str_keys(raw) or not set(SN_REQUIRED) <= set(raw) or not set(raw) <= set(SN_FIELDS):
        return None, "bad_sn"
    form = raw["form"]
    if type(form) is not str or form not in FORMS:
        return None, "bad_form"
    if type(raw["unit"]) is not str or raw["unit"] not in UNITS["stress"]:
        return None, "bad_unit"
    if not _text(raw["source"], MAX_SOURCE):
        return None, "bad_sn"
    curve = _curve(raw["curve"], form)
    if curve is None:
        return None, "bad_curve"
    kind, band, code = _band(raw["band"], form)
    if code:
        return None, code
    valid = _valid_cycles(raw["valid_cycles"]) if "valid_cycles" in raw else ()
    if valid is None:
        return None, "bad_valid_cycles"
    system, scale = UNITS["stress"][raw["unit"]]
    return {"form": form, "unit": raw["unit"], "system": system, "scale": scale, "source": raw["source"], "curve": curve, "kind": kind,
            "band": band, "valid": valid or None}, None


def _ln(value):
    return (Decimal(value.numerator) / Decimal(value.denominator)).ln()


def _life(stress, curve, form):
    """(low, high, exact) bounds on the cycles to failure at `stress` (in the curve's unit) on one curve, or None when the life is outside
    10^-MAX_LOG10_CYCLES to 10^MAX_LOG10_CYCLES or the arithmetic cannot be done."""
    k, e = curve
    power = 1 / e if form == "basquin" else -e
    if power.denominator == 1:                     # a whole power: the life is an exact fraction
        life = (stress / k) ** int(power) if form == "basquin" else k * stress ** int(power)
        inside = Fraction(1, 10 ** MAX_LOG10_CYCLES) <= life <= 10 ** MAX_LOG10_CYCLES
        return (life, life, True) if inside else None
    try:
        with localcontext() as ctx:
            ctx.prec = PRECISION
            terms = (_ln(stress), _ln(k))
            p = Decimal(power.numerator) / Decimal(power.denominator)
            x = (terms[0] - terms[1]) * p if form == "basquin" else terms[1] + terms[0] * p
            if abs(x) > Decimal(MAX_LOG10_CYCLES) * Decimal(10).ln():
                return None
            value = Fraction(x.exp())
            size = Fraction(abs(x)) + (Fraction(abs(terms[0])) + Fraction(abs(terms[1]))) * (abs(power) + 1) + 1
    except (DecimalException, ValueError, OverflowError):
        return None
    slack = 2 * size / 10 ** (PRECISION - SLACK_DIGITS)
    return value * (1 - slack), value * (1 + slack), False


def _band_life(stress, sn):
    """(low, high, exact, curve low, curve high) for the whole band at `stress`, or None."""
    middle = _life(stress, sn["curve"], sn["form"])
    if middle is None:
        return None
    if sn["kind"] == "factor":
        f = sn["band"]
        return middle[0] / f, middle[1] * f, middle[2], middle[0], middle[1]
    lives = [middle] + [_life(stress, c, sn["form"]) for c in sn["band"]]
    if None in lives:
        return None
    return min(v[0] for v in lives), max(v[1] for v in lives), all(v[2] for v in lives), middle[0], middle[1]


def _cycles(low, high):
    """Whole cycles rounded outward, and the same bounds as decimals rounded outward to BOUND_PLACES places."""
    return {"low": floor(low), "high": ceil(high), "low_decimal": _down(low), "high_decimal": _up(high)}


def _formula(form):
    return "N = (S / A)^(1 / b), from S = A * N^b" if form == "basquin" else "N = C * S^(-m)"


def _sn_shown(sn):
    out = {"form": sn["form"], "formula": _formula(sn["form"]), "unit": sn["unit"], "source": sn["source"],
           "curve": {"coefficient": stats._num(sn["curve"][0]), "exponent": stats._num(sn["curve"][1])}}
    if sn["kind"] == "factor":
        out["band"] = {"life_factor": stats._num(sn["band"])}
    else:
        out["band"] = {side: {"coefficient": stats._num(c[0]), "exponent": stats._num(c[1])} for side, c in zip(("lower", "upper"), sn["band"])}
    out["valid_cycles"] = None if sn["valid"] is None else [stats._num(v) for v in sn["valid"]]
    return out


def _in_curve_unit(value, unit, sn):
    """The stress in the curve's unit, or None when the unit is not a stress unit of the curve's system."""
    if type(unit) is not str or unit not in UNITS["stress"]:
        return None
    system, scale = UNITS["stress"][unit]
    return value * scale / sn["scale"] if system == sn["system"] else None


SN_ASSUMPTIONS = ["the S-N curve and its band are for this material, surface, size, environment and mean stress, as the source says",
                  "the stress is the amplitude of fully reversed constant-amplitude cycles, in the curve's own measure (amplitude or range, as the source says)",
                  "the curve's stated form holds at this stress"]
NOTE_SCATTER = ("Fatigue lives scatter widely even for like parts tested alike; the band is the caller's stated scatter, and a life outside it is "
                "still possible. A life on an S-N curve is a statistical estimate for test pieces, not a prediction for one part.")
NOTE_DECIMAL = (f"A life with a fractional power is computed with {PRECISION} significant digits through Decimal ln and exp, widened by a relative "
                f"slack and rounded outward to whole cycles, so the range contains the exact life on each curve.")


def basquin_life(stress_amplitude, sn) -> dict:
    """Cycles to failure on an S-N curve the caller supplies with its source, as a range over the curve's scatter band.
    `stress_amplitude` is {"value", "unit", "source"} above zero. `sn` is {"form", "unit", "source", "curve", "band"} and may hold
    "valid_cycles": [low, high]. "form" is "basquin" (S = A * N^b, curve {"coefficient": A, "exponent": b}, b below 0) or "power"
    (N = C * S^(-m), curve {"coefficient": C, "exponent": m}, m above 0). "band" is {"life_factor": F} (lives from N / F to N * F, F at
    least 1) or {"lower": curve, "upper": curve} (the range spans all three curves)."""
    s = _quantity(stress_amplitude, "stress", "source")
    if s[-1]:
        return _fail(s[-1])
    if s[0] <= 0:
        return _fail("bad_stress")
    sn_parsed, code = _sn(sn)
    if code:
        return _fail(code)
    stress = _in_curve_unit(s[0], s[1], sn_parsed)
    if stress is None:
        return _fail("mixed_unit_systems")
    found = _band_life(stress, sn_parsed)
    if found is None:
        return _fail("life_out_of_range")
    low, high, exact, mid_low, mid_high = found
    valid = sn_parsed["valid"]
    within = None if valid is None else valid[0] <= low and high <= valid[1]
    out = {"ok": True, "formula": _formula(sn_parsed["form"]), "stress_amplitude": _shown(s[:-1], "source"),
           "stress_in_curve_unit": stats._num(stress), "sn": _sn_shown(sn_parsed),
           "curve_cycles": _cycles(mid_low, mid_high), "cycles": _cycles(low, high),
           "exact": exact, "within_valid_cycles": within,
           "reading": (f"Under these assumptions the calculation gives between {floor(low)} and {ceil(high)} cycles to failure on the stated "
                       f"S-N band at a stress amplitude of {stats._num(s[0])['decimal']} {s[1]}."),
           "assumptions": SN_ASSUMPTIONS,
           "notes": [NOTE_INPUTS, NOTE_CAUSE, NOTE_SCATTER, NOTE_DECIMAL,
                     "Outside its valid_cycles the curve is extrapolated; within_valid_cycles is None when the caller gives no range."]}
    if exact and mid_low == mid_high:
        out["curve_cycles_exact"] = stats._num(mid_low)
    if sn_parsed["kind"] == "factor" and sn_parsed["band"] == 1:
        out["notes"].append("The life factor is 1: the range holds only the rounding, not the scatter of real parts.")
    return out


# ---------------------------------------------------------------- Miner damage

def _block(raw, index, sn):
    """(row, None) or (None, failure) for one load block {"name", "stress", "unit", "cycles", "ref"}."""
    if not isinstance(raw, dict):
        return None, _fail("bad_entry", index=index)
    if not _str_keys(raw):
        return None, _fail("unknown_field", index=index, field=None)
    unknown = sorted(k for k in raw if k not in BLOCK_FIELDS)
    if unknown:
        return None, _fail("unknown_field", index=index, field=unknown[0])
    missing = [k for k in BLOCK_FIELDS if k not in raw]
    if missing:
        return None, _fail("missing_field", index=index, field=missing[0])
    name, ref, stress, cycles = _name(raw["name"]), _ref(raw["ref"]), _positive(raw["stress"]), _exact(raw["cycles"], 0)
    for value, code in ((name, "bad_name"), (ref, "bad_ref"), (stress, "bad_stress"), (cycles, "bad_cycles")):
        if value is None:
            return None, _fail(code, index=index)
    if type(raw["unit"]) is not str or raw["unit"] not in UNITS["stress"]:
        return None, _fail("bad_unit", index=index)
    in_curve = _in_curve_unit(stress, raw["unit"], sn)
    if in_curve is None:
        return None, _fail("mixed_unit_systems", index=index)
    return {"index": index, "name": name, "ref": ref, "stress": stress, "unit": raw["unit"], "cycles": cycles, "in_curve": in_curve}, None


def _damage_rows(blocks, sn):
    rows, total_low, total_high = [], Fraction(0), Fraction(0)
    scale = 10 ** PLACES
    for i, raw in enumerate(blocks):
        row, err = _block(raw, i, sn)
        if err:
            return None, None, None, err
        found = _band_life(row["in_curve"], sn)
        if found is None:
            return None, None, None, _fail("life_out_of_range", index=i)
        low, high = found[0], found[1]
        d_low = Fraction(floor(row["cycles"] / high * scale), scale)          # the longest life gives the smallest damage
        d_high = Fraction(ceil(row["cycles"] / low * scale), scale)
        total_low, total_high = total_low + d_low, total_high + d_high
        rows.append({"index": i, "name": row["name"], "ref": row["ref"], "stress": stats._num(row["stress"]), "unit": row["unit"],
                     "cycles": stats._num(row["cycles"]), "life_cycles": {"low": floor(low), "high": ceil(high)},
                     "damage": {"low": _down(d_low), "high": _up(d_high)}})
    return rows, total_low, total_high, None


def miner_damage(blocks, sn) -> dict:
    """Palmgren-Miner cumulative damage D = sum(n_i / N_i) over load blocks, as a range over the S-N band. A block is {"name", "stress"
    (amplitude above zero), "unit", "cycles" (n_i, at or above zero), "ref"}; `sn` is as for basquin_life. Each block's damage runs from
    n_i over its longest life on the band to n_i over its shortest. The sum is compared with 1 only as the rule's conventional value."""
    sn_parsed, code = _sn(sn)
    if code:
        return _fail(code)
    if not isinstance(blocks, (list, tuple)) or not 1 <= len(blocks) <= MAX_BLOCKS:
        return _fail("bad_entries")
    rows, low, high, err = _damage_rows(blocks, sn_parsed)
    if err:
        return err
    position = "below_one" if high < 1 else "above_one" if low > 1 else "spans_one"
    return {"ok": True, "formula": "D = sum(n_i / N_i)", "sn": _sn_shown(sn_parsed), "blocks": rows,
            "damage": {"low": _down(low), "high": _up(high)}, "against_one": position,
            "reading": (f"Under these assumptions the calculation gives a Palmgren-Miner damage sum between {_down(low)} and {_up(high)} "
                        f"for the listed blocks on the stated S-N band."),
            "assumptions": [*SN_ASSUMPTIONS, "the blocks list every cycle that counts, with each cycle's amplitude",
                            "damage adds linearly and does not depend on the order of the blocks (the rule's own assumption)"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE, NOTE_SCATTER, NOTE_DECIMAL,
                      f"Each block's damage bounds are rounded outward to {PLACES} decimal places before they are added up.",
                      ("D = 1 is the rule's conventional value for the end of life, not a measured threshold. Hectors and De Waele (2021) review "
                       "tests where lives differed from Miner's rule by large factors, and note that the rule ignores load sequence and "
                       "interaction effects although the order of high and low loads changes the life in tests."),
                      "A damage sum near or above 1 does not show that a part cracked or failed, and one below 1 does not show that it did not."]}


# ---------------------------------------------------------------- endurance limit

def endurance_check(stress, endurance_limit) -> dict:
    """Where a stress amplitude lies against an endurance limit, both {"value", "unit", "source"} above zero in one unit system. The ratio
    stress / limit is exact. A stress at the limit counts as at_limit."""
    s, r, err = _pair(stress, endurance_limit, ("stress", "endurance_limit"), ("source", "source"))
    if err:
        return err
    if s[0] <= 0:
        return _fail("bad_stress")
    s_base, r_base = s[0] * s[3], r[0] * r[3]
    ratio = s_base / r_base
    status = "below_limit" if ratio < 1 else "at_limit" if ratio == 1 else "above_limit"
    return {"ok": True, "ratio": stats._num(ratio), "status": status, "base_unit": SYSTEMS[s[2]],
            "stress": {**_shown(s, "source"), "in_base_unit": stats._num(s_base)},
            "endurance_limit": {**_shown(r, "source"), "in_base_unit": stats._num(r_base)},
            "reading": f"Under these assumptions the stress amplitude is {stats._num(ratio)['decimal']} times the stated endurance limit.",
            "assumptions": ["the stress is the amplitude of fully reversed cycles, in the same measure as the limit",
                            "the limit holds for this material, surface, size, mean stress and environment, as the source says"],
            "notes": [NOTE_INPUTS, NOTE_CAUSE, NOTE_UNITS,
                      "Many materials, for example aluminium alloys, show no true endurance limit, and corrosion can remove it; a stress below a stated limit does not show an unlimited life."]}
