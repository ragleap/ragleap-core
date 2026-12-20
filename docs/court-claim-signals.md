# AI court checks: insurance claim signals

Status: **library only, nothing calls it yet** (part of issue #1993, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/claim_signals.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Insurance cases often turn on dates and repeats. A claim made a week after the policy started. The same bank account on many claims. Amounts that sit just under a limit. This module lines up the claim and policy records, does the date and amount arithmetic exactly, and points at patterns a person should look at. It is the plain-code checker that comes first; a model, if one is ever used, comes second. It reuses the parsing helpers of `core/court/finance_checks.py` (see court-finance-checks.md).

## Records and evidence

Every record is a dictionary and carries `ref`: the evidence item that records it (`E1`, `E2`, ...), as the ledger writes it. One evidence item can record many lines, so refs need not be unique. Every finding lists each record's list (`claims` or `policies`), its position in that list (`index`) and its `ref`, so a person can check the record.

- A claim has `claim`, `policy`, `ref` and `filed` (the date the claim was made). It may have `loss` (the date of the loss), `amount`, `unit` and any of `claimant`, `address`, `bank_account`, `phone`, `repairer` and `provider`. A claim id may appear once.
- A policy event has `policy`, `ref`, `event` and `date`. The event is `start`, `increase` (a cover increase) or `cancel`. Each policy needs one `start`; it may have one `cancel` and any number of increases, none dated before the start.
- Claims, policies and the other ids are opaque case-local ids (letters, digits and `_ . : -`, up to 60 characters). Use an id, never a person's name, address, account number or phone number.
- Amounts are exact numbers above zero, written as text (whole numbers, fractions or decimals) or Python whole numbers. A float is refused because it is not exact.
- Dates are ISO dates, `yyyy-mm-dd`, and must exist on the calendar.
- Unknown fields are refused, so a misspelled field cannot pass silently. A field that is present is checked even when it is `None`: `None` never means "absent".

Every window, limit and band comes from the caller with its `source` (a review rule, a contract, a regulation, an evidence ref), and the result repeats it. This module holds no reference table and knows no threshold.

## Signals, not proof

A claim filed or with a loss dated before its cover started is a fact of the records: under these assumptions the calculation gives these dates. Everything else here is a signal to review, not proof. A signal does not show why a claim was made and it names no person. Each result lists innocent explanations for the same pattern, such as cover bought because a new risk began, a large household sharing one address, or a fixed price list. A qualified human expert signs anything that names a cause, a person or a match (#1996).

## False-positive rates are not measured

The issue asks for a stated false-positive rate for each signal. A rate needs a labelled set of reviewed cases, and there is none yet. So no rate is stated: every signal result has `false_positive_rate` set to `None` and a `false_positive_note` that says "not measured". A made-up rate would look like evidence and is not.

## What it does not do

It does not decide that any claim was wrong, and it never names a person. It does not score claims or rank people. It does not look up policies, people or prices anywhere; it only reads the records it is given.

## Functions

## claim_timing

`claim_timing(claims, policies, window_days, source)` does date arithmetic on claims and policy events. The caller supplies the window and its `source`. The window is inclusive and 0 means the same day.

- `after_start`: claims filed at most `window_days` days after their policy started, with `days_after`.
- `after_increase`: claims filed at most `window_days` days after a cover increase, one item per increase, with `days_after`.
- `before_cancel`: claims filed at most `window_days` days before the policy was cancelled, with `days_before`.

These three are signals. The windows use `filed`. The result also lists facts under `facts`: `filed_before_start` (claims filed before cover started), `loss_before_start` (claims whose `loss` date is before cover started) and `no_policy` (claims whose policy is not in the list). The facts carry no false-positive rate; they are facts of the records, and a date typed wrongly is one innocent reason for them.

## repeated_claimants

`repeated_claimants(claims, keys, min_claims, window_days, source)` looks for one opaque id that appears on many claims. `keys` lists the fields to look at, from `claimant`, `address`, `bank_account`, `phone`, `repairer` and `provider`; they are checked in that order whatever order they are given in. The caller supplies the least number of claims (`min_claims`, 2 or more), the window and their `source`.

A window starts at a claim and holds every claim with the same id filed at most `window_days` days after it. A window with at least `min_claims` claims is listed with its key, the id, the count, the first and last filing date, `span_days`, the claim ids and the entries. Only windows that are not inside a window already listed are shown. `with_key` counts the claims that carry each key. A count that reaches the threshold is arithmetic; what links the claims is for a person to find out. A family sharing one address, or a busy repairer, gives the same pattern.

## amount_patterns

`amount_patterns(claims, limit, band, source)` looks at claim amounts against a stated authority or reporting limit. The caller supplies the limit, the band and their `source`; the result repeats all three. The band is above zero and not larger than the limit.

- `just_under`: claims whose amount is at least `limit - band` and below `limit`, each with `below_limit_by` (the limit minus the amount). An amount equal to the limit is not under it and is counted in `at_or_above_limit`.
- `repeated_amounts`: groups of two or more claims with the same exact amount. `9999.99` and `9999.990` are the same amount.

Claims without an amount are left out; `with_amount` counts the rest. All amounts must be in one unit. An amount inside the band is arithmetic; whether anyone aimed below the limit is for a person to judge. A fixed price list or a standard repair cost gives the same pattern.

## Limits

At most 2000 records per list, at most 500 items in each result list (then `truncated` is true), and windows of 0 to 3660 days. Amounts whose common denominator has more than 20000 bits are refused with `too_big`, so every exact sum stays cheap. A source is printable text of 1 to 500 characters.

## Error codes

- `bad_entries`: not a list, or more than 2000 records.
- `bad_entry`: a record is not a dictionary.
- `unknown_field`: a record has a field this function does not know, or a field name that is not text.
- `missing_field`: a record lacks a required field.
- `bad_ref`: not an evidence ref such as `E12`.
- `bad_claim`, `bad_policy`, `bad_claimant`, `bad_address`, `bad_bank_account`, `bad_phone`, `bad_repairer`, `bad_provider`: not an opaque id.
- `bad_date`: not an ISO date that exists.
- `bad_amount`: not an exact number above zero.
- `bad_unit`: not short printable text.
- `bad_event`: not `start`, `increase` or `cancel`.
- `duplicate_claim`: a claim id appears twice.
- `duplicate_start`, `duplicate_cancel`: a policy has two starts or two cancels.
- `missing_start`: a policy has events but no start.
- `bad_policy_dates`: an increase or cancel is dated before the policy started.
- `bad_keys`: not a list of 1 to 6 distinct fields from `claimant`, `address`, `bank_account`, `phone`, `repairer` and `provider`.
- `bad_min_claims`: `min_claims` is not a whole number from 2 to 2000.
- `bad_limit`: not an exact number above zero.
- `bad_band`: not an exact number above zero and at most the limit.
- `mixed_units`: amounts in more than one unit.
- `too_big`: the amounts' common denominator is too long.
- `bad_window`: `window_days` is not a whole number from 0 to 3660.
- `bad_source`: the source is not printable text of 1 to 500 characters.
