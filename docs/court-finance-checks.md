# AI court checks: ledger reconciliation, payment signals and invoices against shipments

Status: **library only, nothing calls it yet** (part of issue #1993, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/finance_checks.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Money and goods cases often come down to two records that should agree and do not. A bank statement and the books. An invoice and a shipping document. A list of payments that looks repetitive. This module lines the records up, says exactly what matches and what differs, and points at patterns a person should look at. It is the plain-code checker that comes first; a model, if one is ever used, comes second.

## Entries and evidence

Every entry is a dictionary and carries `ref`: the evidence item that records it (`E1`, `E2`, ...), as the ledger writes it. An entry without one is refused. One evidence item can record many lines, so refs need not be unique; every finding lists each entry's position in the input (`index`) and its `ref`, so a person can check the record.

- Amounts, quantities and weights are exact numbers written as text (whole numbers, fractions or decimals) or Python whole numbers. A float is refused because it is not exact. A `Fraction` object is refused too: write the fraction as text, so the length limit on number text applies.
- Dates are ISO dates, `yyyy-mm-dd`, and must exist on the calendar.
- Payees, document numbers and lines are opaque case-local ids (letters, digits and `_ . : -`, up to 60 characters). Use an id, never a person's name.
- `unit` is a short label such as `EUR`. Amounts in different units are never added or compared: a mix is refused with `mixed_units`.
- Unknown fields are refused, so a misspelled field cannot pass silently. A field that is present is checked even when it is `None`: `None` never means "absent".

Every input number comes from the evidence ledger or from the caller with its stated source; this module holds no reference table and knows no threshold.

## Signals, not proof

`reconcile` and `invoice_shipment_check` report facts of the records: under these assumptions the calculation gives these differences. `duplicate_payments` and `split_payments` report signals to review, not proof. A signal does not show why payments were made and it names no person. Each result lists innocent explanations for the same pattern, such as recurring subscriptions, instalments and corrected invoices. A qualified human expert signs anything that names a cause, a person or a match (#1996).

## False-positive rates are not measured

The issue asks for a stated false-positive rate for each signal. A rate needs a labelled set of reviewed cases, and there is none yet. So no rate is stated: every signal result has `false_positive_rate` set to `None` and a `false_positive_note` that says "not measured". A made-up rate would look like evidence and is not.

## What it does not do

It does not decide that anything was wrong, and it never names a person.

It does not repeat checks that already exist. Benford's first-digit test is `benford_first_digit` in `core/court/stats.py` (see court-stats.md). Links between accounts and companies, ownership chains and loops are `paths`, `cycles`, `components` and `flow_balance` in `core/court/graph.py` (see court-graph.md).

Insurance-claim pattern checks are `claim_timing`, `repeated_claimants` and `amount_patterns` in `core/court/claim_signals.py`, and the written list of typologies as signals is `typology_signals` there (see court-claim-signals.md).

Not built yet (#1993): a round-number test (the toolkit has none yet). It needs its own published cases first.

## Functions

## reconcile

`reconcile(ledger_a, ledger_b, keys)` matches the entries of two records of the same money, for example the books (`a`) and a bank statement (`b`). An entry has `ref` and `amount` (both required, the amount may be negative or zero) and may have `date`, `payee`, `doc` and `unit`. `keys` lists the fields to match on, from `date`, `payee` and `doc`; an empty list matches on the amount alone. A key field missing from an entry matches only entries where it is also missing.

Entries with equal keys and equal amounts are paired in order of position (`matched`). When exactly one entry on each side is left with the same keys, the pair goes to `differs` with both amounts and the difference (b minus a): it is taken to be one transaction recorded with two amounts. When more are left, they go to `ambiguous` and are not paired, because any pairing would be a guess. Leftovers are paired or marked ambiguous only when `keys` is not empty and every key field is given; otherwise nothing ties them together, and they go to `only_a` and `only_b` with the rest. The result gives exact totals: `total_a`, `total_b`, `only_a_total`, `only_b_total` and `differences_total`, and `reconciled` is true only when everything matched. A deposit in transit or a cheque not yet cleared shows as an entry on one side only; that is normal at a period end.

## duplicate_payments

`duplicate_payments(entries, window_days)` looks for payments to one payee of the same exact amount in the same unit, where each payment falls at most `window_days` days after the one before it. The window is inclusive and 0 means the same day. A payment has `payee`, `amount` (above zero), `date` and `ref`, and may have `unit`. Groups chain: three payments 2 days apart with a window of 2 are one group spanning 4 days, and `span_days` says so. Each group lists its payee, amount, count, first and last date and its entries.

## split_payments

`split_payments(entries, threshold, source, window_days)` looks for windows of payments to one payee where every payment is below `threshold` but together they reach at least it. The caller supplies the threshold and its `source` (an approval rule, a contract, an evidence ref); the result repeats both. A window starts at a payment and holds every later payment at most `window_days` days after it. Only windows that are not inside a window already listed are shown. Payments at or above the threshold are left out and counted in `at_or_above_threshold`. All payments must be in one unit. A window that reaches the threshold is arithmetic; whether a rule was avoided is for a person to judge.

## invoice_shipment_check

`invoice_shipment_check(invoices, shipments, tolerance_days)` compares invoice lines with shipment lines that carry the same `line` id. A line has `line`, `ref`, `quantity` and `date`, and may have `weight` with `weight_unit` (both or neither) and `customs_code`. A line id may appear once per side.

- Quantity: equal or not, with the difference (shipment minus invoice).
- Weight: both converted exactly to kg with the mass factors in `core/court/forensics.py` (`kg`, `g`, `lb`, `oz`); equal or not, with the difference. A weight on one side only gives `not_on_both`.
- Date: `invoice_days_before_shipment` is the shipment date minus the invoice date. More than `tolerance_days` is listed as a `date` mismatch. Shipping before the invoice is never listed.
- Customs code: digits only, dots and spaces removed, 4 to 12 digits. The result is `same`, `same_first_6` (the codes differ but share the 6-digit international HS heading, as when one side adds a national extension), `different`, or `not_on_both`.

Lines on one side only are listed in `invoice_only` and `shipment_only`. The check assumes that lines with the same id describe the same goods, that both sides count quantities in the same unit, and that both weights are the same kind (gross or net).

## Limits

At most 2000 entries per list, at most 500 groups or windows (then `truncated` is true), and windows and tolerances of 0 to 3660 days. Amounts whose common denominator has more than 20000 bits are refused with `too_big`, so every exact sum stays cheap.

## Error codes

- `bad_entries`: not a list, or more than 2000 entries.
- `bad_entry`: an entry is not a dictionary.
- `unknown_field`: an entry has a field this function does not know, or a field name that is not text.
- `missing_field`: an entry lacks a required field.
- `bad_ref`: not an evidence ref such as `E12`.
- `bad_amount`: not an exact number, or not above zero for a payment.
- `bad_date`: not an ISO date that exists.
- `bad_payee`, `bad_doc`, `bad_line`: not an opaque id.
- `bad_unit`: not short printable text.
- `bad_quantity`, `bad_weight`: not an exact number at or above zero.
- `bad_weight_unit`: not `kg`, `g`, `lb` or `oz`, or a weight without its unit or a unit without its weight.
- `bad_customs_code`: not 4 to 12 digits with optional dots and spaces.
- `duplicate_line`: a line id appears twice on one side.
- `bad_keys`: not a list of distinct fields from `date`, `payee` and `doc`.
- `mixed_units`: entries in more than one unit, where amounts would be added or compared.
- `bad_threshold`: not an exact number above zero.
- `bad_source`: the threshold source is not printable text of 1 to 500 characters.
- `bad_window`: `window_days` is not a whole number from 0 to 3660.
- `bad_tolerance`: `tolerance_days` is not a whole number from 0 to 3660.
- `too_big`: the amounts' common denominator is too long.
