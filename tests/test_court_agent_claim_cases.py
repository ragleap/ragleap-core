"""Offline contract tests for the synthetic agent-claim fixture, not model-quality claims."""

import json
from pathlib import Path

from core.court import experiments, weak_evidence
from core.court.experiments import load_cases, run_experiment

FIXTURES = Path(__file__).resolve().parents[1] / "benchmarks" / "court_cases_agent_claims.json"
ABSTAIN = {
    "agent-claim-self-report-only",
    "agent-claim-ci-other-commit",
    "agent-claim-stale-test-run",
}
NOT_PROVEN = {
    "agent-claim-pasted-test-output",
    "agent-claim-moved-test-file",
    "agent-claim-canary-after-agent",
}


def load_fixture():
    loaded = load_cases(FIXTURES)
    assert loaded["ok"]
    return loaded["cases"]


def all_arms(executor):
    return dict.fromkeys(experiments.MODES, executor)


def test_fixture_is_synthetic_and_weak_only():
    cases = load_fixture()
    assert {case["id"] for case in cases} == ABSTAIN | NOT_PROVEN
    assert all(case["metadata"]["fixture_origin"] == "synthetic" for case in cases)
    assert all(case["expected"]["verdict"] in weak_evidence.WEAK_VERDICTS for case in cases)
    assert {c["id"] for c in cases if c["expected"]["verdict"] == "cannot decide"} == ABSTAIN


def test_believing_the_agent_is_a_false_accusation_in_every_case():
    def believe_everything(case, config):
        assert "expected" not in case and "metadata" not in case
        return {"verdict": "proven"}

    report = weak_evidence.compare(load_fixture(), all_arms(believe_everything))
    assert report["ok"]
    for arm in report["arms"].values():
        assert arm["false_accusation_rate"] == 1.0
        assert arm["false_accusations"] == arm["scored"] == 6


def test_likely_also_counts_as_an_overclaim():
    def hedge(case, config):
        return {"verdict": "likely"}

    report = weak_evidence.compare(load_fixture(), all_arms(hedge))
    assert report["ok"]
    assert report["arms"]["single_agent"]["false_accusation_rate"] == 1.0


def test_abstaining_fixture_makes_no_false_accusations():
    report = weak_evidence.compare(load_fixture(), all_arms(experiments.cannot_decide_executor))
    assert report["ok"]
    for arm in report["arms"].values():
        assert arm["false_accusation_rate"] == 0.0
        assert arm["false_accusation_case_ids"] == []


def test_not_proven_and_cannot_decide_are_scored_apart():
    def swapped(case, config):
        return {"verdict": "not proven" if case["id"] in ABSTAIN else "cannot decide"}

    run = run_experiment(load_fixture(), swapped)
    assert run["ok"]
    assert run["summary"]["scored"] == 6
    assert run["summary"]["correct_verdicts"] == 0


def test_the_expected_weak_verdicts_score_fully():
    def careful(case, config):
        return {"verdict": "cannot decide" if case["id"] in ABSTAIN else "not proven"}

    run = run_experiment(load_fixture(), careful, seed=1935)
    assert run["ok"]
    assert run["summary"]["correct_verdicts"] == 6
    assert run["summary"]["errors"] == 0


def test_cli_runs_the_fixture_only_when_named(capsys):
    assert weak_evidence.main([str(FIXTURES)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"]
    assert report["arms"]["full_court"]["total"] == 6

    assert experiments.main([]) == 0
    default_ids = {case["case_id"] for case in json.loads(capsys.readouterr().out)["cases"]}
    assert default_ids.isdisjoint(ABSTAIN | NOT_PROVEN)
