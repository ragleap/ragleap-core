"""The digest of the built-in rule set in a child's start record: recorded and signed at start, compared when the child goes on."""
import hashlib
import hmac

import pytest

from core import agent_loop, autonomy, gate_registry
from test_subagents import DONE, FakeService, Q, TASK, parent_and_children, plan, world  # noqa: F401

SCRIPT = [plan("delegate", "support", TASK), plan("run_code", content="print(1)"), DONE, "Child.", DONE, "Parent."]
EVENT = "subagent_rules_at_resume"


def events(world):
    return [f for e, f in world["audit"] if e == EVENT]


def waiting_child(world, monkeypatch):
    monkeypatch.setattr(autonomy.gate_registry, "asks_owner", lambda a: a == "run_code")
    agent_loop.run(Q, "d", FakeService(SCRIPT), None)
    _, children = parent_and_children()
    assert children[0]["status"] == "waiting_approval"
    monkeypatch.setattr(agent_loop, "_service", lambda: FakeService(SCRIPT[2:]), raising=False)
    return children[0]


def approve(child):
    autonomy.process_approval_response("YES " + child["pending_action_id"])


def test_the_start_record_holds_the_digest_and_the_same_rules_say_nothing(world, monkeypatch):
    child = waiting_child(world, monkeypatch)
    assert agent_loop.get_start_record(child["id"])["rules_hash"] == gate_registry.ruleset_digest()
    assert autonomy.verify_spawn_record(child) is True
    approve(child)
    assert len(world["sent"]) == 1 and not events(world)


def test_changed_rules_are_recorded_and_the_child_carries_on(world, monkeypatch):
    child = waiting_child(world, monkeypatch)
    started = gate_registry.ruleset_digest()
    monkeypatch.setattr(autonomy.gate_registry, "ruleset_digest", lambda: "f" * 64)
    approve(child)
    assert len(world["sent"]) == 1
    seen, = events(world)
    assert (seen["recorded_rules"], seen["current_rules"], seen["run_id"]) == (started, "f" * 64, child["id"])
    assert parent_and_children()[1][0]["status"] == "done"


def test_an_older_record_still_verifies_and_names_the_current_digest(world, monkeypatch):
    with monkeypatch.context() as m:                       # the child starts as before this change: no digest
        m.setattr(autonomy.gate_registry, "ruleset_digest", lambda: (_ for _ in ()).throw(RuntimeError()))
        child = waiting_child(world, monkeypatch)
    assert agent_loop.get_start_record(child["id"])["rules_hash"] is None
    approve(child)
    seen, = events(world)
    assert seen["recorded_rules"] is None and seen["current_rules"] == gate_registry.ruleset_digest()
    assert len(world["sent"]) == 1


def test_the_digest_is_signed(world, monkeypatch):
    child = waiting_child(world, monkeypatch)
    record = agent_loop.get_start_record(child["id"])
    for other in ("0" * 64, None):
        monkeypatch.setattr(agent_loop, "get_start_record", lambda i, **k: dict(record, rules_hash=other))
        assert autonomy.check_spawn_record(child) == (False, "bad_signature")


def test_a_record_without_a_digest_keeps_the_spawn4_message():
    args = (b"k", "id", "s", "r", "p", "support", 1, False, "t", "q", False)
    old = "spawn4|id|s|r|p|support|1|0|t|q|0"
    assert autonomy._spawn_mac(*args) == hmac.new(b"k", old.encode(), hashlib.sha256).hexdigest()


def test_the_digest_follows_the_declared_rules(monkeypatch):
    gate_registry.ruleset_digest.cache_clear()
    before = gate_registry.ruleset_digest()
    real = gate_registry.rules_hash
    monkeypatch.setattr(gate_registry, "rules_hash", lambda a: "changed" if a == "run_code" else real(a))
    gate_registry.ruleset_digest.cache_clear()
    assert gate_registry.ruleset_digest() != before
    gate_registry.ruleset_digest.cache_clear()


def upgrade(monkeypatch, tool):
    """What a new release does: one declared rule of `tool` differs and the process starts fresh. Nothing about the digest is faked."""
    from core.connector_host import builtin_declarations
    monkeypatch.setitem(builtin_declarations._NOTES, tool, builtin_declarations._NOTES[tool] + " Changed in this release.")
    gate_registry._registry.cache_clear()
    gate_registry.ruleset_digest.cache_clear()


@pytest.fixture(autouse=True)
def _fresh_rules(monkeypatch):
    yield
    monkeypatch.undo()                                     # put the declarations back before the caches are dropped
    gate_registry._registry.cache_clear()
    gate_registry.ruleset_digest.cache_clear()


def test_after_an_upgrade_the_stored_record_shows_the_old_rules(world, monkeypatch):
    child = waiting_child(world, monkeypatch)
    before = gate_registry.ruleset_digest()
    upgrade(monkeypatch, "run_shell")                      # not the tool that is waiting for the answer
    assert gate_registry.ruleset_digest() != before
    assert autonomy.verify_spawn_record(child) is True     # the old record stays valid
    approve(child)
    assert len(world["sent"]) == 1
    seen, = events(world)
    assert (seen["recorded_rules"], seen["current_rules"]) == (before, gate_registry.ruleset_digest())


def test_an_upgrade_that_changes_the_waiting_tool_refuses_the_old_approval(world, monkeypatch):
    child = waiting_child(world, monkeypatch)
    upgrade(monkeypatch, "run_code")
    approve(child)
    assert not world["sent"]
    # the child does not go on: the refusal is what the audit shows, not a rules event
    refusal, = [f for e, f in world["audit"] if e == "approval_mismatch"]
    assert refusal["cause"] == "tool_rules_changed" and refusal["recorded_rules"] != refusal["current_rules"]
    assert not events(world)
    assert parent_and_children()[1][0]["status"] == "rejected"
