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


# ---------------------------------------------------------------- molar_mass

T, V = "standard-atomic-weights", "1"


def test_molar_mass_is_the_exact_sum_from_the_table():
    out = C.molar_mass("C6H12O6", T, V)       # synthetic check by hand: 6 x 12.011 + 12 x 1.0080 + 6 x 15.999 = 180.156
    assert out["ok"] is True and out["unit"] == "g/mol"
    assert Fraction(out["molar_mass"]["exact"]) == 6 * Fraction("12.011") + 12 * Fraction("1.0080") + 6 * Fraction("15.999") == Fraction("180.156")
    assert Fraction(out["low"]["exact"]) == Fraction("180.156") - (6 * Fraction("0.002") + 12 * Fraction("0.0002") + 6 * Fraction("0.001"))
    assert Fraction(out["high"]["exact"]) == Fraction("180.1764")
    assert out["table"]["name"] == T and out["table"]["version"] == V and "ciaaw.org" in out["table"]["source"]
    assert [r["element"] for r in out["contributions"]] == ["C", "H", "O"]
    assert out["statement"].startswith("Under these assumptions the calculation gives a molar mass of 180.156 g/mol")


@pytest.mark.parametrize("formula,published,exact", [
    ("NaCl", "58.44", "58.44"),             # OpenStax 3.1: "computed as 58.44 amu"; 3.3 Example 3.17 uses 58.44 g/mol
    ("CH3CO2H", "60.052", "60.052"),        # OpenStax 3.3 Example 3.16: 60.052 g CH3CO2H per mol
    ("CaCl2", "110.98", "110.978"),         # OpenStax 3.3 Check Your Learning after 3.17: CaCl2 (110.98 g/mol)
    ("C2H5O2N", "75.07", "75.067"),         # OpenStax 3.1 Example 3.6: glycine 75.07 g
    ("Ca3(PO4)2", "310.18", "310.174"),     # OpenStax 3.1 Check Your Learning after 3.2: 310.18 amu
    ("C8H9NO2", "151.16", "151.165"),       # OpenStax 3.1 Check Your Learning after 3.1: acetaminophen 151.16 amu
])
def test_molar_mass_agrees_with_published_openstax_values(formula, published, exact):
    out = C.molar_mass(formula, T, V)
    assert Fraction(out["molar_mass"]["exact"]) == Fraction(exact)
    assert Fraction(out["low"]["exact"]) <= Fraction(published) <= Fraction(out["high"]["exact"])


def test_molar_mass_of_a_hydrate_counts_the_water():
    with_water = C.molar_mass("CuSO4·5H2O", T, V)
    assert Fraction(with_water["molar_mass"]["exact"]) == Fraction(C.molar_mass("CuSO4", T, V)["molar_mass"]["exact"]) + 5 * Fraction(
        C.molar_mass("H2O", T, V)["molar_mass"]["exact"])
    assert with_water["molar_mass"]["decimal"] == "249.677"   # synthetic, by hand from the table


def test_molar_mass_lists_footnotes_and_the_molar_mass_constant():
    out = C.molar_mass("CaCO3", T, V)
    assert out["footnotes"] == {"Ca": "g", "O": "m"}
    assert any(n.startswith("Ca (footnote g): geological or biological") for n in out["notes"])
    assert any("1.000 000 001 05(31) g/mol" in n for n in out["notes"])
    assert "the molar mass constant is exactly 1 g/mol" in out["assumptions"] and C.ASSUMPTION_RANGE in out["assumptions"]
    assert C.ASSUMPTION_RANGE in C.mass_concentration_to_molar(Q("1", "g/L"), "CaCO3", T, V)["assumptions"]


@pytest.mark.parametrize("args,error", [
    (("TcO2", T, V), "no_atomic_weight"),
    (("NaCl", T, "2"), "unknown_table_version"),
    (("NaCl", "si-prefix-scale", "1"), "bad_table"),
    (("NaCl", "standard-atomic-weights ", V), "bad_table"),
    (("Na Cl", T, V), "bad_character"),
])
def test_molar_mass_refuses(args, error):
    out = C.molar_mass(*args)
    assert out["ok"] is False and out["error"] == error
    if error == "no_atomic_weight":
        assert out["element"] == "Tc"


# ---------------------------------------------------------------- dilution

def Q(value, unit, source="OpenStax Chemistry 2e, section 3.3"):
    return {"value": value, "unit": unit, "source": source}


@pytest.mark.parametrize("args,solved,exact,published,places", [
    ((Q("5.00", "M"), Q("0.850", "L"), None, Q("1.80", "L")), "c2", Fraction(85, 36), "2.36", 2),          # Example 3.19: 2.36 M
    ((Q("2.04", "M"), Q("25.0", "mL"), None, Q("500.0", "mL")), "c2", Fraction("0.102"), "0.102", 3),     # Check after 3.19: 0.102 M
    ((Q("0.45", "M"), Q("0.011", "L"), Q("0.12", "M"), None), "v2", Fraction("0.04125"), "0.041", 3),     # Example 3.20: 0.041 L
    ((Q("1.88", "M"), Q("0.250", "L"), Q("0.125", "M"), None), "v2", Fraction("3.76"), "3.76", 2),        # Check after 3.20: 3.76 L
    ((Q("1.59", "M"), None, Q("0.100", "M"), Q("5.00", "L")), "v1", Fraction(50, 159), "0.314", 3),       # Example 3.21: 0.314 L
    ((Q("3.00", "M"), None, Q("0.575", "M"), Q("50.00", "mL")), "v1", Fraction(115, 12), None, None),     # synthetic: 3.00 M into 50.00 mL
])
def test_dilution_reproduces_published_openstax_answers(args, solved, exact, published, places):
    out = C.dilution(*args)
    assert out["ok"] is True and out["solved_for"] == solved and Fraction(out["value"]["exact"]) == exact
    if published is not None:
        assert round(exact, places) == Fraction(published)
    assert out["statement"].startswith(f"Under these assumptions the calculation gives {solved} = ")


def test_dilution_echoes_units_sources_and_direction():
    out = C.dilution(Q("5.00", "M"), Q("0.850", "L"), None, Q("1.80", "L"))
    assert out["unit"] == "M" and out["direction"] == "dilution"
    assert out["inputs"]["v2"] == {"value": {"exact": "9/5", "decimal": "1.8"}, "unit": "L", "source": "OpenStax Chemistry 2e, section 3.3"}
    solved_c1 = C.dilution(None, Q("2", "mL"), Q("1", "g/L"), Q("1", "mL"))                               # synthetic
    assert solved_c1["solved_for"] == "c1" and solved_c1["value"]["exact"] == "1/2" and solved_c1["direction"] == "concentration"
    assert C.dilution(Q("1", "g/L"), Q("2", "mL"), Q("1", "g/L"), None)["direction"] == "none"             # synthetic


@pytest.mark.parametrize("args,error", [
    ((Q("1", "M"), Q("1", "L"), Q("1", "M"), Q("1", "L")), "need_one_unknown"),
    ((Q("1", "M"), None, None, Q("1", "L")), "need_one_unknown"),
    ((Q("1", "M"), Q("1", "L"), Q("1", "mM"), None), "unit_mismatch"),
    ((Q("1", "M"), Q("1", "L"), None, Q("1", "mL")), "unit_mismatch"),
    ((Q("0", "M"), Q("1", "L"), None, Q("1", "L")), "bad_value"),
    ((Q("-1", "M"), Q("1", "L"), None, Q("1", "L")), "bad_value"),
    ((Q(1.5, "M"), Q("1", "L"), None, Q("1", "L")), "bad_value"),
    ((Q("1", "mol per L"), Q("1", "L"), None, Q("1", "L")), "bad_unit"),
    ((Q("1", "M", "  "), Q("1", "L"), None, Q("1", "L")), "missing_source"),
    (({"value": "1", "unit": "M"}, Q("1", "L"), None, Q("1", "L")), "bad_quantity"),
])
def test_dilution_refuses(args, error):
    out = C.dilution(*args)
    assert out["ok"] is False and out["error"] == error, out


# ---------------------------------------------------------------- concentration conversions

def test_mass_to_molar_reproduces_openstax_example_3_16():
    # 25.2 g acetic acid in 0.500 L is 50.4 g/L; OpenStax gives 0.839 M with 60.052 g/mol, the same molar mass as the table.
    out = C.mass_concentration_to_molar(Q("50.4", "g/L"), "CH3CO2H", T, V)
    assert out["ok"] is True and out["unit"] == "mol/L"
    assert Fraction(out["value"]["exact"]) == Fraction("50.4") / Fraction("60.052")
    assert round(Fraction(out["value"]["exact"]), 3) == Fraction("0.839")
    assert Fraction(out["low"]["exact"]) == Fraction("50.4") / Fraction(out["molar_mass"]["high"]["exact"])
    assert out["input"]["source"] == "OpenStax Chemistry 2e, section 3.3" and out["table"]["name"] == T


def test_molar_to_mass_reproduces_openstax_example_3_17_and_its_check():
    # 5.30 M NaCl: 5.30 x 58.44 g/L; in 0.250 L that is 77.4 g. 0.200 M CaCl2: in 0.2500 L that is 5.55 g.
    nacl = C.molar_to_mass_concentration(Q("5.30", "mol/L"), "NaCl", T, V)
    assert Fraction(nacl["value"]["exact"]) == Fraction("5.30") * Fraction("58.44")
    assert round(Fraction(nacl["value"]["exact"]) * Fraction("0.250"), 1) == Fraction("77.4")
    cacl2 = C.molar_to_mass_concentration(Q("0.200", "mol/L"), "CaCl2", T, V)
    assert round(Fraction(cacl2["value"]["exact"]) * Fraction("0.2500"), 2) == Fraction("5.55")


def test_concentration_units_convert_exactly_and_round_trip():
    # synthetic: 180.156 mg/L glucose is exactly 1 mmol/L at the table's molar mass
    out = C.mass_concentration_to_molar(Q("180.156", "mg/L", "synthetic"), "C6H12O6", T, V, "mmol/L")
    assert out["value"]["exact"] == "1" and out["unit"] == "mmol/L"
    back = C.molar_to_mass_concentration(Q("1", "mmol/L", "synthetic"), "C6H12O6", T, V, "mg/L")
    assert Fraction(back["value"]["exact"]) == Fraction("180.156")
    assert C.molar_to_mass_concentration(Q("1", "mmol/L", "synthetic"), "C6H12O6", T, V, "mg/mL")["value"]["exact"] == "45039/250000"
    assert Fraction(back["low"]["exact"]) < Fraction("180.156") < Fraction(back["high"]["exact"])


@pytest.mark.parametrize("call,error", [
    (lambda: C.mass_concentration_to_molar(Q("1", "mol/L"), "NaCl", T, V), "unknown_unit"),
    (lambda: C.mass_concentration_to_molar(Q("1", "g/L"), "NaCl", T, V, "M"), "unknown_unit"),
    (lambda: C.molar_to_mass_concentration(Q("1", "g/L"), "NaCl", T, V), "unknown_unit"),
    (lambda: C.molar_to_mass_concentration(Q("1", "mol/L"), "TcO2", T, V), "no_atomic_weight"),
    (lambda: C.molar_to_mass_concentration(Q("1", "mol/L"), "NaCl", T, "0"), "unknown_table_version"),
    (lambda: C.molar_to_mass_concentration(Q("0", "mol/L"), "NaCl", T, V), "bad_value"),
])
def test_concentration_conversions_refuse(call, error):
    out = call()
    assert out["ok"] is False and out["error"] == error


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, 0, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²", "·"]
VALID = {
    "parse_formula": ("C6H12O6",),
    "molar_mass": ("C6H12O6", "standard-atomic-weights", "1"),
    "dilution": (Q("5.00", "M"), Q("0.850", "L"), None, Q("1.80", "L")),
    "mass_concentration_to_molar": (Q("50.4", "g/L"), "CH3CO2H", "standard-atomic-weights", "1", "mol/L"),
    "molar_to_mass_concentration": (Q("5.30", "mol/L"), "NaCl", "standard-atomic-weights", "1", "g/L"),
}
# A second route for dilution with v2 unknown, so that c2 is fuzzed as a quantity too.
ROUTES = {**VALID, "dilution_v2": (Q("0.45", "M"), Q("0.011", "L"), Q("0.12", "M"), None)}
# (function, position): values that are valid there and so are skipped by the fuzz test.
ALLOWED = {("dilution", 2): (None,), ("dilution_v2", 3): (None,)}


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(C, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_every_bad_value_in_every_position_is_a_refusal(route):
    args, function = ROUTES[route], getattr(C, route.removesuffix("_v2"))
    assert function(*args)["ok"] is True
    for position in range(len(args)):
        for bad in BAD:
            if any(bad is ok for ok in ALLOWED.get((route, position), ())):
                continue
            trial = list(args)
            trial[position] = bad
            out = function(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (route, position, bad)


@pytest.mark.parametrize("route,position", [(route, p) for route, args in sorted(ROUTES.items()) for p, a in enumerate(args) if type(a) is dict])
def test_every_bad_value_inside_a_quantity_is_a_refusal(route, position):
    function = getattr(C, route.removesuffix("_v2"))
    for key in ("value", "unit", "source"):
        for bad in BAD:
            if key == "source" and isinstance(bad, str) and bad.strip():
                continue
            if ((route, position) in (("dilution", 0), ("dilution_v2", 1)) and key == "unit" and isinstance(bad, str) and 1 <= len(bad) <= 20
                    and bad.isascii() and bad.isprintable() and " " not in bad):
                continue        # its partner is the unknown in this call, so any printable label is a valid unit for it
            trial = list(ROUTES[route])
            trial[position] = {**trial[position], key: bad}
            out = function(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (route, position, key, bad)


def test_results_are_deterministic():
    for name, args in VALID.items():
        assert getattr(C, name)(*args) == getattr(C, name)(*args)
