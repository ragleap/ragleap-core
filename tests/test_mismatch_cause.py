"""A refusal for a changed policy names the tool rules as the cause only when the signed policy digest proves it."""
import pytest

from core import agent_loop, approval_context, autonomy, gate_registry
from test_subagent_rules_digest import upgrade
from test_subagents import DONE, FakeService, Q, plan, world  # noqa: F401


@pytest.fixture(autouse=True)
def _fresh_rules(monkeypatch):
    yield
    monkeypatch.undo()
    gate_registry._registry.cache_clear()
    gate_registry.ruleset_digest.cache_clear()


def propose(world):
    world["mode"] = "semi"
    out = agent_loop.run(Q, "d", FakeService([plan("run_code", content="print(1)"), DONE, "Summary."]), None)
    return out["action_id"]


def column(sql, *args):
    conn = autonomy.get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        row = cur.fetchone()
        conn.commit()
        return row[0] if row else None
    finally:
        conn.close()


def refusal(world, action_id):
    autonomy.process_approval_response("YES " + action_id)
    assert not world["sent"]
    found, = [f for e, f in world["audit"] if e == "approval_mismatch"]
    assert found["reason"] == "policy_changed"
    return {k: found.get(k) for k in ("cause", "recorded_rules", "current_rules", "binding")}


UNKNOWN = {"cause": "not_isolated", "recorded_rules": None, "current_rules": None, "binding": "signed"}


def test_the_proposal_keeps_the_rule_hash_and_a_rules_change_is_named(world, monkeypatch):
    aid = propose(world)
    before = column("SELECT rules_hash FROM autonomy_pending WHERE action_id = %s", aid)
    assert before == gate_registry.rules_hash("run_code")
    upgrade(monkeypatch, "run_code")
    assert refusal(world, aid) == {"cause": "tool_rules_changed", "recorded_rules": before,
                                   "current_rules": gate_registry.rules_hash("run_code"), "binding": "signed"}


def test_a_settings_change_is_not_blamed_on_the_rules(world):
    aid = propose(world)
    world["mode"] = "full"
    assert refusal(world, aid) == UNKNOWN


def test_two_changes_together_are_not_isolated(world, monkeypatch):
    aid = propose(world)
    upgrade(monkeypatch, "run_code")
    world["mode"] = "full"
    assert refusal(world, aid) == UNKNOWN


def test_a_rewritten_column_proves_nothing(world, monkeypatch):
    aid = propose(world)
    column("UPDATE autonomy_pending SET rules_hash = %s WHERE action_id = %s RETURNING rules_hash", "0" * 64, aid)
    upgrade(monkeypatch, "run_code")
    assert refusal(world, aid) == UNKNOWN


def test_a_failed_check_still_refuses_and_says_not_isolated(world, monkeypatch):
    aid = propose(world)
    upgrade(monkeypatch, "run_code")
    real = approval_context.digest

    def digest(*args, rules=None):
        if rules is not None:
            raise RuntimeError()
        return real(*args)
    monkeypatch.setattr(approval_context, "digest", digest)
    assert refusal(world, aid) == UNKNOWN


def test_without_a_signing_key_the_event_says_hash_only(world, monkeypatch):
    monkeypatch.setattr(autonomy, "_signing_keys", lambda: (None, {}))
    aid = propose(world)
    upgrade(monkeypatch, "run_code")
    found = refusal(world, aid)
    assert (found["cause"], found["binding"]) == ("tool_rules_changed", "hash_only")
