"""Opt-in exact interval arithmetic for supported simple linear units."""
from fractions import Fraction

from .forensics import MAX_BITS, MAX_NUMBER_TEXT, _UNITS

_SIMPLE_UNITS = {
    unit: (kind, scale)
    for kind in ("length", "mass", "time")
    for unit, scale in _UNITS[kind].items()
}
_BOUND_BITS = MAX_BITS // 4


def _digits(text):
    return bool(text) and all("0" <= char <= "9" for char in text)


def _bound(value):
    if type(value) in (int, Fraction):
        return Fraction(value)
    if type(value) is not str or len(value) > MAX_NUMBER_TEXT:
        return None
    text = value.strip(" \t\r\n")
    unsigned = text[1:] if text.startswith(("+", "-")) else text
    if "/" in unsigned:
        numerator, _, denominator = unsigned.partition("/")
        valid = _digits(numerator) and _digits(denominator)
    elif "." in unsigned:
        whole, _, fraction = unsigned.partition(".")
        valid = (not whole or _digits(whole)) and (not fraction or _digits(fraction))
        valid = valid and bool(whole or fraction)
    else:
        valid = _digits(unsigned)
    if not valid:
        return None
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError):
        return None


def combine_dimensioned_intervals(left, right, operation):
    """Add or subtract closed intervals without rounding or losing operand metadata.

    Each operand supplies low, high, unit, and source. Source locators are
    preserved verbatim; their provenance is not verified.
    """
    if type(operation) is not str or operation not in ("+", "-"):
        return {"ok": False, "error": "unknown_operation"}

    parsed = []
    for item in (left, right):
        if not isinstance(item, dict):
            return {"ok": False, "error": "bad_interval"}
        unit = item.get("unit")
        if (type(unit) is not str or not 1 <= len(unit) <= 3
                or not all("a" <= char <= "z" for char in unit)
                or unit not in _SIMPLE_UNITS):
            return {"ok": False, "error": "unknown_unit"}
        source = item.get("source")
        if type(source) is not str or len(source) > 500 or not source.strip():
            return {"ok": False, "error": "bad_source"}
        low, high = (_bound(item.get(key)) for key in ("low", "high"))
        if low is None or high is None:
            return {"ok": False, "error": "bad_bounds"}
        if any(n.numerator.bit_length() + n.denominator.bit_length() > _BOUND_BITS
               for n in (low, high)):
            return {"ok": False, "error": "bounds_too_large"}
        if low > high:
            return {"ok": False, "error": "bad_bounds"}
        parsed.append((low, high, unit, source))

    first, second = parsed
    dimension, first_scale = _SIMPLE_UNITS[first[2]]
    second_dimension, second_scale = _SIMPLE_UNITS[second[2]]
    if dimension != second_dimension:
        return {"ok": False, "error": "dimension_mismatch"}

    unit = max((first[2], second[2]), key=lambda name: (_SIMPLE_UNITS[name][1], name))
    result_scale = _SIMPLE_UNITS[unit][1]
    first_ratio = first_scale / result_scale
    second_ratio = second_scale / result_scale
    a, b = first[0] * first_ratio, first[1] * first_ratio
    c, d = second[0] * second_ratio, second[1] * second_ratio
    low, high = (a + c, b + d) if operation == "+" else (a - d, b - c)

    return {
        "ok": True,
        "operation": operation,
        "dimension": dimension,
        "unit": unit,
        "low": str(low),
        "high": str(high),
        "inputs": [
            {"low": str(start), "high": str(end), "unit": label, "source": source}
            for start, end, label, source in parsed
        ],
        "assumptions": ["Closed bounds; all pairs of values within the inputs are considered."],
    }
