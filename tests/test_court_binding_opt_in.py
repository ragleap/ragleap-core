"""Review cases based on the three claim openings reported in PR #2650.

The maintainer did not supply the complete raw replies. The completions below
are scripted examples, using the original bundled case evidence, not a replay
of the maintainer's exact model messages.
"""
import json
from pathlib import Path

import pytest

from core.court import court_executor, experiments, ledger, prooflog, run
from tests.test_court_role_independence import fixture, stage_calls
from tests.test_court_run import PFX, clean  # noqa: F401

CASES = {c["id"]: c for c in json.loads(
    (Path(__file__).resolve().parents[1] / "benchmarks/court_cases.json").read_text()
)["cases"]}

REPLIES = [
    ("arithmetic-pencils",
     "There are 12 boxes and each box holds 7 pens, so the total is the product 12*7 = 84 pens.",
     "The total is 84 pens.", "84 pens", "99 pens",
     [{"expression": "12*7", "claimed": "84"}]),
    ("logic-tallest",
     "From E1, Ana is taller than Ben; from E2, Ben is taller than Cleo. Therefore, Ana is tallest.",
     "The tallest is Ana.", "Ana", "Cleo", []),
    ("evidence-invoice-total",
     "Invoice B is the one that states a total of 4200.",
     "The invoice is Invoice B.", "Invoice B", "Invoice A", []),
]


def scripted(case_id, text, value, calculations):
    case = CASES[case_id]
    refs = [e["ref"] for e in case["evidence"]]
    quotes = [{"ref": e["ref"], "quote": e["content"]} for e in case["evidence"]]

    def replies(role, model, body):
        if role == "think":
            return {"questions": []}
        if role == "answer":
            return {"text": text, "value": value, "evidence": refs,
                    "quotes": quotes, "calculations": calculations}
        if role == "criticise":
            return {"questions": []}
        if role == "relevance":
            return {"answers": True}
        raise AssertionError(role)

    return fixture(replies, ("one", "two"))


def execute(case_id, text, value, calculations, **options):
    case = dict(CASES[case_id], title=PFX + case_id)
    callbacks, seen = scripted(case_id, text, value, calculations)
    result = experiments.run_experiment([case], court_executor.make(callbacks, **options))
    assert result["ok"], result
    saved = next(c for c in ledger.list_cases()["cases"] if c["title"] == case["title"])
    cid = saved["id"]
    assert prooflog.verify(cid)["ok"]
    audit = [r["payload"] for r in prooflog.read(cid, limit=1000)["records"]
             if r["payload"].get("run") == "value_binding"]
    return result["cases"][0], audit, seen


@pytest.mark.parametrize("case_id,ordinary,explicit,value,wrong,calculations", REPLIES)
def test_default_accepts_ordinary_model_wording(case_id, ordinary, explicit, value, wrong, calculations):
    row, audit, seen = execute(case_id, ordinary, value, calculations)
    assert row["verdict"] == "proven" and row["answer"] == value, row
    assert audit == [{"run": "value_binding", "question": "final", "claim": "C1", "outcome": "unchecked"}]
    assert stage_calls(seen, "claim") == ["two"]
    assert stage_calls(seen, "problem") == ["two"]


@pytest.mark.parametrize("case_id,ordinary,explicit,value,wrong,calculations", REPLIES)
@pytest.mark.parametrize("wording", ["ordinary", "explicit"])
def test_opt_in_refuses_values_not_supported_by_claim(case_id, ordinary, explicit, value, wrong, calculations, wording):
    claim = ordinary if wording == "ordinary" else explicit
    row, audit, seen = execute(case_id, claim, wrong, calculations, strict_value_binding=True)
    assert row["verdict"] == "cannot decide" and row["answer"] is None
    assert audit and all(p["outcome"] == "value_claim_mismatch" for p in audit)
    assert stage_calls(seen, "claim") == []


@pytest.mark.parametrize("case_id,ordinary,explicit,value,wrong,calculations", REPLIES)
def test_opt_in_accepts_supported_explicit_claim(case_id, ordinary, explicit, value, wrong, calculations):
    row, audit, seen = execute(case_id, explicit, value, calculations, strict_value_binding=True)
    assert row["verdict"] == "proven" and row["answer"] == value, row
    assert audit[-1]["outcome"] == "accepted"
    assert stage_calls(seen, "claim") == ["two"]


def test_only_host_can_select_strict_mode_and_invalid_flags_fail_closed():
    callbacks, _ = scripted(*[REPLIES[0][i] for i in (0, 1, 3, 5)])
    for flag in (1, "true", None):
        assert court_executor.make(callbacks, strict_value_binding=flag) is None
        assert run.run_case("unused", "p", lambda *_: [], lambda *_: {},
                            strict_value_binding=flag) == {"ok": False, "error": "bad_request"}


def test_reply_cannot_override_host_mode():
    fact = "The total is 84 pens."
    def read(strict):
        cid = ledger.create_case(PFX + "host-mode", "What is the total?")["case"]["id"]
        assert ledger.add_evidence(cid, fact)["ref"] == "E1"
        def proposed(*_):
            return {"text": fact, "value": "99 pens", "evidence": ["E1"],
                    "quotes": [{"ref": "E1", "quote": fact}],
                    "strict_value_binding": not strict}
        result = run.run_case(cid, "What is the total?", lambda *_: [], proposed,
                              final=True, relevance=lambda *_: True,
                              strict_value_binding=strict)
        assert prooflog.verify(cid)["ok"]
        return result
    assert read(False)["value"] == "99 pens"
    strict = read(True)
    assert strict["state"] == "cannot decide"
    assert strict["open"][0]["why"] == ["value_claim_mismatch"]
    assert "value" not in strict


@pytest.mark.parametrize("value", [None, "", "cannot decide", "Cannot decide.", 84, {"total": 84}])
def test_default_nonanswers_never_become_scored_values(value):
    cid = ledger.create_case(PFX + "nonanswer", "What is the total?")["case"]["id"]
    fact = "The total is 84 pens."
    assert ledger.add_evidence(cid, fact)["ref"] == "E1"
    result = run.run_case(cid, "What is the total?", lambda *_: [], lambda *_: {
        "text": fact, "value": value, "evidence": ["E1"], "quotes": [{"ref": "E1", "quote": fact}]},
        final=True, relevance=lambda *_: True)
    assert result["ok"] and result["state"] == "closed"
    assert "value" not in result
    assert prooflog.verify(cid)["ok"]
