"""AI court mathematics: probability and the usual errors (core/court/probability.py). Pure code, no database."""
import inspect
import random
from fractions import Fraction

import pytest

from core.court import probability as P


def ex(d):
    return d["exact"]


# ---------------------------------------------------------------- Bayes

def test_a_known_textbook_case_prior_one_percent_evidence_ten_to_one():
    r = P.bayes("1/100", "10")
    assert r["ok"] and ex(r["posterior"]) == "10/109" and r["posterior"]["decimal"] == "0.091743119266" and ex(r["posterior_odds"]) == "10/99"
    assert ex(r["prior"]) == "1/100" and ex(r["likelihood_ratio"]) == "10" and P.NOTE_INPUTS in r["notes"]


def test_the_same_posterior_from_the_two_probabilities_and_from_natural_frequencies():
    a = P.bayes_from_probabilities("1/100", "9/10", "9/100")
    b = P.natural_frequencies("1/100", "9/10", "9/100")
    assert ex(a["posterior"]) == "10/109" == ex(b["share_of_positives_with_condition"]) and ex(a["likelihood_ratio"]) == "10"
    assert (ex(b["have_condition"]), ex(b["true_positives"]), ex(b["false_positives"])) == ("1000", "900", "8910") and b["population"] == 100000


def test_evidence_that_is_impossible_if_the_hypothesis_is_false_gives_certainty_and_an_infinite_ratio():
    r = P.bayes_from_probabilities("1/1000", "1/2", "0")
    assert ex(r["posterior"]) == "1" and r["likelihood_ratio"] == "infinite"
    assert P.bayes_from_probabilities("1/2", "0", "0") == {"ok": False, "error": "undefined"}
    assert P.bayes_from_probabilities("0", "1/2", "1/2")["posterior"]["exact"] == "0"


def test_a_prior_of_zero_or_one_cannot_be_moved():
    for p in ("0", "1"):
        r = P.bayes(p, "1000")
        assert r["ok"] and ex(r["posterior"]) == p and r["posterior_odds"] is None and any("cannot be moved" in n for n in r["notes"])
    assert P.bayes("1/2", "0")["posterior"]["exact"] == "0"
    assert ex(P.bayes("1/2", "1")["posterior"]) == "1/2"


def test_numbers_may_be_written_as_text_fractions_decimals_or_exponents_but_not_as_floats():
    assert ex(P.bayes("0.01", "10")["posterior"]) == "10/109" == ex(P.bayes(Fraction(1, 100), 10)["posterior"]) == ex(P.bayes("1e-2", "1e1")["posterior"])
    for bad in (0.01, float("nan"), True, None, [], "abc", "", "1/0", "1e99", "0.5.5", "  ", "\u00b2"):
        assert P.bayes(bad, "2") == {"ok": False, "error": "bad_prior"}, bad
    for bad in ("-1", "-1/2", 0.5, None, "x", "1/0"):
        assert P.bayes("1/2", bad) == {"ok": False, "error": "bad_likelihood_ratio"}, bad
    for bad in ("-1/100", "101/100", "2"):
        assert P.bayes(bad, "2") == {"ok": False, "error": "bad_prior"}, bad


def test_chain_needs_the_independence_statement_and_returns_every_step():
    assert P.chain("1/100", ["10", "10"]) == {"ok": False, "error": "independence_not_stated"}
    for bad in (False, None, 1, "yes", "True"):
        assert P.chain("1/100", ["10"], bad) == {"ok": False, "error": "independence_not_stated"}
    r = P.chain("1/100", ["10", "10"], True)
    assert [ex(s) for s in r["steps"]] == ["10/109", "100/199"] and ex(r["posterior"]) == "100/199" and r["assumption"] == "the items are independent given the hypothesis"
    assert P.NOTE_INDEPENDENT in r["notes"] and "not independent" in P.NOTE_INDEPENDENT
    assert ex(P.chain("1/2", ["3"], True)["posterior"]) == "3/4"


def test_chain_limits_and_bad_input():
    assert P.chain("2", ["3"], True) == {"ok": False, "error": "bad_prior"}
    for bad in ([], (), "10", None, 5, ["10"] * 51):
        assert P.chain("1/2", bad, True) == {"ok": False, "error": "bad_ratios"}, bad
    assert P.chain("1/2", ["10"] * 50, True)["ok"] and P.chain("1/2", ["10"], True)["ok"]
    for bad in (["-1"], ["10", None], [0.5], ["x"]):
        assert P.chain("1/2", bad, True) == {"ok": False, "error": "bad_likelihood_ratio"}, bad


# ---------------------------------------------------------------- natural frequencies, tables, the claim check

def test_natural_frequencies_with_a_small_population_and_a_fraction_of_a_person():
    r = P.natural_frequencies("1/3", "1/2", "1/10", 10)
    assert (ex(r["have_condition"]), ex(r["true_positives"]), ex(r["false_positives"])) == ("10/3", "5/3", "2/3")
    for field, bad in (("bad_prevalence", ("2", "1/2", "1/10", 10)), ("bad_sensitivity", ("1/2", "x", "1/10", 10)), ("bad_false_positive_rate", ("1/2", "1/2", "-1/10", 10)),
                       ("bad_population", ("1/2", "1/2", "1/10", 0)), ("bad_population", ("1/2", "1/2", "1/10", "1.5")), ("bad_population", ("1/2", "1/2", "1/10", 10 ** 15 + 1))):
        assert P.natural_frequencies(*bad) == {"ok": False, "error": field}, bad
    assert P.natural_frequencies("1/2", "1/2", "1/10", 10 ** 15)["ok"] and P.natural_frequencies("1/2", "1/2", "1/10", 1)["ok"]
    assert P.natural_frequencies("0", "1/2", "0") == {"ok": False, "error": "undefined"}


def test_the_posterior_table_shows_how_much_the_prior_matters():
    r = P.posterior_table("9/10", "9/100", ["1/1000", "1/100", "1/10", "1/2", "0", "1"])
    assert [ex(x["posterior"]) for x in r["rows"]] == ["10/1009", "10/109", "10/19", "10/11", "0", "1"] and ex(r["rows"][0]["prior"]) == "1/1000"
    assert P.posterior_table("0", "0", ["1/2"])["rows"][0]["posterior"] is None
    for bad in ([], (), None, "1/2", ["1/2"] * 51, ["2"], ["1/2", None], [0.5]):
        assert P.posterior_table("1/2", "1/2", bad) == {"ok": False, "error": "bad_priors"}, bad
    assert P.posterior_table("1/2", "1/2", ["1/2"] * 50)["ok"]
    assert P.posterior_table("x", "1/2", ["1/2"])["error"] == "bad_p_e_given_h" and P.posterior_table("1/2", "x", ["1/2"])["error"] == "bad_p_e_given_not_h"


def test_the_claim_check_finds_the_transposed_conditional():
    # the evidence is a one-in-a-million coincidence if innocent; with a prior of 1 in 10000 that is NOT a 99.9999 percent chance of the hypothesis
    r = P.check_claimed_posterior("1/10000", "1", "1/1000000", "999999/1000000")
    assert r["ok"] and not r["consistent"] and r["transposed"] and ex(r["posterior"]) == "1000000/1009999" and any("swaps" in n for n in r["notes"])
    swapped = P.check_claimed_posterior("1/10000", "1/2", "1/1000000", "1/2")
    assert swapped["transposed"] and not swapped["consistent"]                       # claiming P(H|E) = P(E|H)
    right = P.check_claimed_posterior("1/10000", "1", "1/1000000", "1000000/1009999")
    assert right["consistent"] and not right["transposed"] and ex(right["gap"]) == "0"
    near = P.check_claimed_posterior("1/2", "1/2", "1/2", "1/2")
    assert near["consistent"] and not near["transposed"]
    assert P.check_claimed_posterior("1/2", "1/2", "1/4", "2/3")["consistent"] and not P.check_claimed_posterior("1/2", "1/2", "1/4", "2/3", "0")["consistent"] is False


def test_the_claim_check_tolerance_is_exact_at_the_boundary():
    # posterior is 2/3; claimed 0.67 is 1/300 away
    assert P.check_claimed_posterior("1/2", "1/2", "1/4", "0.67", "1/300")["consistent"] is True
    assert P.check_claimed_posterior("1/2", "1/2", "1/4", "0.67", "299/90000")["consistent"] is False
    assert P.TOLERANCE == Fraction(1, 1000)
    assert P.check_claimed_posterior("1/2", "1/2", "1/4", "0.6676")["consistent"] is True and P.check_claimed_posterior("1/2", "1/2", "1/4", "0.6677")["consistent"] is False
    for bad in ("-1", "2", "x", 0.1, True):
        assert P.check_claimed_posterior("1/2", "1/2", "1/4", "1/2", bad) == {"ok": False, "error": "bad_tolerance"}, bad
    assert P.check_claimed_posterior("1/2", "1/2", "1/4", "1/2", "0")["ok"] and P.check_claimed_posterior("1/2", "1/2", "1/4", "1/2", "1")["ok"]
    for args, code in ((("x", "1/2", "1/4", "1/2"), "bad_prior"), (("1/2", "x", "1/4", "1/2"), "bad_p_e_given_h"), (("1/2", "1/2", "x", "1/2"), "bad_p_e_given_not_h"),
                       (("1/2", "1/2", "1/4", "x"), "bad_claimed"), (("1/2", "0", "0", "1/2"), "undefined")):
        assert P.check_claimed_posterior(*args) == {"ok": False, "error": code}, args


# ---------------------------------------------------------------- matches, coincidences, birthdays

def test_a_rare_match_is_not_a_unique_one():
    r = P.match_probability("1e-6", "1000000")
    assert ex(r["expected_other_matches"]) == "1" and r["chance_of_at_least_one_other_match"] == "0.632120742768354905714201874730"
    assert P.match_probability("1/1000000000", 7000000000)["expected_other_matches"]["exact"] == "7"
    assert P.match_probability("1/10", 1)["chance_of_at_least_one_other_match"] == "0.1" and P.match_probability("0", 10 ** 15)["chance_of_at_least_one_other_match"] == "0"
    assert P.match_probability("1", 5)["chance_of_at_least_one_other_match"] == "1"
    assert float(P.match_probability("1e-30", 10 ** 15)["chance_of_at_least_one_other_match"]) == pytest.approx(1e-15, rel=1e-12)
    assert any("not that the person is the source" in n for n in r["notes"])


def test_match_probability_limits():
    assert P.match_probability("1/1" + "0" * 80, 1)["ok"] and P.match_probability("1/1" + "0" * 81, 1) == {"ok": False, "error": "bad_probability"}
    for bad in ("2", "-1/2", "x", None, 0.5):
        assert P.match_probability(bad, 5) == {"ok": False, "error": "bad_probability"}, bad
    for bad in (0, -1, "1.5", 10 ** 15 + 1, None, "x", True):
        assert P.match_probability("1/10", bad) == {"ok": False, "error": "bad_population"}, bad


def test_judge_a_coincidence_by_the_number_of_chances():
    r = P.coincidence("1/1000000", 5000000)
    assert ex(r["expected_times"]) == "5" and float(r["chance_of_at_least_once"]) == pytest.approx(1 - 2.718281828459045 ** -5, rel=1e-6)
    assert P.coincidence("1/2", 1)["chance_of_at_least_once"] == "0.5" and P.coincidence("1/2", 3)["chance_of_at_least_once"] == "0.875"
    assert P.coincidence("0", 3)["chance_of_at_least_once"] == "0" and P.coincidence("1", 3)["chance_of_at_least_once"] == "1"
    assert P.coincidence("x", 3) == {"ok": False, "error": "bad_probability"} and P.coincidence("1/2", 0) == {"ok": False, "error": "bad_chances"}
    assert P.coincidence("1/1" + "0" * 81, 1) == {"ok": False, "error": "bad_probability"} and P.coincidence("1/2", 10 ** 15 + 1) == {"ok": False, "error": "bad_chances"}


def test_the_birthday_problem_is_exact():
    assert float(P.birthday(23)["chance_of_a_shared_value"]["decimal"]) == pytest.approx(0.507297234324)
    assert ex(P.birthday(1)["chance_of_a_shared_value"]) == "0" and ex(P.birthday(2, 2)["chance_of_a_shared_value"]) == "1/2"
    assert ex(P.birthday(3, 2)["chance_of_a_shared_value"]) == "1" and ex(P.birthday(366)["chance_of_a_shared_value"]) == "1"
    assert ex(P.birthday(3, 3)["chance_of_a_shared_value"]) == "7/9"
    assert "23 people make 253 pairs" in P.birthday(23)["notes"][0]
    assert P.birthday(400)["ok"] and P.birthday(401) == {"ok": False, "error": "bad_people"} and P.birthday(0) == {"ok": False, "error": "bad_people"}
    assert P.birthday(5, 10 ** 6)["ok"] and P.birthday(5, 10 ** 6 + 1) == {"ok": False, "error": "bad_days"} and P.birthday(5, 0) == {"ok": False, "error": "bad_days"}
    assert P.birthday("x") == {"ok": False, "error": "bad_people"} and P.birthday(2.5) == {"ok": False, "error": "bad_people"}


# ---------------------------------------------------------------- the module as a whole

def test_nothing_raises_on_random_input():
    rng = random.Random(3)
    pool = ["0", "1", "1/2", "3/4", "-1", "2", "1e-6", "1e30", "0.5", "x", "", None, True, 0, 1, 0.5, "\u00b2", "9" * 50, [], {}, "1/0", Fraction(1, 3), 10 ** 20, float("inf")]
    funcs = {n: f for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__}
    assert sorted(funcs) == ["bayes", "bayes_from_probabilities", "birthday", "chain", "check_claimed_posterior", "coincidence", "match_probability", "natural_frequencies", "posterior_table"]
    for _ in range(3000):
        for f in funcs.values():
            n = len([p for p in inspect.signature(f).parameters.values() if p.default is p.empty])
            args = [rng.choice(pool) for _ in range(n)]
            if f is P.chain:
                args = [rng.choice(pool), [rng.choice(pool) for _ in range(rng.randint(0, 4))], rng.choice([True, None])]
            if f is P.posterior_table:
                args = [rng.choice(pool), rng.choice(pool), [rng.choice(pool) for _ in range(rng.randint(0, 4))]]
            r = f(*args)
            assert isinstance(r, dict) and isinstance(r["ok"], bool) and (r["ok"] or isinstance(r["error"], str))


def test_the_limits_are_the_ones_in_the_code():
    assert (P.MAX_ITEMS, P.MAX_POPULATION, P.MAX_PEOPLE, P.MAX_DAYS, P.PRECISION, P.DIGITS) == (50, 10 ** 15, 400, 10 ** 6, 200, 30) and P.MIN_P == Fraction(1, 10 ** 80)


def test_the_module_is_plain_code():
    src = inspect.getsource(P)
    for word in ("requests", "urllib", "socket", "subprocess", "import random", "float(", "ev" + "al(", "os.environ"):
        assert word not in src, word


def test_a_number_too_long_to_print_is_shown_as_such_and_never_raises():
    import random
    rng = random.Random(1)
    big = lambda: str(rng.randint(10 ** 99, 10 ** 100 - 1))
    ratios = [big() + "/" + big() for _ in range(50)]
    r = P.chain("1/" + big(), ratios, True)
    assert r["ok"] and len(r["steps"]) == 50 and r["posterior"]["exact"] == "too large to show" and 0 <= float(r["posterior"]["decimal"]) <= 1
    assert r["steps"][0]["exact"] != "too large to show" and P._num(Fraction(10 ** 3600, 10 ** 3600 + 1))["exact"] != "too large to show"
    assert P._num(Fraction(2 ** 12000 - 1, 2 ** 12000 - 3))["exact"] != "too large to show"       # both have exactly 12000 bits
    assert P._num(Fraction(2 ** 12000 + 1, 2 ** 12000 - 3))["exact"] == "too large to show"       # a numerator of 12001 bits
    assert P._num(Fraction(2 ** 12000 - 1, 2 ** 12000 + 3))["exact"] == "too large to show"       # a denominator of 12001 bits
    assert P._num(Fraction(2 ** 12000))["exact"] == "too large to show" and P._num(Fraction(2 ** 11999))["exact"] != "too large to show"
    assert P.MAX_SHOWN_BITS == 12000
    steps = P.chain("1/3", ["3/2", "5/4"], True)["steps"]
    assert [s["exact"] for s in steps] == ["3/7", "15/31"]
