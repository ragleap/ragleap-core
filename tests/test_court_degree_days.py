"""Degree days, development window and taxon lists (#1984): plain code.

Published known answers: Utah State University Extension, "Using Degree Days to Time Treatments for Insect Pests" (Marion Murray, March 2020,
https://extension.usu.edu/pests/research/degree-days, fetched 2026-12-20), Example 1: a high of 72 F and a low of 44 F give 8 degree days
above a base of 50 F by the average method. UC IPM, "Degree-days" concepts page (https://ipm.ucanr.edu/WEATHER/ddconcepts.html, fetched
2026-12-20): 52 F for 24 hours above a lower threshold of 51 F gives one degree-day. Neither page works a single triangle example with numbers,
so the triangle cases are synthetic and are checked against an exact integral written here. The development windows and taxon lists are
synthetic, invented for the test.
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


def required(low, high, base="10", unit="C", source="synthetic table"):
    return {"low": low, "high": high, "base": base, "unit": unit, "source": source}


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


# ---------------------------------------------------------------- development window (synthetic)

def window(pairs, low, high, by, **kw):
    r = D.development_window(series(pairs), "C", required(low, high), by, **kw)
    assert r["ok"] is True, r
    return r


def test_window_from_a_steady_series():
    # base 10, every day 15 to 25 gives 10 degree days. 30 to 40 degree days by the end of 2026-06-10: a start at the beginning of 06-08
    # gives 30, and a start late on 06-06 (50 at its beginning, 40 at its end) can give 40.
    r = window([("15", "25")] * 10, "30", "40", "2026-06-10")
    assert (r["earliest_start"], r["latest_start"], r["earliest_bounded"], r["reached"]) == ("2026-06-06", "2026-06-08", True, True)
    assert r["statement"] == "Under these assumptions the development could have started between 2026-06-06 and 2026-06-08."
    assert [x["date"] for x in r["rows"] if x["possible_start"]] == ["2026-06-06", "2026-06-07", "2026-06-08"]
    assert r["rows"][0]["total_to_by_date"]["exact"] == "100"


def test_window_counts_part_days():
    # 35 lies inside 2026-06-07 (totals 40 at its start, 30 after it): only that day fits an exact 35
    r = window([("15", "25")] * 10, "35", "35", "2026-06-10")
    assert (r["earliest_start"], r["latest_start"]) == ("2026-06-07", "2026-06-07")


def test_one_hot_day_jumps_the_interval():
    r = window([("15", "25")] * 3 + [("40", "60")] + [("15", "25")] * 2, "25", "30", "2026-06-06")
    assert (r["earliest_start"], r["latest_start"]) == ("2026-06-04", "2026-06-04")


def test_cold_days_widen_the_window():
    r = window([("15", "25")] * 3 + [("0", "5")] * 3 + [("15", "25")] * 2, "20", "20", "2026-06-08")
    assert (r["earliest_start"], r["latest_start"]) == ("2026-06-03", "2026-06-07")


def test_window_open_at_the_first_day():
    r = window([("15", "25")] * 5, "30", "60", "2026-06-05")
    assert r["earliest_bounded"] is False and r["earliest_start"] is None and r["earliest_in_series"] == "2026-06-01"
    assert r["latest_start"] == "2026-06-03" and "on or before 2026-06-03" in r["statement"]


def test_window_not_reached():
    r = window([("15", "25")] * 3, "50", "60", "2026-06-03")
    assert r["reached"] is False and r["latest_start"] is None and r["earliest_in_series"] is None and "earlier days are needed" in r["statement"]
    assert not any(x["possible_start"] for x in r["rows"])


def test_days_after_by_date_are_ignored():
    assert window([("15", "25")] * 10, "30", "40", "2026-06-05")["rows"][-1]["date"] == "2026-06-05"


def test_window_refusals():
    days = series([("15", "25")] * 3)
    assert D.development_window(days, "F", required("1", "2"), "2026-06-02")["error"] == "unit_mismatch"
    assert D.development_window(days, "C", required("1", "2"), "2026-06-09")["error"] == "date_not_in_series"
    assert D.development_window(days, "C", required("1", "2"), "2026-6-2")["error"] == "bad_by_date"
    assert D.development_window(days, "C", required("3", "2"), "2026-06-02")["error"] == "bad_required_add"
    assert D.development_window(days, "C", required("0", "2"), "2026-06-02")["error"] == "bad_required_add"
    assert D.development_window(days, "C", required("1", "2", source=" "), "2026-06-02")["error"] == "missing_source"
    assert D.development_window(days, "C", {**required("1", "2"), "extra": 1}, "2026-06-02")["error"] == "bad_required_add"


def test_window_with_the_triangle_and_upper():
    r = window([("15", "25")] * 5, "10", "10", "2026-06-05", method="single_triangle", upper="20")
    # each day gives 20 - 10 - 5^2 / 20 = 35/4, so 10 needs a start on 2026-06-04
    assert r["upper"]["exact"] == "20" and r["rows"][0]["value"]["exact"] == "35/4" and r["latest_start"] == "2026-06-04"


def test_degree_days_never_give_a_time_of_death():
    r = D.accumulated_degree_days(series([("44", "72")]), "50", "average", "F")
    assert r["statement"].startswith("Under these assumptions") and r["assumptions"] and D.NOTE_NO_TOD in r["notes"]
    assert "match" not in repr(r).lower()


def test_window_never_gives_a_time_of_death():
    r = window([("15", "25")] * 10, "30", "40", "2026-06-10")
    assert r["statement"].startswith("Under these assumptions") and r["assumptions"]
    assert D.NOTE_NO_TOD in r["notes"] and D.NOTE_UNCERTAINTY in r["notes"] and "match" not in repr(r).lower()
    assert r == window([("15", "25")] * 10, "30", "40", "2026-06-10")


# ---------------------------------------------------------------- taxon lists (synthetic)

def test_list_compare_set_arithmetic():
    r = D.list_compare(["Quercus robur", "Pinus  sylvestris", "BETULA", "Quercus robur"], ["quercus robur", "Betula", "Alnus glutinosa"], "synthetic list")
    assert r["in_both"] == ["betula", "quercus robur"]
    assert r["observed_only"] == ["pinus sylvestris"] and r["reference_only"] == ["alnus glutinosa"]
    assert r["counts"] == {"observed": 3, "reference": 3, "in_both": 2}
    assert r["share_of_observed_on_reference"]["exact"] == "2/3"
    assert r["repeated"] == {"observed": ["quercus robur"], "reference": []}
    assert r["statement"] == "Under these assumptions the calculation gives 2 of 3 observed taxa on the reference list."


def test_list_compare_normalizes_unicode_and_never_links_ranks():
    r = D.list_compare(["Café plant", "Quercus"], ["Café plant", "Quercus robur"], "synthetic")
    assert r["in_both"] == ["café plant"] and r["observed_only"] == ["quercus"] and D.NOTE_NAMES in r["notes"]


def test_list_compare_refusals():
    assert D.list_compare([], ["a"], "s")["error"] == "empty_list"
    assert D.list_compare(["a", " "], ["a"], "s") == {"ok": False, "error": "bad_name", "list": "observed", "index": 1}
    assert D.list_compare(["a"], ["a", 1], "s") == {"ok": False, "error": "bad_name", "list": "reference", "index": 1}
    assert D.list_compare(["a"], ["a"], "")["error"] == "missing_source"
    assert D.list_compare(["a"] * (D.MAX_TAXA + 1), ["a"], "s")["error"] == "too_big"
    assert D.list_compare(["x" * (D.MAX_NAME + 1)], ["a"], "s")["error"] == "bad_name"


def test_list_compare_is_deterministic_and_names_no_source():
    r = D.list_compare(["b", "a", "c"], ["c", "d"], "s")
    assert r == D.list_compare(["b", "a", "c"], ["c", "d"], "s") and r["assumptions"]
    assert D.NOTE_SIGNER in r["notes"] and "match" not in repr(r).lower()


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
    "development_window": (DAYS, "C", required("10", "20"), "2026-06-04", "single_triangle", "30"),
    "list_compare": (["Quercus", "Pinus"], ["Quercus"], "synthetic list"),
}
# None is a valid upper threshold (none given). Any short non-blank text is a valid source.
ALLOWED_TEXT = {("list_compare", 2)}
ALLOWED_NONE = {("accumulated_degree_days", 4), ("development_window", 5)}


def _refused(out):
    return type(out) is dict and out["ok"] is False and isinstance(out["error"], str)


def _allowed(name, position, bad):
    if (name, position) == ("accumulated_degree_days", 1) and type(bad) is int and bad == -1:   # a base of -1 is a valid base
        return True
    if (name, position) in ALLOWED_NONE and bad is None:
        return True
    return (name, position) in ALLOWED_TEXT and type(bad) is str and bool(bad.strip()) and len(bad) <= D.MAX_SOURCE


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


@pytest.mark.parametrize("name", ["accumulated_degree_days", "development_window"])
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


def test_every_bad_value_in_every_required_field_is_a_refusal():
    args = VALID["development_window"]
    extra = {"low": ["0", "21", "100001"], "high": ["9", "100001"], "base": ["201", "30"], "unit": ["F", "K", "c"], "source": ["x" * 501],
             "extra": ["1"]}
    for key in (*D.REQUIRED_FIELDS, "extra"):
        for bad in BAD + extra[key]:
            if key == "source" and type(bad) is str and bad.strip() and len(bad) <= D.MAX_SOURCE:
                continue
            if key == "base" and type(bad) is int and bad == -1:   # a base of -1 is a valid base
                continue
            trial = list(args)
            trial[2] = {**args[2], key: bad}
            assert _refused(D.development_window(*trial)), (key, bad)
    for key in D.REQUIRED_FIELDS:
        trial = list(args)
        trial[2] = {k: v for k, v in args[2].items() if k != key}
        assert _refused(D.development_window(*trial)), key


def test_every_bad_value_in_a_taxon_list_is_a_refusal():
    for position in (0, 1):
        for bad in BAD:
            if type(bad) is str and bad.strip() and len(bad) <= D.MAX_NAME:
                continue
            trial = list(VALID["list_compare"])
            trial[position] = [*trial[position], bad]
            assert _refused(D.list_compare(*trial)), (position, bad)


def test_random_junk_never_raises():
    rng = random.Random(7)
    for name, args in VALID.items():
        pool = BAD + list(args)
        for _ in range(1500):
            out = getattr(D, name)(*[rng.choice(pool) for _ in range(len(args))])
            assert type(out) is dict and isinstance(out.get("ok"), bool)
