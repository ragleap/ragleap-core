"""Tests for policy_digest env-override binding and POST /autonomy/execute role forwarding."""
import importlib
import os
import sys
import types

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import autonomy


BASE_SETTINGS = {
    "mode": "semi",
    "actions": ["followup"],
    "channels": ["telegram"],
    "approval_channel": "telegram",
    "approval_target": "999",
}


class _NoOpCursor:
    def execute(self, *args, **kwargs):
        return None

    def fetchone(self):
        return ("PEND0001",)

    def close(self):
        return None


class _NoOpConn:
    def cursor(self):
        return _NoOpCursor()

    def commit(self):
        return None

    def close(self):
        return None


def _import_api_module():
    """Import core.api directly in CI; stub only missing optional third-party packages locally if absent."""
    try:
        return importlib.import_module("core.api")
    except ModuleNotFoundError as exc:
        if exc.name not in ("apscheduler", "fast_langdetect") and not str(exc.name).startswith("apscheduler."):
            raise

    class _OptionalStub(types.ModuleType):
        __path__ = []

        def __getattr__(self, name):
            return type(name, (), {"__init__": lambda *a, **k: None})

    added = []
    try:
        for _ in range(16):
            try:
                return importlib.import_module("core.api")
            except ModuleNotFoundError as exc:
                root = exc.name.split(".")[0]
                if root not in ("apscheduler", "fast_langdetect"):
                    raise
                parts = exc.name.split(".")
                for i in range(1, len(parts) + 1):
                    sub = ".".join(parts[:i])
                    if sub not in sys.modules:
                        sys.modules[sub] = _OptionalStub(sub)
                        added.append(sub)
    finally:
        for sub in reversed(added):
            sys.modules.pop(sub, None)


def test_policy_digest_binds_only_sensitive_role_env_overrides_canonically(monkeypatch):
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-digest-key")
    monkeypatch.delenv("SENSITIVE_ROLES_EXTRA", raising=False)
    monkeypatch.delenv("SENSITIVE_ROLES_REVIEWED_SAFE", raising=False)

    d_base = autonomy.policy_digest(BASE_SETTINGS)

    monkeypatch.setenv("SENSITIVE_ROLES_EXTRA", "Auditor, Compliance")
    d_extra = autonomy.policy_digest(BASE_SETTINGS)
    assert d_extra != d_base

    # Order, case, whitespace, and duplicate differences produce the exact same digest.
    monkeypatch.setenv("SENSITIVE_ROLES_EXTRA", " compliance , AUDITOR , auditor ")
    assert autonomy.policy_digest(BASE_SETTINGS) == d_extra

    monkeypatch.setenv("SENSITIVE_ROLES_REVIEWED_SAFE", "custom_helper")
    d_safe = autonomy.policy_digest(BASE_SETTINGS)
    assert d_safe != d_extra


def test_verify_approval_rejects_prior_binding_when_sensitive_role_env_changes(monkeypatch):
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-digest-key")
    monkeypatch.delenv("SENSITIVE_ROLES_EXTRA", raising=False)
    monkeypatch.delenv("SENSITIVE_ROLES_REVIEWED_SAFE", raising=False)
    monkeypatch.setattr(autonomy, "_settings_for_digest", lambda: dict(BASE_SETTINGS))

    args = ("ABCD1234", "followup", "telegram", "999", "hello", "subj", "custom_role")
    pd_before = autonomy.approval_policy("followup", "999")
    ahash, asig = autonomy.approval_binding(*args, policy=pd_before)

    assert autonomy.verify_approval(*args, ahash, asig, pd_before) == (True, "ok")

    monkeypatch.setenv("SENSITIVE_ROLES_EXTRA", "custom_role")
    assert autonomy.verify_approval(*args, ahash, asig, pd_before) == (False, "policy_changed")

    monkeypatch.delenv("SENSITIVE_ROLES_EXTRA", raising=False)
    monkeypatch.setenv("SENSITIVE_ROLES_REVIEWED_SAFE", "custom_role")
    assert autonomy.verify_approval(*args, ahash, asig, pd_before) == (False, "policy_changed")


def test_api_execute_forwards_role_and_role_can_only_add_checks(monkeypatch):
    api = _import_api_module()
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-api-role-key")
    monkeypatch.delenv("SENSITIVE_ROLES_EXTRA", raising=False)
    monkeypatch.delenv("SENSITIVE_ROLES_REVIEWED_SAFE", raising=False)

    state = {"mode": "full"}
    sent = []

    def get_settings():
        return {
            "mode": state["mode"],
            "actions": ["followup"],
            "channels": ["telegram"],
            "approval_channel": "telegram",
            "approval_target": "999",
        }

    monkeypatch.setattr(autonomy, "get_autonomy_settings", get_settings)
    monkeypatch.setattr(autonomy, "get_connection", lambda: _NoOpConn())
    monkeypatch.setattr(autonomy, "_send_via_channel", lambda ch, t, c: sent.append((ch, t, c)) or "sent-ok")
    monkeypatch.setattr(autonomy, "log_autonomous_action", lambda *a, **k: None)
    monkeypatch.setattr(autonomy, "_audit_event", lambda *a, **k: None)
    monkeypatch.setattr(autonomy, "request_approval", lambda *a, **k: True)

    client = TestClient(api.app)

    # 1. full + sensitive role -> tightens full -> semi (pending_approval)
    state["mode"] = "full"
    r_sensitive = client.post(
        "/autonomy/execute",
        json={
            "action_type": "followup",
            "channel": "telegram",
            "target": "999",
            "content": "legal note",
            "role": "legal",
        },
    )
    assert r_sensitive.status_code == 200
    assert r_sensitive.json()["status"] == "pending_approval"
    assert sent == []

    # 2. full + omitted role (None) -> executes in full mode
    r_no_role = client.post(
        "/autonomy/execute",
        json={
            "action_type": "followup",
            "channel": "telegram",
            "target": "999",
            "content": "plain note",
        },
    )
    assert r_no_role.status_code == 200
    assert r_no_role.json()["status"] == "executed"
    assert len(sent) == 1

    # 3. semi + benign role ("support") -> stays semi (never loosened to full)
    state["mode"] = "semi"
    r_semi = client.post(
        "/autonomy/execute",
        json={
            "action_type": "followup",
            "channel": "telegram",
            "target": "999",
            "content": "support reply",
            "role": "support",
        },
    )
    assert r_semi.status_code == 200
    assert r_semi.json()["status"] == "pending_approval"
    assert len(sent) == 1

    # 4. off + benign or sensitive role -> stays off (skipped, never loosened)
    state["mode"] = "off"
    for rname in ("support", "legal"):
        r_off = client.post(
            "/autonomy/execute",
            json={
                "action_type": "followup",
                "channel": "telegram",
                "target": "999",
                "content": "off reply",
                "role": rname,
            },
        )
        assert r_off.status_code == 200
        assert r_off.json()["status"] == "skipped"
    assert len(sent) == 1
