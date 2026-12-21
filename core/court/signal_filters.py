"""AI court checks for recordings: exact filters, spectrograms and speech timing (part of #1983, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. It reuses the helpers of signals.py: numbers
are whole numbers, fractions or decimals written as text, a float is refused because it is not exact, every function returns a dict with
"ok" and never raises, and a refusal is {"ok": False, "error": code}.

Filters and speech timing are exact. A spectrogram is a run of the bounded spectrum of signals.py over frames: frame times and bin
frequencies are exact, and every magnitude comes with a stated error bound. Speech timing measures caller-supplied segments only. It does
not say who is speaking, how they feel or whether they are telling the truth. Mains frequency (ENF) timing is not built: it needs grid
reference data that this module does not have.
"""
from fractions import Fraction

from core.court import forensics, stats
from core.court import signals as S

MAX_FILTER_SAMPLES = 20_000
MAX_TAPS = 1024
MAX_SPECTROGRAM_SAMPLES = 20_000
MAX_SPECTROGRAM_FRAMES = 1000
MAX_SEGMENTS = 10_000
MAX_UNITS = 10 ** 7
MAX_SOURCE = 500
MAX_WORK = S.MAX_WORK
MAX_ROWS = S.MAX_ROWS
MIN_SAMPLES = S.MIN_SAMPLES
MAX_WINDOW = S.MAX_SAMPLES
PLACES = S.PLACES
NO_UNITS = "none"
UNIT_KINDS = ("syllables", "words")
SEGMENT_KINDS = ("speech", "pause")
NOTE_WHY = S.NOTE_WHY
NOTE_EDGES = ("Only full windows are used: the first output needs the first M input samples, so a filter with M taps gives N - M + 1 "
              "outputs and nothing is assumed about samples before the first or after the last.")
NOTE_SPEECH = ("This measures the segments it is given. It does not find speech, count syllables or words, say who is speaking, judge how "
               "they feel or say whether they are telling the truth. Rates differ widely with language, task and how pauses were marked; "
               "no norm is applied.")


# ---------------------------------------------------------------- filters

def _convolve(xs, hs):
    """y[j] = sum of h[k] * x[j + M - 1 - k] for k = 0 .. M - 1, for every j where all M samples exist, exactly. A refusal dict or a list."""
    if len(hs) > len(xs):
        return S._fail("too_short")
    xi, dx = S._scaled(xs)
    hi, dh = S._scaled(hs)
    if xi is None or hi is None:
        return S._fail("too_big")
    m, outputs = len(hi), len(xi) - len(hi) + 1
    work = S._cost(outputs * m, xi, hi)
    if work > MAX_WORK:
        return S._fail("too_big", work=work)
    scale = dx * dh
    return [Fraction(sum(hi[k] * xi[j + m - 1 - k] for k in range(m)), scale) for j in range(outputs)]


def _filter_result(xs, hs, ys, reading_name):
    m = len(hs)
    symmetric = all(hs[k] == hs[m - 1 - k] for k in range(m))
    gain = sum(hs)
    return {"ok": True, "samples": len(xs), "taps": m, "outputs": len(ys), "first_output_sample": m - 1,
            "output": [stats._num(y) for y in ys], "tap_sum": stats._num(gain), "symmetric": symmetric,
            "delay_samples": stats._num(Fraction(m - 1, 2)) if symmetric else None,
            "reading": (f"Under these assumptions the calculation gives {len(ys)} {reading_name} outputs from {len(xs)} samples, the first "
                        f"one at sample {m - 1}."),
            "assumptions": ["the samples are equally spaced and in time order",
                            "output j uses input samples j to j + M - 1 and belongs to sample j + M - 1, the newest one it uses",
                            "only full windows are used; nothing is assumed about samples outside the list"],
            "notes": [NOTE_EDGES,
                      "tap_sum is the gain at 0 Hz: a constant input c gives the constant output c times tap_sum.",
                      "Symmetric taps delay every frequency by the same (M - 1) / 2 samples (linear phase); delay_samples is given only then.",
                      NOTE_WHY]}


def fir_filter(samples, taps) -> dict:
    """Finite impulse response filter: y[j] = sum of taps[k] * samples[j + M - 1 - k] for k = 0 .. M - 1 (convolution order), exactly, over
    full windows only. Fed a single 1 with M - 1 zeros on each side, it gives back the taps in order (the impulse response)."""
    xs = S._series(samples, 1, MAX_FILTER_SAMPLES)
    if xs is None:
        return S._fail("bad_samples")
    hs = S._series(taps, 1, MAX_TAPS)
    if hs is None:
        return S._fail("bad_taps")
    ys = _convolve(xs, hs)
    return ys if type(ys) is dict else _filter_result(xs, hs, ys, "filter")


def moving_average(samples, width) -> dict:
    """The mean of each run of `width` neighbouring samples, exactly: the FIR filter with `width` taps of 1 / width, full windows only.
    Output j is the mean of samples j to j + width - 1."""
    xs = S._series(samples, 1, MAX_FILTER_SAMPLES)
    if xs is None:
        return S._fail("bad_samples")
    w = S._whole(width, 1, MAX_TAPS)
    if w is None:
        return S._fail("bad_width")
    hs = [Fraction(1, w)] * w
    ys = _convolve(xs, hs)
    return ys if type(ys) is dict else dict(_filter_result(xs, hs, ys, "moving average"), width=w)


# ---------------------------------------------------------------- spectrogram

def _frame_row(index, start, rate, magnitudes, bound, peaks):
    return {"frame": index, "start_sample": start, "start_time": stats._num(start / rate), "peak_bins": peaks,
            "magnitudes": [forensics.decimal_string(m, PLACES) for m in magnitudes],
            "error_bound": {"exact": stats._num(bound)["exact"], "scientific": S._scientific(bound)}}


def spectrogram(samples, sample_rate, window, hop) -> dict:
    """The spectrum of signals.py over frames: frame f holds samples f * hop to f * hop + window - 1 and gets the discrete Fourier transform
    of those samples alone, with a rectangular window and no scaling. Only full frames are used. Frame f starts at f * hop / sample_rate
    seconds and bin k is centred at k * sample_rate / window; both are exact. Each magnitude is within its frame's error_bound."""
    xs = S._series(samples, MIN_SAMPLES, MAX_SPECTROGRAM_SAMPLES)
    if xs is None:
        return S._fail("bad_samples")
    rate = S._positive(sample_rate)
    if rate is None:
        return S._fail("bad_sample_rate")
    n = S._whole(window, MIN_SAMPLES, MAX_WINDOW)
    if n is None:
        return S._fail("bad_window")
    step = S._whole(hop, 1, n)
    if step is None:
        return S._fail("bad_hop")
    if n > len(xs):
        return S._fail("too_short")
    frames = (len(xs) - n) // step + 1
    if frames > MAX_SPECTROGRAM_FRAMES:
        return S._fail("too_big", frames=frames)
    ints, denominator = S._scaled(xs)
    if ints is None:
        return S._fail("too_big")
    work = S._cost(frames * n * (n // 2 + 1), ints)
    if work > MAX_WORK:
        return S._fail("too_big", work=work)
    cos, sin = S._roots(n)
    rows, bounds = [], []
    for f in range(frames):
        start = f * step
        bound = S._bound(xs[start:start + n])
        magnitudes = S._magnitudes(ints[start:start + n], denominator, cos, sin)
        rows.append(_frame_row(f, start, rate, magnitudes, bound, S._peaks(magnitudes, bound)))
        bounds.append(bound)
    width = rate / n
    with_peak = sum(1 for r in rows if r["peak_bins"])
    largest = max(bounds)
    return {"ok": True, "samples": len(xs), "sample_rate": stats._num(rate), "window": n, "hop": step, "frames": frames,
            "frame_duration": stats._num(n / rate), "hop_duration": stats._num(step / rate),
            "unused_samples": len(xs) - ((frames - 1) * step + n), "bin_width": stats._num(width), "nyquist": stats._num(rate / 2),
            "bin_frequencies": [stats._num(k * width) for k in range(n // 2 + 1)], "rows": rows,
            "largest_error_bound": {"exact": stats._num(largest)["exact"], "scientific": S._scientific(largest)}, "approximate": True,
            "reading": (f"Under these assumptions the calculation gives {frames} frames of {n} samples every {step} samples, with bins "
                        f"{stats._num(width)['decimal']} Hz wide; {with_peak} frames have a magnitude above 0 Hz larger than the error bound."),
            "assumptions": ["the samples are equally spaced at the stated sample rate",
                            "each frame is one stretch of the signal, treated as if it repeated (rectangular window, no taper)",
                            "the signal holds nothing above the Nyquist frequency, or it was filtered out before sampling (see sampling_check)"],
            "notes": [S.NOTE_BOUND, S.NOTE_LEAKAGE,
                      "Samples after the last full frame are not used; unused_samples counts them.",
                      "A shorter window gives finer times and wider bins; a longer one gives narrower bins and coarser times.",
                      NOTE_WHY]}


# ---------------------------------------------------------------- speech timing

def _segments(raw):
    """(kind, start, end) triples, or a refusal dict."""
    if not isinstance(raw, (list, tuple)) or not 1 <= len(raw) <= MAX_SEGMENTS:
        return S._fail("bad_segments")
    out = []
    for i, seg in enumerate(raw):
        if type(seg) is not dict:
            return S._fail("bad_segments", segment=i)
        kind = seg.get("kind")
        start, end = S._number(seg.get("start")), S._number(seg.get("end"))
        if type(kind) is not str or kind not in SEGMENT_KINDS or start is None or end is None or not 0 <= start < end:
            return S._fail("bad_segments", segment=i)
        if out and start < out[-1][2]:
            return S._fail("bad_order", segment=i)
        out.append((kind, start, end))
    if S._common_denominator([t for _, a, b in out for t in (a, b)]) is None:
        return S._fail("too_big")
    return out


def _units(raw):
    """(count, unit, source), None when not supplied, or False when malformed."""
    if type(raw) is str and raw == NO_UNITS:
        return None
    if type(raw) is not dict:
        return False
    count, unit, source = raw.get("count"), raw.get("unit"), raw.get("source")
    if type(count) is not int or not 0 <= count <= MAX_UNITS or type(unit) is not str or unit not in UNIT_KINDS:
        return False
    if type(source) is not str or not source.strip() or len(source) > MAX_SOURCE:
        return False
    return count, unit, source.strip()


def _lengths(values):
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    return {"shortest": stats._num(ordered[0]), "longest": stats._num(ordered[-1]), "mean": stats._num(sum(ordered) / len(ordered)),
            "median": stats._num(median)}


def _rates(units, speaking, span):
    if units is None:
        return None
    count, unit, source = units
    return {"count": count, "unit": unit, "source": source,
            "per_minute_of_speech": stats._num(count * 60 / speaking) if speaking else None,
            "per_minute_overall": stats._num(count * 60 / span)}


def speech_timing(segments, units=NO_UNITS) -> dict:
    """Timing measures from caller-supplied segments, each {"kind": "speech" or "pause", "start": seconds, "end": seconds}, in time order
    and not overlapping. Time between segments that is in neither kind is reported as unlabelled. With `units` ({"count": whole number,
    "unit": "syllables" or "words", "source": who counted and how}) it also gives the count per minute of speech and per minute overall."""
    segs = _segments(segments)
    if type(segs) is dict:
        return segs
    units_in = _units(units)
    if units_in is False:
        return S._fail("bad_units")
    speech = [b - a for kind, a, b in segs if kind == "speech"]
    pauses = [(i, a, b - a) for i, (kind, a, b) in enumerate(segs) if kind == "pause"]
    span = segs[-1][2] - segs[0][1]
    speaking, pausing = sum(speech, Fraction(0)), sum((p[2] for p in pauses), Fraction(0))
    unlabelled = span - speaking - pausing
    rates = _rates(units_in, speaking, span)
    reading = (f"Under these assumptions the calculation gives {stats._num(speaking)['decimal']} s of speech in {len(speech)} segments and "
               f"{stats._num(pausing)['decimal']} s of pause in {len(pauses)} pauses, over a span of {stats._num(span)['decimal']} s.")
    if unlabelled:
        reading += f" {stats._num(unlabelled)['decimal']} s between segments is unlabelled, neither speech nor pause."
    if rates and rates["per_minute_of_speech"] is not None:
        reading += f" That is {rates['per_minute_of_speech']['decimal']} {rates['unit']} per minute of speech."
    return {"ok": True, "segments": len(segs), "speech_segments": len(speech), "pause_count": len(pauses),
            "span": stats._num(span), "speaking_time": stats._num(speaking), "pause_time": stats._num(pausing),
            "unlabelled_time": stats._num(unlabelled), "speaking_fraction": stats._num(speaking / span),
            "speech_lengths": _lengths(speech), "pause_lengths": _lengths([p[2] for p in pauses]),
            "pauses": [{"segment": i, "start": stats._num(a), "length": stats._num(d)} for i, a, d in pauses[:MAX_ROWS]],
            "truncated": len(pauses) > MAX_ROWS, "rates": rates, "reading": reading,
            "assumptions": ["the segment times are in seconds on one clock and were marked by the caller, whose method is theirs to state",
                            "segments are in time order and do not overlap; time between them is unlabelled, not pause",
                            "the span runs from the start of the first segment to the end of the last"],
            "notes": [NOTE_SPEECH,
                      "per_minute_of_speech divides the count by speaking time only (pauses left out); per_minute_overall divides it by the whole span.",
                      "The count and its source come from the caller; this function does not check them.",
                      NOTE_WHY]}
