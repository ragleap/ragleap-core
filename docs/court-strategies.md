# AI court strategy ladder: when stuck, try a different method

Status: **library only, nothing calls it yet** (issue #2157, part of the nth agentic system, issue #2079, the method in issue #2058 and the registry in issue #2085). This page describes `core/court/strategies.py`. It is plain code: no model, no network, no database, no clock and no randomness, and nothing about subjects, people or model names. It picks the next method to try; it does not make a result true.

## What it is for

On a hard case the court can get stuck: agents add nothing, checks keep failing, splitting the work stops paying, a question stays unanswered, the bench keeps saying "cannot decide". Doing the same thing again gives the same result. The ladder makes the court try a different method instead, chosen from a list of strategies that is data, in a fixed order, and it never tries the same one again on the same situation. When nothing is left, the court says so honestly.

## Free to think, strict to claim

Choosing a new strategy needs no person's permission. Everything else keeps its rules:

- the control rods (`core/court/rods.py`, issue #2100) still cap agents, tokens and time, and the ladder chooses nothing while they say stop;
- a strategy can only use what is already registered (templates, checkers, packs, model profiles, evidence types); it cannot grant itself a tool, a permission or a budget;
- a strategy record has no field for a limit or a budget, so it cannot raise one: raising a limit stays a maintainer decision (issue #1842);
- an idea becomes a claim only through the proof gates. A strategy makes hypotheses; it never replaces a check.

## Strategies are data

A registry is `{"version": 1, "strategies": [record, ...]}`, reviewed in a pull request like the templates of `core/court/registry.py`. Adding a strategy means adding a record, never code. A record has these fields:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | 1 to 40 characters: a lower case letter, then lower case letters, digits, `_` or `-` |
| `name` | yes | printable text, at most 80 characters |
| `text` | no | what to do, printable text, at most 400 characters |
| `changes` | yes | what it changes: one or more of `question`, `split`, `team`, `evidence` |
| `cost` | yes | the cost class: `cheap`, `medium` or `expensive` |
| `needs` | no | what must be registered first: `templates`, `checkers`, `packs`, `model_profiles`, `evidence_types`, each a list of at most 20 ids |
| `fits` | yes | the stuck signals it fits: one or more of the five signals below |
| `max_uses` | no | how often it may be used in one case, 1 to 3 (default 1) |

Any other field is refused (`unknown_field`). At most 100 strategies are in one registry, and two with the same id are refused.

Examples a registry may hold: reframe the question; split the work another way; try to disprove the leading answer; blind replication by an independent team; ask for the missing evidence (issue #1846); widen the search (issue #1845); reuse a method from a similar published case (issue #2000).

## The stuck signals

The signals come from the proof log records, never from an opinion:

| Signal | Where it comes from |
|---|---|
| `no_gain` | the rods' progress rule (`check_progress`) stops a live agent for no gain, or a `note` record `{"stop": agent, "reason": "no_gain"}` stopped a known agent |
| `failed_checks` | the same, with the reason `failed_checks` |
| `stop_splitting` | the rods' package rule (`package_gain`) says `stop_splitting` for a work package |
| `unanswered_at_limit` | the cross-examination (`core/court/crossexam.py`) closed at its round limit with a question still unanswered |
| `repeated_cannot_decide` | at least 2 `verdict` records say "cannot decide" |

Signals are read from the whole log of the case. Some stay once they show: a stop note keeps `no_gain` or `failed_checks` after the rods answer `ended` for that agent, the count of "cannot decide" verdicts only grows, and a closed cross-examination stays closed. The others are the rods' rules applied to live agents and packages now, so they can clear: a package that gains again no longer shows `stop_splitting`. A cross-examination closing note counts only when the cross-examination itself would have written it. A payload written as JSON text is read once, as the rods read it.

## The order of the ladder

Among the strategies that fit at least one current signal, are not used up and have not been tried on the current signals, the ladder takes:

1. the cheapest cost class first (`cheap`, then `medium`, then `expensive`; the order of the list, not of the alphabet);
2. then the best fit: the number of current signals that the strategy lists in `fits`;
3. then the name, then the id.

## Never a repeat, and how often

A strategy is never chosen twice on the same set of signals: trying it again on the same situation would give the same result. It may be chosen again when the signals have changed, but never more than its `max_uses` in one case. With the default of 1 a strategy is used once. Every choice adds one `note`, so the ladder always ends: at most 100 strategies times 3 uses.

## What a choice writes

Nothing here writes. An answer carries `entries`: one record `{"kind": "note", "agent": "", "payload": {...}, "tokens": 0}` that the caller appends to the log with `prooflog.append`, as with `crossexam.py`. The payload holds `"ladder": "chosen"`, `"exhausted"` or `"stopped"`. A chosen note holds the strategy, its use number, its cost class, its fit, the signals and the reason in plain words. The strategies already tried are read back from these notes, so a restart gives the same answer. A forged note can only take choices away; it can never grant one.

## The exhausted report

When no strategy is left, the outcome is `exhausted` and the court says "cannot decide". The report holds:

- `tried`: what was tried, in log order, with the use number and the signals of each try (at most 50);
- `possibilities`: the results the `vote` records name, most votes first, then in the order of the four results; the voter is the record's `agent`, the first vote of each voter counts, and each vote with an empty `agent` counts on its own;
- `settle`: the data that would settle it, as the log says: `missing` (texts recorded under `missing`, at most 20, each cut to 300 characters), `unanswered` (the questions of the cross-examination left unanswered) and `blocked` (strategies that wait for something to be registered, with what they need);
- `says`: a plain sentence when the log holds no vote, or nothing missing or unanswered, so the report never looks surer than the log.

The exhausted note keeps the missing items under `settle`, not `missing`: they are already in the log, and the proof log report would list them twice. Every note fits the proof log: JSON, at most 8 levels deep and at most 20000 characters.

## validate_strategy

`validate_strategy(record, registered=None)` checks one record and gives it back in a normal form (the lists in a fixed order, every need kind present). With `registered` (a dictionary from need kind to the ids the deployment has), a need that is not registered is refused with `unregistered_need`.

## validate_registry

`validate_registry(registry)` checks a whole registry and gives the strategies back sorted by id. A bad record gives `bad_registry` with `where` and the record's own refusal.

## stuck_signals

`stuck_signals(records, limits=None)` gives the signals in the order of the table above, `shown_by` (the agents, packages, question ids or count that show each one, at most 20) and `unchecked`: how many live agents and packages were past the 200 that are checked through the rods.

## next_strategy

`next_strategy(records, registry, registered, limits=None)` answers with one of:

- `{"ok": True, "outcome": "chosen", "strategy", "use", "fit", "signals", "reason", "skipped", "entries"}`;
- `{"ok": True, "outcome": "exhausted", "verdict": "cannot decide", "signals", "skipped", "report", "entries"}`;
- `{"ok": True, "outcome": "not_stuck", ...}` when there is no stuck signal: nothing is chosen and nothing is written;
- `{"ok": False, "error": "rods_stop", "stops", "signals", "report", "entries"}` when the rods say stop.

`registry` may also be the answer of `validate_registry`. `limits` are the rods limits in any form the rods take; they are only read. `skipped` lists every strategy that was not chosen and why: `needs_not_registered`, `no_fit`, `used_up` or `tried_on_these_signals`.

The rods' reasons to stop, in this order: `case_paused` (the fuse or a person paused the case: a person can resume it), `case_stopped`, `fuse` (the fuse would pause the case now), `over_budget` (the tokens in the log reached `max_tokens`) and `out_of_time` (more than `max_seconds` since the first record). "Now" is the latest time written in the log.

## Limits

| Constant | Value | Meaning |
|---|---|---|
| `MAX_RECORDS` | 5000 | records read, the same as the rods |
| `MAX_STRATEGIES` | 100 | strategies in one registry |
| `MAX_NEEDS` | 20 | ids of one kind that one strategy needs |
| `MAX_REGISTERED` | 1000 | ids of one kind that are registered |
| `MAX_USES` | 3 | the highest `max_uses` |
| `MAX_SHOWN` | 20 | items of one list in an answer or a note |
| `MAX_TRIED` | 50 | tries listed in a report |
| `MAX_CHECKED` | 200 | live agents, and packages, checked through the rods |
| `MAX_CUT` | 300 | characters of one recorded text that a report repeats |
| `REPEATED` | 2 | "cannot decide" verdicts that make the signal |

A record field that the proof log could not hold (a value that is not JSON, deeper than 8 levels or with more than 10000 values) is dropped before anything reads it.

## Error codes

- `bad_strategy`: the record is not a dictionary.
- `unknown_field`: a field that is not in the table above.
- `missing_field`: a required field is missing.
- `bad_id`, `bad_name`, `bad_text`, `bad_changes`, `bad_cost`, `bad_fits`, `bad_needs`, `bad_max_uses`: that field is wrong.
- `unregistered_need`: a need is not in `registered`.
- `bad_registered`: `registered` is not a dictionary from need kind to a list of ids.
- `bad_registry`: the registry is not shaped as described, or one record is wrong.
- `duplicate_strategy`: two strategies have the same id.
- `too_big`: more records or strategies than the limits allow.
- `bad_records`: the records are not a list of dictionaries.
- `bad_limits`, `bad_limit`, `unknown_limit`: the rods limits are wrong (the rods' own codes).
- `rods_stop`: the rods say stop; see `next_strategy`.

## What it does not do

It does not run a strategy, start an agent or call a model. It does not decide whether an answer is true, and a strategy it picks is a method to try, not a finding. It cannot tell a good strategy from a bad one beyond the order written in the data, and it trusts the registry it is given: a pull request review is what keeps the registry sensible. Ranked possibilities are only the votes the log holds, and the data that would settle a case is only what the log recorded as missing or unanswered. It never raises a limit, and any change to the sub-agent runner needs the security reviewer.

## Recovery handoff fixture (#2288)

`tests/test_court_strategy_handoff.py` adds a success case alongside the
all-failing ladder simulation. The evidence is a synthetic arithmetic problem
(12 boxes with 7 pens each). A scripted worker first proposes incorrect totals;
the real checker refuses them, and the rods' progress rule records the reason
for stopping the worker. The ladder then chooses a registered recovery strategy
from that log. The fixture supplies a rewritten question to `registry.plan`,
passes its `spawn_request` through `rods.admit_spawn` against the **same** log,
and checks the corrected total independently. The chosen note records the
diagnosis and strategy; no verified verdict is inferred from the choice or the
successful calculation.

The failed-budget case passes a replan made from the original cap to the rods,
which still refuses the extra cumulative spend. The recorded choice means the
ladder does not retry it, and returns `cannot decide` when no alternative fits.
The pause case verifies that a human pause prevents any recovery choice.
Unregistered specialists cannot be selected, and the supplied limits and
registry data are unchanged.

Run locally, without model, network, or database:

```sh
python -m pytest -q tests/test_court_strategy_handoff.py
```

This tests the API boundaries of the proposed handoff in step 6 of
[court-run.md](court-run.md). Test code drives the handoff and supplies the new
question; it is not the production orchestrator, does not establish durable
log writes or a complete proof, and does not establish that NTH can independently
generate a new method. The `registry.plan` vs. `orchestrator.plan` decision in
that design remains open. Real model evaluation and the full run-loop integration
remain outstanding; this only supplies offline fixture evidence for #2288.
