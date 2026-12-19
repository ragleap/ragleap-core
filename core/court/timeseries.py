"""AI court mathematics: time series, change points and anomalies (#1982, part of the toolkit #1973).

Plain code, standard library only. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because
it is not exact. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

Each result says how many things were tried (splits, points, windows) and corrects for them, so a window chosen after looking at the data
is not shown as proof. The shuffle tests use a fixed seed: they are approximate, and the same input always gives the same answer.
A result says when or where the numbers changed under the stated assumptions. It never says why, and it decides nothing about a person.
"""
import random
from fractions import Fraction
from math import comb, gcd

from core.court import forensics, stats

MIN_POINTS = 4
MAX_POINTS = 2000
MAX_SHUFFLES = 5000
MAX_WORK = 2_000_000
MAX_TESTS = stats.MAX_TESTS
MAX_SEED = 2 ** 32
MAX_BITS = stats.MAX_BITS
DEFAULT_SHUFFLES = 999
DEFAULT_SEED = 1982
DEFAULT_THRESHOLD = "3"
NOTE_WHY = "This says when or where the numbers changed under these assumptions. It does not say why, and it is not proof of any cause."
NOTE_TRIED = "Count every series, window and threshold that was tried, also the ones not reported, and pass that number as tests_tried."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _series(values, minimum):
    if not isinstance(values, (list, tuple)) or not minimum <= len(values) <= MAX_POINTS:
        return None
    out = [forensics.parse_number(x) for x in values]
    return None if any(x is None for x in out) else out


def _whole(raw, low, high):
    return raw if type(raw) is int and low <= raw <= high else None


def _adjusted(p: Fraction, tests_tried: int) -> dict:
    r = stats.adjust_p_values([p], "bonferroni", tests_tried)
    return r["rows"][0]["adjusted"]


def _median(sorted_values):
    n = len(sorted_values)
    mid = n // 2
    return sorted_values[mid] if n % 2 else (sorted_values[mid - 1] + sorted_values[mid]) / 2


def _scaled(values):
    """The values as whole numbers with one common denominator, so the shuffle loops use integer arithmetic only."""
    denominator = 1
    for v in values:
        denominator = denominator * v.denominator // gcd(denominator, v.denominator)
    return [int(v * denominator) for v in values], denominator


def _best_split(ints, m):
    """The split k (first index of the second part) that removes the most squared error, as (k, numerator, denominator).
    The removed error is S_k^2/k + (T - S_k)^2/(n - k) - T^2/n; the constant T^2/n does not change which k wins, so it is left out.
    Ties go to the earliest split."""
    n, total = len(ints), sum(ints)
    left = sum(ints[:m - 1])
    best = None
    for k in range(m, n - m + 1):
        left += ints[k - 1]
        right = total - left
        num, den = left * left * (n - k) + right * right * k, k * (n - k)
        if best is None or num * best[2] > best[1] * den:
            best = (k, num, den)
    return best


# ---------------------------------------------------------------- change in level

def change_point(values, min_segment=2, shuffles=DEFAULT_SHUFFLES, seed=DEFAULT_SEED, tests_tried=1) -> dict:
    """One shift in level: every split into a part before and a part after is tried (each part at least `min_segment` points long), and the
    split that leaves the least squared error around the two means wins. The p-value is a shuffle test of the best split over all splits,
    so the search is part of the test: the chance, if the order did not matter, that some split would fit at least as well."""
    xs = _series(values, MIN_POINTS)
    if xs is None:
        return _fail("bad_values")
    n = len(xs)
    m = _whole(min_segment, 1, n // 2)
    if m is None:
        return _fail("bad_min_segment")
    b = _whole(shuffles, 1, MAX_SHUFFLES)
    if b is None:
        return _fail("bad_shuffles")
    s = _whole(seed, 0, MAX_SEED)
    if s is None:
        return _fail("bad_seed")
    t = _whole(tests_tried, 1, MAX_TESTS)
    if t is None:
        return _fail("bad_tests_tried")
    if n * b > MAX_WORK:
        return _fail("too_big", work=n * b)
    ints, denominator = _scaled(xs)
    if denominator.bit_length() > MAX_BITS:
        return _fail("too_big", bits=denominator.bit_length())
    k, num, den = _best_split(ints, m)
    rng, shuffled, at_least = random.Random(s), list(ints), 0
    for _ in range(b):
        rng.shuffle(shuffled)
        _, snum, sden = _best_split(shuffled, m)
        at_least += snum * den >= num * sden
    p = Fraction(at_least + 1, b + 1)
    before, after = sum(xs[:k]) / k, sum(xs[k:]) / (n - k)
    return {"ok": True, "split": k, "points_before": k, "points_after": n - k, "mean_before": stats._num(before), "mean_after": stats._num(after),
            "difference": stats._num(after - before), "splits_tried": n - 2 * m + 1, "shuffles": b, "seed": s, "p_value": stats._num(p),
            "tests_tried": t, "adjusted_p_value": _adjusted(p, t), "approximate": True,
            "assumptions": ["if nothing changed, the points could have come in any order (no trend, no season, no link between neighbouring points)",
                            "at most one shift in level is looked for"],
            "notes": [NOTE_WHY, NOTE_TRIED, stats.NOTE_P]}


# ---------------------------------------------------------------- unusual points

def anomalies(values, base, threshold=DEFAULT_THRESHOLD) -> dict:
    """Points far from the base period: the score is the distance from the base median in units of the base's median absolute deviation.
    The false-alarm rate is the share of the base period that the same rule flags; it is measured on the base itself, so it is optimistic."""
    xs = _series(values, 1)
    if xs is None:
        return _fail("bad_values")
    bs = _series(base, MIN_POINTS)
    if bs is None:
        return _fail("bad_base")
    limit = forensics.parse_number(threshold)
    if limit is None or limit <= 0:
        return _fail("bad_threshold")
    ordered = sorted(bs)
    centre = _median(ordered)
    spread = _median(sorted(abs(x - centre) for x in bs))
    if spread == 0:
        return _fail("no_spread")

    def score(x):
        return abs(x - centre) / spread

    flagged = [{"index": i, "value": stats._num(x), "score": stats._num(score(x))} for i, x in enumerate(xs) if score(x) > limit]
    false_alarms = sum(1 for x in bs if score(x) > limit)
    return {"ok": True, "base_median": stats._num(centre), "base_spread": stats._num(spread), "threshold": stats._num(limit), "points_checked": len(xs),
            "flagged": flagged, "false_alarm_rate": stats._num(Fraction(false_alarms, len(bs))),
            "expected_false_alarms": stats._num(Fraction(false_alarms, len(bs)) * len(xs)),
            "assumptions": ["the base period is normal for this series", "the points are judged one by one, without their neighbours"],
            "notes": ["Every point checked is one more chance of a false alarm: compare the flagged count with expected_false_alarms.",
                      "A threshold chosen after looking at the points is one more thing tried: fix it before looking.", NOTE_WHY]}


# ---------------------------------------------------------------- base period against a later period

def compare_periods(base, period, alternative="two-sided", tests_tried=1, shuffles=DEFAULT_SHUFFLES, seed=DEFAULT_SEED) -> dict:
    """Is the mean of `period` different from the mean of `base`? The exact permutation test from stats.py when the number of splits is
    small enough, otherwise a shuffle test with a fixed seed. The p-value is then corrected for `tests_tried` windows (Bonferroni)."""
    bs, ps = _series(base, 1), _series(period, 1)
    if bs is None or ps is None or len(bs) + len(ps) > MAX_POINTS:
        return _fail("bad_values")
    if alternative not in stats.ALTERNATIVES:
        return _fail("bad_alternative")
    t = _whole(tests_tried, 1, MAX_TESTS)
    if t is None:
        return _fail("bad_tests_tried")
    b = _whole(shuffles, 1, MAX_SHUFFLES)
    if b is None:
        return _fail("bad_shuffles")
    s = _whole(seed, 0, MAX_SEED)
    if s is None:
        return _fail("bad_seed")
    if comb(len(bs) + len(ps), len(ps)) <= stats.MAX_COMBINATIONS:
        r = stats.permutation_test(ps, bs, alternative)
        p, method, approximate = Fraction(r["p_value"]["exact"]), "exact", False
    else:
        if (len(bs) + len(ps)) * b > MAX_WORK:
            return _fail("too_big", work=(len(bs) + len(ps)) * b)
        p, method, approximate = _shuffled_difference(bs, ps, alternative, b, s), "shuffles", True
        if p is None:
            return _fail("too_big")
    diff = sum(ps) / len(ps) - sum(bs) / len(bs)
    return {"ok": True, "method": method, "approximate": approximate, "difference": stats._num(diff), "base_points": len(bs), "period_points": len(ps),
            "alternative": alternative, "p_value": stats._num(p), "tests_tried": t, "adjusted_p_value": _adjusted(p, t),
            "shuffles": b if approximate else 0, "seed": s if approximate else None,
            "assumptions": ["if nothing changed, any point could have fallen in either period (no trend, no season, no link between neighbouring points)"],
            "notes": [NOTE_WHY, NOTE_TRIED, stats.NOTE_P]}


def _shuffled_difference(bs, ps, alternative, shuffles, seed):
    ints, denominator = _scaled(bs + ps)
    if denominator.bit_length() > MAX_BITS:
        return None
    na, total = len(ps), sum(ints)
    nb = len(bs)

    def diff(sum_a):                       # mean of the period minus mean of the base, times na * nb (same sign, integer)
        return sum_a * nb - (total - sum_a) * na

    observed = diff(sum(ints[nb:]))
    rng, pool, hits = random.Random(seed), list(ints), 0
    for _ in range(shuffles):
        rng.shuffle(pool)
        d = diff(sum(pool[:na]))
        hits += {"greater": d >= observed, "less": d <= observed}.get(alternative, abs(d) >= abs(observed))
    return Fraction(hits + 1, shuffles + 1)
