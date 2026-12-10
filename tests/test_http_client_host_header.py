"""
PR 1d (Boardy's review of #1743): a Host header may be set by trust "owner" only, in a plain form. A Host override never changes the
destination: the address that is classified and connected to is always the URL's host. Real server on 127.0.0.1, no internet.
"""
import http.server
import threading

import pytest

from core import http_client as hc


class _H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.hosts.append(self.headers.get_all("Host"))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


@pytest.fixture
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    srv.hosts = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    monkeypatch.setattr(hc, "_store_increment", lambda *a: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    hc._reset_warnings()
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)


def _get(srv, headers, trust):
    return hc.request("GET", "http://127.0.0.1:%d/" % srv.server_address[1], headers=headers, allow_http=True,
                      purpose="t", trust=trust)


def test_an_owner_call_may_set_host_and_the_server_sees_it_and_the_address_is_the_urls(monkeypatch, server):
    opened = []
    real = hc._open
    monkeypatch.setattr(hc, "_open", lambda ip, *a: (opened.append(ip), real(ip, *a))[1])
    for value in ("app.internal.example", "app.internal.example:8443", "10.0.0.7"):
        server.hosts.clear()
        assert _get(server, {"Host": value}, "owner").status == 200
        assert server.hosts == [[value]]            # exactly one Host header, the given one
    assert set(opened) == {"127.0.0.1"}              # the connection went to the URL's address every time


def test_without_a_host_override_the_client_sends_the_url_host(server):
    _get(server, {}, "owner")
    assert server.hosts == [["127.0.0.1:%d" % server.server_address[1]]]


@pytest.mark.parametrize("trust", ["user_influenced", "untrusted"])
def test_the_other_levels_may_not_set_host(monkeypatch, server, trust):
    monkeypatch.setenv(hc.ALLOW_ENV, "127.0.0.1")
    with pytest.raises(hc.Refused) as e:
        _get(server, {"Host": "app.example"}, trust)
    assert e.value.code == "header" and server.hosts == []


@pytest.mark.parametrize("bad", ["a b", "a\r\nX: 1", "user@evil.example", "evil.example/x", "evil.example:", "evil.example:123456",
                                 "", "[::1]", "a_b", "evil.example\n", "x" * 254])
def test_a_host_value_in_another_form_is_refused(server, bad):
    with pytest.raises(hc.Refused) as e:
        _get(server, {"Host": bad}, "owner")
    assert e.value.code == "header" and server.hosts == []


def test_two_host_headers_are_refused(server):
    with pytest.raises(hc.Refused):
        _get(server, {"Host": "a.example", "host": "b.example"}, "owner")
    assert server.hosts == []


def test_the_other_reserved_headers_stay_refused_for_the_owner(server):
    for name in ("Connection", "Accept-Encoding", "Content-Length", "Transfer-Encoding", "Proxy-Authorization"):
        with pytest.raises(hc.Refused):
            _get(server, {name: "x"}, "owner")


def test_a_host_override_does_not_change_what_is_classified(monkeypatch, server):
    # the URL names a metadata address: the Host header cannot turn it into something else, and nothing is opened
    monkeypatch.setattr(hc, "_open", lambda *a: (_ for _ in ()).throw(AssertionError("a connection was opened")))
    with pytest.raises(hc.Refused) as e:
        hc.request("GET", "http://169.254.169.254/", headers={"Host": "app.example"}, allow_http=True, purpose="t", trust="owner")
    assert e.value.code == "blocked_metadata"
    # and a private URL with an "owner" call still follows the policy for the URL's address, whatever Host says
    monkeypatch.setenv(hc.POLICY_ENV, "enforce")
    with pytest.raises(hc.Refused) as e:
        _get(server, {"Host": "public.example"}, "owner")
    assert e.value.code == "private_refused"
