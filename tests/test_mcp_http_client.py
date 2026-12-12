"""
PR 2c: the MCP client goes through the shared HTTP client as trust "owner" with enforce=True. These tests use the REAL client with DNS and the
connection faked (no network): the address matrix, the allow list, the header handling, the shared time budget, and the pin that the server
URL can only come from MCP_SERVERS.
"""
import ast
import json
import logging
import os
from unittest.mock import patch

import pytest

from core import action_senders
from core import http_client as hc
from core import mcp_client

PUBLIC_IP = "93.184.216.34"
INIT = {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18"}}
CALL = {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "found it"}]}}


def _addr(ip):
    return [(10 if ":" in ip else 2, 1, 6, "", (ip, 443) if ":" not in ip else (ip, 443, 0, 0))]


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", "demo=https://mcp.example.com/mcp")
    monkeypatch.setenv("MCP_ALLOWED_TOOLS", "demo.lookup")
    monkeypatch.setenv("MCP_TOKEN_DEMO", "s3cret-token")
    monkeypatch.delenv("HTTP_PRIVATE_POLICY", raising=False)
    monkeypatch.delenv("HTTP_PRIVATE_ALLOW", raising=False)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    hc._reset_warnings()
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)


def _server(responses=None):
    """A fake _send: records every request, answers by JSON-RPC method (names in lower case, as the real client returns them)."""
    seen = []
    responses = responses or {}

    def fake(dest, method, send, body, timeout, deadline, max_bytes, truncate=False):
        payload = json.loads(body)
        seen.append({"dest": dest, "headers": dict(send), "payload": payload, "timeout": timeout, "deadline": deadline, "max_bytes": max_bytes})
        m = payload.get("method")
        if m in responses:
            return responses[m](payload) if callable(responses[m]) else responses[m]
        if m == "initialize":
            return 200, {"content-type": "application/json", "mcp-session-id": "sess-1"}, json.dumps(INIT).encode(), dest.ips[0]
        if m == "notifications/initialized":
            return 202, {}, b"", dest.ips[0]
        return 200, {"content-type": "application/json"}, json.dumps(CALL).encode(), dest.ips[0]
    return seen, fake


def _run(ip=PUBLIC_IP, responses=None, target="demo.lookup", content="{}"):
    seen, fake = _server(responses)
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(ip)), patch.object(hc, "_send", fake):
        return mcp_client.call_tool(target, content), seen


def test_the_full_sequence_runs_through_the_real_client_to_the_checked_address():
    out, seen = _run()
    assert out == "MCP demo.lookup: ok\nfound it"
    assert [s["payload"].get("method") for s in seen] == ["initialize", "notifications/initialized", "tools/call"]
    assert all(s["dest"].host == "mcp.example.com" and s["dest"].scheme == "https" and s["dest"].ips == [PUBLIC_IP] for s in seen)
    assert all(s["headers"]["Authorization"] == "Bearer s3cret-token" and s["headers"]["Content-Type"] == "application/json" for s in seen)
    assert "Mcp-Session-Id" not in seen[0]["headers"] and seen[1]["headers"]["Mcp-Session-Id"] == "sess-1"
    assert seen[2]["headers"]["MCP-Protocol-Version"] == "2025-06-18"
    assert all(s["max_bytes"] == mcp_client.MAX_RESPONSE_BYTES for s in seen)


def test_a_session_header_in_any_case_is_found_because_the_client_lowercases_names():
    out, seen = _run(responses={"initialize": (200, {"content-type": "application/json", "mcp-session-id": "abc"}, json.dumps(INIT).encode(), PUBLIC_IP)})
    assert seen[2]["headers"]["Mcp-Session-Id"] == "abc"


def test_an_event_stream_answer_is_parsed():
    sse = ("event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 9, "result": {}}) + "\n\ndata: " + json.dumps(CALL) + "\n\n").encode()
    out, _ = _run(responses={"tools/call": (200, {"content-type": "text/event-stream; charset=utf-8"}, sse, PUBLIC_IP)})
    assert out == "MCP demo.lookup: ok\nfound it"


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed(status):
    out, seen = _run(responses={"initialize": (status, {"location": "https://other.example.com/"}, b"", PUBLIC_IP)})
    assert out == "MCP demo.lookup: failed; see server logs." and len(seen) == 1


def test_a_non_2xx_and_a_server_error_fail_without_leaking_anything(caplog):
    with caplog.at_level(logging.DEBUG):
        out, _ = _run(responses={"initialize": (500, {}, b"boom s3cret-token", PUBLIC_IP)})
    assert out == "MCP demo.lookup: failed; see server logs." and "s3cret-token" not in caplog.text


# ---- what the old public-only check decided, and what the client decides now ----

SAMPLE = ["0.0.0.0", "10.1.1.1", "100.64.0.1", "127.0.0.1", "169.254.169.254", "172.16.0.1", "192.168.0.1", "198.18.0.1", "203.0.113.1",
          "224.0.0.1", "240.0.0.1", "::1", "fc00::1", "fe80::1", "ff02::1", "::ffff:10.0.0.1", "2002:0a00:0001::1", "2001::1",
          "64:ff9b::a00:1", "64:ff9b::7f00:1", "::7f00:1", "::a00:1"]


@pytest.mark.parametrize("ip", SAMPLE)
def test_a_non_public_address_is_refused_as_a_server_url_and_nothing_connects(ip):
    seen, fake = _server()
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(ip)), patch.object(hc, "_send", fake):
        out = mcp_client.call_tool("demo.lookup", "{}")
    assert out == "MCP demo.lookup: refused (server URL not allowed)" and seen == []


def test_only_the_allow_list_opens_a_private_address_and_never_a_blocked_one(monkeypatch):
    seen, fake = _server()
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")), patch.object(hc, "_send", fake):
        assert "refused" in mcp_client.call_tool("demo.lookup", "{}")
        monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.5")
        assert mcp_client.call_tool("demo.lookup", "{}") == "MCP demo.lookup: ok\nfound it"
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "169.254.169.254")
    seen2, fake2 = _server()
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr("169.254.169.254")), patch.object(hc, "_send", fake2):
        assert "refused" in mcp_client.call_tool("demo.lookup", "{}") and seen2 == []


def test_an_http_server_url_is_refused(monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", "demo=http://mcp.example.com/mcp")
    out, seen = _run()
    assert out == "MCP demo.lookup: refused (server URL not allowed)" and seen == []


# ---- one time budget for the whole call ----

def test_the_three_requests_share_one_budget(monkeypatch):
    """A controllable clock for mcp_client only (the client keeps the real one): each fake answer takes 45 s of the 60 s budget."""
    from types import SimpleNamespace
    now = [0.0]
    monkeypatch.setattr(mcp_client, "time", SimpleNamespace(monotonic=lambda: now[0]))
    seen, fake = _server()

    def slow(dest, method, send, body, timeout, deadline, max_bytes, truncate=False):
        now[0] += 45.0
        return fake(dest, method, send, body, timeout, deadline, max_bytes)
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", slow):
        out = mcp_client.call_tool("demo.lookup", "{}")
    assert out == "MCP demo.lookup: failed (call time budget used up)"
    assert [x["payload"].get("method") for x in seen] == ["initialize", "notifications/initialized"]     # tools/call never starts: 90 s > 60 s


def test_each_request_gets_only_the_time_that_is_left(monkeypatch):
    real_before = hc.time.monotonic()
    out, seen = _run()
    assert out == "MCP demo.lookup: ok\nfound it"
    first = seen[0]["deadline"] - real_before
    assert 29.0 <= first <= 31.0                            # the single-request limit (30 s) while the call budget (60 s) is larger
    monkeypatch.setattr(mcp_client, "CALL_BUDGET", 10.0)
    real_before = hc.time.monotonic()
    out, seen = _run()
    assert 9.0 <= seen[0]["deadline"] - real_before <= 11.0     # the call budget is the smaller one now: the request gets only that


def test_the_purpose_names_the_server_cleaned():
    rows = []
    with patch.object(hc, "_store_increment", lambda *x: rows.append(x)), patch.dict(os.environ, {"MCP_SERVERS": "my-srv_1=https://mcp.example.com/m",
                                                                                                    "MCP_ALLOWED_TOOLS": "my-srv_1.lookup"}):
        with patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")):
            mcp_client.call_tool("my-srv_1.lookup", "{}")
    assert rows and all(r[0] == "mcp:my-srv_1" and r[3] == "owner" for r in rows)


# ---- the URL can only come from MCP_SERVERS ----

def test_the_old_address_check_is_gone():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert not hasattr(action_senders, "_is_public_https_url")
    for rel in ("core/action_senders.py", "core/mcp_client.py"):
        assert "is_global" not in open(os.path.join(root, rel), encoding="utf-8").read(), rel


def test_the_server_url_comes_only_from_the_owner_setting_and_the_model_text_only_becomes_json_arguments():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "core", "mcp_client.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    # 1. the only request call takes the url parameter of _rpc as its second argument
    calls = [n for n in ast.walk(fns["_rpc"]) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "request"]
    assert len(calls) == 1 and isinstance(calls[0].args[1], ast.Name) and calls[0].args[1].id == "url"
    assert "url" in [a.arg for a in fns["_rpc"].args.args]
    # 2. every call of _rpc passes the variable url first, and url is assigned exactly once, from servers()[server]
    rpcs = [n for n in ast.walk(fns["call_tool"]) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_rpc"]
    assert len(rpcs) == 3 and all(isinstance(c.args[0], ast.Name) and c.args[0].id == "url" for c in rpcs)
    assigns = [n for n in ast.walk(fns["call_tool"]) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "url" for t in n.targets)]
    assert len(assigns) == 1 and ast.unparse(assigns[0].value) == "servers()[server]"
    # 3. servers() reads nothing but the MCP_SERVERS setting
    env_reads = [n for n in ast.walk(fns["servers"]) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isupper()]
    assert [n.value for n in env_reads] == ["MCP_SERVERS"]
    # 4. the text the model supplies (content) is only stripped and parsed as JSON arguments, nothing else
    uses = [n for n in ast.walk(fns["call_tool"]) if isinstance(n, ast.Name) and n.id == "content"]
    assert len(uses) == 2          # (content or "").strip() and json.loads(content): nothing else reads the model text
    assert src.count("json.loads(content)") == 1
    # 5. nobody else in the repository's own code writes the setting
    for base in ("core", "channels", "scripts"):
        for d, _dirs, files in os.walk(os.path.join(root, base)):
            for f in files:
                if f.endswith(".py"):
                    text = open(os.path.join(d, f), encoding="utf-8").read()
                    assert 'environ["MCP_SERVERS"] =' not in text and "setdefault(\"MCP_SERVERS\"" not in text and "putenv" not in text, f


# ---- the edge of the shared budget (Boardy, after #1829) ----

def _budget_run(monkeypatch, per_request):
    """A controlled clock for mcp_client only; every fake answer takes `per_request` seconds of the 60 s budget. Returns (result, requests
    that reached the client, DNS lookups)."""
    from types import SimpleNamespace
    now = [0.0]
    monkeypatch.setattr(mcp_client, "time", SimpleNamespace(monotonic=lambda: now[0]))
    seen, fake = _server()
    lookups = []

    def slow(dest, method, send, body, timeout, deadline, max_bytes, truncate=False):
        now[0] += per_request
        return fake(dest, method, send, body, timeout, deadline, max_bytes)

    def dns(*a, **k):
        lookups.append(1)
        return _addr(PUBLIC_IP)
    with patch.object(hc.socket, "getaddrinfo", dns), patch.object(hc, "_send", slow):
        out = mcp_client.call_tool("demo.lookup", "{}")
    return out, seen, lookups


@pytest.mark.parametrize("per_request, started", [(45.0, 2), (30.0, 2), (29.6, 2), (59.5, 1), (60.0, 1)])
def test_a_third_or_second_request_with_less_than_the_minimum_left_never_opens_a_socket(monkeypatch, per_request, started):
    out, seen, lookups = _budget_run(monkeypatch, per_request)
    assert out == "MCP demo.lookup: failed (call time budget used up)"
    assert len(seen) == started and len(lookups) == started          # no request, and no DNS lookup either, after the budget ran out
    assert "tools/call" not in [x["payload"].get("method") for x in seen]


def test_exactly_the_minimum_left_is_enough_and_the_request_gets_that_much(monkeypatch):
    out, seen, lookups = _budget_run(monkeypatch, 29.5)           # after two requests 59.0 s are used: 1.0 s left
    assert out == "MCP demo.lookup: ok\nfound it" and len(seen) == 3
    real_now = hc.time.monotonic()
    assert seen[2]["deadline"] - real_now <= 1.5                  # the last request got only the second that was left, not 30 s


def test_the_budget_failure_has_its_own_class_and_text_distinct_from_a_timeout_and_a_refusal(monkeypatch):
    assert issubclass(mcp_client.CallBudgetExhausted, TimeoutError)
    out, _seen, _ = _budget_run(monkeypatch, 59.5)
    assert out not in ("MCP demo.lookup: failed; see server logs.", "MCP demo.lookup: refused (server URL not allowed)")
    assert "time budget" in out


# ---- the doubled lower-casing: each line pinned by its own test (Boardy, after #1829) ----

def test_the_real_client_returns_header_names_in_lower_case():
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(200)
            self.send_header("Mcp-Session-Id", "abc")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = hc.request("POST", "http://127.0.0.1:%d/" % srv.server_address[1], json={}, allow_http=True, purpose="t", trust="owner")
    finally:
        srv.shutdown()
        srv.server_close()
    assert r.headers["mcp-session-id"] == "abc" and "Mcp-Session-Id" not in r.headers and all(k == k.lower() for k in r.headers)


def test_the_session_id_is_found_even_if_the_client_ever_returned_mixed_case_names(monkeypatch):
    from types import SimpleNamespace
    sent = []

    def request(method, url, *, json=None, headers=None, **kw):
        sent.append(dict(headers))
        m = json.get("method")
        if m == "initialize":
            return SimpleNamespace(status=200, headers={"Mcp-Session-Id": "abc", "Content-Type": "application/json"}, body=__import__("json").dumps(INIT).encode())
        if m == "notifications/initialized":
            return SimpleNamespace(status=202, headers={}, body=b"")
        return SimpleNamespace(status=200, headers={"Content-Type": "application/json"}, body=__import__("json").dumps(CALL).encode())
    monkeypatch.setattr(mcp_client.http_client, "request", request)
    assert mcp_client.call_tool("demo.lookup", "{}") == "MCP demo.lookup: ok\nfound it"
    assert sent[1]["Mcp-Session-Id"] == "abc" and sent[2]["Mcp-Session-Id"] == "abc"


# ---- reason fidelity (Boardy, after #1865): the budget running out DURING a request is the budget ----

def _sleepy_send(exc, delay):
    import time as _t

    def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
        _t.sleep(delay)
        raise exc
    return send


def test_a_read_cut_short_by_the_shared_budget_is_reported_as_the_budget_not_a_slow_server(monkeypatch):
    monkeypatch.setattr(mcp_client, "CALL_BUDGET", 0.3)
    monkeypatch.setattr(mcp_client, "MIN_REQUEST_SECONDS", 0.05)
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", _sleepy_send(hc.Failed("timeout"), 0.35)):
        out = mcp_client.call_tool("demo.lookup", "{}")
    assert out == "MCP demo.lookup: failed (call time budget used up)"


def test_a_timeout_while_budget_remains_stays_a_failure_of_that_request(monkeypatch):
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", _sleepy_send(hc.Failed("timeout"), 0.0)):
        out = mcp_client.call_tool("demo.lookup", "{}")
    assert out == "MCP demo.lookup: failed; see server logs."


def test_the_request_is_told_the_call_deadline(monkeypatch):
    seen = []
    real = hc.request

    def spy(*a, **k):
        seen.append(k.get("budget_deadline"))
        return real(*a, **k)
    monkeypatch.setattr(mcp_client.http_client, "request", spy)
    out, _ = _run()
    assert out == "MCP demo.lookup: ok\nfound it" and len(seen) == 3 and len(set(seen)) == 1 and seen[0] is not None
