"""Fingerprint coverage (design #1897, code PR #1909) and the delegate-loop regression."""
import json

import pytest
from ragleap_security import AuditLog, Scope
from ragleap_tools import Tool, ToolResult

from ragleap_agents import (Agent, InMemoryStateStore, Policy, ResumeError, ToolPolicy,
                            delegate_policy, make_delegate_tool)

DONE = '{"tool": "done"}'
SEND = '{"tool": "send", "arguments": {"message": "hi"}}'
ASK = ToolPolicy(taints=False, outbound=True, requires_approval=True)
A = Scope("acme")


def mk(store=None, replies=(SEND, DONE), *, kind="string", text="send", policy=ASK, **kw):
    queue = list(replies)
    params = {"type": "object", "properties": {"message": {"type": kind}}, "required": ["message"]}
    tool = Tool("send", text, params, lambda **a: ToolResult(True, "ok"))
    kw.setdefault("max_steps", 4)
    return Agent(lambda prompt: queue.pop(0), [tool], Policy(tools={"send": policy}, **kw),
                 store or InMemoryStateStore(), summarize=False)


@pytest.mark.parametrize("change", [
    {"kind": "integer"}, {"max_steps": 3}, {"mode": "plan"},
    {"policy": ToolPolicy(taints=True, outbound=True, requires_approval=True)},
    {"policy": ToolPolicy(taints=False, outbound=False, requires_approval=True)},
    {"policy": ToolPolicy(taints=False, outbound=True, requires_approval=False)},
])
def test_a_change_of_authority_changes_the_digest(change):
    assert mk(**change).fingerprint() != mk().fingerprint()


@pytest.mark.parametrize("change", [{"text": "other words"}, {"deadline_seconds": 5.0}, {"obs_cap": 10}])
def test_an_operational_change_does_not(change):
    assert mk(**change).fingerprint() == mk().fingerprint()


def test_a_changed_agent_is_refused_and_the_original_can_still_resume():
    store = InMemoryStateStore()
    run = mk(store).run("go", scope=A)
    answer = {run.pending["call_id"]: True}
    with pytest.raises(ResumeError, match="the agent changed"):
        mk(store, [DONE], max_steps=3).resume(run.run_id, answer, scope=A)
    assert mk(store, [DONE]).resume(run.run_id, answer, scope=A).status == "done"


def test_another_tenant_never_learns_that_the_agent_changed():
    store = InMemoryStateStore()
    run = mk(store).run("go", scope=A)
    with pytest.raises(ResumeError) as e:
        mk(store, [DONE], max_steps=3).resume(run.run_id, {run.pending["call_id"]: True}, scope=Scope("globex"))
    assert str(e.value) == "unknown run"


def test_a_delegate_loop_still_runs_as_in_0_8_0():
    a, b = mk(replies=[DONE]), mk(replies=[DONE])
    for agent in (a, b):
        agent.policy.tools["delegate"] = ToolPolicy(taints=False, outbound=True)
    a.tools["delegate"] = make_delegate_tool({"b": b}, max_depth=1, allow_outbound=True, nested_approval=True)
    b.tools["delegate"] = make_delegate_tool({"a": a}, max_depth=1, allow_outbound=True, nested_approval=True)
    assert len(a.fingerprint()) == 64
    assert a.run("go", scope=A).status == "done"


def test_the_digest_of_a_fixed_configuration_is_pinned():
    def make():
        tool = Tool("send", "send", {"type": "object", "properties": {"message": {"type": "string"}},
                                     "required": ["message"]}, lambda **a: ToolResult(True, "ok"))
        return Agent(lambda p: DONE, [tool], Policy(tools={"send": ASK}, max_steps=4), InMemoryStateStore())
    assert make().fingerprint() == "35768dacd85eb69984d0ec26894a275edf1290258757e1ce99ddda4579e47f49"


@pytest.mark.parametrize("change", [{"prompt_style": "native"}, {"allow_model_activation": True},
                                    {"plan_approval": True, "mode": "plan"}])
def test_agent_options_are_covered(change):
    def make(**kw):
        agent_kw = {k: kw.pop(k) for k in ("prompt_style", "allow_model_activation") if k in kw}
        return Agent(lambda p: DONE, [], Policy(**kw), InMemoryStateStore(), **agent_kw)
    base = make(mode="plan") if "mode" in change else make()
    assert make(**change).fingerprint() != base.fingerprint()


def test_tool_names_are_covered_and_the_order_is_not():
    def make(*names):
        tools = [Tool(n, n, {"type": "object", "properties": {}}, lambda **a: ToolResult(True, "ok")) for n in names]
        return Agent(lambda p: DONE, tools, Policy(), InMemoryStateStore()).fingerprint()
    assert make("one") != make("two")
    assert make("one", "two") == make("two", "one")


def test_an_aliased_tool_covers_its_own_name_and_policy():
    def make(name, approval):
        agent = mk()
        agent.tools["send"] = Tool(name, name, agent.tools["send"].parameters, lambda **a: ToolResult(True, "ok"))
        agent.policy.tools[name] = ToolPolicy(taints=False, outbound=True, requires_approval=approval)
        return agent.fingerprint()
    assert make("real", True) != make("real", False)
    assert make("real", True) != make("other", True)


def parent(child, store=None, nested=True):
    tool = make_delegate_tool({"actor": child}, max_depth=1, allow_outbound=True, nested_approval=nested)
    policy = Policy(tools={"delegate": delegate_policy({"actor": child}, allow_outbound=True)}, max_steps=6)
    queue = ['{"tool": "delegate", "arguments": {"agent": "actor", "task": "send it"}}', DONE]
    return Agent(lambda p: queue.pop(0), [tool], policy, store or InMemoryStateStore(), summarize=False)


def test_a_parent_covers_its_children_and_the_nested_flag():
    base = parent(mk()).fingerprint()
    assert parent(mk()).fingerprint() == base
    assert parent(mk(max_steps=3)).fingerprint() != base
    assert parent(mk(), nested=False).fingerprint() != base


def nested_pause():
    child_store, store = InMemoryStateStore(), InMemoryStateStore()
    child = mk(child_store)
    top = parent(child, store)
    run = top.run("go", scope=A)
    assert run.status == "awaiting_approval" and run.pending.get("via")
    return top, child, run, store, child_store


@pytest.mark.parametrize("decision", [True, False])
def test_a_child_saved_under_another_fingerprint_refuses_the_whole_resume(decision):
    top, _, run, store, child_store = nested_pause()
    child_run = run.pending["via"][0]["run_id"]
    state = child_store.load(child_run)
    state["fp"] = "0" * 64
    child_store.save(child_run, state)
    before = store.load(run.run_id)
    with pytest.raises(ResumeError, match="the agent changed"):
        top.resume(run.run_id, {run.pending["call_id"]: decision}, scope=A)
    assert store.load(run.run_id) == before and child_store.load(child_run) == state


def events(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def paused(tmp_path):
    store, path = InMemoryStateStore(), tmp_path / "audit.jsonl"
    agent = mk(store)
    agent.audit = AuditLog(str(path))
    run = agent.run("go", scope=A)
    return agent, store, path, run, {run.pending["call_id"]: True}


def test_the_start_event_and_the_refusal_hold_short_prefixes_only(tmp_path):
    agent, store, path, run, answer = paused(tmp_path)
    assert store.load(run.run_id)["fp"] == agent.fingerprint()
    start = next(e for e in events(path) if e["event"] == "run.start")
    assert start["data"]["fp"] == agent.fingerprint()[:12]
    changed = mk(store, [DONE], max_steps=3)
    changed.audit = agent.audit
    with pytest.raises(ResumeError):
        changed.resume(run.run_id, answer, scope=A)
    refused = next(e for e in events(path) if e["event"] == "resume.refused")
    assert refused["data"] == {"run_id_prefix": run.run_id[:12], "reason": "agent_changed"}
    assert refused["scope"] == "tenant=acme"


def test_a_run_saved_without_a_fingerprint_resumes_and_is_audited(tmp_path):
    agent, store, path, run, answer = paused(tmp_path)
    state = store.load(run.run_id)
    del state["fp"]
    store.save(run.run_id, state)
    assert agent.resume(run.run_id, answer, scope=A).status == "done"
    assert [e["event"] for e in events(path)].count("resume.unchecked") == 1


@pytest.mark.parametrize("bad", [None, 5, "", "ABC", ["x"], "G" * 64])
def test_a_damaged_stored_value_looks_like_an_unknown_run(bad):
    store = InMemoryStateStore()
    agent = mk(store)
    run = agent.run("go", scope=A)
    state = store.load(run.run_id)
    state["fp"] = bad
    store.save(run.run_id, state)
    with pytest.raises(ResumeError) as e:
        agent.resume(run.run_id, {run.pending["call_id"]: True}, scope=A)
    assert str(e.value) == "unknown run"


def test_a_damaged_value_without_a_scope_has_its_own_message():
    store = InMemoryStateStore()
    agent = mk(store)
    run = agent.run("go")
    state = store.load(run.run_id)
    state["fp"] = 5
    store.save(run.run_id, state)
    with pytest.raises(ResumeError, match="the stored run state is invalid"):
        agent.resume(run.run_id, {run.pending["call_id"]: True})


def test_a_fingerprint_that_cannot_be_computed_refuses():
    agent = mk()
    run = agent.run("go", scope=A)

    def broken():
        raise ValueError("cannot be described")
    agent.fingerprint = broken
    with pytest.raises(ResumeError, match="the agent changed"):
        agent.resume(run.run_id, {run.pending["call_id"]: True}, scope=A)


def test_a_child_used_twice_counts_the_same_as_two_equal_children():
    def make(x, y):
        tool = make_delegate_tool({"x": x, "y": y}, max_depth=1, allow_outbound=True)
        policy = Policy(tools={"delegate": ToolPolicy(taints=False, outbound=True)})
        return Agent(lambda p: DONE, [tool], policy, InMemoryStateStore()).fingerprint()
    shared = mk()
    assert make(shared, shared) == make(mk(), mk())
