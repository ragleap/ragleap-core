"""Known-answer tests for core/court/diffusion.py.

Published: MIT OpenCourseWare 1.061 Transport Processes in the Environment (Heidi Nepf, fall 2008), Solutions 3, fetched 2026-12-20 from
https://ocw.mit.edu/courses/1-061-transport-processes-in-the-environment-fall-2008/resources/solutions3 (PDF c3371d76..._solutions3.pdf).
Answer 3.2 gives a cloud length 4 sigma = 4 sqrt(2 D t) = 266 m for D = 0.05 m^2/s and t = 44,232 s, and a hallway release (10 g over a
2 m by 3 m cross-section) smelled at x = 20 m about 1100 s later at 10 ug/l (read from a graph). Answer 3.1 gives D = 0.1 m^2/s from
M = 10 kg, C_max = 3e-5 kg/m^3 and t = 3600 s; D is rounded to one significant figure there, so the forward check is loose.
The Royal Society of Chemistry page on Franklin's teaspoon of oil (fetched 2026-12-20) gives 2 cm^3 over half an acre as a film
9.9e-10 m thick. pi is checked against Machin's formula. Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from core.court import calculus as C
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



# ---------------------------------------------------------------- point_source_concentration

def _point(mass, d, r, t, dims, **kw):
    return D.point_source_concentration(_iv(*mass), _iv(*d), _iv(*r), _iv(*t), dims, **kw)


def _closed_form(m, d, r, t, dims):
    with localcontext() as ctx:
        ctx.prec = 50
        s = Decimal(d.numerator) / d.denominator * (Decimal(t.numerator) / t.denominator)
        pi = Decimal(D.PI_DIGITS)
        rr = Decimal(r.numerator) / r.denominator
        return Decimal(m.numerator) / m.denominator / (4 * pi * s) ** (Decimal(dims) / 2) * (-(rr * rr) / (4 * s)).exp()


def test_mit_atmosphere_peak_is_about_3e_5_kg_per_m3():
    r = _point((10, 10, "kg"), ("0.1", "0.1", "m^2/s"), (0, 0, "m"), (1, 1, "h"), 3)
    assert r["ok"] and r["concentration"]["unit"] == "kg/m^3"
    low, high = _f(r["concentration"]["low"]), _f(r["concentration"]["high"])
    assert Fraction(25, 10 ** 6) < low <= high < Fraction(35, 10 ** 6)
    assert round(high * 10 ** 5) == 3


def test_mit_hallway_is_smelled_at_about_1100_s():
    hall = ("10/6", "10/6", "g/m^2")
    before = _point(hall, ("0.05", "0.05", "m^2/s"), (20, 20, "m"), (1000, 1000, "s"), 1)
    after = _point(hall, ("0.05", "0.05", "m^2/s"), (20, 20, "m"), (1200, 1200, "s"), 1)
    threshold = Fraction(10, 10 ** 6)
    assert _f(before["concentration"]["high"]) < threshold < _f(after["concentration"]["low"])
    at = _point(hall, ("0.05", "0.05", "m^2/s"), (20, 20, "m"), (1100, 1100, "s"), 1)
    assert abs(_f(at["concentration"]["low"]) - threshold) < threshold / 20


@pytest.mark.parametrize("dims", D.DIMENSIONS)
def test_point_values_match_the_closed_form(dims):
    unit = {3: "g", 2: "g/m", 1: "g/m^2"}[dims]
    r = _point((5, 5, unit), ("2", "2", "cm^2/s"), (3, 3, "cm"), (10, 10, "s"), dims)
    exact = _closed_form(Fraction(5, 1000), Fraction(2, 10 ** 4), Fraction(3, 100), Fraction(10), dims)
    assert _f(r["concentration"]["low"]) <= Fraction(exact) <= _f(r["concentration"]["high"])


def test_bounds_contain_every_corner_and_the_peak_synthetic():
    r = _point((1, 2, "mol"), ("1", "3", "m^2/s"), (1, 2, "m"), ("1/10", "2", "s"), 3)
    assert r["concentration"]["unit"] == "mol/m^3"
    low, high = _f(r["concentration"]["low"]), _f(r["concentration"]["high"])
    grid = [Fraction(1), Fraction(3, 2), Fraction(2)]
    for m in grid:
        for d in (Fraction(1), Fraction(2), Fraction(3)):
            for dist in grid:
                for t in (Fraction(1, 10), Fraction(1, 6), Fraction(1), Fraction(2)):
                    value = Fraction(_closed_form(m, d, dist, t, 3))
                    assert low <= value <= high, (m, d, dist, t)
    peak = Fraction(_closed_form(Fraction(2), Fraction(1), Fraction(1), Fraction(1, 6), 3))
    assert high - peak < peak / 10 ** 10


def test_an_interval_straddling_the_peak_uses_the_peak_synthetic():
    # r = 1 m, dims 3: the peak is at D t = 1/6; the end points 1/10 and 1 both give less.
    r = _point((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "m"), ("1/10", "1", "s"), 3)
    peak = Fraction(_closed_form(Fraction(1), Fraction(1), Fraction(1), Fraction(1, 6), 3))
    ends = [Fraction(_closed_form(Fraction(1), Fraction(1), Fraction(1), t, 3)) for t in (Fraction(1, 10), Fraction(1))]
    assert max(ends) < peak <= _f(r["concentration"]["high"]) and _f(r["concentration"]["low"]) <= min(ends)
    assert r["peak_time_at_distance"] == {"low": "0.166666666666", "high": "0.166666666667", "unit": "s"}


def test_far_away_the_exponent_is_capped_not_zero_synthetic():
    r = _point((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "km"), (1, 1, "s"), 3)
    assert r["exponent_capped"] is True and r["concentration"]["low"] == "0"
    assert Fraction(0) < _f(r["concentration"]["high"]) < Fraction(1, 10 ** 4000)


@pytest.mark.parametrize("dims,weight", [(1, lambda x: 2), (2, lambda x: 2 * D.PI_LOW * x), (3, lambda x: 4 * D.PI_LOW * x * x)])
def test_the_released_mass_is_conserved(dims, weight):
    """Integrating the concentration over all space gives back the mass, numerically with calculus.integrate (sigma = 1 m, out to 10 sigma;
    the tail beyond it is below 1e-20 of the mass in each case)."""
    unit = {3: "kg", 2: "kg/m", 1: "kg/m^2"}[dims]
    for side in ("low", "high"):
        def density(x, side=side):
            c = _point((1, 1, unit), (1, 1, "m^2/s"), (x, x, "m"), ("1/2", "1/2", "s"), dims)["concentration"][side]
            return weight(x) * _f(c)

        r = C.integrate(density, 0, 10, method="simpson", intervals=400)
        assert r["ok"] and abs(_f(r["value"]["decimal"]) - 1) < Fraction(1, 10 ** 8), (dims, side, r["value"])
        assert _f(r["error_estimate"]["decimal"]) < Fraction(1, 10 ** 6)


@pytest.mark.parametrize("args,code", [
    (((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "m"), (1, 1, "s"), 4), "bad_dims"),
    (((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "m"), (1, 1, "s"), True), "bad_dims"),
    (((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "m"), (1, 1, "s"), 2), "bad_unit"),
    (((1, 1, "kg/m"), (1, 1, "m^2/s"), (1, 1, "m"), (1, 1, "s"), 3), "bad_unit"),
    (((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "s"), (1, 1, "s"), 3), "bad_unit"),
    (((1, 1, "kg"), (1, 1, "m^2/s"), (-1, 1, "m"), (1, 1, "s"), 3), "negative_distance"),
    (((0, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "m"), (1, 1, "s"), 3), "not_positive"),
    (((1, 1, "kg"), (1, 1, "m^2/s"), (1, 1, "m"), (0, 0, "s"), 3), "not_positive"),
])
def test_point_source_refusals(args, code):
    assert _point(*args)["error"] == code


# ---------------------------------------------------------------- spill_radius

HALF_ACRE = 2420 * Fraction(9144, 10000) ** 2


def test_rsc_franklin_teaspoon_covers_half_an_acre():
    """Royal Society of Chemistry, "Franklin's teaspoon of oil" (https://edu.rsc.org/resources/franklins-teaspoon-of-oil/574.article, fetched
    2026-12-20, undated): a teaspoon, "say 2 cm3", spread over half an acre (2420 square yards) gives a film 9.9 x 10^-10 m thick. Run
    backwards, the printed thickness to its two figures gives back half an acre. This checks the volume arithmetic only; it is oil on water."""
    r = D.spill_radius(_iv(2, 2, "cm^3", "RSC Franklin's teaspoon of oil"), _iv("9.85e-10", "9.95e-10", "m", "RSC, printed to two figures"))
    assert r["ok"] and _f(r["max_area"]["low"]) <= HALF_ACRE <= _f(r["max_area"]["high"])
    assert r["max_area_exact_m2"]["low"]["exact"] == str(Fraction(2, 10 ** 6) / Fraction("9.95e-10"))


def test_one_litre_at_one_millimetre_is_one_square_metre_synthetic():
    r = D.spill_radius(_iv(1, 1, "L"), _iv(1, 1, "mm"))
    assert r["max_area"] == {"low": "1", "high": "1", "unit": "m^2"}
    assert r["max_radius"] == {"low": "0.564189583547", "high": "0.564189583548", "unit": "m"}


def test_spill_bounds_contain_every_corner_synthetic():
    r = D.spill_radius(_iv(1, 2, "gal"), _iv("0.5", "3", "mm"))
    gallon = Fraction(3785411784, 10 ** 12)
    assert D.VOLUME_UNITS["gal"] == gallon
    for v in (gallon, 2 * gallon):
        for h in (Fraction(5, 10000), Fraction(3, 1000)):
            area = v / h
            assert _f(r["max_area"]["low"]) <= area <= _f(r["max_area"]["high"])
            assert _f(r["max_radius"]["low"]) ** 2 * D.PI_LOW <= area <= _f(r["max_radius"]["high"]) ** 2 * D.PI_HIGH


def test_volume_units_agree_synthetic():
    a = D.spill_radius(_iv(1, 1, "m^3"), _iv(1, 1, "cm"))
    b = D.spill_radius(_iv(1000, 1000, "L"), _iv(10, 10, "mm"))
    c = D.spill_radius(_iv(10 ** 6, 10 ** 6, "mL"), _iv("0.01", "0.01", "m"))
    assert a["max_area"] == b["max_area"] == c["max_area"] == {"low": "100", "high": "100", "unit": "m^2"}


@pytest.mark.parametrize("args,code", [
    ((_iv(1, 1, "l"), _iv(1, 1, "mm")), "bad_unit"),
    ((_iv(1, 1, "L"), _iv(1, 1, "s")), "bad_unit"),
    ((_iv(0, 1, "L"), _iv(1, 1, "mm")), "not_positive"),
    ((_iv(1, 1, "L"), _iv(0, 1, "mm")), "not_positive"),
    ((_iv(1, 1, "L"), _iv(2, 1, "mm")), "bad_bounds"),
    ((_iv(1, 1, "L"), None), "bad_interval"),
])
def test_spill_refusals(args, code):
    assert D.spill_radius(*args)["error"] == code


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, 0, -1, [], {}, set(), 1.5, "x", "", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {1: "a", "b": 2},
       {"low": [], "high": {}, "source": None}, {"low": 2, "high": 1, "source": "s", "unit": []}, {(1,): 1, None: 2}, Decimal("NaN"),
       float("nan"), float("inf"), Fraction(1, 3 ** 4000)]
VALID = {
    "diffusion_length": (_iv("0.05", "0.05", "m^2/s"), _iv(100, 100, "s"), "rms_1d"),
    "point_source_concentration": (_iv(1, 1, "kg"), _iv(1, 1, "m^2/s"), _iv(1, 1, "m"), _iv(1, 1, "s"), 3),
    "spill_radius": (_iv(1, 1, "L"), _iv(1, 1, "mm")),
}
PUBLIC = sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(D, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            out = getattr(D, name)(*trial)
            assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_interval_field_never_raises(name):
    args = VALID[name]
    for position, item in enumerate(args):
        if type(item) is not dict:
            continue
        for key in ("low", "high", "source", "unit"):
            for bad in BAD:
                trial = list(args)
                trial[position] = {**item, key: bad}
                out = getattr(D, name)(*trial)
                assert type(out) is dict and out["ok"] in (True, False), (name, position, key, bad)
                if key in ("low", "high", "unit") and bad not in (0, False):
                    assert out["ok"] is False, (name, position, key, bad)
