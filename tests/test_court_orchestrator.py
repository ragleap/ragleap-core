"""AI court: the chief orchestrator's plan, its next step and its budget (stage #1881)."""

from core.court import orchestrator as O

FIELDS = frozenset({"documents", "internet", "numbers"})
CHECKERS = frozenset({"checksum", "quote"})
TOOLS = frozenset({"ledger_read"})
LEADERS = frozenset({"lead_docs", "lead_net"})
CASE = {"id": "case-1", "claims": [{"id": "C1"}, {"id": "C2"}, {"id": "C3"}]}


def card(card_id="docs_quote", field="documents", leader="lead_docs", cap=400, **more):
    record = {
        "card_id": card_id,
        "version": 1,
        "name": "Quote checker",
        "field": field,
        "checker_ids": ["quote"],
        "tool_ids": ["ledger_read"],
        "model_tier": "small",
        "token_cap": cap,
        "must_cite": True,
        "leader_id": leader,
    }
    record.update(more)
    return record


def plan_of(*cards, case_tokens=100_000, **limits):
    return O.plan(
        CASE,
        list(cards),
        fields=FIELDS,
        checkers=CHECKERS,
        tools=TOOLS,
        leaders=LEADERS,
        case_tokens=case_tokens,
        **limits,
    )


def test_plan_assigns_one_claim_per_specialist_in_a_stable_order():
    result = plan_of(
        card("num_check", field="numbers", leader="lead_docs"), card("docs_quote")
    )
    assert result["ok"] is True
    assignments = result["plan"]["assignments"]
    assert [item["specialist"] for item in assignments] == ["docs_quote", "num_check"]
    assert [item["claim"] for item in assignments] == ["C1", "C2"]
    assert assignments[0]["package"] == "documents-01"
    assert (
        plan_of(
            card("num_check", field="numbers", leader="lead_docs"), card("docs_quote")
        )
        == result
    )


def test_a_second_card_for_the_same_claim_is_refused_not_queued():
    case = {"id": "case-1", "claims": [{"id": "C1"}]}
    result = O.plan(
        case,
        [card("a_one"), card("b_two")],
        fields=FIELDS,
        checkers=CHECKERS,
        tools=TOOLS,
        leaders=LEADERS,
        case_tokens=10_000,
    )
    assert result == {
        "ok": False,
        "error": "duplicate_claim",
        "claim": "C1",
        "card": "b_two",
    }


def test_a_card_that_fails_validation_refuses_the_whole_plan():
    assert plan_of(card(must_cite=False)) == {"ok": False, "error": "bad_card"}
    assert plan_of(card(field="unknown")) == {"ok": False, "error": "bad_card"}


def test_the_agent_limit_is_refused_before_anything_is_priced():
    result = plan_of(card("a_one"), card("b_two"), max_agents=1)
    assert result["ok"] is False and result["error"] == "too_many_agents"


def test_a_plan_over_the_case_budget_is_refused():
    result = plan_of(
        card("a_one", cap=6000), card("b_two", cap=6000), case_tokens=10_000
    )
    assert result == {
        "ok": False,
        "error": "over_budget",
        "case_tokens": 10_000,
        "asked": 12_000,
    }


def test_the_children_limit_is_per_field():
    result = plan_of(card("a_one"), card("b_two"), card("c_three"), max_children=2)
    assert (
        result["ok"] is False
        and result["error"] == "too_many_children"
        and result["field"] == "documents"
    )


def test_an_empty_or_malformed_case_is_refused():
    assert O.plan(
        {"id": "case-1", "claims": []},
        [card()],
        fields=FIELDS,
        checkers=CHECKERS,
        tools=TOOLS,
        leaders=LEADERS,
        case_tokens=10_000,
    ) == {"ok": False, "error": "bad_claims"}
    assert O.plan(
        "case-1",
        [card()],
        fields=FIELDS,
        checkers=CHECKERS,
        tools=TOOLS,
        leaders=LEADERS,
        case_tokens=10_000,
    ) == {"ok": False, "error": "bad_case"}


def good_plan():
    return plan_of(card("a_one"), card("b_two"))["plan"]


def spawn(package, field="documents", agent="a_one", used=100):
    return {
        "kind": "spawn",
        "agent": agent,
        "tokens": used,
        "payload": {"package": package, "field": field},
    }


CHAIN_OK = {"ok": True, "length": 1, "head": "a" * 64}


def test_next_step_refuses_a_log_whose_chain_does_not_verify():
    broken = {"ok": False, "error": "chain_broken", "seq": 2, "problem": "digest"}
    assert O.next_step(good_plan(), [], broken) == {
        "ok": False,
        "error": "chain",
        "chain": broken,
    }


def test_next_step_walks_the_packages_in_plan_order():
    plan = good_plan()
    first = O.next_step(plan, [], CHAIN_OK)
    assert first["ok"] is True and first["step"]["package"] == "documents-01"
    second = O.next_step(plan, [spawn("documents-01")], CHAIN_OK)
    assert second["step"]["package"] == "documents-02"


def test_next_step_waits_for_spawned_packages_then_finishes():
    plan = good_plan()
    waiting = O.next_step(
        plan, [spawn("documents-01"), spawn("documents-02", agent="b_two")], CHAIN_OK
    )
    assert waiting["ok"] is True and waiting["waiting"] == [
        "documents-01",
        "documents-02",
    ]
    finished = [
        spawn("documents-01"),
        spawn("documents-02", agent="b_two"),
        {"kind": "check", "payload": {"package": "documents-01"}},
        {"kind": "message", "payload": {"package": "documents-02"}},
    ]
    assert O.next_step(plan, finished, CHAIN_OK)["done"] is True


def test_a_refused_step_stops_the_walk_instead_of_retrying():
    plan = good_plan()
    records = [
        spawn("documents-01"),
        {"kind": "refusal", "payload": {"package": "documents-02"}},
    ]
    result = O.next_step(plan, records, CHAIN_OK)
    assert result == {"ok": False, "error": "refused_step", "package": "documents-02"}


def test_budget_charges_what_the_spawn_records_used():
    plan = good_plan()
    result = O.budget(plan, [spawn("documents-01", used=300)])
    assert result["ok"] is True
    assert result["budget"]["used"] == 300
    assert result["budget"]["case_tokens"] == plan["case_tokens"]


def test_budget_reports_cannot_decide_when_the_case_budget_is_gone():
    plan = {"case_tokens": 400, "by_role": {"clerk": 400}}
    result = O.budget(plan, [spawn("documents-01", used=400)])
    assert result["ok"] is True
    assert result["budget"]["stopped"] == "budget"
    assert result["stop"] == {
        "verdict": "cannot decide",
        "reason": "budget exhausted",
        "used": 400,
        "cap": 400,
    }
