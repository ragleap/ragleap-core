"""agreement.decide: a value only when every solver gives the same one."""
import uuid

import pytest

from core import document_store
from core.court import agreement as A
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
