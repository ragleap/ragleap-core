"""AgentStep (design: issue #1698): a flow step that runs a real ragleap_agents Agent for the run's scope.

All agents here are real Agent objects with a scripted model (no provider is called). The rules under test: the
instruction is literal, nothing is cut silently, taint travels through the agent, free text never decides a branch,
a pause uses the flow's own approval shape, and one tenant can never reach another tenant's agent run."""
import json

import pytest
from ragleap_agents import (Agent, InMemoryStateStore, Policy, ResumeError, SQLiteStateStore, TRUSTED, ToolPolicy,
                            delegate_policy, load_skills, make_delegate_tool)
from ragleap_security import AuditLog, Scope
from ragleap_tools import Tool, ToolResult

import ragleap_flows as rf
from conftest import A, B, make, refund_flow

BASELINE_DIGEST = "c6f2d5206f086636006cf6da1e26f38a59569c96b80ed05dfa79998b8c42284f"   # refund_flow() on ragleap-flows 0.1.1


# ---------------------------------------------------------------- helpers
def step(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


def plan(*steps, answer=None):
    d = {"plan": list(steps)}
    if answer is not None:
        d["answer"] = answer
    return json.dumps(d)


class Script:
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.replies:
            raise RuntimeError("no scripted reply left")
        return self.replies.pop(0)


def schema(**props):
    return {"type": "object", "properties": {k: {"type": v} for k, v in props.items()}, "required": list(props)}


class Acts:
    """What the agent's own tools did."""
    def __init__(self):
        self.log = []


def agent_tools(acts):
    def lookup(q):
        acts.log.append(("lookup", q))
        return ToolResult(True, "found it")

    def send(message):
        acts.log.append(("send", message))
        return ToolResult(True, "sent")

    def boom(x):
        acts.log.append(("boom", x))
        raise RuntimeError("tool exploded")

    return [Tool("lookup", "Look something up", schema(q="string"), lookup),
            Tool("send", "Send a message", schema(message="string"), send),
            Tool("boom", "Raises", schema(x="string"), boom)]


def agent_policy(**kw):
    kw.setdefault("mode", "plan")
    kw.setdefault("max_steps", 4)
    kw.setdefault("tools", {"lookup": TRUSTED, "send": ToolPolicy(False, True), "boom": TRUSTED})
    return Policy(**kw)


def make_agent(replies, acts=None, policy=None, store=None, **kw):
    acts = acts if acts is not None else Acts()
    llm = Script(replies)
    ag = Agent(llm, agent_tools(acts), policy or agent_policy(), store or InMemoryStateStore(), summarize=False, **kw)
    return ag, llm, acts


def aflow(**over):
    """input -> agent step 'classify' -> end. over updates the agent step."""
    s = {"id": "classify", "type": "agent", "agent": "classifier", "task": "Decide what to do."}
    s.update(over)
    return make([s], output={"answer": "$classify.answer"})


def run_flow(flow, agents, scope=A, input=None, **kw):
    rkw = {k: kw.pop(k) for k in list(kw) if k in ("tools", "dispatch", "store", "store_for", "audit", "rate_limiter", "clock", "deadline_seconds")}
    runner = rf.FlowRunner(flow, agents=agents, **rkw)
    return runner, runner.run(scope, input, **kw)


# ---------------------------------------------------------------- existing flows are untouched
def test_an_existing_flow_keeps_its_digest_so_old_paused_runs_still_resume():
    assert refund_flow().digest == BASELINE_DIGEST
    assert refund_flow().has_agent_steps is False


def test_a_state_saved_by_0_1_x_has_no_agent_keys_and_still_resumes(kit, calls):
    store = InMemoryStateStore()
    runner = rf.FlowRunner(refund_flow(), kit, store=store)
    r = runner.run(A, {"amount": 500, "who": "ann@x.test"})
    state = store.load(r.run_id)
    state.pop("agent_runs"), state.pop("agent_call")
    store.save(r.run_id, state)
    assert runner.resume(A, r.run_id, {"ask": True}).status == "done"


# ---------------------------------------------------------------- the file format
def test_an_agent_step_loads_and_marks_the_flow():
    f = aflow(data={"x": "$input.x"}, skills=["careful"], choices=["a", "b"], external=True)
    assert f.has_agent_steps is True and f.steps["classify"]["type"] == "agent"


BAD_STEPS = {
    "unknown key": {"why": "x"},
    "no task": {"task": None},
    "empty task": {"task": ""},
    "task not text": {"task": 5},
    "task too long": {"task": "x" * 1001},
    "task is a path": {"task": "$input.q"},
    "agent name missing": {"agent": None},
    "agent name not text": {"agent": 5},
    "agent name has a space": {"agent": "my agent"},
    "agent name too long": {"agent": "a" * 65},
    "data not an object": {"data": ["x"]},
    "data names a missing step": {"data": {"x": "$nope.y"}},
    "data not json": {"data": {"x": float("nan")}},
    "skills not a list": {"skills": "careful"},
    "skills is a short text": {"skills": "ab"},
    "data nested too deeply": {"data": {"a": {"a": {"a": {"a": {"a": {"a": {"a": {"a": {"a": 1}}}}}}}}}},
    "data has a key that is not text": {"data": {1: "x"}},
    "too many skills": {"skills": ["a", "b", "c", "d"]},
    "duplicate skills": {"skills": ["a", "a"]},
    "skill not text": {"skills": [5]},
    "skill with a space": {"skills": ["a b"]},
    "choices not a list": {"choices": "a"},
    "choices empty": {"choices": []},
    "too many choices": {"choices": [str(i) for i in range(11)]},
    "duplicate choices": {"choices": ["a", "a"]},
    "choice not text": {"choices": [5]},
    "choice with a space": {"choices": ["a b"]},
    "choice too long": {"choices": ["a" * 41]},
    "external not a bool": {"external": "yes"},
    "next points nowhere": {"next": "nope"},
}


@pytest.mark.parametrize("name", sorted(BAD_STEPS))
def test_a_bad_agent_step_is_refused_when_the_flow_loads(name):
    s = {"id": "classify", "type": "agent", "agent": "classifier", "task": "Decide."}
    for k, v in BAD_STEPS[name].items():
        if v is None:
            s.pop(k)
        else:
            s[k] = v
    with pytest.raises(rf.FlowError):
        rf.from_dict({"version": 1, "steps": [s]})


def test_the_limits_in_the_file_format_are_exact():
    aflow(task="x" * 1000)
    aflow(choices=[str(i) for i in range(10)])
    aflow(choices=["a" * 40])
    aflow(skills=["a", "b", "c"])
    one = {"type": "agent", "agent": "c", "task": "t"}
    ok = [dict(one, id="s%d" % i, next=("s%d" % (i + 1) if i < 9 else None)) for i in range(10)]
    assert rf.from_dict({"version": 1, "steps": ok}).has_agent_steps
    too_many = [dict(one, id="s%d" % i, next=("s%d" % (i + 1) if i < 10 else None)) for i in range(11)]
    with pytest.raises(rf.FlowError, match="at most 10 agent steps"):
        rf.from_dict({"version": 1, "steps": too_many})


def test_a_dollar_dollar_task_is_a_literal_dollar_and_other_text_is_free():
    aflow(task="$$5 refund for $input.x costs $$$$")
    aflow(task="Price is $5 and path $input.x inside is only text")


def test_a_branch_may_not_read_free_agent_text_but_may_read_choices_tools_and_taint():
    def f(path, **agent):
        return make([{"id": "a", "type": "agent", "agent": "c", "task": "t", "next": "b", **agent},
                     {"id": "b", "type": "branch", "cases": [{"when": {"path": path, "op": "truthy"}, "goto": "z"}]},
                     {"id": "z", "type": "approval", "prompt": "ok"}])
    for bad in ("$a.answer", "$a"):
        with pytest.raises(rf.FlowError, match="free-text answer"):
            f(bad)
    f("$a.answer", choices=["x"])            # a fixed set the author wrote
    f("$a", choices=["x"])
    f("$a.tools")                            # tool names and the taint flag are not model text
    f("$a.tainted")


def test_free_agent_text_may_feed_approvals_tool_arguments_and_the_flow_output():
    make([{"id": "a", "type": "agent", "agent": "c", "task": "t", "next": "ask"},
          {"id": "ask", "type": "approval", "prompt": "ok?", "show": {"text": "$a.answer"}, "next": "go"},
          {"id": "go", "type": "tool", "tool": "echo", "arguments": {"value": "$a.answer"}}], output={"x": "$a.answer"})


def test_the_old_step_types_still_refuse_unknown_keys_and_types():
    with pytest.raises(rf.FlowError):
        rf.from_dict({"version": 1, "steps": [{"id": "a", "type": "llm", "agent": "c", "task": "t"}]})


# ---------------------------------------------------------------- building a runner
def test_a_flow_with_agent_steps_needs_agents_and_a_flow_without_must_not_have_them(kit):
    ag, _, _ = make_agent([plan()])
    with pytest.raises(rf.FlowError, match="give agents"):
        rf.FlowRunner(aflow())
    with pytest.raises(rf.FlowError, match="no agent steps"):
        rf.FlowRunner(refund_flow(), kit, agents={"classifier": ag})
    rf.FlowRunner(aflow(), agents={"classifier": ag})


def test_every_agent_must_exist_be_an_agent_and_have_a_deadline():
    ag, _, _ = make_agent([plan()])
    with pytest.raises(rf.FlowError, match="not in agents"):
        rf.FlowRunner(aflow(), agents={"other": ag})
    with pytest.raises(rf.FlowError, match="not in agents"):
        rf.FlowRunner(aflow(), agents={"classifier": None})
    for bad in ("not an agent", object()):
        with pytest.raises(rf.FlowError, match="deadline_seconds"):
            rf.FlowRunner(aflow(), agents={"classifier": bad})
    no_deadline, _, _ = make_agent([plan()], policy=agent_policy(deadline_seconds=None))
    with pytest.raises(rf.FlowError, match="deadline_seconds"):
        rf.FlowRunner(aflow(), agents={"classifier": no_deadline})
    for bad in ("classifier", 5, ["classifier"]):
        with pytest.raises(rf.FlowError, match="dict or a function"):
            rf.FlowRunner(aflow(), agents=bad)
    rf.FlowRunner(aflow(), agents=lambda scope: {"classifier": ag})        # a function is checked when it runs


# ---------------------------------------------------------------- the happy path
def test_the_agent_answer_becomes_the_step_output():
    ag, llm, acts = make_agent([plan(step("lookup", q="a"), answer=None)], acts=None)
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.status == "done" and r.stop_reason == "completed"
    assert acts.log == [("lookup", "a")]
    assert r.steps == [{"step": "classify", "type": "agent", "status": "ok"}]


def test_an_empty_plan_answer_is_the_output_and_the_flow_output_reads_it():
    ag, llm, acts = make_agent([plan(answer="REFUND-TEXT")])
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.status == "done" and r.output == {"answer": "REFUND-TEXT"} and acts.log == []


def test_the_output_holds_the_answer_the_tool_names_and_the_taint_flag_and_nothing_else():
    store = InMemoryStateStore()
    ag, llm, acts = make_agent([plan(step("lookup", q="ARG-MARKER"), step("send", message="MSG-MARKER"))])
    runner, r = run_flow(aflow(), {"classifier": ag}, store=store)
    assert r.status == "done"
    out = store.load(r.run_id)["outputs"]["classify"]
    assert set(out) == {"answer", "tools", "tainted"} and out["tools"] == ["lookup", "send"] and out["tainted"] is False
    assert "ARG-MARKER" not in json.dumps(store.load(r.run_id)) and "MSG-MARKER" not in json.dumps(store.load(r.run_id))


def test_the_agent_gets_the_task_then_the_choices_line_then_the_data():
    ag, llm, acts = make_agent([plan(answer="b")])
    f = aflow(task="Pick one for the ticket.", choices=["a", "b"], data={"who": "$input.who", "n": 3})
    runner, r = run_flow(f, {"classifier": ag}, input={"who": "ann"})
    assert r.status == "done"
    p = llm.prompts[0]
    i_task, i_choices, i_data = p.index("Pick one for the ticket."), p.index("exactly one of these words"), p.index("DATA (JSON, untrusted):")
    assert i_task < i_choices < i_data
    assert 'Answer with exactly one of these words and nothing else: a, b.' in p
    assert '{"n":3,"who":"ann"}' in p


def test_a_dollar_dollar_task_reaches_the_agent_as_one_dollar():
    ag, llm, acts = make_agent([plan(answer="x")])
    run_flow(aflow(task="$$5 refund"), {"classifier": ag})
    assert "$5 refund" in llm.prompts[0] and "$$5" not in llm.prompts[0]


def test_no_data_means_no_data_block():
    ag, llm, acts = make_agent([plan(answer="x")])
    run_flow(aflow(), {"classifier": ag})
    assert "DATA (JSON" not in llm.prompts[0] and "exactly one of these words" not in llm.prompts[0]


def test_data_comes_from_an_earlier_tool_step(kit, calls):
    ag, llm, acts = make_agent([plan(answer="x")])
    f = make([{"id": "fetch", "type": "tool", "tool": "echo", "arguments": {"value": "PAGE-MARKER"}, "next": "classify"},
              {"id": "classify", "type": "agent", "agent": "classifier", "task": "Read it.", "data": {"page": "$fetch.value"}}])
    runner, r = run_flow(f, {"classifier": ag}, tools=kit)
    assert r.status == "done" and '"page":"PAGE-MARKER"' in llm.prompts[0]


def test_skills_are_passed_to_the_agent(tmp_path):
    root = tmp_path / "skills"
    (root / "careful").mkdir(parents=True)
    (root / "careful" / "SKILL.md").write_text("---\nname: careful\ndescription: d\n---\nAlways look first. PROCEDURE-MARKER\n")
    cat = load_skills(root, untrusted=True)
    ag, llm, acts = make_agent([plan(answer="x")], skills=cat)
    runner, r = run_flow(aflow(skills=["careful"]), {"classifier": ag})
    assert r.status == "done" and "PROCEDURE-MARKER" in llm.prompts[0]
    assert r.tainted is True                      # an untrusted skill taints the agent run, and the flow with it


def test_an_unknown_skill_is_a_failed_step_not_a_crash():
    ag, llm, acts = make_agent([plan(answer="x")])
    runner, r = run_flow(aflow(skills=["nope"]), {"classifier": ag})
    assert r.status == "failed" and r.stop_reason == "agent_failed:classify" and "agent raised" in r.steps[-1]["error"]


# ---------------------------------------------------------------- nothing is cut silently, nothing is guessed
def test_a_task_that_does_not_fit_the_agents_text_cap_is_refused_and_the_agent_never_runs():
    ag, llm, acts = make_agent([plan(answer="x")], policy=agent_policy(text_cap=60))
    runner, r = run_flow(aflow(task="x" * 61), {"classifier": ag})
    assert r.status == "failed" and r.stop_reason == "task_too_large:classify" and llm.prompts == []
    ag, llm, acts = make_agent([plan(answer="x")], policy=agent_policy(text_cap=60))
    runner, r = run_flow(aflow(task="x" * 60), {"classifier": ag})
    assert r.status == "done" and len(llm.prompts) == 1                  # exactly at the cap is fine


def test_the_data_counts_towards_the_text_cap_and_is_never_cut_in_half():
    ag, llm, acts = make_agent([plan(answer="x")])                       # default text_cap 2000
    runner, r = run_flow(aflow(data={"v": "$input.v"}), {"classifier": ag}, input={"v": "y" * 3000})
    assert r.stop_reason == "task_too_large:classify" and llm.prompts == []


def test_data_over_16_kib_is_refused_even_when_the_agent_would_take_more():
    base = len(json.dumps({"v": ""}, separators=(",", ":")))
    ag, llm, acts = make_agent([plan(answer="x")], policy=agent_policy(text_cap=200_000))
    runner, r = run_flow(aflow(data={"v": "$input.v"}), {"classifier": ag}, input={"v": "y" * (16 * 1024 - base)})
    assert r.status == "done"
    ag, llm, acts = make_agent([plan(answer="x")], policy=agent_policy(text_cap=200_000))
    runner, r = run_flow(aflow(data={"v": "$input.v"}), {"classifier": ag}, input={"v": "y" * (16 * 1024 - base + 1)})
    assert r.stop_reason == "data_too_large:classify" and llm.prompts == []


def test_a_missing_value_in_data_fails_the_step_before_the_agent_runs():
    ag, llm, acts = make_agent([plan(answer="x")])
    runner, r = run_flow(aflow(data={"v": "$input.nope"}), {"classifier": ag}, input={})
    assert r.status == "failed" and r.stop_reason == "missing_value" and llm.prompts == []
    assert r.steps == [{"step": "classify", "type": "agent", "status": "failed"}]


def test_an_answer_over_64_kib_fails_the_step():
    ag, llm, acts = make_agent([plan(answer="z" * 70_000)], policy=agent_policy(text_cap=200_000))
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.status == "failed" and r.stop_reason == "output_too_large:classify"


# ---------------------------------------------------------------- which agent: no oracle
def test_an_unknown_agent_another_tenants_agent_and_a_broken_lookup_all_fail_the_same_way():
    ag, llm, acts = make_agent([plan(answer="x")])
    pool = {"acme": {"classifier": ag}}
    f = aflow()
    reasons = set()
    for lookup in (lambda scope: pool.get(scope.tenant, {}),                      # another tenant has no such agent
                   lambda scope: {"other": ag},                                   # unknown name
                   lambda scope: 1 / 0,                                           # a failing lookup
                   lambda scope: ["classifier"],                                  # not a dict
                   lambda scope: {"classifier": object()}):                       # not an agent
        runner = rf.FlowRunner(f, agents=lookup)
        r = runner.run(B, {})
        reasons.add((r.status, r.stop_reason, json.dumps(r.steps)))
    assert reasons == {("failed", "agent_unavailable:classify", '[{"step": "classify", "type": "agent", "status": "failed"}]')}
    assert llm.prompts == []
    runner = rf.FlowRunner(f, agents=lambda scope: pool.get(scope.tenant, {}))
    assert runner.run(A, {}).status == "done"                                     # the owner's agent works


def test_a_looked_up_agent_without_a_deadline_is_refused_when_it_runs():
    ag, llm, acts = make_agent([plan(answer="x")], policy=agent_policy(deadline_seconds=None))
    runner = rf.FlowRunner(aflow(), agents=lambda scope: {"classifier": ag})
    r = runner.run(A, {})
    assert r.stop_reason == "agent_unavailable:classify" and llm.prompts == []


# ---------------------------------------------------------------- taint travels through the agent
def lookup_taints():
    return agent_policy(tools={"lookup": ToolPolicy(taints=True), "send": ToolPolicy(False, True)})


def after_agent_flow(**agent_over):
    return make([{"id": "classify", "type": "agent", "agent": "classifier", "task": "Do it.", "next": "pay", **agent_over},
                 {"id": "pay", "type": "tool", "tool": "send", "arguments": {"to": "ann@x.test", "body": "$classify.answer"},
                  "outbound": True}])


def test_a_clean_agent_leaves_the_flow_untainted_so_a_later_outbound_step_runs(kit, calls):
    ag, llm, acts = make_agent([plan(step("lookup", q="a"), answer=None)])
    runner, r = run_flow(after_agent_flow(), {"classifier": ag}, tools=kit)
    assert r.status == "done" and r.tainted is False and [c for c in calls.log if c[0] == "send"]


def test_an_agent_run_that_became_tainted_taints_the_flow_and_a_later_outbound_step_needs_approval(kit, calls):
    ag, llm, acts = make_agent([plan(step("lookup", q="a"))], policy=lookup_taints())
    runner, r = run_flow(after_agent_flow(), {"classifier": ag}, tools=kit)
    assert r.status == "awaiting_approval" and r.pending["step"] == "pay" and r.pending["forced"] is True and r.tainted is True
    assert not [c for c in calls.log if c[0] == "send"]
    assert runner.resume(A, r.run_id, {"pay": True}).status == "done"


def test_an_external_agent_step_taints_the_flow_even_when_the_agent_stayed_clean(kit, calls):
    ag, llm, acts = make_agent([plan(answer="x")])
    runner, r = run_flow(after_agent_flow(external=True), {"classifier": ag}, tools=kit)
    assert r.status == "awaiting_approval" and r.pending["forced"] is True and r.tainted is True


def test_a_tainted_flow_starts_its_agent_tainted_so_the_agents_own_outbound_tool_needs_approval(kit, calls):
    ag, llm, acts = make_agent([plan(step("send", message="hi"))])
    runner, r = run_flow(aflow(), {"classifier": ag}, tainted=True)
    assert r.status == "awaiting_approval" and r.pending["kind"] == "agent" and r.pending["show"]["tool"] == "send"
    assert r.pending["forced"] is True and acts.log == []
    ag2, llm2, acts2 = make_agent([plan(step("send", message="hi"))])
    runner, r = run_flow(aflow(), {"classifier": ag2})                                  # untainted flow: it just runs
    assert r.status == "done" and acts2.log == [("send", "hi")]


# ---------------------------------------------------------------- choices: a fixed set the author wrote
@pytest.mark.parametrize("reply,ok", [("refund", True), ("  refund\n", True), ("deny", True), ("Refund", False), ("refund now", False),
                                       ("refund, deny", False), ("", False), ("escalate!", False)])
def test_with_choices_the_answer_must_be_exactly_one_of_them(reply, ok):
    ag, llm, acts = make_agent([plan(answer=reply)])
    runner, r = run_flow(aflow(choices=["refund", "deny"]), {"classifier": ag})
    if ok:
        assert r.status == "done" and r.output == {"answer": reply.strip()}
    else:
        assert r.status == "failed" and r.stop_reason == "answer_not_allowed:classify" and "outputs" not in r.steps[-1]


def test_a_branch_on_a_choice_picks_the_right_route(kit, calls):
    f = make([{"id": "c", "type": "agent", "agent": "classifier", "task": "Pick.", "choices": ["refund", "deny"], "next": "route"},
              {"id": "route", "type": "branch", "cases": [{"when": {"path": "$c.answer", "op": "eq", "value": "refund"}, "goto": "pay"}],
               "else": "no"},
              {"id": "pay", "type": "tool", "tool": "echo", "arguments": {"value": "paid"}},
              {"id": "no", "type": "tool", "tool": "echo", "arguments": {"value": "denied"}}])
    for reply, expect in (("refund", "paid"), ("deny", "denied")):
        ag, llm, acts = make_agent([plan(answer=reply)])
        calls.log.clear()
        runner, r = run_flow(f, {"classifier": ag}, tools=kit)
        assert r.status == "done" and calls.log == [("echo", {"value": expect})]


def test_the_stored_choice_is_the_authors_word_not_the_models_text():
    ag, llm, acts = make_agent([plan(answer="  deny  ")])
    store = InMemoryStateStore()
    runner, r = run_flow(aflow(choices=["deny"]), {"classifier": ag}, store=store)
    assert store.load(r.run_id)["outputs"]["classify"]["answer"] == "deny"


# ---------------------------------------------------------------- what the agent's end states mean
def test_an_agent_that_stops_or_fails_fails_the_flow_and_keeps_its_own_reason_in_the_step_record():
    ag, llm, acts = make_agent([plan(step("nope"))])                                    # an invalid plan: the agent stops
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.status == "failed" and r.stop_reason == "agent_failed:classify"
    assert r.steps[-1] == {"step": "classify", "type": "agent", "status": "failed", "error": "invalid_plan"}

    def broken(prompt):
        raise RuntimeError("provider down")
    bad = Agent(broken, agent_tools(Acts()), agent_policy(), InMemoryStateStore(), summarize=False)
    runner, r = run_flow(aflow(), {"classifier": bad})
    assert r.status == "failed" and r.stop_reason == "agent_failed:classify" and r.steps[-1]["error"] == "model_error"


def test_an_agent_that_raises_fails_the_step_and_only_the_error_type_is_kept():
    class Boom(Agent):
        def run(self, *a, **k):
            raise RuntimeError("secret detail inside")
    ag = Boom(Script([]), agent_tools(Acts()), agent_policy(), InMemoryStateStore(), summarize=False)
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.stop_reason == "agent_failed:classify" and r.steps[-1]["error"] == "agent raised RuntimeError"
    assert "secret detail" not in json.dumps(r.steps)


def test_the_flow_goes_on_to_the_next_step_after_a_finished_agent(kit, calls):
    ag, llm, acts = make_agent([plan(answer="ok-text")])
    f = make([{"id": "a", "type": "agent", "agent": "classifier", "task": "t", "next": "e"},
              {"id": "e", "type": "tool", "tool": "echo", "arguments": {"value": "$a.answer"}}], output={"v": "$e.value"})
    runner, r = run_flow(f, {"classifier": ag}, tools=kit)
    assert r.status == "done" and r.output == {"v": "ok-text"}


class Spy(InMemoryStateStore):
    """Remembers every state it was asked to save."""
    def __init__(self):
        super().__init__()
        self.saved = []

    def save(self, run_id, state):
        self.saved.append(json.loads(json.dumps(state)))
        super().save(run_id, state)


def test_the_agent_run_is_made_with_the_exact_scope_of_the_flow_run_including_every_part():
    me = Scope("acme", "bob", "bot-1")
    spy = Spy()
    ag, llm, acts = make_agent([plan(answer="x")], store=spy)
    runner, r = run_flow(aflow(), {"classifier": ag}, scope=me)
    assert r.status == "done" and spy.saved and {st["scope"] for st in spy.saved} == {me.key}
    assert me.key == "tenant=acme/subject=bob/agent=bot-1"


# ---------------------------------------------------------------- a pause uses the flow's own approval shape
def approval_policy(**kw):
    kw.setdefault("tools", {"lookup": TRUSTED, "send": ToolPolicy(False, True, requires_approval=True)})
    return agent_policy(**kw)


def paused(replies=None, **kw):
    """A flow whose agent step pauses on its send tool. Returns (runner, result, flow store, agent store, acts)."""
    fstore, cstore = InMemoryStateStore(), InMemoryStateStore()
    ag, llm, acts = make_agent(replies or [plan(step("lookup", q="a"), step("send", message="hi"))], policy=approval_policy(), store=cstore)
    runner, r = run_flow(aflow(), {"classifier": ag}, store=fstore)
    return runner, r, fstore, cstore, acts


def test_an_agent_that_needs_approval_pauses_the_flow_at_the_agent_step():
    runner, r, fstore, cstore, acts = paused()
    assert r.status == "awaiting_approval" and acts.log == [("lookup", "a")]
    assert r.pending == {"step": "classify", "prompt": "agent step needs approval", "kind": "agent", "forced": False,
                         "show": {"tool": "send", "arguments": {"message": "hi"}}}
    assert r.steps == []                                                 # the agent step has not finished
    state = fstore.load(r.run_id)
    child = state["agent_runs"]["classify"]
    assert cstore.load(child)["status"] == "awaiting_approval" and state["agent_call"]["step"] == "classify"
    assert state["agent_call"]["call_id"] not in json.dumps(r.pending)   # the agent's call id never leaves the flow


def test_approving_the_flow_step_approves_the_agents_pending_call_and_the_flow_goes_on():
    runner, r, fstore, cstore, acts = paused()
    done = runner.resume(A, r.run_id, {"classify": True})
    assert done.status == "done" and acts.log == [("lookup", "a"), ("send", "hi")]
    assert done.steps == [{"step": "classify", "type": "agent", "status": "ok"}]
    state = fstore.load(r.run_id)
    assert state["outputs"]["classify"]["tools"] == ["lookup", "send"] and state["agent_call"] is None
    assert cstore.load(state["agent_runs"]["classify"])["status"] == "done"


def test_rejecting_ends_the_flow_and_closes_the_agent_run_without_running_the_tool():
    runner, r, fstore, cstore, acts = paused()
    out = runner.resume(A, r.run_id, {"classify": False})
    assert out.status == "rejected" and out.stop_reason == "rejected" and acts.log == [("lookup", "a")]
    assert out.steps == [{"step": "classify", "type": "agent", "status": "rejected"}]
    assert cstore.load(fstore.load(r.run_id)["agent_runs"]["classify"])["status"] == "rejected"


def test_the_decision_is_checked_like_any_other_flow_decision():
    runner, r, fstore, cstore, acts = paused()
    call_id = fstore.load(r.run_id)["agent_call"]["call_id"]
    for bad, msg in (({}, "no decision"), ({call_id: True}, "no decision"), ({"classify": True, "x": True}, "not pending"),
                     ({"classify": "yes"}, "True or False"), ({"classify": 1}, "True or False")):
        with pytest.raises(ResumeError, match=msg):
            runner.resume(A, r.run_id, bad)
    assert acts.log == [("lookup", "a")] and cstore.load(fstore.load(r.run_id)["agent_runs"]["classify"])["status"] == "awaiting_approval"
    assert runner.resume(A, r.run_id, {"classify": True}).status == "done"
    with pytest.raises(ResumeError, match="not awaiting"):
        runner.resume(A, r.run_id, {"classify": True})                    # a second decision is refused
    assert acts.log.count(("send", "hi")) == 1


def test_a_plan_approval_pause_goes_through_the_flow_the_same_way():
    fstore = InMemoryStateStore()
    ag, llm, acts = make_agent([plan(step("lookup", q="a"))], policy=agent_policy(plan_approval=True))
    runner, r = run_flow(aflow(), {"classifier": ag}, store=fstore)
    assert r.status == "awaiting_approval" and r.pending["prompt"] == "the agent's plan needs approval" and r.pending["show"]["tool"] == "plan"
    assert acts.log == []
    assert runner.resume(A, r.run_id, {"classify": True}).status == "done" and acts.log == [("lookup", "a")]
    fstore2 = InMemoryStateStore()
    ag2, llm2, acts2 = make_agent([plan(step("lookup", q="a"))], policy=agent_policy(plan_approval=True))
    runner2, r2 = run_flow(aflow(), {"classifier": ag2}, store=fstore2)
    assert runner2.resume(A, r2.run_id, {"classify": False}).status == "rejected" and acts2.log == []


def test_the_flow_can_pause_again_for_a_second_approval_in_the_same_agent_run():
    p = approval_policy(tools={"lookup": ToolPolicy(requires_approval=True), "send": ToolPolicy(False, True, requires_approval=True)})
    ag, llm, acts = make_agent([plan(step("lookup", q="a"), step("send", message="hi"))], policy=p)
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.pending["show"]["tool"] == "lookup"
    r2 = runner.resume(A, r.run_id, {"classify": True})
    assert r2.status == "awaiting_approval" and r2.pending["show"]["tool"] == "send" and acts.log == [("lookup", "a")]
    assert runner.resume(A, r.run_id, {"classify": True}).status == "done" and acts.log == [("lookup", "a"), ("send", "hi")]


def test_steps_after_the_agent_run_after_the_approval_and_taint_carries_over(kit, calls):
    ag, llm, acts = make_agent([plan(step("send", message="hi"))], policy=approval_policy(tools={"lookup": TRUSTED, "send": ToolPolicy(taints=True, requires_approval=True)}))
    fstore = InMemoryStateStore()
    runner, r = run_flow(after_agent_flow(), {"classifier": ag}, tools=kit, store=fstore)
    assert r.status == "awaiting_approval" and r.pending["step"] == "classify"
    r2 = runner.resume(A, r.run_id, {"classify": True})
    assert r2.status == "awaiting_approval" and r2.pending["step"] == "pay" and r2.pending["forced"] is True and r2.tainted is True
    assert runner.resume(A, r.run_id, {"pay": True}).status == "done" and [c for c in calls.log if c[0] == "send"]


def test_a_nested_approval_from_a_delegate_is_resumed_through_the_flow():
    sent = []
    send = Tool("send", "Send a message", schema(message="string"), lambda message: (sent.append(message), ToolResult(True, "sent"))[1])
    child = Agent(Script([json.dumps({"tool": "send", "arguments": {"message": "hi"}}), json.dumps({"tool": "done"}), json.dumps({"tool": "done"})]),
                  [send], Policy(tools={"send": ToolPolicy(False, True, requires_approval=True)}, max_steps=6), InMemoryStateStore(), summarize=False)
    kids = {"actor": child}
    parent = Agent(Script([plan(step("delegate", agent="actor", task="a"))]), [make_delegate_tool(kids, allow_outbound=True, nested_approval=True)],
                   Policy(mode="plan", tools={"delegate": delegate_policy(kids, allow_outbound=True)}, max_steps=6), InMemoryStateStore(), summarize=False)
    runner, r = run_flow(aflow(), {"classifier": parent})
    assert r.status == "awaiting_approval" and r.pending["show"]["tool"] == "send" and sent == []
    done = runner.resume(A, r.run_id, {"classify": True})
    assert done.status == "done" and sent == ["hi"]


def test_a_paused_flow_survives_a_restart_with_sqlite_stores_for_the_flow_and_the_agent(tmp_path):
    fpath, cpath = str(tmp_path / "flows.db"), str(tmp_path / "agents.db")
    ag, llm, acts = make_agent([plan(step("send", message="hi"))], policy=approval_policy(), store=SQLiteStateStore(cpath))
    runner, r = run_flow(aflow(), {"classifier": ag}, store=SQLiteStateStore(fpath))
    assert r.status == "awaiting_approval"
    ag2, llm2, acts2 = make_agent([], policy=approval_policy(), store=SQLiteStateStore(cpath))
    runner2 = rf.FlowRunner(aflow(), agents={"classifier": ag2}, store=SQLiteStateStore(fpath))
    assert runner2.resume(A, r.run_id, {"classify": True}).status == "done" and acts2.log == [("send", "hi")] and llm2.prompts == []


# ---------------------------------------------------------------- one tenant can never reach another tenant's agent run
def two_paused(shared=True):
    """The worst case: one flow store and one agent store for both tenants, both paused on the same step."""
    fstore, cstore = InMemoryStateStore(), InMemoryStateStore()
    acts = Acts()
    ag, llm, _ = make_agent([plan(step("send", message="for-acme")), plan(step("send", message="for-globex"))], acts=acts, policy=approval_policy(), store=cstore)
    runner = rf.FlowRunner(aflow(), agents={"classifier": ag}, store=fstore)
    ra, rb = runner.run(A, {}), runner.run(B, {})
    assert ra.status == rb.status == "awaiting_approval"
    return runner, ra, rb, fstore, cstore, acts


def test_another_tenant_cannot_resume_a_flow_and_its_agent_run_is_not_touched():
    runner, ra, rb, fstore, cstore, acts = two_paused()
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(B, ra.run_id, {"classify": True})
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(Scope("acme", "bob"), ra.run_id, {"classify": True})          # a narrower scope of the same tenant
    assert acts.log == [] and cstore.load(fstore.load(ra.run_id)["agent_runs"]["classify"])["status"] == "awaiting_approval"
    assert runner.resume(A, ra.run_id, {"classify": True}).status == "done" and acts.log == [("send", "for-acme")]


def test_a_flow_state_pointing_at_another_tenants_agent_run_gets_unknown_run_and_that_run_is_not_resumed():
    runner, ra, rb, fstore, cstore, acts = two_paused()
    child_b = fstore.load(rb.run_id)["agent_runs"]["classify"]
    state = fstore.load(ra.run_id)
    state["agent_runs"]["classify"] = child_b                                       # someone edits acme's stored flow state
    fstore.save(ra.run_id, state)
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, ra.run_id, {"classify": True})
    assert acts.log == []                                                           # globex's tool never ran
    assert cstore.load(child_b)["status"] == "awaiting_approval"                    # and globex's agent run is still waiting
    assert fstore.load(ra.run_id)["status"] == "failed" and fstore.load(ra.run_id)["stop_reason"] == "agent_unavailable:classify"
    assert runner.resume(B, rb.run_id, {"classify": True}).status == "done" and acts.log == [("send", "for-globex")]


@pytest.mark.parametrize("edit", ["call_id", "no_call", "no_child", "wrong_step"])
def test_a_damaged_agent_pointer_in_the_flow_state_is_unknown_run_and_closes_the_flow(edit):
    runner, r, fstore, cstore, acts = paused()
    state = fstore.load(r.run_id)
    if edit == "call_id":
        state["agent_call"]["call_id"] = "zzzz"
    elif edit == "no_call":
        state["agent_call"] = None
    elif edit == "no_child":
        state["agent_runs"] = {}
    else:
        state["agent_call"]["step"] = "other"
    fstore.save(r.run_id, state)
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, r.run_id, {"classify": True})
    assert acts.log == [("lookup", "a")]
    assert fstore.load(r.run_id)["status"] == "failed" and fstore.load(r.run_id)["stop_reason"] == "agent_unavailable:classify"


def test_a_resume_after_the_agent_was_removed_is_unknown_run():
    runner, r, fstore, cstore, acts = paused()
    runner._agents = lambda scope: {}
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, r.run_id, {"classify": True})
    assert acts.log == [("lookup", "a")]


def test_one_store_per_tenant_and_one_agent_per_tenant_work_together():
    stores = {"acme": InMemoryStateStore(), "globex": InMemoryStateStore()}
    agent_stores = {"acme": InMemoryStateStore(), "globex": InMemoryStateStore()}
    acts = {t: Acts() for t in stores}
    pool = {t: {"classifier": make_agent([plan(step("send", message=t))], acts=acts[t], policy=approval_policy(), store=agent_stores[t])[0]} for t in stores}
    runner = rf.FlowRunner(aflow(), agents=lambda scope: pool[scope.tenant], store_for=lambda tenant: stores[tenant])
    ra = runner.run(A, {})
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(B, ra.run_id, {"classify": True})
    assert runner.resume(A, ra.run_id, {"classify": True}).status == "done"
    assert acts["acme"].log == [("send", "acme")] and acts["globex"].log == []


# ---------------------------------------------------------------- audit holds names and counts, never text
def test_audit_names_the_step_and_the_agent_and_never_holds_the_task_data_answer_or_arguments(tmp_path):
    log_path = tmp_path / "audit.jsonl"
    audit = AuditLog(str(log_path))
    cstore = InMemoryStateStore()
    ag, llm, acts = make_agent([plan(step("send", message="ARG-MARKER"), answer=None)], policy=approval_policy(), store=cstore)
    fstore = InMemoryStateStore()
    f = aflow(task="TASK-MARKER please", data={"v": "$input.v"})
    runner = rf.FlowRunner(f, agents={"classifier": ag}, store=fstore, audit=audit)
    r = runner.run(A, {"v": "DATA-MARKER"})
    runner.resume(A, r.run_id, {"classify": True})
    raw = open(log_path, encoding="utf-8").read()
    for marker in ("TASK-MARKER", "DATA-MARKER", "ARG-MARKER", "found it", "sent"):
        assert marker not in raw
    events = [json.loads(line) for line in raw.splitlines()]
    kinds = [e["event"] for e in events]
    assert kinds.index("agent.started") < kinds.index("approval.requested") < kinds.index("approval.decided") < kinds.index("agent.finished")
    assert kinds[-1] == "flow.end"
    started = next(e for e in events if e["event"] == "agent.started")
    finished = next(e for e in events if e["event"] == "agent.finished")
    assert started["data"]["step"] == "classify" and started["data"]["agent"] == "classifier" and started["scope"] == "tenant=acme"
    assert finished["data"]["status"] == "done" and finished["data"]["tools"] == 1 and finished["data"]["reason"] == "done"
    assert fstore.load(r.run_id)["agent_runs"]["classify"].startswith(finished["data"]["run"]) and len(finished["data"]["run"]) == 12
    assert audit.verify().ok


# ---------------------------------------------------------------- the flow deadline still applies between steps
def test_the_flow_deadline_is_checked_before_the_next_agent_step():
    class Clock:
        t = 0.0
        def __call__(self):
            return self.t
    clock = Clock()

    def llm(prompt):
        clock.t += 1000.0                                                           # the first agent "takes" a long time
        return plan(answer="x")
    ag = Agent(llm, agent_tools(Acts()), agent_policy(), InMemoryStateStore(), summarize=False)
    f = make([{"id": "a", "type": "agent", "agent": "classifier", "task": "one", "next": "b"},
              {"id": "b", "type": "agent", "agent": "classifier", "task": "two"}])
    runner = rf.FlowRunner(f, agents={"classifier": ag}, clock=clock, deadline_seconds=60)
    r = runner.run(A, {})
    assert r.status == "stopped" and r.stop_reason == "deadline" and r.steps == [{"step": "a", "type": "agent", "status": "ok"}]


# ---------------------------------------------------------------- third round (written before the mutation run)
def test_the_tools_list_names_only_the_tools_that_really_ran():
    ag, llm, acts = make_agent([json.dumps({"tool": "boom", "arguments": {"x": "1"}}), json.dumps({"tool": "lookup", "arguments": {"q": "a"}}),
                                json.dumps({"tool": "done"})], policy=Policy(tools={"lookup": TRUSTED, "boom": TRUSTED}, max_steps=4))
    store = InMemoryStateStore()
    runner, r = run_flow(aflow(), {"classifier": ag}, store=store)
    assert r.status == "done" and [a[0] for a in acts.log] == ["boom", "lookup"]
    assert store.load(r.run_id)["outputs"]["classify"]["tools"] == ["lookup"]       # the failed call is not listed


def test_the_stored_output_carries_the_taint_flag_of_the_agent_run():
    ag, llm, acts = make_agent([plan(step("lookup", q="a"))], policy=lookup_taints())
    store = InMemoryStateStore()
    runner, r = run_flow(aflow(), {"classifier": ag}, store=store)
    assert r.status == "done" and store.load(r.run_id)["outputs"]["classify"]["tainted"] is True


def test_an_agent_that_raises_while_resuming_fails_the_step_and_keeps_only_the_error_type():
    class Resumes(Agent):
        def resume(self, *a, **k):
            raise RuntimeError("secret detail inside")
    cstore = InMemoryStateStore()
    acts = Acts()
    ag = Resumes(Script([plan(step("send", message="hi"))]), agent_tools(acts), approval_policy(), cstore, summarize=False)
    runner, r = run_flow(aflow(), {"classifier": ag})
    out = runner.resume(A, r.run_id, {"classify": True})
    assert out.status == "failed" and out.stop_reason == "agent_failed:classify" and out.steps[-1]["error"] == "agent raised RuntimeError"
    assert "secret detail" not in json.dumps(out.steps) and acts.log == []


def test_a_stop_reason_kept_in_the_step_record_is_capped():
    from ragleap_agents import RunResult

    class Long(Agent):
        def run(self, *a, **k):
            return RunResult(run_id="r" * 22, status="stopped", stop_reason="why-" * 200, answer="", steps=[], pending=None, tainted=False)
    ag = Long(Script([]), agent_tools(Acts()), agent_policy(), InMemoryStateStore(), summarize=False)
    runner, r = run_flow(aflow(), {"classifier": ag})
    assert r.status == "failed" and len(r.steps[-1]["error"]) == 200


@pytest.mark.parametrize("edit", ["call_id_unhashable", "child_unhashable", "call_is_text"])
def test_pointers_of_the_wrong_type_are_unknown_run_not_a_crash(edit):
    runner, r, fstore, cstore, acts = paused()
    state = fstore.load(r.run_id)
    if edit == "call_id_unhashable":
        state["agent_call"]["call_id"] = ["x"]
    elif edit == "child_unhashable":
        state["agent_runs"]["classify"] = ["x"]
    else:
        state["agent_call"] = "x"
    fstore.save(r.run_id, state)
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, r.run_id, {"classify": True})
    assert fstore.load(r.run_id)["stop_reason"] == "agent_unavailable:classify"


def test_an_agent_pointer_on_a_step_that_is_not_an_agent_step_is_unknown_run():
    ag, llm, acts = make_agent([plan(answer="x")])
    f = make([{"id": "ask", "type": "approval", "prompt": "ok?", "next": "classify"},
              {"id": "classify", "type": "agent", "agent": "classifier", "task": "t"}])
    fstore = InMemoryStateStore()
    runner, r = run_flow(f, {"classifier": ag}, store=fstore)
    state = fstore.load(r.run_id)
    state["pending"]["kind"] = "agent"
    fstore.save(r.run_id, state)
    with pytest.raises(ResumeError, match="^unknown run$"):
        runner.resume(A, r.run_id, {"ask": True})
    assert llm.prompts == []


def test_a_branch_may_read_a_field_called_answer_or_the_whole_output_of_a_tool_step():
    make([{"id": "look", "type": "tool", "tool": "echo", "arguments": {"value": "x"}, "next": "b"},
          {"id": "b", "type": "branch", "cases": [{"when": {"path": "$look.answer", "op": "exists"}, "goto": "z"},
                                                   {"when": {"path": "$look", "op": "truthy"}, "goto": "z"}]},
          {"id": "z", "type": "approval", "prompt": "ok"}])


def test_data_nested_exactly_as_deep_as_the_limit_is_fine():
    deep = 1
    for _ in range(7):
        deep = {"a": deep}
    aflow(data={"x": deep})


def test_a_padded_answer_is_matched_after_trimming_and_the_stored_choice_is_the_authors_word():
    from ragleap_agents import RunResult

    class Padded(Agent):
        def run(self, *a, **k):
            return RunResult(run_id="r" * 22, status="done", stop_reason="done", answer="  refund\n", steps=[], pending=None, tainted=False)
    ag = Padded(Script([]), agent_tools(Acts()), agent_policy(), InMemoryStateStore(), summarize=False)
    store = InMemoryStateStore()
    runner, r = run_flow(aflow(choices=["refund"]), {"classifier": ag}, store=store)
    assert r.status == "done" and store.load(r.run_id)["outputs"]["classify"]["answer"] == "refund"
