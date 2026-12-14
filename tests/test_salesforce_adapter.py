"""
Salesforce on the shared HTTP client (Boardy, Step C2). The REAL simple-salesforce library (pinned in requirements.lock) runs; DNS and the
connection are faked under the REAL shared client, so these tests show what the library actually sends and what the client decides.
What they pin: the login, the token flow and the paged queries all reach the client (hosts, headers, 60 s limit); a refusal of the client is
NOT swallowed by the connector (before this, a refused login was reported as "requires username+password"); a wrong password still behaves as
before; every construction of the library passes the adapter session; no `requests` import in the connector.
"""
import ast
import json
import pathlib
from types import SimpleNamespace

import pytest

from core import http_client as hc
from core.integrations import crm_connectors
from core.integrations.crm_connectors import SalesforceConnector

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent
SOAP_OK = (b'<?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"><soapenv:Body>'
           b'<loginResponse><result><serverUrl>https://myco.my.salesforce.com/services/Soap/u/59.0/00Dxx0000001</serverUrl>'
           b'<sessionId>SESSION123</sessionId></result></loginResponse></soapenv:Body></soapenv:Envelope>')
SOAP_FAULT = (b'<?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"><soapenv:Body>'
              b'<soapenv:Fault><faultcode>sf:INVALID_LOGIN</faultcode><faultstring>INVALID_LOGIN: Invalid username, password</faultstring>'
              b'</soapenv:Fault></soapenv:Body></soapenv:Envelope>')


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.dns = [], [], dns or {}
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "method": method, "path": dest.path, "headers": {k.lower(): v for k, v in headers.items()},
                               "body": body, "timeout": timeout})
            r = self.script.pop(0)
            if isinstance(r, Exception):
                raise r
            return r[0], {k.lower(): v for k, v in r[1].items()}, r[2], PUBLIC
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


def _ds(**kw):
    base = dict(connection_string="", api_endpoint="", api_key="", query_template="SELECT Id, Name FROM Account")
    base.update(kw)
    return SimpleNamespace(**base)


def _json(obj):
    return (200, {"Content-Type": "application/json"}, json.dumps(obj).encode())


def test_the_token_flow_pages_through_the_client_with_the_bearer_header_and_the_60_second_limit(net):
    net.script.append(_json({"totalSize": 3, "done": False, "nextRecordsUrl": "/services/data/v59.0/query/01gxx-2000",
                             "records": [{"attributes": {"type": "Account"}, "Id": "1", "Name": "A"}, {"attributes": {}, "Id": "2", "Name": "B"}]}))
    net.script.append(_json({"totalSize": 3, "done": True, "records": [{"attributes": {}, "Id": "3", "Name": "C"}]}))
    rows = SalesforceConnector(_ds(api_endpoint="https://myco.my.salesforce.com/", api_key="TOKEN")).fetch_data()
    assert rows == [{"Id": "1", "Name": "A"}, {"Id": "2", "Name": "B"}, {"Id": "3", "Name": "C"}]            # 'attributes' still removed
    assert [s["host"] for s in net.sends] == ["myco.my.salesforce.com"] * 2
    assert all(s["path"].startswith("/services/data/") for s in net.sends) and net.sends[1]["path"].endswith("/query/01gxx-2000")
    assert all(s["headers"]["authorization"] == "Bearer TOKEN" for s in net.sends)
    assert all(s["timeout"] == 60 for s in net.sends)                       # the library sets no timeout: the connector's 60 s applies


def test_the_username_password_login_and_the_query_both_go_through_the_client(net):
    net.script.append((200, {"Content-Type": "text/xml"}, SOAP_OK))
    net.script.append(_json({"totalSize": 1, "done": True, "records": [{"attributes": {}, "Id": "1", "Name": "A"}]}))
    cs = json.dumps({"username": "u@co.com", "password": "pw", "security_token": "tok", "domain": "login"})
    rows = SalesforceConnector(_ds(connection_string=cs)).fetch_data()
    assert rows == [{"Id": "1", "Name": "A"}]
    assert net.sends[0]["host"] == "login.salesforce.com" and net.sends[0]["method"] == "POST" and b"u@co.com" in net.sends[0]["body"]
    assert net.sends[1]["host"] == "myco.my.salesforce.com" and net.sends[1]["headers"]["authorization"] == "Bearer SESSION123"


def test_describe_and_test_connection_use_the_same_session(net):
    net.script.append(_json({"sobjects": [{"name": "Account", "label": "Account"}]}))
    ok, msg = SalesforceConnector(_ds(api_endpoint="https://myco.my.salesforce.com", api_key="T")).test_connection()
    assert ok and net.sends[0]["host"] == "myco.my.salesforce.com" and net.sends[0]["path"].endswith("/sobjects")


@pytest.mark.parametrize("flow", ["token", "login"])
def test_a_private_address_is_refused_by_the_client_and_the_connector_does_not_hide_it(monkeypatch, flow):
    n = Net(monkeypatch, dns={"login.salesforce.com": "10.0.0.5", "myco.my.salesforce.com": "10.0.0.5"})
    if flow == "token":
        ds = _ds(api_endpoint="https://myco.my.salesforce.com", api_key="T")
    else:
        ds = _ds(connection_string=json.dumps({"username": "u", "password": "p", "domain": "login"}))
    with pytest.raises(hc.Refused) as e:
        SalesforceConnector(ds).fetch_data()
    assert e.value.code == "private_refused" and n.sends == []             # before this change the login flow ended in a "requires username+password" ValueError


def test_an_http_instance_url_is_spoken_as_https_by_the_library_itself(net):
    """simple-salesforce keeps only the host of instance_url and always builds https URLs, so the client never sees a plain-http Salesforce call
    from this connector (pinned at the lock version: an update that changes it would show up as an unscripted second request here)."""
    net.script.append(_json({"totalSize": 0, "done": True, "records": []}))
    assert SalesforceConnector(_ds(api_endpoint="http://myco.my.salesforce.com", api_key="T")).fetch_data() == []
    assert len(net.sends) == 1 and net.sends[0]["host"] == "myco.my.salesforce.com"


def test_a_timeout_of_the_client_reaches_the_caller_with_its_own_text(net):
    net.script.append(hc.Failed("timeout"))
    with pytest.raises(hc.Failed) as e:
        SalesforceConnector(_ds(api_endpoint="https://myco.my.salesforce.com", api_key="T")).fetch_data()
    assert e.value.code == "timeout"


def test_test_connection_reports_the_refusal_text_not_a_made_up_reason(monkeypatch):
    Net(monkeypatch, dns={"myco.my.salesforce.com": "169.254.169.254"})
    ok, msg = SalesforceConnector(_ds(api_endpoint="https://myco.my.salesforce.com", api_key="T")).test_connection()
    assert ok is False and msg.startswith("Salesforce connection failed: ") and "requires username" not in msg


def test_a_wrong_password_behaves_exactly_as_before(net):
    """UNCHANGED, and pre-existing: a login that Salesforce answers with a fault is swallowed by the connector's broad except and the user sees the
    'requires username+password' message. Not part of this change (it is a different cause: the client did not refuse anything)."""
    net.script.append((500, {"Content-Type": "text/xml"}, SOAP_FAULT))
    cs = json.dumps({"username": "u", "password": "wrong", "domain": "login"})
    with pytest.raises(ValueError) as e:
        SalesforceConnector(_ds(connection_string=cs)).fetch_data()
    assert "requires username+password" in str(e.value)


def test_every_construction_of_the_library_passes_the_adapter_session_and_the_connector_imports_no_requests():
    tree = ast.parse((ROOT / "core" / "integrations" / "crm_connectors.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Salesforce"]
    assert len(calls) == 2
    for c in calls:
        kws = {k.arg: k.value for k in c.keywords}
        assert "session" in kws and isinstance(kws["session"], ast.Name) and kws["session"].id == "session"
    src = (ROOT / "core" / "integrations" / "crm_connectors.py").read_text(encoding="utf-8")
    assert src.count("http_adapter.new_session(self.SESSION_PURPOSE, default_seconds=self.REQUEST_SECONDS)") == 1
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "requests" not in imported and SalesforceConnector.SESSION_PURPOSE == "salesforce" and SalesforceConnector.REQUEST_SECONDS == 60


def test_the_refusals_tuple_is_what_the_connector_re_raises():
    from core import http_adapter
    assert set(http_adapter.REFUSALS) == {hc.HttpClientError, http_adapter.AdapterUnsupported}
    assert issubclass(hc.Refused, http_adapter.REFUSALS) and issubclass(hc.Failed, http_adapter.REFUSALS)
