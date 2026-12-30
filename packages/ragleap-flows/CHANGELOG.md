# Changelog

All notable changes to `ragleap-flows` are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.2.2] - 2026-12-29

### Behaviour changes (read first)
- **`deadline_seconds` must be finite.** `float("inf")`, `NaN` and integers too large for a float are now refused with `FlowError`; use `None` for no deadline.
- **New dependency minimum:** `ragleap-agents>=0.8.2` (was 0.8.1).

### Changed
- A changed agent is recognised by the class `AgentChangedError`, no longer by the text of the error. The message the caller gets and the paused state are unchanged.

## [0.2.1] - 2026-12-23

Design: #2228. When a `ragleap-agents` agent refuses to resume because it changed, the flow now stays paused and says why.

### Behaviour changes (read first)
- **A flow whose agent step meets a changed agent is no longer closed.** Before (0.2.0 with ragleap-agents 0.8.1), `resume()` finished the flow as `failed` (`agent_unavailable:<step>`) and raised the generic `ResumeError("unknown run")`; restoring the old agent did not help. Now `resume()` puts the flow run back exactly as it was paused (`awaiting_approval`, same pending step) and raises `ResumeError("the agent changed since the run was paused")`. Restoring the old agent lets the same run resume. A rejection is handled the same way.
- Only the run's owner sees the new message: the ownership check still comes first, so another tenant, an unknown run and a damaged state still get `unknown run`.
- Every other agent refusal (agent removed, damaged pointer, any other `ResumeError`) behaves as before: the flow fails and the caller gets `unknown run`.
- **New dependency minimum:** `ragleap-agents>=0.8.1` (was 0.8.0), the release that raises this error.
- New audit event `resume.refused` with `step` and `reason: "agent_changed"`: no tool names, no values.

### Does not defend
- The case is recognised by the exact text of the agents error; a test pins it to the installed agents release and fails if the wording changes. A dedicated exception in ragleap-agents would remove this.
- The restore is a second write after the claim: a crash between the claim and the restore leaves the run `running`, like any crash during a resume.
- If the audit write fails the error reaches the caller, but the flow run has already been restored.
- A swapped model or changed tool code is still not detected (ragleap-agents does not cover them either).

### Verified
- 278 tests (264 older + 14 new); 191 of 191 deliberate breaks caught (176 older + 15 new), on Python 3.12, 3.10 and with the lowest dependency versions.

### Not verified
- A real model provider, Windows and macOS.

## [0.2.0] - 2026-12-07

Design: #1698 (refines the AgentStep sketch in #794). A flow can now run a `ragleap-agents` `Agent` as a step, for the run's scope.

### Behaviour changes (read first)
- **None for existing flows.** A flow file without agent steps has the same digest as before (a test pins it), a state saved by 0.1.x without the new keys still resumes, and `FlowRunner` without `agents` behaves as before.
- **New dependency minimum:** `ragleap-agents>=0.8.0` (was 0.5.1).
- `Flow` has a new field `has_agent_steps` (default `False`). `FlowRunner` has a new keyword `agents`. New stop reasons: `agent_unavailable:<step>`, `agent_failed:<step>`, `task_too_large:<step>`, `data_too_large:<step>`, `output_too_large:<step>`, `answer_not_allowed:<step>`.

### Added
- A step type `agent`: `{"id", "type": "agent", "agent": <name>, "task": <literal text>, "data": {...}, "skills": [...], "choices": [...], "external": bool, "next"}`. `agent` and `task` are required; the rest is optional.
- `FlowRunner(flow, agents={"name": Agent})`, or `agents=lambda scope: {...}` for one set of agents per tenant. Every agent must have `Policy.deadline_seconds` set. A flow with agent steps needs `agents`; a flow without must not be given any.
- The instruction is never data: `task` is literal text (a `$` path is refused; `$$` is a literal `$`). Values from earlier steps travel only in `data`. The agent gets `task`, then (with `choices`) a fixed line that asks for exactly one of the words, then `DATA (JSON, untrusted):` and the canonical JSON of `data`.
- Nothing is cut silently: `Agent.run` cuts its task to `Policy.text_cap` (2,000 characters by default) without an error, so the step fails with `task_too_large:<step>` when the built text is longer. Hosts that pass real data raise `text_cap`. `data` is at most 16 KiB as JSON.
- Taint travels through the agent: the agent run starts with the flow's taint, and after the step the flow is tainted if it was before, or the agent run is tainted, or the step has `"external": true`. The existing rule then forces approval for every later `outbound` tool step.
- Free model text never decides a branch: a branch that reads `$<agent step>` or `$<agent step>.answer` is refused when the flow loads, unless that step declares `choices`. With `choices` (1 to 10 words of `A-Za-z0-9_.-`, at most 40 characters each) the answer must be exactly one of them after trimming, else the step fails (`answer_not_allowed`); the stored answer is the author's word.
- A pause uses the flow's own approval shape. When the agent needs approval (a tool that needs it, a taint-forced approval, a plan approval, or a nested approval from a delegate), the flow pauses with `pending = {"step", "prompt", "show": {"tool", "arguments"}, "forced", "kind": "agent"}` and `resume(scope, run_id, {<step id>: True|False})` passes the decision to the agent's pending call. The agent's own call id never leaves the flow state. A rejection ends the flow as `rejected` and closes the agent run.
- Only a finished agent lets the flow go on: `done` continues, `rejected` rejects the flow, `stopped` and `failed` fail it (`agent_failed:<step>`; the agent's own stop reason is kept in the step record, capped at 200 characters). An agent that raises fails the step; only the error type is kept.
- Output: `outputs[<step>] = {"answer", "tools": [<names of tools that ran>], "tainted"}`. Tool arguments and tool results are not copied into the flow state.
- Multi-tenant: the agent run uses the flow run's exact `Scope`. The flow stores the agent run id and resumes it only for that scope. An unknown agent name, another tenant's agent under `lambda scope: ...`, a failing lookup and a wrong type all give `agent_unavailable`. A flow state that points at another tenant's agent run, or at a damaged or wrong-typed pointer, gives `ResumeError("unknown run")`; the flow is closed as `failed` (`agent_unavailable:<step>`) and the other agent run is not resumed.
- Audit: `agent.started` (step, agent name) and `agent.finished` (step, agent name, 12-character prefix of the agent run id, status, stop reason, number of tools). Never the task, data, answer, tool arguments or results.
- Limits: 10 agent steps per flow; `task` 1 to 1,000 characters; `data` 16 KiB; at most 3 skills; the built task must fit the agent's `text_cap`.
- `tests/test_agent_step.py` (104 tests; 264 in total). `scripts/mutation_check.py` has 104 more mutations (176 in total).

### Differences from the design in #1698
- `agent.started` does not carry the agent run id prefix: the run id exists only after the agent has run. `agent.finished` carries it.
- When resuming, the flow is closed as `failed` (`agent_unavailable:<step>`) before `ResumeError("unknown run")` is raised, so a flow with a damaged agent pointer is not left waiting for ever.
- For an `agents=lambda scope: ...` the deadline requirement is checked when the step runs (`agent_unavailable`), because the lookup cannot be called at construction. A dict is checked at construction.
- `data` must be an object, and an empty `data` adds no `DATA` block.

### Does not defend
- Prompt injection inside the agent: a steered agent can still write a wrong answer or choose a wrong choice. Taint forces human approval before an outbound action; it does not make an answer right. For untrusted data, use an agent in plan mode (ragleap-agents 0.8.0); 0.2.0 does not enforce it.
- A tool result that carries an attack but is not marked `external`: the flow author has to mark it.
- A changed agent between pause and resume: the flow digest covers the flow file only. Agents 0.8.0 records skill hashes, the plan hash and the mode, not the agent's tools or the rest of its `Policy`.
- The worst-case run time is the flow deadline plus one agent deadline (the flow deadline is checked between steps).
- A crash while an agent runs: the flow stays `running` and the agent run is orphaned.
- Everything listed for 0.1.x (authentication, tools that read other tenants' data by themselves, the approver's identity, unencrypted state).

### Not verified
- Agent steps with a real model provider (every test uses a scripted model), whether real models answer `choices` exactly, Windows and macOS.

### Not in 0.2.0
- Parallel branches, the debate pattern, loops, re-running a failed agent step, streaming, and any change to `ragleap-agents`.

## [0.1.1] - 2026-11-26

### Behaviour changes (read first)
- None. No code in `src/` changed; this release adds tests and documentation.

### Added
- `tests/test_governed_dispatch.py`: 7 tests that run flows with a real `GovernedToolkit` (ragleap-tools 0.6.0) as the dispatcher: the run's exact scope reaches the dispatcher, a per-tenant allowlist decides which steps run (and the tool does not run for another tenant), a failing allowlist denies every step, the owner's approval hook is separate from the flow's own approval, a rate limit is per tenant across runs, and governed events carry the scope and no flow data.
- README: a "Governed dispatch" section with an example.
- `scripts/mutation_check.py`: 4 more mutations on the dispatch path (72 in total).

### Fixed
- Documentation: the design note said `GovernedToolkit` was unreleased; it is released in ragleap-tools 0.6.0. A stray process sentence was removed from the 0.1.0 entry below.

### Not verified
- A real model or tool provider, Windows and macOS.

### What this does not defend
- Same as 0.1.0. The owner's approval hook decides who may approve; flows does not check who the approver is.

## [0.1.0] - 2026-11-23

First release.

### Added

- `from_json` / `from_dict`: a strict loader for flow files (plain JSON data, no code). Unknown keys, wrong types,
  duplicate keys, NaN, unknown targets, cycles, unreachable steps, paths that read a step that does not always run
  before them and oversize files are refused with `FlowError`.
- Steps: `tool`, `approval`, `branch`. Paths (`$input.x`, `$step.field.0`), operators `eq ne lt le gt ge in exists
  truthy`, `all` and `any`.
- `FlowRunner.run(scope, input)` and `FlowRunner.resume(scope, run_id, decisions)`: every run belongs to a
  `ragleap_security.Scope`; a wrong scope, an unknown run and a damaged state give the same `ResumeError("unknown run")`;
  128-bit run ids; an atomic claim on resume; `store_for(tenant)` for one store per tenant; `rate_limiter`; `audit` with
  no text, fail closed; a taint rule for `outbound` steps after `external` steps or an untrusted input.
- `dispatch=` as an alternative to `tools=`, so tool calls can go through a per-tenant dispatcher.
- Hard limits: 100 steps, 256 KiB flow, 64 KiB input, 64 KiB step output, 1 MiB state, 300 s deadline.
- `scripts/mutation_check.py` (68 mutations, all killed on Python 3.10 and 3.12).
