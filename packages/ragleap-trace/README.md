# ragleap-trace

Dependency-free tracing for RagLeap. Standard library only (`dependencies = []`).
Version 0.2.0: spans, a tracer, two exporters, an optional background wrapper, and an adapter for ragleap-rag's
observability hooks (`RagTraceAdapter`).

```python
from ragleap_trace import Tracer, JsonlExporter, traced

tracer = Tracer([JsonlExporter("traces.jsonl")])

with tracer.span("retrieve", top_k=5) as s:
    s.set_attribute("hits", 4)

@traced(tracer)
async def answer(...): ...
```

## Optional bounded background export

Synchronous exporters remain the default. To keep a slow exporter off the caller's
thread, wrap one exporter and give the wrapper exclusive ownership of it:

```python
from ragleap_trace import BackgroundExporter, InMemoryExporter, Tracer

background = BackgroundExporter(InMemoryExporter(), capacity=256, overflow="drop_newest")
tracer = Tracer([background])
try:
    tracer.record("retrieve", hits=4)
    drained = background.flush(timeout=1.0)
finally:
    stopped = background.close(timeout=5.0)
# Check drained/stopped and background.stats to account for delivery and loss.
```

- One daemon worker attempts accepted records in FIFO admission order. At most
  `capacity` records are pending in the queue, plus one in flight. The caller
  does not wait for a free queue slot or for delegate I/O.
- When full, `drop_newest` discards the incoming record; `drop_oldest` discards
  the oldest *pending* record, never the one in flight.
- `background.stats` is a consistent count-only snapshot: `exported`, `failed`,
  `overflow_dropped`, `closed_dropped`, `close_failures`, `pending`, `in_flight`
  and `dropped` (failed + overflow + closed). Asynchronous failures/drops belong
  to the wrapper, not `tracer.dropped`; no exception message or span is logged.
- `flush(timeout)` returns true when records admitted before the call have
  settled (exported, failed, or discarded). It does not wait for later records
  or invoke a delegate-specific flush. True is **not** a delivery guarantee.
- `close(timeout)` stops admission immediately, drains accepted records, and
  calls the delegate's optional `close()` once, on the worker. It returns true
  only if the worker ended, even if records or delegate close failed; inspect
  counters. False means it is still alive; pending records may continue to
  drain, and close can be retried. Calls after close are counted and dropped.
  Timeouts are finite nonnegative seconds, default 5.
- Python cannot interrupt arbitrary blocked delegate code. A permanently
  blocked delegate (including its close method) can leave the daemon worker
  alive; a timeout never claims otherwise. Call close explicitly; no automatic
  delivery at process exit, no retries, and no fork-safety guarantee. Construct
  the wrapper after forking and do not share its delegate independently.
- Copies the finished Tracer record and its attributes before returning; direct
  callers must supply that same flat record shape. Existing privacy rules and
  synchronous behavior are unchanged. No network exporter is provided.

## Using it with ragleap-rag

```python
from ragleap_trace import Tracer, JsonlExporter, RagTraceAdapter

tracer = Tracer([JsonlExporter("traces.jsonl")])
adapter = RagTraceAdapter(tracer)
hooks = adapter.hooks()   # lists keyed on_ingest / on_query / on_answer
```

`hooks()` returns one-item lists keyed `on_ingest` / `on_query` / `on_answer`, because ragleap-rag
takes a list of callables for each (read from its `RagLeap.__init__` and README). Pass them with
`RagLeap(..., **adapter.hooks())`, or merge them into your own lists. Spans recorded: `rag.ingest`,
`rag.query`, `rag.answer`.

- Only allow-listed values are copied: counts, booleans, provider name, token numbers and the
  query length. Query text, answer text and file names are never copied.
- `query_rewrite` is recorded only as `contextual`, `hyde`, `multi_query` or `other`.
- The events have no request id and no start event. `rag.answer` `duration_ms` is the time from
  the query event to the answer event: generation for `ask()`, and for `ask_stream()` also the
  consumer's time between tokens. Retrieval time is not measurable from events; wrap the call in
  `tracer.span("request")` to time the whole request (the rag spans then nest under it).
- Pairing is per thread and per asyncio task. Two streams interleaved in one thread or task can
  pair an answer with the wrong query. A stream stopped early fires no answer event.
- Handlers never raise; a malformed event is counted in `tracer.dropped`.

## Integration tests

`integration/` runs the adapter against a real `RagLeap` with a real Postgres (pgvector), a fake
embedder and a fake generator (copied from ragleap-rag's own tests, so no paid API is called). It needs
ragleap-rag installed and `RAGLEAP_TEST_DATABASE_URL`. It covers `ask()`, `ask_stream()` run to the end,
a stream stopped early (no `on_answer` fires; the next query replaces the pending one), privacy through
real events, and a contract check that the event keys the adapter relies on still exist.
`python scripts/integration_break.py` breaks the adapter, the tracer and ragleap-rag itself in temp copies
and every break must make the tests fail. These tests are not part of the wheel.

## What it guarantees (each has a test and a break proof)

- A span is recorded even when the body raises; the exception still propagates.
- Only the exception **class name** is recorded, never its message.
- Only `str`, `int`, `float`, `bool` attribute values are kept; objects are dropped, never `repr()`'d. NaN/inf are dropped.
- Limits: name 128, key 64, 32 attributes per span, strings cut at 256 characters. Dropped attributes are counted in `dropped_attributes`.
- Keys such as `prompt`, `answer`, `query`, `file_name`, `password`, `token` are never recorded (case-insensitive, `-` equals `_`).
- Synchronous exporter errors never reach your code; they are counted in `tracer.dropped`. The optional background wrapper accounts for its own errors and drops separately.
- `JsonlExporter` creates files with mode 0600 and refuses an existing file readable by group/others.

## Opt-in JSONL rotation

```python
exporter = JsonlExporter("traces.jsonl", max_bytes=1_048_576, backup_count=3)
```

Without `max_bytes`, append behavior remains unbounded. A positive integer limit
counts encoded JSONL bytes including the newline. The nonnegative integer
`backup_count` is the number of numbered backups (default 0); with a limit
and zero backups only the active file is kept. On overflow, the active file
becomes `.1`, older backups move up and the oldest is removed. Writes exactly
at the boundary are allowed. One span larger than the limit is refused before
rotation, never truncated; the Tracer counts the error as dropped.

Use one rotating exporter/writer at a time for an exclusive trace path and its
numbered backup slots in a trusted directory. On POSIX the immediate directory
must be owner-controlled (not group/other-writable); existing trace slots
must be private single-link regular files, and new files use mode 0600.
Existing oversized files, incomplete final active lines and extra numbered
backups from a different configuration are refused. To change the retention
limits, close the exporter and move old traces separately before reopening.
Export after close still raises; recoverable partial writes are rolled back
to the previous complete line, and a filesystem failure after rollover starts
closes the exporter. Unsafe
preflight checks refuse the write without moving any existing files.
No guarantee of transactional rotation on filesystem failure, crash durability,
coordination across processes, hostile directory mutation, or Windows ACL
validation. This option does not change the old unbounded path.

## What it does not do (honest limits)

- The key denylist is defense in depth, not a guarantee: a value under an innocent key is recorded as you gave it. Do not put secrets or personal data in attributes.
- The default remains unbounded: opt-in rotation above is not a retention guarantee across independent writers or manual file changes.
- No opt-in content capture, no sampling, no network exporters, no multi-tenant tagging.
- Verified in CI (3.10, 3.12): the core and the adapter's unit tests. The adapter is also verified against a real RagLeap in CI (Python 3.11, Postgres 16 with pgvector, fake embedder and generator; see Integration tests). Not verified: real LLM providers (the usage keys in the tests come from a fake shaped like the real providers), vector backends other than pgvector, spans handed between threads, Windows file permissions.

## Threat model (0.2.0)

What ragleap-trace protects, against what, and what it does not. It is a local library: no network, no server, no stored credentials.

**Assets:** the content that flows through your pipeline (prompts, answers, file names, user text), the availability of your application, and the trace file.

**Trust boundary:** your application code and ragleap-rag are trusted callers, but they can pass sensitive data by accident. Anyone who can read the trace file or the process memory is outside what this library defends.

| Threat | Mitigation in 0.2.0 | Evidence | Residual risk |
|---|---|---|---|
| Content recorded by accident | Denylisted keys are never recorded; the ragleap-rag adapter copies only an allow-list (counts, booleans, provider name, token numbers, lengths); only `str`, `int`, `float` and `bool` values are kept; exceptions are recorded by class name only | Unit and integration tests, each with a break proof | A value under an innocent key is recorded as given |
| Tracing breaks your application | Exporter and handler errors are swallowed and counted in `tracer.dropped`; the caller's own exception always propagates unchanged | Tests and break proofs; real RagLeap integration tests | By default exporters run in the caller's thread, so a slow one slows the caller; `BackgroundExporter` is opt-in and may drop records |
| Unbounded data per span | Name 128, key 64, 32 attributes, strings cut at 256 | Tests and break proofs | By default the JSONL file has no size limit; rotation is opt-in |
| Trace file readable by others | Created with mode 0600; an existing group- or world-readable file is refused | Tests and break proofs on POSIX | Windows permissions are not verified; no encryption at rest |
| Events paired with the wrong query | Pairing is per thread and per asyncio task | Thread and asyncio tests; real RagLeap integration tests | Two streams interleaved in one thread or task can pair wrongly |
| Silent data loss when ragleap-rag changes an event | Contract tests fail if an event key the adapter relies on disappears | Integration contract tests; breaks simulate renamed keys | Only the keys the adapter uses are checked |
| Supply chain | No runtime dependencies (`dependencies = []`); the CI actions are pinned to commit SHAs; releases are published from the release workflow through PyPI trusted publishing (no stored token) | `pyproject.toml`; the workflow files; the TestPyPI dry run published through trusted publishing, and its files carry a provenance record naming the repository, workflow and environment | You still trust the PyPI account and the GitHub repository; there is no signature beyond that provenance record |

The opt-in background wrapper limits pending records and reports background delivery failures and drops separately. It cannot interrupt a blocked delegate, and synchronous export is unchanged.

**Out of scope in 0.2.0:** hostile code in the same process, multi-tenant separation (no tenant tagging), retention policies, network exporters, sampling, and opt-in content capture (which would need ragleap-security and fail closed).

## Development

```
pip install -e ".[test]"
pytest
python scripts/mutation_check.py   # breaks each protection in a temp copy; every break must be caught
```
