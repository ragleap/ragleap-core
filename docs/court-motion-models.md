# AI court mathematics: motion, decay and epidemic models with stated ranges

Status: **library only, nothing calls it yet** (part of issue #1977, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/motion_models.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`. It reuses the solvers and helpers in `core/court/calculus.py` (see court-calculus.md) and does not copy them.

## What it is for

Physical and population estimates that come up in a case: how long a fall or a throw took and how fast it landed, how far a projectile went with and without air resistance, how long a substance has been decaying, and how an epidemic model behaves over a range of rates. Each result is a range with its formula or model, its inputs with their sources and its assumptions, worded "under these assumptions the calculation gives". Each stepped model reports its step size and an error estimate.

## What it does not do

It does not name a cause or a person; a qualified human expert signs anything that does (#1996). A time or speed estimate is always a range with its model, never a point. `decay_time` gives a model elapsed time, not a calibrated date: radiocarbon ages need a calibration curve, which this does not apply. `sir_epidemic` is a model sketch with large uncertainty and is not a claim about any real outbreak. It does not cover fragment paths, wind, spin, diffusion, or fire, spill and smoke spread yet. Heavier solvers come only after review.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Every input number comes in an interval `{low, high, source}`; the source is the caller's evidence locator or reference and is kept in the result.

`free_fall` and `projectile` take the launch velocity as a horizontal and a vertical component, so no angle, sine or cosine enters the calculation and the arithmetic stays exact. The apex height, the apex time and the square of the impact speed are exact fractions. Times, ranges and speeds are bounded with exact integer square roots and rounded outward to 6 decimal places, so the printed bounds contain the exact values. `decay_time` computes its logarithms with 60 digits, widens them and rounds outward to 6 decimal places.

`projectile_with_drag` and `sir_epidemic` step a differential equation with `calculus.solve_ode` (fixed-step `rk4`), one chunk at a time. Each chunk reports a Richardson error estimate; the result adds them up. The error estimate is the largest change in any state value (for drag, a position in m or a speed in m/s). It is an estimate, not a bound. These two give the smallest and largest result over the corners of the input intervals. The models are nonlinear, so the corners need not bound them: a value inside the intervals can give a result outside the corner range.

## Units

Speeds are `{low, high, unit, source}` in `m/s`, `km/h`, `mph` or `kn`. Heights are in `m`, `km`, `cm`, `mm`, `mi`, `yd`, `ft`, `in` or `nmi`. Both are converted with the exact factors in `core/court/forensics.py`, and the result echoes the inputs in m/s and m with the unit they came in. Half-lives and rates use `s`, `min`, `h`, `day` or `y`; the result comes back in the same unit and is not converted.

## Reference tables

The motion functions read standard gravity from `("standard-gravity", "1")`: `g_n` is exactly 9.80665 m/s^2 (NIST, 2022 CODATA). `decay_time` can read `("carbon-14-half-life", "1")`: 5700 y with a standard uncertainty of 30 y, from NNDC NuDat 3 (ENSDF evaluation by F. Ajzenberg-Selove, 1991), read on 2026-12-19. See court-reference-tables.md. An unknown table or version is refused; the latest table is never substituted. The result carries the table's name, version, source and source date.

## Functions

## free_fall

`free_fall(height, vertical, table, version)` gives the fall time and impact speed for an object that starts `height` above the ground with vertical speed `vertical`, upward positive (a drop is 0, a throw down is negative). t = (vy + sqrt(vy^2 + 2 g h)) / g and v = sqrt(vy^2 + 2 g h). The time grows with both vy and h, so the end points of the intervals give its bounds; a lower bound that rounds below 0 is shown as 0. The result also gives the exact apex height above the start and the exact time to the apex. If some start in the intervals never reaches the ground (for example a start at ground level moving down), the result is `never_lands`. It assumes no air resistance; a real fall from a height takes longer and lands slower.

## projectile

`projectile(horizontal, vertical, height, table, version)` gives the time of flight, horizontal range and impact speed for a launch with velocity components `horizontal` (at least 0) and `vertical` from `height` above the landing point. A negative height means the landing point is above the launch point, which needs a vertical speed high enough to reach it, or the result is `never_lands`. The impact speed is sqrt(vx^2 + vy^2 + 2 g h); when the vertical interval contains 0 its smallest square is 0, not a corner value. A negative horizontal speed gives `bad_direction`. It assumes flat ground, no air resistance, no wind and no spin.

## projectile_with_drag

`projectile_with_drag(horizontal, vertical, height, drag, model, chunks, steps, table, version)` steps x, y, vx and vy with drag per unit mass k v (`linear`, k in `1/s`) or k |v| v (`quadratic`, the default, k in `1/m`). `drag` is `{low, high, unit, source}`; the caller supplies k with its source, because no drag table is pinned. In `quadratic` drag |v| is a square root computed with 60 digits. Each corner is stepped in chunks of 1/`chunks` (20 unless given, at least 4) of its no-drag flight time, with `steps` RK4 steps per chunk (4 unless given), for at most 10 times `chunks` chunks; a corner still in the air then gives `not_landed`. The landing time is the root of a cubic Hermite curve through the chunk ends, found with `calculus.find_root`, then narrowed 4 times with `solve_ode`. The result gives the corner range of time, range and impact speed, the step size, the summed error estimate, the landing residual (the height the solver gives at the landing time) and a landing time error estimate (the residual plus the summed error estimate, divided by the vertical speed there). The reading sentence states that estimate, so a result for point inputs does not read as a point. The landing point must be at or below the launch point, or the result is `landing_above_launch`. If the landing falls in the first chunk of a launch from ground level, the result is `chunk_too_long`; use more chunks.

## decay_time

`decay_time(fraction, half_life)` solves N(t) = N0 * 2^(-t / T) for the elapsed time t = T * ln(1 / f) / ln 2. `fraction` is the remaining fraction f, `{low, high, source}` with 0 < f <= 1. `half_life` is either an interval `{low, high, unit, source}` supplied by the caller, or a table reference `{table, version, coverage}`: the table value plus or minus `coverage` (a whole number from 1 to 3) standard uncertainties. A standard uncertainty is not a hard bound, so the range is not either. The time grows with T and falls with f, so the end points give the bounds. A fraction of exactly 1 gives a lower bound of 0. It assumes first-order decay with a constant half-life and nothing added or removed except by decay.

## sir_epidemic

`sir_epidemic(beta, gamma, infected, window, chunks, steps)` steps the SIR model S' = -beta S I, I' = beta S I - gamma I with S, I and R as fractions of one closed, well-mixed population, R = 0 and S = 1 - I at the start. `beta` and `gamma` are `{low, high, per, source}` with the same `per`; `infected` is the starting infected fraction, 0 < I < 1; `window` is the time span to search, in the same unit. The peak is where S falls to gamma / beta. Each corner is stepped in `chunks` chunks (40 unless given, at least 2) of `steps` RK4 steps (4 unless given) until S drops below gamma / beta; the crossing is found on a Hermite cubic and narrowed 4 times with `solve_ode`. If beta S0 is at most gamma, I falls from the start and the peak is the start. If the peak comes after the window, the result is `peak_after_window`. The result gives the range of the basic reproduction number beta / gamma (exact), the corner range of the peak time and peak infected fraction, S at the peak, a peak time error estimate (the miss in S plus the summed error estimate, divided by S' there, also stated in the reading), and a closed-form check of the peak, 1 - (gamma / beta)(1 + ln(beta S0 / gamma)), from the conserved quantity I + S - (gamma / beta) ln S. The notes say it is a model sketch with large uncertainty and not a claim about any real outbreak.

## Limits

Input numbers of at most 5000 bits, as in court-calculus.md. At most 200 chunks, at most 50 RK4 steps per chunk, at most 3 standard uncertainties of coverage, and at most 100000 RK4 steps of planned work over all corners (`projectile_with_drag` plans for 10 times `chunks` chunks per corner); more gives `too_big`. States and slopes are limited to 10^60 by `solve_ode`.

## Error codes

`bad_interval`, `bad_bounds`, `bad_source` and `bounds_too_large` come from reading an interval (`core.court.intervals.combine_intervals`); `function_failed` comes from the calculus stepper when a state or slope grows past its limit (unstable stepping). Any other refusal from the stepper (an input too large or too precise to step) becomes `too_big`, and a crossing that cannot be bracketed becomes `not_converged`. The rest: `bad_unit`, `bad_direction`, `bad_reference_table`, `never_lands`, `bad_method`, `bad_drag`, `bad_steps`, `landing_above_launch`, `not_landed`, `chunk_too_long`, `not_converged`, `bad_fraction`, `bad_coverage`, `not_positive`, `bad_window`, `unit_mismatch`, `peak_after_window` and `too_big`.
