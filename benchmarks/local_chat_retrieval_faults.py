"""Opt-in /chat retrieval resilience check with disposable synthetic fixtures."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
import json
import os
import platform
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import time
from urllib.parse import urlencode

HOST = "127.0.0.1"
ROOT = Path(__file__).resolve().parents[1]


LANES = 4
WAVES = 5
PERIOD = 1.0
JITTER_LIMIT = 0.15
DELAY = 0.15
DIRECT_TIMEOUT = 0.65
PROXY_TIMEOUT = 0.70
HEALTH_BODY = {"status": "ok"}
FIXTURES = (
    ("lantern.txt", "lantern", "frosted-glass-marker"),
    ("compass.txt", "compass", "brass-needle-marker"),
    ("fountain.txt", "fountain", "blue-granite-marker"),
    ("telescope.txt", "telescope", "silver-lens-marker"),
)


def emit(event, **data):
    """Write one safe JSON record for review and machine comparison."""
    print(json.dumps({"event": event, **data}, sort_keys=True), flush=True)


def probe(port, timeout=DIRECT_TIMEOUT, *, key=None, lane_index=0):
    """Return a category, status, elapsed time and a bounded error type."""
    start_time = time.monotonic()
    conn = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        if key is None:
            conn.request("GET", "/health")
        else:
            filename, query, marker = FIXTURES[lane_index]
            path = "/chat?" + urlencode({"question": query, "top_k": 1})
            conn.request("POST", path, headers={"X-API-Key": key})
        response = conn.getresponse()
        body = response.read(8192)
        try:
            parsed = json.loads(body)
            if key is None:
                correct = parsed == HEALTH_BODY
            else:
                correct = (
                    isinstance(parsed, dict)
                    and parsed.get("sources") == [filename]
                    and parsed.get("answer") == marker
                    and parsed.get("chunks_used") == parsed.get("chunks_sent") == 1
                )
        except (UnicodeError, ValueError):
            correct = False
        category = ("healthy" if key is None else "grounded") if (
            response.status == 200 and correct
        ) else "unexpected_http"
        return category, response.status, time.monotonic() - start_time, None
    except (OSError, http.client.HTTPException) as exc:
        return "transport_unavailable", None, time.monotonic() - start_time, type(exc).__name__
    finally:
        conn.close()


def sample(pool, phase, port, expected, key, timeout=DIRECT_TIMEOUT, minimum=0.0):
    """Send scheduled concurrent waves and record all results before deciding."""
    counts = {}
    codes = set()
    errors = set()
    elapsed = []
    jitter = []
    schedule = time.monotonic()

    def lane(gate, planned, lane_index):
        gate.wait(timeout=1)
        launched = time.monotonic()
        return launched - planned, probe(port, timeout, key=key, lane_index=lane_index)

    for wave in range(WAVES):
        planned = schedule + wave * PERIOD
        gate = Barrier(LANES + 1)
        futures = [pool.submit(lane, gate, planned, i) for i in range(LANES)]
        time.sleep(max(0, planned - time.monotonic()))
        gate.wait(timeout=1)
        for result in futures:
            slip, (category, status, seconds, error) = result.result(timeout=2)
            jitter.append(slip)
            elapsed.append(seconds)
            counts[category] = counts.get(category, 0) + 1
            if status is not None:
                codes.add(status)
            if error is not None:
                errors.add(error)

    passed = counts == {expected: LANES * WAVES} and max(jitter) <= JITTER_LIMIT
    if minimum:
        passed = passed and min(elapsed) >= minimum and max(elapsed) <= timeout
    emit("phase", name=phase, expected=expected, counts=counts, http_codes=sorted(codes),
         error_types=sorted(errors), min_ms=round(min(elapsed) * 1000, 1),
         max_ms=round(max(elapsed) * 1000, 1),
         max_jitter_ms=round(max(jitter) * 1000, 1), result="PASS" if passed else "FAIL")
    return passed


@contextmanager
def delayed_relay(upstream_port):
    """Add a fixed delay to responses on an isolated loopback-only relay."""
    class Relay(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return  # Only the structured client report is emitted.

        def do_POST(self):
            if self.path.partition("?")[0] != "/chat":
                self.send_error(404)
                return
            upstream = http.client.HTTPConnection(HOST, upstream_port, timeout=DIRECT_TIMEOUT)
            try:
                upstream.request("POST", self.path, headers={"X-API-Key": self.headers["X-API-Key"]})
                response = upstream.getresponse()
                status = response.status
                body = response.read(8192)
            except (OSError, http.client.HTTPException):
                status, body = 502, b""
            finally:
                upstream.close()
            time.sleep(DELAY)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer((HOST, 0), Relay) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=2)


def worker_main(fd):
    """Use RagLeap's real /chat, hybrid fusion, and prompt/source handling."""
    import uvicorn
    from core import api, chat
    from core.retrieval import VectorRetrievalService

    class FixtureRetriever(VectorRetrievalService):
        """Supply dense/sparse candidate lists in place of Postgres."""
        @staticmethod
        def chunk(i):
            filename, query, marker = FIXTURES[i]
            return dict(chunk_id=str(i), document_id=str(i), document_name=filename,
                        text=f"The {query} inventory marker is {marker}.", chunk_index=0,
                        similarity_score=1.0)

        def search_similar_chunks(self, query_embedding, top_k=5, document_id=None):
            # Dense intentionally ranks a distractor first; fusion must use sparse too.
            target = int(query_embedding[0])
            order = [(target + 1) % len(FIXTURES), target]
            return [self.chunk(i) for i in order[:top_k]]

        def search_sparse_chunks(self, query_text, top_k=5, document_id=None):
            return [self.chunk(i) for i, (_, term, _) in enumerate(FIXTURES)
                    if term == query_text][:top_k]

        def search_hybrid_chunks(self, *args, **kwargs):
            return super().search_hybrid_chunks(*args, use_graph=False, **kwargs)

    def embed(self, query):
        return next(([float(i)] for i, (_, term, _) in enumerate(FIXTURES) if term == query), None)

    def generate(self, config, prompt, temperature, max_tokens):
        markers = [marker for _, _, marker in FIXTURES if marker in prompt]
        if len(markers) != 1:
            raise ValueError("expected exactly one fixture marker in model context")
        return markers[0], {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}

    def no_dial(*args, **kwargs):
        raise RuntimeError("worker fixture does not initiate connections")

    chat.VectorRetrievalService = FixtureRetriever
    chat.EmbeddingService.embed_text = embed
    chat.GenerationService._call_provider = generate
    chat.record_trace = lambda **_data: None
    api.audit.schedule = lambda *_args: None
    # Guard Python socket calls and the native Postgres adapter; this is not
    # a general-purpose process sandbox. No dependencies loaded by the test
    # are configured with a real address or credential.
    socket.socket.connect = no_dial
    socket.socket.connect_ex = no_dial
    socket.getaddrinfo = no_dial
    from core import db
    db.connect = no_dial
    with socket.socket(fileno=fd) as sock:
        config = uvicorn.Config(api.app, lifespan="off", access_log=False)
        uvicorn.Server(config).run(sockets=[sock])


def start(listener, directory, key):
    # No parent environment, .env file, production endpoint or real credential.
    env = {
        "PATH": os.defpath, "HOME": directory, "PYTHONPATH": str(ROOT),
        "RAGLEAP_API_KEY": key, "PYTHONDONTWRITEBYTECODE": "1",
        "DATABASE_URL": "postgresql:///unused?host=" + directory,
        "LLM_PROVIDER": "gemini", "EMBEDDING_PROVIDER": "gemini",
        "GEMINI_API_KEY": "synthetic-fixture-not-a-credential", "USAGE_LEDGER": "off",
    }
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--worker", str(listener.fileno())],
        cwd=directory, env=env, pass_fds=(listener.fileno(),),
    )


def await_healthy(worker, port):
    started = time.monotonic()
    deadline = started + 60
    while time.monotonic() < deadline and worker.poll() is None:
        outcome, _, _, _ = probe(port)
        if outcome == "healthy" and time.monotonic() <= deadline:
            return round(time.monotonic() - started, 3)
        if outcome == "unexpected_http":
            raise RuntimeError("health returned an unexpected response")
        time.sleep(0.05)
    raise RuntimeError(f"worker did not become healthy; exit={worker.poll()}")


def stop(worker):
    if worker is not None and worker.poll() is None:
        worker.kill()
        worker.wait(timeout=5)


def main():
    """Run the declared fault phases on disposable workers, never on production."""
    revision = os.getenv("RAGLEAP_TEST_REVISION", "")
    emit("plan", revision=revision if len(revision) == 40 and all(c in "0123456789abcdef" for c in revision) else None,
         os=platform.system(), kernel=platform.release(), python=platform.python_version(),
         uvicorn=version("uvicorn"), lanes=LANES, waves=WAVES, period_ms=PERIOD * 1000,
         jitter_limit_ms=JITTER_LIMIT * 1000,
         scenarios={"worker_loss": ["20 grounded", "20 transport_unavailable", "20 grounded after manual restart"],
                    "latency": ["20 grounded", "150–700 ms per proxied request"]},
         direct_timeout_ms=DIRECT_TIMEOUT * 1000, readiness_timeout_s=60)
    results = []
    try:
        with TemporaryDirectory() as directory, socket.socket() as listener, ThreadPoolExecutor(LANES) as pool:
            listener.bind((HOST, 0))
            listener.listen(32)
            port = listener.getsockname()[1]
            key = secrets.token_urlsafe(32)
            worker = None
            try:
                worker = start(listener, directory, key)
                emit("ready", stage="initial", seconds=await_healthy(worker, port))
                results.append(sample(pool, "worker_baseline", port, "grounded", key))
                stop(worker)
                results.append(sample(pool, "worker_stopped", port, "transport_unavailable", key))
                worker = start(listener, directory, key)
                emit("ready", stage="manual_replacement", seconds=await_healthy(worker, port))
                results.append(sample(pool, "worker_replacement", port, "grounded", key))
                with delayed_relay(port) as proxy_port:
                    results.append(sample(pool, "relay_delay", proxy_port, "grounded", key,
                                          timeout=PROXY_TIMEOUT, minimum=DELAY))
            finally:
                stop(worker)
    except Exception as exc:
        emit("result", status="FAIL", error_type=type(exc).__name__)
        raise
    passed = all(results)
    emit("result", status="PASS" if passed else "FAIL", passed=sum(results), total=len(results))
    return 0 if passed else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        worker_main(int(sys.argv[2]))
    else:
        raise SystemExit(main())
