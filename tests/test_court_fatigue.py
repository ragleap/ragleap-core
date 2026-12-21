"""core/court/fatigue.py: known answers, one published case, and refusals that never raise.

Published case: S. Sengupta, MET 301 "Design for Cyclic Loading", "Design for finite life" handout, NJIT,
https://web.njit.edu/~sengupta/met%20301/cyclic_loading%20finite.pdf, read 2026-12-20. Example 2-5 fits Basquin's equation S = A N^B
through (1000 cycles, 0.9 x 90,000 psi) and (10^6 cycles, 40,000 psi), prints A = 164,025 and B = -0.10214, and gives 315,646 cycles at
45,000 psi. Example 2-6 gives 799,839, 92,279 and 160,648 cycles at the equivalent reversing stresses 40,923, 51,023 and 48,214 psi, a
Miner sum 320,000/799,839 + 18,600/92,279 printed as 0.4 + 0.2015, and about 64,000 cycles left at 48,214 psi.

The printed lives come from the unrounded B = log10(40,000 / 81,000) / 3 = -0.10214167585...; with B = -0.10214 exactly the lives are
about 0.02 percent longer. So the published tests pass B = "-0.1021416758502" (our own 13-place value of that logarithm) and A = "164025",
and check the printed lives fall in the computed range; one test shows the 0.02 percent gap from the printed B. The handout has one
curve and no scatter band, so those tests use a life factor of 1. The Goodman step that gives the equivalent stresses is not built here;
the tests start from the handout's equivalent stresses. The evidence refs are synthetic. Every other test here is synthetic.
"""
import inspect
import json
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import fatigue as C

NJIT_SOURCE = "Sengupta, NJIT MET 301, Design for finite life, Example 2-5 (A printed 164,025; B from log10(40000/81000)/3)"
NJIT_SN = {"form": "basquin", "unit": "psi", "source": NJIT_SOURCE,
           "curve": {"coefficient": "164025", "exponent": "-0.1021416758502"}, "band": {"life_factor": "1"}}
NJIT_LIVES = {"45000": 315646, "40923": 799839, "51023": 92279, "48214": 160648}


def _amp(value, unit="MPa"):
    return {"value": value, "unit": unit, "source": "synthetic"}


def _block(stress, cycles, unit="psi", ref="E1", name="b1"):
    return {"name": name, "stress": stress, "unit": unit, "cycles": cycles, "ref": ref}


def _power(c="1000000000000", m="3", unit="MPa", band=None, **more):
    return {"form": "power", "unit": unit, "source": "synthetic curve", "curve": {"coefficient": c, "exponent": m},
            "band": band or {"life_factor": "2"}, **more}


def _basquin(a, b, unit="MPa", band=None, **more):
    return {"form": "basquin", "unit": unit, "source": "synthetic curve", "curve": {"coefficient": a, "exponent": b},
            "band": band or {"life_factor": "1"}, **more}


# ---------------------------------------------------------------- stress and safety factor (synthetic)

def test_axial_stress_ten_kilonewtons_on_a_hundred_square_millimetres_is_100_mpa():
    out = C.axial_stress({"value": "10", "unit": "kN", "ref": "E1"}, {"value": "100", "unit": "mm^2", "ref": "E2"})
    assert out["ok"] and out["stress"]["exact"] == "100" and out["unit"] == "MPa" and out["sense"] == "tension"
    assert out["inputs"]["force"] == {"value": {"exact": "10", "decimal": "10"}, "unit": "kN", "ref": "E1"}
    assert out["reading"].startswith("Under these assumptions the calculation gives")


def test_axial_stress_scales_exactly_across_si_units():
    a = C.axial_stress({"value": "-3", "unit": "MN", "ref": "E1"}, {"value": "0.03", "unit": "m^2", "ref": "E2"})
    b = C.axial_stress({"value": "-3000", "unit": "N", "ref": "E1"}, {"value": "30", "unit": "mm^2", "ref": "E2"})
    assert a["stress"] == b["stress"] == {"exact": "-100", "decimal": "-100"} and a["sense"] == "compression"
    c = C.axial_stress({"value": "1", "unit": "N", "ref": "E1"}, {"value": "3", "unit": "cm^2", "ref": "E2"})
    assert c["stress"]["exact"] == "1/300"


def test_axial_stress_in_us_units_gives_psi():
    out = C.axial_stress({"value": "2", "unit": "kip", "ref": "E1"}, {"value": "0.5", "unit": "in^2", "ref": "E2"})
    assert out["stress"]["exact"] == "4000" and out["unit"] == "psi" and out["unit_system"] == "us"


def test_mixed_systems_are_refused_not_converted():
    out = C.axial_stress({"value": "1", "unit": "lbf", "ref": "E1"}, {"value": "1", "unit": "mm^2", "ref": "E2"})
    assert out == {"ok": False, "error": "mixed_unit_systems"}
    assert C.safety_factor(_amp("1", "MPa"), _amp("1", "ksi"))["error"] == "mixed_unit_systems"


def test_bending_stress_is_moment_over_section_modulus():
    out = C.bending_stress({"value": "2", "unit": "kN*m", "ref": "E3"}, {"value": "40", "unit": "cm^3", "ref": "E4"})
    assert out["ok"] and out["stress"]["exact"] == "50" and out["unit"] == "MPa"
    us = C.bending_stress({"value": "1", "unit": "kip*ft", "ref": "E3"}, {"value": "3", "unit": "in^3", "ref": "E4"})
    assert us["stress"]["exact"] == "4000" and us["unit"] == "psi"
    assert "sigma = M / Z" == out["formula"]


def test_stress_refusals():
    force, area = {"value": "1", "unit": "N", "ref": "E1"}, {"value": "1", "unit": "mm^2", "ref": "E2"}
    assert C.axial_stress(force, {**area, "value": "0"})["error"] == "bad_area"
    assert C.axial_stress(force, {**area, "value": "-1"})["error"] == "bad_area"
    assert C.axial_stress({**force, "unit": "newton"}, area)["error"] == "bad_unit"
    assert C.axial_stress({**force, "ref": "1"}, area)["error"] == "bad_force"
    assert C.axial_stress({**force, "value": 1.0}, area)["error"] == "bad_force"
    assert C.axial_stress({**force, "source": "x"}, area)["error"] == "bad_force"
    assert C.bending_stress(force, area)["error"] == "bad_unit"


def test_safety_factor_is_exact_and_uses_the_size_of_the_stress():
    out = C.safety_factor(_amp("-120", "MPa"), {"value": "0.36", "unit": "GPa", "source": "synthetic yield strength"})
    assert out["ok"] and out["factor"]["exact"] == "3" and out["stress_above_strength"] is False
    over = C.safety_factor(_amp("50", "ksi"), _amp("40000", "psi"))
    assert over["factor"]["exact"] == "4/5" and over["stress_above_strength"] is True and over["base_unit"] == "psi"


def test_safety_factor_refusals():
    assert C.safety_factor(_amp("0", "MPa"), _amp("1", "MPa"))["error"] == "bad_stress"
    assert C.safety_factor(_amp("1", "MPa"), _amp("0", "MPa"))["error"] == "bad_strength"
    assert C.safety_factor(_amp("1", "MPa"), {"value": "1", "unit": "MPa", "source": " "})["error"] == "bad_strength"
    assert C.safety_factor(_amp("1", "kN"), _amp("1", "MPa"))["error"] == "bad_unit"


# ---------------------------------------------------------------- published: NJIT MET 301, Examples 2-5 and 2-6

@pytest.mark.parametrize("stress", sorted(NJIT_LIVES))
def test_njit_printed_lives_fall_in_the_computed_range(stress):
    out = C.basquin_life(_amp(stress, "psi"), NJIT_SN)
    assert out["ok"] and out["exact"] is False
    assert out["cycles"]["low"] <= NJIT_LIVES[stress] <= out["cycles"]["high"]
    assert out["cycles"]["high"] - out["cycles"]["low"] <= 1
    assert Fraction(out["cycles"]["high_decimal"]) - Fraction(out["cycles"]["low_decimal"]) < Fraction(1, 10 ** 6)


def test_njit_printed_b_gives_lives_about_two_hundredths_of_a_percent_longer():
    sn = {**NJIT_SN, "curve": {"coefficient": "164025", "exponent": "-0.10214"}}
    out = C.basquin_life(_amp("45000", "psi"), sn)
    low = out["cycles"]["low"]
    assert 315_711 <= low <= 315_712 and Fraction(low - 315_646, 315_646) < Fraction(3, 10000)


def test_njit_miner_sum_matches_the_printed_terms_and_remaining_life():
    blocks = [_block("40923", 320000, ref="E1", name="b1"), _block("51023", 18600, ref="E2", name="b2")]
    out = C.miner_damage(blocks, NJIT_SN)
    low, high = Fraction(out["damage"]["low"]), Fraction(out["damage"]["high"])
    assert low <= high and high - low < Fraction(1, 10 ** 9)
    assert abs(low - Fraction("0.6015")) < Fraction(2, 10000)           # printed as 0.4 + 0.2015
    assert out["against_one"] == "below_one"
    n3 = C.basquin_life(_amp("48214", "psi"), NJIT_SN)["cycles"]["low"]
    assert abs((1 - low) * n3 - 64000) < 100                             # "n3 = 160,648 x .3984 = 64,000"


# ---------------------------------------------------------------- basquin_life (synthetic)

def test_whole_power_gives_an_exact_life():
    out = C.basquin_life(_amp("100"), _power(band={"life_factor": "1"}))
    assert out["exact"] is True and out["curve_cycles_exact"]["exact"] == "1000000"
    assert out["cycles"]["low"] == out["cycles"]["high"] == 1_000_000
    third = C.basquin_life(_amp("1/2"), _basquin("2", "-1/3"))
    assert third["exact"] is True and third["curve_cycles_exact"]["exact"] == "64"


def test_life_factor_widens_the_range_both_ways():
    out = C.basquin_life(_amp("100"), _power(band={"life_factor": "3"}))
    assert out["cycles"]["low"] == 333_333 and out["cycles"]["high"] == 3_000_000
    assert out["curve_cycles"]["low"] == out["curve_cycles"]["high"] == 1_000_000


def test_lower_and_upper_curves_span_the_range_in_either_order():
    band = {"lower": {"coefficient": "500000000000", "exponent": "3"}, "upper": {"coefficient": "2000000000000", "exponent": "3"}}
    out = C.basquin_life(_amp("100"), _power(band=band))
    swapped = C.basquin_life(_amp("100"), _power(band={"lower": band["upper"], "upper": band["lower"]}))
    assert out["cycles"] == swapped["cycles"] and out["cycles"]["low"] == 500_000 and out["cycles"]["high"] == 2_000_000


def test_decimal_path_brackets_known_exact_values():
    sixteen = C.basquin_life(_amp("1"), _basquin("4", "-0.5"))
    assert sixteen["cycles"]["low"] == sixteen["cycles"]["high"] == 16 and sixteen["exact"] is True
    eight = C.basquin_life(_amp("1/4"), _basquin("1", "-2/3"))           # (1/4)^(-3/2) = 8, power not whole
    assert eight["exact"] is False
    assert Fraction(eight["cycles"]["low_decimal"]) < 8 < Fraction(eight["cycles"]["high_decimal"])
    assert Fraction(eight["cycles"]["high_decimal"]) - Fraction(eight["cycles"]["low_decimal"]) <= Fraction(2, 10 ** 12)
    root = C.basquin_life(_amp("2"), _power("1", "1/2", band={"life_factor": "1"}))   # 2^(-1/2) = 0.70710678118654752...
    assert Fraction(root["cycles"]["low_decimal"]) <= Fraction("0.7071067811865475") <= Fraction(root["cycles"]["high_decimal"])
    assert root["cycles"]["low_decimal"] == "0.707106781186" and root["cycles"]["high_decimal"] == "0.707106781187"


def test_units_of_the_amplitude_are_scaled_to_the_curve():
    a = C.basquin_life(_amp("0.1", "GPa"), _power(band={"life_factor": "1"}))
    b = C.basquin_life(_amp("100000000", "Pa"), _power(band={"life_factor": "1"}))
    assert a["cycles"] == b["cycles"] and a["cycles"]["low"] == 1_000_000
    assert C.basquin_life(_amp("100", "psi"), _power())["error"] == "mixed_unit_systems"


def test_valid_cycles_flags_extrapolation():
    inside = C.basquin_life(_amp("100"), _power(band={"life_factor": "1"}, valid_cycles=["1000", "10000000"]))
    outside = C.basquin_life(_amp("10"), _power(band={"life_factor": "1"}, valid_cycles=["1000", "10000000"]))
    none = C.basquin_life(_amp("100"), _power())
    assert inside["within_valid_cycles"] is True and outside["within_valid_cycles"] is False and none["within_valid_cycles"] is None


def test_life_factor_of_one_says_it_holds_no_scatter():
    out = C.basquin_life(_amp("100"), _power(band={"life_factor": "1"}))
    assert any("holds only the rounding" in n for n in out["notes"])


def test_basquin_refusals():
    good = _power()
    assert C.basquin_life(_amp("0"), good)["error"] == "bad_stress"
    assert C.basquin_life(_amp("100"), {**good, "form": "loglog"})["error"] == "bad_form"
    assert C.basquin_life(_amp("100"), {**good, "unit": "bar"})["error"] == "bad_unit"
    assert C.basquin_life(_amp("100"), {**good, "curve": {"coefficient": "1", "exponent": "0"}})["error"] == "bad_curve"
    assert C.basquin_life(_amp("100"), {**good, "curve": {"coefficient": "1", "exponent": "101"}})["error"] == "bad_curve"
    assert C.basquin_life(_amp("100"), _basquin("1000", "0.1"))["error"] == "bad_curve"
    assert C.basquin_life(_amp("100"), _basquin("1000", "-1/101"))["error"] == "bad_curve"
    assert C.basquin_life(_amp("100"), {**good, "band": {"life_factor": "0.5"}})["error"] == "bad_life_factor"
    assert C.basquin_life(_amp("100"), {**good, "band": {"life_factor": "1001"}})["error"] == "bad_life_factor"
    assert C.basquin_life(_amp("100"), {**good, "band": {"lower": {"coefficient": "1", "exponent": "3"}}})["error"] == "bad_band"
    assert C.basquin_life(_amp("100"), {**good, "band": {"lower": {"coefficient": "1", "exponent": "3"}, "upper": {}}})["error"] == "bad_curve"
    assert C.basquin_life(_amp("100"), {**good, "valid_cycles": ["10", "1"]})["error"] == "bad_valid_cycles"
    assert C.basquin_life(_amp("100"), {k: v for k, v in good.items() if k != "band"})["error"] == "bad_sn"
    assert C.basquin_life(_amp("100"), {**good, "source": ""})["error"] == "bad_sn"
    assert C.basquin_life(_amp("100"), {**good, "extra": 1})["error"] == "bad_sn"


def test_lives_outside_the_cycle_limit_are_refused_and_never_hang():
    assert C.basquin_life(_amp("1"), _power("1", "100", band={"life_factor": "1"}))["ok"] is True
    huge = C.basquin_life(_amp("1/1000"), _power("1", "100", band={"life_factor": "1"}))
    assert huge["error"] == "life_out_of_range"
    tiny = C.basquin_life(_amp("1000"), _power("1", "99.5", band={"life_factor": "1"}))
    assert tiny["error"] == "life_out_of_range"
    big = C.basquin_life(_amp(str(2 ** 255)), _basquin("1", "-2/199"))
    assert big["error"] == "life_out_of_range"


# ---------------------------------------------------------------- miner_damage (synthetic)

def test_miner_damage_is_exact_for_whole_powers_and_range_turns_over():
    blocks = [_block("100", 250000, "MPa", "E1", "b1"), _block("200", 62500, "MPa", "E2", "b2")]
    out = C.miner_damage(blocks, _power(band={"life_factor": "2"}))
    # N(100) = 10^6 and N(200) = 125000; the middle sum is 0.25 + 0.5 = 0.75
    assert out["damage"] == {"low": "0.375", "high": "1.5"} and out["against_one"] == "spans_one"
    assert out["blocks"][0]["damage"] == {"low": "0.125", "high": "0.5"}
    assert out["blocks"][1]["life_cycles"] == {"low": 62500, "high": 250000}


def test_miner_damage_below_and_above_one():
    sn = _power(band={"life_factor": "1"})
    assert C.miner_damage([_block("100", 10, "MPa")], sn)["against_one"] == "below_one"
    assert C.miner_damage([_block("100", 2_000_000, "MPa")], sn)["against_one"] == "above_one"
    assert C.miner_damage([_block("100", 0, "MPa")], sn)["damage"] == {"low": "0", "high": "0"}


def test_miner_damage_does_not_depend_on_block_order():
    sn = _basquin("900", "-0.09", band={"life_factor": "3"})
    blocks = [_block("400", 1000, "MPa", "E1", "a"), _block("300", "1000.5", "MPa", "E2", "b"), _block("350", 7, "MPa", "E3", "c")]
    assert C.miner_damage(blocks, sn)["damage"] == C.miner_damage(blocks[::-1], sn)["damage"]


def test_miner_wording_states_the_caveats_and_no_failure_finding():
    out = C.miner_damage([_block("100", 2_000_000, "MPa")], _power())
    text = json.dumps(out)
    assert "Hectors and De Waele (2021)" in text and "load sequence" in text
    assert "does not show that a part cracked or failed" in text


def test_miner_refusals():
    sn = _power()
    assert C.miner_damage([], sn)["error"] == "bad_entries"
    assert C.miner_damage([_block("100", 1, "MPa")] * (C.MAX_BLOCKS + 1), sn)["error"] == "bad_entries"
    assert C.miner_damage([_block("100", -1, "MPa")], sn) == {"ok": False, "error": "bad_cycles", "index": 0}
    assert C.miner_damage([_block("100", 1, "psi")], sn)["error"] == "mixed_unit_systems"
    assert C.miner_damage([_block("100", 1, "MPa", ref="E0")], sn)["error"] == "bad_ref"
    assert C.miner_damage([_block("100", 1, "MPa", name="John Smith")], sn)["error"] == "bad_name"
    assert C.miner_damage([{**_block("100", 1, "MPa"), "extra": 1}], sn)["error"] == "unknown_field"
    assert C.miner_damage([{1: "x", **_block("100", 1, "MPa")}], sn)["error"] == "unknown_field"
    assert C.miner_damage([_block("100", 1, "MPa")], {**sn, "form": None})["error"] == "bad_form"
    assert C.miner_damage([_block("1/1000", 1, "MPa")], _power("1", "100"))["error"] == "life_out_of_range"


# ---------------------------------------------------------------- endurance_check (synthetic)

def test_endurance_check_statuses_and_exact_ratio():
    limit = {"value": "40", "unit": "ksi", "source": "synthetic endurance limit"}
    assert C.endurance_check(_amp("30000", "psi"), limit)["status"] == "below_limit"
    at = C.endurance_check(_amp("40", "ksi"), limit)
    assert at["status"] == "at_limit" and at["ratio"]["exact"] == "1"
    above = C.endurance_check(_amp("45000", "psi"), limit)
    assert above["status"] == "above_limit" and above["ratio"]["exact"] == "9/8"
    assert "no true endurance limit" in json.dumps(above)


def test_endurance_refusals():
    limit = {"value": "40", "unit": "ksi", "source": "s"}
    assert C.endurance_check(_amp("0", "psi"), limit)["error"] == "bad_stress"
    assert C.endurance_check(_amp("1", "psi"), {**limit, "value": "0"})["error"] == "bad_endurance_limit"
    assert C.endurance_check(_amp("1", "MPa"), limit)["error"] == "mixed_unit_systems"


def test_every_listed_error_code_is_reached():
    q = {"value": "1", "unit": "N", "ref": "E1"}
    area = {"value": "1", "unit": "mm^2", "ref": "E2"}
    sn = _power()
    calls = [C.axial_stress(None, area), C.axial_stress(q, None), C.bending_stress(None, area), C.bending_stress({**q, "unit": "N*mm"}, None),
             C.safety_factor(None, _amp("1")), C.safety_factor(_amp("1"), None), C.endurance_check(_amp("1"), None),
             C.axial_stress({**q, "unit": "x"}, area), C.axial_stress({**q, "unit": "lbf"}, area), C.basquin_life(_amp("1"), None),
             C.basquin_life(_amp("1"), {**sn, "form": "x"}), C.basquin_life(_amp("1"), {**sn, "curve": {}}),
             C.basquin_life(_amp("1"), {**sn, "band": {}}), C.basquin_life(_amp("1"), {**sn, "band": {"life_factor": "0"}}),
             C.basquin_life(_amp("1"), {**sn, "valid_cycles": []}), C.basquin_life(_amp("1/1000"), _power("1", "100")),
             C.miner_damage([], sn), C.miner_damage([None], sn), C.miner_damage([{"zz": 1}], sn), C.miner_damage([{}], sn),
             C.miner_damage([_block("1", 1, "MPa", name="a b")], sn), C.miner_damage([_block("1", 1, "MPa", ref="x")], sn),
             C.miner_damage([_block("1", -1, "MPa")], sn), C.basquin_life(_amp("0"), sn)]
    assert {c["error"] for c in calls} == set(C.ERRORS)


# ---------------------------------------------------------------- never raises

BAD = [None, True, 0, [], {}, set(), (), 1.5, "", "x", " ", "a\nb", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"a": []},
       {1: "x", "zz": 2}, Decimal("NaN"), float("nan"), float("inf"), Fraction(10 ** 5000), Fraction(1, 3 ** 20000), Fraction(1, 2),
       "E0", "1e999", "-5", "1/0", "nan", "inf", str(10 ** 399)]
F_SI = {"value": "10", "unit": "kN", "ref": "E1"}
A_SI = {"value": "100", "unit": "mm^2", "ref": "E2"}
M_SI = {"value": "2", "unit": "kN*m", "ref": "E3"}
Z_SI = {"value": "40", "unit": "cm^3", "ref": "E4"}
S_SI = {"value": "100", "unit": "MPa", "source": "synthetic"}
R_SI = {"value": "300", "unit": "MPa", "source": "synthetic"}
SN_CURVES = {"form": "power", "unit": "MPa", "source": "synthetic", "curve": {"coefficient": "1000000000000", "exponent": "3"},
             "band": {"lower": {"coefficient": "500000000000", "exponent": "3"}, "upper": {"coefficient": "2000000000000", "exponent": "3"}},
             "valid_cycles": ["1000", "10000000"]}
SN_FACTOR = {"form": "basquin", "unit": "MPa", "source": "synthetic", "curve": {"coefficient": "900", "exponent": "-0.09"},
             "band": {"life_factor": "3"}}
BLOCK = {"name": "b1", "stress": "100", "unit": "MPa", "cycles": "1000", "ref": "E5"}
VALID = {
    "axial_stress": (F_SI, A_SI),
    "bending_stress": (M_SI, Z_SI),
    "safety_factor": (S_SI, R_SI),
    "basquin_life": (S_SI, SN_FACTOR),
    "miner_damage": ([BLOCK, {**BLOCK, "name": "b2", "stress": "200"}], SN_CURVES),
    "endurance_check": (S_SI, R_SI),
}
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)


def _run(name, args):
    out = getattr(C, name)(*args)
    assert type(out) is dict and out["ok"] in (True, False)
    assert out["ok"] is True or out["error"] in C.ERRORS, out
    json.dumps(out)
    return out


def _refused(name, args):
    out = _run(name, args)
    return out["ok"] is False and isinstance(out["error"], str)


def _ok_here(field, bad):
    """True when `bad` is a valid value for `field`, so the call may succeed."""
    if field == "source":
        return type(bad) is str and bad in {"x", "E0", "1e999", "-5", "1/0", "nan", "inf", str(10 ** 399)}
    if field == "name":
        return type(bad) is str and bad in {"x", "E0", "1e999", "-5", "nan", "inf"}
    if field == "value":                  # a force or moment may be zero or negative
        return (type(bad) is int and bad == 0) or bad == "-5"
    if field == "exponent":               # b = -5 is a valid Basquin exponent
        return bad == "-5"
    if field == "cycles":
        return type(bad) is int and bad == 0
    return False


def test_public_functions_are_the_ones_fuzzed():
    assert PUBLIC == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert _run(name, args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            assert _refused(name, trial), (name, position, bad)


def _flat_dicts(value, path=()):
    """Every dict inside `value` (the value itself included), with the path of keys and list indexes that reaches it."""
    if isinstance(value, dict):
        yield path, value
        for k, v in value.items():
            yield from _flat_dicts(v, (*path, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _flat_dicts(v, (*path, i))


def _replace(value, path, new):
    """A copy of `value` with the item at `path` replaced by `new` (a missing marker deletes a dict key)."""
    if not path:
        return new
    head, rest = path[0], path[1:]
    if isinstance(value, dict):
        out = {k: v for k, v in value.items() if not (k == head and not rest and new is _MISSING)}
        if head in out:
            out[head] = _replace(value[head], rest, new)
        return out
    copy = list(value)
    copy[head] = _replace(value[head], rest, new)
    return copy


_MISSING = object()
OPTIONAL = {"valid_cycles"}
FREE_VALUE_FIELDS = {"axial_stress": {"value"}, "bending_stress": {"value"}, "safety_factor": {"value"}}


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_nested_field_is_a_refusal(name):
    """Every key of every dict at any depth (the sn curve, band and both band curves, every block, every quantity) and every list item
    (valid_cycles ends, each block) gets every bad value and is also removed."""
    for position, arg in enumerate(VALID[name]):
        for path, record in _flat_dicts(arg):
            for key in record:
                for bad in BAD:
                    trial = list(VALID[name])
                    trial[position] = _replace(arg, (*path, key), bad)
                    out = _run(name, trial)
                    free = key in FREE_VALUE_FIELDS.get(name, set()) and position == 0
                    if not (_ok_here(key, bad) and (key != "value" or free)):
                        assert out["ok"] is False and isinstance(out["error"], str), (name, position, path, key, bad)
                trial = list(VALID[name])
                trial[position] = _replace(arg, (*path, key), _MISSING)
                assert _run(name, trial)["ok"] is (key in OPTIONAL), (name, position, path, key, "missing")
            for odd in ({1: "x"}, {"zz": 1}, {(1, 2): 1, "a": 1}):
                trial = list(VALID[name])
                trial[position] = _replace(arg, path, {**record, **odd})
                assert _refused(name, trial), (name, position, path, odd)


@pytest.mark.parametrize("name", ["basquin_life", "miner_damage"])
def test_every_bad_value_in_every_list_item_is_a_refusal(name):
    for position, arg in enumerate(VALID[name]):
        lists = [(p, v) for p, v in _list_paths(arg)]
        for path, items in lists:
            for i in range(len(items)):
                for bad in BAD:
                    trial = list(VALID[name])
                    trial[position] = _replace(arg, (*path, i), bad)
                    assert _refused(name, trial), (name, position, path, i, bad)


def _list_paths(value, path=()):
    if isinstance(value, list):
        yield path, value
        for i, v in enumerate(value):
            yield from _list_paths(v, (*path, i))
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _list_paths(v, (*path, k))


def test_wording_never_names_a_cause():
    outputs = [json.dumps(_run(name, args)) for name, args in VALID.items()]
    outputs.append(json.dumps(C.miner_damage([_block("100", 2_000_000, "MPa")], _power())))
    for text in [*outputs, inspect.getsource(C)]:
        low = text.lower()
        for word in ("the cause was", "caused the", "failed because", "guilty", "negligent", "to blame", "unsafe"):
            assert word not in low, word
