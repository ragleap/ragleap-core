"""Strategy ladder (#2157): strategies as registry data, stuck signals from the proof log, and the next strategy. No database, no model."""
import copy
from datetime import datetime, timedelta, timezone

import pytest

from core.court import crossexam, rods
from core.court import strategies as S

HAVE = {"templates": ["tpl-a", "tpl-b"], "checkers": ["chk-1"], "model_profiles": ["deep"], "evidence_types": ["text"]}


def strat(sid, cost="cheap", fits=("no_gain",), **kw):
    base = {"id": sid, "name": sid.replace("-", " "), "changes": ["question"], "cost": cost, "fits": list(fits)}
    base.update(kw)
    return base


def registry(*records):
    return {"version": 1, "strategies": list(records)}


# ---------------------------------------------------------------- one strategy record

def test_a_good_record_comes_back_in_a_normal_form():
    out = S.validate_strategy(strat("reframe", fits=["failed_checks", "no_gain"], changes=["team", "question"],
                                    needs={"templates": ["tpl-b", "tpl-a"]}, text="ask the question another way"))
    assert out["ok"] is True
    s = out["strategy"]
    assert s["changes"] == ["question", "team"] and s["fits"] == ["no_gain", "failed_checks"]
    assert s["needs"] == {"templates": ["tpl-a", "tpl-b"], "checkers": [], "packs": [], "model_profiles": [], "evidence_types": []}
    assert s["max_uses"] == 1 and s["text"] == "ask the question another way"


@pytest.mark.parametrize("field", ["limits", "max_tokens", "budget", "permissions", "tools", "Name"])
def test_unknown_fields_are_refused_so_a_strategy_cannot_carry_a_limit_or_a_grant(field):
    assert S.validate_strategy(dict(strat("reframe"), **{field: 1}))["error"] == "unknown_field"


def test_a_key_that_is_not_text_is_refused_without_sorting():
    assert S.validate_strategy({1: "x", "id": "reframe"})["error"] == "unknown_field"
    assert S.validate_strategy({None: 1, (1, 2): 2})["error"] == "unknown_field"


@pytest.mark.parametrize("field", S.REQUIRED)
def test_each_required_field_is_needed(field):
    rec = strat("reframe")
    del rec[field]
    assert S.validate_strategy(rec) == {"ok": False, "error": "missing_field", "field": field}


@pytest.mark.parametrize("cost", ["Cheap", "free", "", None, 0, ["cheap"], "cheap "])
def test_a_bad_cost_class_is_refused(cost):
    assert S.validate_strategy(strat("reframe", cost=cost))["error"] == "bad_cost"


@pytest.mark.parametrize("field,value,code", [
    ("id", "Reframe", "bad_id"), ("id", "1x", "bad_id"), ("id", "a" * 41, "bad_id"), ("id", 7, "bad_id"),
    ("name", "", "bad_name"), ("name", " ", "bad_name"), ("name", "x" * 81, "bad_name"), ("name", "a\nb", "bad_name"),
    ("text", "", "bad_text"), ("text", "x" * 401, "bad_text"),
    ("changes", [], "bad_changes"), ("changes", ["question", "question"], "bad_changes"), ("changes", ["rules"], "bad_changes"),
    ("changes", "question", "bad_changes"),
    ("fits", [], "bad_fits"), ("fits", ["stuck"], "bad_fits"), ("fits", ["no_gain", "no_gain"], "bad_fits"),
    ("needs", [], "bad_needs"), ("needs", {"tools": ["x"]}, "bad_needs"), ("needs", {"templates": ["Bad Id"]}, "bad_needs"),
    ("needs", {"templates": ["a", "a"]}, "bad_needs"), ("needs", {"templates": [f"t{i}" for i in range(21)]}, "bad_needs"),
    ("needs", {1: ["x"]}, "bad_needs"),
    ("max_uses", 0, "bad_max_uses"), ("max_uses", 4, "bad_max_uses"), ("max_uses", True, "bad_max_uses"), ("max_uses", 2.0, "bad_max_uses"),
    ("max_uses", 10 ** 400, "bad_max_uses"),
])
def test_bad_fields_get_their_own_code(field, value, code):
    assert S.validate_strategy(dict(strat("reframe"), **{field: value}))["error"] == code


def test_the_edges_of_the_record_are_allowed():
    rec = strat("a" * 40, name="x" * 80, text="y" * 400, max_uses=3, changes=list(S.CHANGES), fits=list(S.SIGNALS),
                needs={"templates": [f"t{i}" for i in range(20)]})
    assert S.validate_strategy(rec)["ok"] is True


def test_with_the_registered_list_a_need_that_is_not_registered_is_refused():
    rec = strat("reframe", needs={"templates": ["tpl-a"], "model_profiles": ["deep", "lite"]})
    assert S.validate_strategy(rec, HAVE) == {"ok": False, "error": "unregistered_need", "strategy": "reframe", "need": "model_profiles:lite"}
    assert S.validate_strategy(rec)["ok"] is True
    assert S.validate_strategy(strat("reframe", needs={"templates": ["tpl-a"]}), HAVE)["ok"] is True
    for bad in ([], {"tools": []}, {"templates": "tpl-a"}, {"templates": [1]}, {1: []}):
        assert S.validate_strategy(rec, bad)["error"] == "bad_registered"


# ---------------------------------------------------------------- the registry

def test_a_registry_is_sorted_by_id_and_refuses_duplicates():
    out = S.validate_registry(registry(strat("split-other-way"), strat("disprove-leader"), strat("reframe")))
    assert [s["id"] for s in out["registry"]["strategies"]] == ["disprove-leader", "reframe", "split-other-way"]
    assert S.validate_registry(registry(strat("reframe"), strat("reframe", cost="medium"))) == {"ok": False, "error": "duplicate_strategy",
                                                                                                  "strategy": "reframe"}


def test_bad_registries():
    good = registry(strat("reframe"))
    assert S.validate_registry(good)["ok"] is True
    for bad in (None, [], {}, dict(good, version=2), dict(good, version=True), dict(good, version="1"), dict(good, limits={}),
                {"version": 1}, {"version": 1, "strategies": []}, {"version": 1, "strategies": {"reframe": strat("reframe")}}, {1: 1}):
        assert S.validate_registry(bad)["error"] == "bad_registry", bad
    out = S.validate_registry(registry(strat("reframe"), strat("x", cost="dear")))
    assert out["error"] == "bad_registry" and out["where"] == "strategies.1" and out["reason"]["error"] == "bad_cost"
    big = registry(*[strat(f"s{i}") for i in range(S.MAX_STRATEGIES + 1)])
    assert S.validate_registry(big) == {"ok": False, "error": "too_big", "what": "strategies", "limit": S.MAX_STRATEGIES}
    assert S.validate_registry(registry(*[strat(f"s{i}") for i in range(S.MAX_STRATEGIES)]))["ok"] is True


def test_validation_does_not_change_the_caller_data():
    reg = registry(strat("reframe", needs={"templates": ["tpl-b", "tpl-a"]}, fits=["failed_checks", "no_gain"]))
    before = copy.deepcopy(reg)
    S.validate_registry(reg)
    S.validate_strategy(reg["strategies"][0], HAVE)
    assert reg == before


# ---------------------------------------------------------------- stuck signals, from the log only

T0 = datetime(2026, 12, 20, 9, 0, 0, tzinfo=timezone.utc)
TEMPLATES = {"lead": "leader", "spec": "specialist", "spec2": "specialist"}
CASE = "3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c"
CLAIMS = [{"ref": "C1"}, {"ref": "C2"}]
EVIDENCE = {"E1": {"sha256": "a1" * 32, "bounds": None}}


def at(s):
    return (T0 + timedelta(seconds=s)).isoformat()


class Log:
    """A stand-in for the proof log: records written the way an orchestrator writes them."""

    def __init__(self):
        self.records = []

    def add(self, kind, agent="", payload=None, tokens=0, s=0):
        self.records.append({"seq": len(self.records) + 1, "prev": "", "digest": "", "kind": kind, "agent": agent, "payload": payload or {},
                             "tokens": tokens, "at": at(s)})

    def entries(self, answer, s=0):
        assert answer["ok"] is True, answer
        for e in answer["entries"]:
            self.add(e["kind"], e["agent"], copy.deepcopy(e["payload"]), e["tokens"], s)

    def spawn(self, agent, template="spec", package="p1", s=0, tokens=10):
        request = {"agent": agent, "parent": "orchestrator", "template": template, "package": package, "question": "look at " + agent,
                   "inputs": ["E1"], "expected": "a cited answer", "accept": "chk-1", "tokens": tokens}
        out = rods.admit_spawn(self.records, request, None, TEMPLATES, at(s))
        if out["ok"]:
            self.add("spawn", "orchestrator", rods.spawn_payload(request)["payload"], tokens=tokens, s=s)
        else:
            self.add("refusal", "rods", rods.refusal_payload(request, out["codes"])["payload"], s=s)
        return out

    def empty(self, agent, n=1, s=0):
        for _ in range(n):
            self.add("message", agent, {"text": "nothing new"}, s=s)

    def gain(self, agent, s=0):
        self.add("check", agent, {"ok": True, "checker": "chk-1"}, s=s)

    def fail(self, agent, n=1, s=0):
        for _ in range(n):
            self.add("check", agent, {"ok": False, "checker": "chk-1"}, s=s)

    def undecided(self, n=1, s=0):
        for _ in range(n):
            self.add("verdict", "", {"verdict": "cannot decide", "basis": []}, s=s)

    def unanswered(self, s=0):
        """One cross-examination round with one question that nobody answers, closed at its round limit."""
        self.entries(crossexam.next_round(self.records, 1), s)
        self.entries(crossexam.ask(self.records, CLAIMS, EVIDENCE, case=CASE, seq=1, critic="crit1", role="critic", to="adv1", claim="C1",
                                   ask="why"), s)
        self.entries(crossexam.expire(self.records), s)


def signals(records, lim=None):
    out = S.stuck_signals(records, lim)
    assert out["ok"] is True, out
    return out["signals"]


def test_an_empty_log_or_a_log_that_progresses_has_no_signal():
    assert signals([]) == []
    log = Log()
    log.spawn("a")
    log.gain("a")
    log.empty("a", 1)
    assert signals(log.records) == []


def test_no_gain_comes_from_the_rods_progress_rule_and_stays_after_the_stop_note():
    log = Log()
    log.spawn("a")
    log.spawn("b")
    log.empty("a", 3)
    assert S.stuck_signals(log.records)["shown_by"] == {"no_gain": ["a"], "stop_splitting": ["p1"]}
    log.gain("b")
    assert signals(log.records) == ["no_gain"]                          # the package gained, the agent did not
    log.add("note", "orchestrator", {"stop": "a", "reason": "no_gain"})
    assert rods.check_progress(log.records, "a", None)["reason"] == "ended"
    assert S.stuck_signals(log.records)["shown_by"] == {"no_gain": ["a"]}


def test_failed_checks_in_a_row():
    log = Log()
    log.spawn("a")
    log.spawn("b")
    log.fail("a", 2)
    log.gain("b")
    assert signals(log.records) == []
    log.fail("a", 1)
    assert signals(log.records) == ["failed_checks"]
    log.add("note", "orchestrator", {"stop": "a", "reason": "failed_checks"})
    assert signals(log.records) == ["failed_checks"]


def test_only_a_stop_with_a_known_reason_of_a_known_agent_counts():
    log = Log()
    log.spawn("a")
    log.gain("a")
    log.add("human", "person", {"action": "stop", "target": "agent", "id": "a"})
    log.add("note", "orchestrator", {"stop": "ghost", "reason": "no_gain"})
    log.add("note", "orchestrator", {"stop": "a", "reason": "tired"})
    log.add("note", "orchestrator", {"stop": "a", "reason": ["no_gain"]})
    log.add("message", "orchestrator", {"stop": "a", "reason": "no_gain"})
    assert signals(log.records) == []


def test_stop_splitting_comes_from_the_rods_package_rule_with_its_limits():
    log = Log()
    log.spawn("a")
    log.spawn("b")
    log.gain("a")
    log.empty("b", 2)
    assert signals(log.records) == []
    assert signals(log.records, {"min_gain": 2}) == ["stop_splitting"]
    assert signals(log.records, rods.limits(min_gain=2)) == ["stop_splitting"]


def test_a_question_unanswered_at_the_round_limit():
    log = Log()
    log.unanswered()
    out = S.stuck_signals(log.records)
    assert out["signals"] == ["unanswered_at_limit"] and len(out["shown_by"]["unanswered_at_limit"]) == 1


def test_a_cross_examination_closed_for_another_reason_is_not_the_signal():
    log = Log()
    log.entries(crossexam.next_round(log.records, 2))
    log.entries(crossexam.ask(log.records, CLAIMS, EVIDENCE, case=CASE, seq=1, critic="crit1", role="critic", to="adv1", claim="C1", ask="why"))
    log.entries(crossexam.expire(log.records, budget_spent=True))
    assert crossexam.state(log.records)["reason"] == "budget"
    assert signals(log.records) == []
    fake = Log()
    fake.add("note", "", {"crossexam": "closed", "round": 1, "limit": 1, "unanswered": 1, "reason": "round_limit"})
    assert signals(fake.records) == []                                  # a closing note that the cross-examination did not write


def test_cannot_decide_counts_only_when_repeated():
    log = Log()
    log.undecided(1)
    log.add("verdict", "", {"verdict": "likely"})
    log.add("note", "", {"verdict": "cannot decide"})
    log.add("verdict", "", {"verdict": ["cannot decide"]})
    assert signals(log.records) == []
    log.undecided(1)
    assert S.stuck_signals(log.records)["shown_by"] == {"repeated_cannot_decide": [2]}


def test_signals_come_in_a_fixed_order():
    log = Log()
    log.undecided(2)
    log.unanswered()
    log.spawn("a")
    log.fail("a", 3)
    assert signals(log.records) == ["failed_checks", "stop_splitting", "unanswered_at_limit", "repeated_cannot_decide"]


def test_bad_records_and_limits():
    assert S.stuck_signals(None)["error"] == "bad_records"
    assert S.stuck_signals([1])["error"] == "bad_records"
    assert S.stuck_signals(({"kind": "note"},))["ok"] is True
    assert S.stuck_signals([{}] * (S.MAX_RECORDS + 1)) == {"ok": False, "error": "too_big", "what": "records", "limit": S.MAX_RECORDS}
    assert S.stuck_signals([{}] * S.MAX_RECORDS)["ok"] is True
    assert S.stuck_signals([], [])["error"] == "bad_limits"
    assert S.stuck_signals([], {1: 2})["error"] == "bad_limits"
    assert S.stuck_signals([], {"nope": 1})["error"] == "unknown_limit"
    assert S.stuck_signals([], {"max_live": 0})["error"] == "bad_limit"


def test_many_live_agents_are_checked_up_to_a_ceiling_and_the_rest_counted():
    recs = [{"kind": "spawn", "payload": {"agent": f"a{i}", "parent": "orchestrator", "template": "spec", "package": f"p{i}", "question": "q",
                                          "inputs": []}} for i in range(S.MAX_CHECKED + 5)]
    out = S.stuck_signals(recs)
    assert out["ok"] is True and out["unchecked"] == 10


def test_a_record_field_the_log_cannot_hold_is_dropped_before_it_is_read():
    class Odd:
        def __eq__(self, other):
            raise RuntimeError("eq")

        __hash__ = None

    log = Log()
    log.spawn("a")
    log.empty("a", 3)
    assert signals(log.records) == ["no_gain", "stop_splitting"]
    odd = [dict(r, agent=Odd()) if r["kind"] == "message" else r for r in log.records]
    assert S.stuck_signals(odd)["signals"] == []                        # the empty messages no longer belong to the agent
    deep = {"x": 1}
    for _ in range(S.MAX_DEPTH - 2):
        deep = {"x": deep}
    payload = {"verdict": "cannot decide", "x": deep}
    assert "repeated_cannot_decide" in S.stuck_signals([{"kind": "verdict", "payload": payload}] * 2)["signals"]
    assert S.stuck_signals([{"kind": "verdict", "payload": {"verdict": "cannot decide", "x": {"x": deep}}}] * 2)["signals"] == []
    wide = {"verdict": "cannot decide", "pad": list(range(S.MAX_NODES))}
    assert S.stuck_signals([{"kind": "verdict", "payload": wide}] * 2)["signals"] == []
    fine = {"verdict": "cannot decide", "pad": list(range(S.MAX_NODES - 3))}
    assert S.stuck_signals([{"kind": "verdict", "payload": fine}] * 2)["signals"] == ["repeated_cannot_decide"]
    assert S.stuck_signals([{1: "x", "kind": "verdict", "payload": {"verdict": "cannot decide"}}] * 2)["signals"] == ["repeated_cannot_decide"]
