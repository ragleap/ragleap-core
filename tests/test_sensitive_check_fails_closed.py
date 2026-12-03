"""When the sensitive-role CHECK itself fails (not just the role lookup), full mode drops to semi and the audit says why.
The idea and the code change come from PR #1653 by Christianlamas062; this is a narrower version of it. No network, no LLM."""
from unittest.mock import MagicMock, patch

from core import autonomy
from core.employees import sensitivity


def _settings():
    return {"mode": "full", "channels": [], "actions": [], "approval_channel": "telegram", "approval_target": ""}


def _run(check):
    events, fn = [], MagicMock(return_value="ok")
    with patch.object(sensitivity, "is_sensitive_role", side_effect=check), \
         patch.object(autonomy, "get_autonomy_settings", return_value=_settings()), \
         patch.object(autonomy, "get_connection", return_value=MagicMock()), \
         patch.object(autonomy, "request_approval", return_value=True), \
         patch.object(autonomy, "log_autonomous_action"), \
         patch.object(autonomy, "_audit_event", side_effect=lambda *a, **k: events.append((a[0], k))):
        r = autonomy.execute_or_request("send_slack", "slack", "ops", "hi", execute_fn=fn, role="support")
    return r, fn, events


def test_a_failing_sensitivity_check_keeps_the_approval_and_says_why():
    def boom(_role):
        raise RuntimeError("sensitivity backend exploded")
    r, fn, events = _run(boom)
    assert r["status"] == "pending_approval"
    fn.assert_not_called()
    assert any(e == "action_forced_approval" and k.get("reason") == "sensitive_role_check_failed" for e, k in events)


def test_a_working_check_for_a_benign_role_still_executes_in_full_mode():
    r, fn, events = _run(lambda _role: False)
    assert r["status"] == "executed"
    fn.assert_called_once()
    assert not any(e == "action_forced_approval" for e, k in events)
