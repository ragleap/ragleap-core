"""Known-answer tests for core/court/motion_models.py.

Published cases (each page was read on 2026-12-19):
- OpenStax University Physics Volume 1, section 3.5, Example 3.14: a ball thrown down at 4.9 m/s from a 98 m building lands after 4.0 s at
  44.1 m/s. Example 3.15: a ball hit straight up and caught 5.0 s later at the same height left at 24.5 m/s, rose 30.6 m and is caught at
  24.5 m/s. https://openstax.org/books/university-physics-volume-1/pages/3-5-free-fall
- OpenStax University Physics Volume 1, section 4.3, Example 4.7: a shell with v0y = 67.6 m/s and vx = 18.1 m/s reaches 233 m after 6.90 s,
  125 m downrange. Example 4.8: a ball with vx = v0y = 21.2 m/s lands 10.0 m above its launch after 3.79 s at 26.5 m/s.
  https://openstax.org/books/university-physics-volume-1/pages/4-3-projectile-motion
- OpenStax College Physics 2e, section 31.5, Example 31.4: 92% of the carbon-14 left, half-life 5730 y, age 690 y.
  https://openstax.org/books/college-physics-2e/pages/31-5-half-life-and-activity
- NNDC NuDat 3: carbon-14 half-life 5700 y, uncertainty 30 y.
OpenStax uses g = 9.8 or 9.80 m/s^2 and this module uses standard gravity 9.80665 m/s^2, so the answers are compared at the printed
significant figures. Example 4.7 prints 6.90 s with g = 9.80; with 9.80665 the time is 6.893 s, so that test rescales by 9.80665 / 9.80.
Example 4.8 prints 3.79 s with g = 9.8 (3.788 s); with 9.80665 it is 3.785 s, so that test allows 0.006 s.

Model identities (derived from the model equations, not quoted from a source): with zero drag the stepped flight equals the closed form;
linear drag has the closed form y(t) = (vy + g/k)(1 - e^(-kt))/k - g t/k; in SIR, I' = 0 where S = gamma / beta, and I + S - (gamma / beta) ln S
is conserved, so the peak is 1 - (gamma / beta)(1 + ln(beta S0 / gamma)). Tests marked "synthetic" use hand-made inputs.
"""
from decimal import Decimal
from fractions import Fraction
from itertools import product

import pytest

from core.court import motion_models as M

G = Fraction(980665, 100000)


def _iv(low, high, unit=None, source="case file item 1", **more):
    item = {"low": low, "high": high, "source": source, **more}
    return {**item, "unit": unit} if unit else item


def _f(text):
    return Fraction(text)


def _d(result):
    return Fraction(result["exact"])


# ---------------------------------------------------------------- free fall and projectile, published

def test_openstax_3_14_ball_thrown_down_from_98_m():
    r = M.free_fall(_iv(98, 98, "m", "OpenStax UP1 Example 3.14"), _iv("-4.9", "-4.9", "m/s"))
    assert round(_f(r["time_s"]["low"]), 1) == _f("4.0") and round(_f(r["impact_speed_m_s"]["high"]), 1) == _f("44.1")
    assert r["reading"].startswith("Under these assumptions the calculation gives a fall time between")
    assert r["reference"]["name"] == "standard-gravity"


def test_openstax_3_15_baseball_straight_up():
    r = M.free_fall(_iv(0, 0, "m"), _iv("24.5", "24.5", "m/s", "OpenStax UP1 Example 3.15"))
    assert round(_f(r["time_s"]["low"]), 1) == 5 and round(_f(r["time_s"]["high"]), 1) == 5
    assert round(_d(r["apex_above_launch_m"]["low"]), 1) == _f("30.6") and _d(r["apex_time_s"]["low"]) == _f("24.5") / G
    assert r["impact_speed_m_s"] == {"low": "24.5", "high": "24.5"}


def test_openstax_4_7_fireworks_apex():
    r = M.projectile(_iv("18.1", "18.1", "m/s"), _iv("67.6", "67.6", "m/s", "OpenStax UP1 Example 4.7"), _iv(0, 0, "m"))
    apex_time = _d(r["apex_time_s"]["low"])
    assert round(_d(r["apex_above_launch_m"]["low"])) == 233 and apex_time == _f("67.6") / G
    assert round(apex_time * G / _f("9.80"), 2) == _f("6.90") and round(_f("18.1") * apex_time) == 125


def test_openstax_4_8_tennis_ball_lands_10_m_higher():
    r = M.projectile(_iv("21.2", "21.2", "m/s"), _iv("21.2", "21.2", "m/s", "OpenStax UP1 Example 4.8"), _iv(-10, -10, "m"))
    assert abs(_f(r["time_s"]["low"]) - _f("3.79")) < _f("0.006") and round(_f(r["impact_speed_m_s"]["low"]), 1) == _f("26.5")


# ---------------------------------------------------------------- free fall and projectile, synthetic

def test_projectile_bounds_contain_every_corner_and_the_zero_crossing_synthetic():
    r = M.projectile(_iv(1, 2, "m/s"), _iv(-2, 3, "m/s"), _iv(5, 10, "m"))
    t_lo, t_hi = _f(r["time_s"]["low"]), _f(r["time_s"]["high"])
    v_lo, v_hi = _f(r["impact_speed_m_s"]["low"]), _f(r["impact_speed_m_s"]["high"])
    for vx, vy, h in product((1, 2), (-2, 0, 3), (5, 10)):
        d = vy * vy + 2 * G * h
        assert (t_lo * G - vy) ** 2 <= d <= (t_hi * G - vy) ** 2
        assert v_lo ** 2 <= vx * vx + d <= v_hi ** 2
    assert _d(r["impact_speed_squared_m2_s2"]["low"]) == 1 + 2 * G * 5
    assert _d(r["apex_above_launch_m"]["low"]) == 0 and _d(r["apex_above_launch_m"]["high"]) == Fraction(9) / (2 * G)


def test_units_convert_exactly_synthetic():
    metres = M.projectile(_iv(10, 10, "m/s"), _iv(5, 5, "m/s"), _iv(2, 2, "m"))
    other = M.projectile(_iv(36, 36, "km/h"), _iv(18, 18, "km/h"), _iv(200, 200, "cm"))
    assert {k: metres[k] for k in ("time_s", "range_m", "impact_speed_m_s")} == {k: other[k] for k in ("time_s", "range_m", "impact_speed_m_s")}


@pytest.mark.parametrize("args,code", [
    ((_iv(1, 1, "m/s"), _iv(-1, 1, "m/s"), _iv(0, 0, "m")), "never_lands"),
    ((_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(-10, -10, "m")), "never_lands"),
    ((_iv(-1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m")), "bad_direction"),
    ((_iv(1, 1, "kg"), _iv(1, 1, "m/s"), _iv(1, 1, "m")), "bad_unit"),
    ((_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "s")), "bad_unit"),
    ((_iv(2, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m")), "bad_bounds"),
    ((_iv(1, 1, "m/s", " "), _iv(1, 1, "m/s"), _iv(1, 1, "m")), "bad_source"),
    ((_iv(Fraction(2 ** 6000), Fraction(2 ** 6000), "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m")), "bounds_too_large"),
    (("x", _iv(1, 1, "m/s"), _iv(1, 1, "m")), "bad_interval"),
    ((_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m"), "standard-gravity", "2"), "bad_reference_table"),
])
def test_projectile_refusals(args, code):
    assert M.projectile(*args)["error"] == code


# ---------------------------------------------------------------- never raises

BAD = [None, True, [], {}, set(), 1.5, "x", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"low": [], "high": {}, "source": None},
       {"low": 2, "high": 1, "source": "s", "unit": [], "per": {}}, {"table": [], "version": {}, "coverage": set()}, Decimal("NaN"),
       float("nan")]
VALID = {
    "free_fall": (_iv(10, 10, "m"), _iv(0, 0, "m/s"), "standard-gravity", "1"),
    "projectile": (_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m"), "standard-gravity", "1"),
}
PUBLIC = sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(M, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            out = getattr(M, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_interval_field_never_raises(name):
    args = VALID[name]
    for position, item in enumerate(args):
        if type(item) is not dict:
            continue
        for key in ("low", "high", "source", "unit", "per"):
            for bad in BAD:
                trial = list(args)
                trial[position] = {**item, key: bad}
                out = getattr(M, name)(*trial)
                assert type(out) is dict and out["ok"] in (True, False), (name, position, key, bad)
                if key in ("low", "high"):
                    assert out["ok"] is False, (name, position, key, bad)

