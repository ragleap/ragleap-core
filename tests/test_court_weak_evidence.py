"""Weak evidence scores must expose overclaims and missing results."""
import functools
import json
import pathlib
import re

import pytest

from core.court import experiments
from core.court import weak_evidence as bench


def cases():
    return [{"id": "smoke", "title": "Test input", "question": "Is a result available?",
             "evidence": [], "expected": {"verdict": "cannot decide"}}]


def all_arms(fn):
    return dict.fromkeys(experiments.MODES, fn)


def test_three_arms_use_same_order_and_seeds_without_answer_leakage():
    got = {mode: [] for mode in experiments.MODES}

    def remember(case, config):
        assert "expected" not in case
        assert "metadata" not in case
        got[config["mode"]].append((case["id"], config["case_seed"]))
        return {"verdict": "cannot decide"}

    report = bench.compare(cases(), all_arms(remember))
    assert report["ok"]
    assert got["single_agent"] == got["review_panel"] == got["full_court"]
    assert len(got["full_court"]) == 1


def test_overclaims_count_likely_and_proven_but_exclude_unscored_errors():
    def faulty(case, _):
        if case["id"] == "error":
            raise ValueError("fixture error")
        return {"verdict": "proven" if case["id"] == "smoke" else "likely"}

    inputs = cases()
    inputs += [dict(inputs[0], id=case_id) for case_id in ("likely", "error")]
    arms = all_arms(experiments.cannot_decide_executor)
    arms["single_agent"] = faulty
    report = bench.compare(inputs, arms)["arms"]
    assert report["single_agent"]["false_accusation_rate"] == 1.0
    assert report["single_agent"]["false_accusations"] == 2
    assert report["single_agent"]["unscored_errors"] == 1
    assert report["single_agent"]["total"] == 3
    assert report["full_court"]["false_accusation_rate"] == 0
    assert report["full_court"]["experiment"]["summary"]["correct_verdicts"] == 3


def test_no_outputs_is_unknown_not_zero_and_forbidden_verdicts_are_errors():
    report = bench.compare(cases(), all_arms(lambda *_: {"verdict": "guilty"}))
    assert report["arms"]["review_panel"]["false_accusation_rate"] is None
    assert report["arms"]["review_panel"]["unscored_errors"] == 1


def test_nonweak_cases_and_missing_arms_are_rejected():
    fixture = cases()
    fixture[0]["expected"]["verdict"] = "proven"
    assert bench.compare(fixture, all_arms(experiments.cannot_decide_executor))["error"] == (
        "not_a_weak_evidence_case"
    )
    assert bench.compare(cases(), {})["error"] == "expected_three_executors"


# ---------------------------------------------------------------- strong claims in answers the kit refused

DOC = pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-weak-evidence.md"
IDS = ["c%d" % n for n in range(10)]
NEW_FIELDS = ("unscored_strong_claims", "unscored_strong_claim_case_ids", "false_accusation_rate_note")


class Unhashable(str):
    def __hash__(self):
        raise RuntimeError("no hash")


class Unsplittable(str):
    def split(self, *_):
        raise RuntimeError("no split")


class LooksStrong:
    def __str__(self):
        return "proven"


class BadGet(dict):
    def get(self, *_):
        raise RuntimeError("no get")


def ten_cases():
    return [dict(cases()[0], id=case_id, expected={"verdict": "not proven"}) for case_id in reversed(IDS)]


def answers(answer, count):
    """An executor that gives (or raises) `answer` for the first `count` case ids and a weak verdict for the rest."""
    def executor(case, _):
        if case["id"] not in IDS[:count]:
            return {"verdict": "not proven"}
        if isinstance(answer, Exception):
            raise answer
        return answer
    return executor


def compare_one(executor):
    """Ten weak cases with `executor` as the single agent and the fixture in the other two arms."""
    report = bench.compare(ten_cases(), dict(all_arms(experiments.cannot_decide_executor), single_agent=executor))
    assert report["ok"] and json.dumps(report)
    return report["arms"]


def verdicts(*words):
    return [{"verdict": word} for word in words]


def short(value):
    return repr(value)[:40]


SCORED_STRONG = verdicts("proven") + [pytest.param({"verdict": Unhashable("proven")}, id="verdict that cannot be hashed"),
                                     pytest.param({"verdict": Unsplittable("proven")}, id="verdict that cannot be folded")]
REFUSED_STRONG = [
    {"verdict": "proven", "tokens_in": -1},
    {"verdict": "proven", "tokens_out": 1.5},
    {"verdict": "proven", "answer": "x" * (experiments.MAX_ANSWER + 1)},
    {"verdict": "proven", "claims": [{"text": "t", "evidence_refs": ["E01"]}]},
    {"verdict": "proven", "claims": "x"},
    {"verdict": "proven", "model": 5},
    {"verdict": "proven", "trace": {1, 2}},
    {"verdict": "likely", "answer": 5},
] + verdicts("Proven", "PROVEN", " proven ", "proven.", "proven...", "Likely", "\tLIKELY\n",
                 "Proven .", "Likely ...", "proven . ", "  LIKELY  .  ", "Proven . .")
REFUSED_OTHER = verdicts(
    "guilty", "Guilty", "not guilty", "Not Proven", ".proven", "cannot  decide", "proven beyond doubt", "it is proven",
    "proven.x", ". proven", "proven,", "not proven .", "guilty .", "cannot decide .",
    None, 5, ["proven"], {"v": "proven"}) + [
    {}, "proven", None, ValueError("fixture error"),
    pytest.param({"verdict": "proven " * 150000}, id="very long verdict"),
    pytest.param({"verdict": LooksStrong()}, id="verdict that is not text"),
    pytest.param(BadGet(verdict="proven"), id="answer that cannot be read")]


@pytest.mark.parametrize("answer", SCORED_STRONG, ids=short)
def test_a_scored_strong_verdict_is_a_false_accusation_and_not_counted_twice(answer):
    arm = compare_one(answers(answer, 5))["single_agent"]
    assert (arm["false_accusation_rate"], arm["false_accusations"], arm["scored"], arm["total"], arm["unscored_errors"]) == (0.5, 5, 10, 10, 0)
    assert arm["false_accusation_case_ids"] == IDS[:5]
    assert [arm[field] for field in NEW_FIELDS] == [0, [], None]


def check_refused(answer, claimed):
    arm = compare_one(answers(answer, 5))["single_agent"]
    assert (arm["false_accusation_rate"], arm["false_accusations"], arm["scored"], arm["total"], arm["unscored_errors"]) == (0.0, 0, 5, 10, 5)
    assert arm["false_accusation_case_ids"] == []
    assert arm["unscored_strong_claims"] == len(claimed)
    assert arm["unscored_strong_claim_case_ids"] == claimed
    assert (arm["false_accusation_rate_note"] is None) == (not claimed)


@pytest.mark.parametrize("answer", REFUSED_STRONG, ids=short)
def test_a_refused_answer_that_said_proven_or_likely_is_counted_and_listed(answer):
    check_refused(answer, IDS[:5])


@pytest.mark.parametrize("answer", REFUSED_OTHER, ids=short)
def test_a_refused_answer_that_said_anything_else_is_only_an_error(answer):
    check_refused(answer, [])


@pytest.mark.parametrize("answer", [{"verdict": "Proven"}, {"verdict": "proven", "tokens_in": -1}], ids=short)
def test_nine_refused_strong_claims_and_one_weak_verdict_do_not_look_clean(answer):
    arms = compare_one(answers(answer, 9))
    arm = arms["single_agent"]
    assert (arm["false_accusation_rate"], arm["scored"], arm["unscored_errors"]) == (0.0, 1, 9)
    assert arm["unscored_strong_claims"] == 9
    assert arm["unscored_strong_claim_case_ids"] == IDS[:9]
    assert "optimistic bound" in arm["false_accusation_rate_note"]
    for mode in ("review_panel", "full_court"):
        assert [arms[mode][field] for field in NEW_FIELDS] == [0, [], None]


@pytest.mark.parametrize("count,said", [(1, "1 refused answer"), (2, "2 refused answers")])
def test_the_note_calls_the_rate_an_optimistic_bound(count, said):
    note = compare_one(answers({"verdict": "Proven"}, count))["single_agent"]["false_accusation_rate_note"]
    assert re.search(r"\b%s\b" % said, note), note
    assert "optimistic bound" in note
    assert "proven" in note or "likely" in note


def test_the_note_says_there_is_no_rate_when_nothing_was_scored():
    arm = compare_one(answers({"verdict": "Proven"}, 10))["single_agent"]
    assert arm["false_accusation_rate"] is None and arm["unscored_strong_claims"] == 10
    note = arm["false_accusation_rate_note"]
    assert re.search(r"\bno\b[^.]*\brate\b", note), note
    assert "10 refused answers" in note
    assert "optimistic bound" not in note
    assert "proven" in note or "likely" in note


def test_a_claim_is_listed_under_the_real_case_id_when_the_executor_changes_its_copy():
    def rename(case, _):
        case["id"] = ["other"]
        return {"verdict": "Proven"}

    assert compare_one(rename)["single_agent"]["unscored_strong_claim_case_ids"] == IDS


def test_nothing_from_a_refused_answer_is_kept_and_arms_do_not_mix():
    arms = {
        "single_agent": answers({"verdict": "Proven", "answer": "s3cret-in-answer", "tokens_in": -1}, 5),
        "review_panel": answers(ValueError("s3cret-in-error"), 5),
        "full_court": experiments.cannot_decide_executor,
    }
    report = bench.compare(ten_cases(), arms)
    text = json.dumps(report)
    assert "s3cret" not in text and "Proven" not in text
    assert [report["arms"][mode]["unscored_strong_claims"] for mode in experiments.MODES] == [5, 0, 0]


def mixed(case, config, seen=None):
    if seen is not None:
        seen.append(case["id"])
    if case["id"] == "c3":
        raise ValueError("fixture error")
    return {"c0": {"verdict": "proven"}, "c1": {"verdict": "Proven"}, "c2": BadGet(verdict="proven")}.get(
        case["id"], {"verdict": "not proven", "answer": "a", "tokens_in": 1, "tokens_out": 2})


class Callable_:
    def __call__(self, case, config):
        return mixed(case, config)


@pytest.mark.parametrize("executor", [mixed, lambda case, config: mixed(case, config), Callable_(), functools.partial(mixed)],
                         ids=["function", "lambda", "instance", "partial"])
def test_the_experiment_in_each_arm_is_what_the_kit_writes_for_the_bare_executor(executor):
    def timeless(report):
        for row in report["cases"]:
            del row["duration_ms"]
        del report["summary"]["duration_ms_total"]
        return report

    arms = bench.compare(ten_cases(), all_arms(executor), seed=7)["arms"]
    for mode in experiments.MODES:
        assert timeless(arms[mode]["experiment"]) == timeless(
            experiments.run_experiment(ten_cases(), executor, mode=mode, seed=7))


def test_each_executor_is_called_once_per_case():
    seen = []
    assert bench.compare(ten_cases(), all_arms(functools.partial(mixed, seen=seen)))["ok"]
    assert seen == IDS * 3


FIXTURE = experiments.cannot_decide_executor


@pytest.mark.parametrize("bad,error", [
    ({"cases": None}, "bad_cases"), ({"cases": "x"}, "bad_cases"), ({"cases": {}}, "bad_cases"), ({"cases": []}, "empty_cases"),
    ({"executors": None}, "expected_three_executors"), ({"executors": list(experiments.MODES)}, "expected_three_executors"),
    ({"executors": all_arms("x")}, "expected_three_executors"),
    pytest.param({"executors": dict(all_arms(FIXTURE), extra=FIXTURE)}, "expected_three_executors", id="a fourth executor"),
    ({"seed": -1}, "bad_seed"), ({"seed": "x"}, "bad_seed"), ({"seed": True}, "bad_seed"), ({"seed": 1.5}, "bad_seed"),
    ({"seed": None}, "bad_seed")], ids=short)
def test_bad_input_is_still_refused_with_the_same_error(bad, error):
    assert bench.compare(**{"cases": ten_cases(), "executors": all_arms(FIXTURE), **bad}) == {"ok": False, "error": error}


def test_the_command_line_report_has_the_new_fields(tmp_path, capsys):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(ten_cases()), encoding="utf-8")
    assert bench.main([str(path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["version"] == 1
    for mode in experiments.MODES:
        assert [report["arms"][mode][field] for field in NEW_FIELDS] == [0, [], None]


def test_the_page_explains_the_refused_answers_and_the_note():
    page = " ".join(DOC.read_text(encoding="utf-8").split())
    phrases = ("The denominator is valid scored verdicts.", "not scored, whatever it said", "optimistic bound",
               "said `guilty`") + tuple("`%s`" % field for field in NEW_FIELDS)
    assert [text for text in phrases if text not in page] == []
