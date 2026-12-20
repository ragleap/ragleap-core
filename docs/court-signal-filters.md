# AI court checks: filters and spectrograms

Status: **library only, nothing calls it yet** (part of issue #1983, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/signal_filters.py`, the second slice of #1983 after `core/court/signals.py` (court-signals.md). It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Checks on audio and video evidence that a person can repeat by hand (#1844, #1933). It filters a list of samples exactly and computes a bounded spectrogram. Each result is worded "under these assumptions the calculation gives X" and lists its assumptions and notes.

## What it does not do

It does not identify speakers and does not match voices. It does not build speech-rate and timing measures yet. It does not do mains frequency (ENF) timing yet: that needs reference data from the grid operator, which this module does not have. It does not say why a recording looks the way it does. It does not name a cause, a match or a person; a qualified human expert signs anything that does (#1996).

## Exact and approximate results

`fir_filter` and `moving_average` are exact: every number is a fraction, shown with an exact form and a decimal with 12 places. `spectrogram` runs the spectrum of court-signals.md over frames, so each magnitude is approximate (cosines computed with 60 digits) and each frame comes with an exact `error_bound`; frame times and bin frequencies are exact. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. A whole number or fraction with more than 256 bits in its numerator or denominator is refused.

## Functions

## fir_filter

`fir_filter(samples, taps)` applies a finite impulse response filter exactly. Output j is the sum of taps[k] * samples[j + M - 1 - k] for k from 0 to M - 1, where M is the number of taps (convolution order: the first tap meets the newest sample). Only full windows are used, so N samples give N - M + 1 outputs; output j belongs to sample j + M - 1 (`first_output_sample` is M - 1) and nothing is assumed about samples before the first or after the last. A single 1 with M - 1 zeros on each side gives back the taps in order: that is the impulse response. The result gives `tap_sum`, the gain at 0 Hz, and says whether the taps are `symmetric`; only then does it give `delay_samples`, (M - 1) / 2, the delay every frequency gets.

## moving_average

`moving_average(samples, width)` is the mean of each run of `width` neighbouring samples, exactly. It is `fir_filter` with `width` taps of 1 / width, with the same full-window rule: output j is the mean of samples j to j + width - 1. With the supplier data of the NIST/SEMATECH e-Handbook, section 6.4.2.1 (9, 8, 9, 12, 9, 12, 11, 7, 13, 9, 11, 10, width 3), it gives 26/3, 29/3, 10, 11, 32/3, 10, 31/3, 29/3, 11 and 10, which the handbook prints to 3 decimals.

## spectrogram

`spectrogram(samples, sample_rate, window, hop)` runs the spectrum of court-signals.md over frames. Frame f holds samples f * hop to f * hop + window - 1 and gets the discrete Fourier transform of those samples alone, with a rectangular window (no taper) and no scaling. `window` is the frame length in samples and `hop` is the step between frame starts, at most the window. Only full frames are used; `unused_samples` counts the samples after the last one. Frame f starts at f * hop / sample_rate seconds and bin k is centred at k * sample_rate / window; both are exact. Each frame has its own `error_bound` (2 times the sum of the absolute sample values of that frame times 10^-60) and its own `peak_bins`, with the tie rule of `spectrum`. A shorter window gives finer times and wider bins.

## Limits

At most 20000 samples and 1024 taps for `fir_filter` and `moving_average`, 20000 samples and frames of 4 to 1024 samples for `spectrogram`, with at most 1000 frames. Filters and spectrograms do at most 2000000 units of work, counted as in court-signals.md. Each value has at most 256 bits in its numerator and denominator, and the common denominator of a list at most 4096 bits. Lists of rows show at most 100 entries.

## Error codes

`bad_samples`, `bad_taps`, `bad_width`, `too_short`, `too_big`, `bad_sample_rate`, `bad_window` and `bad_hop`.
