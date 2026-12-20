"""AI court checks for surveys and studies: nonresponse bounds, a 2 by 2 table and sample size for a proportion (part of #1987, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

Exact and approximate: the nonresponse bounds, the risks, the risk difference, the risk ratio, the odds ratio and the sample size formula are
exact fractions. The sample size and the margin rest on the normal approximation to a proportion, which is approximate, and the margin is a
square root, given as an exact square and a bracket of two 12-place decimals that contains the root. The critical value z is an input: the
caller gives it with its source, or names a confidence level from the NIST/SEMATECH table below.

What this does and does not do: it computes what a survey or a study can show under stated assumptions (random sampling, independent units,
no measurement error). It never says a study proves anything, it does not profile offenders, it does not detect lies and it never names a
person. Significance for a 2 by 2 table is stats.fisher_exact; intervals for the risk ratio and odds ratio are stats.risk_comparison.
"""
from fractions import Fraction
from math import isqrt

from core.court import forensics, stats

MAX_COUNT = 10 ** 9
MAX_POPULATION = 10 ** 12
MAX_SAMPLE = 10 ** 15
MAX_Z = 10
MAX_BITS = 256
BOUND_PLACES = 12
CORRECTIONS = ("none", "add_half")
Z_TABLE = {
    "name": "nist-sematech-normal-critical-values",
    "version": "1",
    "source": "NIST/SEMATECH e-Handbook of Statistical Methods, section 1.3.6.7.1, https://www.itl.nist.gov/div898/handbook/eda/section3/eda3671.htm",
    "source_date": "page Last-Modified 2026-04-22 (HTTP header); read 2026-12-19",
    "places": 3,
    # The page lists Zp for p = 0.950, 0.975 and 0.995 as 1.645, 1.960 and 2.576 (three places). Two-sided confidence C uses p = (1 + C) / 2;
    # that mapping is this module's, the page does not state it.
    "values": {"90": "1.645", "95": "1.960", "99": "2.576"},
}
ASSUMPTIONS = ["the units were chosen by simple random sampling", "the units are independent of each other", "each answer is recorded without error"]
NOTE_PROVES = "Under these assumptions only. A survey or a study does not prove anything about a person, and this result names no one."
NOTE_SAMPLING = "These bounds cover the missing answers only. Sampling error comes on top: a different sample would give different counts."
NOTE_NORMAL = ("The formula uses the normal approximation to a proportion, which is approximate, and z is rounded. It covers sampling error only, "
               "not nonresponse, a biased frame or wrong answers.")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _exact(raw):
    """An exact number, or None. Floats, bools, text that is not a number and anything with too many bits are refused."""
    if isinstance(raw, (bool, float)) or (type(raw) is int and raw.bit_length() > MAX_BITS):
        return None
    value = forensics.parse_number(raw)
    if value is None or value.numerator.bit_length() > MAX_BITS or value.denominator.bit_length() > MAX_BITS:
        return None
    return value


def _count(raw, low, high, bad):
    """(whole number, None) or (None, refusal): a number that is not whole, or below low, is `bad`; above high it is too_big."""
    if type(raw) is int and raw > high:
        return None, _fail("too_big")
    value = _exact(raw)
    if value is None or value.denominator != 1 or value < low:
        return None, _fail(bad)
    if value > high:
        return None, _fail("too_big")
    return int(value), None


def _num(value):
    return stats._num(value)


def _root_bracket(square):
    """Two decimals (text, BOUND_PLACES places) that contain the square root of a nonnegative fraction, rounded outward."""
    scale = 10 ** (2 * BOUND_PLACES)
    floor_scaled = square.numerator * scale // square.denominator
    low = isqrt(floor_scaled)
    exact = low * low * square.denominator == square.numerator * scale
    high = low if exact else low + 1
    return [forensics.decimal_string(Fraction(low, 10 ** BOUND_PLACES), BOUND_PLACES),
            forensics.decimal_string(Fraction(high, 10 ** BOUND_PLACES), BOUND_PLACES)]


def _z(confidence, z, z_source):
    """(z, description, None) or (None, None, refusal). Exactly one of `confidence` and `z` must be given; `z` needs its source."""
    if confidence is not None and z is not None:
        return None, None, _fail("z_and_confidence")
    if confidence is None and z is None:
        return None, None, _fail("missing_z")
    if confidence is not None:
        if not isinstance(confidence, str) or confidence not in Z_TABLE["values"]:
            return None, None, _fail("bad_confidence")
        value = Fraction(Z_TABLE["values"][confidence])
        return value, {"value": _num(value), "confidence": confidence + "%", "table": Z_TABLE["name"], "version": Z_TABLE["version"],
                       "source": Z_TABLE["source"], "source_date": Z_TABLE["source_date"]}, None
    value = _exact(z)
    if value is None or not 0 < value <= MAX_Z:
        return None, None, _fail("bad_z")
    if not isinstance(z_source, str) or not z_source.strip() or len(z_source) > 500:
        return None, None, _fail("missing_z_source")
    return value, {"value": _num(value), "confidence": None, "source": z_source.strip()}, None


def _population(raw):
    """(None, None) for "none", (N, None) for a whole number, or (None, refusal)."""
    if isinstance(raw, str) and raw == "none":
        return None, None
    return _count(raw, 2, MAX_POPULATION, "bad_population")


# ---------------------------------------------------------------- nonresponse

def nonresponse_bounds(yes, no, missing) -> dict:
    """Worst-case bounds on the share of sampled units that would say yes, when `missing` of them did not answer: every missing unit a no
    gives the low end, every missing unit a yes gives the high end. Nothing is assumed about the units that did not answer."""
    counts = []
    for raw, bad in ((yes, "bad_yes"), (no, "bad_no"), (missing, "bad_missing")):
        value, refusal = _count(raw, 0, MAX_COUNT, bad)
        if refusal:
            return refusal
        counts.append(value)
    y, n_no, m = counts
    n = y + n_no + m
    if n == 0:
        return _fail("empty_sample")
    answered = y + n_no
    low, high = Fraction(y, n), Fraction(y + m, n)
    among = Fraction(y, answered) if answered else None
    return {"ok": True, "sampled": n, "answered": answered, "missing": m, "response_rate": _num(Fraction(answered, n)),
            "share_low": _num(low), "share_high": _num(high), "width": _num(high - low),
            "share_among_respondents": _num(among) if among is not None else None,
            "statement": ("Under these assumptions the calculation gives a share of yes among the sampled units between "
                          f"{forensics.decimal_string(low, 12)} and {forensics.decimal_string(high, 12)}."),
            "assumptions": ["nothing is assumed about the units that did not answer", "each answer given is recorded without error",
                            "the units were chosen by simple random sampling and are independent (needed only to carry the bounds to the population)"],
            "notes": ["The share among respondents equals the sampled share only if the missing units answer like the others; nothing here shows that.",
                      NOTE_SAMPLING, NOTE_PROVES]}


# ---------------------------------------------------------------- 2 by 2 table

def _ratios(a, b, c, d):
    """Risk ratio and odds ratio as (value or None, refusal reason or None) pairs."""
    if c == 0:
        rr = (None, "both_risks_zero" if a == 0 else "unexposed_risk_zero")
    else:
        rr = (Fraction(a * (c + d), c * (a + b)), None)
    odds = (None, "zero_cell") if b * c == 0 else (Fraction(a * d, b * c), None)
    return rr, odds


def two_by_two(a, b, c, d, correction="none") -> dict:
    """Risks, risk difference, risk ratio and odds ratio of a 2 by 2 table [[a, b], [c, d]] (rows: exposed, not exposed; columns: event, no
    event), all exact. A ratio with a zero in its denominator is refused with a reason, never shown as infinite. With correction "add_half"
    and at least one zero cell, the ratios are also given with 1/2 added to every cell (Haldane and Anscombe), labelled as corrected."""
    cells = []
    for raw in (a, b, c, d):
        value, refusal = _count(raw, 0, MAX_COUNT, "bad_counts")
        if refusal:
            return refusal
        cells.append(value)
    a, b, c, d = cells
    if a + b == 0 or c + d == 0:
        return _fail("empty_row")
    if not isinstance(correction, str) or correction not in CORRECTIONS:
        return _fail("bad_correction")
    risk_exposed, risk_unexposed = Fraction(a, a + b), Fraction(c, c + d)
    (rr, rr_reason), (odds, odds_reason) = _ratios(a, b, c, d)
    applied = correction == "add_half" and min(cells) == 0
    corrected = None
    if applied:
        h = Fraction(1, 2)
        (crr, _), (codds, _) = _ratios(a + h, b + h, c + h, d + h)
        corrected = {"added_to_each_cell": "1/2", "risk_ratio": _num(crr), "odds_ratio": _num(codds)}
    return {"ok": True, "table": [[a, b], [c, d]], "risk_exposed": _num(risk_exposed), "risk_unexposed": _num(risk_unexposed),
            "risk_difference": _num(risk_exposed - risk_unexposed),
            "risk_ratio": _num(rr) if rr is not None else None, "risk_ratio_refused": rr_reason,
            "odds_ratio": _num(odds) if odds is not None else None, "odds_ratio_refused": odds_reason,
            "correction": correction, "correction_applied": applied, "corrected": corrected,
            "statement": f"Under these assumptions the calculation gives a risk difference of {forensics.decimal_string(risk_exposed - risk_unexposed, 12)}.",
            "assumptions": ASSUMPTIONS + ["the rows and columns are read as given (the risk difference and risk ratio change if the table is turned)"],
            "notes": ["For significance use stats.fisher_exact; for intervals of the risk ratio and odds ratio use stats.risk_comparison.",
                      "An association is not a cause: confounding and selection can produce it.",
                      "The odds ratio is close to the risk ratio only when the event is rare in both rows."]
            + (["Adding 1/2 to each cell is a convention, not a measurement: the corrected ratios depend on it. Report them with the raw counts."] if applied else [])
            + [NOTE_PROVES]}


# ---------------------------------------------------------------- sample size and margin for a proportion

def sample_size_for_proportion(margin, confidence=None, z=None, z_source=None, p="1/2", population="none") -> dict:
    """The sample size for a margin of error on a proportion: n0 = z^2 p (1 - p) / margin^2, rounded up. With a population size N, Cochran's
    finite population correction n = n0 / (1 + (n0 - 1) / N) is applied to the exact n0, then rounded up. p = 1/2 gives the largest n."""
    e = _exact(margin)
    if e is None or not 0 < e < 1:
        return _fail("bad_margin")
    zv, z_info, refusal = _z(confidence, z, z_source)
    if refusal:
        return refusal
    q = _exact(p)
    if q is None or not 0 < q < 1:
        return _fail("bad_p")
    big_n, refusal = _population(population)
    if refusal:
        return refusal
    n0 = zv * zv * q * (1 - q) / (e * e)
    exact = n0 if big_n is None else n0 / (1 + (n0 - 1) / big_n)
    n = -(-exact.numerator // exact.denominator)
    if n > MAX_SAMPLE:
        return _fail("too_big")
    return {"ok": True, "margin": _num(e), "z": z_info, "p": _num(q), "population": big_n, "n_without_correction": _num(n0),
            "n_exact": _num(exact), "sample_size": n, "approximate": True,
            "formula": "n0 = z^2 p (1 - p) / margin^2" + ("" if big_n is None else "; n = n0 / (1 + (n0 - 1) / N)") + "; rounded up",
            "statement": f"Under these assumptions the calculation gives a sample size of {n}.",
            "assumptions": ASSUMPTIONS + ["the sample is large enough for the normal approximation"],
            "notes": [NOTE_NORMAL, "Plan for nonresponse separately: units that do not answer shrink the sample and can bias it.", NOTE_PROVES]}


def margin_for_sample(n, confidence=None, z=None, z_source=None, p="1/2", population="none") -> dict:
    """The margin of error of a proportion from a sample of n: z * sqrt(p (1 - p) / n), times sqrt((N - n) / (N - 1)) with a population size N.
    The square is exact; the margin is a bracket of two decimals that contains the square root."""
    size, refusal = _count(n, 1, MAX_SAMPLE, "bad_n")
    if refusal:
        return refusal
    zv, z_info, refusal = _z(confidence, z, z_source)
    if refusal:
        return refusal
    q = _exact(p)
    if q is None or not 0 < q < 1:
        return _fail("bad_p")
    big_n, refusal = _population(population)
    if refusal:
        return refusal
    if big_n is not None and size > big_n:
        return _fail("sample_larger_than_population")
    square = zv * zv * q * (1 - q) / size
    if big_n is not None:
        square *= Fraction(big_n - size, big_n - 1)
    low, high = _root_bracket(square)
    return {"ok": True, "n": size, "z": z_info, "p": _num(q), "population": big_n, "margin_squared": _num(square), "margin_low": low, "margin_high": high,
            "approximate": True,
            "formula": "margin = z sqrt(p (1 - p) / n)" + ("" if big_n is None else " sqrt((N - n) / (N - 1))"),
            "statement": f"Under these assumptions the calculation gives a margin of error between {low} and {high}.",
            "assumptions": ASSUMPTIONS + ["the sample is large enough for the normal approximation"],
            "notes": [NOTE_NORMAL, NOTE_PROVES]}
