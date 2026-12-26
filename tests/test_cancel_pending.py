"""Cancelling a run and removing its pending action are one step, and a cancelled run's action never runs."""
import threading

import pytest

from core import agent_loop, autonomy
from core.employees._db import get_connection
from tests.test_agent_loop import FakeService, env, plan, world  # noqa: F401  (fixtures)


def _waiting_run(world, monkeypatch):
    world["mode"] = "semi"
    out = agent_loop.run("TEST-LOOP cancel", "d", FakeService([plan("send_webhook", "ops")]), None)
    assert out["status"] == "pending_approval", out
    return out["run_id"], out["action_id"]


def _count(action_id):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM autonomy_pending WHERE action_id = %s", (action_id,))
        return cur.fetchone()[0]
    finally:
        conn.close()


def test_cancel_removes_the_pending_action_and_logs_a_rejection(env, world, monkeypatch):
    logged = []
    monkeypatch.setattr(autonomy, "log_autonomous_action", lambda *a, **k: logged.append((a, k)))
    run_id, action_id = _waiting_run(world, monkeypatch)
    out = agent_loop.cancel_run(run_id)
    assert out["cancelled"] == [run_id]
    assert _count(action_id) == 0
    assert logged[-1][0][4] == "REJECTED by owner" and logged[-1][1]["action_id"] == action_id


def test_when_the_cancel_cannot_finish_the_action_can_not_be_approved(env, world, monkeypatch):
    run_id, action_id = _waiting_run(world, monkeypatch)

    def broken(*a, **k):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(agent_loop, "_end_cancelled", broken)
    agent_loop.cancel_run(run_id)
    assert _count(action_id) == 1
    reply = autonomy.resolve_pending(action_id, approve=True)
    assert "was NOT run" in reply and "run_cancelled" in reply
    assert world["sent"] == []
    assert _count(action_id) == 0


def test_a_decision_made_first_keeps_the_pending_action(env, world, monkeypatch):
    run_id, action_id = _waiting_run(world, monkeypatch)
    assert agent_loop._end_cancelled(run_id, "running", action_id) is False
    assert _count(action_id) == 1


def test_an_approval_of_a_run_that_was_not_cancelled_still_runs(env, world, monkeypatch):
    _, action_id = _waiting_run(world, monkeypatch)
    assert "approved and executed" in autonomy.resolve_pending(action_id, approve=True)
    assert len(world["sent"]) == 1


def test_a_cancel_and_an_approval_at_the_same_moment(env, world, monkeypatch):
    """Both orders are allowed. KNOWN GAP: when the approval wins, the action runs even though the run may then be marked
    cancelled, because a cancel does not undo an effect. What must hold either way: at most one send, no row left behind."""
    for _ in range(5):
        world["sent"].clear()
        run_id, action_id = _waiting_run(world, monkeypatch)
        start = threading.Barrier(2)
        replies = []

        def approve():
            start.wait()
            replies.append(autonomy.resolve_pending(action_id, approve=True))

        def cancel():
            start.wait()
            agent_loop.cancel_run(run_id)

        threads = [threading.Thread(target=approve), threading.Thread(target=cancel)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert not any(t.is_alive() for t in threads)
        assert len(world["sent"]) <= 1
        assert _count(action_id) == 0
