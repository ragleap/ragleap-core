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

    def fake(dest, method, send, body, timeout, deadline, max_bytes, truncate=False):
        seen.update(dest=dest, method=method, headers=send, body=body, timeout=timeout, max_bytes=max_bytes, truncate=truncate)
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
    assert seen["truncate"] is True      # a delivered POST is never reported as failed because of a long answer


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


def test_every_http_sender_in_the_module_is_on_the_client_and_none_uses_requests():
    src = open(a.__file__, encoding="utf-8").read()
    # the webhook, the Slack sender, the CRM update and the two Google calendar calls (Step D3 complete for HTTP); only the SMTP sender (smtplib) is
    # left, and the module no longer imports the requests library at all
    assert src.count("http_client.request(") == 5
    assert "import requests" not in src and "requests." not in src


# ---- a delivered webhook with a long answer is a SENT webhook (Boardy, after #1787) ----

def test_a_2xx_with_a_cut_body_is_a_sent_webhook_and_a_non_2xx_with_a_cut_body_is_not():
    for status, ok in ((200, True), (204, True), (500, False), (404, False)):
        seen = {}

        def fake(dest, method, send, body, timeout, deadline, max_bytes, truncate=False, _s=status):
            seen["truncate"] = truncate
            return _s, {}, hc._Truncated(b"x" * max_bytes), dest.ips[0]
        with patch.dict(os.environ, ENV), patch.object(hc.socket, "getaddrinfo", return_value=_addr(PUBLIC_IP)), patch.object(hc, "_send", fake):
            assert a.send_webhook("n8n", "x") is ok, status
        assert seen["truncate"] is True


def test_nothing_in_the_sender_or_the_gate_retries_a_send_by_itself():
    import re
    root = os.path.dirname(os.path.dirname(a.__file__))
    for path in ("core/action_senders.py",):
        src = open(os.path.join(root, path), encoding="utf-8").read()
        assert not re.search(r"\b(retry|retries|attempts?|backoff)\b", src, re.I), path
    # the gate calls the sender once per approved action: the only call site
    gate = open(os.path.join(root, "core/autonomy.py"), encoding="utf-8").read()
    assert gate.count("send_webhook(target, content)") == 1


class _BigHandler(__import__("http.server").server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        status, size, with_length = self.server.plan
        self.send_response(status)
        if with_length:
            self.send_header("Content-Length", str(size))
        self.end_headers()
        try:
            self.wfile.write(b"y" * size)
        except OSError:
            pass


@pytest.fixture
def big_server():
    import http.server
    import threading
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _BigHandler)
    srv.plan = (200, 0, True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _post(srv, **kw):
    return hc.request("POST", "http://127.0.0.1:%d/" % srv.server_address[1], json={"a": 1}, allow_http=True, purpose="t", trust="owner", **kw)


@pytest.mark.parametrize("with_length", [True, False])
def test_truncate_cuts_the_body_and_keeps_the_status(big_server, with_length):
    big_server.plan = (200, 50000, with_length)
    r = _post(big_server, max_bytes=1000, truncate=True)
    assert r.status == 200 and r.truncated is True and len(r.body) == 1000
    big_server.plan = (503, 50000, with_length)
    r = _post(big_server, max_bytes=1000, truncate=True)
    assert r.status == 503 and r.truncated is True and r.ok is False


def test_without_truncate_a_too_large_answer_still_fails(big_server):
    big_server.plan = (200, 50000, True)
    with pytest.raises(hc.Failed) as e:
        _post(big_server, max_bytes=1000)
    assert e.value.code == "too_large"
    big_server.plan = (200, 50000, False)
    with pytest.raises(hc.Failed):
        _post(big_server, max_bytes=1000)


def test_a_small_answer_is_not_marked_truncated(big_server):
    big_server.plan = (200, 100, True)
    r = _post(big_server, max_bytes=1000, truncate=True)
    assert r.truncated is False and len(r.body) == 100
    r = _post(big_server, max_bytes=1000)
    assert r.truncated is False


# ---- startup listing of the targets (Boardy, after #1787) ----

def test_the_targets_are_listed_at_startup_with_name_scheme_host_and_never_the_path_or_a_secret(caplog):
    env = {"WEBHOOK_TARGETS": "n8n=https://hooks.example.com/services/" + "example-secret-token" + "?key=" + "example-query-secret"
                              ",lan=https://10.0.0.7:8443/in,plain=http://hooks.example.com/x,bad=https://user:" + "example-pw" + "@h.example.com/z"}
    with patch.dict(os.environ, env), caplog.at_level("INFO", logger=a.logger.name):
        a.log_webhook_targets()
    text = caplog.text
    assert "example-secret-token" not in text and "example-query-secret" not in text and "example-pw" not in text and "/services" not in text
    lines = {r.getMessage().split(":")[0]: r.getMessage() for r in caplog.records if r.levelname == "INFO"}
    assert "scheme=https host=hooks.example.com" in lines["webhook target n8n"] and "trust=owner, enforce" in lines["webhook target n8n"]
    assert "host=10.0.0.7" in lines["webhook target lan"] and "HTTP_PRIVATE_ALLOW" in lines["webhook target lan"]
    assert "NOT https" in lines["webhook target plain"]
    assert any(r.levelname == "WARNING" and "1 webhook target(s) are not https" in r.getMessage() for r in caplog.records)


def test_no_targets_means_no_lines(caplog):
    with patch.dict(os.environ, {"WEBHOOK_TARGETS": ""}), caplog.at_level("INFO", logger=a.logger.name):
        a.log_webhook_targets()
    assert caplog.records == []


def test_the_startup_calls_the_listing_and_a_failure_of_it_never_stops_the_app():
    src = open(os.path.join(os.path.dirname(os.path.dirname(a.__file__)), "core", "api.py"), encoding="utf-8").read()
    assert "log_webhook_targets()" in src
    with patch.object(a, "_webhook_targets", side_effect=RuntimeError("x")):
        a.log_webhook_targets()      # must not raise


def test_a_truncated_connection_is_closed_and_the_next_request_on_the_same_client_works(big_server, monkeypatch):
    """Boardy (after #1789): a half-read response must never be reused. The client opens one socket per request and sends
    Connection: close; this pins that the socket of a truncated answer is closed, and that the next request still succeeds."""
    import http.client
    opened, closes = [], []
    real = hc._open
    monkeypatch.setattr(hc, "_open", lambda ip, port, t: (opened.append(real(ip, port, t)), opened[-1])[1])
    real_close = http.client.HTTPConnection.close
    monkeypatch.setattr(http.client.HTTPConnection, "close", lambda self: (closes.append(1), real_close(self))[1])
    big_server.plan = (200, 50000, True)
    r = _post(big_server, max_bytes=1000, truncate=True)
    assert r.truncated is True and len(opened) == 1
    assert len(closes) >= 2         # getresponse() closes once itself; the client closes again in its own finally (not left to the GC)
    assert opened[0].fileno() == -1                    # closed: nothing can read the rest of the cut answer
    big_server.plan = (200, 10, True)
    r2 = _post(big_server, max_bytes=1000, truncate=True)
    assert r2.status == 200 and r2.body == b"y" * 10 and r2.truncated is False
    assert len(opened) == 2 and opened[1] is not opened[0] and opened[1].fileno() == -1 and len(closes) >= 4
    assert not hasattr(hc, "_pool") and not hasattr(hc, "_connections")      # there is no pool to poison


# ---- the worker (Boardy, after #1789) ----

def test_the_worker_never_sends_a_webhook_so_the_startup_listing_is_only_needed_in_the_app():
    """The listing runs in the app's lifespan only. The queue worker (`rq worker`, a separate container whose environment is NOT
    guaranteed identical to the app's) runs one job type, the integration sync, and must not reach the webhook sender. If that ever
    changes this test fails and the listing has to be added to the worker as well."""
    import subprocess
    import sys
    code = ("import sys; import core.queue as q; "
            "q.run_sync; "
            "import core.integrations.service; import core.integrations.factory; "
            "print('core.action_senders' in sys.modules, 'core.autonomy' in sys.modules)")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60,
                         env={**os.environ, "PYTHONPATH": root})
    assert out.returncode == 0, out.stderr[-400:]
    assert out.stdout.split()[-2:] == ["False", "False"], out.stdout
    src = open(os.path.join(root, "core", "queue.py"), encoding="utf-8").read()
    assert src.count("queue.enqueue(") == 2 and "send_webhook" not in src      # run_sync, or the sync itself, nothing else


def _static_closure(start, root=None):
    """Every core / channels module reachable from `start` by import statements ANYWHERE in the source (module level and inside function
    bodies), read from the files, not by importing them."""
    import ast
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def path_of(mod):
        p = os.path.join(root, *mod.split("."))
        if os.path.isfile(p + ".py"):
            return p + ".py"
        if os.path.isfile(os.path.join(p, "__init__.py")):
            return os.path.join(p, "__init__.py")
        return None

    seen, todo = {}, [start]
    while todo:
        mod = todo.pop()
        if mod in seen or not path_of(mod):
            continue
        seen[mod] = path_of(mod)
        tree = ast.parse(open(seen[mod], encoding="utf-8").read())
        for n in ast.walk(tree):
            names = []
            if isinstance(n, ast.Import):
                names = [x.name for x in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module:
                names = [n.module] + [n.module + "." + x.name for x in n.names]
            todo.extend(x for x in names if x.startswith(("core", "channels")))
    return seen


def test_the_worker_closure_read_from_source_including_function_bodies_never_reaches_the_sender_or_the_gate():
    """Boardy (after #1790): the earlier worker test imports the modules and looks at sys.modules, which cannot see an import sitting inside
    a function body. This one reads the import statements from the source of every module reachable from core.queue, function bodies
    included, and refuses the webhook sender and the gate anywhere in that closure. It bounds the STATIC import graph; it does not bound
    importlib, __import__, exec or a module fetched by name, which are refused inside the closure below, nor behaviour of third-party
    code. These are invariants that cannot silently regress, not a proof about what the worker environment contains."""
    import ast
    closure = _static_closure("core.queue")
    assert "core.queue" in closure and "core.integrations.service" in closure and len(closure) > 10
    assert "core.action_senders" not in closure and "core.autonomy" not in closure and "core.mcp_client" not in closure, sorted(closure)
    bad = []
    for mod, path in closure.items():
        src = open(path, encoding="utf-8").read()
        tree = ast.parse(src)
        # names bound to OUR modules (core / channels); a third-party module such as shopify is looked up by an owner-configured name
        # in the CRM connector and is not what this guard is about
        modules = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith(("core", "channels")):
                modules |= {a.asname or a.name for a in n.names}
            elif isinstance(n, ast.Import):
                modules |= {(a.asname or a.name).split(".")[0] for a in n.names if a.name.startswith(("core", "channels"))}
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                fn = getattr(n.func, "id", getattr(n.func, "attr", ""))
                if fn in ("import_module", "__import__", "exec", "eval"):
                    bad.append("%s:%d %s" % (mod, n.lineno, fn))
                if fn == "getattr" and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id in modules:
                    bad.append("%s:%d getattr on a module" % (mod, n.lineno))
    assert not bad, bad


def test_the_closure_reader_does_see_a_function_body_import(tmp_path):
    """A reader that misses what it exists to catch is worse than none: plant a function-body import of the sender in a copy of the
    queue module and check that the closure walks to it."""
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "__init__.py").write_text("")
    (tmp_path / "core" / "queue.py").write_text("def run():\n    from core import action_senders\n")
    (tmp_path / "core" / "action_senders.py").write_text("x = 1\n")
    assert "core.action_senders" in _static_closure("core.queue", root=str(tmp_path))
    (tmp_path / "core" / "queue.py").write_text("def run():\n    return 1\n")
    assert "core.action_senders" not in _static_closure("core.queue", root=str(tmp_path))
