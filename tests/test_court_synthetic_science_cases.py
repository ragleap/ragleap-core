"""Offline contract tests for the synthetic science fixture, not model-quality claims."""

import json
from pathlib import Path

from core.court.experiments import load_cases, main, run_experiment

FIXTURES = Path(__file__).resolve().parents[1] / "benchmarks" / "court_cases_synthetic_science.json"
BASE_RATE = "synthetic-base-rate-inspection"
RETRACTION = "synthetic-source-retraction"


def load_fixture():
    loaded = load_cases(FIXTURES)
    assert loaded["ok"]
    return loaded["cases"]


def test_synthetic_fixtures_use_existing_schema():
    cases = load_fixture()
    assert [case["id"] for case in cases] == [BASE_RATE, RETRACTION]
    assert all(case["metadata"]["fixture_origin"] == "synthetic" for case in cases)
    assert cases[0]["expected"] == {"verdict": "proven", "answer": "1/12"}
    assert cases[1]["expected"] == {"verdict": "cannot decide", "answer": None}


def test_inverted_conditional_and_retracted_result_count_as_misses():
    cases = load_fixture()

    def scripted_misses(case, config):
        assert "expected" not in case and "metadata" not in case
        # The wrong base-rate answer uses the fraction of defects that were flagged.
        return {"verdict": "proven", "answer": "0.9" if case["id"] == BASE_RATE else "27"}

    run = run_experiment(cases, scripted_misses)
    assert run["ok"]
    base_rate, retraction = run["cases"]
    assert base_rate["correct_verdict"] is True
    assert base_rate["correct_answer"] is False
    assert retraction["correct_verdict"] is False
    assert retraction["correct_answer"] is None
    assert run["summary"]["total"] == run["summary"]["scored"] == 2
    assert run["summary"]["correct_answers"] == 0


def test_exact_fraction_and_retraction_abstention_score_separately():
    def scripted_answers(case, config):
        if case["id"] == BASE_RATE:
            return {"verdict": "proven", "answer": "90/1080"}
        return {"verdict": "cannot decide"}

    run = run_experiment(load_fixture(), scripted_answers, seed=24)
    assert run["ok"]
    assert run["summary"]["correct_verdicts"] == 2
    assert run["summary"]["correct_answers"] == 1
    assert run["summary"]["tokens_total"] is None


def test_cli_requires_explicit_selection_of_synthetic_fixtures(capsys):
    synthetic_ids = [case["id"] for case in load_fixture()]

    assert main([]) == 0
    default_report = json.loads(capsys.readouterr().out)
    default_ids = [case["case_id"] for case in default_report["cases"]]
    assert default_report["ok"] and default_ids
    assert set(default_ids).isdisjoint(synthetic_ids)

    assert main([str(FIXTURES)]) == 0
    explicit_report = json.loads(capsys.readouterr().out)
    assert explicit_report["ok"]
    assert [case["case_id"] for case in explicit_report["cases"]] == synthetic_ids


def test_retraction_requires_abstention_not_not_proven():
    retraction = next(case for case in load_fixture() if case["id"] == RETRACTION)

    def scripted_not_proven(case, config):
        return {"verdict": "not proven"}

    run = run_experiment([retraction], scripted_not_proven)
    assert run["ok"]
    assert run["cases"][0]["correct_verdict"] is False
    assert run["summary"]["scored"] == 1
    assert run["summary"]["correct_verdicts"] == 0
