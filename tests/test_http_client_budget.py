"""
Reason fidelity for a shared budget (Boardy, after #1865): a caller that spends ONE budget over several requests passes budget_deadline; a
timeout at or after it is Failed("budget"), a timeout while budget remains stays Failed("timeout"). Real clock, a real local server that
answers too late (no network, about a second in total).
"""
import http.server
import threading
import time

import pytest

from core import http_client as hc


class _Slow(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_GET(self):
        time.sleep(self.server.delay)
        try:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        except OSError:
            pass


@pytest.fixture
def slow():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    srv.delay = 1.0
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def lab(monkeypatch):
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


def _get(srv, **kw):
    return hc.request("GET", "http://127.0.0.1:%d/" % srv.server_address[1], allow_http=True, purpose="t", trust="owner",
                      timeout=0.3, total_timeout=0.3, **kw)


def test_the_budget_running_out_during_a_request_is_reported_as_the_budget(slow):
    with pytest.raises(hc.Failed) as e:
        _get(slow, budget_deadline=time.monotonic() + 0.3)
    assert e.value.code == "budget" and "budget" in str(e.value)


def test_a_timeout_with_budget_left_is_still_a_timeout(slow):
    with pytest.raises(hc.Failed) as e:
        _get(slow, budget_deadline=time.monotonic() + 100)
    assert e.value.code == "timeout"


def test_without_a_budget_deadline_nothing_changes(slow):
    with pytest.raises(hc.Failed) as e:
        _get(slow)
    assert e.value.code == "timeout"


def test_a_fast_answer_is_not_touched_by_the_budget(slow):
    slow.delay = 0.0
    assert _get(slow, budget_deadline=time.monotonic() + 0.3).status == 200


def test_the_other_failures_are_never_relabelled_as_the_budget(slow):
    # a refused port is a connect failure whatever the budget says
    with pytest.raises(hc.HttpClientError) as e:
        hc.request("GET", "http://127.0.0.1:9/", allow_http=True, purpose="t", trust="owner", timeout=0.3, total_timeout=0.3,
                   budget_deadline=time.monotonic() - 5)
    assert e.value.code != "budget"


def test_the_budget_reason_has_its_own_fixed_text():
    assert "budget" in hc.REASONS["budget"] and hc.REASONS["budget"] != hc.REASONS["timeout"]
