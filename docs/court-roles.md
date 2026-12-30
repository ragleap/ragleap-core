# Court roles from any model

Status: **library only, nothing calls it yet** (#1836, #2080). `core/court/roles.py` builds the `think`, `answer`, `criticise`, `defend` and `relevance` callbacks of [court-run](court-run.md) from the models listed for [the model router](court-model-router.md). No model name is in the code.

`build(config, tenant, send, local_only=True, tasks=None, clock=time.time)`

- `send(choice, messages)` is given by the host. It makes the call and returns `{"ok": True, "text": ...}` or `{"ok": False, "error": ...}` with a router error class. This module has no network and reads no key.
- `local_only` is on by default: a cloud model is sent the evidence, so the operator must turn it off.
- Which key or model is tried next follows the router's rules. A reply in the wrong shape is `bad_output`, never an answer.
- `relevance` never uses the model that wrote the claim. With only one model the claim stays open.
- When no model gives a usable reply, the run stays `cannot decide`, or stops with `critic_failed`.

## Limits

The host still has to write `send`, which needs a security review. Not tested with a real model. Nothing here shows that answers are accurate.
