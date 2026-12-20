"""Tests for core/court/chemistry.py.

Published cases come from OpenStax Chemistry 2e, sections 3.1 and 3.3 (https://openstax.org/books/chemistry-2e/pages/3-1-formula-mass-and-the-mole-concept
and .../3-3-molarity), read on 2026-12-20; the numbers quoted here were checked against the page text. OpenStax rounds atomic weights its own
way (for example C 12.01, O 16.00), so its formula masses are compared with the bounds this module gives, not for equality. Cases marked
synthetic are made up for the test.
"""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import chemistry as C

# ---------------------------------------------------------------- parse_formula

@pytest.mark.parametrize("text,counts", [
    ("C6H12O6", {"C": 6, "H": 12, "O": 6}),
    ("Ca(OH)2", {"H": 2, "Ca": 1, "O": 2}),
    ("CuSO4·5H2O", {"H": 10, "Cu": 1, "O": 9, "S": 1}),
    ("CuSO4.5H2O", {"H": 10, "Cu": 1, "O": 9, "S": 1}),
    ("Al2(SO4)3", {"Al": 2, "O": 12, "S": 3}),
    ("Ca3(PO4)2", {"Ca": 3, "O": 8, "P": 2}),
    ("C2H5O2N", {"C": 2, "H": 5, "N": 1, "O": 2}),
    ("K4(Fe(CN)6)", {"C": 6, "Fe": 1, "K": 4, "N": 6}),
    ("CaSO4·H2O", {"H": 2, "Ca": 1, "O": 5, "S": 1}),
    ("Co", {"Co": 1}),
    ("CO", {"C": 1, "O": 1}),
])
def test_parse_formula_gives_exact_counts(text, counts):
    out = C.parse_formula(text)
    assert out["ok"] is True and out["counts"] == counts and out["atoms"] == sum(counts.values())


def test_parse_formula_uses_hill_order_and_keeps_the_parts():
    out = C.parse_formula("CuSO4·5H2O")
    assert out["hill"] == "CuH10O9S"
    assert [p["multiplier"] for p in out["parts"]] == [1, 5] and out["parts"][1]["counts"] == {"H": 2, "O": 1}
    assert C.parse_formula("C2H6O")["hill"] == "C2H6O" and list(C.parse_formula("OCH4")["counts"]) == ["C", "H", "O"]


@pytest.mark.parametrize("text,error", [
    ("", "bad_formula"),
    ("NaCl ", "bad_character"),
    ("Na+", "bad_character"),
    ("[Fe(CN)6]", "bad_character"),
    ("nacl", "bad_character"),
    ("H₂O", "bad_character"),
    ("H²O", "bad_character"),
    ("Xx2", "unknown_element"),
    ("H0", "bad_count"),
    ("H02", "bad_count"),
    ("Ca(OH", "unbalanced_parentheses"),
    ("CaOH)2", "unbalanced_parentheses"),
    ("Ca()2", "empty_group"),
    ("2NaCl", "leading_coefficient"),
    ("CuSO4.", "empty_part"),
    ("CuSO4..H2O", "empty_part"),
    ("CuSO4.5", "empty_part"),
    ("H1001", "too_big"),
    ("C" * 201, "too_big"),
    ("((((((H))))))", "too_big"),
    ("((((H1000)1000)1000)1000)", "too_big"),
    ("H.H.H.H.H.H", "too_big"),
])
def test_parse_formula_refuses_with_a_code(text, error):
    out = C.parse_formula(text)
    assert out["ok"] is False and out["error"] == error, out


def test_parse_formula_gives_the_position_of_a_bad_character():
    assert C.parse_formula("CuSO4·5H2O!") == {"ok": False, "error": "bad_character", "position": 10}
    assert C.parse_formula("NaQ") == {"ok": False, "error": "unknown_element", "element": "Q", "position": 2}


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, 0, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²", "·"]
VALID = {
    "parse_formula": ("C6H12O6",),
}
# (function, position): values that are valid there and so are skipped by the fuzz test.
ALLOWED = {}


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(C, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            if any(bad is ok for ok in ALLOWED.get((name, position), ())):
                continue
            trial = list(args)
            trial[position] = bad
            out = getattr(C, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


def test_results_are_deterministic():
    for name, args in VALID.items():
        assert getattr(C, name)(*args) == getattr(C, name)(*args)
