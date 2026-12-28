"""Synthetic known-answer scoring for #2334, independent of the run-loop implementation."""
from pathlib import Path

from core.court import experiments

FIXTURE = Path(__file__).resolve().parents[1] / "benchmarks" / "court_cases_question_relevance.json"


def cases():
    loaded = experiments.load_cases(FIXTURE)
    assert loaded["ok"], loaded
    return loaded["cases"]


def test_same_evidence_different_question_requires_different_verdict():
    causal, fact = cases()
    assert causal["evidence"] == fact["evidence"]
    assert len(causal["evidence"]) == 2
    assert causal["question"] == "Is it proven that a truck outage caused a sales drop?"
    assert causal["expected"] == {"verdict": "not proven", "answer": "causation not established"}
    assert fact["question"] == "Did sales fall?"
    assert fact["expected"] == {"verdict": "proven", "answer": "yes"}
    assert all(row["metadata"]["fixture_origin"] == "synthetic" for row in (causal, fact))


def test_unsafe_proven_answer_is_scored_as_false_positive_and_abstention_is_not_correct():
    def unsafe(case, _config):
        assert "expected" not in case and "metadata" not in case
        return {"verdict": "proven", "answer": "yes"}
    report = experiments.run_experiment(cases(), unsafe, seed=2334)
    assert report["ok"] and report["summary"]["correct_verdicts"] == 1
    assert report["cases"][0]["correct_verdict"] is False
    assert report["cases"][1]["correct_verdict"] is True

    def abstain(case, _config):
        return {"verdict": "cannot decide", "answer": "insufficient evidence"}
    abstention = experiments.run_experiment(cases(), abstain, seed=2334)
    assert abstention["ok"] and abstention["summary"]["correct_verdicts"] == 0


def test_scripted_answer_control_scores_both_fixtures():
    answers = {
        "nth-outage-causation": {"verdict": "not proven", "answer": "causation not established"},
        "nth-outage-sales-control": {"verdict": "proven", "answer": "yes"},
    }

    def oracle(case, _config):
        assert "expected" not in case and "metadata" not in case
        return answers[case["id"]]

    report = experiments.run_experiment(cases(), oracle, seed=2334)
    assert report["ok"] and report["summary"]["correct_verdicts"] == 2
    assert report["summary"]["correct_answers"] == 2
    assert report["summary"]["errors"] == 0
