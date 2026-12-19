# Court token budget and escalation ladder

Stage C3 of the AI court (see ai-court.md). Plain code in `core/court/tokens.py`: no network, no files, and no model of its own (models are passed in as functions, so it is tested with fakes). Nothing calls it yet; the court that will (stage C4) is not built. Whole numbers only.

The rules it carries: a budget per case, per role and per agent; every call reserves tokens first and settles what it really used; an agent is shown a digest of the evidence it cites, not whole documents; a small model answers first and a stronger one only when the answer is not acceptable; the bench of judges stops asking as soon as the result cannot change; a repeated question is answered from a cache; when the budget is gone the court says "cannot decide" instead of overspending.

## estimate_tokens

One token for about four characters, the same rough count the rest of the product uses.

## allocate

`allocate(total, weights)` splits `total` tokens by whole-number weights so the parts add up to exactly `total` (largest remainder; ties go by name). Bad input returns an empty dict. `DEFAULT_SHARES` gives the roles a share of a case: clerk 5, advocate 25, investigator 25, critic 15, judge 25, chief 5.

## Budget and Reservation

`Budget(case_tokens, role_caps=None, agent_cap=0)`. `reserve(agent, role, tokens)` asks before a call and answers `{"ok": true, "reservation": ...}` or `{"ok": false, "reason": ...}` with `case`, `role`, `agent`, `unknown_role` or `bad_amount`. `settle(reservation, tokens_in, tokens_out)` records what was really used and gives back the unused part; a call that used more than it reserved is counted in `overruns` and charged in full. `cancel` gives a reservation back. A refused reservation for the case, or a settle that fills the case, sets `stopped` to `budget`. `snapshot()` and `events()` give the books and every step for the trace (at most 10000 events are kept). It is safe to use from several threads.

## stop_result

`stop_result(budget)` returns `{"verdict": "cannot decide", "reason": "budget exhausted", ...}` when the case budget is gone, and nothing otherwise. A role that has used its own share is refused (`role`) while the case goes on.

## build_context

`build_context(evidence, ids, per_item_tokens=300, total_tokens=2000)` builds what one agent is shown: only the items it cites, in order, written as `[id] text`, each cut to `per_item_tokens` and stopping at `total_tokens`. It says which ids were included, cut, left out for room, or missing. An id that is not text is listed as missing.

## cited_ids and require_citations

`cited_ids(text)` reads evidence ids written as `[E1]` or `[E1, E2]` by hand (no regular expression): an id starts with a letter, may hold letters, digits, `-` and `_`, and is at most 40 characters. A number in brackets is not an id. A list longer than 168 characters is not read. `require_citations(valid_ids, minimum=1)` makes an acceptance check for the ladder: at least `minimum` ids, and every id must exist (`no_citation`, `unknown_evidence_id`).

## AnswerCache

Remembers accepted answers to repeated questions. The key holds the question (case and spacing do not matter), the tier and an `extra` value; put the evidence hashes in `extra` so changed evidence never reuses an old answer. Oldest entries go first (256 by default); answers over 20000 characters are not kept.

## run_ladder

`run_ladder(prompt, tiers, accept, budget, agent, role, cache=None, extra="")` asks the first tier, and goes to the next only when `accept(text)` says no. Every call reserves tokens first; if the budget refuses, it stops with `{"ok": false, "stopped": "budget"}` before the call is made. A model that raises, or answers in the wrong shape, is a failed attempt, its reservation is given back, and its error message is not kept. A bad answer is never cached; a cached answer must still pass the check. The result lists every attempt (tier, tokens, cached, accepted, reason). With no acceptable answer it returns `no_acceptable_answer` and the last text, for the log.

## bench_state

`bench_state(votes, size)` for a bench of `size` judges: a verdict wins with more than half of the bench. The bench stops asking when a verdict has that majority, or when no verdict can reach it any more (then the result is "cannot decide" with the reason `no_majority_possible`). An unknown verdict counts as "cannot decide", a judge's second vote is ignored, and votes beyond the bench are ignored. The dissenting judges are listed.

## What these do not do

They do not decide what is true. They keep the court inside its budget and make the cheap path the default. What counts as an acceptable answer is the caller's check (for example `require_citations`).
