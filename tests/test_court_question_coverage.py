"""Independent known-answer scoring; this does not measure model intelligence."""
import copy
import json
import uuid

import pytest

from core.court import question_coverage as C, run


RUBRIC = [
    {"id": "sales", "answers": ["Sales were 1200 units.", "1200 units were sold."], "evidence": ["E1"]},
    {"id": "returns", "answers": ["Returns were 50 units."], "evidence": ["E2"]},
]


def row(ref, text, evidence, status="supported"):
    return {"ref": ref, "text": text, "evidence": evidence, "status": status}


def result(*refs, state="closed"):
    return {"ok": True, "state": state, "claims": list(refs), "open": [], "rounds": 2}


def test_closed_run_can_miss_a_known_target():
    got = C.score(RUBRIC, result("C1"), [row("C1", "Sales were 1200 units.", ["E1"])])
    assert got["run_state"] == "closed"
    assert got["covered"] == 1 and got["missed_targets"] == ["returns"]
    assert got["coverage"] == 0.5 and got["precision"] == 1


def test_exact_alias_and_citations_cover_both_targets():
    rows = [row("C1", "  1200 UNITS were sold. ", ["E1", "E3"]),
            row("C2", "Returns were 50 units.", ["E2"])]
    before = copy.deepcopy((RUBRIC, rows))
    got = C.score(RUBRIC, result("C1", "C2"), rows)
    assert got["covered_claims"] == {"returns": "C2", "sales": "C1"}
    assert got["missed"] == got["useless"] == 0
    assert got["coverage"] == got["precision"] == 1
    assert (RUBRIC, rows) == before


def test_unnecessary_duplicate_and_wrong_evidence_are_counted():
    rows = [row("C1", "Sales were 1200 units.", ["E1"]),
            row("C2", "1200 units were sold.", ["E1"]),
            row("C3", "The shop is blue.", ["E3"]),
            row("C4", "Returns were 50 units.", ["E1"]),
            row("C5", "Returns were 50 units.", ["E2"], "assumption")]
    got = C.score(RUBRIC, result("C1", "C2", "C3", "C4", "C5"), rows)
    assert got["missed_targets"] == ["returns"] and got["useless"] == 4
    assert got["precision"] == 0.2
    assert got["useless_claims"] == [
        {"ref": "C2", "reason": "duplicate_target"}, {"ref": "C3", "reason": "unexpected_text"},
        {"ref": "C4", "reason": "missing_required_evidence"}, {"ref": "C5", "reason": "not_supported"}]


def test_non_run_ledger_rows_cannot_supply_missing_claims():
    rows = [row("C1", "Sales were 1200 units.", ["E1"]),
            row("C2", "Returns were 50 units.", ["E2"])]
    got = C.score(RUBRIC, result("C1", state="cannot decide"), rows)
    assert got["covered"] == 1 and got["missed"] == 1


def test_empty_successful_run_is_not_an_error_or_perfect_precision():
    got = C.score(RUBRIC, result(state="cannot decide"), [])
    assert got["coverage"] == 0 and got["precision"] is None
    assert got["missed"] == 2 and got["useless"] == 0


@pytest.mark.parametrize("bad", [None, {}, [], [{"id": "x", "answers": ["a"], "evidence": []}],
    [{"id": "x", "answers": ["a", " A "], "evidence": ["E1"]}],
    [{"id": "x", "answers": ["a"], "evidence": ["E01"]}],
    [{"id": "x", "answers": ["a"], "evidence": ["E1"], "extra": True}],
    [{"id": "a", "answers": ["a"], "evidence": ["E1"]},
     {"id": "b", "answers": [" A "], "evidence": ["E2"]}]])
def test_invalid_rubric_never_scores(bad):
    assert C.score(bad, result(state="cannot decide"), []) == {"ok": False, "error": "bad_rubric"}


@pytest.mark.parametrize("bad", [None, {}, {"ok": False}, result(), result("C0"),
    result("C1", "C1"), result("C1", state="unknown"), result(*["C%d" % (i + 1) for i in range(run.MAX_QUESTIONS + 1)])])
def test_invalid_run_never_scores(bad):
    assert C.score(RUBRIC, bad, []) == {"ok": False, "error": "bad_run"}


def test_missing_claim_and_missing_ledger_are_not_zero():
    assert C.score(RUBRIC, result("C1"), []) == {"ok": False, "error": "missing_claim"}
    assert C.score(RUBRIC, result("C1"), None) == {"ok": False, "error": "bad_ledger"}
    rows = [row("C1", "Sales were 1200 units.", ["E1"])]
    assert C.score(RUBRIC, result("C1"), rows + rows) == {"ok": False, "error": "bad_ledger"}
    assert C.score(RUBRIC, result("C1"), [dict(rows[0], status="unknown")]) == {"ok": False, "error": "bad_ledger"}
    assert C.score(RUBRIC, result("C1"), [dict(rows[0], evidence=None)]) == {"ok": False, "error": "bad_ledger"}

@pytest.mark.parametrize("scenario, expected", [
    ("complete", (2, 0, 0, "closed")),
    ("missed", (1, 1, 0, "closed")),
    ("wrong_number", (1, 1, 0, "cannot decide")),
    ("extra", (2, 0, 1, "closed")),
])
def test_actual_loop_and_proof_gate_with_in_memory_storage(monkeypatch, scenario, expected):
    # Actual run_case, proof.admit_claim, prooflog log preparation and package_closure;
    # only storage is emulated. No model or network, and no live database.
    saved, records = [], []
    evidence = [{"ref": "E1", "content": "Sales were 1200 units."},
                {"ref": "E2", "content": "Returns were 50 units."},
                {"ref": "E3", "content": "The shop is blue."}]
    monkeypatch.setattr(run.ledger, "list_evidence", lambda *a, **kw: {"ok": True, "evidence": evidence})
    monkeypatch.setattr(run.ledger, "list_claims", lambda *a: {"ok": True, "claims": saved})
    monkeypatch.setattr(run.ledger, "get_case", lambda *a: {"ok": True, "case": {"id": "fixture"}})
    monkeypatch.setattr(run.ledger, "evidence_texts",
                        lambda _case, refs: {"ok": True, "texts": {e["ref"]: e["content"] for e in evidence if e["ref"] in refs}})
    monkeypatch.setattr(run.ledger, "_run", lambda operation: operation(None))

    def write(_cur, _case, items):
        written = []
        for kind, agent, payload, tokens in items:
            record = {"seq": len(records) + 1, "kind": kind, "agent": agent,
                      "payload": json.loads(payload), "tokens": tokens, "digest": "fixture"}
            records.append(record)
            written.append(record)
        return {"ok": True, "records": written}

    monkeypatch.setattr(run.prooflog, "_write", write)
    monkeypatch.setattr(run.prooflog, "read",
                        lambda _case, after=0: {"ok": True, "records": records[after:]})

    def add_claim(_case, text, refs, **kw):
        ref = "C%d" % (len(saved) + 1)
        saved.append(row(ref, text, refs))
        return {"ok": True, "ref": ref, "status": "supported", "evidence": refs}

    monkeypatch.setattr(run.ledger, "add_claim", add_claim)
    questions = [{"id": "arbitrary-1", "question": "How many sold?"}]
    if scenario != "missed":
        questions.append({"id": "arbitrary-2", "question": "How many returned?"})
    if scenario == "extra":
        questions.append({"id": "arbitrary-3", "question": "What colour is the shop?"})

    def think(problem, supplied, feedback):
        assert problem == "Summarize the shop's sales and returns."
        assert supplied == evidence
        return questions

    def answer(question, supplied, reasons):
        by_question = {
            "How many sold?": ("Sales were 1200 units.", "E1"),
            "How many returned?": ("Returns were 5000 units." if scenario == "wrong_number" else "Returns were 50 units.", "E2"),
            "What colour is the shop?": ("The shop is blue.", "E3"),
        }
        text, ref = by_question[question]
        return {"text": text, "evidence": [ref],
                "quotes": [{"ref": ref, "quote": next(e["content"] for e in supplied if e["ref"] == ref)}]}

    # Fixture scorer tests the independent rubric, not the runtime coverage checker.
    got = run.run_case(str(uuid.uuid4()), "Summarize the shop's sales and returns.", think, answer,
                       relevance=lambda *_: True)
    report = C.score(RUBRIC, got, saved)
    assert (report["covered"], report["missed"], report["useless"], report["run_state"]) == expected
    if scenario == "wrong_number":
        assert any(r["kind"] == "refusal" and "unverified_number" in r["payload"]["codes"] for r in records)
