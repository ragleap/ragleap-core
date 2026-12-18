"""Exact, source-labeled interval arithmetic for offline forensic review."""
from fractions import Fraction

from .forensics import MAX_BITS, parse_number


def combine_intervals(left, right, operation):
    """Combine two closed intervals; both inputs must have a source locator.

    Input dictionaries contain low, high, and source. Source is a caller-supplied
    reference, not a verification of provenance. Output bounds are exact strings.
    """
    if not isinstance(operation, str) or operation not in ("+", "-", "*", "/"):
        return {"ok": False, "error": "unknown_operation"}

    parsed = []
    for item in (left, right):
        if not isinstance(item, dict):
            return {"ok": False, "error": "bad_interval"}
        source = item.get("source")
        if not isinstance(source, str) or len(source) > 500 or not source.strip():
            return {"ok": False, "error": "bad_source"}
        try:
            low, high = (parse_number(item.get(key)) for key in ("low", "high"))
        except (ValueError, OverflowError):
            return {"ok": False, "error": "bad_bounds"}
        if low is None or high is None or low > high:
            return {"ok": False, "error": "bad_bounds"}
        if any(n.numerator.bit_length() + n.denominator.bit_length() > MAX_BITS // 4
               for n in (low, high)):
            return {"ok": False, "error": "bounds_too_large"}
        parsed.append((low, high, source))

    a, b, source_a = parsed[0]
    c, d, source_b = parsed[1]
    if operation == "+":
        low, high = a + c, b + d
    elif operation == "-":
        low, high = a - d, b - c
    else:
        if operation == "/":
            if c <= 0 <= d:
                return {"ok": False, "error": "divisor_contains_zero"}
            c, d = Fraction(1) / d, Fraction(1) / c
        products = (a * c, a * d, b * c, b * d)
        low, high = min(products), max(products)

    return {
        "ok": True,
        "operation": operation,
        "low": str(low),
        "high": str(high),
        "inputs": [
            {"low": str(x), "high": str(y), "source": source}
            for x, y, source in ((a, b, source_a), parsed[1])
        ],
        "assumptions": ["Closed bounds; all pairs of values within the inputs are considered."],
    }
