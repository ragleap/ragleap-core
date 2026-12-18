"""Blind independent replication (issue #1927): plain code, scripted executors, no model."""

import json

from core.court import experiments, replication

CASES = [
    {"id": "a-sum", "title": "Sum", "question": "2 + 2?",
     "evidence": [{"content": "Two and two are on the table."}],
     "expected": {"verdict": "proven", "answer": "4"}},
    {"id": "b-gap", "title": "Gap", "question": "When did it arrive?",
     "evidence": [{"content": "It was shipped."}, {"content": "No arrival record exists."}],
     "expected": {"verdict": "cannot decide"}},
    {"id": "c-who", "title": "Who", "question": "Who is tallest?",
     "evidence": [{"content": "Ana is taller than Ben."}],
     "expected": {"verdict": "proven", "answer": "Ana"}},
]


def scripted(verdicts, refs=None, model=None):
    def executor(case_input, config):
        out = {"verdict": verdicts[case_input["id"]]}
        if refs is not None:
            out["claims"] = [{"text": "basis", "evidence_refs": refs.get(case_input["id"], [])}]
        if model:
            out["model"] = model
        return out
    return executor


def right():
    return scripted({"a-sum": "proven", "b-gap": "cannot decide", "c-who": "proven"})


def test_second_run_never_sees_the_first_runs_output():
    seen = []

    def first(case_input, config):
        return {"verdict": "proven", "claims": [{"text": "SECRET-FIRST-RUN", "evidence_refs": ["E1"]}]}

    def second(case_input, config):
        seen.append(json.dumps([case_input, config]))
        return {"verdict": "cannot decide"}

    result = replication.replicate(CASES, first, second, seed=7)
    assert result["ok"]
    assert len(seen) == 3
    assert not any("SECRET-FIRST-RUN" in s or "expected" in s for s in seen)


def test_runs_stay_separate_reports():
    result = replication.replicate(CASES, right(), right(), seed=3,
                                   first_config={"model": "m1"}, second_config={"model": "m2"})
    assert result["first"]["kind"] == result["second"]["kind"] == "court_experiment_report"
    assert result["first"]["config"]["model"] == "m1"
    assert result["second"]["config"]["model"] == "m2"
    assert result["first"]["seed"] == result["second"]["seed"] == 3


def test_full_agreement_on_identical_verdicts():
    result = replication.replicate(CASES, right(), right())
    summary = result["agreement"]["summary"]
    assert summary["both_scored"] == 3
    assert summary["same_verdict"] == 3
    assert summary["verdict_agreement_rate"] == 1.0
    assert summary["disagreement_case_ids"] == []
    assert summary["both_correct"] == 3


def test_disagreement_is_reported_by_case_id():
    other = scripted({"a-sum": "proven", "b-gap": "likely", "c-who": "not proven"})
    summary = replication.replicate(CASES, right(), other)["agreement"]["summary"]
    assert summary["same_verdict"] == 1
    assert summary["disagreement_case_ids"] == ["b-gap", "c-who"]
    assert summary["split"] == 2


def test_both_wrong_the_same_way_is_stable_but_not_right():
    wrong = scripted({"a-sum": "proven", "b-gap": "proven", "c-who": "proven"})
    result = replication.replicate(CASES, wrong, wrong)
    row = next(r for r in result["agreement"]["cases"] if r["case_id"] == "b-gap")
    assert row["same_verdict"] is True
    assert row["known_answer"] == "both_wrong_same"
    assert result["agreement"]["summary"]["both_wrong_same"] == 1


def test_cited_evidence_is_compared_only_when_both_report_claims():
    refs_a = {"a-sum": ["E1"], "b-gap": ["E1", "E2"], "c-who": ["E1"]}
    refs_b = {"a-sum": ["E1"], "b-gap": ["E2"], "c-who": ["E1"]}
    with_claims = replication.replicate(CASES, scripted(right_v := {"a-sum": "proven", "b-gap": "cannot decide", "c-who": "proven"}, refs_a),
                                        scripted(right_v, refs_b))
    rows = {r["case_id"]: r for r in with_claims["agreement"]["cases"]}
    assert rows["a-sum"]["same_cited_evidence"] is True
    assert rows["b-gap"]["same_cited_evidence"] is False
    assert with_claims["agreement"]["summary"]["same_cited_evidence"] == 2
    assert with_claims["agreement"]["summary"]["cited_evidence_compared"] == 3

    no_claims = replication.replicate(CASES, right(), scripted(right_v, refs_b))
    assert all(r["same_cited_evidence"] is None for r in no_claims["agreement"]["cases"])
    assert no_claims["agreement"]["summary"]["cited_evidence_compared"] == 0


def test_an_error_on_one_side_is_not_agreement():
    def broken(case_input, config):
        if case_input["id"] == "a-sum":
            raise RuntimeError("boom")
        return {"verdict": "cannot decide" if case_input["id"] == "b-gap" else "proven"}

    summary = replication.replicate(CASES, right(), broken)["agreement"]["summary"]
    assert summary["both_scored"] == 2
    assert summary["errors_second"] == 1
    assert summary["verdict_agreement_rate"] == 1.0
    assert "a-sum" not in summary["disagreement_case_ids"]


def test_same_model_is_visible():
    same = replication.replicate(CASES, right(), right(), first_config={"model": "x"}, second_config={"model": "x"})
    assert same["agreement"]["same_model"] is True
    diff = replication.replicate(CASES, right(), right(), first_config={"model": "x"}, second_config={"model": "y"})
    assert diff["agreement"]["same_model"] is False
    unknown = replication.replicate(CASES, right(), right())
    assert unknown["agreement"]["same_model"] is None


def test_agreement_refuses_reports_of_different_cases():
    first = experiments.run_experiment(CASES, right())
    second = experiments.run_experiment(CASES[:2], right())
    assert replication.agreement(first, second) == {"ok": False, "error": "case_mismatch",
                                                    "only_first": ["c-who"], "only_second": []}
    assert replication.agreement({"ok": True}, second)["error"] == "bad_report"


def test_agreement_does_not_change_its_inputs():
    first = experiments.run_experiment(CASES, right())
    second = experiments.run_experiment(CASES, right())
    snapshot = json.dumps([first, second], sort_keys=True)
    replication.agreement(first, second)
    assert json.dumps([first, second], sort_keys=True) == snapshot


def test_bad_inputs_are_refused_not_raised():
    assert replication.replicate([], right(), right())["ok"] is False
    assert replication.replicate(CASES, right(), "nope")["error"] == "bad_executor"


def test_cli_compares_two_saved_reports(tmp_path, capsys):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(experiments.run_experiment(CASES, right())))
    b.write_text(json.dumps(experiments.run_experiment(CASES, experiments.cannot_decide_executor)))
    assert replication.main([str(a), str(b)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["summary"]["same_verdict"] == 1
    assert replication.main([str(a), str(tmp_path / "missing.json")]) == 2
