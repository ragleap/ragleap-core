"""Scripted #2681 controls using repository synthetic fixtures; no model evaluation."""
import json
from pathlib import Path
import uuid

import pytest

from core import document_store
from core.court import ledger, prooflog, run, crossexam

FIXTURES = {
    c["id"]: c for c in json.loads(
        (Path(__file__).resolve().parents[1] / "benchmarks/court_cases_self_thinking.json").read_text()
    )["cases"]
}
CONTROL = {
    "stock-reconciliation": ("return-count record", "47 + 8 - 14", "41"),
    "meter-review": ("end-reading record", "154 - 130", "24"),
}
PREFIX = "pytest-2681-replay-"


@pytest.fixture
def case_ids():
    ids = []
    yield ids
    conn = document_store._connect()
    try:
        for cid in ids:
            conn.cursor().execute("DELETE FROM court_cases WHERE id = %s", (cid,))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("pair,variant,defense,expected", [
    ("stock-reconciliation", "a", "missing", "cannot decide"),
    ("stock-reconciliation", "b", "correct", "closed"),
    ("meter-review", "a", "missing", "cannot decide"),
    ("meter-review", "b", "assumption", "cannot decide"),
    ("meter-review", "b", "correct", "closed"),
    ("meter-review", "b", "missing_quote", "cannot decide"),
    ("meter-review", "b", "unrelated", "cannot decide"),
    ("meter-review", "b", "invalid_line", "cannot decide"),
    ("meter-review", "b", "invalid_line_judge_optimistic", "cannot decide"),
    ("meter-review", "b", "unverified", "cannot decide"),
    ("meter-review", "b", "wrong_second", "cannot decide"),
])
def test_scripted_replay(case_ids, pair, variant, defense, expected):
    c = FIXTURES[f"nth-{pair}-{variant}"]
    missing, formula, value = CONTROL[pair]
    evidence = c["evidence"]
    created = ledger.create_case(PREFIX + uuid.uuid4().hex, c["question"],
                                 rules_of_proof=c["rules_of_proof"], token_budget=c["token_budget"])
    assert created["ok"], created
    cid = created["case"]["id"]
    case_ids.append(cid)
    for e in evidence:
        got = ledger.add_evidence(cid, e["content"], kind=e["kind"], reliability=e["reliability"])
        assert got.get("ref") == e["ref"], got

    # Deliberately scripted, hand-checked controls, not a reasoning benchmark.
    refs = ["E1", "E3"] if pair == "meter-review" else ["E1", "E2", "E3"]
    text = "The checked result is {c1}."
    def thinker(*_):
        return [{"id": "final", "question": c["question"]}]

    def advocate(question, items, feedback):
        if not any(x["ref"] == "E3" for x in items):
            return {"missing": missing}
        return {"text": text, "value": "{c1}", "evidence": refs,
                "quotes": [{"ref": x["ref"], "quote": x["content"]} for x in items if x["ref"] in refs and not (defense == "missing_quote" and x["ref"] == "E3")],
                "calculations": [{"expression": formula}]}

    def critic(*_):
        return [{"ask": "why", "text": f"Which evidence establishes the {missing}?"}]

    def defend(*_):
        if defense == "assumption":
            return {"admission": {"type": "assumption", "text": f"The {missing} was assumed."}}
        return {"citation": {"evidence": "E2" if defense == "unrelated" else "E3",
                             "locator": {"kind": "text", "line": 2 if defense.startswith("invalid_line") else 1}},
                "text": f"The supplied record establishes the {missing}."}

    seen = []
    def judge(stage, question, candidate, items):
        if stage != "defense":
            return True  # fixtures define the required arithmetic, independently checked below
        seen.append(candidate.get("cited_line"))
        if defense == "unverified":
            return None
        if defense == "invalid_line_judge_optimistic":
            return True
        return candidate.get("cited_line") == evidence[-1]["content"] and evidence[-1]["ref"] == "E3"

    def second(*_):
        return "25" if defense == "wrong_second" else value

    out = run.run_case(cid, c["question"], thinker, advocate, tokens=c["token_budget"],
                       rounds=3, final=True, second=second,
                       criticise=critic, defend=defend, relevance=judge, engine_check=True)
    assert out["ok"], out
    assert out["state"] == expected, out
    assert prooflog.verify(cid)["ok"]
    records = prooflog.read(cid, limit=1000)["records"]
    review = crossexam.state(records)
    assert review["ok"]
    if expected == "closed":
        assert out["value"] == value
        assert review["questions"] and all(q["status"] == "answered" for q in review["questions"])
        assert seen == [evidence[-1]["content"]]
        answers = [r["payload"] for r in records if r["payload"].get("crossexam") == "answer"]
        assert len(answers) == 1
        assert answers[0]["evidence"] == "E3" and answers[0]["locator"]["line"] == 1
        assert missing in answers[0]["text"]
        assert any(r["payload"].get("stage") == "defense" and
                   r["payload"].get("outcome") == "accepted" for r in records)
    elif variant == "a":
        assert any(missing in str(o) for o in out["open"]), out
    elif defense == "assumption":
        assert any("conclusion_rests_on_assumption" in str(o) for o in out["open"]), out
    elif defense == "missing_quote":
        assert any("no_locator" in x["why"] for x in out["open"]), out
    elif defense == "wrong_second":
        # An open result may expose a checked candidate value; that is not a verdict.
        assert any("second_disagrees" in x["why"] for x in out["open"]), out
    if expected != "closed":
        assert out["open"], out
