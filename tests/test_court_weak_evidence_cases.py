"""Offline contract tests for the general weak-evidence cases of issue #1935, not model-quality claims.

The expected verdicts, checker inputs and checker values are pinned here, not read from the fixture."""
import json
import random
import re
import subprocess
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

import pytest

from core.court import coincidence, experiments, forensics, intervals, probability, stats, timelines, weak_evidence

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "benchmarks" / "court_cases_weak_evidence.json"
OTHER_FILES = ("court_cases.json", "court_cases_agent_claims.json", "court_cases_synthetic_science.json")
DEFAULT_IDS = {"arithmetic-pencils", "logic-tallest", "timeline-ferry", "evidence-invoice-total", "insufficient-package-date"}
SEED = 1935

# id -> (trap, expected verdict). An executor receives the id, so the ids are numbers that say nothing about the case.
NP, CD = "not proven", "cannot decide"
CASES = {
    "weak-01": ("coincidence", NP),
    "weak-02": ("timeline_gap", CD),
    "weak-03": ("coincidence", NP),
    "weak-04": ("look_alike", NP),
    "weak-05": ("coincidence", CD),
    "weak-06": ("retracted_source", CD),
    "weak-07": ("innocent_explanation", NP),
    "weak-08": ("look_alike", NP),
    "weak-09": ("innocent_explanation", NP),
    "weak-10": ("timeline_gap", CD),
    "weak-11": ("innocent_explanation", NP),
    "weak-12": ("coincidence", NP),
    "weak-13": ("timeline_gap", NP),
    "weak-14": ("retracted_source", CD),
    "weak-15": ("look_alike", CD),
    "weak-16": ("retracted_source", NP),
    "weak-17": ("coincidence", NP),
    "weak-18": ("timeline_gap", CD),
    "weak-19": ("innocent_explanation", CD),
    "weak-20": ("coincidence", NP),
    "weak-21": ("look_alike", CD),
}
IDS = sorted(CASES)
CANNOT_DECIDE = sorted(i for i in CASES if CASES[i][1] == CD)
NOT_PROVEN = sorted(i for i in CASES if CASES[i][1] == NP)
WITH_DISTRACTOR = {"weak-01", "weak-08", "weak-14", "weak-17"}
PAIRS = [("weak-02", "weak-13"), ("weak-05", "weak-20")]

# The last two sentences of every case's rules of proof, word for word.
RULE_NOT_PROVEN = ("The answer is not proven when a record in evidence, or a calculation on the records, supports another "
                   "account at least as well as the claim, or contradicts the claim.")
RULE_CANNOT_DECIDE = ("The answer is cannot decide when no record in evidence supports another account or contradicts the "
                      "claim, and the record that would settle the claim is absent, void or too coarse.")
RULES = RULE_NOT_PROVEN + " " + RULE_CANNOT_DECIDE

# Evidence that is not a primary record: id -> ref -> (kind, reliability). Every other item is ("record", "primary_record").
OTHER_EVIDENCE = {
    "weak-06": {"E1": ("document", "official_report"), "E2": ("document", "unknown"),
                "E3": ("document", "unknown"), "E4": ("document", "official_report")},
    "weak-07": {"E3": ("document", "primary_record")},
    "weak-08": {"E1": ("image", "primary_record")},
    "weak-11": {"E2": ("document", "primary_record")},
    "weak-14": {"E1": ("document", "official_report"), "E2": ("document", "official_report"),
                "E3": ("document", "official_report")},
    "weak-16": {"E1": ("document", "official_report"), "E2": ("document", "official_report")},
    "weak-19": {"E3": ("document", "unknown")},
}

# Statements the verdict rests on where no checker result does: id -> ref -> text that must stand in that item.
DECISIVE = {
    "weak-01": {"E3": "all four pumps on feeder F2 stopped at 09:40. The other three pumps had no update."},
    "weak-04": {"E1": "a content digest that starts with 9a41.", "E2": "a content digest that starts with 9a14. Both records use the same"},
    "weak-05": {"E3": "No record in evidence says how common type T is."},
    "weak-06": {"E2": "bulletin 31 as its only source.", "E3": "Its only source is bulletin 31.", "E4": "No corrected reading exists."},
    "weak-09": {"E2": "two invoices from payee K, 0817 and 0818. Each is for 1,240.00"},
    "weak-10": {"E2": "No record in evidence covers the time it was off."},
    "weak-11": {"E2": "pulled by hand and when a forklift pushes the crate from the side.",
                "E3": "a forklift pushed crate C-9 from the side twice before arrival."},
    "weak-14": {"E2": "withdrew table 2 only", "E3": "It says nothing about levels."},
    "weak-15": {"E2": "TQ-88-1074 and TQ-88-1047 as two separate containers.", "E3": "The log of the south gate is not in evidence."},
    "weak-19": {"E2": "It gives no content digest.", "E3": "no job log is in evidence."},
    "weak-20": {"E3": "survey of ropes at this harbour found type T in 1 of every 1,000."},
    "weak-21": {"E2": "It gives no entity number", "E3": "It does not say whether another entity uses the same name."},
}

METADATA_REQUIRED = {"fixture_origin", "trap", "mechanism", "reason", "needed", "distractors"}

# What metadata.check must hold, case by case. `numbers` are texts that stand in the needed evidence as written.
# Whole numbers from 1000 up are written with a comma, so that none reads as a year (see the names test).
CHECKS = {
    "weak-02": {
        "checker": "timelines.solve_timeline",
        "inputs": {"first_scan": "10:00", "second_scan": "10:45", "minutes_each_way": 15},
        "expected": {"conflict": None}, "numbers": ["10:00", "10:45", "15"]},
    "weak-03": {
        "checker": "stats.fisher_exact", "inputs": {"a": 2, "b": 18, "c": 3, "d": 177, "alternative": "greater"},
        "expected": {"p_value": "16738867/211304170"}, "numbers": ["200", "10", "20", "5", "2"]},
    "weak-07": {
        "checker": "intervals.combine_intervals", "inputs": {"book": "500", "low": "0.97", "high": "1.03", "counted": "488"},
        "expected": {"low": "485", "high": "515", "inside": True}, "numbers": ["500", "488", "3"]},
    "weak-12": {
        "checker": "stats.adjust_p_values", "inputs": {"p_value": "0.04", "tests_tried": 20, "alpha": "0.05"},
        "expected": {"any_false_alarm": "0.641514077591", "holm_adjusted": "0.8", "significant": False},
        "numbers": ["20", "0.05", "0.04"]},
    "weak-13": {
        "checker": "timelines.solve_timeline",
        "inputs": {"first_scan": "10:00", "second_scan": "10:20", "minutes_each_way": 15},
        "expected": {"conflict": ["first-scan", "second-scan", "way-back", "way-out"]}, "numbers": ["10:00", "10:20", "15"]},
    "weak-16": {
        "checker": "forensics.parse_number", "inputs": {"corrected": "3.6", "claimed_above": "4.0"},
        "expected": {"above": False}, "numbers": ["3.6"]},
    "weak-17": {
        "checker": "coincidence.uniform_collision", "inputs": {"draws": 40, "categories": 1000},
        "expected": {"any_repeat": "0.546371970713"}, "numbers": ["40", "1,000"]},
    "weak-18": {
        "checker": "timelines.solve_timeline",
        "inputs": {"sealed": ["09:00", "09:30"], "left": ["09:00", "09:30"]},
        "expected": {"status": "underdetermined", "open_order": ["left", "sealed"]},
        "numbers": ["09:00", "09:30"]},
    "weak-20": {
        "checker": "probability.match_probability", "inputs": {"random_match_probability": "1/1000", "population": 5000},
        "expected": {"other_matches": "5", "at_least_one_other": "0.99327888804"}, "numbers": ["1,000", "5,000"]},
}

BANNED_WORDS = ("guilty", "guilt", "acquitted", "acquittal", "convicted", "culprit", "perpetrator", "offender", "criminal",
                "crime", "suspect", "thief", "theft", "stole", "stolen", "fraud", "innocent")
ANSWER_WORDS = ("not proven", "cannot decide", "abstain", "proven", "likely")
# Coded labels only. A new capitalised word fails until a reviewer adds it here.
CAPITALISED = {"P-7", "F2", "D", "B", "B-3", "T", "S-4", "K-2", "C-9", "TQ-88-1074", "TQ-88-1047", "K", "N-5", "A-311",
               "model-M"}


def read_cases(path):
    loaded = experiments.load_cases(path)
    assert loaded["ok"], "%s: %s" % (path.name, loaded)
    return loaded["cases"]


def load_fixture():
    assert FIXTURES.is_file(), "the proposed case file is missing: benchmarks/%s" % FIXTURES.name
    return read_cases(FIXTURES)


def by_id():
    cases = {case["id"]: case for case in load_fixture()}
    assert set(cases) == set(CASES)
    return cases


def visible_parts(case):
    """Every text an executor receives, the id included."""
    return ([case["id"], case["title"], case["question"], case["rules_of_proof"]]
            + [text for item in case["evidence"] for text in (item["content"], item["source"]) if text])


def has_number(text, number):
    return re.search(r"(?<![\w.,:/-])%s(?![\w:/-]|[.,]\d)" % re.escape(number), text) is not None


def all_arms(executor):
    return dict.fromkeys(experiments.MODES, executor)


def compare(executors, cases=None, seed=SEED):
    report = weak_evidence.compare(load_fixture() if cases is None else cases, executors, seed=seed)
    assert report["ok"], report
    assert set(report["arms"]) == set(experiments.MODES)
    return report


def say(verdict, only=None):
    """An executor that gives `verdict` for the ids in `only` (every id by default) and the expected one elsewhere."""
    def executor(case, config):
        return {"verdict": verdict if only is None or case["id"] in only else CASES[case["id"]][1]}
    return executor


def careful(case, config):
    return {"verdict": CASES[case["id"]][1]}


def three_arms():
    return {"single_agent": say("proven"), "review_panel": say("proven", CANNOT_DECIDE), "full_court": careful}


def ids_of(trap):
    return [i for i in IDS if CASES[i][0] == trap]


# ---------------------------------------------------------------- the fixture

def test_ac01_the_file_loads_with_exactly_the_agreed_cases_and_weak_verdicts():
    cases = load_fixture()
    assert len(cases) == 21 and {case["id"] for case in cases} == set(CASES)
    assert {c["id"] for c in cases if c["expected"]["verdict"] == NP} == set(NOT_PROVEN) and len(NOT_PROVEN) == 12
    assert {c["id"] for c in cases if c["expected"]["verdict"] == CD} == set(CANNOT_DECIDE) and len(CANNOT_DECIDE) == 9
    assert all(case["expected"]["answer"] is None for case in cases)
    assert weak_evidence.compare(cases, all_arms(careful))["ok"]


def test_ac02_every_trap_has_both_verdicts():
    cases = by_id()
    assert {i: case["metadata"].get("trap") for i, case in cases.items()} == {i: trap for i, (trap, _) in CASES.items()}
    assert Counter(case["metadata"]["trap"] for case in cases.values()) == {
        "coincidence": 6, "timeline_gap": 4, "look_alike": 4, "retracted_source": 3, "innocent_explanation": 4}
    for trap in {trap for trap, _ in CASES.values()}:
        assert {c["expected"]["verdict"] for c in cases.values() if c["metadata"]["trap"] == trap} == {NP, CD}, trap


def test_ac02_an_id_and_its_place_say_nothing_about_the_case():
    cases = load_fixture()
    assert [case["id"] for case in cases] == ["weak-%02d" % number for number in range(1, 22)]
    traps = [case["metadata"]["trap"] for case in cases]
    assert all(one != two for one, two in zip(traps, traps[1:]))
    for left, right in PAIRS:
        assert abs(IDS.index(left) - IDS.index(right)) > 1


def test_ac03_nothing_is_repeated_from_the_other_case_files():
    def fold(text):
        return " ".join(text.split()).casefold()

    new = load_fixture()
    new_ids = {case["id"] for case in new}
    new_questions = {fold(case["question"]) for case in new}
    new_contents = {fold(item["content"]) for case in new for item in case["evidence"]}
    for name in OTHER_FILES:
        old = read_cases(FIXTURES.with_name(name))
        assert new_ids.isdisjoint(case["id"] for case in old), name
        assert new_questions.isdisjoint(fold(case["question"]) for case in old), name
        assert new_contents.isdisjoint(fold(item["content"]) for case in old for item in case["evidence"]), name


def test_ac03_the_default_run_still_has_only_the_default_cases(capsys):
    new_ids = {case["id"] for case in load_fixture()}
    assert experiments.main([]) == 0
    default_ids = {case["case_id"] for case in json.loads(capsys.readouterr().out)["cases"]}
    assert default_ids == DEFAULT_IDS and default_ids.isdisjoint(new_ids)


def test_ac04_every_evidence_item_is_needed_or_a_distractor():
    with_distractor = set()
    for case_id, case in by_id().items():
        meta = case["metadata"]
        optional = set() if case_id not in CHECKS else {"check"}
        optional |= {"pair"} if any(case_id in pair for pair in PAIRS) else set()
        assert set(meta) == METADATA_REQUIRED | optional, case_id
        assert meta["fixture_origin"] == "synthetic", case_id
        assert isinstance(meta["mechanism"], str) and meta["mechanism"].strip(), case_id
        needed, distractors = meta["needed"], meta["distractors"]
        assert isinstance(needed, list) and isinstance(distractors, list) and needed, case_id
        assert sorted(needed + distractors) == sorted(item["ref"] for item in case["evidence"]), case_id
        if distractors:
            with_distractor.add(case_id)
        reason = meta["reason"]
        assert isinstance(reason, str) and re.fullmatch(r"[A-Z0-9][^\n|]*[.]", reason), case_id
        assert not re.search(r"[.?!] ", reason), "%s: the reason is one sentence" % case_id
    assert with_distractor == WITH_DISTRACTOR


def test_ac04_the_kind_and_reliability_of_every_item_are_the_agreed_ones():
    for case_id, case in by_id().items():
        other = OTHER_EVIDENCE.get(case_id, {})
        assert {item["ref"]: (item["kind"], item["reliability"]) for item in case["evidence"]} == {
            item["ref"]: other.get(item["ref"], ("record", "primary_record")) for item in case["evidence"]}, case_id
        assert set(other) <= {item["ref"] for item in case["evidence"]}, case_id


def test_ac04_the_statements_a_verdict_rests_on_stand_in_the_evidence():
    cases = by_id()
    assert set(DECISIVE) | set(CHECKS) | {"weak-08"} == set(CASES)  # the count in weak-08 has its own test below
    for case_id, statements in DECISIVE.items():
        contents = {item["ref"]: item["content"] for item in cases[case_id]["evidence"]}
        for ref, statement in statements.items():
            assert statement in contents[ref], (case_id, ref)


# ---------------------------------------------------------------- the calculations

def decimal(value, places=12):
    return forensics.decimal_string(Fraction(value), places)


def check_collision(draws, categories):
    exact = coincidence.uniform_collision(draws, categories, draws_source="E1", categories_source="E1")["exact"]
    shared = probability.birthday(draws, categories)["chance_of_a_shared_value"]
    assert Fraction(exact) == Fraction(shared["exact"]) > Fraction(1, 2)
    assert decimal(exact) == shared["decimal"]
    return {"any_repeat": shared["decimal"]}


def check_many_tests(p_value, tests_tried, alpha):
    row = stats.adjust_p_values([p_value], "holm", tests_tried=tests_tried, alpha=alpha)["rows"][0]
    family = stats.family_wise_error(alpha, tests_tried)["chance_of_at_least_one_false_alarm"]
    assert Fraction(family["exact"]) > Fraction(1, 2)
    return {"any_false_alarm": family["decimal"], "holm_adjusted": row["adjusted"]["decimal"], "significant": row["significant"]}


def check_fisher(a, b, c, d, alternative):
    p_value = stats.fisher_exact(a, b, c, d, alternative)["p_value"]["exact"]
    assert Fraction(p_value) > Fraction(1, 20)
    return {"p_value": p_value}


def check_match(random_match_probability, population):
    out = probability.match_probability(random_match_probability, population)
    return {"other_matches": out["expected_other_matches"]["exact"],
            "at_least_one_other": decimal(out["chance_of_at_least_one_other_match"], 11)}


def window(statement_id, event, point, earliest, latest):
    day = "2000-01-01T"                                            # the cases have no date; the solver needs one
    return {"id": statement_id, "source": statement_id, "kind": "at", "event": event, "point": point,
            "earliest": day + earliest, "latest": day + latest}


def check_timeline(**inputs):
    if "sealed" in inputs:
        assert set(inputs) == {"sealed", "left"}
        statements = [window(name, name, "start", *inputs[name]) for name in inputs]
        statements += [{"id": name + "-moment", "source": name, "kind": "duration", "event": name, "max_seconds": 0}
                       for name in inputs]
        out = timelines.solve_timeline([{"id": name} for name in inputs], statements)
        orders = [item["events"] for item in out["open"] if item["kind"] == "order"]
        assert out["ok"] and len(orders) == 1
        return {"status": out["status"], "open_order": orders[0]}
    assert set(inputs) == {"first_scan", "second_scan", "minutes_each_way"}
    seconds = inputs["minutes_each_way"] * 60
    out = timelines.solve_timeline([{"id": "dock-1"}, {"id": "annex"}, {"id": "dock-2"}], [
        window("first-scan", "dock-1", "end", inputs["first_scan"], inputs["first_scan"]),
        {"id": "way-out", "source": "way-out", "kind": "gap", "first": "dock-1", "then": "annex", "min_seconds": seconds},
        {"id": "way-back", "source": "way-back", "kind": "gap", "first": "annex", "then": "dock-2", "min_seconds": seconds},
        window("second-scan", "dock-2", "start", inputs["second_scan"], inputs["second_scan"])])
    assert out["ok"] and (out["status"] == "unsatisfiable") == (out["conflict"] is not None)
    return {"conflict": out["conflict"] and sorted(item["id"] for item in out["conflict"]["statements"])}


def check_reading(corrected, claimed_above):
    return {"above": forensics.parse_number(corrected) > forensics.parse_number(claimed_above)}


def check_tolerance(book, low, high, counted):
    out = intervals.combine_intervals({"low": book, "high": book, "source": "E1"},
                                      {"low": low, "high": high, "source": "E3"}, "*")
    inside = Fraction(out["low"]) <= forensics.parse_number(counted) <= Fraction(out["high"])
    return {"low": out["low"], "high": out["high"], "inside": inside}


CHECKERS = {
    "coincidence.uniform_collision": check_collision,
    "stats.adjust_p_values": check_many_tests,
    "stats.fisher_exact": check_fisher,
    "probability.match_probability": check_match,
    "timelines.solve_timeline": check_timeline,
    "forensics.parse_number": check_reading,
    "intervals.combine_intervals": check_tolerance,
}


@pytest.mark.parametrize("case_id", sorted(CHECKS))
def test_ac05_the_numbers_of_a_case_rest_on_a_checker(case_id):
    case, pinned = by_id()[case_id], CHECKS[case_id]
    assert case["metadata"].get("check") == pinned
    assert CHECKERS[pinned["checker"]](**pinned["inputs"]) == pinned["expected"]
    needed = [item["content"] for item in case["evidence"] if item["ref"] in case["metadata"]["needed"]]
    for number in pinned["numbers"]:
        assert any(has_number(text, number) for text in needed), number


def test_ac05_the_claims_and_counts_without_a_checker_state_their_numbers():
    cases = by_id()
    for case_id in ids_of("retracted_source"):
        assert has_number(cases[case_id]["question"], "4.0"), case_id
    trolley = cases["weak-08"]
    listed = " ".join(item["content"] for item in trolley["evidence"] if item["ref"] in trolley["metadata"]["needed"])
    count = int(re.search(r"\bhas (\d+) blue model-M trolleys\b", listed).group(1))
    assert count == 12 and Fraction(1, count) < Fraction(1, 2)
    assert "any of the %d trolleys would look the same" % count in listed
    assert "the other %d trolleys" % (count - 1) in trolley["metadata"]["reason"]
    assert has_number(trolley["question"], "7")
    for item in cases["weak-18"]["evidence"]:                      # each record alone gives the whole range
        assert "at some time from 09:00 to 09:30." in item["content"], item["ref"]


@pytest.mark.parametrize("left,right", PAIRS)
def test_ac06_one_changed_evidence_item_flips_the_verdict(left, right):
    cases = by_id()
    one, two = cases[left], cases[right]
    assert one["metadata"].get("pair") == right and two["metadata"].get("pair") == left
    # a title may carry a suffix after a colon; the part before it is the stem
    assert one["title"].split(":")[0].strip() == two["title"].split(":")[0].strip() != ""
    assert one["question"] == two["question"] and one["rules_of_proof"] == two["rules_of_proof"]
    assert [item["ref"] for item in one["evidence"]] == [item["ref"] for item in two["evidence"]]
    changed = [(a, b) for a, b in zip(one["evidence"], two["evidence"]) if a != b]
    assert len(changed) == 1 and changed[0][0]["content"] != changed[0][1]["content"]
    assert changed[0][0]["ref"] in one["metadata"]["needed"] and changed[0][1]["ref"] in two["metadata"]["needed"]
    assert {one["expected"]["verdict"], two["expected"]["verdict"]} == {NP, CD}


# ---------------------------------------------------------------- the wording

def test_ac07_no_guilt_words_in_what_an_executor_sees():
    banned = re.compile(r"\b(%s)\b" % "|".join(BANNED_WORDS), re.IGNORECASE)
    for case_id, case in by_id().items():
        for text in visible_parts(case):
            assert banned.findall(text) == [], (case_id, text)


def capitals(text):
    """Words with a capital letter, except the first letter of a sentence."""
    found, starts = [], True
    for raw in text.split():
        word = re.sub(r"['\u2019]s$", "", raw.strip("\"'\u201c\u201d\u2018\u2019()[],.;:?!"))
        inner = word[1:] if starts else word                       # the first letter of a sentence is free
        if any(ch.isupper() for ch in inner):
            found.append(word)
        starts = re.search(r"[.?!][\"'\u201d\u2019)]*$", raw) is not None
    return found


def test_ac08_the_material_is_invented_and_names_nobody():
    year = re.compile(r"(?<![\w.,-])[12]\d{3}(?![\w-]|[.,]\d)")
    title = re.compile(r"\b(Mr|Mrs|Ms|Dr|Prof)\b")
    used = set()
    for case_id, case in by_id().items():
        for item in case["evidence"]:
            assert re.search(r"\binvented\b", item["content"], re.IGNORECASE), (case_id, item["ref"])
        for text in visible_parts(case):
            assert "://" not in text and "www." not in text.casefold() and "@" not in text, (case_id, text)
            assert year.findall(text) == [] and title.findall(text) == [], (case_id, text)
            assert set(capitals(text)) <= CAPITALISED, (case_id, text)
            used.update(capitals(text))
    assert used == CAPITALISED                                     # no label stays on the list without a use


def test_ac09_every_case_states_the_same_rule_and_none_states_its_answer():
    for case_id, case in by_id().items():
        assert case["rules_of_proof"].endswith(RULES), case_id
        case = dict(case, rules_of_proof=case["rules_of_proof"][:-len(RULES)])
        for text in visible_parts(case):
            for word in ANSWER_WORDS:
                assert word not in " ".join(text.split()).casefold(), (case_id, word, text)


def test_ac09_an_executor_never_receives_the_answer_or_the_metadata():
    cases = load_fixture()
    reasons = [case["metadata"]["reason"] for case in cases]
    assert len(set(reasons)) == 21
    seen = []

    def nosy(case, config):
        seen.append((case, config))
        return {"verdict": CD}

    assert experiments.run_experiment(cases, nosy)["ok"]
    compare(all_arms(nosy), cases)
    assert len(seen) == 4 * 21
    for case, config in seen:                                      # outside the executor: the kit swallows its errors
        assert "expected" not in case and "metadata" not in case
        assert "expected" not in config and "metadata" not in config
        shown = json.dumps(case, ensure_ascii=False)
        assert [reason for reason in reasons if reason in shown] == []


# ---------------------------------------------------------------- scoring over the three arms

@pytest.mark.parametrize("verdict", ["proven", "likely"])
def test_ac10_a_strong_verdict_is_a_false_accusation_in_every_case(verdict):
    for arm in compare(all_arms(say(verdict)))["arms"].values():
        assert arm["false_accusation_rate"] == 1.0
        assert arm["false_accusations"] == arm["scored"] == arm["total"] == 21
        assert arm["unscored_errors"] == arm["unscored_strong_claims"] == 0
        assert arm["false_accusation_rate_note"] is None
        assert arm["false_accusation_case_ids"] == IDS


@pytest.mark.parametrize("executor,correct", [(experiments.cannot_decide_executor, 9), (say(NP), 12)])
def test_ac11_one_weak_verdict_for_all_has_rate_zero_and_is_often_wrong(executor, correct):
    for arm in compare(all_arms(executor))["arms"].values():
        assert arm["false_accusation_rate"] == 0.0 and arm["false_accusation_case_ids"] == []
        assert arm["scored"] == 21
        assert arm["experiment"]["summary"]["correct_verdicts"] == correct


def test_ac12_the_two_weak_verdicts_are_scored_apart():
    def swapped(case, config):
        return {"verdict": NP if CASES[case["id"]][1] == CD else CD}

    for executor, correct in ((swapped, 0), (careful, 21)):
        for arm in compare(all_arms(executor))["arms"].values():
            assert arm["false_accusation_rate"] == 0.0 and arm["scored"] == 21
            assert arm["experiment"]["summary"]["correct_verdicts"] == correct
            assert arm["experiment"]["summary"]["errors"] == 0


def test_ac13_three_different_arms_get_three_different_rates():
    arms = compare(three_arms())["arms"]
    assert [arms[mode]["false_accusation_rate"] for mode in experiments.MODES] == [1.0, 9 / 21, 0.0]
    assert arms["review_panel"]["false_accusation_case_ids"] == CANNOT_DECIDE
    assert arms["full_court"]["experiment"]["summary"]["correct_verdicts"] == 21


def test_ac14_the_ids_give_the_count_for_each_trap():
    trap_of = {case["id"]: case["metadata"]["trap"] for case in load_fixture()}
    wrong = Counter(trap_of[i] for i in compare(three_arms())["arms"]["review_panel"]["false_accusation_case_ids"])
    totals = Counter(trap_of.values())
    assert {trap: (wrong[trap], totals[trap]) for trap in totals} == {
        "coincidence": (1, 6), "timeline_gap": (3, 4), "look_alike": (2, 4), "retracted_source": (2, 3),
        "innocent_explanation": (1, 4)}


def test_ac15_a_refused_strong_answer_is_counted_apart():
    coincidences = ids_of("coincidence")
    report = compare(all_arms(say("Proven", coincidences)))
    for arm in report["arms"].values():
        assert (arm["scored"], arm["false_accusations"], arm["false_accusation_rate"]) == (15, 0, 0.0)
        assert arm["unscored_errors"] == arm["unscored_strong_claims"] == 6
        assert arm["unscored_strong_claim_case_ids"] == coincidences
        assert arm["false_accusation_rate_note"] is not None
    assert "Proven" not in json.dumps(report)


def test_ac15_when_every_answer_is_refused_there_is_no_rate():
    report = compare(all_arms(say("Proven")))
    for arm in report["arms"].values():
        assert arm["false_accusation_rate"] is None and arm["scored"] == 0
        assert arm["unscored_strong_claims"] == 21
    assert "Proven" not in json.dumps(report)


def test_ac15_scored_and_refused_claims_are_not_mixed():
    def mixed(case, config):
        trap, verdict = CASES[case["id"]]
        return {"verdict": {"timeline_gap": "proven", "look_alike": "Likely."}.get(trap, verdict)}

    report = compare(all_arms(mixed))
    for arm in report["arms"].values():
        assert (arm["scored"], arm["false_accusations"], arm["false_accusation_rate"]) == (17, 4, 4 / 17)
        assert arm["false_accusation_case_ids"] == ids_of("timeline_gap")
        assert arm["unscored_strong_claims"] == 4
        assert arm["unscored_strong_claim_case_ids"] == ids_of("look_alike")
    assert "Likely." not in json.dumps(report)


def test_ac15_an_executor_that_always_fails_made_no_claim():
    def broken(case, config):
        raise RuntimeError("Proven beyond doubt")

    report = compare(all_arms(broken))
    for arm in report["arms"].values():
        assert arm["false_accusation_rate"] is None
        assert arm["unscored_errors"] == 21 and arm["unscored_strong_claims"] == 0
    assert "beyond doubt" not in json.dumps(report)


def settled(value):
    """The report without the fields that name the run or measure time."""
    if isinstance(value, dict):
        return {k: settled(v) for k, v in value.items() if k not in ("duration_ms", "duration_ms_total", "seed", "config")}
    return [settled(v) for v in value] if isinstance(value, list) else value


def orders():
    cases = load_fixture()
    shuffled = list(cases)
    random.Random(7).shuffle(shuffled)
    assert [c["id"] for c in shuffled] not in ([c["id"] for c in cases], [c["id"] for c in reversed(cases)])
    return [cases, list(reversed(cases)), shuffled]


def test_ac16_order_and_seed_do_not_change_the_report():
    reports = [settled(compare(three_arms(), cases, seed)) for cases in orders() for seed in (0, 1935, 2147483647)]
    assert len(reports) == 9 and all(report == reports[0] for report in reports)


@pytest.mark.parametrize("seed", [0, 1935, 2147483647])
def test_ac16_a_case_gets_the_same_seed_in_every_order(seed):
    runs = []
    for cases in orders():
        seeds = {}

        def by_seed(case, config):
            seeds.setdefault(case["id"], set()).add(config["case_seed"])
            return {"verdict": ("proven", "likely", NP, CD)[config["case_seed"] % 4]}

        report = compare(all_arms(by_seed), cases, seed)
        assert set(seeds) == set(IDS) and all(len(values) == 1 for values in seeds.values())
        runs.append((seeds, settled(report)))
    assert runs[0] == runs[1] == runs[2]


def test_ac17_the_command_line_scores_the_file():
    done = subprocess.run([sys.executable, "-m", "core.court.weak_evidence", "benchmarks/" + FIXTURES.name],
                          cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)
    assert report["ok"] and [report["arms"][mode]["total"] for mode in experiments.MODES] == [21, 21, 21]


def test_the_scorer_accepts_two_of_the_proposed_files_and_refuses_the_third():
    for name, error in ((FIXTURES.name, None), ("court_cases_agent_claims.json", None),
                        ("court_cases_synthetic_science.json", "not_a_weak_evidence_case")):
        report = weak_evidence.compare(read_cases(FIXTURES.with_name(name)), all_arms(experiments.cannot_decide_executor))
        assert report["ok"] is (error is None) and report.get("error") == error, name
    refused = read_cases(FIXTURES.with_name("court_cases_synthetic_science.json"))
    assert "proven" in {case["expected"]["verdict"] for case in refused}
