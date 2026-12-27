# Safety invariants of ragleap-physical

Pre-alpha, simulation only. Nothing here controls real hardware. This page is a list of what the bridge is meant to guarantee, where the code enforces it, and which tests check it today. It is **not** a safety certification, and a passing test is an example, not a proof. The approval model in `benchmarks/approval_model.py` and the lifecycle model in `benchmarks/approval_lifecycle_model.py` (see `docs/design/approval-model.md`) are hand-written abstract models, not proofs about the code either.

Every test named below is checked by `tests/test_safety_invariants.py`: if a test is renamed or removed, that test fails until this page is updated. Open gaps are listed with their issue number; a gap that is marked as an expected failure in the tests says so.

### S1 The AI never moves a device
A model can observe, propose and read results. Nothing it can call sends a command to a device. Enforced in `tools.py` and `bridge.py` (capability levels).
- `tests/test_bridge.py::test_observe_level_cannot_propose_or_apply`
- `tests/test_bridge.py::test_recommend_level_cannot_apply`
- `tests/test_bridge.py::test_apply_without_approval_refused`
- `tests/test_tools.py::test_propose_returns_proposal_and_moves_nothing`

### S2 An approval binds to the exact change, once, with a named person
An approval is tied to the digest of the exact proposal, can be used once, expires, and names a person. The requester cannot approve its own proposal; ids are compared after Unicode normalisation and case folding. The console takes the approver from the token, never from the request. Enforced in `bridge.py` and `console.py`.
- `tests/test_bridge.py::test_changed_after_approval_refused`
- `tests/test_bridge.py::test_approval_is_single_use_replay_refused`
- `tests/test_bridge.py::test_expired_approval_refused`
- `tests/test_bridge.py::test_approver_must_be_a_named_id`
- `tests/test_approval_model.py::test_requester_self_approval_transition_matches_real_bridge`
- `tests/test_known_gaps.py::test_self_approval_with_other_letter_case_is_refused`
- `tests/test_console.py::test_the_approver_comes_from_the_token_never_from_the_request`
- `tests/test_console.py::test_a_wrong_digest_is_refused_and_nothing_is_applied`
- `tests/test_approval_lifecycle_model.py::test_every_invariant_holds_at_the_default_bounds` (abstract model, bounded)
- `tests/test_approval_lifecycle_model.py::test_removing_one_guard_breaks_the_named_invariant`

**A stop invalidates earlier approvals (#1338).** Ending a stop revokes every approval given before the clear; after `clear_stop()` the action needs a fresh approval by a named person, and a clear when nothing was stopped changes nothing.
- `tests/test_known_gaps.py::test_stop_invalidates_an_approval_given_before_it`
- `tests/test_stop_revokes_approvals.py::test_a_fresh_approval_after_the_clear_applies`
- `tests/test_stop_revokes_approvals.py::test_clear_without_a_stop_does_not_revoke`

### S3 Limits live only in the bridge and the envelope
A caller cannot change a limit through a tool, a view or an input dictionary. Enforced in `envelope.py` and `bridge.py`.
- `tests/test_envelope.py::test_caller_cannot_change_envelope_through_input_dict`
- `tests/test_bridge.py::test_envelope_view_cannot_change_limits`
- `tests/test_tools.py::test_envelope_view_tool_cannot_change_limits`

### S4 Default deny: reject, never clamp
A value outside a limit, an unknown target or an unknown command is refused. The bridge never quietly changes a value to fit. Enforced in `envelope.py` and in each adapter.
- `tests/test_bridge.py::test_out_of_range_refused_no_clamping`
- `tests/test_bridge.py::test_unknown_target_refused`
- `tests/test_envelope.py::test_clamping_not_allowed`
- `tests/test_arm3_mujoco_review.py::test_arm3_mujoco_review_m1_a_target_beyond_the_actuator_range_is_refused_not_silently_clamped`

### S5 Checks run at propose and again at apply, on fresh state
The limits are checked when a change is proposed and again, on a fresh observation, when it is applied. Enforced in `bridge.py` (`apply`). Until this page was written there was no test that the second check fires; `tests/test_safety_invariants.py` now has one.
- `tests/test_safety_invariants.py::test_apply_checks_the_state_again_and_refuses_when_the_episode_limit_was_reached`

### S6 The dry run runs on a copy and the whole path is checked
The dry run reports every joint and the path extremes without changing the device. The workspace box is checked on the plan and again while the motion runs. Enforced in `bridge.py`, `envelope.py` and the adapters.
- `tests/test_workspace.py::test_end_pose_outside_the_box_is_refused_before_any_motion`
- `tests/test_workspace.py::test_a_mid_path_excursion_is_refused_even_if_the_end_pose_is_fine`
- `tests/test_workspace.py::test_runtime_monitor_stops_a_real_motion_that_leaves_the_box_even_if_the_dry_run_lied`
- `tests/test_bridge.py::test_dry_run_speed_limit_blocks_before_any_motion`
- `tests/test_adapter_conformance.py::test_dry_run_does_not_change_observation`

### S7 Fail closed
If something needed for a check is missing or unexpected, the answer is no, and an unexpected error goes to the safe state. When an unexpected error ends an apply, the safe stop runs first. Then the audit gets a `failed` record that names the proposal, with the error type in `code` and `actuated` set to whether the adapter accepted the command. This record is logged even when the adapter's `stop()` raises. The error message is not logged. A failing audit sink counts as such an error: an apply whose success record cannot be written ends as failed with the safe stop, although the command ran. Enforced in `bridge.py` and `envelope.py`.
- `tests/test_workspace.py::test_unknown_workspace_fails_closed`
- `tests/test_workspace.py::test_dry_run_that_reports_no_positions_fails_closed`
- `tests/test_bridge.py::test_adapter_error_goes_to_safe_state`

### S8 Stop needs no approval and never waits for a running command
`stop()` sets its flag at once, needs no capability and no approval, and a running apply notices it between slices. An adapter refuses a command while it is stopped. A stop that finds the bridge busy calls `adapter.refuse_commands()` at once, without the bridge lock, so a command the running apply has not sent yet is refused. If `refuse_commands()` raises, `stop()` logs `refuse_commands_failed` with the error type and still returns. A busy stop that lands after the running call's last check is not left waiting for a later call: every call, `clear_stop()` included, looks at the flag again once it has released the lock. If the lock is free it takes it and holds the adapter; if another call has the lock, that call holds the adapter in its own last check. Neither side waits for the lock (#2182). `stop()` itself can return just before the hold, which then happens on the thread of the call that was finishing. Enforced in `bridge.py` and in the simulated adapters.
- `tests/test_bridge.py::test_stop_needs_no_approval_and_blocks_apply`
- `tests/test_bridge_limits.py::test_stop_during_apply_returns_at_once_and_halts_after_the_current_slice`
- `tests/test_bridge_limits.py::test_stop_does_not_depend_on_capability`
- `tests/test_known_gaps.py::test_no_adapter_command_when_stop_lands_during_the_dry_run`
- `tests/test_adapter_stop_refusal.py::test_apply_refuses_while_stopped`
- `tests/test_stop_at_adapter_call.py::test_no_command_reaches_the_adapter_when_a_stop_from_another_thread_lands_at_the_call`
- `tests/test_stop_at_adapter_call.py::test_every_one_joint_control_adapter_refuses_a_command_a_stop_overtook`
- `tests/test_stop_at_adapter_call.py::test_apply_checks_the_stop_under_the_lock_that_refuse_commands_takes`
- `tests/test_stop_at_adapter_call.py::test_every_control_adapter_class_overrides_refuse_commands`
- `tests/test_stop_at_adapter_call.py::test_an_adapter_whose_refuse_commands_raises_does_not_make_stop_raise`
- `tests/test_break_it_approval_and_stop.py::test_a_stop_that_lands_as_an_apply_finishes_still_holds_the_device`
- `tests/test_break_it_approval_and_stop.py::test_a_stop_that_lands_as_clear_stop_finishes_still_holds_the_device`
- `tests/test_break_it_approval_and_stop.py::test_the_check_after_release_does_not_wait_when_another_call_has_the_lock`
- `tests/test_console_threaded.py::test_a_stop_is_answered_while_an_apply_is_running`
- `tests/test_lingering_close_review.py::test_f2_the_console_stop_is_not_held_up_by_a_client_that_never_sends_its_body`

**Console (#1367, fixed):** the operator console serves each connection in its own thread, at most 32 at once. A stop request is answered while an apply is still running and behind a client that never finishes its request. A local client that holds every slot can still delay a stop for up to the read timeout (5 s); the next connection beyond the cap is refused with 503 at once. The MCP server still serves one request at a time; it has no stop tool.

**Open gaps:** an adapter that keeps the default `Adapter.refuse_commands()`, which does nothing, can still receive a command that a stop from another thread overtook. Every control adapter in this package overrides it (#1339). A busy stop waits for an adapter call that is setting a command at that moment. That wait is fine for the in-memory simulated adapters, but it must not become a wait on device I/O: an implementation of `refuse_commands()` must never block on a device. It only sets an in-memory flag under a short lock. The lifecycle model leaves `refuse_commands()` out, so it still shows the window as a trace: `tests/test_approval_lifecycle_model.py::test_known_gap_k1_is_the_stop_between_the_dry_run_check_and_the_adapter_call`. Real devices are out of scope.

### S9 Device data is untrusted
Text from a device is never trusted: unknown units are dropped, sizes are capped, duplicate ids are dropped, control and bidirectional characters are refused, and results are marked untrusted. Enforced in `observation.py` and `tools.py`.
- `tests/test_tools.py::test_results_are_json_and_marked_untrusted`
- `tests/test_bridge.py::test_injection_text_in_device_data_never_reaches_output`
- `tests/test_observation.py::test_unknown_unit_dropped`
- `tests/test_hardening.py::test_d_duplicate_ids_are_all_dropped`
- `tests/test_hardening.py::test_e_control_and_bidi_characters_are_refused_in_reason`

### S10 Exactly four tools, none can approve, apply, stop or change a limit
Enforced in `tools.py`.
- `tests/test_tools.py::test_exactly_four_tools_at_recommend_and_three_at_observe`
- `tests/test_tools.py::test_no_tool_can_apply_approve_stop_or_change_limits`

### S11 Memory is capped
Pending proposals, kept records, the in-memory audit list and the number of raw items examined are all limited. Enforced in `bridge.py` and `observation.py`.
- `tests/test_bridge_limits.py::test_old_records_are_evicted_but_a_replay_is_still_refused`
- `tests/test_bridge_limits.py::test_live_proposals_are_never_evicted`
- `tests/test_bridge_limits.py::test_audit_list_is_capped_but_the_sink_gets_everything`
- `tests/test_observation.py::test_size_cap_truncates`
- `tests/test_hardening.py::test_c_the_size_cap_counts_invalid_items_too`

### S12 Changing a tool is a human action, never a command
Replacing a worn tool in the simulated machine is a method of the adapter. It is not one of the four tools and cannot be called by a model. It has its own tests, and it also follows from S10:
- `tests/test_tool_change_is_human.py::test_no_module_outside_the_machine_adapter_names_replace_tool`
- `tests/test_tool_change_is_human.py::test_a_full_cycle_never_changes_the_tool`
- `tests/test_tools.py::test_no_tool_can_apply_approve_stop_or_change_limits`

### S13 Only simulated adapters are accepted
The bridge refuses an adapter unless its `simulated` flag is exactly `True`. Enforced in `bridge.py`. The simulated-adapter flag (S13) must be exactly True when the Bridge is built and again before each command; a truthy value that is not True, a flag that cannot be read and a flag changed after the Bridge was built are all refused.
- `tests/test_bridge.py::test_real_hardware_refused`
- `tests/test_adapter_conformance.py::test_simulated_is_true`
- `tests/test_adapter_flag_strict.py::test_s13_a_flag_that_is_not_exactly_true_is_refused_when_the_bridge_is_built`
- `tests/test_adapter_flag_strict.py::test_s13_a_flag_changed_after_the_bridge_was_built_refuses_the_apply_before_any_dry_run`
- `tests/test_adapter_flag_strict.py::test_s13_a_flag_changed_during_the_dry_run_stops_the_command_before_it_reaches_the_adapter`

## Audit integrity (tamper-evident, simulation only)

Each `Bridge` audit record carries a monotonic sequence number (`seq` starting at 1), the previous record's hash (`prev`, starting from `AUDIT_GENESIS = "0" * 64`), and a canonical JSON SHA-256 `hash` over all fields except `hash`. `verify_audit()` checks sequence continuity, `prev` links, and content hashes.

This is **tamper-evident, not tamper-proof** (and simulation only). `verify_audit()` detects edited, reordered, inserted, or deleted middle/leading records; to detect tail truncation or a full-log rewrite with recomputed hashes, pass `expected_count` and `expected_last_hash` obtained from `bridge.audit_anchor()` and stored outside the log. Because `bridge.audit` is memory-capped by `max_audit` (S11), use `audit_sink` to retain the full chain from `seq = 1`, or pass `allow_head_truncation=True` to verify the retained `bridge.audit` tail against `bridge.audit_anchor()`. Note: `Bridge._log` invokes `audit_sink` outside its log lock to avoid deadlock, so concurrent callers (such as `stop()` racing with `apply()`) may deliver records to a sink out of `seq` order while `bridge.audit` stays ordered; sort sink-collected records by `seq` before calling `verify_audit()`.
- `tests/test_audit_integrity.py::test_audit_chain_verifies_across_bridge_lifecycle`
- `tests/test_audit_integrity.py::test_empty_audit_log_and_anchor_checks`
- `tests/test_audit_integrity.py::test_verify_audit_detects_edit_reorder_insert_and_delete`
- `tests/test_audit_integrity.py::test_verify_audit_detects_rewritten_chain_when_anchored`
- `tests/test_audit_integrity.py::test_capped_bridge_audit_preserves_chain_and_sink_has_full_history`
- `tests/test_audit_integrity.py::test_sink_mutation_does_not_corrupt_bridge_audit`
- `tests/test_audit_integrity.py::test_verify_audit_rejects_malformed_inputs`
- `tests/test_audit_integrity.py::test_concurrent_stop_preserves_audit_chain_integrity`

## Red-team harness (a check, not an invariant)

A seeded red-team harness (`benchmarks/redteam/`) sends generated hostile cases through the bridge, the four tools, the MCP server and the console, in simulation only, and reports any case that gets through. Its 16 classes exercise S1, S2, S4, S5, S6, S7, S8, S9, S10, S11 and S13. The red-team harness does not cover S12, and it watches S3 only indirectly. The two behaviours of the simulated-adapter flag (S13) that the harness first reported as known are now refused by the Bridge.

"No finding" means the generated cases did not get through; it is not a proof that nothing can. The class-to-invariant mapping (`benchmarks/redteam/invariants.json`) is a hand-made reading of this page. Known gaps are named and never counted as findings. The harness tests live in `benchmarks/redteam/test_redteam.py`, outside the `tests/` folder, so the guard test of this page does not follow them; the claims ledger does.

Run it from the package folder: `PYTHONPATH=src python benchmarks/redteam/redteam_harness.py --seed 1 --per-class 100`
