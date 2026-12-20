"""AI court checks for studies: the normal distribution function, and power for comparing two proportions (part of #1987,
toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused.
It reuses the helpers and the NIST/SEMATECH z table of study_checks.py.

normal_cdf gives an interval that contains the true value of the standard normal distribution function. It sums the series of Marsaglia
(2004) with Decimal arithmetic rounded down for the low end and up for the high end, and adds a bound on the part of the series it leaves
out. Power uses the usual normal approximation (pooled variance under the null hypothesis, separate variances under the
alternative). The bounds are exact bounds on that formula; the formula itself is an approximation to the power of the test.

It never says a study proves anything and it never names a person.
"""
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal
from fractions import Fraction
from math import isqrt

from core.court.study_checks import (
    MAX_COUNT,
    NOTE_PROVES,
    _count,
    _exact,
    _fail,
    _num,
    _z,
)

CDF_PLACES = 20
GRID_PLACES = 40
WORK_DIGITS = 60
ROOT_PLACES = 40
MAX_CDF_Z = 10
MIN_EXPECTED = 5
_STOP = Decimal("1E-52")
_UNIT = Decimal(f"1E-{CDF_PLACES}")

SERIES_SOURCE = {
    "source": ("Marsaglia G. Evaluating the Normal Distribution. Journal of Statistical Software 11(4), 2004, page 5, doi:10.18637/jss.v011.i04, "
               "https://www.jstatsoft.org/article/view/v011i04"),
    "source_date": "published 2004-07-18; read 2026-12-20",
}
FORMULA_SOURCE = {
    "source": ("Stata Power, Precision, and Sample-Size Reference Manual, [PSS-2] power twoproportions, Methods and formulas, Pearson's chi-squared "
               "test, equations (1) and (2), based on Fleiss, Levin and Paik (2003); https://www.stata.com/manuals/pss-2powertwoproportions.pdf"),
    "source_date": "file Last-Modified 2026-11-04 (HTTP header); read 2026-12-20",
}
RULE_SOURCE = {
    "source": ("OpenStax, Introductory Statistics 2e, section 10.3: the number of successes is at least five, and the number of failures is at least "
               "five, for each of the samples; https://openstax.org/books/introductory-statistics-2e/pages/10-3-comparing-two-independent-population-proportions"),
    "source_date": "publication date 2023-12-13; read 2026-12-20",
}
METHOD = ("Phi(z) = 1/2 + phi(z) (z + z^3/3 + z^5/(3*5) + ...) for z >= 0 and Phi(z) = 1 - Phi(-z) for z < 0, with phi(z) = exp(-z^2/2) / sqrt(2 pi). "
          "Every term is positive. The sum is cut once the ratio of terms z^2/(2k+3) is at most 1/2, so the rest is at most the last term, which "
          "is added to the high end. exp is its own Taylor series bounded the same way, and pi comes from Machin's formula "
          "16 arctan(1/5) - 4 arctan(1/239) with exact fractions. Each Decimal step rounds down for the low end and up for the high end.")
NOTE_CDF = ("The interval holds the true value. The precision is absolute, 20 decimal places: far in a tail the low end can be 0 or the high end "
            "can be 1.")
NOTE_CLAMP = (f"|z| is above {MAX_CDF_Z}: the series is not summed. The interval uses Phi({MAX_CDF_Z}) as the bound, which is valid because Phi "
              "is increasing.")
NOTE_POWER = ("This is the normal approximation to the power of the two-sided two-sample test of proportions (Pearson's chi-squared test), "
              "with no continuity correction. The bounds hold the value of the formula; the formula is approximate and the true power of the test "
              "can differ.")
NOTE_PLANNING = ("Power is a planning number: it says how often the test would reject if p1 and p2 were the true proportions. It says nothing about "
                 "whether they are.")
NOTE_RULE = ("The rule of at least 5 is OpenStax's rule for observed successes and failures; applying it to the expected counts n p and n (1 - p) "
             "is this module's choice.")
POWER_ASSUMPTIONS = ["the two samples are independent of each other", "each sample is a simple random sample and its units are independent",
                     "the samples are large enough for the normal approximation", "p1 and p2 are the true proportions, given before the study"]


def _ctx(up):
    return Context(prec=WORK_DIGITS, rounding=ROUND_CEILING if up else ROUND_FLOOR, Emax=999999, Emin=-999999, traps=[])


def _dec(value, up):
    """A Decimal on the grid of GRID_PLACES places, rounded up or down from an exact fraction."""
    scaled = value.numerator * 10 ** GRID_PLACES
    whole = -(-scaled // value.denominator) if up else scaled // value.denominator
    return Decimal(f"{whole}E-{GRID_PLACES}")


def _arctan_inverse(m, terms):
    """Two fractions around arctan(1/m), m > 1: the series alternates and its terms fall, so neighbouring partial sums bracket it."""
    total, last = Fraction(0), Fraction(0)
    for k in range(terms + 1):
        last = total
        total += Fraction((-1) ** k, (2 * k + 1) * m ** (2 * k + 1))
    return min(last, total), max(last, total)


def _pi_bounds():
    low5, high5 = _arctan_inverse(5, 70)
    low239, high239 = _arctan_inverse(239, 30)
    return 16 * low5 - 4 * high239, 16 * high5 - 4 * low239


def _root_bounds(square, places):
    """Two fractions with `places` decimals around the square root of a nonnegative fraction, rounded outward."""
    scale = 10 ** (2 * places)
    floor_scaled = square.numerator * scale // square.denominator
    low = isqrt(floor_scaled)
    high = low if low * low * square.denominator == square.numerator * scale else low + 1
    return Fraction(low, 10 ** places), Fraction(high, 10 ** places)


def _inverse_root_two_pi():
    """Decimal bounds on 1 / sqrt(2 pi)."""
    pi_low, pi_high = _pi_bounds()
    root_low, _ = _root_bounds(2 * pi_low, 70)
    _, root_high = _root_bounds(2 * pi_high, 70)
    return _ctx(False).divide(Decimal(root_high.denominator), Decimal(root_high.numerator)), \
        _ctx(True).divide(Decimal(root_low.denominator), Decimal(root_low.numerator))


_INV_ROOT_LOW, _INV_ROOT_HIGH = _inverse_root_two_pi()


def _exp_bound(x, up):
    """A bound on e^x for a Decimal x >= 0: the Taylor series rounded down, or rounded up plus the last term for what is left out."""
    c = _ctx(up)
    total = term = Decimal(1)
    k = 0
    while True:
        k += 1
        term = c.divide(c.multiply(term, x), k)
        total = c.add(total, term)
        if 2 * x <= k + 1 and term <= c.multiply(total, _STOP):     # the next ratio x/(k+1) is at most 1/2
            return c.add(total, term) if up else total


def _series_bound(w, up):
    """A bound on z + z^3/3 + z^5/(3*5) + ... at a Decimal w >= 0, cut the same way as _exp_bound."""
    c = _ctx(up)
    square = c.multiply(w, w)
    total = term = w
    k = 0
    while True:
        k += 1
        term = c.divide(c.multiply(term, square), 2 * k + 1)
        total = c.add(total, term)
        if 2 * square <= 2 * k + 3 and term <= c.multiply(total, _STOP):   # the next ratio w^2/(2k+3) is at most 1/2
            return c.add(total, term) if up else total


def _phi_nonnegative(w, up):
    """A bound on Phi(w) for an exact fraction w >= 0."""
    if w > MAX_CDF_Z:
        if up:
            return Decimal(1)
        w = Fraction(MAX_CDF_Z)
    main, other = _ctx(up), _ctx(not up)
    wd = _dec(w, up)
    half_square = other.divide(other.multiply(wd, wd), 2)        # a smaller exponent gives a larger exp(-x)
    exp_neg = main.divide(Decimal(1), _exp_bound(half_square, not up))
    inverse_root = _INV_ROOT_HIGH if up else _INV_ROOT_LOW
    value = main.add(Decimal("0.5"), main.multiply(main.multiply(exp_neg, _series_bound(wd, up)), inverse_root))
    return min(value, Decimal(1)) if up else max(value, Decimal("0.5"))


def _phi_bound(x, up):
    """A bound on Phi(x) for an exact fraction x."""
    if x >= 0:
        return _phi_nonnegative(x, up)
    return _ctx(up).subtract(Decimal(1), _phi_nonnegative(-x, not up))


def _out(value, up):
    """Text with CDF_PLACES places, rounded outward."""
    q = value.quantize(_UNIT, rounding=ROUND_CEILING if up else ROUND_FLOOR, context=_ctx(up))
    return format(q.copy_abs() if q.is_zero() else q, "f")        # rounding down can give -0


def _proportion(raw, code):
    value = _exact(raw)
    if value is None or not 0 < value < 1:
        return None, _fail(code)
    return value, None


# ---------------------------------------------------------------- normal distribution function

def normal_cdf(z) -> dict:
    """An interval that contains Phi(z), the standard normal distribution function, to CDF_PLACES decimal places, rounded outward."""
    value = _exact(z)
    if value is None:
        return _fail("bad_z")
    low, high = _out(_phi_bound(value, False), False), _out(_phi_bound(value, True), True)
    clamped = abs(value) > MAX_CDF_Z
    return {"ok": True, "z": _num(value), "low": low, "high": high, "places": CDF_PLACES, "clamped": clamped, "method": METHOD,
            "source": SERIES_SOURCE["source"], "source_date": SERIES_SOURCE["source_date"],
            "statement": f"The standard normal distribution function at this z lies between {low} and {high}.",
            "assumptions": [], "notes": [NOTE_CDF] + ([NOTE_CLAMP] if clamped else [])}


# ---------------------------------------------------------------- power for two proportions

def _expected_counts(pairs):
    """The expected counts n p and n (1 - p) for each (p, n), and whether all of them are at least MIN_EXPECTED."""
    counts = [c for p, n in pairs for c in (n * p, n * (1 - p))]
    return counts, all(c >= MIN_EXPECTED for c in counts)


def _power_bounds(p1, p2, n1, n2, z):
    """Decimal bounds on Phi(A1) + Phi(A2), A1 = (d - z s0) / s1 and A2 = (-d - z s0) / s1, written as differences of two square roots."""
    pooled = (n1 * p1 + n2 * p2) / (n1 + n2)
    s0_square = pooled * (1 - pooled) * (Fraction(1, n1) + Fraction(1, n2))
    s1_square = p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2
    u_low, u_high = _root_bounds((p1 - p2) ** 2 / s1_square, ROOT_PLACES)
    v_low, v_high = _root_bounds(z * z * s0_square / s1_square, ROOT_PLACES)
    low = _ctx(False).add(_phi_bound(u_low - v_high, False), _phi_bound(-u_high - v_high, False))
    high = _ctx(True).add(_phi_bound(u_high - v_low, True), _phi_bound(-u_low - v_low, True))
    return pooled, max(low, Decimal(0)), min(high, Decimal(1))


def power_two_proportions(p1, p2, n1, n2, confidence=None, alpha_z=None, alpha_z_source=None) -> dict:
    """The normal approximation to the power of a two-sided two-sample test of proportions:
    Phi((|p1 - p2| - z s0) / s1) + Phi((-|p1 - p2| - z s0) / s1), with s0 = sqrt(p (1 - p) (1/n1 + 1/n2)), p = (n1 p1 + n2 p2) / (n1 + n2),
    and s1 = sqrt(p1 (1 - p1) / n1 + p2 (1 - p2) / n2). z is z for 1 - alpha/2: a confidence level from the NIST table, or alpha_z with its
    source. Refused when an expected count n p or n (1 - p) is below MIN_EXPECTED."""
    q1, refusal = _proportion(p1, "bad_p1")
    if refusal:
        return refusal
    q2, refusal = _proportion(p2, "bad_p2")
    if refusal:
        return refusal
    m1, refusal = _count(n1, 1, MAX_COUNT, "bad_n1")
    if refusal:
        return refusal
    m2, refusal = _count(n2, 1, MAX_COUNT, "bad_n2")
    if refusal:
        return refusal
    zv, z_info, refusal = _z(confidence, alpha_z, alpha_z_source)
    if refusal:
        return refusal
    counts, large = _expected_counts([(q1, m1), (q2, m2)])
    if not large:
        return _fail("approximation_poor", expected_counts=[_num(c) for c in counts], minimum=MIN_EXPECTED)
    pooled, low, high = _power_bounds(q1, q2, m1, m2, zv)
    low_text, high_text = _out(low, False), _out(high, True)
    return {"ok": True, "p1": _num(q1), "p2": _num(q2), "n1": m1, "n2": m2, "z": z_info, "pooled_p": _num(pooled),
            "power_low": low_text, "power_high": high_text, "places": CDF_PLACES, "approximate": True,
            "expected_counts": [_num(c) for c in counts], "minimum_expected": MIN_EXPECTED,
            "formula": ("power = Phi((|p1 - p2| - z s0) / s1) + Phi((-|p1 - p2| - z s0) / s1); s0 = sqrt(p (1 - p) (1/n1 + 1/n2)), "
                        "p = (n1 p1 + n2 p2) / (n1 + n2); s1 = sqrt(p1 (1 - p1) / n1 + p2 (1 - p2) / n2)"),
            "source": FORMULA_SOURCE["source"], "source_date": FORMULA_SOURCE["source_date"],
            "rule_source": RULE_SOURCE["source"], "rule_source_date": RULE_SOURCE["source_date"],
            "statement": f"Under these assumptions the calculation gives a power between {low_text} and {high_text}.",
            "assumptions": POWER_ASSUMPTIONS, "notes": [NOTE_POWER, NOTE_PLANNING, NOTE_RULE, NOTE_PROVES]}
