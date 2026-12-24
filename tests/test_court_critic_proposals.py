"""Synthetic critic output crosses the existing question gate, never the proof gate."""
import copy

import pytest

from core.court import critic_proposals as P, crossexam

CASE = "3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c"
CLAIMS = [{"ref": "C1"}, {"ref": "C2"}]
EVIDENCE = {"E1": {"sha256": "a1" * 32, "bounds": {"kind": "pdf", "lines_per_page": [2]}}}
PROPOSAL = {"claim": "C1", "ask": "how", "text": "How was the 12% increase calculated?", "evidence_ref": "E1"}
ANOTHER = {"claim": "C2", "ask": "what if", "text": "What if the denominator is from another year?"}


def accept(records, proposals, **kwargs):
    params = dict(case=CASE, seq=2, critic="crit1", role="critic", to="adv1", limit=5)
    params.update(kwargs)
    return P.accept_questions(records, CLAIMS, EVIDENCE, proposals, **params)


def test_critic_can_raise_specific_different_questions_through_existing_gate():
    records = crossexam.next_round([], 1)["entries"]
    proposals = [PROPOSAL, ANOTHER]
    before = copy.deepcopy((records, proposals, CLAIMS, EVIDENCE))
    result = accept(records, proposals)
    assert result["ok"]
    assert result["refused"] == []
    assert len(result["accepted"]) == 2
    assert (records, proposals, CLAIMS, EVIDENCE) == before
    first, second = result["entries"]
    assert first == crossexam.ask(
        records, CLAIMS, EVIDENCE, case=CASE, seq=2, critic="crit1",
        role="critic", to="adv1", **PROPOSAL
    )["entries"][0]
    assert second == crossexam.ask(
        records + [first], CLAIMS, EVIDENCE, case=CASE, seq=3,
        critic="crit1", role="critic", to="adv1", **ANOTHER
    )["entries"][0]
    replay = records + result["entries"]
    state = crossexam.state(replay)
    assert state["open"] == [q["question"] for q in result["accepted"]]
    assert state["skipped"] == state["ignored"] == 0
    assert state["effects"] == {}  # raising a challenge does not downgrade a claim
    assert crossexam.state(records)["open"] == []  # no write occurred
    assert accept(records, proposals) == result  # same log, same digests


def test_questions_remain_subject_to_the_existing_answer_and_expire_checks():
    records = crossexam.next_round([], 1)["entries"]
    result = accept(records, [PROPOSAL, ANOTHER])
    records += result["entries"]
    q1, q2 = [q["question"] for q in result["accepted"]]
    bad = crossexam.answer(records, EVIDENCE, question=q1, agent="adv1", role="advocate",
                           calculation={"expression": "6 * 7", "claimed": "41"})
    assert bad["error"] == "calculation_wrong"
    assert q1 in crossexam.state(records)["open"]
    good = crossexam.answer(records, EVIDENCE, question=q1, agent="adv1", role="advocate",
                            calculation={"expression": "6 * 7", "claimed": "42"})
    records += good["entries"]
    closed = crossexam.expire(records)
    assert closed["unanswered"] == [q2]
    assert crossexam.state(records + closed["entries"])["effects"] == {
        "C2": {"status": "unsupported", "questions": [q2]}
    }


def test_unknown_refs_bad_ask_and_duplicates_get_counted_not_logged():
    records = crossexam.next_round([], 2)["entries"]
    result = accept(records, [
        PROPOSAL, dict(PROPOSAL, text=PROPOSAL["text"].upper() + "  "),
        dict(PROPOSAL, claim="C99"), dict(PROPOSAL, evidence_ref="E99"),
        dict(PROPOSAL, ask="execute"),
    ])
    assert [q["index"] for q in result["accepted"]] == [0]
    assert result["refused"] == [
        {"index": 1, "error": "duplicate_question"},
        {"index": 2, "error": "unknown_claim"},
        {"index": 3, "error": "unknown_evidence"},
        {"index": 4, "error": "bad_ask"},
    ]
    assert len(result["entries"]) == 1
    # Deduplication must also apply against previously accepted questions.
    old = accept(records + result["entries"], [PROPOSAL], seq=3)
    assert old["refused"] == [{"index": 0, "error": "duplicate_question"}]
    assert old["entries"] == []


@pytest.mark.parametrize("proposal", [
    None, "question", {}, dict(PROPOSAL, role="judge"), dict(PROPOSAL, case=CASE),
    dict(PROPOSAL, seq=3), dict(PROPOSAL, tokens=1), dict(PROPOSAL, to="outside"),
    dict(PROPOSAL, permission="write"), dict(PROPOSAL, text="   "),
    dict(PROPOSAL, text="x" * 501), dict(PROPOSAL, claim=1),
    dict(PROPOSAL, ask=[]), dict(PROPOSAL, evidence_ref=None),
    {"claim": "C1", "ask": "why"},
])
def test_malformed_or_privilege_related_proposals_are_refused(proposal):
    result = accept(crossexam.next_round([], 1)["entries"], [proposal])
    assert result["refused"] == [{"index": 0, "error": "bad_proposal"}]
    assert result["accepted"] == result["entries"] == []


@pytest.mark.parametrize("kwargs, code", [
    ({"limit": 0}, "too_many_proposals"),
    ({"limit": True}, "bad_limit"),
    ({"limit": P.MAX_BATCH + 1}, "bad_limit"),
    ({"limit": -1}, "bad_limit"),
    ({"role": "advocate"}, "not_a_critic"),
    ({"case": "wrong"}, "bad_case"),
    ({"critic": ""}, "bad_name"),
    ({"to": "https://example.com"}, "bad_name"),
    ({"seq": True}, "bad_seq"),
    ({"seq": crossexam.MAX_SEQ + 1}, "bad_seq"),
])
def test_trusted_parameters_must_still_be_valid(kwargs, code):
    assert accept(crossexam.next_round([], 1)["entries"], [PROPOSAL], **kwargs) == {
        "ok": False, "error": code
    }


def test_cannot_use_proposals_to_start_a_round_or_reopen_a_closed_one():
    assert accept([], [PROPOSAL])["error"] == "round_not_started"
    started = crossexam.next_round([], 1)["entries"]
    closed = started + crossexam.expire(started)["entries"]
    assert accept(closed, [PROPOSAL])["error"] == "closed"
    assert accept({}, [PROPOSAL])["error"] == "bad_records"


def test_an_agent_which_already_answered_cannot_become_a_critic():
    started = crossexam.next_round([], 2)["entries"]
    result = accept(started, [PROPOSAL])
    records = started + result["entries"]
    records += crossexam.answer(
        records, EVIDENCE, question=result["accepted"][0]["question"],
        role="advocate", agent="adv1", admission={"type": "assumption", "text": "No data"}
    )["entries"]
    outcome = accept(records, [ANOTHER], critic="adv1", to="adv2", seq=4)
    assert outcome["entries"] == []
    assert outcome["refused"] == [{"index": 0, "error": "not_a_critic"}]


def test_batch_must_be_a_list_within_its_allowance():
    records = crossexam.next_round([], 1)["entries"]
    assert accept(records, {})["error"] == "bad_proposals"
    assert accept(records, [PROPOSAL, ANOTHER], limit=1)["error"] == "too_many_proposals"
    assert accept(records, [], limit=0) == {"ok": True, "accepted": [], "refused": [], "entries": []}
    assert accept(records, [PROPOSAL, ANOTHER], seq=crossexam.MAX_SEQ)["error"] == "bad_seq"


def test_accepted_questions_are_sequenced_without_gaps_after_refusals():
    records = crossexam.next_round([], 1)["entries"]
    result = accept(records, [PROPOSAL, dict(PROPOSAL, claim="C99"), ANOTHER])
    assert [q["index"] for q in result["accepted"]] == [0, 2]
    assert [e["payload"]["message"]["seq"] for e in result["entries"]] == [2, 3]


def test_case_question_ceiling_applies_to_the_pending_batch(monkeypatch):
    records = crossexam.next_round([], 1)["entries"]
    monkeypatch.setattr(crossexam, "MAX_QUESTIONS", 1)
    result = accept(records, [PROPOSAL, ANOTHER])
    assert len(result["entries"]) == 1
    assert result["refused"] == [{"index": 1, "error": "too_many_questions"}]


def test_log_ceiling_cannot_be_exceeded_by_a_pending_batch(monkeypatch):
    records = crossexam.next_round([], 1)["entries"]
    monkeypatch.setattr(crossexam, "MAX_RECORDS", 2)
    assert accept(records, [PROPOSAL, ANOTHER]) == {"ok": False, "error": "too_many_records"}
    assert len(records) == 1
