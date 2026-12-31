"""court_sender: the operator's file, the key rules and one real call through http_client."""
import http.server
import json
import threading

import pytest

from core import court_sender as S

MARKER = "-".join(["test", "value"])


def config(url, local=True, keys=None, needs_key=False):
    model = {"provider": "p", "model": "any-model", "family": "f", "context_window": 1000, "tool_use": False, "reasoning": 3,
             "cost": 1, "latency": 1, "local": local, "needs_key": needs_key, "entered": "2026-12-30"}
    return {"router": {"version": 1, "models": {"m": model}, "tasks": {"reason": {}}},
            "endpoints": {"p": {"base_url": url, "local": local, "keys": keys or {}}}}


def load(tmp_path, data, environ=None):
    path = tmp_path / "court.json"
    path.write_text(json.dumps(data))
    return S.load(str(path), environ if environ is not None else {})


@pytest.mark.parametrize("data", [
    config("http://example.com/v1", local=False), config("http://models.internal/v1"), config("https://example.com/v1"),
    config("http://8.8.8.8/v1"), config("http://169.254.169.254/v1"), config("ftp://127.0.0.1/v1"), config("http://a@127.0.0.1/v1"),
    config("http://127.0.0.1/v1?x=1"), config("http://127.0.0.1/v1", keys={"k": "DATABASE_URL"}),
    config("http://127.0.0.1/v1", keys={"k": "COURT_KEY_a b"}),
])
def test_addresses_and_key_names_that_are_refused(tmp_path, data):
    assert load(tmp_path, data)["ok"] is False


def test_one_key_cannot_serve_two_addresses(tmp_path):
    data = config("https://a.example.com/v1", local=False, keys={"k": "COURT_KEY_A"}, needs_key=True)
    data["endpoints"]["q"] = {"base_url": "https://b.example.com/v1", "local": False, "keys": {"k": "COURT_KEY_A"}}
    assert load(tmp_path, data) == {"ok": False, "error": "key_used_for_two_addresses"}


def test_bad_files(tmp_path):
    assert S.load(str(tmp_path / "none.json"))["error"] == "unreadable_file"
    assert S.load(None)["error"] == "unreadable_file"
    for data in ([], {}, {"router": {}, "endpoints": {}}):
        assert load(tmp_path, data)["ok"] is False


def test_only_keys_that_are_set_are_offered_and_the_value_stays_out(tmp_path):
    data = config("https://a.example.com/v1", local=False, keys={"one": "COURT_KEY_ONE", "two": "COURT_KEY_TWO"}, needs_key=True)
    got = load(tmp_path, data, {"COURT_KEY_ONE": MARKER})
    assert got["ok"] is True and got["tenant"]["keys"] == {"p": ["one"]}
    assert MARKER not in json.dumps({k: got[k] for k in ("config", "tenant")})


class _Server(http.server.BaseHTTPRequestHandler):
    status, reply, seen = 200, {"choices": [{"message": {"content": "hello"}}]}, []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append((self.path, self.headers.get("Authorization"), body["model"]))
        out = json.dumps(self.reply).encode()
        self.send_response(self.status)
        if self.status == 302:
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    _Server.status, _Server.reply, _Server.seen = 200, {"choices": [{"message": {"content": "hello"}}]}, []
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/v1" % httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def call(tmp_path, url, **kwargs):
    got = load(tmp_path, config(url, **kwargs), {"COURT_KEY_ONE": MARKER})
    assert got["ok"] is True, got
    return got["send"]({"model_id": "m", "key_ref": "one" if kwargs.get("needs_key") else None}, [{"role": "user", "content": "hi"}])


def test_a_real_call_with_a_key(tmp_path, server):
    assert call(tmp_path, server, keys={"one": "COURT_KEY_ONE"}, needs_key=True) == {"ok": True, "text": "hello"}
    assert _Server.seen == [("/v1/chat/completions", "Bearer " + MARKER, "any-model")]


@pytest.mark.parametrize("status, error", [(302, "outage"), (401, "auth"), (429, "rate_limit"), (504, "timeout"), (500, "outage")])
def test_failures_map_to_the_router_classes_and_show_nothing(tmp_path, server, status, error):
    _Server.status = status
    assert call(tmp_path, server) == {"ok": False, "error": error}
    assert len(_Server.seen) == 1                                   # a redirect is not followed


@pytest.mark.parametrize("reply, error", [({}, "bad_output"), ({"choices": [{"message": {"content": ""}}]}, "bad_output"),
                                          ({"choices": [{"finish_reason": "content_filter"}]}, "refusal")])
def test_replies_that_are_not_answers(tmp_path, server, reply, error):
    _Server.reply = reply
    assert call(tmp_path, server) == {"ok": False, "error": error}


def test_a_host_name_that_resolves_to_a_private_address_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(S.http_client, "_resolve", lambda host, port: [(2, 1, 6, "", ("10.0.0.5", port))])
    got = load(tmp_path, config("https://models.example.com/v1", local=False, keys={"one": "COURT_KEY_ONE"}, needs_key=True),
               {"COURT_KEY_ONE": MARKER})
    assert got["send"]({"model_id": "m", "key_ref": "one"}, []) == {"ok": False, "error": "outage"}
