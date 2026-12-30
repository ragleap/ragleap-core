"""agreement.decide: a value only when every solver gives the same one."""
import itertools
import uuid
from fractions import Fraction

import pytest

from core import document_store
from core.court import agreement as A
from core.court import forensics as F
from core.court import ledger as L
from core.court import prooflog as G

EVIDENCE = [{"ref": "E1", "content": "Rent is 12000."}]


def says(**reply):
    return lambda problem, evidence: dict(reply)


def decide(*replies, **kwargs):
    return A.decide("p", EVIDENCE, {"m%d" % i: f for i, f in enumerate(replies)}, **kwargs)


@pytest.mark.parametrize("first, other, value", [
    ({"formula": "4 * 12000 - 32000"}, {"answer": "16,000"}, "16000"),
    ({"formula": "(2.5*1000-900)/40"}, {"answer": 40}, "40"),
    ({"answer": "Yes."}, {"answer": "yes", "formula": "2 < 7"}, "yes"),
    ({"answer": "no"}, {"answer": "No", "formula": ""}, "no")])
def test_the_same_value_is_agreed(first, other, value):
    got = decide(says(**first), says(**other))
    assert got["state"] == "agreed" and got["value"] == value, got


@pytest.mark.parametrize("other", [
    {"answer": "900"}, {"answer": "cannot decide"}, {"formula": "1/0", "answer": "1200"}, {"formula": "9" * 300}, {}, {"answer": ["1200"]},
    {"answer": True}, {"answer": "x" * 300}])
def test_anything_else_is_cannot_decide(other):
    got = decide(says(answer="1200"), says(**other))
    assert got["state"] == "cannot decide" and got["value"] == "", got


def test_all_saying_cannot_decide_and_a_third_that_differs():
    assert decide(says(answer="cannot decide"), says(answer="Cannot decide."))["state"] == "cannot decide"
    assert decide(says(answer="1"), says(answer="1"), says(answer="2"))["state"] == "cannot decide"
    assert decide(says(answer="1"), says(answer="1"), says(answer="1"))["state"] == "agreed"


def test_a_failing_solver_and_solvers_cannot_change_the_evidence():
    def spoil(problem, evidence):
        evidence[0]["content"] = "changed"
        raise RuntimeError("x")

    seen = lambda problem, evidence: {"answer": evidence[0]["content"]}
    got = decide(spoil, seen)
    assert got["answers"][0]["why"] == "no_reply" and got["answers"][1]["value"] == "rent is 12000" and got["state"] == "cannot decide"


def test_bad_requests():
    one = says(answer="1")
    for bad in (("", EVIDENCE, {"a": one, "b": says()}), ("p", "x", {"a": one, "b": says()}), ("p", EVIDENCE, {"a": one}),
                ("p", EVIDENCE, {"a": one, "b": one}), ("p", EVIDENCE, {1: one, "b": says()}), ("p", EVIDENCE, [one, says()]),
                ("p", EVIDENCE, {n: says() for n in "abcdef"})):
        assert A.decide(*bad) == {"ok": False, "error": "bad_request"}, bad


def test_the_outcome_is_noted_in_the_log():
    title = "pytest-courtagree-" + str(uuid.uuid4())[:8]
    cid = L.create_case(title, "q")["case"]["id"]
    try:
        assert decide(says(answer="1"), says(answer="1"), case_id=cid)["state"] == "agreed"
        note = G.read(cid)["records"][-1]["payload"]
        assert note["run"] == "agreement" and note["value"] == "1" and len(note["answers"]) == 2 and G.verify(cid)["ok"] is True
        assert decide(says(answer="1"), says(answer="1"), case_id="nope")["ok"] is False
    finally:
        conn = document_store._connect()
        try:
            conn.cursor().execute("DELETE FROM court_cases WHERE title = %s", (title,))
            conn.commit()
        finally:
            conn.close()


def test_cannot_decide_beside_a_formula_stays_cannot_decide():
    reply = {"formula": "500 + 500", "answer": "Cannot decide."}
    assert A.value_of(reply) == ("cannot decide", "")
    assert decide(says(**reply), says(formula="1000"))["state"] == "cannot decide"


def test_a_review_runs_only_on_disagreement_and_is_marked_as_weaker():
    seen = []

    def reviser(problem, evidence, own, others):
        seen.append((own["answer"], [o["answer"] for o in others]))
        return {"formula": "600 * 2"}

    solvers = {"a": says(answer="1200"), "b": says(answer="900")}
    got = A.decide("p", EVIDENCE, solvers, revisers={"a": reviser, "b": reviser})
    assert got["state"] == "agreed after review" and got["value"] == "1200", got
    assert [a["value"] for a in got["first"]] == ["1200", "900"] and seen == [("1200", ["900"]), ("900", ["1200"])]
    seen.clear()
    assert A.decide("p", EVIDENCE, {"a": says(answer="1"), "b": says(answer="1")}, revisers={"a": reviser, "b": reviser})["state"] == "agreed"
    assert seen == []


def test_a_review_that_does_not_agree_or_fails_stays_cannot_decide():
    broken = lambda *a: 1 / 0
    got = A.decide("p", EVIDENCE, {"a": says(answer="1"), "b": says(answer="2")}, revisers={"a": broken, "b": broken})
    assert got["state"] == "cannot decide" and got["value"] == "" and len(got["first"]) == 2
    nothing = A.decide("p", EVIDENCE, {"a": says(answer="cannot decide"), "b": says()}, revisers={"a": broken, "b": broken})
    assert nothing["state"] == "cannot decide" and "first" not in nothing
    for bad in ({"a": broken}, {"a": broken, "c": broken}, {"a": broken, "b": 1}, [broken, broken]):
        got = A.decide("p", EVIDENCE, {"a": says(answer="1"), "b": says(answer="2")}, revisers=bad)
        assert got == {"ok": False, "error": "bad_request"}, bad


@pytest.mark.parametrize("word", ["yes", "No.", "cannot decide"])
def test_a_yes_no_or_cannot_decide_answer_stands_beside_a_formula(word):
    assert A.value_of({"formula": "1100 * 85 / 100", "answer": word}) == (word.lower().rstrip("."), "")


HUGE = "(9**64)**64*(9**64)**30"                                # more digits than Python turns into text


@pytest.mark.parametrize("first, other", [
    ({"formula": "1/1000000000000000"}, {"formula": "1/5000000000000000"}),
    ({"formula": "1/10000000000000"}, {"formula": "0*5"}),
    ({"formula": "1/(10**64)**7"}, {"formula": "2/(10**64)**7"}),
    ({"formula": "1/3"}, {"answer": "0.333333333333"}),
    ({"formula": "(9**64)**48"}, {"formula": "(9**64)**48+0"}),
    ({"formula": "(9**64)**64"}, {"formula": "(9**64)**64+1"})])
def test_rounded_or_oversized_formula_results_are_not_agreed(first, other):
    got = decide(says(**first), says(**other))
    assert got["state"] == "cannot decide" and got["value"] == "", got


@pytest.mark.parametrize("first, other, value", [
    ({"formula": "1/1000000000000000"}, {"formula": "1/1000000000000000"}, "0.000000000000001"),
    ({"formula": "0*5"}, {"formula": "3-3"}, "0"),
    ({"formula": "1/3"}, {"answer": "1/3"}, "1/3"),
    ({"formula": "1/3"}, {"formula": "2/6"}, "1/3"),
    ({"answer": "0.0000000000001"}, {"formula": "1/10000000000000"}, "0.0000000000001"),
    ({"answer": 5.5}, {"answer": "5.5"}, "5.5"),
    ({"answer": 1e-07}, {"answer": "0.0000001"}, "0.0000001"),
    ({"answer": 16000.0}, {"answer": "16000"}, "16000")])
def test_equal_numbers_are_agreed_and_shown_exactly(first, other, value):
    got = decide(says(**first), says(**other))
    assert got["state"] == "agreed" and got["value"] == value, got


def test_three_solvers_are_compared_exactly_in_every_order():
    for replies in itertools.permutations([{"answer": "0.5"}, {"formula": "1/2"}, {"answer": "2/4"}]):
        assert decide(*(says(**r) for r in replies))["state"] == "agreed", replies
    for replies in itertools.permutations([{"formula": "1/3"}, {"formula": "1/3"}, {"answer": "0.333333333333"}]):
        assert decide(*(says(**r) for r in replies))["state"] == "cannot decide", replies


@pytest.mark.parametrize("formula", [
    "32001/2", "1/3", "-1/10**15", "1/10**30", "1/10**31", "1/(10**64)**3", "(10**64)**3*10**7",
    "((10**64)**3*10**2+1)/1024"])                              # the last one: 200 characters as a fraction, 202 as a decimal
def test_the_value_of_a_formula_reads_back_as_the_exact_result(formula):
    value, why = A.value_of({"formula": formula})
    assert why == "" and len(value) <= A.MAX_TEXT <= F.MAX_NUMBER_TEXT
    assert F.parse_number(value) == Fraction(F.calculate(formula)["exact"]), value


@pytest.mark.parametrize("formula", ["(10**64)**3*10**8", "(9**64)**48", "(9**64)**64", HUGE])
def test_a_formula_result_over_the_text_limit_is_refused(formula):
    assert A.value_of({"formula": formula}) == ("", "too_long")


@pytest.mark.parametrize("reply", [{"formula": HUGE}, {"answer": 10**5000}, {"answer": -10**5000}], ids=["formula", "int", "negative int"])
def test_a_huge_number_does_not_stop_the_decision(reply):
    solvers = {"a": says(**reply), "b": says(answer="1")}
    again = lambda problem, evidence, own, others: dict(reply)
    for revisers in (None, {"a": again, "b": again}):
        got = A.decide("p", EVIDENCE, solvers, revisers=revisers)
        assert got["state"] == "cannot decide" and got["value"] == "" and got["answers"][0]["value"] == ""
        assert ("first" in got) is (revisers is not None)


@pytest.mark.parametrize("answer", [float("nan"), float("inf"), float("-inf"), True])
def test_an_answer_that_is_not_a_finite_number_is_no_answer(answer):
    assert A.value_of({"answer": answer}) == ("", "no_answer")


@pytest.mark.parametrize("reply, shown", [
    ({"answer": [10**5000]}, {"formula": "", "answer": ""}),
    ({"answer": {"a": 10**5000}}, {"formula": "", "answer": ""}),
    ({"formula": [10**5000]}, {"formula": "", "answer": ""}),
    ({"formula": "2 * 600", "answer": ["1200"]}, {"formula": "2 * 600", "answer": ""}),
    ({"formula": "2 * 600", "answer": "1200"}, {"formula": "2 * 600", "answer": "1200"}),
    ({"answer": 1200}, {"formula": "", "answer": "1200"}),
    ({"answer": 5.5}, {"formula": "", "answer": "5.5"})])
def test_a_review_shows_only_text_and_numbers_of_a_reply(reply, shown):
    seen = []

    def reviser(problem, evidence, own, others):
        seen.append((own, others))
        return dict(reply)

    got = A.decide("p", EVIDENCE, {"a": says(**reply), "b": says(answer="1")}, revisers={"a": reviser, "b": lambda *a: seen.append(a[2:]) or {}})
    assert got["state"] == "cannot decide" and got["value"] == "" and len(got["first"]) == 2
    one = {"formula": "", "answer": "1"}
    assert seen == [(shown, [one]), (one, [shown])]


@pytest.mark.parametrize("formula, value", [
    ("(10**64)**2*10**30+1/10**30", "1" + "0" * 158 + "." + "0" * 29 + "1"),                # 190 characters, 221 as a fraction
    ("(10**64)**2*10**40+1/10**30", "1" + "0" * 168 + "." + "0" * 29 + "1"),                # 200 and 231
    ("((10**64)**3*10**2+1)/1024", "1" + "0" * 193 + "1/1024"),                             # 202 and 200
    ("(10**64)**2*10**41+1/10**30", ""),                                                    # 201 and 232
    ("(10**64)**2*10**30+1/10**31", "")])                                                   # not exact within 30 places, and 223
def test_a_result_is_refused_only_when_neither_exact_form_fits(formula, value):
    assert A.value_of({"formula": formula}) == (value, "" if value else "too_long")


def test_the_limits_on_solvers_and_texts_are_exactly_where_stated():
    from core.court import agreement as A

    def new():                                                        # every solver must be its own function
        return lambda problem, evidence: {"formula": "", "answer": "yes"}

    for names in (["a", "b"], ["a", "b", "c", "d", "e"], ["n" * 60, "b"]):
        out = A.decide("p", [], {n: new() for n in names})
        assert out["ok"] is True and out["state"] == "agreed", names
    for names in (["a"], ["a", "b", "c", "d", "e", "f"], ["n" * 61, "b"], ["", "b"]):
        assert A.decide("p", [], {n: new() for n in names})["ok"] is False, names
    longest = "1+" + " " * 197 + "1"                                  # exactly MAX_TEXT characters
    assert len(longest) == A.MAX_TEXT
    assert A.value_of({"formula": longest, "answer": ""}) == ("2", "")
    assert A.value_of({"formula": "", "answer": "w" * A.MAX_TEXT}) == ("w" * A.MAX_TEXT, "")


def test_a_run_with_a_review_round_answers_ok():
    from core.court import agreement as A

    def solve(problem, evidence):
        return {"formula": "", "answer": "yes"}

    def other(problem, evidence):
        return {"formula": "", "answer": "no"}

    out = A.decide("p", [], {"a": solve, "b": other}, revisers={"a": lambda *_: {"answer": "yes"}, "b": lambda *_: {"answer": "yes"}})
    assert out["ok"] is True and out["state"] == "agreed after review"
