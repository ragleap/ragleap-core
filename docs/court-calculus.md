# AI court mathematics: calculus solvers with stated ranges

Status: **library only, nothing calls it yet** (part of issue #1977, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/calculus.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Small numeric questions that come up in a case: an integral, the root of an equation, a differential equation stepped forward in time, and how much an answer moves when an input is off by a few percent. Two worked models show the pattern for physical estimates: a speed range from skid marks and an elapsed-time range from Newton cooling. Each solver reports its step size and an error estimate. Each model returns a range with its formula, its inputs with their sources and its assumptions, worded "under these assumptions the calculation gives".

## What it does not do

It does not name a cause, a person or a match; a qualified human expert signs anything that does (#1996). A speed or time estimate is always a range with its model, never a point. `cooling_time` is not a time of death: Newton cooling is a rough model with large uncertainty, and the range is only as good as the k interval the caller gives. No friction table is pinned: no published friction table was verified for this slice, so the caller supplies the friction interval with its source. Drag, decay and an SIR epidemic sketch are in court-motion-models.md; fragment paths, diffusion and spread models are not built yet. Heavier solvers come only after review.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Bisection brackets are exact fractions, and a function value of exactly 0 is reported as an exact root. Integrals and differential equations are approximations: function values, states and the RK4 stage values are rounded to 40 decimal places, and each result carries an error estimate. The error estimate compares two approximations; it is an estimate, not a bound.

The two models give ranges whose printed bounds contain the exact values. Square roots are bounded with exact integer square roots and rounded outward to 6 decimal places. Logarithms are computed with 60 digits, widened and rounded outward to 6 decimal places.

## Functions passed by the caller

`integrate`, `find_root`, `solve_ode` and `sensitivity` take a Python callable. It receives exact fractions and must return a whole number, a `Fraction`, a finite `Decimal` or a number written as text. A callable that raises, or returns a float, a bool, None or anything else, gives `function_failed` with a `reason`: `raised`, `not_an_exact_number`, `too_large` (above 10^60), `too_small` (a nonzero `Decimal` below 10^-1000), `too_precise` (a fraction of more than 5000 bits) or `wrong_shape` (a system that returns the wrong number of values). A value that is not callable gives `bad_function`.

## Reference table

`skid_speed` reads standard gravity from `("standard-gravity", "1")` through `core.court.reference_tables.lookup` (see court-reference-tables.md): `g_n` is exactly 9.80665 m/s^2, as listed by NIST in the 2022 CODATA recommended values. An unknown table or version is refused; the latest table is never substituted. The result carries the table's name, version, source and source date.

## Functions

## integrate

`integrate(func, a, b, method, tolerance, intervals)` integrates `func` from `a` to `b`, with `a` below `b`. `adaptive_simpson` (the default) splits the range until each piece meets its share of `tolerance` (1/1000000000 unless given) and adds up the local estimates; a piece split 40 times without meeting it gives `not_converged`. `simpson` uses `intervals` equal pieces (64 unless given, a number divisible by 4) and estimates the error from a second sum with half as many pieces. The result gives the value, the error estimate, the number of function evaluations, the number of pieces and the smallest and largest step.

## find_root

`find_root(func, low, high, tolerance)` bisects the bracket until it is at most `tolerance` wide. `func` must change sign between `low` and `high`, or the result is `no_sign_change`. The result gives the exact bracket, its width, the number of iterations and whether an exact root was hit. A sign change holds a root only if `func` is continuous there; a jump such as 1/x across 0 also changes sign. A bracket that would need more than 200 halvings gives `too_big`.

## solve_ode

`solve_ode(func, t0, y0, t1, method, steps, tolerance)` steps y' = func(t, y) from `t0` to `t1` with y(t0) = `y0`. `y0` is a number, or a list of up to 10 numbers for a system, in which case `func` gets a list and returns a list of the same length. `rk4` takes `steps` equal steps (100 unless given) of classical fourth-order Runge-Kutta, and estimates the error as 16/15 of the difference from a second run with half the step (Richardson). `rk4_doubling` starts with `steps` steps and takes each step once whole and once as two halves; it halves the step when the local estimate is above its share of `tolerance` and doubles it when far below. The result gives the value at `t1`, the error estimate, the number of accepted and rejected steps and the smallest and largest step.

## sensitivity

`sensitivity(func, inputs, percent)` calls `func(**inputs)`, then moves each input alone down and up by `percent` (5 unless given, at most 100) and reports each output, its change and its change in percent. `output_low` and `output_high` are the smallest and largest outputs seen. Only the two end points of each input are tried, one input at a time: if `func` is not monotonic, or the inputs move together, the output can leave this range.

## skid_speed

`skid_speed(friction, distance, table, version)` gives the speed range at the start of skid marks, v = sqrt(2 * mu * g * d). `friction` is an interval `{low, high, source}` of the friction coefficient mu, supplied by the caller. `distance` is an interval `{low, high, unit, source}` in `m`, `km`, `cm`, `mm`, `mi`, `yd`, `ft`, `in` or `nmi`, converted with the exact factors in `core/court/dimensions.py`. Both intervals are checked and multiplied with `core.court.intervals.combine_intervals`. The result gives the range in m/s and km/h, the range of v^2, the formula, the inputs with their sources and the gravity table. It assumes a level road, a slide over the whole length of the marks at constant deceleration, a stop at the end of the marks and standard gravity (local gravity differs by up to about 0.3 percent). If the vehicle hit something at the end of the marks, the speed at the start was higher than this range.

## cooling_time

`cooling_time(rate, start, measured, ambient)` solves Newton cooling, T(t) = Ta + (T0 - Ta) * exp(-k t), for the elapsed time t = ln((T0 - Ta) / (T - Ta)) / k over intervals. `rate` is `{low, high, per, source}` with `per` one of `s`, `min`, `h` or `day`; the time comes back in that unit. The three temperatures are `{low, high, unit, source}` with the same unit, `C`, `F` or `K`. The start must be above the measured temperature and the measured above the ambient for every value in the intervals, or the result is `not_cooling`. The bounds use the end points that make the ratio smallest and largest, so the shared ambient temperature is not counted twice. The note in every result says the model has large uncertainty and is not a time of death.

## Limits

Input numbers of at most 5000 bits, function values and states of at most 10^60, at most 100000 function evaluations, at most 10000 steps (counting both `rk4` runs), at most 200 bisection halvings, at most 40 halvings in adaptive integration and step doubling, systems of at most 10 equations and at most 20 inputs to `sensitivity`.

## Error codes

`bad_function`, `bad_limits`, `bad_method`, `bad_tolerance`, `bad_intervals`, `bad_bracket`, `bad_times`, `bad_initial_value`, `bad_steps`, `bad_inputs`, `bad_percent`, `bad_interval`, `bad_bounds`, `bad_source`, `bounds_too_large`, `bad_unit`, `bad_reference_table`, `not_positive`, `not_cooling`, `unit_mismatch`, `no_sign_change`, `not_converged`, `too_big` and `function_failed`.
