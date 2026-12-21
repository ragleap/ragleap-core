"""Live observability (#2081 part 1): event schema, bus, tree and totals."""
import pytest

from core.court import observe, resume


class Clock:
    now = 100

    def __call__(self):
        self.now += 1
        return self.now


def bus(**kw):
    kw.setdefault("enabled", True)
    return observe.Bus(Clock(), **kw)


def test_off_by_default_keeps_nothing():
    b = observe.Bus(Clock())
    assert b.publish("t", "c", "spawn", agent="a") == {"ok": True, "id": 0}
    assert b.events("t", "c") == [] and b.subscribe("t", "c", print) is None
    assert observe.Bus(Clock(), enabled="yes").enabled is False


def test_events_have_ids_times_and_only_the_fields_given():
    b = bus()
    assert b.publish("t", "c", "spawn", agent="a", package=None)["id"] == 1
    assert b.publish("t", "c", "question", agent="a", parent=1)["id"] == 2
    assert b.events("t", "c") == [{"kind": "spawn", "case": "c", "agent": "a", "id": 1, "at": 101},
                                  {"kind": "question", "case": "c", "agent": "a", "parent": 1, "id": 2, "at": 102}]
    assert [e["id"] for e in b.events("t", "c", after=1)] == [2]


@pytest.mark.parametrize("fields", [
    {"prompt": "x"}, {"agent": "has a space"}, {"agent": "a" * 65}, {"agent": 5}, {"tokens_in": -1}, {"tokens_in": True},
    {"tokens_in": 10**13}, {"tokens_in": "5"}, {"choice": "because I said so"}, {"status": "the answer is 42"},
    {"id": 7}, {"at": 1}])
def test_unknown_or_free_text_fields_are_refused_and_not_kept(fields):
    b = bus()
    assert b.publish("t", "c", "spawn", **fields) == {"ok": False, "error": "bad_field"}
    assert b.events("t", "c") == []


@pytest.mark.parametrize("tenant, case, kind", [("", "c", "spawn"), ("t", "c c", "spawn"), ("t", "c", "gossip")])
def test_bad_events_are_refused(tenant, case, kind):
    assert bus().publish(tenant, case, kind)["error"] == "bad_event"


def test_tenants_and_cases_are_separate_and_filters_work():
    b = bus()
    b.publish("t1", "c", "spawn", agent="a", package="p", side="for")
    b.publish("t1", "c", "spawn", agent="z", package="q", side="against")
    assert b.events("t2", "c") == [] and b.events("t1", "d") == []
    assert [e["agent"] for e in b.events("t1", "c", agent="a")] == ["a"]
    assert [e["agent"] for e in b.events("t1", "c", package="q")] == ["z"]
    assert [e["agent"] for e in b.events("t1", "c", side="for")] == ["a"]


def test_readers_cannot_change_what_is_kept():
    b = bus()
    seen = []
    b.subscribe("t", "c", lambda e: (e.update(agent="evil"), seen.append(e)))
    b.publish("t", "c", "spawn", agent="a")
    b.events("t", "c")[0]["agent"] = "evil"
    assert b.events("t", "c")[0]["agent"] == "a" and len(seen) == 1


def test_the_bus_is_bounded_and_a_noisy_tenant_only_loses_its_own():
    b = bus(max_events=2, max_cases=2)
    b.publish("quiet", "q", "spawn", agent="a")
    for case in ("c1", "c2", "c3"):
        for _ in range(3):
            b.publish("noisy", case, "stop")
    assert b.events("noisy", "c1") == [] and [e["id"] for e in b.events("noisy", "c3")] == [2, 3]
    assert len(b.events("quiet", "q")) == 1


def test_subscribers_hear_only_their_case_can_leave_and_cannot_break_the_run():
    b, heard = bus(max_subscribers=2), []
    stop = b.subscribe("t", "c", lambda e: heard.append(e["id"]))

    def broken(e):
        raise RuntimeError
    b.subscribe("t", "c", broken)
    assert b.subscribe("t", "c", print) is None
    assert b.publish("t", "c", "stop")["ok"] and b.listener_errors == 1
    b.publish("t", "other", "stop")
    b.publish("u", "c", "stop")
    stop()
    stop()
    b.publish("t", "c", "stop")
    assert heard == [1]


def sample():
    b = bus()
    p = lambda kind, **kw: b.publish("t", "c", kind, **kw)
    p("spawn", agent="chief", role="orchestrator")
    p("spawn", agent="lead", parent_agent="chief", role="leader", package="p1", side="for")
    p("spawn", agent="worker", parent_agent="lead", package="p1", status="running")
    p("model_call_end", agent="worker", package="p1", tokens_in=100, tokens_out=20, cost_micro=7, latency_ms=900,
      model="m1", choice="automatic")
    p("model_call_end", agent="lead", package="p1", tokens_in=10, tokens_out=5)
    p("fallback", agent="worker", package="p1")
    p("error", agent="worker", package="p1")
    q = p("question", agent="lead")["id"]
    p("question", agent="lead")
    p("answer", agent="worker", parent=q)
    p("admission", agent="chief", status="verified")
    p("admission", agent="chief", status="refused")
    p("admission", agent="chief", status="other")
    p("stop", agent="worker", status="closed")
    return b.events("t", "c")


def test_the_tree_shows_levels_and_adds_up_each_subtree():
    nodes = {n["agent"]: n for n in observe.tree(sample())}
    assert nodes["chief"]["children"] == ["lead"] and nodes["lead"]["children"] == ["worker"]
    w = nodes["worker"]
    assert (w["parent"], w["status"], w["model"], w["choice"]) == ("lead", "closed", "m1", "automatic")
    assert w["own"] == {"tokens_in": 100, "tokens_out": 20, "cost_micro": 7, "latency_ms": 900, "calls": 1,
                        "errors": 1, "fallbacks": 1}
    assert nodes["chief"]["own"]["tokens_in"] == 0 and nodes["chief"]["subtree"]["tokens_in"] == 110
    assert nodes["lead"]["subtree"]["calls"] == 2


def test_totals_and_replay():
    events = sample()
    t = observe.totals(events)
    assert (t["tokens"], t["cost_micro"], t["calls"], t["verified"], t["refused"]) == (135, 7, 2, 1, 1)
    assert t["tokens_per_verified"] == 135 and t["verified_share"] == 0.5
    assert t["error_rate"] == 0.5 and t["fallback_rate"] == 0.5 and t["open_questions"] == 1
    assert t["packages"]["p1"]["tokens_in"] == 110
    assert t["packages"]["p1"]["last_at"] - t["packages"]["p1"]["first_at"] == 5
    early = observe.totals(events[:3])
    assert early["calls"] == 0 and early["error_rate"] is None and early["tokens_per_verified"] is None
    assert early["verified_share"] is None and early["fallback_rate"] is None


def test_agents_cannot_make_a_loop_and_a_deep_chain_is_fine():
    events = [{"kind": "spawn", "id": 1, "at": 1, "agent": "a", "parent_agent": "b"},
              {"kind": "spawn", "id": 2, "at": 2, "agent": "b", "parent_agent": "a"},
              {"kind": "spawn", "id": 3, "at": 3, "agent": "a", "parent_agent": "b"}]
    assert [(n["agent"], n["parent"], n["children"]) for n in observe.tree(events)] == [("a", None, ["b"]), ("b", "a", [])]
    chain = [{"kind": "model_call_end", "id": i, "at": i, "agent": "n%d" % i, "parent_agent": "n%d" % (i - 1),
              "tokens_in": 1} for i in range(3000)]
    assert observe.tree(chain)[0]["subtree"]["tokens_in"] == 3000


def test_resume_events_become_checkpoints():
    b = bus()
    resume.run_package(resume.MemoryStore(), "t", "c", "p1", [{"name": "read", "inputs": {}}], lambda *a: "secret text",
                       owner="w", clock=lambda: 1, on_event=b.resume_listener("t", "c"))
    events = b.events("t", "c")
    assert [e["status"] for e in events] == ["step.started", "step.saved", "package.closed"]
    assert all(e["kind"] == "checkpoint" and e["package"] == "p1" for e in events) and "secret" not in repr(events)
