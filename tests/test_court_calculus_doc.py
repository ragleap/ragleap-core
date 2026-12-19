"""docs/court-calculus.md says what core/court/calculus.py does: functions, error codes, limits, defaults and what it does not do."""
import inspect
import pathlib
import re

from core.court import calculus as C
from core.court import dimensions

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-calculus.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
CODES = ["bad_function", "bad_limits", "bad_method", "bad_tolerance", "bad_intervals", "bad_bracket", "bad_times", "bad_initial_value", "bad_steps",
         "bad_inputs", "bad_percent", "bad_interval", "bad_bounds", "bad_source", "bounds_too_large", "bad_unit", "bad_reference_table",
         "not_positive", "not_cooling", "unit_mismatch", "no_sign_change", "not_converged", "too_big", "function_failed"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["cooling_time", "find_root", "integrate", "sensitivity", "skid_speed", "solve_ode"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_methods_units_and_reasons_are_the_ones_in_the_code():
    for word in (*C.INTEGRATION_METHODS, *C.ODE_METHODS, *C.TEMPERATURE_UNITS):
        assert f"`{word}`" in DOC, word
    for unit, (kind, _) in dimensions._SIMPLE_UNITS.items():
        if kind in ("length", "time"):
            assert f"`{unit}`" in DOC, unit
    for reason in ("raised", "not_an_exact_number", "too_large", "too_small", "too_precise", "wrong_shape"):
        assert f"`{reason}`" in DOC and f'"{reason}"' in SRC, reason


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (C.MAX_BITS, C.MAX_MAGNITUDE, C.MAX_EVALUATIONS, C.MAX_STEPS, C.MAX_ITERATIONS, C.MAX_DEPTH, C.MAX_DIMENSION, C.MAX_INPUTS,
            C.MAX_PERCENT, C.PLACES, C.BOUND_PLACES, C.PRECISION) == (5000, 10 ** 60, 100000, 10000, 200, 40, 10, 20, 100, 40, 6, 60)
    assert ("Input numbers of at most 5000 bits, function values and states of at most 10^60, at most 100000 function evaluations, at most 10000 "
            "steps (counting both `rk4` runs), at most 200 bisection halvings, at most 40 halvings in adaptive integration and step doubling, "
            "systems of at most 10 equations and at most 20 inputs to `sensitivity`.") in DOC
    assert (C.DEFAULT_TOLERANCE, C.DEFAULT_INTERVALS, C.DEFAULT_STEPS, C.DEFAULT_PERCENT) == ("1/1000000000", 64, 100, "5")
    for text in ("`tolerance` (1/1000000000 unless given)", "`intervals` equal pieces (64 unless given", "`steps` equal steps (100 unless given)",
                 "`percent` (5 unless given, at most 100)", "are rounded to 40 decimal places", "rounded outward to 6 decimal places",
                 "computed with 60 digits", "exactly 9.80665 m/s^2", "split 40 times"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It does not name a cause, a person or a match", "never a point", "is not a time of death", "No friction table is pinned",
                 "a float is refused because it is not exact", "it is an estimate, not a bound", "the latest table is never substituted",
                 "Heavier solvers come only after review"):
        assert text in DOC, text
    assert "not a time of death" in C.NOTE_COOLING and "does not name a cause, a person or a match" in C.NOTE_WORDING
    assert '"Under these assumptions the calculation gives' in SRC.replace("f\"Under", "\"Under")
