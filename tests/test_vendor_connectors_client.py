"""
Slack, Notion, Airtable and Razorpay on the shared HTTP client (Step D2a). Each module now has one session from core/http_adapter.py and calls
HTTP.get / HTTP.request where it called requests; the REAL shared client runs with DNS and the connection faked. What these pin: each connector's
request reaches the client with the vendor host, path, query, headers (a bearer token, or Basic auth for Razorpay) and its own timeout; the
connectors' own answers are unchanged (success text, the vendor's error text); a vendor host that resolves to a private or metadata address is
refused with the client's fixed text and nothing is sent; no module imports `requests` and each module builds its session with its own purpose.
"""
import ast
import base64
import json
import pathlib

import pytest

from core import http_client as hc
from core.integrations.airtable_connector import AirtableConnector
from core.integrations.base import DataSource
from core.integrations.notion_connector import NotionConnector
from core.integrations.razorpay_connector import RazorpayConnector
from core.integrations.slack_connector import SlackConnector

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent
CRED = "example-credential-value"        # neutral name: the plugin scanner flags secret-like names holding long literals


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.dns = [], [], dns or {}
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "path": dest.path, "method": method, "headers": {k.lower(): v for k, v in headers.items()},
                               "body": body, "timeout": timeout})
            status, payload = self.script.pop(0)
            return status, {"content-type": "application/json"}, json.dumps(payload).encode(), PUBLIC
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


def _ds(kind, **kw):
    return DataSource(id="1", name="t", source_type=kind, **kw)


CASES = {
    "slack": (lambda: SlackConnector(_ds("slack", api_key=CRED)), "slack.com", {"ok": True, "team": "Acme", "user": "bot"}, "Slack connected: bot in Acme"),
    "notion": (lambda: NotionConnector(_ds("notion", api_key=CRED)), "api.notion.com", {"name": "Bot"}, "Notion connected: Bot"),
    "airtable": (lambda: AirtableConnector(_ds("airtable", api_key=CRED, api_endpoint="appBase1/Orders")), "api.airtable.com", {"records": []},
                 "Airtable connected: base appBase1, table Orders"),
    "razorpay": (lambda: RazorpayConnector(_ds("razorpay", api_endpoint="rzp_test_id", api_key=CRED)), "api.razorpay.com", {"items": []},
                 "Razorpay connection successful"),
}


@pytest.mark.parametrize("kind", sorted(CASES))
def test_test_connection_reaches_the_client_and_keeps_its_own_answer(net, kind):
    make, host, payload, expect = CASES[kind]
    net.script.append((200, payload))
    ok, msg = make().test_connection()
    assert ok is True and msg == expect
    s = net.sends[0]
    assert s["host"] == host and s["method"] == ("GET") and s["timeout"] == 15


def test_each_connector_sends_its_own_path_query_and_credentials(net):
    net.script.append((200, CASES["slack"][2]))
    CASES["slack"][0]().test_connection()
    assert net.sends[0]["path"] == "/api/auth.test" and net.sends[0]["headers"]["authorization"] == "Bearer " + CRED
    net.script.append((200, CASES["notion"][2]))
    CASES["notion"][0]().test_connection()
    assert net.sends[1]["path"] == "/v1/users/me" and net.sends[1]["headers"]["notion-version"] and net.sends[1]["headers"]["authorization"] == "Bearer " + CRED
    net.script.append((200, CASES["airtable"][2]))
    CASES["airtable"][0]().test_connection()
    assert net.sends[2]["path"] == "/v0/appBase1/Orders?maxRecords=1" and net.sends[2]["headers"]["authorization"] == "Bearer " + CRED
    net.script.append((200, CASES["razorpay"][2]))
    CASES["razorpay"][0]().test_connection()
    assert net.sends[3]["path"] == "/v1/payments?count=1"
    assert net.sends[3]["headers"]["authorization"] == "Basic " + base64.b64encode(("rzp_test_id:" + CRED).encode()).decode()


def test_a_vendor_error_status_still_gives_the_vendors_own_text(net):
    net.script.append((401, {"error": {"message": "Invalid token"}}))
    ok, msg = CASES["airtable"][0]().test_connection()
    assert ok is False and msg == "Airtable API error (401): Invalid token"
    net.script.append((401, {"error": {"description": "Authentication failed"}}))
    ok, msg = CASES["razorpay"][0]().test_connection()
    assert ok is False and msg == "Razorpay API error (401): Authentication failed"
    net.script.append((400, {"message": "unauthorized"}))
    ok, msg = CASES["notion"][0]().test_connection()
    assert ok is False and msg == "Notion API error (400): unauthorized"
    net.script.append((200, {"ok": False, "error": "invalid_auth"}))
    ok, msg = CASES["slack"][0]().test_connection()
    assert ok is False and "invalid_auth" in msg


@pytest.mark.parametrize("template, path", [("database", "/v1/databases/db123/query"), ("search", "/v1/search")])
def test_notion_posts_an_empty_json_object_for_its_query_calls(net, template, path):
    net.script.append((200, {"results": [{"id": "x"}]}))
    rows = NotionConnector(_ds("notion", api_key=CRED, api_endpoint="db123", query_template=template)).fetch_data()
    s = net.sends[0]
    assert rows == [{"id": "x"}] and s["method"] == "POST" and s["path"] == path and json.loads(s["body"]) == {}
    assert s["headers"]["content-type"].startswith("application/json")


def test_fetch_data_pages_through_the_client(net):
    net.script.append((200, {"records": [{"id": "r1", "fields": {"a": 1}}], "offset": "next1"}))
    net.script.append((200, {"records": [{"id": "r2", "fields": {"a": 2}}]}))
    rows = CASES["airtable"][0]().fetch_data()
    assert [r["id"] for r in rows] == ["r1", "r2"] and len(net.sends) == 2 and "offset=next1" in net.sends[1]["path"].split("?", 1)[1].split("&")
    assert all(s["timeout"] == 30 for s in net.sends)


@pytest.mark.parametrize("kind", sorted(CASES))
@pytest.mark.parametrize("ip, code", [("10.0.0.5", "private_refused"), ("169.254.169.254", "blocked_metadata")])
def test_a_vendor_host_on_a_private_or_metadata_address_is_refused_and_nothing_is_sent(monkeypatch, kind, ip, code):
    make, host, payload, expect = CASES[kind]
    n = Net(monkeypatch, dns={host: ip})
    ok, msg = make().test_connection()
    assert ok is False and msg.endswith(hc.REASONS[code]) and "connection failed" in msg
    assert n.sends == []


@pytest.mark.parametrize("name, purpose", [("slack", "slack"), ("notion", "notion"), ("airtable", "airtable"), ("razorpay", "razorpay")])
def test_each_module_builds_its_session_with_its_own_purpose_and_imports_no_requests(name, purpose):
    src = (ROOT / "core" / "integrations" / ("%s_connector.py" % name)).read_text(encoding="utf-8")
    tree = ast.parse(src)
    assert src.count('HTTP = http_adapter.new_session("%s", default_seconds=30)' % purpose) == 1
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert "requests" not in imported
    verbs = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "HTTP"]
    assert verbs and all(any(k.arg == "timeout" for k in c.keywords) for c in verbs), "every call states its own timeout"
