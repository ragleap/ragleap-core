"""Strategy ladder (#2157): strategies as registry data, stuck signals from the proof log, and the next strategy. No database, no model."""
import ast
import copy
import inspect
import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from core.court import crossexam, prooflog, rods, tokens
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
    assert "text" not in S.validate_strategy(strat("reframe"))["strategy"]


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


# ---------------------------------------------------------------- the next strategy

LADDER = registry(
    strat("reframe", fits=["no_gain", "failed_checks"], needs={"templates": ["tpl-a"]}, text="ask the question in other words"),
    strat("split-other-way", fits=["stop_splitting"], changes=["split"], text="cut the work along another line"),
    strat("disprove-leader", cost="medium", fits=["no_gain", "unanswered_at_limit"], needs={"checkers": ["chk-1"]}, text="try to break the leading answer"),
    strat("ask-missing", cost="medium", fits=["unanswered_at_limit"], changes=["evidence"], needs={"evidence_types": ["text"]}),
    strat("blind-replica", cost="expensive", fits=["repeated_cannot_decide", "no_gain"], changes=["team"], needs={"model_profiles": ["deep"]}),
    strat("widen-search", cost="expensive", fits=["no_gain"], changes=["evidence"], needs={"model_profiles": ["wide"]}),
)
TEMPLATES.update({"tpl-a": "specialist", "tpl-b": "specialist"})


def stuck_log():
    log = Log()
    log.spawn("a0", package="p0")
    log.empty("a0", 3)
    return log


def nxt(records, reg=LADDER, have=HAVE, lim=None):
    return S.next_strategy(records, reg, have, lim)


def write(log, answer, s=0):
    log.entries(answer, s)


def test_cheapest_first_then_name_and_the_choice_is_a_note_for_the_log():
    log = stuck_log()
    out = nxt(log.records)
    assert out["outcome"] == "chosen" and out["strategy"]["id"] == "reframe" and out["signals"] == ["no_gain", "stop_splitting"]
    assert out["use"] == 1 and out["fit"] == 1
    note = out["entries"][0]
    assert note["kind"] == "note" and note["tokens"] == 0 and note["payload"]["ladder"] == "chosen" and note["payload"]["strategy"] == "reframe"
    assert note["payload"]["reason"] == out["reason"] and "no_gain" in out["reason"] and "cheap" in out["reason"]
    assert {k: v for k, v in out["skipped"][0].items()} == {"strategy": "ask-missing", "why": "no_fit"}
    assert {"strategy": "widen-search", "why": "needs_not_registered", "needs": ["model_profiles:wide"]} in out["skipped"]


def test_the_cost_order_is_the_list_order_not_the_alphabet():
    log = stuck_log()
    reg = registry(strat("aa", cost="expensive"), strat("bb", cost="medium"), strat("cc", cost="cheap"))
    picks = []
    for _ in range(3):
        out = nxt(log.records, reg)
        picks.append(out["strategy"]["id"])
        write(log, out)
    assert picks == ["cc", "bb", "aa"]                                  # "expensive" < "medium" as text, but not as a cost
    assert nxt(log.records, reg)["outcome"] == "exhausted"


def test_better_fit_wins_inside_a_cost_class_then_name_then_id():
    log = stuck_log()
    reg = registry(strat("one", fits=["no_gain"]), strat("two", fits=["no_gain", "stop_splitting"]))
    assert nxt(log.records, reg)["strategy"]["id"] == "two"
    reg = registry(strat("zz", name="alpha"), strat("aa", name="beta"))
    assert nxt(log.records, reg)["strategy"]["id"] == "zz"               # the name decides before the id
    reg = registry(strat("zz", name="same"), strat("aa", name="same"))
    assert nxt(log.records, reg)["strategy"]["id"] == "aa"


def test_never_twice_on_the_same_signals_but_again_on_new_signals_up_to_max_uses():
    log = stuck_log()
    reg = registry(strat("reframe", max_uses=2), strat("other", cost="expensive"))
    out = nxt(log.records, reg)
    assert out["strategy"]["id"] == "reframe"
    write(log, out)
    out = nxt(log.records, reg)
    assert out["strategy"]["id"] == "other" and {"strategy": "reframe", "why": "tried_on_these_signals"} in out["skipped"]
    write(log, out)
    log.undecided(2)                                                    # a new signal: the situation changed
    out = nxt(log.records, reg)
    assert out["strategy"]["id"] == "reframe" and out["use"] == 2
    write(log, out)
    log.unanswered()
    out = nxt(log.records, reg)
    assert out["outcome"] == "exhausted" and {"strategy": "reframe", "why": "used_up"} in out["skipped"]


def test_max_uses_stops_a_strategy_even_on_new_signals():
    log = stuck_log()
    reg = registry(strat("reframe", fits=list(S.SIGNALS)))
    write(log, nxt(log.records, reg))
    log.undecided(2)
    out = nxt(log.records, reg)
    assert out["outcome"] == "exhausted" and out["skipped"] == [{"strategy": "reframe", "why": "used_up"}]


def test_a_need_that_is_not_registered_is_skipped_and_reported():
    log = stuck_log()
    reg = registry(strat("reframe", needs={"model_profiles": ["wide"]}))
    out = nxt(log.records, reg)
    assert out["outcome"] == "exhausted"
    assert out["report"]["settle"]["blocked"] == [{"strategy": "reframe", "needs": ["model_profiles:wide"]}]
    assert nxt(log.records, reg, dict(HAVE, model_profiles=["deep", "wide"]))["strategy"]["id"] == "reframe"
    assert nxt(log.records, reg, {})["outcome"] == "exhausted"


def test_not_stuck_means_nothing_is_chosen_and_nothing_is_written():
    assert nxt([]) == {"ok": True, "outcome": "not_stuck", "signals": [], "skipped": nxt([])["skipped"], "entries": []}


def test_the_rods_stop_the_ladder_and_a_person_can_resume():
    log = stuck_log()
    log.add("human", "person", {"action": "pause", "target": "case"})
    out = nxt(log.records)
    assert out["ok"] is False and out["error"] == "rods_stop" and out["stops"] == ["case_paused"]
    assert out["entries"][0]["payload"] == {"ladder": "stopped", "stops": ["case_paused"], "signals": ["no_gain", "stop_splitting"]}
    log.add("human", "person", {"action": "resume", "target": "case"})
    assert nxt(log.records)["outcome"] == "chosen"
    log.add("human", "person", {"action": "stop", "target": "case"})
    assert nxt(log.records)["stops"] == ["case_stopped"]
    assert nxt([{"kind": "human", "payload": {"action": "pause", "target": "case"}}])["stops"] == ["case_paused"]     # even when not stuck


def test_no_tokens_left_and_no_time_left_and_the_fuse():
    log = stuck_log()
    log.add("message", "a0", {}, tokens=200_000 - 10)
    assert nxt(log.records)["stops"] == ["fuse", "over_budget"]                     # so many tokens in a minute also burn the fuse
    assert nxt(log.records, lim={"burn_per_minute": 10 ** 8})["stops"] == ["over_budget"]
    assert nxt(log.records, lim={"max_tokens": 10 ** 6, "burn_per_minute": 10 ** 8})["outcome"] == "chosen"
    log = stuck_log()
    log.add("message", "a0", {}, s=3601)
    assert nxt(log.records)["stops"] == ["out_of_time"]
    assert nxt(log.records, lim={"max_seconds": 3601})["outcome"] == "chosen"
    log = stuck_log()
    for i in range(11):
        log.spawn(f"b{i}", package=f"q{i}", s=1)
    assert "fuse" in nxt(log.records)["stops"]
    assert nxt(log.records, lim=rods.limits(spawn_per_minute=20))["outcome"] == "chosen"


def test_a_strategy_cannot_raise_a_limit_and_the_limits_are_only_read():
    log = stuck_log()
    lim = {"max_tokens": 100}
    log.add("message", "a0", {}, tokens=100)
    bad = registry(dict(strat("reframe"), max_tokens=10 ** 9))
    assert nxt(log.records, bad)["error"] == "bad_registry"
    assert nxt(log.records, lim=lim)["stops"] == ["over_budget"] and lim == {"max_tokens": 100}


def test_the_registry_may_be_the_answer_of_validate_registry():
    log = stuck_log()
    assert nxt(log.records, S.validate_registry(LADDER))["strategy"]["id"] == "reframe"
    assert S.validate_registry(S.validate_registry(LADDER)["registry"]) == S.validate_registry(LADDER)


def test_bad_inputs_of_next_strategy():
    assert nxt(None)["error"] == "bad_records"
    assert nxt([], {"version": 1})["error"] == "bad_registry"
    assert nxt([], LADDER, None)["error"] == "bad_registered"
    assert nxt([], LADDER, {"tools": ["x"]})["error"] == "bad_registered"
    assert nxt([], LADDER, HAVE, {"max_live": 10 ** 9})["error"] == "bad_limit"
    assert nxt([{}] * (S.MAX_RECORDS + 1))["error"] == "too_big"


def test_forged_ladder_notes_can_only_take_choices_away():
    log = stuck_log()
    log.add("note", "", {"ladder": "chosen", "strategy": "reframe", "signals": ["no_gain", "stop_splitting"]})
    log.add("note", "", {"ladder": "chosen", "strategy": "ghost", "signals": ["no_gain"]})
    log.add("note", "", {"ladder": "chosen", "strategy": ["reframe"]})
    log.add("message", "", {"ladder": "chosen", "strategy": "split-other-way", "signals": ["no_gain", "stop_splitting"]})
    log.add("note", "", {"strategy": "split-other-way", "signals": ["no_gain", "stop_splitting"]})
    log.add("note", "", {"ladder": "exhausted", "strategy": "split-other-way", "signals": ["no_gain", "stop_splitting"]})
    log.add("note", "", {"ladder": "stopped", "missing": ["written by a ladder note"]})
    out = nxt(log.records)
    assert out["strategy"]["id"] == "split-other-way"
    done = nxt(log.records, registry(strat("reframe"), strat("other", fits=["failed_checks"])))
    assert done["outcome"] == "exhausted" and [t["strategy"] for t in done["report"]["tried"]] == ["reframe"]
    assert done["report"]["settle"]["missing"] == []


# ---------------------------------------------------------------- a simulated stuck run

def attempt(log, n, strategy, s):
    """One try of a strategy by the simulated court: one agent through the rods that adds nothing, a stop note, and the bench still undecided."""
    template = (strategy["needs"]["templates"] or ["spec"])[0]
    if log.spawn(f"t{n}", template=template, package=f"try{n}", s=s)["ok"]:     # a refused spawn leaves only its refusal in the log
        log.empty(f"t{n}", 3, s=s)
        log.add("note", "orchestrator", {"stop": f"t{n}", "reason": "no_gain"}, s=s)
    for voter, word in (("v1", "cannot decide"), ("v2", "likely"), ("v3", "cannot decide")):
        log.add("vote", voter, {"verdict": word}, s=s)
    log.undecided(1, s=s)
    if n == 3:
        log.unanswered(s=s)
        log.add("note", "orchestrator", {"missing": ["the sensor log of the night", "the sensor log of the night"]}, s=s)


def test_a_stuck_run_tries_strategies_in_order_never_repeats_stays_inside_the_rods_and_ends_exhausted():
    log, chosen, seen = stuck_log(), [], set()
    for n in range(1, 20):
        out = nxt(log.records)
        assert out["ok"] is True, out
        if out["outcome"] != "chosen":
            break
        assert out["strategy"]["id"] not in seen
        seen.add(out["strategy"]["id"])
        chosen.append((out["strategy"]["id"], out["strategy"]["cost"]))
        write(log, out, s=10 * n)
        attempt(log, n, out["strategy"], 10 * n)
    assert chosen == [("reframe", "cheap"), ("split-other-way", "cheap"), ("disprove-leader", "medium"), ("ask-missing", "medium"),
                      ("blind-replica", "expensive")]
    assert out["outcome"] == "exhausted" and out["verdict"] == "cannot decide"
    report = out["report"]
    assert [t["strategy"] for t in report["tried"]] == [c[0] for c in chosen]
    assert report["possibilities"] == [{"verdict": "cannot decide", "votes": 2}, {"verdict": "likely", "votes": 1}]
    assert report["settle"]["missing"] == ["the sensor log of the night"]
    assert len(report["settle"]["unanswered"]) == 1 and report["settle"]["unanswered"][0]["claim"] == "C1"
    assert report["settle"]["blocked"] == [{"strategy": "widen-search", "needs": ["model_profiles:wide"]}]
    assert report["says"] == []
    note = out["entries"][0]["payload"]
    assert note["ladder"] == "exhausted" and note["verdict"] == "cannot decide" and note["tried"] == [c[0] for c in chosen]
    assert note["settle"] == ["the sensor log of the night"] and "missing" not in note
    write(log, out, s=200)
    assert prooflog.replay(log.records)["missing"] == ["the sensor log of the night"] * 2     # as written once, twice in the record, never again by the note
    count = rods.counters(log.records)
    lim = rods.limits()["limits"]
    assert count["refused"] == {"too_wide": 1} and count["spawned"] == lim["max_width"]       # the fifth try met the rods' width ceiling
    assert count["spawned"] <= lim["max_total"] and count["alive"] <= lim["max_live"]
    assert count["tokens"] <= lim["max_tokens"]
    again = nxt(log.records)
    assert again["outcome"] == "exhausted" and [t["strategy"] for t in again["report"]["tried"]] == [c[0] for c in chosen]


def test_payloads_written_as_json_text_are_read_as_the_rods_read_them():
    log, chosen = stuck_log(), []
    for n in range(1, 20):
        text = [dict(r, payload=json.dumps(r["payload"])) for r in log.records]
        assert S.stuck_signals(text) == S.stuck_signals(log.records)
        out = nxt(text)
        if out["outcome"] != "chosen":
            break
        chosen.append(out["strategy"]["id"])
        write(log, out, s=10 * n)
        attempt(log, n, out["strategy"], 10 * n)
    assert chosen == ["reframe", "split-other-way", "disprove-leader", "ask-missing", "blind-replica"] and out["outcome"] == "exhausted"
    assert S.stuck_signals([{"kind": "verdict", "payload": "{not json"}, {"kind": "verdict", "payload": "[" * 100_000}])["signals"] == []


def test_a_stuck_run_that_runs_out_of_tokens_stops_before_it_is_exhausted():
    log, chosen = stuck_log(), []
    lim = {"max_tokens": 100}
    for n in range(1, 20):
        out = nxt(log.records, lim=lim)
        if not out["ok"]:
            break
        chosen.append(out["strategy"]["id"])
        write(log, out, s=10 * n)
        attempt(log, n, out["strategy"], 10 * n)
        log.add("message", f"t{n}", {}, tokens=20, s=10 * n)
    assert out["error"] == "rods_stop" and out["stops"] == ["over_budget"] and chosen == ["reframe", "split-other-way", "disprove-leader"]
    assert [t["strategy"] for t in out["report"]["tried"]] == chosen


def test_an_honest_report_says_when_the_log_holds_nothing_to_rank_or_settle():
    log = stuck_log()
    out = nxt(log.records, registry(strat("other", fits=["failed_checks"])))
    assert out["outcome"] == "exhausted" and out["report"]["tried"] == [] and out["report"]["possibilities"] == []
    assert len(out["report"]["says"]) == 2


def test_the_first_vote_of_each_voter_counts():
    log = stuck_log()
    for voter, word in (("v1", "likely"), ("v1", "proven"), ("v2", "proven"), ("", "not proven"), ("", "not proven"), ("v3", "guilty")):
        log.add("vote", voter, {"verdict": word})
    out = nxt(log.records, registry(strat("other", fits=["failed_checks"])))
    assert out["report"]["possibilities"] == [{"verdict": "not proven", "votes": 2}, {"verdict": "proven", "votes": 1}, {"verdict": "likely", "votes": 1}]


def test_every_note_fits_the_proof_log_even_at_the_largest_size():
    log = stuck_log()
    long_ids = [("s" + str(i)).ljust(40, "x") for i in range(S.MAX_STRATEGIES)]
    reg = registry(*[strat(i, needs={"model_profiles": [f"m{k}".ljust(32, "z") for k in range(S.MAX_NEEDS)]}) if n % 2 else strat(i)
                     for n, i in enumerate(long_ids)])
    for i in long_ids:
        log.add("note", "", {"ladder": "chosen", "strategy": i, "signals": ["no_gain", "stop_splitting"]})
    for k in range(60):
        log.add("note", "", {"missing": [str(k) * 2000] * 40})
    for k in range(10):
        log.add("vote", f"v{k}", {"verdict": tokens.VERDICTS[k % 4]})
    out = nxt(log.records, reg)
    assert out["outcome"] == "exhausted"
    for answer in (out, nxt(stuck_log().records), nxt(log.records + [{"kind": "human", "payload": {"action": "stop", "target": "case"}}], reg)):
        for e in answer["entries"]:
            prepared, err = prooflog._prepare(e["kind"], e["agent"], e["payload"], e["tokens"])
            assert err is None and len(prepared[2]) <= prooflog.MAX_PAYLOAD
    assert len(out["report"]["tried"]) == S.MAX_TRIED and len(out["report"]["settle"]["missing"]) == S.MAX_SHOWN
    assert all(len(m) == S.MAX_CUT for m in out["report"]["settle"]["missing"])


# ---------------------------------------------------------------- never raises, no names in the code

class Odd:
    """A value whose comparisons and hash raise: no check may lean on them."""

    def __eq__(self, other):
        raise RuntimeError("eq")

    def __lt__(self, other):
        raise RuntimeError("lt")

    __hash__ = None


JUNK = [None, "", " ", "x", "reframe", "\ud800", "a\x00b", 0, 1, -1, True, 2.5, float("nan"), float("inf"), 10 ** 400, -(10 ** 400), b"x", [], [1], {}, {1: 2},
        {"a": 1, 2: "b", None: [], (1,): {}}, [{}], [[[[[[]]]]]], {"x": {"y": {"z": [1, {"w": float("nan")}]}}}, (1,), set(), frozenset({"x"}), Odd(),
        object(), "cheap", "no_gain", ["no_gain"], ["question"], {"templates": ["tpl-a"]}, "2026-12-20T09:00:00+00:00", "0001-01-01T00:00:00+05:00"]


def junk_record(rnd):
    rec = {"kind": rnd.choice(["note", "spawn", "vote", "verdict", "human", "check", "message", rnd.choice(JUNK)]), "agent": rnd.choice(JUNK + ["a0", "v1"]),
           "payload": rnd.choice(JUNK + [{"ladder": "chosen", "strategy": rnd.choice(JUNK + ["reframe"]), "signals": rnd.choice(JUNK)},
                                         {"stop": rnd.choice(JUNK + ["a0"]), "reason": rnd.choice(JUNK + ["no_gain"])},
                                         {"verdict": rnd.choice(JUNK + ["cannot decide"])}, {"missing": rnd.choice(JUNK + [["x", 1, None]])},
                                         {"crossexam": rnd.choice(JUNK + ["closed", "round"]), "round": rnd.choice(JUNK)}]),
           "tokens": rnd.choice(JUNK), "at": rnd.choice(JUNK + [at(rnd.randint(-10, 10 ** 6))])}
    if rnd.random() < 0.2:
        rec[rnd.choice(JUNK[:12])] = rnd.choice(JUNK)
    return rec


def junk_strategy(rnd):
    rec = strat("reframe", needs={"templates": ["tpl-a"]}, max_uses=1, text="t")
    for _ in range(rnd.randint(1, 3)):
        field = rnd.choice(list(S.FIELDS) + ["limits", 1, None, (1,)])
        try:
            rec[field] = rnd.choice(JUNK)
        except TypeError:
            pass
    if rnd.random() < 0.3:
        rec["needs"] = {rnd.choice(list(S.NEED_KINDS) + [1, None]): rnd.choice(JUNK)}
    return rec


def test_nothing_raises_on_junk_in_any_argument():
    rnd = random.Random(2157)
    good_records = stuck_log().records
    for _ in range(1500):
        records = rnd.choice([rnd.choice(JUNK), [junk_record(rnd) for _ in range(rnd.randint(0, 6))], good_records + [junk_record(rnd)]])
        reg = rnd.choice([rnd.choice(JUNK), LADDER, registry(*[junk_strategy(rnd) for _ in range(rnd.randint(1, 3))]),
                          {"version": rnd.choice(JUNK), "strategies": rnd.choice(JUNK)}, {"ok": True, "registry": rnd.choice(JUNK)}])
        have = rnd.choice([rnd.choice(JUNK), HAVE, {rnd.choice(list(S.NEED_KINDS) + [1]): rnd.choice(JUNK)}])
        lim = rnd.choice([None, rnd.choice(JUNK), {"max_tokens": rnd.choice(JUNK)}, {rnd.choice(JUNK[:12]): 1}])
        for out in (S.next_strategy(records, reg, have, lim), S.stuck_signals(records, lim), S.validate_registry(reg),
                    S.validate_strategy(junk_strategy(rnd), have), S.validate_strategy(rnd.choice(JUNK), rnd.choice(JUNK))):
            assert type(out) is dict and out["ok"] in (True, False)
            if not out["ok"]:
                assert type(out["error"]) is str


def test_every_argument_position_takes_every_junk_value():
    base = {"next_strategy": [stuck_log().records, LADDER, HAVE, None], "stuck_signals": [stuck_log().records, None],
            "validate_registry": [LADDER], "validate_strategy": [strat("reframe"), HAVE]}
    for name, args in base.items():
        for pos in range(len(args)):
            for value in JUNK:
                out = getattr(S, name)(*[value if i == pos else a for i, a in enumerate(args)])
                assert type(out) is dict and out["ok"] in (True, False), (name, pos, value)


def test_every_strategy_field_takes_every_junk_value():
    for field in S.FIELDS:
        for value in JUNK:
            rec = dict(strat("reframe"), **{field: value})
            assert S.validate_strategy(rec, HAVE)["ok"] in (True, False)
            assert S.next_strategy(stuck_log().records, registry(rec), HAVE)["ok"] in (True, False)
    for kind in S.NEED_KINDS:
        for value in JUNK:
            assert S.validate_strategy(strat("reframe", needs={kind: value}), {kind: value})["ok"] in (True, False)


def test_a_record_field_the_log_cannot_hold_is_dropped_before_it_is_read():
    log = stuck_log()
    odd = [dict(r, agent=Odd()) if r["kind"] == "message" else r for r in log.records]
    assert S.stuck_signals(odd)["signals"] == []                        # the empty messages no longer belong to the agent
    deep = {"x": 1}
    for _ in range(S.MAX_DEPTH - 2):
        deep = {"x": deep}
    payload = {"verdict": "cannot decide", "x": deep}
    assert prooflog._shallow(payload) and "repeated_cannot_decide" in S.stuck_signals(log.records + [{"kind": "verdict", "payload": payload}] * 2)["signals"]
    payload = {"verdict": "cannot decide", "x": {"x": deep}}
    assert not prooflog._shallow(payload)                               # the same depth rule as the proof log
    assert S.stuck_signals(log.records + [{"kind": "verdict", "payload": payload}] * 2)["signals"] == ["no_gain", "stop_splitting"]
    wide = {"verdict": "cannot decide", "pad": list(range(S.MAX_NODES))}
    assert "repeated_cannot_decide" not in S.stuck_signals(log.records + [{"kind": "verdict", "payload": wide}] * 2)["signals"]
    fine = {"verdict": "cannot decide", "pad": list(range(S.MAX_NODES - 3))}
    assert "repeated_cannot_decide" in S.stuck_signals(log.records + [{"kind": "verdict", "payload": fine}] * 2)["signals"]


def test_the_answer_is_the_same_every_time():
    log = stuck_log()
    first = nxt(log.records)
    assert all(nxt(copy.deepcopy(log.records)) == first for _ in range(5))
    shuffled = registry(*reversed(LADDER["strategies"]))
    assert nxt(log.records, shuffled) == first


def test_the_code_names_no_subject_and_no_model_and_reads_no_clock():
    src = inspect.getsource(S)
    low = src.lower()
    for word in ("gpt", "claude", "gemini", "anthropic", "openai", "llama", "mistral", "ollama", "medic", "physic", "chemi", "ballist", "forensic", "finance",
                 "biolog", "xenobotany", "lawyer", "detective", "judge", "critic", "advocate"):
        assert word not in low, word
    tree = ast.parse(src)
    imported = sorted({a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                      | {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names})
    assert imported == ["core.court.crossexam", "core.court.rods", "core.court.tokens", "datetime.datetime", "datetime.timezone", "json", "re"]
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"now", "utcnow", "today", "time", "open", "urandom", "random"}


def test_every_public_function_is_covered_here():
    public = sorted(n for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__)
    assert public == ["next_strategy", "stuck_signals", "validate_registry", "validate_strategy"]
