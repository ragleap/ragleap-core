"""Degree days (#1984): plain code.

Published known answers: Utah State University Extension, "Using Degree Days to Time Treatments for Insect Pests" (Marion Murray, March 2020,
https://extension.usu.edu/pests/research/degree-days, fetched 2026-12-20), Example 1: a high of 72 F and a low of 44 F give 8 degree days
above a base of 50 F by the average method. UC IPM, "Degree-days" concepts page (https://ipm.ucanr.edu/WEATHER/ddconcepts.html, fetched
2026-12-20): 52 F for 24 hours above a lower threshold of 51 F gives one degree-day. Neither page works a single triangle example with numbers,
so the triangle cases are synthetic and are checked against an exact integral written here.
"""
import inspect
import random
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import degree_days as D


def day(when, low, high, ref="E1"):
    return {"date": when, "min": low, "max": high, "ref": ref}


def series(pairs, start="2026-06-01"):
    first = date.fromisoformat(start)
    return [day((first + timedelta(days=i)).isoformat(), low, high, f"E{i + 1}") for i, (low, high) in enumerate(pairs)]


def total(pairs, base, method="average", upper=None, unit="F"):
    r = D.accumulated_degree_days(series(pairs), base, method, unit, upper)
    assert r["ok"] is True, r
    return Fraction(r["total"]["exact"])


# ---------------------------------------------------------------- published known answers

def test_usu_example_1_average_method():
    r = D.accumulated_degree_days([day("2020-03-01", "44", "72")], "50", "average", "F")
    assert r["total"] == {"exact": "8", "decimal": "8"}
    assert r["rows"][0]["value"]["exact"] == "8" and r["rows"][0]["ref"] == "E1"


def test_usu_days_that_do_not_exceed_the_base_add_zero():
    assert total([("40", "50"), ("30", "45")], "50") == 0


def test_uc_ipm_one_degree_above_the_threshold_for_a_day():
    for method in D.METHODS:
        assert total([("52", "52")], "51", method) == 1
    r = D.accumulated_degree_days([day("2020-03-01", "52", "52")], "51", "average", "F", scale="hours")
    assert r["total"]["exact"] == "24" and D.NOTE_HOURS in r["notes"]


# ---------------------------------------------------------------- average method

def test_average_is_exact_and_floored_at_zero():
    assert total([("10.5", "20.25"), ("0", "5"), ("8", "13")], "10", unit="C") == Fraction(43, 8) + Fraction(1, 2)
    r = D.accumulated_degree_days(series([("1/3", "2/3")]), "0", "average", "C")
    assert r["total"]["exact"] == "1/2"


def test_running_total_adds_up():
    r = D.accumulated_degree_days(series([("44", "72"), ("50", "60"), ("30", "40")]), "50", "average", "F")
    assert [x["running_total"]["exact"] for x in r["rows"]] == ["8", "13", "13"]
    assert r["first_date"] == "2026-06-01" and r["last_date"] == "2026-06-03" and r["days"] == 3


def test_average_refuses_an_upper_threshold():
    assert D.accumulated_degree_days(series([("1", "2")]), "0", "average", "C", "30")["error"] == "upper_not_used"


# ---------------------------------------------------------------- single triangle (synthetic, checked against an exact integral)

def _integral(tmin, tmax, base, upper):
    """The mean over one day of max(0, min(T, upper) - base) with T rising in a straight line from tmin to tmax, by exact piecewise
    integration in the variable T. Written independently of the module's six cases."""
    cap = upper if upper is not None else max(tmax, base)
    if tmin == tmax:
        return max(Fraction(0), min(tmin, cap) - base)
    width = tmax - tmin

    def area(a, b, f0, slope):   # integral over [a, b] of f0 + slope * (T - a), only when a < b
        return (b - a) * f0 + slope * (b - a) ** 2 / 2 if a < b else Fraction(0)

    rising = area(max(tmin, base), min(tmax, cap), max(tmin, base) - base, Fraction(1))
    flat = area(max(tmin, cap), tmax, cap - base, Fraction(0)) if cap > base else Fraction(0)
    return (rising + flat) / width


CASES = [  # (min, max, upper): one of each case on the Oregon State page, base 10, plus edges
    ("32", "40", "30"),     # min above upper
    ("2", "8", "30"),       # max below base
    ("12", "20", "30"),     # both between
    ("4", "20", "30"),      # min below base, max between
    ("20", "36", "30"),     # min between, max above upper
    ("4", "36", "30"),      # min below base, max above upper
    ("10", "10", "30"), ("30", "30", "30"), ("30", "40", "30"), ("5", "10", "30"), ("10", "30", "30"), ("4", "20", None), ("-5", "35", None),
]


@pytest.mark.parametrize("tmin,tmax,upper", CASES)
def test_single_triangle_equals_the_exact_integral(tmin, tmax, upper):
    got = total([(tmin, tmax)], "10", "single_triangle", upper, unit="C")
    assert got == _integral(Fraction(tmin), Fraction(tmax), Fraction(10), Fraction(upper) if upper else None)


def test_single_triangle_cases_by_hand():
    assert total([("4", "20")], "10", "single_triangle", "30", "C") == Fraction(100, 32)      # (20 - 10)^2 / (2 * 16)
    assert total([("20", "36")], "10", "single_triangle", "30", "C") == 18 - Fraction(36, 32)  # 28 - 10 - 6^2 / 32
    assert total([("4", "36")], "10", "single_triangle", "30", "C") == Fraction(676 - 36, 64)
    assert total([("32", "40")], "10", "single_triangle", "30", "C") == 20


def test_single_triangle_equals_average_between_thresholds():
    assert total([("12", "20")], "10", "single_triangle", "30", "C") == total([("12", "20")], "10", unit="C")


def test_random_triangles_equal_the_integral():
    rng = random.Random(11)
    for _ in range(500):
        a, b = sorted(Fraction(rng.randint(-200, 400), 10) for _ in range(2))
        upper = rng.choice([None, Fraction(rng.randint(101, 400), 10)])
        r = D.accumulated_degree_days(series([(str(a), str(b))]), "10", "single_triangle", "C", None if upper is None else str(upper))
        assert Fraction(r["total"]["exact"]) == _integral(a, b, Fraction(10), upper), (a, b, upper)


# ---------------------------------------------------------------- series checks

def test_series_must_be_consecutive_and_ordered():
    days = series([("1", "2"), ("1", "2")])
    assert D.accumulated_degree_days([days[1], days[0]], "0", "average", "C") == {"ok": False, "error": "not_consecutive", "index": 1}
    assert D.accumulated_degree_days([days[0], days[0]], "0", "average", "C")["error"] == "not_consecutive"
    gap = [days[0], day("2026-06-03", "1", "2")]
    assert D.accumulated_degree_days(gap, "0", "average", "C")["error"] == "not_consecutive"


def test_refusals_name_the_day_and_field():
    days = series([("1", "2"), ("3", "4")])
    days[1] = {**days[1], "max": "2"}
    assert D.accumulated_degree_days(days, "0", "average", "C") == {"ok": False, "error": "min_above_max", "index": 1}
    days[1] = {**days[1], "min": 1.5}
    assert D.accumulated_degree_days(days, "0", "average", "C") == {"ok": False, "error": "bad_temperature", "index": 1, "field": "min"}
    assert D.accumulated_degree_days([day("2026-02-30", "1", "2")], "0", "average", "C")["error"] == "bad_date"
    assert D.accumulated_degree_days([day("2026-06-01", "1", "2", "e1")], "0", "average", "C")["error"] == "bad_ref"


def test_limits():
    assert D.accumulated_degree_days(series([("1", "2")] * (D.MAX_DAYS + 1)), "0", "average", "C")["error"] == "too_big"
    assert D.accumulated_degree_days(series([("1", "2")] * D.MAX_DAYS), "0", "average", "C")["ok"] is True
    assert D.accumulated_degree_days(series([("1", "201")]), "0", "average", "C")["error"] == "bad_temperature"
    assert D.accumulated_degree_days(series([("1", "2")]), "0", "single_triangle", "C", "0")["error"] == "bad_upper"
    assert D.accumulated_degree_days([], "0", "average", "C")["error"] == "empty_series"


# ---------------------------------------------------------------- never raises

class _BadLen(str):
    def __len__(self):
        raise RuntimeError("boom")


class _Odd:
    def __eq__(self, other):
        raise RuntimeError("boom")

    __hash__ = object.__hash__


BAD = [None, True, False, [], {}, set(), frozenset(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf",
       "", " ", b"x", bytearray(b"E1"), object(), _Odd(), {_Odd(): 1}, _BadLen("E1"), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]],
       {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "²", "١٩", "9" * 5000, "x" * 5000, [None], (1, 2)]
DAYS = series([("15", "25")] * 4)
VALID = {
    "accumulated_degree_days": (DAYS, "10", "single_triangle", "C", "30", "hours"),
}
# None is a valid upper threshold (none given).
ALLOWED_NONE = {("accumulated_degree_days", 4)}


def _refused(out):
    return type(out) is dict and out["ok"] is False and isinstance(out["error"], str)


def _allowed(name, position, bad):
    if (name, position) == ("accumulated_degree_days", 1) and type(bad) is int and bad == -1:   # a base of -1 is a valid base
        return True
    return (name, position) in ALLOWED_NONE and bad is None


def test_public_functions_are_the_ones_fuzzed():
    public = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(D, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            if _allowed(name, position, bad):
                continue
            trial = list(args)
            trial[position] = bad
            assert _refused(getattr(D, name)(*trial)), (name, position, bad)


@pytest.mark.parametrize("name", ["accumulated_degree_days"])
def test_every_bad_value_in_every_day_field_is_a_refusal(name):
    extra = {"date": ["2026-06-31", "2026-6-1", "20260601", "2026-06-01T00:00"], "ref": ["E0", "E01", "e1", "H1"], "min": ["201", "26"],
             "max": ["-201", "14"], "extra": ["1"]}
    for which in range(len(DAYS)):
        for key in (*D.FIELDS, "extra"):
            for bad in BAD + extra[key]:
                if key == "min" and type(bad) is int and bad == -1:   # a minimum of -1 below a maximum of 25 is a valid day
                    continue
                trial = list(VALID[name])
                days = [dict(d) for d in DAYS]
                days[which] = {**days[which], key: bad}
                trial[0] = days
                assert _refused(getattr(D, name)(*trial)), (name, which, key, bad)
        for key in D.FIELDS:
            trial = list(VALID[name])
            days = [dict(d) for d in DAYS]
            del days[which][key]
            trial[0] = days
            assert _refused(getattr(D, name)(*trial)), (name, which, key)
        for bad in BAD:
            trial = list(VALID[name])
            trial[0] = [*DAYS[:which], bad, *DAYS[which + 1:]]
            assert _refused(getattr(D, name)(*trial)), (name, which, bad)


def test_random_junk_never_raises():
    rng = random.Random(7)
    for name, args in VALID.items():
        pool = BAD + list(args)
        for _ in range(1500):
            out = getattr(D, name)(*[rng.choice(pool) for _ in range(len(args))])
            assert type(out) is dict and isinstance(out.get("ok"), bool)
