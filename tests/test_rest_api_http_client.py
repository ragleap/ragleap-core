"""
PR 2a of the shared HTTP client: the REST connector (core/integrations/rest_api.py) now goes through core/http_client.py.
Before: requests.get with no address check, redirects followed, no size cap, and a user identifier pasted into the endpoint
template as it came. Now: cloud metadata always refused, redirects off, 20 MiB cap, the identifier encoded to ONE value and the
call given a trust level ("owner" for an endpoint an owner configured, "user_influenced" when a user value is in the path or query,
"untrusted" when it is in the host). No test reaches the internet: a real server runs on 127.0.0.1 (a private address, so it is
allowed in warn mode for "owner" and refused for the other levels unless it is on HTTP_PRIVATE_ALLOW).
"""
import http.server
import json
import threading
from types import SimpleNamespace

import pytest

from core import http_client as hc
from core.integrations import rest_api
from core.integrations.rest_api import RestAPIConnector


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.seen.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}})
        if self.path.startswith("/redir"):
            self.send_response(302)
            self.send_header("Location", self.server.redirect_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        code, body = self.server.answers.get(self.path.split("?")[0], (200, b'{"data": [{"id": 1}, {"id": 2}]}'))
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.seen, srv.answers, srv.redirect_to = [], {}, "/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    rows = {}

    def increment(caller, host, reason, trust):
        rows[(caller, host, reason, trust)] = rows.get((caller, host, reason, trust), 0) + 1
    monkeypatch.setattr(hc, "_store_increment", increment)
    monkeypatch.setattr(hc, "_store_rows", lambda: [{"caller": k[0], "host": k[1], "reason": k[2], "trust": k[3], "count": v,
                                                      "first": "", "last": ""} for k, v in rows.items()])
    monkeypatch.setattr(hc, "_store_clear", rows.clear)
    hc._reset_warnings()
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)


def _conn(endpoint, headers=None, key=None):
    return RestAPIConnector(SimpleNamespace(api_endpoint=endpoint, api_headers=headers, api_key=key))


def _url(srv, path="/"):
    return "http://127.0.0.1:%d%s" % (srv.server_address[1], path)


def test_a_good_connection_and_the_normal_data_shapes_still_work(server):
    assert _conn(_url(server)).test_connection() == (True, "Connection successful")
    assert _conn(_url(server)).fetch_data() == [{"id": 1}, {"id": 2}]
    server.answers["/obj"] = (200, b'{"results": [{"a": 1}]}')
    assert _conn(_url(server, "/obj")).fetch_data() == [{"a": 1}]
    server.answers["/lone"] = (200, b'{"x": 1}')
    assert _conn(_url(server, "/lone")).fetch_data() == [{"x": 1}]
    server.answers["/arr"] = (200, b'[1, 2]')
    assert _conn(_url(server, "/arr")).fetch_data() == [1, 2]


@pytest.mark.parametrize("status", [200, 204, 206])
def test_any_successful_http_status_passes_connection_test(server, status):
    server.answers["/status"] = (status, b"")

    assert _conn(_url(server, "/status")).test_connection() == (
        True,
        "Connection successful",
    )


@pytest.mark.parametrize(
    ("body", "type_name"),
    [(b'"not a record list"', "str"), (b"17", "int"), (b"true", "bool")],
)
def test_scalar_json_responses_are_not_silently_treated_as_empty(server, body, type_name):
    server.answers["/scalar"] = (200, body)

    with pytest.raises(
        RuntimeError,
        match="REST API returned unsupported JSON type: " + type_name,
    ):
        _conn(_url(server, "/scalar")).fetch_data()


def test_json_null_is_an_explicit_empty_rest_result(server):
    server.answers["/null"] = (200, b"null")

    assert _conn(_url(server, "/null")).fetch_data() == []


def test_no_content_response_is_an_empty_source_result(server):
    server.answers["/empty"] = (204, b"")

    assert _conn(_url(server, "/empty")).fetch_data() == []


def test_empty_json_body_with_status_200_still_fails(server):
    server.answers["/empty"] = (200, b"")

    with pytest.raises(json.JSONDecodeError):
        _conn(_url(server, "/empty")).fetch_data()


def test_the_api_key_and_headers_are_sent(server):
    _conn(_url(server), headers={"X-Tenant": "7"}, key="k123").fetch_data()
    sent = server.seen[0]["headers"]
    assert sent["authorization"] == "Bearer k123" and sent["x-tenant"] == "7"


def test_adding_the_api_key_does_not_mutate_source_headers(server):
    source_headers = {"X-Tenant": "7"}
    connector = _conn(_url(server), headers=source_headers, key="k123")

    connector.test_connection()
    connector.fetch_data()

    assert source_headers == {"X-Tenant": "7"}
    assert len(server.seen) == 2
    for request in server.seen:
        assert request["headers"]["authorization"] == "Bearer k123"
        assert request["headers"]["x-tenant"] == "7"


def test_calls_are_counted_per_caller_and_a_sync_without_a_user_is_not_untrusted(server):
    _conn(_url(server)).test_connection()
    _conn(_url(server)).fetch_data()
    callers = {(r["caller"], r["reason"], r["trust"]) for r in hc.counters()}
    assert callers == {("rest_api:test", "private_warn", "owner"), ("rest_api:fetch", "private_warn", "owner")}


def test_cloud_metadata_is_refused_with_a_fixed_text_and_nothing_is_sent(monkeypatch):
    monkeypatch.setattr(hc, "_open", lambda *a: (_ for _ in ()).throw(AssertionError("a connection was opened")))
    ok, msg = _conn("http://169.254.169.254/latest/meta-data/").test_connection()
    assert not ok and msg == "Connection failed: " + hc.REASONS["blocked_metadata"]
    with pytest.raises(hc.Refused) as e:
        _conn("http://169.254.169.254/latest/").fetch_data()
    assert e.value.code == "blocked_metadata"


def test_a_redirect_is_not_followed(server):
    server.redirect_to = "http://169.254.169.254/latest/"
    ok, msg = _conn(_url(server, "/redir")).test_connection()
    assert (ok, msg) == (False, "Connection failed: " + hc.REASONS["redirect_not_followed"]) and len(server.seen) == 1
    with pytest.raises(hc.Failed) as e:  # a named failure, not an empty body; some APIs redirect on a trailing slash
        _conn(_url(server, "/redir")).fetch_data()
    assert e.value.code == "redirect_not_followed"


def test_a_bad_status_raises_like_before(server):
    server.answers["/bad"] = (500, b"boom")
    with pytest.raises(RuntimeError, match="API returned status 500"):
        _conn(_url(server, "/bad")).fetch_data()
    assert _conn(_url(server, "/bad")).test_connection() == (False, "API returned status 500")


def test_the_answer_has_a_size_cap(monkeypatch, server):
    server.answers["/big"] = (200, b"[" + b"1," * 5000 + b"1]")
    monkeypatch.setattr(rest_api, "_max_bytes", lambda: 1000)
    with pytest.raises(hc.Failed) as e:
        _conn(_url(server, "/big")).fetch_data()
    assert e.value.code == "too_large"


def test_the_user_identifier_is_encoded_to_one_value_and_the_call_is_user_influenced(monkeypatch, server):
    monkeypatch.setenv(hc.ALLOW_ENV, "127.0.0.1")  # the owner's list opens the private test server for the untrusted call
    evil = "a/b?x=1#frag@evil.example"
    _conn(_url(server, "/users/{{user_id}}")).fetch_data(user_identifier=evil)
    _conn(_url(server, "/u?id={{user_identifier}}")).fetch_data(user_identifier="x y&z=1")
    assert server.seen[0]["path"] == "/users/a%2Fb%3Fx%3D1%23frag%40evil.example"
    assert server.seen[1]["path"] == "/u?id=x%20y%26z%3D1"
    assert {(r["caller"], r["trust"]) for r in hc.counters()} == {("rest_api:fetch_user", "user_influenced")}


def test_an_untrusted_call_may_not_reach_a_private_address_unless_the_owner_listed_it(server):
    assert hc.private_policy() == "warn"  # the setting alone would allow loopback
    with pytest.raises(hc.Refused) as e:
        _conn(_url(server, "/users/{{user_id}}")).fetch_data(user_identifier="42")
    assert e.value.code == "private_refused" and server.seen == []
    # the same endpoint without a user identifier is owner-configured and follows the setting
    assert _conn(_url(server, "/users/7")).fetch_data()


def test_a_header_with_a_line_break_is_refused(server):
    ok, msg = _conn(_url(server), headers={"X-A": "b\r\nX-Injected: 1"}).test_connection()
    assert not ok and msg == "Connection failed: " + hc.REASONS["header"] and server.seen == []


def test_an_unexpected_error_in_test_connection_names_only_its_type():
    ok, msg = RestAPIConnector(SimpleNamespace(api_endpoint=None, api_headers=None, api_key=None)).test_connection()
    assert not ok and msg.startswith("Connection failed: ") and "None" not in msg.replace("NoneType", "")


def test_the_module_no_longer_imports_requests():
    src = open(rest_api.__file__, encoding="utf-8").read()
    assert "import requests" not in src and "requests." not in src


def test_a_placeholder_in_the_host_part_makes_the_call_untrusted_not_user_influenced(monkeypatch, server):
    seen = []
    real = hc.request
    monkeypatch.setattr(rest_api.http_client, "request", lambda *a, **k: (seen.append(k["trust"]), real(*a, **k))[1])
    monkeypatch.setenv(hc.ALLOW_ENV, "127.0.0.1")
    for template, expected in (("http://127.0.0.1:%d/users/{{user_id}}", "user_influenced"),
                               ("http://127.0.0.1:%d/u?id={{user_identifier}}", "user_influenced"),
                               ("http://{{user_id}}:%d/x", "untrusted"),
                               ("http://127.0.0.1.{{user_id}}:%d/x", "untrusted")):
        seen.clear()
        try:
            _conn(template % server.server_address[1]).fetch_data(user_identifier="7")
        except Exception:
            pass  # the second pair has no real host; only the level matters here
        assert seen == [expected], template
    seen.clear()
    _conn(_url(server)).fetch_data()
    assert seen == ["owner"]
