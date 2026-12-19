# AI court control rods: brakes on junk, duplicate and runaway agents

Status: **library only, nothing calls it yet** (issue #2100, part of the nth agentic system, issue #2079, see ai-court.md and the method in issue #2058). This page describes `core/court/rods.py`. It is plain code: no model, no network, no database, nothing about subjects, people or model names. It helps an operator keep a group of agents small, useful and accountable; it does not make a result true.

## What it is for

The method splits a question into many small agents (fission) and joins their results again (fusion). Without brakes a bad plan could spawn agents without end, repeat the same question, let a helper spawn helpers of its own kind, or burn the whole token budget. The rods are the brakes. They are **derived from the proof log**, so they cannot be argued with: the answer to "may this agent start?" depends only on the records already written, and after a restart the same records give the same answers.

## How an orchestrator uses it

1. Read the case's proof log records (`prooflog.read(case_id)["records"]`).
2. Ask `admit_spawn(records, request, limits, templates, now)`.
3. If the answer is ok, write a `spawn` record with `spawn_payload(request)`. If it is refused, write a `refusal` record with `refusal_payload(request, codes)`: the fuse and the counters read those records.
4. When an agent ends, write a `note` record `{"done": agent}` (finished) or `{"stop": agent, "reason": ...}` (stopped). A person can write a `human` record (below).
5. Between steps ask `check_progress` (one agent), `package_gain` (one work package) and `fuse` (the whole case).

A request has these fields: `agent`, `parent`, `template`, `package`, `question`, `inputs` (evidence ids), `expected` (what the agent must hand back), `accept` (the name of the check that accepts it) and `tokens` (its planned cost). The names of agents, packages and inputs are 1 to 64 letters, digits, dots, colons, hyphens or underscores. A question is at most 2000 characters and there are at most 50 inputs. `orchestrator` is the name of the top of the tree.

## Records the rods read

Times are the `at` text of each record (ISO, with a time zone) and the current time is passed in as `now`: the code never reads a clock. Tokens are the `tokens` number of each record.

- `spawn`: payload with `agent`, `parent`, `template`, `package`, `question`, `inputs`. A spawn that is malformed, repeats an agent, or names an unknown parent is ignored and counted in `ignored`.
- `note`: `{"done": agent}`, `{"stop": agent}`, `{"answered": question}` (a gain), `{"fuse": "pause"}` or `{"fuse": "resume"}`.
- `human`: `{"action": "pause" or "resume" or "stop", "target": "case"}`, or `{"action": "stop", "target": "package" or "agent", "id": ...}`. Only a person's `resume` lifts a pause, and nothing lifts a stop of the whole case.
- `check` with `{"ok": true}` or `{"ok": false}`, and `evidence`: these are the progress signals.
- `refusal` with `{"gate": "rods", "codes": [...]}`: refusals of other gates are not counted here.

## The templates (the registry)

`templates` is data given to the rods, never a list inside them (issue #2085). It is a list of names (every template is then a specialist) or a dictionary from name to role: `leader`, `specialist` or `worker`. At most 200 templates. Only the orchestrator and a live leader may spawn; a specialist or a worker never.

## Limits

`limits(**overrides)` gives the limits as data. Every limit is a whole number from 1 up to its highest allowed value. The defaults are only a start: the maintainers decide them (issue #1842) and an operator may lower them.

| Limit | Default | Highest | Meaning |
|---|---|---|---|
| `max_depth` | 3 | 10 | levels under the orchestrator |
| `max_width` | 5 | 50 | children ever spawned by one parent (a stopped child still counts) |
| `max_live` | 10 | 200 | agents alive at the same time |
| `max_total` | 50 | 1000 | agents ever spawned in the case |
| `max_tokens` | 200000 | 1000000000 | tokens in all records plus the new agent's plan |
| `max_seconds` | 3600 | 1000000 | seconds since the first record |
| `max_rounds` | 5 | 50 | rounds of cross-examination: kept here for `crossexam.py` (issue #2058), not used by the rods yet |
| `spawn_per_minute` | 10 | 600 | spawns inside the last 60 seconds |
| `progress_steps` | 3 | 100 | steps without gain before an agent is stopped |
| `progress_failures` | 3 | 100 | failed acceptance checks in a row before an agent is stopped |
| `min_gain` | 1 | 1000 | verified items a package must add over its last steps |
| `fuse_seconds` | 60 | 3600 | the window the fuse looks at |
| `burn_per_minute` | 20000 | 100000000 | tokens per minute the fuse allows |

Every function that takes `limits` accepts `None` (the defaults), the plain dictionary, or the whole answer of `limits()`.

## admit_spawn

`admit_spawn(records, request, limits, templates, now)` answers `{"ok": True, "key": ..., "depth": ...}` or `{"ok": False, "error": "refused", "codes": [...]}` with **every** code that applies, in the order of the list below. The key is the SHA-256 of a canonical form: the template, the question (Unicode normalised, lower case folded, spaces collapsed, closing full stops, question marks and similar marks removed) and the sorted, unique input ids. Two requests with the same key are the same work.

The refusal codes:

- `case_paused`: the fuse or a person paused the case.
- `case_stopped`: a person stopped the case.
- `bad_request`: the request is not shaped as described above (when this applies, no other check is made).
- `agent_exists`: the agent name is taken, or is `orchestrator`.
- `unknown_template`: the template is not in the registry.
- `bad_package`: the parent is an agent and the package is not the parent's package (only the orchestrator opens a package).
- `package_stopped`: a person stopped this package.
- `parent_not_allowed`: the parent is not the orchestrator or a live leader.
- `no_expected_output`: `expected` is missing or blank.
- `no_accept_check`: `accept` is missing or blank.
- `duplicate`: the same key as a live or finished agent: use the earlier result. A stopped agent may be tried again.
- `recursion`: the same template as an ancestor in the same package.
- `too_deep`: the new agent would be deeper than `max_depth`.
- `too_wide`: the parent has already had `max_width` children.
- `too_many_live`: `max_live` agents are alive.
- `too_many_total`: `max_total` agents have been spawned.
- `over_budget`: the tokens spent plus this agent's plan would pass `max_tokens`.
- `out_of_time`: more than `max_seconds` since the first record.
- `spawn_rate`: `spawn_per_minute` or more spawns in the last 60 seconds.

Other answers are `bad_records`, `too_many_records` (more than 5000), `bad_templates`, `bad_now` (not a time with a time zone), `bad_limits`, `bad_limit` and `unknown_limit`.

## spawn_payload

`spawn_payload(request)` gives the payload of the `spawn` record for an admitted request (the question in its normalised form, the inputs sorted, and the key), or `bad_request`.

## refusal_payload

`refusal_payload(request, codes)` gives the payload of the `refusal` record: the gate name, the agent and the sorted codes. Anything that is not a list of known refusal codes gives `bad_codes`.

## near_duplicate_flags

`near_duplicate_flags(records, request)` lists agents of the same template and package whose question shares at least 4/5 of its words with the new one without being the same question (at most 20). It is only a flag, never a refusal: whether two questions mean the same is a judgement for the orchestrator or a person, and the rods never decide it.

## check_progress

`check_progress(records, agent_id, limits)` answers `continue` or `stop` with a reason: `failed_checks` (the last `progress_failures` checks of the agent all failed, records of other kinds in between do not reset the count), `no_gain` (the agent has written `progress_steps` records and none added a verified check, a cited evidence item or an answered question), `ended` (the agent is already done or stopped) or `progressing`. An unknown agent gives `unknown_agent`.

## package_gain

`package_gain(records, package, limits)` is the stop rule of fission for a work package: over the last `progress_steps` records of the package's agents, fewer than `min_gain` verified items means `stop_splitting`; fewer than `progress_steps` records means `too_early`, and the answer is `continue`. An unknown package gives `unknown_package`.

## fuse

`fuse(records, limits, now)` answers `{"state": "ok"}` or `{"state": "pause", "reason": ...}`. It counts the attempts to spawn (admitted and refused) and the tokens inside the last `fuse_seconds` seconds, as a rate per minute: more than `spawn_per_minute` attempts gives `spawn_rate`, more than `burn_per_minute` tokens gives `token_burn`, and a case that is already paused gives `already_paused`. The caller writes the pause as a `note` record; the fuse itself writes nothing.

## counters

`counters(records)` gives the live numbers for a dashboard: spawned, alive, finished, stopped, refused by code, duplicates, packages stopped, paused, stopped case and tokens.

## live_state

`live_state(records)` gives every agent with its parent, template, package, depth and status (`live`, `done` or `stopped`), the children of each parent, each package, the totals, the tokens, whether the case is paused or stopped and why, the spawn times, and how many records were ignored.

## What it does not do

It does not start or stop an agent by itself, it does not read the clock, and it does not decide whether an answer is true: it only limits how many agents run, and in what shape. It cannot tell a useful question from a useless one, so a determined orchestrator can still waste the budget inside the ceilings; the ceilings are what stop it. The defaults are chosen by the maintainers, and nothing here claims that a case run with these limits is correct. Every refusal is written to the log, so a person can ask why an agent did not start.
