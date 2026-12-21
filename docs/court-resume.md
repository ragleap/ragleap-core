# Resume where it stopped

Status: **library only, nothing calls it yet** (issue #2082 part 1, part of #2079). This page describes `core/court/resume.py`. No database, network or model call: the caller passes a store, a clock and the function that does a step.

## How it works

A package is an ordered list of steps, each `{"name", "inputs"}`. `run_package(...)` runs it or resumes it.

- **Idempotency key:** a hash of case, package, step name, inputs and all earlier results. A step with a saved result is not run again.
- **States:** `planned`, `running`, `closed`, `stopped` (attempts used up: "cannot decide" and the reason) and `failed` (a step returned something unusable).
- **Leases:** one worker holds a package at a time. A long step calls `heartbeat()`. An expired lease can be taken over, and the old worker stops.
- **Retries:** each attempt is counted before the step runs, so a step that keeps crashing the process still stops. The step function gets the attempt number, so it can pick another key or model (see court-model-router.md).
- **After a restart:** `resumable(store, tenant, case, now)` lists the packages to pick up. Running one again is also the explicit resume.

## The limit

If a process dies after a model answers and before the answer is saved, that step runs again. A crash test covers each store write: only this window repeats a call. A worker that lost its lease during a long call may also have paid for a call that another worker makes again.

## Proposed table (not applied)

```sql
CREATE TABLE court_packages (
    tenant_id uuid NOT NULL, case_id uuid NOT NULL, package text NOT NULL,
    state text NOT NULL CHECK (state IN ('planned','running','closed','stopped','failed')),
    owner text, token bigint NOT NULL, lease_until double precision NOT NULL,
    attempts jsonb NOT NULL, reason text, version bigint NOT NULL,
    PRIMARY KEY (tenant_id, case_id, package)
);
CREATE TABLE court_step_results (
    tenant_id uuid NOT NULL, case_id uuid NOT NULL, step_key char(64) NOT NULL, result text NOT NULL,
    PRIMARY KEY (tenant_id, case_id, step_key)
);
```

A database store must keep two rules: a package is updated only at the expected `version`, and the first result saved for a key is kept. Tenant foreign keys and erasure must follow the other court tables.

## Not included

The database store, start-up wiring, the proof log record "resumed from record N", the live view (#2081) and reading the records of the work packages from #1924 (see court-packages.md). Results are limited to 20000 characters and must be JSON.
