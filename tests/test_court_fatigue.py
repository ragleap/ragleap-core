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
