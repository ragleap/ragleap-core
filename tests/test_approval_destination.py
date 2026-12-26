"""An approval is bound to where the action goes and to its tool's declared rules."""
import re

import pytest

from core import approval_context, autonomy, gate_registry

SETTINGS = "0" * 64
URL = "https://hooks.example.com/services/SECRET-PATH"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("WEBHOOK_TARGETS", "ops=" + URL)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", URL)
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-digest-key")
    monkeypatch.setattr(autonomy, "policy_digest", lambda *a, **k: SETTINGS)


@pytest.mark.parametrize("action_type,setting,value", [
    ("send_webhook", "WEBHOOK_TARGETS", "ops=https://other.example.com/services/SECRET-PATH"),
    ("send_slack", "SLACK_WEBHOOK_URL", "https://hooks.example.com/services/OTHER-PATH"),
    ("send_email", "SMTP_HOST", "mail.other.example.com"),
    ("update_crm_record", "HUBSPOT_ACCESS_TOKEN", "another-account"),
    ("schedule_event", "GOOGLE_CALENDAR_ID", "another-calendar"),
    ("mcp_call", "MCP_SERVERS", "other=https://mcp.example.com"),
])
def test_an_approval_is_refused_when_the_destination_changed(monkeypatch, action_type, setting, value):
    args = ("ABCD1234", action_type, "c", "ops", "hello", "", "support")
    h, sig = autonomy.approval_binding(*args)
    given = autonomy.approval_policy(action_type, "ops")
    assert autonomy.verify_approval(*args, h, sig, given) == (True, "ok")
    monkeypatch.setenv(setting, value)
    assert autonomy.verify_approval(*args, h, sig, given) == (False, "policy_changed")


def test_a_change_of_the_tools_rules_voids_only_that_tool(monkeypatch):
    slack = autonomy.approval_policy("send_slack", "ops")
    hook = autonomy.approval_policy("send_webhook", "ops")
    real = gate_registry.rules_hash
    monkeypatch.setattr(gate_registry, "rules_hash", lambda a: "changed" if a == "send_slack" else real(a))
    assert autonomy.approval_policy("send_slack", "ops") != slack
    assert autonomy.approval_policy("send_webhook", "ops") == hook


def test_unreadable_rules_do_not_run_an_approved_action(monkeypatch):
    args = ("ABCD1234", "send_slack", "c", "ops", "hello", "", "support")
    h, sig = autonomy.approval_binding(*args)
    given = autonomy.approval_policy("send_slack", "ops")

    def broken():
        raise RuntimeError("no registry")

    monkeypatch.setattr(gate_registry, "_registry", broken)
    assert autonomy.verify_approval(*args, h, sig, given) == (False, "check_failed")
    monkeypatch.undo()


def test_the_log_line_has_the_host_and_never_the_path():
    for action_type in ("send_webhook", "send_slack"):
        line = approval_context.log_line(action_type, "ops")
        assert re.search(r"^destination hooks\.example\.com fingerprint [0-9a-f]{12}$", line), line
    assert approval_context.log_line("followup", "999") == ""


def test_a_proposed_action_logs_where_it_goes(monkeypatch):
    events = []
    monkeypatch.setattr(autonomy, "_audit_event", lambda event, **f: events.append((event, f)))
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda *a, **k: {"mode": "semi", "actions": ["send_slack"], "channels": ["slack"],
                                                                           "approval_channel": "telegram", "approval_target": "1"})
    res = autonomy.execute_or_request(action_type="send_slack", channel="slack", target="ops", content="TEST-DEST")
    assert res["status"] == "pending_approval"
    reasons = [f["reason"] for e, f in events if e == "action_destination"]
    assert len(reasons) == 1 and re.search(r"^destination hooks\.example\.com fingerprint [0-9a-f]{12}$", reasons[0]), reasons
