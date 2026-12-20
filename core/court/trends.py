"""AI court mathematics: trends and lagged correlation (#1982, part of the toolkit #1973).

Plain code, standard library only. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because
it is not exact. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

Mann-Kendall is exact: its p-value comes from the exact distribution of S over every order of the values. The Theil-Sen slope and its
interval are exact fractions. The lagged correlation test uses shuffles with a fixed seed: it is approximate, and the same input always
gives the same answer. A result says how the numbers moved under the stated assumptions. It never says why, and it decides nothing about
a person.
"""
import random
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from math import isqrt
from operator import mul

from core.court import forensics, stats
from core.court import timeseries as T

MIN_POINTS = 3
MAX_POINTS = 2000
MAX_PAIRS = 200_000
MAX_WORK = 2_000_000
MAX_SHUFFLES = 5000
MAX_TESTS = stats.MAX_TESTS
MAX_SEED = 2 ** 32
MAX_BITS = stats.MAX_BITS
MAX_VALUE_BITS = 2000
MIN_OVERLAP = 3
R_PLACES = 12
DEFAULT_CONFIDENCE = "0.95"
DEFAULT_SHUFFLES = 999
DEFAULT_SEED = 1982
NOTE_WHY = "This says how the numbers moved under these assumptions. It does not say why, and it is not proof of any cause."
NOTE_TRIED = T.NOTE_TRIED
NOTE_LINKED = ("Points that are linked to their neighbours (autocorrelation) make a trend or a correlation look stronger than it is; "
               "the p-value is then too small.")
NOTE_SPURIOUS = ("Dean and Dunsmuir (2016, Behavior Research Methods 48(2), 783-802) warn that cross-correlations can indicate spurious "
                 "relationships because of autocorrelation.")
NOTE_SHUFFLE = ("The shuffle test puts b in a random order, which also destroys any link between neighbouring points of b. If each series "
                "is linked to its own past, the shuffles are too easy to beat and the p-value is too small.")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _series(values, maximum=MAX_POINTS):
    """Exact numbers, or None. A Fraction passes forensics.parse_number unchecked, so its size is bounded here."""
    if not isinstance(values, (list, tuple)) or not MIN_POINTS <= len(values) <= maximum:
        return None
    out = [forensics.parse_number(x) for x in values]
    if any(x is None or max(x.numerator.bit_length(), x.denominator.bit_length()) > MAX_VALUE_BITS for x in out):
        return None
    return out


def _scaled(values):
    """Whole numbers with one common denominator, or None when that denominator is too long."""
    ints, denominator = T._scaled(values)
    return None if denominator.bit_length() > MAX_BITS else (ints, denominator)


@lru_cache(maxsize=32)
def _inversion_counts(groups: tuple) -> tuple:
    """counts[i]: how many distinct orders of a list with these tie group sizes have i inversions (pairs out of order, ties not counted).
    The counts are the coefficients of the q-multinomial coefficient prod(1 - q^i, i = 1..n) / prod over groups of prod(1 - q^j, j = 1..m).
    With no ties they are the Mahonian numbers (OEIS A008302). The result is a polynomial of degree `top`, so working with power series
    cut at degree `top` is exact."""
    n = sum(groups)
    top = (n * n - sum(m * m for m in groups)) // 2
    c = [1] + [0] * top
    for i in range(1, n + 1):
        for k in range(top, i - 1, -1):
            c[k] -= c[k - i]
    for m in groups:
        for j in range(1, m + 1):
            for k in range(j, top + 1):
                c[k] += c[k - j]
    return tuple(c)


def _kendall_work(n, top):
    return 2 * n * top


def _kendall_s(xs):
    """Later-higher pairs minus later-lower pairs; tied pairs count 0."""
    return sum((y > x) - (y < x) for i, x in enumerate(xs) for y in xs[i + 1:])


# ---------------------------------------------------------------- monotonic trend

def mann_kendall(values, alternative="two-sided", tests_tried=1) -> dict:
    """Do the values tend to go up (or down) over time? S counts the later-higher pairs minus the later-lower pairs; tied pairs count 0.
    The p-value is exact: the share of all orders of these same values whose S is at least as extreme. With ties this is the exact
    permutation test given the ties, not the no-ties table."""
    xs = _series(values)
    if xs is None:
        return _fail("bad_values")
    if not isinstance(alternative, str) or alternative not in stats.ALTERNATIVES:
        return _fail("bad_alternative")
    t = T._whole(tests_tried, 1, MAX_TESTS)
    if t is None:
        return _fail("bad_tests_tried")
    n = len(xs)
    groups = tuple(sorted(Counter(xs).values()))
    top = (n * n - sum(m * m for m in groups)) // 2
    if top == 0:
        return _fail("no_spread")
    if _kendall_work(n, top) > MAX_WORK:
        return _fail("too_big", work=_kendall_work(n, top))
    s = _kendall_s(xs)
    counts = _inversion_counts(groups)
    total = sum(counts)
    keep = {"greater": lambda v: v >= s, "less": lambda v: v <= s}.get(alternative, lambda v: abs(v) >= abs(s))
    p = Fraction(sum(c for i, c in enumerate(counts) if keep(top - 2 * i)), total)
    pairs = n * (n - 1) // 2
    return {"ok": True, "method": "exact", "approximate": False, "points": n, "pairs": pairs, "tied_pairs": pairs - top, "s": s,
            "tau_a": stats._num(Fraction(s, pairs)), "alternative": alternative, "orders_counted": total, "p_value": stats._num(p),
            "tests_tried": t, "adjusted_p_value": T._adjusted(p, t),
            "statement": f"Under these assumptions the calculation gives S = {s} over {pairs} pairs.",
            "assumptions": ["if there is no trend, every order of these values is equally likely (independent points from one distribution)",
                            "the points are in time order; the gaps between the times are not used",
                            "a trend here means the values tend to go one way; it need not be a straight line"],
            "notes": [NOTE_WHY, NOTE_TRIED, NOTE_LINKED, stats.NOTE_P]}


# ---------------------------------------------------------------- slope

def _times(times, n):
    if times is None:
        return [Fraction(i) for i in range(n)]
    ts = _series(times)
    return ts if ts is not None and len(ts) == n else None


def _slope_interval(slopes, n, level):
    """The exact interval from inverting Kendall's test (Helsel and Hirsch 2002, section 10.1.4): the smallest x with P(S >= x) <= alpha/2,
    then the slopes ranked (N - x)/2 + 1 and (N + x)/2. None when even the widest interval does not reach the level."""
    counts = _inversion_counts((1,) * n)
    pairs, total, half = len(counts) - 1, sum(counts), (1 - level) / 2
    tail, x = 0, None
    for i, c in enumerate(counts):                       # S = pairs - 2i, so the tail P(S >= pairs - 2i) grows with i
        if Fraction(tail + c, total) > half:
            break
        tail, x = tail + c, pairs - 2 * i
    if x is None:
        return None
    low, high = (pairs - x) // 2 + 1, (pairs + x) // 2
    return slopes[low - 1], slopes[high - 1], low, high, 1 - 2 * Fraction(tail, total), x


def theil_sen(values, times=None, confidence=DEFAULT_CONFIDENCE) -> dict:
    """The Theil-Sen slope: the median of the slopes between every pair of points with different times. The intercept is the median of the
    values minus the slope times the median of the times, so the line passes through the two medians. With distinct times and few enough
    points, an exact interval for the slope comes from the exact distribution of Kendall's S."""
    ys = _series(values)
    if ys is None:
        return _fail("bad_values")
    n = len(ys)
    ts = _times(times, n)
    if ts is None:
        return _fail("bad_times")
    level = forensics.parse_number(confidence)
    if level is None or not 0 < level < 1 or level.denominator.bit_length() > MAX_VALUE_BITS:
        return _fail("bad_confidence")
    if n * (n - 1) // 2 > MAX_PAIRS:
        return _fail("too_big", pairs=n * (n - 1) // 2)
    scaled_y, scaled_t = _scaled(ys), _scaled(ts)
    if scaled_y is None or scaled_t is None:
        return _fail("too_big")
    (yi, dy), (ti, dt) = scaled_y, scaled_t
    slopes = sorted(Fraction(yi[j] - yi[i], ti[j] - ti[i]) for i in range(n) for j in range(i + 1, n) if ti[j] != ti[i])
    if not slopes:
        return _fail("no_spread")
    factor = Fraction(dt, dy)
    slope = T._median(slopes) * factor
    intercept = T._median(sorted(ys)) - slope * T._median(sorted(ts))
    out = {"ok": True, "slope": stats._num(slope), "intercept": stats._num(intercept), "points": n, "pairs_used": len(slopes),
           "pairs_skipped": n * (n - 1) // 2 - len(slopes), "times": "given" if times is not None else "0, 1, 2, ... (the position in the list)",
           "interval": None, "statement": f"Under these assumptions the calculation gives a slope of {forensics.decimal_string(slope, 12)}.",
           "assumptions": ["the points scatter around one straight line, with independent errors from one continuous distribution",
                           "pairs with the same time give no slope and are left out"],
           "notes": [NOTE_WHY, NOTE_LINKED, "The intercept is the median of the values minus the slope times the median of the times."]}
    if len(slopes) < n * (n - 1) // 2:
        out["interval_reason"] = "some times are equal, so the exact distribution of Kendall's S does not apply"
    elif _kendall_work(n, len(slopes)) > MAX_WORK:
        out["interval_reason"] = "too many points for the exact distribution of Kendall's S"
    else:
        found = _slope_interval(slopes, n, level)
        if found is None:
            out["interval_reason"] = "too few points to reach this confidence"
        else:
            low, high, rank_low, rank_high, achieved, x = found
            out["interval"] = {"low": stats._num(low * factor), "high": stats._num(high * factor), "rank_low": rank_low, "rank_high": rank_high,
                               "critical_s": x, "confidence_asked": stats._num(level), "confidence": stats._num(achieved)}
            if len(set(ys)) < n:
                out["notes"].append("Some values are tied, so the interval's stated confidence is only close: it assumes no ties.")
    return out


# ---------------------------------------------------------------- correlation at lags

def _window_sums(values):
    sums, squares = [0], [0]
    for v in values:
        sums.append(sums[-1] + v)
        squares.append(squares[-1] + v * v)
    return sums, squares


def _lag_terms(xs, ys, xw, yw, k):
    """Pearson's r at lag k as (numerator, x part, y part), all whole numbers: r = numerator / sqrt(x part * y part).
    Lag k pairs a[t] with b[t + k]."""
    n = len(xs)
    start, stop = max(0, -k), min(n, n - k)
    m = stop - start
    sx, sxx = xw[0][stop] - xw[0][start], xw[1][stop] - xw[1][start]
    sy, syy = yw[0][stop + k] - yw[0][start + k], yw[1][stop + k] - yw[1][start + k]
    sxy = sum(map(mul, xs[start:stop], ys[start + k:stop + k]))
    return m * sxy - sx * sy, m * sxx - sx * sx, m * syy - sy * sy


def _best(xs, ys, xw, lags):
    """The largest r squared over the lags as (numerator, denominator); lags with a constant part are skipped."""
    yw = _window_sums(ys)
    best = (0, 1)
    for k in lags:
        num, vx, vy = _lag_terms(xs, ys, xw, yw, k)
        if vx and vy and num * num * best[1] > best[0] * vx * vy:
            best = (num * num, vx * vy)
    return best


def _r_text(num, den):
    """r = num / sqrt(den) cut (not rounded) to R_PLACES decimal places, from whole numbers only."""
    q = isqrt(num * num * 10 ** (2 * R_PLACES) // den)
    return f"{'-' if num < 0 else ''}{q // 10 ** R_PLACES}.{q % 10 ** R_PLACES:0{R_PLACES}d}"


def lagged_correlation(a, b, max_lag, tests_tried=1, shuffles=DEFAULT_SHUFFLES, seed=DEFAULT_SEED) -> dict:
    """Pearson's correlation of two equally spaced series at every lag from -max_lag to max_lag. Lag k pairs a[t] with b[t + k] over the
    points both series have, with the means taken over those pairs; a positive best lag means b moves k steps after a. r squared is exact;
    r is shown cut to 12 decimal places. The p-value is a shuffle test of the largest r squared over all lags, so the search over lags is
    part of the test."""
    xs, ys = _series(a), _series(b)
    if xs is None or ys is None:
        return _fail("bad_values")
    if len(xs) != len(ys):
        return _fail("bad_lengths")
    n = len(xs)
    lag = T._whole(max_lag, 0, n - MIN_OVERLAP)
    if lag is None:
        return _fail("bad_max_lag")
    t = T._whole(tests_tried, 1, MAX_TESTS)
    if t is None:
        return _fail("bad_tests_tried")
    count = T._whole(shuffles, 1, MAX_SHUFFLES)
    if count is None:
        return _fail("bad_shuffles")
    s = T._whole(seed, 0, MAX_SEED)
    if s is None:
        return _fail("bad_seed")
    lags = range(-lag, lag + 1)
    work = count * sum(n - abs(k) for k in lags)
    if work > MAX_WORK:
        return _fail("too_big", work=work)
    scaled_x, scaled_y = _scaled(xs), _scaled(ys)
    if scaled_x is None or scaled_y is None:
        return _fail("too_big")
    xi, yi = scaled_x[0], scaled_y[0]
    words = 1 + max(v.bit_length() for v in xi + yi) // 64     # long numbers make every product slower, so they count as more work
    if work * words > MAX_WORK:
        return _fail("too_big", work=work * words)
    xw, yw = _window_sums(xi), _window_sums(yi)
    rows = []
    for k in lags:
        num, vx, vy = _lag_terms(xi, yi, xw, yw, k)
        defined = bool(vx and vy)
        rows.append({"lag": k, "pairs": n - abs(k), "r_squared": stats._num(Fraction(num * num, vx * vy)) if defined else None,
                     "sign": (num > 0) - (num < 0) if defined else None, "r": _r_text(num, vx * vy) if defined else None,
                     "_key": (num * num, vx * vy) if defined else None})
    defined_rows = [r for r in rows if r["_key"] is not None]
    if not defined_rows:
        return _fail("no_spread")
    top = max(Fraction(*r["_key"]) for r in defined_rows)
    best_lags = [r["lag"] for r in defined_rows if Fraction(*r["_key"]) == top]
    rng, pool, hits = random.Random(s), list(yi), 0
    for _ in range(count):
        rng.shuffle(pool)
        snum, sden = _best(xi, pool, xw, lags)
        hits += snum * top.denominator >= top.numerator * sden
    p = Fraction(hits + 1, count + 1)
    for r in rows:
        del r["_key"]
    return {"ok": True, "rows": rows, "best_lags": best_lags, "best_r_squared": stats._num(top), "lags_tried": len(rows),
            "points": n, "shuffles": count, "seed": s, "p_value": stats._num(p), "tests_tried": t, "adjusted_p_value": T._adjusted(p, t),
            "approximate": True, "r_places": R_PLACES,
            "statement": f"Under these assumptions the calculation gives the largest r squared at lag {', '.join(map(str, best_lags))}.",
            "assumptions": ["if a and b are not linked, b could have come in any order (independent points, no trend, no season)",
                            "the two series are equally spaced and line up point by point"],
            "notes": [NOTE_WHY, NOTE_TRIED, NOTE_SPURIOUS, NOTE_SHUFFLE, stats.NOTE_P]}
