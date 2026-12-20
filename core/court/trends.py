"""AI court mathematics: trends and lagged correlation (#1982, part of the toolkit #1973).

Plain code, standard library only. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because
it is not exact. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

Mann-Kendall is exact: its p-value comes from the exact distribution of S over every order of the values. The Theil-Sen slope and its
interval are exact fractions. The lagged correlation test uses shuffles with a fixed seed: it is approximate, and the same input always
gives the same answer. A result says how the numbers moved under the stated assumptions. It never says why, and it decides nothing about
a person.
"""
from collections import Counter
from fractions import Fraction
from functools import lru_cache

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
