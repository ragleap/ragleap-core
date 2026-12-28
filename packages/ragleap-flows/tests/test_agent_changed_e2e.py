"""Independent #2228 E2E tests: real flows, agents, SQLite stores and audit log.

Only the model and tool effects are scripted. Recreate the public runner and agents
from scratch on every retry, keeping the same on-disk state. No provider or network.
"""
import json
import sqlite3
from contextlib import closing

import pytest
from ragleap_agents import Agent, Policy, ResumeError, SQLiteStateStore, TRUSTED, ToolPolicy, delegate_policy, make_delegate_tool
from ragleap_security import AuditLog, Scope
from ragleap_tools import Tool, ToolResult, Toolkit

import ragleap_flows as rf


OWNER = Scope("acme", "owner", "agent-one")
CHANGED = "the agent changed since the run was paused"
MESSAGE = "synthetic-approved-message"
SCHEMA = {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]}


def _plan(*steps, answer=None):
    out = {"plan": list(steps)}
    if answer is not None:
        out["answer"] = answer
    return json.dumps(out)


def _step(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


class Scenario:
    def __init__(self, tmp_path, nested=False):
        self.dir = tmp_path
        self.nested = nested
        self.effects, self.model_calls = [], []
        self.flow = rf.from_dict({
            "version": 1,
            "steps": [
                {"id": "work", "type": "agent", "agent": "worker", "task": "Inspect and perform the approved task.", "next": "finish"},
                {"id": "finish", "type": "tool", "tool": "record_completion", "arguments": {}},
            ],
            "output": {"done": "$finish"},
        })

    def _model(self, label, replies):
        queue = list(replies)

        def call(prompt):
            self.model_calls.append(label)
            if not queue:
                raise AssertionError("unexpected model call")
            return queue.pop(0)

        return call

    def _effect(self, label):
        def call(**kwargs):
            self.effects.append((label, kwargs))
            return ToolResult(True, "ok")

        return call

    def _worker(self, name, mode, changed, starting):
        send_schema = SCHEMA if changed != "tool" else {
            "type": "object", "properties": {"message": {"type": "integer"}}, "required": ["message"]
        }
        tools = [
            Tool("lookup", "read-only lookup", {"type": "object", "properties": {}}, self._effect(name + ":lookup")),
            Tool("send", "outbound operation", send_schema, self._effect(name + ":send")),
        ]
        policy = Policy(mode=mode, max_steps=5, tools={
            "lookup": TRUSTED, "send": ToolPolicy(False, True, requires_approval=(changed != "policy")),
        })
        if mode == "plan":
            replies = [_plan(_step("lookup"), _step("send", message=MESSAGE))] if starting else []
        else:
            replies = [json.dumps(_step("lookup")), json.dumps(_step("send", message=MESSAGE)),
                       '{"tool":"done"}', '{"tool":"done"}'] if starting else ['{"tool":"done"}', '{"tool":"done"}']
        return Agent(self._model(name, replies), tools, policy,
                     SQLiteStateStore(self.dir / (name + ".db")), summarize=False)

    def runner(self, *, changed=None, starting=False):
        if self.nested:
            worker = self._worker("child", "step", changed=changed, starting=starting)
            kids = {"actor": worker}
            top = Agent(self._model("parent", [_plan(_step("delegate", agent="actor", task="act"))] if starting else []),
                        [make_delegate_tool(kids, allow_outbound=True, nested_approval=True)],
                        Policy(mode="plan", tools={"delegate": delegate_policy(kids, allow_outbound=True)}, max_steps=6),
                        SQLiteStateStore(self.dir / "parent.db"), summarize=False)
        else:
            top = self._worker("parent", "plan", changed=changed, starting=starting)
        kit = Toolkit([Tool("record_completion", "record test completion", {"type": "object", "properties": {}},
                            self._effect("flow:finish"))])
        return rf.FlowRunner(self.flow, kit, agents={"worker": top},
                             store=SQLiteStateStore(self.dir / "flow.db"),
                             audit=AuditLog(str(self.dir / "audit.jsonl")))

    def snapshots(self):
        # Compare persisted JSON bytes, not SQLite timestamps or journal metadata.
        files = ["flow.db", "parent.db"] + (["child.db"] if self.nested else [])
        result = {}
        for name in files:
            with closing(sqlite3.connect(self.dir / name)) as db:
                result[name] = db.execute("SELECT run_id, state FROM runs ORDER BY run_id").fetchall()
        return result

    def events(self):
        return [json.loads(line) for line in (self.dir / "audit.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("nested,changed", [(False, "tool"), (False, "policy"), (True, "tool"), (True, "policy")])
@pytest.mark.parametrize("decision", [True, False])
def test_changed_configuration_refuses_after_restart_and_original_can_resume(tmp_path, nested, changed, decision):
    scene = Scenario(tmp_path, nested)
    paused = scene.runner(starting=True).run(OWNER, {})
    assert paused.status == "awaiting_approval"
    assert paused.pending["step"] == "work" and paused.pending["show"]["tool"] == "send"
    worker = "child" if nested else "parent"
    assert scene.effects == [(worker + ":lookup", {})]
    before, calls = scene.snapshots(), list(scene.model_calls)

    # A newly constructed process-level configuration must not run a tool or model,
    # nor consume, rewrite or lose the paused state, regardless of decision.
    for _ in range(2):
        with pytest.raises(ResumeError, match="^" + CHANGED + "$"):
            scene.runner(changed=changed).resume(OWNER, paused.run_id, {"work": decision})
        assert scene.snapshots() == before and scene.model_calls == calls
        assert scene.effects == [(worker + ":lookup", {})]
    refused = [event for event in scene.events() if event["event"] == "resume.refused"]
    assert len(refused) == 2
    assert all(event["data"] == {"run_id": paused.run_id, "step": "work", "reason": "agent_changed"} for event in refused)
    assert all(event["scope"] == OWNER.key for event in refused)
    assert MESSAGE not in json.dumps(refused)
    assert AuditLog(str(tmp_path / "audit.jsonl")).verify().ok

    # Restore the original configuration on a new runner. Rejection is not approval.
    done = scene.runner().resume(OWNER, paused.run_id, {"work": decision})
    expected = [(worker + ":lookup", {})]
    if decision:
        expected += [(worker + ":send", {"message": MESSAGE}), ("flow:finish", {})]
        assert done.status == "done"
    else:
        assert done.status == "rejected"
    assert scene.effects == expected
    with pytest.raises(ResumeError, match="^run is not awaiting approval$"):
        scene.runner().resume(OWNER, paused.run_id, {"work": decision})
    assert scene.effects == expected


@pytest.mark.parametrize("nested", [False, True])
def test_wrong_scope_never_reveals_changed_agent_or_consumes_approval(tmp_path, nested):
    scene = Scenario(tmp_path, nested)
    paused = scene.runner(starting=True).run(OWNER, {})
    assert paused.status == "awaiting_approval"
    before, calls, effects = scene.snapshots(), list(scene.model_calls), list(scene.effects)
    for scope in (Scope("globex", "owner", "agent-one"), Scope("acme", "other", "agent-one"),
                  Scope("acme", "owner", "agent-two")):
        with pytest.raises(ResumeError, match="^unknown run$"):
            scene.runner(changed="tool").resume(scope, paused.run_id, {"work": True})
        assert scene.snapshots() == before
        assert scene.model_calls == calls and scene.effects == effects
    assert not [event for event in scene.events() if event["event"] == "resume.refused"]
    with pytest.raises(ResumeError, match="^" + CHANGED + "$"):
        scene.runner(changed="tool").resume(OWNER, paused.run_id, {"work": True})
    assert scene.snapshots() == before
    assert scene.runner().resume(OWNER, paused.run_id, {"work": False}).status == "rejected"
    assert scene.effects == effects
