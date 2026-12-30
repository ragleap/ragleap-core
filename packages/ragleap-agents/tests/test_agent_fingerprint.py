"""Approval identity stays bound to the configuration that paused a run."""
import json
import re

import pytest
from ragleap_security import AuditLog, Scope
from ragleap_tools import Tool, ToolResult

import ragleap_agents
from ragleap_agents import AgentChangedError, Agent, Policy, ResumeError, ToolPolicy, delegate_policy, make_delegate_tool


OWNER = Scope("owner")
OTHER = Scope("other")
LIST = ToolPolicy(taints=False, outbound=False, requires_approval=True)


class CaptureAudit(AuditLog):
    def __init__(self):
        self.records = []

    def append(self, event, data, scope=None):
        self.records.append((event, data, scope))


def model(*replies):
    queued = iter(map(json.dumps, replies))
    return lambda prompt: next(queued)


def listing():
    executed = []

    def handler():
        executed.append(True)
        return ToolResult(True, "none")

    tool = Tool("list_labels", "List labels", {"type": "object", "properties": {}}, handler)
    audit = CaptureAudit()
    agent = Agent(model({"tool": tool.name, "arguments": {}}, {"tool": "done"}), [tool],
                  Policy(tools={tool.name: LIST}), summarize=False, audit=audit)
    return agent, executed, audit


def evidence(audit, event):
    return [(data, scope) for kind, data, scope in audit.records if kind == event]


def test_run_records_digest_and_audits_only_its_prefix():
    agent, _, audit = listing()
    paused = agent.run("List labels", scope=OWNER)
    stored = agent.store.load(paused.run_id)
    assert re.fullmatch(r"[0-9a-f]{64}", stored["fp"])
    assert stored["fp"] == agent.fingerprint()
    data, scope = evidence(audit, "run.start")[0]
    assert data["fp"] == stored["fp"][:12]
    assert "List labels" not in repr(data)
    assert scope == OWNER


@pytest.mark.parametrize("decision", [True, False])
def test_changed_agent_stays_paused_and_original_configuration_can_resume(decision):
    agent, executed, audit = listing()
    paused = agent.run("List labels", scope=OWNER)
    stored = agent.store.load(paused.run_id)
    agent.policy.max_steps += 1
    with pytest.raises(AgentChangedError, match="the agent changed since the run was paused"):
        agent.resume(paused.run_id, {paused.pending["call_id"]: decision}, scope=OWNER)
    assert not executed
    assert agent.store.load(paused.run_id) == stored
    assert evidence(audit, "resume.refused") == [
        ({"run_id_prefix": paused.run_id[:12], "reason": "agent_changed"}, OWNER)
    ]
    agent.policy.max_steps -= 1
    assert agent.resume(paused.run_id, {paused.pending["call_id"]: decision}, scope=OWNER).status == (
        "done" if decision else "rejected"
    )
    assert executed == ([True] if decision else [])


def test_wrong_scope_has_no_fingerprint_signal():
    agent, executed, audit = listing()
    paused = agent.run("List labels", scope=OWNER)
    agent.policy.max_steps += 1
    with pytest.raises(ResumeError, match="^unknown run$"):
        agent.resume(paused.run_id, {paused.pending["call_id"]: False}, scope=OTHER)
    assert not evidence(audit, "resume.refused")
    assert not executed


def test_legacy_state_is_audited_but_can_finish_a_normal_rejection():
    agent, executed, audit = listing()
    paused = agent.run("List labels", scope=OWNER)
    # Fixture representing a record persisted by the previous library version.
    legacy = {key: value for key, value in agent.store.load(paused.run_id).items() if key != "fp"}
    agent.store.save(paused.run_id, legacy)
    assert agent.resume(paused.run_id, {paused.pending["call_id"]: False}, scope=OWNER).status == "rejected"
    assert evidence(audit, "resume.unchecked") == [({"run_id_prefix": paused.run_id[:12]}, OWNER)]
    assert not executed


@pytest.mark.parametrize("decision", [True, False])
def test_nested_fingerprint_check_precedes_claim_with_a_legacy_parent_fixture(decision):
    child, executed, audit = listing()
    children = {"worker": child}
    tool = make_delegate_tool(children, nested_approval=True)
    parent = Agent(model({"tool": tool.name, "arguments": {"agent": "worker", "task": "List labels"}},
                         {"tool": "done"}), [tool],
                   Policy(tools={tool.name: delegate_policy(children)}), summarize=False)
    paused = parent.run("List labels", scope=OWNER)
    assert paused.status == "awaiting_approval"
    child_run = paused.pending["via"][0]["run_id"]
    original_parent_fp = parent.fingerprint()
    legacy_parent = {key: value for key, value in parent.store.load(paused.run_id).items() if key != "fp"}
    parent.store.save(paused.run_id, legacy_parent)
    child_state = child.store.load(child_run)
    child.policy.max_steps += 1
    assert parent.fingerprint() != original_parent_fp
    with pytest.raises(ResumeError, match="the agent changed since the run was paused"):
        parent.resume(paused.run_id, {paused.pending["call_id"]: decision}, scope=OWNER)
    assert child.store.load(child_run) == child_state
    assert parent.store.load(paused.run_id) == legacy_parent
    assert not executed
    assert evidence(audit, "resume.refused") == [
        ({"run_id_prefix": child_run[:12], "reason": "agent_changed"}, OWNER)
    ]


def test_agent_changed_error_is_a_resume_error():
    assert issubclass(AgentChangedError, ResumeError)
    assert "AgentChangedError" in ragleap_agents.__all__
