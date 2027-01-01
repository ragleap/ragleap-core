"""court_executor.make: the experiment kit drives the real run loop, with scripted models."""
import json

from core.court import court_executor, experiments, roles
from tests.test_court_roles import role_of, setup
from tests.test_court_run import PFX, clean  # noqa: F401  (clean removes the cases after each test)

CASE = {"id": "units", "title": PFX + "units", "question": "How many units were sold?",
        "evidence": [{"ref": "E1", "content": "Sales were 1200 units in 2020."}], "expected": {"verdict": "proven", "answer": "1200"}}


def built(value):
    replies = {"think": {"questions": []},
               "answer": {"text": "Sales were 1200 units.", "value": value, "evidence": ["E1"],
                          "quotes": [{"ref": "E1", "quote": "Sales were 1200 units"}]},
               "criticise": {"questions": []}, "relevance": {"answers": True}}
    return roles.build(*setup("one", "two"), lambda choice, messages: {"ok": True, "text": json.dumps(replies[role_of(messages)])})


def report(value, case=CASE, **options):
    got = experiments.run_experiment([case], court_executor.make(built(value), **options))
    assert got["ok"] is True, got
    return got["cases"][0]


def test_a_closed_run_is_scored_with_its_short_answer():
    row = report("1200")
    assert row["status"] == "scored" and row["verdict"] == "proven" and row["correct_answer"] is True, row


def test_a_value_contradicting_the_claim_is_not_reported_as_proven():
    row = report("1300", strict_value_binding=True)
    assert row["verdict"] == "cannot decide" and row["answer"] is None
    assert row["trace"] == {"abstention_causes": ["check_refused"]}


def test_default_short_value_is_unchecked_not_semantically_verified():
    row = report("1300")
    assert row["verdict"] == "proven" and row["answer"] == "1300"
    assert row["correct_answer"] is False


def test_a_bound_but_benchmark_wrong_value_is_still_scored():
    case = dict(CASE, expected={"verdict": "proven", "answer": "1300"})
    row = report("1200", case)
    assert row["verdict"] == "proven" and row["correct_answer"] is False


def test_no_short_answer_is_cannot_decide():
    for value in ("", "cannot decide", None):
        row = report(value)
        assert row["verdict"] == "cannot decide" and row["answer"] is None, value


def test_refs_that_the_ledger_cannot_keep_are_an_error():
    case = dict(CASE, evidence=[{"ref": "E7", "content": "Sales were 1200 units in 2020."}])
    assert report("1200", case)["error"] == "executor_error"


def test_missing_callbacks():
    assert court_executor.make({}) is None and court_executor.make(None) is None
    assert court_executor.make(built("1"), engine_check=1) is None


def test_a_long_rule_reaches_the_models_without_stopping_the_run():
    case = dict(CASE, rules_of_proof="Use only the evidence. " * 30)
    assert report("1200", case)["status"] == "scored"


def test_actual_open_run_records_no_evidence_claim_for_model_outage():
    from core.court import abstention_report

    calls = built("1200")
    calls["answer"] = lambda *args: {"missing": "a usable reply from a model"}
    got = experiments.run_experiment([CASE], court_executor.make(calls))
    assert got["cases"][0]["verdict"] == "cannot decide"
    assert got["cases"][0]["trace"] == {"abstention_causes": ["system_limit"]}
    assert abstention_report.measures(got)["cause_counts"]["evidence_missing"] == 0


def test_actual_check_refusal_is_kept_in_the_saved_trace():
    calls = built("1200")
    calls["relevance"] = lambda *args: False
    got = experiments.run_experiment([CASE], court_executor.make(calls))
    assert got["cases"][0]["verdict"] == "cannot decide"
    assert got["cases"][0]["trace"] == {"abstention_causes": ["check_refused"]}
