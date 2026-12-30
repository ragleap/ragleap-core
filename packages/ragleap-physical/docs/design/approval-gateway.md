# ragleap-physical: the approval gateway (how a named person approves one exact change)

**Status: DRAFT for review. Docs only. This note describes what the code does today and adds no behaviour.**

Evidence tags: **[verified]** read in this repository (file named); **[measured]** seen in a run that is named; **[not built]** nothing exists; **[open]** a question the maintainers have to decide.

## 1. Purpose and limits

This note follows one change from a model's request to a checked result in simulation. It says who can take each step, where each check lives, and which files and tests show it. It is for people who review the bridge, and for anyone who proposes a different way to approve.

It is not a safety certification. A passing test is an example, not a proof, and the approval model in `benchmarks/approval_model.py` is a hand-written abstract model, not a proof about the code. The same holds for the checked model of the proposal lifecycle in `docs/design/approval-model.md`. Nothing here controls real hardware: the bridge accepts only an adapter whose `simulated` flag is exactly `True`, and checks it again before every command [verified: `bridge.py`, `_says_simulated`; `docs/safety-invariants.md`, S13].

Out of scope, always: life-safety systems, medical devices, vehicles on public roads, weapons, and anything that could hurt people without an independent hardware safety stop. This library is never a safety function.

## 2. The parts

| Part | Job | Can it approve? |
|---|---|---|
| A model, through the four tools (`tools.py`) | Read state, list sources, read the limits, ask for a proposal | No. No tool approves, applies, stops or changes a limit (S10) |
| The bridge (`bridge.py`) | Keeps the ledger of proposals, binds an approval to a digest, checks the limits, runs the dry run, applies, verifies, stops | It records an approval; it does not decide who is a person |
| The operator console (`console.py`) | The human side: pending list, approve, apply, stop, clear stop | Yes, through a bearer token; the approver's name comes from the token table, never from the request |
| The envelope (`envelope.py`) | The only place where limits are written | No |
| An adapter (`adapters/`) | Holds the simulated device; refuses a command while stopped | No |

The console is not part of the tool set: no model tool can reach it. It listens on loopback only and needs a bearer token [verified: `console.py` docstring; S2, S10].

## 3. The life of one change

A proposal has a state in the bridge's ledger. The states that the code uses are: `validated`, `approved`, `applying`, `dry_run_ok`, `applied`, `verified`, `failed`, `rejected`, `expired` and `stopped` [verified: `bridge.py`].

1. **Propose** (`Bridge.propose`). Needs the recommend level. It refuses when too many proposals are already waiting (`pending_limit`). It takes a fresh observation, checks the state and the static limits against it, and stores the proposal with its digest in the state `validated`. Nothing is sent to the device. A proposal expires after the time to live of the bridge (`ttl_s`, 300 seconds by default).
2. **Show.** The person reads the pending list and the proposal with its digest through the console (`GET /v1/pending`, `GET /v1/proposals/<id>`). The operator-side calls `get_proposal` and `pending_proposals` are not model tools.
3. **Approve** (`POST /v1/approve` with `proposal_id` and `digest`). The person sends the digest they saw. The console checks its format and compares it, in constant time, with the digest of the stored proposal; a different digest is refused with HTTP 409. Then `Bridge.approve` runs these checks in this order: the proposal is known and still `validated`; the approver is a well-formed named id; the proposal digest still equals the validated one; the approver is not the requester (ids are compared after Unicode normalisation and case folding); the proposal has not expired. Only then is the approval recorded (approver, digest, time) and the state becomes `approved`.
4. **Apply** (`POST /v1/apply`, `Bridge.apply`). Needs the control level. In this order:
   1. refuse if the bridge is stopped;
   2. refuse and go to the safe state if the adapter no longer says it is simulated;
   3. the proposal must be `approved`; its digest must equal both the approved digest and the validated digest; it must not have expired;
   4. the state becomes `applying` **before** anything else is checked. This is what makes an approval single use: it is consumed even if a later check fails;
   5. take a fresh observation and check the state and the static limits again (S5), then the rate limit;
   6. the expected outcome time must still be in the future;
   7. run the dry run on the adapter, which works on a copy, and check the whole predicted path;
   8. if a stop arrived during the dry run, no command reaches the adapter; check the simulated flag once more; the state becomes `dry_run_ok`;
   9. send the command, then advance the simulation in slices, checking the workspace box in every slice (a stop is honoured between slices);
   10. take a final observation and verify the expected outcome: the unit must match and the value must be inside the stated range. The state becomes `verified`, or `failed` if the outcome is not met.

   An error before the command is sent ends in `rejected`. An error after it, or any unexpected exception, sends the adapter to the safe state. The result carries the digest of the proposal and the digest of the envelope that was in force.
5. **Stop** (`POST /v1/stop`, `Bridge.stop`). Needs no approval and no capability and never waits for a running apply. It sets its flag at once; it holds the adapter itself if nothing is running, and otherwise the running call does it. While a call is running it also calls `adapter.refuse_commands()` at once, so the adapter refuses a command the running apply has not sent yet (#1339).
6. **Clear stop** (`POST /v1/clear-stop`, `Bridge.clear_stop`). Operator only. Ending a stop moves every approval given before it back to `validated`, so an action that was approved earlier needs a fresh approval by a named person. A clear when nothing was stopped changes no approval (#1338). If a new stop arrives while the clear is running, the bridge stays stopped and the console answers the clear with HTTP 409 and the code `still_stopped` (#2431).

Tests that show the main steps: `tests/test_bridge.py::test_changed_after_approval_refused`, `tests/test_bridge.py::test_approval_is_single_use_replay_refused`, `tests/test_bridge.py::test_expired_approval_refused`, `tests/test_bridge.py::test_approver_must_be_a_named_id`, `tests/test_approval_model.py::test_requester_self_approval_transition_matches_real_bridge`, and the tests in `tests/test_stop_revokes_approvals.py`.

## 4. What an approval is bound to

- **The digest of the exact proposal.** The digest is computed from the canonical form of the proposal. A changed value, target, command, unit or expected outcome gives a different digest and the approval no longer applies [verified: `proposal.py`; S2].
- **One use.** See step 4.4.
- **A time limit.** The proposal and its approval expire together.
- **A named person who is not the requester.**
- **The time before the next stop.** A stop followed by a clear removes earlier approvals.

An approval is **not** a promise about the world. The state is observed again when the change is applied, and the change is refused if it no longer passes. The person approves the proposal; the bridge still decides, at that moment, whether it may run.

## 5. Where approval does not go: the agent's channel

The agent that asks for a change and the person who approves it use different doors. The tools offer no approval call. The console takes the approver from its token table, not from a field that a client could fill in.

The MCP server serves only the four tools. The newer MCP protocol (2026-07-28) has a result called `input_required`, which asks the connected client for more input. In this design that client is the agent's own channel, so an approval given through it would be given through the party being approved. For that reason the server never issues `input_required`, and every result it sends is `complete` [verified: `mcp_server.py`; limitation row C61 in `docs/claims.json`].

[measured] In a run of the official conformance suite on 2026-12-13 (version 0.2.0-alpha.12, an informative run, observe level), 10 of the 14 scenarios named `input-required-result-*` failed and 4 exited with code 0. The failures are on purpose. This is a measurement of one run, not a conformance claim; the numbers for the whole run are in the changelog.

## 6. What is deliberately not built

- **A standing approval** (one person approves a kind of change for a period of time) [not built; open].
- **A second person** for some changes [not built; open].
- **Approval by a role or a group,** or by a message sent through a chat or a model [not built]. Approval by a model is never planned.
- **Remote approval** across a network, beyond the loopback console [not built].
- **Anything for real hardware.** Out of scope.

## 7. Known gaps and limits

- An adapter that keeps the default `refuse_commands()`, which does nothing, can still receive a command that a stop from another thread overtook. Every control adapter in this package overrides it (#1339) [verified: S8].
- A local client that holds all 32 console connection slots can delay a stop for up to the read timeout (5 seconds) [verified: S8].
- The MCP server answers one request at a time; the bridge is not thread-safe [verified: `mcp_server.py`].
- The audit records are kept in memory, within a limit, and can be sent to a sink that the caller provides (S11) [verified: `bridge.py`].
- The approval model and the seeded tests are examples, not proofs. The red-team harness has no class for S12.

## 8. Questions for the maintainers [open]

1. Should `Bridge.approve` itself apply a stricter rule about who counts as a person, instead of relying on the console's token table to do it?
2. Is a standing approval wanted at all? If it is, what must bound it (time, number of uses, a range of values), and what ends it (a stop, a change of the envelope)?
3. Is a second approver wanted for some commands, and who decides which?
4. Should the console show the history of approvals and refusals to the person who approves?

Nothing in this note changes any of the rules above. A change to them needs a pull request that changes the code, the tests, `docs/safety-invariants.md` and, where a claim is quoted, `docs/claims.json`, together.
