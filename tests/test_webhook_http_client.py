"""
PR 2b: the webhook sender goes through the shared HTTP client (trust "owner", enforce=True). Boardy's condition: it must be NO LOOSER than the
public-only check it replaces, and it closes that check's NAT64 / ::a.b.c.d gap (Python 3.12 is_global is True for both). DNS and the
connection are faked; no network.
"""
import ipaddress
import json
import os
from unittest.mock import patch

import pytest

from core import action_senders as a
from core import http_client as hc

ENV = {"WEBHOOK_TARGETS": "n8n=https://hooks.example.com/abc?x=1"}
PUBLIC_IP = "93.184.216.34"


def _addr(ip):
    return [(10 if ":" in ip else 2, 1, 6, "", (ip, 443) if ":" not in ip else (ip, 443, 0, 0))]


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.delenv("HTTP_PRIVATE_POLICY", raising=False)
    monkeypatch.delenv("HTTP_PRIVATE_ALLOW", raising=False)
    hc._reset_warnings()
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)


def _old_check_refuses(ip):
    """What core.action_senders._is_public_https_url decided for one resolved address."""
    addr = ipaddress.ip_address(ip)
    return (not addr.is_global) or addr.is_multicast


SAMPLE = ["0.0.0.0", "10.1.1.1", "100.64.0.1", "127.0.0.1", "169.254.169.254", "169.254.1.1", "172.16.0.1", "192.0.0.8", "192.0.2.1",
          "192.168.0.1", "198.18.0.1", "198.51.100.1", "203.0.113.1", "224.0.0.1", "240.0.0.1", "255.255.255.255", "::", "::1", "fc00::1",
          "fe80::1", "ff02::1", "2001:db8::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "2002:0a00:0001::1", "2001::1", "64:ff9b::a00:1",
          "64:ff9b::7f00:1", "::7f00:1", "::a00:1"]


@pytest.mark.parametrize("ip", SAMPLE)
def test_everything_the_old_check_refused_is_still_refused_with_the_default_policy(ip):
    if not _old_check_refuses(ip):
        pytest.skip("the old check allowed this form (the NAT64 / ::a.b.c.d gap): see the next test")
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(ip)):
        with pytest.raises(hc.Refused):
            hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=True)


@pytest.mark.parametrize("ip", ["64:ff9b::7f00:1", "::7f00:1", "64:ff9b::a00:1", "::a00:1", "2002:0a00:0001::1"])
def test_the_forms_the_old_check_let_through_are_refused_now(ip):
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(ip)):
        with pytest.raises(hc.Refused):
            hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=True)


def test_a_public_address_still_passes():
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)):
        dest = hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=True)
    assert dest.ips == [PUBLIC_IP] and dest.klass == "public"


def test_enforce_refuses_a_private_address_even_when_the_policy_is_warn_and_the_allow_list_is_the_only_way_in(monkeypatch):
    for policy in (None, "warn"):
        if policy:
            monkeypatch.setenv("HTTP_PRIVATE_POLICY", policy)
        with patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")):
            with pytest.raises(hc.Refused) as e:
                hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=True)
            assert e.value.code == "private_refused"
            hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=False)   # without enforce: warn lets it pass
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.5")
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")):
        assert hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=True).klass == "private"


def test_enforce_never_opens_a_blocked_class(monkeypatch):
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "169.254.169.254,127.0.0.1")
    for ip in ("169.254.169.254", "64:ff9b::a9fe:a9fe"):
        with patch.object(hc.socket, "getaddrinfo", return_value=_addr(ip)):
            with pytest.raises(hc.Refused):
                hc.check_url("https://hooks.example.com/x", purpose="webhook:t", trust="owner", enforce=True)


def test_enforce_is_not_the_default_so_the_rest_connector_keeps_the_warn_behaviour():
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")):
        hc.check_url("http://crm.internal/x", purpose="rest_api:fetch", allow_http=True, trust="owner")


def _send_capture(status=200, headers=None):
    seen = {}

    def fake(dest, method, send, body, timeout, deadline, max_bytes):
        seen.update(dest=dest, method=method, headers=send, body=body, timeout=timeout, max_bytes=max_bytes)
        seen["calls"] = seen.get("calls", 0) + 1
        return status, headers or {}, b"ok", dest.ips[0]
    return seen, fake


def test_a_real_send_goes_to_the_checked_public_address_with_the_json_body_and_no_redirects():
    seen, fake = _send_capture(200)
    with patch.dict(os.environ, ENV), patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", fake):
        assert a.send_webhook("n8n", "hello") is True
    assert seen["method"] == "POST" and seen["dest"].host == "hooks.example.com" and seen["dest"].scheme == "https"
    assert seen["dest"].ips == [PUBLIC_IP] and seen["dest"].path == "/abc?x=1"
    assert json.loads(seen["body"]) == {"text": "hello", "source": "ragleap"}
    assert seen["headers"]["Content-Type"] == "application/json" and seen["max_bytes"] == a.WEBHOOK_MAX_RESPONSE


@pytest.mark.parametrize("status, ok", [(200, True), (204, True), (299, True), (199, False), (404, False), (500, False)])
def test_the_status_band_is_unchanged(status, ok):
    seen, fake = _send_capture(status)
    with patch.dict(os.environ, ENV), patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", fake):
        assert a.send_webhook("n8n", "x") is ok


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed_and_is_a_failed_send(status):
    seen, fake = _send_capture(status, {"location": "https://other.example.com/x"})
    with patch.dict(os.environ, ENV), patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", fake):
        assert a.send_webhook("n8n", "x") is False
    assert seen["calls"] == 1


def test_an_http_target_is_refused_before_any_connection():
    with patch.dict(os.environ, {"WEBHOOK_TARGETS": "n8n=http://hooks.example.com/abc"}), \
         patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), \
         patch.object(hc, "_send", side_effect=AssertionError("connected")):
        assert a.send_webhook("n8n", "x") is False


@pytest.mark.parametrize("ip", ["10.0.0.5", "127.0.0.1", "192.168.1.10", "100.64.0.1", "169.254.169.254", "64:ff9b::7f00:1", "::7f00:1"])
def test_a_private_or_blocked_target_never_connects(ip):
    with patch.dict(os.environ, ENV), patch.object(hc.socket, "getaddrinfo", return_value=_addr(ip)), \
         patch.object(hc, "_send", side_effect=AssertionError("connected")):
        assert a.send_webhook("n8n", "x") is False


def test_a_listed_private_target_connects_only_through_the_allow_list(monkeypatch):
    seen, fake = _send_capture(200)
    with patch.dict(os.environ, ENV), patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")), patch.object(hc, "_send", fake):
        assert a.send_webhook("n8n", "x") is False and "calls" not in seen
        monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.5")
        assert a.send_webhook("n8n", "x") is True and seen["calls"] == 1


def test_the_counters_key_is_the_target_name_cleaned():
    rows = []
    with patch.dict(os.environ, {"WEBHOOK_TARGETS": "my hook/1=https://hooks.example.com/a"}), \
         patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")), patch.object(hc, "_store_increment", lambda *x: rows.append(x)):
        assert a.send_webhook("my hook/1", "x") is False
    assert rows and all(r[0] == "webhook:myhook1" and r[3] == "owner" for r in rows)


def test_no_other_sender_in_the_module_changed_its_transport():
    src = open(a.__file__, encoding="utf-8").read()
    assert src.count("http_client.request(") == 1 and src.count("requests.post(") >= 3     # slack, crm, calendar and the rest stay on requests
