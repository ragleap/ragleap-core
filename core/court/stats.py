"""AI court mathematics: statistics with exact tests, and guards against the usual errors (#1975, part of the toolkit #1973).

Plain code, standard library only. Tests whose answer is a sum of exact probabilities (the binomial test, Fisher's exact test, the permutation
test, the many-comparisons adjustments) are computed with exact fractions; a few results need a logarithm, a square root or an exponential
and are computed with 60 digits of precision and said to be approximate (the interval, the risk comparison and the Benford test).
Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact.
Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

What this does and does not do: it computes what a test says under its assumptions and shows the usual traps (many comparisons, a p-value
just below a threshold, digit patterns). A p-value is not the probability that a hypothesis is true, a small p-value does not show an effect
is large or important, and none of these functions decides anything about a person. Every result carries its assumptions.
"""
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import combinations
from math import comb

from core.court import forensics

MAX_TRIALS = 2000
MAX_TABLE_TOTAL = 5000
MAX_COMBINATIONS = 200_000
MAX_VALUES = 5000
MAX_PVALUES = 1000
MAX_TESTS = 1000
MIN_BENFORD = 100
MAX_BITS = 20_000
MAX_SHOWN_BITS = 12_000
PRECISION = 60
Z = {"90": "1.6448536269514722", "95": "1.959963984540054", "99": "2.5758293035489004", "99.9": "3.2905267314919255"}
ALTERNATIVES = ("two-sided", "greater", "less")
METHODS = ("bonferroni", "holm", "benjamini_hochberg")
NOTE_P = "A p-value is the chance of a result at least this extreme if the assumptions hold. It is not the chance that the hypothesis is true, and it does not show that an effect is large."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value: Fraction) -> dict:
    """The exact form and a decimal. A fraction with more than MAX_SHOWN_BITS bits in its numerator or denominator is too long to print
    (Python refuses to turn a very large integer into text): it is shown as "too large to show", with its decimal."""
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > MAX_SHOWN_BITS:
        exact = "too large to show"
    else:
        exact = str(value.numerator) if value.denominator == 1 else "%d/%d" % (value.numerator, value.denominator)
    return {"exact": exact, "decimal": forensics.decimal_string(value, 12)}


def _dec(value) -> str:
    return format(value, ".12g")


def _value(raw):
    return forensics.parse_number(raw)


def _prob(raw):
    v = _value(raw)
    return v if v is not None and 0 <= v <= 1 else None


def _whole(raw, low, high):
    v = _value(raw)
    return int(v) if v is not None and v.denominator == 1 and low <= v <= high else None


# ---------------------------------------------------------------- exact tests

def binomial_test(successes, trials, p="1/2", alternative="two-sided") -> dict:
    """Exact binomial test: how surprising are `successes` out of `trials` if each trial succeeds with probability p?
    Two-sided adds up every outcome that is no more likely than the one seen."""
    k, n, q = _whole(successes, 0, MAX_TRIALS), _whole(trials, 1, MAX_TRIALS), _prob(p)
    if n is None:
        return _fail("bad_trials")
    if k is None or k > n:
        return _fail("bad_successes")
    if q is None:
        return _fail("bad_probability")
    if alternative not in ALTERNATIVES:
        return _fail("bad_alternative")
    if q.denominator.bit_length() * n > MAX_BITS:
        return _fail("too_big")
    pmf = [comb(n, i) * q ** i * (1 - q) ** (n - i) for i in range(n + 1)]
    if alternative == "greater":
        total = sum(pmf[k:])
    elif alternative == "less":
        total = sum(pmf[:k + 1])
    else:
        total = sum(x for x in pmf if x <= pmf[k])
    return {"ok": True, "p_value": _num(total), "alternative": alternative, "successes": k, "trials": n, "expected": _num(n * q),
            "assumptions": ["the trials are independent and each has the same probability"], "notes": [NOTE_P]}


def fisher_exact(a, b, c, d, alternative="two-sided") -> dict:
    """Exact test for a 2 by 2 table [[a, b], [c, d]] (rows: groups, columns: outcome), by the hypergeometric distribution with the margins fixed."""
    cells = [_whole(x, 0, MAX_TABLE_TOTAL) for x in (a, b, c, d)]
    if any(x is None for x in cells):
        return _fail("bad_counts")
    a, b, c, d = cells
    n = a + b + c + d
    if n == 0 or n > MAX_TABLE_TOTAL:
        return _fail("bad_counts")
    if alternative not in ALTERNATIVES:
        return _fail("bad_alternative")
    row1, col1 = a + b, a + c
    denom = comb(n, col1)
    pmf = {x: Fraction(comb(row1, x) * comb(n - row1, col1 - x), denom) for x in range(0, min(row1, col1) + 1)}   # impossible tables get probability 0
    if alternative == "greater":
        total = sum(v for x, v in pmf.items() if x >= a)
    elif alternative == "less":
        total = sum(v for x, v in pmf.items() if x <= a)
    else:
        total = sum(v for v in pmf.values() if v <= pmf[a])
    odds = None if b * c == 0 else Fraction(a * d, b * c)
    return {"ok": True, "p_value": _num(total), "alternative": alternative, "table": [[a, b], [c, d]],
            "odds_ratio": _num(odds) if odds is not None else "undefined or infinite",
            "assumptions": ["the margins of the table are fixed", "the observations are independent"], "notes": [NOTE_P]}


def permutation_test(group_a, group_b, alternative="two-sided") -> dict:
    """Exact permutation test for a difference in means: every way of splitting the pooled values into two groups of these sizes is tried.
    No model of the data is assumed beyond "the group labels do not matter". Refused when there are more than 200000 splits."""
    if not isinstance(group_a, (list, tuple)) or not isinstance(group_b, (list, tuple)):
        return _fail("bad_groups")
    na, nb = len(group_a), len(group_b)
    if na < 1 or nb < 1 or na + nb > MAX_VALUES:
        return _fail("bad_groups")
    values = [_value(x) for x in list(group_a) + list(group_b)]
    if any(v is None for v in values):
        return _fail("bad_values")
    if alternative not in ALTERNATIVES:
        return _fail("bad_alternative")
    if comb(na + nb, na) > MAX_COMBINATIONS:
        return _fail("too_many_splits", splits=comb(na + nb, na))
    total = sum(values)
    scale = Fraction(1, na) + Fraction(1, nb)
    base = total / nb

    def diff(sum_a):
        return sum_a * scale - base               # mean of group A minus mean of group B

    observed = diff(sum(values[:na]))
    count = ge = le = extreme = 0
    for chosen in combinations(range(na + nb), na):
        d = diff(sum(values[i] for i in chosen))
        count += 1
        ge += d >= observed
        le += d <= observed
        extreme += abs(d) >= abs(observed)
    p = Fraction({"greater": ge, "less": le}.get(alternative, extreme), count)
    return {"ok": True, "p_value": _num(p), "alternative": alternative, "observed_difference": _num(observed), "splits": count,
            "assumptions": ["the group labels could have been assigned in any way (exchangeable)"], "notes": [NOTE_P]}


# ---------------------------------------------------------------- many comparisons

def family_wise_error(alpha, tests) -> dict:
    """The chance of at least one false alarm in `tests` independent tests, each run at level alpha: 1 - (1 - alpha) ** tests."""
    a, k = _prob(alpha), _whole(tests, 1, MAX_TESTS)
    if a is None:
        return _fail("bad_alpha")
    if k is None:
        return _fail("bad_tests")
    if a.denominator.bit_length() * k > MAX_BITS:
        return _fail("too_big")
    return {"ok": True, "alpha": _num(a), "tests": k, "chance_of_at_least_one_false_alarm": _num(1 - (1 - a) ** k),
            "notes": ["Assumes the tests are independent. Search many things and something will look significant: count every test tried, also the ones not reported."]}


def adjust_p_values(pvalues, method="holm", tests_tried=None, alpha="0.05") -> dict:
    """Adjust p-values for the number of tests tried. `tests_tried` is the number of tests that were run, reported or not (at least the number
    of p-values given); the missing ones are counted as p = 1, the worst case. Methods: bonferroni and holm (control the chance of any false
    alarm) and benjamini_hochberg (controls the share of false alarms among the findings)."""
    if method not in METHODS:
        return _fail("bad_method")
    if not isinstance(pvalues, (list, tuple)) or not 1 <= len(pvalues) <= MAX_PVALUES:
        return _fail("bad_pvalues")
    ps = [_prob(x) for x in pvalues]
    if any(x is None for x in ps):
        return _fail("bad_pvalues")
    a = _prob(alpha)
    if a is None:
        return _fail("bad_alpha")
    m = len(ps) if tests_tried is None else _whole(tests_tried, len(ps), MAX_TESTS)
    if m is None:
        return _fail("bad_tests_tried")
    padded = ps + [Fraction(1)] * (m - len(ps))
    order = sorted(range(m), key=lambda i: (padded[i], i))
    adjusted = [Fraction(0)] * m
    if method == "bonferroni":
        adjusted = [min(Fraction(1), x * m) for x in padded]
    elif method == "holm":
        running = Fraction(0)
        for rank, i in enumerate(order):
            running = max(running, min(Fraction(1), padded[i] * (m - rank)))
            adjusted[i] = running
    else:
        running = Fraction(1)
        for rank in range(m - 1, -1, -1):
            i = order[rank]
            running = min(running, min(Fraction(1), padded[i] * m / (rank + 1)))
            adjusted[i] = running
    rows = [{"p_value": _num(ps[i]), "adjusted": _num(adjusted[i]), "significant": adjusted[i] <= a} for i in range(len(ps))]
    return {"ok": True, "method": method, "tests_tried": m, "alpha": _num(a), "rows": rows, "significant_count": sum(r["significant"] for r in rows),
            "notes": ["Tests that were run but not reported count against every finding.", NOTE_P]}


def caliper_test(pvalues, boundary="0.05", width="0.005") -> dict:
    """A p-hacking signal: if results are reported honestly, as many p-values should fall just above a threshold as just below it. Counts the
    p-values in (boundary - width, boundary] and in (boundary, boundary + width] and tests the split exactly against 1 to 1. A signal for a human."""
    if not isinstance(pvalues, (list, tuple)) or not 1 <= len(pvalues) <= MAX_PVALUES:
        return _fail("bad_pvalues")
    ps = [_prob(x) for x in pvalues]
    bound, w = _prob(boundary), _value(width)
    if any(x is None for x in ps):
        return _fail("bad_pvalues")
    if bound is None:
        return _fail("bad_boundary")
    if w is None or not 0 < w <= bound or bound + w > 1:
        return _fail("bad_width")
    below = sum(1 for x in ps if bound - w < x <= bound)
    above = sum(1 for x in ps if bound < x <= bound + w)
    if below + above == 0:
        return _fail("no_p_values_near_the_boundary")
    test = binomial_test(below, below + above, "1/2", "two-sided")
    return {"ok": True, "just_below": below, "just_above": above, "p_value": test["p_value"],
            "notes": ["A surplus just below the threshold is a signal that results were chosen, tried again or reported selectively. It is not proof, and few p-values make it weak.", NOTE_P]}


# ---------------------------------------------------------------- approximate results (logarithms and roots, 60 digits)

def wilson_interval(successes, trials, confidence="95") -> dict:
    """Wilson score interval for a proportion (a better choice than the plain normal interval for small samples or rates near 0 or 1)."""
    k, n = _whole(successes, 0, 10 ** 9), _whole(trials, 1, 10 ** 9)
    if n is None:
        return _fail("bad_trials")
    if k is None or k > n:
        return _fail("bad_successes")
    if confidence not in Z:
        return _fail("bad_confidence")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        z, nn, p = Decimal(Z[confidence]), Decimal(n), Decimal(k) / Decimal(n)
        z2 = z * z
        denom = 1 + z2 / nn
        centre = (p + z2 / (2 * nn)) / denom
        half = z * (p * (1 - p) / nn + z2 / (4 * nn * nn)).sqrt() / denom
        low, high = max(Decimal(0), centre - half), min(Decimal(1), centre + half)
    return {"ok": True, "proportion": _num(Fraction(k, n)), "confidence": confidence + "%", "low": _dec(low), "high": _dec(high), "method": "wilson score, approximate (z is a rounded constant)",
            "assumptions": ["independent trials with one fixed probability"], "notes": ["An interval says which values of the rate fit the data under the assumptions; it is not the chance that the rate is inside it."]}


def risk_comparison(a, b, c, d, confidence="95") -> dict:
    """Risk ratio and odds ratio of a 2 by 2 table [[a, b], [c, d]] (rows: exposed, not exposed; columns: event, no event), with intervals
    from the log method. A table with an empty cell is refused: the intervals do not hold there (use fisher_exact)."""
    cells = [_whole(x, 0, 10 ** 9) for x in (a, b, c, d)]
    if any(x is None for x in cells):
        return _fail("bad_counts")
    a, b, c, d = cells
    if min(cells) == 0:
        return _fail("zero_cell")
    if confidence not in Z:
        return _fail("bad_confidence")
    rr, odds = Fraction(a * (c + d), c * (a + b)), Fraction(a * d, b * c)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        z = Decimal(Z[confidence])
        se_rr = (Decimal(1) / a - Decimal(1) / (a + b) + Decimal(1) / c - Decimal(1) / (c + d)).sqrt()
        se_or = (Decimal(1) / a + Decimal(1) / b + Decimal(1) / c + Decimal(1) / d).sqrt()
        lr, lo = (Decimal(rr.numerator) / Decimal(rr.denominator)).ln(), (Decimal(odds.numerator) / Decimal(odds.denominator)).ln()
        rr_ci = ((lr - z * se_rr).exp(), (lr + z * se_rr).exp())
        or_ci = ((lo - z * se_or).exp(), (lo + z * se_or).exp())
    return {"ok": True, "table": [[a, b], [c, d]], "risk_ratio": _num(rr), "risk_ratio_interval": [_dec(rr_ci[0]), _dec(rr_ci[1])],
            "odds_ratio": _num(odds), "odds_ratio_interval": [_dec(or_ci[0]), _dec(or_ci[1])], "confidence": confidence + "%",
            "assumptions": ["independent observations", "large enough counts for the log method"],
            "notes": ["An association is not a cause: confounding and selection can produce it."]}


def _first_digit(value: Fraction):
    v = abs(value)
    if v == 0:
        return None
    steps = 0
    while v >= 10 and steps < 1000:
        v /= 10
        steps += 1
    while v < 1 and steps < 2000:
        v *= 10
        steps += 1
    return int(v)


def benford_first_digit(values, min_n=MIN_BENFORD) -> dict:
    """Compare the first digits of a list of numbers with Benford's law: chi-square statistic with 8 degrees of freedom and its p-value, and
    the mean absolute deviation. A signal for a human, not proof: many honest data sets do not follow the law (assigned numbers, narrow
    ranges, prices) and many tampered ones do."""
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= MAX_VALUES:
        return _fail("bad_values")
    floor = _whole(min_n, 1, MAX_VALUES)
    if floor is None:
        return _fail("bad_min_n")
    parsed = [_value(x) for x in values]
    if any(v is None for v in parsed):
        return _fail("bad_values")
    digits = [_first_digit(v) for v in parsed]
    used = [x for x in digits if x is not None]
    if len(used) < floor:
        return _fail("too_few_values", usable=len(used), needed=floor)
    n = len(used)
    counts = [used.count(i) for i in range(1, 10)]
    with localcontext() as ctx:
        ctx.prec = PRECISION
        expected = [(1 + Decimal(1) / i).log10() for i in range(1, 10)]
        chi = sum((Decimal(c) - n * e) ** 2 / (n * e) for c, e in zip(counts, expected))
        half = chi / 2
        p_value = (-half).exp() * sum(half ** k / Decimal(_fact(k)) for k in range(4))
        mad = sum(abs(Decimal(c) / n - e) for c, e in zip(counts, expected)) / 9
    # (the thresholds are Nigrini's; the expected shares are irrational, so a deviation exactly on a threshold cannot happen and < or <= makes no difference)
    band = "close conformity" if mad <= Decimal("0.006") else "acceptable conformity" if mad <= Decimal("0.012") else "marginal conformity" if mad <= Decimal("0.015") else "nonconformity"
    return {"ok": True, "numbers_used": n, "zero_values_skipped": len(digits) - n, "counts": counts, "chi_square": _dec(chi), "degrees_of_freedom": 8,
            "p_value": _dec(p_value), "mean_absolute_deviation": _dec(mad), "mad_band": band, "method": "chi-square closed form for 8 degrees of freedom, 60 digits",
            "notes": ["A signal for a human, not proof. Honest data often departs from the law and manipulated data can fit it.", NOTE_P]}


def _fact(k: int) -> int:
    out = 1
    for i in range(2, k + 1):
        out *= i
    return out
