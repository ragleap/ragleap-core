"""
What the approval gate and the owner are told about an MCP tool call: the status, the reason, the effect, the audit line and the owner's reply.
Only the HTTP layer is faked, so the result goes through the real call_tool and the real dispatch of the gate.
Needs a Postgres DB with db/schema.sql applied (same convention as tests/test_office_files_gate.py).
"""
import json
import logging

import pytest

from core import autonomy
from core import http_client as hc
from core.employees._db import get_connection

PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", "demo=https://mcp.example.com/mcp")
    monkeypatch.setenv("MCP_ALLOWED_TOOLS", "demo.lookup")
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", (PUBLIC_IP, port))])
    conn = get_connection()
    try:
        cur = conn.cursor()
        for t in ("autonomy_settings", "autonomy_pending", "autonomy_log"):
            cur.execute(f"DELETE FROM {t}")
        conn.commit()
        cur.close()
    finally:
        conn.close()


def _answer(status=200, **fields):
    """One HTTP answer of the MCP server."""
    return status, {"content-type": "application/json"}, json.dumps({"jsonrpc": "2.0", **fields}).encode(), PUBLIC_IP


def _tool(text, **result):
    """The answer of the MCP server to the tool call."""
    return _answer(id=2, result={"content": [{"type": "text", "text": text}], **result})


# name, target, the answers that differ from a call that works, effect, reason, text, the requests that were sent
CALLS = [
    ("not allowlisted", "demo.other", {}, "not_run", "refused_target", "MCP demo.other: refused (not allowlisted)", 0),
    ("handshake failed", "demo.lookup", {"initialize": _answer(500)}, "not_run", "handshake_failed",
     "MCP demo.lookup: failed; see server logs.", 1),
    ("answer lost", "demo.lookup", {"tools/call": hc.Failed("timeout")}, "unknown", "outcome_unknown",
     "MCP demo.lookup: failed; see server logs.", 3),
    ("isError", "demo.lookup", {"tools/call": _tool("the mail server said no", isError=True)}, "unknown", "outcome_unknown",
     "MCP demo.lookup: error\nthe mail server said no", 3),
    ("ok, ends in failed", "demo.lookup", {"tools/call": _tool("nightly build: failed")}, "done", None,
     "MCP demo.lookup: ok\nnightly build: failed", 3),
]


def _serve(monkeypatch, answers):
    """Fakes the connection of the shared client; returns the list of the methods that were sent."""
    script = {"initialize": _answer(id=1, result={}), "notifications/initialized": _answer(202), **answers}
    sent = []

    def send(dest, method, headers, body, *rest):
        sent.append(json.loads(body)["method"])
        answer = script[sent[-1]]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(hc, "_send", send)
    return sent


def _outcomes(caplog):
    """The action_executed and action_error audit lines written so far."""
    lines = [json.loads(r.getMessage().split("AUDIT ", 1)[1]) for r in caplog.records if r.name == "ragleap.audit"]
    return [line for line in lines if line["audit"] in ("action_executed", "action_error")]


def _expected_line(effect, reason):
    """The event, the reason and the effect of the audit line."""
    return ("action_executed", None, None) if effect == "done" else ("action_error", reason, effect)


@pytest.mark.parametrize("name,target,answers,effect,reason,text,requests", CALLS, ids=[c[0] for c in CALLS])
def test_full_mode_records_what_became_of_the_tool_call(monkeypatch, caplog, name, target, answers, effect, reason, text, requests):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    autonomy.set_autonomy(mode="full", actions=[], channels=[], approval_channel="telegram", approval_target="")
    sent = _serve(monkeypatch, answers)
    res = autonomy.execute_or_request(action_type="mcp_call", channel="mcp", target=target, content="{}")
    assert (res["status"], res.get("reason"), res.get("effect")) == (("executed", None, None) if effect == "done" else ("error", reason, effect))
    assert res["result"] == text and len(sent) == requests
    (line,) = _outcomes(caplog)
    assert (line["audit"], line.get("reason"), line.get("effect")) == _expected_line(effect, reason)


@pytest.mark.parametrize("name,target,answers,effect,reason,text,requests", CALLS, ids=[c[0] for c in CALLS])
def test_the_owner_is_told_what_became_of_an_approved_tool_call(monkeypatch, caplog, name, target, answers, effect, reason, text, requests):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    autonomy.set_autonomy(mode="semi", actions=[], channels=[], approval_channel="telegram", approval_target="")
    sent = _serve(monkeypatch, answers)
    res = autonomy.execute_or_request(action_type="mcp_call", channel="mcp", target=target, content="{}")
    assert res["status"] == "pending_approval" and sent == []
    action_id = res["action_id"]
    first, rest = autonomy.process_approval_response(f"YES {action_id}").split("\n", 1)
    assert first == {
        "not_run": f"Action {action_id} was approved, but it was NOT run ({reason}).",
        "unknown": f"Action {action_id} was approved, but its outcome is unknown ({reason}): it may have run. "
                   "Check before you ask for it again.",
        "done": f"Action {action_id} approved and executed.",
    }[effect]
    assert rest == text and len(sent) == requests
    (line,) = _outcomes(caplog)
    assert line["action_id"] == action_id
    assert (line["audit"], line.get("reason"), line.get("effect")) == _expected_line(effect, reason)
