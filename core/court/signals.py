"""AI court checks for recordings: frame timing, sampling, time alignment and spectra (part of #1983, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Numbers are given as whole numbers, fractions or
decimals written as text; a float is refused because it is not exact. Every function returns a dict with "ok" and never raises; a refusal is
{"ok": False, "error": code}.

Frame timing, sampling checks and alignment are exact. A spectrum needs cosines, which are irrational in general: they are computed with 60
digits and every magnitude comes with a stated error bound. A result says what the calculation gives under the listed assumptions. It never
says why a recording looks the way it does, never says two recordings or two voices match, and never names a person.
This module does not identify speakers, match voices or match mains frequency (ENF) traces against a grid database.
"""
from fractions import Fraction
from math import gcd

from core.court import forensics, reference_tables, stats

MAX_FRAMES = 100_000
MAX_VALUE_BITS = 256
MAX_BITS = 4096
MAX_RATE = 10 ** 9
MAX_ROWS = 100
MAX_FREQUENCIES = 100
RATE_UNIT = "frames per second"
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


def _rows(rows):
    return rows[:MAX_ROWS], len(rows) > MAX_ROWS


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
    ints = [int(t * denominator) for t in ts]
    p, limit = int(period * denominator), int(tol * denominator)
    out_of_order, repeated, off_grid, missing = [], [], [], []
    missing_periods, worst_interval = 0, 0
    for i in range(1, len(ints)):
        g = ints[i] - ints[i - 1]
        row = {"frame": i, "interval": stats._num(Fraction(g, denominator))}
        if g < 0:
            out_of_order.append(row)
            continue
        k, left = _nearest(g, p)
        if abs(left) > limit:
            off_grid.append(dict(row, left_over=stats._num(Fraction(left, denominator))))
        elif k == 0:
            repeated.append(row)
        else:
            worst_interval = max(worst_interval, abs(left))
            if k > 1:
                missing_periods += k - 1
                missing.append(dict(row, missing_frame_periods=k - 1))
    worst_offset = max(abs(_nearest(t - ints[0], p)[1]) for t in ints)
    span = ts[-1] - ts[0]
    counts = {"out_of_order": len(out_of_order), "repeated": len(repeated), "off_grid": len(off_grid), "gaps": len(missing)}
    lists = {name: _rows(rows) for name, rows in
             (("out_of_order", out_of_order), ("repeated", repeated), ("off_grid", off_grid), ("gaps", missing))}
    return {"ok": True, "frames": len(ts), "intervals": len(ts) - 1, "nominal_rate": stats._num(rate), "frame_period": stats._num(period),
            "tolerance": stats._num(tol), "reference": reference, "counts": counts, "missing_frame_periods": missing_periods,
            **{name: rows for name, (rows, _) in lists.items()},
            "truncated": {name: cut for name, (_, cut) in lists.items()},
            "span": stats._num(span), "observed_rate": stats._num((len(ts) - 1) / span) if span > 0 else None,
            "largest_on_grid_error": stats._num(Fraction(worst_interval, denominator)),
            "largest_offset_from_first_frame_grid": stats._num(Fraction(worst_offset, denominator)),
            "reading": (f"Under these assumptions the calculation gives {missing_periods} missing frame periods, {len(repeated)} repeated "
                        f"timestamps, {len(out_of_order)} out-of-order timestamps and {len(off_grid)} off-grid intervals."),
            "assumptions": ["the recording was meant to have one constant frame rate, the stated one",
                            "the timestamps are presentation times in seconds, in the order the frames are shown",
                            "an interval is on the grid when it is within the tolerance of a whole number of frame periods"],
            "notes": [NOTE_NORMAL,
                      "observed_rate is the number of intervals over the span from the first to the last timestamp; it is exact.",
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
