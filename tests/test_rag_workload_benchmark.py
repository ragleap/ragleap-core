from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import importlib.util
import json
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "benchmarks" / "rag_workload.py"
SPEC = importlib.util.spec_from_file_location("rag_workload_bench", SCRIPT)
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


@contextmanager
def loopback_fixture(status=200, bad_body=False):
    received = []

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            received.append((self.path, body, self.headers))
            data = ({"document_id": "test-doc", "chunks_stored": 1}
                    if self.path == "/upload" else {"answer": "blue"})
            encoded = json.dumps({} if bad_body else data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}", received
        finally:
            httpd.shutdown()
            thread.join()


def test_upload_cli_sends_unique_documents_and_counts_them(capsys, monkeypatch):
    monkeypatch.setenv("BENCH_TEST_KEY", "dummy-test-key")
    with loopback_fixture() as (url, seen):
        code = bench.main(["--disposable-local-instance", "--url", url, "--phase", "upload",
                           "--count", "6", "--clients", "2", "--key-env", "BENCH_TEST_KEY",
                           "--revision", "fixture", "--setup", "test only"])
    output = capsys.readouterr().out
    result = json.loads(output)
    assert code == 0
    assert result["successful"] == 6 and result["documents_per_min"] > 0
    assert "dummy-test-key" not in output
    assert len({body for _, body, _ in seen}) == 6
    for path, body, headers in seen:
        assert path == "/upload"
        assert b"inventory color is blue" in body
        assert "multipart/form-data" in headers["content-type"]
        assert headers["x-api-key"] == "dummy-test-key"


def test_chat_counts_nonempty_answers():
    with loopback_fixture() as (url, seen):
        result = bench.run(url, "chat", 4, 2)
    assert result["successful"] == 4 and result["answers_per_min"] > 0
    assert result["successful_latency_ms"]["p95"] > 0
    for path, body, _ in seen:
        parsed = urlsplit(path)
        assert parsed.path == "/chat"
        assert "question" in parse_qs(parsed.query)
        assert not body


@pytest.mark.parametrize("status,bad_body,error", [(503, False, "HTTP 503"), (200, True, "unexpected success response")])
def test_errors_do_not_count_towards_throughput(status, bad_body, error):
    with loopback_fixture(status, bad_body) as (url, _):
        result = bench.run(url, "chat", 2, 1)
    assert result["answers_per_min"] == 0
    assert result["errors"] == {error: 2}
    assert result["successful_latency_ms"] == {"p50": None, "p95": None}


@pytest.mark.parametrize("url", [
    "http://localhost", "https://127.0.0.1:8000", "http://192.0.2.1",
    "http://127.0.0.1:8000/path", "http://user:password@127.0.0.1",
])
def test_reject_non_loopback_or_non_origin(url):
    with pytest.raises(ValueError):
        bench.run(url, "chat", 1, 1)
