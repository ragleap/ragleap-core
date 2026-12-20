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
from core.court import stats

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
