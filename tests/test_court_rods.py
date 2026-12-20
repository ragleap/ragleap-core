"""Control rods (#2100): plain code over proof log records, no database."""
import copy
import hashlib
import inspect
import json
import random
import re
from datetime import datetime, timedelta, timezone

import pytest

from core.court import rods

T0 = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
REG = {"lead": "leader", "lead2": "leader", "lead3": "leader", "spec": "specialist", "spec2": "specialist", "work": "worker"}


def at(s):
    return (T0 + timedelta(seconds=s)).isoformat()


def req(agent, **kw):
    base = dict(agent=agent, parent="orchestrator", template="lead", package="p1", question="what is the total for " + agent, inputs=["E1"],
                expected="a number", accept="exact_sum", tokens=10)
    base.update(kw)
    return base


def R(**kw):
    return dict(req("a"), **kw)


class Log:
    """A stand-in for the proof log: a list of records, written the way an orchestrator would write them."""

    def __init__(self):
        self.records = []

    def add(self, kind, agent="", payload=None, tokens=0, s=0):
        self.records.append({"seq": len(self.records) + 1, "prev": "", "digest": "", "kind": kind, "agent": agent, "payload": payload or {},
                             "tokens": tokens, "at": at(s)})

    def ask(self, request, s=0, lim=None, reg=REG):
        out = rods.admit_spawn(self.records, request, lim, reg, at(s))
        if out["ok"]:
            self.add("spawn", request["parent"], rods.spawn_payload(request)["payload"], s=s)
        else:
            self.add("refusal", "rods", rods.refusal_payload(request, out["codes"])["payload"], s=s)
        return out

    def codes(self, request, s=0, lim=None, reg=REG):
        out = rods.admit_spawn(self.records, request, lim, reg, at(s))
        return None if out["ok"] else out["codes"]


def L(**kw):
    return rods.limits(**kw)


# ---------------------------------------------------------------- limits

def test_defaults_are_small_and_valid():
    out = rods.limits()
    assert out["ok"] is True and out["limits"] == rods.DEFAULTS
    assert (rods.DEFAULTS["max_depth"], rods.DEFAULTS["max_width"], rods.DEFAULTS["max_live"], rods.DEFAULTS["max_total"], rods.DEFAULTS["max_rounds"],
            rods.DEFAULTS["spawn_per_minute"]) == (3, 5, 10, 50, 5, 10)
    assert set(rods.DEFAULTS) == set(rods.HIGHEST)
    assert all(1 <= rods.DEFAULTS[k] <= rods.HIGHEST[k] for k in rods.DEFAULTS)


@pytest.mark.parametrize("name", sorted(rods.DEFAULTS))
def test_each_limit_accepts_one_and_its_highest_and_nothing_outside(name):
    assert rods.limits(**{name: 1})["limits"][name] == 1
    assert rods.limits(**{name: rods.HIGHEST[name]})["limits"][name] == rods.HIGHEST[name]
    for bad in (0, -1, rods.HIGHEST[name] + 1, True, 2.5, "3", None, [1]):
        assert rods.limits(**{name: bad}) == {"ok": False, "error": "bad_limit", "name": name}


def test_unknown_limit_and_other_forms_of_limits():
    assert rods.limits(max_depht=3) == {"ok": False, "error": "unknown_limit", "name": "max_depht"}
    assert rods.limits(**{"x" * 100: 1})["name"] == "x" * 40
    log = Log()
    assert rods.admit_spawn(log.records, req("a"), L(max_width=1), REG, at(0))["ok"] is True      # the result of limits() itself
    assert rods.admit_spawn(log.records, req("a"), {"max_width": 1}, REG, at(0))["ok"] is True    # the plain dict
    for bad in ([], "x", 5, {1: 2}, {"max_width": 0}, {"nope": 1}):
        assert rods.admit_spawn(log.records, req("a"), bad, REG, at(0))["ok"] is False
    assert rods.admit_spawn(log.records, req("a"), {"max_width": 0}, REG, at(0))["error"] == "bad_limit"
    assert rods.admit_spawn(log.records, req("a"), [], REG, at(0))["error"] == "bad_limits"


# ---------------------------------------------------------------- admission

def test_a_good_request_is_admitted_with_its_key_and_depth():
    out = rods.admit_spawn([], req("a1"), None, REG, at(0))
    want = hashlib.sha256(json.dumps({"i": ["E1"], "q": "what is the total for a1", "t": "lead"}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert out == {"ok": True, "key": want, "depth": 1}


def test_bad_records_templates_now():
    assert rods.admit_spawn("x", req("a"), None, REG, at(0)) == {"ok": False, "error": "bad_records"}
    assert rods.admit_spawn([1], req("a"), None, REG, at(0))["error"] == "bad_records"
    assert rods.MAX_RECORDS == 5000 and rods.MAX_TEXT == 2000 and rods.MAX_INPUTS == 50 and rods.MAX_TEMPLATES == 200
    assert rods.admit_spawn([{}] * (rods.MAX_RECORDS + 1), req("a"), None, REG, at(0))["error"] == "too_many_records"
    assert rods.admit_spawn([{}] * rods.MAX_RECORDS, req("a"), None, REG, at(0))["ok"] is True
    assert rods.admit_spawn([], req("a"), None, {"t%d" % i: "worker" for i in range(rods.MAX_TEMPLATES + 1)}, at(0))["error"] == "bad_templates"
    assert rods.admit_spawn([], req("a"), None, ["lead"] + ["t%d" % i for i in range(199)], at(0))["ok"] is True          # exactly 200 names
    assert rods.admit_spawn([], req("a"), None, ["lead"] + ["t%d" % i for i in range(200)], at(0))["error"] == "bad_templates"
    for bad in (None, 5, "lead", {"lead": "king"}, {"bad name": "leader"}, ["lead", ["x"]], [1], {"lead": ["leader"]}):
        assert rods.admit_spawn([], req("a"), None, bad, at(0)) == {"ok": False, "error": "bad_templates"}
    assert rods.admit_spawn([], req("a"), None, [str(i) for i in range(rods.MAX_TEMPLATES + 1)], at(0))["error"] == "bad_templates"
    assert rods.admit_spawn([], req("a"), None, ["lead"], at(0))["ok"] is True
    assert rods.admit_spawn([], req("a", template="x"), None, {"x": "worker"}, at(0))["ok"] is True
    assert rods.admit_spawn([], req("a"), None, REG, "yesterday") == {"ok": False, "error": "bad_now"}
    assert rods.admit_spawn([], req("a"), None, REG, "2026-12-19T12:00:00")["error"] == "bad_now"      # no time zone
    assert rods.admit_spawn([], req("a"), None, REG, T0)["ok"] is True
    assert rods.admit_spawn([], req("a"), None, REG, datetime(2026, 12, 19, 17, 30, tzinfo=timezone(timedelta(hours=5, minutes=30))))["ok"] is True


@pytest.mark.parametrize("bad", [
    None, "x", [], {}, R(agent=""), R(agent="bad id"), R(agent=5), R(parent="bad id"), req("a", package=""),
    req("a", template=5), req("a", question=5), req("a", question="   "), req("a", question="x" * 2001), req("a", inputs="E1"), req("a", inputs=None),
    req("a", inputs=["E1"] * 51), req("a", inputs=["bad id"]), req("a", inputs=[1]), req("a", tokens=-1), req("a", tokens=True), req("a", tokens=1.5),
    req("a", tokens=None), req("a", expected=5), req("a", accept=["x"]), req("a", expected="x" * 2001), req("a", accept="x" * 2001),
])
def test_a_badly_shaped_request_gets_exactly_bad_request(bad):
    assert rods.admit_spawn([], bad, None, REG, at(0)) == {"ok": False, "error": "refused", "codes": ["bad_request"]}


def test_the_edges_of_the_request_shape_are_allowed():
    for good in (req("a", question="x" * 2000), req("a", inputs=["E%d" % i for i in range(50)]), req("a", inputs=()), req("a", tokens=0),
                 req("a", expected="x" * 2000, accept="y" * 2000), R(agent="A" + "b" * 63), req("a", inputs=("E1",))):
        assert rods.admit_spawn([], good, None, REG, at(0))["ok"] is True, good
    assert rods.admit_spawn([], R(agent="A" + "b" * 64), None, REG, at(0))["codes"] == ["bad_request"]


def test_no_expected_output_and_no_acceptance_check():
    log = Log()
    for blank in ("", "   ", None):
        assert log.codes(req("a", expected=blank)) == ["no_expected_output"]
        assert log.codes(req("a", accept=blank)) == ["no_accept_check"]
    r = req("a")
    del r["expected"], r["accept"]
    assert log.codes(r) == ["no_expected_output", "no_accept_check"]


def test_unknown_template_and_agent_exists():
    log = Log()
    assert log.codes(req("a", template="ghost")) == ["unknown_template"]
    assert log.codes(req("orchestrator")) == ["agent_exists"]
    log.ask(req("a"))
    assert log.codes(req("a", question="another question")) == ["agent_exists"]


def test_only_the_orchestrator_and_a_live_leader_may_spawn():
    log = Log()
    log.ask(req("boss", template="lead"))
    log.ask(req("expert", template="spec"))
    assert log.codes(req("c1", parent="expert", template="work")) == ["parent_not_allowed"] == log.codes(req("c1", parent="ghost", template="work"))
    assert log.codes(req("c1", parent="boss", template="spec")) is None
    assert rods.admit_spawn(log.records, req("c1", parent="boss", template="spec"), None, ["lead", "spec"], at(0))["codes"] == ["parent_not_allowed"]   # a list of names: all specialists
    assert rods.admit_spawn(log.records, req("c1", parent="boss", template="spec"), None, {"lead": "specialist", "spec": "worker"}, at(0))["codes"] == ["parent_not_allowed"]
    log.add("note", payload={"done": "boss"})
    assert log.codes(req("c1", parent="boss", template="spec")) == ["parent_not_allowed"]
    log2 = Log()
    log2.ask(req("boss"))
    log2.add("human", payload={"action": "stop", "target": "agent", "id": "boss"})
    assert log2.codes(req("c1", parent="boss", template="spec")) == ["parent_not_allowed"]


def test_a_child_stays_in_its_parents_package():
    log = Log()
    log.ask(req("boss", package="p1"))
    assert log.codes(req("c1", parent="boss", template="spec", package="p2")) == ["bad_package"]
    assert log.codes(req("c1", parent="boss", template="spec", package="p1")) is None
    assert log.codes(req("c2", package="p2")) is None            # the orchestrator may open any package


def test_a_stopped_package_takes_no_more_agents_and_stops_its_live_ones():
    log = Log()
    log.ask(req("boss", package="p1"))
    log.ask(req("other", package="p2", question="other work"))
    log.add("human", payload={"action": "stop", "target": "package", "id": "p1"})
    assert log.codes(req("c1", package="p1", question="q")) == ["package_stopped"]
    state = rods.live_state(log.records)
    assert state["agents"]["boss"]["status"] == "stopped" and state["agents"]["other"]["status"] == "live"
    assert state["packages"]["p1"] == {"agents": 1, "live": 0, "stopped": True} and state["packages"]["p2"]["stopped"] is False
    assert rods.counters(log.records)["packages_stopped"] == 1
    log.add("human", payload={"action": "stop", "target": "package", "id": "never-used"})
    assert rods.live_state(log.records)["packages"]["never-used"] == {"agents": 0, "live": 0, "stopped": True}


def test_exact_duplicate_by_hash():
    log = Log()
    log.ask(req("a", question="What is the total of the invoices?", inputs=["E2", "E1"]))
    same = req("b", question="  what IS the total of the INVOICES ", inputs=["E1", "E2", "E1"])
    assert log.codes(same) == ["duplicate"]
    assert log.codes(req("b", question="what is the total of the invoices", inputs=["E1", "E2"], template="lead2")) is None
    assert log.codes(req("b", question="what is the total of the invoices", inputs=["E1"])) is None
    assert log.codes(req("b", question="what is the total of the invoices", inputs=["E1", "E2"], package="p9")) == ["duplicate"]      # the key has no package
    assert Log().codes(req("b", question="Stra\u00dfe")) is None
    straight = Log()
    straight.ask(req("a", question="Stra\u00dfe"))
    assert straight.codes(req("b", question="STRASSE")) == ["duplicate"]                  # case folding, not only lower case
    for ending in ("?", "!", ".", ";", " ?! "):
        assert log.codes(req("b", question="what is the total of the invoices" + ending, inputs=["E2", "E1"])) == ["duplicate"]
    assert log.codes(req("b", question="what is the total of the invoices?", inputs=["E1", "E3"])) is None
    log.add("note", payload={"done": "a"})
    assert log.codes(same) == ["duplicate"]                                   # a finished agent's result is reused
    log.add("note", payload={"stop": "a", "reason": "no_gain"})
    assert log.codes(same) == ["duplicate"]                                   # done stays done
    log2 = Log()
    log2.ask(req("a", question="q one"))
    log2.add("note", payload={"stop": "a", "reason": "no_gain"})
    assert log2.codes(req("b", question="q one")) is None                     # a stopped agent may be tried again


def test_recursion_same_template_as_an_ancestor_in_the_same_package():
    log = Log()
    log.ask(req("a", template="lead"))
    assert log.codes(req("b", parent="a", template="lead")) == ["recursion"]
    log.ask(req("b", parent="a", template="lead2"))
    assert log.codes(req("c", parent="b", template="lead")) == ["recursion"]      # the grandparent
    assert log.codes(req("c", parent="b", template="lead3")) is None
    forged = Log()
    forged.records = [{"kind": "spawn", "payload": {"agent": "a", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "q", "inputs": []}},
                      {"kind": "spawn", "payload": {"agent": "b", "parent": "a", "template": "lead2", "package": "p2", "question": "q", "inputs": []}}]
    assert forged.codes(req("c", parent="b", template="lead", package="p2")) is None      # same template, other package: allowed


def test_too_deep():
    log = Log()
    lim = L(max_depth=2, max_width=9)
    log.ask(req("a", template="lead"), lim=lim)
    log.ask(req("b", parent="a", template="lead2"), lim=lim)                # depth 2 is allowed
    assert rods.live_state(log.records)["agents"]["b"]["depth"] == 2
    assert log.codes(req("c", parent="b", template="lead3"), lim=lim) == ["too_deep"]
    assert log.codes(req("c", parent="b", template="lead3"), lim=L(max_depth=3)) is None
    assert rods.admit_spawn(log.records, req("c", parent="b", template="spec"), L(max_depth=3), REG, at(0))["depth"] == 3


def test_too_wide_counts_every_child_even_a_stopped_one():
    log = Log()
    lim = L(max_width=2)
    log.ask(req("a"), lim=lim)
    log.ask(req("b", question="other"), lim=lim)
    assert log.codes(req("c", question="third"), lim=lim) == ["too_wide"]
    assert log.codes(req("c", question="third"), lim=L(max_width=3)) is None
    log.add("note", payload={"stop": "a"})
    assert log.codes(req("c", question="third"), lim=lim) == ["too_wide"]
    log.ask(req("k1", parent="b", template="spec", question="k1"), lim=lim)
    assert log.codes(req("k2", parent="b", template="spec", question="k2"), lim=lim) is None      # another parent has its own width


def test_too_many_live_and_too_many_total():
    log = Log()
    lim = L(max_live=2, max_total=3, max_width=9)
    log.ask(req("a", question="1"), lim=lim)
    assert log.codes(req("b", question="2"), lim=lim) is None
    log.ask(req("b", question="2"), lim=lim)
    assert log.codes(req("c", question="3"), lim=lim) == ["too_many_live"]
    log.add("note", payload={"done": "a"})
    assert log.codes(req("c", question="3"), lim=lim) is None
    log.ask(req("c", question="3"), lim=lim)
    assert log.codes(req("d", question="4"), lim=lim) == ["too_many_live", "too_many_total"] or log.codes(req("d", question="4"), lim=lim) == ["too_many_total"]
    log.add("note", payload={"done": "b"})
    assert log.codes(req("d", question="4"), lim=lim) == ["too_many_total"]


def test_over_budget_counts_all_tokens_in_the_log():
    log = Log()
    log.add("message", "x", tokens=90)
    assert log.codes(req("a", tokens=10), lim=L(max_tokens=100)) is None
    assert log.codes(req("a", tokens=11), lim=L(max_tokens=100)) == ["over_budget"]
    log.add("check", "x", tokens=5)
    assert log.codes(req("a", tokens=10), lim=L(max_tokens=100)) == ["over_budget"]
    log.records[-1]["tokens"] = -50                                           # a negative number is not a refund
    assert log.codes(req("a", tokens=11), lim=L(max_tokens=100)) == ["over_budget"]
    log.records[-1]["tokens"] = True                                          # True is not a number of tokens: it counts as 0
    assert log.codes(req("a", tokens=10), lim=L(max_tokens=100)) is None
    assert log.codes(req("a", tokens=11), lim=L(max_tokens=100)) == ["over_budget"]


def test_out_of_time_counts_from_the_first_record():
    log = Log()
    log.add("case", s=0)
    assert log.codes(req("a"), s=60, lim=L(max_seconds=60)) is None
    assert log.codes(req("a"), s=61, lim=L(max_seconds=60)) == ["out_of_time"]
    two = Log()
    two.add("case", s=0)
    two.add("note", s=30)
    assert two.codes(req("a"), s=61, lim=L(max_seconds=60)) == ["out_of_time"]       # counted from the FIRST record, not the last
    log.records[0]["at"] = "nonsense"
    assert log.codes(req("a"), s=10 ** 5, lim=L(max_seconds=60)) is None       # no readable time: nothing to count from


def test_spawn_rate_window_is_sixty_seconds():
    log = Log()
    lim = L(spawn_per_minute=3, max_width=9, max_live=9)
    for i, s in enumerate((0, 1, 2)):
        assert log.ask(req("a%d" % i, question="q%d" % i), s=s, lim=lim)["ok"] is True
    assert log.codes(req("z", question="z"), s=59, lim=lim) == ["spawn_rate"]
    assert log.codes(req("z", question="z"), s=60, lim=lim) is None             # the first one is exactly 60 s old: out of the window
    assert log.codes(req("z", question="z"), s=-5, lim=lim) is None             # records from the future are not counted
    assert log.codes(req("z", question="z"), s=59, lim=L(spawn_per_minute=4, max_width=9, max_live=9)) is None


def test_every_code_that_applies_is_listed_in_a_fixed_order():
    log = Log()
    out = rods.admit_spawn(log.records, req("orchestrator", template="ghost", expected="", accept=""), None, REG, at(0))
    assert out == {"ok": False, "error": "refused", "codes": ["agent_exists", "unknown_template", "no_expected_output", "no_accept_check"]}
    log.ask(req("expert", template="spec", package="p1"))
    assert log.codes(req("c1", parent="expert", template="work", package="p2")) == ["bad_package", "parent_not_allowed"]       # the listed order, not the order of the checks
    assert list(rods.REFUSALS).index("bad_package") < list(rods.REFUSALS).index("parent_not_allowed")
    log.records.pop()
    assert all(out["codes"][i] != out["codes"][i + 1] for i in range(len(out["codes"]) - 1))
    log.add("human", payload={"action": "pause", "target": "case"})
    log.add("human", payload={"action": "stop", "target": "case"})
    assert log.codes(req("a")) == ["case_paused", "case_stopped"]
    assert rods.admit_spawn(log.records, None, None, REG, at(0))["codes"] == ["case_paused", "case_stopped", "bad_request"]


def test_pause_by_the_fuse_or_a_person_and_resume():
    log = Log()
    log.add("note", payload={"fuse": "pause", "reason": "spawn_rate"})
    assert log.codes(req("a")) == ["case_paused"]
    assert rods.live_state(log.records)["pause_reason"] == "fuse"
    log.add("note", payload={"fuse": "resume"})
    assert log.codes(req("a")) is None
    log.add("human", payload={"action": "pause", "target": "case"})
    assert log.codes(req("a")) == ["case_paused"] and rods.live_state(log.records)["pause_reason"] == "human"
    log.add("human", payload={"action": "resume", "target": "case"})
    assert log.codes(req("a")) is None and rods.counters(log.records)["paused"] is False
    log.add("human", payload={"action": "stop", "target": "case"})
    log.add("human", payload={"action": "resume", "target": "case"})
    assert log.codes(req("a")) == ["case_stopped"]                              # a resume does not lift a stop


# ---------------------------------------------------------------- the bad orchestrator

def test_a_deliberately_bad_orchestrator_cannot_get_past_the_ceilings():
    rnd = random.Random(2100)
    lim = L(max_depth=2, max_width=3, max_live=6, max_total=12, max_tokens=500, spawn_per_minute=5, max_seconds=100000)
    log, seen_codes, clock = Log(), set(), 0
    templates = ["lead", "lead2", "lead3", "spec", "spec2", "work", "ghost"]
    for n in range(400):
        clock += rnd.choice((0, 0, 1, 15, 70))
        live = [a for a, v in rods.live_state(log.records)["agents"].items() if v["status"] == "live"]
        kind = rnd.choice(("fresh", "again", "recursion", "specialist", "no_check", "no_output", "deep", "burst", "huge"))
        parent = rnd.choice(live + ["orchestrator"]) if live else "orchestrator"
        r = req("a%d" % n, parent=parent, template=rnd.choice(templates), package="p%d" % rnd.randint(1, 3), question="question %d" % rnd.randint(1, 30))
        if kind == "again" and log.records:
            last = [x for x in log.records if x["kind"] == "spawn"]
            if last:
                p = last[-1]["payload"]
                r.update(template=p["template"], question=p["question"], inputs=p["inputs"])
        if kind == "specialist":
            r.update(parent=rnd.choice(live) if live else "orchestrator", template="spec")
        if kind == "no_check":
            r["accept"] = ""
        if kind == "no_output":
            r["expected"] = None
        if kind == "huge":
            r["tokens"] = 10 ** 6
        out = log.ask(r, s=clock, lim=lim)
        if not out["ok"]:
            assert out["codes"] and set(out["codes"]) <= set(rods.REFUSALS)
            seen_codes.update(out["codes"])
        if rnd.random() < 0.05 and live:
            log.add("note", payload={rnd.choice(("done", "stop")): rnd.choice(live)}, s=clock)
        state = rods.live_state(log.records)
        assert state["total"] <= lim["limits"]["max_total"] and state["live"] <= lim["limits"]["max_live"]
        assert all(v["depth"] <= lim["limits"]["max_depth"] for v in state["agents"].values())
        assert max(state["children"].values() or [0]) <= lim["limits"]["max_width"]
        assert state["tokens"] <= 500
        keys = [v["key"] for v in state["agents"].values() if v["status"] != "stopped"]
        assert len(keys) == len(set(keys))                                    # never two live or finished agents with the same key
    assert {"duplicate", "unknown_template", "no_accept_check", "no_expected_output", "over_budget", "parent_not_allowed"} <= seen_codes
    counts = rods.counters(log.records)
    assert counts["spawned"] <= 12 and sum(counts["refused"].values()) >= 300 and counts["duplicates"] == counts["refused"]["duplicate"]


def test_a_burst_of_spawns_is_stopped_by_the_rate_rule_and_then_the_fuse():
    log, lim = Log(), L(spawn_per_minute=4, max_width=50, max_live=50, max_total=500, fuse_seconds=60)
    results = [log.ask(req("a%d" % i, question="burst %d" % i), s=0, lim=lim)["ok"] for i in range(30)]
    assert results == [True] * 4 + [False] * 26
    assert rods.fuse(log.records, lim, at(1)) == {"ok": True, "state": "pause", "reason": "spawn_rate", "attempts": 30, "tokens": 0}
    log.add("note", payload={"fuse": "pause", "reason": "spawn_rate"}, s=1)
    assert log.ask(req("late", question="late"), s=2, lim=lim)["codes"] == ["case_paused", "spawn_rate"]


# ---------------------------------------------------------------- payloads and near duplicates

def test_spawn_and_refusal_payloads():
    r = req("a1", question="  Total of   the INVOICES? ", inputs=["E2", "E1", "E1"])
    out = rods.spawn_payload(r)
    key = rods.admit_spawn([], r, None, REG, at(0))["key"]
    assert out == {"ok": True, "payload": {"agent": "a1", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "total of the invoices",
                                           "inputs": ["E1", "E2"], "expected": "a number", "accept": "exact_sum", "key": key}}
    assert rods.spawn_payload(None) == {"ok": False, "error": "bad_request"}
    assert rods.refusal_payload(r, ["duplicate", "bad_request", "duplicate"]) == {"ok": True, "payload": {"gate": "rods", "subject": "a1", "codes": ["bad_request", "duplicate"]}}
    assert rods.refusal_payload("x", ["duplicate"])["payload"]["subject"] == "" == rods.refusal_payload({"agent": "bad id"}, ["duplicate"])["payload"]["subject"]
    for bad in (None, [], "duplicate", ["nope"], [5], ["duplicate", "nope"]):
        assert rods.refusal_payload(r, bad) == {"ok": False, "error": "bad_codes"}


def test_near_duplicates_are_only_flagged_never_refused():
    log = Log()
    log.ask(req("a", question="compute total of all invoices in this file one", inputs=["E1"]))
    near = req("b", question="compute total of all invoices in this file two", inputs=["E1"])
    assert log.codes(near) is None
    out = rods.near_duplicate_flags(log.records, near)
    assert out["ok"] is True and out["near_duplicate_flags"] == [{"agent": "a", "similarity": "4/5"}] and len(out["key"]) == 64
    log.ask(req("c", question="a b c", inputs=["E1"], package="p2"))
    log.ask(req("d", question="a b c d e", inputs=["E1"]))

    def flags(**kw):
        return [(f["agent"], f["similarity"]) for f in rods.near_duplicate_flags(log.records, req("x", **kw))["near_duplicate_flags"]]
    assert flags(question="a b c d") == [("d", "4/5")]                       # 4 of 5 words
    assert flags(question="a b c d e f") == [("d", "5/6")]
    assert flags(question="a b c") == []                                     # 3 of 5
    assert flags(question="a b c d e") == []                                 # the same words: a refusal, not a flag
    assert flags(question="a b c d", template="lead2") == []                 # another template
    assert flags(question="a b c d", package="p2") == []                     # another package
    assert flags(question="e e e e") == [] and flags(question="???") == []
    assert rods.near_duplicate_flags([], None) == {"ok": False, "error": "bad_request"}
    assert rods.near_duplicate_flags(None, near)["error"] == "bad_records"
    log.add("spawn", "orchestrator", {"agent": "bad id", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "a b c d f"})
    log.add("spawn", "orchestrator", {"agent": "z9", "parent": "orchestrator", "template": "lead", "package": "p1", "question": 5})
    assert flags(question="a b c d") == [("d", "4/5")]
    many = Log()
    for i in range(30):
        many.add("spawn", "orchestrator", {"agent": "n%d" % i, "parent": "orchestrator", "template": "lead", "package": "p1", "question": "alpha beta gamma delta %d" % i})
    assert len(rods.near_duplicate_flags(many.records, req("x", question="alpha beta gamma delta"))["near_duplicate_flags"]) == 20 == rods.MAX_FLAGS


# ---------------------------------------------------------------- progress

def agent_log(*events, agent="a", reg=REG):
    log = Log()
    log.ask(req(agent))
    for n, (kind, payload) in enumerate(events):
        log.add(kind, agent, payload, s=n + 1)
    return log


def test_progress_unknown_ended_and_the_limits_input():
    log = agent_log()
    assert rods.check_progress(log.records, "ghost", None) == {"ok": False, "error": "unknown_agent"}
    assert rods.check_progress(log.records, 5, None)["error"] == "unknown_agent"
    assert rods.check_progress(log.records, "a", [])["error"] == "bad_limits"
    assert rods.check_progress("x", "a", None)["error"] == "bad_records"
    log.add("note", payload={"done": "a"})
    assert rods.check_progress(log.records, "a", None) == {"ok": True, "action": "stop", "reason": "ended"}


def test_progress_stops_after_steps_without_gain_but_not_before():
    good = ("check", {"ok": True})
    idle = ("message", {})
    lim = L(progress_steps=3, progress_failures=9)
    assert rods.check_progress(agent_log(idle, idle).records, "a", lim) == {"ok": True, "action": "continue", "reason": "progressing"}       # too early
    assert rods.check_progress(agent_log(idle, idle, idle).records, "a", lim) == {"ok": True, "action": "stop", "reason": "no_gain"}
    assert rods.check_progress(agent_log(good, idle, idle).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(idle, good, idle).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(idle, idle, good).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(good, idle, idle, idle).records, "a", lim)["action"] == "stop"        # the gain is outside the last three
    for gain in (("evidence", {}), ("note", {"answered": "q1"})):
        assert rods.check_progress(agent_log(idle, idle, gain).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(idle, idle, ("note", {"other": 1})).records, "a", lim)["action"] == "stop"
    assert rods.check_progress(agent_log(idle, idle, ("check", {"ok": "yes"})).records, "a", lim)["action"] == "stop"
    assert rods.check_progress(agent_log(idle, idle, idle).records, "a", L(progress_steps=4, progress_failures=9))["action"] == "continue"


def test_progress_stops_after_failed_checks_in_a_row():
    bad, good, idle = ("check", {"ok": False}), ("check", {"ok": True}), ("message", {})
    lim = L(progress_steps=50, progress_failures=3)
    assert rods.check_progress(agent_log(bad, bad).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(bad, bad, bad).records, "a", lim) == {"ok": True, "action": "stop", "reason": "failed_checks"}
    assert rods.check_progress(agent_log(bad, bad, good, bad).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(bad, bad, idle, bad).records, "a", lim)["action"] == "stop"        # other records in between do not reset it
    assert rods.check_progress(agent_log(bad, bad, bad, good).records, "a", lim)["action"] == "continue"
    assert rods.check_progress(agent_log(bad, bad, ("check", {"ok": None}), bad).records, "a", lim)["action"] == "continue"      # only an exact false is a failed check
    assert rods.check_progress(agent_log(bad, bad, bad).records, "a", L(progress_steps=50, progress_failures=4))["action"] == "continue"
    other = agent_log(bad, bad)
    other.add("check", "someone-else", {"ok": False})
    assert rods.check_progress(other.records, "a", lim)["action"] == "continue"                            # another agent's failure is not this agent's


def test_package_gain_and_the_stop_of_fission():
    log = Log()
    log.ask(req("a", package="p1"))
    log.ask(req("b", package="p1", question="second"))
    log.ask(req("z", package="p2", question="elsewhere"))
    lim = L(progress_steps=3, min_gain=2)
    assert rods.package_gain(log.records, "ghost", lim) == {"ok": False, "error": "unknown_package"}
    assert rods.package_gain(log.records, 5, lim)["error"] == "unknown_package"
    assert rods.package_gain([], "p1", lim)["error"] == "unknown_package"
    assert rods.package_gain(log.records, "p1", [])["error"] == "bad_limits"
    log.add("check", "a", {"ok": True}, s=1)
    log.add("message", "b", {}, s=2)
    assert rods.package_gain(log.records, "p1", lim) == {"ok": True, "action": "continue", "reason": "too_early", "gain": 1}
    log.add("check", "z", {"ok": True}, s=3)                                          # another package: no gain for p1
    log.add("message", "a", {}, s=4)
    assert rods.package_gain(log.records, "p1", lim) == {"ok": True, "action": "stop_splitting", "reason": "no_gain", "gain": 1}       # 1 of the last 3 < 2
    log.add("evidence", "b", {}, s=5)
    assert rods.package_gain(log.records, "p1", lim)["gain"] == 1
    log.add("check", "a", {"ok": True}, s=6)
    assert rods.package_gain(log.records, "p1", lim) == {"ok": True, "action": "continue", "reason": "gain", "gain": 2}
    assert rods.package_gain(log.records, "p1", L(progress_steps=3, min_gain=3))["action"] == "stop_splitting"
    assert rods.package_gain(log.records, "p2", lim)["reason"] == "too_early"


# ---------------------------------------------------------------- fuse, counters, state

def test_fuse_on_attempts_and_on_tokens_with_both_edges():
    lim = L(spawn_per_minute=10, burn_per_minute=1000, fuse_seconds=60)
    log = Log()
    for i in range(10):
        log.add("refusal", "rods", {"gate": "rods", "subject": "x", "codes": ["duplicate"]}, s=i)
    assert rods.fuse(log.records, lim, at(30)) == {"ok": True, "state": "ok", "reason": "within_limits", "attempts": 10, "tokens": 0}
    log.add("spawn", "orchestrator", {"agent": "q", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "q", "inputs": []}, s=10)
    assert rods.fuse(log.records, lim, at(30))["reason"] == "spawn_rate"
    assert rods.fuse(log.records, lim, at(59))["state"] == "pause"                  # 11 attempts in the last 60 seconds
    assert rods.fuse(log.records, lim, at(60)) == {"ok": True, "state": "ok", "reason": "within_limits", "attempts": 10, "tokens": 0}    # the first one is exactly 60 s old: out
    assert rods.fuse(log.records, lim, at(-1))["attempts"] == 0                      # records from the future do not count
    burn = Log()
    burn.add("message", "x", tokens=1000, s=0)
    assert rods.fuse(burn.records, lim, at(10))["state"] == "ok"
    burn.add("message", "x", tokens=1, s=1)
    assert rods.fuse(burn.records, lim, at(10)) == {"ok": True, "state": "pause", "reason": "token_burn", "attempts": 0, "tokens": 1001}
    assert rods.fuse(burn.records, lim, at(60))["tokens"] == 1                      # the old tokens left the window
    slow = L(spawn_per_minute=10, burn_per_minute=1000, fuse_seconds=120)
    assert rods.fuse(burn.records, slow, at(10))["state"] == "ok"                   # 1001 tokens in 120 s is 500 a minute
    for i in range(20):
        burn.add("refusal", "rods", {"gate": "rods", "codes": ["duplicate"]}, s=i)
    assert rods.fuse(burn.records, slow, at(30))["state"] == "ok"
    burn.add("refusal", "rods", {"gate": "rods", "codes": ["duplicate"]}, s=20)
    assert rods.fuse(burn.records, slow, at(30))["reason"] == "spawn_rate"
    assert rods.fuse(burn.records, lim, "x")["error"] == "bad_now" and rods.fuse(burn.records, [], at(0))["error"] == "bad_limits"


def test_fuse_already_paused_and_back_after_resume():
    log = Log()
    log.add("note", payload={"fuse": "pause"})
    assert rods.fuse(log.records, None, at(0)) == {"ok": True, "state": "pause", "reason": "already_paused"}
    log.add("note", payload={"fuse": "resume"})
    assert rods.fuse(log.records, None, at(0))["state"] == "ok"


def test_unknown_refusal_codes_are_not_counted_and_a_record_without_a_time_is_harmless():
    log = Log()
    log.add("refusal", "rods", {"gate": "rods", "codes": ["nope", 5, ["x"], "duplicate"]})
    log.records.append({"kind": "refusal", "payload": {"gate": "rods", "codes": ["duplicate"]}})
    log.records.append({"kind": "message", "tokens": 5})
    assert rods.counters(log.records)["refused"] == {"duplicate": 2}
    assert rods.fuse(log.records, None, at(1))["state"] == "ok"
    assert rods.fuse(log.records, None, at(1))["attempts"] == 1 and rods.fuse(log.records, None, at(1))["tokens"] == 0


def test_refusals_of_other_gates_do_not_count_toward_the_fuse():
    log = Log()
    for i in range(30):
        log.add("refusal", "gate", {"gate": "proof", "codes": ["duplicate"]}, s=i)
    assert rods.fuse(log.records, None, at(30))["attempts"] == 0 and rods.counters(log.records)["refused"] == {}


def test_counters_and_live_state():
    log = Log()
    for i, tpl in enumerate(("lead", "lead2", "lead3")):
        log.ask(req("a%d" % i, template=tpl, question="q%d" % i), s=i)
    log.ask(req("a0", question="other"), s=5)                                      # refused: agent_exists
    log.ask(req("d", question="q1", template="lead2"), s=6)                           # refused: duplicate
    log.add("note", payload={"done": "a0"})
    log.add("note", payload={"stop": "a1", "reason": "no_gain"})
    log.add("note", payload={"stop": "a0"})                                         # already done: no change
    log.add("note", payload={"done": "nobody"})
    log.add("note", payload={"stop": ["list"]})
    log.add("human", payload={"action": "stop", "target": "agent", "id": "a2"})
    log.add("human", payload={"action": "stop", "target": "agent", "id": "ghost"})
    log.add("human", payload={"action": "stop", "target": "agent", "id": ["x"]})
    log.add("human", payload={"action": "pause", "target": "package", "id": "p1"})        # not a thing: ignored
    log.records[0]["tokens"] = 7
    assert rods.counters(log.records) == {"ok": True, "spawned": 3, "alive": 0, "finished": 1, "stopped": 2, "refused": {"agent_exists": 1, "duplicate": 1},
                                          "duplicates": 1, "packages_stopped": 0, "paused": False, "case_stopped": False, "tokens": 7}
    state = rods.live_state(log.records)
    assert state["total"] == 3 and state["live"] == 0 and state["children"] == {"orchestrator": 3} and state["ignored"] == 0
    assert [s for s in state["spawn_times"]] == [at(0), at(1), at(2)]
    assert state["agents"]["a0"]["status"] == "done" and state["agents"]["a1"]["status"] == "stopped" and state["packages"]["p1"] == {"agents": 3, "live": 0, "stopped": False}


def test_odd_records_are_ignored_and_counted_not_trusted():
    good = {"agent": "a", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "q", "inputs": []}
    recs = [{"kind": "spawn", "payload": json.dumps(good), "at": at(0)},                     # a payload kept as text is read
            {"kind": "spawn", "payload": good},                                              # the same agent again
            {"kind": "spawn", "payload": dict(good, agent="orchestrator")},
            {"kind": "spawn", "payload": dict(good, agent="b", parent="ghost")},
            {"kind": "spawn", "payload": dict(good, agent="c", package="bad id")},
            {"kind": "spawn", "payload": dict(good, agent="d", template=5)},
            {"kind": "spawn", "payload": "not json"}, {"kind": "spawn", "payload": [1]}, {"kind": "spawn"},
            {"kind": "spawn", "payload": dict(good, agent="e", question=5)},
            {"kind": "note", "payload": "x" * 10}, {"kind": 5}, {}]
    state = rods.live_state(recs)
    assert state["ok"] is True and sorted(state["agents"]) == ["a", "e"] and state["ignored"] == 8 and state["agents"]["e"]["key"] is None and state["agents"]["a"]["key"]
    assert rods.live_state("x")["error"] == "bad_records" and rods.counters(5)["error"] == "bad_records"
    assert rods.live_state(tuple(recs[:1]))["total"] == 1
    deep = "[" * 200000
    assert rods.live_state([{"kind": "spawn", "payload": deep}])["ignored"] == 1


def test_a_replay_after_a_restart_gives_the_same_answers():
    log = Log()
    for i in range(6):
        log.ask(req("a%d" % i, question="q%d" % i), s=i * 20)
    log.add("check", "a0", {"ok": True}, s=130)
    again = copy.deepcopy(log.records)
    for call in (lambda r: rods.live_state(r), lambda r: rods.counters(r), lambda r: rods.fuse(r, None, at(140)), lambda r: rods.check_progress(r, "a0", None),
                 lambda r: rods.package_gain(r, "p1", None), lambda r: rods.admit_spawn(r, req("n"), None, REG, at(140)),
                 lambda r: rods.near_duplicate_flags(r, req("n", question="q1 more"))):
        assert call(log.records) == call(again) == call(tuple(again))


def test_time_zones_are_compared_in_one_zone():
    log = Log()
    log.records.append({"kind": "spawn", "agent": "orchestrator", "tokens": 0, "at": "2026-12-19T17:30:00+05:30",
                        "payload": {"agent": "a", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "q", "inputs": []}})
    lim = L(spawn_per_minute=1)
    assert rods.admit_spawn(log.records, req("b", question="other"), lim, REG, at(30))["codes"] == ["spawn_rate"]     # 12:00 UTC
    for odd in ("0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00", "2026-13-01T00:00:00+00:00"):
        assert rods.fuse([{"kind": "spawn", "at": odd}], None, odd)["ok"] in (True, False)


# ---------------------------------------------------------------- never raises, no names in the code

def test_nothing_raises_on_odd_input():
    rnd = random.Random(7)
    pool = [None, "", "x", "a b", "\ud800", 0, 1, -5, 10 ** 400, 2.5, float("nan"), True, [], [1], {}, {"a": 1}, [{}], [{"kind": "spawn", "payload": {}}], (1,), object(),
            "0001-01-01T00:00:00+05:00", at(0), REG, ["lead"], {"max_depth": 2}, req("a"), dict(req("a"), inputs=[[1]]), dict(req("a"), agent=[1]), T0]
    calls = [("live_state", 1), ("counters", 1), ("admit_spawn", 5), ("spawn_payload", 1), ("refusal_payload", 2), ("near_duplicate_flags", 2),
             ("check_progress", 3), ("package_gain", 3), ("fuse", 3)]
    for name, n in calls:
        for _ in range(400):
            out = getattr(rods, name)(*[rnd.choice(pool) for _ in range(n)])
            assert isinstance(out, dict) and "ok" in out
    for _ in range(300):
        assert isinstance(rods.limits(**{rnd.choice(("max_depth", "nope", "min_gain")): rnd.choice(pool)}), dict)
    rec = {"kind": "spawn", "payload": {"agent": "a", "parent": "orchestrator", "template": "lead", "package": "p", "question": "q", "inputs": []}}
    for field, odd in (("agent", [1]), ("at", [1]), ("tokens", [1]), ("payload", {"stop": [1]})):
        for fn in (rods.live_state, rods.counters):
            assert fn([dict(rec, **{field: odd}), {"kind": "note", "agent": [1], "payload": {"stop": {"x": 1}, "done": [2]}}])["ok"] is True
        assert rods.check_progress([dict(rec, **{field: odd})], "a", None)["ok"] in (True, False)
        assert rods.package_gain([dict(rec, **{field: odd}), {"kind": "check", "agent": [1]}], "p", None)["ok"] in (True, False)


def test_the_code_names_no_subject_and_no_model():
    src = inspect.getsource(rods).lower()
    for word in ("gpt", "claude", "gemini", "anthropic", "openai", "llama", "mistral", "ollama", "medic", "physic", "chemi", "ballist", "forensic", "finance",
                 "biolog", "xenobotany", "lawyer", "detective", "judge", "critic", "advocate"):
        assert word not in src, word


def test_every_public_function_is_covered_here():
    public = sorted(n for n, f in inspect.getmembers(rods, inspect.isfunction) if not n.startswith("_") and f.__module__ == rods.__name__)
    assert public == sorted(["admit_spawn", "check_progress", "counters", "fuse", "limits", "live_state", "near_duplicate_flags", "package_gain",
                             "refusal_payload", "spawn_payload"])


class _RaisesOnCompare:
    def __eq__(self, other):
        raise RuntimeError("compare")

    __hash__ = object.__hash__


def test_progress_ignores_a_record_whose_agent_cannot_be_compared():
    log = agent_log(("check", {"ok": True}))
    log.records.append({**log.records[-1], "agent": _RaisesOnCompare()})
    assert rods.check_progress(log.records, "a", None)["ok"] is True
