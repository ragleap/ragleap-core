"""AI court checks for outbreaks and public health: attack rates, incidence, case fatality, the SMR, direct standardization and the epidemic
curve (part of #1994, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

Exact and approximate: every rate, ratio, expected count and bin count here is an exact fraction or a whole number. The results that are
not are the optional intervals. For an incidence rate or an SMR they are exact Poisson limits (Garwood), whose definition is exact but whose
limits are found numerically (bisection with 60 significant digits, rounded outward); see INTERVAL_METHOD. For a directly standardized rate it
is the gamma interval of Fay and Feuer, which is itself an approximation, with gamma quantiles found the same way; see GAMMA_METHOD.

What this does and does not do: it takes aggregate counts and dates only, never a record about a person (#1849). It computes what the counts
give under stated assumptions (a closed population, complete case finding). It never diagnoses, never names a person, a cause or a source of an
outbreak, and never says a rate proves anything. A result is a signal for an epidemiologist. Intervals for a proportion are stats.wilson_interval;
risk ratios and odds ratios are study_checks.two_by_two and stats.risk_comparison; changes in a series over time are timeseries.
"""
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from fractions import Fraction

from core.court import forensics, stats, study_checks

MAX_POPULATION = 10 ** 12
MAX_PERSON_TIME = 10 ** 15
MAX_PER = 10 ** 12
MAX_LABEL = 100
MAX_SOURCE = 500
MAX_BANDS = 200
MAX_ONSETS = 100_000
MAX_BIN_DAYS = 366
MAX_BINS = 5000
MAX_INTERVAL_COUNT = 1000
PRECISION = 60
LIMIT_PLACES = 10
BISECTION_WIDTH = Decimal("1e-25")
GAMMA_TAIL = Decimal("1e-60")
# Two-sided confidence levels: the share left out, split equally between the two tails. These are the levels of the published table the tests use.
CONFIDENCE = {"80": Fraction(1, 5), "90": Fraction(1, 10), "95": Fraction(1, 20), "98": Fraction(1, 50), "99": Fraction(1, 100), "99.8": Fraction(1, 500)}
INTERVAL_METHOD = ("exact Poisson limits (Garwood): the lower limit is the mean that makes a count this large or larger have probability alpha/2, "
                   "the upper limit the mean that makes a count this small or smaller have probability alpha/2. The definition is exact; the limits are "
                   "found by bisection on the Poisson tail sums with 60 significant digits to within 1e-25, then rounded outward to 10 decimal places.")
POISSON = "the count follows a Poisson distribution: cases occur independently at a constant rate"
GAMMA_METHOD = ("gamma interval of Fay and Feuer (Statistics in Medicine 1997; 16: 791-801), an approximation: with w_i = (standard share of band i) / "
                "(study population of band i), y = sum w_i x cases_i, v = sum w_i^2 x cases_i and wM the largest w_i, the lower limit is the alpha/2 "
                "quantile of a gamma distribution with shape y^2/v and scale v/y (0 when y is 0) and the upper limit is the 1 - alpha/2 quantile of "
                "a gamma distribution with shape (y + wM)^2/(v + wM^2) and scale (v + wM^2)/(y + wM). Each quantile is computed for scale 1 in 60 "
                "significant digits: the incomplete gamma series is summed until the terms left are below 1e-60 of the sum and divided by the same "
                "series at a point where the Chernoff bound on the upper tail is below 1e-60; bisection runs to within 1e-25 and the quantile is "
                "rounded outward to 10 decimal places, then multiplied by the exact scale.")
POISSON_BANDS = "the cases in each band follow a Poisson distribution and the bands are independent of each other"
NOTE_GAMMA = ("The gamma interval is an approximation. Fay and Feuer show it is exact when the standard is proportional to the study population, "
              "and it was conservative (too wide rather than too narrow) in their simulations.")
BAND_FIELDS = ("band", "rate", "per", "population", "source", "source_date")
NOTE_SIGNAL = "Under these assumptions only. This is a signal for an epidemiologist: it names no one, makes no diagnosis and does not show a cause."
NOTE_PROPORTION = "This is a proportion of people, not a rate over time. For an interval use stats.wilson_interval."
CLOSED = "the population is closed: nobody joined or left during the period"
COMPLETE = "case finding is complete: every case in the population was found and counted once"
STUDY_FIELDS = ("band", "cases", "population")
STANDARD_FIELDS = ("name", "source", "source_date", "bands")
STANDARD_BAND_FIELDS = ("band", "weight")
# A reference table with its source and date, in the shape direct_standardized_rate takes. The source prints the age bands with en dashes; they are hyphens here.
STANDARD_MILLION_1940 = {
    "name": "US 1940 standard million (NCHS)",
    "source": ("Curtin LR, Klein RJ. Direct standardization (age-adjusted death rates). Healthy People 2000 Statistical Notes No. 6 Revised, "
               "National Center for Health Statistics, appendix table II, https://www.cdc.gov/nchs/data/statnt/statnt06rv.pdf"),
    "source_date": "March 1995; read 2026-12-20",
    "bands": [{"band": b, "weight": w} for b, w in (
        ("Under 1 year", 15343), ("1-4 years", 64718), ("5-14 years", 170355), ("15-24 years", 181677), ("25-34 years", 162066),
        ("35-44 years", 139237), ("45-54 years", 117811), ("55-64 years", 80294), ("65-74 years", 48426), ("75-84 years", 17303),
        ("85 years and over", 2770))],
}
NOTE_INDEX = ("A directly standardized rate is an index for comparison only: its size depends on the standard chosen. Compare two such rates "
              "only when both use the same standard.")
NOTE_SMALL = ("Rates from few cases vary a lot from chance alone; Curtin and Klein (NCHS, 1995) give at least 25 deaths in total as a very rough "
              "guide.")
NOTE_ROUNDING = ("This uses the exact band rates. NCHS rounds band rates to one decimal before weighting, so a published rate can differ in the "
                 "last place.")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _count(raw, low, high, bad):
    return study_checks._count(raw, low, high, bad)


def _num(value):
    return stats._num(value)


def _dec(value):
    return forensics.decimal_string(value, 12)


# ---------------------------------------------------------------- exact Poisson limits for a count

def _poisson_cdf(k, mu):
    """P(X <= k) for a Poisson mean mu (a Decimal), summed term by term in the current context."""
    term = (-mu).exp()
    total = term
    for j in range(1, k + 1):
        term = term * mu / j
        total += term
    return total


def _bisect(k, target, lo, hi):
    """The bracket [lo, hi] around the mean where P(X <= k) falls to `target` (the sum falls as the mean grows)."""
    while hi - lo > BISECTION_WIDTH:
        mid = (lo + hi) / 2
        if _poisson_cdf(k, mid) > target:
            lo = mid
        else:
            hi = mid
    return lo, hi


def _poisson_limits(k, alpha):
    """(low, high) as Fractions: Garwood limits for a count k, rounded outward to LIMIT_PLACES places."""
    step = Decimal(1).scaleb(-LIMIT_PLACES)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        tail = Decimal(alpha.numerator) / Decimal(2 * alpha.denominator)
        low = Decimal(0)
        if k > 0:
            low = _bisect(k - 1, 1 - tail, Decimal(0), Decimal(k))[0].quantize(step, rounding=ROUND_FLOOR)
        top = Decimal(k + 10)
        while _poisson_cdf(k, top) > tail:
            top *= 2
        high = _bisect(k, tail, Decimal(k), top)[1].quantize(step, rounding=ROUND_CEILING)
    return Fraction(low), Fraction(high)


def _outward(value, up):
    """A 12-place decimal rounded away from the inside of the interval (down for a low end, up for a high end)."""
    scaled = value * 10 ** 12
    whole = -(-scaled.numerator // scaled.denominator) if up else scaled.numerator // scaled.denominator
    return forensics.decimal_string(Fraction(whole, 10 ** 12), 12)


def _interval(k, confidence, scale):
    """(interval dict, None), (None, None) when no confidence was asked for, or (None, refusal). The count limits are multiplied by `scale`."""
    if confidence is None:
        return None, None
    if not isinstance(confidence, str) or confidence not in CONFIDENCE:
        return None, _fail("bad_confidence")
    if k > MAX_INTERVAL_COUNT:
        return None, _fail("too_big")
    low, high = _poisson_limits(k, CONFIDENCE[confidence])
    return {"confidence": confidence + "%", "count_low": forensics.decimal_string(low, LIMIT_PLACES), "count_high": forensics.decimal_string(high, LIMIT_PLACES),
            "low": _outward(low * scale, False), "high": _outward(high * scale, True), "low_exact": _num(low * scale), "high_exact": _num(high * scale),
            "method": INTERVAL_METHOD}, None


# ---------------------------------------------------------------- gamma quantiles for a shape that need not be whole

def _decimal(value):
    """A positive Fraction as a Decimal with PRECISION + 20 places, in the current context."""
    places = PRECISION + 20
    return Decimal(value.numerator * 10 ** places // value.denominator).scaleb(-places)


def _gamma_series(a, x):
    """x^a e^-x times the sum over n >= 0 of x^n / ((a+1)...(a+n)). Divided by a, this is the lower incomplete gamma function of a at x. Every
    term is positive. The sum stops once the next terms shrink by a ratio r < 1 and the bound term x r / (1 - r) on what is left is below
    GAMMA_TAIL of the sum."""
    term = total = Decimal(1)
    n = 0
    while True:
        n += 1
        term = term * x / (a + n)
        total += term
        ratio = x / (a + n + 1)
        if ratio < 1 and term * ratio / (1 - ratio) < total * GAMMA_TAIL:
            break
    return (a * x.ln() - x).exp() * total


def _gamma_far(a):
    """A point far into the upper tail of a gamma(a, 1) distribution: the Chernoff bound (t e^(1 - t))^a on the share above t x a is below
    GAMMA_TAIL there."""
    far = a + 100
    while True:
        t = far / a
        if a * (t - 1 - t.ln()) > -GAMMA_TAIL.ln():
            return far
        far *= 2


def _gamma_quantile(shape, p, up):
    """The p quantile of a gamma distribution with this shape (a Fraction of at least 1) and scale 1, as a Fraction rounded outward to
    LIMIT_PLACES places (down for a lower limit, up for an upper one). The distribution function is the series at the point over the same series
    at a far point (_gamma_far), which leaves out an upper tail below GAMMA_TAIL; the quantile is found by bisection to within BISECTION_WIDTH."""
    step = Decimal(1).scaleb(-LIMIT_PLACES)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        a = _decimal(shape)
        target = Decimal(p.numerator) / Decimal(p.denominator)
        far = _gamma_far(a)
        whole = _gamma_series(a, far)
        lo, hi = Decimal(0), far
        while hi - lo > BISECTION_WIDTH:
            mid = (lo + hi) / 2
            if _gamma_series(a, mid) < target * whole:
                lo = mid
            else:
                hi = mid
        value = hi.quantize(step, rounding=ROUND_CEILING) if up else lo.quantize(step, rounding=ROUND_FLOOR)
    return Fraction(value)


# ---------------------------------------------------------------- attack rates

def attack_rate(cases, population) -> dict:
    """Attack rate: cases / population at risk, over one outbreak period. Exact. It is a proportion (an incidence proportion), not a rate."""
    n, refusal = _count(population, 1, MAX_POPULATION, "bad_population")
    if refusal:
        return refusal
    k, refusal = _count(cases, 0, MAX_POPULATION, "bad_cases")
    if refusal:
        return refusal
    if k > n:
        return _fail("cases_above_population")
    rate = Fraction(k, n)
    return {"ok": True, "cases": k, "population": n, "attack_rate": _num(rate), "percent": _num(rate * 100),
            "formula": "attack rate = cases / population at risk",
            "statement": f"Under these assumptions the calculation gives an attack rate of {_dec(rate)} ({_dec(rate * 100)} percent).",
            "assumptions": [CLOSED, COMPLETE, "everyone in the population was at risk at the start of the period"],
            "notes": [NOTE_PROPORTION, NOTE_SIGNAL]}


def secondary_attack_rate(secondary_cases, contacts, primary_cases) -> dict:
    """Secondary attack rate: secondary cases / (people in the contact group - primary cases). `contacts` counts everyone in the group (a
    household, a ward), primary cases included; the primary cases are taken out of the denominator because they cannot become secondary cases."""
    total, refusal = _count(contacts, 1, MAX_POPULATION, "bad_contacts")
    if refusal:
        return refusal
    primary, refusal = _count(primary_cases, 0, MAX_POPULATION, "bad_primary_cases")
    if refusal:
        return refusal
    secondary, refusal = _count(secondary_cases, 0, MAX_POPULATION, "bad_secondary_cases")
    if refusal:
        return refusal
    if primary >= total:
        return _fail("no_one_at_risk")
    at_risk = total - primary
    if secondary > at_risk:
        return _fail("cases_above_population")
    rate = Fraction(secondary, at_risk)
    return {"ok": True, "secondary_cases": secondary, "contacts": total, "primary_cases": primary, "at_risk": at_risk,
            "secondary_attack_rate": _num(rate), "percent": _num(rate * 100),
            "formula": "secondary attack rate = secondary cases / (contacts - primary cases)",
            "statement": f"Under these assumptions the calculation gives a secondary attack rate of {_dec(rate)} ({_dec(rate * 100)} percent).",
            "assumptions": [CLOSED, COMPLETE, "the caller sorted primary and secondary cases (for example, secondary cases began within one incubation period after a primary case)",
                            "every contact who was not a primary case was susceptible"],
            "notes": ["A secondary case shows when it began, not who passed the infection to whom: a shared exposure can look the same.", NOTE_PROPORTION, NOTE_SIGNAL]}


# ---------------------------------------------------------------- case fatality

def case_fatality_ratio(deaths, cases, still_ill=0) -> dict:
    """Case fatality ratio: deaths among cases / cases. Exact. `still_ill` counts cases whose outcome is not known yet; with any, the ratio is
    also given as bounds: none of them die (deaths / cases) or all of them die ((deaths + still_ill) / cases)."""
    n, refusal = _count(cases, 1, MAX_POPULATION, "bad_cases")
    if refusal:
        return refusal
    dead, refusal = _count(deaths, 0, MAX_POPULATION, "bad_deaths")
    if refusal:
        return refusal
    open_cases, refusal = _count(still_ill, 0, MAX_POPULATION, "bad_still_ill")
    if refusal:
        return refusal
    if dead > n:
        return _fail("deaths_above_cases")
    if dead + open_cases > n:
        return _fail("still_ill_above_survivors")
    ratio = Fraction(dead, n)
    bounds = None
    if open_cases:
        bounds = {"low": _num(ratio), "high": _num(Fraction(dead + open_cases, n))}
    return {"ok": True, "deaths": dead, "cases": n, "still_ill": open_cases, "case_fatality_ratio": _num(ratio), "percent": _num(ratio * 100),
            "bounds_if_still_ill_resolve": bounds, "formula": "case fatality ratio = deaths among cases / cases",
            "statement": f"Under these assumptions the calculation gives a case fatality ratio of {_dec(ratio)} ({_dec(ratio * 100)} percent).",
            "assumptions": [COMPLETE, "each death counted was a death of one of the cases", "outcomes are known for every case except those counted as still ill"],
            "notes": [("Cases still ill can still die, so a ratio counted during an outbreak can be too low (right censoring). Mild cases that were never "
                       "found make it too high."), "The ratio is a proportion of cases, not a rate over time, and it is not the death rate of the population.",
                      NOTE_SIGNAL]}


# ---------------------------------------------------------------- incidence rate (person-time)

def _label(raw, limit):
    return raw.strip() if isinstance(raw, str) and raw.strip() and len(raw) <= limit else None


def incidence_rate(cases, person_time, per=1, unit="person-years", confidence=None) -> dict:
    """Incidence rate: new cases / person-time at risk, times `per` (1000 gives cases per 1000 person-years). Exact. `unit` names the
    person-time unit and is only a label: the caller makes sure `person_time` is counted in it. With `confidence` (a key of CONFIDENCE) the
    result also gives exact Poisson limits for the rate, for counts of at most MAX_INTERVAL_COUNT."""
    k, refusal = _count(cases, 0, MAX_POPULATION, "bad_cases")
    if refusal:
        return refusal
    if type(person_time) is int and person_time > MAX_PERSON_TIME:
        return _fail("too_big")
    time = study_checks._exact(person_time)
    if time is None or time <= 0:
        return _fail("bad_person_time")
    if time > MAX_PERSON_TIME:
        return _fail("too_big")
    scale, refusal = _count(per, 1, MAX_PER, "bad_per")
    if refusal:
        return refusal
    name = _label(unit, MAX_LABEL)
    if name is None:
        return _fail("bad_unit")
    rate = Fraction(k) / time
    scaled = rate * scale
    interval, refusal = _interval(k, confidence, scale / time)
    if refusal:
        return refusal
    return {"ok": True, "cases": k, "person_time": _num(time), "unit": name, "per": scale, "rate_per_unit": _num(rate), "rate": _num(scaled), "interval": interval,
            "rate_text": f"{_dec(scaled)} cases per {scale} {name}", "formula": "incidence rate = new cases / person-time at risk",
            "statement": f"Under these assumptions the calculation gives {_dec(scaled)} new cases per {scale} {name}.",
            "assumptions": [COMPLETE, "person-time counts only time at risk: it stops at a person's first case, death or end of follow-up",
                            "the rate is the same over the period (one rate summarises the whole period)"]
            + ([POISSON, "the person-time is treated as known without error"] if interval else []),
            "notes": ["The rate depends on how the person-time was counted; check it against the evidence ledger.", NOTE_SIGNAL]}


# ---------------------------------------------------------------- standardized mortality ratio (indirect standardization)

def _band(entry, index):
    """(band dict, None) or (None, refusal) for one entry of the reference rates."""
    if type(entry) is not dict or len(entry) != len(BAND_FIELDS) or any(type(key) is not str for key in entry) or set(entry) != set(BAND_FIELDS):
        return None, _fail("bad_band_entry", index=index, fields=list(BAND_FIELDS))
    label = _label(entry["band"], MAX_LABEL)
    if label is None:
        return None, _fail("bad_band", index=index)
    rate = study_checks._exact(entry["rate"])
    if rate is None or rate < 0:
        return None, _fail("bad_rate", index=index)
    per, refusal = _count(entry["per"], 1, MAX_PER, "bad_per")
    if refusal:
        return None, dict(refusal, index=index)
    people, refusal = _count(entry["population"], 0, MAX_POPULATION, "bad_population")
    if refusal:
        return None, dict(refusal, index=index)
    source = _label(entry["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source", index=index)
    source_date = _label(entry["source_date"], MAX_LABEL)
    if source_date is None:
        return None, _fail("missing_source_date", index=index)
    return {"band": label, "rate": rate, "per": per, "population": people, "source": source, "source_date": source_date}, None


def standardized_mortality_ratio(observed, bands, confidence=None) -> dict:
    """SMR by indirect standardization: observed deaths / expected deaths, where expected = the sum over bands of reference rate / per x the
    study population in that band. Exact. Each band is a dict with the fields in BAND_FIELDS: the band label (an age band, say "45-49"), the
    reference rate, the `per` it is quoted for (100000 for a rate per 100,000), the study population in that band, and the source and date of the
    rate. The rate must cover the same length of time as the observed deaths. With `confidence` the result also gives exact Poisson limits for
    the SMR: the limits for the observed count divided by the expected count, which is treated as known without error."""
    o, refusal = _count(observed, 0, MAX_POPULATION, "bad_observed")
    if refusal:
        return refusal
    if not isinstance(bands, (list, tuple)) or not bands:
        return _fail("bad_bands")
    if len(bands) > MAX_BANDS:
        return _fail("too_big")
    parsed, seen = [], set()
    for index, entry in enumerate(bands):
        band, refusal = _band(entry, index)
        if refusal:
            return refusal
        if band["band"] in seen:
            return _fail("duplicate_band", index=index)
        seen.add(band["band"])
        parsed.append(band)
    rows = [{"band": b["band"], "rate": _num(b["rate"]), "per": b["per"], "population": b["population"],
             "expected": _num(b["rate"] * b["population"] / b["per"]), "source": b["source"], "source_date": b["source_date"]} for b in parsed]
    expected = sum((b["rate"] * b["population"] / b["per"] for b in parsed), Fraction(0))
    if expected == 0:
        return _fail("zero_expected")
    smr = Fraction(o) / expected
    interval, refusal = _interval(o, confidence, 1 / expected)
    if refusal:
        return refusal
    sources = []
    for b in parsed:
        if [b["source"], b["source_date"]] not in sources:
            sources.append([b["source"], b["source_date"]])
    return {"ok": True, "observed": o, "expected": _num(expected), "smr": _num(smr), "smr_times_100": _num(smr * 100), "excess": _num(o - expected), "interval": interval,
            "bands": rows, "sources": sources, "formula": "SMR = observed / expected; expected = sum of rate / per x population over the bands",
            "statement": f"Under these assumptions the calculation gives an SMR of {_dec(smr)} ({o} observed, {_dec(expected)} expected).",
            "assumptions": ["the reference rates apply to the study population band by band",
                            "the rates cover the same length of time as the observed deaths", "the bands cover the whole study population and do not overlap",
                            "the observed deaths are complete and come from the same population and period"]
            + ([POISSON, "the expected count is treated as known without error"] if interval else []),
            "notes": [("An SMR compares one population with the reference rates only. Two SMRs with different age structures are not comparable with "
                       "each other."), "An SMR above 1 is more deaths than the reference rates give; it does not show why.", NOTE_SIGNAL]}


# ---------------------------------------------------------------- directly standardized rate

def _bad_entry(entry, fields, index, part):
    """A refusal if `entry` is not a dict with exactly these text keys, else None."""
    if type(entry) is not dict or len(entry) != len(fields) or any(type(key) is not str for key in entry) or set(entry) != set(fields):
        return _fail("bad_band_entry", index=index, part=part, fields=list(fields))
    return None


def _study_bands(bands):
    """([band dicts], None) or (None, refusal) for the study group: a label, a case count and a population per band."""
    if not isinstance(bands, (list, tuple)) or not bands:
        return None, _fail("bad_bands", part="bands")
    if len(bands) > MAX_BANDS:
        return None, _fail("too_big")
    parsed, seen = [], set()
    for index, entry in enumerate(bands):
        refusal = _bad_entry(entry, STUDY_FIELDS, index, "bands")
        if refusal:
            return None, refusal
        label = _label(entry["band"], MAX_LABEL)
        if label is None:
            return None, _fail("bad_band", index=index, part="bands")
        if label in seen:
            return None, _fail("duplicate_band", index=index, part="bands")
        seen.add(label)
        people, refusal = _count(entry["population"], 0, MAX_POPULATION, "bad_population")
        if refusal:
            return None, dict(refusal, index=index, part="bands")
        cases, refusal = _count(entry["cases"], 0, MAX_POPULATION, "bad_cases")
        if refusal:
            return None, dict(refusal, index=index, part="bands")
        if people == 0:
            return None, _fail("zero_population", index=index, part="bands")
        if cases > people:
            return None, _fail("cases_above_population", index=index, part="bands")
        parsed.append({"band": label, "cases": cases, "population": people})
    return parsed, None


def _standard(standard):
    """(standard dict, None) or (None, refusal): a name, a source, its date and a weight per band (any nonnegative exact number)."""
    if type(standard) is not dict or any(type(key) is not str for key in standard) or set(standard) != set(STANDARD_FIELDS):
        return None, _fail("bad_standard", fields=list(STANDARD_FIELDS))
    name = _label(standard["name"], MAX_LABEL)
    if name is None:
        return None, _fail("bad_standard_name")
    source = _label(standard["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source", part="standard")
    source_date = _label(standard["source_date"], MAX_LABEL)
    if source_date is None:
        return None, _fail("missing_source_date", part="standard")
    bands = standard["bands"]
    if not isinstance(bands, (list, tuple)) or not bands:
        return None, _fail("bad_bands", part="standard")
    if len(bands) > MAX_BANDS:
        return None, _fail("too_big")
    weights = {}
    for index, entry in enumerate(bands):
        refusal = _bad_entry(entry, STANDARD_BAND_FIELDS, index, "standard")
        if refusal:
            return None, refusal
        label = _label(entry["band"], MAX_LABEL)
        if label is None:
            return None, _fail("bad_band", index=index, part="standard")
        if label in weights:
            return None, _fail("duplicate_band", index=index, part="standard")
        weight = study_checks._exact(entry["weight"])
        if weight is None or weight < 0:
            return None, _fail("bad_weight", index=index, part="standard")
        weights[label] = weight
    total = sum(weights.values(), Fraction(0))
    if total == 0:
        return None, _fail("zero_standard")
    return {"name": name, "source": source, "source_date": source_date, "weights": weights, "total": total}, None


def _direct(bands, standard):
    """(parsed study bands, parsed standard, None) or (None, None, refusal). The band labels must match exactly."""
    std, refusal = _standard(standard)
    if refusal:
        return None, None, refusal
    study, refusal = _study_bands(bands)
    if refusal:
        return None, None, refusal
    labels = [b["band"] for b in study]
    if set(labels) != set(std["weights"]):
        return None, None, _fail("bands_do_not_match", missing=[x for x in std["weights"] if x not in labels],
                                 extra=[x for x in labels if x not in std["weights"]])
    return study, std, None


def _gamma_interval(study, std, confidence, scale):
    """(interval dict, None), (None, None) when no confidence was asked for, or (None, refusal): the gamma interval of Fay and Feuer."""
    if confidence is None:
        return None, None
    if not isinstance(confidence, str) or confidence not in CONFIDENCE:
        return None, _fail("bad_confidence")
    if sum(b["cases"] for b in study) > MAX_INTERVAL_COUNT:
        return None, _fail("too_big")
    alpha = CONFIDENCE[confidence]
    w = [std["weights"][b["band"]] / std["total"] / b["population"] for b in study]
    y = sum((wi * b["cases"] for wi, b in zip(w, study)), Fraction(0))
    v = sum((wi * wi * b["cases"] for wi, b in zip(w, study)), Fraction(0))
    top = max(w)
    low = Fraction(0) if y == 0 else _gamma_quantile(y * y / v, alpha / 2, False) * v / y
    high = _gamma_quantile((y + top) ** 2 / (v + top * top), 1 - alpha / 2, True) * (v + top * top) / (y + top)
    return {"confidence": confidence + "%", "low": _outward(low * scale, False), "high": _outward(high * scale, True), "low_exact": _num(low * scale),
            "high_exact": _num(high * scale), "variance_per_person": _num(v), "largest_weight_per_person": _num(top), "method": GAMMA_METHOD}, None


def direct_standardized_rate(bands, standard, per=100000, confidence=None) -> dict:
    """A directly standardized (age-adjusted) rate: sum of w_i x rate_i / sum of w_i, times `per`. Exact. `bands` lists the study group, each
    band a dict with the fields in STUDY_FIELDS: a label (an age band, say "45-54 years"), the cases and the population. `standard` is a dict
    with the fields in STANDARD_FIELDS: a name, a source and its date, and the bands, each a dict with the fields in STANDARD_BAND_FIELDS: the
    same label and its weight (a standard population count or a share; only the shares matter). STANDARD_MILLION_1940 is one. Every label must
    appear in both, exactly once. With `confidence` (a key of CONFIDENCE) the result also gives the gamma interval of Fay and Feuer, for at most
    MAX_INTERVAL_COUNT cases in total."""
    scale, refusal = _count(per, 1, MAX_PER, "bad_per")
    if refusal:
        return refusal
    study, std, refusal = _direct(bands, standard)
    if refusal:
        return refusal
    rows, rate = [], Fraction(0)
    for b in study:
        share = std["weights"][b["band"]] / std["total"]
        band_rate = Fraction(b["cases"], b["population"])
        rate += share * band_rate
        rows.append({"band": b["band"], "cases": b["cases"], "population": b["population"], "rate": _num(band_rate * scale),
                     "weight": _num(share), "weighted_rate": _num(share * band_rate * scale)})
    cases, people = sum(b["cases"] for b in study), sum(b["population"] for b in study)
    crude = Fraction(cases, people)
    interval, refusal = _gamma_interval(study, std, confidence, scale)
    if refusal:
        return refusal
    echo = {"name": std["name"], "source": std["source"], "source_date": std["source_date"],
            "bands": [{"band": label, "weight": str(weight)} for label, weight in std["weights"].items()]}
    return {"ok": True, "rate": _num(rate * scale), "per": scale, "rate_per_person": _num(rate), "crude_rate": _num(crude * scale), "cases": cases,
            "population": people, "bands": rows, "standard": echo, "standard_total": _num(std["total"]), "interval": interval,
            "formula": "directly standardized rate = sum of w_i x (cases_i / population_i) / sum of w_i, times per",
            "statement": f"Under these assumptions the calculation gives a directly standardized rate of {_dec(rate * scale)} per {scale} on the standard {std['name']}.",
            "assumptions": [COMPLETE, "the cases and the population of each band come from the same population and period",
                            "the bands cover the whole study group and do not overlap", "a band label means the same age range in the study group and the standard"]
            + ([POISSON_BANDS, "the populations and the standard are treated as known without error"] if interval else []),
            "notes": [NOTE_INDEX, NOTE_SMALL, NOTE_ROUNDING] + ([NOTE_GAMMA] if interval else []) + [NOTE_SIGNAL]}



def _rate_from_result(result, which):
    """(rate per person, parsed standard, None) or (None, None, refusal). The rate is recomputed from the bands and the standard a result of
    direct_standardized_rate echoes; its other fields are not trusted."""
    bad = _fail("bad_rate_result", which=which)
    if type(result) is not dict or result.get("ok") is not True:
        return None, None, bad
    rows = result.get("bands")
    if not isinstance(rows, (list, tuple)) or len(rows) > MAX_BANDS:
        return None, None, bad
    if any(type(row) is not dict or any(field not in row for field in STUDY_FIELDS) for row in rows):
        return None, None, bad
    study, std, refusal = _direct([{field: row[field] for field in STUDY_FIELDS} for row in rows], result.get("standard"))
    if refusal:
        return None, None, dict(bad, reason=refusal["error"])
    rate = sum((std["weights"][b["band"]] / std["total"] * Fraction(b["cases"], b["population"]) for b in study), Fraction(0))
    return rate, std, None


def _same_standard(one, two):
    shares = [{label: weight / s["total"] for label, weight in s["weights"].items()} for s in (one, two)]
    return shares[0] == shares[1] and all(one[key] == two[key] for key in ("name", "source", "source_date"))


def rate_ratio(rate_a, rate_b) -> dict:
    """The ratio of two directly standardized rates, rate A / rate B, each given as the result of direct_standardized_rate. Exact. Both must use
    the same standard: the same name, source, date and shares band by band. The rates are recomputed from the bands and the standard each result
    echoes, so an edited rate field changes nothing; a band that fails the checks is refused, but a valid count that was changed cannot be told
    apart. No interval is given for the ratio."""
    a, std_a, refusal = _rate_from_result(rate_a, "a")
    if refusal:
        return refusal
    b, std_b, refusal = _rate_from_result(rate_b, "b")
    if refusal:
        return refusal
    if not _same_standard(std_a, std_b):
        return _fail("different_standards")
    if b == 0:
        return _fail("zero_rate")
    ratio = a / b
    return {"ok": True, "rate_ratio": _num(ratio), "rate_a_per_person": _num(a), "rate_b_per_person": _num(b), "difference_per_person": _num(a - b),
            "standard": std_a["name"], "formula": "rate ratio = directly standardized rate A / directly standardized rate B, on the same standard",
            "statement": f"Under these assumptions the calculation gives a rate ratio of {_dec(ratio)} (rate A over rate B, on the standard {std_a['name']}).",
            "assumptions": ["both rates use the same standard and the same bands", "the assumptions of each directly standardized rate hold"],
            "notes": [("A ratio of standardized rates depends on the standard when the band rates of the two groups do not keep the same ratio "
                       "from band to band; then compare the band rates instead."), "No interval is given for the ratio.", NOTE_SIGNAL]}

# ---------------------------------------------------------------- epidemic curve

def _day(raw):
    """A date from text "YYYY-MM-DD" (ASCII digits at fixed places, a real calendar day), or None."""
    if type(raw) is not str or len(raw) != 10 or raw[4] != "-" or raw[7] != "-":
        return None
    if not all(c in "0123456789" for i, c in enumerate(raw) if i not in (4, 7)):
        return None
    try:
        return date(int(raw[:4]), int(raw[5:7]), int(raw[8:]))
    except ValueError:
        return None


def epidemic_curve(onsets, bin_days=1, start=None) -> dict:
    """Counts of onset dates per bin of `bin_days` days. `onsets` is a list of dates "YYYY-MM-DD", one per case and nothing else: no names, no
    record numbers. The first bin starts at `start` if given (it must not be after the first onset; give a Monday for weeks from Monday) and
    at the first onset otherwise. Every bin up to the one holding the last onset is listed, empty ones too. A gap is a run of empty bins between
    the first and the last onset."""
    if not isinstance(onsets, (list, tuple)):
        return _fail("bad_onsets")
    if not onsets:
        return _fail("no_onsets")
    if len(onsets) > MAX_ONSETS:
        return _fail("too_big")
    days = [_day(x) for x in onsets]
    bad = next((i for i, d in enumerate(days) if d is None), None)
    if bad is not None:
        return _fail("bad_onset", index=bad)
    width, refusal = _count(bin_days, 1, MAX_BIN_DAYS, "bad_bin_days")
    if refusal:
        return refusal
    first, last = min(days), max(days)
    anchor = first
    if start is not None:
        anchor = _day(start)
        if anchor is None:
            return _fail("bad_start")
        if anchor > first:
            return _fail("start_after_first_onset")
    size = (last - anchor).days // width + 1
    if size > MAX_BINS:
        return _fail("too_big")
    counts = [0] * size
    for d in days:
        counts[(d - anchor).days // width] += 1
    bins = []
    for i, c in enumerate(counts):
        low = anchor + timedelta(days=i * width)
        high = date.max if (date.max - low).days < width - 1 else low + timedelta(days=width - 1)   # the calendar ends at 9999-12-31
        bins.append({"start": low.isoformat(), "end": high.isoformat(), "count": c})
    gaps, run = [], None
    for i in range((first - anchor).days // width, size):
        if counts[i] == 0 and run is None:
            run = i
        elif counts[i] and run is not None:
            gaps.append({"from": bins[run]["start"], "to": bins[i - 1]["end"], "empty_bins": i - run})
            run = None
    return {"ok": True, "cases": len(days), "first_onset": first.isoformat(), "last_onset": last.isoformat(), "span_days": (last - first).days + 1,
            "bin_days": width, "anchor": anchor.isoformat(), "bins": bins, "gaps": gaps,
            "statement": f"Under these assumptions the calculation gives {len(days)} onsets from {first.isoformat()} to {last.isoformat()} in {size} bins of {width} days.",
            "assumptions": [COMPLETE, "each date is the onset date of one case as recorded", "the bins start at the anchor date and do not overlap"],
            "notes": ["The shape of a curve does not identify the source of an outbreak or how it spread; that needs an epidemiologist and more evidence.",
                      "Recent bins are often incomplete because cases are reported late, and a gap can be a gap in reporting.",
                      "The curve depends on the bin width and the anchor; try more than one before reading a shape into it.", NOTE_SIGNAL]}
