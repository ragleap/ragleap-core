"""
The Slack sender on the shared HTTP client (Step D3, first sender after the webhook). The REAL client runs with DNS and the connection faked. What
these pin: one POST to the configured hooks.slack.com URL with a JSON body of at most MAX_TEXT characters; https only; a private destination is
refused whatever HTTP_PRIVATE_POLICY says unless HTTP_PRIVATE_ALLOW lists it (enforce, as the sender was public-only before); cloud metadata and
link-local addresses are always refused; a redirect is not followed; a delivered message whose answer is longer than the cap still counts as sent
(truncate); the log never holds the URL path (it is a credential); and the one client call of send_slack states its trust level and the rest.
"""
import ast
import json
import logging
import pathlib

import pytest

from core import action_senders as a
from core import http_client as hc

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = "https://hooks.slack.com/" + "services/" + "unit-hook-path"


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.dns = [], [], dns or {}
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "path": dest.path, "method": method, "body": body, "timeout": timeout, "truncate": truncate, "max_bytes": max_bytes})
            r = self.script.pop(0) if self.script else (200, b"ok")
            if isinstance(r, Exception):
                raise r
            return r[0], {"content-type": "text/plain"}, r[1], PUBLIC
        monkeypatch.setattr(hc, "_send", send)


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    for k in ("HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", URL)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


@pytest.fixture
def net(monkeypatch):
    return Net(monkeypatch)


def test_one_post_with_a_json_text_body_to_the_configured_url(net):
    assert a.send_slack("label", "hello") is True
    assert len(net.sends) == 1
    s = net.sends[0]
    assert s["method"] == "POST" and s["host"] == "hooks.slack.com" and s["path"] == "/services/unit-hook-path"
    assert json.loads(s["body"]) == {"text": "hello"} and s["timeout"] == 15 and s["truncate"] is True
    assert s["max_bytes"] == a.WEBHOOK_MAX_RESPONSE


def test_the_text_is_cut_at_max_text(net):
    assert a.send_slack("x", "y" * (a.MAX_TEXT + 500)) is True
    assert len(json.loads(net.sends[0]["body"])["text"]) == a.MAX_TEXT


@pytest.mark.parametrize("bad", ["", "https://evil.example.org/x", "http://hooks.slack.com/x", "https://hooks.slack.com.evil.example.org/x"])
def test_only_an_https_hooks_slack_url_is_used_and_nothing_is_sent_otherwise(net, monkeypatch, bad):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", bad)
    assert a.send_slack("x", "hi") is False and net.sends == []


def test_a_private_destination_is_refused_whatever_the_policy_says_unless_it_is_listed(monkeypatch):
    net = Net(monkeypatch, {"hooks.slack.com": "10.0.0.9"})
    assert a.send_slack("x", "hi") is False and net.sends == []                  # enforce: refused even with the warn default
    monkeypatch.setenv("HTTP_PRIVATE_POLICY", "warn")
    assert a.send_slack("x", "hi") is False and net.sends == []
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.9")
    assert a.send_slack("x", "hi") is True and len(net.sends) == 1               # the owner's allow list opens it


@pytest.mark.parametrize("ip", ["169.254.169.254", "169.254.10.10"])
def test_cloud_metadata_and_link_local_are_always_refused(monkeypatch, ip):
    net = Net(monkeypatch, {"hooks.slack.com": ip})
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", ip)
    assert a.send_slack("x", "hi") is False and net.sends == []


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed_and_is_not_a_sent_message(net, status):
    net.script = [(status, b"")]
    assert a.send_slack("x", "hi") is False and len(net.sends) == 1


@pytest.mark.parametrize("status,ok", [(200, True), (204, True), (299, True), (400, False), (404, False), (500, False)])
def test_only_a_2xx_answer_counts_as_sent(net, status, ok):
    net.script = [(status, b"x")]
    assert a.send_slack("x", "hi") is ok and len(net.sends) == 1


def test_the_log_never_holds_the_url_path_on_any_failure(net, caplog):
    net.script = [(500, b"boom"), hc.Failed("timeout")]
    with caplog.at_level(logging.DEBUG):
        assert a.send_slack("x", "hi") is False
        assert a.send_slack("x", "hi") is False
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "unit-hook-path" not in text and "hooks.slack.com/" not in text
    assert any("Slack send failed" in r.getMessage() for r in caplog.records)


def test_the_one_client_call_of_send_slack_states_its_trust_level_and_the_rest():
    tree = ast.parse((ROOT / "core" / "action_senders.py").read_text(encoding="utf-8"))
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "send_slack"][0]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "request"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "http_client"]
    assert len(calls) == 1
    kws = {k.arg: k.value for k in calls[0].keywords}
    for name, want in (("trust", "owner"), ("purpose", "slack"), ("enforce", True), ("allow_http", False), ("truncate", True)):
        assert isinstance(kws[name], ast.Constant) and kws[name].value == want, name
    assert not any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "requests" for n in ast.walk(fn))
