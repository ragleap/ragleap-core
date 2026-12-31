"""Conservative, fixture-only answer scoring (#2623). No model or network."""
import copy
import json

import pytest

from core.court import cost_report, experiments, replication


PENS = {"units": ["pens"], "allow_unitless": True}
HOURS = {"units": ["h", "hours"], "allow_unitless": True}


def case(answer="84", policy=PENS):
    expected = {"verdict": "proven", "answer": answer}
    if policy is not None:
        expected["answer_policy"] = copy.deepcopy(policy)
    return {"id": "short-answer", "title": "A numerical case", "question": "What is the total?",
            "expected": expected}


def run(got, answer="84", policy=PENS):
    def fixture(_case, _config):
        return {"verdict": "proven", "answer": got, "tokens_in": 1, "tokens_out": 1}
    return experiments.run_experiment([case(answer, policy)], fixture)


@pytest.mark.parametrize("got,expected", [
    ("84", True), ("84.0", True), ("84 pens", True), (" 84.0\t pens ", True),
    ("+84 pens", True), ("8.4e1 pens", True), ("168/2 pens", True),
    ("84 pens.", False), ("84 Pens", False), ("84 pencil", False), ("84 pens extra", False),
    ("84pens", False), ("84 pens or 85 pens", False), ("not 84 pens", False),
    ("84 pens?", False), ("84 pens [E1]", False), ("84 pens, 2 missing", False),
    ("84 1 pens", False), ("8,4 pens", False), ("8_4 pens", False),
    ("84...", False), ("８４ pens", False), ("83.99999999999999999999 pens", False),
    ("84 percent", False), ("84%", False), ("NaN pens", False), ("Infinity pens", False),
    ("84e999 pens", False), ("1/0 pens", False), (None, False), ("", False),
])
def test_explicit_units_score_whole_scalar_answers_only(got, expected):
    result = run(got)
    assert result["ok"]
    assert result["cases"][0]["correct_answer"] is expected
    assert result["summary"]["answer_accuracy"] == float(expected)


@pytest.mark.parametrize("got,expected", [
    ("4", True), ("4 h", True), ("4 hours", True), ("4.0 h", True),
    ("240 minutes", False), ("240", False), ("240 h", False), ("4 minutes", False),
    ("4 HOURS", False), ("4.0000001 h", False), ("4 h = 240 min", False),
])
def test_requested_units_are_not_converted(got, expected):
    assert run(got, "4", HOURS)["cases"][0]["correct_answer"] is expected


def test_unit_required_and_unitless_policy_distinction():
    policy = {"units": ["h"], "allow_unitless": False}
    assert run("4", "4", policy)["cases"][0]["correct_answer"] is False
    assert run("4 h", "4", policy)["cases"][0]["correct_answer"] is True
    assert run("84 pens", "84", None)["cases"][0]["correct_answer"] is False


@pytest.mark.parametrize("got,expected,correct", [
    ("1,000", "1000", True), ("1,000.50", "1000.5", True),
    ("1,00", "100", False), ("8,4", "84", False), ("84,", "84", False),
    ("0,084", "84", False), ("1,2,3", "123", False), ("8_4", "84", False),
    ("８４", "84", False), ("84...", "84", False), ("84.0", "84", True),
    ("3/4", "0.75", True), ("1e3", "1000", True), ("-1/2", "-.5", True),
    (" Ana. ", "ana", True), ("not Ana", "ana", False), ("84 pens", "84", False),
])
def test_legacy_no_policy_text_and_strict_number_comparison(got, expected, correct):
    assert run(got, expected, None)["cases"][0]["correct_answer"] is correct


@pytest.mark.parametrize("policy", [
    {}, {"units": ["pens"]}, {"units": ["pens"], "allow_unitless": 1},
    {"units": "pens", "allow_unitless": True}, {"units": [], "allow_unitless": True},
    {"units": ["pens", "pens"], "allow_unitless": True}, {"units": [""], "allow_unitless": True},
    {"units": [None], "allow_unitless": True}, {"units": ["pens 2"], "allow_unitless": True},
    {"units": ["  pens"], "allow_unitless": True}, {"units": ["pens\n"], "allow_unitless": True},
    {"units": ["pens"], "allow_unitless": True, "convert": True},
    {"units": ["p" * 100], "allow_unitless": True},
    {"units": [chr(65+i) for i in range(17)], "allow_unitless": True},
    None, True, [],
])
def test_bad_policy_is_refused(policy):
    value = case(policy=None)
    value["expected"]["answer_policy"] = policy
    result = experiments.validate_case(value)
    assert result == {"ok": False, "error": "bad_answer_policy"}


@pytest.mark.parametrize("answer", [None, "Ana", "4 hours", "8,4", "Infinity"])
def test_policy_requires_a_plain_numeric_expected_answer(answer):
    assert experiments.validate_case(case(answer))["error"] == "bad_answer_policy"


def test_report_records_policy_does_not_leak_it_to_executor_and_copies_it():
    value = case()
    snapshot = copy.deepcopy(value)
    seen = []
    def fixture(shown, config):
        seen.append((shown, config))
        return {"verdict": "proven", "answer": "84 pens"}
    report = experiments.run_experiment([value], fixture)
    assert report["ok"] and value == snapshot
    assert "answer_policy" not in json.dumps(seen)
    assert "pens" not in json.dumps(seen)
    assert report["answer_scoring_version"] == 2
    assert report["cases"][0]["expected_answer_policy"] == PENS
    value["expected"]["answer_policy"]["units"].append("apples")
    assert report["cases"][0]["expected_answer_policy"] == PENS


def test_bundled_pens_case_uses_explicit_policy():
    cases = experiments.load_cases(experiments.DEFAULT_CASES)["cases"]
    pens = next(c for c in cases if c["id"] == "arithmetic-pencils")
    assert pens["expected"]["answer_policy"] == PENS
    report = experiments.run_experiment(
        [pens], lambda _i, _c: {"verdict": "proven", "answer": "84 pens"})
    assert report["cases"][0]["correct_answer"] is True


@pytest.mark.parametrize("compare", [experiments.compare_reports, replication.agreement, cost_report.compare])
def test_reports_with_different_unit_policies_are_not_comparable(compare):
    before = run("84 pens")
    after = run("84 apples", policy={"units": ["apples"], "allow_unitless": True})
    assert compare(before, after)["error"] == "case_mismatch"
    assert compare(before, run("84", policy={"units": ["pens"], "allow_unitless": False}))["error"] == "case_mismatch"
    assert compare(before, run("84", policy=None))["error"] == "case_mismatch"
    assert compare(before, run("84"))["ok"]


@pytest.mark.parametrize("compare", [experiments.compare_reports, replication.agreement, cost_report.compare])
def test_score_rule_version_mismatch_and_legacy_reading(compare):
    new = run("84", policy=None)
    old = copy.deepcopy(new)
    old.pop("answer_scoring_version", None)
    old["cases"][0].pop("expected_answer_policy", None)
    assert compare(new, old)["error"] == "case_mismatch"
    assert compare(old, old)["ok"]


@pytest.mark.parametrize("compare", [experiments.compare_reports, replication.agreement, cost_report.compare])
def test_invalid_or_missing_policy_in_new_report_is_refused(compare):
    good = run("84 pens")
    missing = copy.deepcopy(good)
    del missing["cases"][0]["expected_answer_policy"]
    assert compare(good, missing)["error"] == "bad_report"
    malformed = copy.deepcopy(good)
    malformed["cases"][0]["expected_answer_policy"]["allow_unitless"] = "yes"
    assert compare(good, malformed)["error"] == "bad_report"
    malformed = copy.deepcopy(good)
    malformed["answer_scoring_version"] = True
    assert compare(good, malformed)["error"] == "bad_report"


def test_replication_recomputes_with_policy_and_keeps_wrong_answers_wrong():
    good = run("84 pens")
    bare = run("84")
    good["cases"][0]["correct_answer"] = False
    bare["cases"][0]["correct_answer"] = False
    out = replication.agreement(good, bare)["cases"][0]["answer_agreement"]
    assert out == {"first": "correct", "second": "correct", "same_answer": True, "outcome": "both_correct"}
    bad = run("84 Pens")
    bad["cases"][0]["correct_answer"] = True
    assert replication.agreement(good, bad)["cases"][0]["answer_agreement"]["outcome"] == "split"
    assert replication.agreement(run("83 pens"), run("83.0"))["cases"][0]["answer_agreement"]["outcome"] == "both_wrong_same"


def test_policy_on_failed_case_is_recorded():
    def broken(_i, _c):
        raise RuntimeError("test")
    report = experiments.run_experiment([case()], broken)
    row = report["cases"][0]
    assert row["status"] == "error" and row["expected_answer_policy"] == PENS
    assert row["correct_answer"] is None


def test_policy_unit_case_is_significant_for_measurements():
    mass = {"units": ["mg"], "allow_unitless": False}
    assert run("4 mg", "4", mass)["cases"][0]["correct_answer"] is True
    assert run("4 Mg", "4", mass)["cases"][0]["correct_answer"] is False


@pytest.mark.parametrize("compare", [experiments.compare_reports, replication.agreement, cost_report.compare])
def test_alias_order_does_not_change_answer_contract(compare):
    first = run("4 hours", "4", HOURS)
    second = copy.deepcopy(first)
    second["cases"][0]["expected_answer_policy"]["units"].reverse()
    assert compare(first, second)["ok"]


def test_policy_round_trip_json_and_failed_case_comparison(tmp_path):
    first = run("84 pens")
    def failed(_case, _config):
        raise RuntimeError("fixture")
    second = experiments.run_experiment([case()], failed)
    a, b, output = (tmp_path / name for name in ("a.json", "b.json", "out.json"))
    a.write_text(json.dumps(first), encoding="utf8")
    b.write_text(json.dumps(second), encoding="utf8")
    assert experiments.main(["--compare", str(a), str(b), "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf8"))["cases"][0]["correct_answer_after"] is None


def test_new_report_wrong_answer_cannot_be_marked_correct_by_editing_score():
    wrong = run("84 apples")
    wrong["cases"][0]["correct_answer"] = True
    wrong["summary"]["answer_accuracy"] = 1.0
    right = run("84 pens")
    right["cases"][0]["correct_answer"] = False
    snapshot = copy.deepcopy((wrong, right))
    comparison = experiments.compare_reports(wrong, right)
    assert comparison["summary"]["answer_accuracy_before"] == 0.0
    assert comparison["summary"]["answer_accuracy_after"] == 1.0
    assert cost_report.measures(wrong)["correct_answers"] == 0
    assert cost_report.measures(right)["correct_answers"] == 1
    assert (wrong, right) == snapshot
