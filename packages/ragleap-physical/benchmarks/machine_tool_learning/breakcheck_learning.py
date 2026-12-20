"""Break the wrapper one line at a time, in a disposable copy, and check that a test fails. AI-assisted, MIT.

    python benchmarks/machine_tool_learning/breakcheck_learning.py

Each row changes one line of a copy of this directory and runs its tests there. A row is caught when pytest
fails. The source files here are never changed.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV, POL = "machine_tool_env.py", "learning_policies.py"
T_ENV, T_PIN = "test_machine_tool_env.py", "test_learning_baselines.py"
# name, file, line to change, its replacement, test file, the test that must fail
MUTATIONS = (
    ("bypass_bridge", ENV, 'value = before["offset_um"] + action',
     'value = before["offset_um"] + action; self.adapter.apply(TARGET, "set_tool_offset", value); return',
     T_ENV, "test_an_action_over_the_step_limit_is_refused_by_the_bridge_and_nothing_moves"),
    ("no_person_check", ENV, "if not approver.startswith(PERSON_PREFIX) or len(approver) == len(PERSON_PREFIX):",
     "if False:", T_ENV, "test_an_approver_that_is_not_a_person_id_is_refused"),
    ("empty_person_name", ENV, "if not approver.startswith(PERSON_PREFIX) or len(approver) == len(PERSON_PREFIX):",
     "if not approver.startswith(PERSON_PREFIX):", T_ENV, "test_an_approver_that_is_not_a_person_id_is_refused"),
    ("approver_has_a_default", ENV, "def __init__(self, *, approver: str,", 'def __init__(self, *, approver: str = "person:x",',
     T_ENV, "test_creating_the_wrapper_without_an_approver_fails"),
    ("fixed_approver_in_audit", ENV, "self.bridge.approve(proposal, self._approver)",
     'self.bridge.approve(proposal, "person:alice")', T_ENV,
     "test_the_audit_records_the_given_approver_for_every_applied_command"),
    ("cli_approver_optional", "learning_baselines.py", "type=person, required=True,",
     'type=person, default="person:x",', T_PIN, "test_the_cli_refuses_a_missing_or_non_person_approver"),
    ("no_bridge_at_construction", ENV, "self.adapter, self.bridge = _build(adapter_factory, 0)",
     "self.adapter, self.bridge = None, None", T_ENV, "test_the_wrapper_refuses_a_non_simulated_adapter_when_it_is_built"),
    ("no_adapter_type_check", ENV, "if not isinstance(adapter, FakeMachineToolAdapter):", "if False:",
     T_ENV, "test_the_wrapper_refuses_an_adapter_that_is_not_the_machine_tool"),
    ("no_stop_latch", ENV, "if self._stopped:", "if False:", T_ENV, "test_a_stop_latches_the_environment"),
    ("stop_not_seen_while_holding", ENV, 'info["stopped"] = info["stopped"] or not reached',
     'info["stopped"] = info["stopped"]', T_ENV, "test_a_stop_while_holding_also_terminates"),
    ("stop_raises_to_agent", ENV, "except SafetyStop:", "except ZeroDivisionError:",
     T_ENV, "test_an_operator_stop_during_an_episode_terminates_it_and_no_command_runs"),
    ("refusal_raises_to_agent", ENV, "except EnvelopeViolation as exc:", "except ZeroDivisionError as exc:",
     T_ENV, "test_an_action_over_the_step_limit_is_refused_by_the_bridge_and_nothing_moves"),
    ("no_action_check", ENV,
     "if isinstance(action, bool) or not isinstance(action, (int, float)) or not math.isfinite(action):",
     "if False:", T_ENV, "test_an_action_that_is_not_a_finite_number_is_refused_before_the_bridge"),
    ("no_refusal_penalty", ENV, "REFUSAL_PENALTY = 0.5", "REFUSAL_PENALTY = 0.0",
     T_ENV, "test_refusals_are_counted_and_penalised"),
    ("no_truncation", ENV, "truncated = not terminated and self._steps >= self.horizon", "truncated = False",
     T_ENV, "test_the_horizon_truncates_and_a_finished_episode_needs_reset"),
    ("wall_clock", ENV, "clock=_SimClock(adapter))", ")", T_PIN, "test_a_fresh_run_reproduces_the_committed_results"),
    ("check_always_passes", "learning_baselines.py", "return 0 if ok else 1", "return 0",
     T_PIN, "test_the_check_fails_when_a_stored_number_differs"),
    ("unseeded_random_policy", POL, "self._rng = random.Random(seed)", "self._rng = random.Random()",
     T_PIN, "test_a_fresh_run_reproduces_the_committed_results"),
)


def run_row(name: str, filename: str, old: str, new: str, test_file: str, test_name: str) -> tuple[bool, str]:
    """Caught means the named test failed in the broken copy."""
    with tempfile.TemporaryDirectory(prefix="learning-breakcheck-") as directory:
        root = Path(directory) / "machine_tool_learning"
        shutil.copytree(HERE, root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        source = (root / filename).read_text(encoding="utf-8")
        if source.count(old) != 1:
            raise SystemExit(f"{name}: the line to change was not found exactly once")
        (root / filename).write_text(source.replace(old, new), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rfE", test_file],
                              cwd=root, capture_output=True, text=True, timeout=300, check=False)
        failed = [line for line in proc.stdout.splitlines()
                  if line.startswith(("FAILED", "ERROR")) and "::" + test_name in line]
        return bool(failed), test_file + "::" + test_name


def main() -> int:
    caught = 0
    for row in MUTATIONS:
        name = row[0]
        ok, evidence = run_row(*row)
        caught += ok
        print(f"{name:<28} {'caught' if ok else 'MISSED':<7} {evidence}")
    print(f"{caught} of {len(MUTATIONS)} rows caught")
    return 0 if caught == len(MUTATIONS) else 1


if __name__ == "__main__":
    sys.exit(main())
