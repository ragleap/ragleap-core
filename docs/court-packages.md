# AI court: work packages

Status: **library only, nothing calls it yet** (issue #1924, part of the AI court, see ai-court.md). This page describes `core/court/packages.py`. It is plain code: no network, no database, no files, no model and no clock. Every function returns a dictionary with `ok` and never raises.

## What it is for

A work package is one question with its inputs, a token budget, a depth, a deadline and an owner. The module checks proposed packages, keeps the sum of their budgets within the case budget and merges duplicates. It also decides whether an agent may be started for a package, and it ends a package with claims or with an explicit "no result".

It adds records, not limits: the numbers come from the control rods (court-rods.md) and from `core/court/orchestrator.py`.

## Who reads the clock and the database

The caller. Before each call:

1. Read all records of the case with `prooflog.read`, page after page from `after=0`, and join them. This is `records`. One read returns 200 records when nothing else is asked, and at most 1000.
2. Call `prooflog.verify(case_id)`. Its answer is `chain`.
3. For `define`, pass `ledger.list_evidence(case_id)["evidence"]` as `evidence`.
4. Pass the `token_budget` of the case as `case_tokens`.
5. Pass the time as `now`: a `datetime` with a zone of the standard library (`datetime.timezone` or `zoneinfo.ZoneInfo`), or ISO text with a zone.
6. For `result`, pass `ledger.list_claims(case_id)["claims"]` as `rows`.

Then write every entry of the answer with `prooflog.append`, in order, before anyone reads the log for the next call. A refusal by a rule has entries too: write them, so that the stop is recorded.

Two callers must not decide from the same reading of the log. Use one controller for a case, or keep the row of the case in `court_cases` locked (`SELECT ... FOR UPDATE`) in a transaction of the caller, from the reading to `prooflog.append(..., cur=cur)`. `prooflog.read` and `prooflog.verify` use their own connection, so they see the new records only after the commit. Commit before the next reading.

Nothing is read out of a log whose chain was not verified, or that is not the whole log: the number of records, their `seq` values and the digest of the last one must match `chain`. A part of a log would hide packages, and a hidden package is free budget.

## The package

A package is a dictionary with exactly these nine keys.

| Key | Rule |
|---|---|
| `id` | 1 to 64 letters, digits, dots, colons, hyphens and underscores, starting with a letter or a digit |
| `question` | one text, not blank, printable, at most 2000 characters |
| `field` | an identifier in `fields` |
| `inputs` | a list of distinct evidence refs such as `E1`, at most 50, each in `evidence`; it may be empty |
| `budget` | a whole number of tokens, 1 to `case_tokens` |
| `max_depth` | a whole number, 1 to the `max_depth` of the rods; 1 is an agent under the orchestrator, so such a package is never split |
| `deadline` | ISO text with a zone, at most 40 characters, later than `now`; stored in UTC |
| `must_cite` | `True` |
| `allowed_tools` | a list of at most 24 distinct identifiers, each in `tools` |

The id `define` is reserved: it is the subject of a refused definition. Inputs are stored in the order of their numbers, tools in alphabetical order. A package without inputs can only end without a result, because its claims could cite nothing.

A package never changes. More evidence means a new package. The first record that defines an id counts, and a later one changes nothing.

Two packages are duplicates when their questions have the same normal form and their inputs are the same. The normal form is the one of the rods: Unicode NFKC, case folded, white space collapsed, closing marks removed. The field, the budget and the other keys do not count.

A duplicate is merged, not run twice. The package that the log held first is kept; among new ones it is the one with the smallest id. The kept package keeps its own budget, inputs, deadline and owner. The budget of the duplicate is not added to the sum, its owner gets no right over the kept package, and its id cannot be used again. A duplicate of a package that ended without a result is merged too.

## Records

Every entry is `{"kind", "agent", "payload", "tokens"}`. The agent is empty and the tokens are 0, except in a `spawn`.

| Entry | Kind | Payload |
|---|---|---|
| a definition | `note` | `packages` is `defined`; `package`, `owner`, `key`, and the other keys of the package: `question`, `field`, `inputs`, `budget`, `max_depth`, `deadline`, `must_cite`, `allowed_tools` |
| a merged duplicate | `note` | `packages` is `merged`; `package`, `owner`, `into` (the kept id), `key`, and `differs` (the names of the keys that differ, never `question`, `inputs` or `id`) |
| a refusal by a rule | `refusal` | `gate` is `packages`; `subject` is the package id, or `define`; `codes`; and `agent` for a refused spawn |
| an admitted spawn | `spawn` | the payload of `rods.spawn_payload(request)` and the `field` of the package; the record has the new agent and its planned tokens |
| a refusal by the rods | `refusal` | exactly the payload of `rods.refusal_payload(request, codes)`, before the record of this module |
| a result | `message` | `packages` is `result`; `package`, `owner`, `outcome`, and `claims` (a list of refs) when the outcome is `claims`, or `reason` when it is `no_result` |

`key` is the SHA-256 of the normal form of the question and the inputs.

When the log is read back, a record of this module counts only if it is exactly the entry the module would have written, at a valid place. `state` counts the others: `skipped` for a record that is malformed or breaks a rule, `ignored` for a valid one that came too late (the id is known already, or the package has a result). A result by another owner, or with a claim of another result, is `skipped`.

- A `defined` record that would take the sum of budgets over `case_tokens`, or a count over its limit, does not count. So a forged record cannot raise the total.
- A second `defined` record with the key of an earlier package is read as merged into it, and is in no counter.
- For a refusal, only the codes and the ids are checked, not the order of the codes. A refused definition belongs to no package and is in no counter.
- A refused spawn or a refused `result` for an id that is not a counted package shows under `skipped` too, so `skipped` is not a count of forged records.

What the other modules make of these records:

- `orchestrator.next_step` reads the `spawn` record. The definition is a `note`, which it does not read. The refusal of this module has no `package` key, so one refused spawn does not stop the whole plan.
- `orchestrator.next_step` waits for a package until it has a `message` or `check` record. The result record is a `message` with `package`, so the wait ends, also after `no_result`.
- `orchestrator.budget` charges the `spawn` record, because it has a `field` and an agent. For a field that is not in `orchestrator.FIELD_ROLE` it does not.
- The rods see an ordinary agent, and count their own refusals. They pass over the other records of this module, except that the first record of the log starts their clock.
- The report of the proof log lists the refusals. It prints nothing about a check, because no `check` record is written.

## share

`share(case_tokens, weights)` gives each package a budget by weight, with `tokens.allocate`. `weights` is `{package id: whole number of at least 1}`. The answer has `budgets`, which add up to exactly `case_tokens`. It is refused with `bad_weights` when a package would get no token.

## define

`define(records, chain, evidence, packages, owners, *, case_tokens, fields, tools, now, limits=None, max_packages=64, max_children=8)` defines packages, all of them or none.

- `packages` is a list of at least one package. `owners` names exactly the packages of the call. It is `{package id: owner}`, and an owner has the form of an `id`.
- `fields` and `tools` are the catalogues of the deployment: a list, tuple or set of identifiers.
- `limits` is what the rods take: `None`, a dictionary, or the answer of `rods.limits`. Only `max_depth` is used here.
- `max_packages` and `max_children` can be lowered, never raised, and are at least 1.

The budgets of the packages in the log and of the new ones may add up to `case_tokens`, not more. One package whose budget alone is above `case_tokens` is refused with `over_budget`. That holds for a duplicate too.

The answer has `defined` (the new ids), `merged` (`{id: kept id}`) and `entries`, one for each package in the order of their ids.

## admit

`admit(records, chain, request, *, case_tokens, templates, now, limits=None)` answers one spawn request. `request`, `templates` and `limits` are the ones of `rods.admit_spawn`, which is asked first with the whole log. Lists in a request must be lists, not tuples. Then the rules of the package apply:

- The package is defined, not merged, and has no result yet.
- The request plans at least 1 token. The rods accept 0, but a cap means nothing against 0.
- Its inputs are among the inputs of the package.
- Its tokens and the tokens of every record that names the package stay within the budget of the package.
- The new agent is not deeper than the `max_depth` of the package. Depth counts as in the rods.
- `now` is not after the deadline.

An admitted request gives `package`, `agent`, `depth` and `entries`. A refusal names every code that applies, those of the rods first. When a rule of the rods applies, their own record comes before the one of this module, so the fuse and the counters see it. A refusal does not end a package.

The token limit of the rods for the case (`max_tokens`, 200000 unless `limits` says otherwise) applies next to `case_tokens`. Raise it when the case budget is larger.

The rods take the time of the first record of the log, also one of this module, as the start of `max_seconds` (3600 unless `limits` says otherwise). A later deadline needs a higher limit.

## result

`result(records, chain, rows, *, case_tokens, package, owner, claims=None, reason=None)` ends a package. Only its owner can. Exactly one of the two is given:

- `claims`: a list of 1 to 200 distinct claim refs such as `C1`. Each claim exists in `rows`, cites at least one item, cites only inputs of the package, and is in no other package's result.
- `reason`: why there is no result. One of `empty`, `failed`, `claims_refused`, `limit`, `budget`, `deadline`, `needs_evidence` or `stopped`.

An empty list of claims is refused, so a package with nothing to show ends only with an explicit `no_result`. The first result counts. The answer has `package`, `outcome` and `entries`.

A package that needs more evidence ends with `needs_evidence`. The request for the evidence goes the existing way (court-messages.md, court-evidence-stop.md), and the wider package is a new one with a new id.

## state

`state(records, chain, *, case_tokens, now=None)` says what the log holds:

- `packages`: `{id: package}` in the order of the log. Each has the values of the package, its `owner` and its `key`, and what follows below.
- `merged`: `{id: kept id}`.
- `open`: the ids without a result record. Nothing can be read from their silence.
- `with_claims`: the ids that ended with claims. Only these have a result. A `no_result` and a merged id are not agreement with anything: a merged pair is one result, not two that agree.
- `skipped` and `ignored`: how many records of this module did not count.

For each package:

- `agents`: the names of its agents, as the rods read them.
- `tokens`: the tokens of every record that names the package.
- `refusals`: `{code: how often}` from the refusals that name the package, for spawns and for results.
- `overdue`: whether `now` is after the deadline of a package that is still open. `overdue` is `True` or `False`, `None` when `now` is not given, and `False` once the package has a result.
- `status`: `defined` (no agent yet), `running`, `result` or `no_result`.
- `outcome`: `claims`, `no_result`, or `None` while the package is open. `claims` and `reason` hold what the result record says, else `None`.

## Refusal codes

A call that a rule stops answers `{"ok": False, "error": "refused", "codes", "problems", "entries"}`. `codes` holds each code once, in this order, after the codes of the rods (see court-rods.md). `problems` says which package each one is about (`{"code", "package"}`, sorted by id and then by code, at most 64). Write the `entries`, and the stop is on record.

- `package_exists`: the log holds this id, as a package or as a merged duplicate.
- `duplicate_id`: two packages of the call have this id.
- `unknown_field`: the field is not in `fields`.
- `unknown_tool`: a tool is not in `tools`.
- `unknown_evidence`: an input is not in `evidence`.
- `depth_over_limit`: `max_depth` is above the one of the rods.
- `deadline_passed`: the deadline is not later than `now`.
- `too_big`: the payload of the entry is too long for the proof log. For a definition this is checked last, when no other rule stops the package.
- `too_many_packages`: the case would have more than `max_packages` packages.
- `too_many_merged`: the case would have more than 64 merged ids.
- `too_many_children`: the owner would have more than `max_children` packages.
- `over_budget`: the budgets would add up to more than `case_tokens`.
- `unknown_package`: no such package is defined.
- `package_merged`: the package was merged into another one.
- `package_ended`: the package has a result.
- `no_tokens`: the request plans no tokens.
- `inputs_widened`: the request has an input that the package does not have.
- `over_package_budget`: the tokens would pass the budget of the package.
- `too_deep_for_package`: the agent would be deeper than the `max_depth` of the package.
- `past_deadline`: `now` is after the deadline of the package.
- `not_the_owner`: another owner than the one on record.
- `unknown_claim`: a claim is not in `rows`.
- `claim_without_citation`: a claim cites nothing.
- `claim_outside_inputs`: a claim cites an item that is not an input of the package.
- `claim_in_another_package`: a claim is in the result of another package.

## Error codes

The arguments or the log cannot be used: `{"ok": False, "error": code}`, and there is nothing to record.

- `bad_records`: `records` is not a list of dictionaries.
- `too_many_records`: more than 5000 records.
- `bad_chain`: `chain` has not the form of an answer of `prooflog.verify`.
- `chain_not_verified`: the `ok` of `chain` is not `True`.
- `log_not_whole`: `records` are not all the records of the chain, in order.
- `bad_budget`: `case_tokens` is not a whole number from 1 to 10000000.
- `bad_now`: `now` is not a time with a zone, or its zone is not one of the standard library.
- `bad_evidence`: `evidence` is not a list of ledger rows with a `ref`, or has more than 5000.
- `bad_packages`: `packages` is not a list with at least one package.
- `bad_package`: a package has not the form above. `where` is the first key that is missing or wrong. It is left out when the package is not a dictionary or has another key.
- `bad_owners`: `owners` does not name exactly the packages of the call, or a name has the wrong form.
- `bad_catalogue`: `fields` or `tools` is not a list, tuple or set of identifiers.
- `bad_weights`: `weights` cannot be shared.
- `bad_count`: `max_packages` is not from 1 to 64, or `max_children` not from 1 to 8.
- `bad_limits`: `limits` is not a dictionary of plain values.
- `bad_limit`: a limit is out of its range (the answer of the rods, with its `name`).
- `unknown_limit`: the rods have no such limit (their answer, with its `name`).
- `bad_request`: the spawn request has not the form that the rods need.
- `bad_templates`: the templates have not the form that the rods need.
- `bad_rows`: `rows` is not a list of claim rows with a `ref` and an `evidence` list, or has more than 5000.
- `bad_result`: not exactly one of `claims` and `reason`, a wrong form of one of them, or a package id or an owner of the wrong form.

## Limits

| What | Value | Where it comes from |
|---|---|---|
| records in one call | 5000 | `rods.MAX_RECORDS` |
| packages in a case | 64 | `orchestrator.MAX_PACKAGES` |
| merged ids in a case | 64 | the same number |
| packages of one owner | 8 | `orchestrator.MAX_CHILDREN` |
| characters of a question | 2000 | `rods.MAX_TEXT` |
| inputs of a package | 50 | `rods.MAX_INPUTS` |
| tools of a package | 24 | `specialist_cards` |
| characters in the payload text of an entry | 20000 | `prooflog.MAX_PAYLOAD` |
| tokens in a case budget | 10000000 | `ledger.MAX_BUDGET` |
| characters of a deadline text | 40 | new here |
| evidence rows in one call | 5000 | new here |
| claims in one result | 200 | new here |
| claim rows in one call | 5000 | new here |

The limits for agents (children, depth, total, live, tokens, time and rate) are the ones of the rods.

## What it does not do

- Nothing calls this module yet, and nothing here starts or stops an agent.
- The caller writes the entries. An entry that was not written did not happen.
- The module does not split a question. The clerk's packages come from the caller, and `define` only checks them.
- A record of the right form counts. Anyone who can add a log record can add one.
- The chain is the caller's word. The module checks that the records are the whole log, not that no record was changed.
- The case budget is the number the caller passes. Pass the same number each time.
- Two callers that decide from the same reading of the log do not see each other. Two definitions can then both be accepted although the case has room for only one, and the record written second does not count. Two spawns can then pass the budget of a package, or a limit of the rods, together. An agent can then be started after the end of its package.
- `state` does not mark a package whose records pass its budget, its depth or its end.
- Role shares are not checked here.
- The tokens of every record that names a package count against its cap, so a token can count twice. That errs on the strict side.
- The cap of a package is checked on planned tokens, when an agent is to be spawned. Tokens that an agent uses later count only when a record names the package, and nothing here stops a running agent.
- A deadline is checked when an agent is to be spawned. Nothing here stops an agent that is already running.
- `allowed_tools` is recorded and checked against the catalogue. Nothing here checks what an agent calls.
- An owner is a name supplied by the caller. The module cannot prove who an agent is.
- A reason for `no_result` is the caller's word.
- The claims of a result are checked against the claim rows at the time of the call. `state` does not check them again.
- A result says that a package returned claims. It does not say that a claim is true, or that it passed the proof gates.
- Upper and lower case do not count when two questions are compared, as in the rods: `CO` and `Co` are the same question here. `core/court/reuse.py` compares exact text.
- Two questions with other words that mean the same are not merged.
- A request refused only by a package rule is not counted by the fuse, which counts the rods' own refusals.
- A malformed spawn request is an error without a record, so the fuse of the rods does not count it.
- A log with more than 5000 records cannot be used.
- `state` checks the form of recorded packages again, not the catalogues or the ledger.
- `orchestrator.py` and `rods.py` hold different limits. This module uses the rods' limits for spawns and the orchestrator's two numbers for counts of packages.
- `orchestrator.plan` and `registry.plan` make package ids of different forms. Both forms are accepted here.
- `orchestrator.budget` does not charge a `spawn` record that was written from `rods.spawn_payload` alone, because it has no `field`. The record of `admit` has one.
- A registry leader package holds one question for each specialist. Here the one question belongs to the package, and an agent inside it may ask a part of it.
- `resume.run_package` does not read these records yet.
