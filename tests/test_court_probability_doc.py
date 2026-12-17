"""docs/court-probability.md says what core/court/probability.py does: functions, error codes, limits, notes."""
import inspect
import pathlib
import re

from core.court import probability as P

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-probability.md").read_text()
SRC = inspect.getsource(P)
PUBLIC = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
CODES = ["bad_prior", "bad_likelihood_ratio", "bad_p_e_given_h", "bad_p_e_given_not_h", "undefined", "independence_not_stated", "bad_ratios", "bad_prevalence",
         "bad_sensitivity", "bad_false_positive_rate", "bad_population", "bad_priors", "bad_claimed", "bad_tolerance", "bad_probability", "bad_chances",
         "bad_people", "bad_days"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["bayes", "bayes_from_probabilities", "birthday", "chain", "check_claimed_posterior", "coincidence", "match_probability",
                             "natural_frequencies", "posterior_table"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (P.MAX_ITEMS, P.MAX_POPULATION, P.MAX_PEOPLE, P.MAX_DAYS, P.PRECISION, P.DIGITS) == (50, 10 ** 15, 400, 10 ** 6, 200, 30)
    assert str(P.MIN_P) == "1/" + "1" + "0" * 80 and str(P.TOLERANCE) == "1/1000"
    assert ("At most 50 items in a list, a population or number of chances of at most 1000000000000000, 400 people in the birthday problem, 1000000 values in it, "
            "and a probability for a match or coincidence of 1e-80 or more (or exactly 0). The chance of at least one match is computed with 200 digits and shown "
            "with 30 significant digits.") in DOC
    assert P.MAX_SHOWN_BITS == 12000 and "more than 12000 bits in its numerator or denominator is too long to print" in DOC and "`too large to show`" in DOC
    for text in ("12 places", "1/1000 unless given", "up to 50 likelihood ratios", "up to 50 priors", "365 days unless given"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC
    assert "A posterior is never \"the probability of guilt\"" in DOC
    assert "A float is refused because it is not exact." in DOC
    assert "The same witness, the same lab, copies of one report and a shared cause are not independent." in DOC
    assert "A rare match is not a unique one" in DOC
    assert P.NOTE_INPUTS and "inputs" in P.NOTE_INPUTS and "not independent" in P.NOTE_INDEPENDENT
