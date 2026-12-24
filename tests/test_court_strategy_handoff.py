"""Offline fixture for NTH recovery (#2288).
Unlike the all-failing ladder simulation, this exercises a successful change of
specialist through the actual registry and rods. The question rewrite is scripted:
this is contract evidence, not a run loop or a measurement of model intelligence.
"""
from copy import deepcopy

from core.court import forensics, prooflog, registry, rods, strategies
from tests.test_court_strategies import Log, at


LIMITS = {"max_tokens": 60}
CHECKER = "arithmetic"
TEMPLATES = {
    "quick-reader": {
        "name": "Quick reader", "role": "worker", "fields": ["arithmetic"],
        "tags": ["estimate"], "checkers": [CHECKER], "accept": CHECKER,
        "expected": "a checked total", "token_cap": 20, "level": "A",
    },
    "exact-reader": {
        "name": "Exact reader", "role": "worker", "fields": ["arithmetic"],
        "tags": ["exact"], "checkers": [CHECKER], "accept": CHECKER,
        "expected": "an exact computed total", "token_cap": 20, "level": "A",
    },
}
CASE_REGISTRY = {"version": 1, "templates": TEMPLATES, "checkers": {CHECKER: {"level": "A"}}}
DEPLOYED = {"templates": list(TEMPLATES), "checkers": [CHECKER]}
STRATEGIES = {
    "version": 1,
    "strategies": [
        {"id": "ask-unavailable", "name": "Ask unavailable specialist", "cost": "cheap",
         "fits": ["failed_checks"], "changes": ["team"], "needs": {"templates": ["not-installed"]}},
        {"id": "exact-recount", "name": "Exact recount", "cost": "medium",
         "fits": ["failed_checks"], "changes": ["question", "team"],
         "needs": {"templates": ["exact-reader"], "checkers": [CHECKER]}},
    ],
}


def request_for(claim, question, tag, remaining):
    """Propose from reviewed registry data, not from model-granted capabilities."""
    case = {
        "id": "fixture-case", "tokens": remaining,
        "claims": [{"id": claim, "question": question, "fields": ["arithmetic"],
                    "tags": [tag], "inputs": ["E1"]}],
    }
    plan = registry.plan(case, CASE_REGISTRY)
    assert plan["ok"], plan
    assert len(plan["plan"]["agents"]) == 1
    return registry.spawn_request(plan["plan"]["agents"][0])


def admit(log, request, limits, seconds):
    """Use the cumulative log, not a fresh per-plan budget, to authorise a spawn."""
    roles = {identity: data["role"] for identity, data in TEMPLATES.items()}
    decision = rods.admit_spawn(log.records, request, limits, roles, at(seconds))
    if decision["ok"]:
        payload = rods.spawn_payload(request)["payload"]
        log.add("spawn", "orchestrator", payload, tokens=request["tokens"], s=seconds)
    else:
        payload = rods.refusal_payload(request, decision["codes"])["payload"]
        log.add("refusal", "rods", payload, s=seconds)
    return decision


def check(log, request, proposed, seconds):
    """The answer is verified independently before it contributes progress."""
    checked = forensics.check_equation("12 * 7", proposed)
    log.add("check", request["agent"], {"checker": CHECKER, "subject": "C1",
                                       "ok": checked["ok"]}, s=seconds)
    return checked


def after_failed_approach(limits):
    log = Log()
    initial = request_for("c1", "Estimate the number of pens", "estimate", limits["max_tokens"])
    assert initial["template"] == "quick-reader"
    assert admit(log, initial, limits, 0)["ok"]
    # Deliberately wrong, scripted answers trigger the real progress rule.
    for second, wrong in enumerate(("83", "85", "86"), start=1):
        assert not check(log, initial, wrong, second)["ok"]
    progress = rods.check_progress(log.records, initial["agent"], limits)
    assert progress["action"] == "stop" and progress["reason"] == "failed_checks"
    log.add("note", "orchestrator", {"stop": initial["agent"], "reason": progress["reason"]}, s=4)
    return log


def recover(log, limits):
    choice = strategies.next_strategy(log.records, STRATEGIES, DEPLOYED, limits)
    assert choice["ok"] and choice["outcome"] == "chosen"
    assert choice["strategy"]["id"] == "exact-recount"
    assert "failed_checks" in choice["signals"] and "failed_checks" in choice["reason"]
    assert {"strategy": "ask-unavailable", "why": "needs_not_registered",
            "needs": ["templates:not-installed"]} in choice["skipped"]
    # Replaying the same log before committing the choice yields the same choice.
    assert strategies.next_strategy(deepcopy(log.records), STRATEGIES, DEPLOYED, limits) == choice
    log.entries(choice, s=5)
    return choice


def test_failed_approach_changes_to_registered_specialist_and_checked_result():
    limits = deepcopy(LIMITS)
    original = deepcopy((limits, CASE_REGISTRY, STRATEGIES, DEPLOYED))
    log = after_failed_approach(limits)
    choice = recover(log, limits)
    # The fixture supplies the new question; the selected strategy is data-driven.
    # The executor has not acquired any new registered capability.
    remaining = limits["max_tokens"] - rods.counters(log.records)["tokens"]
    request = request_for("c2", "Compute the total exactly from the record", "exact", remaining)
    assert request["template"] in choice["strategy"]["needs"]["templates"]
    assert admit(log, request, limits, 6)["ok"]
    assert check(log, request, "84", 7)["exact"]
    assert rods.check_progress(log.records, request["agent"], limits)["action"] == "continue"
    log.add("note", "orchestrator", {"done": request["agent"]}, s=8)
    counters = rods.counters(log.records)
    assert counters["spawned"] == 2 and counters["stopped"] == 1 and counters["finished"] == 1
    assert counters["tokens"] == 40 <= limits["max_tokens"]
    replay = prooflog.replay(log.records)
    assert [item["ok"] for item in replay["checks"]] == [False, False, False, True]
    assert replay["verdict"] is None  # a checked figure is not a court verdict
    assert (limits, CASE_REGISTRY, STRATEGIES, DEPLOYED) == original


def test_recovery_choice_cannot_grant_tokens_and_is_not_retried():
    limits = {"max_tokens": 30}
    log = after_failed_approach(limits)
    recover(log, limits)
    # Even a caller proposing a fresh plan at the original limit cannot bypass
    # the cumulative admission check against the existing log.
    request = request_for("c2", "Compute the total exactly from the record", "exact", limits["max_tokens"])
    refused = admit(log, request, limits, 6)
    assert refused["ok"] is False and "over_budget" in refused["codes"]
    assert rods.counters(log.records)["tokens"] == 20
    result = strategies.next_strategy(log.records, STRATEGIES, DEPLOYED, limits)
    assert result["outcome"] == "exhausted" and result["verdict"] == "cannot decide"
    assert [s["strategy"] for s in result["report"]["tried"]] == ["exact-recount"]
    log.entries(result, s=7)
    assert rods.counters(log.records)["spawned"] == 1


def test_human_pause_stops_recovery_before_choosing_any_strategy():
    log = after_failed_approach(LIMITS)
    log.add("human", "person", {"action": "pause", "target": "case"}, s=5)
    result = strategies.next_strategy(log.records, STRATEGIES, DEPLOYED, LIMITS)
    assert result["ok"] is False and result["error"] == "rods_stop"
    assert "case_paused" in result["stops"] and "strategy" not in result
    assert result["report"]["tried"] == []
