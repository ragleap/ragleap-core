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
import pathlib
import re
from decimal import Decimal, localcontext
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


# ---------------------------------------------------------------- drag

def _drag(k=("0.01", "0.01"), model="quadratic", vx=("21.2", "21.2"), vy=("21.2", "21.2"), h=(0, 0), **more):
    return M.projectile_with_drag(_iv(*vx, "m/s"), _iv(*vy, "m/s"), _iv(*h, "m"), _iv(*k, M.DRAG_UNITS.get(model, "1/m")), model, **more)


@pytest.mark.parametrize("model", M.DRAG_MODELS)
def test_zero_drag_matches_the_closed_form(model):
    r = _drag(k=(0, 0), model=model, h=(3, 3))
    vacuum = M.projectile(_iv("21.2", "21.2", "m/s"), _iv("21.2", "21.2", "m/s"), _iv(3, 3, "m"))
    t = _d(r["time_s"]["low"])
    assert abs(t - _f(vacuum["time_s"]["low"])) < Fraction(1, 10 ** 5)
    assert abs(_d(r["range_m"]["low"]) - _f(vacuum["range_m"]["low"])) < Fraction(1, 10 ** 5)


def _linear_landing(vy, k):
    with localcontext() as ctx:
        ctx.prec = 50
        g, vy, k = Decimal(980665) / 100000, Decimal(vy), Decimal(k)
        lo, hi = Decimal(1), Decimal(10)
        for _ in range(200):
            mid = (lo + hi) / 2
            y = (vy + g / k) * (1 - (-k * mid).exp()) / k - g * mid / k
            lo, hi = (mid, hi) if y > 0 else (lo, mid)
        return Fraction(lo)


def test_linear_drag_matches_its_closed_form_within_the_estimate():
    r = _drag(k=("0.1", "0.1"), model="linear")
    exact = _linear_landing("21.2", "0.1")
    t = _d(r["time_s"]["low"])
    assert abs(t - exact) < Fraction(1, 10 ** 6) and _d(r["error_estimate"]) < Fraction(1, 10 ** 5)
    assert _d(r["landing_time_error_estimate_s"]) < Fraction(1, 10 ** 6) and abs(_d(r["landing_residual_m"])) < Fraction(1, 10 ** 6)
    assert t < 2 * _f("21.2") / G and _d(r["step_s"]["low"]) > 0


def test_quadratic_drag_shortens_flight_and_reports_corners_synthetic():
    r = _drag(k=("0.005", "0.01"), vx=("20", "22"), h=(0, 2), chunks=10)
    assert len(r["corners"]) == 8 and _d(r["time_s"]["low"]) < _d(r["time_s"]["high"])
    assert _d(r["range_m"]["high"]) < _f("22") * _f("21.2") * 2 / G + 3
    assert any("need not bound" in n for n in r["notes"]) and r["reading"].startswith("Under these assumptions")


def test_drag_from_a_height_can_take_longer_than_vacuum_synthetic():
    r = M.projectile_with_drag(_iv(0, 0, "m/s"), _iv(0, 0, "m/s"), _iv(100, 100, "m"), _iv("0.05", "0.05", "1/m"))
    assert r["ok"] and _d(r["time_s"]["low"]) ** 2 > 200 / G


@pytest.mark.parametrize("kwargs,code", [
    ({"k": ("-1", "1")}, "bad_drag"), ({"h": (-1, 0)}, "landing_above_launch"), ({"vy": ("-1", "1")}, "never_lands"),
    ({"model": "cubic"}, "bad_method"), ({"chunks": 3}, "bad_steps"), ({"steps": 0}, "bad_steps"), ({"k": ("0.01", "0.02"), "vx": (1, 2), "vy": (1, 2), "h": (0, 1), "steps": M.MAX_CHUNK_STEPS}, "too_big"),
    ({"k": ("1", "1"), "vx": (0, 0), "vy": (30, 30), "chunks": 4, "steps": 50}, "chunk_too_long"), ({"table": "nope"}, "bad_reference_table"),
])
def test_drag_refusals(kwargs, code):
    assert _drag(**kwargs)["error"] == code


def test_drag_unit_must_match_the_model():
    r = M.projectile_with_drag(_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m"), _iv("0.1", "0.1", "1/m"), "linear")
    assert r["error"] == "bad_unit"


def test_never_landing_within_the_chunk_limit_is_refused_synthetic():
    r = M.projectile_with_drag(_iv(0, 0, "m/s"), _iv(0, 0, "m/s"), _iv(1000, 1000, "m"), _iv(2, 2, "1/s"), "linear", chunks=4, steps=50)
    assert r["error"] == "not_landed"


def test_unstable_stepping_is_refused_not_raised_synthetic():
    r = M.projectile_with_drag(_iv(0, 0, "m/s"), _iv(0, 0, "m/s"), _iv(10 ** 6, 10 ** 6, "m"), _iv(10 ** 9, 10 ** 9, "1/s"), "linear", chunks=4, steps=1)
    assert r == {"ok": False, "error": "function_failed", "reason": "too_large"}


def test_a_root_that_cannot_be_bracketed_is_not_converged_synthetic():
    def func(t, s):
        return [Fraction(1)]
    found = (Fraction(0), [Fraction(1)], Fraction(1), [Fraction(2)], Fraction(0))
    assert M._crossing(func, found, 0, Fraction(5), 2) == (None, {"ok": False, "error": "not_converged"})


def test_tiny_fall_lower_bound_is_clamped_at_zero_synthetic():
    r = M.free_fall(_iv("1e-30", "1e-30", "m"), _iv(-1, -1, "m/s"))
    assert r["time_s"]["low"] == "0" and _f(r["time_s"]["high"]) > 0


def test_assumptions_are_copies_synthetic():
    first = M.free_fall(_iv(10, 10, "m"), _iv(0, 0, "m/s"))
    first["assumptions"].append("changed")
    assert "changed" not in M.free_fall(_iv(10, 10, "m"), _iv(0, 0, "m/s"))["assumptions"]
    assert "changed" not in M.projectile(_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m"))["assumptions"]


# ---------------------------------------------------------------- decay

def test_openstax_31_4_shroud_of_turin():
    r = M.decay_time(_iv("0.92", "0.92", source="OpenStax CP2e Example 31.4"), _iv(5730, 5730, "y", "OpenStax CP2e section 31.5"))
    assert round(_f(r["elapsed"]["low"]), -1) == 690 and r["elapsed"]["unit"] == "y"
    assert _f(r["elapsed"]["low"]) <= _f("689.28596") <= _f(r["elapsed"]["high"])
    assert any("not a calibrated date" in n for n in r["notes"])


def test_decay_with_the_pinned_nndc_half_life():
    r = M.decay_time(_iv("0.92", "0.92"), {"table": "carbon-14-half-life", "version": "1", "coverage": 2})
    assert r["inputs"]["half_life"]["low"] == "5640" and r["inputs"]["half_life"]["high"] == "5760"
    assert r["reference"]["source"].startswith("https://www.nndc.bnl.gov/")
    assert _f(r["elapsed"]["low"]) < 680 and _f(r["elapsed"]["high"]) > 690


def test_decay_half_remaining_is_one_half_life_synthetic():
    assert M.decay_time(_iv("1/2", "1/2"), _iv(8, 8, "day"))["elapsed"] == {"low": "7.999999", "high": "8.000001", "unit": "day"}


def test_decay_with_nothing_lost_starts_at_zero_synthetic():
    assert M.decay_time(_iv("1/2", "1"), _iv(10, 10, "h"))["elapsed"]["low"] == "0"


def test_decay_bounds_contain_every_corner_synthetic():
    r = M.decay_time(_iv("0.3", "0.4"), _iv("12.3", "12.4", "y"))
    for f, t in product(("0.3", "0.4"), ("12.3", "12.4")):
        with localcontext() as ctx:
            ctx.prec = 40
            value = Decimal(t) * (1 / Decimal(f)).ln() / Decimal(2).ln()
        assert _f(r["elapsed"]["low"]) <= Fraction(value) <= _f(r["elapsed"]["high"])


@pytest.mark.parametrize("fraction,half_life,code", [
    (_iv(0, "0.5"), _iv(1, 1, "y"), "bad_fraction"), (_iv("0.5", "1.1"), _iv(1, 1, "y"), "bad_fraction"),
    (_iv("0.5", "0.5"), _iv(0, 1, "y"), "not_positive"), (_iv("0.5", "0.5"), _iv(1, 1, "m"), "bad_unit"),
    (_iv("0.5", "0.5"), {"table": "carbon-14-half-life", "version": "1", "coverage": 4}, "bad_coverage"),
    (_iv("0.5", "0.5"), {"table": "carbon-14-half-life", "version": "2", "coverage": 1}, "bad_reference_table"),
    (_iv("0.5", "0.5"), {"table": "standard-gravity", "version": "1", "coverage": 1}, "bad_reference_table"),
])
def test_decay_refusals(fraction, half_life, code):
    assert M.decay_time(fraction, half_life)["error"] == code


# ---------------------------------------------------------------- SIR

def _sir(beta=("0.5", "0.5"), gamma=("0.1", "0.1"), infected=("0.001", "0.001"), window=100, per="day", **more):
    return M.sir_epidemic(_iv(*beta, per=per), _iv(*gamma, per=per), _iv(*infected), window, **more)


def test_sir_peak_is_where_s_equals_gamma_over_beta():
    r = _sir()
    corner = r["corners"][0]
    assert abs(_d(corner["susceptible_at_peak"]) - Fraction(1, 5)) < Fraction(1, 10 ** 6) and _d(r["peak_time_error_estimate"]) < Fraction(1, 10 ** 3)
    assert abs(_d(r["peak_infected_fraction"]["low"]) - _d(r["closed_form_peak"]["low"])) < 2 * _d(r["error_estimate"]) + Fraction(1, 10 ** 6)
    assert r["basic_reproduction_number"]["low"]["exact"] == "5" and r["peak_time"]["unit"] == "day"
    assert 15 < _d(r["peak_time"]["low"]) < 30


def test_sir_closed_form_peak_value():
    s0 = 1 - Fraction("0.001")
    with localcontext() as ctx:
        ctx.prec = 40
        expected = 1 - Decimal("0.2") * (1 + (Decimal(5) * Decimal("0.999")).ln())
    assert abs(_d(_sir()["closed_form_peak"]["low"]) - Fraction(expected)) < Fraction(1, 10 ** 30) and s0 * 5 > 1


def test_sir_over_intervals_reports_eight_corners_and_says_it_is_a_sketch_synthetic():
    r = _sir(beta=("0.4", "0.6"), gamma=("0.1", "0.12"), infected=("0.001", "0.002"))
    assert len(r["corners"]) == 8 and _d(r["peak_time"]["low"]) < _d(r["peak_time"]["high"])
    assert any("not a claim about any real outbreak" in n for n in r["notes"])
    assert r["reading"].startswith("Under these assumptions the model sketch gives")


def test_sir_without_growth_peaks_at_the_start_synthetic():
    r = _sir(beta=("0.1", "0.1"), gamma=("0.2", "0.2"))
    assert r["peak_time"]["low"]["exact"] == "0" and r["peak_infected_fraction"]["low"]["exact"] == "1/1000"


@pytest.mark.parametrize("kwargs,code", [
    ({"window": 5}, "peak_after_window"), ({"window": 0}, "bad_window"), ({"window": 1.5}, "bad_window"),
    ({"infected": ("0", "0.1")}, "bad_fraction"), ({"infected": ("0.1", "1")}, "bad_fraction"), ({"beta": ("0", "1")}, "not_positive"),
    ({"per": "m"}, "bad_unit"), ({"chunks": 1}, "bad_steps"), ({"beta": ("0.4", "0.5"), "gamma": ("0.1", "0.2"), "infected": ("0.01", "0.02"), "steps": M.MAX_CHUNK_STEPS, "chunks": M.MAX_CHUNKS}, "too_big"),
])
def test_sir_refusals(kwargs, code):
    assert _sir(**kwargs)["error"] == code


def test_sir_rates_must_share_a_time_unit():
    r = M.sir_epidemic(_iv("0.5", "0.5", per="day"), _iv("0.1", "0.1", per="h"), _iv("0.01", "0.01"), 100)
    assert r["error"] == "unit_mismatch"


def test_sir_blow_up_is_refused_not_raised_synthetic():
    r = _sir(beta=(10 ** 70, 10 ** 70), chunks=2, steps=1)
    assert r == {"ok": False, "error": "function_failed", "reason": "too_large"}


# ---------------------------------------------------------------- never raises

BAD = [None, True, [], {}, set(), 1.5, "x", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"low": [], "high": {}, "source": None},
       {"low": 2, "high": 1, "source": "s", "unit": [], "per": {}}, {"table": [], "version": {}, "coverage": set()}, Decimal("NaN"),
       float("nan")]
VALID = {
    "free_fall": (_iv(10, 10, "m"), _iv(0, 0, "m/s"), "standard-gravity", "1"),
    "projectile": (_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m"), "standard-gravity", "1"),
    "projectile_with_drag": (_iv(1, 1, "m/s"), _iv(1, 1, "m/s"), _iv(1, 1, "m"), _iv("0.1", "0.1", "1/m"), "quadratic", 4, 2, "standard-gravity", "1"),
    "decay_time": (_iv("0.5", "0.5"), _iv(10, 10, "y")),
    "sir_epidemic": (_iv("0.5", "0.5", per="day"), _iv("0.1", "0.1", per="day"), _iv("0.01", "0.01"), 100, 10, 2),
}
PUBLIC = sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(M, name)(*args)["ok"] is True, name
    assert M.decay_time(VALID["decay_time"][0], {"table": "carbon-14-half-life", "version": "1", "coverage": 1})["ok"]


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


def test_every_bad_value_in_every_table_field_is_a_refusal():
    good = {"table": "carbon-14-half-life", "version": "1", "coverage": 1}
    for key in good:
        for bad in BAD:
            out = M.decay_time(VALID["decay_time"][0], {**good, key: bad})
            assert type(out) is dict and out["ok"] is False, (key, bad)


LARGE = [10 ** 61, -10 ** 61, Fraction(1, 3 ** 3100), Fraction(3 ** 3100 + 1, 3 ** 3100), Fraction(-1, 3 ** 3100)]
DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-motion-models.md").read_text()
DOCUMENTED = set(re.findall(r"`([a-z0-9_]+)`", DOC.split("## Error codes", 1)[1]))


@pytest.mark.parametrize("name", PUBLIC)
def test_large_values_that_pass_the_interval_check_give_documented_codes(name):
    args = VALID[name]
    for position, item in enumerate(args):
        for big in LARGE:
            trials = [{**item, "low": big, "high": big}, {**item, "high": big}] if type(item) is dict else [big]
            for value in trials:
                trial = list(args)
                trial[position] = value
                out = getattr(M, name)(*trial)
                assert type(out) is dict and (out["ok"] is True or out["error"] in DOCUMENTED), (name, position, value, out)
