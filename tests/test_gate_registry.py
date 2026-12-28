"""The gate consults the registry, and the registry can only make it stricter."""
import pytest

from core import autonomy, gate_registry, tool_rules
from core.connector_host import builtin_declarations
from core.connector_host.policy import BUILTIN_EFFECT
from tests.test_approval_forced_by_channel import full_mode  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def _fresh_registry():
    gate_registry._registry.cache_clear()
    yield
    gate_registry._registry.cache_clear()


def _send(action_type="send_slack"):
    return autonomy.execute_or_request(action_type=action_type, channel="slack", target="t", content="x")


def test_today_the_registry_asks_for_exactly_the_tools_the_gate_already_asks_for():
    assert {t for t in BUILTIN_EFFECT if gate_registry.asks_owner(t)} == set(tool_rules.ALWAYS_APPROVAL_OPERATIONS)


def test_a_declaration_that_asks_for_approval_makes_full_mode_wait(full_mode, monkeypatch):
    real = builtin_declarations.builtin_declaration

    def stricter(tool):
        decl = real(tool)
        if tool == "send_slack":
            decl["operations"][0]["approval"] = "always"
        return decl

    monkeypatch.setattr(builtin_declarations, "builtin_declaration", stricter)
    assert _send()["status"] == "pending_approval"
    assert full_mode == []


def test_an_unreadable_registry_runs_and_proposes_nothing(full_mode, monkeypatch):
    def broken():
        raise RuntimeError("no registry")

    monkeypatch.setattr(gate_registry, "_registry", broken)
    # full mode becomes "ask", and an approval cannot be bound to rules nobody can read
    res = _send()
    assert res["status"] == "error" and "nothing was proposed or sent" in res["result"]
    assert full_mode == [] and gate_registry.asks_owner("send_slack") is True
    monkeypatch.undo()


def test_an_ordinary_tool_still_runs_in_full_mode(full_mode):
    assert _send()["status"] == "executed"
    assert len(full_mode) == 1


def test_an_action_type_that_is_no_tool_is_left_to_the_other_rules():
    assert gate_registry.asks_owner("proactive_update") is False


def test_the_registry_can_not_loosen_an_always_ask_rule(full_mode, monkeypatch):
    monkeypatch.setattr(gate_registry, "asks_owner", lambda action_type: False)
    res = autonomy.execute_or_request(action_type="request_access", channel="files_request", target="t", content="x")
    assert res["status"] == "pending_approval"
