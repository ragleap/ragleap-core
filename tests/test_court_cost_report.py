"""Cost measures over experiment reports (#2083 part 2). Every executor here is a fake: nothing below is a real saving."""
import copy

import pytest

from core.court import cost_report as cr, experiments as ex

CASES = ex.load_cases(ex.DEFAULT_CASES)["cases"]
BY_ID = {c["id"]: c for c in CASES}


def executor(tokens=1000, claims=2, cited=True, right=True, report_tokens=True, report_claims=True):
    def run(case_input, config):
        expected = BY_ID[case_input["id"]]["expected"]
        out = {"verdict": expected["verdict"] if right else "cannot decide", "answer": expected["answer"] if right else None}
        if report_tokens:
            out.update(tokens_in=tokens, tokens_out=tokens // 10)
        if report_claims:
            out["claims"] = [{"text": "claim %d" % i, "evidence_refs": ["E1"] if cited else []} for i in range(claims)]
        return out
    return run


def report(**kw):
    return ex.run_experiment(CASES, executor(**kw))


def test_measures_divide_by_what_was_verified():
    m = cr.measures(report())
    assert (m["cases"], m["scored"], m["errors"]) == (5, 5, 0)
    assert m["tokens"] == 5 * 1100 and m["supported_claims"] == 10 and m["unsupported_claims"] == 0
    assert (m["correct_verdicts"], m["correct_answers"]) == (5, 4)
    assert m["tokens_per_supported_claim"] == 550 and m["tokens_per_correct_verdict"] == 1100
    assert m["tokens_per_correct_answer"] == 1375 and m["cases_with_wrong_citations"] == 0


def test_a_claim_with_no_evidence_is_not_supported():
    m = cr.measures(report(cited=False))
    assert m["supported_claims"] == 0 and m["unsupported_claims"] == 10 and m["tokens_per_supported_claim"] is None


def test_a_citation_that_is_not_in_the_evidence_is_counted_apart():
    def odd(case_input, config):
        return {"verdict": "proven", "claims": [{"text": "x", "evidence_refs": ["E9"]}], "tokens_in": 1, "tokens_out": 1}
    m = cr.measures(ex.run_experiment(CASES, odd))
    assert m["cases_with_wrong_citations"] == 5 and m["supported_claims"] == 5


def test_missing_is_not_zero():
    m = cr.measures(report(report_tokens=False, report_claims=False))
    assert m["tokens"] is None and m["supported_claims"] is None and m["unsupported_claims"] is None
    assert m["tokens_per_supported_claim"] is None and m["tokens_per_correct_verdict"] is None
    partial = report()
    partial["cases"][0]["tokens_in"] = None
    assert cr.measures(partial)["tokens"] is None


def test_nothing_correct_means_no_cost_per_correct_item():
    m = cr.measures(report(right=False))
    assert m["correct_answers"] == 0 and m["tokens_per_correct_answer"] is None and m["correct_verdicts"] == 1


def test_errors_are_counted_and_left_out():
    def flaky(case_input, config):
        if case_input["id"] == "arithmetic-pencils":
            raise RuntimeError("private")
        return executor()(case_input, config)
    rep = ex.run_experiment(CASES, flaky)
    m = cr.measures(rep)
    assert (m["cases"], m["scored"], m["errors"], m["tokens"]) == (5, 4, 1, 4400)


def report_with_crash(case_id, **kw):
    def flaky(case_input, config):
        if case_input["id"] == case_id:
            raise RuntimeError("private")
        return executor(**kw)(case_input, config)
    return ex.run_experiment(CASES, flaky)


@pytest.mark.parametrize("crash_before", [False, True])
def test_a_crashed_case_is_not_a_saving_or_a_recovered_case_an_increase(crash_before):
    # The failed case previously had no supported claims or correct verdict/answer,
    # so the loss of its tokens alone was previously misclassified as a saving.
    clean = report(right=False, claims=0)
    crashed = report_with_crash("arithmetic-pencils", right=False, claims=0)
    before, after = (crashed, clean) if crash_before else (clean, crashed)
    out = cr.compare(before, after)
    assert out["verdict"] == "unmeasurable"
    assert out["deltas"] == {"tokens": None, "supported_claims": None,
                             "correct_verdicts": None, "correct_answers": None}
    assert out["lost"] == []
    assert out["unknown"] == ["supported_claims", "correct_verdicts", "correct_answers"]
    assert out["before"] == cr.measures(before) and out["after"] == cr.measures(after)


def test_equal_error_counts_with_different_scored_cases_are_unmeasurable():
    first, second = (c["id"] for c in CASES[:2])
    before = report_with_crash(first)
    after = report_with_crash(second)
    out = cr.compare(before, after)
    assert out["before"]["errors"] == out["after"]["errors"] == 1
    assert out["verdict"] == "unmeasurable" and out["deltas"]["tokens"] is None


def test_same_scored_cases_remain_comparable_even_with_errors():
    before = report_with_crash("arithmetic-pencils")
    after = report_with_crash("arithmetic-pencils", tokens=500)
    after["cases"].reverse()
    out = cr.compare(before, after)
    assert out["verdict"] == "saving" and out["deltas"]["tokens"] == -2200
    assert out["before"]["errors"] == out["after"]["errors"] == 1


def test_a_summary_edited_inside_a_saved_file_changes_nothing():
    rep = report()
    clean = cr.measures(rep)
    rep["summary"]["tokens_total"] = 1
    rep["summary"]["unsupported_claims"] = 99
    assert cr.measures(rep) == clean


def test_a_saving_with_the_same_coverage_is_a_saving():
    out = cr.compare(report(), report(tokens=500))
    assert out["verdict"] == "saving" and out["lost"] == [] and out["unknown"] == []
    assert out["deltas"] == {"tokens": -2750, "supported_claims": 0, "correct_verdicts": 0, "correct_answers": 0}


@pytest.mark.parametrize("after, lost", [
    (dict(tokens=500, claims=1), ["supported_claims"]),
    (dict(tokens=500, right=False), ["correct_verdicts", "correct_answers"]),
    (dict(tokens=500, cited=False), ["supported_claims"])])
def test_a_saving_that_lost_coverage_is_flagged(after, lost):
    out = cr.compare(report(), report(**after))
    assert out["verdict"] == "saving_with_loss" and out["lost"] == lost


def test_a_saving_whose_coverage_cannot_be_measured_is_not_called_a_saving():
    out = cr.compare(report(), report(tokens=500, report_claims=False))
    assert out["verdict"] == "saving_coverage_unknown" and out["unknown"] == ["supported_claims"] and out["lost"] == []


def test_more_tokens_for_more_coverage_is_still_a_cost_increase():
    assert cr.compare(report(claims=1), report(tokens=2000, claims=2))["verdict"] == "cost_increase"


def test_equal_tokens_and_unmeasurable_tokens():
    assert cr.compare(report(), report())["verdict"] == "no_change"
    assert cr.compare(report(), report(report_tokens=False))["verdict"] == "unmeasurable"


def test_only_reports_of_the_same_cases_are_compared():
    other = report()
    other["cases"] = other["cases"][:4]
    assert cr.compare(report(), other) == {"ok": False, "error": "case_mismatch"}
    changed = report()
    changed["cases"][0]["expected_verdict"] = "disproven"
    assert cr.compare(report(), changed)["error"] == "case_mismatch"


def mutate(**path):
    rep = report()
    for key, value in path.items():
        rep[key] = value
    return rep


@pytest.mark.parametrize("bad", [None, [], {}, mutate(ok=False), mutate(kind="x"), mutate(version=2), mutate(mode="x"),
                                 mutate(cases=[]), mutate(cases="x"), mutate(cases=[1])])
def test_a_report_of_the_wrong_shape_is_refused(bad):
    assert cr.measures(bad) == {"ok": False, "error": "bad_report"}
    assert cr.compare(report(), bad) == {"ok": False, "error": "bad_report", "side": "after"}
    assert cr.compare(bad, report())["side"] == "before"


@pytest.mark.parametrize("field, value", [("case_id", 5), ("status", "x"), ("expected_verdict", None), ("correct_verdict", 1),
                                          ("correct_answer", "yes"), ("tokens_in", -1), ("tokens_out", True),
                                          ("unsupported_claims", 99), ("claims", "x"), ("wrong_citations", 5)])
def test_a_bad_case_field_is_refused(field, value):
    rep = report()
    rep["cases"][0][field] = value
    assert cr.measures(rep)["error"] == "bad_report"


def test_claims_and_unsupported_must_both_be_there_or_both_missing():
    rep = report()
    rep["cases"][0]["unsupported_claims"] = None
    assert cr.measures(rep)["error"] == "bad_report"


def test_a_repeated_case_id_is_refused():
    rep = report()
    rep["cases"][1] = copy.deepcopy(rep["cases"][0])
    assert cr.measures(rep)["error"] == "bad_report"


def test_it_does_not_change_the_reports_it_reads():
    a, b = report(), report(tokens=500)
    before = copy.deepcopy((a, b))
    cr.compare(a, b)
    assert (a, b) == before


def test_too_many_cases_are_refused():
    rep = report()
    base = rep["cases"][0]
    rep["cases"] = [{**base, "case_id": "c%d" % i} for i in range(ex.MAX_CASES + 1)]
    assert cr.measures(rep)["error"] == "bad_report"
    rep["cases"] = rep["cases"][:ex.MAX_CASES]
    assert cr.measures(rep)["ok"]


def test_a_negative_count_of_unsupported_claims_is_refused():
    rep = report()
    rep["cases"][0]["unsupported_claims"] = -1
    assert cr.measures(rep)["error"] == "bad_report"


def test_when_every_case_failed_there_are_no_totals_at_all():
    def boom(case_input, config):
        raise RuntimeError
    m = cr.measures(ex.run_experiment(CASES, boom))
    assert (m["scored"], m["errors"]) == (0, 5)
    assert m["tokens"] is None and m["supported_claims"] is None and m["unsupported_claims"] is None


def test_tokens_in_without_tokens_out_is_not_a_total():
    rep = report()
    for case in rep["cases"]:
        case["tokens_out"] = None
    assert cr.measures(rep)["tokens"] is None


def test_the_side_named_in_a_refusal_is_the_first_bad_one():
    assert cr.compare(None, None)["side"] == "before"
