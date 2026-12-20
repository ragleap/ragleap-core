# AI court checks: human factors and form arithmetic

Status: **library only, nothing calls it yet** (part of issue #1989, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/human_factors.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`, sometimes with the list (`where`) and the position (`index`) of the record that was refused.

## What it is for

Accident and incident timelines where people work with alarms and procedures. The module puts alarms and operator actions on one clock and reports facts: which action came first after each alarm, how long after it, which alarms have no matching action inside a window and how many alarms were active at once. It compares a response time with a perception-reaction range that the caller supplies with its source and date. It compares the recorded steps of a checklist with the expected checklist and lists what is missing, extra, out of order or duplicated. For questioned documents it redoes the arithmetic on a form: quantity times unit price for each line, and the sum of the lines against the stated total.

## What it does not do

It never judges a person's competence, never assigns blame and never names a cause. A qualified human expert signs anything that does (#1996). A gap in the record is not proof that nothing was done: an action can be unrecorded, recorded under another type, or recorded on a clock that differs from the alarm clock. Results say "under these assumptions the calculation gives X".

Not built here, and not planned for this module: matching a bullet or a cartridge case to a weapon (an examiner's judgement, recorded by the court only as the examiner's report with its grade), handwriting and signature opinion (an examiner's judgement), and anything about making or using weapons. Ballistic trajectory arithmetic and bounds for angle, range and energy belong to #1977 and are not built here. Other document checks named in #1989 (dates, reported fonts, numbering, comparison of an altered record with its version history) are not built yet.

`form_arithmetic` overlaps a little with `core/court/pack_arithmetic.py`: `reconcile_minor_units` there sums whole minor units against an expected total. `form_arithmetic` adds the line check (quantity times unit price) and exact fractions and decimals. `core/court/finance_checks.py` compares two ledgers and does not redo a form.

## Inputs

What each function takes:

- `alarm_response`: alarms and actions each carry the evidence item that records them (`ref`, a ledger id such as `E3`) and a time `at` in ISO 8601 with a zone offset (`Z`, `+02:00` or `-05:00`), read the same way as `core/court/tracks.py` reads a fix. Times with different offsets are put on one clock.
- `reaction_bounds`: a plain number of seconds has no ref or source; an interval carries a `source` text, and the reference range carries a `source` and a `source_date`.
- `checklist_compare`: the expected checklist carries a `source` and a `source_date`; each recorded step carries a `ref` and no time.
- `form_arithmetic`: each line and the total carry a `ref` and no time.

Dates are YYYY-MM-DD. Ids and types are 1 to 60 characters of letters, digits and `_ . : -`. Numbers are whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Times and durations are exact: whole microseconds, shown as an exact fraction of a second with a decimal.

## Functions

## alarm_response

`alarm_response(alarms, actions, window_s)` takes alarms as `{id, type, at, ref, answered_by}` and actions as `{id, type, at, ref}`. `answered_by` is the caller's list of the action types that answer that alarm. `window_s` is a number of seconds above 0. For each alarm, in time order, it returns:

- the first matching action: the earliest action whose type is in `answered_by` and whose time is at or after the alarm. Equal times are broken by id, so the result does not depend on the input order.
- `response_s`: the exact time from the alarm to that action.
- a `status`: `response_within_window` (at or before the end of the window), `first_response_after_window` or `no_matching_action_in_record`, with a sentence that starts "Under these assumptions".
- `concurrent_active`: the number of other alarms active at the moment the alarm starts, and their ids. An alarm counts as active from its own time until its first matching action, or to the end of the record when there is none. Alarms at the same instant are active together; an alarm answered at that instant is not active.

The result also lists `no_recorded_response_in_window` (the alarms whose status is not `response_within_window`), `shared_actions` (an action that is the first match for more than one alarm), `peak_concurrent` (the first alarm with the highest count) and the counts. An empty list of actions is valid: every alarm then has `no_matching_action_in_record`.

The count of active alarms is a workload signal only. It counts alarms, not their urgency, and it does not show what the operator could see or hear. All times are assumed to be on one clock; a clock offset between the alarm log and the action log would shift every response time.

## reaction_bounds

`reaction_bounds(response_s, perception_reaction)` compares a response time with a perception-reaction range. `response_s` is one number of seconds (for example the `response_s` of `alarm_response`) or an interval `{low, high, source}` when the time is only known within bounds. `perception_reaction` is `{low, high, source, source_date}`: the range the caller takes from a published study or a versioned reference table, with its source and the date it was read (YYYY-MM-DD). The module holds no range of its own. Both bounds are included. The result is one `relation`:

- `inside`: the whole response lies inside the range.
- `faster_than`: the response is shorter than the lowest value of the range.
- `slower_than`: the response is longer than the highest value of the range.
- `partly_inside`: an interval response is partly inside the range, so the calculation cannot settle it.

For `faster_than` and `slower_than`, `outside_by_s` is the exact distance to the nearest bound. The reading starts "Under these assumptions". A published range describes a tested group under stated conditions, such as alerted or surprised drivers. A time outside it is a signal for review, not a conclusion about this person. The result assumes that the response time is measured the same way as the range (from the onset of the signal to the start of the response) and that the range applies to the task and conditions of the case; whether it does is a question for a qualified expert.

## checklist_compare

`checklist_compare(expected_steps, recorded_steps)` takes the expected checklist as `{source, source_date, steps}`, where `steps` is the list of step texts in order, and the recorded steps as a list of `{step, ref}` in the order they were recorded. Step texts are compared exactly: the same step written two ways counts as two different steps. Positions count from 1.

It aligns the two lists with a longest common subsequence, exact, and reports:

- `matched`: the steps in the alignment, with both positions and the ref.
- `out_of_order`: an expected step that is not in the alignment but is recorded at another place, paired with that recorded step.
- `missing`: an expected step that is not in the alignment and has no recorded step left to pair with.
- `duplicated`: a recorded step that is in the checklist but is recorded more often than the checklist lists it.
- `extra`: a recorded step that is not in the checklist at all.

`same_as_expected` is true when every step matches in order. Other alignments of the same length can exist: for expected `A B` and recorded `B A`, either step can be the matched one. On a tie the expected step is set aside first, which keeps the earlier recorded step, so this example matches `B` and reports `A` out of order. Which positions are labelled can change with the alignment, but the counts of missing, extra, duplicated and out of order steps are the same for all of them (a test checks this against the formulas on 300 random lists). An empty list of recorded steps is valid: every expected step is then missing.

A step missing from the record may have been done and not recorded, and a step out of order may have been done in order and recorded afterwards. The expected checklist is the caller's input with its source; whether it applied is a question for an expert.

## form_arithmetic

`form_arithmetic(lines, total)` takes the lines of a form as `{line, ref, amount}`, each with an optional pair `quantity` and `unit_price` (both or neither), and the stated total as `{amount, ref}`. Amounts may be negative, for a discount or a credit. For each line with a price it computes quantity times unit price, exact, and returns the computed amount, the difference (stated minus computed) and `line_matches`. It sums the stated line amounts and returns the sum, the difference from the stated total (total minus sum) and `total_matches`. `mismatches` lists each `line_amount` mismatch with its line, position and ref, and a `form_total` mismatch with the ref of the total.

The check is exact, with no rounding rule: a line of 2 at 1/3 stated as 0.67 is a mismatch of 1/300. A mismatch is a fact of the form, not proof that it was altered: rounding to cents, a discount, a tax or a line left off the copy can each explain one. All amounts are assumed to be in one currency and unit, and the stated total to be the plain sum of the lines; a tax, discount or rounding line must be given as a line to count.

## Limits

At most 500 alarms, 2000 actions and 50 action types in one `answered_by` list (more is refused as `too_big`). Windows of at most 1000000 seconds, in whole microseconds. Response times and perception-reaction bounds from 0 to 1000000 seconds. At most 500 expected steps and 500 recorded steps, step texts of at most 200 printable characters and sources of at most 500. At most 2000 form lines; each amount, quantity and unit price at most 1000000000000000 in size, with a denominator of at most 1000000000000000; a form whose common denominator passes 20000 bits is refused as `too_big`.

## Error codes

`bad_alarms`, `bad_alarm`, `bad_actions`, `bad_action`, `bad_id`, `bad_type`, `bad_answered_by`, `bad_ref`, `bad_time`, `duplicate_id`, `too_big`, `bad_window`, `bad_response`, `bad_reference`, `bad_source`, `bad_bounds`, `bad_source_date`, `bad_checklist`, `bad_steps`, `bad_step`, `bad_lines`, `bad_line`, `bad_amount`, `bad_quantity`, `bad_unit_price` and `bad_total`.

## Tests

`tests/test_court_human_factors.py` uses synthetic timelines, checklists and forms written for the tests; none is taken from a published accident report. The perception-reaction range in the tests is illustrative and labelled so; it is not a published value. A fuzz test puts bad values (None, booleans, floats, NaN, 10**5000, unhashable values, nested junk, mixed-type dictionary keys and dict subclasses) into every argument position and every record field of every public function and checks that each one is refused, never raised.
