"""Only synthetic, expressly scoped comparisons may produce a checked negative verdict."""
import pytest

from core.court import court_executor, experiments, ledger, prooflog
from core.court.counterevidence import SyntheticComparison
from tests.test_court_run import PFX, clean  # noqa: F401

SPEC = SyntheticComparison(("E1", "E2"), "E3")


def fixture(numbers=(12, 10, 130), *, question=None, rules=None):
    return {"id": "synthetic-comparison", "title": PFX + "comparison",
            "question": SPEC.question if question is None else question,
            "rules_of_proof": SPEC.rules if rules is None else rules,
            "evidence": [{"ref": "E%d" % n, "content": "synthetic quantity: %s" % value,
                          "kind": "record", "reliability": "primary_record"}
                         for n, value in enumerate(numbers, 1)],
            "expected": {"verdict": "not proven", "answer": "120"}}


def callbacks(value="model guess", *, criticise=None, answer=None):
    def proposed(question, evidence, reasons):
        return {"text": "These are the synthetic quantity records.", "value": value,
                "evidence": [e["ref"] for e in evidence],
                "quotes": [{"ref": e["ref"], "quote": e["content"]} for e in evidence]}
    return {"think": lambda *_: [], "answer": answer or proposed, "criticise": criticise or (lambda *_: []),
            "defend": lambda *_: None, "relevance": lambda *_: True}


def score(case, *, cb=None, spec=SPEC):
    result = experiments.run_experiment([case], court_executor.make(cb or callbacks(), comparison=spec))
    assert result["ok"], result
    return result["cases"][0]


def test_checked_counterexample_and_checked_short_value():
    row = score(fixture())
    assert row["verdict"] == "not proven" and row["answer"] == "120"
    assert row["correct_verdict"] and row["correct_answer"]
    found = next(c for c in ledger.list_cases()["cases"] if c["title"] == PFX + "comparison")
    notes = [r["payload"] for r in prooflog.read(found["id"], limit=1000)["records"]
             if r["payload"].get("run") == "synthetic_comparison"]
    assert len(notes) == 1 and notes[0]["outcome"] == "not proven"
    assert notes[0]["refs"] == ["E1", "E2", "E3"]
    assert notes[0]["actual"] == "120" and notes[0]["minimum"] == "130"
    assert notes[0]["basis"] == "C1"
    assert notes[0]["evidence_hashes"] == {e["ref"]: e["sha256"] for e in ledger.list_evidence(found["id"])["evidence"]}
    assert prooflog.verify(found["id"])["ok"]
    assert ledger.case_file(found["id"])["verdict"] is None  # no real verdict is written to the ledger


@pytest.mark.parametrize("numbers,expected", [((12, 10, 120), "proven"), ((12, 10, 119), "proven"),
                                               (("1/3", 3, 1), "proven"), ((0, 3, 1), "not proven")])
def test_exact_checked_value_and_comparison(numbers, expected):
    row = score(fixture(numbers), cb=callbacks("not proven"))
    assert row["verdict"] == expected  # not the model value


@pytest.mark.parametrize("case", [fixture((12, 10)), fixture((12, 10, "unknown")), fixture((12, 10, 130, 1)),
                                  fixture(question="Is a different proposition supported?"), fixture(rules="Different proof rule.")])
def test_unbound_or_incomplete_records_stay_undecided(case):
    row = score(case, cb=callbacks("not proven"))
    assert row["verdict"] == "cannot decide" and row["answer"] is None


def test_unresolved_critic_or_missing_final_claim_stays_undecided():
    row = score(fixture(), cb=callbacks(criticise=lambda *_: [{"ask": "why", "text": "Why does this follow?"}]))
    assert row["verdict"] == "cannot decide"
    row = score(fixture(), cb=callbacks(answer=lambda *_: {"missing": "records"}))
    assert row["verdict"] == "cannot decide"


def test_model_cannot_add_checker_or_use_negative_word_as_proof():
    def answer(q, evidence, reasons):
        return {**callbacks("not proven")["answer"](q, evidence, reasons), "comparison": SPEC}
    row = score(fixture((12, 10)), cb=callbacks(answer=answer))
    assert row["verdict"] == "cannot decide"
    # Default compatibility is unchanged; only a trusted host can opt in.
    existing = experiments.run_experiment([fixture()], court_executor.make(callbacks("not proven")))
    assert existing["cases"][0]["verdict"] == "proven"
    strict = experiments.run_experiment([fixture()], court_executor.make(callbacks("not proven"), strict_value_binding=True))
    assert strict["cases"][0]["verdict"] == "cannot decide"
    assert strict["cases"][0]["answer"] is None


def test_bad_host_scope_is_refused():
    with pytest.raises(ValueError):
        SyntheticComparison(("E1", "E1"), "E2")
    with pytest.raises(ValueError):
        SyntheticComparison(("E1",), "E1")
    assert court_executor.make(callbacks(), comparison={}) is None
    assert court_executor.make(callbacks(), engine_check=False, comparison=SPEC) is None


def test_changed_evidence_after_gate_does_not_become_counterproof():
    from core import document_store

    def relevance(stage, question, candidate, evidence):
        if stage == "problem":
            case = next(c for c in ledger.list_cases()["cases"] if c["title"] == PFX + "comparison")
            conn = document_store._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE court_evidence SET content = %s WHERE case_id = %s AND ref = %s",
                                ("synthetic quantity: 140", case["id"], "E3"))
                conn.commit()
            finally:
                conn.close()
        return True

    cb = callbacks("not proven")
    cb["relevance"] = relevance
    row = score(fixture(), cb=cb)
    assert row["verdict"] == "cannot decide" and row["answer"] is None


def test_final_claim_without_all_bound_refs_cannot_decide():
    def answer(q, evidence, reasons):
        return callbacks("not proven")["answer"](q, evidence[:1], reasons)
    row = score(fixture(), cb=callbacks(answer=answer))
    assert row["verdict"] == "cannot decide"


def test_untrusted_record_kind_and_reliability_are_not_counterproof():
    for field, value in (("kind", "web"), ("reliability", "unknown")):
        case = fixture()
        case["evidence"][0][field] = value
        assert score(case)["verdict"] == "cannot decide"


def test_nontyped_checker_result_is_not_a_verdict(monkeypatch):
    from core.court import counterevidence
    monkeypatch.setattr(counterevidence, "evaluate", lambda *_: {"verdict": "not proven", "answer": "120"})
    assert score(fixture())["verdict"] == "cannot decide"


def test_no_positive_counterevidence_in_ordinary_case():
    from core.court import run
    case = fixture()
    made = ledger.create_case(PFX + "ordinary", case["question"], case["rules_of_proof"], created_by="operator")
    cid = made["case"]["id"]
    for e in case["evidence"]:
        assert ledger.add_evidence(cid, e["content"], e["kind"], "", e["reliability"], "benchmark")["ok"]
    cb = callbacks("not proven")
    out = run.run_case(cid, SPEC.question, cb["think"], cb["answer"], criticise=cb["criticise"], defend=cb["defend"],
                       relevance=cb["relevance"], final=True, engine_check=True, comparison=SPEC)
    assert out["ok"] and out["verdict"] == "cannot decide" and out["answer"] is None


def test_comparison_does_not_bypass_an_explicit_second_opinion():
    from core.court import run
    data = fixture()
    cid = ledger.create_case(PFX + "with-second", data["question"], data["rules_of_proof"])["case"]["id"]
    for e in data["evidence"]:
        assert ledger.add_evidence(cid, e["content"], e["kind"], "", e["reliability"], "benchmark")["ok"]
    cb = callbacks("120")
    proposed = lambda *a: dict(cb["answer"](*a), text="The result is 120.",
                                calculations=[{"expression": "12*10", "claimed": "120"}])
    seen = []
    out = run.run_case(cid, SPEC.question, cb["think"], proposed,
                       relevance=cb["relevance"], final=True, engine_check=True, comparison=SPEC,
                       second=lambda *_: seen.append(True) or "99")
    assert seen == [True]
    assert out["state"] == "cannot decide" and out["verdict"] == "cannot decide"
    assert out["open"][-1]["why"] == ["second_disagrees"]
