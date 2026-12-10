"""
PR 1d (Boardy's review of #1743): the REST connector's placeholders, paging, limits and the single-page flag.
Placeholders: only the two known ones; an unknown, an unfilled or a missing-identifier case is a named refusal that says WHERE (host or
path/query), because the trust consequence differs. Paging: the connector reads ONE answer, so an API that says "more" fails loudly
unless the owner declared the source single page. Limits are settings read at call time. No test reaches the internet.
"""
import ast
import http.server
import os
import threading
from types import SimpleNamespace

import pytest

from core import http_client as hc
from core.integrations import rest_api
from core.integrations.rest_api import RestAPIConnector, PaginationNotSupported


class _H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"   # close-delimited answers need no Content-Length

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.seen.append(self.path)
        code, body, extra, with_length = self.server.answers.get(self.path.split("?")[0], (200, b"[]", {}, True))
        self.send_response(code)
        for k, v in extra.items():
            self.send_header(k, v)
        if with_length:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    srv.seen, srv.answers = [], {}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    rows = {}

    def inc(caller, host, reason, trust):
        rows[(caller, host, reason, trust)] = rows.get((caller, host, reason, trust), 0) + 1
    monkeypatch.setattr(hc, "_store_increment", inc)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    hc._reset_warnings()
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)


def _conn(endpoint, single_page=False):
    return RestAPIConnector(SimpleNamespace(api_endpoint=endpoint, api_headers=None, api_key=None, single_page=single_page))


def _url(srv, path="/"):
    return "http://127.0.0.1:%d%s" % (srv.server_address[1], path)


def _answer(srv, path, body, headers=None, with_length=True):
    srv.answers[path] = (200, body, headers or {}, with_length)


# ---- placeholders ----

@pytest.mark.parametrize("template, code", [
    ("http://x.example/{{other}}", "placeholder_unknown_path_or_query"),
    ("http://x.example/u?id={{ user_id }}", "placeholder_unknown_path_or_query"),
    ("http://{{tenant}}.example/u", "placeholder_unknown_host"),
    ("http://{{user_id}}.example/{{other}}", "placeholder_unknown_path_or_query"),
    ("http://x.example/{{user_id}", "placeholder_unfilled_path_or_query"),
    ("http://x.{{user_id}.example/u", "placeholder_unfilled_host"),
])
def test_an_unknown_or_broken_placeholder_is_refused_with_its_position(template, code):
    with pytest.raises(hc.Refused) as e:
        rest_api._prepare(template, "42")
    assert e.value.code == code and code in hc.REASONS


@pytest.mark.parametrize("template, identifier, code", [
    ("http://x.example/users/{{user_id}}", None, "identifier_missing_path_or_query"),
    ("http://x.example/users/{{user_id}}", "", "identifier_missing_path_or_query"),
    ("http://x.example/u?id={{user_identifier}}", None, "identifier_missing_path_or_query"),
    ("http://{{user_id}}.example/u", "", "identifier_missing_host"),
])
def test_a_known_placeholder_without_an_identifier_is_refused_not_sent_empty(template, identifier, code):
    with pytest.raises(hc.Refused) as e:
        rest_api._prepare(template, identifier)
    assert e.value.code == code


def test_the_reasons_are_one_per_cause_and_the_texts_name_the_position():
    for pos in ("host", "path_or_query"):
        texts = {hc.REASONS[c + pos] for c in ("placeholder_unknown_", "placeholder_unfilled_", "identifier_missing_")}
        assert len(texts) == 3 and all(pos.split("_")[0] in t for t in texts)


def test_good_templates_give_the_url_and_the_trust_level():
    assert rest_api._prepare("http://x.example/a", None) == ("http://x.example/a", "owner")
    assert rest_api._prepare("http://x.example/a", "7") == ("http://x.example/a", "owner")   # nothing to fill: the owner's endpoint
    assert rest_api._prepare("http://x.example/u/{{user_id}}", "a/b") == ("http://x.example/u/a%2Fb", "user_influenced")
    assert rest_api._prepare("http://x.example/u?i={{user_identifier}}&j={{user_id}}", "7") == (
        "http://x.example/u?i=7&j=7", "user_influenced")
    assert rest_api._prepare("http://{{user_id}}.example/u", "7") == ("http://7.example/u", "untrusted")
    assert rest_api._prepare("http://x.example/{{user_id}}@{{user_id}}", "7")[1] == "user_influenced"
    assert rest_api._prepare("http://h.example/{{user_id}}", "7")[1] == "user_influenced"


def test_a_refused_placeholder_sends_nothing(monkeypatch, server):
    monkeypatch.setattr(hc, "_open", lambda *a: (_ for _ in ()).throw(AssertionError("a connection was opened")))
    with pytest.raises(hc.Refused) as e:
        _conn(_url(server, "/users/{{user_id}}")).fetch_data()
    assert e.value.code == "identifier_missing_path_or_query"
    with pytest.raises(hc.Refused):
        _conn(_url(server, "/users/{{nope}}")).fetch_data(user_identifier="1")


def test_no_caller_passes_a_user_identifier_today():
    """A new caller that passes an identifier must add itself here ON PURPOSE and name its trust level in its PR (the module's default
    is the closed one). Today the sync, the sales analysis and every connector call fetch_data() with nothing or None."""
    ALLOWED = []   # entries: "path:line"
    root = os.path.join(os.path.dirname(__file__), "..")
    found = []
    for base in ("core", "channels"):
        for dirpath, _dirs, files in os.walk(os.path.join(root, base)):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, name)
                tree = ast.parse(open(path, encoding="utf-8").read())
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "fetch_data":
                        empty = all(isinstance(a, ast.Constant) and a.value is None for a in node.args) and not node.keywords
                        if not empty:
                            found.append("%s:%d" % (os.path.relpath(path, root), node.lineno))
    assert found == ALLOWED, found


# ---- paging ----

@pytest.mark.parametrize("key, value", [("next", "https://x/page2"), ("next_page", 2), ("next_page_url", "/p2"),
                                         ("nextPageToken", "abc"), ("has_more", True), ("hasMore", "true")])
def test_a_true_marker_in_the_top_level_object_fails_loudly(server, key, value):
    import json
    _answer(server, "/p", json.dumps({"data": [{"id": 1}], key: value}).encode())
    with pytest.raises(PaginationNotSupported, match="pagination is not supported"):
        _conn(_url(server, "/p")).fetch_data()


@pytest.mark.parametrize("key, value", [("next", None), ("next_page", ""), ("has_more", False), ("hasMore", "false"),
                                         ("next_page_url", [])])
def test_a_false_or_empty_marker_is_fine(server, key, value):
    import json
    _answer(server, "/p", json.dumps({"data": [{"id": 1}], key: value}).encode())
    assert _conn(_url(server, "/p")).fetch_data() == [{"id": 1}]


def test_a_marker_inside_a_record_or_a_nested_object_is_not_a_false_positive(server):
    import json
    _answer(server, "/p", json.dumps({"data": [{"id": 1, "next": "x", "has_more": True}], "meta": {"next": "y", "has_more": True}}).encode())
    assert _conn(_url(server, "/p")).fetch_data() == [{"id": 1, "next": "x", "has_more": True}]
    _answer(server, "/l", json.dumps([{"next": "x", "has_more": True}]).encode())
    assert _conn(_url(server, "/l")).fetch_data() == [{"next": "x", "has_more": True}]


@pytest.mark.parametrize("link", ['<https://x/p2>; rel="next"', '<https://x/p2>; rel=next', '<https://x/p0>; rel="prev", <https://x/p2>; rel="next"',
                                  '<https://x/p2>; title="a"; rel="next"'])
def test_a_link_header_with_rel_next_fails_loudly(server, link):
    _answer(server, "/p", b'[{"id": 1}]', {"Link": link})
    with pytest.raises(PaginationNotSupported):
        _conn(_url(server, "/p")).fetch_data()


def test_a_link_header_without_next_is_fine(server):
    _answer(server, "/p", b'[{"id": 1}]', {"Link": '<https://x/p0>; rel="prev", <https://x/docs>; rel="help"'})
    assert _conn(_url(server, "/p")).fetch_data() == [{"id": 1}]


def test_single_page_lets_a_marked_answer_through(server):
    _answer(server, "/p", b'{"data": [{"id": 1}], "has_more": true}', {"Link": '<https://x/p2>; rel="next"'})
    assert _conn(_url(server, "/p"), single_page=True).fetch_data() == [{"id": 1}]
    with pytest.raises(PaginationNotSupported):
        _conn(_url(server, "/p"), single_page=False).fetch_data()


# ---- limits as settings ----

def test_the_limits_are_settings_with_defaults_and_bounds(monkeypatch):
    assert rest_api._max_bytes() == 20 * 1024 * 1024 and rest_api._total_seconds() == 120
    for raw, mb, sec in (("5", 5, "30"), ("0", 1, "1"), ("9999", 200, "99999"), ("abc", 20, "abc"), ("", 20, "")):
        monkeypatch.setenv("REST_FETCH_MAX_MB", raw)
        monkeypatch.setenv("REST_FETCH_SECONDS", sec)
        assert rest_api._max_bytes() == mb * 1024 * 1024
        assert rest_api._total_seconds() == {"30": 30, "1": 10, "99999": 900}.get(sec, 120)


def test_the_cap_holds_for_an_answer_without_content_length(monkeypatch, server):
    monkeypatch.setattr(rest_api, "_max_bytes", lambda: 1000)
    _answer(server, "/big", b"[" + b"1," * 50000 + b"1]", with_length=False)   # close-delimited, no length announced
    with pytest.raises(hc.Failed) as e:
        _conn(_url(server, "/big")).fetch_data()
    assert e.value.code == "too_large"


def test_the_setting_reaches_the_client(monkeypatch, server):
    seen = {}
    real = hc.request
    monkeypatch.setattr(rest_api.http_client, "request", lambda *a, **k: (seen.update(k), real(*a, **k))[1])
    monkeypatch.setenv("REST_FETCH_MAX_MB", "7")
    monkeypatch.setenv("REST_FETCH_SECONDS", "45")
    _conn(_url(server)).fetch_data()
    assert seen["max_bytes"] == 7 * 1024 * 1024 and seen["total_timeout"] == 45


# ---- string-typed markers (Boardy, after #1776) ----
# The check is by TRUTH of the value, not by type. A string is "no more data" only when it is empty or one of: false, 0, null, none, no
# (any case, spaces ignored); any other string counts as "more data". So "false" and "0" as strings do NOT block a single-page answer,
# and a token or URL string does. Limit: a real continuation token that is literally "0" or "false" would be read as "no more".

@pytest.mark.parametrize("value", ["false", "False", "FALSE", " false ", "null", "None", "no", "", "  "])
def test_a_string_that_means_no_is_not_a_paging_marker(server, value):
    import json
    for key in ("has_more", "hasMore", "next_page", "next", "nextPageToken", "next_page_url"):
        _answer(server, "/s", json.dumps({"data": [{"id": 1}], key: value}).encode())
        assert _conn(_url(server, "/s")).fetch_data() == [{"id": 1}], (key, value)


@pytest.mark.parametrize("value", ["true", "True", "1", "yes", "2", "abc", "https://x/p2", "/p2"])
def test_a_string_that_means_more_is_a_paging_marker(server, value):
    import json
    for key in ("has_more", "hasMore", "next_page", "next", "nextPageToken", "next_page_url"):
        _answer(server, "/s", json.dumps({"data": [{"id": 1}], key: value}).encode())
        with pytest.raises(PaginationNotSupported):
            _conn(_url(server, "/s")).fetch_data()


@pytest.mark.parametrize("value", [1, 2, 1.5, True, ["x"], {"a": 1}])
def test_a_non_empty_non_string_value_is_a_paging_marker(server, value):
    import json
    _answer(server, "/s", json.dumps({"data": [{"id": 1}], "next_page": value}).encode())
    with pytest.raises(PaginationNotSupported):
        _conn(_url(server, "/s")).fetch_data()


# ---- numeric 0 on cursor-type markers (Boardy, after #1783) ----

@pytest.mark.parametrize("key", ["next", "next_page", "next_page_url", "nextPageToken"])
@pytest.mark.parametrize("value", [0, 0.0, "0", " 0 "])
def test_zero_on_a_cursor_marker_is_not_read_as_done_and_has_its_own_failure(server, key, value):
    import json
    from core.integrations.rest_api import PaginationCursorZero
    _answer(server, "/z", json.dumps({"data": [{"id": 1}], key: value}).encode())
    with pytest.raises(PaginationCursorZero) as e:
        _conn(_url(server, "/z")).fetch_data()
    assert ("'%s'" % key) in str(e.value) and "single page" in str(e.value) and "value 0" in str(e.value)
    assert isinstance(e.value, PaginationNotSupported)
    assert _conn(_url(server, "/z"), single_page=True).fetch_data() == [{"id": 1}]    # the owner's way out


@pytest.mark.parametrize("key", ["has_more", "hasMore"])
@pytest.mark.parametrize("value", [0, 0.0, "0", False])
def test_zero_on_a_boolean_marker_still_means_false(server, key, value):
    import json
    _answer(server, "/z", json.dumps({"data": [{"id": 1}], key: value}).encode())
    assert _conn(_url(server, "/z")).fetch_data() == [{"id": 1}]


def test_the_two_failures_say_different_things_and_a_real_marker_keeps_the_old_text(server):
    import json
    from core.integrations.rest_api import PaginationCursorZero
    _answer(server, "/a", json.dumps({"data": [], "next_page": 0}).encode())
    _answer(server, "/b", json.dumps({"data": [], "next_page": 2}).encode())
    with pytest.raises(PaginationCursorZero) as zero:
        _conn(_url(server, "/a")).fetch_data()
    with pytest.raises(PaginationNotSupported) as more:
        _conn(_url(server, "/b")).fetch_data()
    assert not isinstance(more.value, PaginationCursorZero)
    assert "says there is more data" in str(more.value) and "says there is more data" not in str(zero.value)


def test_a_cursor_marker_that_is_absent_or_null_is_fine(server):
    import json
    _answer(server, "/n", json.dumps({"data": [{"id": 1}], "next_page": None, "next": False}).encode())
    assert _conn(_url(server, "/n")).fetch_data() == [{"id": 1}]
