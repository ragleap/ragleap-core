"""Claim to short-answer binding, on a real isolated court database and scripted roles."""
import pytest

from core.court import court_executor, experiments, ledger, prooflog, run
from tests.test_court_run import PFX, clean  # noqa: F401

EVIDENCE = ("The 12 boxes hold 7 pens each. The office is in Paris. "
            "The boxes hold 84 pens. The recorded balance is -84. "
            "The trial quantities are 84 and 99.")
QUESTION = "What does the record say?"


def answer(text, value, calculations=()):
    return {"text": text, "value": value, "evidence": ["E1"],
            "quotes": [{"ref": "E1", "quote": EVIDENCE}],
            "calculations": list(calculations)}


def case():
    cid = ledger.create_case(PFX + "binding", QUESTION)["case"]["id"]
    assert ledger.add_evidence(cid, EVIDENCE)["ref"] == "E1"
    return cid


def direct(proposed, **kwargs):
    cid = case()
    seen = []
    result = run.run_case(cid, QUESTION, lambda *_: [], lambda q, e, reasons: (
        seen.append(list(reasons)) or proposed), final=True, relevance=lambda *_: True, strict_value_binding=True, **kwargs)
    assert prooflog.verify(cid)["ok"]
    return cid, result, seen


@pytest.mark.parametrize("claim,value,calculations", [
    ("It is 84.", "99", ()),
    ("It is {c1}.", "99", ({"expression": "12*7"},)),
    ("The office is in Paris.", "Lyon", ()),
    ("The boxes hold 84 pens.", "4", ()),
    ("The recorded balance is -84.", "84", ()),
    ("The boxes hold 84 pens.", "84 pencils", ()),
    ("The office is not in Lyon.", "Lyon", ()),
    ("The office is in Paris, not Lyon.", "Lyon", ()),
    ("The office is not in Lyon, but in Paris.", "Lyon", ()),
    ("The office is not in Lyon, but in Paris.", "Paris", ()),
    ("The total is 84 and another figure is 99.", "99", ()),
    ("The total was 84 at 99.", "99", ()),
    ("The office in Paris is in Lyon.", "Lyon", ()),
    ("The result is {c1}.", "33.333333333333", ({"expression": "100/3"},)),
    ("The office is falsely described as in Lyon.", "Lyon", ()),
    ("The total is 84. The year is 99.", "99", ()),
    ("The boxes hold 84 pens.", 84, ()),
    ("The office is in Paris or Lyon.", "Lyon", ()),
    ("The office is in New Paris.", "Paris", ()),
    ("The total is not 99.", "99", ()),
    ("12 * 7 = 84.", "12", ({"expression": "12*7", "claimed": "84"},)),
    ("The boxes hold 84 pens.", "yes", ()),
    ("The boxes hold 84 pens.", "84.0001", ()),
    ("The boxes hold 84 pens.", "8,4", ()),
])
def test_bad_or_ambiguous_final_value_does_not_reach_second(claim, value, calculations):
    called = []
    cid, result, seen = direct(answer(claim, value, calculations),
                              second=lambda *_: called.append(True) or value)
    assert result["state"] == "cannot decide", result
    assert result["open"][0]["why"] == ["value_claim_mismatch"]
    assert seen == [[], ["value_claim_mismatch"]]
    assert called == []
    assert ledger.list_claims(cid)["claims"] == []
    assert "value" not in result


@pytest.mark.parametrize("claim,value,calculations", [
    ("It is 84.", "84", ()),
    ("The boxes hold 84 pens.", "84", ()),
    ("The boxes hold 84 pens.", "84 pens", ()),
    ("The 12 boxes hold 84 pens.", "84", ()),
    ("The boxes hold 84 pens.", "84.0", ()),
    ("The office is in Paris.", "Paris", ()),
    ("The recorded balance is -84.", "-84", ()),
    ("12 * 7 = 84.", "84", ({"expression": "12*7", "claimed": "84"},)),
    ("It is {c1}.", "{c1}", ({"expression": "12*7"},)),
    ("It is {c1}.", "100/3", ({"expression": "100/3"},)),
    ("The result is {c1} km.", "{c1} km", ({"expression": "100/3"},)),
])
def test_supported_values_follow_the_admitted_claim(claim, value, calculations):
    cid, result, seen = direct(answer(claim, value, calculations))
    assert result["state"] == "closed", result
    wanted = value.replace("{c1}", "100/3" if "100/3" in repr(calculations) else "84")
    assert result["value"] == wanted
    assert ledger.list_claims(cid)["claims"][0]["ref"] == result["claims"][0]
    assert seen == [[]]


def test_model_can_correct_mismatch_before_any_claim_is_admitted():
    cid = case()
    tried = []
    def revise(q, e, reasons):
        tried.append(reasons)
        return answer("It is 84.", "84" if reasons else "99")
    result = run.run_case(cid, QUESTION, lambda *_: [], revise, final=True,
                          relevance=lambda *_: True, second=lambda *_: "84", strict_value_binding=True)
    assert tried == [[], ["value_claim_mismatch"]]
    assert result["state"] == "closed" and result["value"] == "84"
    assert len(ledger.list_claims(cid)["claims"]) == 1
    assert prooflog.verify(cid)["ok"]
    binding = [r["payload"] for r in prooflog.read(cid, limit=1000)["records"]
               if r["payload"].get("run") == "value_binding"]
    assert binding == [
        {"run": "value_binding", "question": "final", "outcome": "value_claim_mismatch"},
        {"run": "value_binding", "question": "final", "claim": "C1", "outcome": "accepted"},
    ]


def test_even_a_second_agent_agreeing_with_the_claim_does_not_rescue_a_wrong_value():
    seen = []
    _, result, _ = direct(answer("It is 84.", "99"), second=lambda *_: seen.append(True) or "84")
    assert result["state"] == "cannot decide" and result["open"][0]["why"] == ["value_claim_mismatch"]
    assert not seen and "value" not in result


def test_executor_scores_only_value_bound_by_the_run():
    def callbacks(value):
        return {"think": lambda *_: [], "answer": lambda *_: answer("It is 84.", value),
                "criticise": lambda *_: [], "defend": lambda *_: None, "relevance": lambda *_: True}
    fixture = {"id": "binding", "title": PFX + "binding", "question": QUESTION,
               "evidence": [{"ref": "E1", "content": EVIDENCE}],
               "expected": {"verdict": "proven", "answer": "84"}}
    wrong = experiments.run_experiment([fixture], court_executor.make(callbacks("99"), strict_value_binding=True))["cases"][0]
    good = experiments.run_experiment([fixture], court_executor.make(callbacks("84"), strict_value_binding=True))["cases"][0]
    assert wrong["verdict"] == "cannot decide" and wrong["answer"] is None
    assert good["verdict"] == "proven" and good["answer"] == "84"


def test_binding_never_replaces_the_calculation_or_relevance_gate():
    cid, result, _ = direct(answer("It is 84.", "84", [{"expression": "12*7", "claimed":"99"}]))
    assert result["state"] == "cannot decide" and "calculation_wrong" in result["open"][0]["why"]
    assert "value" not in result and ledger.list_claims(cid)["claims"] == []

    cid = case()
    candidate_values = []
    def check(stage, question, candidate, evidence):
        if stage == "claim":
            candidate_values.append(candidate["value"])
            return False
        return True
    result = run.run_case(cid, QUESTION, lambda *_: [],
                          lambda *_: answer("It is 84.", "84"), final=True, relevance=check, strict_value_binding=True)
    assert result["state"] == "cannot decide" and result["open"][0]["why"] == ["irrelevant_answer"]
    assert candidate_values == ["84", "84"] and "value" not in result


@pytest.mark.parametrize("rewrite, names, expected", [
    (False, ("one", "two"), "cannot decide"),
    (True, ("one", "two"), "closed"),
    (True, ("one",), "cannot decide"),
])
def test_temporal_claim_wording_with_independent_roles(rewrite, names, expected):
    """A correct interior word is not an explicit terminal binding.

    Exercise the production role decoder and independent-judge contract using
    scripted model responses; this is not a live-model success-rate claim.
    """
    from tests.test_court_role_independence import fixture, stage_calls

    fact = "The arrival came after the departure."
    question = "Did the arrival come before or after the departure?"
    cid = ledger.create_case(PFX + "temporal-binding", question)["case"]["id"]
    assert ledger.add_evidence(cid, fact)["ref"] == "E1"
    proposals = []

    def replies(role, model, body):
        if role == "think":
            return {"questions": []}
        if role == "answer":
            proposals.append(body)
            explicit = rewrite and len(proposals) > 1
            return {"text": "The temporal relation is after." if explicit else fact,
                    "value": "after", "evidence": ["E1"],
                    "quotes": [{"ref": "E1", "quote": fact}]}
        if role == "criticise":
            return {"questions": []}
        if role == "relevance":
            return {"answers": True}
        raise AssertionError(role)

    built, seen = fixture(replies, names)
    result = run.run_case(cid, question, built["think"], built["answer"],
                          final=True, relevance=built["relevance"],
                          criticise=built["criticise"], defend=built["defend"], strict_value_binding=True)
    assert result["state"] == expected, result
    assert prooflog.verify(cid)["ok"]
    assert len(proposals) >= 2 and "value_claim_mismatch" in proposals[1]
    if not rewrite:
        assert result["open"][0]["why"] == ["value_claim_mismatch"]
        assert stage_calls(seen, "claim") == []
    elif len(names) == 1:
        assert result["open"][0]["why"] == ["relevance_unverified"]
        assert stage_calls(seen, "claim") == []
    else:
        assert result["value"] == "after"
        assert stage_calls(seen, "claim") == ["two"]
        assert stage_calls(seen, "problem") == ["two"]
        assert len(ledger.list_claims(cid)["claims"]) == 1
        return
    assert "value" not in result
    assert ledger.list_claims(cid)["claims"] == []
