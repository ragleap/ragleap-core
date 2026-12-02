"""Regression tests for PR #1: taint-gated execution tools and fail-closed sensitive-role check."""
import json
import logging
import os
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import agent_loop, autonomy
from core.employees import actions


class _FakeCursor:
    def execute(self, *args, **kwargs):
        return None

    def fetchone(self):
        return ("PENDING1",)

    def close(self):
        return None


class _FakeConn:
    def cursor(self):
        return _FakeCursor()

    def commit(self):
        return None

    def close(self):
        return None


class _FakeService:
    primary_config = {"provider": "fake"}

    def __init__(self, replies):
        self.replies = list(replies)

    def _call_provider(self, cfg, prompt, temperature, max_tokens):
        return self.replies.pop(0), {}


def _tool_plan(tool: str) -> dict:
    if tool == "run_shell":
        return {"tool": "run_shell", "target": "", "content": "echo hi"}
    if tool == "run_code":
        return {"tool": "run_code", "target": "", "content": "print(1)"}
    if tool == "notify_owner":
        return {"tool": "notify_owner", "target": "1", "content": "heads up"}
    if tool == "create_office_file":
        return {
            "tool": "create_office_file",
            "target": "",
            "content": json.dumps({"kind": "docx", "title": "t", "blocks": [{"type": "paragraph", "text": "x"}]}),
        }
    raise ValueError(tool)


def _enable_all_tools(monkeypatch):
    monkeypatch.setenv("AGENT_LOOP_ENABLED", "true")
    monkeypatch.setenv("CODE_EXEC_ENABLED", "true")
    monkeypatch.setenv("SHELL_EXEC_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "test-token")
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-approval-key")
    monkeypatch.setattr(agent_loop.budget, "check_budget", lambda role=None: None)
    monkeypatch.setattr(agent_loop, "_save", lambda run: None)
    monkeypatch.setattr(agent_loop, "_cancelled", lambda run: False)


@pytest.fixture
def isolated_autonomy(monkeypatch):
    sent = []
    events = []
    prompts = []
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-approval-key")
    monkeypatch.setattr(
        autonomy,
        "get_autonomy_settings",
        lambda: {
            "mode": "full",
            "actions": [],
            "channels": [],
            "approval_channel": "telegram",
            "approval_target": "12345",
        },
    )
    monkeypatch.setattr(autonomy, "get_connection", lambda: _FakeConn())
    monkeypatch.setattr(autonomy, "_send_via_channel", lambda ch, t, c: sent.append((ch, t, c)) or "ok")
    monkeypatch.setattr(autonomy, "log_autonomous_action", lambda *a, **k: None)
    monkeypatch.setattr(autonomy, "_audit_event", lambda event, **fields: events.append((event, fields)))
    monkeypatch.setattr(autonomy, "request_approval", lambda *a, **k: prompts.append((a, k)) or True)
    return sent, events, prompts


@pytest.mark.parametrize("tool", ["run_shell", "run_code", "notify_owner", "create_office_file"])
def test_tainted_run_forces_approval_in_full_mode(monkeypatch, isolated_autonomy, tool):
    sent, events, prompts = isolated_autonomy
    _enable_all_tools(monkeypatch)
    monkeypatch.setattr("core.employees.sensitivity.is_sensitive_role", lambda r: False)

    plan_dict = _tool_plan(tool)
    run = {
        "id": "run-tainted-1",
        "query": "test",
        "context_answer": "draft",
        "steps": [],
        "tokens_used": 0,
        "tainted": True,
        "status": "running",
    }
    svc = _FakeService([json.dumps(plan_dict)])

    out = agent_loop._drive(run, svc, role="assistant")
    assert out["status"] == "pending_approval"
    assert sent == []
    assert len(prompts) == 1
    assert run["steps"][0]["forced_approval"] is True
    assert any(ev == "action_forced_approval" and fields.get("action_type") == tool for ev, fields in events)


@pytest.mark.parametrize("tool", ["run_shell", "run_code", "notify_owner", "create_office_file"])
def test_tainted_legacy_maybe_act_forces_approval(monkeypatch, tool):
    plan_with_channel = dict(_tool_plan(tool), channel=actions.ACTION_TOOLS[tool]["channel"], subject="")
    with patch.object(actions, "plan_action", return_value=plan_with_channel), \
         patch("core.autonomy.execute_or_request", return_value={"status": "pending_approval"}) as gate:
        actions.maybe_act("q", "a", None, None, tainted=True)
        assert gate.call_args.kwargs["force_semi"] is True


@pytest.mark.parametrize("tool", ["run_shell", "run_code", "notify_owner", "create_office_file"])
def test_untainted_run_preserves_full_mode_execution(monkeypatch, isolated_autonomy, tool):
    sent, _, prompts = isolated_autonomy
    _enable_all_tools(monkeypatch)
    monkeypatch.setattr("core.employees.sensitivity.is_sensitive_role", lambda r: False)

    plan_dict = _tool_plan(tool)
    run = {
        "id": "run-clean-1",
        "query": "test",
        "context_answer": "draft",
        "steps": [],
        "tokens_used": 0,
        "tainted": False,
        "status": "running",
    }
    svc = _FakeService([json.dumps(plan_dict), json.dumps({"tool": "done"}), "Completed."])

    out = agent_loop._drive(run, svc, role="assistant")
    assert out["status"] == "executed"
    assert len(sent) == 1
    assert prompts == []
    assert run["steps"][0]["forced_approval"] is False


def test_sensitive_role_check_exception_fails_closed_to_semi(monkeypatch, isolated_autonomy, caplog):
    sent, events, prompts = isolated_autonomy

    def _boom(_role):
        raise RuntimeError("sensitivity backend exploded")

    monkeypatch.setattr("core.employees.sensitivity.is_sensitive_role", _boom)

    with caplog.at_level(logging.WARNING, logger="core.autonomy"):
        res = autonomy.execute_or_request(
            action_type="send_slack",
            channel="slack",
            target="general",
            content="hello",
            role="support",
        )

    assert res["status"] == "pending_approval"
    assert sent == []
    assert len(prompts) == 1
    assert any(ev == "action_forced_approval" and fields.get("reason") == "sensitive_role_check_failed" for ev, fields in events)
    assert any("failing closed: degrading full->semi" in rec.message for rec in caplog.records)
