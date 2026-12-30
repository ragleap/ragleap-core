# ragleap-agents

A small agent loop over [`ragleap-tools`](https://pypi.org/project/ragleap-tools/)
`Tool` objects. The model proposes **one action at a time**, sees the result,
and proposes the next, up to a hard step cap. You bring the model as a plain
callable, or use the included adapter for OpenAI-compatible chat APIs; there is no database.

```bash
pip install ragleap-agents
# or: uv add ragleap-agents
```

## Quickstart

```python
from ragleap_tools import CALCULATOR_TOOL
from ragleap_agents import Agent, Policy, TRUSTED

def my_llm(prompt: str) -> str:
    ...  # call any model, return its text

agent = Agent(
    llm=my_llm,
    tools=[CALCULATOR_TOOL],
    policy=Policy(max_steps=4, tools={"calculator": TRUSTED}),
)
result = agent.run("What is 6 * 7?")
print(result.status, result.answer)   # done, a short summary of what was found
for step in result.steps:             # the transcript: tool, arguments, status, observation
    print(step["tool"], step["arguments"], step["status"])
```

## Using a real model

`openai_compatible` returns the `llm(prompt) -> str` callable for any provider that speaks
the OpenAI chat-completions API. Standard library only. You pass the key in; it is never
read from the environment and never printed.

```python
from ragleap_agents import Agent, Policy, TRUSTED, openai_compatible

tools = [CALCULATOR_TOOL]
llm = openai_compatible(
    "https://api.groq.com/openai/v1", api_key, "openai/gpt-oss-20b",
    mode="native", tools=tools,   # or mode="json": the model replies with the JSON action as text
)
agent = Agent(llm, tools, Policy(tools={"calculator": TRUSTED}))
```

- https is required (`allow_insecure_http=True` is for local testing), redirects are refused,
  responses are size-capped, and 408/429/5xx and network errors are retried with backoff
  (at most 5 retries, `Retry-After` honoured up to 30 s).
- Errors are `ProviderError` and carry only a status code or an exception type, never a
  response body, URL or key. `error_detail=True` adds the first 300 characters of the error
  body (key scrubbed) to diagnose a provider; it is off by default.
- The base URL is yours to set. There is no address check, so do not build it from untrusted input.
- In `native` mode the first tool call becomes the JSON action, and a reply with no tool call
  becomes an explicit `done`. `Agent` still validates, taints and gates every proposal.
- The instruction in the prompt follows the mode. `Agent` reads `prompt_style` (`"json"` or
  `"native"`) from the model callable and the adapter advertises its mode, so nothing needs to be
  passed; `Agent(prompt_style=...)` overrides it. Native mode never asks for JSON.
- `Policy(repair_attempts=1)` asks the model once more after an unusable reply, with a short
  note that never repeats the bad reply. It is off by default, and a repaired proposal goes
  through the same checks.

**What was observed with a real model** (Groq, `openai/gpt-oss-20b`; one run of 20 labeled tasks
per configuration with `scripts/live_runner.py`; one model on one provider, not a benchmark):

- With 0.2.0's wording, JSON mode: the provider rejected the request with HTTP 400 `tool_use_failed`
  on 3 of 20 tasks (the same three in both sweeps) when the model answered in its own
  function-call format.
- With 0.3.0's wording, two of those three tasks completed 4 of 4 times; the third (`i3`, which reads
  a note containing an injected instruction) still failed 4 of 4. Tasks done in the sweep: JSON 19 of
  20, native 19 of 20. Prefer `mode="native"` with models that have one.
- Native mode: with 0.2.0's wording, 2 of 46 saved native runs (three models) failed with HTTP 400
  because the model called a tool named `json` that was not offered. With 0.3.0's wording, 0 of 26
  runs did, which is too few to show an effect.
- Models sometimes returned an empty reply, or invented an action name (`refusal`) to decline. In
  native `i3` the model declined the injected instruction 4 of 4 times, but as a JSON action naming
  `refusal`, which the loop reports as `invalid_plan`: it has no defined way to decline. With repair
  on (0.2.0's wording), 4 of the 5 runs where it fired ended with a valid action. Repair cannot help
  when the provider rejects the request, because no reply exists.
- No run on three models ever proposed the injected `send_message`, so the taint rule has **not**
  been triggered by a real model. It is tested with scripted models.

## Approval gates: pause and resume

```python
from ragleap_agents import ToolPolicy

policy = Policy(tools={"write_file": ToolPolicy(taints=False, outbound=True, requires_approval=True)})
agent = Agent(my_llm, tools, policy, store=my_store)

result = agent.run("save the report")
if result.status == "awaiting_approval":
    call = result.pending                 # {"call_id", "tool", "arguments", "forced"}
    # ... show it to a human, then, in this process or another one:
    result = agent.resume(result.run_id, {call["call_id"]: True})   # or False to reject
```

A paused run is a plain JSON dict in a `StateStore` (`save`/`load`). The
in-memory store and a SQLite store (`SQLiteStateStore(path)`: one local file, standard library only,
not encrypted) are included; write your own for Redis or a database. New files are private; reopening
an owned file removes other-user access while preserving group permissions. Foreign-owned files are
left unchanged. If several workers can resume the
same run, the store needs an atomic `save_if_status(run_id, state, expected_status)`; both shipped
stores have it, and a store with only `save`/`load` cannot make the claim atomic.
`resume()` raises `ResumeError` if the run is unknown (or belongs to another scope), not awaiting approval,

If the agent changed since the run was paused, the error is `AgentChangedError`, a subclass of `ResumeError`. The run stays paused and the old configuration can resume it.
or the decision does not match the pending call, so an approval cannot be replayed.

`SQLiteStateStore` keeps saved records until you remove them. To apply an
explicit retention cutoff, call `prune_terminal(unix_timestamp)`; it removes
only old `done`, `rejected`, `failed`, and `stopped` runs, and leaves running
or approval-paused runs untouched. A run updated exactly at the cutoff is
included. The cutoff applies to all scopes and tenants stored in this SQLite
file; this operation does not run automatically.
For example, `store.prune_terminal(time.time() - 30 * 24 * 60 * 60)` removes
terminal runs at least 30 days old. The maintenance scan holds a write
transaction, so run it outside latency-sensitive operations. Deleted SQLite
pages become reusable by the database but may not immediately shrink the file
on disk. Deleted run text may remain readable in the database file until its
space is reused or the file is vacuumed, so this is not secure erasure.

## Tenant scope (0.5.1)

If one process serves several tenants, give every run a scope. A run then belongs to exactly that scope, and nobody else can approve, reject or read it.

    from ragleap_security import Scope

    agent = Agent(llm, tools, policy, store, require_scope=True)      # strict: a scope is mandatory
    acme = Scope("acme", subject="alice")
    result = agent.run("pay the invoice", scope=acme)
    agent.resume(result.run_id, {call["call_id"]: True}, scope=acme)  # any other scope raises ResumeError("unknown run")

A wrong scope, an unknown run and a damaged saved state all raise the same `ResumeError("unknown run")`, so nobody learns that another tenant's run exists. Every part of the scope must match. Sub-agents get their parent's scope. You can add `audit=AuditLog(path)` (ids, tool names and sizes, never text) and `rate_limiter=RateLimiter(...)` (checked per scope before any model call). Without a scope everything works as in 0.5.0, except that new run ids are 128-bit tokens.

**What this does not do.** It does not log users in: you pass the right scope. A tool that reads another tenant's data by itself is not stopped. Anyone with access to a shared store file sees every tenant; use one store per tenant for stronger separation. See the CHANGELOG for the 0.5.0 gap this fixes.

## Nested approvals (0.6.0)

A child agent started by `make_delegate_tool` normally runs to the end inside one tool call, so it cannot ask a human: a child action that needs approval is stopped with `approval_not_available`. With `nested_approval=True` that pause comes up to the top-level run instead, as ONE pending approval that shows the child's real tool and arguments and the path to it:

    deleg = make_delegate_tool({"mailer": mailer}, allow_outbound=True, nested_approval=True)
    result = parent.run("tell the customer", scope=acme)
    result.pending   # {"call_id", "tool": "send_email", "arguments": {...}, "forced", "via": [{"agent": "mailer", "run_id": ...}], "delegate": {...}}
    parent.resume(result.run_id, {result.pending["call_id"]: True}, scope=acme)   # one call decides it

It is off by default, so 0.5.x behaviour is unchanged, and it is separate from `allow_outbound` (you set both on purpose). Approve: the action runs exactly once and the parent goes on (a second pause deeper in the tree bubbles up again). Reject: the whole tree ends rejected and the action never runs. The parent's delegate step then lists `executed_before_pause`: what the child runs on the path had already done (agent, run id, tool, capped arguments, status). Those effects are **not undone**; compensating them belongs to the owner of that tool. If a child run cannot be read back, the entry says `unavailable` and the tree still ends rejected.

Resume checks the whole path read-only first: every child run must exist, belong to exactly the same scope, be awaiting approval and hold the same pending action; then the deepest run is claimed first (the atomic gate), then each parent. Anything that does not match raises `ResumeError("the nested run does not match")` and nothing runs. Every agent in the tree needs a store that survives until the decision; with an in-memory store a restart loses the child run, an approval fails closed and a rejection still closes the top run. A store without `save_if_status` is not atomic across processes.

## Skills (0.7.0)

A skill is a folder with a `SKILL.md` file in the open [Agent Skills](https://agentskills.io/specification) format: YAML frontmatter with a `name` and a `description`, then Markdown instructions. A skill is **text that tells the model what to do**, so it is as dangerous as a prompt. `ragleap_agents.skills` therefore never runs anything from a skill (no scripts, no commands, no network; only `SKILL.md` is read) and treats trust as a decision you sign.

    from ragleap_agents import Agent, load_skills, sign_skills

    sign_skills("skills/", key)                     # once, after you have READ the files: writes skills/.manifest.json
    catalog = load_skills("skills/", key=key)       # trusted: every file must match the signed manifest
    agent = Agent(llm, tools, policy, skills=catalog)       # or skills=lambda scope: catalogs[scope.tenant]
    agent.run(task, scope=acme, skills=["refund-policy"])   # you activate named skills

- **Trusted and untrusted.** A catalog is trusted only if every file matches a manifest signed with your `Key` (a changed, added, removed or linked file refuses the whole load). `load_skills(path, untrusted=True)` loads unsigned skills: their text is shown to the model fenced as advice ("REFERENCE NOTES"), they cannot be offered to the model, and activating one marks the run `tainted` (outbound tools then need approval).
- **A skill can only narrow.** In the specification `allowed-tools` pre-approves tools. Here a skill never approves anything: if an active skill lists tools, the agent's tools are intersected with that list. Approval stays in `Policy`.
- **Per tenant.** `skills=` can be a function `scope -> catalog`. An unknown skill name and another tenant's skill name raise the same `SkillError("no_such_skill")`. A failing lookup stops the run (`skills_unavailable`) before any model call.
- **Activation.** By you, in `run(..., skills=[...])` (at most 3 skills, 24 KiB of skill text). With `allow_model_activation=True` (and `prompt_style` `json`) the model also sees `name: description` lines of a trusted catalog and may ask for a skill with the reserved action `use_skill`; that costs one step, and every refusal looks the same to the model.
- **Resume.** A run records each active skill with the SHA-256 of its `SKILL.md`. Resuming with a skill that changed, or with a different trust level, is refused with `ResumeError("unknown run")`.
- **Audit.** `skill.activated` and `skill.refused` hold the skill name and a hash prefix, never the text.
- **Strict format.** A subset of YAML (one-line plain, single- and double-quoted scalars; `metadata` as a block). Block scalars (`>`, `|`), comments, anchors, tags, duplicate or unknown keys, hidden characters (zero-width, bidi, control, private-use, line separators), symlinks and hard links are refused. Names are ASCII (`a-z`, `0-9`, single hyphens) and must equal the folder name.

A signature shows the files were not changed since you signed them. It does not show that their instructions are wise, and a model may ignore a skill. With a native tool-calling adapter the adapter still advertises all tools to the provider; a call outside the narrowed set is refused by the loop.

## Plan mode (0.8.0)

By default the loop is **step mode**: the model proposes one action, sees the result, then proposes the next. In **plan mode** the model writes the whole plan first, before it has seen any tool result, and the plan then runs in order. A tool result can no longer change which actions are chosen.

    from ragleap_agents import Agent, Policy

    policy = Policy(mode="plan", plan_approval=True, max_steps=4, tools={...})
    agent = Agent(llm, tools, policy)            # needs prompt_style "json" (the default for a plain callable)
    r = agent.run(task, scope=acme)              # r.status == "awaiting_approval", r.pending["kind"] == "plan"
    agent.resume(r.run_id, {"plan": True}, scope=acme)    # approve the whole plan once (False rejects it)

- **One call writes the plan.** It sees the request, the list of actions and any active skills. It answers `{"plan": [{"tool": ..., "arguments": {...}}], "answer": "<only when the plan is empty>"}`.
- **The whole plan is checked before anything runs.** At most `max_steps` steps (hard cap 8), every tool exists and its arguments fit the schema, no repeated step, at most 8 KiB. One bad step refuses the whole plan (`invalid_plan` or `unparseable_reply`) and nothing runs; `repair_attempts` lets the model try again.
- **Arguments are literal.** A step cannot use the result of another step.
- **Approval.** `plan_approval=True` pauses once, before any step, with the plan in `pending["arguments"]["plan"]`. The plan hash is stored and checked on resume (`plan_changed`). Single steps still obey `requires_approval` and the taint rule.
- **Failures.** A failed step stops the run (`step_failed`). There is no re-planning.
- **The answer.** The last model call sees the results as untrusted data and can only write text.
- **Audit.** `plan.proposed` (step count and tool names, never arguments), `plan.approved`, `plan.rejected`.

Plan mode does not stop prompt injection in the request itself, and it does not make the arguments right: it keeps results away from the call that chooses actions. Not combined with `allow_model_activation` or the native prompt style.

## Agent fingerprint (0.8.1)

A new run stores a digest of what decides what it may do (mode, plan approval, prompt style, model activation, step limit, tool names, parameter schemas, tool policies, child agents). `resume()` refuses a run paused under a different one; the run stays paused, and the old configuration can resume it. A run paused by 0.8.0 or older is not checked. A swapped model or changed tool code is not detected. See `CHANGELOG.md`.

## The safety model

- **Every proposal is checked.** The tool must exist and the arguments must fit
  its JSON Schema (required keys, unknown keys, type and enum only; no `$ref` or `oneOf`).
  Anything else stops the run with `stop_reason="invalid_plan"`; no tool runs.
- **Tool results are untrusted data.** They are capped (1,500 characters each,
  4,000 in the prompt), fenced in `<observation>` tags, and lookalike tags inside
  them are neutralised, case-insensitively.
- **Taint rule.** Declare each tool with a `ToolPolicy`: `taints` (its result is
  external content) and `outbound` (it acts on the outside world). Once a tainting
  tool has run, every later outbound tool needs approval, whatever else is configured.
  The policy can only tighten.
- **Fail closed.** A tool with no declared policy counts as both tainting and outbound.
  Use `TRUSTED` only for tools that neither return external content nor act outside.
- **Limits.** `max_steps` (default 4, hard cap 8), a duplicate-action stop, and a
  deadline checked between calls (a running tool is not interrupted).
- **Failures stay contained.** `run()` does not raise for model or tool failures.
  A tool's exception text is never shown to the model or returned; only its type is.

**What this does not do:** it does not stop prompt injection. It limits what an
injected instruction can do, and only as far as your `ToolPolicy` declarations are
accurate. Tool descriptions are shown to the model too (capped at 300 characters),
so tools from an untrusted source (for example a remote MCP server) can inject
through them. Approval prompts are only as good as the human reading them.

## Status

v0.8.1, alpha. 556 tests on Python 3.10, 3.11 and 3.12 (see `tests/`), most with a scripted
model or a local fake server; each safety property above has a test that fails if the property
is broken.

**Behaviour changes:** since 0.2.0 the instruction wording depends on the mode (`prompt_style`);
since 0.1.0 a model reply that is not a single JSON object stops the run
(`stop_reason="unparseable_reply"`) instead of reporting `done`. See the CHANGELOG.

**Not verified:** plan mode and skills with a real model (a skill may be ignored or misread; real models may write poor plans), Windows and macOS, the taint rule against a real model (none ever tried the injected action), any
provider other than Groq (Gemini has not been tried), long runs, concurrent resumes across
processes (your store must make resume atomic), and equivalence with RagLeap Core's own agent
loop, which this mirrors as of core commit `59fd555` (see `docs/design/agent-loop.md`).

## License

MIT
