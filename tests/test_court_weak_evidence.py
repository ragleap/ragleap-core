"""Weak evidence scores must expose overclaims and missing results."""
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
