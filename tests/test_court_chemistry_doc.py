"""docs/court-chemistry.md says what core/court/chemistry.py does: functions, error codes, limits, the table and what it does not do."""
import inspect
import pathlib
import re

from core.court import chemistry as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-chemistry.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
CODES = ["bad_formula", "bad_character", "unknown_element", "bad_count", "unbalanced_parentheses", "empty_group", "leading_coefficient",
         "empty_part", "too_big", "bad_table", "unknown_table_version", "no_atomic_weight", "need_one_unknown", "bad_quantity", "bad_value",
         "bad_unit", "unknown_unit", "missing_source", "unit_mismatch"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["dilution", "mass_concentration_to_molar", "molar_mass", "molar_to_mass_concentration", "parse_formula"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (C.MAX_FORMULA, C.MAX_DEPTH, C.MAX_SUBSCRIPT, C.MAX_ATOMS, C.MAX_PARTS, C.MAX_BITS, C.MAX_UNIT, C.MAX_SOURCE) == (
        200, 4, 1000, 100000, 5, 256, 20, 500)
    for text in ("Formulas of at most 200 characters, brackets nested at most 4 deep, counts and multipliers of at most 1000, at most 100000 atoms",
                 "at most 5 parts joined by hydrate dots", "at most 256 bits", "1 to 20 printable ASCII characters", "sources at most 500 characters"):
        assert text in DOC, text
    assert C.HYDRATE_DOTS == ("·", ".") and "`·` (U+00B7) or `.`" in DOC
    assert len(C.ELEMENTS) == 118 and "118 IUPAC symbols" in DOC
    for unit in (*C.MASS_CONCENTRATION_UNITS, *C.MOLAR_CONCENTRATION_UNITS):
        assert f"`{unit}`" in DOC, unit


def test_the_table_and_the_assumptions_are_on_the_page():
    assert C.TABLES == ("standard-atomic-weights",)
    for text in ("`standard-atomic-weights`, version `1`", "CIAAW Abridged Standard Atomic Weights 2024", "not the interval standard atomic weights",
                 "the latest table is never substituted", "1.000 000 001 05(31) g/mol", "footnote `g` or `m`"):
        assert text in DOC, text
    assert "1.000 000 001 05(31) g/mol" in C.NOTE_MU
    assert "https://www.ciaaw.org/atomic-weights.htm" in C.ASSUMPTION_RANGE and "this module's reading" in C.ASSUMPTION_RANGE
    assert "The abridged page does not say how to read its plus-or-minus; reading it the same way is this module's choice" in DOC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("Not built yet: comparison of a reported spectrum or peak list", "toxicology dose arithmetic",
                 "Never built: synthesis routes, reaction recipes, or quantities for making any substance (#1999)",
                 "It does not say what a substance is, what caused anything, or whether an amount was harmful.",
                 "a float is refused because it is not exact", "under these assumptions the calculation gives X"):
        assert text in DOC, text
    for word in ("dilution", "concentration", "none"):
        assert f"`{word}`" in DOC
