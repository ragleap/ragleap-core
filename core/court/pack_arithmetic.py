"""Offline arithmetic primitives for draft court packs; not registered checkers."""

from fractions import Fraction

_MAX_VALUE = 10**15
_MAX_ROWS = 2_000


def _valid_int(value: object, low: int = 0) -> bool:
    return type(value) is int and low <= value <= _MAX_VALUE


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


def compare_counts(a_events: int, a_total: int, b_events: int, b_total: int) -> dict:
    """Compare two explicitly supplied groups without a model or inference."""
    if not all(_valid_int(x) for x in (a_events, a_total, b_events, b_total)):
        return _fail("invalid_count")
    if not a_total or not b_total:
        return _fail("empty_group")
    if a_events > a_total or b_events > b_total:
        return _fail("events_exceed_total")
    a = Fraction(a_events, a_total)
    b = Fraction(b_events, b_total)
    a_other = a_total - a_events
    b_other = b_total - b_events
    ratio = a / b if b else None
    odds_ratio = (
        Fraction(a_events * b_other, a_other * b_events)
        if a_other and b_events and b_other
        else None
    )
    return {
        "ok": True,
        "group_a": {"events": a_events, "total": a_total, "proportion": str(a)},
        "group_b": {"events": b_events, "total": b_total, "proportion": str(b)},
        "proportion_difference": str(a - b),
        "proportion_ratio": None if ratio is None else str(ratio),
        "odds_ratio": None if odds_ratio is None else str(odds_ratio),
        "assumptions": ["Counts are comparable, with one observation per unit in each group."],
        "limitation": "Descriptive only; no interval, association test, diagnosis, or causal claim.",
    }


def reconcile_minor_units(entries: list[int], expected: int, unit: str) -> dict:
    """Sum recorded integer minor units in one declared currency, without conversion."""
    if type(unit) is not str or len(unit) != 3 or not unit.isascii() or not (
        unit.isalpha() and unit.isupper()
    ):
        return _fail("invalid_unit")
    if type(entries) is not list or not entries or len(entries) > _MAX_ROWS:
        return _fail("invalid_entries")
    if not _valid_int(expected, -_MAX_VALUE) or not all(
        _valid_int(entry, -_MAX_VALUE) for entry in entries
    ):
        return _fail("invalid_amount")
    observed = sum(entries)
    return {
        "ok": True,
        "unit": unit,
        "entry_count": len(entries),
        "observed_minor_units": observed,
        "expected_minor_units": expected,
        "difference_minor_units": observed - expected,
        "assumptions": ["All entries share the declared unit, period, scope, and sign convention."],
        "limitation": "A difference is a bookkeeping observation, not evidence of fraud or intent.",
    }
