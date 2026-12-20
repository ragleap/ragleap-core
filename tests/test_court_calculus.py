"""Known-answer tests for core/court/calculus.py.

Published: Simpson's rule is exact for cubics and one RK4 step on y' = y equals the Taylor polynomial 1 + h + h^2/2 + h^3/6 + h^4/24 (standard
numerical analysis texts); the integrals of x^2, x^3, 1/x (ln 2), 4 / (1 + x^2) (pi) and e^x (e - 1); the RK4 example in Burden and Faires,
Numerical Analysis (y' = y - t^2 + 1, y(0) = 0.5, h = 0.2, 5.3053630 at t = 2; the exact 5.3054720 is 9 - e^2 / 2 from the closed form
(t + 1)^2 - e^t / 2; the RK4 figure is quoted from the book's table from memory, not checked against a copy); the free-fall formula.
The skid-mark inputs (mu_k = 0.50, 65 m skid marks, a 1500 kg car) are Knight, Physics for Scientists and Engineers: A Strategic Approach,
2nd edition, chapter 6, problem 21; the printed answer was not available, so the expected speed is computed from v = sqrt(2 mu g d) here.
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import product

import pytest

from core.court import calculus as C

PI = Fraction("3.14159265358979323846264338327950288")
LN2 = Fraction("0.69314718055994530941723212145817656")
E = Fraction("2.71828182845904523536028747135266250")


def _exp(x):
    with localcontext() as ctx:
        ctx.prec = 50
        return (Decimal(x.numerator) / Decimal(x.denominator)).exp()


def _value(result):
    return Fraction(result["exact"])


def _iv(low, high, source="case file item 1", **more):
    return {"low": low, "high": high, "source": source, **more}


# ---------------------------------------------------------------- integrate

@pytest.mark.parametrize("method", C.INTEGRATION_METHODS)
def test_simpson_is_exact_for_cubics(method):
    assert _value(C.integrate(lambda x: x * x, 0, 1, method=method)["value"]) == Fraction(1, 3)
    assert _value(C.integrate(lambda x: x ** 3, 0, 2, method=method)["value"]) == 4


def test_adaptive_integral_of_one_over_x_is_ln_2_within_the_tolerance():
    r = C.integrate(lambda x: 1 / x, 1, 2, tolerance="1e-10")
    assert r["ok"] and abs(_value(r["value"]) - LN2) < Fraction(1, 10 ** 10)
    assert _value(r["error_estimate"]) < Fraction(1, 10 ** 10) and r["evaluations"] > 3
    assert _value(r["smallest_step"]) <= _value(r["largest_step"])


def test_integral_of_four_over_one_plus_x_squared_is_pi():
    r = C.integrate(lambda x: 4 / (1 + x * x), 0, 1, tolerance="1e-12")
    assert abs(_value(r["value"]) - PI) < Fraction(1, 10 ** 11)


def test_composite_simpson_reports_step_and_estimate():
    r = C.integrate(lambda x: 4 / (1 + x * x), 0, 1, method="simpson", intervals=64)
    assert _value(r["smallest_step"]) == Fraction(1, 64) and r["evaluations"] == 65
    error = abs(_value(r["value"]) - PI)
    assert error < Fraction(1, 10 ** 8) and _value(r["error_estimate"]) < Fraction(1, 10 ** 7)


def test_callable_may_return_decimal_e_to_the_x():
    r = C.integrate(_exp, 0, 1, tolerance="1e-12")
    assert abs(_value(r["value"]) - (E - 1)) < Fraction(1, 10 ** 11)


def test_a_jump_does_not_converge_synthetic():
    r = C.integrate(lambda x: 0 if x < Fraction(1, 3) else 1, 0, 1, tolerance="1e-30")
    assert r == {"ok": False, "error": "not_converged"}


@pytest.mark.parametrize("args,code", [((0, 0), "bad_limits"), ((1, 0), "bad_limits"), (("0", "1", "trapezoid"), "bad_method"),
                                       (("0", "1", "simpson", "0"), "bad_tolerance"), (("0", "1", "simpson", "1e-6", 6), "bad_intervals")])
def test_integrate_refusals(args, code):
    assert C.integrate(lambda x: x, *args)["error"] == code


# ---------------------------------------------------------------- find_root

def test_bisection_brackets_the_square_root_of_two_exactly():
    r = C.find_root(lambda x: x * x - 2, 1, 2, tolerance="1e-9")
    low, high = _value(r["low"]), _value(r["high"])
    assert r["ok"] and not r["exact_root"] and low * low < 2 < high * high and high - low <= Fraction(1, 10 ** 9)
    assert r["iterations"] == 30 and r["evaluations"] == 32


def test_bisection_finds_an_exact_root_synthetic():
    r = C.find_root(lambda x: 2 * x - 1, 0, 1)
    assert r["exact_root"] and r["low"] == r["high"] == {"exact": "1/2", "decimal": "0.5"}
    assert C.find_root(lambda x: x, 0, 1)["exact_root"]


@pytest.mark.parametrize("args,code", [((lambda x: x * x + 1, 0, 1), "no_sign_change"), ((lambda x: x, 1, 0), "bad_bracket"),
                                       ((lambda x: x, -1, 2, Fraction(1, 10 ** 70)), "too_big"), ((lambda x: x, -1, 1, "-1"), "bad_tolerance")])
def test_find_root_refusals(args, code):
    assert C.find_root(*args)["error"] == code


# ---------------------------------------------------------------- solve_ode

def test_one_rk4_step_on_y_equals_y_is_the_fourth_order_taylor_polynomial():
    r = C.solve_ode(lambda t, y: y, 0, 1, 1, steps=1)
    assert abs(_value(r["value"]) - Fraction(65, 24)) <= Fraction(1, 10 ** C.PLACES)


def test_burden_faires_table_5_8():
    r = C.solve_ode(lambda t, y: y - t * t + 1, 0, "0.5", 2, steps=10)
    value = _value(r["value"])
    assert round(value, 7) == Fraction("5.3053630")
    true_error = Fraction("5.3054720") - value
    assert true_error / 2 < _value(r["error_estimate"]) < true_error * 2
    assert _value(r["smallest_step"]) == Fraction(1, 5) and r["steps"] == 10


def test_rk4_reaches_e():
    r = C.solve_ode(lambda t, y: y, 0, 1, 1, steps=100)
    assert abs(_value(r["value"]) - E) < Fraction(1, 10 ** 9)


def test_step_doubling_meets_its_tolerance_and_reports_steps():
    r = C.solve_ode(lambda t, y: y, 0, 1, 1, method="rk4_doubling", steps=4, tolerance="1e-9")
    assert r["ok"] and abs(_value(r["value"]) - E) < Fraction(1, 10 ** 8)
    assert r["steps"] >= 4 and r["rejected_steps"] >= 0 and _value(r["smallest_step"]) <= _value(r["largest_step"])


def test_free_fall_system_is_exact_for_a_quadratic_path():
    g = Fraction(980665, 100000)
    r = C.solve_ode(lambda t, s: [s[1], -g], 0, [0, 20], 2, steps=1)
    height, speed = (_value(v) for v in r["value"])
    assert height == 20 * 2 - g * 2 * 2 / 2 and speed == 20 - 2 * g


def test_cubic_decay_matches_its_closed_form_synthetic():
    for method in C.ODE_METHODS:
        r = C.solve_ode(lambda t, y: -y ** 3, 0, 1, 1, method=method)
        value = _value(r["value"])
        assert r["ok"] and abs(value * value * 3 - 1) < Fraction(1, 10 ** 8), method


def test_high_powers_stay_bounded_synthetic():
    assert C.solve_ode(lambda t, y: y ** 5 / 10, 0, "0.5", 1)["ok"]


def test_blow_up_is_refused_not_raised_synthetic():
    assert C.solve_ode(lambda t, y: y * y, 0, 1, 2, steps=100) == {"ok": False, "error": "function_failed", "reason": "too_large"}


def test_tiny_decimal_values_are_kept_exactly():
    r = C.sensitivity(lambda x: Decimal("1e-500"), {"x": 1})
    assert r["ok"] and Fraction(r["base_output"]["exact"]) == Fraction(1, 10 ** 500)


def test_wrong_shape_is_a_refusal():
    r = C.solve_ode(lambda t, s: [s[0]], 0, [1, 2], 1, steps=2)
    assert r == {"ok": False, "error": "function_failed", "reason": "wrong_shape"}


# ---------------------------------------------------------------- sensitivity

def test_sensitivity_of_a_product_synthetic():
    r = C.sensitivity(lambda x, y: x * y, {"x": 2, "y": "3"})
    assert _value(r["output_low"]) == Fraction(57, 10) and _value(r["output_high"]) == Fraction(63, 10)
    assert [row["up"]["change_percent"]["exact"] for row in r["rows"]] == ["5", "5"] and r["evaluations"] == 5


def test_sensitivity_of_skid_speed_squared_is_five_percent_per_input():
    r = C.sensitivity(lambda mu, d: 2 * mu * Fraction(980665, 100000) * d, {"mu": "0.7", "d": 30}, percent=5)
    assert all(row["down"]["change_percent"]["exact"] == "-5" for row in r["rows"])


def test_sensitivity_with_a_zero_base_says_undefined():
    r = C.sensitivity(lambda x: x, {"x": 0})
    assert r["rows"][0]["up"]["change_percent"].startswith("undefined")


# ---------------------------------------------------------------- skid_speed

def test_skid_speed_textbook_inputs():
    r = C.skid_speed(_iv("0.50", "0.50", "Knight 2nd ed. ch. 6 problem 21"), _iv(65, 65, unit="m"))
    low, high = Fraction(r["speed_m_s"]["low"]), Fraction(r["speed_m_s"]["high"])
    assert low <= Fraction("25.24742") <= high and high - low <= Fraction(1, 10 ** 6) and abs(low - 25) < 1
    assert r["reading"].startswith("Under these assumptions the calculation gives a speed between")
    assert r["reference"]["name"] == "standard-gravity" and "cause" in C.NOTE_WORDING


def test_skid_speed_bounds_contain_the_exact_values():
    r = C.skid_speed(_iv("0.6", "0.8"), _iv("20", "25", unit="m"))
    g = Fraction(980665, 100000)
    v2_lo, v2_hi = 2 * Fraction("0.6") * g * 20, 2 * Fraction("0.8") * g * 25
    assert Fraction(r["speed_m_s"]["low"]) ** 2 <= v2_lo and Fraction(r["speed_m_s"]["high"]) ** 2 >= v2_hi
    kmh = Fraction(18, 5) ** 2
    assert Fraction(r["speed_km_h"]["low"]) ** 2 <= v2_lo * kmh and Fraction(r["speed_km_h"]["high"]) ** 2 >= v2_hi * kmh


def test_skid_speed_units_convert_exactly():
    metres = C.skid_speed(_iv("0.7", "0.7"), _iv(30, 30, unit="m"))
    centimetres = C.skid_speed(_iv("0.7", "0.7"), _iv(3000, 3000, unit="cm"))
    assert metres["speed_m_s"] == centimetres["speed_m_s"]


@pytest.mark.parametrize("friction,distance,code", [
    (_iv("0.7", "0.7"), _iv(30, 30, unit="kg"), "bad_unit"),
    (_iv("0", "0.7"), _iv(30, 30, unit="m"), "not_positive"),
    (_iv("0.8", "0.7"), _iv(30, 30, unit="m"), "bad_bounds"),
    (_iv("0.7", "0.7", " "), _iv(30, 30, unit="m"), "bad_source"),
    (_iv(Fraction(2 ** 6000), Fraction(2 ** 6000)), _iv(30, 30, unit="m"), "bounds_too_large"),
])
def test_skid_speed_refusals(friction, distance, code):
    assert C.skid_speed(friction, distance)["error"] == code


def test_skid_speed_refuses_an_unknown_table():
    assert C.skid_speed(_iv("0.7", "0.7"), _iv(30, 30, unit="m"), "standard-gravity", "2")["error"] == "bad_reference_table"


# ---------------------------------------------------------------- cooling_time

def _cool(k=("1/10", "1/10"), start=(100, 100), measured=(60, 60), ambient=(20, 20), unit="C", per="min"):
    return C.cooling_time(_iv(*k, per=per), _iv(*start, unit=unit), _iv(*measured, unit=unit), _iv(*ambient, unit=unit))


def test_cooling_halfway_takes_ln_2_over_k_synthetic():
    r = _cool()
    assert r["elapsed"] == {"low": "6.931471", "high": "6.931472", "unit": "min"}
    assert r["reading"].startswith("Under these assumptions the calculation gives an elapsed time between")
    assert any("not a time of death" in n for n in r["notes"])


def test_cooling_range_contains_every_corner_synthetic():
    r = _cool(k=("0.08", "0.12"), start=("36.5", "37.5"), measured=(30, 31), ambient=(18, 22), unit="C", per="h")
    low, high = Fraction(r["elapsed"]["low"]), Fraction(r["elapsed"]["high"])
    for k, s, m, a in product(("0.08", "0.12"), ("36.5", "37.5"), ("30", "31"), ("18", "22")):
        with localcontext() as ctx:
            ctx.prec = 40
            t = ((Decimal(s) - Decimal(a)) / (Decimal(m) - Decimal(a))).ln() / Decimal(k)
        assert low <= Fraction(t) <= high


def test_cooling_works_in_kelvin_with_the_same_answer():
    assert _cool(start=("373.15", "373.15"), measured=("333.15", "333.15"), ambient=("293.15", "293.15"), unit="K")["elapsed"] == _cool()["elapsed"]


@pytest.mark.parametrize("kwargs,code", [({"measured": (15, 15)}, "not_cooling"), ({"start": (50, 50)}, "not_cooling"),
                                         ({"ambient": (55, 65)}, "not_cooling"), ({"k": ("0", "1")}, "not_positive"),
                                         ({"per": "kg"}, "bad_unit"), ({"unit": "R"}, "bad_unit")])
def test_cooling_refusals(kwargs, code):
    assert _cool(**kwargs)["error"] == code


def test_cooling_refuses_mixed_temperature_units():
    r = C.cooling_time(_iv("0.1", "0.1", per="h"), _iv(100, 100, unit="C"), _iv(60, 60, unit="C"), _iv(290, 290, unit="K"))
    assert r["error"] == "unit_mismatch"


# ---------------------------------------------------------------- never raises

BAD = [None, True, [], {}, set(), 1.5, "x", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"low": [], "high": {}, "source": None},
       {"low": 2, "high": 1, "source": "s", "unit": [], "per": {}}, Decimal("NaN"), float("nan")]
VALID = {
    "integrate": (lambda x: x, 0, 1, "simpson", "1e-6", 8),
    "find_root": (lambda x: x - Fraction(1, 3), 0, 1, "1e-6"),
    "solve_ode": (lambda t, y: y, 0, 1, 1, "rk4", 4, "1e-6"),
    "sensitivity": (lambda x: x, {"x": 1}, "5"),
    "skid_speed": (_iv("0.7", "0.7"), _iv(30, 30, unit="m"), "standard-gravity", "1"),
    "cooling_time": (_iv("0.1", "0.1", per="h"), _iv(100, 100, unit="C"), _iv(60, 60, unit="C"), _iv(20, 20, unit="C")),
}
PUBLIC = sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(C, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            out = getattr(C, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


def _raises(*_args, **_kwargs):
    raise RuntimeError("boom")


MISBEHAVING = [_raises, lambda *a, **k: None, lambda *a, **k: 1.5, lambda *a, **k: "x", lambda *a, **k: 10 ** 5000, lambda *a, **k: True,
               lambda *a, **k: Decimal("Infinity"), lambda *a, **k: Decimal("1e999999"), lambda *a, **k: Decimal("1e-999999"), lambda *a, **k: [1, [2]], lambda *a, **k: object(),
               lambda *a, **k: {}, lambda *a, **k: 10 ** 61,
               lambda *a, **k: Fraction(1, 3 ** 4000)]


@pytest.mark.parametrize("name", ["integrate", "find_root", "solve_ode", "sensitivity"])
@pytest.mark.parametrize("func", MISBEHAVING)
def test_misbehaving_callables_give_function_failed(name, func):
    out = getattr(C, name)(func, *VALID[name][1:])
    assert out["ok"] is False and out["error"] == "function_failed" and out["reason"] in ("raised", "not_an_exact_number", "too_large", "too_small", "too_precise", "wrong_shape")


@pytest.mark.parametrize("name", ["skid_speed", "cooling_time"])
def test_every_bad_value_in_every_interval_field_never_raises(name):
    args = VALID[name]
    for position, item in enumerate(args):
        if type(item) is not dict:
            continue
        for key in ("low", "high", "source", "unit", "per"):
            for bad in BAD:
                trial = list(args)
                trial[position] = {**item, key: bad}
                out = getattr(C, name)(*trial)
                assert type(out) is dict and out["ok"] in (True, False), (name, position, key, bad)
                if key in ("low", "high"):
                    assert out["ok"] is False, (name, position, key, bad)
