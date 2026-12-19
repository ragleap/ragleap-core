"""
The WooCommerce connector on the shared HTTP client (Step D2b). The REAL client runs with DNS and the connection faked. What these pin: one GET per page
to /wp-json/wc/v3/<resource> with page and per_page in the query; the Basic header is the base64 of key:secret and neither the credentials nor the
query hold them anywhere else (not in the URL, not in the log); only https is accepted; cloud metadata and link-local addresses are always refused;
a private address follows the LAN policy (warn by default, refused under HTTP_PRIVATE_POLICY=enforce, opened by HTTP_PRIVATE_ALLOW); a redirect is not
followed and is reported as such; a refusal never reaches the network; the module imports no `requests` and makes one client call that states its trust
level and leaves `enforce` out (the warn default is intended, see the callers table).
"""
import ast
import base64
import json
import logging
import pathlib
import re

import pytest

from core import http_client as hc
from core.integrations.base import DataSource
from core.integrations.woocommerce_connector import WooCommerceConnector

PUBLIC = "93.184.216.34"
ROOT = pathlib.Path(__file__).resolve().parent.parent
CRED_A, CRED_B = "unit-consumer-a", "unit-consumer-b"   # neutral names: the plugin scanner flags secret-like names holding long literals


class Net:
    def __init__(self, monkeypatch, dns=None):
        self.script, self.sends, self.dns = [], [], dns or {}
        monkeypatch.setattr(hc.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (self.dns.get(host, PUBLIC), 443))])

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "path": dest.path, "method": method, "headers": {k.lower(): v for k, v in headers.items()},
                               "timeout": timeout, "max_bytes": max_bytes})
            r = self.script.pop(0) if self.script else (200, b"[]")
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


def _ds(url="https://store.example.org", template=None):
    return DataSource(id="1", name="t", source_type="woocommerce", api_endpoint=url, api_key=CRED_A, connection_string=CRED_B, query_template=template)


def _body(n, start=0):
    return json.dumps([{"id": start + i} for i in range(n)]).encode()


def test_one_get_per_page_with_the_basic_header_and_no_credentials_in_the_url(net):
    net.script = [(200, _body(100)), (200, _body(1, 100))]
    data = WooCommerceConnector(_ds(template="products")).fetch_data()
    assert len(data) == 101 and len(net.sends) == 2
    first, second = net.sends
    assert first["method"] == "GET" and first["host"] == "store.example.org"
    assert first["path"].startswith("/wp-json/wc/v3/products?") and "per_page=100" in first["path"] and "page=1" in first["path"]
    assert "page=2" in second["path"]
    expect = "Basic " + base64.b64encode(f"{CRED_A}:{CRED_B}".encode()).decode()
    assert first["headers"]["authorization"] == expect
    for s in net.sends:
        assert CRED_A not in s["path"] and CRED_B not in s["path"] and "@" not in s["path"]
    assert first["timeout"] == 30 and first["max_bytes"] == 20 * 1024 * 1024


def test_the_connection_test_asks_for_one_order_with_the_short_limit(net):
    net.script = [(200, b"[]")]
    assert WooCommerceConnector(_ds()).test_connection() == (True, "WooCommerce connection successful")
    assert net.sends[0]["path"].startswith("/wp-json/wc/v3/orders?") and "per_page=1" in net.sends[0]["path"] and net.sends[0]["timeout"] == 15
    assert net.sends[0]["path"] == "/wp-json/wc/v3/orders?per_page=1"        # nothing else in the query: no credentials


def test_an_api_error_message_is_shown_and_cut(net):
    net.script = [(401, json.dumps({"message": "Consumer key is invalid."}).encode()), (500, b"x" * 5000)]
    ok, msg = WooCommerceConnector(_ds()).test_connection()
    assert ok is False and "(401)" in msg and "Consumer key is invalid." in msg
    ok, msg = WooCommerceConnector(_ds()).test_connection()
    assert ok is False and "(500)" in msg and len(msg) < 400


def test_plain_http_is_refused_before_anything_is_sent(net):
    ok, msg = WooCommerceConnector(_ds("http://store.example.org")).test_connection()
    assert ok is False and net.sends == [] and "https" in msg
    with pytest.raises(hc.Refused):
        WooCommerceConnector(_ds("http://store.example.org")).fetch_data()
    assert net.sends == []


@pytest.mark.parametrize("ip", ["169.254.169.254", "169.254.10.10"])
def test_cloud_metadata_and_link_local_addresses_are_always_refused(monkeypatch, caplog, ip):
    net = Net(monkeypatch, {"store.example.org": ip})
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", ip)
    with caplog.at_level(logging.DEBUG):
        ok, msg = WooCommerceConnector(_ds()).test_connection()
        with pytest.raises(hc.Refused):
            WooCommerceConnector(_ds()).fetch_data()
    assert ok is False and net.sends == []


def test_a_private_address_follows_the_lan_policy(monkeypatch):
    net = Net(monkeypatch, {"shop.lan.test": "10.0.0.7"})
    assert WooCommerceConnector(_ds("https://shop.lan.test")).test_connection()[0] is True and len(net.sends) == 1      # warn by default
    monkeypatch.setenv("HTTP_PRIVATE_POLICY", "enforce")
    ok, _ = WooCommerceConnector(_ds("https://shop.lan.test")).test_connection()
    assert ok is False and len(net.sends) == 1                                                                         # enforce: refused, nothing sent
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.7")
    assert WooCommerceConnector(_ds("https://shop.lan.test")).test_connection()[0] is True and len(net.sends) == 2     # allow list opens it


@pytest.mark.parametrize("status", [201, 204, 206])
def test_only_a_plain_200_counts_as_success(net, status):
    net.script = [(status, b"[]"), (status, b"[]")]
    ok, msg = WooCommerceConnector(_ds()).test_connection()
    assert ok is False and f"({status})" in msg
    with pytest.raises(ValueError, match=str(status)):
        WooCommerceConnector(_ds()).fetch_data()


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed_and_is_reported(net, status):
    net.script = [(status, b"")]
    ok, msg = WooCommerceConnector(_ds()).test_connection()
    assert ok is False and len(net.sends) == 1 and "redirect" in msg


def test_the_log_holds_neither_the_credentials_nor_the_store_address(monkeypatch, caplog):
    net = Net(monkeypatch)
    net.script = [(500, b"boom")]
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ValueError):
            WooCommerceConnector(_ds()).fetch_data()
        WooCommerceConnector(_ds("http://store.example.org")).test_connection()
        with pytest.raises(hc.Refused):
            WooCommerceConnector(_ds("http://store.example.org")).fetch_data()
    text = " ".join(r.getMessage() for r in caplog.records)
    token = base64.b64encode(f"{CRED_A}:{CRED_B}".encode()).decode()
    assert CRED_A not in text and CRED_B not in text and token not in text and "Basic" not in text
    assert re.search(r"store\.example\.org", text) is None
    assert any("refused or failed" in r.getMessage() for r in caplog.records)       # the line that must stay free of credentials really ran


def test_the_filter_by_customer_and_the_unknown_resource_still_work(net):
    net.script = [(200, json.dumps([{"id": 1, "customer_id": 7}, {"id": 2, "customer_id": 8}]).encode())]
    assert WooCommerceConnector(_ds()).fetch_data("7") == [{"id": 1, "customer_id": 7}]
    with pytest.raises(ValueError, match="Unsupported"):
        WooCommerceConnector(_ds(template="bogus")).fetch_data()


def test_the_module_imports_no_requests_and_makes_one_client_call_that_states_its_trust_level():
    src = (ROOT / "core" / "integrations" / "woocommerce_connector.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and m.split(".")[0] in ("requests", "urllib3", "httpx", "socket", "http", "ssl") for m in mods)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "request"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "http_client"]
    assert len(calls) == 1
    kws = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(kws["trust"], ast.Constant) and kws["trust"].value == "owner" and "purpose" in kws
    assert "enforce" not in kws, "the warn default of the LAN policy is intended here (see the callers table)"
    assert "allow_http" not in kws, "the Basic credentials must not travel in plain text"
