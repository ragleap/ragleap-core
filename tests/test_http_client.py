"""
Tests for core/http_client.py (the shared outbound HTTP client; no caller uses it yet).

Isolated lab: no test reaches the internet. A real HTTP/HTTPS server runs on 127.0.0.1 inside the test process. Names are
resolved by a fake resolver, and the connection function is replaced where a test needs a "public" address to land on the
local server. The point of those tests is what the client DECIDED (which address it resolved, which it connected to,
what it refused), not what the network did.
"""
import datetime
import http.server
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time

import pytest

from core import http_client as hc

PUBLIC_IP = "93.184.216.34"
METADATA_IP = "169.254.169.254"


# ---- local lab ----

class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _reply(self, code=200, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        self.server.seen.append({"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                 "body": body})
        if self.path.startswith("/redir/"):
            # the target comes from the server's own table, never from the request
            code, to = self.server.redirects[self.path[7:]]
            return self._reply(code, b"", {"Location": to})
        if self.path == "/big":
            return self._reply(200, b"x" * 200000)
        if self.path == "/slow":
            time.sleep(1.5)
            return self._reply(200, b"late")
        if self.path == "/json":
            return self._reply(200, b'{"a": 1}', {"Content-Type": "application/json"})
        return self._reply(200, b"hello")

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = _handle


def _serve(tls_context=None):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.seen = []
    srv.redirects = {}
    if tls_context is not None:
        srv.socket = tls_context.wrap_socket(srv.socket, server_side=True)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


@pytest.fixture
def server():
    srv = _serve()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def second_server():
    srv = _serve()
    yield srv
    srv.shutdown()
    srv.server_close()


class _MemoryStore:
    """Stands in for the table http_destination_counters, so these tests need no database."""

    def __init__(self):
        self.rows = {}

    def increment(self, caller, host, reason, trust):
        key = (caller, host, reason, trust)
        if key not in self.rows and len(self.rows) >= hc.COUNT_MAX_KEYS:
            key = (caller, "(other)", reason, trust)
        r = self.rows.setdefault(key, [0, "2026-12-08T00:00:00Z", "2026-12-08T00:00:00Z"])
        r[0] += 1

    def read(self):
        rows = [{"caller": k[0], "host": k[1], "reason": k[2], "trust": k[3], "count": v[0], "first": v[1], "last": v[2]}
                for k, v in self.rows.items()]
        return sorted(rows, key=lambda r: (-r["count"], r["caller"], r["host"], r["reason"], r["trust"]))


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    store = _MemoryStore()
    monkeypatch.setattr(hc, "_store_increment", store.increment)
    monkeypatch.setattr(hc, "_store_rows", store.read)
    monkeypatch.setattr(hc, "_store_clear", store.rows.clear)
    hc._reset_warnings()
    events = []
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: events.append((event, f)))
    return events


def _redir(srv, code, to):
    key = str(len(srv.redirects))
    srv.redirects[key] = (code, to)
    return "/redir/" + key


def _url(srv, path="/"):
    return "http://127.0.0.1:%d%s" % (srv.server_address[1], path)


def _req(*a, **k):
    k.setdefault("purpose", "test")
    k.setdefault("trust", "owner")  # the default of the module is "untrusted"; most tests are about owner-configured URLs
    return hc.request(*a, **k)


def _no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a connection was opened")
    monkeypatch.setattr(hc, "_open", boom)


# ---- address classes ----

@pytest.mark.parametrize("ip,expected", [
    ("8.8.8.8", ("public", "")), ("2606:4700::1111", ("public", "")),
    ("10.0.0.1", ("private", "")), ("192.168.1.5", ("private", "")), ("172.16.0.9", ("private", "")),
    ("127.0.0.1", ("private", "")), ("::1", ("private", "")), ("100.64.0.1", ("private", "")), ("fd00::1", ("private", "")),
    ("::ffff:10.0.0.1", ("private", "")),
    # the deprecated IPv4-compatible form ::a.b.c.d and NAT64 around a private address: is_global says True for these
    ("::a9fe:a9fe", ("blocked", "blocked_metadata")), ("::7f00:1", ("private", "")), ("::a00:1", ("private", "")),
    ("::808:808", ("public", "")), ("64:ff9b::7f00:1", ("private", "")), ("64:ff9b::808:808", ("public", "")),
    ("2001::1", ("blocked", "blocked_other")),
    ("169.254.169.254", ("blocked", "blocked_metadata")), ("fd00:ec2::254", ("blocked", "blocked_metadata")),
    ("100.100.100.200", ("blocked", "blocked_metadata")), ("168.63.129.16", ("blocked", "blocked_metadata")),
    ("::ffff:169.254.169.254", ("blocked", "blocked_metadata")), ("64:ff9b::a9fe:a9fe", ("blocked", "blocked_metadata")),
    ("2002:a9fe:a9fe::1", ("blocked", "blocked_metadata")),
    ("169.254.1.1", ("blocked", "blocked_link_local")), ("fe80::1", ("blocked", "blocked_link_local")),
    ("fe80::1%eth0", ("blocked", "blocked_link_local")),
    ("0.0.0.0", ("blocked", "blocked_other")), ("::", ("blocked", "blocked_other")), ("224.0.0.1", ("blocked", "blocked_other")),
    ("ff02::1", ("blocked", "blocked_other")), ("255.255.255.255", ("blocked", "blocked_other")),
    ("240.0.0.1", ("blocked", "blocked_other")), ("2001:0:4136:e378:8000:63bf:3fff:fdd2", ("blocked", "blocked_other")),
])
def test_address_classes(ip, expected):
    assert hc.classify(ip) == expected


def test_every_refusal_reason_has_its_own_text():
    assert len(set(hc.REASONS.values())) == len(hc.REASONS)


# ---- URL rules ----

@pytest.mark.parametrize("url,code", [
    ("", "url"), ("http://exa mple.com/", "url"), ("https://a.example/\r\nX: y", "url"), ("https://[::1/", "url"),
    ("https://" + "a" * 2100 + ".example/", "url"),
    ("ftp://example.com/", "scheme"), ("file:///etc/passwd", "scheme"), ("example.com/path", "scheme"),
    ("https://user:pw@example.com/", "creds"), ("https://user@example.com/", "creds"),
    ("https:///path", "host"), ("https://example.com:0/", "host"),
])
def test_bad_urls_are_refused_before_any_lookup(monkeypatch, url, code):
    monkeypatch.setattr(hc, "_resolve", lambda *a: (_ for _ in ()).throw(AssertionError("a lookup was made")))
    _no_network(monkeypatch)
    with pytest.raises(hc.Refused) as e:
        _req("GET", url)
    assert e.value.code == code and e.value.reason == hc.REASONS[code]


def test_http_needs_the_caller_to_allow_it(monkeypatch):
    _no_network(monkeypatch)
    with pytest.raises(hc.Refused) as e:
        _req("GET", "http://127.0.0.1:1/")
    assert e.value.code == "scheme"


def test_bad_method_and_bad_headers_are_refused(monkeypatch):
    _no_network(monkeypatch)
    with pytest.raises(hc.Refused) as e:
        _req("TRACE", "https://example.com/")
    assert e.value.code == "method"
    for bad in ({"X-A": "b\r\nX-Injected: 1"}, {"Bad Name": "1"}, {"Accept-Encoding": "gzip"},
                {"Content-Length": "5"}, {"Proxy-Authorization": "x"}, {"": "1"}):
        with pytest.raises(hc.Refused) as e:
            _req("GET", "https://example.com/", headers=bad)
        assert e.value.code == "header"
    # Host is the one reserved header an "owner" caller may set (PR 1d): the other levels are refused, see test_http_client_host_header.py
    for level in ("user_influenced", "untrusted"):
        with pytest.raises(hc.Refused) as e:
            _req("GET", "https://example.com/", headers={"Host": "evil.example"}, trust=level)
        assert e.value.code == "header"


# ---- metadata and link-local: blocked whatever the settings ----

@pytest.mark.parametrize("policy,allow", [("warn", ""), ("enforce", ""), ("enforce", "169.254.169.254,169.254.0.0/16,metadata.example"),
                                          ("warn", "169.254.169.254")])
def test_metadata_is_always_blocked_and_nothing_is_sent(monkeypatch, lab, policy, allow):
    monkeypatch.setenv(hc.POLICY_ENV, policy)
    monkeypatch.setenv(hc.ALLOW_ENV, allow)
    _no_network(monkeypatch)
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", ("169.254.169.254", port))])
    for url in ("http://169.254.169.254/latest/meta-data/", "https://metadata.example/", "http://[::ffff:169.254.169.254]/"):
        with pytest.raises(hc.Refused) as e:
            _req("GET", url, allow_http=True, purpose="t")
        assert e.value.code == "blocked_metadata"
    assert all(ev == "http_destination_blocked" and f["reason"] == "blocked_metadata" for ev, f in lab) and len(lab) == 3


def test_link_local_and_unspecified_have_their_own_reasons(monkeypatch):
    _no_network(monkeypatch)
    for ip, code in (("169.254.7.7", "blocked_link_local"), ("0.0.0.0", "blocked_other"), ("224.0.0.1", "blocked_other")):
        with pytest.raises(hc.Refused) as e:
            _req("GET", "http://%s/" % ip, allow_http=True)
        assert e.value.code == code


def test_one_bad_address_among_good_ones_refuses_the_whole_name(monkeypatch):
    _no_network(monkeypatch)
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", (PUBLIC_IP, port)), (2, 1, 6, "", (METADATA_IP, port))])
    with pytest.raises(hc.Refused) as e:
        _req("GET", "https://two-faced.example/")
    assert e.value.code == "blocked_metadata"


# ---- rebinding: resolve once, connect to the address that was checked ----

def test_the_name_is_resolved_once_and_the_connection_goes_to_the_checked_address(monkeypatch, server):
    calls, opened = [], []

    def resolver(host, port):
        calls.append(host)
        ip = PUBLIC_IP if len(calls) == 1 else METADATA_IP  # a second lookup would be the rebinding trick
        return [(2, 1, 6, "", (ip, port))]

    def opener(ip, port, timeout):
        opened.append(ip)
        return socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout)

    monkeypatch.setattr(hc, "_resolve", resolver)
    monkeypatch.setattr(hc, "_open", opener)
    r = _req("GET", "http://rebind.example/x", allow_http=True)
    assert r.status == 200 and r.body == b"hello"
    assert calls == ["rebind.example"] and opened == [PUBLIC_IP] and r.address == PUBLIC_IP
    assert server.seen[0]["headers"]["host"] == "rebind.example"


def test_each_redirect_hop_is_resolved_and_checked_again(monkeypatch, server):
    answers = {"first.example": PUBLIC_IP, "second.example": METADATA_IP}
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", (answers[host], port))])
    monkeypatch.setattr(hc, "_open", lambda ip, port, timeout: socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout))
    with pytest.raises(hc.Refused) as e:
        _req("GET", "http://first.example" + _redir(server, 302, "http://second.example/"), allow_http=True, max_redirects=3)
    assert e.value.code == "blocked_metadata"
    assert len(server.seen) == 1  # only the first hop was sent


def test_the_addresses_of_a_name_are_tried_in_order(monkeypatch, server):
    tried = []

    def opener(ip, port, timeout):
        tried.append(ip)
        if ip == "93.184.216.35":
            raise OSError("down")
        return socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout)

    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", ("93.184.216.35", port)), (2, 1, 6, "", (PUBLIC_IP, port))])
    monkeypatch.setattr(hc, "_open", opener)
    assert _req("GET", "http://multi.example/", allow_http=True).address == PUBLIC_IP
    assert tried == ["93.184.216.35", PUBLIC_IP]


def test_no_address_reachable_is_a_connect_failure_not_a_refusal(monkeypatch):
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", (PUBLIC_IP, port))])
    monkeypatch.setattr(hc, "_open", lambda *a: (_ for _ in ()).throw(OSError("secret detail from the library")))
    with pytest.raises(hc.Failed) as e:
        _req("GET", "https://down.example/")
    assert e.value.code == "connect" and "secret" not in str(e.value)


def test_an_unresolvable_name_is_a_failure(monkeypatch):
    monkeypatch.setattr(hc, "_resolve", lambda *a: (_ for _ in ()).throw(socket.gaierror("no")))
    with pytest.raises(hc.Failed) as e:
        _req("GET", "https://nowhere.example/")
    assert e.value.code == "no_resolve"


# ---- private destinations: warn first, then an allow list ----

def test_warn_mode_is_the_default_and_allows_private_with_one_audit_line_and_every_call_counted(server, lab):
    assert hc.private_policy() == "warn"
    for _ in range(3):
        assert _req("GET", _url(server), allow_http=True, purpose="erp").body == b"hello"
    lines = [f for ev, f in lab if ev == "http_private_destination"]
    assert len(lines) == 1 and lines[0]["host"] == "127.0.0.1" and lines[0]["purpose"] == "erp"
    assert lines[0]["reason"] == "private_warn" and lines[0]["trust"] == "owner"
    assert "path" not in lines[0] and "url" not in lines[0]
    # the log line is rate limited, the counter is not
    assert hc.counters() == [{"caller": "erp", "host": "127.0.0.1", "reason": "private_warn", "trust": "owner", "count": 3,
                              "first": hc.counters()[0]["first"], "last": hc.counters()[0]["last"]}]


def test_enforce_refuses_private_unless_listed(monkeypatch, server, lab):
    monkeypatch.setenv(hc.POLICY_ENV, "enforce")
    with pytest.raises(hc.Refused) as e:
        _req("GET", _url(server), allow_http=True)
    assert e.value.code == "private_refused" and server.seen == []
    assert [ev for ev, f in lab if ev == "http_destination_blocked" and f["reason"] == "private_refused"]
    for allow in ("127.0.0.1", "127.0.0.0/8", "10.0.0.0/8, 127.0.0.1", "127.0.0.1/32"):
        monkeypatch.setenv(hc.ALLOW_ENV, allow)
        assert _req("GET", _url(server), allow_http=True).status == 200
    monkeypatch.setenv(hc.ALLOW_ENV, "10.0.0.0/8,192.168.0.1")
    with pytest.raises(hc.Refused):
        _req("GET", _url(server), allow_http=True)


def test_any_unrecognised_policy_value_means_enforce(monkeypatch, server):
    for value in ("enforce", "ENFORCE", "banana", "off", "false", "0", "no"):
        monkeypatch.setenv(hc.POLICY_ENV, value)
        assert hc.private_policy() == "enforce"
        with pytest.raises(hc.Refused):
            _req("GET", _url(server), allow_http=True)
    for value in ("", "warn", " WARN "):
        monkeypatch.setenv(hc.POLICY_ENV, value)
        assert hc.private_policy() == "warn"


def test_a_host_name_on_the_allow_list_matches_that_name_only(monkeypatch, server):
    monkeypatch.setenv(hc.POLICY_ENV, "enforce")
    monkeypatch.setenv(hc.ALLOW_ENV, "erp.internal")
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", ("10.0.0.5", port))])
    monkeypatch.setattr(hc, "_open", lambda ip, port, timeout: socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout))
    assert _req("GET", "http://erp.internal/", allow_http=True).status == 200
    assert _req("GET", "http://ERP.INTERNAL./", allow_http=True).status == 200
    with pytest.raises(hc.Refused) as e:
        _req("GET", "http://other.internal/", allow_http=True)
    assert e.value.code == "private_refused"


def test_an_ip_entry_must_cover_every_private_address_of_a_name(monkeypatch, server):
    monkeypatch.setenv(hc.POLICY_ENV, "enforce")
    monkeypatch.setenv(hc.ALLOW_ENV, "10.0.0.5")
    monkeypatch.setattr(hc, "_open", lambda ip, port, timeout: socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout))
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", ("10.0.0.5", port)), (2, 1, 6, "", ("10.0.0.6", port))])
    with pytest.raises(hc.Refused):
        _req("GET", "http://mixed.example/", allow_http=True)
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", ("10.0.0.5", port))])
    assert _req("GET", "http://mixed.example/", allow_http=True).status == 200


def test_a_public_destination_needs_no_list_in_enforce_mode(monkeypatch, server):
    monkeypatch.setenv(hc.POLICY_ENV, "enforce")
    monkeypatch.setattr(hc, "_resolve", lambda host, port: [(2, 1, 6, "", (PUBLIC_IP, port))])
    monkeypatch.setattr(hc, "_open", lambda ip, port, timeout: socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout))
    assert _req("GET", "http://public.example/", allow_http=True).status == 200


# ---- redirects ----

def test_redirects_are_not_followed_by_default(server):
    with pytest.raises(hc.Failed) as e:  # a named failure, never an empty body
        _req("GET", _url(server, _redir(server, 302, "/json")), allow_http=True)
    assert e.value.code == "redirect_not_followed" and "redirect" in e.value.reason and len(server.seen) == 1


def test_same_origin_redirects_are_followed_up_to_the_limit(server):
    r = _req("GET", _url(server, _redir(server, 302, "/json")), allow_http=True, max_redirects=1)
    assert r.status == 200 and r.json() == {"a": 1}
    with pytest.raises(hc.Refused) as e:
        _req("GET", _url(server, _redir(server, 302, _redir(server, 302, "/json"))), allow_http=True, max_redirects=1)
    assert e.value.code == "redirect_limit"


def test_a_redirect_without_a_location_is_refused(server):
    with pytest.raises(hc.Refused) as e:
        _req("GET", _url(server, _redir(server, 302, "")), allow_http=True, max_redirects=2)
    assert e.value.code == "redirect_missing"


def test_a_redirect_to_metadata_is_refused_before_it_is_sent(server):
    with pytest.raises(hc.Refused) as e:
        _req("GET", _url(server, _redir(server, 302, "http://169.254.169.254/latest/")), allow_http=True, max_redirects=3)
    assert e.value.code == "blocked_metadata" and len(server.seen) == 1


def test_a_cross_origin_redirect_drops_the_callers_headers(server, second_server):
    to = _url(second_server, "/echo")
    _req("GET", _url(server, _redir(server, 302, to)), allow_http=True, max_redirects=2,
               headers={"Authorization": "Bearer top-secret", "X-Api-Key": "k", "Cookie": "s=1", "Accept": "application/json"})
    got = second_server.seen[0]["headers"]
    assert "authorization" not in got and "x-api-key" not in got and "cookie" not in got and got["accept"] == "application/json"
    assert server.seen[0]["headers"]["authorization"] == "Bearer top-secret"


def test_a_same_origin_redirect_keeps_the_callers_headers(server):
    _req("GET", _url(server, _redir(server, 302, "/echo")), allow_http=True, max_redirects=2, headers={"Authorization": "Bearer t"})
    assert server.seen[1]["headers"]["authorization"] == "Bearer t"


def test_post_redirect_rules(server, second_server):
    # 303 (and 302 after POST) become GET without the body; 307 keeps the method and body on the same origin; a body never
    # travels to another origin.
    _req("POST", _url(server, _redir(server, 303, "/echo")), allow_http=True, max_redirects=2, json={"a": 1})
    assert server.seen[1]["method"] == "GET" and server.seen[1]["body"] == b""
    _req("POST", _url(server, _redir(server, 307, "/echo")), allow_http=True, max_redirects=2, json={"a": 1})
    assert server.seen[3]["method"] == "POST" and json.loads(server.seen[3]["body"]) == {"a": 1}
    with pytest.raises(hc.Refused) as e:
        _req("POST", _url(server, _redir(server, 307, _url(second_server, "/echo"))), allow_http=True, max_redirects=2, json={"a": 1})
    assert e.value.code == "redirect_body" and second_server.seen == []


# ---- bodies, caps, time, environment ----

def test_json_body_headers_and_response_helpers(server):
    r = _req("POST", _url(server, "/json"), allow_http=True, json={"q": "x"}, headers={"X-Test": "1"})
    seen = server.seen[0]
    assert json.loads(seen["body"]) == {"q": "x"} and seen["headers"]["content-type"] == "application/json"
    assert seen["headers"]["x-test"] == "1" and seen["headers"]["accept-encoding"] == "identity"
    assert seen["headers"]["user-agent"].startswith("RagLeap/") and r.ok and r.json() == {"a": 1} and r.text() == '{"a": 1}'
    _req("PUT", _url(server), allow_http=True, data="plain")
    assert server.seen[1]["body"] == b"plain"
    assert _req("HEAD", _url(server), allow_http=True).body == b""


def test_a_response_over_the_cap_is_a_failure(server):
    with pytest.raises(hc.Failed) as e:
        _req("GET", _url(server, "/big"), allow_http=True, max_bytes=1000)
    assert e.value.code == "too_large"
    assert len(_req("GET", _url(server, "/big"), allow_http=True, max_bytes=300000).body) == 200000


def test_a_slow_destination_times_out_with_its_own_reason(server):
    t = time.monotonic()
    with pytest.raises(hc.Failed) as e:
        _req("GET", _url(server, "/slow"), allow_http=True, timeout=0.3)
    assert e.value.code == "timeout" and time.monotonic() - t < 1.4


def test_proxy_settings_in_the_environment_are_ignored(monkeypatch, server):
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    assert _req("GET", _url(server), allow_http=True).status == 200


def test_a_garbage_answer_is_a_protocol_failure_without_library_text():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        c, _ = srv.accept()
        c.recv(4096)
        c.sendall(b"NOT HTTP AT ALL\r\n\r\n")
        c.close()

    threading.Thread(target=serve, daemon=True).start()
    with pytest.raises(hc.Failed) as e:
        _req("GET", "http://127.0.0.1:%d/" % srv.getsockname()[1], allow_http=True)
    srv.close()
    assert e.value.code == "protocol" and e.value.reason == hc.REASONS["protocol"]


# ---- TLS: the hostname is kept for verification while the connection goes to the pinned address ----

def _make_cert(tmp_path, names):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / ("%s.pem" % names[0]), tmp_path / ("%s.key" % names[0])
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(cert_path), str(key_path)


def _tls_lab(monkeypatch, tmp_path, cert_names, host):
    cert, key = _make_cert(tmp_path, cert_names)
    server_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    server_ctx.load_cert_chain(cert, key)
    srv = _serve(server_ctx)
    client_ctx = ssl.create_default_context(cafile=cert)
    monkeypatch.setattr(hc, "_tls_context", lambda: client_ctx)
    monkeypatch.setattr(hc, "_resolve", lambda h, port: [(2, 1, 6, "", (PUBLIC_IP, port))])
    monkeypatch.setattr(hc, "_open", lambda ip, port, timeout: socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=timeout))
    return srv


def test_tls_is_verified_against_the_hostname_not_the_address(monkeypatch, tmp_path):
    srv = _tls_lab(monkeypatch, tmp_path, ["good.test"], "good.test")
    try:
        r = _req("GET", "https://good.test/json")
        assert r.status == 200 and r.json() == {"a": 1} and r.address == PUBLIC_IP
        assert srv.seen[0]["headers"]["host"] == "good.test"
        with pytest.raises(hc.Failed) as e:  # same server, but the caller asks for a name the certificate does not cover
            _req("GET", "https://other.test/")
        assert e.value.code == "tls"
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_certificate_the_system_does_not_trust_is_a_tls_failure(monkeypatch, tmp_path):
    srv = _tls_lab(monkeypatch, tmp_path, ["good.test"], "good.test")
    monkeypatch.setattr(hc, "_tls_context", lambda: ssl.create_default_context())
    try:
        with pytest.raises(hc.Failed) as e:
            _req("GET", "https://good.test/")
        assert e.value.code == "tls" and srv.seen == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_https_to_http_redirect_is_refused(monkeypatch, tmp_path):
    srv = _tls_lab(monkeypatch, tmp_path, ["good.test"], "good.test")
    try:
        with pytest.raises(hc.Refused) as e:
            _req("GET", "https://good.test" + _redir(srv, 302, "http://good.test/"), allow_http=True, max_redirects=2)
        assert e.value.code == "redirect_downgrade"
    finally:
        srv.shutdown()
        srv.server_close()


# ---- shape of the module ----

def test_the_module_uses_only_the_standard_library_for_the_connection():
    src = open(os.path.join(os.path.dirname(hc.__file__), "http_client.py"), encoding="utf-8").read()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"^\s*(import|from)\s+(requests|urllib\.request|urllib3|httpx|aiohttp)\b", code, re.M)
    assert "getproxies" not in code and "trust_env" not in code
    # the proxy variable names appear only to NOTE that one is set (never to use it)
    start = code.index("def _note_proxy_variables")
    note = code[start:code.index("\ndef ", start + 10)]
    assert code.count("PROXY_VARIABLES") == 2 and "PROXY_VARIABLES" in note and "proxies=" not in code


ALLOWED_USERS = ["channels/whatsapp/documents.py", "core/action_senders.py", "core/api.py", "core/court_sender.py", "core/diagnostics.py", "core/http_adapter.py", "core/integrations/rest_api.py", "core/integrations/woocommerce_connector.py", "core/mcp_client.py", "core/page_fetch.py", "core/smtp_transport.py", "core/workflows.py"]  # api.py and diagnostics.py only read counters; each caller PR adds its file here ON PURPOSE


def test_only_the_listed_callers_use_the_client():
    root = os.path.dirname(os.path.dirname(hc.__file__))
    users = []
    for base in ("core", "channels", "scripts"):
        for d, _, files in os.walk(os.path.join(root, base)):
            for f in files:
                if f.endswith(".py") and f != "http_client.py":
                    s = open(os.path.join(d, f), encoding="utf-8").read()
                    if re.search(r"(from core import http_client|import core\.http_client|from core\.http_client)", s):
                        users.append(os.path.relpath(os.path.join(d, f), root))
    assert sorted(users) == ALLOWED_USERS, "moving a caller over is a separate, reviewed change: %s" % users
    api_src = open(os.path.join(root, "core", "api.py"), encoding="utf-8").read()
    # api.py reads the counters and the policy; it never sends a request through the client
    assert not re.search(r"core_http_client\.(request|check_url|_open|_send)", api_src)
    diagnostics_src = open(os.path.join(root, "core", "diagnostics.py"), encoding="utf-8").read()
    # The diagnostics bundle reads counters only; it must not make or validate requests.
    assert "http_client.counters()" in diagnostics_src
    assert not re.search(r"http_client\.(request|check_url|_open|_send)", diagnostics_src)


# ---- untrusted callers, counters, the purpose ----

def test_the_purpose_is_required(monkeypatch):
    _no_network(monkeypatch)
    for bad in ("", "  ", None):
        with pytest.raises(hc.Refused) as e:
            hc.request("GET", "https://example.com/", purpose=bad)
        assert e.value.code == "purpose"
    # no default at all: leaving it out is a TypeError at the call, so an aliased or forgotten call fails when it runs
    with pytest.raises(TypeError):
        hc.request("GET", "https://example.com/")
    with pytest.raises(TypeError):
        hc.check_url("https://example.com/")
    import inspect
    for fn in (hc.request, hc.check_url):
        p = inspect.signature(fn).parameters["purpose"]
        assert p.default is inspect.Parameter.empty and p.kind is inspect.Parameter.KEYWORD_ONLY


@pytest.mark.parametrize("level", ["user_influenced", "untrusted"])
def test_a_caller_that_is_not_owner_gets_enforce_even_when_the_setting_is_warn(monkeypatch, server, lab, level):
    assert hc.private_policy() == "warn"
    with pytest.raises(hc.Refused) as e:
        _req("GET", _url(server), allow_http=True, purpose="page", trust=level)
    assert e.value.code == "private_refused" and server.seen == []
    assert [c["reason"] for c in hc.counters()] == ["private_refused"]
    monkeypatch.setenv(hc.ALLOW_ENV, "127.0.0.1")  # the owner's list still opens a named destination for it
    r = _req("GET", _url(server), allow_http=True, purpose="page", trust=level)
    assert r.status == 200 and {(c["reason"], c["trust"]) for c in hc.counters()} == {("private_refused", level), ("private_allowed", level)}
    assert [f for ev, f in lab if ev == "http_private_destination"][-1]["trust"] == level


def test_a_caller_that_forgets_the_trust_level_fails_closed(server):
    with pytest.raises(hc.Refused) as e:  # no trust= : the default is "untrusted", so the private test server is refused
        hc.request("GET", _url(server), allow_http=True, purpose="forgot")
    assert e.value.code == "private_refused" and server.seen == []
    assert [(c["reason"], c["trust"]) for c in hc.counters()] == [("private_refused", "untrusted")]


def test_check_url_has_the_same_closed_default(server):
    with pytest.raises(hc.Refused) as e:  # called without trust=: "untrusted"
        hc.check_url(_url(server), purpose="forgot", allow_http=True)
    assert e.value.code == "private_refused"
    assert hc.check_url(_url(server), purpose="ok", allow_http=True, trust="owner").klass == "private"


@pytest.mark.parametrize("bad", ["", "trusted", "OWNER", None, True, "owner "])
def test_an_unknown_trust_level_is_refused(monkeypatch, bad):
    _no_network(monkeypatch)
    with pytest.raises(hc.Refused) as e:
        hc.request("GET", "https://example.com/", purpose="t", trust=bad)
    assert e.value.code == "trust"


def test_every_caller_that_is_not_owner_never_reaches_metadata_either(monkeypatch):
    _no_network(monkeypatch)
    for level in hc.TRUST_LEVELS:
        with pytest.raises(hc.Refused) as e:
            _req("GET", "http://169.254.169.254/", allow_http=True, trust=level)
        assert e.value.code == "blocked_metadata"


def test_counters_are_kept_per_caller_host_and_reason(monkeypatch, server):
    _no_network(monkeypatch)
    for _ in range(2):
        with pytest.raises(hc.Refused):
            _req("GET", "http://169.254.169.254/x?token=SECRET", allow_http=True, purpose="a")
    with pytest.raises(hc.Refused):
        _req("GET", "http://169.254.169.254/", allow_http=True, purpose="b")
    rows = hc.counters()
    assert [(r["caller"], r["host"], r["reason"], r["count"]) for r in rows] == [
        ("a", "169.254.169.254", "blocked_metadata", 2), ("b", "169.254.169.254", "blocked_metadata", 1)]
    assert "SECRET" not in json.dumps(rows) and "token" not in json.dumps(rows) and "/x" not in json.dumps(rows)


def test_the_counters_are_bounded(monkeypatch):
    _no_network(monkeypatch)
    monkeypatch.setattr(hc, "COUNT_MAX_KEYS", 3)
    for i in range(10):
        with pytest.raises(hc.Refused):
            _req("GET", "http://169.254.169.%d/" % (i + 1), allow_http=True)
    rows = hc.counters()
    assert len(rows) <= 4 and sum(r["count"] for r in rows) == 10 and any(r["host"] == "(other)" for r in rows)


def test_a_failing_counter_never_stops_a_request_and_warns_once(monkeypatch, server, caplog):
    def boom(*a):
        raise RuntimeError("the database is down: secret detail")
    monkeypatch.setattr(hc, "_store_increment", boom)
    hc._store_warned[0] = False
    with caplog.at_level("WARNING", logger=hc.logger.name):
        assert _req("GET", _url(server), allow_http=True).status == 200
        assert _req("GET", _url(server), allow_http=True).status == 200
    warnings = [r.getMessage() for r in caplog.records if "counter" in r.getMessage()]
    assert len(warnings) == 1 and "RuntimeError" in warnings[0] and "secret" not in warnings[0]


def test_counters_read_failure_is_an_empty_list_not_an_error(monkeypatch):
    monkeypatch.setattr(hc, "_store_rows", lambda: (_ for _ in ()).throw(RuntimeError("no table")))
    assert hc.counters() == []


def test_every_reason_the_client_can_report_is_in_the_enum():
    # alerts and dashboards are built on the two event names and the reason field: a new reason must be added here on purpose
    assert set(hc.COUNT_ONLY_REASONS).isdisjoint(hc.REASONS)
    assert set(hc.COUNT_ONLY_REASONS) == {"private_warn", "private_allowed"}
    src = open(hc.__file__, encoding="utf-8").read()
    used = set(re.findall(r'(?:Refused|Failed)\("([a-z_]+)"\)', src))
    assert used <= set(hc.REASONS), used - set(hc.REASONS)
    assert set(re.findall(r'audit\.emit\("([a-z_]+)"', src)) == {"http_destination_blocked", "http_private_destination"}


def test_the_counters_route_is_admin_only_and_read_only(monkeypatch):
    from fastapi.testclient import TestClient
    from core import api, permissions
    assert [r for r in permissions.RULES if r[1] == "/http-client/counters"] == [("GET", "/http-client/counters", "admin")]
    monkeypatch.setattr(api, "RAGLEAP_API_KEY", "boot-key")
    client = TestClient(api.app)
    hc._count("erp", "10.0.0.5", "private_warn", "owner")
    assert client.get("/http-client/counters").status_code in (401, 403)
    r = client.get("/http-client/counters", headers={"x-api-key": "boot-key"})
    assert r.status_code == 200
    body = r.json()
    assert body["policy"] == "warn" and body["counters"][0]["caller"] == "erp" and body["counters"][0]["reason"] == "private_warn"
    assert client.post("/http-client/counters", headers={"x-api-key": "boot-key"}).status_code in (404, 405)


# ---- review of #1711 / #1715 (Boardy): TLS floor, IP literal, proxy, redirects ----

def test_tls_one_two_is_the_floor_of_the_client_context():
    ctx = hc._tls_context()
    assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True


def _tls_server_for(monkeypatch, tmp_path, names, ip_names=()):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, (list(names) + list(ip_names))[0])])
    now = datetime.datetime.now(datetime.timezone.utc)
    alt = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ip_names]
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(key, hashes.SHA256()))
    cp, kp = tmp_path / "c.pem", tmp_path / "k.pem"
    cp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    kp.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    server_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    server_ctx.load_cert_chain(str(cp), str(kp))
    srv = _serve(server_ctx)
    client_ctx = ssl.create_default_context(cafile=str(cp))
    client_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    monkeypatch.setattr(hc, "_tls_context", lambda: client_ctx)
    monkeypatch.setattr(hc, "_open", lambda ip, port, timeout: socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=timeout))
    return srv


def test_an_https_ip_literal_needs_a_certificate_that_names_the_ip(monkeypatch, tmp_path):
    srv = _tls_server_for(monkeypatch, tmp_path, ["only-a-name.test"], ip_names=["93.184.216.34"])
    try:
        assert _req("GET", "https://93.184.216.34/json").status == 200  # an IP entry in the certificate: verified
    finally:
        srv.shutdown(); srv.server_close()
    srv = _tls_server_for(monkeypatch, tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, ["only-a-name.test"])
    try:
        with pytest.raises(hc.Failed) as e:  # a certificate that only names a DNS name does not cover an IP literal
            _req("GET", "https://93.184.216.34/json")
        assert e.value.code == "tls"
    finally:
        srv.shutdown(); srv.server_close()


def test_a_proxy_variable_is_noted_once_and_never_used(monkeypatch, server, caplog):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp.example:3128")
    hc._proxy_noted[0] = False
    with caplog.at_level("WARNING", logger=hc.logger.name):
        assert _req("GET", _url(server), allow_http=True).status == 200  # the call still goes straight to the destination
        assert _req("GET", _url(server), allow_http=True).status == 200
    notes = [r.getMessage() for r in caplog.records if "proxy" in r.getMessage()]
    assert len(notes) == 1 and "never uses a proxy" in notes[0] and "corp.example" not in notes[0]


def test_no_proxy_variable_means_no_note(monkeypatch, server, caplog):
    for v in hc.PROXY_VARIABLES:
        monkeypatch.delenv(v, raising=False)
    hc._proxy_noted[0] = False
    with caplog.at_level("WARNING", logger=hc.logger.name):
        _req("GET", _url(server), allow_http=True)
    assert not [r for r in caplog.records if "proxy" in r.getMessage()]


def test_a_redirect_that_is_followed_is_still_followed_when_the_caller_opts_in(server):
    assert _req("GET", _url(server, _redir(server, 302, "/json")), allow_http=True, max_redirects=1).json() == {"a": 1}
