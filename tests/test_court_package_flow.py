"""Package flow (#2058): when a package may be split, when it must stop, when fusion may start. Pure code over ledger claims and proof log records."""
import copy
import inspect
import random

import pytest

import json

from core.court import crossexam as X
from core.court import ledger, prooflog
from core.court import package_flow as C

PKG = {"id": "p1", "claims": ["C1", "C2"]}


def claims(**kw):
    base = [{"ref": "C1", "status": "supported", "evidence": ["E1", "E2"]}, {"ref": "C2", "status": "supported", "evidence": ["E1"]}]
    return base


class Log:
    def __init__(self):
        self.records = []

    def add(self, kind, payload):
        self.records.append({"seq": len(self.records) + 1, "kind": kind, "agent": "", "payload": payload, "tokens": 0})
        return self

    def numbers(self, claim, ok=True, checked=0):
        return self.add("check", {"checker": "numbers", "subject": claim, "ok": ok, "detail": {"checked": checked}})

    def locator(self, claim, ref, ok=True):
        return self.add("check", {"checker": "quote", "subject": claim, "ok": ok, "detail": {"ref": ref, "start": 0, "end": 5}})

    def question(self, qid, claim):
        return self.add("message", {"crossexam": "question", "round": 1, "message": {"digest": qid, "claim": claim}})

    def answer(self, qid, claim="C1", **more):
        return self.add("message", dict({"crossexam": "answer", "question": qid, "claim": claim}, **more))

    def admission(self, qid, claim, kind, missing=None):
        pay = {"crossexam": "admission", "question": qid, "claim": claim, "type": kind}
        if missing is not None:
            pay["missing"] = missing
        return self.add("message", pay)

    def unanswered(self, qid, claim):
        return self.add("note", {"crossexam": "unanswered", "question": qid, "claim": claim, "status": "unsupported"})

    def conclusion(self, basis, package="p1"):
        return self.add("note", {"package": package, "conclusion": "the conclusion", "basis": basis})

    def replication(self, result, package="p1"):
        return self.add("note", {"package": package, "replication": result})

    def done(self, package, how):
        return self.add("note", {"package": package, "closure": how, "missing": []})


def good():
    log = Log()
    for c in ("C1", "C2"):
        log.numbers(c)
    for c, e in (("C1", "E1"), ("C1", "E2"), ("C2", "E1")):
        log.locator(c, e)
    log.conclusion(["C1", "C2"])
    return log


def codes(out):
    return [(r["code"], r["claim"], r["ref"], r["detail"]) for r in out["reasons"]]


def closure(log, package=PKG, cl=None):
    return C.package_closure(package, cl if cl is not None else claims(), log.records)


# ---------------------------------------------------------------- closed

def test_a_package_is_closed_when_every_criterion_holds():
    out = closure(good())
    assert out == {"ok": True, "closed": True, "reasons": [], "assumptions": [], "supported": ["C1", "C2"]}


def test_nothing_in_the_log_means_open_for_every_reason_that_applies():
    out = closure(Log())
    assert out["closed"] is False
    assert codes(out) == [("figures_not_checked", "C1", "", ""), ("figures_not_checked", "C2", "", ""), ("no_locator", "C1", "E1", ""), ("no_locator", "C1", "E2", ""),
                          ("no_locator", "C2", "E1", ""), ("no_conclusion", "", "", "")]


# ---------------------------------------------------------------- criterion 1: figures

def test_every_figure_must_be_verified():
    log = good()
    log.numbers("C3", ok=False)
    assert closure(log)["closed"] is True                                                 # a claim of another package changes nothing
    log.numbers("C1", ok="yes")
    assert codes(closure(log)) == [("check_not_passed", "C1", "", "")]                   # only an exact true passes
    log.numbers("C1")
    assert codes(closure(log)) == [("check_not_passed", "C1", "", "")]                   # a later pass does not undo it, as in closure.py


def test_only_the_form_of_the_gate_counts():
    good_detail = {"checked": 1}
    for detail, tokens, extra in (({"checked": -1}, 0, {}), ({"checked": True}, 0, {}), ({}, 0, {}), (good_detail, 5, {}),
                                  (good_detail, 0, {"more": 1})):
        log = Log().add("check", {"checker": "numbers", "subject": "C1", "ok": True, "detail": detail, **extra})
        log.records[-1]["tokens"] = tokens
        log.numbers("C2").locator("C1", "E1").locator("C1", "E2").locator("C2", "E1").conclusion(["C1"])
        assert ("figures_not_checked", "C1", "", "") in codes(closure(log)), (detail, tokens, extra)
    for bad in ({"ref": "E2", "start": 5, "end": 5}, {"ref": "E2", "start": -1, "end": 5}, {"ref": "x", "start": 0, "end": 5},
                {"ref": "E2"}):
        log = Log().numbers("C1").numbers("C2").locator("C1", "E1").locator("C2", "E1").conclusion(["C1"])
        log.add("check", {"checker": "quote", "subject": "C1", "ok": True, "detail": bad})
        assert ("no_locator", "C1", "E2", "") in codes(closure(log)), bad


# ---------------------------------------------------------------- criterion 2: evidence and locators

def test_every_claim_must_cite_evidence_with_a_checked_locator():
    log = good()
    log.records = [r for r in log.records if r["payload"].get("detail", {}).get("ref") != "E2"]
    assert codes(closure(log)) == [("no_locator", "C1", "E2", "")]
    log.locator("C1", "E2")
    assert closure(log)["closed"] is True
    log.locator("C1", "E2", ok=1)
    assert codes(closure(log)) == [("check_not_passed", "C1", "", "")]
    log = good()
    cl = claims()
    cl[1]["evidence"] = ["E1", "E3"]
    assert codes(closure(log, cl=cl)) == [("no_locator", "C2", "E3", "")]
    cl[1]["evidence"] = []
    assert codes(closure(log, cl=cl)) == [("no_evidence", "C2", "", "")]
    log.add("check", {"claim": "C1", "kind": "locator", "ref": "bad", "ok": True})
    log.add("check", {"claim": "C1", "kind": "quote", "ref": "E9", "ok": False})
    assert closure(log)["closed"] is True and codes(closure(log, cl=claims())) == []


# ---------------------------------------------------------------- claims and assumptions

def test_unsupported_unknown_and_assumed_claims():
    cl = claims()
    cl[0]["status"] = "unsupported"
    out = closure(good(), cl=cl)
    assert ("claim_unsupported", "C1", "", "") in codes(out) and out["supported"] == ["C2"] and out["closed"] is False
    cl[0]["status"] = "assumption"
    out = closure(good(), cl=cl)
    assert out["assumptions"] == ["C1"] and out["supported"] == ["C2"] and codes(out) == [("conclusion_rests_on_assumption", "C1", "", "")]
    log = good()
    log.records[-1]["payload"]["basis"] = ["C2"]
    assert closure(log, cl=cl) == {"ok": True, "closed": True, "reasons": [], "assumptions": ["C1"], "supported": ["C2"]}        # listed, not hidden, and not the basis
    out = closure(good(), cl=claims()[:1])
    assert ("unknown_claim", "C2", "", "") in codes(out) and out["supported"] == ["C1"]
    assert codes(closure(Log(), {"id": "p", "claims": []}, ))[0][0] == "no_claims"


def test_an_admission_of_an_assumption_removes_the_claim_from_the_checks_and_from_the_basis():
    log = good()
    log.question("q1", "C1")
    log.admission("q1", "C1", "assumption")
    out = closure(log)
    assert out["assumptions"] == ["C1"] and codes(out) == [("conclusion_rests_on_assumption", "C1", "", "")]
    bare = Log()
    bare.numbers("C2").locator("C2", "E1").question("q1", "C1").admission("q1", "C1", "assumption").conclusion(["C2"])
    assert closure(bare)["closed"] is True and closure(bare)["assumptions"] == ["C1"]


# ---------------------------------------------------------------- criterion 3: critic questions

def test_no_critic_question_may_be_open():
    log = good()
    log.question("q1", "C1")
    assert codes(closure(log)) == [("question_open", "C1", "", "q1")]
    log.answer("q1")
    assert closure(log)["closed"] is True
    log.question("q2", "C2")
    log.question("q3", "C3")                                                                # another package's claim
    log.question("q4", "C1")
    log.answer("q4", "C1")
    assert codes(closure(log)) == [("question_open", "C2", "", "q2")]
    log.add("message", {"crossexam": "question", "message": "not a dict"})
    log.add("message", {"crossexam": "question", "message": {"digest": 5, "claim": "C1"}})
    log.add("message", {"crossexam": "answer", "question": 5})
    assert codes(closure(log)) == [("question_open", "C2", "", "q2")]


def test_a_question_left_unanswered_at_the_round_limit_leaves_its_claim_unsupported():
    log = good()
    log.question("q1", "C1")
    log.unanswered("q1", "C1")
    assert codes(closure(log)) == [("unsupported_after_round_limit", "C1", "", "q1")]
    other = good()
    other.unanswered("q9", "C3")
    other.add("note", {"crossexam": "unanswered", "question": 7, "claim": "C1"})
    assert closure(other)["closed"] is True


def test_an_admission_that_the_file_lacks_something_keeps_the_package_open_and_names_it():
    log = good()
    log.question("q1", "C1")
    log.admission("q1", "C1", "not_in_file", ["the original recording", "the date of the copy"])
    assert codes(closure(log)) == [("missing_evidence", "C1", "", "the original recording; the date of the copy")]
    log2 = good()
    log2.question("q1", "C1").admission("q1", "C1", "not_in_file")
    log2.question("q2", "C2").admission("q2", "C2", "not_in_file", ["x" * 500] + ["y"] * 60)
    out = codes(closure(log2))
    assert out[0] == ("missing_evidence", "C1", "", "q1") and out[1][3].startswith("x" * 400 + "; y") and len(out[1][3].split("; ")) == 50
    log3 = good()
    log3.question("q1", "C3").admission("q1", "C3", "not_in_file", ["other package"])
    assert closure(log3)["closed"] is True


# ---------------------------------------------------------------- criterion 4: the conclusion

def test_the_conclusion_must_exist_belong_to_the_package_and_rest_on_its_claims():
    log = good()
    log.records.pop()
    assert codes(closure(log)) == [("no_conclusion", "", "", "")]
    for bad in ([], "C1", None, ["bad"], [5]):
        log.conclusion(bad)
        assert codes(closure(log)) == [("no_conclusion", "", "", "")], bad
    log.conclusion(["C1"], package="other")
    assert codes(closure(log)) == [("no_conclusion", "", "", "")]
    log.conclusion(["C1", "C9"])
    assert codes(closure(log)) == [("conclusion_outside_package", "C9", "", "")]
    log.conclusion(["C2"])
    assert closure(log)["closed"] is True                                                 # the latest conclusion wins, and may use only some claims
    log.add("note", {"conclusion": "no package"})
    assert closure(log)["closed"] is True


# ---------------------------------------------------------------- criterion 5: replication

def test_an_independent_replication_where_the_case_requires_it():
    pkg = dict(PKG, replication="required")
    log = good()
    assert codes(closure(log, pkg)) == [("replication_missing", "", "", "")] and closure(log)["closed"] is True
    log.replication("disagree")
    assert codes(closure(log, pkg)) == [("replication_disagrees", "", "", "")]
    log.replication("agree", package="other")
    assert codes(closure(log, pkg)) == [("replication_disagrees", "", "", "")]
    log.replication("agree")
    assert closure(log, pkg)["closed"] is True
    log.replication("maybe")
    assert codes(closure(log, pkg)) == [("replication_disagrees", "", "", "")]


# ---------------------------------------------------------------- two packages in one log: only the notes of a package count for it (#2244)

P1, P2 = ({"id": "p1", "claims": ["C1"], "replication": "required"}, {"id": "p2", "claims": ["C2"], "replication": "required"})
TWO = [{"ref": "C1", "status": "supported", "evidence": ["E1"]}, {"ref": "C2", "status": "supported", "evidence": ["E2"]}]


def two_checked():
    return Log().numbers("C1").locator("C1", "E1").numbers("C2").locator("C2", "E2")


def assert_closed(log, *packages):
    for pkg in packages:
        assert codes(closure(log, pkg, TWO)) == [] and closure(log, pkg, TWO)["closed"] is True, pkg["id"]
        assert C.decide(pkg, TWO, log.records, 0)["state"] == "closed", pkg["id"]
        assert C.may_split(pkg, TWO, log.records) == {"ok": True, "split": False, "reason": "already_closed"}, pkg["id"]


@pytest.mark.parametrize("order", [(P1, P2), (P2, P1)], ids=["p1-first", "p2-first"])
def test_two_packages_are_both_closed_whichever_wrote_its_conclusion_last(order):
    log = two_checked()
    for pkg in order:
        log.conclusion(pkg["claims"], package=pkg["id"])
    assert_closed(log, *(dict(pkg, replication="none") for pkg in order))


@pytest.mark.parametrize("order", [(P1, P2), (P2, P1)], ids=["p1-first", "p2-first"])
def test_two_packages_are_both_closed_whichever_was_replicated_last(order):
    log = two_checked()
    for pkg in order:
        log.conclusion(pkg["claims"], package=pkg["id"])
    for pkg in order:
        log.replication("agree", package=pkg["id"])
    assert_closed(log, *order)


def test_a_note_of_another_package_never_stands_in_and_never_hides_a_disagreement():
    log = two_checked().conclusion(["C2"], package="p2").replication("agree", package="p2")
    assert codes(closure(log, P1, TWO)) == [("no_conclusion", "", "", ""), ("replication_missing", "", "", "")]
    log = two_checked().conclusion(["C1"]).replication("disagree").replication("agree", package="p2")
    assert codes(closure(log, P1, TWO)) == [("replication_disagrees", "", "", "")]
    assert C.decide(P1, TWO, log.records, 0)["report"] == {"verdict": "cannot decide", "missing": ["replication disagrees"]}


def test_the_latest_note_of_the_same_package_still_counts_even_when_it_is_malformed():
    log = two_checked().conclusion(["C1"]).replication("agree")
    assert_closed(log, P1)
    log.conclusion("C1")
    assert codes(closure(log, P1, TWO)) == [("no_conclusion", "", "", "")]
    log.conclusion(["C1"]).add("note", {"package": "p1", "conclusion": "no basis"})
    assert codes(closure(log, P1, TWO)) == [("no_conclusion", "", "", "")]
    log.conclusion(["C2"])
    assert codes(closure(log, P1, TWO)) == [("conclusion_outside_package", "C2", "", "")]
    log.conclusion(["C1"]).replication("maybe")
    assert codes(closure(log, P1, TWO)) == [("replication_disagrees", "", "", "")]


@pytest.mark.parametrize("package", [5, None, ["p1"], {"a": 1}, True, ""], ids=repr)
def test_a_note_whose_package_is_not_the_id_of_a_package_changes_nothing(package):
    log = two_checked().conclusion(["C1"]).replication("agree")
    log.conclusion(["C2"], package=package)
    assert_closed(log, P1)
    log.replication("disagree", package=package)
    assert_closed(log, P1)


def test_fusion_reads_only_the_closure_notes_and_not_the_conclusions_or_replications():
    sides = {"advocates": ["p1"], "critics": ["p2"], "bench": ["b1"]}
    log = Log().conclusion(["C1"]).done("p1", "closed").replication("disagree").conclusion(["C2"], package="p2").done("p2", "stopped").replication("agree", package="p2").conclusion([])
    out = C.fusion_status(sides, log.records)
    assert out == C.fusion_status(sides, Log().done("p1", "closed").done("p2", "stopped").records)
    assert out["sides"]["advocates"]["closed"] == ["p1"] and out["sides"]["critics"]["stopped"] == ["p2"] and out["sides"]["bench"]["waiting"] == ["b1"]


# ---------------------------------------------------------------- a package closes step by step

def test_a_package_closes_step_by_step_as_the_log_grows():
    log, seen = Log(), []
    steps = [lambda: log.numbers("C1"), lambda: log.numbers("C2"), lambda: log.locator("C1", "E1"), lambda: log.locator("C1", "E2"), lambda: log.locator("C2", "E1"),
             lambda: log.question("q1", "C2"), lambda: log.conclusion(["C1", "C2"]), lambda: log.answer("q1", "C2")]
    for step in steps:
        step()
        seen.append(len(closure(log)["reasons"]))
    assert seen == [5, 4, 3, 2, 1, 2, 1, 0]               # each step removes one reason; the open question adds one; the answer and the conclusion remove theirs
    assert closure(log)["closed"] is True


# ---------------------------------------------------------------- never split what is atomic or closed

def test_a_package_is_split_only_while_it_is_open_work():
    assert C.may_split(PKG, claims(), Log().records) == {"ok": True, "split": True, "reason": "open"}
    assert C.may_split(PKG, claims(), good().records) == {"ok": True, "split": False, "reason": "already_closed"}
    for unit in ("checker_call", "citation"):
        assert C.may_split(dict(PKG, unit=unit), claims(), Log().records) == {"ok": True, "split": False, "reason": "atomic_unit"}
    assert C.may_split(dict(PKG, unit="work"), claims(), Log().records)["split"] is True
    assert C.may_split({"id": "p"}, claims(), [])["error"] == "bad_package"


# ---------------------------------------------------------------- stop: cannot decide, with the exact list

def test_decide_closed_open_or_stop():
    done = C.decide(PKG, claims(), good().records, 0)
    assert done == {"ok": True, "state": "closed", "reasons": [], "payload": {"package": "p1", "closure": "closed", "missing": []}}
    log = Log()
    log.numbers("C1").numbers("C1", ok=False).numbers("C2").locator("C1", "E1").locator("C2", "E1").question("q1", "C1").conclusion(["C1", "C2"])
    still = C.decide(PKG, claims(), log.records, 1)
    assert still["state"] == "open" and still["payload"] is None and len(still["reasons"]) == 3
    stop = C.decide(PKG, claims(), log.records, 0)
    assert stop["state"] == "stop" and stop["report"]["verdict"] == "cannot decide"
    assert stop["report"]["missing"] == ["C1: check not passed", "C1: no locator E2", "C1: question open (q1)"]
    assert stop["payload"] == {"package": "p1", "closure": "stopped", "missing": stop["report"]["missing"]}
    for bad in (-1, True, 1.5, "1", None, 10 ** 12 + 1):
        assert C.decide(PKG, claims(), log.records, bad) == {"ok": False, "error": "bad_budget"}
    assert C.decide(PKG, claims(), log.records, 10 ** 12)["state"] == "open"


def test_the_stop_report_lists_at_most_fifty_things_and_never_says_guilty_or_proven():
    many = [{"ref": "C%d" % i, "status": "unsupported", "evidence": []} for i in range(1, 61)]
    pkg = {"id": "big", "claims": [c["ref"] for c in many]}
    stop = C.decide(pkg, many, [], 0)
    assert stop["state"] == "stop" and len(stop["report"]["missing"]) == 50 and len(stop["reasons"]) > 60
    text = " ".join(stop["report"]["missing"]).lower() + stop["report"]["verdict"]
    assert "guilty" not in text and "proven" not in text.replace("cannot decide", "")
    assert C.decide(dict(pkg, claims=[]), [], [], 0)["report"]["missing"] == ["no claims", "no conclusion"]


def test_a_stop_is_recorded_and_fusion_then_counts_the_package_as_done():
    log = Log()
    stop = C.decide(PKG, claims(), log.records, 0)
    log.add("note", stop["payload"])
    status = C.fusion_status({"advocates": ["p1"], "critics": ["k1"], "bench": ["b1"]}, log.records)
    assert status["sides"]["advocates"] == {"ready": True, "closed": [], "stopped": ["p1"], "waiting": []} and status["court_ready"] is False


# ---------------------------------------------------------------- fusion

def test_fusion_starts_for_a_side_when_all_its_packages_are_closed_or_stopped_and_for_the_court_when_all_three_are():
    sides = {"advocates": ["a1", "a2"], "critics": ["c1"], "bench": ["b1"]}
    log = Log()
    out = C.fusion_status(sides, log.records)
    assert out["court_ready"] is False and out["sides"]["advocates"] == {"ready": False, "closed": [], "stopped": [], "waiting": ["a1", "a2"]}
    log.done("a1", "closed")
    assert C.fusion_status(sides, log.records)["sides"]["advocates"] == {"ready": False, "closed": ["a1"], "stopped": [], "waiting": ["a2"]}
    log.done("a2", "stopped").done("c1", "closed")
    out = C.fusion_status(sides, log.records)
    assert [out["sides"][s]["ready"] for s in C.SIDES] == [True, True, False] and out["court_ready"] is False
    log.done("b1", "closed")
    assert C.fusion_status(sides, log.records)["court_ready"] is True
    log.done("a1", "stopped")
    assert C.fusion_status(sides, log.records)["sides"]["advocates"]["stopped"] == ["a1", "a2"]            # the latest note wins
    log.add("note", {"package": "b1", "closure": "maybe"})
    log.add("note", {"package": 5, "closure": "closed"})
    log.add("check", {"package": "c1", "closure": "stopped"})
    assert C.fusion_status(sides, log.records)["court_ready"] is True


@pytest.mark.parametrize("sides", [None, [], {}, {"advocates": ["a"], "critics": ["c"]}, {"advocates": ["a"], "critics": ["c"], "bench": ["b"], "extra": ["x"]},
                                   {"advocates": [], "critics": ["c"], "bench": ["b"]}, {"advocates": "a", "critics": ["c"], "bench": ["b"]},
                                   {"advocates": ["a", "a"], "critics": ["c"], "bench": ["b"]}, {"advocates": ["a"], "critics": ["a"], "bench": ["b"]},
                                   {"advocates": ["bad id"], "critics": ["c"], "bench": ["b"]}, {"advocates": [5], "critics": ["c"], "bench": ["b"]},
                                   {"advocates": ["a%d" % i for i in range(201)], "critics": ["c"], "bench": ["b"]}])
def test_bad_sides_are_refused(sides):
    assert C.fusion_status(sides, [])["error"] == "bad_sides"


def test_the_edges_of_the_sides():
    big = {"advocates": ["a%d" % i for i in range(200)], "critics": ["c"], "bench": ["b"]}
    assert C.fusion_status(big, [])["ok"] is True
    assert C.fusion_status({"advocates": ["a" * 64], "critics": ["c"], "bench": ["b"]}, [])["ok"] is True
    assert C.fusion_status({"advocates": ["a" * 65], "critics": ["c"], "bench": ["b"]}, [])["ok"] is False


# ---------------------------------------------------------------- inputs

@pytest.mark.parametrize("bad", [None, "p", [], {}, {"id": "p"}, {"claims": []}, {"id": "bad id", "claims": []}, {"id": "p", "claims": "C1"}, {"id": "p", "claims": ["x"]},
                                 {"id": "p", "claims": ["C1", "C1"]}, {"id": "p", "claims": ["C%d" % i for i in range(1, 202)]}, {"id": "p", "claims": [], "unit": "big"},
                                 {"id": "p", "claims": [], "replication": "maybe"}, {"id": "p", "claims": [], "extra": 1}, {"id": 5, "claims": []}, {"id": "p", "claims": ["C1234567890"]}])
def test_a_bad_package_is_refused(bad):
    assert C.package_closure(bad, [], []) == {"ok": False, "error": "bad_package"}


def test_the_edges_of_the_package_and_the_claims():
    refs = ["C%d" % i for i in range(1, 201)]
    cl = [{"ref": r, "status": "unsupported"} for r in refs]
    assert C.package_closure({"id": "p", "claims": refs}, cl, [])["ok"] is True
    assert C.package_closure({"id": "p" * 64, "claims": ["C123456789"]}, [], [])["ok"] is True
    assert C.package_closure({"id": "p" * 65, "claims": []}, [], [])["ok"] is False
    assert C.package_closure(PKG, cl + [{"ref": "C201", "status": "unsupported"}], [])["error"] == "bad_claims"
    assert C.package_closure({"id": "p", "claims": ["C2", "C10", "C1"]}, [], [])["reasons"][0] == {"code": "unknown_claim", "claim": "C1", "ref": "", "detail": ""}


@pytest.mark.parametrize("bad", [None, "x", {}, [1], [{}], [{"ref": "C1"}], [{"ref": "C1", "status": "maybe"}], [{"ref": "x", "status": "supported"}],
                                 [{"ref": "C1", "status": "supported"}, {"ref": "C1", "status": "supported"}], [{"ref": "C1", "status": "supported", "evidence": "E1"}],
                                 [{"ref": "C1", "status": "supported", "evidence": ["x"]}], [{"ref": "C1", "status": "supported", "evidence": ["E%d" % i for i in range(201)]}]])
def test_bad_claims_are_refused(bad):
    assert C.package_closure(PKG, bad, []) == {"ok": False, "error": "bad_claims"}


def test_bad_records_and_their_limits():
    for bad in (None, "x", {}, [1], [None]):
        assert C.package_closure(PKG, claims(), bad) == {"ok": False, "error": "bad_records"}
        assert C.fusion_status({"advocates": ["a"], "critics": ["c"], "bench": ["b"]}, bad)["error"] == "bad_records"
    assert C.package_closure(PKG, claims(), [{}] * 10001)["error"] == "too_many_records" and C.package_closure(PKG, claims(), [{}] * 10000)["ok"] is True
    assert C.package_closure(PKG, claims(), ({"kind": "note"},))["ok"] is True
    assert C.package_closure(PKG, claims(), [{"kind": "check", "payload": "x"}, {"kind": "note", "payload": [1]}, {"kind": 5}])["ok"] is True


def test_a_replay_after_a_restart_gives_the_same_answer_and_the_input_is_not_changed():
    log = good()
    log.question("q1", "C1")
    before = copy.deepcopy(log.records)
    a, b = closure(log), C.package_closure(PKG, claims(), tuple(copy.deepcopy(log.records)))
    assert a == b and log.records == before


# ---------------------------------------------------------------- no names, never raises

def test_the_code_names_no_subject_and_no_model():
    src = inspect.getsource(C).lower()
    for word in ("gpt", "claude", "gemini", "anthropic", "openai", "llama", "mistral", "ollama", "medic", "physic", "chemi", "ballist", "forensic", "finance", "biolog",
                 "xenobotany", "lawyer", "detective", "guilty"):
        assert word not in src.replace("never says guilty", ""), word


def test_nothing_raises_on_odd_input():
    rnd = random.Random(3)
    log = good()
    pool = [None, "", "x", "\ud800", 0, 1, -1, 10 ** 400, 2.5, float("nan"), True, [], [1], {}, {"a": 1}, [{}], (1,), object(), PKG, claims(), log.records,
            {"advocates": ["a"], "critics": ["c"], "bench": ["b"]}, [{"kind": "check", "payload": {"checker": "numbers", "subject": "C1", "ok": True, "detail": {"checked": 10 ** 400}}}],
            [{"kind": "note", "payload": {"package": "p1", "conclusion": 5, "basis": [["C1"]]}}], [{"kind": "message", "payload": {"crossexam": "admission", "question": "q", "claim": "C1",
                                                                                                                               "type": "not_in_file", "missing": [object(), 5]}}]]
    for _ in range(1500):
        assert isinstance(C.package_closure(rnd.choice(pool), rnd.choice(pool), rnd.choice(pool)), dict)
        assert isinstance(C.may_split(rnd.choice(pool), rnd.choice(pool), rnd.choice(pool)), dict)
        assert isinstance(C.decide(rnd.choice(pool), rnd.choice(pool), rnd.choice(pool), rnd.choice(pool)), dict)
        assert isinstance(C.fusion_status(rnd.choice(pool), rnd.choice(pool)), dict)
    for _ in range(300):
        recs = copy.deepcopy(log.records)
        r = rnd.choice(recs)
        r[rnd.choice(["kind", "payload", "agent"])] = copy.deepcopy(rnd.choice(pool))          # a copy: never change the shared test data
        if isinstance(r.get("payload"), dict) and r["payload"]:
            r["payload"][rnd.choice(sorted(r["payload"], key=str))] = copy.deepcopy(rnd.choice(pool))
        assert isinstance(C.package_closure(PKG, claims(), recs), dict)


def test_every_public_function_is_covered_here():
    public = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
    assert public == ["decide", "decide_from", "fusion_status", "may_split", "package_closure"]


# ---------------------------------------------------------------- gaps found by the mutation run

def test_only_a_note_can_carry_a_replication_and_a_note_about_something_else_is_not_one():
    pkg = dict(PKG, replication="required")
    log = good()
    log.add("note", {"package": "p1", "closure": "closed", "missing": []})            # a note with a package but no replication
    log.add("check", {"package": "p1", "replication": "agree"})                        # not a note
    log.add("message", {"package": "p1", "replication": "agree"})
    assert codes(closure(log, pkg)) == [("replication_missing", "", "", "")]
    log.add("note", {"replication": "agree"})                                          # no package
    assert codes(closure(log, pkg)) == [("replication_missing", "", "", "")]
    log.add("note", {"package": "p1", "replication": "agree"})
    assert closure(log, pkg)["closed"] is True


def test_an_admission_counts_only_for_a_claim_of_this_package_whatever_the_type_of_the_claim_field():
    log = good()
    log.question("q8", "C3").admission("q8", "C3", "assumption")
    log.add("message", {"crossexam": "admission", "question": "q9", "claim": ["C1"], "type": "assumption"})
    log.add("message", {"crossexam": "admission", "question": "q10", "claim": {"a": 1}, "type": "not_in_file", "missing": ["x"]})
    log.add("message", {"crossexam": "answer", "question": "q11", "claim": "C1", "type": "assumption"})          # an answer is not an admission
    assert closure(log)["closed"] is True and closure(log)["assumptions"] == []


def test_a_claim_may_cite_two_hundred_evidence_items_and_a_package_may_carry_all_its_keys():
    cl = claims()
    cl[0]["evidence"] = ["E%d" % i for i in range(1, 201)]
    assert C.package_closure(PKG, cl, [])["ok"] is True
    cl[0]["evidence"] = ["E%d" % i for i in range(1, 202)]
    assert C.package_closure(PKG, cl, [])["ok"] is False
    full = {"id": "p1", "claims": ["C1", "C2"], "unit": "work", "replication": "none"}
    assert closure(good(), full)["closed"] is True and C.may_split(full, claims(), [])["split"] is True


def test_decide_answers_ok_for_every_state():
    log = Log()
    assert C.decide(PKG, claims(), log.records, 1)["ok"] is True and C.decide(PKG, claims(), log.records, 0)["ok"] is True
    assert C.decide(PKG, claims(), good().records, 0)["ok"] is True


# ---------------------------------------------------------------- a question is its id and its claim: a record about another claim does not settle it (#2267)

OPEN = ("question_open", "C1", "", "q1")
KINDS = ["answer", "unanswered", "not_in_file", "assumption"]
MISSING = object()                                                                         # the record has no claim at all


def tell(log, kind, claim):
    """Add a record of this kind about q1 and this claim."""
    if kind in ("answer", "unanswered"):
        getattr(log, kind)("q1", claim)
    else:
        log.admission("q1", claim, kind, ["m"] if kind == "not_in_file" else None)
    if claim is MISSING:
        del log.records[-1]["payload"]["claim"]
    return log


def said(kind, claim):
    """The reasons that such a record gives when it counts."""
    return {"answer": [], "unanswered": [("unsupported_after_round_limit", claim, "", "q1")], "not_in_file": [("missing_evidence", claim, "", "m")],
            "assumption": [("conclusion_rests_on_assumption", claim, "", "")]}[kind]


def assert_says(log, reasons, *assumptions):
    out = closure(log)
    assert codes(out) == reasons and out["assumptions"] == list(assumptions) and out["closed"] is (not reasons)


def assumed(kind, claim):
    return [claim] if kind == "assumption" else []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("claim", ["C3", MISSING, "", None, ["C1"], {"C1": 1}, 1], ids=["C3", "missing", "empty", "None", "list", "dict", "number"])
def test_a_record_without_a_claim_of_the_package_changes_nothing(kind, claim):
    assert_says(tell(good().question("q1", "C1"), kind, claim), [OPEN])


@pytest.mark.parametrize("kind", KINDS)
def test_a_record_about_another_claim_of_the_package_counts_for_that_claim_only(kind):
    assert_says(tell(good().question("q1", "C1"), kind, "C2"), [OPEN] + said(kind, "C2"), *assumed(kind, "C2"))


@pytest.mark.parametrize("kind", KINDS)
def test_a_record_that_fits_settles_the_question_even_when_the_question_is_recorded_again(kind):
    log = tell(good().question("q1", "C1"), kind, "C1")
    assert_says(log, said(kind, "C1"), *assumed(kind, "C1"))
    assert_says(log.question("q1", "C1"), said(kind, "C1"), *assumed(kind, "C1"))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("wrong", [("answer", "C3"), ("unanswered", "C3"), ("unanswered", MISSING), ("not_in_file", "C3"), ("assumption", "C3")],
                         ids=["answer", "unanswered", "unanswered-no-claim", "not_in_file", "assumption"])
def test_a_wrong_record_never_removes_what_a_right_one_said(kind, wrong):
    right = (kind, "C1")
    for first, second in ((right, wrong), (wrong, right)):
        assert_says(tell(tell(good().question("q1", "C1"), *first), *second), said(*right), *assumed(*right))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("order", [("C1", "C2"), ("C2", "C1")], ids=["C1-first", "C2-first"])
def test_one_id_asked_on_two_claims_is_two_questions(kind, order):
    log = good().question("q1", order[0]).question("q1", order[1])
    assert_says(log, [OPEN, ("question_open", "C2", "", "q1")])
    assert_says(tell(log, kind, "C2"), [OPEN] + said(kind, "C2"), *assumed(kind, "C2"))
    assert_says(tell(log, kind, "C1"), said(kind, "C1") + said(kind, "C2"), *assumed(kind, "C1") + assumed(kind, "C2"))


@pytest.mark.parametrize("order", [("C1", "C3"), ("C3", "C1")], ids=["C1-first", "C3-first"])
def test_the_same_id_asked_on_a_claim_outside_the_package_changes_nothing(order):
    log = good().question("q1", order[0]).question("q1", order[1])
    assert_says(log, [OPEN])
    assert_says(tell(log, "answer", "C3"), [OPEN])
    assert_says(tell(log, "answer", "C1"), [])


@pytest.mark.parametrize("kind", KINDS)
def test_a_record_before_its_question_keeps_its_reason_but_does_not_settle_the_question(kind):
    log = tell(good(), kind, "C1")
    assert_says(log, said(kind, "C1"), *assumed(kind, "C1"))                               # a reason needs no question in the log
    assert_says(log.question("q1", "C1"), [OPEN] + said(kind, "C1"), *assumed(kind, "C1"))


def test_an_unanswered_note_is_never_read_as_a_conclusion():
    log = good().add("note", {"crossexam": "unanswered", "question": "q1", "claim": "C3", "package": "p1", "conclusion": "x", "basis": ["C9"]})
    assert_says(log, [])


@pytest.mark.parametrize("reply,code,detail", [({"calculation": {"expression": "2 * 3", "claimed": "6"}}, None, ""),
                                               ({"admission": {"type": "not_in_file", "text": "the invoice"}}, "missing_evidence", "the invoice"),
                                               ({"admission": {"type": "assumption", "text": "we assume it"}}, "conclusion_rests_on_assumption", ""),
                                               (None, "unsupported_after_round_limit", "the id")], ids=["calculation", "not_in_file", "assumption", "expired"])
def test_the_records_that_the_cross_examination_writes_count(reply, code, detail):
    evidence, log = {"E1": {"sha256": "a" * 64, "bounds": None}}, good()

    def write(out):
        assert out["ok"] is True, out
        log.records += out["entries"]                                                      # as written: Log.add would drop the agent
        return out
    write(X.next_round(log.records, 1))
    qid = write(X.ask(log.records, claims(), evidence, case="3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c", seq=1, critic="crit1", role="critic", to="adv1", claim="C1",
                      ask="why"))["question"]
    write(X.answer(log.records, evidence, question=qid, agent="adv1", role="advocate", **reply) if reply else X.expire(log.records))
    assert_says(log, [(code, "C1", "", qid if detail == "the id" else detail)] if code else [], *(["C1"] if code == "conclusion_rests_on_assumption" else []))
    state = X.state(log.records)
    assert state["skipped"] == 0 and state["open"] == []                                   # the cross-examination reads the same records as settled


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("claim", ["C3", "C2"])
def test_decide_and_may_split_see_the_question_that_is_still_open(kind, claim):
    records = tell(good().question("q1", "C1"), kind, claim).records
    assert C.may_split(PKG, claims(), records) == {"ok": True, "split": True, "reason": "open"}
    assert C.decide(PKG, claims(), records, 1)["state"] == "open"
    stop = C.decide(PKG, claims(), records, 0)
    assert stop["state"] == "stop" and "C1: question open (q1)" in stop["report"]["missing"]


# ---------------------------------------------------------------- questions as crossexam.py writes them: the id is the digest (#2269)

THREE = claims() + [{"ref": "C3", "status": "supported", "evidence": ["E1"]}]
OTHER = {"id": "p2", "claims": ["C3"]}
FILE = {"E1": {"sha256": "a" * 64, "bounds": None}}
REPLIES = {"calculation": {"calculation": {"expression": "2 * 3", "claimed": "6"}}, "not_in_file": {"admission": {"type": "not_in_file", "text": "the invoice"}},
           "assumption": {"admission": {"type": "assumption", "text": "we assume it"}}}


def write(log, out):
    assert out["ok"] is True, out
    log.records += out["entries"]                                                          # as written: Log.add would drop the agent
    return out


def started(limit=1):
    """Two packages with nothing open, p1 (C1, C2) and p2 (C3), and the first round of the cross-examination."""
    log = good().numbers("C3").locator("C3", "E1").conclusion(["C3"], "p2")
    write(log, X.next_round(log.records, limit))
    return log


def ask(log, claim, seq=1):
    return write(log, X.ask(log.records, THREE, FILE, case="3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c", seq=seq, critic="crit1", role="critic", to="adv1", claim=claim,
                            ask="why"))["question"]


def reply(log, qid, kind="calculation"):
    write(log, X.answer(log.records, FILE, question=qid, agent="adv1", role="advocate", **REPLIES[kind]))


def is_open(claim, qid):
    return ("question_open", claim, "", qid)


def assert_all_say(log, reasons, package=PKG):
    """The three functions agree: these are the reasons, and the package is closed only without one."""
    out = closure(log, package, THREE)
    assert codes(out) == reasons and out["closed"] is (not reasons)
    assert C.may_split(package, THREE, log.records) == {"ok": True, "split": bool(reasons), "reason": "open" if reasons else "already_closed"}
    assert [C.decide(package, THREE, log.records, left)["state"] for left in (1, 0)] == (["open", "stop"] if reasons else ["closed", "closed"])


def test_a_real_open_question_keeps_the_package_open_and_is_named_in_the_stop_report():
    log = started()
    assert_all_say(log, [])
    qid = ask(log, "C1")
    state = X.state(log.records)
    assert state["open"] == [qid] and state["skipped"] == 0
    assert_all_say(log, [is_open("C1", qid)])
    stop, line = C.decide(PKG, THREE, log.records, 0), "C1: question open (%s)" % qid
    assert stop["report"]["missing"] == [line] and stop["payload"]["missing"] == [line] and len(line) == 84


@pytest.mark.parametrize("kind,left", [("calculation", []), ("not_in_file", [("missing_evidence", "C1", "", "the invoice")]),
                                       ("assumption", [("conclusion_rests_on_assumption", "C1", "", "")])], ids=["calculation", "not_in_file", "assumption"])
def test_a_real_reply_settles_the_real_question(kind, left):
    log = started()
    qid = ask(log, "C1")
    assert_all_say(log, [is_open("C1", qid)])
    reply(log, qid, kind)
    assert_all_say(log, left)
    assert closure(log, cl=THREE)["assumptions"] == assumed(kind, "C1")
    state = X.state(log.records)
    assert state["open"] == [] and state["skipped"] == 0


def test_a_real_question_that_expires_is_no_longer_open_but_unanswered():
    log = started()
    qid = ask(log, "C1")
    assert_all_say(log, [is_open("C1", qid)])
    write(log, X.expire(log.records))
    assert_all_say(log, [("unsupported_after_round_limit", "C1", "", qid)])


def test_a_real_question_on_the_claim_of_another_package_opens_that_package_only():
    log = started()
    qid = ask(log, "C3")
    assert_all_say(log, [])
    assert_all_say(log, [is_open("C3", qid)], OTHER)


def test_two_real_questions_are_settled_one_by_one_also_in_a_later_round():
    log = started(limit=2)
    first, second = ask(log, "C1"), ask(log, "C2", seq=2)
    assert_all_say(log, [is_open("C1", first), is_open("C2", second)])
    reply(log, first)
    assert_all_say(log, [is_open("C2", second)])
    write(log, X.next_round(log.records, 2))
    assert_all_say(log, [is_open("C2", second)])                                           # carried into the second round
    reply(log, second)
    assert_all_say(log, [])
    assert X.state(log.records)["skipped"] == 0


def test_the_id_of_a_question_is_read_from_the_digest_only():
    log = started()
    qid = ask(log, "C1")
    msg = log.records[-1]["payload"]["message"]
    msg["id"] = "q1"
    assert_all_say(log, [is_open("C1", qid)])                                              # both keys: the digest counts
    del msg["digest"]
    assert_all_say(log, [])                                                                # an id alone is no question, as in crossexam.py


@pytest.mark.parametrize("bad", [None, 5, 2.5, True, ["a" * 64], {"a": 1}], ids=["None", "int", "float", "bool", "list", "dict"])
def test_a_digest_that_is_not_text_is_no_question_even_beside_an_id(bad):
    log = started()
    ask(log, "C1")
    msg = log.records[-1]["payload"]["message"]
    msg["digest"] = bad
    assert_all_say(log, [])
    msg["id"] = "q1"
    assert_all_say(log, [])


def test_a_question_changed_after_it_was_written_stays_open_under_its_recorded_digest():
    log = started()
    qid = ask(log, "C1")
    log.records[-1]["payload"]["message"]["ask"] = "how"                                   # the text no longer fits the digest
    state = X.state(log.records)
    assert state["skipped"] == 1 and state["open"] == []                                   # the cross-examination does not count it
    assert_all_say(log, [is_open("C1", qid)])


def test_guard_real_records_are_not_changed():
    log = started()
    ask(log, "C1")
    before = copy.deepcopy(log.records)
    closure(log, cl=THREE), C.may_split(PKG, THREE, log.records), C.decide(PKG, THREE, log.records, 0)
    assert log.records == before


def test_the_records_that_the_gate_writes_close_a_package(monkeypatch):
    """Issue #2270: the real writer, with the database replaced by a list."""
    written = []
    monkeypatch.setattr(ledger, "_run", lambda work: work(None))
    monkeypatch.setattr(prooflog, "_write", lambda cur, case, items: (
        written.extend({"kind": k, "payload": json.loads(text), "tokens": t} for k, agent, text, t in items), {"ok": True, "records": []})[1])
    gate = {"ok": True, "checks": [{"kind": "quote", "ref": "E1", "start": 0, "end": 5}, {"kind": "numbers", "checked": 1}]}
    prooflog.log_gate_result("3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c", "agent1", "C1", gate)
    written.append({"kind": "note", "payload": {"package": "p1", "conclusion": "x", "basis": ["C1"]}})
    claim = {"ref": "C1", "status": "supported", "evidence": ["E1"]}
    package = {"id": "p1", "claims": ["C1"]}
    assert C.package_closure(package, [claim], written)["closed"] is True


def test_only_the_numbers_and_quote_checkers_count():
    log = Log().add("check", {"checker": "other", "subject": "C1", "ok": True, "detail": {"checked": 1}})
    log.add("check", {"checker": "other", "subject": "C1", "ok": True, "detail": {"ref": "E1", "start": 0, "end": 5}})
    log.add("check", {"checker": "quote", "subject": "C1", "ok": True, "detail": {"ref": [], "start": 0, "end": 5}})
    got = codes(closure(log.conclusion(["C1"])))
    assert ("figures_not_checked", "C1", "", "") in got and ("no_locator", "C1", "E1", "") in got
