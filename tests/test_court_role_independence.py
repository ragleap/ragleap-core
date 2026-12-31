"""Concrete role attribution through the real run/ledger, with scripted calls only."""
import json
import uuid

import pytest

from core.court import ledger, prooflog, roles
from core.court.run import run_case
from tests.test_court_roles import GOOD, role_of, setup
from tests.test_court_run import PFX, clean, new_case  # noqa: F401

FACT = "The first room has 12 boxes holding 7 pens each. The second room has 10 boxes holding 9 pens each."
QUESTIONS = [{"id": "first", "question": "How many pens in the first room?"},
             {"id": "second", "question": "How many pens in the second room?"}]


def fixture(replies, names=("one", "two", "three")):
    seen = []

    def send(choice, messages):
        role = role_of(messages)
        mid = choice["model_id"]
        body = messages[1]["content"]
        seen.append((role, mid, body))
        result = replies(role, mid, body)
        return {"ok": False, "error": "timeout"} if result is None else {"ok": True, "text": json.dumps(result)}

    return roles.build(*setup(*names), send), seen


def execute(built, cid=None):
    cid = cid or new_case()
    return run_case(cid, "How many pens are in each room?", built["think"], built["answer"],
                    criticise=built["criticise"], defend=built["defend"], relevance=built["relevance"])


def notes(cid):
    return [r["payload"] for r in prooflog.read(cid, limit=1000)["records"]
            if r["kind"] == "note" and r["payload"].get("run") == "relevance"]


def stage_calls(seen, stage):
    # The pending shorter prompt change #2646 is allowed to change formatting.
    return [mid for role, mid, body in seen if role == "relevance" and
            (f"Stage: {stage}" in body or f"Candidate ({stage}):" in body or
             (stage == "claim" and "\nClaim: " in body))]


@pytest.mark.parametrize("names, expected", [(("one", "two"), "cannot decide"),
                                             (("one", "two", "three"), "closed")])
def test_defence_fallback_writer_and_claim_writer_cannot_review_the_defence(names, expected):
    def replies(role, mid, body):
        if role == "criticise":
            return {"questions": [{"ask": "why", "text": "Why trust this number?"}]}
        if role == "defend":
            return None if mid == "one" else {"citation": {"evidence": "E1", "locator": {"kind": "text", "line": 1}}}
        return GOOD[role]

    built, seen = fixture(replies, names)
    cid = new_case()
    got = execute(built, cid)
    assert got["state"] == expected, got
    assert stage_calls(seen, "defense") == (["three"] if len(names) == 3 else [])
    assert any(n["stage"] == "defense" and n["outcome"] ==
               ("accepted" if len(names) == 3 else "relevance_unverified") for n in notes(cid))


@pytest.mark.parametrize("names, expected", [(("one", "two"), "cannot decide"),
                                             (("one", "two", "three"), "closed")])
def test_same_placeholder_wording_and_different_authors_are_bound_to_concrete_claims(names, expected):
    def replies(role, mid, body):
        if role == "think":
            return {"questions": QUESTIONS}
        if role == "answer":
            second = "second room?" in body
            if second and mid == "one":
                return None
            return {"text": "There are {c1} pens.", "evidence": ["E1"],
                    "quotes": [{"ref": "E1", "quote": FACT}],
                    "calculations": [{"expression": "10*9" if second else "12*7"}]}
        return GOOD[role]

    cid = ledger.create_case(PFX + str(uuid.uuid4())[:8], "Count the rooms")["case"]["id"]
    assert ledger.add_evidence(cid, FACT)["ref"] == "E1"
    built, seen = fixture(replies, names)
    got = execute(built, cid)
    assert got["state"] == expected, got
    assert len(got["claims"]) == 2   # Both individually have an eligible independent judge.
    assert stage_calls(seen, "claim") == ["two", "one"]
    assert stage_calls(seen, "problem") == (["three"] if len(names) == 3 else [])
    judgement = [n for n in notes(cid) if n["stage"] == "claim"]
    assert [n["outcome"] for n in judgement] == ["accepted", "accepted"]
    if len(names) == 2:
        assert got["open"] == [{"id": "problem", "question": "How many pens are in each room?",
                                "why": ["relevance_unverified"]}]


@pytest.mark.parametrize("mode, reason", [("only_writer", "relevance_unverified"),
                                         ("judge_timeout", "relevance_unverified"),
                                         ("explicit_false", "irrelevant_answer")])
def test_unavailable_or_explicitly_negative_decisions_are_distinct(mode, reason):
    def replies(role, mid, body):
        if role == "relevance":
            return None if mode == "judge_timeout" else {"answers": False}
        return GOOD[role]

    built, seen = fixture(replies, ("one",) if mode == "only_writer" else ("one", "two"))
    cid = new_case()
    got = execute(built, cid)
    assert got["state"] == "cannot decide"
    assert got["open"][0]["why"] == [reason], got
    assert {n["outcome"] for n in notes(cid)} == {reason}
    assert all(mid != "one" for role, mid, _ in seen if role == "relevance")


def test_untrusted_reply_cannot_spoof_authorship_and_attribution_is_not_prompt_data():
    def replies(role, mid, body):
        if role == "answer":
            return dict(GOOD["answer"], authors=["two"], model_id="two", provenance={"owners": ["two"]})
        return GOOD[role]

    built, seen = fixture(replies, ("one", "two"))
    assert execute(built)["state"] == "closed"
    judge_prompts = [body for role, mid, body in seen if role == "relevance"]
    assert all(mid == "two" for role, mid, _ in seen if role == "relevance")
    assert all('"authors"' not in body and '"model_id"' not in body and '"provenance"' not in body
               for body in judge_prompts)


def test_reusing_callbacks_does_not_exclude_unrelated_previous_successful_writers():
    current = {"run": 1}
    def replies(role, mid, body):
        if role == "answer" and current["run"] == 1 and mid == "one":
            return None
        return GOOD[role]

    built, seen = fixture(replies, ("one", "two"))
    assert execute(built)["state"] == "closed"
    seen.clear()
    current["run"] = 2
    assert execute(built)["state"] == "closed"
    assert {mid for role, mid, _ in seen if role == "relevance"} == {"two"}


def test_two_calculated_claims_by_the_same_writer_can_still_close_with_two_models():
    def replies(role, mid, body):
        if role == "think":
            return {"questions": QUESTIONS}
        if role == "answer":
            return {"text": "There are {c1} pens.", "evidence": ["E1"],
                    "quotes": [{"ref": "E1", "quote": FACT}],
                    "calculations": [{"expression": "10*9" if "second room?" in body else "12*7"}]}
        return GOOD[role]

    cid = ledger.create_case(PFX + str(uuid.uuid4())[:8], "Count the rooms")["case"]["id"]
    assert ledger.add_evidence(cid, FACT)["ref"] == "E1"
    built, seen = fixture(replies, ("one", "two"))
    got = execute(built, cid)
    assert got["state"] == "closed" and len(got["claims"]) == 2
    assert stage_calls(seen, "claim") == ["two", "two"]
    assert stage_calls(seen, "problem") == ["two"]


def test_a_refused_candidate_does_not_block_its_writer_from_judging_an_admitted_retry():
    refused = {"first": False}
    def replies(role, mid, body):
        if role == "answer" and mid == "one":
            if refused["first"]:
                return None
            refused["first"] = True
            return dict(GOOD["answer"], text="Sales were 9999 units.")
        return GOOD[role]

    built, seen = fixture(replies, ("one", "two"))
    cid = new_case()
    got = execute(built, cid)
    assert got["state"] == "closed", got
    assert stage_calls(seen, "claim") == ["two", "one"]
    assert stage_calls(seen, "problem") == ["one"]
