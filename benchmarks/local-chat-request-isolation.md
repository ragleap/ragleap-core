# In-process chat request isolation for #1874

This test complements the existing [loopback worker and relay check](local-chat-retrieval-faults.md). It holds one synthetic retrieval in the real in-process ASGI application, then makes that request fail. It starts no server, uses no real network or database, and does not restart a worker. Retrieval and generation are deterministic fixtures; the app's authentication, route error handling, and caller-facing response assembly are exercised.

## Acceptance rules (written before running)

| Step | Pass condition |
| --- | --- |
| Hold the amber request at the fixture | The fixture confirms entry; a concurrently issued teal request returns HTTP 200 with exactly its expected source, answer and one chunk, and /health returns its healthy body. Amber remains in flight. |
| Release the fault | Amber returns HTTP 500 and the fixed public error body, with no fixture exception text in the response. Server logs contain the expected fixture failure. |
| Recover within the same app | Disable the fixture fault and reissue amber and teal. Both return HTTP 200 with their own expected source, answer and chunk counts. |

Bounds on test waits prevent a regression from hanging CI. They are watchdogs, not throughput or latency measurements. /health is the app's liveness endpoint, not proof that dependencies are healthy. The scenario does not test Kubernetes, PostgreSQL, provider availability, socket failures, production traffic, or a cluster-level recovery claim.

## Reproduce

From a disposable checkout with test dependencies installed:

```sh
python -m pytest -q tests/test_chat_request_isolation.py
```


## Local verification

On upstream baseline `29eded1e` with Python 3.12, the acceptance case
passed three separate runs. Combined with `tests/test_chat.py` and
`tests/test_api_key_auth.py`, the suite passed 35 tests. No live service,
database, Docker or Kubernetes deployment was used.
