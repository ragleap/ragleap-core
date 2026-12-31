"""The run loop on a real database, with scripted agents. It tests that the parts connect, not how well anyone thinks."""
import uuid

import pytest

from core import document_store
from core.court import ledger as L
from core.court import prooflog as G
from core.court import crossexam, rods
from core.court import packages as work
from core.court import run as R

PFX = "pytest-courtrun-"


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        conn = document_store._connect()
        try:
            conn.cursor().execute("DELETE FROM court_cases WHERE title LIKE %s", (PFX + "%",))
            conn.commit()
        finally:
            conn.close()
    wipe()
    yield
    wipe()


def new_case():
    cid = L.create_case(PFX + str(uuid.uuid4())[:8], "What happened to sales?")["case"]["id"]
    assert L.add_evidence(cid, "Sales were 1200 units in 2020.")["ref"] == "E1"
    return cid


def run_case(*args, **kwargs):
    # Plumbing-only tests use a scripted trusted checker. Real relevance is tested separately.
    kwargs.setdefault("relevance", lambda *_: True)
    if kwargs.get("bench") and isinstance(kwargs["bench"], list):
        kwargs.setdefault("bench_families", ["fixture%d" % i for i in range(len(kwargs["bench"]))])
    return R.run_case(*args, **kwargs)


def think(problem, evidence, feedback):
    return [{"id": "units", "question": "How many units were sold?"}]


def good(question, evidence, reasons):
    return {"text": "Sales were 1200 units.", "evidence": ["E1"], "quotes": [{"ref": "E1", "quote": "Sales were 1200 units"}]}


def test_a_problem_becomes_a_checked_claim_and_closes():
    cid = new_case()
    got = run_case(cid, "What happened to sales?", think, good)
    assert got == {"ok": True, "state": "closed", "claims": ["C1"], "open": [], "rounds": 2}
    assert G.verify(cid)["ok"] is True


def test_a_refused_answer_comes_back_with_the_reason_and_is_corrected():
    seen = []

    def answer(question, evidence, reasons):
        seen.append(reasons)
        return good(question, evidence, reasons) if reasons else dict(good(question, evidence, reasons), text="Sales were 9999 units.")

    got = run_case(new_case(), "What happened to sales?", think, answer)
    assert got["state"] == "closed" and seen == [[], ["unverified_number"]]


def test_the_thinker_adds_a_question_after_a_gap_and_the_run_names_what_is_missing():
    def grow(problem, evidence, feedback):
        return think(problem, evidence, feedback) + ([{"id": "why", "question": "Why did sales change?"}] if feedback else [])

    def answer(question, evidence, reasons):
        return {"missing": "a report that gives a cause"}

    got = run_case(new_case(), "What happened to sales?", grow, answer, rounds=10)
    assert got["state"] == "cannot decide" and got["claims"] == [] and got["rounds"] < 10
    assert [(o["id"], o["why"]) for o in got["open"]] == [(q, ["missing: a report that gives a cause"]) for q in ("units", "why")]


def test_a_false_quote_is_never_admitted():
    def answer(question, evidence, reasons):
        return dict(good(question, evidence, reasons), quotes=[{"ref": "E1", "quote": "Sales doubled"}])

    got = run_case(new_case(), "What happened to sales?", think, answer)
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["quote_not_found"]


def test_a_claim_without_a_quote_does_not_close():
    got = run_case(new_case(), "What happened to sales?", think, lambda *a: {"text": "Sales were 1200 units.", "evidence": ["E1"]})
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["no_locator"]


def test_broken_agents_and_bad_requests_never_raise():
    cid = new_case()

    def broken(*a):
        raise RuntimeError("x")

    for t, a in ((broken, good), (think, broken), (lambda *x: "no", good), (lambda *x: [1, {"id": []}], good)):
        assert run_case(cid, "p", t, a)["state"] == "cannot decide"
    for bad in (("", think, good, 3), ("p", None, good, 3), ("p", think, good, 0), ("p", think, good, 11), ("p", think, good, True)):
        assert run_case(cid, *bad) == {"ok": False, "error": "bad_request"}
    assert run_case("nope", "p", think, good)["ok"] is False


def test_the_number_of_questions_is_limited():
    many = lambda *a: [{"id": "q%d" % i, "question": "?"} for i in range(50)]
    got = run_case(new_case(), "p", many, lambda *a: None, rounds=2)
    assert len(got["open"]) == R.MAX_QUESTIONS


def test_one_open_question_keeps_the_whole_run_open():
    seen = []

    def two(problem, evidence, feedback):
        seen.append(sorted(feedback))
        return think(problem, evidence, feedback) + [{"id": "why", "question": "Why?"}]

    def answer(question, evidence, reasons):
        if question == "Why?":
            return None
        return good(question, evidence, reasons) if reasons else {"missing": "more time"}

    got = run_case(new_case(), "p", two, answer)
    assert got["state"] == "cannot decide" and got["claims"] == ["C1"] and [o["id"] for o in got["open"]] == ["why"]
    assert seen == [[], ["units", "why"], ["why"]]


def test_a_log_that_cannot_be_written_stops_the_run(monkeypatch):
    monkeypatch.setattr(G, "log_gate_result", lambda *a: {"ok": False, "error": "database_error"})
    assert run_case(new_case(), "p", think, good) == {"ok": False, "error": "database_error"}


def team_registry():
    return {"version": 1, "checkers": {"source_check": {"level": "B"}}, "packs": {}, "generic": "helper", "limits": {},
            "templates": {"helper": {"name": "Helper", "role": "specialist", "fields": ["general"], "checkers": ["source_check"],
                                     "accept": "source_check", "expected": "a cited answer", "token_cap": 2000, "level": "B"}}}


def two_questions(problem, evidence, feedback):
    return [{"id": "units", "question": "How many units were sold?"}, {"id": "year", "question": "In which year?"}]


def log_of(cid, kind):
    return [r for r in G.read(cid, limit=1000)["records"] if r["kind"] == kind]


def test_with_a_registry_each_question_gets_an_agent_that_passed_the_rods():
    cid = new_case()
    got = run_case(cid, "p", two_questions, good, registry=team_registry())
    assert got["state"] == "closed" and len(got["claims"]) == 2
    names = [r["payload"]["agent"] for r in log_of(cid, "spawn")]
    assert names == ["units.helper", "year.helper"]
    assert [r["payload"]["done"] for r in log_of(cid, "note") if "done" in r["payload"]][:2] == names
    assert rods.live_state(G.read(cid, limit=1000)["records"])["ok"] is True
    assert [c["agent"] for c in L.list_claims(cid)["claims"]] == names


def test_a_refused_agent_does_no_work_and_the_refusal_is_logged():
    asked = []
    cid = new_case()
    tight = rods.limits(max_total=1)["limits"]
    got = run_case(cid, "p", two_questions, lambda q, e, r: asked.append(q) or good(q, e, r), registry=team_registry(), limits=tight)
    assert got["state"] == "cannot decide" and asked == ["How many units were sold?"]
    assert got["open"][0]["id"] == "year" and got["open"][0]["why"][0].startswith("refused: ")
    assert log_of(cid, "refusal")


def test_a_retry_uses_the_same_agent():
    cid = new_case()

    def answer(question, evidence, reasons):
        return good(question, evidence, reasons) if reasons else {"missing": "a second look"}

    assert run_case(cid, "p", think, answer, registry=team_registry())["state"] == "closed"
    assert len(log_of(cid, "spawn")) == 1


def test_no_plan_and_a_bad_registry():
    got = run_case(new_case(), "p", think, good, registry=team_registry(), tokens=1)
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["no_plan: over_budget"]
    assert run_case(new_case(), "p", think, good, registry={})["ok"] is False


def why(claim, evidence):
    return [{"ask": "how", "text": "How was this figure found?"}]


SUM = {"calculation": {"expression": "600 * 2", "claimed": "1200"}}


@pytest.mark.parametrize("registry", [None, team_registry()])
def test_an_answered_question_lets_the_run_close(registry):
    cid = new_case()
    got = run_case(cid, "p", think, good, registry=registry, criticise=why, defend=lambda *a: dict(SUM))
    assert got["state"] == "closed"
    state = crossexam.state(G.read(cid, limit=1000)["records"])
    assert state["closed"] and [q["status"] for q in state["questions"]] == ["answered"]


@pytest.mark.parametrize("reply", [None, {}, {"calculation": {"expression": "600 * 2", "claimed": "9"}},
                                   {"admission": {"type": "assumption", "text": "We assume it."}}])
def test_a_question_without_a_good_answer_keeps_the_run_open(reply):
    got = run_case(new_case(), "p", think, good, criticise=why, defend=lambda *a: reply)
    assert got["state"] == "cannot decide" and got["open"][0]["id"] == "C1"


def test_a_critic_with_nothing_to_ask_and_a_broken_critic():
    assert run_case(new_case(), "p", think, good, criticise=lambda *a: [], defend=lambda *a: None)["state"] == "closed"
    got = run_case(new_case(), "p", think, good, criticise=lambda *a: 1 / 0, defend=lambda *a: None)
    assert got == {"ok": False, "error": "critic_failed"}
    assert run_case(new_case(), "p", think, good, criticise=why) == {"ok": False, "error": "bad_request"}


LADDER = {"version": 1, "strategies": [{"id": "reframe", "name": "reframe", "changes": ["question"], "cost": "cheap",
                                        "fits": ["no_gain", "failed_checks"]}]}


def stuck_answer(question, evidence, reasons):
    if "strategy: reframe" in reasons:
        return good(question, evidence, reasons)
    return dict(good(question, evidence, reasons), text="Sales were 9999 units.")


def test_a_stuck_run_picks_a_strategy_by_itself_and_gets_out():
    cid = new_case()
    got = run_case(cid, "p", think, stuck_answer, rounds=8, registry=team_registry(), ladder=LADDER, registered={})
    assert got["state"] == "closed" and got["strategies"] == ["reframe"]
    assert [r["payload"]["strategy"] for r in log_of(cid, "note") if r["payload"].get("ladder") == "chosen"] == ["reframe"]


def test_without_a_ladder_the_same_run_stays_open():
    got = run_case(new_case(), "p", think, stuck_answer, rounds=8, registry=team_registry())
    assert got["state"] == "cannot decide" and "strategies" not in got


def test_an_exhausted_ladder_ends_the_run():
    bad = lambda q, e, r: dict(good(q, e, r), text="Sales were 9999 units.")
    got = run_case(new_case(), "p", think, bad, rounds=10, registry=team_registry(), ladder=LADDER, registered={})
    assert got["state"] == "cannot decide" and got["strategies"] == ["reframe"] and got["rounds"] < 10


def test_a_ladder_needs_a_registry():
    assert run_case(new_case(), "p", think, good, ladder=LADDER) == {"ok": False, "error": "ladder_needs_registry"}
    assert run_case(new_case(), "p", think, good, registry=team_registry(), ladder={})["ok"] is False


IDEA = {'kind': 'explanation', 'text': 'text of text', 'test': 'text of test', 'refuted_if': 'text of refuted_if'}


def cannot(question, evidence, reasons):
    return {"missing": "a cause"}


def test_a_run_that_cannot_decide_keeps_new_ideas_as_hypotheses_only():
    cid = new_case()
    got = run_case(cid, "p", think, cannot, imagine=lambda *a: [dict(IDEA)], report=True)
    assert got["state"] == "cannot decide" and got["claims"] == [] and got["hypotheses"] == [dict(IDEA, status="hypothesis")]
    assert [r["payload"]["item"]["status"] for r in log_of(cid, "note") if r["payload"].get("run") == "hypothesis"] == ["hypothesis"]
    assert isinstance(got["report"], str) and "What happened to sales?" in got["report"]


def test_a_closed_run_asks_for_no_hypotheses_and_bad_ones_are_refused():
    got = run_case(new_case(), "p", think, good, imagine=lambda *a: 1 / 0)
    assert got["state"] == "closed" and "hypotheses" not in got and "report" not in got
    got = run_case(new_case(), "p", think, cannot, imagine=lambda *a: [{"kind": "x"}])
    assert got["hypotheses"] == [] and got["hypotheses_refused"]
    for bad in ({"imagine": 1}, {"report": 1}):
        assert run_case(new_case(), "p", think, good, **bad) == {"ok": False, "error": "bad_request"}


def judges(*words):
    return [lambda problem, claims, word=word: word for word in words]


def test_a_bench_majority_records_a_verdict_on_a_closed_run():
    cid = new_case()
    got = run_case(cid, "p", think, good, bench=judges("likely", "likely", "likely"), report=True)
    assert got["state"] == "closed" and got["verdict"] == "likely", got
    assert log_of(cid, "verdict") and G.verify(cid)["ok"] is True


@pytest.mark.parametrize("words", [("proven", "likely", "cannot decide"), ("certainly", "certainly", "likely"), (None, None, None)])
def test_no_agreement_means_cannot_decide(words):
    cid = new_case()
    got = run_case(cid, "p", think, good, bench=judges(*words))
    assert got["verdict"] == "cannot decide" and not [r for r in log_of(cid, "verdict") if r["payload"].get("verdict") == "proven"]


def test_judges_are_not_asked_about_an_open_run_and_a_small_bench_is_refused():
    asked = []
    got = run_case(new_case(), "p", think, cannot, bench=[lambda *a: asked.append(1)] * 3)
    assert got["verdict"] == "cannot decide" and asked == []
    for bad in (judges("likely", "likely"), "x", [1, 2, 3], judges(*["likely"] * 10)):
        assert run_case(new_case(), "p", think, good, bench=bad) == {"ok": False, "error": "bad_request"}


def package_states(cid):
    got = work.state(G.read(cid, limit=1000)["records"], G.verify(cid), case_tokens=60_000)
    assert got["ok"] is True, got
    return {k: v["status"] for k, v in got["packages"].items()}


def test_each_question_is_a_work_package_that_ends():
    cid = new_case()
    got = run_case(cid, "p", two_questions, good, registry=team_registry(), packages=True)
    assert got["state"] == "closed", got
    assert package_states(cid) == {"units": "result", "year": "result"}


def test_a_package_with_no_checked_claim_ends_with_why():
    cid = new_case()
    got = run_case(cid, "p", think, cannot, registry=team_registry(), packages=True)
    assert got["state"] == "cannot decide" and package_states(cid) == {"units": "no_result"}


def test_the_same_question_twice_is_one_package_and_one_piece_of_work():
    asked = []

    def twice(problem, evidence, feedback):
        return [{"id": "units", "question": "How many?"}, {"id": "again", "question": "How many?"}]

    got = run_case(new_case(), "p", twice, lambda q, e, r: asked.append(q) or good(q, e, r), registry=team_registry(), packages=True)
    assert got["state"] == "cannot decide" and len(asked) == 1, got
    assert [o["why"][0].startswith("package: ") for o in got["open"]] == [True]
    assert run_case(new_case(), "p", think, good, packages=True) == {"ok": False, "error": "bad_request"}


@pytest.mark.parametrize("ask, state", [("why", "cannot decide"), ("how much", "closed")])
def test_a_sum_answers_only_a_question_about_the_sum(ask, state):
    critic = lambda *a: [{"ask": ask, "text": "Explain this figure."}]
    got = run_case(new_case(), "p", think, good, criticise=critic, defend=lambda *a: dict(SUM))
    assert got["state"] == state, got


def test_answered_claims_are_questioned_while_another_question_is_open_and_the_report_says_what_is_missing():
    asked, seen = [], []

    def answer(question, evidence, reasons):
        return good(question, evidence, reasons) if question.startswith("How") else {"missing": "a cause"}

    got = run_case(new_case(), "p", two_questions, answer, criticise=lambda c, e: asked.append(c) or [], defend=lambda *a: None,
                     report=True)
    assert got["state"] == "cannot decide" and asked == ["Sales were 1200 units."] and "_asked" not in got
    assert "In which year?: missing: a cause" in got["report"]


def test_judges_see_the_question_that_each_claim_answers():
    seen = []
    got = run_case(new_case(), "p", think, good, bench=[(lambda p, claims: seen.append(claims[0]["question"]) or "likely") for _ in range(3)])
    assert got["verdict"] == "likely" and seen == ["How many units were sold?"] * 3 and "_asked" not in got


def test_a_true_claim_that_does_not_answer_is_sent_back():
    seen = []

    def answer(question, evidence, reasons):
        seen.append(reasons)
        return good(question, evidence, reasons)

    cid = new_case()
    got = run_case(cid, "p", think, answer, fits=lambda q, c, e: len(seen) > 1)
    assert got["state"] == "closed" and seen == [[], ["does_not_answer"]]
    assert [r for r in log_of(cid, "note") if r["payload"].get("run") == "does_not_answer"]


@pytest.mark.parametrize("fits", [lambda *a: False, lambda *a: "yes", lambda *a: 1, lambda *a: 1 / 0])
def test_only_an_exact_true_lets_a_claim_in(fits):
    got = run_case(new_case(), "p", think, good, fits=fits)
    assert got["state"] == "cannot decide" and got["claims"] == [] and got["open"][0]["why"] == ["does_not_answer"]
    assert run_case(new_case(), "p", think, good, fits=1) == {"ok": False, "error": "bad_request"}


def test_an_open_claim_names_its_question_and_nothing_private_leaks():
    got = run_case(new_case(), "p", think, good, criticise=why, defend=lambda *a: None, bench=judges("likely", "likely", "likely"))
    assert got["state"] == "cannot decide" and "_asked" not in got
    critic = lambda *a: [{"ask": "why", "text": "Why?"}]
    got = run_case(new_case(), "p", think, good, criticise=critic, defend=lambda *a: None, bench=judges("likely", "likely", "likely"))
    assert got["open"][0]["question"] == "How many units were sold?" and set(got) == {"ok", "state", "claims", "open", "rounds", "verdict"}


def test_a_claim_with_an_open_critic_question_is_open_while_another_question_is_open_too():
    def answer(question, evidence, reasons):
        return good(question, evidence, reasons) if question.startswith("How") else {"missing": "a cause"}

    got = run_case(new_case(), "p", two_questions, answer, criticise=why, defend=lambda *a: None, report=True)
    assert [(o["id"], o["why"][0]) for o in got["open"]] == [("year", "missing: a cause"), ("C1", "critic_question_open")], got
    assert got["open"][1]["question"] == "How many units were sold?" and "claim C1: critic_question_open" in got["report"]
    fine = run_case(new_case(), "p", two_questions, answer, criticise=why, defend=lambda *a: dict(SUM))
    assert [o["id"] for o in fine["open"]] == ["year"]


@pytest.mark.parametrize("line, state", [(1, "closed"), (2, "cannot decide"), (0, "cannot decide"), ("1", "cannot decide")])
def test_a_why_question_can_be_answered_by_citing_a_line_that_exists(line, state):
    seen = []

    def relevance(stage, question, candidate, evidence):
        if stage == "defense":
            seen.append(candidate["cited_line"])
        return True

    critic = lambda *a: [{"ask": "why", "text": "Why is this so?"}]
    reply = lambda *a: {"citation": {"evidence": "E1", "locator": {"kind": "text", "line": line}}}
    got = run_case(new_case(), "p", think, good, criticise=critic, defend=reply, relevance=relevance)
    assert got["state"] == state, got
    assert seen == ["Sales were 1200 units in 2020." if line == 1 else ""]


@pytest.mark.parametrize("registry", [None, team_registry()])
def test_with_final_the_problem_itself_must_be_answered(registry):
    asked = []

    def answer(question, evidence, reasons):
        asked.append(question)
        return good(question, evidence, reasons) if question.startswith("How") else {"missing": "a cause"}

    got = run_case(new_case(), "Why did sales change?", think, answer, registry=registry, packages=registry is not None, final=True)
    assert got["state"] == "cannot decide" and asked[:2] == ["How many units were sold?", "Why did sales change?"]
    assert [o["id"] for o in got["open"]] == ["final"]


def test_final_adds_nothing_when_the_thinker_already_asked_the_problem():
    got = run_case(new_case(), "How many units were sold?", think, good, final=True)
    assert got["state"] == "closed" and got["claims"] == ["C1"]
    assert run_case(new_case(), "p", think, good, final=1) == {"ok": False, "error": "bad_request"}


def sum_answer(expression, text="Sales were {c1} units."):
    return lambda q, e, r: dict(good(q, e, r), text=text, calculations=[{"expression": expression}])


def test_the_code_works_out_a_sum_that_the_agent_only_wrote_down():
    cid = new_case()
    got = run_case(cid, "p", think, sum_answer("(30 * 50 + 10 * 90) / (30 + 10)"))
    assert got["state"] == "closed", got
    assert L.list_claims(cid)["claims"][0]["text"] == "Sales were 60 units."


@pytest.mark.parametrize("expression, text, why", [
    ("1200", "Sales were {c1} units.", "bad_calculation"), ("1 / 0", "{c1}", "bad_calculation"), ("open(1, 2)", "{c1}", "bad_calculation"),
    ("600 * 2", "Sales were {c2} units.", "unfilled_result")])
def test_a_sum_that_cannot_be_worked_out_is_sent_back(expression, text, why):
    got = run_case(new_case(), "p", think, sum_answer(expression, text))
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == [why], got


def valued(value):
    return lambda q, e, r: dict(good(q, e, r), value=value)


@pytest.mark.parametrize("mine, other, state", [("1200", "1,200", "closed"), ("1200", "1200.0", "closed"), ("Yes.", "yes", "cannot decide"),
                                                ("1200", "900", "cannot decide"), ("yes", "cannot decide", "cannot decide"),
                                                ("cannot decide", "cannot decide", "cannot decide"), (None, "1200", "cannot decide"),
                                                ("1200", None, "cannot decide")])
def test_a_run_closes_only_when_a_second_agent_reaches_the_same_value(mine, other, state):
    seen = []

    def second(problem, evidence):
        seen.append((problem, len(evidence)))
        return other

    got = run_case(new_case(), "How many units were sold?", think, valued(mine), final=True, second=second)
    assert got["state"] == state, got
    if mine in ("Yes.", "yes"):
        # An implicit yes for a numeric claim cannot reach the second agent.
        assert got["open"][0]["why"] == ["value_claim_mismatch"]
        assert seen == []
    else:
        assert seen == [("How many units were sold?", 1)]


def test_the_second_agent_needs_final_and_a_broken_one_keeps_the_run_open():
    for extra in ({}, {"final": True, "second": 1}):
        kwargs = dict({"second": lambda p, e: "1"}, **extra)
        assert run_case(new_case(), "p", think, good, **kwargs) == {"ok": False, "error": "bad_request"}
    got = run_case(new_case(), "How many units were sold?", think, valued("1200"), final=True, second=lambda *a: 1 / 0, report=True)
    assert got["state"] == "cannot decide" and "second agent" in got["report"]


def test_nonmaterial_critic_question_does_not_block_a_checked_claim():
    cid, defended, reviewed = new_case(), [], []
    proposals = [
        {"ask": "why", "text": "Why was the product named that?"},
        {"ask": "why", "text": "Why is 1200 the sales figure?", "evidence_ref": "E1"},
    ]

    def materiality(question, claim, proposal, evidence):
        reviewed.append((question, claim["ref"], proposal["text"], evidence[0]["ref"]))
        return proposal["text"] == proposals[1]["text"]

    def defense(question, *_):
        defended.append(question)
        return {"citation": {"evidence": "E1", "locator": {"kind": "text", "line": 1}}}

    got = run_case(cid, "How many units were sold?", think, good, criticise=lambda *_: proposals,
                   defend=defense, critic_materiality=materiality)
    assert got["state"] == "closed"
    assert defended == [proposals[1]["text"]]
    assert reviewed == [("How many units were sold?", "C1", p["text"], "E1") for p in proposals]
    state = crossexam.state(G.read(cid, limit=1000)["records"])
    assert [q["status"] for q in state["questions"]] == ["answered"]
    assert [r["payload"]["outcome"] for r in log_of(cid, "note")
            if r["payload"].get("run") == "critic_materiality"] == ["non_material", "material"]
    assert G.verify(cid)["ok"]


@pytest.mark.parametrize("materiality", [None, lambda *_: True, lambda *_: 0,
                                         lambda *_: "no", lambda *_: None, lambda *_: 1 / 0])
def test_unverified_or_material_criticism_is_not_silently_dismissed(materiality):
    cid, defended = new_case(), []
    got = run_case(cid, "p", think, good,
                   criticise=lambda *_: [{"ask": "why", "text": "Why trust this figure?"}],
                   defend=lambda question, *_: defended.append(question),
                   critic_materiality=materiality)
    assert got["state"] == "cannot decide"
    assert defended == ["Why trust this figure?"]
    assert got["open"][0]["id"] == "C1"


def test_materiality_does_not_override_why_defense_or_problem_relevance():
    why_critic = lambda *_: [{"ask": "why", "text": "Why trust the source?"}]
    got = run_case(new_case(), "p", think, good, criticise=why_critic, defend=lambda *_: SUM,
                   critic_materiality=lambda *_: True)
    assert got["state"] == "cannot decide"
    got = run_case(new_case(), "p", think, good, criticise=why_critic, defend=lambda *_: None,
                   critic_materiality=lambda *_: False,
                   relevance=lambda stage, *_: stage != "problem")
    assert got["state"] == "cannot decide" and [o["id"] for o in got["open"]] == ["problem"]


def test_materiality_only_sees_valid_proposals_and_cannot_edit_admitted_questions():
    cid, seen, defended = new_case(), [], []

    def materiality(question, claim, proposal, evidence):
        seen.append(proposal["text"])
        claim["text"] = "tampered"
        proposal["text"] = "tampered"
        evidence[0]["content"] = "tampered"
        return True

    def defense(question, claim, evidence):
        defended.append((question, claim, evidence[0]["content"]))
        return {"calculation": {"expression": "600 * 2", "claimed": "1200"}}

    got = run_case(cid, "p", think, good,
                   criticise=lambda *_: [{"ask": "invalid", "text": "bad"}, {"ask": "how", "text": "How many?"}],
                   defend=defense, critic_materiality=materiality)
    assert got["state"] == "closed" and seen == ["How many?"]
    assert defended == [("How many?", "Sales were 1200 units.", "Sales were 1200 units in 2020.")]


def test_materiality_checker_must_be_a_host_callback_not_the_critic():
    critic = lambda *_: []
    for materiality in (True, critic):
        assert run_case(new_case(), "p", think, good, criticise=critic, defend=lambda *_: None,
                        critic_materiality=materiality) == {"ok": False, "error": "bad_request"}
    assert run_case(new_case(), "p", think, good, critic_materiality=lambda *_: False) == {
        "ok": False, "error": "bad_request"
    }


@pytest.mark.parametrize("decision", [False, True])
def test_materiality_receives_the_claim_after_the_code_works_out_the_sum(decision):
    cid, reviewed, defended = new_case(), [], []

    def materiality(question, claim, proposal, evidence):
        reviewed.append((question, claim["text"]))
        return decision

    def defense(question, *_):
        defended.append(question)
        return SUM

    got = run_case(cid, "How many units were sold?", think, sum_answer("600 * 2"),
                   criticise=lambda *_: [{"ask": "how", "text": "How was the total calculated?"}],
                   defend=defense, critic_materiality=materiality)
    assert got["state"] == "closed"
    assert reviewed == [("How many units were sold?", "Sales were 1200 units.")]
    assert defended == (["How was the total calculated?"] if decision else [])
    assert G.verify(cid)["ok"]


@pytest.mark.parametrize("decision,other,wanted,calls", [
    (False, "1200.0", "closed", ["materiality", "second"]),
    (False, "900", "cannot decide", ["materiality", "second"]),
    (False, None, "cannot decide", ["materiality", "second"]),
    (True, "1200", "cannot decide", ["materiality", "defense"]),
    (None, "1200", "cannot decide", ["materiality", "defense"]),
])
def test_materiality_and_second_opinion_are_separate_gates(decision, other, wanted, calls):
    cid, seen = new_case(), []

    def materiality(question, claim, proposal, evidence):
        seen.append("materiality")
        assert question == "How many units were sold?"
        assert claim["text"] == "Sales were 1200 units."
        return decision

    def defend(*_):
        seen.append("defense")
        return None

    def second(problem, evidence):
        seen.append("second")
        assert problem == "How many units were sold?"
        assert evidence[0]["content"] == "Sales were 1200 units in 2020."
        return other

    def answer(q, e, r):
        return dict(sum_answer("600 * 2")(q, e, r), value="{c1}")

    out = run_case(cid, "How many units were sold?", think, answer, final=True, second=second,
                   criticise=lambda *_: [{"ask": "why", "text": "Why was the product named that?"}],
                   defend=defend, critic_materiality=materiality)
    assert out["state"] == wanted, out
    assert seen == calls
    if "second" in calls:
        assert out["value"] == "1200"
        assert out["second_value"] == (other or "")
        if wanted != "closed":
            assert out["open"][-1]["why"] == ["second_disagrees"]
    else:
        assert "second_value" not in out
        assert out["open"][0]["id"] == "C1"
    assert G.verify(cid)["ok"]


def test_materiality_checker_cannot_be_the_second_agent():
    same = lambda *_: False
    assert run_case(new_case(), "p", think, good, final=True, second=same,
                    criticise=lambda *_: [], defend=lambda *_: None, critic_materiality=same) == {
                        "ok": False, "error": "bad_request"}


@pytest.mark.parametrize("engine_check", [False, True])
def test_a_log_record_changed_during_the_run_is_found_only_with_the_engine_check(engine_check):
    cid = new_case()

    def tamper(*_):                                  # the last check before closing: the hash chain no longer matches
        conn = document_store._connect()
        try:
            conn.cursor().execute("UPDATE court_log SET agent = 'someone-else' WHERE case_id = %s AND seq = 1", (cid,))
            conn.commit()
        finally:
            conn.close()
        return True

    got = run_case(cid, "What happened to sales?", think, good, relevance=tamper, engine_check=engine_check)
    assert G.verify(cid)["error"] == "chain_broken"
    if engine_check:
        assert got["ok"] is False and got["error"] == "chain_broken"
    else:
        assert got["ok"] is True and got["state"] == "closed"


def test_the_engine_check_leaves_a_sound_run_closed_and_takes_only_a_bool():
    got = run_case(new_case(), "What happened to sales?", think, good, engine_check=True)
    assert got["ok"] is True and got["state"] == "closed"
    assert run_case(new_case(), "What happened to sales?", think, good, engine_check=1) == {"ok": False, "error": "bad_request"}


# ---------------------------------------------------------------- a worked-out result that does not end (#2511)

def result_answer(expression, value=None, **more):
    """An agent that writes a sum down and leaves the result, and the value if there is one, to the code."""
    return lambda q, e, r: dict(good(q, e, r), text="The result is {c1}.", calculations=[dict(more, expression=expression)],
                                **({} if value is None else {"value": value}))


@pytest.mark.parametrize("expression, shown", [
    ("100/3", "33.333333333333 (rounded)"), ("12/7", "1.714285714286 (rounded)"), ("12/7*100", "171.428571428571 (rounded)"),
    ("2/3", "0.666666666667 (rounded)"), ("0-100/3", "-33.333333333333 (rounded)"),
    ("1/(3*10**15)", "0.000000000000000333333333333 (rounded)"), ("1/10**15", "0.000000000000001"), ("100/4", "25"), ("1/8", "0.125")])
def test_a_worked_out_result_is_admitted_and_marked_only_when_it_is_rounded(expression, shown):
    cid = new_case()
    got = run_case(cid, "p", think, result_answer(expression))
    assert got["state"] == "closed" and got["claims"] == ["C1"], got
    assert [c["text"] for c in L.list_claims(cid)["claims"]] == ["The result is %s." % shown]
    assert log_of(cid, "refusal") == []
    logged = [r["payload"]["detail"] for r in log_of(cid, "check") if r["payload"]["checker"] == "calculation"]
    assert [d["result"] for d in logged] == [shown.replace(" (rounded)", "")]


def test_a_result_too_small_to_show_is_not_admitted_and_is_not_called_wrong():
    cid = new_case()
    got = run_case(cid, "p", think, result_answer("1/10**40"))
    assert got["state"] == "cannot decide" and got["claims"] == [] and L.list_claims(cid)["claims"] == []
    assert len(got["open"][0]["why"]) == 1 and got["open"][0]["why"] != ["calculation_wrong"], got


@pytest.mark.parametrize("expression", ["1/10**40", "(10**60)**6*10**30/3", "(10**60)**7/3"])
def test_a_result_too_small_or_too_long_to_write_names_that_reason(expression):
    got = run_case(new_case(), "p", think, result_answer(expression))
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["result_cannot_be_shown"], got


def test_a_result_that_is_really_zero_is_shown_as_zero():
    cid = new_case()
    assert run_case(cid, "p", think, result_answer("10-10"))["state"] == "closed"
    assert L.list_claims(cid)["claims"][0]["text"] == "The result is 0."


@pytest.mark.parametrize("other, state", [("100/3", "closed"), ("33.33", "cannot decide"), ("33.333333333333", "cannot decide")])
def test_the_second_agent_is_compared_with_the_exact_value(other, state):
    got = run_case(new_case(), "How many units were sold?", think, result_answer("100/3", value="{c1}"), final=True, second=lambda *a: other)
    assert got["state"] == state and got.get("value") == "100/3", got
    assert [o["why"] for o in got["open"]] == ([] if state == "closed" else [["second_disagrees"]])


@pytest.mark.parametrize("expression, exact", [("25/2", "12.5"), ("1/10**15", "0.000000000000001"), ("100/4", "25"), ("100/3", "100/3")])
def test_the_value_is_a_plain_decimal_when_the_result_ends(expression, exact):
    cid, agent = new_case(), result_answer(expression, value="{c1} km")
    got = run_case(cid, "How many units were sold?", think, lambda *a: dict(agent(*a), text="The result is {c1} km."), final=True, second=lambda *a: exact + " km")
    assert got["state"] == "closed" and got["value"] == exact + " km", got
    assert [r["payload"]["detail"]["claimed"] for r in log_of(cid, "check") if r["payload"]["checker"] == "calculation"] == [exact]


def test_a_worked_out_result_cannot_be_made_the_end_of_a_longer_figure():
    cid = new_case()
    assert L.add_evidence(cid, "Of the trucks 1 failed.")["ref"] == "E2"
    agent = result_answer("1000/3")
    got = run_case(cid, "p", think, lambda *a: dict(agent(*a), text="The result is 1,\x1f{c1}.", evidence=["E1", "E2"],
                                                       quotes=[{"ref": "E1", "quote": "Sales were 1200 units"}, {"ref": "E2", "quote": "the trucks 1 failed"}]))
    assert got["state"] == "cannot decide" and got["open"][0]["why"] == ["unverified_number"], got


def test_extra_keys_do_not_change_what_the_code_works_out():
    extra = {"rounded": True, "exact": "40", "worked_out": True}
    for more, top in ((extra, {}), ({}, extra)):
        cid, agent = new_case(), result_answer("100/3", **more)
        got = run_case(cid, "p", think, lambda *a: dict(agent(*a), **top))
        assert got["state"] == "closed" and L.list_claims(cid)["claims"][0]["text"] == "The result is 33.333333333333 (rounded).", got


@pytest.mark.parametrize("claimed", ["33.33", "33.333333333333"])
def test_a_rounded_result_that_the_agent_claims_itself_is_sent_back(claimed):
    def answer(question, evidence, reasons):
        calc = {"expression": "100/3", "claimed": claimed, "rounded": True, "exact": "100/3", "worked_out": True}
        return dict(good(question, evidence, reasons), text="The result is %s (rounded)." % claimed, calculations=[calc], rounded=True, worked_out=True)

    got = run_case(new_case(), "p", think, answer)
    assert got["state"] == "cannot decide" and "calculation_wrong" in got["open"][0]["why"], got
