# AI court checks: weight and balance, tolerance stacks, electrical loads and parameter rates

Status: **library only, nothing calls it yet** (part of issue #1985, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/engineering_checks.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Engineering cases often turn on simple arithmetic that someone did, or did not, do. Was the aircraft loaded inside its envelope? Do the parts fit in the worst case? Did the loads on a circuit add up to more than its fuse? Did a recorded parameter change faster than it can? This module redoes that arithmetic exactly from the numbers in the case file. It is the plain-code checker that comes first; a model, if one is ever used, comes second.

## Inputs and sources

- Every number is an exact whole number, fraction or decimal written as text, or a Python whole number. A float is refused because it is not exact. A `Fraction` object is refused too: write the fraction as text. A number with more than 256 bits in its numerator or denominator is refused.
- Every item carries `ref`: the evidence item that records it (`E1`, `E2`, ...), as the ledger writes it. Every item also has a `name`: an opaque case-local id such as `fuel` or `part-2` (letters, digits and `_ . : -`, up to 60 characters). Use an id, never a person's name.
- Every limit the caller supplies carries its `source`: the CG envelope, the supply voltage, the fuse or breaker rating and the largest rate of change. This module holds no reference table and knows no limit of its own.
- Unknown fields are refused, so a misspelled field cannot pass silently. A field that is present is checked even when it is `None`: `None` never means "absent".

## Exact and approximate

Weight and balance, the worst-case tolerance stack, the load currents and the rates of change are exact fractions. Each result gives the exact form and a 12-place decimal. The root sum of squares (RSS) of a tolerance stack is a square root, which is irrational in general. It comes as the exact sum of squares and a bracket of two 12-place decimals that contains the root, and the RSS range is widened outward to the top of the bracket.

## Under these assumptions

Every result lists its assumptions and gives a reading that starts "Under these assumptions the calculation gives". A result never says what caused an accident, a failure or a fire, and it never names a person. A qualified human expert signs anything that does (#1996).

## What it does not do

It does not repeat checks that already exist. Points against a polygon and the polygon check are `point_in_polygon` and `polygon_area` in `core/court/geometry.py` (see court-geometry.md). Sample timing, repeated and missing samples and sample-rate checks are `frame_timing` and `sampling_check` in `core/court/signals.py` (see court-signals.md). Implied speeds between position fixes are `check_track` in `core/court/tracks.py`. The worst-case tolerance stack is interval addition, the same as `combine_intervals` in `core/court/intervals.py`, and a test checks that both give the same bounds. It is not called directly because it adds two intervals at a time, returns text and caps each bound at 5000 bits; `combine_dimensioned_intervals` in `core/court/dimensions.py` converts length units, but a stack here refuses mixed units instead. So `parameter_jumps` checks only the rate of change of one recorded parameter between neighbouring samples: no module had that.

Not built yet (#1985): fatigue-life estimates from S-N data, hardness, composition and fracture data against reference tables, energy and performance bounds, comparing recorder timelines with other sources (#1990), load and stress arithmetic, fault-current arithmetic, and cyber log parsing, indicator matching and hash checks. Each needs its own reference tables or published cases first. Nothing here tests, probes or reaches any system (#1999).

## Functions

## weight_and_balance

`weight_and_balance(items, envelope)` adds up the items on board and finds the centre of gravity. An item has `name`, `weight`, `arm` and `ref`, all required. The arm is the distance from the datum; it may be negative (ahead of the datum). A weight may be negative for an item removed, but the total weight must be above zero.

The result gives each item's moment (weight times arm), the total weight, the total moment and the CG, which is the total moment over the total weight, exact. A CG read off a chart or rounded to two places can differ in the last digits.

`envelope` is a dictionary with `points`, `source`, `weight_unit` and `arm_unit`. `points` is the closed CG envelope as `[arm, weight]` corners, 3 to 100 of them. It must not cross or touch itself (`polygon_area` checks that). Every weight and arm is taken to be in the envelope's units, from the same datum. `position` is `inside`, `boundary` or `outside` for the point (CG, total weight). A point on the edge or a corner of the envelope counts as within it, so `within_envelope` is true for `inside` and `boundary`.

The test case is the FAA Aircraft Weight and Balance Handbook (FAA-H-8083-1B, 2016), Figures 5-1 and 5-3: six items, 3,027 lb, 131,806.2 lb-in, a CG of +43.54 in, inside the envelope. The handbook gives no lower weight for its envelope, so the test's floor is synthetic and says so.

## tolerance_stack

`tolerance_stack(dimensions)` adds up a linear chain of dimensions. A dimension has `name`, `nominal`, `plus`, `minus`, `unit` and `ref`, and may have `direction`. `plus` and `minus` are sizes at or above zero: the part lies from nominal minus `minus` to nominal plus `plus`. `direction` is the whole number 1 (adds to the stack) or -1 (takes away); it is 1 unless given. All dimensions must be in one unit.

- `nominal`: the stack of nominal sizes.
- `worst_case`: every dimension at its limits, exact. This is the limit of the stack.
- `rss`: each band centred on its middle (an uneven band is shifted), and the half widths added as a root sum of squares. It gives `centre`, `sum_of_squares`, `half_width_bracket` (two decimals that contain the root), `half_width_exact` (true when the root is exactly a 12-place decimal, as for 3 and 4 giving 5), and the range `low_at_least` and `high_at_most`, rounded outward.

The RSS range is an estimate, not a limit. It assumes the dimensions vary independently, each is centred on the middle of its band, and each is spread roughly like a normal distribution with its tolerance the same number of standard deviations for every dimension.

## electrical_load

`electrical_load(loads, supply_voltage, fuse_rating)` adds up the current on one circuit. A load has `name`, `watts` and `ref`, and may have `count` (a whole number from 1 to 10000, 1 unless given). `supply_voltage` is `{"volts": number, "source": text}` and `fuse_rating` is `{"amps": number, "source": text}`, both above zero.

Each load draws count times watts over volts, exact. The result gives each current, `total_watts`, `total_amps`, `margin_amps` (the rating minus the total), `share_of_rating` and `status`: `below_rating`, `at_rating` or `above_rating`.

It assumes every load is resistive (power factor 1), steady (no start-up or inrush current), on at once at its stated power, and on the protected circuit, and that the stated voltage is the voltage at the loads. No derating rule is applied. A fuse or breaker does not open at its rating at once; its time-current curve is not modelled. The check compares currents with a rating. It does not say whether a fuse opened, whether a wire overheated or what started a fire.

## parameter_jumps

`parameter_jumps(samples, max_rate)` looks for neighbouring samples of one recorded parameter (an altitude, a pressure, a temperature) that change faster than a stated largest rate. A sample has `t` (seconds), `value` and `ref`, all required, in time order; each time must be later than the one before, or the call is refused with `time_not_increasing`. `max_rate` is `{"per_second": number, "unit": text, "source": text}`: `per_second` is the largest rate in the value's unit per second, above zero, and `unit` names the value's unit.

For each pair the rate is the change in value over the change in time, exact. A pair is listed in `jumps` when the size of its rate is larger than the stated rate; equal is not a jump. Each row gives both samples' positions and refs, the seconds, the change and the rate. The result also gives `count`, `largest_rate_per_second` and `largest_at`. The rate between two samples is the straight line between them; the true rate in between can be larger.

A rate above the stated largest is a signal and not a conclusion: a sensor fault, a dropout, a recorder sync slip, a unit change or a real event can each give it. Sample timing is `frame_timing`; comparing a recorder timeline with other sources is not built (#1990).

## Limits

At most 500 items, 200 dimensions, 200 loads and 5000 samples per list (2 samples at least), at most 100 jump rows (then `truncated` is true), and envelopes of 3 to 100 corners with coordinates of at most 10^12. Numbers with more than 256 bits are refused, and a list whose common denominator has more than 20000 bits is refused with `too_big`, so every exact sum stays cheap. Names hold at most 60 characters, units 20 and sources 500.

## Error codes

- `bad_entries`: not a list, empty (or one sample only), or longer than the limit.
- `bad_entry`: an entry is not a dictionary.
- `unknown_field`: an entry has a field this function does not know, or a field name that is not text.
- `missing_field`: an entry lacks a required field.
- `bad_name`: not an opaque id of 1 to 60 letters, digits and `_ . : -`.
- `bad_ref`: not an evidence ref such as `E12`.
- `bad_weight`, `bad_arm`, `bad_nominal`: not an exact number.
- `bad_plus`, `bad_minus`, `bad_watts`: not an exact number at or above zero.
- `bad_direction`: not the whole number 1 or -1.
- `bad_count`: not a whole number from 1 to 10000.
- `bad_unit`: not printable text of 1 to 20 characters.
- `mixed_units`: dimensions in more than one unit.
- `bad_envelope`: not a dictionary with exactly `points`, `source`, `weight_unit` and `arm_unit`, or not 3 to 100 corners.
- `bad_point`: a corner is not a pair of exact numbers of at most 10^12.
- `envelope_not_simple`: the envelope crosses or touches itself, or repeats a corner.
- `bad_source`: the envelope source is not printable text of 1 to 500 characters.
- `bad_total_weight`: the total weight is not above zero.
- `bad_voltage`: not `{"volts": number, "source": text}` with a number above zero.
- `bad_rating`: not `{"amps": number, "source": text}` with a number above zero.
- `bad_time`, `bad_value`: a sample's time or value is not an exact number.
- `time_not_increasing`: a sample's time is not later than the one before.
- `bad_max_rate`: not `{"per_second": number, "unit": text, "source": text}` with a number above zero.
- `too_big`: the common denominator is too long.
