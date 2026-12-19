"""docs/court-motion-models.md says what core/court/motion_models.py does: functions, error codes, limits, defaults and what it does not do."""
import inspect
import pathlib
import re

from core.court import dimensions, forensics
from core.court import motion_models as M

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-motion-models.md").read_text()
SRC = inspect.getsource(M)
PUBLIC = sorted(n for n, f in inspect.getmembers(M, inspect.isfunction) if not n.startswith("_") and f.__module__ == M.__name__)
CODES = ["bad_unit", "bad_direction", "bad_reference_table", "never_lands", "bad_method", "bad_drag", "bad_steps", "landing_above_launch",
         "not_landed", "chunk_too_long", "not_converged", "bad_fraction", "bad_coverage", "not_positive", "bad_window", "unit_mismatch",
         "peak_after_window", "too_big"]
# Codes passed through from calculus._checked (intervals.combine_intervals) and calculus.solve_ode; each is triggered in test_court_motion_models.py.
PASSED_THROUGH = ["bad_interval", "bad_bounds", "bad_source", "bounds_too_large", "function_failed"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["decay_time", "free_fall", "projectile", "projectile_with_drag", "sir_epidemic"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source | set(PASSED_THROUGH)


def test_models_and_units_are_the_ones_in_the_code():
    for word in (*M.DRAG_MODELS, *M.DRAG_UNITS.values(), *M.SPEED_UNITS, *M.TIME_UNITS):
        assert f"`{word}`" in DOC, word
    assert set(M.SPEED_UNITS) == set(forensics._UNITS["speed"])
    for unit, (kind, _) in dimensions._SIMPLE_UNITS.items():
        if kind == "length":
            assert f"`{unit}`" in DOC, unit


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (M.MAX_CHUNKS, M.MAX_CHUNK_STEPS, M.MAX_WORK, M.MAX_COVERAGE, M.REFINE_PASSES) == (200, 50, 100000, 3, 4)
    assert (M.DEFAULT_CHUNKS, M.DEFAULT_SIR_CHUNKS, M.DEFAULT_CHUNK_STEPS, M.PRECISION, M.BOUND_PLACES) == (20, 40, 4, 60, 6)
    assert ("At most 200 chunks, at most 50 RK4 steps per chunk, at most 3 standard uncertainties of coverage, and at most 100000 RK4 steps "
            "of planned work over all corners") in DOC
    for text in ("(20 unless given, at least 4)", "(40 unless given, at least 2)", "(4 unless given)", "narrowed 4 times", "computed with 60 digits",
                 "rounded outward to 6 decimal places", "exactly 9.80665 m/s^2", "5700 y with a standard uncertainty of 30 y", "10 times `chunks`"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It does not name a cause or a person", "never a point", "not a calibrated date", "not a claim about any real outbreak",
                 "a float is refused because it is not exact", "It is an estimate, not a bound", "the corners need not bound them",
                 "the latest table is never substituted", "no drag table is pinned", "fragment paths", "Heavier solvers come only after review"):
        assert text in DOC, text
    assert "not a calibrated date" in M.NOTE_DECAY and "not a claim about any real outbreak" in M.NOTE_SIR and "need not bound" in M.NOTE_CORNERS
    assert SRC.count('"Under these assumptions the') + SRC.count('f"Under these assumptions the') >= 4
