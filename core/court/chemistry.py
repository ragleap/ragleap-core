"""AI court checks for chemistry: formulas, molar mass, dilution and concentration units (part of #1984, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

Exact and approximate: element counts are whole numbers. A molar mass is the exact sum of count times atomic weight from a pinned reference
table, with exact bounds from each element's plus-or-minus. Dilution and the concentration conversions are exact fractions. Nothing is
rounded except the 12-place decimal shown next to each exact value.

What this does and does not do: it does arithmetic on figures that are already reported (a formula, a concentration, a volume) and says
"under these assumptions the calculation gives X". It does not say what a substance is, what caused anything, or whether a dose was harmful.
It does not compare spectra or peak lists, it does no toxicology, and it gives no synthesis routes or quantities for making any substance
(#1999).
"""
from fractions import Fraction

from core.court import forensics, reference_tables, stats

MAX_FORMULA = 200
MAX_DEPTH = 4
MAX_SUBSCRIPT = 1000
MAX_ATOMS = 100_000
MAX_PARTS = 5
HYDRATE_DOTS = ("·", ".")
# The 118 element symbols in order of atomic number, as listed by CIAAW. Symbols only; the numbers come from a reference table.
ELEMENTS = (
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca", "Sc", "Ti", "V",
    "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru",
    "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb",
    "Dy", "Ho", "Er", "Tm", "Yb", "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi", "Po", "At", "Rn",
    "Fr", "Ra", "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh",
    "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og"
)
_SYMBOLS = frozenset(ELEMENTS)
_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LOWER = "abcdefghijklmnopqrstuvwxyz"
_DIGITS = "0123456789"
MAX_BITS = 256
MAX_UNIT = 20
MAX_SOURCE = 500
QUANTITY_KEYS = frozenset({"value", "unit", "source"})
# Exact factors to g/L and to mol/L. Milli is 1/1000 (BIPM SI Brochure, also table si-prefix-scale); a mg/mL is a g/L.
MASS_CONCENTRATION_UNITS = {"g/L": Fraction(1), "mg/L": Fraction(1, 1000), "mg/mL": Fraction(1)}
MOLAR_CONCENTRATION_UNITS = {"mol/L": Fraction(1), "mmol/L": Fraction(1, 1000)}
TABLES = ("standard-atomic-weights",)
FOOTNOTES = {
    "g": "geological or biological materials are known in which the element has an isotopic composition outside the limits for normal material",
    "m": "modified isotopic compositions may be found in commercially available material",
    "r": "the range in isotopic composition of normal terrestrial material prevents a more precise value",
}
ASSUMPTION_RANGE = ("each abridged plus-or-minus is read as the range in which normal materials are expected to lie, as CIAAW reads the full "
                    "table on https://www.ciaaw.org/atomic-weights.htm; the abridged page does not say this, it is this module's reading")
NOTE_MU = ("The molar mass constant M_u is taken as exactly 1 g/mol. The 2022 CODATA value is 1.000 000 001 05(31) g/mol "
           "(https://physics.nist.gov/cgi-bin/cuu/Value?mu), a relative difference of about 1e-9, far below the table's plus-or-minus.")
NOTE_FORMULA = "The formula is read as written. Charges, isotope labels, structure and states of matter are not part of it."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value):
    return stats._num(value)


def _hill(counts):
    """Hill order: carbon, then hydrogen, then the rest alphabetically; without carbon, all alphabetically."""
    keys = sorted(counts)
    if "C" in counts:
        keys = ["C"] + (["H"] if "H" in counts else []) + [k for k in keys if k not in ("C", "H")]
    return {k: counts[k] for k in keys}


def _read_count(text, i):
    """(count, next index, None) or (None, None, refusal). No digits means 1; a leading zero or a zero is refused."""
    start = i
    while i < len(text) and text[i] in _DIGITS:
        i += 1
    if i == start:
        return 1, i, None
    digits = text[start:i]
    if digits[0] == "0":
        return None, None, _fail("bad_count", position=start)
    if len(digits) > len(str(MAX_SUBSCRIPT)) or int(digits) > MAX_SUBSCRIPT:
        return None, None, _fail("too_big")
    return int(digits), i, None


def _parse_part(text, offset):
    """Element counts of one part of a formula, read left to right with a stack for parentheses. (counts, None) or (None, refusal)."""
    stack = [{}]
    i = 0
    while i < len(text):
        char = text[i]
        if char in _UPPER:
            symbol = text[i:i + 2] if i + 1 < len(text) and text[i + 1] in _LOWER else char
            if symbol not in _SYMBOLS:
                return None, _fail("unknown_element", element=symbol, position=offset + i)
            count, i, refusal = _read_count(text, i + len(symbol))
            if refusal:
                return None, refusal
            stack[-1][symbol] = stack[-1].get(symbol, 0) + count
        elif char == "(":
            if len(stack) > MAX_DEPTH:
                return None, _fail("too_big")
            stack.append({})
            i += 1
        elif char == ")":
            if len(stack) == 1:
                return None, _fail("unbalanced_parentheses", position=offset + i)
            group = stack.pop()
            if not group:
                return None, _fail("empty_group", position=offset + i)
            count, i, refusal = _read_count(text, i + 1)
            if refusal:
                return None, refusal
            for symbol, n in group.items():
                stack[-1][symbol] = stack[-1].get(symbol, 0) + n * count
        else:
            return None, _fail("bad_character", position=offset + i)
        if sum(stack[-1].values()) > MAX_ATOMS:
            return None, _fail("too_big")
    if len(stack) != 1:
        return None, _fail("unbalanced_parentheses", position=offset + len(text))
    return stack[0], None


def _parse(text):
    """(counts in Hill order, parts, None) or (None, None, refusal)."""
    if not isinstance(text, str):
        return None, None, _fail("bad_formula")
    if len(text) > MAX_FORMULA:
        return None, None, _fail("too_big")
    if not text:
        return None, None, _fail("bad_formula")
    pieces = text.replace(HYDRATE_DOTS[0], HYDRATE_DOTS[1]).split(HYDRATE_DOTS[1])
    if len(pieces) > MAX_PARTS:
        return None, None, _fail("too_big")
    total, parts, offset = {}, [], 0
    for index, piece in enumerate(pieces):
        multiplier, start, refusal = _read_count(piece, 0)
        if refusal:
            return None, None, refusal
        if start and index == 0:
            return None, None, _fail("leading_coefficient", position=0)
        body = piece[start:]
        if not body:
            return None, None, _fail("empty_part", position=offset)
        counts, refusal = _parse_part(body, offset + start)
        if refusal:
            return None, None, refusal
        if not counts:
            return None, None, _fail("bad_formula")
        for symbol, n in counts.items():
            total[symbol] = total.get(symbol, 0) + n * multiplier
        if sum(total.values()) > MAX_ATOMS:
            return None, None, _fail("too_big")
        parts.append({"text": piece, "multiplier": multiplier, "counts": _hill(counts)})
        offset += len(piece) + 1
    return _hill(total), parts, None


def parse_formula(text) -> dict:
    """Exact element counts of a formula such as "C6H12O6", "Ca(OH)2" or "CuSO4·5H2O". A hydrate dot is "·" (U+00B7) or "."; the part after
    a dot may start with a whole-number multiplier. Anything else (spaces, charges, brackets other than round ones, lower-case symbols,
    a leading coefficient) is refused with a code and, where it helps, the position."""
    counts, parts, refusal = _parse(text)
    if refusal:
        return refusal
    return {"ok": True, "formula": text, "counts": counts, "hill": "".join(k + (str(n) if n > 1 else "") for k, n in counts.items()),
            "atoms": sum(counts.values()), "parts": parts,
            "assumptions": ["the formula is the one reported in the evidence, copied without change"], "notes": [NOTE_FORMULA]}


def _table_value(table, version, key):
    """(exact value, None) or (None, refusal) for one key of the atomic weights table."""
    found = reference_tables.lookup(table, version, key)
    if not found["ok"]:
        if found["error"] == "unknown_reference_key":
            return None, _fail("no_atomic_weight")
        if found["error"] == "unknown_table_version":
            return None, _fail("unknown_table_version")
        return None, _fail("bad_table")
    value = forensics.parse_number(found["exact"])
    if value is None or value < 0:
        return None, _fail("bad_table")
    return value, None


def _molar(formula, table, version):
    """The molar mass of a formula from the table: (details, None) or (None, refusal)."""
    if not isinstance(table, str) or table not in TABLES:
        return None, _fail("bad_table")
    if not isinstance(version, str) or not 1 <= len(version) <= 80:
        return None, _fail("unknown_table_version")
    counts, _, refusal = _parse(formula)
    if refusal:
        return None, refusal
    rows, total, spread, footnotes = [], Fraction(0), Fraction(0), {}
    for symbol, n in counts.items():
        weight, refusal = _table_value(table, version, symbol)
        if refusal and refusal["error"] == "no_atomic_weight":
            return None, _fail("no_atomic_weight", element=symbol)
        if refusal:
            return None, refusal
        plus_minus, refusal = _table_value(table, version, symbol + ":uncertainty")
        if refusal:
            return None, _fail("bad_table")
        found = reference_tables.lookup(table, version, symbol + ":footnotes")
        if found["ok"]:
            footnotes[symbol] = found["exact"]
        total += n * weight
        spread += n * plus_minus
        rows.append({"element": symbol, "count": n, "atomic_weight": _num(weight), "plus_minus": _num(plus_minus),
                     "subtotal": _num(n * weight)})
    if total - spread <= 0:
        return None, _fail("bad_table")
    metadata = reference_tables.lookup(table, version, rows[0]["element"])["table"]
    return {"counts": counts, "value": total, "low": total - spread, "high": total + spread, "rows": rows, "footnotes": footnotes,
            "table": metadata}, None


def _footnote_notes(footnotes):
    return [f"{symbol} (footnote {letters}): " + "; ".join(FOOTNOTES[x] for x in letters.split() if x in FOOTNOTES) + "."
            for symbol, letters in footnotes.items()]


def molar_mass(formula, table, version) -> dict:
    """Molar mass of a formula in g/mol: the exact sum of count times atomic weight from a pinned table, with exact bounds that take each
    element's plus-or-minus in full and in the same direction (the widest the table allows). The table and version are echoed."""
    found, refusal = _molar(formula, table, version)
    if refusal:
        return refusal
    value, low, high = found["value"], found["low"], found["high"]
    return {"ok": True, "formula": formula, "counts": found["counts"], "unit": "g/mol", "molar_mass": _num(value), "low": _num(low),
            "high": _num(high), "contributions": found["rows"], "table": found["table"], "footnotes": found["footnotes"],
            "statement": (f"Under these assumptions the calculation gives a molar mass of {forensics.decimal_string(value)} g/mol, between "
                          f"{forensics.decimal_string(low)} and {forensics.decimal_string(high)} g/mol."),
            "assumptions": ["the formula is the one reported in the evidence, copied without change",
                            "each element has the atomic weight of normal material in the pinned table (CIAAW abridged value)",
                            "the bounds add every element's plus-or-minus in the same direction, the widest case",
                            ASSUMPTION_RANGE,
                            "the molar mass constant is exactly 1 g/mol"],
            "notes": [NOTE_FORMULA, NOTE_MU, *_footnote_notes(found["footnotes"])]}


def _exact(raw):
    """An exact number, or None. Floats, bools, text that is not a number and anything with too many bits are refused."""
    if isinstance(raw, (bool, float)) or (type(raw) is int and raw.bit_length() > MAX_BITS):
        return None
    value = forensics.parse_number(raw)
    if value is None or value.numerator.bit_length() > MAX_BITS or value.denominator.bit_length() > MAX_BITS:
        return None
    return value


def _quantity(raw, name, units=None):
    """(value, unit, source, None) or (None, None, None, refusal). A quantity is {"value", "unit", "source"}: a positive exact number, a unit
    label (from `units` when given) and the evidence locator it came from."""
    if type(raw) is not dict or set(raw) != QUANTITY_KEYS:
        return None, None, None, _fail("bad_quantity", argument=name)
    value = _exact(raw["value"])
    if value is None or value <= 0:
        return None, None, None, _fail("bad_value", argument=name)
    unit = raw["unit"]
    if not isinstance(unit, str) or not 1 <= len(unit) <= MAX_UNIT or not all("!" <= char <= "~" for char in unit):
        return None, None, None, _fail("bad_unit", argument=name)
    if units is not None and unit not in units:
        return None, None, None, _fail("unknown_unit", argument=name)
    source = raw["source"]
    if not isinstance(source, str) or not source.strip() or len(source) > MAX_SOURCE:
        return None, None, None, _fail("missing_source", argument=name)
    return value, unit, source.strip(), None


def _echo(value, unit, source):
    return {"value": _num(value), "unit": unit, "source": source}


def dilution(c1, v1, c2=None, v2=None) -> dict:
    """Solve C1 V1 = C2 V2 for the one quantity left as None. Each given quantity is {"value", "unit", "source"}. Units are labels the caller
    states: both concentrations must carry the same label and both volumes the same label, and the answer is in that label. No unit is
    converted, so the labels only need to match each other."""
    names = ("c1", "v1", "c2", "v2")
    raw = (c1, v1, c2, v2)
    if sum(item is None for item in raw) != 1:
        return _fail("need_one_unknown")
    parsed = {}
    for name, item in zip(names, raw):
        if item is None:
            continue
        value, unit, source, refusal = _quantity(item, name)
        if refusal:
            return refusal
        parsed[name] = (value, unit, source)
    for first, second in (("c1", "c2"), ("v1", "v2")):
        if first in parsed and second in parsed and parsed[first][1] != parsed[second][1]:
            return _fail("unit_mismatch", arguments=[first, second])
    unknown = next(name for name, item in zip(names, raw) if item is None)
    known = {name: parsed[name][0] for name in parsed}
    if unknown == "c1":
        value = known["c2"] * known["v2"] / known["v1"]
    elif unknown == "v1":
        value = known["c2"] * known["v2"] / known["c1"]
    elif unknown == "c2":
        value = known["c1"] * known["v1"] / known["v2"]
    else:
        value = known["c1"] * known["v1"] / known["c2"]
    unit = parsed[{"c1": "c2", "c2": "c1", "v1": "v2", "v2": "v1"}[unknown]][1]
    concentrations = (known.get("c1", value), known.get("c2", value))
    direction = "dilution" if concentrations[1] < concentrations[0] else "concentration" if concentrations[1] > concentrations[0] else "none"
    return {"ok": True, "solved_for": unknown, "value": _num(value), "unit": unit, "direction": direction,
            "inputs": {name: _echo(*parsed[name]) for name in names if name in parsed},
            "statement": f"Under these assumptions the calculation gives {unknown} = {forensics.decimal_string(value)} {unit}.",
            "assumptions": ["the amount of solute is the same before and after: none is lost, added or used up by a reaction",
                            "both concentrations are amount or mass per volume of solution, in the same unit",
                            "V2 is the final volume of the solution as stated or measured"],
            "notes": ["Volumes of mixed liquids do not always add up, so V2 is not always V1 plus the volume added.",
                      "The unit labels are the caller's and are not converted; a concentration label on a volume is not detected."]}


def _convert(quantity, formula, table, version, to_unit, from_units, to_units, to_molar):
    """Shared body of the two concentration conversions. Bounds follow from the molar mass bounds."""
    value, unit, source, refusal = _quantity(quantity, "concentration", from_units)
    if refusal:
        return refusal
    if not isinstance(to_unit, str) or to_unit not in to_units:
        return _fail("unknown_unit", argument="to_unit")
    found, refusal = _molar(formula, table, version)
    if refusal:
        return refusal
    base, scale = value * from_units[unit], to_units[to_unit]
    if to_molar:
        point, low, high = base / found["value"] / scale, base / found["high"] / scale, base / found["low"] / scale
    else:
        point, low, high = base * found["value"] / scale, base * found["low"] / scale, base * found["high"] / scale
    return {"ok": True, "value": _num(point), "low": _num(low), "high": _num(high), "unit": to_unit,
            "input": _echo(value, unit, source), "formula": formula,
            "molar_mass": {"value": _num(found["value"]), "low": _num(found["low"]), "high": _num(found["high"]), "unit": "g/mol"},
            "table": found["table"], "footnotes": found["footnotes"],
            "statement": (f"Under these assumptions the calculation gives {forensics.decimal_string(point)} {to_unit}, between "
                          f"{forensics.decimal_string(low)} and {forensics.decimal_string(high)} {to_unit} from the molar mass bounds."),
            "assumptions": ["the concentration is per volume of solution and refers to the substance with this formula only",
                            "each element has the atomic weight of normal material in the pinned table (CIAAW abridged value)",
                            ASSUMPTION_RANGE, "the molar mass constant is exactly 1 g/mol"],
            "notes": ["The bounds come from the molar mass bounds only; the reported concentration is taken as exact.",
                      NOTE_MU, *_footnote_notes(found["footnotes"])]}


def mass_concentration_to_molar(mass_concentration, formula, table, version, to_unit="mol/L") -> dict:
    """A mass concentration (g/L, mg/L or mg/mL) as an amount concentration (mol/L or mmol/L): divide by the molar mass of the formula from a
    pinned table. The quantity is {"value", "unit", "source"}."""
    return _convert(mass_concentration, formula, table, version, to_unit, MASS_CONCENTRATION_UNITS, MOLAR_CONCENTRATION_UNITS, True)


def molar_to_mass_concentration(molar_concentration, formula, table, version, to_unit="g/L") -> dict:
    """An amount concentration (mol/L or mmol/L) as a mass concentration (g/L, mg/L or mg/mL): multiply by the molar mass of the formula from
    a pinned table. The quantity is {"value", "unit", "source"}."""
    return _convert(molar_concentration, formula, table, version, to_unit, MOLAR_CONCENTRATION_UNITS, MASS_CONCENTRATION_UNITS, False)
