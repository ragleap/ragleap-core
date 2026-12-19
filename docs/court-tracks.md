# AI court checks: tracks, gaps and drift

Status: **library only, nothing calls it yet** (part of issue #1990, extends C12 in issue #1847, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/tracks.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Public tracking data (ship identification broadcasts, aircraft broadcasts, weather records) arrives as time-stamped positions. Three questions come up again and again. Does the track hang together: are the times in order, are there gaps, could the vessel cover each leg at its stated speed? What was possible in a gap: how far could it get, and is the next position within reach? Where could a drifting object be after some hours, given the current and the wind? This module answers each with arithmetic a reader can check, and lists the assumptions behind it.

## Fixes and inputs

A fix is a dictionary with exactly four keys: `ref`, `at`, `lat` and `lon`. `ref` is an evidence ledger id such as `E3` (see court-ledger.md); one ledger item may hold many fixes, so every finding gives the fix's input `index` next to its `ref`. `at` is an ISO 8601 time with a zone offset (`Z` or `+HH:MM`), for example `2024-03-01T10:00:00.5+02:00`; a time without an offset is refused. `lat` (-90 to 90) and `lon` (-180 to 180) are degrees. Numbers are whole numbers, fractions or decimals written as text; a float is refused because it is not exact.

A speed is an interval with exactly the keys `low`, `high` and `source`, in metres per second, for example a vessel's published design speed with the document it comes from. A single value has `low` equal to `high`. A drift velocity is a dictionary with exactly the keys `east` and `north`, each such an interval. The source is echoed in the result. The module does not check that the source says what the caller claims.

## Exact and approximate results

Durations, reach radii, drift velocities, the drift displacement box and its area are exact fractions, each shown with an exact form and a decimal with 12 places (a fraction with more than 12000 bits in its numerator or denominator is shown as `too large to show`). Distances, bearings, implied speeds and the positions of drift corners come from `core/court/geometry.py` (see court-geometry.md): the Earth is a sphere of radius 6371008.8 m, the series run with 70 digits and the results are approximate. The true surface distance can differ by up to half a percent, and every check allows for that: it says `unclear` when the answer depends on it.

## What it does not do

It does arithmetic on the positions, times and speeds it is given. An implied speed above the stated maximum, or two places at one time, is a signal and not a conclusion: a clock error, a position error, spoofed broadcasts or two vessels under one identity are all possible. This does not say which. It says nothing about who was where, and a qualified human expert signs anything that names a cause, a person or a match (#1996). The grade of a source belongs to its evidence item in the ledger (see court-hypotheses.md); this module neither reads nor sets it.

Not built yet (#1990): satellite and aerial imagery as evidence with its date and resolution, flight plan parsing, live feeds, weather record lookups and any reference table of vessel speeds or leeway rates. Nothing here identifies a person, from imagery or otherwise, and nothing ever will.

## Functions

## check_track

`check_track(fixes, max_speed_mps, max_gap_s)` reports facts about a track of 2 to 500 fixes. The input order is the thing under test, so the fixes are not sorted first: `out_of_order` lists every fix that is earlier than the fix before it in the input, with that previous fix. The legs then join fixes next to each other in time (equal times keep input order). Each leg has its duration in seconds (exact), its great-circle distance, its implied speed (distance over duration, approximate), `speed_range_mps` (the speed needed for the shortest and the longest possible distance) and a `speed_check`:

- `above_stated_maximum`: even the shortest possible distance needs more than the highest stated speed;
- `within_stated_maximum`: even the longest possible distance can be covered at the lowest stated speed;
- `unclear`: it depends on the speed interval or on the half percent model error;
- `same_time_same_place` and `same_time_different_place`: two fixes at the same instant, with no speed.

A leg strictly longer than `max_gap_s` seconds (above 0, at most 1000000000) is listed in `gaps` with its start and end fixes and its duration. `too_fast` lists the legs that are `above_stated_maximum` or `same_time_different_place`, `unclear` the unclear ones and `same_time` the legs of zero duration. The summary starts "Under these assumptions the calculation gives". The distance between two fixes is the great circle, the shortest route on the sphere. A real route is never shorter, so a real average speed is at least the implied speed.

## gap_reach

`gap_reach(fix_before, fix_after, max_speed_mps)` says what was possible in a gap. The reach is the stated speed times the gap, exact, as a range from the lowest to the highest speed. `verdict` is `outside_reach` (even the shortest possible distance is longer than the highest reach), `within_reach` (even the longest possible distance fits the lowest reach) or `unclear`, through `geometry.feasible_travel` at the highest and the lowest speed. `slack_m` is the reach minus the distance, from the lowest reach and the longest distance to the highest reach and the shortest distance, approximate. `possible_area` is where every position in the gap must lie: each place whose distance from the last fix plus its distance to the next fix is at most the highest reach. That is an ellipse with the two fixes as foci; `semi_major_m` is half the reach, exact, and `semi_minor_m_at_most` comes from plane geometry with the shortest possible distance, approximate. It is `None` when the next fix is outside reach. Land, traffic and currents are not considered. The second fix must be later than the first (`bad_order`).

## drift_box

`drift_box(start, hours, current, leeway)` bounds straight drift from a start fix over `hours` (above 0, at most 720). `current` and `leeway` are `{"east", "north"}` pairs of speed intervals in m/s, each component from -10 to 10, read with `intervals.combine_intervals`, which carries their sources. The leeway is given as a velocity: turning a wind speed into leeway needs a leeway rate for the object, which the caller supplies with its source. The drift velocity is the current plus the leeway, component by component. The displacement box is that velocity box times the time, in flat east and north metres, exact, with its area. The four corners come in the order `south_west`, `south_east`, `north_east`, `north_west`; each is placed with `geometry.destination` as one great-circle leg from the start of length sqrt(east^2 + north^2) on bearing atan2(east, north). `nearest_m` and `farthest_m` are the smallest and largest distances of the box from the start (the farthest is always a corner; the nearest is 0 when both intervals contain 0). A corner more than 500000 m from the start is refused, because a flat box means little at that size.

This is a bounding sketch. It assumes the current and the leeway are constant for the whole drift, each inside its stated interval. Real search planning (for example the US Coast Guard's SAROPS) uses stochastic drift models with many simulated drifters, leeway categories and currents and winds that change in time and place. The object can lie outside the box if the current or the wind changed, if the start is wrong, or if the leeway was not a constant velocity. `would_narrow` lists the data that would shrink the box: measured current and wind for the area and the hours, a later fix or sighting, the object's leeway category with its published rate, and a tighter start.

## Limits

At most 500 fixes in a track and at least 2. Speeds above 0 and at most 1000000 m/s. Gaps and legs of at most 1000000000 seconds. Drift of at most 720 hours, velocity components from -10 to 10 m/s, corners at most 500000 m from the start. Sources of at most 500 characters.

## Error codes

`bad_fixes`, `too_few_fixes`, `too_big`, `bad_fix`, `bad_ref`, `bad_time`, `bad_latitude`, `bad_longitude`, `bad_speed`, `bad_source`, `bad_gap`, `bad_order`, `bad_hours`, `bad_velocity` and `geometry_refused`. A refusal about one fix also gives the input index of that fix. `geometry_refused` means geometry.py refused a value this module had already checked; it carries the inner code as its detail and should not happen.
