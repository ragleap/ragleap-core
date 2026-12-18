"""AI court mathematics: geometry, trigonometry and place calculations (#1976, part of the toolkit #1973).

Plain code, standard library only. Plane geometry is EXACT (fractions): areas, crossings, containment, intersections of lines. Anything
that needs a square root or a trigonometric function (distances, bearings, great circles) is computed with 70 digits of precision by series
written here (no floats) and said to be approximate. Coordinates and numbers are whole numbers, fractions or decimals written as text;
a float is refused because it is not exact. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

What this does and does not do: it answers geometric questions about numbers that are given to it. The model of the Earth is a sphere
(radius 6371008.8 m), so a distance can differ from the true surface distance by up to half a percent; the feasibility check allows for
that and says "unclear" when the answer depends on it. A speed limit is an assumption of the caller. Nothing here finds a person or a place.
"""
from decimal import ROUND_FLOOR, Decimal, localcontext
from fractions import Fraction

from core.court import forensics

MAX_POINTS = 500
MAX_ABS = 10 ** 12
MAX_DISTANCE_M = 41_000_000
MAX_ANGLE = 10 ** 6
PRECISION = 70
EARTH_RADIUS_M = Decimal("6371008.8")
MODEL_ERROR = Fraction(5, 1000)
RELATIONS = ("none", "touch", "cross", "overlap")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value: Fraction) -> dict:
    big = max(value.numerator.bit_length(), value.denominator.bit_length()) > 12_000
    exact = "too large to show" if big else (str(value.numerator) if value.denominator == 1 else "%d/%d" % (value.numerator, value.denominator))
    return {"exact": exact, "decimal": forensics.decimal_string(value, 12)}


def _dec(value: Decimal) -> str:
    return format(+value, ".15g")


def _coordinate(raw):
    v = forensics.parse_number(raw)
    return v if v is not None and abs(v) <= MAX_ABS else None


def _point(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    x, y = _coordinate(raw[0]), _coordinate(raw[1])
    return None if x is None or y is None else (x, y)


def _points(raw, low=1):
    if not isinstance(raw, (list, tuple)) or not low <= len(raw) <= MAX_POINTS:
        return None
    pts = [_point(p) for p in raw]
    return None if any(p is None for p in pts) else pts


def _cross(o, a, b) -> Fraction:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _sign(v) -> int:
    return (v > 0) - (v < 0)


# ---------------------------------------------------------------- exact plane geometry

def _within(p, q, r) -> bool:
    """r lies in the bounding box of the segment p-q (used only when r is on the line through p and q)."""
    return min(p[0], q[0]) <= r[0] <= max(p[0], q[0]) and min(p[1], q[1]) <= r[1] <= max(p[1], q[1])


def _relation(a, b, c, d) -> str:
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if _sign(d1) * _sign(d2) < 0 and _sign(d3) * _sign(d4) < 0:
        return "cross"
    meets = (d1 == 0 and _within(c, d, a)) or (d2 == 0 and _within(c, d, b)) or (d3 == 0 and _within(a, b, c)) or (d4 == 0 and _within(a, b, d))
    if not meets:
        return "none"
    if d1 == d2 == 0:                                # c-d passes through both a and b (all four points on one line): do they share a stretch or only a point?   # (d1 == d2 != 0 cannot get here: parallel lines that do not meet returned above)
        axis = 0 if max(a[0], b[0], c[0], d[0]) - min(a[0], b[0], c[0], d[0]) else 1
        lo = max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        hi = min(max(a[axis], b[axis]), max(c[axis], d[axis]))
        return "overlap" if hi > lo else "touch"
    return "touch"


def segments_intersect(a, b, c, d) -> dict:
    """How the segments a-b and c-d meet: `none`, `touch` (they meet in exactly one point that is an end of at least one segment), `cross`
    (their insides cross in one point) or `overlap` (they share a stretch)."""
    pts = [_point(p) for p in (a, b, c, d)]
    if any(p is None for p in pts):
        return _fail("bad_point")
    return {"ok": True, "relation": _relation(*pts), "notes": ["Exact: no rounding is involved."]}


def _simple(pts):
    """(True, None) when the closed polygon does not cross or touch itself, else (False, reason)."""
    n = len(pts)
    if any(pts[i] == pts[(i + 1) % n] for i in range(n)):
        return False, "a repeated corner"
    for i in range(n):
        for j in range(i + 1, n):
            a, b, c, d = pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]
            rel = _relation(a, b, c, d)
            if j == i + 1 or (i == 0 and j == n - 1):          # edges that share a corner may only touch at that corner
                if rel != "touch":
                    return False, "two neighbouring sides overlap"
            elif rel != "none":
                return False, "two sides meet"
    return True, None


def polygon_area(points) -> dict:
    """Exact area of a simple polygon (shoelace formula) and its orientation. A polygon that crosses or touches itself, or has fewer than
    three corners, is refused: its signed area does not mean an area."""
    pts = _points(points, 3)
    if pts is None:
        return _fail("bad_polygon")
    simple, why = _simple(pts)
    if not simple:
        return _fail("not_simple", reason=why)
    twice = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))
    return {"ok": True, "area": _num(abs(twice) / 2), "orientation": "counterclockwise" if twice > 0 else "clockwise", "corners": len(pts)}


def point_in_polygon(point, polygon) -> dict:
    """Where a point lies compared with a polygon (any closed polygon): `inside`, `outside` or `boundary` (on a side or a corner). Exact."""
    p, pts = _point(point), _points(polygon, 3)
    if p is None:
        return _fail("bad_point")
    if pts is None:
        return _fail("bad_polygon")
    inside, n = False, len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        if _cross(a, b, p) == 0 and _within(a, b, p):
            return {"ok": True, "position": "boundary"}
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):       # (a point on a side was returned above, so < and <= agree; counting the crossings to the left instead of the right gives the same parity for a closed polygon)
            inside = not inside
    return {"ok": True, "position": "inside" if inside else "outside"}


def triangulate(p1, d1, p2, d2) -> dict:
    """Where two lines meet: the line through p1 with direction d1 and the line through p2 with direction d2 (directions are vectors, not
    angles, so the answer is exact). `ahead_of_both` says whether the meeting point lies in the direction of both vectors (for rays, as in
    two sightings). Parallel lines give `parallel` or `same_line`."""
    a, u, b, v = _point(p1), _point(d1), _point(p2), _point(d2)
    if a is None or b is None:
        return _fail("bad_point")
    if u is None or v is None or u == (0, 0) or v == (0, 0):
        return _fail("bad_direction")
    det = u[0] * v[1] - u[1] * v[0]
    gap = (b[0] - a[0], b[1] - a[1])
    if det == 0:
        return {"ok": True, "relation": "same_line" if gap[0] * u[1] - gap[1] * u[0] == 0 else "parallel"}
    t = (gap[0] * v[1] - gap[1] * v[0]) / det
    s = (gap[0] * u[1] - gap[1] * u[0]) / det
    return {"ok": True, "relation": "meet", "point": [_num(a[0] + t * u[0]), _num(a[1] + t * u[1])], "t": _num(t), "s": _num(s),
            "ahead_of_both": t >= 0 and s >= 0}


def distance(p, q) -> dict:
    """Straight-line distance in the plane: the exact square and the distance (a square root, approximate, 70 digits)."""
    a, b = _point(p), _point(q)
    if a is None or b is None:
        return _fail("bad_point")
    sq = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2
    with localcontext() as ctx:
        ctx.prec = PRECISION
        root = (Decimal(sq.numerator) / Decimal(sq.denominator)).sqrt()
    return {"ok": True, "distance_squared": _num(sq), "distance": _dec(root), "method": "square root with 70 digits, approximate"}


# ---------------------------------------------------------------- trigonometry with decimals (no floats)

_PI = {}


def _tiny():
    return Decimal(10) ** -(PRECISION + 8)


def _atan_series(x: Decimal) -> Decimal:
    """atan(x) for |x| <= 1/2 by its Taylor series."""
    total, term, k, sq = x, x, 0, x * x
    while abs(term) > _tiny():
        k += 1
        term = -term * sq
        total += term / (2 * k + 1)
    return total


def _pi() -> Decimal:
    if "v" not in _PI:
        with localcontext() as ctx:
            ctx.prec = PRECISION + 12
            _PI["v"] = 16 * _atan_series(Decimal(1) / 5) - 4 * _atan_series(Decimal(1) / 239)       # Machin's formula
    return _PI["v"]


def _wrap(x: Decimal, low: Decimal, period: Decimal) -> Decimal:
    """x moved by whole periods into [low, low + period). (Decimal's own % and // cut towards zero, which is wrong for negative numbers.)"""
    return x - period * ((x - low) / period).to_integral_value(rounding=ROUND_FLOOR)


def _sincos(x: Decimal):
    """(sin x, cos x): reduce to [-pi, pi), then the Taylor series."""
    pi = _pi()
    x = _wrap(x, -pi, 2 * pi)
    sin, cos, term_s, term_c, k = x, Decimal(1), x, Decimal(1), 0
    sq = x * x
    while abs(term_s) > _tiny() or abs(term_c) > _tiny():       # (the two terms differ by one factor: stopping on the sine alone would change the result only beyond the 77th digit)
        k += 1
        term_c = -term_c * sq / ((2 * k - 1) * (2 * k))
        term_s = -term_s * sq / ((2 * k) * (2 * k + 1))
        cos += term_c
        sin += term_s
    return sin, cos


def _atan(x: Decimal) -> Decimal:
    if x > 1:                                            # atan(x) = pi/2 - atan(1/x)  (a limit anywhere from 1 to 2 gives the same value: it only picks the faster route;
        return _pi() / 2 - _atan(1 / x)                  #  large negative numbers go through the shrinking below, which is just as exact)
    for _ in range(3):                                   # atan(x) = 2 atan(x / (1 + sqrt(1 + x^2))): shrink the argument, then double back
        x = x / (1 + (1 + x * x).sqrt())
    return 8 * _atan_series(x)


def _atan2(y: Decimal, x: Decimal) -> Decimal:
    pi = _pi()
    if x > 0:
        return _atan(y / x)
    if x < 0:
        return _atan(y / x) + (pi if y >= 0 else -pi)
    return pi / 2 if y > 0 else -pi / 2 if y < 0 else Decimal(0)


def _asin(x: Decimal) -> Decimal:
    if x >= 1:
        return _pi() / 2
    if x <= -1:
        return -_pi() / 2
    return _atan(x / (1 - x * x).sqrt())


def _radians(deg: Decimal) -> Decimal:
    return deg * _pi() / 180


def _degrees(rad: Decimal) -> Decimal:
    return rad * 180 / _pi()


def _as_decimal(f: Fraction) -> Decimal:
    return Decimal(f.numerator) / Decimal(f.denominator)


# ---------------------------------------------------------------- the Earth as a sphere

def _latlon(lat, lon):
    la, lo = forensics.parse_number(lat), forensics.parse_number(lon)
    if la is None or not -90 <= la <= 90:
        return _fail("bad_latitude")
    if lo is None or not -180 <= lo <= 180:
        return _fail("bad_longitude")
    return la, lo


def _great_circle(la1, lo1, la2, lo2):
    """(distance in metres, initial bearing in degrees [0, 360)) between two points, as Decimals."""
    p1, p2 = _radians(_as_decimal(la1)), _radians(_as_decimal(la2))
    dl = _radians(_as_decimal(lo2 - lo1))
    s1, c1 = _sincos(p1)
    s2, c2 = _sincos(p2)
    sd, cd = _sincos(dl)
    sh_p, _ = _sincos((p2 - p1) / 2)
    sh_l, _ = _sincos(dl / 2)
    a = sh_p * sh_p + c1 * c2 * sh_l * sh_l
    a = min(Decimal(1), max(Decimal(0), a))                     # rounding can push the value just past 1 for opposite points: the square root below would fail
    dist = EARTH_RADIUS_M * 2 * _atan2(a.sqrt(), (1 - a).sqrt())
    bearing = _degrees(_atan2(sd * c2, c1 * s2 - s1 * c2 * cd))
    return dist, _wrap(bearing, Decimal(0), Decimal(360))


def great_circle(lat1, lon1, lat2, lon2) -> dict:
    """The distance along the surface of a sphere between two places (latitude and longitude in degrees) and the initial bearing from the
    first to the second (degrees clockwise from north). The sphere has radius 6371008.8 m: the true distance can differ by up to half a percent."""
    first, second = _latlon(lat1, lon1), _latlon(lat2, lon2)
    if isinstance(first, dict):
        return first
    if isinstance(second, dict):
        return second
    with localcontext() as ctx:
        ctx.prec = PRECISION
        dist, bearing = _great_circle(*first, *second)
    return {"ok": True, "distance_m": _dec(dist), "initial_bearing_degrees": _dec(bearing), "model": "sphere of radius 6371008.8 m, 70 digits, approximate",
            "model_error": "up to half a percent of the distance (the Earth is not a sphere)"}


def destination(lat, lon, bearing_degrees, distance_m) -> dict:
    """The place reached by going `distance_m` metres from a start along a bearing (degrees clockwise from north) on the sphere."""
    start = _latlon(lat, lon)
    if isinstance(start, dict):
        return start
    b = forensics.parse_number(bearing_degrees)
    d = forensics.parse_number(distance_m)
    if b is None or abs(b) > MAX_ANGLE:
        return _fail("bad_bearing")
    if d is None or not 0 <= d <= MAX_DISTANCE_M:
        return _fail("bad_distance")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        p1, l1 = _radians(_as_decimal(start[0])), _radians(_as_decimal(start[1]))
        theta = _radians(_as_decimal(b))
        delta = _as_decimal(d) / EARTH_RADIUS_M
        s1, c1 = _sincos(p1)
        sd, cd = _sincos(delta)
        st, ct = _sincos(theta)
        p2 = _asin(s1 * cd + c1 * sd * ct)
        s2, _ = _sincos(p2)
        l2 = l1 + _atan2(st * sd * c1, cd - s1 * s2)
        lon2 = _wrap(_degrees(l2), Decimal(-180), Decimal(360))
        lat2 = _degrees(p2)
    return {"ok": True, "latitude": _dec(lat2), "longitude": _dec(lon2), "model": "sphere of radius 6371008.8 m, 70 digits, approximate"}


def feasible_travel(from_lat, from_lon, to_lat, to_lon, seconds, max_speed_mps) -> dict:
    """Could someone be at the first place and then at the second `seconds` later, if they cannot move faster than `max_speed_mps`
    (metres per second, the caller's assumption)? The answer allows for the model error of the sphere: `impossible` only when even the
    shortest possible distance is too far, `possible` only when even the longest possible distance can be covered, otherwise `unclear`."""
    first, second = _latlon(from_lat, from_lon), _latlon(to_lat, to_lon)
    if isinstance(first, dict):
        return first
    if isinstance(second, dict):
        return second
    t, v = forensics.parse_number(seconds), forensics.parse_number(max_speed_mps)
    if t is None or not 0 < t <= 10 ** 9:
        return _fail("bad_seconds")
    if v is None or not 0 < v <= 10 ** 6:
        return _fail("bad_speed")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        dist, _ = _great_circle(*first, *second)
        reach = _as_decimal(v) * _as_decimal(t)
        shortest, longest = dist * (1 - _as_decimal(MODEL_ERROR)), dist * (1 + _as_decimal(MODEL_ERROR))
        verdict = "impossible" if shortest > reach else "possible" if longest <= reach else "unclear"
        need_min, need_max = shortest / _as_decimal(t), longest / _as_decimal(t)
    return {"ok": True, "verdict": verdict, "distance_m": _dec(dist), "shortest_possible_m": _dec(shortest), "longest_possible_m": _dec(longest),
            "reach_m": _dec(reach), "speed_needed_mps": [_dec(need_min), _dec(need_max)],
            "assumptions": ["the speed limit is the caller's assumption", "the route is not shorter than the great circle", "the Earth is a sphere within half a percent"],
            "notes": ["A time or a speed limit that is wrong makes the answer wrong; this code only does the arithmetic. It says nothing about who was where."]}
