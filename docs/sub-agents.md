# Sub-agents

A run of the agent loop can hand one self-contained task to a colleague role. The colleague works on it as a child run and returns a short result. This page describes what exists on main. It is off by default and is not a security or compliance claim.

## Switches and limits

Set in the app environment (all optional, shown with their defaults):

- `SUBAGENTS_ENABLED=false`: nothing happens unless this is `true` and the agent loop is on.
- `SUBAGENT_MAX_CHILDREN=3`: children per run (1 to 5). A child cannot hand work off further (depth 1).
- `SUBAGENT_MAX_PARALLEL=2`: children working at the same moment on this server (1 to 4). A child that cannot get a place within 30 seconds is not started.
- `SUBAGENT_TREE_TOKENS=30000` and `SUBAGENT_CHILD_TOKENS=8000`: token caps for the whole tree and for one child. The numbers are estimates from the text sent and received. When a cap is reached the run stops with status `budget`.
- `SUBAGENT_SECONDS=120`: how long a child may work in its first stretch (10 to 600). A child that was waiting for an approval has no such limit when it continues.

## Safety rules

- Every child action goes through the same approval gate as any other action, with the child's own role (sensitive roles stay on approval).
- A child starts as tainted when its parent is. When a child read outside content, its parent becomes tainted too, so outbound actions of the parent then need approval.
- What a child returns is untrusted text for the parent, like any tool result.
- A child that needs an approval puts its parent on hold. The parent goes on when the child ends (approved and finished, or rejected). Cancelling the parent cancels the child and rejects its pending action.

### What a child approval covers

Once a child has read untrusted content, each subsequent tool action needs its own approval, including a local file read. This also applies when the owner approved the original fetch. A result can supply information, but it cannot authorise the next action.

New child approvals bind the run UUID into the signature alongside the existing action and policy hashes. When the owner says yes, the gate locks the child, rechecks its signed start and checks that it is still waiting for this action. A reply that arrives while the child is saving its wait leaves the request pending. The owner can retry. Cancellation takes effect up to the claim, which commits before the adapter runs.

The stored child signature uses `key_id:mac:run_uuid` in the existing text field. The owner still sees the same action reference. Ordinary and previously queued approvals keep their original format. Drain outstanding approvals before a rolling upgrade so that older workers do not receive a new signature they cannot verify.

### Reading the audit trail

For a newly bound, approved child action, look for `child_dispatch_intent` after the claim and `child_adapter_outcome` after the call. Match the child, action and attempt IDs and check the action and policy hashes. The two events omit the payload and reply text. A nonempty reply contributes a SHA-256 digest.

- `returned` means the adapter returned a nonempty reply without a recognised failure marker.
- `failure_reported` means the existing result check recognised a failure.
- `unknown` covers an empty reply or exception.

These events are best effort. An intent alone leaves the outcome unknown. Even a returned reply cannot establish that a remote service completed the work. Automatically executed steps do not produce this approval pair.

## Who may start a child, and what it inherits

The gate decides every start (`authorize_spawn` in `core/autonomy.py`) and writes an audit event for each decision, allowed or denied, with the reason: `sub_agents_off`, `depth_limit`, `child_limit` or `check_failed` (a check that cannot be made also denies). A child inherits its parent's limits:

- If the parent, or any run above it, is a sensitive role (legal, medical and similar), **every action of the child needs approval**, whatever role the child has. The parent chain is read each time, and a parent that cannot be read counts as sensitive.
- A child's tools are the tools its parent has, never more.
- A child starts with its parent's taint, and its own taint comes back to the parent.
- A child cannot start a child.
- Every child has a signed **start record** in its own table, `agent_run_starts`: `spawn_id`, the run, its parent, role and depth, whether the child is forced to ask, the **key id** and a signature. The gate issues it when it allows the start. The table is **append-only**: database triggers refuse UPDATE, DELETE and TRUNCATE, there is no foreign key, and retention never touches it. The record is read from the table every time a child runs or resumes and must match the live row's parent, role and depth; a child without a valid record is refused. A child that was forced to ask stays forced even if the rows above it are pruned. The same `spawn_id` is in the audit events. Without a signing key no sub-agent starts.
- The signing key is `SPAWN_SIGNING_KEY`, or `ADDON_ENCRYPTION_KEY` when that is not set. A **key id** (a short hash, never the key) is stored in every record.
- The limit of this: the application's database user owns the table, so a database administrator could drop the triggers. They stop runtime code, bugs and injected SQL from changing a record; the signature stops anyone without the key from forging one.
- A child may draw at most the **smaller of** its own role's remaining token budget and its parent's (what the other children already spent is subtracted). The whole run tree shares one **step limit**, so delegating does not multiply the steps. Token budgets fail open when the ledger cannot be read, because they are cost control; the step limit fails closed.

## Rotating the start-record key

1. Set `SPAWN_SIGNING_KEY_PREVIOUS` to the old key and `SPAWN_SIGNING_KEY` to the new one (several old keys may be listed, separated by commas), then restart. New records use the new key; old records still verify.
2. Run `docker exec ragleap-core-app-1 python -m core.spawn_keys`. It never prints a key. It lists each key id, how many records use it and how many of those runs are not finished yet.
3. When the old key id shows `"safe_to_retire": true`, remove it from `SPAWN_SIGNING_KEY_PREVIOUS`. A record whose key is no longer configured is refused, so a run that still needs it would stop; the report also counts those runs.

## Watching and stopping

The Runs tab of the dashboard shows sub-agent runs under their parent and has a Cancel run button (it asks for a second click). `GET /agent-runs/{id}/tree` shows a run with its children. `POST /agent-runs/{id}/cancel` stops a run and everything below it. AUDIT lines `subagent_started`, `subagent_finished` and `agent_run_cancel` are written.

`GET /agent-runs` returns 50 runs by default and supports keyset pagination with `limit` (maximum 200), the existing `status` filter, and the `next_cursor` returned by the previous response. Ordering is stable by creation time and run ID. The response keeps its `runs` field and adds `next_cursor`; the cursor is `null` when no further page exists. Invalid cursors return HTTP 422.

## Limits to know

- One delegation at a time per run: a parent waits for its child. The limit of children working at the same moment matters when several requests delegate together.
- Each child costs extra model calls. The caps above are the control; start with the defaults.
- A child that was running when the server restarted is not resumed, and nothing is marked at startup. It stays "running" until the sweep fails it, usually 15 to 20 minutes after its last save (see "Runs that die"); the sweep needs a running server that is the scheduler leader, and without one the child stays "running". A cancel ends such a child at once only when it has been idle for 15 minutes; before that it only sets a flag.
- Not included yet: a research skill built on this.

## The start record binds what the child can do, what it was told and its taint

A child's signed start record (`spawn4`) includes three things besides its ids:

- **What it could do.** A digest (with a version tag) of its tool list: for every tool the name, the `module:qualname` of the function that does the work, read from the live function, and the declared effect class. The table of handlers (`TOOL_HANDLERS` in `core/autonomy.py`) is checked against the dispatcher by a test, so the two cannot drift apart. Tool descriptions are not part of it on purpose: they embed your own configuration (webhook names, allowlists). A child whose tool has no known handler is not started.
- **What it was told.** A digest of its role and instruction text exactly as stored in its run row. Editing either after the child was signed makes it refuse to run.
- **The taint it started with.** A child may become more tainted while it runs, never less than it started. A child whose taint was cleared is refused.

The same function (`resolved_tools`) builds the tool list when the child is started and when it is driven, and it can only read four fields of the run (`id`, `parent_id`, `role`, `depth`), so the two digests cannot differ for the same child. An empty tool list is not hidden behind a missing record: a child with no tools is not started (`no_tools`), and every refusal of a record writes an audit event with its real reason (`no_record`, `field_mismatch`, `empty_tool_list`, `old_record_format`, `tools_changed`, `task_changed`, `taint_lowered`, `unknown_key`, `bad_signature`, `check_failed`) and puts it in the summary of the refused run. A setting change while a child waits (a tool removed or added, for instance) refuses that child; that is the safe direction. Records from before this version (`spawn3`) are refused.

## A child's budget is reserved before it exists

Before a child run is created, the parent's row takes the child's token cap and one child slot with a single conditional database statement (an atomic compare-and-swap, not a read followed by a write). Two spawns that look at the same remaining budget at the same moment cannot both take it: the second one is refused. The room for children is the tree cap (`SUBAGENT_TREE_TOKENS`) minus what the parent itself used, and never more than the parent role's remaining budget. The counter lives on the parent's row, so the bound is **per parent**. Because the depth limit is 1, the parent of every child is the root run, so per parent equals per tree today. That is enforced in code, not by pinning the number: a parent that is itself a child cannot reserve at all (reason `reservation_scope_unsupported`) until a counter for the whole tree exists, so raising the depth limit cannot silently break the bound. The live check of the whole tree (`_tree_used`) stays authoritative while a child runs. The child limit is decided by the same atomic update (`spawned`, a lifetime counter); the early count in `authorize_spawn` is only advisory.

When a child ends, its reservation turns into what it really used (a child that used more than its cap is counted at its real use). A child that waits for an approval keeps its reservation. If the child row cannot be written the reservation is given back; if the app stops in between, the reservation stays and only lowers what that parent may still spawn. The check fails closed: if the database cannot be reached, no child starts. The role ledger is a cost counter and still fails open.

If a child dies without settling (the app restarts while it runs, for example) its reservation would shrink that parent's budget until the parent ends. So when a spawn is refused for budget, a reconciliation pass runs for that parent's children before it gives up: an ended child is settled to what it really used; a child still "running" with no save for longer than the stale limit (15 minutes), or "waiting_approval" with no pending action and no save for that long, is ended as failed and its reservation released; a live child, or one truly waiting for an approval, is left alone. Every change writes an audit event (`subagent_reservation_settled` or `subagent_reservation_released`, with the reason, the child, the idle time and the figures), the change is one conditional database statement so two passes cannot release the same child twice, and the spawn is tried once more. A spawn that is still refused says why, in the audit event `subagent_denied` and in the parent's summary: `child_limit`, `budget_reserved` (with the tokens held, the limit and what a child needs) or `reservation_unavailable`.

The reservation is worst case: a parent that already used much of the tree cap may be refused a child even though the child would have used less. Children of one parent still run one after another today, so this guards the Phase 3 parallel spawning that comes next.

## Only the gate starts a child

The agent loop never starts a child itself. It calls `execute_delegation` in `core/autonomy.py` (the same module as the gate for every other action). That function checks the plan, asks `authorize_spawn` (owner switch, depth, number of children, signing key, forced approval for sensitive roles) and only on a yes hands over to `subagents.run_delegation`, which reserves the budget, writes the signed start record and drives the child. `run_delegation` refuses anything that does not carry the gate's decision. The boundary scan treats `run_delegation` like the other executors: it may only appear inside `execute_delegation`, and a test pins that the loop calls nothing else.

There is no separate owner prompt for the spawn itself. A spawn has no effect on the outside world, and every action a child takes goes through the gate on its own (autonomy mode, taint, sensitive roles, forced approval), so the owner still approves each effect. In the capability declaration `delegate` keeps `per_mode`, which for this one operation means: the gate decides the spawn, the effects are decided one by one.

## The decision is checked as evidence

`authorize_spawn` returns a grant with its yes: a signature (the same signing keys as the start record) over the spawn id, the parent, the target role and the forced-approval flag. `run_delegation` verifies it before it does anything else, so a made-up decision, a decision with the forced flag flipped, or a decision for another parent or role is refused with its own reason (`no_grant`, `unknown_key`, `bad_grant`, `grant_check_failed`) and starts nothing.

What this does NOT cover: code running in the same process that can call `authorize_spawn` itself or read the signing key. For that the control is the boundary scan and the tripwire tests. The two use different methods and have different blind spots: the test finds calls to `run_delegation` by name in every Python file outside `tests/` (also a bare call after `from ... import`), but not a call through `getattr` or a string; the scan looks at attribute calls. If the plan check itself fails (for example the role table cannot be read), the parent finishes as failed with the reason `plan_check_failed`; the parent never just raises out of the loop.

## The reservation and its reason

A child's token budget and slot are reserved with ONE statement on the parent's row: the row is locked and read, and the update, if allowed, is computed from those locked values only. A refusal comes with its own reason out of the same statement (`child_limit` when the slots are used up, `budget_reserved` when the budget is held; the slots are named first when both are true), so the reason cannot disagree with the decision. A refusal writes nothing. If the statement, the budget lookup or the sweep of dead children raises, the parent finishes with the reason `reservation_unavailable`; it never leaves the loop with an exception.

A tool with no declared effect class (or one the gate does not know) is never started (`undeclared_effect`), and a run whose handler no longer resolves is refused at verification as `unknown_tool_handler`, not as a changed tool list.

Limits: the per-parent counter equals the per-tree bound only while the depth limit is 1 (a scope guard refuses reservations below the first level). A reservation held by a child that died while it was running is released by the five-minute sweep (see "Runs that die") or when a spawn of the same parent is refused, whichever comes first; both wait for the stale limit of 15 minutes.

## One grant, one child

A grant is single use. The spawn id inside it is the primary key of `agent_run_starts`, the append-only start table, so the database itself refuses a second start record for the same spawn id. This is load bearing: it is what stops a signed grant that is presented again from starting a second child. `run_delegation` also checks the table before it reserves anything, so a spent grant is refused with its own reason (`grant_used`) and reserves nothing. A grant that was refused for budget has no start record, so it can be presented again and start the child once, if the budget has been freed; the reservation itself is the only thing that was refused.

## Could not decide is not decided no

Reasons that mean the gate could not decide, or that something broke, are `check_failed`, `plan_check_failed`, `grant_unavailable`, `no_grant`, `unknown_key`, `bad_grant`, `grant_used`, `grant_check_failed`, `reservation_unavailable` and `child_not_started` (`subagents.UNDECIDED`). The parent ends as `failed` and the audit event carries `decided=false`. A real decision (the owner's switch is off, the depth or child limit, a full budget, an undeclared effect) ends the parent as `done` or `budget` with `decided=true`. A database error in the reservation is a failed parent, not a budget stop.

The audit line is written before the parent's row is finished. The refusal itself does not depend on either write (no child exists without a start record). If one of the two writes fails the other still stands; if the audit line cannot be written, the failure is logged as a warning (it is not swallowed). Both failing at once leaves a refusal without a record, and that is stated here as a limit.

## Runs that die

Nothing resumes a run after a crash or a restart, so a run could stay `running` (or `waiting_approval` with no pending row) for ever; before this only the owner's cancel could clear it. The scheduler leader now runs `sweep_stale_runs` every five minutes. It fails a top-level run that is `running`, or `waiting_approval` with no pending row for its action, and has not been saved for `CANCEL_STALE_SECONDS` (15 minutes; every step and the claim of an approval restart that clock). The statement repeats the whole test, so a run that was saved in the meantime is left alone. Children go through the sweep of their parent, which also gives back their budget reservation. Every change writes an `agent_run_swept` audit event.

A parent on hold for a delegated action has no pending row of its own. The sweep checks the child named by its `waiting_child` delegate step, linked by parent run and tenant. A pending approval on that child protects the parent regardless of age. Once the approval is claimed, the child's recent save protects it through dispatch and the terminal-save/resume-callback interval. A child that has no pending approval and has not been saved within the stale limit no longer protects the parent; missing or unrelated children do not protect it either. A freshly ended child grants only the same bounded stale interval for its callback, not indefinite retention. The child is still reconciled normally and a dead parent can be swept, even if a restart prevented the callback. No approval is granted or resumed by the sweep itself.

Limit: a run that stays silent for longer than the limit while it is really working would be failed; no tool call here is that slow. A waiting run whose pending row still exists is never touched, however old.

## Rule changes while a sub-agent waits

The start record also holds one digest of the declared rules of all built-in tools. When a sub-agent goes on after a wait and the digest differs (an upgrade changed the rules), or its record is older and has none, the audit event `subagent_rules_at_resume` carries both values. The sub-agent carries on, and each action is judged by the rules in force at that time. The digest covers declared rules, not how a tool's code behaves. Apply `db/schema.sql` before upgrading: without the new column, sub-agents cannot start or go on.

What this record is worth against someone who can write to the database: see the trust boundary in [approval chats](approval-chats.md).

## The design list and its tests

The design of the sub-agent runner has eight points. Each one has at least one test that proves it. The tests are in `tests/test_subagents.py` unless another file is named.

| # | Point | Proven by |
|---|---|---|
| 1 | Depth and the number of children are limited | `test_the_number_of_children_is_limited`, `test_the_gate_refuses_a_spawn_when_the_switch_is_off_or_the_limits_are_reached`, `test_concurrent_reservations_are_exact_and_every_refusal_has_its_own_true_reason` |
| 2 | A child cannot delegate | `test_the_tool_lists_roles_and_limits_and_is_offered_only_to_top_level_runs`, `test_a_child_that_tries_to_delegate_is_refused_and_no_grandchild_exists`, `test_no_reservation_is_placed_against_a_parent_that_is_itself_a_child` |
| 3 | One token cap stops the whole tree, and what a child spends counts | `test_the_tree_cap_stops_the_whole_tree`, `test_the_running_tree_cap_still_stops_a_child_whose_budget_was_reserved`; `test_the_childs_own_spending_counts_towards_the_tree_cap` in `tests/test_subagent_design_list.py` |
| 4 | Cancelling a run stops its children, waiting or working | `test_cancelling_the_parent_while_on_hold_cancels_the_child_and_nothing_resumes`; `test_cancel_goes_down_the_tree_and_leaves_finished_runs_alone` in `tests/test_agent_run_tree.py`; `test_cancelling_the_parent_stops_a_child_that_is_working` in `tests/test_subagent_design_list.py` |
| 5 | Taint goes from child to parent and from parent to child | `test_a_parent_becomes_tainted_when_a_child_read_outside_content`, `test_a_parent_becomes_tainted_when_a_childs_fetch_has_an_unknown_outcome`, `test_a_child_of_a_tainted_parent_is_tainted_and_its_outbound_action_needs_approval` |
| 6 | Every child action goes through the approval gate | `test_tool_output_has_no_authority_with_or_without_a_receipt`, `test_a_child_of_a_sensitive_parent_needs_approval_for_every_action_even_in_full_mode`, `test_delegated_approval_receipts` |
| 7 | A child that was running at a restart ends as failed (by the sweep, not at startup) | `test_a_running_child_nobody_works_on_any_more_is_ended_and_released` and `test_the_sweep_gives_a_dead_childs_reservation_back_and_leaves_a_live_parent_alone` in `tests/test_reservation_reconcile.py` |
| 8 | The schema can be applied twice | `test_the_upgrade_block_changes_an_old_constraint_and_is_safe_to_run_twice` in `tests/test_agent_run_tree.py`; the `world` fixture of `tests/test_tenant_rls.py`, which applies the whole schema twice to a new database |

A cancel does not interrupt an action that has already been sent. A working child stops before its next step.
