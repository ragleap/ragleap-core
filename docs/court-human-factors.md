# AI court checks: human factors

Status: **library only, nothing calls it yet** (part of issue #1989, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/human_factors.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`, sometimes with the list (`where`) and the position (`index`) of the record that was refused.

## What it is for

Accident and incident timelines where people work with alarms and procedures. The module puts alarms and operator actions on one clock and reports facts: which action came first after each alarm, how long after it, which alarms have no matching action inside a window and how many alarms were active at once.

## What it does not do

It never judges a person's competence, never assigns blame and never names a cause. A qualified human expert signs anything that does (#1996). A gap in the record is not proof that nothing was done: an action can be unrecorded, recorded under another type, or recorded on a clock that differs from the alarm clock. Results say "under these assumptions the calculation gives X".

Not built here, and not planned for this module: matching a bullet or a cartridge case to a weapon (an examiner's judgement, recorded by the court only as the examiner's report with its grade), handwriting and signature opinion (an examiner's judgement), and anything about making or using weapons. Ballistic trajectory arithmetic belongs to #1977.

## Inputs

Every record carries the evidence item that records it (`ref`, a ledger id such as `E3`) and a time `at` in ISO 8601 with a zone offset (`Z`, `+02:00` or `-05:00`), read the same way as `core/court/tracks.py` reads a fix. Times with different offsets are put on one clock. Ids and types are 1 to 60 characters of letters, digits and `_ . : -`. Numbers are whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Times and durations are exact: whole microseconds, shown as an exact fraction of a second with a decimal.

## Functions

## alarm_response

`alarm_response(alarms, actions, window_s)` takes alarms as `{id, type, at, ref, answered_by}` and actions as `{id, type, at, ref}`. `answered_by` is the caller's list of the action types that answer that alarm. `window_s` is a number of seconds above 0. For each alarm, in time order, it returns:

- the first matching action: the earliest action whose type is in `answered_by` and whose time is at or after the alarm. Equal times are broken by id, so the result does not depend on the input order.
- `response_s`: the exact time from the alarm to that action.
- a `status`: `response_within_window` (at or before the end of the window), `first_response_after_window` or `no_matching_action_in_record`, with a sentence that starts "Under these assumptions".
- `concurrent_active`: the number of other alarms active at the moment the alarm starts, and their ids. An alarm counts as active from its own time until its first matching action, or to the end of the record when there is none. Alarms at the same instant are active together; an alarm answered at that instant is not active.

The result also lists `no_recorded_response_in_window` (the alarms whose status is not `response_within_window`), `shared_actions` (an action that is the first match for more than one alarm), `peak_concurrent` (the first alarm with the highest count) and the counts. An empty list of actions is valid: every alarm then has `no_matching_action_in_record`.

The count of active alarms is a workload signal only. It counts alarms, not their urgency, and it does not show what the operator could see or hear. All times are assumed to be on one clock; a clock offset between the alarm log and the action log would shift every response time.

## Limits

At most 500 alarms, 2000 actions and 50 action types in one `answered_by` list. Windows of at most 1000000 seconds, in whole microseconds.

## Error codes

`bad_alarms`, `bad_alarm`, `bad_actions`, `bad_action`, `bad_id`, `bad_type`, `bad_answered_by`, `bad_ref`, `bad_time`, `duplicate_id`, `too_big` and `bad_window`.

## Tests

`tests/test_court_human_factors.py` uses synthetic timelines written for the tests; none is taken from a published accident report. A fuzz test puts bad values (None, booleans, floats, NaN, 10**5000, unhashable values, nested junk, mixed-type dictionary keys and dict subclasses) into every argument position and every record field of every public function and checks that each one is refused, never raised.
