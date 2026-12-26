# Live feed, alerts and replay

Status: **library only, no web route and no page yet** (issue #2081 part 2, part of #2079). This page describes `core/court/live_feed.py`. It builds on the events of `core/court/observe.py` (see court-observability.md). Standard library only.

## The feed

`open_feed(bus, tenant, case, viewer, may_read, last_event_id, agent, package, side)` starts a viewer. `may_read(viewer, tenant, case)` is a function the caller passes in; it must return exactly `True`. A refusal is the same for a case that does not exist, a viewer who may not read it, and a bus that is switched off: `forbidden`.

- `feed.poll(limit)` returns the next server-sent-event frames, in order, each event once, at most 100. The role function is asked again on every poll, so a viewer whose role is withdrawn is cut off at the next poll. With nothing new it returns a keep-alive comment.
- `last_event_id` is the `Last-Event-ID` header: return the opaque `generation:id` string from an SSE frame unchanged, or leave it empty. The generation changes on restart or case eviction, so a viewer receives retained events from the new generation even if its ids have already caught up. A `reset` frame (with the new generation's zero cursor) signals the discontinuity. Legacy plain numeric headers are accepted and reset when ahead of the current sequence, but cannot distinguish generations that have caught up. The numeric `last_id` in the poll result remains the local sequence, not the opaque reconnect cursor.
- If the bus no longer holds events the viewer never got (it keeps a limited number), a `gap` frame says which ids were lost.
- `feed.wait(seconds)` blocks until something is published, for the route to use between polls. `feed.close()` frees the place.
- The feed keeps no buffer of its own. A slow viewer cannot make memory grow; it reads the bus's bounded store after the last id it was sent.

`encode(event)` makes one frame (`id`, `event`, one JSON `data` line). The feed also passes its generation to encode, forming the opaque SSE id; the JSON event still contains an integer id. Only a known kind, valid generation and integer event id are written, so an event cannot add a line.

## Alerts

`alerts(events, now, case_budget, package_budgets, stall_after, warn_at=0.8)`: `budget_nearly_spent` at the warning line, `budget_spent` at the limit, for the case and for each named package (tokens in and out). `package_stalled` for an active package that has had no event for `stall_after`; packages that are closed, stopped, or failed are excluded. `now` uses the same unit as the event times.

## Replay

`replay_at(events, step)` returns the agent tree and totals after the first `step` events. `timeline(events)` returns one line per event with running totals. Both are limited to 5000 events and work on any saved list.

## Limits

- No web route, page or jsdom run. Whoever writes the route sends the frames and calls `poll` and `wait`.
- The bus is in memory and one process (see court-observability.md), so a restart loses the history and a replay of an older case needs events from the proof log, which is not connected.
- Alerts are computed when asked; nothing sends them.
- The role function is the caller's: this code only checks that it says `True`.
