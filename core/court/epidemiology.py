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

MAX_COUNT = 10 ** 9
MAX_POPULATION = 10 ** 12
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
