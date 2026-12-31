#!/usr/bin/env python3
"""Measure RagLeap HTTP ingestion and chat against a disposable local instance."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import ipaddress
import json
import math
import os
import platform
import time
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

BOUNDARY = "ragleap-benchmark-synthetic-document"


def describe_target(url):
    parts = urlsplit(url)
    if (
        parts.scheme != "http"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError("--url must be a bare HTTP loopback origin")
    try:
        loopback = ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise ValueError("--url requires a numeric loopback IP such as 127.0.0.1")
    return parts.hostname, parts.port or 80


def workload(phase, run_id, index):
    if phase == "chat":
        return "/chat?" + urlencode({"question": "What is the inventory color?", "top_k": 2}), None, {}
    name = f"bench-{run_id}-{index:05}.txt"
    text = f"Synthetic inventory record {index}. The inventory color is blue."
    body = (
        f"--{BOUNDARY}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f"Content-Type: text/plain\r\n\r\n{text}\r\n--{BOUNDARY}--\r\n"
    ).encode()
    return "/upload", body, {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"}


def run(base_url, phase, count, clients, key=None, timeout=30.0):
    host, port = describe_target(base_url)
    if phase not in ("upload", "chat"):
        raise ValueError("phase must be upload or chat")
    if not 1 <= count <= 1000 or not 1 <= clients <= 32 or not 0 < timeout <= 120:
        raise ValueError("count must be 1–1000, clients 1–32, timeout above 0 and at most 120")
    run_id = uuid4().hex

    def request(index):
        path, body, headers = workload(phase, run_id, index)
        if key:
            headers["x-api-key"] = key
        start = time.monotonic()
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        error = None
        try:
            conn.request("POST", path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read(1_048_577)
            if not 200 <= response.status < 300:
                error = f"HTTP {response.status}"
            elif len(raw) > 1_048_576:
                error = "response exceeded 1 MiB"
            else:
                data = json.loads(raw)
                valid = False
                if isinstance(data, dict):
                    if phase == "upload":
                        chunks = data.get("chunks_stored")
                        valid = bool(data.get("document_id")) and type(chunks) is int and chunks > 0
                    else:
                        answer = data.get("answer")
                        valid = isinstance(answer, str) and bool(answer.strip())
                if not valid:
                    error = "unexpected success response"
        except (OSError, ValueError, AttributeError, http.client.HTTPException) as exc:
            error = type(exc).__name__
        finally:
            conn.close()
        return (time.monotonic() - start) * 1000, error

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=clients) as pool:
        results = list(pool.map(request, range(count)))
    elapsed = time.monotonic() - started
    latencies = sorted(ms for ms, error in results if not error)
    errors: dict[str, int] = {}
    for _, error in results:
        if error:
            errors[error] = errors.get(error, 0) + 1

    def percentile(p):
        return round(latencies[math.ceil(p * len(latencies)) - 1], 3) if latencies else None

    return {
        "phase": phase, "run_id": run_id, "clients": clients, "requested": count,
        "successful": len(latencies), "errors": errors, "seconds": round(elapsed, 3),
        "documents_per_min" if phase == "upload" else "answers_per_min":
            round(60 * len(latencies) / elapsed, 2),
        "successful_latency_ms": {"p50": percentile(0.50), "p95": percentile(0.95)},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-local-instance", action="store_true", required=True,
                        help="confirm this instance is isolated; upload creates documents")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--phase", required=True, choices=("upload", "chat"))
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--clients", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--key-env", help="read an optional throwaway API key from this variable")
    parser.add_argument("--setup", required=True,
                        help="server CPU/RAM limits, actual WEB_CONCURRENCY, DB/model settings; no secrets")
    parser.add_argument("--revision", required=True, help="server git revision")
    args = parser.parse_args(argv)
    key = os.environ.get(args.key_env) if args.key_env else None
    if args.key_env and not key:
        parser.error("--key-env points to an empty or unset variable")
    try:
        result = run(args.url, args.phase, args.count, args.clients, key, args.timeout)
    except ValueError as exc:
        parser.error(str(exc))
    result.update(revision=args.revision, server_setup=args.setup, client_platform=platform.platform(),
                  client_python=platform.python_version())
    print(json.dumps(result, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
