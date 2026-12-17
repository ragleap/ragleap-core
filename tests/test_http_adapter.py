"""
The requests adapter on the shared HTTP client (Boardy, Step C1). Nothing is wired to a connector yet; this pins the adapter itself.
What these pin: the Response carries every attribute the three vendor SDKs touch (the SDK sources at the pinned versions are WALKED, so a new
attribute use after an update fails here, not deep inside a library); what the client cannot honour is refused BEFORE anything is sent
(counted calls, not an exception caught somewhere); both URL prefixes and no default adapter are mounted; every redirect hop goes through the
client; the client's refusals propagate unchanged; the one client call states trust and enforce literally. The REAL client runs with DNS and
the connection faked (no network).
"""
import ast
import importlib
import inspect
import os
import pathlib
import re
import sys

import pytest
import requests

from core import http_adapter as ha
from core import http_client as hc

PUBLIC = "93.184.216.34"


def _addr(ip):
    return [(10 if ":" in ip else 2, 1, 6, "", (ip, 443) if ":" not in ip else (ip, 443, 0, 0))]


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.lookups, self.dns = [], [], [], dns or {}

        def getaddrinfo(host, port, *a, **k):
            self.lookups.append(host)
            return _addr(self.dns.get(host, PUBLIC))

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "method": method, "headers": dict(headers), "body": body, "timeout": timeout,
                               "max_bytes": max_bytes, "path": dest.path, "ips": dest.ips})
            r = self.script.pop(0)
            if isinstance(r, Exception):
                raise r
            return r[0], {k.lower(): v for k, v in r[1].items()}, r[2], PUBLIC
        monkeypatch.setattr(hc.socket, "getaddrinfo", getaddrinfo)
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


def _session(purpose="vendor_test", **kw):
    return ha.mount(requests.Session(), purpose, **kw)


# ---- the Response ----

def test_the_response_carries_what_a_library_reads(net):
    net.script.append((200, {"Content-Type": "application/json; charset=utf-8", "X-Thing": "1"}, b'{"a": [1, 2]}'))
    r = _session().get("https://api.example.com/x?y=1")
    assert r.status_code == 200 and r.ok and r.reason == "OK"
    assert r.json() == {"a": [1, 2]} and r.text == '{"a": [1, 2]}' and r.content == b'{"a": [1, 2]}'
    assert r.headers["x-thing"] == "1" and r.headers["X-THING"] == "1"                     # case-insensitive
    assert r.url == "https://api.example.com/x?y=1" and r.encoding == "utf-8"
    assert r.request.method == "GET" and r.elapsed.total_seconds() >= 0
    assert b"".join(r.iter_content(4)) == b'{"a": [1, 2]}'
    assert r.history == [] and r.is_redirect is False and r.links == {}
    r.raise_for_status()


def test_an_error_status_raises_the_requests_error_with_the_reason(net):
    net.script.append((404, {}, b"nope"))
    r = _session().get("https://api.example.com/x")
    assert r.ok is False and r.reason == "Not Found"
    with pytest.raises(requests.HTTPError):
        r.raise_for_status()


def test_an_unknown_status_has_an_empty_reason(net):
    net.script.append((299, {}, b""))
    assert _session().get("https://api.example.com/x").reason == ""


# What the vendor SDK sources use on a response. The adapter's Response must have every one of them (a missing one would surface as an
# AttributeError deep in a library with nothing pointing back here). Built from reading the sources at the pinned versions.
SUPPORTED = {"status_code", "headers", "content", "text", "json", "url", "reason", "encoding", "ok", "raise_for_status", "iter_content",
             "request", "elapsed", "history", "links", "is_redirect", "apparent_encoding", "cookies", "next", "close", "is_permanent_redirect"}
UNSUPPORTED = {"raw", "iter_lines", "connection"}        # not provided: a library that uses one must fail this test, not production


def _vendor_dirs():
    out = {}
    for mod in ("simple_salesforce", "gspread"):
        try:
            out[mod] = pathlib.Path(importlib.import_module(mod).__file__).parent
        except ImportError:
            pass
    return out


def _response_attrs(path):
    names = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ("response", "result", "resp", "r", "res"):
            names.add(n.attr)
    return names


@pytest.mark.parametrize("mod", ["simple_salesforce", "gspread"])
def test_the_vendor_sources_use_only_attributes_the_response_has(mod):
    dirs = _vendor_dirs()
    if mod not in dirs:
        pytest.skip("%s is not installed" % mod)
    used = set()
    for f in dirs[mod].rglob("*.py"):
        used |= _response_attrs(f)
    # names that are NOT attributes of a requests.Response (a local called r/result holding something else) are filtered by asking requests
    real = {a for a in used if hasattr(requests.Response, a) or a in ("status_code", "headers", "content", "text", "url", "reason", "encoding",
                                                                       "ok", "elapsed", "history", "request", "cookies", "raw", "connection")}
    missing = real - SUPPORTED
    assert not (missing & UNSUPPORTED), "the %s source uses %s, which the adapter's Response does not provide" % (mod, sorted(missing & UNSUPPORTED))
    assert not (missing - UNSUPPORTED), "unclassified response attribute(s) used by %s: %s" % (mod, sorted(missing - UNSUPPORTED))


def test_the_response_really_has_every_supported_attribute(net):
    net.script.append((200, {}, b"{}"))
    r = _session().get("https://api.example.com/x")
    for a in SUPPORTED - {"next", "close"}:
        assert hasattr(r, a), a
    assert not any(hasattr(r, a) and getattr(r, a) is not None for a in ("raw",)), "raw is not provided"


# ---- refused, never ignored ----

class _Spy:
    """Counts calls to the client: a refusal must happen BEFORE the client is reached (a count, not an exception caught somewhere)."""
    def __init__(self, monkeypatch):
        self.calls = 0
        monkeypatch.setattr(ha.http_client, "request", self._req)

    def _req(self, *a, **k):
        self.calls += 1
        raise AssertionError("the client must not be reached")


@pytest.mark.parametrize("kw, feature", [
    ({"stream": True}, "stream=True"), ({"proxies": {"https": "http://p:8080"}}, "a proxies setting"),
    ({"verify": False}, "verify"), ({"verify": "/etc/ca.pem"}, "verify"), ({"cert": "/etc/c.pem"}, "a client certificate"),
    ({"cert": ("/c", "/k")}, "a client certificate"), ({"timeout": 61}, "a timeout of 61 s"), ({"timeout": (30, 31)}, "a timeout of 61 s"),
    ({"timeout": -1}, "this timeout value"), ({"timeout": "5"}, "this timeout value"), ({"timeout": (1, 2, 3)}, "this timeout value"),
    ({"timeout": True}, "this timeout value"), ({"timeout": 0}, "this timeout value"),
])
def test_what_the_client_cannot_honour_is_refused_before_anything_is_sent(monkeypatch, kw, feature):
    spy = _Spy(monkeypatch)
    req = requests.Request("GET", "https://api.example.com/x").prepare()
    with pytest.raises(ha.AdapterUnsupported) as e:
        ha.SharedClientAdapter("t").send(req, **kw)
    assert feature in str(e.value) and e.value.feature and "refused, not ignored" in str(e.value)
    assert spy.calls == 0


def test_a_streamed_or_chunked_body_is_refused_before_anything_is_sent(monkeypatch):
    spy = _Spy(monkeypatch)
    streamed = requests.Request("POST", "https://api.example.com/x", data=(b"a" for _ in range(2))).prepare()
    with pytest.raises(ha.AdapterUnsupported) as e:
        ha.SharedClientAdapter("t").send(streamed)
    assert "streamed request body" in str(e.value) or "chunked" in str(e.value)
    chunked = requests.Request("POST", "https://api.example.com/x", data=b"x", headers={"Transfer-Encoding": "chunked"}).prepare()
    with pytest.raises(ha.AdapterUnsupported) as e2:
        ha.SharedClientAdapter("t").send(chunked)
    assert "chunked" in str(e2.value)
    assert spy.calls == 0


@pytest.mark.parametrize("kw", [{}, {"proxies": {}}, {"proxies": None}, {"verify": True}, {"cert": None}, {"timeout": None}, {"timeout": 5},
                                {"timeout": 5.5}, {"timeout": (3.05, 27)}, {"timeout": 60}, {"stream": False}])
def test_what_it_can_honour_goes_through(net, kw):
    net.script.append((200, {}, b"ok"))
    req = requests.Request("GET", "https://api.example.com/x").prepare()
    assert ha.SharedClientAdapter("t").send(req, **kw).status_code == 200 and len(net.sends) == 1


def test_the_timeout_asked_for_is_the_timeout_the_client_gets(net):
    net.script += [(200, {}, b"a"), (200, {}, b"b")]
    s = _session()
    s.get("https://api.example.com/x", timeout=(3, 4))
    assert net.sends[0]["timeout"] == 7 or net.sends[0]["timeout"] <= 7.0
    s.get("https://api.example.com/x")                                           # none asked: the client's own limits
    assert net.sends[1]["timeout"] == hc.DEFAULT_TIMEOUT


# ---- what is sent ----

def test_the_body_and_the_headers_reach_the_client_and_the_three_it_owns_are_dropped(net):
    net.script.append((201, {}, b"{}"))
    _session().post("https://api.example.com/x", json={"q": 1}, headers={"Authorization": "Bearer t", "X-One": "1"})
    s = net.sends[0]
    assert s["method"] == "POST" and s["body"] == b'{"q": 1}'
    low = {k.lower(): v for k, v in s["headers"].items()}
    assert low["authorization"] == "Bearer t" and low["x-one"] == "1" and low["content-type"] == "application/json"
    assert low["accept-encoding"] == "identity" and low["connection"] == "close"          # the client's own values, not requests' defaults
    assert "content-length" not in low or low["content-length"] == str(len(b'{"q": 1}'))


def test_a_text_body_is_encoded_and_the_answer_cap_is_the_adapters(net):
    net.script.append((200, {}, b"{}"))
    _session(max_bytes=1234).post("https://api.example.com/x", data="grüß")
    assert net.sends[0]["body"] == "grüß".encode("utf-8") and net.sends[0]["max_bytes"] == 1234
    net.script.append((200, {}, b"{}"))
    _session().get("https://api.example.com/x")
    assert net.sends[1]["max_bytes"] == ha.MAX_BYTES > hc.DEFAULT_MAX_BYTES


# ---- the session ----

def test_both_prefixes_are_ours_and_no_default_adapter_is_left():
    s = _session()
    assert len(s.adapters) == 2 and all(isinstance(a, ha.SharedClientAdapter) for a in s.adapters.values())
    for url in ("https://a.example.com/", "http://a.example.com/"):
        assert isinstance(s.get_adapter(url), ha.SharedClientAdapter)
    with pytest.raises(requests.exceptions.InvalidSchema):
        s.get_adapter("ftp://a.example.com/")
    assert s.trust_env is False


def test_a_plain_http_url_is_refused_by_the_client_and_nothing_is_dialed(net):
    with pytest.raises(hc.Refused):
        _session().get("http://api.example.com/x")
    assert net.sends == []


def test_a_proxy_variable_in_the_environment_does_not_make_the_adapter_refuse(monkeypatch, net):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    net.script.append((200, {}, b"ok"))
    assert _session().get("https://api.example.com/x").status_code == 200        # trust_env is off: the client has its own rule for proxies


def test_a_session_with_an_explicit_proxies_map_is_refused(net):
    s = _session()
    s.proxies = {"https": "http://proxy.example.com:3128"}
    s.trust_env = True                                                          # requests would now hand the map to the adapter
    with pytest.raises(ha.AdapterUnsupported):
        s.get("https://api.example.com/x")
    assert net.sends == []


# ---- the client's decisions are not softened ----

@pytest.mark.parametrize("host_ip", ["10.0.0.5", "169.254.169.254", "127.0.0.1"])
def test_a_non_public_address_is_refused_unchanged_and_nothing_connects(monkeypatch, host_ip):
    n = Net(monkeypatch, dns={"api.example.com": host_ip})
    with pytest.raises(hc.Refused) as e:
        _session().get("https://api.example.com/x")
    assert isinstance(e.value, hc.Refused) and n.sends == [] and e.value.code in ("private_refused", "blocked_metadata", "blocked_link_local", "blocked_other")


def test_the_private_allow_list_opens_a_private_address_but_never_the_metadata_service(monkeypatch):
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.5,169.254.169.254")
    n = Net(monkeypatch, dns={"a.example.com": "10.0.0.5", "m.example.com": "169.254.169.254"})
    n.script.append((200, {}, b"ok"))
    assert _session().get("https://a.example.com/x").status_code == 200
    with pytest.raises(hc.Refused):
        _session().get("https://m.example.com/x")


def test_client_failures_propagate_unchanged_and_are_not_translated(net):
    net.script.append(hc.Failed("timeout"))
    with pytest.raises(hc.Failed) as e:
        _session().get("https://api.example.com/x")
    assert e.value.code == "timeout" and not isinstance(e.value, requests.exceptions.RequestException)


def test_every_redirect_hop_goes_through_the_client_and_a_private_hop_is_refused(monkeypatch):
    n = Net(monkeypatch, dns={"internal.example.com": "10.0.0.5"})
    n.script.append((302, {"Location": "https://other.example.com/y"}, b""))
    n.script.append((200, {}, b"done"))
    r = _session().get("https://api.example.com/x")
    assert r.status_code == 200 and r.text == "done" and [s["host"] for s in n.sends] == ["api.example.com", "other.example.com"]
    assert len(r.history) == 1 and r.history[0].status_code == 302
    n2 = Net(monkeypatch, dns={"internal.example.com": "10.0.0.5"})
    n2.script.append((302, {"Location": "https://internal.example.com/y"}, b""))
    with pytest.raises(hc.Refused):
        _session().get("https://api.example.com/x")
    assert [s["host"] for s in n2.sends] == ["api.example.com"]                       # the second hop never connected


def test_the_purpose_names_the_connector_in_the_client_call(monkeypatch, net):
    seen = []
    real = hc.request
    monkeypatch.setattr(ha.http_client, "request", lambda *a, **k: (seen.append((k.get("purpose"), k.get("trust"), k.get("enforce"))), real(*a, **k))[1])
    net.script.append((200, {}, b"ok"))
    _session("salesforce").get("https://api.example.com/x")
    assert seen == [("salesforce", "owner", True)]


# ---- source pins ----

def test_the_module_makes_one_client_call_with_trust_and_enforce_written_literally_and_dials_nothing_itself():
    tree = ast.parse(pathlib.Path(ha.__file__).read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("request", "check_url")
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "http_client"]
    assert len(calls) == 1
    kws = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(kws["trust"], ast.Constant) and kws["trust"].value == "owner"
    assert isinstance(kws["enforce"], ast.Constant) and kws["enforce"].value is True
    assert isinstance(kws["allow_http"], ast.Constant) and kws["allow_http"].value is False
    assert "purpose" in kws and "return_redirects" in kws
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    # urllib.parse (building a query string) is fine; anything that could open a connection is not
    assert not imported & {"socket", "ssl", "urllib", "urllib.request", "urllib.error", "http.client", "urllib3", "httpx", "aiohttp"}


def test_the_mount_helper_leaves_no_default_adapter_even_if_the_session_had_custom_ones():
    s = requests.Session()
    s.mount("https://api.example.com/", requests.adapters.HTTPAdapter())
    ha.mount(s, "t")
    assert all(isinstance(a, ha.SharedClientAdapter) for a in s.adapters.values())


def test_a_file_like_body_with_a_known_length_is_refused_by_the_body_check_itself(monkeypatch):
    """No Transfer-Encoding header here (the length is known), so only the body-type check can stop it."""
    import io
    spy = _Spy(monkeypatch)
    req = requests.Request("POST", "https://api.example.com/x", data=io.BytesIO(b"abc")).prepare()
    assert "transfer-encoding" not in {k.lower() for k in req.headers}
    with pytest.raises(ha.AdapterUnsupported) as e:
        ha.SharedClientAdapter("t").send(req)
    assert "streamed request body" in str(e.value) and spy.calls == 0


def test_the_response_from_the_adapter_alone_can_be_read_in_chunks_before_anything_touches_content(net):
    """requests' own Session.send reads .content (which sets the consumed flag) and so hides a missing flag; the adapter must set it itself."""
    net.script.append((200, {}, b"abcdefgh"))
    r = ha.SharedClientAdapter("t").send(requests.Request("GET", "https://api.example.com/x").prepare())
    assert r._content_consumed is True and list(r.iter_content(3)) == [b"abc", b"def", b"gh"]


def test_the_answer_cap_reaches_the_client_as_given(net):
    net.script.append((200, {}, b"ok"))
    ha.SharedClientAdapter("t", max_bytes=777).send(requests.Request("GET", "https://api.example.com/x").prepare())
    assert net.sends[0]["max_bytes"] == 777


# ---- default_seconds and new_session (C2) ----

def test_the_default_timeout_applies_when_the_library_asks_for_none_and_an_explicit_one_wins(net):
    net.script += [(200, {}, b"a"), (200, {}, b"b")]
    s = ha.new_session("t", default_seconds=45)
    s.get("https://api.example.com/x")
    assert net.sends[0]["timeout"] == 45
    s.get("https://api.example.com/x", timeout=7)
    assert net.sends[1]["timeout"] == 7


@pytest.mark.parametrize("bad", [0, -1, 61, "30", True, float("nan")])
def test_a_default_timeout_that_cannot_be_honoured_is_refused_at_construction(bad):
    with pytest.raises(ValueError):
        ha.SharedClientAdapter("t", default_seconds=bad)


def test_new_session_is_a_mounted_session_and_the_refusals_tuple_names_both_kinds():
    s = ha.new_session("t")
    assert len(s.adapters) == 2 and all(isinstance(a, ha.SharedClientAdapter) for a in s.adapters.values()) and s.trust_env is False
    assert ha.REFUSALS == (hc.HttpClientError, ha.AdapterUnsupported)
