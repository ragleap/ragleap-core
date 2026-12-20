# AI court checks: deadline and limitation date arithmetic

Status: **library only, nothing calls it yet** (part of issue #1988, humanities, law, history and language, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/deadlines.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Court and limitation deadlines: the last day to serve a document, the earliest day for a hearing, the working days between two dates, and whether a filing date falls before or after the last day of a limitation period. The legal rule always comes from the caller with its source, for example a court rule or a statute section written as text. The module does the date arithmetic under those stated rules, shows every step and echoes every convention it used. The answer reads "under these stated rules the calculation gives X".

## Not legal advice

This is date arithmetic under the rules the caller supplied. It is not legal advice; a lawyer decides. The module does not check that the source says what the rules say, that it is in force or that it applies to the case.

## What it does not do

It has no built-in rule, calendar or holiday list: every convention, weekend day and holiday is an input with its source. It does not count hours or the time of day a deadline ends (US FRCP Rule 6(a)(2) and 6(a)(4), for example), and it does not know when a court office is closed or cannot be reached unless the caller lists those days as holidays. It does not decide whether a period is short enough for weekends to be skipped (UK CPR rule 2.8(4) applies to periods of 5 days or less): the caller chooses the `count` convention.

Not built in this slice of #1988: statute and precedent citation checks (does the cited text exist, is it still in force, which court and year). They need a source database, which this code does not have.

## Dates and conventions

A date is a whole day in the proleptic Gregorian calendar, years 1 to 9999, written `"YYYY-MM-DD"` with ASCII digits. An impossible date such as `"2026-02-30"` is refused.

`rules` is a dictionary with exactly these fields. None has a default; a missing or unknown field is refused.

- `source`: the rule's source as text, 1 to 500 characters, for example `"US FRCP Rule 6(a)(1)"`. It is echoed, not checked.
- `direction`: `after` counts forward from the start date, `before` counts backward (a deadline measured before an event, such as a hearing).
- `start_day`: `excluded` (the day of the event does not count, day 1 is the next day) or `included` (the start date is day 1).
- `count`: `every_day` counts every calendar day; `working_days_only` counts only working days. `working_days_only` is allowed for days only.
- `result`: `end_of_period` returns the last day of the period; `day_beyond_period` returns the next day in the counting direction. Use `day_beyond_period` for a rule in clear days where the day of the closing event is not counted either, such as "at least 28 days after notice" in UK CPR rule 2.8: the hearing may be on the day after the 28 days.
- `month_end`: for months and years, what happens when the same day number does not exist in the target month (31 January plus 1 month). `last_day_of_month` gives the last day of that month (28 or 29 February); `first_day_of_next_month` gives the day after it (1 March). It is echoed for every unit but used only for months and years.
- `roll`: `none` keeps the day; `next_working_day` moves a day that is not a working day forward to the next working day; `previous_working_day` moves it back.
- `weekend`: a list of weekday names (`monday`, `tuesday`, `wednesday`, `thursday`, `friday`, `saturday` or `sunday`, no repeats), for example `["saturday", "sunday"]` or `["friday", "saturday"]`. All seven is refused, because no day would be a working day. An empty list means no weekend.
- `holidays`: a list of `{"date": ..., "source": ..., "name": ...}`, where `name` is optional. Only listed days are holidays. The same date may be listed twice (two sources); it counts once.

A working day is a day that is not a weekend day and not a listed holiday.

## add_period

`add_period(start, amount, unit, rules)` adds `amount` (a whole number from 1) `days`, `weeks`, `months` or `years` to `start`, or subtracts them when `direction` is `before`. The steps:

1. Days: with `start_day` `excluded`, day 1 is the day after the start date (before it, when counting backward); with `included`, day 1 is the start date. With `every_day` the last day of the period is day `amount`. With `working_days_only` only working days are counted and the last day of the period is the working day numbered `amount`.
2. Weeks: 7 days each, counted as days with `every_day`.
3. Months and years (12 months each): the same day number `amount` calendar months later (earlier, before), with `month_end` when that day does not exist. With `start_day` `included` the period ends one day earlier in the counting direction.
4. `result` and then `roll` are applied.

The result gives `period_end` (the last day of the period), `result`, `result_weekday`, `rolled_days` (how far the roll moved it), the `source`, the `conventions` echoed in full, the `steps` as sentences, a `summary` that starts "Under these stated rules the calculation gives", the `assumptions` and the `notes`. A result outside the years 1 to 9999 is refused with `out_of_range`.

Sources for the conventions and the published examples in the tests (each page fetched on 2026-12-20):

- US Federal Rules of Civil Procedure, Rule 6(a), read on the Cornell LII copy (https://www.law.cornell.edu/rules/frcp/rule_6). Rule 6(a)(1) says to exclude the day of the event that triggers the period, count every day, and include the last day, but if the last day is a Saturday, Sunday or legal holiday the period runs until the end of the next day that is not one. Rule 6(a)(5) says the next day is counted forward when the period is measured after an event and backward when measured before one. Rule 6(a)(6) lists the legal holidays, with state holidays counting only for periods measured after an event. In this module that is `start_day` `excluded`, `count` `every_day`, `result` `end_of_period`, `weekend` `["saturday", "sunday"]`, the holidays listed by the caller, and `roll` `next_working_day` after an event or `previous_working_day` before one. The Committee Notes on the 2009 amendment work the examples in the tests: 30 days after an event ending on Saturday 1 September 2007 run to Tuesday 4 September 2007 because Monday 3 September was Labor Day; 21 days before an event ending on Saturday 1 September give Friday 31 August; 14 days after an event ending on Monday 21 April 2008, a state holiday, give Tuesday 22 April; 14 days before an event ending on that day give Monday 21 April, because the state holiday does not count for a backward deadline; and the 14th day after a Monday is a Monday. The note does not give the event dates; the tests work them back from the end day.
- UK Civil Procedure Rules, rule 2.8 (https://www.justice.gov.uk/courts/procedure-rules/civil/rules/part02, page updated 1 October 2023). Days are clear days: the day on which the period begins is not counted, and neither is the day of an event that ends the period. Rule 2.8(4) says that for a period of 5 days or less a Saturday, Sunday, Bank Holiday, Christmas Day or Good Friday does not count. Rule 2.10 says a month in a judgment or order is a calendar month. The tests reproduce the rule's four examples: 3 days before a hearing on Friday 20 October gives Monday 16 October; at least 28 days after notice on 1 October gives 30 October; 14 days after service on 2 October gives 16 October; and 3 days before a hearing on Monday 20 October, skipping the weekend, gives Tuesday 14 October. The rule gives no year; the tests pick 2017 and 2025 so the weekdays match.

Neither source states a month-end convention, so this page attributes `month_end` to neither, and the month and year tests are synthetic.

## working_days_between

`working_days_between(a, b, holidays, weekend)` counts the working days from `a` to `b` (`a` not after `b`; otherwise `bad_range`), with the same `holidays` and `weekend` forms as in `rules`. It gives three counts in `working_days`, so the caller picks the one its rule uses: `both_ends_included`, `start_excluded` (`a` not counted) and `both_ends_excluded`. It also gives `calendar_days`, `weekend_days`, the listed holidays that fall on working days (`holidays_on_working_days`) and those that fall on weekend days and are not counted twice (`holidays_on_weekend_days`), the `steps` and a `summary`. The count uses whole weeks and a remainder, not a day loop, and the tests check it against a day loop.

## limitation_check

`limitation_check(event_date, filed_date, period, rules)` computes the last day of a limitation period with `add_period`, counted after `event_date`, and compares `filed_date` with it. `period` is a dictionary with exactly `amount` and `unit`; `rules` are the `add_period` rules, and `direction` `before` is refused. The result gives `last_day`, `filing_position` (`before`, `on` or `after` the last day), `margin_days` (the last day minus the filing date: positive before it, 0 on it, negative after it), the `steps`, and a `summary` of the form "Under these stated rules the computed last day is X and the filing date Y is before it by N days".

It never says a claim can or cannot go ahead. `not_modelled` lists what can change the answer and is not modelled: tolling or suspension, a discovery rule, minority, disability or incapacity, agreements between the parties, an acknowledgment or part payment that restarts the period, fraud, concealment or mistake, court orders and extensions, and the time of day of the filing. A filing date before the event date is computed like any other and noted.

## Limits

At most 36600 days, 5230 weeks, 1200 months or 100 years in a period, at most 1000 holidays, at most 36600 days from `a` to `b`, sources of at most 500 characters, holiday names of at most 200 characters, and dates in the years 1 to 9999.

## Error codes

`bad_date`, `bad_amount`, `bad_unit`, `too_big`, `bad_rules`, `bad_weekend`, `bad_holidays`, `bad_holiday`, `bad_range`, `bad_period` and `out_of_range`. `bad_date` gives the `field` (`start`, `a`, `b`, `event_date` or `filed_date`). `bad_rules` gives the `field` that is missing or wrong, or `unknown` for a field that is not one of the rules fields. `bad_holiday` gives the `index` of the entry and, when known, the `field`.
