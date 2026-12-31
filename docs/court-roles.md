# Court roles from any model

Status: **library only, nothing calls it yet** (#1836, #2080). `core/court/roles.py` builds the `think`, `answer`, `criticise`, `defend` and `relevance` callbacks of [court-run](court-run.md) from the models listed for [the model router](court-model-router.md). No model name is in the code.

`build(config, tenant, send, local_only=True, tasks=None, clock=time.time)`

- `send(choice, messages)` is given by the host. It makes the call and returns `{"ok": True, "text": ...}` or `{"ok": False, "error": ...}` with a router error class. This module has no network and reads no key.
- `local_only` is on by default: a cloud model is sent the evidence, so the operator must turn it off.
- Which key or model is tried next follows the router's rules. A reply in the wrong shape is `bad_output`, never an answer.
- `relevance` excludes the model that actually wrote the concrete claim. When reviewing the whole problem it excludes all admitted claim writers; when checking a defence it excludes both the corresponding claim writer and the defence writer. Attribution follows the reply through calculation substitution and the admitted claim's ledger reference, not the claim's wording; it is host-only metadata, not part of the model's JSON or the judge prompt. A failed call is not a writer.
- `relevance` returns `True` or `False` for a usable judge decision, and `None` for an unavailable decision (including no independent model or unusable judge replies). The run logs an unavailable decision as `relevance_unverified`, not `irrelevant_answer`. With only one model the claim stays open. This is a check of configured model identities, not proof of distinct underlying model families (#1938).
- When no model gives a usable reply, the run stays `cannot decide`, or stops with `critic_failed`.

## Limits

The host still has to write `send`, which needs a security review. Not tested with a real model. Nothing here shows that answers are accurate.
