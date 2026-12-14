"""
Step A (Boardy): a timeout or budget failure carries NUMBERS ONLY in its detail, so a slow chain cannot hide behind a one-off value.
What these pin: the numbers appear and are numeric only; the fixed REASONS text (what an operator is shown) is unchanged; a request without a
shared budget has no detail; no Failed/Refused in the client is built with a detail that is not a %.2f-seconds format; the MCP and page_fetch
LOG lines carry what was spent so far; their RESULT texts stay as they were. Real clock and a real local server for the client part.
"""
import ast
import http.server
import logging
import re
import threading
import time
from unittest.mock import patch

import pytest

from core import http_client as hc
from core import mcp_client
from core import page_fetch as pf


class _Slow(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_GET(self):
        time.sleep(1.0)
        try:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        except OSError:
            pass


@pytest.fixture
def slow():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


def _get(srv, **kw):
    return hc.request("GET", "http://127.0.0.1:%d/" % srv.server_address[1], allow_http=True, purpose="t", trust="owner",
                      timeout=0.3, total_timeout=0.3, **kw)


LEFT = re.compile(r"^budget left \d+\.\d\d s; this request ran \d+\.\d\d s$")
OVER = re.compile(r"^over the budget by \d+\.\d\d s; this request ran \d+\.\d\d s$")


def test_a_timeout_with_budget_left_carries_the_numbers_and_the_fixed_text_is_unchanged(slow):
    with pytest.raises(hc.Failed) as e:
        _get(slow, budget_deadline=time.monotonic() + 30)
    assert e.value.code == "timeout" and LEFT.match(e.value.detail)
    assert e.value.reason == hc.REASONS["timeout"] and str(e.value) == "%s (%s)" % (hc.REASONS["timeout"], e.value.detail)
    left = float(re.search(r"left (\d+\.\d\d)", e.value.detail).group(1))
    assert 28.0 < left < 30.0                                   # a real number from the real clock, not a constant
    ran = float(re.search(r"ran (\d+\.\d\d)", e.value.detail).group(1))
    assert 0.25 <= ran < 0.9                                    # the request really ran about total_timeout (0.3 s), not since some other start


def test_the_budget_running_out_carries_the_numbers_and_the_fixed_text_is_unchanged(slow):
    with pytest.raises(hc.Failed) as e:
        _get(slow, budget_deadline=time.monotonic() + 0.3)
    assert e.value.code == "budget" and OVER.match(e.value.detail)
    assert e.value.reason == hc.REASONS["budget"] and str(e.value).startswith(hc.REASONS["budget"] + " (over the budget by ")
    ran = float(re.search(r"ran (\d+\.\d\d)", e.value.detail).group(1))
    assert 0.25 <= ran < 0.9


def test_without_a_shared_budget_there_is_no_detail(slow):
    with pytest.raises(hc.Failed) as e:
        _get(slow)
    assert e.value.code == "timeout" and e.value.detail is None and str(e.value) == hc.REASONS["timeout"]


def test_an_error_without_detail_reads_exactly_as_before():
    for code in ("timeout", "budget", "private_refused"):
        assert str(hc.Failed(code)) == hc.REASONS[code] and hc.Failed(code).detail is None


def test_no_error_in_the_client_gets_a_detail_that_is_not_seconds_only():
    """Source pin: a second argument to Failed/Refused must be a constant format with only %.2f s placeholders, so library or server text
    can never be put into a detail (the detail reaches str(error) and so the logs)."""
    tree = ast.parse(open(hc.__file__).read())
    seen = 0
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("Failed", "Refused") and len(n.args) >= 2:
            seen += 1
            d = n.args[1]
            assert isinstance(d, ast.BinOp) and isinstance(d.op, ast.Mod) and isinstance(d.left, ast.Constant), ast.dump(d)
            assert "%" not in d.left.value.replace("%.2f", ""), d.left.value
            assert all(isinstance(x, (ast.Call, ast.BinOp, ast.Name, ast.Constant)) for x in (d.right.elts if isinstance(d.right, ast.Tuple) else [d.right]))
    assert seen == 2                                            # exactly the two timeout/budget sites; a third is a conscious change


def test_the_slack_is_written_as_a_policy_choice_not_a_measurement():
    src = open(hc.__file__).read()
    assert "POLICY CHOICE, not a measurement" in src
    assert hc.BUDGET_SLACK == 0.05


# ---- the log lines of the two callers ----

def _addr(ip):
    return [(2, 1, 6, "", (ip, 443))]


def test_the_mcp_log_line_carries_what_was_spent_and_the_result_text_is_unchanged(monkeypatch, caplog):
    monkeypatch.setenv("MCP_SERVERS", "demo=https://mcp.example.com/mcp")
    monkeypatch.setenv("MCP_ALLOWED_TOOLS", "demo.lookup")
    monkeypatch.setattr(mcp_client, "CALL_BUDGET", 0.3)
    monkeypatch.setattr(mcp_client, "MIN_REQUEST_SECONDS", 0.05)

    def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
        time.sleep(0.35)
        raise hc.Failed("timeout")
    with caplog.at_level(logging.ERROR), patch.object(hc.socket, "getaddrinfo", return_value=_addr("93.184.216.34")), patch.object(hc, "_send", send):
        out = mcp_client.call_tool("demo.lookup", "{}")
    assert out == "MCP demo.lookup: failed (call time budget used up)"
    line = [r.getMessage() for r in caplog.records if "time budget" in r.getMessage()][0]
    m = re.search(r"spent (\d+\.\d\d) s of 0\.3 s; over the budget by \d+\.\d\d s; this request ran \d+\.\d\d s", line)
    assert m and float(m.group(1)) >= 0.3


def test_the_numbers_of_a_request_that_never_started_are_the_real_ones(monkeypatch):
    monkeypatch.setattr(mcp_client, "CALL_BUDGET", 2.0)
    with pytest.raises(mcp_client.CallBudgetExhausted) as e:
        mcp_client._rpc("https://mcp.example.com/mcp", {}, {"jsonrpc": "2.0"}, None, "mcp:demo", time.monotonic() + 0.4)
    m = re.match(r"spent (\d+\.\d\d) s of 2\.0 s; (\d+\.\d\d) s left, the next request needs 1\.0 s$", e.value.numbers)
    assert m and 1.5 <= float(m.group(1)) <= 1.7 and 0.3 <= float(m.group(2)) <= 0.45


def test_the_mcp_log_line_for_a_request_that_never_started_says_what_was_left(monkeypatch, caplog):
    monkeypatch.setenv("MCP_SERVERS", "demo=https://mcp.example.com/mcp")
    monkeypatch.setenv("MCP_ALLOWED_TOOLS", "demo.lookup")
    monkeypatch.setattr(mcp_client, "CALL_BUDGET", 0.0)
    with caplog.at_level(logging.ERROR):
        out = mcp_client.call_tool("demo.lookup", "{}")
    assert out == "MCP demo.lookup: failed (call time budget used up)"
    line = [r.getMessage() for r in caplog.records if "time budget" in r.getMessage()][0]
    assert re.search(r"spent \d+\.\d\d s of 0\.0 s; 0\.00 s left, the next request needs 1\.0 s", line)


def _pf_env(monkeypatch):
    monkeypatch.setenv("BROWSER_FETCH_ENABLED", "true")
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "docs.example.com")
    for k in ("HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "BROWSER_MAX_REDIRECTS", "BROWSER_FETCH_SECONDS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(hc.socket, "getaddrinfo", lambda *a, **k: _addr("93.184.216.34"))


def test_the_page_fetch_log_line_carries_hop_spent_and_the_client_numbers(monkeypatch, caplog):
    _pf_env(monkeypatch)
    monkeypatch.setattr(pf, "_total_seconds", lambda: 0.3)
    monkeypatch.setattr(pf, "MIN_HOP_SECONDS", 0.05)

    def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
        time.sleep(0.35)
        raise hc.Failed("timeout")
    monkeypatch.setattr(hc, "_send", send)
    with caplog.at_level(logging.WARNING):
        out = pf.fetch_page("https://docs.example.com/x")
    assert out == "Page fetch: refused (time budget used up)"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Page fetch hop")][0]
    assert re.match(r"Page fetch hop 1: budget \(spent \d+\.\d\d s of 0 s; over the budget by \d+\.\d\d s; this request ran \d+\.\d\d s\)$", line)


def test_the_page_fetch_log_line_for_a_slow_response_with_budget_left(monkeypatch, caplog):
    _pf_env(monkeypatch)

    def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
        raise hc.Failed("timeout")
    monkeypatch.setattr(hc, "_send", send)
    with caplog.at_level(logging.WARNING):
        out = pf.fetch_page("https://docs.example.com/x")
    assert out == "Page fetch: refused (response too slow)"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Page fetch hop")][0]
    assert re.match(r"Page fetch hop 1: timeout \(spent \d+\.\d\d s of 30 s; budget left \d+\.\d\d s; this request ran \d+\.\d\d s\)$", line)


def test_the_page_fetch_log_line_for_a_hop_that_never_started(monkeypatch, caplog):
    _pf_env(monkeypatch)
    monkeypatch.setattr(pf, "_total_seconds", lambda: 0.5)
    monkeypatch.setattr(pf, "MIN_HOP_SECONDS", 1.0)
    with caplog.at_level(logging.WARNING):
        out = pf.fetch_page("https://docs.example.com/x")
    assert out == "Page fetch: refused (time budget used up)"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Page fetch hop")][0]
    assert re.match(r"Page fetch hop 1: budget \(spent \d+\.\d\d s of 0 s; \d+\.\d\d s left, a hop needs 1\.0 s\)$", line)
