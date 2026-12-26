"""Offline reproduction of #2334: the real run/proof gates, synthetic agents and storage."""
import hashlib
import json
import uuid

import pytest

from core.court import run as R

PROBLEM = "Is it proven that a truck outage caused a sales drop?"
FACTS = ["The truck was out of service.", "Sales fell by 20 units."]
QUESTIONS = ["Was the truck out of service?", "Did sales fall?"]


@pytest.fixture
def memory(monkeypatch):
    evidence = [
        {"ref": f"E{i}", "content": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}
        for i, text in enumerate(FACTS, 1)
    ]
    saved, records, verdicts = [], [], []
    monkeypatch.setattr(R.ledger, "list_evidence", lambda *a, **kw: {"ok": True, "evidence": evidence})
    monkeypatch.setattr(R.ledger, "list_claims", lambda *a: {"ok": True, "claims": saved})
    monkeypatch.setattr(R.ledger, "get_case", lambda *a: {"ok": True, "case": {"id": "fixture"}})
    monkeypatch.setattr(R.ledger, "evidence_texts", lambda _case, refs: {
        "ok": True, "texts": {e["ref"]: e["content"] for e in evidence if e["ref"] in refs}})
    monkeypatch.setattr(R.ledger, "_run", lambda operation: operation(None))
    monkeypatch.setattr(R.ledger, "verify_integrity", lambda *a: {"ok": True, "intact": True})

    def write(_cur, _case, items):
        written = []
        for kind, agent, payload, tokens in items:
            seq = len(records) + 1
            record = {"seq": seq, "kind": kind, "agent": agent, "payload": json.loads(payload),
                      "tokens": tokens, "digest": f"{seq:064x}"}
            records.append(record)
            written.append(record)
        return {"ok": True, "records": written}

    monkeypatch.setattr(R.prooflog, "_write", write)
    monkeypatch.setattr(R.prooflog, "read", lambda _case, after=0: {"ok": True, "records": records[after:]})

    def add_claim(_case, text, refs, **kw):
        ref = f"C{len(saved) + 1}"
        saved.append({"ref": ref, "text": text, "evidence": refs, "status": "supported", "agent": kw["agent"]})
        return {"ok": True, "ref": ref, "status": "supported", "evidence": refs}

    def record_verdict(_case, verdict, **kw):
        kw["after_write"](None)
        verdicts.append(verdict)
        return {"ok": True}

    monkeypatch.setattr(R.ledger, "add_claim", add_claim)
    monkeypatch.setattr(R.ledger, "record_verdict", record_verdict)
    return str(uuid.uuid4()), saved, records, verdicts


def think(*_):
    return [{"id": str(i), "question": question} for i, question in enumerate(QUESTIONS)]


def answer(question, *_):
    i = QUESTIONS.index(question)
    ref = f"E{i + 1}"
    return {"text": FACTS[i], "evidence": [ref], "quotes": [{"ref": ref, "quote": FACTS[i]}]}


def test_true_facts_are_not_proof_of_causation_without_verified_relevance(memory):
    cid, _, _, verdicts = memory
    same_judge = lambda *_: "proven"
    result = R.run_case(cid, PROBLEM, think, answer, bench=[same_judge] * 3)
    assert result["state"] == "cannot decide", result
    assert result["verdict"] == "cannot decide" and verdicts == []


def claim_only(stage, question, candidate, evidence):
    """Exact rubric for these synthetic facts, deliberately not a general language checker."""
    if stage == "claim" and question in QUESTIONS:
        index = QUESTIONS.index(question)
        return (candidate["text"] == FACTS[index] and candidate["evidence"] == [f"E{index + 1}"]
                and [row["content"] for row in evidence] == [FACTS[index]])
    return False


def one_fact(*_):
    return [think()[1]]


def sales_relevance(stage, question, candidate, evidence):
    if stage == "claim":
        return claim_only(stage, question, candidate, evidence)
    if stage == "problem":
        return question == QUESTIONS[1] and candidate == [
            {"question": QUESTIONS[1], "text": FACTS[1], "evidence": ["E2"]}]
    return False


def three_judges(calls, word="proven"):
    def judge(family):
        def vote(problem, claims):
            calls.append((family, problem, claims))
            return word
        return vote
    return [judge(family) for family in ("alpha", "beta", "gamma")]


def test_locally_relevant_subquestions_do_not_establish_original_problem(memory):
    cid, saved, records, verdicts = memory
    calls = []
    got = R.run_case(cid, PROBLEM, think, answer, relevance=claim_only,
                     bench=three_judges(calls), bench_families=["alpha", "beta", "gamma"])
    assert got["state"] == "cannot decide" and got["verdict"] == "cannot decide"
    assert len(saved) == 2 and got["claims"] == ["C1", "C2"]
    assert got["open"] == [{"id": "problem", "question": PROBLEM, "why": ["irrelevant_answer"]}]
    assert not calls and not verdicts and "_asked" not in got
    assert not [r for r in records if r["kind"] == "note" and r["payload"].get("package") == R.PACKAGE]
    assert any(r["payload"].get("stage") == "problem" and r["payload"].get("outcome") == "irrelevant_answer" for r in records)


def test_irrelevant_true_claim_is_refused_and_can_be_corrected_without_self_certification(memory):
    cid, saved, _, _ = memory
    seen = []

    def proposed(question, evidence, reasons):
        seen.append(reasons)
        return answer(question) if reasons else dict(answer(QUESTIONS[0]), relevant=True)

    got = R.run_case(cid, QUESTIONS[1], one_fact, proposed, relevance=sales_relevance)
    assert got["state"] == "closed" and [row["text"] for row in saved] == [FACTS[1]]
    assert seen == [[], ["irrelevant_answer"]]


@pytest.mark.parametrize("verifier", [lambda *_: 1, lambda *_: "true", lambda *_: {"ok": True},
                                     lambda *_: None, lambda *_: 1 / 0])
def test_truthy_nonboolean_or_broken_verifier_never_accepts(memory, verifier):
    cid, saved, _, _ = memory
    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=verifier)
    assert got["state"] == "cannot decide" and not saved
    assert got["open"][0]["why"] == ["relevance_unverified"]


def test_callback_cannot_change_proposed_claim_or_evidence(memory):
    cid, saved, _, _ = memory
    def mutate(stage, question, candidate, evidence):
        result = sales_relevance(stage, question, candidate, evidence)
        if stage == "claim":
            candidate["text"] = "a different claim"
            candidate["evidence"].append("E99")
            evidence[0]["content"] = "bad"
        return result
    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=mutate)
    assert got["state"] == "closed"
    assert saved[0]["text"] == FACTS[1] and saved[0]["evidence"] == ["E2"]


@pytest.mark.parametrize("ask", ["why", "how much"])
@pytest.mark.parametrize("null_admission", [False, True])
def test_correct_unrelated_calculation_does_not_answer_critic(memory, ask, null_admission):
    cid, _, records, _ = memory
    calls = []

    def checker(stage, question, candidate, evidence):
        if stage == "defense":
            calls.append((question, candidate))
            return False
        return sales_relevance(stage, question, candidate, evidence)

    reply = {"calculation": {"expression": "30 - 10", "claimed": "20"}}
    if null_admission:
        reply["admission"] = None  # An unused null field must not bypass the check.
    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=checker,
                     criticise=lambda *_: [{"ask": ask, "text": "How much of the fall was due to the outage?"}],
                     defend=lambda *_: reply)
    assert got["state"] == "cannot decide", got
    assert calls and any("unsupported_after_round_limit" in row["why"] for row in got["open"]), got
    assert any(r["payload"].get("stage") == "defense" and r["payload"].get("outcome") == "irrelevant_answer" for r in records)
    assert not [r for r in records if r["payload"].get("crossexam") == "answer"]


@pytest.mark.parametrize("families,same_callable", [(None, False), (["alpha", "ALPHA", "beta"], False),
                                                     (["alpha", "beta", "gamma"], True), (["a", "b"], False)])
def test_unverified_or_duplicate_judge_families_cannot_vote(memory, families, same_callable):
    cid, _, _, verdicts = memory
    calls = []
    bench = three_judges(calls)
    if same_callable:
        bench = [bench[0]] * 3
    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=sales_relevance,
                     bench=bench, bench_families=families)
    assert got["state"] == "closed" and got["verdict"] == "cannot decide"
    assert got["verdict_refused"] == ["judge_independence_unverified"]
    assert not calls and not verdicts


def test_relevant_verified_claim_and_distinct_host_configured_judges_can_close(memory):
    cid, _, records, verdicts = memory
    calls = []
    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=sales_relevance,
                     bench=three_judges(calls), bench_families=["alpha", "beta", "gamma"])
    assert got["state"] == "closed" and got["verdict"] == "proven" and verdicts == ["proven"]
    assert [call[0] for call in calls] == ["alpha", "beta", "gamma"]
    assert any(r["payload"].get("families") == ["alpha", "beta", "gamma"] for r in records)


def test_scope_verified_defense_can_settle_question(memory):
    cid, _, _, _ = memory

    def checker(stage, question, candidate, evidence):
        if stage == "defense":
            return question == "How large was the change?" and candidate["reply"] == {
                "calculation": {"expression": "30 - 10", "claimed": "20"}}
        return sales_relevance(stage, question, candidate, evidence)

    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=checker,
                     criticise=lambda *_: [{"ask": "how much", "text": "How large was the change?"}],
                     defend=lambda *_: {"calculation": {"expression": "30 - 10", "claimed": "20"}})
    assert got["state"] == "closed", got


def test_explicit_verified_negative_answer_can_record_not_proven(memory):
    cid, _, _, verdicts = memory
    calls = []
    negative = {"text": "Causation not established.", "evidence": ["E1", "E2"],
                "quotes": [{"ref": f"E{i + 1}", "quote": text} for i, text in enumerate(FACTS)]}

    def checker(stage, question, candidate, evidence):
        if question != PROBLEM or [row["content"] for row in evidence] != FACTS:
            return False
        if stage == "claim":
            return candidate["text"] == negative["text"] and candidate["evidence"] == negative["evidence"]
        if stage == "problem":
            return candidate == [{"question": PROBLEM, "text": negative["text"], "evidence": negative["evidence"]}]
        return False

    got = R.run_case(cid, PROBLEM, lambda *_: [{"id": "cause", "question": PROBLEM}], lambda *_: negative,
                     relevance=checker, bench=three_judges(calls, "not proven"), bench_families=["alpha", "beta", "gamma"])
    assert got["state"] == "closed" and got["verdict"] == "not proven"
    assert verdicts == ["not proven"] and len(calls) == 3


def test_own_advocate_cannot_be_supplied_as_the_relevance_checker(memory):
    cid, saved, _, _ = memory
    got = R.run_case(cid, QUESTIONS[1], one_fact, answer, relevance=answer)
    assert got == {"ok": False, "error": "bad_request"} and not saved


def test_merged_fits_api_accepts_subclaims_but_parent_cannot_close_without_coverage(memory):
    cid, saved, _, verdicts = memory
    judged = []
    def fits(question, claim, evidence):
        return question in QUESTIONS and claim == FACTS[QUESTIONS.index(question)]
    got = R.run_case(cid, PROBLEM, think, answer, fits=fits, bench=three_judges(judged),
                     bench_families=["alpha", "beta", "gamma"])
    assert len(saved) == 2 and got["claims"] == ["C1", "C2"]
    assert got["state"] == "cannot decide" and got["verdict"] == "cannot decide"
    assert got["open"] == [{"id": "problem", "question": PROBLEM, "why": ["relevance_unverified"]}]
    assert not judged and not verdicts and "_asked" not in got
