"""Court-executor question limit and honest experiment exclusions; scripted, no model calls."""
import json

import pytest

from core.court import court_executor, experiments, ledger, run
from tests.test_court_executor import CASE, built
from tests.test_court_run import PFX, clean  # noqa: F401 (test-database cleanup)


def case(case_id, question):
    return dict(CASE, id=case_id, title=PFX + case_id, question=question)


def question(size, fill="x"):
    prefix = "How many units were sold? "
    return prefix + fill * (size - len(prefix))


def test_boundaries_are_classified_without_losing_the_accuracy_denominator():
    cases = [case("boundary-399", question(399)), case("boundary-400", question(400)),
             case("above-401", question(401)), case("above-5000", question(experiments.MAX_TEXT))]
    report = experiments.run_experiment(cases, court_executor.make(built("1200")))
    rows = {r["case_id"]: r for r in report["cases"]}
    for name in ("boundary-399", "boundary-400"):
        assert rows[name]["status"] == "scored", rows[name]
        assert rows[name]["verdict"] == "proven" and rows[name]["correct_answer"] is True
    for name in ("above-401", "above-5000"):
        row = rows[name]
        assert row["status"] == "error" and row["error"] == "question_too_long", row
        assert row["verdict"] is None and row["answer"] is None
        assert row["correct_verdict"] is None and row["correct_answer"] is None
        assert row["tokens_in"] is None and row["tokens_out"] is None
    summary = report["summary"]
    assert (summary["total"], summary["scored"], summary["errors"], summary["question_too_long"]) == (4, 2, 2, 2)
    assert summary["verdict_accuracy"] == summary["answer_accuracy"] == 1
    assert summary["answer_total"] == 2
    # The oversized cases should not even create database rows.
    names = {row["title"] for row in ledger.list_cases()["cases"] if row["title"].startswith(PFX)}
    assert names == {PFX + "boundary-399", PFX + "boundary-400"}


@pytest.mark.parametrize("size", [401, 5000])
def test_refusal_precedes_ledger_and_callbacks_even_when_called_directly(monkeypatch, size):
    raw = experiments.validate_case(case("direct", question(size)))["case"]
    shown = {k: v for k, v in raw.items() if k not in ("expected", "metadata")}
    def forbid(*args, **kwargs):
        pytest.fail("An oversized question reached the database, run, or model callback")
    monkeypatch.setattr(ledger, "create_case", forbid)
    monkeypatch.setattr(run, "run_case", forbid)
    executor = court_executor.make({key: forbid for key in court_executor.ROLES})
    with pytest.raises(ValueError, match="^question_too_long$"):
        executor(shown, {})
    report = experiments.run_experiment([raw], executor)
    assert report["summary"]["question_too_long"] == 1
    assert report["summary"]["scored"] == 0
    assert report["summary"]["verdict_accuracy"] is None and report["summary"]["answer_accuracy"] is None


def test_length_matches_run_case_strip_and_counts_unicode_code_points():
    boundary = question(400, "প")
    raw = "  " + boundary + " " * (experiments.MAX_TEXT - 2 - len(boundary))
    cases = [case("padded", raw), case("unicode-400", boundary), case("unicode-401", question(401, "প"))]
    report = experiments.run_experiment(cases, court_executor.make(built("1200")))
    rows = {r["case_id"]: r for r in report["cases"]}
    assert rows["padded"]["status"] == "scored", rows["padded"]
    assert rows["unicode-400"]["status"] == "scored", rows["unicode-400"]
    assert rows["unicode-401"]["error"] == "question_too_long"
    # The original uncut question is retained in the ledger.
    stored = {row["title"]: row["question"] for row in ledger.list_cases()["cases"]}
    assert stored[PFX + "padded"] == raw
    assert stored[PFX + "unicode-400"] == boundary


def test_long_questions_are_still_valid_for_other_executors():
    seen = []
    def other(case_input, config):
        seen.append(case_input["question"])
        return {"verdict": "proven", "answer": "1200"}
    text = question(experiments.MAX_TEXT)
    report = experiments.run_experiment([case("other", text)], other)
    assert report["cases"][0]["status"] == "scored" and seen == [text]
    assert report["summary"]["question_too_long"] == 0


def test_an_ordinary_exception_cannot_spoof_the_named_refusal():
    def broken(case_input, config):
        raise RuntimeError("question_too_long private detail")
    report = experiments.run_experiment([case("broken", question(401))], broken)
    assert report["cases"][0]["error"] == "executor_error"
    assert report["summary"]["question_too_long"] == 0
    assert "private detail" not in json.dumps(report)


@pytest.mark.parametrize("text", ["", " " * 401, question(experiments.MAX_TEXT + 1), 17, None])
def test_invalid_case_text_remains_a_validation_error_before_any_executor(text):
    assert experiments.run_experiment([case("invalid", text)], lambda *_: pytest.fail("executor called")) == {
        "ok": False, "error": "bad_case_text", "index": 0}


def test_saved_comparison_and_cli_count_only_explicit_refusals(tmp_path):
    report = experiments.run_experiment([case("long", question(401)), case("short", question(400))],
                                        court_executor.make(built("1200")))
    # Legacy reports cannot identify the reason behind a generic executor error.
    before = json.loads(json.dumps(report))
    before["cases"][0]["error"] = "executor_error"
    del before["summary"]["question_too_long"]
    report["summary"]["question_too_long"] = 999  # saved summary cannot change the count
    comparison = experiments.compare_reports(before, report)
    summary = comparison["summary"]
    assert summary["errors_before"] == summary["errors_after"] == 1
    assert summary["question_too_long_before"] == 0 and summary["question_too_long_after"] == 1
    assert summary["verdict_accuracy_before"] == summary["verdict_accuracy_after"] == 1.0
    assert comparison["cases"][0]["question_too_long_before"] is False
    assert comparison["cases"][0]["question_too_long_after"] is True
    assert comparison["cases"][1]["question_too_long_after"] is False
    paths = [tmp_path / name for name in ("before.json", "after.json", "comparison.json")]
    paths[0].write_text(json.dumps(before), encoding="utf-8")
    paths[1].write_text(json.dumps(report), encoding="utf-8")
    assert experiments.main(["--compare", str(paths[0]), str(paths[1]), "--output", str(paths[2])]) == 0
    assert json.loads(paths[2].read_text(encoding="utf-8")) == comparison


@pytest.mark.parametrize("field,value", [
    ("status", "scored"), ("answer", "1200"), ("verdict", "proven"),
    ("correct_verdict", False), ("correct_answer", True), ("tokens_in", 0), ("tokens_out", 1)])
def test_malformed_named_refusal_is_not_compared_as_an_answer(field, value):
    report = experiments.run_experiment([case("long", question(401))], court_executor.make(built("1200")))
    other = json.loads(json.dumps(report))
    other["cases"][0][field] = value
    assert experiments.compare_reports(report, other) == {"ok": False, "error": "bad_report", "side": "after"}
