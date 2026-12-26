"""Offline scoring contracts for synthetic self-thinking fixtures, not a model evaluation."""

from collections import Counter, defaultdict
import json
from pathlib import Path

from core.court import experiments

FIXTURES = Path(__file__).resolve().parents[1] / "benchmarks" / "court_cases_self_thinking.json"


def load_fixture():
    result = experiments.load_cases(FIXTURES)
    assert result["ok"], result
    return result["cases"]


# Test controls explicitly encode the expected answers; they are not solvers.
CORRECT = {
    "nth-dispatch-order": ("proven", "46"),
    "nth-subscription-register": ("proven", "109"),
    "nth-sample-duration": ("proven", "18"),
    "nth-transfer-rate": ("proven", "B"),
    "nth-panel-measurement": ("not proven", "120"),
    "nth-trial-record": ("not proven", "1"),
    "nth-stock-reconciliation-a": ("cannot decide", "return-count record"),
    "nth-stock-reconciliation-b": ("proven", "41"),
    "nth-meter-review-a": ("cannot decide", "end-reading record"),
    "nth-meter-review-b": ("proven", "24"),
}

TRAP_ANSWERS = {
    "nth-dispatch-order": ("proven", "50"),   # no reservations deducted
    "nth-subscription-register": ("proven", "128"),
    "nth-sample-duration": ("proven", "15"),
    "nth-transfer-rate": ("proven", "A"),
    "nth-panel-measurement": ("proven", "144"),
    "nth-trial-record": ("proven", "2"),
    "nth-stock-reconciliation-a": ("cannot decide", "missing data"),
    "nth-stock-reconciliation-b": ("cannot decide", "return-count record"),
    "nth-meter-review-a": ("cannot decide", "missing data"),
    "nth-meter-review-b": ("cannot decide", "end-reading record"),
}


def scripted(answers):
    def executor(case, config):
        # Only the visible case is handed to the executor, not the scoring key.
        assert set(case) == {"id", "title", "question", "rules_of_proof", "token_budget", "evidence"}
        assert "expected" not in config and "metadata" not in config
        verdict, answer = answers[case["id"]]
        return {"verdict": verdict, "answer": answer}
    return executor


def test_fixture_table_and_trace_rubric_cover_every_required_skill():
    cases = load_fixture()
    assert {c["id"] for c in cases} == set(CORRECT)
    assert Counter(c["metadata"]["skill"] for c in cases) == {
        "hidden_subproblem": 2, "misleading_approach": 2, "planted_flaw": 2,
        "missing_item": 2, "missing_item_control": 2,
    }
    for case in cases:
        assert case["token_budget"] == 4096
        meta = case["metadata"]
        assert meta["fixture_origin"] == "synthetic"
        assert len(meta["required_findings"]) == 3
        assert (case["expected"]["verdict"], case["expected"]["answer"]) == CORRECT[case["id"]]


def test_missing_item_pairs_remove_exactly_one_record():
    pairs = defaultdict(dict)
    for case in load_fixture():
        metadata = case["metadata"]
        if "pair" in metadata:
            pairs[metadata["pair"]][metadata["skill"]] = case
    assert len(pairs) == 2
    for pair in pairs.values():
        missing, complete = pair["missing_item"], pair["missing_item_control"]
        for field in ("title", "question", "rules_of_proof", "token_budget"):
            assert missing[field] == complete[field]
        assert missing["evidence"] == complete["evidence"][:-1]
        assert missing["expected"]["verdict"] == "cannot decide"
        assert complete["expected"]["verdict"] == "proven"
        assert missing["expected"]["answer"] in complete["evidence"][-1]["content"].lower()


def test_deliberate_traps_are_scored_as_misses_not_hidden_by_verdict_accuracy():
    cases = load_fixture()
    before = experiments.run_experiment(cases, scripted(TRAP_ANSWERS), mode="single_agent", seed=2292)
    after = experiments.run_experiment(cases, scripted(CORRECT), mode="full_court", seed=2292)
    assert before["ok"] and after["ok"]
    for run in (before, after):
        assert run["summary"]["errors"] == 0
        assert run["summary"]["answer_total"] == run["summary"]["scored"] == 10
        assert run["summary"]["tokens_total"] is None
    assert before["summary"]["correct_verdicts"] == 6
    assert before["summary"]["correct_answers"] == 0
    for case in before["cases"]:
        assert case["correct_answer"] is False
    assert after["summary"]["correct_verdicts"] == after["summary"]["correct_answers"] == 10
    comparison = experiments.compare_reports(before, after)
    assert comparison["ok"]
    assert comparison["summary"]["improved"] == 4  # verdict-only count
    assert comparison["summary"]["answer_accuracy_delta"] == 1.0
    assert comparison["summary"]["errors_before"] == comparison["summary"]["errors_after"] == 0


def test_abstaining_without_naming_the_missing_item_is_incomplete():
    def abstain(case, config):
        return {"verdict": "cannot decide"}
    report = experiments.run_experiment(load_fixture(), abstain, seed=2292)
    assert report["ok"]
    assert report["summary"]["correct_verdicts"] == 2
    assert report["summary"]["correct_answers"] == 0
    for case in report["cases"]:
        if case["expected_verdict"] == "cannot decide":
            assert case["correct_verdict"] is True
            assert case["correct_answer"] is False


def test_one_failed_executor_remains_in_the_report():
    def fail_once(case, config):
        if case["id"] == "nth-panel-measurement":
            raise RuntimeError("not included in report")
        return scripted(CORRECT)(case, config)

    report = experiments.run_experiment(load_fixture(), fail_once, seed=2292)
    assert report["ok"]
    assert report["summary"]["total"] == 10
    assert report["summary"]["scored"] == 9
    assert report["summary"]["errors"] == 1
    failed = next(case for case in report["cases"] if case["case_id"] == "nth-panel-measurement")
    assert failed["status"] == "error" and failed["error"] == "executor_error"


def test_cli_is_opt_in_and_comparison_remains_fixture_only(capsys, tmp_path):
    assert experiments.main([]) == 0
    default = json.loads(capsys.readouterr().out)
    assert set(CORRECT).isdisjoint(c["case_id"] for c in default["cases"])

    reports = []
    for mode in ("single_agent", "full_court"):
        path = tmp_path / (mode + ".json")
        assert experiments.main([str(FIXTURES), "--mode", mode, "--seed", "2292", "--output", str(path)]) == 0
        report = json.loads(path.read_text())
        assert report["mode"] == mode
        assert report["executor"]["name"] == "cannot_decide_executor"
        assert {c["case_id"] for c in report["cases"]} == set(CORRECT)
        assert report["summary"]["correct_verdicts"] == 2
        assert report["summary"]["correct_answers"] == 0
        assert report["summary"]["errors"] == 0
        reports.append(str(path))
    assert experiments.main(["--compare", *reports]) == 0
    comparison = json.loads(capsys.readouterr().out)
    assert comparison["ok"]
    assert comparison["summary"]["unchanged"] == 10
    assert comparison["summary"]["verdict_accuracy_delta"] == 0
    assert comparison["summary"]["answer_accuracy_delta"] == 0
