"""AI court mathematics: probability and the errors people make with it (#1974, part of the toolkit #1973).

Plain code, standard library only, exact fractions (no floats): the result of every function is exact, with a decimal shown next to it.
Numbers are given as whole numbers, fractions or decimals written as text ("3/4", "0.01", "1e-6"); a float is refused because it is not exact.
Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

What this does and does not do: it carries a prior and the strength of evidence to a posterior, and it shows the usual mistakes (a
transposed conditional, a rare match with no population, a product of evidence that is not independent, coincidences judged without the
number of chances). The prior and the likelihoods are INPUTS, taken from the evidence ledger or a sourced table; this code does not find
them, and a posterior is never "the probability of guilt".
"""
from decimal import Decimal, localcontext
from fractions import Fraction

from core.court import forensics

MAX_ITEMS = 50
MAX_SHOWN_BITS = 12_000
MAX_POPULATION = 10 ** 15
MAX_PEOPLE = 400
MAX_DAYS = 10 ** 6
MIN_P = Fraction(1, 10 ** 80)
PRECISION = 200
DIGITS = 30
TOLERANCE = Fraction(1, 1000)

NOTE_INPUTS = "The prior and the likelihoods are inputs from the case file; the result is only as good as they are."
NOTE_INDEPENDENT = ("The product is valid only if the items are independent given the hypothesis. The same witness, the same lab, copies "
                    "of one report or a shared cause are not independent.")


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


def _value(raw):
    """An exact number from a whole number, a Fraction or text; None for anything else (floats and booleans included)."""
    return forensics.parse_number(raw)


def _prob(raw):
    v = _value(raw)
    return v if v is not None and 0 <= v <= 1 else None


def _count(raw, limit):
    v = _value(raw)
    return int(v) if v is not None and v.denominator == 1 and 1 <= v <= limit else None


def _posterior(prior: Fraction, a: Fraction, b: Fraction):
    """P(H|E) = prior*a / (prior*a + (1-prior)*b), or None when both terms are zero (the evidence is impossible either way)."""
    top = prior * a
    bottom = top + (1 - prior) * b
    return None if bottom == 0 else top / bottom


def _update(p: Fraction, lr: Fraction):
    """(posterior, posterior odds) from a prior and a likelihood ratio; the odds are None for a prior of exactly 0 or 1."""
    if p == 0 or p == 1:
        return p, None
    odds = p / (1 - p) * lr
    return odds / (1 + odds), odds


def bayes(prior, likelihood_ratio) -> dict:
    """The prior and a likelihood ratio (P(E|H) divided by P(E|not H), at least 0) give the posterior, by odds."""
    p, lr = _prob(prior), _value(likelihood_ratio)
    if p is None:
        return _fail("bad_prior")
    if lr is None or lr < 0:
        return _fail("bad_likelihood_ratio")
    post, odds = _update(p, lr)
    return {"ok": True, "prior": _num(p), "likelihood_ratio": _num(lr), "posterior": _num(post),
            "posterior_odds": _num(odds) if odds is not None else None,
            "notes": [NOTE_INPUTS] + (["A prior of exactly 0 or 1 cannot be moved by evidence."] if odds is None else [])}


def bayes_from_probabilities(prior, p_e_given_h, p_e_given_not_h) -> dict:
    """The posterior from the prior and the two probabilities of the evidence, with the likelihood ratio (infinite when the second is 0)."""
    p, a, b = _prob(prior), _prob(p_e_given_h), _prob(p_e_given_not_h)
    if p is None:
        return _fail("bad_prior")
    if a is None:
        return _fail("bad_p_e_given_h")
    if b is None:
        return _fail("bad_p_e_given_not_h")
    post = _posterior(p, a, b)
    if post is None:
        return _fail("undefined")
    return {"ok": True, "prior": _num(p), "p_e_given_h": _num(a), "p_e_given_not_h": _num(b), "posterior": _num(post),
            "likelihood_ratio": _num(a / b) if b != 0 else "infinite", "notes": [NOTE_INPUTS]}


def chain(prior, ratios, independent=None) -> dict:
    """Carry the prior through several likelihood ratios. `independent` must be True: the caller says the items are independent given the
    hypothesis, and that statement is returned with the result. Without it the call is refused."""
    if independent is not True:
        return _fail("independence_not_stated")
    p = _prob(prior)
    if p is None:
        return _fail("bad_prior")
    if not isinstance(ratios, (list, tuple)) or not 1 <= len(ratios) <= MAX_ITEMS:
        return _fail("bad_ratios")
    values = [_value(r) for r in ratios]
    if any(v is None or v < 0 for v in values):
        return _fail("bad_likelihood_ratio")
    steps, current = [], p
    for v in values:
        current = _update(current, v)[0]
        steps.append(_num(current))
    return {"ok": True, "prior": _num(p), "posterior": steps[-1], "steps": steps, "assumption": "the items are independent given the hypothesis",
            "notes": [NOTE_INPUTS, NOTE_INDEPENDENT]}


def natural_frequencies(prevalence, sensitivity, false_positive_rate, population=100000) -> dict:
    """The same arithmetic as whole counts of people: of `population`, how many have the condition, how many test positive, and what share of
    the positives really have it."""
    prev, sens, fpr = _prob(prevalence), _prob(sensitivity), _prob(false_positive_rate)
    pop = _count(population, MAX_POPULATION)
    if prev is None:
        return _fail("bad_prevalence")
    if sens is None:
        return _fail("bad_sensitivity")
    if fpr is None:
        return _fail("bad_false_positive_rate")
    if pop is None:
        return _fail("bad_population")
    have = pop * prev
    true_pos, false_pos = have * sens, (pop - have) * fpr
    if true_pos + false_pos == 0:
        return _fail("undefined")
    return {"ok": True, "population": pop, "have_condition": _num(have), "true_positives": _num(true_pos), "false_positives": _num(false_pos),
            "share_of_positives_with_condition": _num(true_pos / (true_pos + false_pos)), "notes": [NOTE_INPUTS]}


def posterior_table(p_e_given_h, p_e_given_not_h, priors) -> dict:
    """How the posterior moves with the prior (the base rate), for each prior in the list: the answer to "what if the prior is wrong?"."""
    a, b = _prob(p_e_given_h), _prob(p_e_given_not_h)
    if a is None:
        return _fail("bad_p_e_given_h")
    if b is None:
        return _fail("bad_p_e_given_not_h")
    if not isinstance(priors, (list, tuple)) or not 1 <= len(priors) <= MAX_ITEMS:
        return _fail("bad_priors")
    rows = []
    for raw in priors:
        p = _prob(raw)
        if p is None:
            return _fail("bad_priors")
        post = _posterior(p, a, b)
        rows.append({"prior": _num(p), "posterior": _num(post) if post is not None else None})
    return {"ok": True, "rows": rows, "notes": [NOTE_INPUTS]}


def check_claimed_posterior(prior, p_e_given_h, p_e_given_not_h, claimed, tolerance=None) -> dict:
    """Check a claim "P(H|E) is `claimed`" against the posterior these numbers give. `transposed` is True when the claim equals one minus
    P(E|not H) (the classic "the chance of innocence is the chance of a coincidental match") or P(E|H): the two conditionals were swapped."""
    p, a, b, c = _prob(prior), _prob(p_e_given_h), _prob(p_e_given_not_h), _prob(claimed)
    tol = TOLERANCE if tolerance is None else _value(tolerance)
    if p is None:
        return _fail("bad_prior")
    if a is None:
        return _fail("bad_p_e_given_h")
    if b is None:
        return _fail("bad_p_e_given_not_h")
    if c is None:
        return _fail("bad_claimed")
    if tol is None or not 0 <= tol <= 1:
        return _fail("bad_tolerance")
    post = _posterior(p, a, b)
    if post is None:
        return _fail("undefined")
    gap = abs(c - post)
    consistent = gap <= tol
    transposed = (not consistent) and (c == 1 - b or c == a)
    return {"ok": True, "claimed": _num(c), "posterior": _num(post), "gap": _num(gap), "consistent": consistent, "transposed": transposed,
            "notes": [NOTE_INPUTS] + (["The claim swaps P(E|H) and P(H|E): a rare match is not the probability of the hypothesis."] if transposed else [])}


def _at_least_one(p: Fraction, tries: int) -> str:
    """1 - (1-p)**tries to DIGITS significant digits, computed with PRECISION digits."""
    with localcontext() as ctx:                  # (p = 0 gives 0 and p = 1 gives 1 without a special case)
        ctx.prec = PRECISION
        q = (Decimal(1) - Decimal(p.numerator) / Decimal(p.denominator)) ** tries
        return format(Decimal(1) - q, ".%dg" % DIGITS)


def match_probability(random_match_probability, population) -> dict:
    """A profile with a random match probability p, and `population` other people who could be the source: how many other matches are
    expected, and the chance that at least one other person matches. A rare match is not a unique one."""
    p, n = _prob(random_match_probability), _count(population, MAX_POPULATION)
    if p is None or (p != 0 and p < MIN_P):
        return _fail("bad_probability")
    if n is None:
        return _fail("bad_population")
    return {"ok": True, "random_match_probability": _num(p), "population": n, "expected_other_matches": _num(n * p),
            "chance_of_at_least_one_other_match": _at_least_one(p, n),
            "notes": ["The probability is for a person chosen at random; relatives and a searched database change it.",
                      "A match shows that a person cannot be ruled out, not that the person is the source."]}


def coincidence(probability_each, chances) -> dict:
    """An event of probability p at each of `chances` independent opportunities: the chance it happens at least once. Judge "what a
    coincidence" by this number, not by p."""
    p, k = _prob(probability_each), _count(chances, MAX_POPULATION)
    if p is None or (p != 0 and p < MIN_P):
        return _fail("bad_probability")
    if k is None:
        return _fail("bad_chances")
    return {"ok": True, "probability_each": _num(p), "chances": k, "expected_times": _num(k * p), "chance_of_at_least_once": _at_least_one(p, k),
            "notes": ["Assumes the chances are independent and equally likely."]}


def birthday(people, days=365) -> dict:
    """The chance that at least two of `people` share one of `days` equally likely values (exact)."""
    n, d = _count(people, MAX_PEOPLE), _count(days, MAX_DAYS)
    if n is None:
        return _fail("bad_people")
    if d is None:
        return _fail("bad_days")
    none = Fraction(1)
    for i in range(n):
        none *= Fraction(d - i, d)                    # becomes 0 at i = d, so more people than values always share
    return {"ok": True, "people": n, "days": d, "chance_of_a_shared_value": _num(1 - none),
            "notes": ["Pairs grow much faster than people: %d people make %d pairs." % (n, n * (n - 1) // 2)]}
