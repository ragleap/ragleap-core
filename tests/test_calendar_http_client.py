"""
The Google Calendar sender on the shared HTTP client (Step D3, the last HTTP sender). The REAL client runs with DNS and the connection faked. Two
client calls are pinned: the OAuth token exchange (form-encoded POST to the fixed Google token address) and events.insert (JSON POST with the Bearer
header). What these pin: the credentials only travel in the token form body and the access token only in the insert header; a failed, malformed or
oversized token answer sends no insert; a private destination is refused whatever HTTP_PRIVATE_POLICY says unless HTTP_PRIVATE_ALLOW lists it
(enforce, as both calls were public-only before); cloud metadata and link-local are always refused; redirects are not followed; only a 2xx insert
counts as scheduled; an incomplete configuration, a malformed event or a non-allowlisted attendee sends nothing; the log never holds a credential, the
token, the calendar id or a body; and the two client calls state their trust level and the rest.
"""
import ast
import json
import logging
import pathlib
from urllib.parse import parse_qsl

import pytest

from core import action_senders as a
from core import http_client as hc
from tests.test_action_senders import ACCESS_TOKEN, CAL_CONTENT, CAL_ENV

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN_ANSWER = (200, json.dumps({"access_token": ACCESS_TOKEN}).encode())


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
    for k, v in CAL_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


@pytest.fixture
def net(monkeypatch):
    n = Net(monkeypatch)
    n.script = [TOKEN_ANSWER, (200, b"{}")]
    return n


def test_token_exchange_then_one_insert_with_the_right_requests(net):
    assert a.send_calendar_event("ignored", CAL_CONTENT) is True
    assert len(net.sends) == 2
    tok, ins = net.sends
    assert tok["method"] == "POST" and tok["host"] == "oauth2.googleapis.com" and tok["path"] == "/token"
    assert tok["headers"]["content-type"] == "application/x-www-form-urlencoded"
    form = dict(parse_qsl(tok["body"].decode("utf-8")))
    assert form == {"client_id": CAL_ENV["GOOGLE_CALENDAR_CLIENT_ID"], "client_secret": CAL_ENV["GOOGLE_CALENDAR_CLIENT_SECRET"],
                    "refresh_token": CAL_ENV["GOOGLE_CALENDAR_REFRESH_TOKEN"], "grant_type": "refresh_token"}
    assert tok["max_bytes"] == a.GOOGLE_TOKEN_MAX_RESPONSE and tok["truncate"] is False and tok["timeout"] == 15
    assert ins["method"] == "POST" and ins["host"] == "www.googleapis.com"
    assert ins["path"] == "/calendar/v3/calendars/owner-cal%40example.com/events?sendUpdates=all"
    assert ins["headers"]["authorization"] == "Bearer " + ACCESS_TOKEN
    body = json.loads(ins["body"])
    assert body["summary"] == "Quarterly review" and [x["email"] for x in body["attendees"]] == ["boss@acme.com", "team@partner.com"]
    assert ins["max_bytes"] == a.WEBHOOK_MAX_RESPONSE and ins["truncate"] is True and ins["timeout"] == 15


def test_credentials_travel_only_in_the_token_form_and_the_access_token_only_in_the_insert_header(net):
    a.send_calendar_event("ignored", CAL_CONTENT)
    tok, ins = net.sends
    for v in (CAL_ENV["GOOGLE_CALENDAR_CLIENT_SECRET"], CAL_ENV["GOOGLE_CALENDAR_REFRESH_TOKEN"]):
        assert v not in ins["path"] and v not in ins["body"].decode("utf-8") and v not in str(ins["headers"])
    assert ACCESS_TOKEN not in tok["path"] and ACCESS_TOKEN not in tok["body"].decode("utf-8") and ACCESS_TOKEN not in ins["path"]
    assert ACCESS_TOKEN not in ins["body"].decode("utf-8")


@pytest.mark.parametrize("answer", [(400, b"{}"), (401, b"{}"), (500, b"{}"), (200, b"not json"), (200, b"{}"), (200, b'{"access_token": ""}')])
def test_a_failed_or_empty_token_exchange_sends_no_insert(net, answer):
    net.script = [answer]
    assert a.send_calendar_event("ignored", CAL_CONTENT) is False
    assert len(net.sends) == 1 and net.sends[0]["path"] == "/token"


def test_an_oversized_token_answer_is_a_failed_exchange_not_a_half_read_one(net):
    net.script = [hc.Failed("too_large")]
    assert a.send_calendar_event("ignored", CAL_CONTENT) is False and len(net.sends) == 1


@pytest.mark.parametrize("status,ok", [(200, True), (201, True), (299, True), (300, False), (304, False), (399, False), (400, False), (401, False), (403, False), (500, False)])
def test_only_a_2xx_insert_counts_as_scheduled(net, status, ok):
    net.script = [TOKEN_ANSWER, (status, b"{}")]
    assert a.send_calendar_event("ignored", CAL_CONTENT) is ok and len(net.sends) == 2


@pytest.mark.parametrize("which", ["token", "insert"])
@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed_on_either_call(net, which, status):
    net.script = [(status, b"")] if which == "token" else [TOKEN_ANSWER, (status, b"")]
    assert a.send_calendar_event("ignored", CAL_CONTENT) is False
    assert len(net.sends) == (1 if which == "token" else 2)


@pytest.mark.parametrize("env_drop", ["GOOGLE_CALENDAR_ID", "GOOGLE_CALENDAR_CLIENT_ID", "GOOGLE_CALENDAR_CLIENT_SECRET", "GOOGLE_CALENDAR_REFRESH_TOKEN"])
def test_an_incomplete_configuration_sends_nothing(net, monkeypatch, env_drop):
    monkeypatch.setenv(env_drop, "")
    assert a.send_calendar_event("x", CAL_CONTENT) is False and net.sends == []


@pytest.mark.parametrize("content", ["", "Title: x\nStart: 2026-11-03T14:00:00+00:00\n", "Title: x\nStart: 2026-11-03T14:00:00\nEnd: 2026-11-03T15:00:00\n",
                                     CAL_CONTENT.replace("team@partner.com", "evil@elsewhere.example")])
def test_a_malformed_event_or_a_non_allowlisted_attendee_sends_nothing(net, content):
    assert a.send_calendar_event("x", content) is False and net.sends == []


@pytest.mark.parametrize("host", ["oauth2.googleapis.com", "www.googleapis.com"])
def test_a_private_destination_is_refused_whatever_the_policy_says_unless_it_is_listed(monkeypatch, host):
    net = Net(monkeypatch, {host: "10.0.0.9"})
    net.script = [TOKEN_ANSWER, (200, b"{}")]
    assert a.send_calendar_event("x", CAL_CONTENT) is False
    first = len(net.sends)
    monkeypatch.setenv("HTTP_PRIVATE_POLICY", "warn")
    net.script = [TOKEN_ANSWER, (200, b"{}")]
    assert a.send_calendar_event("x", CAL_CONTENT) is False
    assert len(net.sends) == 2 * first and first == (0 if host == "oauth2.googleapis.com" else 1)    # enforce, not warn: nothing reaches that host
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.9")
    net.script = [TOKEN_ANSWER, (200, b"{}")]
    assert a.send_calendar_event("x", CAL_CONTENT) is True                                             # the owner's allow list opens it


@pytest.mark.parametrize("ip", ["169.254.169.254", "169.254.10.10"])
@pytest.mark.parametrize("host", ["oauth2.googleapis.com", "www.googleapis.com"])
def test_cloud_metadata_and_link_local_are_always_refused(monkeypatch, ip, host):
    net = Net(monkeypatch, {host: ip})
    net.script = [TOKEN_ANSWER, (200, b"{}")]
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", ip)
    assert a.send_calendar_event("x", CAL_CONTENT) is False
    assert all(s["host"] != host for s in net.sends)


def test_the_log_never_holds_a_credential_the_token_the_calendar_id_or_a_body(net, caplog):
    net.script = [(401, b"example-error-body"), TOKEN_ANSWER, (500, b"example-insert-body"), TOKEN_ANSWER, hc.Failed("timeout")]
    with caplog.at_level(logging.DEBUG):
        for _ in range(3):
            assert a.send_calendar_event("x", CAL_CONTENT) is False
    text = " ".join(r.getMessage() for r in caplog.records)
    for bad in (ACCESS_TOKEN, CAL_ENV["GOOGLE_CALENDAR_CLIENT_SECRET"], CAL_ENV["GOOGLE_CALENDAR_REFRESH_TOKEN"], CAL_ENV["GOOGLE_CALENDAR_ID"],
                "owner-cal%40example.com", "example-error-body", "example-insert-body", "Quarterly review"):
        assert bad not in text
    assert "Google token exchange failed with status 401" in text and "Calendar insert failed with status 500" in text and "Calendar event failed" in text


def test_the_two_client_calls_state_their_trust_level_and_the_rest():
    tree = ast.parse((ROOT / "core" / "action_senders.py").read_text(encoding="utf-8"))
    want = {"_google_access_token": ("calendar:token", False), "send_calendar_event": ("calendar:insert", True)}
    for name, (purpose, truncate) in want.items():
        fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name][0]
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "request"
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "http_client"]
        assert len(calls) == 1, name
        kws = {k.arg: k.value for k in calls[0].keywords}
        for key, val in (("trust", "owner"), ("purpose", purpose), ("enforce", True), ("allow_http", False)):
            assert isinstance(kws[key], ast.Constant) and kws[key].value == val, (name, key)
        assert ("truncate" in kws and kws["truncate"].value is True) is truncate, name
        assert isinstance(calls[0].args[0], ast.Constant) and calls[0].args[0].value == "POST"
    src = (ROOT / "core" / "action_senders.py").read_text(encoding="utf-8")
    assert "requests." not in src and "import requests" not in src
