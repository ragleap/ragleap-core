"""docs/court-diffusion.md says what core/court/diffusion.py does: functions, error codes, units, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import diffusion as D

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-diffusion.md").read_text()
SRC = inspect.getsource(D)
PUBLIC = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)
# Interval refusals come from calculus._checked, which the module reuses.
PASSED_THROUGH = {"bad_interval", "bad_bounds", "bad_source", "bounds_too_large"}
CODES = ["bad_interval", "bad_bounds", "bad_source", "bounds_too_large", "bad_unit", "not_positive", "negative_distance", "bad_convention",
         "bad_dims"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["diffusion_length", "point_source_concentration", "spill_radius"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) | PASSED_THROUGH
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_units_and_conventions_are_the_ones_in_the_code():
    for word in (*D.CONVENTIONS, *D.DIFFUSIVITY_UNITS, *D.TIME_UNITS, *D.LENGTH_UNITS, *D.RELEASE_UNITS[3], *D.VOLUME_UNITS):
        assert f"`{word}`" in DOC, word
    for convention, factor in D.CONVENTIONS.items():
        assert f"`{convention}`" in DOC and f"| {factor} |" in DOC, convention
    assert "`g/m`" in DOC and "g/m" in D.RELEASE_UNITS[2] and "`g/m^2`" in DOC and "g/m^2" in D.RELEASE_UNITS[1]


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (D.SIGNIFICANT, D.PRECISION, D.PI_PLACES, D.MAX_EXPONENT, D.DIMENSIONS) == (12, 60, 60, 10000, (1, 2, 3))
    for text in ("rounded outward to 12 significant digits", "two exact fractions 10^-60 apart", "computed with 60 digits",
                 "above 10000 is capped", "exp(-10000)", "at most 400 characters", "at most 5000 bits each"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It does not name a cause, a person or a match", "makes no claim about harm to people or the environment",
                 "is a scale, not an edge", "is an idealisation", "is a bounding sketch, not a spill model", "No film thickness table is pinned", "No diffusivity table is pinned", "a float is not exact",
                 "It does not cover fire"):
        assert text in DOC, text
    assert "does not name a cause, a person or a match" in D.NOTE_WORDING and "idealisation" in D.NOTE_GAUSSIAN
    assert "A bounding sketch, not a spill model" in D.NOTE_SPILL and "harm to people or the environment" in D.NOTE_SPILL
    assert "Under these assumptions the calculation gives" in SRC
