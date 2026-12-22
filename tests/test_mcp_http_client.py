"""
PR 2c: the MCP client goes through the shared HTTP client as trust "owner" with enforce=True. These tests use the REAL client with DNS and the
connection faked (no network): the address matrix, the allow list, the header handling, the shared time budget, the pin that the server
URL can only come from MCP_SERVERS, what each exit of call_tool says became of the tool call, the whole request, and the log lines.
"""
import ast
import json
import logging
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core import action_senders, autonomy, tenant
from core import http_client as hc
from core import mcp_client
from core.action_result import ActionResult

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


# ---- what became of the tool call: each exit of call_tool is a typed result ----

INITIALIZE, INITIALIZED, TOOLS_CALL = SEQUENCE = ["initialize", "notifications/initialized", "tools/call"]
MARK = "SERVER-CHOSEN"                                       # in every part of an answer that the server chooses
JSON_TYPE = {"content-type": "application/json", "x-note": MARK}
FAILED = "MCP demo.lookup: failed; see server logs."
BUDGET = "MCP demo.lookup: failed (call time budget used up)"
URL_REFUSED = "MCP demo.lookup: refused (server URL not allowed)"
REQUEST_REFUSED = "MCP demo.lookup: refused (request not allowed)"


def _answer(body, status=200, headers=JSON_TYPE):
    """One HTTP answer of the server; a body that is not bytes is sent as JSON."""
    return status, dict(headers), body if isinstance(body, bytes) else json.dumps(body).encode(), PUBLIC_IP


def _raises(error):
    """An answer that raises this error instead."""
    def answer(payload):
        raise error
    return answer


def _tool(*content, **result):
    """The answer to tools/call with these content parts (a string is a text part)."""
    parts = [{"type": "text", "text": c} if isinstance(c, str) else c for c in content]
    return _answer({"jsonrpc": "2.0", "id": 2, "result": {"content": parts, **result}})


SERVER = {INITIALIZE: _answer({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": MARK, "serverInfo": {"name": MARK}}},
                              headers={**JSON_TYPE, "mcp-session-id": MARK}),
          INITIALIZED: _answer(MARK.encode(), 202),
          TOOLS_CALL: _tool("found it")}


def _call(monkeypatch, responses=None, lookups=None, seconds=None, env=None, tenant_id="default", target="demo.lookup", content="{}"):
    """One call through the real client, on a clock that the caller and the client share. responses: the answer to a method; lookups: what the
    nth DNS lookup gives (an address or an error); seconds: how long the request of a method takes. Returns (result, requests seen)."""
    clock, asked = [1000.0], []
    for module in (mcp_client, hc):
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    seen, fake = _server({**SERVER, **(responses or {})})

    def send(dest, method, headers, body, *rest):
        clock[0] += (seconds or {}).get(json.loads(body)["method"], 0.0)
        return fake(dest, method, headers, body, *rest)

    def resolve(host, port):
        asked.append(host)
        found = (lookups or {}).get(len(asked), PUBLIC_IP)
        if isinstance(found, Exception):
            raise found
        return _addr(found)
    with patch.object(hc, "_resolve", resolve), patch.object(hc, "_send", send), tenant.use_tenant(tenant_id):
        return mcp_client.call_tool(target, content), seen


# failures of one request, at any of the three
HTTP_FAILURES = [
    ("HTTP 500", _answer(MARK.encode(), 500)),
    ("a redirect", _answer(MARK.encode(), 302, {"location": "https://%s.example.com/" % MARK})),
    ("a timeout", _raises(hc.Failed("timeout"))),
    ("a protocol error", _raises(hc.Failed("protocol"))),
    ("an answer that is too large", _raises(hc.Failed("too_large"))),
    ("another error", _raises(RuntimeError(MARK))),
]
# answers to a request that expects a JSON-RPC response
BAD_ANSWERS = [
    ("an answer that is not JSON", _answer(MARK.encode())),
    ("a JSON-RPC error", _answer({"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": MARK}})),
    ("a JSON list", _answer([MARK])),
    ("an empty JSON object", _answer({})),
    ("an event stream without a response", _answer(b"data: " + MARK.encode() + b"\n\n", headers={"content-type": "text/event-stream"})),
]
NO_RESULT = [("missing", {}), ("null", {"result": None}), ("a list", {"result": [MARK]}), ("an empty list", {"result": []}),
             ("a string", {"result": MARK}), ("an empty string", {"result": ""}), ("a number", {"result": 0}), ("false", {"result": False})]

# name, how the call goes, effect, reason, text, how many of the three requests reached the connection
OUTCOMES = [
    ("not for this tenant", {"tenant_id": "acme"}, "not_run", "not_for_tenant", "MCP demo.lookup: refused (not available for this tenant yet)", 0),
    ("not on the allow list", {"target": "demo.other"}, "not_run", "refused_target", "MCP demo.other: refused (not allowlisted)", 0),
    ("arguments are not an object", {"content": "[1]"}, "not_run", "refused_input",
     "MCP demo.lookup: refused (arguments must be a JSON object)", 0),
    ("arguments are not JSON", {"content": "{not json"}, "not_run", "refused_input", FAILED, 0),
    ("arguments are nested too deep", {"content": "[" * 200000}, "not_run", "refused_input", FAILED, 0),
    # the client refuses the request; a header is only refused at the first two, because the third has the headers of the second
    ("the token cannot be a header", {"env": {"MCP_TOKEN_DEMO": "a\nb"}}, "not_run", "refused_target", REQUEST_REFUSED, 0),
    ("the session id cannot be a header", {"responses": {INITIALIZE: _answer(INIT, headers={**JSON_TYPE, "mcp-session-id": MARK + "\r\n x"})}},
     "not_run", "refused_target", REQUEST_REFUSED, 1),
    ("the answer to tools/call has no isError", {}, "done", None, "MCP demo.lookup: ok\nfound it", 3),
    ("isError is false", {"responses": {TOOLS_CALL: _tool("found it", isError=False)}}, "done", None, "MCP demo.lookup: ok\nfound it", 3),
    ("a text that ends in failed", {"responses": {TOOLS_CALL: _tool("nightly build: failed")}}, "done", None,
     "MCP demo.lookup: ok\nnightly build: failed", 3),
    ("a text that starts with ERROR", {"responses": {TOOLS_CALL: _tool("ERROR 7 was fixed")}}, "done", None,
     "MCP demo.lookup: ok\nERROR 7 was fixed", 3),
    ("the result is an empty object", {"responses": {TOOLS_CALL: _answer({"jsonrpc": "2.0", "id": 2, "result": {}})}}, "done", None,
     "MCP demo.lookup: ok\n", 3),
    ("the error member is null", {"responses": {TOOLS_CALL: _answer({**CALL, "error": None})}}, "done", None, "MCP demo.lookup: ok\nfound it", 3),
    ("isError is true", {"responses": {TOOLS_CALL: _tool("no such invoice", isError=True)}}, "unknown", "outcome_unknown",
     "MCP demo.lookup: error\nno such invoice", 3),
    ("the content cannot be read", {"responses": {TOOLS_CALL: _tool({"type": "text", "text": 7})}}, "unknown", "outcome_unknown", FAILED, 3),
    ("initialize: the result is a list", {"responses": {INITIALIZE: _answer({"jsonrpc": "2.0", "id": 1, "result": [MARK]})}},
     "not_run", "handshake_failed", FAILED, 1),
]
OUTCOMES += [(f"tools/call: the result is {name}", {"responses": {TOOLS_CALL: _answer({"jsonrpc": "2.0", "id": 2, **fields})}},
              "unknown", "outcome_unknown", FAILED, 3) for name, fields in NO_RESULT]
for _n, _method in enumerate(SEQUENCE, 1):
    _sent = _method == TOOLS_CALL                            # a failure of the third request can follow the tool call
    OUTCOMES += [
        (f"{_method}: the address is refused", {"lookups": {_n: "10.0.0.5"}}, "not_run", "refused_target", URL_REFUSED, _n - 1),
        (f"{_method}: no name lookup", {"lookups": {_n: OSError("down")}}, "not_run", "host_unreachable", FAILED, _n - 1),
        (f"{_method}: no connection", {"responses": {_method: _raises(hc.Failed("connect"))}}, "not_run", "host_unreachable", FAILED, _n),
        (f"{_method}: TLS failed", {"responses": {_method: _raises(hc.Failed("tls"))}}, "not_run", "host_unreachable", FAILED, _n),
        (f"{_method}: the budget runs out during it", {"seconds": {_method: 60.0}, "responses": {_method: _raises(hc.Failed("timeout"))}},
         "unknown" if _sent else "not_run", "timed_out", BUDGET, _n),
    ]
    if _n > 1:                                               # the first request always has the whole budget
        OUTCOMES.append((f"{_method}: the budget is used up before it", {"seconds": {SEQUENCE[_n - 2]: 59.5}},
                         "not_run", "timed_out", BUDGET, _n - 1))
    OUTCOMES += [(f"{_method}: {name}", {"responses": {_method: answer}}, "unknown" if _sent else "not_run",
                  "outcome_unknown" if _sent else "handshake_failed", FAILED, _n)
                 for name, answer in HTTP_FAILURES + (BAD_ANSWERS if _method != INITIALIZED else [])]


@pytest.mark.parametrize("name,case,effect,reason,text,requests", OUTCOMES, ids=[o[0] for o in OUTCOMES])
def test_each_exit_says_what_became_of_the_tool_call(monkeypatch, name, case, effect, reason, text, requests):
    r, seen = _call(monkeypatch, **case)
    assert isinstance(r, ActionResult), r
    assert (r.effect, r.failure, str(r)) == (effect, reason, text)
    assert autonomy.result_failed(r) == reason
    assert [s["payload"]["method"] for s in seen] == SEQUENCE[:requests]
    if effect == "not_run":
        assert MARK not in r                                 # the run is not tainted then, so nothing the server chose may be in the text


@pytest.mark.parametrize("code", ["timeout", "budget", "too_large", "protocol", "redirect_not_followed"])
def test_a_failure_that_can_follow_a_written_request_is_not_in_the_never_written_list(code):
    # _rpc turns the budget into its own exception first, so the result alone would not show a wrong entry in this list
    assert code in hc.REASONS and code not in mcp_client._NEVER_WRITTEN


def test_a_budget_too_small_for_the_first_request_sends_nothing(monkeypatch):
    monkeypatch.setattr(mcp_client, "CALL_BUDGET", 0.5)
    r, seen = _call(monkeypatch)
    assert isinstance(r, ActionResult), r
    assert (r.effect, r.failure, str(r), seen) == ("not_run", "timed_out", BUDGET, [])


@pytest.mark.parametrize("status,effect", [(199, "unknown"), (200, "done"), (299, "done"), (300, "unknown")])
def test_only_a_2xx_answer_to_the_tool_call_counts(monkeypatch, status, effect):
    r, _seen = _call(monkeypatch, {TOOLS_CALL: _answer(CALL, status)})
    assert isinstance(r, ActionResult), r
    assert (r.effect, str(r)) == (effect, "MCP demo.lookup: ok\nfound it" if effect == "done" else FAILED)


@pytest.mark.parametrize("is_error,effect", [(False, "done"), (True, "unknown")])
def test_a_long_result_is_cut_at_the_cap_and_keeps_its_type(monkeypatch, is_error, effect):
    head = "MCP demo.lookup: %s\n" % ("error" if is_error else "ok")
    fits = "x" * (mcp_client.MAX_RESULT_CHARS - len(head) - 1) + "y"
    for text in (fits, fits + "z"):
        r, _seen = _call(monkeypatch, {TOOLS_CALL: _tool(text, isError=is_error)})
        assert isinstance(r, ActionResult), r[:40]
        assert (r.effect, str(r)) == (effect, head + fits) and len(r) == 2000


# ---- the whole request, and how the answer is read ----

def _requests(monkeypatch, **case):
    """The positional and keyword arguments of each request that call_tool makes of the client."""
    made, real = [], hc.request

    def spy(*args, **kwargs):
        made.append((args, {**kwargs, "headers": dict(kwargs["headers"])}))       # a copy: call_tool adds to its headers later
        return real(*args, **kwargs)
    monkeypatch.setattr(mcp_client.http_client, "request", spy)
    try:
        r, _seen = _call(monkeypatch, **case)
    finally:
        monkeypatch.setattr(mcp_client.http_client, "request", real)
    return r, made


def test_the_three_requests_are_exactly_these(monkeypatch):
    r, made = _requests(monkeypatch, content='{"q": "invoice 7"}', seconds={INITIALIZE: 20.0, INITIALIZED: 20.0})
    assert r == "MCP demo.lookup: ok\nfound it"
    first = {"Accept": "application/json, text/event-stream", "Authorization": "Bearer s3cret-token"}
    later = {**first, "Mcp-Session-Id": MARK, "MCP-Protocol-Version": MARK}
    payloads = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ragleap-core", "version": "0.1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "lookup", "arguments": {"q": "invoice 7"}}}]
    assert made == [(("POST", "https://mcp.example.com/mcp"), {
        "json": payload, "headers": headers, "timeout": 20, "total_timeout": total, "max_bytes": 262144, "allow_http": False,
        "purpose": "mcp:demo", "trust": "owner", "enforce": True, "budget_deadline": 1060.0})
        for payload, headers, total in zip(payloads, (first, later, later), (30, 30, 20.0))]


@pytest.mark.parametrize("result", [{}, {"result": None}, {"result": {}}, {"result": {"protocolVersion": ""}}])
def test_a_server_that_names_no_session_and_no_version_gets_our_version_and_no_session(monkeypatch, result):
    monkeypatch.delenv("MCP_TOKEN_DEMO")
    r, made = _requests(monkeypatch, responses={INITIALIZE: _answer({"jsonrpc": "2.0", "id": 1, **result})})
    assert r == "MCP demo.lookup: ok\nfound it"
    accept = {"Accept": "application/json, text/event-stream"}
    assert [kw["headers"] for _args, kw in made] == [accept] + [{**accept, "MCP-Protocol-Version": "2025-06-18"}] * 2


def test_a_server_gets_its_own_url_and_its_own_token(monkeypatch):
    env = {"MCP_SERVERS": "demo=https://mcp.example.com/mcp,other=https://other.example.com/rpc", "MCP_ALLOWED_TOOLS": "demo.lookup,other.lookup",
           "MCP_TOKEN_OTHER": "other-token"}
    _r, made = _requests(monkeypatch, env=env, target="other.lookup")
    assert [(args[1], kw["headers"]["Authorization"]) for args, kw in made] == [("https://other.example.com/rpc", "Bearer other-token")] * 3


@pytest.mark.parametrize("server,purpose", [("A b_c-1", "mcp:Ab_c-1"), ("s" * 41, "mcp:" + "s" * 40), ("\u00e9", "mcp:server")])
def test_the_purpose_is_the_cleaned_server_name_or_a_fixed_word(monkeypatch, server, purpose):
    env = {"MCP_SERVERS": server + "=https://mcp.example.com/m", "MCP_ALLOWED_TOOLS": server + ".lookup"}
    _r, made = _requests(monkeypatch, env=env, target=server + ".lookup")
    assert [kw["purpose"] for _args, kw in made] == [purpose] * 3


@pytest.mark.parametrize("target,content,name,arguments", [
    ("  demo.a.b ", ' {"n": 1} ', "a.b", {"n": 1}), ("demo.lookup", "", "lookup", {}), ("demo.lookup", " \n", "lookup", {}),
    ("demo.lookup", None, "lookup", {})])
def test_the_target_and_the_arguments_are_trimmed_and_may_be_empty(monkeypatch, target, content, name, arguments):
    _r, seen = _call(monkeypatch, env={"MCP_ALLOWED_TOOLS": "demo.lookup,demo.a.b"}, target=target, content=content)
    assert seen[2]["payload"]["params"] == {"name": name, "arguments": arguments}


def test_no_target_is_refused_as_not_allowlisted(monkeypatch):
    r, seen = _call(monkeypatch, target=None)
    assert (r, seen) == ("MCP : refused (not allowlisted)", [])


@pytest.mark.parametrize("content,shown", [
    (["not a part", {"type": "image", "text": "an image"}, {"text": "no type"}, {"type": "text"}, {"type": "text", "text": "a"},
      {"type": "text", "text": "b"}], "\na\nb"),
    ([], ""), (None, "")])
def test_only_the_text_parts_are_shown(monkeypatch, content, shown):
    r, _seen = _call(monkeypatch, {TOOLS_CALL: _answer({"jsonrpc": "2.0", "id": 2, "result": {"content": content}})})
    assert r == "MCP demo.lookup: ok\n" + shown


def test_an_event_stream_is_read_up_to_the_first_response_with_the_id_of_the_request(monkeypatch):
    other = json.dumps({**CALL, "result": {"content": [{"type": "text", "text": "not this one"}]}})
    lines = ["event: message", "note:" + other, "data: {broken", "data: [2]",
             "data: " + other.replace('"id": 2', '"id": 1') + "\r"          # a lone CR also ends a line
             "data:" + json.dumps(CALL) + "\u00a0", "data: " + other]      # no space is needed after the colon, and a stray blank is trimmed
    r, _seen = _call(monkeypatch, {TOOLS_CALL: _answer("\n".join(lines).encode(), headers={"content-type": "text/event-stream"})})
    assert r == "MCP demo.lookup: ok\nfound it"


def test_the_handshake_may_be_answered_as_an_event_stream(monkeypatch):
    stream = b"data: " + json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-03-26"}}).encode()
    r, seen = _call(monkeypatch, {INITIALIZE: _answer(stream, headers={"content-type": "text/event-stream"})})
    assert r == "MCP demo.lookup: ok\nfound it" and seen[2]["headers"]["MCP-Protocol-Version"] == "2025-03-26"


def test_bytes_that_are_not_utf8_and_a_missing_content_type_do_not_lose_the_answer(monkeypatch):
    body = json.dumps(CALL).encode().replace(b"found it", b"found \xff")
    r, _seen = _call(monkeypatch, {TOOLS_CALL: _answer(body, headers={})})
    assert r == "MCP demo.lookup: ok\nfound \ufffd"


def test_a_request_outside_a_call_has_no_budget_and_the_general_purpose(monkeypatch):
    made = []

    def request(*args, **kwargs):
        made.append((kwargs["total_timeout"], kwargs["budget_deadline"], kwargs["purpose"]))
        return SimpleNamespace(status=202, headers={"x-a": "b"}, body=b"not read")
    monkeypatch.setattr(mcp_client.http_client, "request", request)
    assert mcp_client._rpc("https://mcp.example.com/mcp", {}, {}) == (None, {"x-a": "b"}) and made == [(30, None, "mcp")]

    def out_of_budget(*args, **kwargs):
        raise hc.Failed("budget")
    monkeypatch.setattr(mcp_client.http_client, "request", out_of_budget)
    with pytest.raises(mcp_client.CallBudgetExhausted) as e:
        mcp_client._rpc("https://mcp.example.com/mcp", {}, {})
    assert (str(e.value), e.value.numbers) == ("the call used up its time budget", "spent 0.00 s of 60 s; ")
    assert e.value.__suppress_context__                      # the client's own error is not shown a second time in a traceback
    with pytest.raises(mcp_client.CallBudgetExhausted) as e:
        mcp_client._rpc("https://mcp.example.com/mcp", {}, {}, deadline=0.0)
    assert str(e.value) == "the call used up its time budget"


# ---- the log lines ----

@pytest.mark.parametrize("case,line", [
    ({"tenant_id": "acme"}, "MCP call demo.lookup refused: not available for this tenant yet"),
    ({"target": "demo.other"}, "MCP target 'demo.other' is not in MCP_ALLOWED_TOOLS - refused"),
    ({"lookups": {1: "10.0.0.5"}}, "MCP call demo.lookup refused by the HTTP client (private_refused)"),
    ({"seconds": {INITIALIZE: 59.5}}, "MCP call demo.lookup: the call time budget (60s) was used up "
                                      "(spent 59.50 s of 60 s; 0.50 s left, the next request needs 1.0 s)"),
    ({"seconds": {INITIALIZE: 61.0}}, "MCP call demo.lookup: the call time budget (60s) was used up "
                                      "(spent 61.00 s of 60 s; 0.00 s left, the next request needs 1.0 s)"),
    ({"seconds": {TOOLS_CALL: 60.5}, "responses": {TOOLS_CALL: _raises(hc.Failed("timeout"))}},
     "MCP call demo.lookup: the call time budget (60s) was used up (spent 60.50 s of 60 s; over the budget by 0.50 s; this request ran 60.50 s)"),
    ({"content": "{"}, "MCP call demo.lookup failed: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"),
    ({"responses": {INITIALIZE: _answer(b"", 503)}}, "MCP call demo.lookup failed: HTTP 503"),
    ({"responses": {TOOLS_CALL: _raises(hc.Failed("tls"))}}, "MCP call demo.lookup failed: the secure connection could not be set up or verified"),
    ({"seconds": {TOOLS_CALL: 20.0}, "responses": {TOOLS_CALL: _raises(hc.Failed("timeout"))}},
     "MCP call demo.lookup failed: the destination was too slow (budget left 40.00 s; this request ran 20.00 s)"),
    ({"responses": {TOOLS_CALL: _answer([1])}}, "MCP call demo.lookup failed: no JSON-RPC response"),
    ({"responses": {TOOLS_CALL: _answer({"id": 2, "result": [1]})}}, "MCP call demo.lookup failed: no result object"),
    ({"responses": {TOOLS_CALL: _answer({"id": 2, "error": "e" * 201})}}, "MCP call demo.lookup failed: server error: " + "e" * 200),
], ids=["tenant", "allow list", "refused", "budget before a request", "budget overrun before a request", "budget during a request",
        "arguments", "status", "client failure", "timeout with budget left", "no response", "no result", "JSON-RPC error"])
def test_a_call_that_did_not_work_writes_one_log_line_with_the_target_and_the_cause(monkeypatch, caplog, case, line):
    caplog.set_level(logging.DEBUG)
    _call(monkeypatch, **case)
    assert [(r.levelname, r.getMessage()) for r in caplog.records if r.name == mcp_client.logger.name] == [("ERROR", line)]
    assert "s3cret-token" not in caplog.text
