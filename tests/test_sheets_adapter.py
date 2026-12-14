"""
Google Sheets on the shared HTTP client (Boardy, Step C3). The REAL gspread 6.2.1 and google-auth 2.62.0 run (pinned in requirements.lock) with
a service-account key made for the test; DNS and the connection are faked under the REAL shared client. What they pin: the API calls AND the
token refresh (google-auth's private auth request) both reach the client, with the 60 s limit; a refusal is not turned into a google-auth
TransportError; the refresh after a 401 also goes through the client; google-auth's own 120 s default is the only value that is rewritten;
every use of the library passes the adapter session; no `requests` import in the connector.
"""
import ast
import json
import pathlib
import sys
from types import SimpleNamespace

import pytest


# Other test files (test_bigquery_connector.py, test_gmail_connector.py) replace sys.modules['google'] with a MagicMock at import time and never
# restore it, which hides the REAL google-auth from any test that runs later in the same process (the same thing tests/test_embedding.py
# works around). Capture the real modules once, here at collection time, and swap them in per test (same pattern as test_embedding.py).
def _is_google(name):
    return name == "google" or name.startswith("google.")


_stubbed_at_collection = {k: v for k, v in sys.modules.items() if _is_google(k)}
for _k in list(_stubbed_at_collection):
    del sys.modules[_k]
import gspread  # noqa: E402,F401 - a real import now, bound to the real google-auth
import google.auth.transport.requests  # noqa: E402,F401
import google.oauth2.service_account  # noqa: E402,F401
_REAL_GOOGLE = {k: v for k, v in sys.modules.items() if _is_google(k)}
for _k in list(sys.modules):
    if _is_google(_k):
        del sys.modules[_k]
sys.modules.update(_stubbed_at_collection)


@pytest.fixture(autouse=True)
def _real_google_modules():
    saved = {k: v for k, v in sys.modules.items() if _is_google(k)}
    for k in list(saved):
        del sys.modules[k]
    sys.modules.update(_REAL_GOOGLE)
    yield
    for k in list(sys.modules):
        if _is_google(k):
            del sys.modules[k]
    sys.modules.update(saved)


from core import http_adapter as ha  # noqa: E402
from core import http_client as hc
from core.integrations.crm_connectors import GoogleSheetsConnector

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent
KEY = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


def _service_account(token_uri="https://oauth2.googleapis.com/token"):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return {"type": "service_account", "project_id": "p", "private_key_id": "k1", "private_key": pem,
            "client_email": "bot@p.iam.gserviceaccount.com", "client_id": "1", "token_uri": token_uri}


@pytest.fixture(scope="module")
def sa_json():
    return json.dumps(_service_account())


class Net:
    """Answers by host and path, like a tiny Google: a handler decides, every send is recorded."""

    def __init__(self, monkeypatch, handler, dns=None):
        self.sends, self.dns, self.handler = [], dns or {}, handler
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            rec = {"host": dest.host, "method": method, "path": dest.path, "headers": {k.lower(): v for k, v in headers.items()},
                   "body": body, "timeout": timeout}
            self.sends.append(rec)
            status, payload = self.handler(rec, len(self.sends))
            return status, {"content-type": "application/json"}, json.dumps(payload).encode(), PUBLIC
        monkeypatch.setattr(hc, "_send", send)


TOKEN = {"access_token": "ya29.TEST", "expires_in": 3600, "token_type": "Bearer"}
META = {"spreadsheetId": KEY, "properties": {"title": "T"},
        "sheets": [{"properties": {"sheetId": 0, "title": "Sheet1", "index": 0, "gridProperties": {"rowCount": 3, "columnCount": 2}}}]}
VALUES = {"range": "Sheet1!A1:B3", "majorDimension": "ROWS", "values": [["name", "qty"], ["a", "1"], ["b", "2"]]}


def google(rec, n):
    if rec["host"] == "oauth2.googleapis.com":
        return 200, TOKEN
    if "/values/" in rec["path"]:
        return 200, VALUES
    return 200, META


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    for k in ("HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


def _ds(sa, **kw):
    base = dict(connection_string=sa, api_endpoint=KEY, api_key="", query_template="Sheet1")
    base.update(kw)
    return SimpleNamespace(**base)


def test_the_api_calls_and_the_token_refresh_both_go_through_the_client(monkeypatch, sa_json):
    net = Net(monkeypatch, google)
    rows = GoogleSheetsConnector(_ds(sa_json)).fetch_data()
    assert rows == [{"name": "a", "qty": 1}, {"name": "b", "qty": 2}]
    hosts = [s["host"] for s in net.sends]
    assert "oauth2.googleapis.com" in hosts and "sheets.googleapis.com" in hosts and set(hosts) <= {"oauth2.googleapis.com", "sheets.googleapis.com"}
    token = [s for s in net.sends if s["host"] == "oauth2.googleapis.com"][0]
    assert token["method"] == "POST" and b"assertion=" in token["body"]
    api = [s for s in net.sends if s["host"] == "sheets.googleapis.com"]
    assert api and all(s["headers"]["authorization"] == "Bearer ya29.TEST" for s in api)
    assert all(s["timeout"] == 60 for s in net.sends)            # the token request (google-auth's 120 s default, applied as 60) and every API call


def test_a_401_refreshes_the_token_through_the_client_and_retries(monkeypatch, sa_json):
    state = {"api": 0}

    def handler(rec, n):
        if rec["host"] == "sheets.googleapis.com":
            state["api"] += 1
            if state["api"] == 1:
                return 401, {"error": {"code": 401, "message": "expired", "status": "UNAUTHENTICATED"}}
        return google(rec, n)
    net = Net(monkeypatch, handler)
    assert GoogleSheetsConnector(_ds(sa_json)).fetch_data() == [{"name": "a", "qty": 1}, {"name": "b", "qty": 2}]
    tokens = [s for s in net.sends if s["host"] == "oauth2.googleapis.com"]
    assert len(tokens) == 2 and all(s["timeout"] == 60 for s in tokens)       # the second one is the refresh after the 401


@pytest.mark.parametrize("which", ["token", "api"])
def test_a_private_address_is_refused_unchanged_and_is_not_wrapped_by_google_auth(monkeypatch, sa_json, which):
    host = "oauth2.googleapis.com" if which == "token" else "sheets.googleapis.com"
    net = Net(monkeypatch, google, dns={host: "10.0.0.5"})
    with pytest.raises(hc.Refused) as e:
        GoogleSheetsConnector(_ds(sa_json)).fetch_data()
    assert e.value.code == "private_refused"
    assert all(s["host"] != host for s in net.sends)


def test_a_token_uri_in_the_credentials_that_points_at_a_private_host_is_refused(monkeypatch):
    sa = json.dumps(_service_account(token_uri="https://internal.example.com/token"))
    net = Net(monkeypatch, google, dns={"internal.example.com": "10.0.0.5"})
    with pytest.raises(hc.Refused):
        GoogleSheetsConnector(_ds(sa)).fetch_data()
    assert net.sends == []


def test_test_connection_reports_the_refusal_text(monkeypatch, sa_json):
    Net(monkeypatch, google, dns={"sheets.googleapis.com": "169.254.169.254", "oauth2.googleapis.com": "169.254.169.254"})
    ok, msg = GoogleSheetsConnector(_ds(sa_json)).test_connection()
    assert ok is False and msg.startswith("Google Sheets connection failed: ")


def test_only_googles_own_default_timeout_is_rewritten(monkeypatch, sa_json):
    from google.auth.transport import requests as gr
    assert ha._GOOGLE_DEFAULT_TIMEOUT == gr._DEFAULT_TIMEOUT == 120            # pinned against the installed google-auth
    net = Net(monkeypatch, google)
    from google.oauth2.service_account import Credentials
    creds = Credentials.from_service_account_info(json.loads(sa_json), scopes=["https://www.googleapis.com/auth/drive"])
    sess = ha.google_session(creds, "t", default_seconds=45)
    req = sess._auth_request
    req("https://oauth2.googleapis.com/token", method="POST", body=b"x")                    # google's default: rewritten to 45
    req("https://oauth2.googleapis.com/token", method="POST", body=b"x", timeout=30)         # an explicit value passes unchanged
    assert [s["timeout"] for s in net.sends] == [45, 30]
    req("https://oauth2.googleapis.com/token", method="POST", body=b"x", timeout=None)       # asks for none: the session's default applies
    assert net.sends[-1]["timeout"] == 45
    del net.sends[2:]
    with pytest.raises(ha.AdapterUnsupported):
        req("https://oauth2.googleapis.com/token", method="POST", body=b"x", timeout=90)      # explicit and too long: refused, not rewritten
    assert len(net.sends) == 2


def test_the_google_session_has_no_default_adapter_left_on_either_session(sa_json):
    from google.oauth2.service_account import Credentials
    creds = Credentials.from_service_account_info(json.loads(sa_json), scopes=["https://www.googleapis.com/auth/drive"])
    sess = ha.google_session(creds, "t")
    for s in (sess, sess._auth_request.session):
        assert len(s.adapters) == 2 and all(isinstance(a, ha.SharedClientAdapter) for a in s.adapters.values()) and s.trust_env is False
    assert sess._auth_request_session is None                    # google-auth did not build its own private session


def test_every_use_of_the_library_passes_the_adapter_session_and_the_connector_imports_no_requests():
    src = (ROOT / "core" / "integrations" / "crm_connectors.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "authorize"
             and getattr(n.func.value, "id", "") == "gspread"]
    assert len(calls) == 1
    kws = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(calls[0].args[0], ast.Constant) and calls[0].args[0].value is None
    assert isinstance(kws["session"], ast.Name) and kws["session"].id == "session"
    assert src.count("http_adapter.google_session(creds, self.SESSION_PURPOSE, default_seconds=self.REQUEST_SECONDS)") == 1
    assert "gspread.service_account" not in src and "gspread.oauth" not in src
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "requests" not in imported and GoogleSheetsConnector.SESSION_PURPOSE == "google_sheets" and GoogleSheetsConnector.REQUEST_SECONDS == 60
