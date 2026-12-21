# Model router: which model, which key, what next

Status: **library only, nothing calls it yet** (issue #2080 part 1, part of #2079). This page describes `core/model_router.py`. It is plain code: no network, no model call, no secrets. Model names are not in the code; they are in data (`core/model_router_example.json` is an example with invented names).

## The data

- `models`: the capability table. Each row has `provider`, `model`, `family`, `context_window`, `tool_use`, `reasoning`, `cost` and `latency` (1 to 3), `local`, `needs_key` and `entered` (the date the row was written).
- `profiles`: a name and an ordered list of models. An entry may limit the key names with `keys`.
- `tasks`: the kinds of step. Each may name a `profile`, a `min_reasoning`, `tool_use`, or `no_model` (done by code).
- `rules`: for each error class (`rate_limit`, `auth`, `timeout`, `outage`, `bad_output`, `refusal`), what to try next, in order: `other_key`, `other_model`, `other_profile`. In the example a refusal is not retried.
- `fallback_profiles` and `cooldown_seconds`.

## What it does

- `validate_config(config)` checks the data and names the first bad part.
- `candidates(config, task, tenant, health, now, ...)` returns the ordered choices and the reason. `tenant` lists the enabled models and the tenant's own key names per provider. If the task's profile is not defined, the cheapest and fastest model that meets the needs is chosen.
- `next_choice(config, choices, failed, error, tried)` applies the rule table.
- `record(health, provider, key_ref, outcome, now, cooldown_seconds)` returns a new key health table. An authentication error marks a key bad; a rate limit cools it down. `bad_keys(health)` lists what to report.

`profile="..."` is the user's override: it is used even if the model is below the task's needs. `local_only=True` leaves only local models. `avoid_family` puts another model family first; it is a preference, not a rule.

## What it does not do

- It does not call a provider or read a key, and it is not wired into `core/generation.py`, tenant settings or the dashboard. Those come later, after security review.
- It does not work out the kind of a step from its text: the caller says which task it is.
- It does not check `context_window` against the size of a request, and has no per-entry limits.
- The caller must keep one health table per tenant and save it. Two processes updating one table need their own locking.
- A key name must be a name, not a key: the router cannot tell the difference.
- "Local only" trusts the `local` flag in the data.
- The proof log and the live view (#2081) are not connected.
