# Throughput checks

`http_throughput.py` measures requests per second and latency percentiles of a running RagLeap app. It uses only the
Python standard library. It is a measurement tool: no throughput number is claimed for RagLeap until it has been
measured on the hardware you care about, and any number you quote must come with the machine, the model settings and
`WEB_CONCURRENCY`.

## Run it

```bash
read -rs RAGLEAP_PERSONAL_KEY; export RAGLEAP_PERSONAL_KEY      # nothing is shown; paste the key, press Enter
python3 benchmarks/http_throughput.py --url http://127.0.0.1:8000 --paths /health,/me \
    --key-env RAGLEAP_PERSONAL_KEY --concurrency 8 --seconds 10
```

`/health` needs no key and shows the cost of the web server alone. `/me` needs a key and also shows the cost of
checking it. Use `--json` for machine-readable output. The tool limits itself to 64 threads and 300 seconds. It exits
with 1 if any request failed. Do not point it at a server other people are using.

It only sends GET requests to the paths you name. It does not call the model, so it says nothing about chat speed,
which depends on the model provider and the model.

## Web workers

The app starts one web process by default. Uvicorn reads `WEB_CONCURRENCY` from the environment, so setting it in
`.env` (for example `WEB_CONCURRENCY=2`) starts that many processes. More processes only help when the machine has
spare CPU cores and memory; on a 1 CPU server they do not. Measure before and after.

State that is per process, so it behaves differently with more than one process:

| State | With N processes |
|---|---|
| Failed-login throttle | Each process counts alone, so the limit is up to N times higher |
| `/metrics` counters | Each scrape reaches one process, so the counts are partial |
| Key and owner lookups | Cached for 30 seconds in each process |
| Scheduled jobs | Safe: one process holds a database lock and runs them |

## Queue workers

Queue workers (`docker compose --profile queue up -d --scale worker=3`) only run integration syncs, and only when
`REDIS_URL` is set. Without `REDIS_URL` the app runs syncs itself and the worker idles.

## Measure ingestion and chat separately (#1815)

Use a fresh, **disposable** RagLeap instance bound to loopback with a disposable
database and local/model test settings. These commands create synthetic documents
and may make calls to the configured model: do not use a shared instance, real
data, a remote model provider, or a production database. Tear down the test stack
and its volume afterwards. This benchmark deliberately refuses a non-loopback
origin.

```bash
rev=$(git rev-parse HEAD)
setup='2 vCPU / 4 GiB RAM; WEB_CONCURRENCY=1; disposable PostgreSQL; local <model/version>'
python3 benchmarks/rag_workload.py --disposable-local-instance --phase upload \
  --count 100 --clients 8 --revision "$rev" --setup "$setup" > upload.json
python3 benchmarks/rag_workload.py --disposable-local-instance --phase chat \
  --count 100 --clients 8 --revision "$rev" --setup "$setup" > chat.json
```

Set the real server values in the label; that label is not a setting applied by
the client. For an authenticated local install pass `--key-env BENCHMARK_KEY`
with an existing throwaway key set in the environment. The upload phase runs
before chat so there is data to retrieve. Each timed request uses a new HTTP
connection; successful counts are validated against the response shape. Report
the successful documents/min and answers/min, error counts and p50/p95
successful-request latency. A nonempty answer is not a correctness evaluation.

Repeat at least three times for each worker count on each machine size, keeping
the model, warm-up policy, corpus, parallel clients and database fixed. Reset
the dataset between repetitions; verify the server's actual worker count.
Record CPU/RAM limits, database, model/runtime, commit and whether model/cache
was warm. Report individual measurements or their median with range, rather
than extrapolating to other deployments.

**Queue delay is separate.** The RQ workers process integration syncs, not
`/upload` or `/chat`. In a fresh local Redis/RQ stack, submit a fixed batch of
synthetic integration-sync jobs, record their job IDs and export
`enqueued_at` and `started_at` from the refreshed RQ job records. Calculate
`(started_at - enqueued_at).total_seconds()` per started job and report p50/p95
with the submitted, started, failed and unfinished counts. Record Redis/RQ
versions, actual worker count and queue depth at start. Use a fresh queue for
each run and keep producer and workers on the same time source. Do not report
HTTP latency as queue latency, and do not treat unstarted jobs as zero delay.

The offline reporter `queue_delay.py` calculates these counts and nearest-rank
percentiles from a saved batch, without connecting to Redis or a model:

```bash
python3 benchmarks/queue_delay.py queue-batch.json --revision "$rev" \
  --setup 'CPU/RAM; Redis/RQ versions; actual workers; initial queue depth'
```

Export the submitted IDs separately and refresh each job at a declared cutoff.
For example, the following **synthetic fixture** illustrates the input shape
(not a measured result):

```json
{
  "submitted_job_ids": ["job-one", "job-two"],
  "jobs": [
    {"id": "job-one", "status": "finished", "enqueued_at": "2026-01-01T12:00:00Z",
     "started_at": "2026-01-01T12:00:02Z"},
    {"id": "job-two", "status": "queued", "enqueued_at": "2026-01-01T12:00:00Z",
     "started_at": null}
  ]
}
```

For each refreshed RQ Job, map its `id`, `get_status(refresh=True)` (the enum
value, not its Python representation), `enqueued_at`, and `started_at` to these
fields. Serialize timestamps as ISO 8601 with explicit offsets; if the RQ
version returns naive UTC datetimes, attach UTC only when that time basis has
been verified. Keep a single attempt per job (disable retries and requeues),
and only the fresh synthetic batch of immediately enqueued jobs. Preserve missing IDs in the
submitted list; the reporter counts unavailable records separately, never
as zero delay. It rejects duplicate or unrelated IDs, impossible time order,
and inconsistent status/timestamps. It reports queue delay for every observed
started job, including failed or still-running jobs, and reports null p50/p95
when none started. Failed, unfinished, stopped, canceled or missing records
produce a nonzero exit status, even though the partial report is printed.
Do not quote delay percentiles without their denominators or treat the fixture
as a performance result. The two-machine measurements are still required.
