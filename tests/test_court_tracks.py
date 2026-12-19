"""Tests for core/court/tracks.py: track facts, reach in a gap and drift bounds.

Published case: the Los Angeles (LAX) to New York (JFK) worked example of Ed Williams' Aviation Formulary (version 1.47): LAX at 33 deg 57 min N,
118 deg 24 min W, JFK at 40 deg 38 min N, 73 deg 47 min W, great-circle distance 0.623585 radians (about 2144 nautical miles) and initial
course about 66 degrees. Every other track, speed and drift here is synthetic: invented to give a known answer, worked out by hand or with an
independent float haversine in this file, never with the module itself.
"""
import itertools
import math
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import geometry
from core.court import tracks as T

R = 6371008.8
SPEED = {"low": "10", "high": "10", "source": "invented design speed"}
LAX = ("33.95", "-118.4")
JFK = ("1219/30", "-4427/60")


def fix(ref, at, lat, lon):
    return {"ref": ref, "at": at, "lat": lat, "lon": lon}


def at(hhmm, offset="+00:00", day="01"):
    return f"2024-03-{day}T{hhmm}{offset}"


def haversine(la1, lo1, la2, lo2):
    p1, p2, dl = map(math.radians, (la1, la2, lo2 - lo1))
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def speed(lo, hi=None, source="invented"):
    return {"low": lo, "high": hi if hi is not None else lo, "source": source}


def velocity(e_lo, e_hi, n_lo, n_hi, source="invented"):
    return {"east": {"low": e_lo, "high": e_hi, "source": source}, "north": {"low": n_lo, "high": n_hi, "source": source}}


ZERO_V = velocity("0", "0", "0", "0")


def synthetic_track():
    """Invented, on the equator: E1 to E2 is 0.1 degrees in an hour, then a 3 hour gap, then E3 to E4 is 0.8 degrees in 10 minutes
    (about 148 m/s, too fast for 10 m/s), then E5 at the same time and place as E4."""
    return [fix("E1", at("10:00"), "0", "0"), fix("E2", at("11:00"), "0", "0.1"), fix("E3", at("14:00"), "0", "0.2"),
            fix("E4", at("14:10"), "0", "1"), fix("E5", at("14:10"), "0", "1")]


# ---------------------------------------------------------------- published case

def test_lax_to_jfk_matches_the_aviation_formulary():
    r = T.check_track([fix("E1", at("10:00"), *LAX), fix("E2", at("16:00"), *JFK)], speed("250"), "86400")
    leg = r["legs"][0]
    assert float(leg["distance_m"]) / R == pytest.approx(0.623585, abs=5e-7)
    assert float(leg["distance_m"]) / R * 180 / math.pi * 60 == pytest.approx(2144, abs=0.5)
    assert float(leg["speed_mps"]) == pytest.approx(float(leg["distance_m"]) / 21600, rel=1e-12)
    assert leg["speed_check"] == "within_stated_maximum"          # about 184 m/s needed, 250 m/s allowed
    assert float(geometry.great_circle(*LAX, *JFK)["initial_bearing_degrees"]) == pytest.approx(66, abs=0.5)


def test_lax_to_jfk_reach_at_airliner_speeds():
    before, after = fix("E1", at("10:00"), *LAX), fix("E2", at("16:00"), *JFK)
    assert T.gap_reach(before, after, speed("150"))["verdict"] == "outside_reach"           # 150 m/s * 6 h = 3240 km < 3953 km
    assert T.gap_reach(before, after, speed("200"))["verdict"] == "within_reach"            # 4320 km > 3993 km
    r = T.gap_reach(before, after, speed("150", "200"))
    assert r["verdict"] == "unclear" and r["reach_m"]["low"]["exact"] == "3240000" and r["reach_m"]["high"]["exact"] == "4320000"


# ---------------------------------------------------------------- check_track (synthetic)

def test_synthetic_track_gap_too_fast_pair_and_same_time():
    r = T.check_track(synthetic_track(), SPEED, "3600")
    assert r["ok"] and r["fixes"] == 5 and r["in_input_order"] and r["out_of_order"] == []
    checks = [leg["speed_check"] for leg in r["legs"]]
    assert checks == ["within_stated_maximum", "within_stated_maximum", "above_stated_maximum", "same_time_same_place"]
    assert [leg["seconds"]["exact"] for leg in r["legs"]] == ["3600", "10800", "600", "0"]
    assert r["gaps"] == [{"leg": 1, "from": {"index": 1, "ref": "E2", "at": at("11:00")}, "to": {"index": 2, "ref": "E3", "at": at("14:00")},
                          "seconds": {"exact": "10800", "decimal": "10800"}}]
    assert r["too_fast"] == [2] and r["unclear"] == [] and r["same_time"] == [3]
    for leg, (lo1, lo2, secs) in zip(r["legs"][:3], ((0, 0.1, 3600), (0.1, 0.2, 10800), (0.2, 1, 600))):
        assert float(leg["distance_m"]) == pytest.approx(haversine(0, lo1, 0, lo2), rel=1e-9)
        assert float(leg["speed_mps"]) == pytest.approx(haversine(0, lo1, 0, lo2) / secs, rel=1e-9)
    assert r["legs"][3]["speed_mps"] is None and r["legs"][3]["speed_range_mps"] is None
    assert r["summary"].startswith("Under these assumptions the calculation gives 4 legs between 5 fixes: 1 with")
    assert r["max_speed_mps"] == {"low": {"exact": "10", "decimal": "10"}, "high": {"exact": "10", "decimal": "10"}, "unit": "m/s",
                                  "source": "invented design speed"}
    assert r["max_gap_seconds"]["exact"] == "3600"


def test_gap_threshold_is_strictly_longer():
    assert T.check_track(synthetic_track(), SPEED, "10800")["gaps"] == []
    assert len(T.check_track(synthetic_track(), SPEED, "10799.999999")["gaps"]) == 1


def test_two_places_at_one_time_is_flagged():
    track = [fix("E1", at("10:00"), "0", "0"), fix("E2", at("10:00"), "0", "0.01")]
    r = T.check_track(track, SPEED, "60")
    assert r["legs"][0]["speed_check"] == "same_time_different_place" and r["too_fast"] == [0] and r["same_time"] == [0]
    assert float(r["legs"][0]["distance_m"]) == pytest.approx(haversine(0, 0, 0, 0.01), rel=1e-9)


def test_out_of_order_fixes_are_listed_and_legs_follow_time():
    track = synthetic_track()
    shuffled = [track[2], track[0], track[1], track[4], track[3]]
    r = T.check_track(shuffled, SPEED, "3600")
    assert not r["in_input_order"]
    assert [(x["index"], x["ref"], x["previous"]["ref"]) for x in r["out_of_order"]] == [(1, "E1", "E3")]
    assert [(leg["from"]["ref"], leg["to"]["ref"]) for leg in r["legs"]] == [("E1", "E2"), ("E2", "E3"), ("E3", "E5"), ("E5", "E4")]


def test_every_input_order_gives_the_same_legs_apart_from_indexes():
    track = synthetic_track()[:4]

    def strip(r):
        return [(leg["from"]["ref"], leg["to"]["ref"], leg["distance_m"], leg["speed_check"]) for leg in r["legs"]]

    expected = strip(T.check_track(track, SPEED, "3600"))
    for perm in itertools.permutations(track):
        assert strip(T.check_track(list(perm), SPEED, "3600")) == expected


def test_offsets_are_honoured():
    track = [fix("E1", "2024-03-01T10:00+00:00", "0", "0"), fix("E2", "2024-03-01T12:00+02:00", "0", "0"),
             fix("E3", "2024-03-01T05:30:00.5-05:00", "0", "0"), fix("E4", "2024-03-01T10:30Z", "0", "0")]
    r = T.check_track(track, SPEED, "3600")
    assert [leg["seconds"]["exact"] for leg in r["legs"]] == ["0", "1800", "1/2"]            # 05:30:00.5-05:00 is 10:30:00.5 UTC, after 10:30Z
    assert r["legs"][0]["speed_check"] == "same_time_same_place"


def test_speed_interval_and_model_error_give_unclear():
    a, b = fix("E1", at("10:00"), "0", "0"), fix("E2", at("11:00"), "0", "0.1")          # about 11119.5 m in 3600 s, 3.089 m/s
    assert T.check_track([a, b], speed("3", "4"), "7200")["legs"][0]["speed_check"] == "unclear"
    assert T.check_track([a, b], speed("3.089"), "7200")["legs"][0]["speed_check"] == "unclear"     # inside the half percent
    assert T.check_track([a, b], speed("3"), "7200")["legs"][0]["speed_check"] == "above_stated_maximum"
    r = T.check_track([a, b], speed("3.2"), "7200")
    assert r["legs"][0]["speed_check"] == "within_stated_maximum"
    lo, hi = (float(x) for x in r["legs"][0]["speed_range_mps"])
    assert lo == pytest.approx(haversine(0, 0, 0, 0.1) * 0.995 / 3600, rel=1e-9) and hi == pytest.approx(haversine(0, 0, 0, 0.1) * 1.005 / 3600, rel=1e-9)


def test_one_ledger_item_can_hold_many_fixes():
    track = [fix("E7", at("10:00"), "0", "0"), fix("E7", at("10:05"), "0", "0.001"), fix("E7", at("10:10"), "0", "0.002")]
    r = T.check_track(track, SPEED, "600")
    assert r["ok"] and [leg["from"]["index"] for leg in r["legs"]] == [0, 1]


def test_numbers_as_whole_numbers_and_fractions():
    track = [fix("E1", at("10:00"), 0, Fraction(0)), fix("E2", at("11:00"), Fraction(1, 2), 1)]
    assert T.check_track(track, speed(Fraction(100), 100), 3600)["ok"]


def test_assumptions_and_notes_say_signal_not_conclusion():
    r = T.check_track(synthetic_track(), SPEED, "3600")
    assert "spoofed broadcasts" in " ".join(r["notes"]) and "This does not say which." in " ".join(r["notes"])
    assert any("great circle" in a for a in r["assumptions"])


def test_track_limits():
    one = fix("E1", at("10:00"), "0", "0")
    assert T.check_track([one], SPEED, "1")["error"] == "too_few_fixes"
    assert T.check_track([], SPEED, "1")["error"] == "too_few_fixes"
    many = [fix("E1", f"2024-03-01T{h:02d}:{m:02d}+00:00", "0", "0") for h in range(24) for m in range(60)][:T.MAX_FIXES]
    assert T.check_track(many, SPEED, "60")["ok"]
    assert T.check_track([*many, one], SPEED, "60")["error"] == "too_big"
    far = [fix("E1", "1990-01-01T00:00+00:00", "0", "0"), fix("E2", "2024-01-01T00:00+00:00", "0", "0")]
    r = T.check_track(far, SPEED, "60")
    assert r["error"] == "too_big" and r["index"] == 1


@pytest.mark.parametrize("field,value,code", [
    ("ref", "e1", "bad_ref"), ("ref", "E0", "bad_ref"), ("ref", "E01", "bad_ref"), ("ref", "C1", "bad_ref"), ("ref", "E\u00b2", "bad_ref"),
    ("at", "2024-03-01T10:00", "bad_time"), ("at", "2024-03-01 10:00+00:00", "bad_time"), ("at", "2024-02-30T10:00+00:00", "bad_time"),
    ("at", "2024-03-01T10:00:60+00:00", "bad_time"), ("lat", "90.0001", "bad_latitude"), ("lat", "-91", "bad_latitude"),
    ("lon", "180.5", "bad_longitude"), ("lat", 0.5, "bad_latitude"), ("lon", True, "bad_longitude"),
])
def test_fix_field_refusals_name_the_index(field, value, code):
    track = synthetic_track()
    track[3] = {**track[3], field: value}
    r = T.check_track(track, SPEED, "3600")
    assert r == {"ok": False, "error": code, "index": 3}


def test_speed_and_gap_refusals():
    track = synthetic_track()
    for bad in (speed("0"), speed("-1"), speed("2", "1"), speed("1000001"), {"low": "1", "high": "1"}, {"low": "1", "high": "1", "source": "s", "unit": "kn"}, "10"):
        assert T.check_track(track, bad, "60")["error"] == "bad_speed", bad
    for bad in ("", "  ", 5, None):
        assert T.check_track(track, speed("1", source=bad), "60")["error"] == "bad_source", bad
    for bad in ("0", "-1", "1000000001", 1.5, "x"):
        assert T.check_track(track, SPEED, bad)["error"] == "bad_gap", bad


# ---------------------------------------------------------------- gap_reach (synthetic)

def test_gap_reach_on_the_equator():
    a, b = fix("E1", at("10:00"), "0", "0"), fix("E2", at("11:00"), "0", "0.1")
    r = T.gap_reach(a, b, SPEED)
    d = haversine(0, 0, 0, 0.1)
    assert r["verdict"] == "within_reach" and r["reach_m"]["high"]["exact"] == "36000" and r["seconds"]["exact"] == "3600"
    assert float(r["distance_m"]) == pytest.approx(d, rel=1e-9)
    assert float(r["slack_m"][0]) == pytest.approx(36000 - d * 1.005, rel=1e-9) and float(r["slack_m"][1]) == pytest.approx(36000 - d * 0.995, rel=1e-9)
    area = r["possible_area"]
    assert area["semi_major_m"]["exact"] == "18000"
    assert float(area["semi_minor_m_at_most"]) == pytest.approx(math.sqrt(18000 ** 2 - (d * 0.995 / 2) ** 2), rel=1e-9)
    assert r["summary"].startswith("Under these assumptions")


def test_gap_reach_outside_has_no_area_and_negative_slack():
    a, b = fix("E1", at("10:00"), "0", "0"), fix("E2", at("10:10"), "0", "1")
    r = T.gap_reach(a, b, SPEED)
    assert r["verdict"] == "outside_reach" and r["possible_area"] is None and Decimal(r["slack_m"][1]) < 0


def test_gap_reach_needs_a_later_second_fix():
    a, b = fix("E1", at("10:00"), "0", "0"), fix("E2", at("11:00"), "0", "0.1")
    assert T.gap_reach(b, a, SPEED)["error"] == "bad_order"
    assert T.gap_reach(a, {**a, "ref": "E2"}, SPEED)["error"] == "bad_order"
    assert T.gap_reach(a, {**b, "lat": "x"}, SPEED) == {"ok": False, "error": "bad_latitude", "index": 1}
    far = fix("E2", "2024-01-01T00:00+00:00", "0", "0")
    assert T.gap_reach({**a, "at": "1990-01-01T00:00+00:00"}, far, SPEED)["error"] == "too_big"


# ---------------------------------------------------------------- drift_box (synthetic)

START = fix("E9", at("06:00"), "0", "0")


def test_drift_box_exact_displacement_and_corner_order():
    current = velocity("0.1", "0.3", "-0.1", "0.1", "invented current table")
    leeway = velocity("0", "0.05", "0", "0.05", "invented leeway")
    r = T.drift_box(START, "24", current, leeway)
    assert r["ok"] and r["seconds"]["exact"] == "86400"
    d = r["displacement_m"]
    assert (d["east"]["low"]["exact"], d["east"]["high"]["exact"], d["north"]["low"]["exact"], d["north"]["high"]["exact"]) == ("8640", "30240", "-8640", "12960")
    assert r["box_area_m2"]["exact"] == str(21600 * 21600)
    assert list(r["corners"]) == list(T.CORNERS)
    assert [(c["east_m"]["exact"], c["north_m"]["exact"]) for c in r["corners"].values()] == [("8640", "-8640"), ("30240", "-8640"), ("30240", "12960"), ("8640", "12960")]
    assert r["corners"]["south_west"]["bearing_degrees"].startswith("135.0000000")
    assert r["nearest_m"] == "8640" and float(r["farthest_m"]) == pytest.approx(math.hypot(30240, 12960), rel=1e-12)
    assert r["inputs"]["current"]["east"] == {"low": "1/10", "high": "3/10", "source": "invented current table"}
    assert r["inputs"]["leeway"]["north"]["source"] == "invented leeway"
    assert r["summary"] == "Under these assumptions the calculation gives a drift of 8640 to 30240 m east and -8640 to 12960 m north of the start after 24 hours."


def test_drift_due_east_on_the_equator_lands_where_the_arc_says():
    r = T.drift_box(START, "10", velocity("1", "1", "0", "0"), ZERO_V)                    # 36000 m due east
    c = r["corners"]["north_east"]
    assert float(c["latitude"]) == pytest.approx(0, abs=1e-12)
    assert float(c["longitude"]) == pytest.approx(math.degrees(36000 / R), rel=1e-12)
    assert c["bearing_degrees"].startswith("90")


def test_drift_due_north_moves_latitude_by_the_arc():
    r = T.drift_box(START, "1/2", ZERO_V, velocity("0", "0", "2", "2"))                    # 3600 m due north
    c = r["corners"]["north_west"]
    assert float(c["latitude"]) == pytest.approx(math.degrees(3600 / R), rel=1e-12) and float(c["longitude"]) == pytest.approx(0, abs=1e-12)


def test_drift_nearest_is_zero_when_both_intervals_straddle_zero():
    r = T.drift_box(START, "1", velocity("-1", "2", "-1", "1"), ZERO_V)
    assert r["nearest_m"] == "0" and float(r["farthest_m"]) == pytest.approx(math.hypot(7200, 3600), rel=1e-12)
    still = T.drift_box(START, "1", ZERO_V, ZERO_V)
    assert still["ok"] and still["box_area_m2"]["exact"] == "0" and still["nearest_m"] == "0"
    assert float(still["corners"]["south_west"]["latitude"]) == 0 and float(still["corners"]["south_west"]["longitude"]) == 0


def test_drift_notes_and_what_would_narrow():
    r = T.drift_box(START, "1", ZERO_V, ZERO_V)
    assert "SAROPS" in r["notes"][0] and "bounding sketch" in r["notes"][0] and r["would_narrow"] == T.WOULD_NARROW
    assert "geometry.destination" in r["method"]


def test_drift_limits_and_refusals():
    assert T.drift_box(START, "720", velocity("0.1", "0.1", "0", "0"), ZERO_V)["ok"]
    for bad in ("0", "-1", "720.001", 2.5, None):
        assert T.drift_box(START, bad, ZERO_V, ZERO_V)["error"] == "bad_hours", bad
    assert T.drift_box(START, "720", velocity("1", "1", "0", "0"), ZERO_V)["error"] == "too_big"
    for bad in (velocity("-10.1", "0", "0", "0"), velocity("1", "0", "0", "0"), {"east": ZERO_V["east"]},
                {**ZERO_V, "up": ZERO_V["east"]}, {"east": {"low": "0", "high": "0", "source": "s", "unit": "kn"}, "north": ZERO_V["north"]}):
        assert T.drift_box(START, "1", bad, ZERO_V)["error"] == "bad_velocity", bad
        assert T.drift_box(START, "1", ZERO_V, bad)["error"] == "bad_velocity", bad
    assert T.drift_box(START, "1", velocity("0", "0", "0", "0", source=" "), ZERO_V)["error"] == "bad_source"


def test_geometry_refusal_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(geometry, "feasible_travel", lambda *a: {"ok": False, "error": "bad_speed"})
    assert T.check_track(synthetic_track()[:2], SPEED, "60") == {"ok": False, "error": "geometry_refused", "detail": "bad_speed"}
    monkeypatch.setattr(geometry, "great_circle", lambda *a: {"ok": False, "error": "bad_latitude"})
    assert T.check_track(synthetic_track()[3:], SPEED, "60")["error"] == "geometry_refused"
    monkeypatch.setattr(geometry, "destination", lambda *a: {"ok": False, "error": "bad_distance"})
    assert T.drift_box(START, "1", ZERO_V, ZERO_V)["error"] == "geometry_refused"


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), (), 1.5, float("nan"), float("inf"), Decimal("NaN"), Decimal(1), "x", "", " ", b"x", object(),
       10 ** 5000, -10 ** 5000, "1e999", "1/0", "\u00b2", "9" * 401, [[1, [2]]], {1: 0, "zz": 0}, {"low": [], "high": {}, "source": None},
       Fraction(1, 3 ** 4000), [{"ref": "E1"}], {"east": None, "north": None}]
BAD_TEXT = [b for b in BAD if type(b) is not str] + ["", " ", "x" * 501]
VALID = {
    "check_track": (synthetic_track(), SPEED, "3600"),
    "gap_reach": (synthetic_track()[0], synthetic_track()[1], SPEED),
    "drift_box": (START, "24", velocity("0.1", "0.3", "-0.1", "0.1"), velocity("0", "0.05", "0", "0.05")),
}
PUBLIC = sorted(VALID)


def refused(out, where):
    assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (where, out)


def damaged(value, path, bad):
    """A deep copy of `value` with the item at `path` replaced by `bad` (or removed when bad is the REMOVE marker)."""
    if not path:
        return bad
    head, rest = path[0], path[1:]
    if type(value) is dict:
        out = dict(value)
        if rest or bad is not REMOVE:
            out[head] = damaged(value[head], rest, bad)
        else:
            del out[head]
        return out
    out = list(value)
    out[head] = damaged(value[head], rest, bad)
    return out


REMOVE = object()


def leaf_paths(value, path=()):
    """Every path to a leaf of dicts and lists inside a valid argument, with whether the leaf is a source text."""
    if type(value) is dict:
        for k, v in value.items():
            yield from leaf_paths(v, (*path, k))
    elif type(value) is list:
        for i, v in enumerate(value):
            yield from leaf_paths(v, (*path, i))
    else:
        yield path, path[-1:] == ("source",)


def test_public_functions_are_the_ones_tested():
    import inspect
    names = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
    assert names == PUBLIC


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(T, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_argument_position(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            refused(getattr(T, name)(*trial), (name, position, bad))


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_field(name):
    args = VALID[name]
    for position, arg in enumerate(args):
        for path, is_source in leaf_paths(arg):
            for bad in (BAD_TEXT if is_source else BAD):
                trial = list(args)
                trial[position] = damaged(arg, path, bad)
                refused(getattr(T, name)(*trial), (name, position, path, bad))


@pytest.mark.parametrize("name", PUBLIC)
def test_missing_extra_and_mixed_keys_and_junk_fixes(name):
    args = VALID[name]
    for position, arg in enumerate(args):
        dicts = [(p[:-1]) for p, _ in leaf_paths(arg)]
        for path in {tuple(p) for p in dicts}:
            target = arg
            for step in path:
                target = target[step]
            if type(target) is not dict:
                continue
            for key in list(target):
                trial = list(args)
                trial[position] = damaged(arg, (*path, key), REMOVE)
                refused(getattr(T, name)(*trial), (name, position, path, "missing", key))
            for extra in ({"zz": 1}, {1: 0}, {("t",): 0}, {None: "x"}):
                trial = list(args)
                grown = dict(target)
                grown.update(extra)
                trial[position] = damaged(arg, path, grown) if path else grown
                refused(getattr(T, name)(*trial), (name, position, path, "extra", extra))
    if name == "check_track":
        for i in range(len(args[0])):
            for bad in BAD:
                refused(T.check_track(damaged(args[0], (i,), bad), SPEED, "3600"), (i, bad))


def test_dict_subclass_and_tuple_track():
    class Sneaky(dict):
        pass

    track = synthetic_track()
    assert T.check_track(tuple(track), SPEED, "3600")["ok"]
    refused(T.check_track([Sneaky(track[0]), *track[1:]], SPEED, "3600"), "subclass")


def test_results_never_name_a_person_or_a_cause():
    words = ("the cause was", "this is a match", "guilty", "suspect", "identified as", "culprit")
    outs = [T.check_track(synthetic_track(), SPEED, "3600"), T.gap_reach(*VALID["gap_reach"]), T.drift_box(*VALID["drift_box"])]
    text = repr(outs).lower()
    for w in words:
        assert w not in text, w


def test_tiny_drift_is_placed_not_refused():
    r = T.drift_box(START, "1e-5", velocity("1e-30", "1e-30", "0", "0"), ZERO_V)          # 3.6e-32 m: too small to pass as text
    assert r["ok"] and r["corners"]["north_east"]["distance_m"].endswith("e-32")
    assert abs(float(r["corners"]["north_east"]["latitude"])) < 1e-60 and abs(float(r["corners"]["north_east"]["longitude"])) < 1e-30
    side = T.drift_box(START, "1", velocity("1e-30", "1e-30", "1", "1"), ZERO_V)          # a bearing of about 1e-30 degrees
    assert side["ok"] and float(side["corners"]["north_east"]["latitude"]) == pytest.approx(math.degrees(3600 / R), rel=1e-12)
