"""ragleap-flows 0.2.1 (design: issue #2228): when the agent refuses a resume because it changed, the flow stays paused
and says why. Agents are real Agent objects with a scripted model."""
import json

import pytest
from ragleap_agents import AgentChangedError, InMemoryStateStore, ResumeError
from ragleap_security import AuditLog

import ragleap_flows as rf
from conftest import A, B
from test_agent_step import Acts, aflow, approval_policy, make_agent, paused, plan, run_flow, step

CHANGED = "the agent changed since the run was paused"


def changed_agent(cstore, acts=None):
    """Another agent over the same agent run store, with one more tool: a different configuration."""
    acts = acts if acts is not None else Acts()
    ag, _, _ = make_agent([plan(step("send", message="hi"))], acts=acts, policy=approval_policy(max_steps=3), store=cstore)
    return ag


def test_the_constant_is_the_message_the_installed_agents_release_raises():
    runner, r, fstore, cstore, acts = paused()
    child = fstore.load(r.run_id)["agent_runs"]["classify"]
    call = fstore.load(r.run_id)["agent_call"]["call_id"]
    with pytest.raises(ResumeError) as e:
        changed_agent(cstore).resume(child, {call: True}, scope=A)
    assert str(e.value) == rf.runner.AGENT_CHANGED == CHANGED


@pytest.mark.parametrize("decision", [True, False])
def test_a_changed_agent_leaves_the_flow_paused_exactly_as_it_was_and_runs_nothing(decision):
    runner, r, fstore, cstore, acts = paused()
    before = fstore.load(r.run_id)
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    with pytest.raises(ResumeError) as e:
        runner.resume(A, r.run_id, {"classify": decision})
    assert str(e.value) == CHANGED and acts.log == [("lookup", "a")]
    assert fstore.load(r.run_id) == before and before["status"] == "awaiting_approval"
    assert before["pending"]["kind"] == "agent"


def test_the_old_agent_can_still_finish_the_run_after_a_refusal_and_after_several():
    runner, r, fstore, cstore, acts = paused()
    original = runner._agents
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    for _ in range(3):
        with pytest.raises(ResumeError, match=CHANGED):
            runner.resume(A, r.run_id, {"classify": True})
    runner._agents = lambda scope: original
    done = runner.resume(A, r.run_id, {"classify": True})
    assert done.status == "done" and acts.log == [("lookup", "a"), ("send", "hi")]


def test_a_rejection_with_the_old_agent_still_works_after_a_refusal():
    runner, r, fstore, cstore, acts = paused()
    original = runner._agents
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    with pytest.raises(ResumeError, match=CHANGED):
        runner.resume(A, r.run_id, {"classify": False})
    runner._agents = lambda scope: original
    assert runner.resume(A, r.run_id, {"classify": False}).status == "rejected" and acts.log == [("lookup", "a")]


def test_only_the_owner_ever_sees_the_new_message():
    runner, r, fstore, cstore, acts = paused()
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(B, r.run_id, {"classify": True})
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, "no-such-run", {"classify": True})
    assert fstore.load(r.run_id)["status"] == "awaiting_approval"


def test_the_caller_mistakes_are_still_reported_before_the_agent_is_asked():
    runner, r, fstore, cstore, acts = paused()
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    with pytest.raises(ResumeError, match="^no decision for the pending step$"):
        runner.resume(A, r.run_id, {})
    with pytest.raises(ResumeError, match="^a decision must be True or False$"):
        runner.resume(A, r.run_id, {"classify": "yes"})


@pytest.mark.parametrize("message", ["something else", CHANGED + " ", CHANGED.upper(), "", "unknown run"])
def test_any_other_agent_refusal_still_closes_the_flow_as_before(message):
    runner, r, fstore, cstore, acts = paused()
    agent = runner._agents["classifier"]

    def refuses(*a, **k):
        raise ResumeError(message)
    agent.resume = refuses
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, r.run_id, {"classify": True})
    state = fstore.load(r.run_id)
    assert state["status"] == "failed" and state["stop_reason"] == "agent_unavailable:classify"


def test_the_refusal_is_audited_with_the_step_only(tmp_path):
    path = tmp_path / "audit.jsonl"
    audit = AuditLog(str(path))
    fstore, cstore, acts = InMemoryStateStore(), InMemoryStateStore(), Acts()
    ag, _, _ = make_agent([plan(step("lookup", q="a"), step("send", message="hi"))], acts=acts, policy=approval_policy(), store=cstore)
    runner, r = run_flow(aflow(), {"classifier": ag}, store=fstore, audit=audit)
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    with pytest.raises(ResumeError):
        runner.resume(A, r.run_id, {"classify": True})
    events = [json.loads(line) for line in path.read_text().splitlines()]
    refused = [e for e in events if e["event"] == "resume.refused"]
    assert len(refused) == 1 and refused[0]["data"] == {"run_id": r.run_id, "step": "classify", "reason": "agent_changed"}
    assert refused[0]["scope"] == "tenant=acme" and "send" not in json.dumps(refused) and audit.verify().ok


def test_a_failing_audit_write_does_not_lose_the_pause():
    class BadAudit(AuditLog):
        def __init__(self):
            pass

        def append(self, event, data, scope=None):
            if event == "resume.refused":
                raise OSError("disk full")
    runner, r, fstore, cstore, acts = paused()
    before = fstore.load(r.run_id)
    runner.audit = BadAudit()
    runner._agents = lambda scope: {"classifier": changed_agent(cstore, acts)}
    with pytest.raises(OSError):
        runner.resume(A, r.run_id, {"classify": True})
    assert fstore.load(r.run_id) == before


@pytest.mark.parametrize("error,status", [
    (ResumeError(CHANGED), "failed"),  # the words alone no longer count
    (AgentChangedError("other words"), "awaiting_approval"),
])
def test_the_class_decides_not_the_message(error, status):
    runner, r, fstore, cstore, acts = paused()

    def refuse(*args, **kwargs):
        raise error

    agents = runner._agents
    agent = (agents(A) if callable(agents) else agents)["classifier"]
    agent.resume = refuse
    with pytest.raises(ResumeError):
        runner.resume(A, r.run_id, {"classify": True})
    assert fstore.load(r.run_id)["status"] == status
