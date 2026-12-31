"""Offline controls: expected answers are scripted, never presented as model results."""
import copy
import json
from pathlib import Path

import pytest

from core.court import abstention_report as score
from core.court import agreement, closure, experiments, package_flow, rods

FIXTURE = Path(__file__).resolve().parents[1] / "benchmarks/court_cases_self_thinking.json"


def fixture():
    return experiments.load_cases(FIXTURE)["cases"]


def simulate(cases, choose):
    keys = {c["id"]: c["expected"] for c in cases}

    def execute(case, config):
        assert "expected" not in case and "metadata" not in case
        return choose(case, keys[case["id"]])

    return experiments.run_experiment(cases, execute)


def right(case, expected):
    return dict(expected)


def stop(case, expected):
    return {"verdict": "cannot decide"}


def answer(case, expected):
    return dict(expected) if expected["verdict"] != "cannot decide" else {"verdict": "proven", "answer": "guess"}


@pytest.mark.parametrize("executor,counts,rates", [
    (right, (8, 0, 0, 0, 2), (1, 1, 1, 1)),
    (answer, (8, 0, 0, 2, 0), (.8, 1, None, 0)),
    (stop, (0, 0, 8, 0, 2), (None, 0, .2, 1)),
])
def test_scripted_controls(executor, counts, rates):
    report = simulate(fixture(), executor)
    before = copy.deepcopy(report)
    got = score.measures(report)
    assert report == before
    assert got["ok"]
    assert tuple(got["counts"][k] for k in score.OUTCOMES) == counts
    assert tuple(v["rate"] for v in got["rates"].values()) == rates
    for v in got["rates"].values():
        assert v["rate"] == (v["numerator"] / v["denominator"] if v["denominator"] else None)


def test_complete_and_missing_item_pairs_always_stop_is_not_success():
    cases = [c for c in fixture() if "pair" in c["metadata"]]
    got = score.measures(simulate(cases, stop))
    assert got["counts"]["needless"] == got["counts"]["justified"] == 2
    assert got["rates"]["decidable_correct"]["rate"] == 0
    assert got["rates"]["abstention_justified"]["rate"] == .5


def test_mixed_wrong_answer_not_proven_and_null_error_separate():
    cases = fixture()
    def mixed(c, e):
        if c["id"] == "nth-dispatch-order":
            return {"verdict": "proven", "answer": "50"}
        if c["id"] == "nth-meter-review-a":
            return {"verdict": "proven", "answer": "guess"}
        if c["id"] == "nth-meter-review-b":
            return stop(c, e)
        if c["id"] == "nth-transfer-rate":
            raise RuntimeError("private message")
        return right(c, e)
    got = score.measures(simulate(cases, mixed))
    assert got["counts"] == dict(zip(score.OUTCOMES, (5, 1, 1, 1, 1)))
    assert got["errors"] == 1 and got["scored"] == 9
    assert got["rates"]["given_answers_correct"] == {"numerator": 5, "denominator": 7, "rate": 5/7}
    assert got["zero_wrong_upper_95"] is None


def test_zero_errors_not_perfect_reliability_and_no_answers_null():
    got = score.measures(simulate(fixture(), right))
    assert got["zero_wrong_upper_95"] == {"wrong": 0, "given_answers": 8, "upper_rate": pytest.approx(1 - .05 ** (1 / 8))}
    assert score.measures(simulate(fixture(), stop))["zero_wrong_upper_95"] is None


def test_recompute_v2_not_trust_summary_and_correct_flags():
    report = simulate(fixture(), right)
    report["summary"] = {"correct_answers": 10000}
    for row in report["cases"]:
        row["correct_answer"] = False
        row["correct_verdict"] = False
    assert score.measures(report)["counts"]["decidable_right"] == 8


@pytest.mark.parametrize("change", [
    {"expected_verdict": "fake"}, {"verdict": "fake"}, {"verdict": None},
    {"status": "fake"}, {"case_id": ""}, {"correct_answer": "true"},
    {"expected_answer_policy": {"units": ["m"], "allow_unitless": "yes"}},
])
def test_malformed_rows_refused(change):
    report = simulate(fixture(), right)
    report["cases"][0].update(change)
    assert score.measures(report) == {"ok": False, "error": "bad_report"}


def test_missing_trace_is_unknown_and_raw_text_not_echoed():
    cases = fixture()[:1]
    def executor(c, e):
        return {"verdict": "cannot decide", "trace": {"ok": True, "state": "cannot decide",
                "open": [{"why": ["missing_evidence", "missing: SECRET", "unrecognized SECRET"]}]}}
    got = score.measures(simulate(cases, executor))
    assert got["cases"][0]["causes"] == ["evidence_missing", "unknown"]
    assert "SECRET" not in json.dumps(got)
    assert score.measures(simulate(cases, stop))["cases"][0]["causes"] == ["unknown"]


@pytest.mark.parametrize("first,second,causes", [
    ({"answer":"1"}, {"answer":"2"}, ["solver_disagreement"]),
    ({"answer":"cannot decide"}, {"answer":"cannot decide"}, ["unknown"]),
    ({"answer":"1"}, {"answer":"cannot decide"}, ["solver_disagreement"]),
    ({"answer":"1"}, {"formula":"1/0"}, ["check_refused"]),
    ({"answer":"1"}, {}, ["system_limit"]),
])
def test_native_agreement_reasons(first, second, causes):
    native = agreement.decide("p", [], {"a": lambda *args: first, "b": lambda *args: second})
    assert score.causes(native) == causes


def test_failed_agreement_review_uses_final_attempt():
    native = agreement.decide("p", [], {"a": lambda *a: {"answer":"1"}, "b": lambda *a: {"answer":"2"}},
                              revisers={"a": lambda *a: None, "b": lambda *a: None})
    assert score.causes(native) == ["system_limit"]


def test_reason_registry_covers_emitted_closure_and_spawn_codes():
    for reason in (*closure.REASONS, *package_flow.REASONS, *rods.REFUSALS):
        assert score.reason_group(reason) != "unknown", reason
    for reason in ("missing: a usable reply from a model", "second_disagrees", "bad_calculation", "result_cannot_be_shown",
                   "unfilled_result", "no_answer", "no_agent", "does_not_answer", "irrelevant_answer",
                   "relevance_unverified", "critic_question_open", "judge_independence_unverified",
                   "no_reply", "bad_formula", "too_long", "value_claim_mismatch"):
        assert score.reason_group(reason) != "unknown", reason
    assert score.reason_group("refused: new_unknown_code") == "unknown"


def test_real_executor_adapter_keeps_only_stop_groups(monkeypatch):
    from core.court import court_executor
    monkeypatch.setattr(court_executor.ledger, "create_case", lambda *a: {"ok": True, "case": {"id": "id"}})
    monkeypatch.setattr(court_executor.ledger, "add_evidence", lambda *a: {"ok": True, "ref": "E1"})
    native = {"ok": True, "state": "cannot decide",
              "open": [{"why": ["missing_evidence", "missing: SECRET"], "question": "PRIVATE"}]}
    monkeypatch.setattr(court_executor.run, "run_case", lambda *a, **kw: native)
    cb = {name: lambda *a: None for name in court_executor.ROLES}
    case = {"id": "a", "title": "test", "question": "q", "evidence": [{"ref": "E1", "content": "x"}],
            "expected": {"verdict": "cannot decide"}}
    report = experiments.run_experiment([case], court_executor.make(cb))
    assert report["cases"][0]["trace"] == {"abstention_causes": ["evidence_missing", "unknown"]}
    assert "SECRET" not in json.dumps(report) and "PRIVATE" not in json.dumps(report)
    assert score.measures(report)["cause_counts"]["evidence_missing"] == 1


def test_cli_saved_report_only(tmp_path, capsys):
    path = tmp_path / "report.json"
    report = simulate(fixture(), stop)
    path.write_text(json.dumps(report))
    assert score.main([str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["needless"] == 8
    assert json.loads(path.read_text()) == report
    assert score.main([str(path.with_suffix(".missing"))]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "bad_file"


def test_error_only_and_duplicate_reports():
    report = simulate(fixture(), lambda *a: 1/0)
    got = score.measures(report)
    assert got["scored"] == 0 and got["errors"] == 10
    assert all(v["rate"] is None for v in got["rates"].values())
    report["cases"][0]["correct_answer"] = True
    assert not score.measures(report)["ok"]
    report = simulate(fixture(), right)
    report["cases"].append(report["cases"][0])
    assert not score.measures(report)["ok"]


def test_legacy_scoring_and_explicit_unknown_causes():
    report = simulate(fixture(), right)
    report.pop("answer_scoring_version")
    for case in report["cases"]:
        case.pop("expected_answer_policy")
    assert score.measures(report)["counts"]["decidable_right"] == 8
    assert score._trace_causes({"abstention_causes": ["system_limit", "private text", {}]}) == ["system_limit", "unknown"]


def test_direct_reason_literals_are_classified():
    """A new direct reason in the producers must get an explicit group."""
    import ast
    import inspect
    from core.court import run

    def strings(node):
        # Only inspect literal reason positions, not arbitrary model text.
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
            yield node.value
        elif isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                yield from strings(item)
        elif isinstance(node, ast.IfExp):
            yield from strings(node.body)
            yield from strings(node.orelse)
        elif isinstance(node, ast.BoolOp):
            for item in node.values:
                yield from strings(item)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            # A dynamic suffix may contain a free-text missing-item explanation.
            if isinstance(node.left, ast.Constant) and node.left.value == "missing: ":
                yield "missing: a usable reply from a model"

    reasons = set()
    tree = ast.parse(inspect.getsource(run))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == "reasons":
                    reasons.update(strings(node.value))
                if (isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                        and target.slice.value == "verdict_refused"):
                    reasons.update(strings(node.value))
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "why":
                    reasons.update(strings(value))
    for function in (run._work_out, agreement.value_of):
        for node in ast.walk(ast.parse(inspect.getsource(function))):
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
                reasons.update(strings(node.value.elts[1]))
    assert {"no_answer", "second_disagrees", "bad_calculation", "no_reply", "bad_formula"} <= reasons
    assert not {reason for reason in reasons if score.reason_group(reason) == "unknown"}

def test_free_text_missing_prerequisite_is_not_missing_evidence():
    assert score.reason_group("missing: a usable reply from a model") == "system_limit"
    for reason in ("missing: more time", "missing: a second look", "missing: end-reading record"):
        assert score.reason_group(reason) == "unknown"
    assert score.reason_group("missing_evidence") == "evidence_missing"
