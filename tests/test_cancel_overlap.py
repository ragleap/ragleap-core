"""#2339: an approved action that runs on a cancelled run leaves exactly one audit record.

The approval-wins race: approval claims the action (its pending row is deleted), then a cancel lands while it
executes. action_executed / action_error / action_rejected now carry run_id, and one
action_executed_on_cancelled_run event records the overlap, whichever side (execution or cancel) records it first.
"""
import threading

from core import agent_loop, autonomy
from core.action_result import not_run as not_run_result
from core.action_result import unknown as unknown_result
from core.autonomy import log_autonomous_action as _real_log
from core.employees._db import get_connection
from tests.test_agent_loop import FakeService, env, plan, world  # noqa: F401  (fixtures)
from tests.test_cancel_pending import _waiting_run


def _events(monkeypatch):
    events = []
    monkeypatch.setattr(autonomy, "_audit_event", lambda event, **fields: events.append((event, fields)))
    return events


def _overlaps(events):
    return [fields for event, fields in events if event == "action_executed_on_cancelled_run"]


def _tenant_of(run_id):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT tenant_id FROM agent_runs WHERE id = %s", (run_id,))
        return cur.fetchone()[0]
    finally:
        conn.close()


def test_cancel_during_execution_records_one_overlap_with_the_outcome(env, world, monkeypatch):
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    send = world["sent"]

    def send_then_cancel_lands(channel, target, content):
        agent_loop._flag_cancel(run_id)      # the cancel lands while the approved action is in flight
        send.append((channel, target, content))
        return "Webhook 'ops': sent"

    monkeypatch.setattr(autonomy, "_send_via_channel", send_then_cancel_lands)
    assert "approved and executed" in autonomy.resolve_pending(action_id, approve=True)
    overlaps = _overlaps(events)
    assert len(overlaps) == 1
    assert overlaps[0]["run_id"] == run_id and overlaps[0]["action_id"] == action_id
    assert overlaps[0]["action_type"] == "send_webhook" and overlaps[0]["outcome"] == "executed"
    assert overlaps[0]["tenant_id"] == _tenant_of(run_id)
    assert "content" not in overlaps[0] and "approver" not in overlaps[0]
    # A double resolve and a later cancel cannot emit a second one.
    autonomy.resolve_pending(action_id, approve=True)
    agent_loop.cancel_run(run_id)
    assert len(_overlaps(events)) == 1


def test_a_failed_action_records_outcome_error(env, world, monkeypatch):
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    monkeypatch.setattr(autonomy, "_send_via_channel",
                        lambda ch, t, c: (agent_loop._flag_cancel(run_id), "Webhook 'ops': failed")[1])
    autonomy.resolve_pending(action_id, approve=True)
    assert [o["outcome"] for o in _overlaps(events)] == ["error"]


def test_an_unknown_typed_outcome_records_outcome_unknown(env, world, monkeypatch):
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    monkeypatch.setattr(autonomy, "_send_via_channel",
                        lambda ch, t, c: (agent_loop._flag_cancel(run_id),
                                          unknown_result("Webhook 'ops': no answer", "outcome_unknown"))[1])
    autonomy.resolve_pending(action_id, approve=True)
    assert [o["outcome"] for o in _overlaps(events)] == ["unknown"]


def test_a_send_that_raises_after_a_cancel_records_outcome_unknown(env, world, monkeypatch):
    """The cancel lands while the approved send is running and the send raises: it may have gone out, so the
    disposition and the overlap are recorded with outcome "unknown", exactly once."""
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)

    def cancel_then_raise(channel, target, content):
        agent_loop._flag_cancel(run_id)      # the cancel lands while the approved send is in flight
        raise RuntimeError("connection dropped mid-send")

    monkeypatch.setattr(autonomy, "_send_via_channel", cancel_then_raise)
    reply = autonomy.resolve_pending(action_id, approve=True)
    assert "Error processing approval" in reply
    overlaps = _overlaps(events)
    assert len(overlaps) == 1
    assert overlaps[0]["run_id"] == run_id and overlaps[0]["action_id"] == action_id
    assert overlaps[0]["action_type"] == "send_webhook" and overlaps[0]["outcome"] == "unknown"
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT last_resolved_action_id, last_resolved_effect FROM agent_runs WHERE id = %s", (run_id,))
        assert cur.fetchone() == (action_id, "unknown")
        cur.close()
    finally:
        conn.close()
    # A later cancel cannot emit a second one.
    agent_loop.cancel_run(run_id)
    assert len(_overlaps(events)) == 1


def test_cancel_after_the_execution_re_read_records_from_the_cancel_side(env, world, monkeypatch):
    """The cancel lands after the action executed and was re-read, before the run resumes: the cancel path reads
    the action's recorded disposition and records the overlap itself, with the real outcome."""
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    monkeypatch.setattr(autonomy, "_notify_agent_loop", lambda *a, **k: None)   # hold the resume
    assert "approved and executed" in autonomy.resolve_pending(action_id, approve=True)
    assert _overlaps(events) == []
    agent_loop.cancel_run(run_id)
    overlaps = _overlaps(events)
    assert len(overlaps) == 1
    assert overlaps[0]["run_id"] == run_id and overlaps[0]["action_id"] == action_id
    assert overlaps[0]["outcome"] == "executed"


def test_cancel_wins_records_no_overlap_and_the_rejection_carries_the_run(env, world, monkeypatch):
    events = _events(monkeypatch)
    logged = []
    monkeypatch.setattr(autonomy, "log_autonomous_action", lambda *a, **k: logged.append((a, k)))
    run_id, action_id = _waiting_run(world, monkeypatch)
    agent_loop.cancel_run(run_id)
    assert _overlaps(events) == []
    assert logged[-1][1]["action_id"] == action_id and logged[-1][1]["run_id"] == run_id
    assert autonomy.resolve_pending(action_id, approve=True) is None
    assert world["sent"] == [] and _overlaps(events) == []


def test_normal_approval_records_no_overlap_and_action_executed_carries_the_run(env, world, monkeypatch):
    events = _events(monkeypatch)
    monkeypatch.setattr(autonomy, "log_autonomous_action", _real_log)
    run_id, action_id = _waiting_run(world, monkeypatch)
    assert "approved and executed" in autonomy.resolve_pending(action_id, approve=True)
    assert _overlaps(events) == []
    executed = [fields for event, fields in events if event == "action_executed"]
    assert len(executed) == 1
    assert executed[0]["run_id"] == run_id and executed[0]["action_id"] == action_id


def test_both_sides_racing_still_record_exactly_once(env, world, monkeypatch):
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    start = threading.Barrier(2)
    send, seen = autonomy._send_via_channel, {"cancel_during_send": False}

    def watched(*args):
        result = send(*args)
        seen["cancel_during_send"] = agent_loop.cancel_requested(run_id)     # the execution side re-reads after this
        return result
    monkeypatch.setattr(autonomy, "_send_via_channel", watched)

    def approve():
        start.wait()
        autonomy.resolve_pending(action_id, approve=True)

    def cancel():
        start.wait()
        agent_loop.cancel_run(run_id)

    threads = [threading.Thread(target=approve), threading.Thread(target=cancel)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not any(t.is_alive() for t in threads)
    overlaps = _overlaps(events)
    assert len(overlaps) <= 1
    if world["sent"] and seen["cancel_during_send"]:       # a cancel that lands after the send may find the run resumed
        assert len(overlaps) == 1 and overlaps[0]["run_id"] == run_id


def test_a_cancel_after_the_send_on_a_resumed_run_records_no_overlap(env, world, monkeypatch):
    """The action ran before anyone cancelled: it is in the log as executed, and it did not run on a cancelled run."""
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    real, seen = autonomy._record_overlap_if_cancelled, {}

    def then_cancel(*args):
        real(*args)                                  # the execution side has looked: no cancel yet
        conn = autonomy.get_connection()
        cur = conn.cursor()
        cur.execute("UPDATE agent_runs SET status = 'running' WHERE id = %s", (run_id,))      # the loop has resumed
        conn.commit()
        conn.close()
        seen["cancel"] = agent_loop.cancel_run(run_id)
    monkeypatch.setattr(autonomy, "_record_overlap_if_cancelled", then_cancel)
    autonomy.resolve_pending(action_id, approve=True)
    assert len(world["sent"]) == 1 and seen["cancel"]["stopping"] == [run_id]
    assert not _overlaps(events)


def test_a_cross_tenant_record_flips_nothing(env, world, monkeypatch):
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    assert autonomy.record_cancel_overlap(run_id, action_id, tenant_id="some-other-tenant") is False
    assert _overlaps(events) == []
    assert autonomy.record_cancel_overlap(run_id, action_id, outcome="executed") is True
    assert autonomy.record_cancel_overlap(run_id, action_id, outcome="executed") is False
    overlaps = _overlaps(events)
    assert len(overlaps) == 1 and overlaps[0]["tenant_id"] == _tenant_of(run_id)


def test_a_not_run_action_records_no_overlap(env, world, monkeypatch):
    """A call-limit style refusal runs nothing: even with a cancel landing during it, no overlap is recorded,
    from either side."""
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    monkeypatch.setattr(autonomy, "_send_via_channel",
                        lambda ch, t, c: (agent_loop._flag_cancel(run_id),
                                          not_run_result("Webhook 'ops': call limit reached", "budget_exceeded"))[1])
    reply = autonomy.resolve_pending(action_id, approve=True)
    assert "NOT run" in reply
    assert _overlaps(events) == []
    agent_loop.cancel_run(run_id)
    assert _overlaps(events) == []


def test_cancel_after_a_rejection_records_no_overlap(env, world, monkeypatch):
    """The pending row is gone because the owner rejected the action, not because it ran: the cancel side must
    not report it as executed."""
    events = _events(monkeypatch)
    run_id, action_id = _waiting_run(world, monkeypatch)
    monkeypatch.setattr(autonomy, "_notify_agent_loop", lambda *a, **k: None)   # hold the resume
    assert "rejected" in autonomy.resolve_pending(action_id, approve=False)
    agent_loop.cancel_run(run_id)
    assert world["sent"] == [] and _overlaps(events) == []


def test_cancel_after_expiry_or_refusal_records_no_overlap(env, world, monkeypatch):
    events = _events(monkeypatch)
    monkeypatch.setattr(autonomy, "_notify_agent_loop", lambda *a, **k: None)   # hold the resume

    run_id, action_id = _waiting_run(world, monkeypatch)
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE autonomy_pending SET created_at = now() - interval '30 days' WHERE action_id = %s",
                    (action_id,))
        conn.commit()
        cur.close()
    finally:
        conn.close()
    assert "expired" in autonomy.resolve_pending(action_id, approve=True)
    agent_loop.cancel_run(run_id)
    assert _overlaps(events) == []

    run_id, action_id = _waiting_run(world, monkeypatch)
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE autonomy_pending SET content = 'tampered' WHERE action_id = %s", (action_id,))
        conn.commit()
        cur.close()
    finally:
        conn.close()
    assert "NOT run" in autonomy.resolve_pending(action_id, approve=True)
    agent_loop.cancel_run(run_id)
    assert world["sent"] == [] and _overlaps(events) == []
