# Local synthetic retrieval fault test for #1874

Run only in a disposable Linux checkout with locked application dependencies.
The opt-in test binds locally created ephemeral loopback listeners and kills
only its own child. It supplies four artificial documents, runs the real
RagLeap POST /chat and reciprocal-rank fusion, and checks the exact source and
a marker that is present in the document but not in the query. Each lane asks
a different question. The dense ranking deliberately puts a distractor first.

The database candidate lists, embeddings and model response are deterministic
fixtures. The app's normal authentication middleware, fusion, prompt assembly
and citation fields remain in the path. Graph, trace and audit persistence,
startup lifespan, and the billable usage ledger are not exercised. This does
not test PostgreSQL, a live model, real users, Kubernetes or automatic restart.

## Criteria fixed before the run

Five waves per phase, four concurrent requests per wave, one second apart.
All lanes must start within 150 ms of the planned wave. A successful retrieval
requires HTTP 200, exactly the expected source, its exact marker as the answer,
and one chunk both retrieved and used. Direct socket timeout is 650 ms.

| Phase | Pass only if |
| --- | --- |
| Baseline | All 20 responses meet the retrieval criteria |
| Child stopped | All 20 requests have a transport failure with no HTTP response |
| Manual replacement | Readiness within 60 seconds, then all 20 meet the retrieval criteria |
| 150 ms loopback relay delay | All 20 meet the retrieval criteria in 150–700 ms |

The loopback relay models HTTP response latency, not packets. The parent keeps
its listener open during the outage; transport timeouts there are expected.

## Run

```sh
RAGLEAP_TEST_REVISION="$(git rev-parse HEAD)" PYTHONDONTWRITEBYTECODE=1 \
  python -u benchmarks/local_chat_retrieval_faults.py > retrieval-report.jsonl \
  2> retrieval-stderr.log
```

The first JSON record states the plan. Subsequent records report per-phase
counts, bounded error type names, delay and jitter, and the final result.
The script does not print credential values or response bodies. Review
stderr before sharing it, as runtime errors may include private local paths.

## Observed run

Exit 0. The manually restarted worker became ready in 4.750 s. Worker stderr recorded 80 hybrid searches (20 before replacement and 60 after) and no traceback or ERROR. This is consistent with the retained listening socket allowing 20 timed-out clients’ queued requests to reach the read-only worker after replacement. A client timeout is not proof that the server did no work. The language detector defaulted to English for the short synthetic questions.

```jsonl
{"direct_timeout_ms": 650.0, "event": "plan", "jitter_limit_ms": 150.0, "kernel": "6.18.64", "lanes": 4, "os": "Linux", "period_ms": 1000.0, "python": "3.12.16", "readiness_timeout_s": 60, "revision": "b49f09273a73ad2aeade325c1d1208718d19c64f", "scenarios": {"latency": ["20 grounded", "150\u2013700 ms per proxied request"], "worker_loss": ["20 grounded", "20 transport_unavailable", "20 grounded after manual restart"]}, "uvicorn": "0.54.0", "waves": 5}
{"event": "ready", "seconds": 5.312, "stage": "initial"}
{"counts": {"grounded": 20}, "error_types": [], "event": "phase", "expected": "grounded", "http_codes": [200], "max_jitter_ms": 5.4, "max_ms": 73.8, "min_ms": 16.7, "name": "worker_baseline", "result": "PASS"}
{"counts": {"transport_unavailable": 20}, "error_types": ["TimeoutError"], "event": "phase", "expected": "transport_unavailable", "http_codes": [], "max_jitter_ms": 6.6, "max_ms": 655.2, "min_ms": 650.9, "name": "worker_stopped", "result": "PASS"}
{"event": "ready", "seconds": 4.75, "stage": "manual_replacement"}
{"counts": {"grounded": 20}, "error_types": [], "event": "phase", "expected": "grounded", "http_codes": [200], "max_jitter_ms": 22.2, "max_ms": 130.5, "min_ms": 20.6, "name": "worker_replacement", "result": "PASS"}
{"counts": {"grounded": 20}, "error_types": [], "event": "phase", "expected": "grounded", "http_codes": [200], "max_jitter_ms": 6.0, "max_ms": 183.2, "min_ms": 169.6, "name": "relay_delay", "result": "PASS"}
{"event": "result", "passed": 4, "status": "PASS", "total": 4}
```
