"""The run loop on a real database, with scripted agents. It tests that the parts connect, not how well anyone thinks."""
import uuid

import pytest

from core import document_store
from core.court import ledger as L
from core.court import prooflog as G
from core.court import run as R

PFX = "pytest-courtrun-"


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        conn = document_store._connect()
        try:
            conn.cursor().execute("DELETE FROM court_cases WHERE title LIKE %s", (PFX + "%",))
            conn.commit()
        finally:
            conn.close()
    wipe()
    yield
    wipe()


def new_case():
    cid = L.create_case(PFX + str(uuid.uuid4())[:8], "What happened to sales?")["case"]["id"]
    assert L.add_evidence(cid, "Sales were 1200 units in 2020.")["ref"] == "E1"
    return cid


def think(problem, evidence, feedback):
    return [{"id": "units", "question": "How many units were sold?"}]


def good(question, evidence, reasons):
    return {"text": "Sales were 1200 units.", "evidence": ["E1"], "quotes": [{"ref": "E1", "quote": "Sales were 1200 units"}]}


def test_a_problem_becomes_a_checked_claim_and_closes():
    cid = new_case()
    got = R.run_case(cid, "What happened to sales?", think, good)
    assert got == {"ok": True, "state": "closed", "claims": ["C1"], "open": [], "rounds": 2}
    assert G.verify(cid)["ok"] is True


def test_a_refused_answer_comes_back_with_the_reason_and_is_corrected():
    seen = []

    def answer(question, evidence, reasons):
        seen.append(reasons)
        return good(question, evidence, reasons) if reasons else dict(good(question, evidence, reasons), text="Sales were 9999 units.")

    got = R.run_case(new_case(), "What happened to sales?", think, answer)
    assert got["state"] == "closed" and seen == [[], ["unverified_number"]]


def test_the_thinker_adds_a_question_after_a_gap_and_the_run_names_what_is_missing():
    def grow(problem, evidence, feedback):
        return think(problem, evidence, feedback) + ([{"id": "why", "question": "Why did sales change?"}] if feedback else [])

    def answer(question, evidence, reasons):
        return {"missing": "a report that gives a cause"}

    got = R.run_case(new_case(), "What happened to sales?", grow, answer, rounds=10)
    assert got["state"] == "cannot decide" and got["claims"] == [] and got["rounds"] < 10
    assert [(o["id"], o["why"]) for o in got["open"]] == [(q, ["missing: a report that gives a cause"]) for q in ("units", "why")]


def test_a_false_quote_is_never_admitted():
    def answer(question, evidence, reasons):
        return dict(good(question, evidence, reasons), quotes=[{"ref": "E1", "quote": "Sales doubled"}])

    got = R.run_case(new_case(), "What happened to sales?", think, answer)
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["quote_not_found"]


def test_a_claim_without_a_quote_does_not_close():
    got = R.run_case(new_case(), "What happened to sales?", think, lambda *a: {"text": "Sales were 1200 units.", "evidence": ["E1"]})
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["no_locator"]


def test_broken_agents_and_bad_requests_never_raise():
    cid = new_case()

    def broken(*a):
        raise RuntimeError("x")

    for t, a in ((broken, good), (think, broken), (lambda *x: "no", good), (lambda *x: [1, {"id": []}], good)):
        assert R.run_case(cid, "p", t, a)["state"] == "cannot decide"
    for bad in (("", think, good, 3), ("p", None, good, 3), ("p", think, good, 0), ("p", think, good, 11), ("p", think, good, True)):
        assert R.run_case(cid, *bad) == {"ok": False, "error": "bad_request"}
    assert R.run_case("nope", "p", think, good)["ok"] is False


def test_the_number_of_questions_is_limited():
    many = lambda *a: [{"id": "q%d" % i, "question": "?"} for i in range(50)]
    got = R.run_case(new_case(), "p", many, lambda *a: None, rounds=2)
    assert len(got["open"]) == R.MAX_QUESTIONS


def test_one_open_question_keeps_the_whole_run_open():
    seen = []

    def two(problem, evidence, feedback):
        seen.append(sorted(feedback))
        return think(problem, evidence, feedback) + [{"id": "why", "question": "Why?"}]

    def answer(question, evidence, reasons):
        if question == "Why?":
            return None
        return good(question, evidence, reasons) if reasons else {"missing": "more time"}

    got = R.run_case(new_case(), "p", two, answer)
    assert got["state"] == "cannot decide" and got["claims"] == ["C1"] and [o["id"] for o in got["open"]] == ["why"]
    assert seen == [[], ["units", "why"], ["why"]]


def test_a_log_that_cannot_be_written_stops_the_run(monkeypatch):
    monkeypatch.setattr(G, "log_gate_result", lambda *a: {"ok": False, "error": "database_error"})
    assert R.run_case(new_case(), "p", think, good) == {"ok": False, "error": "database_error"}
