"""AI court: cross-examination (core/court/crossexam.py): typed questions, the three forms of an answer, round limits and closing."""
import ast
import copy
import pathlib
import random

import pytest

from core.court import evidence_stop, forensics, prooflog, tokens
from core.court import messages as M

CASE = "3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c"
SOURCE = pathlib.Path(__file__).resolve().parent.parent / "core" / "court" / "crossexam.py"
H1, H2 = "a1" * 32, "b2" * 32
CLAIMS = [{"ref": "C1"}, {"ref": "C2"}, {"ref": "C3"}]
EVIDENCE = {"E1": {"sha256": H1, "bounds": {"kind": "pdf", "lines_per_page": [2]}}, "E2": {"sha256": H2, "bounds": None}}
CITATION = {"evidence": "E1", "locator": {"kind": "pdf", "page": 1, "line": 2}}
CALCULATION = {"expression": "1200 * 3.5", "claimed": "4200"}
ASSUMPTION = {"type": "assumption", "text": "We assume the clock was right."}
NOT_IN_FILE = {"type": "not_in_file", "text": "The 2014 weather log"}
EMOJI = "\U0001f600"            # twelve characters in the canonical form: the largest a character can get


def _module():
    from core.court import crossexam                 # imported here so that each test reports its own failure
    return crossexam


def state(records):
    s = _module().state(records)
    assert s["ok"] is True, s
    return s


def next_round(records, limit=2):
    return _module().next_round(records, limit)


def ask(records, claims=CLAIMS, evidence=EVIDENCE, **kw):
    args = dict(case=CASE, seq=1, critic="crit1", role="critic", to="adv1", claim="C1", ask="why")
    args.update(kw)
    return _module().ask(records, claims, evidence, **args)


def answer(records, question, evidence=EVIDENCE, **kw):
    args = dict(question=question, agent="adv1", role="advocate")
    args.update(kw)
    return _module().answer(records, evidence, **args)


def expire(records, **kw):
    return _module().expire(records, **kw)


def add(records, result):
    """The records after the caller wrote every entry of this result to the log."""
    assert result["ok"] is True, result
    new = [dict(e, seq=len(records) + i) for i, e in enumerate(copy.deepcopy(result["entries"]), 1)]
    return records + new


def started(limit=2, rounds=1):
    records = []
    for _ in range(rounds):
        records = add(records, next_round(records, limit))
    return records


def asked(records, *claims, **kw):
    """The records with one question for each claim, and the ids of the questions."""
    ids = []
    for claim in claims:
        r = ask(records, claim=claim, **kw)
        records = add(records, r)
        ids.append(r["question"])
    return records, ids


def statuses(records):
    return [q["status"] for q in state(records)["questions"]]


def refused(result, code):
    assert result["ok"] is False and result["error"] == code, result
    assert "entries" not in result
    return result


def still_open(records, question):
    """After a refusal the question is open and a valid answer is accepted."""
    assert state(records)["open"] == [question]
    assert statuses(add(records, answer(records, question, citation=CITATION))) == ["answered"]


# ---------------------------------------------------------------- rounds

def test_the_round_limit_is_the_smaller_side_cap_divided_by_the_cost_of_a_round():
    limit = _module().round_limit
    assert limit(tokens.Budget(100000), 5000) == {"ok": True, "limit": 3}
    ten = tokens.Budget(100, role_caps={"critic": 10, "advocate": 10})
    assert limit(ten, 10) == {"ok": True, "limit": 1} and limit(ten, 11) == {"ok": True, "limit": 0}
    assert limit(tokens.Budget(100, role_caps={"critic": 50, "advocate": 20}), 10) == {"ok": True, "limit": 2}
    assert limit(tokens.Budget(10000000), 1) == {"ok": True, "limit": 10}
    assert _module().MAX_ROUNDS == 10


def test_the_round_limit_reads_the_caps_only_and_spends_nothing():
    budget = tokens.Budget(100000)
    assert budget.reserve("crit1", "critic", 14000)["ok"]
    before, events = budget.snapshot(), budget.events()
    assert _module().round_limit(budget, 5000) == {"ok": True, "limit": 3}
    assert budget.snapshot() == before and budget.events() == events


def test_the_round_limit_refuses_a_budget_without_both_sides():
    for bad in (None, {"critic": 10, "advocate": 10}, tokens.Budget(100, role_caps={"advocate": 10}), tokens.Budget(100, role_caps={"critic": 10})):
        refused(_module().round_limit(bad, 5), "bad_budget")


@pytest.mark.parametrize("bad", [0, -1, True, 1.0, "5", None])
def test_the_cost_of_a_round_is_a_whole_number_above_zero(bad):
    refused(_module().round_limit(tokens.Budget(100000), bad), "bad_round_tokens")


def test_rounds_run_up_to_the_limit_and_no_further():
    records = []
    for n in (1, 2):
        r = next_round(records, 2)
        assert r["ok"] is True and r["round"] == n
        assert r["entries"] == [{"kind": "note", "agent": "", "payload": {"crossexam": "round", "round": n, "limit": 2}, "tokens": 0}]
        records = add(records, r)
        assert (state(records)["round"], state(records)["limit"]) == (n, 2)
    refused(next_round(records, 2), "round_limit")


def test_a_limit_of_zero_starts_nothing():
    refused(next_round([], 0), "round_limit")


@pytest.mark.parametrize("bad", [True, -1, "2", 1.5, None, 11])
def test_a_limit_that_is_not_a_whole_number_up_to_the_ceiling_is_refused(bad):
    refused(next_round([], bad), "bad_limit")


def test_the_highest_limit_is_accepted():
    assert next_round([], 10)["ok"] is True


def test_the_limit_cannot_be_changed_after_the_first_round():
    records = started(limit=2)
    refused(next_round(records, 3), "limit_changed")
    refused(next_round(records, 1), "limit_changed")
    assert next_round(records, 2)["ok"] is True


def test_nothing_can_be_asked_answered_or_closed_before_the_first_round():
    refused(ask([]), "round_not_started")
    refused(answer([], "a" * 64, citation=CITATION), "unknown_question")
    refused(expire([]), "round_not_started")
    refused(expire([], budget_spent=True), "round_not_started")


def test_questions_are_accepted_in_every_round_and_carry_over_to_the_next():
    records, (first,) = asked(started(limit=2), "C1")
    records = add(records, next_round(records, 2))
    records, (second,) = asked(records, "C2")
    s = state(records)
    assert s["open"] == [first, second] and [q["round"] for q in s["questions"]] == [1, 2]
    r = answer(records, first, citation=CITATION)
    assert r["entries"][0]["payload"]["round"] == 2          # the round it was answered in, not the round of the question


# ---------------------------------------------------------------- closing

def test_closing_at_the_limit_marks_each_open_question_unanswered_and_its_claim_unsupported():
    records, (q1, q2, q3) = asked(started(limit=2), "C1", "C2", "C3")
    records = add(records, answer(records, q2, citation=CITATION))
    records = add(records, next_round(records, 2))
    r = expire(records)

    def unanswered(question, claim):
        return {"kind": "note", "agent": "", "tokens": 0, "payload": {
            "crossexam": "unanswered", "question": question, "claim": claim, "status": "unsupported", "round": 2, "limit": 2, "reason": "round_limit"}}
    closed = {"kind": "note", "agent": "", "tokens": 0,
              "payload": {"crossexam": "closed", "round": 2, "limit": 2, "unanswered": 2, "reason": "round_limit"}}
    assert r == {"ok": True, "reason": "round_limit", "unanswered": [q1, q3], "claims": ["C1", "C3"],
                 "entries": [unanswered(q1, "C1"), unanswered(q3, "C3"), closed]}
    s = state(add(records, r))
    assert s["closed"] is True and s["reason"] == "round_limit" and s["open"] == [] and s["skipped"] == 0
    assert [q["status"] for q in s["questions"]] == ["unanswered", "answered", "unanswered"]
    assert s["effects"] == {"C1": {"status": "unsupported", "questions": [q1]}, "C3": {"status": "unsupported", "questions": [q3]}}


@pytest.mark.parametrize("limit,spent", [(1, False), (3, True)])
def test_after_closing_nothing_more_is_accepted(limit, spent):
    records, (q1,) = asked(started(limit=limit), "C1")
    records = add(records, expire(records, budget_spent=spent))
    before = state(records)
    assert before["closed"] is True and before["effects"]["C1"]["status"] == "unsupported"
    refused(ask(records, claim="C2"), "closed")
    refused(next_round(records, limit), "closed")
    refused(expire(records), "closed")
    refused(expire(records, budget_spent=True), "closed")
    for form in ({"citation": CITATION}, {"calculation": CALCULATION}, {"admission": ASSUMPTION}):
        refused(answer(records, q1, **form), "late_answer")
    assert state(records) == before


@pytest.mark.parametrize("first", [{"citation": CITATION}, {"calculation": CALCULATION}, {"admission": ASSUMPTION}, {"admission": NOT_IN_FILE}])
def test_after_closing_an_answer_to_a_settled_question_is_late_and_an_unknown_one_stays_unknown(first):
    records, (q1,) = asked(started(limit=3), "C1")
    records = add(records, answer(records, q1, **first))
    records = add(records, expire(records))
    before = state(records)
    refused(answer(records, q1, agent="adv2", calculation=CALCULATION), "late_answer")
    refused(answer(records, "ab" * 32, agent="adv2", calculation=CALCULATION), "unknown_question")
    assert state(records) == before


def test_an_open_question_before_the_limit_keeps_it_open_unless_the_budget_is_spent():
    records, (q1, q2) = asked(started(limit=3), "C1", "C2")
    records = add(records, answer(records, q1, citation=CITATION))
    refused(expire(records), "rounds_left")
    refused(expire(records, budget_spent=False), "rounds_left")
    assert state(records)["closed"] is False and state(records)["reason"] is None
    r = expire(records, budget_spent=True)
    assert (r["reason"], r["unanswered"], r["claims"]) == ("budget", [q2], ["C2"])
    assert [e["payload"] for e in r["entries"]] == [
        {"crossexam": "unanswered", "question": q2, "claim": "C2", "status": "unsupported", "round": 1, "limit": 3, "reason": "budget"},
        {"crossexam": "closed", "round": 1, "limit": 3, "unanswered": 1, "reason": "budget"}]
    s = state(add(records, r))
    assert s["closed"] is True and s["reason"] == "budget" and [q["status"] for q in s["questions"]] == ["answered", "unanswered"]
    assert s["effects"] == {"C2": {"status": "unsupported", "questions": [q2]}}


@pytest.mark.parametrize("spent", [False, True])
def test_with_no_open_question_it_closes_before_the_limit(spent):
    none_asked = started(limit=3)
    records, (q1, q2) = asked(none_asked, "C1", "C2")
    records = add(records, answer(records, q1, citation=CITATION))
    records = add(records, answer(records, q2, admission=ASSUMPTION))
    for before in (none_asked, records):
        r = expire(before, budget_spent=spent)
        assert (r["ok"], r["reason"], r["unanswered"], r["claims"]) == (True, "no_open_questions", [], [])
        assert r["entries"] == [{"kind": "note", "agent": "", "tokens": 0, "payload": {
            "crossexam": "closed", "round": 1, "limit": 3, "unanswered": 0, "reason": "no_open_questions"}}]
        s = state(add(before, r))
        assert s["closed"] is True and s["reason"] == "no_open_questions"
        refused(ask(add(before, r), claim="C3"), "closed")


@pytest.mark.parametrize("spent", [False, True])
def test_in_the_last_round_the_reason_is_the_round_limit_whatever_else_holds(spent):
    nothing_open = started(limit=1)
    one_open, _ = asked(nothing_open, "C1")
    for records, n in ((nothing_open, 0), (one_open, 1)):
        r = expire(records, budget_spent=spent)
        assert r["reason"] == "round_limit" and len(r["unanswered"]) == n
        assert {e["payload"]["reason"] for e in r["entries"]} == {"round_limit"} and r["entries"][-1]["payload"]["unanswered"] == n


@pytest.mark.parametrize("spent", [False, True])
@pytest.mark.parametrize("written", [1, 2])
@pytest.mark.parametrize("limit,reason", [(3, "budget"), (1, "round_limit")])
def test_a_closing_that_was_cut_off_is_finished_by_closing_again(limit, reason, written, spent):
    records, _ = asked(started(limit=limit), "C1", "C2")
    whole = expire(records, budget_spent=True)["entries"]
    assert len(whole) == 3 and whole[-1]["payload"]["unanswered"] == 2
    cut = add(records, {"ok": True, "entries": whole[:written]})
    assert state(cut)["closed"] is False and state(cut)["skipped"] == 0
    r = expire(cut, budget_spent=spent)
    assert r["ok"] is True and r["reason"] == reason and r["entries"] == whole[written:]     # the closing note counts all the unanswered ones
    s = state(add(cut, r))
    assert s == state(add(records, {"ok": True, "entries": whole}))
    assert s["closed"] is True and s["reason"] == reason and s["skipped"] == 0


def test_a_claim_with_two_open_questions_is_named_once_when_it_closes():
    records, (q1, q2) = asked(started(limit=1), "C2", "C1")
    records, (q3,) = asked(records, "C2", ask="where")
    r = expire(records)
    assert r["unanswered"] == [q1, q2, q3] and r["claims"] == ["C2", "C1"]


@pytest.mark.parametrize("bad", [1, 0, "yes", None])
def test_budget_spent_is_true_or_false_and_nothing_else(bad):
    records, _ = asked(started(limit=3), "C1")
    refused(expire(records, budget_spent=bad), "bad_budget_spent")


@pytest.mark.parametrize("reason", ["bored", "", None, 5, ["budget"], "missing"])
def test_a_closing_record_without_one_of_the_three_reasons_is_skipped(reason):
    def spoil(entry):
        entry = copy.deepcopy(entry)
        entry["payload"]["reason"] = reason
        if reason == "missing":
            del entry["payload"]["reason"]
        return entry
    records, (q1,) = asked(started(limit=3), "C1")
    for entry in expire(records, budget_spent=True)["entries"]:
        s = state(records + [dict(spoil(entry), seq=3)])
        assert s == dict(state(records), skipped=1), entry["payload"]["crossexam"]
        assert s["open"] == [q1] and s["closed"] is False and s["reason"] is None


# ---------------------------------------------------------------- questions

def test_the_state_before_anything_happened():
    assert state([]) == {"ok": True, "round": 0, "limit": None, "closed": False, "reason": None, "questions": [], "open": [], "effects": {},
                         "missing": [], "cited": {}, "skipped": 0, "ignored": 0}


def test_an_accepted_question_is_one_message_entry_and_is_then_open():
    records = started()
    r = ask(records, seq=4, claim="C2", ask="how much", text="How much did it weigh?", evidence_ref="E1")
    message = M.make(CASE, 4, "crit1", "adv1", "question", claim="C2", evidence=["E1"], text="How much did it weigh?", ask="how much")["message"]
    assert M.validate(message) == {"ok": True}
    assert r == {"ok": True, "question": message["digest"], "round": 1, "entries": [{"kind": "message", "agent": "crit1", "tokens": 0, "payload": {
        "crossexam": "question", "round": 1, "role": "critic", "message": message}}]}
    s = state(add(records, r))
    assert s["questions"] == [{"id": message["digest"], "claim": "C2", "ask": "how much", "evidence": "E1", "from": "crit1", "round": 1, "status": "open"}]
    assert s["open"] == [message["digest"]] and s["effects"] == {} and s["skipped"] == 0


def test_the_text_and_the_evidence_of_a_question_are_optional():
    r = ask(started())
    assert r["ok"] is True
    message = r["entries"][0]["payload"]["message"]
    assert "text" not in message and "evidence" not in message


@pytest.mark.parametrize("change,code", [
    (dict(role="advocate"), "not_a_critic"), (dict(role="judge"), "not_a_critic"), (dict(role=""), "not_a_critic"), (dict(role=None), "not_a_critic"),
    (dict(claim="C9"), "unknown_claim"), (dict(claim=None), "unknown_claim"),
    (dict(evidence_ref="E01"), "bad_evidence_ref"), (dict(evidence_ref="e1"), "bad_evidence_ref"), (dict(evidence_ref="E\u00b2"), "bad_evidence_ref"),
    (dict(evidence_ref="E\u0663"), "bad_evidence_ref"), (dict(evidence_ref=5), "bad_evidence_ref"), (dict(evidence_ref="E9"), "unknown_evidence"),
    (dict(case="x"), "bad_case"), (dict(seq=0), "bad_seq"), (dict(seq=True), "bad_seq"), (dict(critic="a b"), "bad_name"), (dict(to="x" * 61), "bad_name"),
    (dict(text="x" * 501), "bad_text"), (dict(text=5), "bad_text"), (dict(ask="Why"), "bad_ask"), (dict(ask=None), "bad_ask"),
])
def test_a_question_that_breaks_a_rule_is_refused(change, code):
    records = started()
    refused(ask(records, **change), code)
    assert ask(records)["ok"] is True


def test_the_number_of_a_question_is_at_most_the_largest_exact_json_number():
    records = started()
    r = ask(records, seq=2 ** 53 - 1)
    assert r["ok"] is True and state(add(records, r))["open"] == [r["question"]]
    for bad in (2 ** 53, 10 ** 5000):
        refused(ask(records, seq=bad), "bad_seq")


def test_a_name_that_has_answered_cannot_ask():
    records, (q1,) = asked(started(), "C1")
    records = add(records, answer(records, q1, agent="adv1", citation=CITATION))
    refused(ask(records, critic="adv1", to="adv2", claim="C2"), "not_a_critic")
    assert ask(records, critic="crit2", claim="C2")["ok"] is True


def test_a_repeated_question_is_refused_with_the_id_of_the_first_one():
    records, (first,) = asked(started(), "C1", text="Which page  shows it?", evidence_ref="E1")
    again = dict(claim="C1", text=" which PAGE\nshows it? ", evidence_ref="E1", critic="crit2", seq=9)
    assert refused(ask(records, **again), "duplicate_question")["question"] == first
    later = add(records, next_round(records, 2))
    assert refused(ask(later, **again), "duplicate_question")["question"] == first
    done = add(later, answer(later, first, citation=CITATION))
    assert refused(ask(done, **again), "duplicate_question")["question"] == first
    for change in (dict(ask="where"), dict(claim="C2"), dict(evidence_ref="E2"), dict(evidence_ref=None), dict(text="Which line shows it?")):
        assert ask(records, **dict(again, **change))["ok"] is True, change


def test_a_case_holds_two_hundred_questions_and_not_one_more():
    assert _module().MAX_QUESTIONS == 200
    records = started()
    for n in range(199):
        records = add(records, ask(records, seq=n + 1, text="Question %d" % n))
    records = add(records, ask(records, seq=200, text="Question 199"))
    assert len(state(records)["open"]) == 200
    refused(ask(records, seq=201, text="Question 200"), "too_many_questions")


# ---------------------------------------------------------------- answers: citation

def test_a_citation_is_accepted_and_kept_with_the_hash_of_the_item():
    records, (q1,) = asked(started(), "C1")
    citation = copy.deepcopy(CITATION)
    r = answer(records, q1, citation=citation)
    payload = {"crossexam": "answer", "round": 1, "role": "advocate", "question": q1, "claim": "C1", "form": "citation", "evidence": "E1", "sha256": H1,
               "locator": {"kind": "pdf", "page": 1, "line": 2}}
    expected = {"ok": True, "question": q1, "claim": "C1", "form": "citation", "status": "answered",
                "checks": [{"kind": "locator", "ref": "E1", "locator": {"kind": "pdf", "page": 1, "line": 2}}],
                "entries": [{"kind": "message", "agent": "adv1", "payload": payload, "tokens": 0}]}
    assert r == expected
    citation["locator"]["line"] = 1
    assert r == expected                                     # a copy: the caller's object can change afterwards
    s = state(add(records, r))
    assert s["questions"][0]["status"] == "answered" and s["open"] == [] and s["effects"] == {} and s["skipped"] == 0


@pytest.mark.parametrize("form", [{"citation": CITATION}, {"calculation": CALCULATION}])
def test_a_note_next_to_an_answer_is_kept_in_the_record(form):
    records, (q1,) = asked(started(), "C1")
    bare = answer(records, q1, **form)["entries"][0]["payload"]
    assert "text" not in bare
    r = answer(records, q1, text="x" * 500, **form)
    assert r["entries"][0]["payload"] == dict(bare, text="x" * 500)
    for bad in ("x" * 501, 5):
        refused(answer(records, q1, text=bad, **form), "bad_text")
    still_open(records, q1)


@pytest.mark.parametrize("form", [{"citation": CITATION}, {"calculation": CALCULATION}])
def test_a_note_may_hold_newline_and_tab_but_no_other_control_character(form):
    records, (q1,) = asked(started(), "C1")
    for bad in ("a\x00b", "a\x1fb", "a\rb"):
        refused(answer(records, q1, text=bad, **form), "bad_text")
    records = add(records, answer(records, q1, text="a\n\tb", **form))
    assert statuses(records) == ["answered"] and state(records)["skipped"] == 0


def _pdf(**change):
    return {"evidence": "E1", "locator": dict({"kind": "pdf", "page": 1, "line": 2}, **change)}


@pytest.mark.parametrize("citation,code", [
    (_pdf(page=2), "locator_out_of_bounds"), (_pdf(line=3), "locator_out_of_bounds"), (_pdf(extra=1), "bad_locator"), (_pdf(page=True), "bad_locator"),
    (dict(_pdf(), evidence="E2"), "locator_bounds_unavailable"), (dict(_pdf(), evidence="E3"), "locator_bounds_unavailable"),
    (dict(_pdf(), evidence="E9"), "unknown_evidence"), (dict(_pdf(), evidence="E\u00b2"), "bad_evidence_ref"),
])
def test_a_citation_that_does_not_point_into_the_evidence_is_refused(citation, code):
    evidence = dict(EVIDENCE, E3={"sha256": H2, "bounds": {"kind": "table", "columns_per_row": [2]}})
    records, (q1,) = asked(started(), "C1")
    refused(answer(records, q1, evidence=evidence, citation=citation), code)
    still_open(records, q1)


def test_bounds_inside_the_answer_are_never_used():
    records, (q1,) = asked(started(), "C1")
    for citation in (dict(_pdf(page=2), bounds={"kind": "pdf", "lines_per_page": [2, 2]}), dict(_pdf(), bounds={"kind": "pdf", "lines_per_page": [2]})):
        r = answer(records, q1, citation=citation)
        assert r["ok"] is False and r["error"] in ("bad_locator", "answer_needs_form") and "entries" not in r
    still_open(records, q1)


def test_json_safe_admitted_disk_members_work_as_locator_bounds():
    records, (q1,) = asked(started(), "C1")
    evidence = {"E1": {"sha256": H1, "bounds": {"kind": "disk_image", "members": ["docs/source.txt"]}}}
    result = answer(records, q1, evidence=evidence, citation={
        "evidence": "E1", "locator": {"kind": "disk_image", "path": "docs/source.txt"}
    })
    assert result["ok"] is True and result["checks"][0]["kind"] == "locator"


class _Hostile(str):
    """Text that raises when it is compared."""
    __hash__ = str.__hash__

    def __eq__(self, other):
        raise RuntimeError("compared")

    __ne__ = __eq__


@pytest.mark.parametrize("bounds,locator", [
    ({"kind": _Hostile("pdf"), "lines_per_page": [2]}, {"kind": "pdf", "page": 1, "line": 2}),
    ({"kind": "disk_image", "members": frozenset([_Hostile("p")])}, {"kind": "disk_image", "path": "p"}),
], ids=["kind", "members"])
def test_bounds_that_raise_when_compared_are_not_available(bounds, locator):
    records, (q1,) = asked(started(), "C1")
    r = answer(records, q1, evidence={"E1": {"sha256": H1, "bounds": bounds}}, citation={"evidence": "E1", "locator": locator})
    refused(r, "locator_bounds_unavailable")
    still_open(records, q1)


# ---------------------------------------------------------------- answers: calculation

def test_a_calculation_that_checks_out_is_accepted():
    records, (q1,) = asked(started(), "C1")
    result = forensics.check_equation("1200 * 3.5", "4200")["left"]
    r = answer(records, q1, calculation=dict(CALCULATION))
    payload = {"crossexam": "answer", "round": 1, "role": "advocate", "question": q1, "claim": "C1", "form": "calculation",
               "expression": "1200 * 3.5", "claimed": "4200", "result": result}
    assert r == {"ok": True, "question": q1, "claim": "C1", "form": "calculation", "status": "answered",
                 "checks": [{"kind": "calculation", "expression": "1200 * 3.5", "claimed": "4200", "result": result}],
                 "entries": [{"kind": "message", "agent": "adv1", "payload": payload, "tokens": 0}]}
    s = state(add(records, r))
    assert s["questions"][0]["status"] == "answered" and s["effects"] == {} and s["skipped"] == 0


@pytest.mark.parametrize("expression,claimed,code,more", [
    ("1200 * 3.5", "4000", "calculation_wrong", {"computed": "4200"}),
    ("1/0", "1", "calculation_invalid", {"detail": "division_by_zero"}),
    ("__import__('os')", "1", "calculation_invalid", {"detail": "function_not_allowed"}),
    ("4200", "4200", "not_a_calculation", {}), ("(4200)", "4200", "not_a_calculation", {}), ("-4200", "-4200", "not_a_calculation", {}),
    ("--4200", "4200", "not_a_calculation", {}), ("4.2e3", "4200", "not_a_calculation", {}), (" 4.2e3 ", "4200", "not_a_calculation", {}),
    ("4200", "4000", "not_a_calculation", {}), ("4200", "1/0", "calculation_invalid", {"detail": "division_by_zero"}),
    ("1200/4", "301", "calculation_wrong", {"computed": "300"}),
    ("1" + " " * 498 + "+1", "2", "calculation_invalid", {}), ("1 + 1", "1" + " " * 398 + "+1", "calculation_invalid", {}),
    (4200, "4200", "calculation_invalid", {}), (True, "1", "calculation_invalid", {}),
    ("1200 * 3.5", 4200, "calculation_invalid", {}), ("2 - 1", True, "calculation_invalid", {}),
])
def test_a_calculation_that_does_not_check_out_is_refused(expression, claimed, code, more):
    records, (q1,) = asked(started(), "C1")
    r = refused(answer(records, q1, calculation={"expression": expression, "claimed": claimed}), code)
    assert {k: r.get(k) for k in more} == more
    still_open(records, q1)


@pytest.mark.parametrize("expression,claimed", [
    ("1200/4", "300"), ("1200 / 4", "300"), ("(1/2)", "0.5"), ("4200 * 1", "4200"), ("abs(-4200)", "4200"),
])
def test_an_expression_with_at_least_one_operation_is_a_calculation(expression, claimed):
    records, (q1,) = asked(started(), "C1")
    r = answer(records, q1, calculation={"expression": expression, "claimed": claimed})
    assert r["ok"] is True, r
    assert r["checks"] == [{"kind": "calculation", "expression": expression, "claimed": claimed, "result": claimed}]
    assert statuses(add(records, r)) == ["answered"]


def test_a_comment_in_another_script_is_what_the_calculator_says_it_is():
    records, (q1,) = asked(started(), "C1")
    expression, claimed = "1 + 1 # \u00e9", "2 # \u0663"
    assert forensics.check_equation(expression, claimed)["ok"] is True
    r = answer(records, q1, calculation={"expression": expression, "claimed": claimed})
    assert r["ok"] is True, r
    assert r["entries"][0]["payload"]["expression"] == expression and r["entries"][0]["payload"]["claimed"] == claimed
    s = state(add(records, r))
    assert s["questions"][0]["status"] == "answered" and s["skipped"] == 0


def test_the_largest_calculation_payload_fits_the_proof_log():
    records, (q1,) = asked(started(), "C1")
    calculation = {"expression": "1+1#" + EMOJI * 496, "claimed": "2#" + EMOJI * 398}
    assert (len(calculation["expression"]), len(calculation["claimed"])) == (500, 400)
    r = answer(records, q1, agent="a" * 60, calculation=calculation, text=EMOJI * 500)
    assert r["ok"] is True, r
    entry = r["entries"][0]
    assert prooflog._prepare(entry["kind"], entry["agent"], entry["payload"], entry["tokens"])[1] is None
    assert statuses(add(records, r)) == ["answered"]


def test_the_longest_calculation_is_accepted():
    records, (q1,) = asked(started(), "C1")
    expression, claimed = "1" + " " * 497 + "+1", "2." + "0" * 398
    assert (len(expression), len(claimed)) == (500, 400)
    assert answer(records, q1, calculation={"expression": expression, "claimed": claimed})["ok"] is True


# ---------------------------------------------------------------- answers: admission

def test_an_admitted_assumption_downgrades_the_claim_in_the_records_only():
    claims = [{"ref": "C1", "text": "The car was red.", "status": "supported", "evidence": ["E1"]}]
    before = copy.deepcopy(claims)
    records = started()
    records = add(records, ask(records, claims=claims))
    q1 = state(records)["open"][0]
    r = answer(records, q1, admission=dict(ASSUMPTION))
    payload = {"crossexam": "admission", "round": 1, "role": "advocate", "question": q1, "claim": "C1", "type": "assumption", "text": ASSUMPTION["text"],
               "status": "assumption"}
    assert r == {"ok": True, "question": q1, "claim": "C1", "form": "admission", "status": "admitted", "checks": [],
                 "entries": [{"kind": "message", "agent": "adv1", "payload": payload, "tokens": 0}]}
    s = state(add(records, r))
    assert s["questions"][0]["status"] == "admitted" and s["open"] == [] and s["missing"] == [] and s["skipped"] == 0
    assert s["effects"] == {"C1": {"status": "assumption", "questions": [q1]}}
    assert claims == before


@pytest.mark.parametrize("given,provider", [({}, "unknown"), ({"provider": "weather.office-1"}, "weather.office-1"), ({"provider": "p" * 60}, "p" * 60)])
def test_an_admission_that_the_file_does_not_hold_the_answer_proposes_a_request(given, provider):
    records, (q1,) = asked(started(), "C1")
    r = answer(records, q1, admission=dict(NOT_IN_FILE, **given))
    text = NOT_IN_FILE["text"]
    request = {"key": "crossexam." + q1[:32], "description": text, "provider": provider}
    payload = {"crossexam": "admission", "round": 1, "role": "advocate", "question": q1, "claim": "C1", "type": "not_in_file", "text": text,
               "missing": [text], "request": request}
    assert r == {"ok": True, "question": q1, "claim": "C1", "form": "admission", "status": "admitted", "checks": [], "request": request,
                 "entries": [{"kind": "message", "agent": "adv1", "payload": payload, "tokens": 0}]}
    assert evidence_stop.MissingEvidence(**r["request"]).key == request["key"]
    records = add(records, r)
    assert prooflog.replay(records)["missing"] == [text]
    s = state(records)
    assert s["questions"][0]["status"] == "admitted" and s["missing"] == [text] and s["effects"] == {} and s["skipped"] == 0


@pytest.mark.parametrize("kind", ["assumption", "not_in_file"])
@pytest.mark.parametrize("text", ["", "   ", "x" * 501, "a\x00b", "a\nb", None, 5])
def test_an_admission_needs_printable_text_of_at_most_500_characters(kind, text):
    records, (q1,) = asked(started(), "C1")
    refused(answer(records, q1, admission={"type": kind, "text": text}), "bad_admission")
    assert answer(records, q1, admission={"type": kind, "text": "x" * 500})["ok"] is True
    still_open(records, q1)


@pytest.mark.parametrize("admission", [
    {"type": "guess", "text": "t"}, {"type": None, "text": "t"}, {"type": True, "text": "t"}, dict(NOT_IN_FILE, provider="a b"),
    dict(NOT_IN_FILE, provider="x" * 61), dict(NOT_IN_FILE, provider=5),
])
def test_an_admission_of_another_type_or_with_a_bad_provider_is_refused(admission):
    records, (q1,) = asked(started(), "C1")
    refused(answer(records, q1, admission=admission), "bad_admission")
    still_open(records, q1)


@pytest.mark.parametrize("admission", [ASSUMPTION, NOT_IN_FILE])
def test_an_admission_takes_no_separate_note(admission):
    records, (q1,) = asked(started(), "C1")
    refused(answer(records, q1, admission=admission, text="A note."), "bad_admission")
    assert answer(records, q1, admission=admission, text="")["ok"] is True
    still_open(records, q1)


@pytest.mark.parametrize("form,code", [
    ({"admission": dict(ASSUMPTION, extra=1)}, "bad_admission"), ({"admission": dict(NOT_IN_FILE, extra=1)}, "bad_admission"),
    ({"admission": dict(ASSUMPTION, provider="unknown")}, "bad_admission"), ({"calculation": dict(CALCULATION, extra=1)}, "calculation_invalid"),
])
def test_a_key_that_a_form_does_not_have_is_refused(form, code):
    records, (q1,) = asked(started(), "C1")
    refused(answer(records, q1, **form), code)
    still_open(records, q1)


def test_the_checks_and_the_request_are_copies_of_what_is_in_the_entry():
    records, (q1,) = asked(started(), "C1")
    r = answer(records, q1, citation=CITATION)
    r["checks"][0]["locator"]["page"] = 99
    assert r["entries"][0]["payload"]["locator"] == CITATION["locator"]
    r = answer(records, q1, admission=NOT_IN_FILE)
    r["request"]["description"] = "changed"
    assert r["entries"][0]["payload"]["request"]["description"] == NOT_IN_FILE["text"]


# ---------------------------------------------------------------- which item each citation answer named

def _items():
    """E1 and E3 can be cited: they have bounds and different hashes."""
    return dict(EVIDENCE, E3={"sha256": H2, "bounds": {"kind": "pdf", "lines_per_page": [2]}})


def test_the_state_names_the_item_and_the_hash_of_each_citation_answer():
    records, (q1, q2, q3) = asked(started(limit=3), "C1", "C2", "C3")
    assert state(records)["cited"] == {}
    records = add(records, answer(records, q1, citation=CITATION))
    assert state(records)["cited"] == {q1: {"evidence": "E1", "sha256": H1}}
    records = add(records, answer(records, q2, evidence=_items(), citation=dict(CITATION, evidence="E3"), text="A note."))
    both = {q1: {"evidence": "E1", "sha256": H1}, q2: {"evidence": "E3", "sha256": H2}}
    assert state(records)["cited"] == both
    records = add(records, expire(records, budget_spent=True))
    s = state(records)
    assert s["closed"] is True and s["cited"] == both and [q["status"] for q in s["questions"]] == ["answered", "answered", "unanswered"]


@pytest.mark.parametrize("form", [{"calculation": CALCULATION}, {"admission": ASSUMPTION}, {"admission": NOT_IN_FILE}])
def test_an_answer_that_is_not_a_citation_names_no_item(form):
    records, (q1, q2) = asked(started(), "C1", "C2", evidence_ref="E1")      # the question names E1, the answer does not
    records = add(records, answer(records, q1, **form))
    assert statuses(records)[0] in ("answered", "admitted") and state(records)["cited"] == {}
    records = add(records, answer(records, q2, citation=CITATION))
    assert state(records)["cited"] == {q2: {"evidence": "E1", "sha256": H1}}


@pytest.mark.parametrize("first,cited", [
    ({"citation": CITATION}, {"evidence": "E1", "sha256": H1}), ({"calculation": CALCULATION}, None), ({"admission": ASSUMPTION}, None),
])
def test_a_second_answer_never_changes_the_item_of_the_first_one(first, cited):
    records, (q1,) = asked(started(), "C1")
    one = answer(records, q1, **first)
    two = answer(records, q1, agent="adv2", evidence=_items(), citation=dict(CITATION, evidence="E3"))
    s = state(add(add(records, one), two))
    assert s["ignored"] == 1 and s["cited"] == ({q1: cited} if cited else {})
    assert state(add(records, two))["cited"] == {q1: {"evidence": "E3", "sha256": H2}}       # alone the second one counts


def test_a_skipped_citation_names_no_item():
    records, (q1,) = asked(started(), "C1")
    good = answer(records, q1, citation=CITATION)["entries"][0]
    forged = [_changed(good, round=2), _changed(good, role="critic"), _changed(good, claim="C2"), _changed(good, extra=1), _changed(good, sha256="a1"),
              _changed(good, question="ab" * 32), dict(good, agent="crit1"), dict(good, kind="note")]
    for entry in forged:
        s = state(records + [dict(entry, seq=9)])
        assert s["cited"] == {} and s["skipped"] == 1 and s["open"] == [q1], entry
    assert state(records + [dict(good, seq=9)])["cited"] == {q1: {"evidence": "E1", "sha256": H1}}


# ---------------------------------------------------------------- answers: form, role and question

@pytest.mark.parametrize("forms,code", [
    ({}, "answer_needs_form"), ({"text": "Because I say so."}, "answer_needs_form"),
    ({"citation": CITATION, "calculation": CALCULATION}, "one_form_only"), ({"citation": CITATION, "admission": ASSUMPTION}, "one_form_only"),
    ({"calculation": CALCULATION, "admission": ASSUMPTION}, "one_form_only"),
    ({"citation": CITATION, "calculation": CALCULATION, "admission": ASSUMPTION}, "one_form_only"),
])
def test_an_answer_has_exactly_one_form(forms, code):
    records, (q1,) = asked(started(), "C1")
    refused(answer(records, q1, **forms), code)
    still_open(records, q1)


@pytest.mark.parametrize("who", [dict(role="critic"), dict(role="judge"), dict(role=""), dict(role=None), dict(agent="crit1"), dict(agent="crit2")])
def test_only_an_advocate_who_asked_nothing_can_answer(who):
    records, (q1,) = asked(started(), "C1")
    records, (q2,) = asked(records, "C2", critic="crit2")
    refused(answer(records, q1, citation=CITATION, **who), "answer_by_critic")
    assert state(records)["open"] == [q1, q2]
    assert statuses(add(records, answer(records, q1, citation=CITATION))) == ["answered", "open"]


def test_an_answer_to_something_that_is_not_a_question_here_is_refused():
    records, (q1,) = asked(started(), "C1")
    assert q1.upper() != q1
    for bad in (q1[:63], q1 + "0", q1.upper(), "g" * 64, None, 5, "ab" * 32):
        refused(answer(records, bad, citation=CITATION), "unknown_question")
    still_open(records, q1)


@pytest.mark.parametrize("first", [{"citation": CITATION}, {"calculation": CALCULATION}, {"admission": ASSUMPTION}, {"admission": NOT_IN_FILE}])
def test_a_second_answer_is_refused(first):
    records, (q1,) = asked(started(), "C1")
    records = add(records, answer(records, q1, **first))
    before = state(records)
    refused(answer(records, q1, agent="adv2", calculation=CALCULATION), "already_answered")
    assert state(records) == before


@pytest.mark.parametrize("admitted", [0, 1])
def test_unsupported_wins_over_assumption_and_the_questions_stay_in_the_order_asked(admitted):
    records, (q1,) = asked(started(limit=1), "C1")
    records, (q2,) = asked(records, "C1", ask="where")
    records = add(records, answer(records, (q1, q2)[admitted], admission=ASSUMPTION))
    assert state(records)["effects"]["C1"]["status"] == "assumption"
    records = add(records, expire(records))
    assert state(records)["effects"] == {"C1": {"status": "unsupported", "questions": [q1, q2]}}


# ---------------------------------------------------------------- records and arguments are untrusted

def _question_entry(records):
    return dict(ask(records, claim="C2", text="Why now?")["entries"][0], seq=9)


def _answer_entry(records):
    return dict(answer(records, state(records)["open"][0], citation=CITATION)["entries"][0], seq=9)


def _changed(entry, drop=None, **change):
    entry = copy.deepcopy(entry)
    entry["payload"].update(change)
    entry["payload"].pop(drop, None)
    return entry


def _stale(entry):
    entry = copy.deepcopy(entry)
    entry["payload"]["message"]["text"] = "Why how?"         # the same length, so the token count is right and only the digest is stale
    return entry


def _note(**payload):
    return {"seq": 9, "kind": "note", "agent": "", "payload": payload, "tokens": 0}


BAD_RECORDS = {
    "none": lambda r: None, "number": lambda r: 5, "text": lambda r: "round", "list": lambda r: [1],
    "no kind": lambda r: {"seq": 9, "agent": "", "payload": {"crossexam": "round", "round": 2, "limit": 3}, "tokens": 0},
    "payload is a list": lambda r: {"seq": 9, "kind": "note", "agent": "", "payload": ["round"], "tokens": 0},
    "type is a number": lambda r: _note(crossexam=5), "type is a list": lambda r: _note(crossexam=["round"]), "unknown type": lambda r: _note(crossexam="gossip"),
    "stale digest": lambda r: _stale(_question_entry(r)), "question without a message": lambda r: _changed(_question_entry(r), drop="message"),
    "round out of order": lambda r: _note(crossexam="round", round=3, limit=3), "round again": lambda r: _note(crossexam="round", round=1, limit=3),
    "answer without a form": lambda r: _changed(_answer_entry(r), drop="form"), "answer by a critic": lambda r: _changed(_answer_entry(r), role="critic"),
    "answer to nothing": lambda r: _changed(_answer_entry(r), question="ab" * 32),
}


@pytest.mark.parametrize("name", sorted(BAD_RECORDS))
def test_a_record_that_is_not_well_formed_is_counted_and_changes_nothing(name):
    records, _ = asked(started(limit=3), "C1")
    before = state(records)
    assert before["skipped"] == 0
    assert state(records + [BAD_RECORDS[name](records)]) == dict(before, skipped=1)


@pytest.mark.parametrize("kind", prooflog.KINDS + ("gossip",))     # a kind this module does not know is an ordinary record too
def test_an_ordinary_record_of_the_log_is_passed_over_and_not_counted(kind):
    records, _ = asked(started(limit=3), "C1")
    before = state(records)
    for payload in ({}, {"subject": "C1", "text": "x", "round": 2, "limit": 9, "status": "unsupported", "missing": ["The log"]}):
        ordinary = {"seq": 9, "kind": kind, "agent": "clerk1", "payload": payload, "tokens": 5}
        assert state([ordinary] + records + [ordinary]) == before
        no_kind = {k: v for k, v in ordinary.items() if k != "kind"}
        for bad in (no_kind, dict(ordinary, kind=""), dict(ordinary, kind=None), dict(ordinary, kind=5), dict(ordinary, kind=[kind]),
                    dict(ordinary, payload=None), dict(ordinary, payload=["x"])):
            assert state(records + [bad]) == dict(before, skipped=1), bad


def _closed_note(**change):
    return _note(**dict({"crossexam": "closed", "round": 1, "limit": 3, "unanswered": 0, "reason": "no_open_questions"}, **change))


def _open_log(limit=3, rounds=1):
    """One open question in the last of the started rounds."""
    return asked(started(limit, rounds), "C1")[0]


def _answered_log():
    records = _open_log()
    return add(records, answer(records, state(records)["open"][0], citation=CITATION))


def _closed_log():
    return add(_answered_log(), expire(_answered_log()))


def _unanswered_log():
    """An early closing that was cut off before the closing note."""
    records = _open_log()
    return add(records, {"ok": True, "entries": expire(records, budget_spent=True)["entries"][:1]})


def _full_log():
    records = started(limit=3)
    for n in range(200):
        message = M.make(CASE, n + 1, "crit1", "adv1", "question", claim="C1", ask="why", text="Question %d" % n)["message"]
        records.append({"seq": n + 2, "kind": "message", "agent": "crit1", "tokens": 0,
                        "payload": {"crossexam": "question", "round": 1, "role": "critic", "message": message}})
    return records


def _unanswered_note(records):
    return _note(crossexam="unanswered", question=state(records)["questions"][0]["id"], claim="C1", status="unsupported", round=1, limit=3, reason="budget")


def _calculated(records, **change):
    return _changed(answer(records, state(records)["open"][0], calculation=CALCULATION)["entries"][0], **change)


def _asked_by(name, **kw):
    """A question that was accepted in a log where this name had not answered and nothing was asked or closed."""
    return ask(started(limit=3), critic=name, claim="C2", **kw)["entries"][0]


# name: (a valid log, one forged record for it, the counter it goes to)
FORGED = {
    "closed, a question is open": (_open_log, lambda r: _closed_note(), "skipped"),
    "closed in the last round, a question is open": (lambda: _open_log(1), lambda r: _closed_note(limit=1, reason="round_limit"), "skipped"),
    "question after closing": (_closed_log, lambda r: _asked_by("crit1"), "skipped"),
    "round after closing": (_closed_log, lambda r: _note(crossexam="round", round=2, limit=3), "skipped"),
    "closed after closing": (_closed_log, lambda r: _closed_note(), "skipped"),
    "unanswered, the question was answered": (_answered_log, _unanswered_note, "ignored"),
    "round with another limit": (_open_log, lambda r: _note(crossexam="round", round=2, limit=5), "skipped"),
    "round over the limit": (lambda: _open_log(1), lambda r: _note(crossexam="round", round=2, limit=1), "skipped"),
    "answer by the asker": (_open_log, lambda r: dict(_answer_entry(r), agent="crit1"), "skipped"),
    "question by a name that answered": (_answered_log, lambda r: _asked_by("adv1"), "skipped"),
    "answer as a note": (_open_log, lambda r: dict(_answer_entry(r), kind="note"), "skipped"),
    "round with an agent": (_open_log, lambda r: dict(_note(crossexam="round", round=2, limit=3), agent="adv1"), "skipped"),
    "first round is true": (list, lambda r: _note(crossexam="round", round=True, limit=3), "skipped"),
    "limit is true": (list, lambda r: _note(crossexam="round", round=1, limit=True), "skipped"),
    "answer of an earlier round": (lambda: _open_log(rounds=2), lambda r: _changed(_answer_entry(r), round=1), "skipped"),
    "answer of a later round": (lambda: _open_log(rounds=2), lambda r: _changed(_answer_entry(r), round=3), "skipped"),
    "question of an earlier round": (lambda: _open_log(rounds=2), lambda r: _changed(_question_entry(r), round=1), "skipped"),
    "question of a later round": (lambda: _open_log(rounds=2), lambda r: _changed(_question_entry(r), round=3), "skipped"),
    "result is a number": (_open_log, lambda r: _calculated(r, result=4200), "skipped"),
    "result is missing": (_open_log, lambda r: _calculated(r, drop="result"), "skipped"),
    "result is empty": (_open_log, lambda r: _calculated(r, result=""), "skipped"),
    "result is words": (_open_log, lambda r: _calculated(r, result="a lot"), "skipped"),
    "result is too long": (_open_log, lambda r: _calculated(r, result="9" * 5000), "skipped"),
    "expression is a number": (_open_log, lambda r: _calculated(r, expression=4200), "skipped"),
    "claimed is a number": (_open_log, lambda r: _calculated(r, claimed=4200), "skipped"),
    "hash is short": (_open_log, lambda r: _changed(_answer_entry(r), sha256="a1"), "skipped"),
    "hash is in upper case": (_open_log, lambda r: _changed(_answer_entry(r), sha256=H1.upper()), "skipped"),
    "evidence id is malformed": (_open_log, lambda r: _changed(_answer_entry(r), evidence="E01"), "skipped"),
    "locator has a wrong page": (_open_log, lambda r: _changed(_answer_entry(r), locator={"kind": "pdf", "page": True, "line": 2}), "skipped"),
    "locator is text": (_open_log, lambda r: _changed(_answer_entry(r), locator="page 1"), "skipped"),
    "question over the maximum": (_full_log, lambda r: _asked_by("crit1", text="Question 200"), "ignored"),
    "question asked before": (_open_log, lambda r: ask(started(limit=3), critic="crit2", claim="C1")["entries"][0], "ignored"),
    "note with a control character": (_open_log, lambda r: _changed(_answer_entry(r), text="a\x00b"), "skipped"),
    "note is empty": (_open_log, lambda r: _changed(_answer_entry(r), text=""), "skipped"),
    "note is too long": (_open_log, lambda r: _changed(_answer_entry(r), text="x" * 501), "skipped"),
    "answer by a name that is not valid": (_open_log, lambda r: dict(_answer_entry(r), agent="a b"), "skipped"),
    "closed before the first round": (list, lambda r: _closed_note(round=0, limit=None), "skipped"),
    "closed for the budget, nothing unanswered": (_answered_log, lambda r: _closed_note(reason="budget"), "skipped"),
    "closed with nothing open, one unanswered": (_unanswered_log, lambda r: _closed_note(unanswered=1), "skipped"),
    "closed with a wrong count": (_unanswered_log, lambda r: _closed_note(unanswered=2, reason="budget"), "skipped"),
}


@pytest.mark.parametrize("name", sorted(FORGED))
def test_a_forged_record_is_counted_and_changes_nothing(name):
    build, forge, counter = FORGED[name]
    records = build()
    before = state(records)
    assert before["skipped"] == before["ignored"] == 0
    assert state(records + [forge(records)]) == dict(before, **{counter: 1})


def test_records_in_the_wrong_order_are_counted_and_change_nothing():
    records, (q1,) = asked(started(limit=3), "C1")
    early = [records[0], _answer_entry(records), records[1]]
    assert state(early) == dict(state(records), skipped=1)
    closed = _note(crossexam="closed", round=1, limit=3, unanswered=0, reason="no_open_questions")
    assert state([closed] + records) == dict(state(records), skipped=1)
    assert state([closed]) == dict(state([]), skipped=1)


def test_the_records_argument_must_be_a_list_of_at_most_10000():
    assert _module().MAX_RECORDS == 10000
    assert state([None] * 10000)["skipped"] == 10000
    calls = (_module().state, next_round, ask, lambda r: answer(r, "ab" * 32, citation=CITATION), expire)
    for call in calls:
        for bad in (None, {}, "x", 5, ({},)):
            refused(call(bad), "bad_records")
        refused(call([None] * 10001), "too_many_records")


def test_the_claims_and_the_evidence_have_one_shape_and_at_most_200_entries():
    records, (q1,) = asked(started(), "C1")
    many_claims = [{"ref": "C%d" % n} for n in range(1, 202)]
    many_items = {"E%d" % n: EVIDENCE["E1"] for n in range(1, 202)}
    assert ask(records, claims=many_claims[:200], claim="C2")["ok"] is True
    for bad in (None, "C2", {"ref": "C2"}, [5], [{"text": "no ref"}], many_claims):
        refused(ask(records, claims=bad, claim="C2"), "bad_claims")
    two_hundred = {k: many_items[k] for k in list(many_items)[:200]}
    assert answer(records, q1, evidence=two_hundred, citation=CITATION)["ok"] is True
    for bad in (None, [], "E1", {"E1": 5}, {"E1": {"sha256": "x", "bounds": None}}, {"E1": {"sha256": H1, "bounds": 5}},
                {"E1": dict(EVIDENCE["E1"], note="x")}, many_items):
        refused(ask(records, evidence=bad, claim="C2", evidence_ref="E1"), "bad_evidence")
        refused(answer(records, q1, evidence=bad, citation=CITATION), "bad_evidence")
    still_open(records, q1)


@pytest.mark.parametrize("first,second,status,effects", [
    ({"citation": CITATION}, {"admission": ASSUMPTION}, "answered", False), ({"admission": ASSUMPTION}, {"citation": CITATION}, "admitted", True),
])
def test_the_first_of_two_answers_in_the_log_counts(first, second, status, effects):
    records, (q1,) = asked(started(), "C1")
    one, two = answer(records, q1, **first), answer(records, q1, agent="adv2", **second)
    s = state(add(add(records, one), two))
    assert s["questions"][0]["status"] == status and s["ignored"] == 1 and s["skipped"] == 0
    assert s["effects"] == ({"C1": {"status": "assumption", "questions": [q1]}} if effects else {})


def test_no_argument_of_any_type_makes_a_function_raise():
    X = _module()
    rng = random.Random(2058)
    records, (q1,) = asked(started(limit=3), "C1")
    closed = add(records, expire(records, budget_spent=True))
    junk = [None, True, 0, -1, 1.5, "", "x" * 20000, "E\u00b2", "\u0663\u0664", [], [None, 5], {}, {"a": {"b": [{"c": None}]}}, {"crossexam": []}]
    valid = [records, closed, CLAIMS, EVIDENCE, CITATION, CALCULATION, ASSUMPTION, NOT_IN_FILE, q1, CASE, "crit1", "adv1", "critic", "advocate",
             "C1", "E1", "why", 2, 3, tokens.Budget(1000), tokens.Budget(10, role_caps={})]
    kinds = ["round", "question", "answer", "admission", "unanswered", "closed"]
    fields = ["round", "limit", "role", "message", "question", "claim", "form", "type", "text", "status", "missing", "request", "reason", "unanswered"]

    def pick():
        return copy.deepcopy(rng.choice(junk)) if rng.random() < 0.6 else rng.choice(valid)

    def some_records():
        if rng.random() < 0.3:
            return pick()
        base = rng.choice([[], records, closed])
        return base + [{"seq": pick(), "kind": rng.choice(["note", "message", pick()]), "agent": pick(), "tokens": pick(),
                        "payload": dict({f: pick() for f in rng.sample(fields, rng.randrange(len(fields)))}, crossexam=rng.choice(kinds))}
                       for _ in range(rng.randrange(3))]

    def given(usual):
        """Mostly the usual value, so that the calls also get past the first checks."""
        return {k: pick() if rng.random() < 0.3 else v for k, v in usual.items()}
    question = dict(case=CASE, seq=1, critic="crit2", role="critic", to="adv1", claim="C2", ask="why", text="", evidence_ref=None)
    reply = dict(question=q1, agent="adv1", role="advocate", citation=None, calculation=None, admission=None, text="")
    calls = [lambda: X.round_limit(pick(), pick()), lambda: X.state(some_records()), lambda: X.next_round(some_records(), pick()),
             lambda: X.ask(some_records(), **given(dict(question, claims=CLAIMS, evidence=EVIDENCE))),
             lambda: X.answer(some_records(), **given(dict(reply, evidence=EVIDENCE, **{rng.choice(["citation", "calculation", "admission"]): pick()}))),
             lambda: X.expire(some_records(), budget_spent=pick())]
    for n in range(3000):
        r = calls[n % len(calls)]()
        assert isinstance(r, dict) and type(r["ok"]) is bool, (n, r)


# ---------------------------------------------------------------- the same input gives the same result, and every entry fits the log

def _reversed(value):
    """An equal value with the keys of every dict written in the opposite order."""
    if isinstance(value, dict):
        return {k: _reversed(value[k]) for k in reversed(list(value))}
    return [_reversed(x) for x in value] if isinstance(value, list) else value


def test_equal_arguments_give_equal_results_whatever_the_order_of_the_keys():
    records, (q1, _) = asked(started(limit=1), "C1", "C2", evidence_ref="E1")
    calls = [lambda f: next_round(f([]), 2), lambda f: ask(f(records), f(CLAIMS), f(EVIDENCE), claim="C3", text="Why?", evidence_ref="E2"),
             lambda f: expire(f(records)), lambda f: state(f(add(records, expire(records))))]
    for name, form in (("citation", CITATION), ("calculation", CALCULATION), ("admission", ASSUMPTION), ("admission", NOT_IN_FILE)):
        calls.append(lambda f, name=name, form=form: answer(f(records), q1, evidence=f(EVIDENCE), **{name: f(form)}))
    before = copy.deepcopy((records, CLAIMS, EVIDENCE))
    for n, call in enumerate(calls):
        one, two = call(lambda v: v), call(_reversed)
        assert one["ok"] is True and one == two, n
        assert ([prooflog.canonical(e["payload"]) for e in one.get("entries", [])]
                == [prooflog.canonical(e["payload"]) for e in two.get("entries", [])]), n
    assert (records, CLAIMS, EVIDENCE) == before             # and no call changed what it was given


def test_every_entry_fits_the_proof_log_at_the_largest_sizes():
    name, path, full = "a" * 60, "p" * 512, EMOJI * 500
    evidence = {"E12345678901": {"sha256": H1, "bounds": {"kind": "disk_image", "members": frozenset([path])}}}
    claims = [{"ref": "C12345678901"}]
    records, entries = started(limit=1), []
    question = ask(records, claims, evidence, critic="c" * 60, to=name, claim="C12345678901", ask="what else", text=full, evidence_ref="E12345678901")
    records = add(records, question)
    forms = [dict(citation={"evidence": "E12345678901", "locator": {"kind": "disk_image", "path": path}}, text=full),
             dict(calculation={"expression": "1" + " " * 497 + "+1", "claimed": "2." + "0" * 398}, text=full),
             dict(admission={"type": "assumption", "text": full}), dict(admission={"type": "not_in_file", "text": full, "provider": "p" * 60})]
    for form in forms:
        r = answer(records, question["question"], evidence=evidence, agent=name, **form)
        assert r["ok"] is True, r
        entries += r["entries"]
    entries += question["entries"] + next_round([], 10)["entries"] + expire(records)["entries"]
    assert len(entries) == 8
    for entry in entries:
        assert set(entry) == {"kind", "agent", "payload", "tokens"}
        assert entry["kind"] in prooflog.KINDS and type(entry["tokens"]) is int and entry["tokens"] == 0
        prepared, error = prooflog._prepare(entry["kind"], entry["agent"], entry["payload"], entry["tokens"])
        assert error is None and prepared[1] == entry["agent"], error


def test_the_module_is_plain_code_that_writes_nothing():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    imported, called = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(part for a in node.names for part in a.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            imported.update((node.module or "").split("."))
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.Call):
            called.add(node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", ""))
    assert imported, "the walk must find the imports"
    assert not imported & {"ledger", "prooflog", "proof", "re", "os", "socket", "time", "datetime", "random"}
    assert not called & {"int", "isdigit", "isnumeric", "isdecimal"}


# ---------------------------------------------------------------- a whole cross-examination

def test_a_cross_examination_of_two_claims_from_the_first_round_to_the_end():
    claims = [{"ref": "C1", "status": "supported"}, {"ref": "C2", "status": "supported"}]
    limit = _module().round_limit(tokens.Budget(100, role_caps={"critic": 20, "advocate": 30}), 10)["limit"]
    assert limit == 2
    records = add([], next_round([], limit))
    ids = []

    def put(**kw):
        nonlocal records
        r = ask(records, claims, seq=len(records) + 1, **kw)
        records = add(records, r)
        ids.append(r["question"])
    put(claim="C1", ask="where", text="Which page says it was red?", evidence_ref="E1")
    put(claim="C2", ask="why", critic="crit2")
    records = add(records, answer(records, ids[0], citation=CITATION))
    records = add(records, answer(records, ids[1], admission=ASSUMPTION))
    records = add(records, next_round(records, limit))
    put(claim="C1", ask="how much", text="What is the total?")
    put(claim="C1", ask="what else", critic="crit2")
    records = add(records, answer(records, ids[2], agent="adv2", calculation=CALCULATION))
    records = add(records, expire(records))
    assert [set(r) for r in records] == [{"seq", "kind", "agent", "payload", "tokens"}] * len(records)
    assert [r["seq"] for r in records] == list(range(1, 12))
    s = state(records)
    assert (s["round"], s["limit"], s["closed"], s["reason"], s["open"]) == (2, 2, True, "round_limit", [])
    assert [(q["id"], q["status"]) for q in s["questions"]] == list(zip(ids, ("answered", "admitted", "answered", "unanswered")))
    assert s["effects"] == {"C2": {"status": "assumption", "questions": [ids[1]]}, "C1": {"status": "unsupported", "questions": [ids[3]]}}
    assert (s["skipped"], s["ignored"], s["missing"]) == (0, 0, [])
