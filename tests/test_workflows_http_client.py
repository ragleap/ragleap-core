"""
The n8n workflow call on the shared HTTP client (Step D1). The REAL client runs with DNS and the connection faked. What these pin: one POST per active
workflow with the unchanged JSON body and the 10 s limit; any 2xx counts as delivered, even with a long answer; a non-2xx, a redirect, a refusal or a
failure never raises into the chat and never stops the next workflow; blocked addresses are always refused and a private one follows the LAN policy
(warn by default, refused under HTTP_PRIVATE_POLICY=enforce, opened by HTTP_PRIVATE_ALLOW); the log carries the client's fixed reason, not the URL;
plain http is allowed (n8n often runs on the same network); the module imports no `requests` and makes one client call that states its trust level.
"""
import ast
import json
import logging
import pathlib
import re

import pytest

from core import http_client as hc
from core import workflows

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.dns = [], [], dns or {}
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "path": dest.path, "method": method, "headers": {k.lower(): v for k, v in headers.items()},
                               "body": body, "timeout": timeout, "max_bytes": max_bytes, "truncate": truncate})
            r = self.script.pop(0) if self.script else (200, b"{}")
            if isinstance(r, Exception):
                raise r
            return r[0], {"content-type": "application/json"}, r[1], PUBLIC
        monkeypatch.setattr(hc, "_send", send)


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    for k in ("HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


@pytest.fixture
def net(monkeypatch):
    return Net(monkeypatch)


def _flows(monkeypatch, *urls):
    monkeypatch.setattr(workflows, "list_workflows", lambda channel=None, active_only=False:
                        [{"name": "wf%d" % i, "webhook_url": u} for i, u in enumerate(urls)])


def test_one_post_per_workflow_with_the_unchanged_body_and_the_ten_second_limit(monkeypatch, net):
    _flows(monkeypatch, "https://n8n.example.com/webhook/abc", "https://hooks.example.org/x")
    out = workflows.call_n8n_workflows("telegram", "hello", ai_reply="hi there", context={"chat": "c1"})
    assert out == [{"workflow": "wf0", "status": "ok"}, {"workflow": "wf1", "status": "ok"}]
    assert [s["host"] for s in net.sends] == ["n8n.example.com", "hooks.example.org"] and all(s["method"] == "POST" for s in net.sends)
    assert json.loads(net.sends[0]["body"]) == {"channel": "telegram", "message": "hello", "ai_reply": "hi there", "context": {"chat": "c1"}}
    assert net.sends[0]["headers"]["content-type"].startswith("application/json") and net.sends[0]["timeout"] == 10
    assert net.sends[0]["path"] == "/webhook/abc"


def test_the_context_defaults_to_an_empty_object(monkeypatch, net):
    _flows(monkeypatch, "https://n8n.example.com/w")
    workflows.call_n8n_workflows("voice", "m")
    assert json.loads(net.sends[0]["body"]) == {"channel": "voice", "message": "m", "ai_reply": "", "context": {}}


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_any_2xx_counts_as_delivered(monkeypatch, net, status):
    _flows(monkeypatch, "https://n8n.example.com/w")
    net.script.append((status, b""))
    assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf0", "status": "ok"}]


def test_a_long_answer_is_cut_and_the_call_still_counts_as_delivered(monkeypatch, net):
    _flows(monkeypatch, "https://n8n.example.com/w")
    net.script.append((200, b"x" * 200000))
    assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf0", "status": "ok"}]
    assert net.sends[0]["max_bytes"] == 65536 and net.sends[0]["truncate"] is True


@pytest.mark.parametrize("status", [199, 400, 404, 500, 503])
def test_anything_else_is_not_delivered_and_is_logged_without_raising(monkeypatch, net, caplog, status):
    _flows(monkeypatch, "https://n8n.example.com/w")
    net.script.append((status, b""))
    with caplog.at_level(logging.WARNING):
        assert workflows.call_n8n_workflows("x", "m") == []
    assert len(net.sends) == 1 and ("returned %d" % status) in " ".join(r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed_and_the_log_says_so(monkeypatch, net, caplog, status):
    _flows(monkeypatch, "https://n8n.example.com/w")
    net.script.append((status, b""))
    with caplog.at_level(logging.WARNING):
        assert workflows.call_n8n_workflows("x", "m") == []
    assert len(net.sends) == 1 and "redirect, which is not followed" in " ".join(r.getMessage() for r in caplog.records)


def test_plain_http_is_allowed_because_n8n_often_runs_on_the_same_network(monkeypatch, net):
    _flows(monkeypatch, "http://n8n.example.com:5678/webhook/x")
    assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf0", "status": "ok"}]


@pytest.mark.parametrize("ip", ["169.254.169.254", "169.254.1.1"])
def test_cloud_metadata_and_link_local_addresses_are_always_refused(monkeypatch, caplog, ip):
    net = Net(monkeypatch, dns={"n8n.example.com": ip})
    _flows(monkeypatch, "https://n8n.example.com/w")
    with caplog.at_level(logging.WARNING):
        assert workflows.call_n8n_workflows("x", "m") == []
    assert net.sends == [] and re.search(r"example\.com", " ".join(r.getMessage() for r in caplog.records)) is None     # the log names the reason, not the URL


def test_a_private_address_follows_the_lan_policy(monkeypatch):
    net = Net(monkeypatch, dns={"n8n.local": "10.0.0.7"})
    _flows(monkeypatch, "http://n8n.local:5678/webhook/x")
    assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf0", "status": "ok"}] and len(net.sends) == 1      # warn is the default
    monkeypatch.setenv("HTTP_PRIVATE_POLICY", "enforce")
    assert workflows.call_n8n_workflows("x", "m") == [] and len(net.sends) == 1                                           # enforce: refused, nothing sent
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.7")
    assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf0", "status": "ok"}] and len(net.sends) == 2         # listed: allowed


def test_a_failure_of_one_workflow_does_not_stop_the_next_and_never_raises(monkeypatch, net, caplog):
    _flows(monkeypatch, "not a url", "https://n8n.example.com/ok")
    net.script.append((200, b"{}"))
    with caplog.at_level(logging.WARNING):
        assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf1", "status": "ok"}]
    net.script.append(hc.Failed("timeout"))
    net.script.append((200, b"{}"))
    _flows(monkeypatch, "https://a.example.com/x", "https://b.example.com/y")
    assert workflows.call_n8n_workflows("x", "m") == [{"workflow": "wf1", "status": "ok"}]


def test_a_broken_workflow_list_is_logged_and_returns_nothing(monkeypatch, caplog):
    def boom(**k):
        raise RuntimeError("db down")
    monkeypatch.setattr(workflows, "list_workflows", boom)
    with caplog.at_level(logging.ERROR):
        assert workflows.call_n8n_workflows("x", "m") == []


def test_the_module_makes_one_client_call_that_states_its_trust_level_and_imports_no_requests():
    src = (ROOT / "core" / "workflows.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "request"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "http_client"]
    assert len(calls) == 1
    kws = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(kws["trust"], ast.Constant) and kws["trust"].value == "owner"
    assert isinstance(kws["purpose"], ast.Constant) and kws["purpose"].value == "n8n_workflow"
    assert isinstance(kws["allow_http"], ast.Constant) and kws["allow_http"].value is True
    assert isinstance(kws["truncate"], ast.Constant) and kws["truncate"].value is True
    assert "enforce" not in kws, "the warn default of the LAN policy is intended here (see the callers table)"
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "requests" not in imported
