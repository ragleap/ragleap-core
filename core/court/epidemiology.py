"""AI court checks for outbreaks and public health: attack rates, incidence, case fatality, the SMR and the epidemic curve (part of #1994, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

Exact and approximate: every rate, ratio, expected count and bin count here is an exact fraction or a whole number.

What this does and does not do: it takes aggregate counts and dates only, never a record about a person (#1849). It computes what the counts
give under stated assumptions (a closed population, complete case finding). It never diagnoses, never names a person, a cause or a source of an
outbreak, and never says a rate proves anything. A result is a signal for an epidemiologist. Intervals for a proportion are stats.wilson_interval;
risk ratios and odds ratios are study_checks.two_by_two and stats.risk_comparison; changes in a series over time are timeseries.
"""
from fractions import Fraction

from core.court import forensics, stats, study_checks

MAX_POPULATION = 10 ** 12
MAX_PERSON_TIME = 10 ** 15
MAX_PER = 10 ** 12
MAX_LABEL = 100
NOTE_SIGNAL = "Under these assumptions only. This is a signal for an epidemiologist: it names no one, makes no diagnosis and does not show a cause."
NOTE_PROPORTION = "This is a proportion of people, not a rate over time. For an interval use stats.wilson_interval."
CLOSED = "the population is closed: nobody joined or left during the period"
COMPLETE = "case finding is complete: every case in the population was found and counted once"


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


def incidence_rate(cases, person_time, per=1, unit="person-years") -> dict:
    """Incidence rate: new cases / person-time at risk, times `per` (1000 gives cases per 1000 person-years). Exact. `unit` names the
    person-time unit and is only a label: the caller makes sure `person_time` is counted in it."""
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
    return {"ok": True, "cases": k, "person_time": _num(time), "unit": name, "per": scale, "rate_per_unit": _num(rate), "rate": _num(scaled),
            "rate_text": f"{_dec(scaled)} cases per {scale} {name}", "formula": "incidence rate = new cases / person-time at risk",
            "statement": f"Under these assumptions the calculation gives {_dec(scaled)} new cases per {scale} {name}.",
            "assumptions": [COMPLETE, "person-time counts only time at risk: it stops at a person's first case, death or end of follow-up",
                            "the rate is the same over the period (one rate summarises the whole period)"],
            "notes": ["The rate depends on how the person-time was counted; check it against the evidence ledger.", NOTE_SIGNAL]}
