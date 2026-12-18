"""AI court mathematics: geometry, trigonometry and place calculations (core/court/geometry.py). Pure code, no database."""
import inspect
import itertools
import math
import random
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from core.court import geometry as G


def refuses(result, code):
    return result["ok"] is False and result["error"] == code


def D(text):
    return Decimal(text)


# ---------------------------------------------------------------- the trigonometry written here, against the standard library

def test_pi_has_seventy_digits():
    with localcontext() as ctx:
        ctx.prec = 80
        assert str(G._pi())[:62] == "3." + "141592653589793238462643383279502884197169399375105820974944"


def test_sine_and_cosine_against_the_standard_library_and_the_identity():
    rng = random.Random(1)
    with localcontext() as ctx:
        ctx.prec = G.PRECISION
        for x in [0, 1, -1, 3, -3, 10, -10, 100, 1000.5] + [rng.uniform(-60, 60) for _ in range(200)]:
            s, c = G._sincos(Decimal(repr(x)))
            assert float(s) == pytest.approx(math.sin(x), abs=1e-12) and float(c) == pytest.approx(math.cos(x), abs=1e-12)
            assert abs(s * s + c * c - 1) < D("1e-60")
        s, c = G._sincos(Decimal(0))
        assert (s, c) == (0, 1)
        s, c = G._sincos(G._pi() / 2)
        assert abs(s - 1) < D("1e-60") and abs(c) < D("1e-60")


def test_arctangent_arcsine_and_atan2_against_the_standard_library():
    rng = random.Random(2)
    with localcontext() as ctx:
        ctx.prec = G.PRECISION
        for x in [0, 0.1, 0.5, 0.9999, 1, 1.5, 10, 1e6, -0.3, -2, -50] + [rng.uniform(-30, 30) for _ in range(100)]:
            assert float(G._atan(Decimal(repr(x)))) == pytest.approx(math.atan(x), abs=1e-12), x
        for x in [-1, -0.5, 0, 0.5, 0.999, 1] + [rng.uniform(-1, 1) for _ in range(100)]:
            assert float(G._asin(Decimal(repr(x)))) == pytest.approx(math.asin(x), abs=1e-9), x
        assert G._asin(Decimal(2)) == G._pi() / 2 and G._asin(Decimal(-2)) == -G._pi() / 2 and G._asin(Decimal(1)) == G._pi() / 2
        for y, x in [(1, 1), (1, -1), (-1, -1), (-1, 1), (0, 1), (0, -1), (1, 0), (-1, 0), (0, 0), (3, -4), (-5, 12), (1e-9, -1), (-1e-9, -1)] + [(rng.uniform(-9, 9), rng.uniform(-9, 9)) for _ in range(100)]:
            assert float(G._atan2(Decimal(repr(y)), Decimal(repr(x)))) == pytest.approx(math.atan2(y, x), abs=1e-12), (y, x)
        assert G._atan2(Decimal(0), Decimal(0)) == 0 and abs(G._atan2(Decimal(0), Decimal(-1)) - G._pi()) < D("1e-60")


def test_degrees_and_radians_are_inverse():
    with localcontext() as ctx:
        ctx.prec = G.PRECISION
        for deg in ("0", "90", "180", "-45", "360.5"):
            assert abs(G._degrees(G._radians(D(deg))) - D(deg)) < D("1e-60")
        assert abs(G._radians(D(180)) - G._pi()) < D("1e-60")


# ---------------------------------------------------------------- the sphere

def haversine(la1, lo1, la2, lo2):
    p1, p2, dl = map(math.radians, (la1, la2, lo2 - lo1))
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371008.8 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def bearing(la1, lo1, la2, lo2):
    p1, p2, dl = map(math.radians, (la1, la2, lo2 - lo1))
    return math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) % 360


def test_london_to_paris():
    r = G.great_circle("51.5074", "-0.1278", "48.8566", "2.3522")
    assert r["ok"] and float(r["distance_m"]) == pytest.approx(343556.5349, abs=0.001) and float(r["initial_bearing_degrees"]) == pytest.approx(148.1156, abs=0.0001)
    assert "sphere" in r["model"] and "half a percent" in r["model_error"]


def test_great_circle_against_an_independent_float_implementation():
    rng = random.Random(3)
    for _ in range(300):
        la1, la2 = rng.uniform(-89.9, 89.9), rng.uniform(-89.9, 89.9)
        lo1, lo2 = rng.uniform(-180, 180), rng.uniform(-180, 180)
        r = G.great_circle(repr(la1), repr(lo1), repr(la2), repr(lo2))
        assert float(r["distance_m"]) == pytest.approx(haversine(la1, lo1, la2, lo2), rel=1e-9, abs=1e-6)
        if haversine(la1, lo1, la2, lo2) > 100:
            b = float(r["initial_bearing_degrees"])
            assert min(abs(b - bearing(la1, lo1, la2, lo2)), 360 - abs(b - bearing(la1, lo1, la2, lo2))) < 1e-6


def test_great_circle_special_cases():
    same = G.great_circle("10", "20", "10", "20")
    assert float(same["distance_m"]) == 0 and float(same["initial_bearing_degrees"]) == 0
    half = math.pi * 6371008.8
    assert float(G.great_circle("0", "0", "0", "180")["distance_m"]) == pytest.approx(half, abs=1e-3)
    assert float(G.great_circle("90", "0", "-90", "0")["distance_m"]) == pytest.approx(half, abs=1e-3)
    assert float(G.great_circle("0", "0", "0", "90")["distance_m"]) == pytest.approx(half / 2, abs=1e-3) and float(G.great_circle("0", "0", "0", "90")["initial_bearing_degrees"]) == pytest.approx(90)
    assert float(G.great_circle("0", "0", "90", "0")["initial_bearing_degrees"]) == pytest.approx(0, abs=1e-9) and float(G.great_circle("0", "0", "-90", "0")["initial_bearing_degrees"]) == pytest.approx(180)
    assert float(G.great_circle("0", "0", "0", "-90")["initial_bearing_degrees"]) == pytest.approx(270)
    assert float(G.great_circle("0", "179", "0", "-179")["distance_m"]) == pytest.approx(haversine(0, 179, 0, -179), rel=1e-9)
    assert float(G.great_circle("90", "0", "90", "180")["distance_m"]) == pytest.approx(0, abs=1e-6)


def test_great_circle_errors():
    for bad in ("90.0001", "-90.1", "x", "", None, 45.0, True, "1e3", "\u00b2"):
        assert refuses(G.great_circle(bad, "0", "0", "0"), "bad_latitude") and refuses(G.great_circle("0", "0", bad, "0"), "bad_latitude"), bad
    for bad in ("180.0001", "-180.1", "x", "", None, 10.0, True):
        assert refuses(G.great_circle("0", bad, "0", "0"), "bad_longitude") and refuses(G.great_circle("0", "0", "0", bad), "bad_longitude"), bad
    assert G.great_circle("90", "180", "-90", "-180")["ok"] and G.great_circle("-90", "-180", "90", "180")["ok"]
    assert G.great_circle("3/2", "1e1", "0.5", "-1e1")["ok"]


def test_destination_against_the_formulas_and_round_trip():
    rng = random.Random(4)
    for _ in range(200):
        la, lo = rng.uniform(-80, 80), rng.uniform(-179, 179)
        b, d = rng.uniform(0, 360), rng.uniform(1000, 15_000_000)
        r = G.destination(repr(la), repr(lo), repr(b), repr(d))
        delta, p1, th = d / 6371008.8, math.radians(la), math.radians(b)
        p2 = math.asin(math.sin(p1) * math.cos(delta) + math.cos(p1) * math.sin(delta) * math.cos(th))
        l2 = math.radians(lo) + math.atan2(math.sin(th) * math.sin(delta) * math.cos(p1), math.cos(delta) - math.sin(p1) * math.sin(p2))
        assert float(r["latitude"]) == pytest.approx(math.degrees(p2), abs=1e-9)
        lon_ref = (math.degrees(l2) + 180) % 360 - 180
        assert min(abs(float(r["longitude"]) - lon_ref), 360 - abs(float(r["longitude"]) - lon_ref)) < 1e-9
        back = G.great_circle(repr(la), repr(lo), r["latitude"], r["longitude"])
        assert float(back["distance_m"]) == pytest.approx(d, abs=1e-5) and -180 <= float(r["longitude"]) < 180


def test_destination_special_cases():
    assert float(G.destination("0", "0", "90", "0")["longitude"]) == 0 and float(G.destination("10", "20", "45", "0")["latitude"]) == pytest.approx(10, abs=1e-12)
    east = G.destination("0", "179", "90", "200000")
    assert float(east["longitude"]) < -178 and float(east["latitude"]) == pytest.approx(0, abs=1e-9)
    assert float(G.destination("0", "0", "0", "10007557.221017962")["latitude"]) == pytest.approx(90, abs=1e-6)
    assert G.destination("10", "20", "-90", "1000")["longitude"] == G.destination("10", "20", "270", "1000")["longitude"] == G.destination("10", "20", "630", "1000")["longitude"]
    assert G.destination("0", "-180", "90", "1000")["ok"] and float(G.destination("0", "180", "0", "0")["longitude"]) == -180
    assert float(G.destination("0", "0", "180", repr(2 * math.pi * 6371008.8))["latitude"]) == pytest.approx(0, abs=1e-6)       # once round the Earth
    assert float(G.destination("0", "0", "180", "41000000")["latitude"]) == pytest.approx(-8.7213491, abs=1e-6)


def test_destination_errors_and_limits():
    assert refuses(G.destination("91", "0", "0", "1"), "bad_latitude") and refuses(G.destination("0", "181", "0", "1"), "bad_longitude")
    for bad in ("x", None, 1.5, "1000001", "-1000001", True):
        assert refuses(G.destination("0", "0", bad, "1"), "bad_bearing"), bad
    assert G.destination("0", "0", "1000000", "1")["ok"] and G.destination("0", "0", "-1000000", "1")["ok"]
    for bad in ("-1", "41000001", "x", None, 1.5):
        assert refuses(G.destination("0", "0", "0", bad), "bad_distance"), bad
    assert G.destination("0", "0", "0", "41000000")["ok"] and G.destination("0", "0", "0", "0")["ok"]


def test_travel_feasibility_follows_the_model_error_band():
    args = ("51.5074", "-0.1278", "48.8566", "2.3522")
    base = G.feasible_travel(*args, "3600", "10")
    shortest, longest = Fraction(base["shortest_possible_m"]), Fraction(base["longest_possible_m"])
    dist = Fraction(base["distance_m"])
    assert shortest == pytest.approx(float(dist) * 0.995, rel=1e-12) and longest == pytest.approx(float(dist) * 1.005, rel=1e-12) and base["verdict"] == "impossible" and Fraction(base["reach_m"]) == 36000
    for speed, verdict in (("10", "impossible"), ("94", "impossible"), ("94.9", "impossible"), ("95", "unclear"), ("95.5", "unclear"), ("95.91", "possible"), ("96", "possible"), ("300", "possible")):
        assert G.feasible_travel(*args, "3600", speed)["verdict"] == verdict, speed
    lo, hi = base["speed_needed_mps"]
    assert float(lo) == pytest.approx(float(shortest) / 3600, rel=1e-12) and float(hi) == pytest.approx(float(longest) / 3600, rel=1e-12)
    assert base["assumptions"] and "arithmetic" in base["notes"][0]
    same = G.feasible_travel("1", "1", "1", "1", "1", "1")
    assert same["verdict"] == "possible" and float(same["distance_m"]) == 0


def test_travel_feasibility_errors():
    a = ("0", "0", "1", "1")
    for bad in ("0", "-5", "1000000001", "x", None, 5.0):
        assert refuses(G.feasible_travel(*a, bad, "10"), "bad_seconds"), bad
    for bad in ("0", "-1", "1000001", "x", None, 5.0):
        assert refuses(G.feasible_travel(*a, "10", bad), "bad_speed"), bad
    assert G.feasible_travel(*a, "1000000000", "1000000")["ok"] and G.feasible_travel(*a, "1e-3", "1e-3")["ok"]
    assert refuses(G.feasible_travel("91", "0", "1", "1", "10", "10"), "bad_latitude") and refuses(G.feasible_travel("0", "0", "1", "181", "10", "10"), "bad_longitude")
    assert refuses(G.feasible_travel("0", "181", "1", "1", "10", "10"), "bad_longitude") and refuses(G.feasible_travel("0", "0", "91", "1", "10", "10"), "bad_latitude")


# ---------------------------------------------------------------- exact plane geometry

SQUARE = [[0, 0], [4, 0], [4, 3], [0, 3]]


def float_area(pts):
    return abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2


def test_polygon_area_known_shapes():
    r = G.polygon_area(SQUARE)
    assert r == {"ok": True, "area": {"exact": "12", "decimal": "12"}, "orientation": "counterclockwise", "corners": 4}
    assert G.polygon_area(SQUARE[::-1])["orientation"] == "clockwise" and G.polygon_area(SQUARE[::-1])["area"]["exact"] == "12"
    assert G.polygon_area([[0, 0], [1, 0], [0, 1]])["area"]["exact"] == "1/2"
    assert G.polygon_area([[0, 0], [4, 0], [4, 4], [2, 1], [0, 4]])["area"]["exact"] == "10"          # a concave arrow
    assert G.polygon_area([["0.5", "0"], ["3/2", "0"], ["1", "1e0"]])["area"]["exact"] == "1/2"
    assert G.polygon_area([[0, 0], [2, 0], [2, 1], [1, 1], [1, 2], [0, 2]])["area"]["exact"] == "3"      # an L-shape


def test_polygon_area_against_a_float_shoelace_on_random_star_polygons():
    rng = random.Random(5)
    for _ in range(100):
        n = rng.randint(3, 12)
        angles = sorted(rng.sample(range(360), n))
        pts = [[round(rng.randint(5, 50) * math.cos(math.radians(a)) * 100) / 100 if False else int(rng.randint(5, 50) * 1000 * math.cos(math.radians(a))),
                int(rng.randint(5, 50) * 1000 * math.sin(math.radians(a)))] for a in angles]
        r = G.polygon_area(pts)
        if r["ok"]:
            assert float(Fraction(r["area"]["exact"])) == pytest.approx(float_area(pts), rel=1e-12)
        else:
            assert r["error"] == "not_simple"


@pytest.mark.parametrize("pts,why", [
    ([[0, 0], [2, 2], [2, 0], [0, 2]], "two sides meet"),                       # a bow-tie
    ([[0, 0], [0, 0], [1, 0], [0, 1]], "a repeated corner"),
    ([[0, 0], [4, 0], [2, 0]], "two neighbouring sides overlap"),               # doubles back
    ([[0, 0], [1, 0], [2, 0]], "two neighbouring sides overlap"),
    ([[0, 0], [4, 0], [4, 4], [2, 0], [0, 4]], "two sides meet"),               # a corner touches a side
    ([[0, 0], [4, 0], [4, 4], [0, 4], [4, 0], [5, 5]], "two sides meet"),
    ([[0, 0], [2, 0], [1, 0], [1, 1]], "two neighbouring sides overlap"),
])
def test_a_polygon_that_crosses_or_touches_itself_is_refused(pts, why):
    r = G.polygon_area(pts)
    assert r == {"ok": False, "error": "not_simple", "reason": why}


def test_polygon_limits_and_errors():
    big = [[i, i * i] for i in range(500)]
    assert G.polygon_area(big)["ok"] and G.polygon_area(big)["corners"] == 500 and refuses(G.polygon_area(big + [[500, 250000]]), "bad_polygon")
    for bad in ([], [[0, 0], [1, 1]], None, "abc", 5, [[0, 0], [1, 1], "x"], [[0, 0], [1, 1], [1]], [[0, 0], [1, 1], [1, 2, 3]], [[0, 0], [1, 1], [1, 0.5]], [[0, 0], [1, 1], [None, 1]]):
        assert refuses(G.polygon_area(bad), "bad_polygon"), bad
    assert G.polygon_area([[0, 0], [10 ** 12, 0], [0, 10 ** 12]])["ok"] and refuses(G.polygon_area([[0, 0], [10 ** 12 + 1, 0], [0, 1]]), "bad_polygon")
    assert refuses(G.polygon_area([[0, 0], [-10 ** 12 - 1, 0], [0, 1]]), "bad_polygon")


def classify(a, b, c, d):
    """An independent classification of two segments, with exact fractions: the points they share, taken from the line equations."""
    def sub(p, q):
        return (p[0] - q[0], p[1] - q[1])
    r, s = sub(b, a), sub(d, c)
    denom = r[0] * s[1] - r[1] * s[0]
    qp = sub(c, a)
    if denom != 0:
        t = Fraction(qp[0] * s[1] - qp[1] * s[0], denom)
        u = Fraction(qp[0] * r[1] - qp[1] * r[0], denom)
        if 0 <= t <= 1 and 0 <= u <= 1:
            return "cross" if 0 < t < 1 and 0 < u < 1 else "touch"
        return "none"
    if qp[0] * r[1] - qp[1] * r[0] != 0 and (r != (0, 0)):
        return "none"
    if r == (0, 0) and s == (0, 0):
        return "touch" if a == c else "none"
    if r == (0, 0):
        return "touch" if (qp[0] * s[1] - qp[1] * s[0] == 0 and min(c[0], d[0]) <= a[0] <= max(c[0], d[0]) and min(c[1], d[1]) <= a[1] <= max(c[1], d[1])) else "none"
    # parallel and on one line: compare the stretches along the segment direction
    length2 = r[0] * r[0] + r[1] * r[1]
    t0 = Fraction(qp[0] * r[0] + qp[1] * r[1], length2)
    t1 = t0 + Fraction(s[0] * r[0] + s[1] * r[1], length2)
    lo, hi = max(0, min(t0, t1)), min(1, max(t0, t1))
    return "none" if hi < lo else "touch" if hi == lo else "overlap"


def test_segment_intersection_on_every_quadruple_of_a_small_grid():
    grid = [(x, y) for x in range(3) for y in range(3)]
    seen = set()
    for a, b, c, d in itertools.product(grid, repeat=4):
        got = G.segments_intersect(list(a), list(b), list(c), list(d))["relation"]
        assert got == classify(a, b, c, d), (a, b, c, d)
        seen.add(got)
    assert seen == set(G.RELATIONS)


def test_segment_intersection_with_fractions_and_errors():
    assert G.segments_intersect(["0", "0"], ["1", "1"], ["0", "1"], ["1", "0"])["relation"] == "cross"
    assert G.segments_intersect(["0.5", "0"], ["1", "0"], ["1", "0"], ["3/2", "0"])["relation"] == "touch"
    assert G.segments_intersect([0, 0], [4, 0], [2, 0], [6, 0])["relation"] == "overlap" and G.segments_intersect([0, 0], [1, 0], [2, 0], [3, 0])["relation"] == "none"
    assert G.segments_intersect([0, 0], [0, 4], [0, 2], [0, 6])["relation"] == "overlap" and G.segments_intersect([0, 0], [0, 1], [0, 1], [0, 2])["relation"] == "touch"
    assert G.segments_intersect([0, 0], [4, 4], [1, 1], [2, 2])["relation"] == "overlap" and "Exact" in G.segments_intersect([0, 0], [1, 1], [2, 2], [3, 3])["notes"][0]
    for bad in (None, [1], [1, 2, 3], "ab", [1, "x"], [1.5, 2]):
        assert refuses(G.segments_intersect(bad, [1, 1], [2, 2], [3, 3]), "bad_point"), bad
        assert refuses(G.segments_intersect([0, 0], [1, 1], [2, 2], bad), "bad_point"), bad


def winding_position(p, poly):
    """An independent test: the winding number with exact cross products, and an explicit boundary check."""
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        cr = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        if cr == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]):
            return "boundary"
    wn = 0
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        cr = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        if a[1] <= p[1] < b[1] and cr > 0:
            wn += 1
        elif b[1] <= p[1] < a[1] and cr < 0:
            wn -= 1
    return "inside" if wn else "outside"


@pytest.mark.parametrize("poly", [SQUARE, [[0, 0], [4, 0], [2, 3]], [[0, 0], [4, 0], [4, 4], [2, 1], [0, 4]], [[0, 0], [4, 0], [4, 1], [1, 1], [1, 4], [0, 4]], [[0, 4], [2, 0], [4, 4], [2, 2]]])
def test_point_in_polygon_on_a_grid_against_a_winding_number(poly):
    for x in range(-1, 6):
        for y in range(-1, 6):
            for scale in (1, 2):
                p = [Fraction(x, scale), Fraction(y, scale)]
                assert G.point_in_polygon(p, poly)["position"] == winding_position(p, poly), (poly, p)


def test_point_in_polygon_special_cases_and_errors():
    assert G.point_in_polygon([2, 1], SQUARE)["position"] == "inside" and G.point_in_polygon([4, 1], SQUARE)["position"] == "boundary" and G.point_in_polygon([0, 0], SQUARE)["position"] == "boundary"
    assert G.point_in_polygon([5, 1], SQUARE)["position"] == "outside" and G.point_in_polygon([-1, -1], SQUARE)["position"] == "outside"
    assert G.point_in_polygon(["0.5", "0.5"], SQUARE[::-1])["position"] == "inside" and G.point_in_polygon([2, 3], SQUARE)["position"] == "boundary"
    assert G.point_in_polygon([2, 2], [[0, 0], [4, 0], [4, 4], [2, 1], [0, 4]])["position"] == "outside"      # in the notch of the arrow
    assert refuses(G.point_in_polygon("x", SQUARE), "bad_point") and refuses(G.point_in_polygon([1], SQUARE), "bad_point") and refuses(G.point_in_polygon([1, 1], [[0, 0], [1, 1]]), "bad_polygon")
    assert refuses(G.point_in_polygon([1, 1], None), "bad_polygon") and refuses(G.point_in_polygon([1, 1], [[0, 0]] * 501), "bad_polygon") and G.point_in_polygon([1, 1], [[0, 0], [1, 1], [0, 1]] * 100)["ok"]


def test_two_lines_meet_exactly():
    r = G.triangulate([0, 0], [1, 1], [4, 0], [-1, 1])
    assert r["relation"] == "meet" and [x["exact"] for x in r["point"]] == ["2", "2"] and r["t"]["exact"] == "2" and r["s"]["exact"] == "2" and r["ahead_of_both"] is True
    behind = G.triangulate([0, 0], [1, 0], [5, 3], [0, 1])
    assert behind["point"][0]["exact"] == "5" and behind["point"][1]["exact"] == "0" and behind["t"]["exact"] == "5" and behind["s"]["exact"] == "-3" and behind["ahead_of_both"] is False
    third = G.triangulate([0, 0], [1, 0], [3, 3], [0, -1])
    assert third["point"][1]["exact"] == "0" and third["ahead_of_both"] is True
    only_first_behind = G.triangulate([5, 0], [1, 0], [0, 3], [0, -1])
    assert only_first_behind["t"]["exact"] == "-5" and only_first_behind["s"]["exact"] == "3" and only_first_behind["ahead_of_both"] is False
    frac = G.triangulate(["0", "0"], ["3", "1"], ["1", "0"], ["1", "2"])
    assert [x["exact"] for x in frac["point"]] == ["6/5", "2/5"]
    assert G.triangulate([0, 0], [1, 1], [1, 1], [2, 2])["relation"] == "same_line" and G.triangulate([0, 0], [1, 1], [1, 0], [2, 2])["relation"] == "parallel"
    assert G.triangulate([0, 0], [1, 0], [0, 1], [-3, 0])["relation"] == "parallel" and G.triangulate([0, 0], [1, 0], [5, 0], [-3, 0])["relation"] == "same_line"


def test_triangulation_against_a_plain_solution_of_the_two_equations():
    rng = random.Random(6)
    for _ in range(300):
        p1, p2 = [rng.randint(-20, 20), rng.randint(-20, 20)], [rng.randint(-20, 20), rng.randint(-20, 20)]
        d1, d2 = [rng.randint(-5, 5), rng.randint(-5, 5)], [rng.randint(-5, 5), rng.randint(-5, 5)]
        r = G.triangulate(p1, d1, p2, d2)
        if d1 == [0, 0] or d2 == [0, 0]:
            assert refuses(r, "bad_direction")
            continue
        det = d1[0] * (-d2[1]) - (-d2[0]) * d1[1]
        if det == 0:
            assert r["relation"] in ("parallel", "same_line")
            continue
        rhs = (p2[0] - p1[0], p2[1] - p1[1])
        t = Fraction(rhs[0] * (-d2[1]) - (-d2[0]) * rhs[1], det)
        s = Fraction(d1[0] * rhs[1] - d1[1] * rhs[0], det)
        assert Fraction(r["t"]["exact"]) == t and Fraction(r["s"]["exact"]) == s and Fraction(r["point"][0]["exact"]) == p1[0] + t * d1[0] and Fraction(r["point"][1]["exact"]) == p1[1] + t * d1[1]
        assert Fraction(r["point"][0]["exact"]) == p2[0] + s * d2[0] and r["ahead_of_both"] == (t >= 0 and s >= 0)


def test_triangulation_errors():
    for bad in (None, [1], "x", [1, "y"]):
        assert refuses(G.triangulate(bad, [1, 0], [0, 1], [0, 1]), "bad_point") and refuses(G.triangulate([0, 0], [1, 0], bad, [0, 1]), "bad_point"), bad
        assert refuses(G.triangulate([0, 0], bad, [0, 1], [0, 1]), "bad_direction") and refuses(G.triangulate([0, 0], [1, 0], [0, 1], bad), "bad_direction"), bad
    assert refuses(G.triangulate([0, 0], [0, 0], [0, 1], [1, 0]), "bad_direction") and refuses(G.triangulate([0, 0], [1, 0], [0, 1], [0, 0]), "bad_direction")


def test_the_plane_distance():
    r = G.distance([0, 0], [3, 4])
    assert r["distance_squared"]["exact"] == "25" and r["distance"] == "5" and "approximate" in r["method"]
    rng = random.Random(7)
    for _ in range(100):
        a, b = [rng.randint(-1000, 1000) for _ in range(2)], [rng.randint(-1000, 1000) for _ in range(2)]
        assert float(G.distance(a, b)["distance"]) == pytest.approx(math.hypot(a[0] - b[0], a[1] - b[1]), rel=1e-14)
    assert G.distance(["1/2", "0"], ["0", "0"])["distance"] == "0.5" and G.distance([1, 1], [1, 1])["distance"] == "0"
    assert refuses(G.distance("x", [1, 1]), "bad_point") and refuses(G.distance([1, 1], [1]), "bad_point") and refuses(G.distance([1, 1], [1, 1.5]), "bad_point")
    assert G.distance([0, 0], [10 ** 12, 10 ** 12])["ok"] and refuses(G.distance([0, 0], [10 ** 12 + 1, 0]), "bad_point")


# ---------------------------------------------------------------- the module as a whole

def test_nothing_raises_on_random_input():
    rng = random.Random(8)
    pool = ["0", "1", "-1", "90", "-90", "180", "181", "1/2", "1e3", "x", "", None, True, 0, 1, 2.5, "\u00b2", "9" * 40, [], {}, [0, 0], [1, 2], ["1", "x"], [[0, 0], [1, 0], [0, 1]], "1e999", "1/0"]
    funcs = {n: f for n, f in inspect.getmembers(G, inspect.isfunction) if not n.startswith("_") and f.__module__ == G.__name__}
    assert sorted(funcs) == ["destination", "distance", "feasible_travel", "great_circle", "point_in_polygon", "polygon_area", "segments_intersect", "triangulate"]
    for _ in range(600):
        for f in funcs.values():
            n = len([p for p in inspect.signature(f).parameters.values() if p.default is p.empty])
            r = f(*[rng.choice(pool) for _ in range(n)])
            assert isinstance(r, dict) and isinstance(r["ok"], bool) and (r["ok"] or isinstance(r["error"], str))


def test_the_limits_are_the_ones_in_the_code():
    assert (G.MAX_POINTS, G.MAX_ABS, G.MAX_DISTANCE_M, G.MAX_ANGLE, G.PRECISION) == (500, 10 ** 12, 41_000_000, 10 ** 6, 70)
    assert G.EARTH_RADIUS_M == Decimal("6371008.8") and G.MODEL_ERROR == Fraction(5, 1000) and G.RELATIONS == ("none", "touch", "cross", "overlap")


def test_the_module_is_plain_code():
    src = inspect.getsource(G)
    for word in ("requests", "urllib", "socket", "subprocess", "import random", "import math", "float(", "ev" + "al(", "os.environ", "numpy", "scipy"):
        assert word not in src, word


def test_wrapping_works_for_negative_numbers_as_well():
    with localcontext() as ctx:
        ctx.prec = G.PRECISION
        for x, low, period, want in (("-31", "0", "360", "329"), ("360", "0", "360", "0"), ("-360", "0", "360", "0"), ("725", "0", "360", "5"), ("-190", "-180", "360", "170"),
                                      ("180", "-180", "360", "-180"), ("179.5", "-180", "360", "179.5"), ("-180", "-180", "360", "-180"), ("-540", "-180", "360", "-180")):
            assert G._wrap(D(x), D(low), D(period)) == D(want), (x, low)


def test_every_bearing_and_longitude_is_in_range():
    rng = random.Random(9)
    for _ in range(300):
        la1, la2 = rng.uniform(-89, 89), rng.uniform(-89, 89)
        lo1, lo2 = rng.uniform(-180, 180), rng.uniform(-180, 180)
        r = G.great_circle(repr(la1), repr(lo1), repr(la2), repr(lo2))
        assert 0 <= float(r["initial_bearing_degrees"]) < 360
        d = G.destination(repr(la1), repr(lo1), repr(rng.uniform(-1000, 1000)), repr(rng.uniform(0, 41_000_000)))
        assert -180 <= float(d["longitude"]) < 180 and -90 <= float(d["latitude"]) <= 90
    west = G.great_circle("0", "0", "0", "-10")
    assert float(west["initial_bearing_degrees"]) == pytest.approx(270)


def test_opposite_points_never_fail_even_when_rounding_pushes_the_value_past_one():
    r = G.great_circle("88.32", "111.54", "-88.32", "-68.46")                    # this pair made the square root of a negative number without the clamp
    assert r["ok"] and float(r["distance_m"]) == pytest.approx(math.pi * 6371008.8, abs=1e-3)
    rng = random.Random(10)
    for _ in range(150):
        la, lo = Fraction(rng.randint(-8999, 8999), 100), Fraction(rng.randint(-17999, 17999), 100)
        lo2 = lo + 180 if lo < 0 else lo - 180
        r = G.great_circle(str(float(la)), str(float(lo)), str(float(-la)), str(float(lo2)))
        assert r["ok"] and float(r["distance_m"]) == pytest.approx(math.pi * 6371008.8, abs=1e-3)


def test_the_travel_verdict_at_the_exact_edges_of_the_band(monkeypatch):
    monkeypatch.setattr(G, "_great_circle", lambda *a: (Decimal(1000), Decimal(0)))
    go = lambda speed: G.feasible_travel("0", "0", "1", "1", "1", speed)
    assert go("994.99")["verdict"] == "impossible" and go("995")["verdict"] == "unclear" and go("1004.99")["verdict"] == "unclear"
    assert go("1005")["verdict"] == "possible" and go("1005.01")["verdict"] == "possible"
    assert G.feasible_travel("0", "0", "1", "1", "2", "497.5")["verdict"] == "unclear" and G.feasible_travel("0", "0", "1", "1", "2", "502.5")["verdict"] == "possible"
    r = go("1000")
    assert [Fraction(x) for x in r["speed_needed_mps"]] == [995, 1005] and Fraction(r["shortest_possible_m"]) == 995 and Fraction(r["longest_possible_m"]) == 1005 and Fraction(r["reach_m"]) == 1000


def test_a_number_too_long_to_print_is_shown_as_such():
    assert G._num(Fraction(2 ** 12000 - 1, 2 ** 12000 - 3))["exact"] != "too large to show"
    assert G._num(Fraction(2 ** 12000 + 1, 2 ** 12000 - 3))["exact"] == "too large to show" and G._num(Fraction(2 ** 12000 - 1, 2 ** 12000 + 3))["exact"] == "too large to show"
    assert G._num(Fraction(2 ** 12000))["exact"] == "too large to show" and G._num(Fraction(2 ** 11999))["exact"] != "too large to show"
    squares = G.distance([0, 0], [10 ** 12, 1])["distance_squared"]
    assert squares["exact"] == str(10 ** 24 + 1)
