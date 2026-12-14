"""AI court C6: the experiment kit validates known-answer cases, plays them through a passed-in executor
without leaking the expected answer, and scores verdicts, answers, claims, citations and tokens honestly
(missing stays missing). All executors here are test doubles; no model is called."""
import copy
import json
import pathlib
import random

import pytest

from core.court import experiments as x
from core.court import tokens as t

ROOT = pathlib.Path(__file__).resolve().parent.parent


def make_case(case_id="case-a", answer="Ana", verdict="proven", evidence=None, **more):
    case = {
        "id": case_id,
        "title": "A case",
        "question": "Who is tallest?",
        "evidence": evidence if evidence is not None else [{"content": "Ana is taller than Ben."}, {"content": "Ben is taller than Cleo."}],
        "expected": {"verdict": verdict, **({"answer": answer} if answer is not None else {})},
    }
    case.update(more)
    return case


def scripted(outputs):
    """An executor answering from a {case_id: output-or-exception} script, remembering what it was shown."""
    def run(case_input, config):
        run.seen.append((copy.deepcopy(case_input), copy.deepcopy(config)))
        out = outputs[case_input["id"]]
        if isinstance(out, Exception):
            raise out
        return out
    run.seen = []
    return run


def semantic(report):
    """A report without its measured durations: the part a repeat run must reproduce exactly."""
    out = copy.deepcopy(report)
    out["summary"].pop("duration_ms_total")
    for case in out["cases"]:
        case.pop("duration_ms")
    return out


# ---------------------------------------------------------------- case validation

def test_a_valid_case_is_normalised_and_the_callers_dict_is_not_changed():
    case = make_case(evidence=[{"content": "One."}, {"ref": "E3", "content": "Three.", "kind": "record"}])
    before = copy.deepcopy(case)
    checked = x.validate_case(case)
    assert checked["ok"]
    normalised = checked["case"]
    assert [e["ref"] for e in normalised["evidence"]] == ["E1", "E3"]     # the missing ref takes the first free number
    assert normalised["evidence"][0]["kind"] == "document" and normalised["evidence"][0]["reliability"] == "unknown"
    assert normalised["token_budget"] == 0 and normalised["rules_of_proof"] == "" and normalised["metadata"] == {}
    assert case == before


@pytest.mark.parametrize("case_id", ["", "Bad Id", "has space", "-leading", "a" * 65, "é", 12, None])
def test_case_ids_must_be_stable_slugs(case_id):
    assert x.validate_case(make_case(case_id))["error"] == "bad_case_id"


@pytest.mark.parametrize("case,error", [
    ({"title": "T", "question": "Q", "expected": {"verdict": "proven"}}, "bad_case_id"),
    (make_case(title="   "), "bad_case_text"),
    (make_case(question=""), "bad_case_text"),
    (make_case(rules_of_proof=12), "bad_case_text"),
    (make_case(token_budget=True), "bad_budget"),
    (make_case(token_budget=-1), "bad_budget"),
    (make_case(surprise=1), "unexpected_field"),
    (make_case(expected=None), "bad_expected"),
    (make_case(expected={"verdict": "guilty"}), "bad_expected_verdict"),
    (make_case(expected={"verdict": "proven", "answer": "  "}), "bad_expected_answer"),
    (make_case(expected={"verdict": "proven", "answer": 84}), "bad_expected_answer"),
    (make_case(expected={"verdict": "proven", "hint": "Ana"}), "bad_expected"),
    (make_case(evidence=[{"content": ""}]), "bad_evidence"),
    (make_case(evidence=[{"content": "x", "kind": "smell"}]), "bad_evidence"),
    (make_case(evidence=[{"content": "x", "reliability": "sure"}]), "bad_evidence"),
    (make_case(evidence=[{"content": "x", "ref": "E0"}]), "bad_evidence_ref"),
    (make_case(evidence=[{"content": "x", "ref": "E01"}]), "bad_evidence_ref"),
    (make_case(evidence=[{"content": "x", "ref": "E\u00b2"}]), "bad_evidence_ref"),   # superscript two: isdigit() but not int()-able, and not ASCII
    (make_case(evidence=[{"content": "x", "ref": "E\u0663"}]), "bad_evidence_ref"),   # Arabic-Indic digit three
    (make_case(evidence=[{"content": "x", "ref": "E\uff11"}]), "bad_evidence_ref"),   # fullwidth digit one
    (make_case(evidence=[{"ref": "E1", "content": "x"}, {"ref": "E1", "content": "y"}]), "bad_evidence_ref"),
    (make_case(evidence=[{"content": "same"}, {"content": "same"}]), "duplicate_evidence"),
    (make_case(metadata={"when": object()}), "bad_metadata"),
])
def test_invalid_cases_are_refused_with_a_code(case, error):
    assert x.validate_case(case)["error"] == error
    assert x.validate_case("not a case")["error"] == "bad_case"


def test_a_case_set_must_not_be_empty_or_repeat_an_id():
    assert x.validate_cases([])["error"] == "empty_cases"
    assert x.validate_cases("cases")["error"] == "bad_cases"
    dup = x.validate_cases([make_case("same"), make_case("same")])
    assert dup["error"] == "duplicate_case_id" and dup["id"] == "same" and dup["index"] == 1
    bad = x.validate_cases([make_case("fine"), make_case("bad id")])
    assert bad["error"] == "bad_case_id" and bad["index"] == 1


def test_hostile_shapes_are_refused_not_raised_on():
    case = make_case()
    case[7] = "surprise"
    assert x.validate_case(case)["error"] == "unexpected_field"
    assert x.load_cases(123)["error"] == "bad_file"
    assert x.load_cases(None)["error"] == "bad_file"


def test_the_bundled_cases_load_and_cover_the_promised_kinds():
    loaded = x.load_cases(ROOT / "benchmarks" / "court_cases.json")
    assert loaded["ok"]
    by_id = {c["id"]: c for c in loaded["cases"]}
    assert set(by_id) == {"arithmetic-pencils", "logic-tallest", "timeline-ferry", "evidence-invoice-total", "insufficient-package-date"}
    assert {c["expected"]["verdict"] for c in loaded["cases"]} == {"proven", "cannot decide"}
    assert [c["expected"]["answer"] for c in loaded["cases"]] == ["84", "Ana", "after", "E2", None]
    # that an answer may be a name in the evidence is fine: what matters is that "expected" as a whole
    # never reaches the executor, which test_cases_run_in_id_order_and_the_expected_answer_never_reaches_the_executor checks.


def test_load_cases_reports_a_missing_file_and_bad_json(tmp_path):
    assert x.load_cases(tmp_path / "nope.json")["error"] == "bad_file"
    broken = tmp_path / "broken.json"
    broken.write_text("{no", encoding="utf-8")
    assert x.load_cases(broken)["error"] == "bad_json"
    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps([make_case()]), encoding="utf-8")
    assert x.load_cases(bare)["ok"]


# ---------------------------------------------------------------- running and scoring

def test_cases_run_in_id_order_and_the_expected_answer_never_reaches_the_executor():
    case = make_case("b-case", answer="zebra-42")
    executor = scripted({"a-case": {"verdict": "cannot decide"}, "b-case": {"verdict": "proven", "answer": "zebra-42"}})
    report = x.run_experiment([case, make_case("a-case", answer=None, verdict="cannot decide")], executor)
    assert report["ok"] and [c["case_id"] for c in report["cases"]] == ["a-case", "b-case"]
    shown = {c["id"]: c for c, _ in executor.seen}
    assert "expected" not in shown["b-case"] and "zebra-42" not in json.dumps(shown["b-case"])
    assert shown["b-case"]["evidence"] == x.validate_case(case)["case"]["evidence"]


def test_an_executor_mutating_its_input_changes_nothing():
    case = make_case()
    def evil(case_input, config):
        case_input["evidence"].append({"ref": "E9", "content": "planted", "kind": "document", "source": "", "reliability": "unknown"})
        case_input["question"] = "tampered"
        config["seed"] = 999
        return {"verdict": "proven", "answer": "Ana"}
    cases = [copy.deepcopy(case)]
    first = x.run_experiment(cases, evil, seed=5)
    second = x.run_experiment(cases, evil, seed=5)
    assert cases == [case] and first["cases"][0]["correct_verdict"] and semantic(first) == semantic(second)


def test_verdict_and_answer_scoring_folds_case_and_spacing_and_reads_numbers_exactly():
    executor = scripted({
        "case-a": {"verdict": "proven", "answer": "  ANA "},
        "case-b": {"verdict": "likely", "answer": "84.0"},
        "case-c": {"verdict": "proven", "answer": "1,000"},
    })
    report = x.run_experiment([make_case("case-a"), make_case("case-b", answer="84"), make_case("case-c", answer="1000")], executor)
    verdicts = {c["case_id"]: c for c in report["cases"]}
    assert verdicts["case-a"]["correct_verdict"] and verdicts["case-a"]["correct_answer"]
    assert not verdicts["case-b"]["correct_verdict"] and verdicts["case-b"]["correct_answer"]   # likely is not proven, 84.0 is 84
    assert verdicts["case-c"]["correct_answer"]                                                  # 1,000 is 1000
    assert report["summary"]["verdict_accuracy"] == 2 / 3 and report["summary"]["answer_accuracy"] == 1.0


def test_a_missing_answer_is_wrong_not_an_error_and_no_expected_answer_is_not_scored():
    executor = scripted({
        "case-a": {"verdict": "proven"},
        "case-b": {"verdict": "cannot decide", "answer": "anything"},
    })
    report = x.run_experiment([make_case("case-a"), make_case("case-b", answer=None, verdict="cannot decide")], executor)
    by_id = {c["case_id"]: c for c in report["cases"]}
    assert by_id["case-a"]["status"] == "scored" and by_id["case-a"]["correct_answer"] is False
    assert by_id["case-b"]["correct_answer"] is None
    assert report["summary"]["answer_total"] == 1 and report["summary"]["answer_accuracy"] == 0.0


def test_one_executor_failure_is_an_error_and_never_stops_the_run():
    executor = scripted({
        "case-a": RuntimeError("hidden detail"),
        "case-b": {"verdict": "proven", "answer": "Ana"},
    })
    report = x.run_experiment([make_case("case-a"), make_case("case-b")], executor)
    by_id = {c["case_id"]: c for c in report["cases"]}
    assert by_id["case-a"]["status"] == "error" and by_id["case-a"]["error"] == "executor_error" and by_id["case-a"]["correct_verdict"] is None
    assert "hidden detail" not in json.dumps(report)
    assert report["summary"] == {**report["summary"], "total": 2, "scored": 1, "errors": 1, "verdict_accuracy": 1.0}


@pytest.mark.parametrize("output", [
    "just text",
    {"answer": "Ana"},
    {"verdict": "guilty", "answer": "Ana"},
    {"verdict": "proven", "answer": 84},
    {"verdict": "proven", "claims": [{"text": "x", "evidence_refs": "E1"}]},
    {"verdict": "proven", "claims": [{"evidence_refs": ["E1"]}]},
    {"verdict": "proven", "tokens_in": -1},
    {"verdict": "proven", "tokens_out": 1.5},
    {"verdict": "proven", "trace": {"blob": object()}},
])
def test_an_answer_outside_the_contract_is_an_error_not_a_score(output):
    report = x.run_experiment([make_case()], scripted({"case-a": output}))
    result = report["cases"][0]
    assert result["status"] == "error" and result["error"] == "bad_executor_response"
    assert report["summary"]["scored"] == 0 and report["summary"]["verdict_accuracy"] is None


def test_unsupported_claims_and_wrong_citations_are_counted_from_what_was_reported():
    executor = scripted({"case-a": {"verdict": "proven", "answer": "Ana [E1] [E9]", "claims": [
        {"text": "Ana is tallest.", "evidence_refs": ["E1", "E2"]},
        {"text": "The moon helped.", "evidence_refs": []},
        {"text": "An invented source.", "evidence_refs": ["E9"]},
    ]}})
    report = x.run_experiment([make_case()], executor)
    result = report["cases"][0]
    assert result["unsupported_claims"] == 1 and result["wrong_citations"] == ["E9"]
    assert report["summary"]["unsupported_claims"] == 1 and report["summary"]["wrong_citations"] == 1


def test_unreported_claims_and_tokens_stay_missing_never_zero():
    quiet = scripted({"case-a": {"verdict": "proven", "answer": "Ana"}})
    loud = scripted({"case-b": {"verdict": "proven", "answer": "Ana", "claims": [], "tokens_in": 10, "tokens_out": 5}})
    report = x.run_experiment([make_case("case-a"), make_case("case-b")], lambda i, c: (quiet if i["id"] == "case-a" else loud)(i, c))
    summary = report["summary"]
    assert summary["claims_reported_cases"] == 1
    assert summary["unsupported_claims"] is None and summary["wrong_citations"] is None
    assert summary["tokens_in_total"] is None and summary["tokens_total"] is None and summary["tokens_reported_cases"] == 1


def test_reported_tokens_add_up():
    executor = scripted({
        "case-a": {"verdict": "proven", "answer": "Ana", "claims": [], "tokens_in": 10, "tokens_out": 5},
        "case-b": {"verdict": "proven", "answer": "Ana", "claims": [], "tokens_in": 7, "tokens_out": 3},
    })
    summary = x.run_experiment([make_case("case-a"), make_case("case-b")], executor)["summary"]
    assert summary["tokens_in_total"] == 17 and summary["tokens_out_total"] == 8 and summary["tokens_total"] == 25
    assert summary["unsupported_claims"] == 0 and summary["wrong_citations"] == 0     # reported empty is really zero


def test_the_run_configuration_is_recorded_and_cannot_be_overridden_by_config():
    executor = scripted({"case-a": {"verdict": "proven", "answer": "Ana", "model": "m1", "provider": "p1"}})
    report = x.run_experiment([make_case()], executor, mode="review_panel", seed=7,
                              config={"mode": "full_court", "seed": 1, "model": "m1", "provider": "p1", "prompt_version": "v3"})
    assert report["config"]["mode"] == "review_panel" and report["config"]["seed"] == 7
    assert report["config"]["model"] == "m1" and report["config"]["prompt_version"] == "v3"
    assert report["executor"]["name"] == "run"
    assert report["cases"][0]["model"] == "m1" and report["cases"][0]["provider"] == "p1"
    json.dumps(report)                                                              # the whole report is machine-readable


def test_bad_run_arguments_are_refused():
    ok = scripted({"case-a": {"verdict": "proven", "answer": "Ana"}})
    assert x.run_experiment([], ok)["error"] == "empty_cases"
    assert x.run_experiment([make_case()], ok, mode="panel")["error"] == "bad_mode"
    assert x.run_experiment([make_case()], ok, seed=True)["error"] == "bad_seed"
    assert x.run_experiment([make_case()], ok, seed=-1)["error"] == "bad_seed"
    assert x.run_experiment([make_case()], "not callable")["error"] == "bad_executor"
    assert x.run_experiment([make_case()], ok, config={"x": object()})["error"] == "bad_config"


# ---------------------------------------------------------------- reproducibility and comparison

def test_the_same_seed_reproduces_the_same_answers_whatever_the_global_random_state():
    def seeded(case_input, config):
        pick = random.Random(config["case_seed"]).choice(["proven", "cannot decide"])
        return {"verdict": pick, "answer": "Ana", "trace": [{"case_seed": config["case_seed"]}]}
    random.seed(111)
    first = x.run_experiment([make_case("case-a"), make_case("case-b")], seeded, seed=1838)
    random.seed(222)
    second = x.run_experiment([make_case("case-b"), make_case("case-a")], seeded, seed=1838)
    assert semantic(first) == semantic(second)
    seeds = [c["trace"][0]["case_seed"] for c in first["cases"]]
    assert seeds[0] != seeds[1]                                                     # each case has its own derived seed
    other = x.run_experiment([make_case("case-a")], seeded, seed=1839)
    assert other["cases"][0]["trace"][0]["case_seed"] != seeds[0]


def test_unicode_refs_and_answers_are_refused_or_scored_never_raised_on():
    for ref in ("E\u00b2", "E\u0663", "E\uff11"):
        assert x.validate_case(make_case(evidence=[{"ref": ref, "content": "x"}]))["error"] == "bad_evidence_ref"
    bad_claims = scripted({"case-a": {"verdict": "proven", "answer": "Ana", "claims": [{"text": "t", "evidence_refs": ["E\u00b2"]}]}})
    result = x.run_experiment([make_case()], bad_claims)["cases"][0]
    assert result["status"] == "error" and result["error"] == "bad_executor_response"
    odd_answer = scripted({"case-a": {"verdict": "proven", "answer": "\u00b2"}})
    result = x.run_experiment([make_case(answer="84")], odd_answer)["cases"][0]
    assert result["status"] == "scored" and result["correct_answer"] is False


def test_benchmark_metadata_never_reaches_the_executor():
    case = make_case(metadata={"expected_answer": "Ana", "dataset_note": "benchmark-only"})
    executor = scripted({"case-a": {"verdict": "proven", "answer": "Ana"}})
    x.run_experiment([case], executor)
    shown = executor.seen[0][0]
    assert "metadata" not in shown and "benchmark-only" not in json.dumps(shown)


def test_the_fixture_executor_is_honest_about_scoring_nothing_but_cannot_decide():
    bundled = x.load_cases(ROOT / "benchmarks" / "court_cases.json")["cases"]
    report = x.run_experiment(bundled, x.cannot_decide_executor, seed=1838)
    summary = report["summary"]
    assert summary["verdict_accuracy"] == 0.2 and summary["answer_accuracy"] == 0.0      # 1 of 5 verdicts, 0 of 4 answers
    assert summary["tokens_total"] is None and summary["unsupported_claims"] == 0        # no tokens reported; claims reported empty
    assert all(c["trace"] == [{"step": "fixture_executor", "reason": "no model configured"}] for c in report["cases"])


def test_each_mode_is_one_run_experiment_call_with_the_same_cases_and_seed():
    # Comparing modes is the caller's loop over run_experiment (one mode per call) until C4/C7 give the
    # labels real executors; the recorded mode/seed are what make the two reports comparable.
    single = scripted({"case-a": {"verdict": "proven", "answer": "Ana", "model": "small"}})
    full = scripted({"case-a": {"verdict": "proven", "answer": "Ben", "model": "panel"}})
    first = x.run_experiment([make_case()], single, mode="single_agent", seed=3)
    second = x.run_experiment([make_case()], full, mode="full_court", seed=3)
    assert (first["mode"], first["seed"], first["summary"]["answer_accuracy"]) == ("single_agent", 3, 1.0)
    assert (second["mode"], second["seed"], second["summary"]["answer_accuracy"]) == ("full_court", 3, 0.0)
    assert x.run_experiment([make_case()], single, mode="panel")["error"] == "bad_mode"


def test_the_cli_runs_the_bundled_cases_and_refuses_a_missing_file(tmp_path):
    out = tmp_path / "report.json"
    assert x.main([str(ROOT / "benchmarks" / "court_cases.json"), "--seed", "1838", "--output", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["total"] == 5 and report["config"]["seed"] == 1838
    assert x.main([str(tmp_path / "missing.json")]) == 2
    assert x.main(["--output", str(out)]) == 0                                          # the default path finds the bundled cases


def test_the_module_reuses_the_courts_verdicts_and_is_plain_code():
    assert x.VERDICTS == t.VERDICTS == ("proven", "likely", "not proven", "cannot decide")
    src = (ROOT / "core" / "court" / "experiments.py").read_text(encoding="utf-8")
    for banned in ("import requests", "urllib", "subprocess", "ev" + "al(", "ex" + "ec("):   # built in pieces so this test file itself stays clean for the plugin scanner
        assert banned not in src, banned
