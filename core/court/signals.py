"""AI court checks for recordings: frame timing, sampling, time alignment and spectra (part of #1983, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Numbers are given as whole numbers, fractions or
decimals written as text; a float is refused because it is not exact. Every function returns a dict with "ok" and never raises; a refusal is
{"ok": False, "error": code}.

Frame timing, sampling checks and alignment are exact. A spectrum needs cosines, which are irrational in general: they are computed with 60
digits and every magnitude comes with a stated error bound. A result says what the calculation gives under the listed assumptions. It never
says why a recording looks the way it does, never says two recordings or two voices match, and never names a person.
This module does not identify speakers, match voices or match mains frequency (ENF) traces against a grid database.
"""
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from math import gcd

from core.court import forensics, reference_tables, stats

MAX_FRAMES = 100_000
MAX_VALUE_BITS = 256
MAX_BITS = 4096
MAX_RATE = 10 ** 9
MAX_ROWS = 100
MAX_FREQUENCIES = 100
MAX_ALIGN = 20_000
MAX_WORK = 2_000_000
WORD_BITS = 128
MAX_RANKED = 5
DEFAULT_MIN_OVERLAP = 8
MIN_SAMPLES = 4
MAX_SAMPLES = 1024
PRECISION = stats.PRECISION
GUARD_DIGITS = 20
PLACES = 12
RATE_UNIT = "frames per second"
NOTE_BOUND = (f"Each magnitude is within error_bound of the exact value (2 times the sum of the absolute sample values times 10^-{PRECISION}), "
              f"then rounded to {PLACES} decimal places. Bins whose magnitudes differ by less than twice the bound are reported as tied.")
NOTE_LEAKAGE = ("The bin centre is not the frequency of a tone: a tone between two bin centres spreads into its neighbours (leakage). "
                "Its frequency is only known to within the bin width, and only if it lies below the Nyquist frequency.")
NOTE_NORMAL = ("Variable frame rate recordings, streams listed in decode order and timestamps rounded by a tool (for example to milliseconds) "
               "give uneven or out-of-order intervals in normal use. Set the tolerance to the rounding of the tool that printed them.")
NOTE_WHY = "This says what the calculation gives under these assumptions. It does not say why, and it does not name a cause, a match or a person."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _number(raw):
    """An exact number, or None. Big whole numbers and fractions are refused before they reach the parser, which turns them into text."""
    if isinstance(raw, bool) or not isinstance(raw, (str, int, Fraction)):
        return None
    if isinstance(raw, int) and raw.bit_length() > MAX_VALUE_BITS:
        return None
    if isinstance(raw, Fraction) and max(raw.numerator.bit_length(), raw.denominator.bit_length()) > MAX_VALUE_BITS:
        return None
    value = forensics.parse_number(raw)
    if value is None or max(value.numerator.bit_length(), value.denominator.bit_length()) > MAX_VALUE_BITS:
        return None
    return Fraction(value.numerator, value.denominator)


def _series(values, low, high):
    if not isinstance(values, (list, tuple)) or not low <= len(values) <= high:
        return None
    out = [_number(x) for x in values]
    return None if any(x is None for x in out) else out


def _positive(raw, high=MAX_RATE):
    value = _number(raw)
    return value if value is not None and 0 < value <= high else None


def _common_denominator(values):
    """The least common denominator, or None when it has more than MAX_BITS bits."""
    denominator = 1
    for v in values:
        denominator = denominator * v.denominator // gcd(denominator, v.denominator)
        if denominator.bit_length() > MAX_BITS:
            return None
    return denominator


# ---------------------------------------------------------------- frame timing

def _rate(raw):
    """The stated frame rate and its reference metadata: a number, or a lookup result from the video-frame-rates reference table."""
    if type(raw) is dict:
        record = reference_tables.validate_replay_record(raw)
        if not record["ok"] or record["unit"] != RATE_UNIT:
            return None, None
        value = _positive(record["exact"])
        return value, (dict(record["table"], key=record["key"]) if value is not None else None)
    return _positive(raw), None


def _nearest(g, period):
    """The whole number of periods nearest to g (halves round up) and what is left over; all arguments are integers."""
    k = (2 * g + period) // (2 * period)
    return k, g - k * period


def frame_timing(timestamps, nominal_rate, tolerance="0") -> dict:
    """Checks frame timestamps, in the order given, against a constant stated frame rate. Each interval between neighbours is matched to the
    nearest whole number of frame periods; it is on the grid when what is left over is at most `tolerance` seconds. Zero periods is a
    repeated timestamp, one is on time, m >= 2 is m - 1 missing frame periods. A negative interval is out of order."""
    ts = _series(timestamps, 2, MAX_FRAMES)
    if ts is None:
        return _fail("bad_timestamps")
    rate, reference = _rate(nominal_rate)
    if rate is None:
        return _fail("bad_rate")
    period = 1 / rate
    tol = _number(tolerance)
    if tol is None or tol < 0 or 2 * tol >= period:
        return _fail("bad_tolerance")
    denominator = _common_denominator(ts + [period, tol])
    if denominator is None:
        return _fail("too_big")
    ints = [t.numerator * (denominator // t.denominator) for t in ts]
    p, limit = int(period * denominator), int(tol * denominator)
    rows = {"out_of_order": [], "repeated": [], "off_grid": [], "gaps": []}
    counts = dict.fromkeys(rows, 0)

    def note(kind, i, g, left=None, periods=None):
        counts[kind] += 1
        if counts[kind] <= MAX_ROWS:                    # rows past the cap are counted, not built
            row = {"frame": i, "interval": stats._num(Fraction(g, denominator))}
            if left is not None:
                row["left_over"] = stats._num(Fraction(left, denominator))
            if periods is not None:
                row["missing_frame_periods"] = periods
            rows[kind].append(row)

    missing_periods, worst_interval, drift = 0, 0, 0
    for i in range(1, len(ints)):
        g = ints[i] - ints[i - 1]
        if g < 0:
            note("out_of_order", i, g)
            continue
        k, left = _nearest(g, p)
        if abs(left) > limit:
            note("off_grid", i, g, left=left)
        elif k == 0:
            note("repeated", i, g)
        else:
            worst_interval, drift = max(worst_interval, abs(left)), drift + left
            if k > 1:
                missing_periods += k - 1
                note("gaps", i, g, periods=k - 1)
    span = ts[-1] - ts[0]
    return {"ok": True, "frames": len(ts), "intervals": len(ts) - 1, "nominal_rate": stats._num(rate), "frame_period": stats._num(period),
            "tolerance": stats._num(tol), "reference": reference, "counts": counts, "missing_frame_periods": missing_periods, **rows,
            "truncated": {kind: counts[kind] > MAX_ROWS for kind in rows},
            "span": stats._num(span), "observed_rate": stats._num((len(ts) - 1) / span) if span > 0 else None,
            "largest_on_grid_error": stats._num(Fraction(worst_interval, denominator)),
            "accumulated_drift": stats._num(Fraction(drift, denominator)),
            "reading": (f"Under these assumptions the calculation gives {missing_periods} missing frame periods, {counts['repeated']} repeated "
                        f"timestamps, {counts['out_of_order']} out-of-order timestamps and {counts['off_grid']} off-grid intervals."),
            "assumptions": ["the recording was meant to have one constant frame rate, the stated one",
                            "the timestamps are presentation times in seconds, in the order the frames are shown",
                            "an interval is on the grid when it is within the tolerance of a whole number of frame periods"],
            "notes": [NOTE_NORMAL,
                      "observed_rate is the number of intervals over the span from the first to the last timestamp; it is exact.",
                      "accumulated_drift adds up what is left over on every on-grid interval: a steady drift from the stated rate grows here even when each interval is within the tolerance.",
                      NOTE_WHY]}


# ---------------------------------------------------------------- sampling

def _alias(f, rate):
    """Where a frequency lands after sampling at `rate`: folded into 0 to rate / 2."""
    m = f - rate * (f // rate)
    return min(m, rate - m)


def sampling_check(sample_rate, frequencies) -> dict:
    """For each stated frequency, whether a sample rate can hold it: below the Nyquist frequency (half the sample rate) it can; at exactly
    the Nyquist frequency it is not reliable (a sine there can sample as all zeros); above it, it folds onto the alias frequency given."""
    rate = _positive(sample_rate)
    if rate is None:
        return _fail("bad_sample_rate")
    freqs = _series(frequencies, 1, MAX_FREQUENCIES)
    if freqs is None or any(not 0 <= f <= MAX_RATE for f in freqs):
        return _fail("bad_frequencies")
    nyquist = rate / 2
    rows = []
    for f in freqs:
        status = "below_nyquist" if f < nyquist else "at_nyquist" if f == nyquist else "above_nyquist"
        rows.append({"frequency": stats._num(f), "status": status, "alias": stats._num(_alias(f, rate)),
                     "margin_below_nyquist": stats._num(nyquist - f)})
    held = sum(1 for r in rows if r["status"] == "below_nyquist")
    return {"ok": True, "sample_rate": stats._num(rate), "nyquist": stats._num(nyquist), "frequencies": rows,
            "all_below_nyquist": held == len(rows),
            "reading": (f"Under these assumptions the calculation gives {held} of {len(rows)} frequencies below the Nyquist frequency of "
                        f"{stats._num(nyquist)['decimal']} Hz."),
            "assumptions": ["the sample rate is the stated one and stays constant",
                            "the signal is sampled directly from 0 Hz up (band-pass sampling is not considered)",
                            "the frequencies and the sample rate are in the same unit, written here as Hz"],
            "notes": ["This says what a sample rate can hold, not what a recording holds. A filter before sampling usually removes content near and above the Nyquist frequency.",
                      "Content above the Nyquist frequency that was not filtered out shows up at its alias frequency and cannot be told apart from real content there.",
                      NOTE_WHY]}


# ---------------------------------------------------------------- time alignment

def _whole(raw, low, high):
    return raw if type(raw) is int and low <= raw <= high else None


def _cost(products, *sequences):
    """Products weighted by the size of the numbers: one unit per product for numbers up to WORD_BITS bits, one more per WORD_BITS bits."""
    return products * (1 + sum(max(abs(x) for x in seq).bit_length() for seq in sequences) // WORD_BITS)


def _scaled(values):
    denominator = _common_denominator(values)
    return (None, None) if denominator is None else ([v.numerator * (denominator // v.denominator) for v in values], denominator)


def _align_reading(tied, tried):
    if len(tied) == tried:
        return f"Under these assumptions the calculation gives the same sum of products at all {tried} lags tried, so no lag is preferred."
    more = f" ({len(tied)} lags tie)." if len(tied) > 1 else "."
    return f"Under these assumptions the calculation gives the largest sum of products at a lag of {tied[0]} samples" + more


def align(a, b, max_lag, min_overlap=DEFAULT_MIN_OVERLAP) -> dict:
    """The whole-sample lag that lines up two recordings best: for each lag L from -max_lag to max_lag, the sum of a[i] * b[i + L] over the
    samples that overlap. The largest sum wins; every lag with the same sum is reported. A positive lag means the same content comes L samples
    later in b than in a. Lags where fewer than `min_overlap` samples overlap are skipped."""
    xs = _series(a, 1, MAX_ALIGN)
    if xs is None:
        return _fail("bad_a")
    ys = _series(b, 1, MAX_ALIGN)
    if ys is None:
        return _fail("bad_b")
    lag_limit = _whole(max_lag, 0, MAX_ALIGN)
    if lag_limit is None:
        return _fail("bad_max_lag")
    need = _whole(min_overlap, 1, MAX_ALIGN)
    if need is None:
        return _fail("bad_min_overlap")
    work = (2 * lag_limit + 1) * min(len(xs), len(ys))
    if work > MAX_WORK:
        return _fail("too_big", work=work)
    ia, da = _scaled(xs)
    ib, db = _scaled(ys)
    if ia is None or ib is None:
        return _fail("too_big")
    if _cost(work, ia, ib) > MAX_WORK:
        return _fail("too_big", work=_cost(work, ia, ib))
    scores, skipped = {}, 0
    for lag in range(-lag_limit, lag_limit + 1):
        start, stop = max(0, -lag), min(len(ia), len(ib) - lag)
        if stop - start < need:
            skipped += 1
            continue
        scores[lag] = sum(ia[i] * ib[i + lag] for i in range(start, stop))
    if not scores:
        return _fail("no_overlap")
    order = sorted(scores, key=lambda lag: (-scores[lag], abs(lag), lag))
    best = scores[order[0]]
    tied = sorted(lag for lag in order if scores[lag] == best)
    others = [scores[lag] for lag in order if scores[lag] != best]
    scale = da * db

    def shown(score):
        return stats._num(Fraction(score, scale))

    ranking = [{"lag": lag, "overlap": min(len(ia), len(ib) - lag) - max(0, -lag), "score": shown(scores[lag])} for lag in order[:MAX_RANKED]]
    return {"ok": True, "best_lags": tied, "best_score": shown(best), "runner_up_score": shown(others[0]) if others else None,
            "lags_tried": len(scores), "lags_skipped": skipped, "ranking": ranking,
            "reading": _align_reading(tied, len(scores)),
            "assumptions": ["both sequences have the same, constant sample rate and no clock drift",
                            "one recording is the other shifted by a whole number of samples; shifts between samples are not estimated",
                            "the score is the plain sum of products over the overlap, not divided by anything"],
            "notes": ["A positive lag means the content comes later in b. Divide the lag by the sample rate for seconds.",
                      "Because the score is not normalised, loud passages and a constant offset favour lags with a long overlap. Subtract the mean first if that matters.",
                      "Repeating content (a steady tone, mains hum, music with a beat) gives several lags with similar scores: compare best_score with runner_up_score.",
                      NOTE_WHY]}


# ---------------------------------------------------------------- spectrum

def _pi():
    """Pi to the current precision (the recipe in the Python decimal documentation)."""
    with localcontext() as ctx:
        ctx.prec += 2
        lasts, t, s, n, na, d, da = 0, Decimal(3), 3, 1, 0, 0, 24
        while s != lasts:
            lasts = s
            n, na = n + na, na + 8
            d, da = d + da, da + 32
            t = (t * n) / d
            s += t
    return +s


def _cos_sin(x):
    """Cosine and sine of x by their Taylor series, to the current precision (the recipes in the Python decimal documentation)."""
    with localcontext() as ctx:
        ctx.prec += 2
        c, s, term, i = Decimal(1), x, x, 1
        last_c = last_s = None
        cterm = Decimal(1)
        while c != last_c or s != last_s:
            last_c, last_s = c, s
            cterm = -cterm * x * x / ((i + 1) * i)
            term = -term * x * x / ((i + 2) * (i + 1))
            c, s, i = c + cterm, s + term, i + 2
    return +c, +s


def _roots(n):
    """cos and sin of 2 pi m / n for m = 0 .. n - 1 as whole numbers scaled by 10 ** PRECISION. Each angle is folded into the first quarter
    turn, so quarter turns are exactly 0 and 1. Each value is within 10 ** -PRECISION of the true one (rounding to a whole number adds at most
    half of that; the series run with GUARD_DIGITS more digits)."""
    scale = 10 ** PRECISION
    with localcontext() as ctx:
        ctx.prec = PRECISION + GUARD_DIGITS
        quarter = _pi() / 2
        first = {}
        for r in range(n):
            if r:
                c, s = _cos_sin(quarter * r / n)
                first[r] = (int((c * scale).to_integral_value(ROUND_HALF_EVEN)), int((s * scale).to_integral_value(ROUND_HALF_EVEN)))
            else:
                first[r] = (scale, 0)
    cos, sin = [], []
    for m in range(n):
        q, r = divmod(4 * m, n)
        c, s = first[r]
        c, s = ((c, s), (-s, c), (-c, -s), (s, -c))[q]
        cos.append(c)
        sin.append(s)
    return cos, sin


def _scientific(value):
    if value == 0:
        return "0.000E+0"
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return format(Decimal(value.numerator) / Decimal(value.denominator), ".3E")


def _bound(values):
    """The error bound on each magnitude: 2 times the sum of the absolute values times 10 ** -PRECISION."""
    return 2 * sum(abs(x) for x in values) / 10 ** PRECISION


def _magnitudes(ints, denominator, cos, sin):
    """|X_k| for k = 0 .. N / 2 from samples scaled to whole numbers (ints / denominator) and the scaled roots of _roots(N)."""
    n = len(ints)
    scale = denominator * 10 ** PRECISION
    out = []
    with localcontext() as ctx:
        ctx.prec = PRECISION + GUARD_DIGITS
        for k in range(n // 2 + 1):
            re = sum(x * cos[k * i % n] for i, x in enumerate(ints))
            im = -sum(x * sin[k * i % n] for i, x in enumerate(ints))
            out.append(Fraction(Decimal(re * re + im * im).sqrt()) / scale)
    return out


def _peaks(magnitudes, bound):
    """Bins above 0 Hz within twice the bound of the largest magnitude, or none when nothing is larger than the bound."""
    top = max(magnitudes[1:])
    return [k for k in range(1, len(magnitudes)) if top > bound and magnitudes[k] >= top - 2 * bound]


def spectrum(samples, sample_rate) -> dict:
    """Discrete Fourier transform X_k = sum of x_n * exp(-2 pi i k n / N), computed directly for bins k = 0 .. N / 2, with no window (a
    rectangular one) and no scaling. Bin k is centred at k * sample_rate / N. The magnitudes are approximate, each within error_bound."""
    xs = _series(samples, MIN_SAMPLES, MAX_SAMPLES)
    if xs is None:
        return _fail("bad_samples")
    rate = _positive(sample_rate)
    if rate is None:
        return _fail("bad_sample_rate")
    ints, denominator = _scaled(xs)
    if ints is None:
        return _fail("too_big")
    n = len(ints)
    if _cost(n * (n // 2 + 1), ints) > MAX_WORK:
        return _fail("too_big", work=_cost(n * (n // 2 + 1), ints))
    cos, sin = _roots(n)
    bound = _bound(xs)
    magnitudes = _magnitudes(ints, denominator, cos, sin)
    width = rate / n
    rows = [{"bin": k, "frequency": stats._num(k * width), "magnitude": forensics.decimal_string(m, PLACES)} for k, m in enumerate(magnitudes)]
    peaks = _peaks(magnitudes, bound)
    if peaks:
        centres = ", ".join(stats._num(k * width)["decimal"] for k in peaks)
        reading = (f"Under these assumptions the calculation gives the largest magnitude above 0 Hz in bin {', '.join(map(str, peaks))}, "
                   f"centred at {centres} Hz, with bins {stats._num(width)['decimal']} Hz wide.")
    else:
        reading = "Under these assumptions the calculation gives no magnitude above 0 Hz larger than the error bound."
    return {"ok": True, "samples": n, "sample_rate": stats._num(rate), "bin_width": stats._num(width), "nyquist": stats._num(rate / 2),
            "bin_0_sum": stats._num(sum(xs)), "bins": rows, "peak_bins": peaks, "peak_frequencies": [stats._num(k * width) for k in peaks],
            "error_bound": {"exact": stats._num(bound)["exact"], "scientific": _scientific(bound)}, "approximate": True, "reading": reading,
            "assumptions": ["the samples are equally spaced at the stated sample rate",
                            "the N samples are one stretch of the signal; the transform treats them as if they repeated (rectangular window)",
                            "the signal holds nothing above the Nyquist frequency, or it was filtered out before sampling (see sampling_check)"],
            "notes": [NOTE_BOUND, NOTE_LEAKAGE,
                      "For a cosine of amplitude A that fits a whole number m of cycles into the N samples (0 < m < N / 2), |X_m| = A * N / 2.",
                      NOTE_WHY]}
