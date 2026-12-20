"""
The HubSpot CRM update sender on the shared HTTP client (Step D3, after the webhook and Slack). The REAL client runs with DNS and the connection
faked. What these pin: one PATCH to the fixed HubSpot host and the record path, with a JSON body of exactly the allowlisted properties and the Bearer
header; the token appears nowhere else (not in the path, the body, the log); a private destination is refused whatever HTTP_PRIVATE_POLICY says unless
HTTP_PRIVATE_ALLOW lists it (enforce: the sender was public-only before); cloud metadata and link-local addresses are always refused; a redirect is
not followed; only a 2xx answer counts as updated; an unconfigured, malformed or non-allowlisted update sends nothing; and the one client call of
send_crm_update states its trust level and the rest.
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
TOK = "unit-crm-token-a"
ENV = {"HUBSPOT_ACCESS_TOKEN": TOK, "HUBSPOT_CRM_UPDATE_OBJECTS": "contacts,companies", "HUBSPOT_CRM_UPDATE_PROPERTIES": "firstname,lastname"}
CONTENT = "Object: contacts\nId: 715559271\nSet: firstname = Jane\nSet: lastname = Doe\n"


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.dns = [], [], dns or {}
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "path": dest.path, "method": method, "headers": {k.lower(): v for k, v in headers.items()},
                               "body": body, "timeout": timeout, "truncate": truncate, "max_bytes": max_bytes})
            r = self.script.pop(0) if self.script else (200, b"{}")
            if isinstance(r, Exception):
                raise r
            return r[0], {"content-type": "application/json"}, r[1], PUBLIC
        monkeypatch.setattr(hc, "_send", send)


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    for k in ("HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(k, raising=False)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


@pytest.fixture
def net(monkeypatch):
    return Net(monkeypatch)


def test_one_patch_with_the_properties_body_and_the_bearer_header(net):
    assert a.send_crm_update("ignored", CONTENT) is True
    assert len(net.sends) == 1
    s = net.sends[0]
    assert s["method"] == "PATCH" and s["host"] == "api.hubapi.com" and s["path"] == "/crm/v3/objects/contacts/715559271"
    assert json.loads(s["body"]) == {"properties": {"firstname": "Jane", "lastname": "Doe"}}
    assert s["headers"]["authorization"] == "Bearer " + TOK
    assert s["timeout"] == 15 and s["truncate"] is True and s["max_bytes"] == a.WEBHOOK_MAX_RESPONSE


def test_the_token_is_only_in_the_header(net):
    a.send_crm_update("ignored", CONTENT)
    s = net.sends[0]
    assert TOK not in s["path"] and TOK not in s["body"].decode("utf-8")


@pytest.mark.parametrize("env_drop", ["HUBSPOT_ACCESS_TOKEN", "HUBSPOT_CRM_UPDATE_OBJECTS", "HUBSPOT_CRM_UPDATE_PROPERTIES"])
def test_an_incomplete_configuration_sends_nothing(net, monkeypatch, env_drop):
    monkeypatch.setenv(env_drop, "")
    assert a.send_crm_update("x", CONTENT) is False and net.sends == []


@pytest.mark.parametrize("content", ["", "Object: contacts\nId: 1\n", "Object: contacts\nId: 12x\nSet: firstname = Jane\n",
                                     "Object: deals\nId: 1\nSet: firstname = Jane\n", "Object: contacts\nId: 1\nSet: hs_secret = Jane\n"])
def test_a_malformed_or_non_allowlisted_update_sends_nothing(net, content):
    assert a.send_crm_update("x", content) is False and net.sends == []


def test_a_private_destination_is_refused_whatever_the_policy_says_unless_it_is_listed(monkeypatch):
    net = Net(monkeypatch, {"api.hubapi.com": "10.0.0.9"})
    assert a.send_crm_update("x", CONTENT) is False and net.sends == []           # enforce: refused even with the warn default
    monkeypatch.setenv("HTTP_PRIVATE_POLICY", "warn")
    assert a.send_crm_update("x", CONTENT) is False and net.sends == []
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.9")
    assert a.send_crm_update("x", CONTENT) is True and len(net.sends) == 1


@pytest.mark.parametrize("ip", ["169.254.169.254", "169.254.10.10"])
def test_cloud_metadata_and_link_local_are_always_refused(monkeypatch, ip):
    net = Net(monkeypatch, {"api.hubapi.com": ip})
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", ip)
    assert a.send_crm_update("x", CONTENT) is False and net.sends == []


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed_and_is_not_an_update(net, status):
    net.script = [(status, b"")]
    assert a.send_crm_update("x", CONTENT) is False and len(net.sends) == 1


@pytest.mark.parametrize("status,ok", [(200, True), (204, True), (299, True), (400, False), (404, False), (429, False), (500, False)])
def test_only_a_2xx_answer_counts_as_updated(net, status, ok):
    net.script = [(status, b"{}")]
    assert a.send_crm_update("x", CONTENT) is ok and len(net.sends) == 1


def test_a_failure_logs_only_the_status_code_never_the_token_the_path_or_the_body(net, caplog):
    net.script = [(500, b"example-error-body"), hc.Failed("timeout")]
    with caplog.at_level(logging.DEBUG):
        assert a.send_crm_update("x", CONTENT) is False
        assert a.send_crm_update("x", CONTENT) is False
    text = " ".join(r.getMessage() for r in caplog.records)
    assert TOK not in text and "715559271" not in text and "example-error-body" not in text and "Jane" not in text
    assert "CRM update failed with status 500" in text and "CRM update request error - CRM update refused" in text


def test_the_one_client_call_of_send_crm_update_states_its_trust_level_and_the_rest():
    tree = ast.parse((ROOT / "core" / "action_senders.py").read_text(encoding="utf-8"))
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "send_crm_update"][0]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "request"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "http_client"]
    assert len(calls) == 1
    kws = {k.arg: k.value for k in calls[0].keywords}
    for name, want in (("trust", "owner"), ("purpose", "crm:hubspot"), ("enforce", True), ("allow_http", False), ("truncate", True)):
        assert isinstance(kws[name], ast.Constant) and kws[name].value == want, name
    assert isinstance(calls[0].args[0], ast.Constant) and calls[0].args[0].value == "PATCH"
    assert not any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "requests" for n in ast.walk(fn))
