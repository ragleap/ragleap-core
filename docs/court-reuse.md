# Token measures and reuse of repeated work

Status: **library only, nothing calls it yet** (issue #2083 part 1, part of #2079). This page describes `core/court/reuse.py`. No database or network; model calls are functions passed in.

## Reuse (levers 4 and 5)

`ReuseStore` keeps accepted answers in memory for one tenant and one case.

- `get_or_call(tenant, case, key, call, accept)` makes a call once. Identical calls at the same time wait for the first. Failed and rejected answers are not kept.
- `summarize(tenant, case, source, evidence_id, model, prompt_version, summarizer)` summarizes a source once. The summary must cite the evidence id. A changed source, model or prompt version is a new summary.
- `key_of(...)` is exact: no lower-casing or space folding.
- `forget(tenant, case)` drops a case. Waiting callers get `forgotten` at once. If erasure happens before the original call finalizes its outcome under the store lock, it returns `{"ok": false, "error": "forgotten"}` when it finishes, even if the model fails or its answer is rejected. It does not return the old text or token count, and the store does not keep or count it. An outcome finalized before erasure cannot be recalled; `forget` does not cancel the running function. A call that starts after `forget` is a new call. `stats(tenant, case)` shows calls, reuses, tokens spent and saved.

## Measures

`measures(events)` takes events from `core/court/observe.py` and returns tokens per verified claim by agent and by side, and tokens per closed package. An agent's claims are the `admission` events that name it. `None` means there is nothing to divide by.

## Before and after (fake models only)

Each fake summary costs 1,100 tokens. These numbers come from the test, not from a real model, and are true by construction.

| Workload | Without reuse | With reuse |
|---|---|---|
| 3 sources, each asked for 4 times | 13,200 | 3,300 |
| 3 sources, each asked for once | 3,300 | 3,300 (no saving) |

A real saving depends on how often a run repeats itself, and has not been measured. Whether verification coverage stays the same has not been measured either.

## Related finding

`AnswerCache.key` in `core/court/tokens.py` lower-cases the prompt, so questions about `CO` and `Co` share a cached answer. It is unchanged here; nothing outside that file used it when this was written.

## Limits

In memory, one process, lost on restart. The number of cases held is not limited: call `forget`. A summary that cites its source can still be wrong. A call that never returns blocks the others waiting for it, until `forget`. Stop the run of a case before `forget`: the store cannot tell a late call of the erased case from a new one.

## Not included

Experiment kit changes, provider prompt caching, wiring into the court run.
