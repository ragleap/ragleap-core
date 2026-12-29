# AI court mathematics: the timeline solver

Status: **library only, nothing calls it yet** (issue #1980, part of the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/timelines.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`. A conflict between statements is a result, not a refusal.

## What it is for

Statements rarely give exact times. They give a window ("between 10:00 and 10:30"), a duration ("about an hour, at most 90 minutes"), a gap ("at least 20 minutes after he left") or a journey that takes time. This module takes such statements and says whether they can all hold together, which statements cannot, and what is still open.

`check_timeline` is unchanged (it is in `core/court/forensics.py`). It checks events whose times are already known and lists what it finds. This module works with statements that only bound the times, and answers with one of three status words. The two stand side by side.

## When to use which travel check

`feasible_travel` in `core/court/geometry.py` (see [court-geometry.md](court-geometry.md)) and this module both ask whether a journey fits the time. This module takes its shortest and longest distances from `feasible_travel`, so the two use the same model of the Earth.

Use `feasible_travel` when the evidence gives two places, one elapsed time in seconds and a speed limit, and nothing else. The caller says which place came first and how many seconds passed. The function answers `possible`, `unclear` or `impossible`, with the distance, the reach and the speed needed. It takes no statements, so it cannot name statements that conflict.

Use a `travel` statement in `solve_timeline` when the times are windows, durations or gaps, or when the journey must hold together with other statements. The journey goes one way, from `first` to `then`. A journey that cannot fit gives `unsatisfiable`, and the conflict lists the statements that cannot all hold together, with their sources. A journey that fits the shortest travel time but not the longest is an open `travel` item.

Use `check_alibi` when the order of the two events is not known. It tries both orders, answers `possible`, `unclear`, `impossible` or `not_checked`, and lists the conflict of each order that cannot hold.

The tests in `tests/test_court_timelines.py` compare `solve_timeline` and `check_alibi` with `feasible_travel` on example journeys.

Each of these checks says what the given times, places and speed limit support. None of them says who was where.

## Events and statements

An event is `{"id", optional "actor", optional "place": [lat, lon]}`. Each event has a start and an end, and its end is never before its start. No other key is allowed.

A statement is `{"id", "source", "kind", ...}` with the keys of its kind and no other key. An unknown or misspelt key is refused, because a dropped bound would give a wrong answer.

- `at`: `event`, `point` (`start` or `end`), `earliest` and/or `latest`. The point lies in this calendar window. Both ends count.
- `duration`: `event`, `min_seconds` and/or `max_seconds`, each 0 or more. The end minus the start lies in these bounds.
- `gap`: `first`, `then`, `min_seconds` and/or `max_seconds`, which may be negative. By default the gap runs from the end of `first` to the start of `then`, as in `check_timeline`. The optional `from_point` and `to_point` (`start` or `end`) name other points: "the call started ten minutes after the meeting started" is a gap with `from_point` and `to_point` both `start`. A `min_seconds` of `"0"` is plain order.
- `same`: `first`, `then`, `point`. The two starts (or the two ends) are the same moment.
- `travel`: `first`, `then`, `max_speed_mps`. One actor goes from the place of `first` to the place of `then`, so the start of `then` is at least the travel time after the end of `first`. Both events need a place and the same actor.

A statement whose own bounds cross (an `earliest` after its `latest`, a `min_seconds` above its `max_seconds`) is refused with `bad_bounds`. It is not reported as a conflict. A statement with neither bound is refused with `bad_statement`.

Events and statements are put in order of id before anything else, so the whole result is the same for any order of the input. The timeline rows, the windows, the travel times and every list of statements or events (in a conflict, an open item or an `order` pair) are in id order. The `open` list gives the `order` items first, then the `bound` items, then the `travel` item.

The `source` of a statement is a text given by the caller. It is passed through to the result. It is not a proof of origin, and this code does not check it against the evidence ledger.

## Numbers and times

Every time is a whole number of microseconds, so every answer is exact. Seconds are a whole number or text such as `"90"`, `"0.5"` or `"1/4"`. Text is read by `forensics.parse_number`, so digits of other scripts are accepted there. A value finer than a microsecond (`"1/3"`, `"0.0000001"`) is refused, and so is a value above 1000000000 seconds in size. A float is refused because it is not exact. A bool is refused too.

Time text has one shape only: `YYYY-MM-DDTHH:MM`, optional `:SS`, optional `.` and 1 to 6 digits, then optional `Z` or `+HH:MM` / `-HH:MM`. It is at most 32 characters and ASCII only. A date without a time, hour 24, second 60, a space for `T`, a lower-case `z`, `+0530`, week dates, surrounding spaces and digits of other scripts are refused with `bad_time`. A day is written as a window.

Times are either all with a zone or all without. A mix is refused with `mixed_timezones`. Times with a zone are compared as instants and the result is written in UTC. Times without a zone are read as one clock that never jumps: a daylight-saving change inside the period is not known to this code. Leap seconds are not counted: every day has 86400 seconds, as in Python's `datetime`. When a timeline inside the years 1 to 9999 exists, one is returned. `solve_timeline` refuses the call with `out_of_range` only when none exists. `check_alibi` never refuses with `out_of_range` because of one order: an order with no timeline inside those years is `unclear`, with a note. A window side outside those years is shown as None, with an `out_of_range` note.

## How it works

Every statement becomes one or two difference constraints: one point minus another is at most a number. Bellman-Ford on whole numbers says whether they can all hold, and gives one timeline. A negative cycle names the statements that conflict. A Floyd-Warshall closure gives the tightest window of every point and the orders that are forced. Windows and forced orders are computed with the shortest travel time of each journey.

## solve_timeline

`solve_timeline(events, statements)` returns a `status`, a `summary`, one `timeline`, the `windows`, the `open` items, the `conflict`, the `travel` times of each journey, `assumptions` and `notes`. Every summary begins "Under these statements".

- `satisfiable`: a timeline exists, and every order and bound is settled.
- `underdetermined`: a timeline exists, but something is still open. The `open` list says what: an `order` (the order of two events is not forced), a `bound` (a point has no earliest or no latest calendar time) or a `travel` item (the statements hold only if the true distance is shorter than the longest the model of the Earth allows). A window that is wider than one moment is not open by itself. Most real sets of statements are underdetermined, and the list says what is missing.
- `unsatisfiable`: no timeline exists. `conflict` lists statements, with their id and source, and the events whose rule "the end is not before the start" is part of the conflict.

Two events are in order when one ends before or when the other starts: touching counts as before, as in `check_timeline`.

The conflict is minimal in this sense: the listed statements cannot all hold together, and removing any one of them leaves a set that does not conflict. It is irreducible, not the smallest, and there may be other conflicts. The statements are tried in id order, so the set named is the first in id order that this search reaches, whatever the order of the input. A conflict shows that the statements cannot all be true together. It does not show which one is wrong, or why.

The timeline is one of possibly many. Each point is as late as the statements allow, and not later than the latest calendar time any statement gives unless the statements force it. The windows describe the others. `start_seconds` and `end_seconds` count from the earliest point. With no `at` statement the timeline is relative: there are no calendar times, no windows and no `bound` items.

## check_alibi

`check_alibi(events, statements, first, second, max_speed_mps, source)` asks whether the one actor of two events can be at both, moving no faster than the given speed. The speed and its `source` are the caller's. Both orders are tried, each with a journey added between the two events.

- `possible`: in at least one order the statements hold even with the longest travel time.
- `unclear`: in at least one order they hold with the shortest travel time but not with the longest, so the answer depends on the true distance; or no timeline of that order lies inside the years 1 to 9999. A limit of this code is no evidence, so that order is unclear, not impossible.
- `impossible`: in each order the statements cannot all hold together. The result lists the conflict of each order.
- `not_checked`: the statements conflict without any journey. The conflict is given.

When the shortest travel time between the two places is 0, no journey is needed and none is added: only the other statements limit being at both. Overlapping events at one place are `possible`. Asking about one event twice is refused with `same_event`. A `travel` statement in `solve_timeline` keeps its meaning at any distance: the actor goes from the first event to the second, so the first ends before the second starts.

The result lists both directions, each with its verdict, its travel times, its conflict or its timeline, and a note when it has no timeline inside the calendar. At one place no journey is tried and `directions` is empty.

## Journeys and the model of the Earth

Travel times come from `geometry.feasible_travel`. The Earth is a sphere within half a percent, so a journey has a shortest and a longest travel time. Both are widened by one part in 10^14 and rounded outward to a microsecond, so rounding can only weaken a constraint. A conflict uses only the shortest time. A journey that fits the shortest time but not the longest is an open `travel` item: "unclear" is never a conflict. The item names one irreducible set of statements that cannot hold with the longest travel times; other sets may exist. If the longest travel times would push every timeline outside the years 1 to 9999, the item names every journey and a note says so. Near-identical places whose distance cannot be read are refused with `bad_travel`. The speed limit is the caller's assumption. A speed above 1000000 metres per second, or a journey of more than 1000000000 seconds, is refused.

There is no built-in rule that one actor cannot be in two places at once. That rule is an either-or (one event comes first, or the other does), and it does not fit difference constraints. The order must be stated, or `check_alibi` tries both orders for one pair.

## What it does not do

It does arithmetic on the statements it is given. It says nothing about who was where, and it never says that a person told the truth or not. It gives one timeline, not all of them. The conflict it names is irreducible, not the smallest, and not the only one. It gives exact windows, not probabilities. Leap seconds are not counted. The speed limit is the caller's assumption. Sources are not checked against the evidence ledger.

## Error codes

`no_events`, `too_many_events`, `bad_event`, `duplicate_id`, `bad_place`, `bad_statements`, `too_many_statements`, `bad_statement`, `bad_source`, `unknown_event`, `bad_time`, `mixed_timezones`, `bad_seconds`, `bad_bounds`, `bad_speed`, `bad_travel`, `out_of_range` and `same_event`. A refusal about one event or statement also gives its `index`; `bad_travel` gives a `detail`.

## Limits

At most 100 events and 400 statements; an empty list of statements is allowed. An id is 1 to 64 characters: an ASCII letter or digit first, then also `-` and `_`. A source is at most 500 characters and not blank. An actor is at most 100 characters and not blank, and is compared exactly. Time text is at most 32 characters. Seconds are at most 1000000000 seconds in size. At the limits one call takes a few seconds.
