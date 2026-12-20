"""Known-answer tests for core/court/diffusion.py.

Published: MIT OpenCourseWare 1.061 Transport Processes in the Environment (Heidi Nepf, fall 2008), Solutions 3, fetched 2026-12-20 from
https://ocw.mit.edu/courses/1-061-transport-processes-in-the-environment-fall-2008/resources/solutions3 (PDF c3371d76..._solutions3.pdf).
Answer 3.2 gives a cloud length 4 sigma = 4 sqrt(2 D t) = 266 m for D = 0.05 m^2/s and t = 44,232 s, and a hallway release (10 g over a
2 m by 3 m cross-section) smelled at x = 20 m about 1100 s later at 10 ug/l (read from a graph). Answer 3.1 gives D = 0.1 m^2/s from
M = 10 kg, C_max = 3e-5 kg/m^3 and t = 3600 s; D is rounded to one significant figure there, so the forward check is loose.
pi is checked against Machin's formula. Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import diffusion as D


def _iv(low, high, unit, source="case file item 1"):
    return {"low": low, "high": high, "unit": unit, "source": source}


def _f(text):
    return Fraction(Decimal(text))


def _arctan_inverse(x, places):
    total, term, k, sign = Fraction(0), Fraction(1, x), 1, 1
    while term > Fraction(1, 10 ** places):
        total += sign * term / k
        term, k, sign = term / (x * x), k + 2, -sign
    return total


def test_pi_bounds_hold_machins_formula():
    pi = 16 * _arctan_inverse(5, 80) - 4 * _arctan_inverse(239, 80)
    assert D.PI_LOW < pi < D.PI_HIGH and D.PI_HIGH - D.PI_LOW == Fraction(1, 10 ** 60)


@pytest.mark.parametrize("value", [Fraction(2), Fraction(1, 3), Fraction(10 ** 40 + 7), Fraction(1, 10 ** 30), Fraction(49, 4)])
def test_sqrt_interval_contains_the_root_synthetic(value):
    low, high = D._sqrt_interval(value)
    assert low * low <= value <= high * high and high - low <= high / 2 ** 70


def test_directed_rounding_goes_outward_synthetic():
    assert D._directed(Fraction(2, 3), "low") == "0.666666666666" and D._directed(Fraction(2, 3), "high") == "0.666666666667"
    assert D._directed(Fraction(-2, 3), "low") == "-0.666666666667" and D._directed(0, "high") == "0"


# ---------------------------------------------------------------- diffusion_length

def test_mit_hallway_cloud_length_is_266_m():
    r = D.diffusion_length(_iv("0.05", "0.05", "m^2/s", "MIT 1.061 Solutions 3, answer 3.2"), _iv(44232, 44232, "s"))
    assert r["ok"] and r["convention"] == "rms_1d" and r["formula"] == "L = sqrt(2 * D * t)"
    assert round(4 * _f(r["length"]["low"])) == 266 and round(4 * _f(r["length"]["high"])) == 266
    assert r["length_squared_m2"]["low"]["exact"] == "22116/5"


def test_length_bounds_contain_the_exact_square_root():
    r = D.diffusion_length(_iv("1e-9", "2e-9", "m^2/s"), _iv(1, 3, "h"))
    low, high = _f(r["length"]["low"]), _f(r["length"]["high"])
    assert low ** 2 <= 2 * Fraction(1, 10 ** 9) * 3600 and high ** 2 >= 2 * Fraction(2, 10 ** 9) * 3 * 3600
    assert high - low < Fraction(1, 100)


@pytest.mark.parametrize("convention,factor", list(D.CONVENTIONS.items()))
def test_each_convention_uses_its_factor_synthetic(convention, factor):
    r = D.diffusion_length(_iv(1, 1, "cm^2/s"), _iv(100, 100, "s"), convention)
    assert r["length_squared_m2"]["low"]["exact"] == str(Fraction(factor * 100, 10 ** 4))
    assert convention in D.CONVENTION_TEXT and r["meaning"] == D.CONVENTION_TEXT[convention]


def test_units_convert_exactly_synthetic():
    a = D.diffusion_length(_iv(1, 1, "mm^2/s"), _iv(1, 1, "min"))
    b = D.diffusion_length(_iv("0.000001", "0.000001", "m^2/s"), _iv(60, 60, "s"))
    assert a["length"] == b["length"] and a["length_squared_m2"] == b["length_squared_m2"]


def test_a_perfect_square_prints_exactly_synthetic():
    r = D.diffusion_length(_iv(4, 4, "m^2/s"), _iv(2, 2, "s"))
    assert r["length"] == {"low": "4", "high": "4", "unit": "m"}


@pytest.mark.parametrize("args,code", [
    ((_iv(1, 1, "m^2/s"), _iv(1, 1, "s"), "rms_4d"), "bad_convention"),
    ((_iv(1, 1, "m2/s"), _iv(1, 1, "s")), "bad_unit"),
    ((_iv(1, 1, "m^2/s"), _iv(1, 1, "m")), "bad_unit"),
    ((_iv(0, 1, "m^2/s"), _iv(1, 1, "s")), "not_positive"),
    ((_iv(1, 1, "m^2/s"), _iv(-1, 1, "s")), "not_positive"),
    ((_iv(2, 1, "m^2/s"), _iv(1, 1, "s")), "bad_bounds"),
    ((_iv(1, 1, "m^2/s", ""), _iv(1, 1, "s")), "bad_source"),
    (("x", _iv(1, 1, "s")), "bad_interval"),
])
def test_diffusion_length_refusals(args, code):
    assert D.diffusion_length(*args)["error"] == code

