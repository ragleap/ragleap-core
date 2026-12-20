# AI court checks: frame timing, sampling, alignment and spectra

Status: **library only, nothing calls it yet** (part of issue #1983, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/signals.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Checks on audio and video evidence that a person can repeat by hand (#1844, #1933). It checks a video's frame timestamps against a stated frame rate, says whether a sample rate can hold a stated frequency, finds the whole-sample lag that lines up two recordings, and computes a bounded spectrum. Each result is worded "under these assumptions the calculation gives X" and lists its assumptions and notes. It runs in the sandbox owned by the security reviewer (#1937) once something calls it.

## What it does not do

It does not identify speakers and does not match voices. Error rates for that are high and the risk to real people is serious; at most a later slice may give similarity signals with stated error rates and expert sign-off (#1996). It does not match mains frequency (ENF) traces against a grid database: that needs reference data from the grid operator, which this module does not have. Filters, spectrograms and speech timing are in `core/court/signal_filters.py` (court-signal-filters.md). It does not say why a recording looks the way it does. It does not name a cause, a match or a person; a qualified human expert signs anything that does (#1996).

## Exact and approximate results

`frame_timing`, `sampling_check` and `align` are exact: every number is a fraction, shown with an exact form and a decimal with 12 places. `spectrum` needs cosines and sines, which are irrational in general. They are computed with 60 digits (Taylor series with 20 guard digits, as in the Python decimal documentation), so each magnitude is approximate and comes with an exact `error_bound`. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. A whole number or fraction with more than 256 bits in its numerator or denominator is refused.

## Reference table

`frame_timing` takes the stated frame rate as a number or as the full result of `core.court.reference_tables.lookup("video-frame-rates", "1", key)` (see court-reference-tables.md). That table holds the eight exact rates of ITU-T H.262 Table 6-4, for example key `29.97` is exactly 30000/1001. A lookup result is checked again with `validate_replay_record`, so an edited record is refused, and the result carries the table's name, version, source, source date and key.

## Functions

## frame_timing

`frame_timing(timestamps, nominal_rate, tolerance)` checks frame timestamps in seconds, in the order given, against one constant stated frame rate. Each interval between neighbours is matched to the nearest whole number of frame periods. It is on the grid when what is left over is at most `tolerance` seconds ("0" unless given; it must be less than half a frame period). Zero periods is a repeated timestamp, one period is on time, and m periods (m at least 2) is m - 1 missing frame periods. A negative interval is out of order. Anything else is off the grid, with the exact amount left over. The result gives the counts, the rows for each kind (the first 100, with a `truncated` flag; the counts are always full), the total of missing frame periods, the exact observed rate (intervals over the span from first to last timestamp), the largest error of an on-grid interval and the `accumulated_drift`, the sum of what is left over on every on-grid interval. The drift keeps growing even when each interval is within the tolerance: 30000/1001 timestamps checked against 30 frames per second with a tolerance of 0.001 s drift by 1/100 s over 300 frames and by a whole frame period over 1001 frames.

Variable frame rate recordings, streams listed in decode order and timestamps rounded by a tool give uneven or out-of-order intervals in normal use. Set the tolerance to the rounding of the tool that printed the timestamps (for example 0.001 for milliseconds).

## sampling_check

`sampling_check(sample_rate, frequencies)` says, for each stated frequency, whether the sample rate can hold it. The Nyquist frequency is half the sample rate. Each frequency is `below_nyquist`, `at_nyquist` (not reliable: a sine there can sample as all zeros) or `above_nyquist`. It gives the exact alias frequency, where the content lands after sampling, folded into 0 to half the sample rate, and the margin below the Nyquist frequency. It assumes sampling from 0 Hz up; band-pass sampling is not considered. It says what a sample rate can hold, not what a recording holds.

## align

`align(a, b, max_lag, min_overlap)` finds the whole-sample lag that lines up two sequences. For each lag L from -max_lag to max_lag it adds up a[i] * b[i + L] over the samples that overlap, exactly. The largest sum wins and every lag with the same sum is listed in `best_lags`. When every lag tried has the same sum (silence, for example), the reading says no lag is preferred. A positive lag means the same content comes L samples later in b than in a; divide by the sample rate for seconds. Lags where fewer than `min_overlap` samples overlap (8 unless given) are skipped and counted. The result shows the best score, the runner-up score and the top 5 lags. The score is not normalised, so loud passages and a constant offset favour lags with a long overlap; subtract the mean first if that matters. Repeating content (a steady tone, mains hum, a beat) gives several lags with similar scores. Shifts between samples and clock drift are not estimated.

## spectrum

`spectrum(samples, sample_rate)` computes the discrete Fourier transform X_k = sum of x_n * exp(-2 pi i k n / N) directly, for bins 0 to N / 2, with a rectangular window and no scaling. Bin k is centred at k * sample_rate / N, and the bin width is sample_rate / N; both are exact, as is the bin 0 sum. Each magnitude is within `error_bound` (2 times the sum of the absolute sample values times 10^-60, given exactly and in scientific notation) of the exact value, then rounded to 12 decimal places. `peak_bins` lists the bins above 0 Hz with the largest magnitude; bins whose magnitudes differ by less than twice the bound are tied, and a signal with nothing above the bound has no peak. For a cosine of amplitude A with a whole number m of cycles in the N samples (0 < m < N / 2), |X_m| = A * N / 2. A bin centre is not the frequency of a tone: a tone between two centres spreads into its neighbours, so its frequency is known only to within the bin width, and only if it lies below the Nyquist frequency (see `sampling_check`).

## Limits

At most 100000 timestamps, 100 frequencies, 20000 samples in each sequence for `align`, and 4 to 1024 samples for `spectrum`. `align` and `spectrum` do at most 2000000 units of work, where a product of numbers up to 128 bits is one unit and each further 128 bits adds one. Rates are at most 1000000000. Each value has at most 256 bits in its numerator and denominator, and the common denominator of a list at most 4096 bits. Lists of rows show at most 100 entries.

## Error codes

`bad_timestamps`, `bad_rate`, `bad_tolerance`, `too_big`, `bad_sample_rate`, `bad_frequencies`, `bad_a`, `bad_b`, `bad_max_lag`, `bad_min_overlap`, `no_overlap` and `bad_samples`.
