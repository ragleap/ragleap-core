# Live observability of a case

Status: **library only, nothing calls it yet** (issue #2081 part 1, part of #2079). This page describes `core/court/observe.py`. No database, network or model call.

## Events

Kinds: `spawn`, `assignment`, `model_call_start`, `model_call_end`, `checker_call`, `question`, `answer`, `admission`, `fusion`, `stop`, `fallback`, `error`, `checkpoint`.

Each event has `id` (counted per case), `kind`, `case` and `at`. Optional names: `agent`, `parent_agent`, `package`, `role`, `side`, `model`, `status`. Optional numbers: `parent` (an earlier event id), `tokens_in`, `tokens_out`, `cost_micro` (millionths of a currency unit), `latency_ms`. `choice` says why a model was chosen: `user_profile`, `task_profile`, `automatic` or `fallback`.

A name is up to 64 letters, digits or `_ . : -`. There is no free text, and any other field is refused.

## The bus

`Bus(clock, enabled=False, ...)` is off unless switched on. `publish`, `events` (filter by agent, package, side, or after an id) and `subscribe` name the tenant and the case. It keeps at most `max_events` per case and `max_cases` per tenant; a tenant with too many cases loses its own oldest one, with its subscribers. A failing subscriber is counted and ignored.

## Views

`tree(events)` returns one node per agent with its parent, children, own totals and subtree totals. `totals(events)` returns tokens, cost, calls, error and fallback rates, verified and refused claims, open questions and per-package times. Both work on any part of a saved list, so a finished case can be replayed.

`bus.resume_listener(tenant, case)` turns the events of `core/court/resume.py` into `checkpoint` events.

## Limits

- The bus is in memory in one process. A restart loses it, and two processes do not share it.
- The number of tenants is not limited.
- A name field cannot tell a secret from a name: never put a key in one.
- Totals cover only the events still kept.
- Who may read a case is the caller's job (#1943).

## Not included

Dashboard views, server-sent events, durable events from the proof log, access roles and budget or stall alerts.
