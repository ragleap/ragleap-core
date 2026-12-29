"""Tool call limits at the gate (core/gate_budget.py). Counters are in memory (conftest); the table has its own tests."""
import pytest

from core import agent_loop, gate_budget
from core.action_result import not_run, unknown
from core.connector_host.usage import MemoryCounterStore
from test_subagents import DONE, FakeService, Q, TASK, parent_and_children, plan, rows, world  # noqa: F401


@pytest.fixture
def store(monkeypatch):
    s = MemoryCounterStore()
    monkeypatch.setattr(gate_budget, "_store", lambda: s)
    return s


def limit(monkeypatch, per_run=50, per_day=1000):
    monkeypatch.setattr(gate_budget, "_limits", lambda a: ("id." + a, {"max_calls_per_run": per_run, "max_calls_per_day": per_day}))


def call(result="ok", run="r1"):
    sent, refused = [], []
    with gate_budget.for_run(run):
        out = gate_budget.counted("run_code", lambda: sent.append(1) or result, refused.append)
    return out, len(sent), refused


@pytest.mark.parametrize("per_run,per_day,second_run", [(1, 9, "r1"), (9, 1, "r2")])
def test_over_the_limit_nothing_is_sent(store, monkeypatch, per_run, per_day, second_run):
    limit(monkeypatch, per_run, per_day)
    assert call()[1] == 1
    out, sent, refused = call(run=second_run)
    assert (sent, refused, out.effect) == (0, ["budget_exceeded"], "not_run")
    assert sorted(store.values.values()) == ([0, 1, 1] if second_run == "r2" else [1, 1])     # a refusal keeps nothing


def test_unreadable_counters_refuse_with_their_own_code(monkeypatch):
    limit(monkeypatch)
    monkeypatch.setattr(gate_budget, "_store", lambda: MemoryCounterStore(unavailable=True))
    out, sent, refused = call()
    assert (sent, refused, out.effect) == (0, ["budget_store_unavailable"], "not_run")


@pytest.mark.parametrize("result,kept", [(not_run("no", "not_enabled"), 0), (unknown("?", "outcome_unknown"), 1),
                                         ("sent", 1)])
def test_only_a_call_that_certainly_did_not_run_is_given_back(store, monkeypatch, result, kept):
    limit(monkeypatch)
    call(result)
    assert set(store.values.values()) == {kept}


def test_a_send_that_raises_stays_counted(store, monkeypatch):
    limit(monkeypatch)
    with pytest.raises(RuntimeError), gate_budget.for_run("r1"):
        gate_budget.counted("run_code", lambda: (_ for _ in ()).throw(RuntimeError()), None)
    assert set(store.values.values()) == {1}


def test_the_real_limits_are_the_core_ceilings_and_a_non_tool_is_not_counted(store):
    assert gate_budget._limits("run_code")[1]["max_calls_per_run"] == 50
    assert gate_budget._limits("run_code")[1]["max_calls_per_day"] == 1000
    assert gate_budget.counted("no_such_action", lambda: "sent", None) == "sent" and not store.values


def run_keys(store):
    return {k.split(":")[1]: v for k, v in store.values.items() if k.startswith("run:")}


TWO = [plan("run_code", content="print(1)"), plan("run_code", content="print(2)"), DONE, "Summary."]


def test_the_first_call_counts_and_the_next_is_refused_and_audited(world, store, monkeypatch):
    limit(monkeypatch, per_run=1)
    agent_loop.run(Q, "d", FakeService(TWO), None)
    run, = rows()
    assert len(world["sent"]) == 1 and run["status"] == "failed" and run_keys(store) == {run["id"]: 1}
    assert [f["reason"] for e, f in world["audit"] if e == "action_budget_refused"] == ["budget_exceeded"]


def test_an_approved_action_counts_on_the_run_that_waits_for_it(world, store):
    from core import autonomy
    world["mode"] = "semi"
    out = agent_loop.run(Q, "d", FakeService([TWO[0], DONE, "Summary."]), None)
    assert not store.values                                   # asking costs nothing
    autonomy.process_approval_response("YES " + out["action_id"])
    assert len(world["sent"]) == 1 and run_keys(store) == {out["run_id"]: 1}


CHILD = [plan("delegate", "support", TASK), plan("run_code", content="print(1)"), DONE, "Child.", DONE, "Parent."]


def test_a_child_counts_on_its_parents_run(world, store):
    agent_loop.run(Q, "d", FakeService(CHILD), None)
    parent, _ = parent_and_children()
    assert run_keys(store) == {parent["id"]: 1}


def test_each_child_call_passes_the_gate_on_its_own(world, store, monkeypatch):
    from core import autonomy
    monkeypatch.setattr(autonomy.gate_registry, "asks_owner", lambda a: a == "run_code")
    agent_loop.run(Q, "d", FakeService(CHILD), None)
    _, children = parent_and_children()
    assert not world["sent"] and children[0]["status"] == "waiting_approval"


def test_a_first_action_that_raises_does_not_leave_a_running_run(world, store, monkeypatch):
    from core import autonomy
    monkeypatch.setattr(autonomy, "execute_or_request", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    agent_loop.run(Q, "d", FakeService(TWO), None)
    run, = rows()
    assert run["status"] == "failed"
