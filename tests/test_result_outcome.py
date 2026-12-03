"""CS-004 (2026-11-29 package): a send that failed must not be recorded or reported as executed. No network, no LLM."""
import importlib
from unittest.mock import MagicMock, patch

import pytest

from core import agent_loop, autonomy

# channel -> (module, function the dispatcher imports and calls)
SENDERS = [
    ("whatsapp", "channels.whatsapp.router", "send_whatsapp_message"),
    ("telegram", "channels.telegram.router", "send_telegram_message"),
    ("discord", "channels.discord.router", "send_discord_message"),
    ("webhook", "core.action_senders", "send_webhook"),
    ("slack", "core.action_senders", "send_slack"),
    ("email", "core.action_senders", "send_email"),
    ("crm", "core.action_senders", "send_crm_update"),
    ("calendar", "core.action_senders", "send_calendar_event"),
]


@pytest.mark.parametrize("channel,module,func", SENDERS)
def test_every_notification_sender_that_fails_is_recognised_and_one_that_works_is_not(channel, module, func):
    mod = importlib.import_module(module)
    with patch.object(mod, func, return_value=False):
        failed = autonomy._send_via_channel(channel, "t", "c")
    with patch.object(mod, func, return_value=True):
        worked = autonomy._send_via_channel(channel, "t", "c")
    assert autonomy.result_failed(failed) == "send_failed", failed
    assert autonomy.result_failed(worked) is None, worked


def test_other_known_failure_forms_each_have_their_own_reason():
    assert autonomy.result_failed("Send error; see server logs.") == "send_error"
    assert autonomy.result_failed("Unsupported channel for autonomous send: voice") == "unsupported_channel"
    assert autonomy.result_failed("notify_owner skipped: no approval_target configured") == "no_owner_target"
    assert autonomy.result_failed("ERROR: boom") == "action_error"
    assert autonomy.result_failed(None) is None and autonomy.result_failed("") is None
    assert autonomy.result_failed("Task created: 7") is None
    assert autonomy.result_failed("Slack 'ops': sent") is None


def _settings():
    return {"mode": "full", "channels": [], "actions": [], "approval_channel": "telegram", "approval_target": ""}


def test_full_mode_reports_error_not_executed_when_the_send_failed_and_audits_it():
    events = []
    with patch.object(autonomy, "get_autonomy_settings", return_value=_settings()), \
         patch.object(autonomy, "_audit_event", side_effect=lambda *a, **k: events.append((a, k))), \
         patch.object(autonomy, "get_connection", return_value=MagicMock()):
        r = autonomy.execute_or_request("send_slack", "slack", "ops", "hi", execute_fn=lambda: "Slack 'ops': failed")
        ok = autonomy.execute_or_request("send_slack", "slack", "ops", "hi", execute_fn=lambda: "Slack 'ops': sent")
    assert r["status"] == "error" and r["reason"] == "send_failed"
    assert ok["status"] == "executed"
    outcomes = [k.get("outcome") for a, k in events if a and str(a[0]).startswith("action_")]
    assert outcomes == ["error", "executed"]


def _approve_with(result):
    fields = ("send_slack", "slack", "ops", "hi", "", None)
    row = (*fields, False, "H" * 64, "S", "P")
    cur = MagicMock(); cur.fetchone.return_value = row
    conn = MagicMock(); conn.cursor.return_value = cur
    with patch.object(autonomy, "get_connection", return_value=conn), \
         patch.object(autonomy, "_execute_approved", return_value=(True, result)), \
         patch.object(autonomy, "log_autonomous_action"), \
         patch.object(autonomy.employee_learning, "learn_from_owner_approval"), \
         patch.object(autonomy, "_notify_agent_loop") as notify:
        return autonomy.process_approval_response("YES ABCD1234"), notify


def test_an_approved_action_whose_send_failed_is_not_reported_as_executed():
    reply, notify = _approve_with("Slack 'ops': failed")
    assert "did NOT go through" in reply and "send_failed" in reply and "approved and executed" not in reply
    notify.assert_called_once()
    reply, _ = _approve_with("Slack 'ops': sent")
    assert "approved and executed" in reply


def test_the_agent_loop_does_not_continue_after_an_approved_step_that_failed():
    run = {"id": "r1", "status": "waiting_approval", "role": "auto", "parent_id": None, "pending_action_id": "ABCD1234",
           "steps": [{"tool": "send_slack", "status": "pending"}], "tainted": False}
    for result, expect_finish in (("Slack 'ops': failed", True), ("Slack 'ops': sent", False)):
        run_ = {**run, "steps": [dict(run["steps"][0])]}
        with patch.object(agent_loop, "_get_by_pending", return_value=run_), \
             patch.object(agent_loop, "_finish") as fin, \
             patch.object(agent_loop, "_save"), \
             patch.object(agent_loop, "enabled", return_value=False):
            agent_loop.on_resolved("ABCD1234", True, result)
        failed_finish = [c for c in fin.call_args_list if c.args[3] == "failed"]
        assert bool(failed_finish) is expect_finish
        assert run_["steps"][-1]["status"] == ("failed" if expect_finish else "executed")
