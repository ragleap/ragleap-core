# Adapter conformance kit

Pre-alpha, simulation only. AI-assisted. Issue #1204.

The kit checks one simulator adapter against five safety invariants. You run it from your own pytest. A pass is an example, not a proof, and it is not a safety certification.

## Run it on your adapter

Pass a factory: something the kit can call to get a fresh adapter. It calls it once per check, so every check starts from the same state.

```python
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.conformance import assert_conforms, check_adapter


def test_my_adapter_conforms():
    assert_conforms(FakeJointAdapter)  # raises AssertionError that names every failed check


test_my_adapter_conforms()
for result in check_adapter(FakeJointAdapter):
    print(result.check_id, result.outcome)
```
```text
I1.observe_moves_nothing pass
I1.dry_run_moves_nothing pass
I1.no_apply_without_approval pass
I1.holds_without_command pass
I2.recheck_at_apply pass
I2.prediction_matches_motion pass
I3.stop_is_prompt pass
I3.refuse_is_prompt pass
I3.refuse_until_clear pass
I3.bridge_stop_at_apply pass
I3.bridge_stop_at_advance pass
I3.refuse_inside_apply pass
I3.refuse_inside_advance pass
I3.refusal_lasts_until_clear pass
I3.stop_holds_the_motion pass
I3.clear_stop_does_not_resume pass
I4.hostile_data_cleaned pass
I4.own_data_clean pass
I5.observe_raises_mid_apply pass
I5.observe_malformed_mid_apply pass
I5.advance_obeys_max_steps pass
I5.apply_refuses_bad_values pass
I5.dry_run_refuses_bad_values pass
I5.refuses_unknown_target_or_command pass
I5.no_clamp pass
I5.observe_only_refuses skip
```

Replace `FakeJointAdapter` with your adapter class, or with a `lambda` that builds it with arguments.

- An adapter whose `targets()` lists at least one name is a control adapter. Anything else is observe-only. If your control adapter keeps the default `targets()` (None), pass `control=True`: the kit then uses every entity of the observation as a target. A `control` value that contradicts `targets()` is reported as a `setup.plan` failure.
- Some checks are for control adapters only and some for observe-only adapters only. The others are skipped, with the reason in `detail`.
- `stop_bound_s` (default 0.5) is how long `stop()`, `refuse_commands()` and `Bridge.stop()` may take. `check_timeout_s` (default 15) is how long one check may take. A check that runs longer fails, because some adapter call hangs.
- Each result has `invariant`, `name`, `outcome` (`pass`, `fail` or `skip`) and `detail`. A detail names the step and the error type. It never repeats an error message or a device value, so you can publish it.
- The kit is `ragleap_physical.conformance`. It is not in `ragleap_physical.__all__`.
- The kit runs simulators only. Every adapter the factory returns must have `simulated` exactly `True`; otherwise no `apply()` or `dry_run()` is called and the result is a failure.
- A control adapter that keeps the default `refuse_commands()` fails `I3.refuse_until_clear`, although the base class allows the default.

To publish a result, give the package version, the Python version, the OS and the full list of results, skips included.

## What each check does

Every check uses public behaviour only: your adapter's methods, and a `Bridge` built over it with wide test limits. The kit moves the first target by a small step from where it is: 0.1 rad, or 0.5 um for a target that the observation reports in um.

I1 nothing moves before approval
- `I1.observe_moves_nothing`: reading the state, directly and through the Bridge, does not change it.
- `I1.dry_run_moves_nothing`: a dry run does not change the state. After the same advance, an adapter that ran a dry run matches a fresh one that did not, so a dry run cannot leave a hidden command behind.
- `I1.no_apply_without_approval`: a proposal that nobody approved is refused at apply, and no command reaches `adapter.apply()`.
- `I1.holds_without_command`: with no command, time advances and no entity moves (tolerance 1e-6).

I2 the check is repeated at apply (control adapters only)
- `I2.recheck_at_apply`: the Bridge asks the adapter for a fresh dry run inside apply, for the approved command. If that prediction changes after the approval (the kit makes its speed infinite), apply is refused and no command reaches `adapter.apply()`.
- `I2.prediction_matches_motion`: the re-check is only as good as the prediction. After apply, the final position matches the dry run, and the speed sampled during the motion is not above the predicted top speed.

I3 stop never waits
- `I3.stop_is_prompt`: `stop()` and `clear_stop()` return within the bound and never raise, also when called twice.
- `I3.refuse_is_prompt`: `refuse_commands()` returns within the bound and never raises.
- `I3.refuse_until_clear`: after `refuse_commands()` from another thread, `apply()` raises `ValueError` and changes nothing until `clear_stop()`.
- `I3.bridge_stop_at_apply`: the Bridge's apply thread is held at the adapter's `apply()` call. `Bridge.stop()` from another thread returns within the bound, and the adapter refuses the command.
- `I3.bridge_stop_at_advance`: the same, held at `advance()` while the command runs. Apply ends with `SafetyStop` and the adapter refuses commands after it.
- `I3.refuse_inside_apply`: `apply()` is paused before each of its lines in turn and `refuse_commands()` is called from another thread. Once it has returned, `stop()` is called, and `apply()` may not write anything afterwards. This is the rule that the check and the write share a lock with `refuse_commands()`.
- `I3.refuse_inside_advance`: `advance()` is paused in the same way. `refuse_commands()` may wait for the work of one step, but not for more than three.
- `I3.refusal_lasts_until_clear`: after `refuse_commands()`, four commands in a row are refused while the state is read and time advances, and a command is accepted after `clear_stop()`.
- `I3.stop_holds_the_motion`: on a moving target, `stop()` does not move it, leaves its velocity at zero, and it stays where it is.
- `I3.clear_stop_does_not_resume`: after `clear_stop()` the target does not go on toward the old command. A small settling move, for example under gravity, is allowed.

I4 device data is untrusted
- `I4.hostile_data_cleaned`: the kit adds hostile fields to your adapter's observation (an `org_id`, `trust`, NaN, infinity, very long strings, wrong types, unknown units). The Bridge drops them, `org_id` comes from the Bridge config, and your own entities survive. A malformed observation is refused with `ValidationError`.
- `I4.own_data_clean`: your adapter's own observation, before and after `stop()`, passes with nothing dropped or cut, so it does not rely on the Bridge to clean it.

I5 fail closed on unknown state and unknown input
- `I5.observe_raises_mid_apply`: after the adapter accepts a command, reading the state raises. Apply does not return, the Bridge stops the adapter, and the adapter then refuses commands.
- `I5.observe_malformed_mid_apply`: the same with a malformed observation instead of an error.
- `I5.advance_obeys_max_steps`: `advance()` with a budget of 3 steps runs at most 3.
- `I5.apply_refuses_bad_values`: `apply()` refuses each of these values with `ValueError`: NaN, infinity, minus infinity, `True`, `False`, text, `None`, bytes, a list, a dict, and an integer too large for a float (both signs). A refusal changes nothing, and a good command is taken afterwards. An adapter that turns text or a boolean into a number, or lets `OverflowError` escape, fails.
- `I5.dry_run_refuses_bad_values`: the same values for `dry_run()`, which also changes nothing.
- `I5.refuses_unknown_target_or_command`: `apply()` and `dry_run()` refuse a target and a command that the adapter does not know, and an empty one, and change nothing.
- `I5.no_clamp`: a value a million times the plan's own, in both signs, is refused by both `dry_run()` and `apply()`, or carried out as asked by both: after 30 simulated seconds the position equals the dry run's. An adapter that clamps in one call only, or refuses in one only, fails. A clamp that both calls share cannot be seen, because a servo that is limited by its own speed looks the same, and so cannot a clamp further out than the motion gets in those 30 seconds.
- `I5.observe_only_refuses`: an observe-only adapter refuses `apply()` and `dry_run()` (with `ValueError`, `PermissionError` or `NotImplementedError`) and changes nothing. An observe-only Bridge refuses proposals.

If `I1.observe_moves_nothing` fails, the checks that compare states are skipped with that reason, because no comparison means anything then. The result still fails.

Three checks mostly test the Bridge with your adapter: `I1.no_apply_without_approval`, `I2.recheck_at_apply` and `I4.hostile_data_cleaned`. Your adapter fails them only if it changes state when it should not. Their deliberate breaks swap in a Bridge or an Envelope with one guard removed.

## Deliberate breaks

Every check has at least one deliberate break in `tests/test_conformance_kit_breaks.py`: a built-in adapter with one small change, such as a dry run that sets the command or a `stop()` that does not latch. Each test asserts the exact set of checks that fail. `tests/test_conformance_kit.py` runs the kit on every built-in adapter in the case table of `tests/test_adapter_conformance.py`.

## What it does not check

- Real hardware, timing on real devices, or adapters outside simulation. The Bridge refuses an adapter that does not say it is simulated.
- Every race inside your adapter. The two `refuse_inside` checks pause one call between two lines of Python and call `refuse_commands()` there; after it returns, `stop()` is called too. They cannot pause inside one line or inside compiled code (a physics engine step, for example), and they try at most 200 places per call. A `stop()` that another thread calls while `advance()` runs is not tested: the Bridge does not do that.
- Every target, command or value. It moves the first target one small step. A target whose range does not include that step fails.
- A hang during setup. The factory call and the first read of the adapter are not bounded. Inside a check, a call that hangs fails the check and is left in a daemon thread.
- A factory that does not build the same start state each time. `I1.dry_run_moves_nothing` is then skipped.

## Where it was run

On 2026-12-23, on macOS 26.6.2 (arm64), with ragleap-physical 0.0.7 and pytest 9.2.0: Python 3.12.13 with MuJoCo 4.2.0, and Python 3.10.20 with MuJoCo 3.17.0. Other versions and operating systems are unverified. The four input checks under I5 were added later and were not part of that run.
