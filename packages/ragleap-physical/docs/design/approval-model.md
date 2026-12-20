# ragleap-physical: a checked model of the proposal lifecycle (#1206)

**AI-assisted.** Written with an AI assistant and checked by running the code named below. It needs a human review before merge.

Pre-alpha, simulation only. This is a hand-written abstract model, not a proof about the code, and not a safety certification. A passing check says that the model, within its bounds, keeps the properties below. It says nothing about states outside the bounds, about the parts of the Bridge the model leaves out, or about real hardware.

## 1. What is here

| File | What it is |
|---|---|
| `benchmarks/approval_lifecycle_model.py` | The model and its checker: an explicit-state, breadth-first search over every reachable state. Standard library only; no TLA+ and no simulator. |
| `tests/test_approval_lifecycle_model.py` | Runs the checker, the deliberate breaks, and a replay of model traces against the real `Bridge`, all at small bounds (section 7). |

Run it from the package folder: `python benchmarks/approval_lifecycle_model.py`. It checks the larger benchmark bounds below. The exit code is 0 when every invariant holds, the pending-limit check passes and every deliberate break is caught.

The older model in `benchmarks/approval_model.py` (#1258, P1 to P8) stays as it is. It has one proposal, time as a single expire event, and its own state variables. The new model differs in four ways:

- It uses the record states of the Bridge ledger.
- It has two proposals and a clock with lazy expiry.
- It splits `apply` into its inner steps, so a stop can land while an apply runs.
- It states "an expired proposal cannot be approved" as a checked property. The older model only enforces that rule in a transition.

## 2. The model

A state holds:

- the clock;
- one record per proposal: its ledger state, `created`, `expires`, the approval it holds (approver, digest, time, how often it was used, whether a stop and clear happened since it was given), and facts about each accepted approve and each apply that consumed an approval;
- the stop flag and whether the adapter is held;
- which apply is running, if any;
- whether a command reached the adapter call while the stop flag was set.

The ledger states are the ones `bridge.py` writes: `validated`, `approved`, `applying`, `dry_run_ok`, `applied`, `verified`, `failed`, `rejected`, `expired`, `stopped`. The model adds `evicted` for a record that the memory cap removed (the Bridge then treats the id as unknown).

Bounds of the documented run (`BENCHMARK_BOUNDS` in the script): 2 proposals, `max_pending` 2, a time to live of 1 clock tick, a clock from 0 to 2, and four approver ids (`person:alice`, the requester `employee:ops`, the same person written `EMPLOYEE:OPS`, and the malformed `not a person id`). A second check uses `max_pending` 1 so that the pending limit is reached (`BENCHMARK_PENDING_BOUNDS`).

The tests use smaller bounds so that they run in about a second: `Bounds()`, which is one proposal with the same clock and approver ids. Section 7 has both sets of bounds side by side.

### Transitions and where they come from

Line numbers are for `src/ragleap_physical/bridge.py` at upstream main `f1ea15b7` (SHA-256 of the file `f3f7f715...9697b`).

| Model step | Code | What the model copies |
|---|---|---|
| `propose` | `propose`, 303-321 | Lazy expiry of every pending record (286-294), then the pending limit (309-311). A new record is `validated` with `expires = t + ttl` (314-318). |
| `propose_refused_by_envelope` | 316-317 | The state or static check refuses; no record is added, but the lazy expiry above has run. |
| `approve` | `approve`, 337-358 | Checks in the code's order: the record is `validated` (341); the approver is a well-formed id (343-346); the digest is the validated one (347); the approver is not the requester after NFKC and case folding (349, 162-165); the proposal has not expired (352-354, which also marks it `expired`). Then the record is `approved` (355-356). |
| `apply` (start) | `apply`, 361-385 | Refuse while stopped (365); the record must be `approved` (373); the digest must match the approval and the validated digest (378); refuse after expiry (381-384, marks `expired`). Then the record is `applying` and the approval is used (385). |
| `refused_before_command`, `error_before_command` | 388-397, 418-427 | A re-check, the rate or the dry run refuses (`rejected`, no safe stop), or any other error (`failed`, safe stop). |
| `stop_seen_after_dry_run`, `dry_run_ok` | 398-402, 413-417 | A stop that landed during the dry run ends in `stopped`; otherwise `dry_run_ok`. |
| `command_sent`, `adapter_refused_command` | 404-406, 424-427 | The adapter call. There is no stop check between 398 and 404. |
| `stop_seen_while_running`, `outcome_*`, `refused_after_command`, `error_after_command` | 407-423, 429-444 | The run in slices notices a stop (433); else `verified` or `failed` on the outcome, or `rejected` or `failed` with a safe stop. A stop that lands after the last check of 433 does not change the outcome, so these stay possible with the flag set. |
| `stop` | `stop`, 463-476 | Sets the flag at once. If no call holds the lock it holds the adapter (470-474); otherwise the running call does it. In the code that can happen before `apply` returns: `observe` is a locked call, so the next nested `observe()` inside the apply holds the adapter on its exit (168-176). The model holds it when the apply ends, which is later; this does not change any invariant above. |
| `clear_stop` | `clear_stop`, 478-494 | Clears the flag and the hold. Only if a stop was set, every `approved` record goes back to `validated` with no approval (489-493). |
| `pending_proposals` | 331-335 | The operator's list also runs lazy expiry. |
| `evict` | `_evict`, 296-301 | A record that is not live (33) may be dropped. |
| `tick` | the clock | Nothing expires until a call looks (lazy expiry at 289-291, 352, 381; the comparison is a strict `>`). |
| every locked call | `_locked`, 168-176; `_enforce_stop`, 265-268 | On exit, a set flag with no hold holds the adapter. |

While an apply runs it holds the lock, so the only other steps are `stop()` (which never takes the lock) and the clock.

## 3. The checked properties

Each invariant reads facts that a state carries (for example the digest an apply presented and the digest of the approval it used). The transitions record these facts; they do not decide the verdict.

| Id | Property | Code that keeps it |
|---|---|---|
| I1 | No apply without a matching approval: an apply consumes an approval only if the approval and the presented proposal have the validated digest. | 373, 378 |
| I2 | An approval is single use. | 373 with 385 |
| I3 | Stop blocks apply: no approval is consumed while the stop flag is set. | 365 |
| I4 | An expired proposal cannot be approved. | 352 |
| I5 | An approval is not used after the proposal expired. | 381 |
| I6 | An approval given before a stop and its clear is never used after the clear (#1338). | 489-493 |
| I7 | The requester never approves its own proposal, letter case and Unicode forms included. | 349, 162-165 |
| I8 | When no call is running and the stop flag is set, the adapter is held (S8). | 470-474, 168-176 |

I1 to I4 are the four invariants of the issue. I5 to I8 come from S2 and S8 in `docs/safety-invariants.md` and from `docs/design/approval-gateway.md`.

**Known gap K1 (#1339), not an invariant.** "No command reaches the adapter call while the stop flag is set" does not hold on upstream main. The checker finds this six-step trace:

```text
propose, approve, apply, dry_run_ok, stop, command_sent
```

A stop that lands from another thread after the check at line 398 does not prevent the call at line 404. This is the open gap named in S8, and the subject of PR #2133, which is not merged. The trace is a result of the model. On the code it is reproduced by the test that #2133 adds, which that PR reports as failing on main; that test was not re-run for this note. The model shows the Bridge side only. Whether the adapter then refuses the command is outside the model. If #2133 lands, the model needs an adapter-refusal step before K1 can become an invariant.

## 4. Deliberate breaks

For each guard, the checker runs with that one guard removed from the model and must find a trace that breaks the named invariant. `tests/test_approval_lifecycle_model.py` checks each one at the test bounds (one proposal), and the benchmark script checks each one at the benchmark bounds. Every break is found at both. The longest trace at the test bounds has five steps. In one run with the mutations switched off in the model (the file was restored afterwards), all nine break tests and all nine replays of their traces failed, so each one depends on its break.

| Guard removed | Broken invariant |
|---|---|
| 378, the digest comparison | I1 |
| 373, the state must be `approved` | I2 |
| 365, refuse while stopped | I3 |
| 352, refuse an expired proposal at approve | I4 |
| 381, refuse after expiry at apply | I5 |
| 489-493, revoke approvals at clear | I6 |
| 349, refuse the requester | I7 |
| 162-165, case folding of ids | I7 |
| 470-474, hold the adapter when idle | I8 |

Each counterexample trace is then run on the real Bridge. The Bridge refuses its last step (or, for I8, holds the adapter), and the unmutated model agrees with the Bridge on the whole trace.

Two findings from building these breaks. Both were also run on the code: the line was removed in a copy of `src/` outside the repository (Python 3.12.13, `FakeJointAdapter`), and the repository was not changed.

- Removing line 373 alone does not break I1. A record with no approval then fails at line 378, where `rec["approval"]["digest"]` raises `TypeError` outside the `try`, so nothing is consumed (run: `TypeError`, state still `validated`, no command). What breaks is single use: a `verified` record still holds its approval and is consumed again (run: the second apply got past the approval checks and was stopped only by the envelope's outcome-time check, with `EnvelopeViolation`; no second command reached the adapter in that run).
- Removing line 385 alone does not show in a model of sequential calls. Every exit from `apply` through a value or an `Exception` that it catches writes an end state before the lock is released, so line 385 matters only while the lock is held (run: an apply without an approval and a second apply were both refused with `ApprovalError`, as on upstream main).

## 5. Relation to the code: the replay

The model is a separate program, so it can drift from the code. The tests compare the two. They run the same actions on the model and on a real `Bridge` with `FakeJointAdapter` and a fake clock (one tick is one `ttl_s`, 300 s). After each step they compare three things: the ledger state of every proposal, the stop flag and the adapter hold. A real `apply` is one call, so it is compared with every end state the model allows for an apply that no stop interrupts. The tests read `bridge._ledger`, `bridge._stop_flag` and `bridge._adapter_held` and change nothing in `src/`.

In the tests:

- Every sequence of one to four actions with one proposal: 4,550 sequences, 16,301 compared steps, no disagreement.
- 300 seeded sequences of 12 actions with two proposals (seed 1206): 3,363 compared steps, no disagreement.

A longer run, with `SHORT_MAX_ACTIONS = 5` and `SEEDED_RUNS = 3000` set in the test file (the counts for depth 5 are pinned there too; Python 3.10.20, 5.7 s for the two tests):

- Every sequence of one to five actions with one proposal: 53,696 sequences, 237,462 compared steps, no disagreement.
- 3,000 seeded sequences: 33,496 compared steps, no disagreement.
- Three mutated models are shown to disagree with the Bridge, so the comparison can fail.

The replay covers propose, a propose refused by the envelope, approve (four approver ids and an altered copy), apply (the exact proposal and an altered copy), stop, clear_stop, the clock and the pending list. It does not cover eviction, a stop during an apply, or the inner outcomes that the fake adapter does not produce.

## 6. What the model does not cover

- **Threads and timing.** Only `stop()` runs beside an apply. Two locked calls never overlap, and that is true of the code because of its lock. Real time, slice length, the race windows in the console and the MCP server are not modelled.
- **The adapter and the envelope.** The dry run, the limits, the rate limit, the outcome check and the adapter's own refusal while stopped are nondeterministic choices, not models.
- **S13, the simulated flag.** The check at line 400 is folded into "error before the command". The check at line 368 is not modelled at all: it refuses before the approval is used and puts the bridge in the safe state while the record stays `approved`.
- **Capability levels and the four tools.** The model starts at the control level and has no tool surface (S1, S10).
- **The console and token table.** Who counts as a person is decided there, not in the model.
- **Audit records.** The hash chain and sink are not modelled (S11).
- **Bounds.** Two proposals, a clock of three values and four approver ids. A property that needs more proposals or a longer clock to fail would not be found. The test suite, and so CI, checks only one proposal; the two-proposal bounds are checked when someone runs the benchmark script.
- **Real hardware.** Out of scope.

## 7. Bounds and a run

macOS (arm64), Apple silicon, one run each. Times are wall clock on that machine; CI runners are slower.

| | Test bounds | Benchmark bounds |
|---|---|---|
| Where | `tests/test_approval_lifecycle_model.py` | `python benchmarks/approval_lifecycle_model.py` |
| Proposals, `max_pending` | 1, 2 | 2, 2 |
| Clock, time to live | 0 to 2, 1 tick | 0 to 2, 1 tick |
| Approver ids | the four above | the four above |
| States explored (main check) | 1,410 | 183,054 |
| Pending-limit check | 2 proposals, `max_pending` 1, time to live 0, clock 0 to 1: 7,696 states | 2 proposals, `max_pending` 1, time to live 1, clock 0 to 2: 62,362 states |
| Deliberate breaks | 9 of 9 found | 9 of 9 found |
| Replay against the Bridge | up to 4 actions (4,550 sequences), 300 seeded | not run (section 5 has a longer run) |
| Time, Python 3.12.13 | 0.02 s main check; whole test file 0.5 to 0.6 s (was 10.1 s at the benchmark bounds) | 3.9 s main check; 5.8 s whole script |
| Time, Python 3.10.20 | 0.04 s main check; whole test file 0.7 s (was 13.6 s at the benchmark bounds) | 5.0 s main check; 7.7 s whole script |

The tests pin the 1,410 states and the replay counts, so a change to the model that changes them has to update this page. The 183,054 states are not pinned by a test; they come from the benchmark run below.

Python 3.12.13 on macOS (arm64), `python benchmarks/approval_lifecycle_model.py`. Abridged: the header, the K1 trace (shown above), the nine per-break lines and the closing note are left out.

```text
Reachable states: 183054, transitions: 2386078, 3.9 s
PASS: I1 no apply without a matching approval
PASS: I2 an approval is single use
PASS: I3 stop blocks apply
PASS: I4 an expired proposal cannot be approved
PASS: I5 an approval is not used after expiry
PASS: I6 a stop and clear revoke earlier approvals
PASS: I7 the requester never approves its own proposal
PASS: I8 a stop holds the adapter when no call is running
KNOWN GAP, trace found: K1 no adapter command while the stop flag is set (#1339)
PASS: every invariant with max_pending 1 (62362 states, the pending limit is reached)
```

All nine deliberate breaks print `caught` and the exit code is 0. Python 3.10.20 gives the same counts. An earlier run of the same model on Python 3.15.2 gave the same state count.
