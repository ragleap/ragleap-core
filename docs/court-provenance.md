# AI court checks: provenance gaps

Status: **library only, nothing calls it yet** (part of issue #1988, humanities, law, history and language, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/provenance.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Provenance research on an object: a painting, a manuscript, an archaeological find. The researcher lists what the records say about who held the object and when, each entry citing a piece of evidence in the ledger. The module finds the periods inside a chosen window that no record covers, the periods two holders both claim, and entries whose own dates do not fit together. The window is always a caller argument, never a fixed value; the tests use the years 1933 to 1945 as an example.

## What it does not do

A gap means no record was found for that period in the entries given. It is a signal for a researcher, not evidence of theft, loss or wrongdoing. An overlap means two records claim the same days for different holders; it does not show which record is wrong, or why. Holders are opaque ids such as `H1`. This code never names a person; a qualified human expert signs any finding that names a holder or a match (#1996). It does not read provenance text, archives or catalogues: the entries are inputs from the case file, and this code only does the arithmetic.

Not built in this slice of #1988: statute and precedent citation checks, deadline and limitation arithmetic, radiocarbon and other dating calibration, text comparison and translation checks, and reading of dating clues. A separate chronology checker is not built either: `timelines.solve_timeline` already does it (see below).

## Dates and readings

A date is a whole day in the proleptic Gregorian calendar, years 1 to 9999. It is written as `"1938"` (any day of 1938), `"1938-05"` (any day of May 1938), `"1938-05-12"` (that day), or `{"earliest": "1938", "latest": "1939-06"}` (any day from 1 January 1938 to 30 June 1939). Digits are ASCII. A date from another calendar must be converted first. An entry covers every day from its `from` date to its `to` date, both included. Both dates are required. For a holder whose holding has no recorded end, the researcher chooses the `to` date (for example the date of the latest record) and should say so.

A reading picks one day for each uncertain date. Each date of each entry is read on its own: a transfer date that two records share is not linked between them. Only readings where `from` is not after `to` are used.

## Certain and possible gaps

A day of the window is in a certain gap when no entry covers it under any reading: the gap is there however the uncertain dates are read. A day is in a possible gap when some reading leaves it uncovered but not every one. Example: one entry ends in `"1938"` and the next starts on `"1939-01-01"`. Every day of 1938 after 1 January is a possible gap, and there is no certain gap. The arithmetic works on day ranges, not day by day, and the tests check it against a brute force over every reading.

## Overlaps and hand-overs

One shared day between two holders is read as a hand-over (one holder ending and the next starting on the same day), not an overlap: an overlap needs at least two shared days. An overlap is certain when the two holders share at least two days under every reading, possible when they do under some. Two entries of the same holder are never an overlap. An overlap is listed only when at least one shared day lies inside the window, and only the shared days inside the window are shown: two holders who share eight years before the window and its first day give an overlap of one day.

## Inconsistent entries

An entry whose `from` is after its `to` under every reading is listed as `certain` and is not used for gaps or overlaps. An entry whose `from` is after its `to` under some readings is listed as `possible` and is used with the readings where it is not. A well formed but inconsistent entry is a result, not a refusal.

## provenance_gaps

`provenance_gaps(object_id, entries, start, end)` checks the history of one object inside the window from the first day of `start` to the last day of `end` (date texts, not intervals). `object_id` and each `holder` are opaque ids of 1 to 64 characters: an ASCII letter or digit, then also `-` and `_`. Each entry is a dictionary with exactly the fields `ref` (a ledger evidence id such as `E1`), `holder`, `from` and `to`.

The result gives:

- `period`: the window as dates and its number of days.
- `gaps`: day ranges in date order, each `certain` or `possible`, with its number of days. `gap_days` adds them up per kind.
- `overlaps`: pairs of entries of different holders, in order of entry position, each `certain` or `possible`, with `shared_under_every_reading` (or None) and `shared_under_some_reading`. `overlaps_total` counts every pair and `overlaps_truncated` says when fewer are listed.
- `inconsistent`: entries whose dates do not fit together, `certain` or `possible`, with the reason.
- `entries_outside_period`: entries that cannot touch the window under any reading.
- `documented_days` and `documented_share`: the days covered `under_every_reading` and `under_some_reading`, and each as an exact share of the window.
- `summary`: a sentence that starts "Under these assumptions the calculation gives", the `assumptions` and the `notes`, which always say that a gap is not evidence of theft, loss or wrongdoing and that holders are opaque ids.

Entries are named by their position in the list (from 0) and their `ref`. Gaps and shares do not depend on the order of the entries.

## Chronology: use solve_timeline

The issue asks for a chronology check: events with uncertain dates and before or after statements, reporting statements that cannot hold under any reading. `timelines.solve_timeline` already does this (see court-timelines.md). Write an uncertain date as an `at` statement with `earliest` and `latest`, for example `"1938-01-01T00:00"` and `"1938-12-31T23:59"` for the year 1938, and "A before B" as a `gap` statement from A to B with `min_seconds` `"0"`. A conflict comes back as `unsatisfiable`, with an irreducible set of statements that cannot all hold together. The tests show this on an invented case.

## Limits

At most 500 entries, at most 1000 overlaps listed (all are counted), ids of at most 64 characters, and dates in the years 1 to 9999.

## Error codes

`bad_object`, `bad_entries`, `too_big`, `bad_entry`, `bad_ref`, `bad_holder`, `bad_date` and `bad_period`. `bad_entry`, `bad_ref`, `bad_holder` and `bad_date` give the `index` of the entry; `bad_date` also gives the `field` (`from` or `to`).
