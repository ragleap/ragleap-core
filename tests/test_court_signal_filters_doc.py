"""docs/court-signal-filters.md says what core/court/signal_filters.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import signal_filters as F

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-signal-filters.md").read_text()
SRC = inspect.getsource(F)
PUBLIC = sorted(n for n, f in inspect.getmembers(F, inspect.isfunction) if not n.startswith("_") and f.__module__ == F.__name__)
CODES = ["bad_samples", "bad_taps", "bad_width", "too_short", "too_big", "bad_sample_rate", "bad_window", "bad_hop", "bad_segments",
         "bad_order", "bad_units"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["fir_filter", "moving_average", "spectrogram", "speech_timing"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (F.MAX_FILTER_SAMPLES, F.MAX_TAPS, F.MAX_SPECTROGRAM_SAMPLES, F.MIN_SAMPLES, F.MAX_WINDOW, F.MAX_SPECTROGRAM_FRAMES, F.MAX_SEGMENTS,
            F.MAX_UNITS, F.MAX_SOURCE, F.MAX_WORK, F.MAX_ROWS, F.S.MAX_VALUE_BITS, F.S.MAX_BITS, F.S.PRECISION, F.PLACES) == (
        20000, 1024, 20000, 4, 1024, 1000, 10000, 10 ** 7, 500, 2000000, 100, 256, 4096, 60, 12)
    assert ("At most 20000 samples and 1024 taps for `fir_filter` and `moving_average`, 20000 samples and frames of 4 to 1024 samples for "
            "`spectrogram`, with at most 1000 frames, and 10000 segments for `speech_timing`. A unit count is at most 10000000 and its source "
            "at most 500 characters. Filters and spectrograms do at most 2000000 units of work, counted as in court-signals.md. Each value has "
            "at most 256 bits in its numerator and denominator, and the common denominator of a list at most 4096 bits. Lists of rows show at "
            "most 100 entries.") in DOC
    for text in ("cosines computed with 60 digits", "10^-60", "a decimal with 12 places", "the first 100", "more than 256 bits"):
        assert text in DOC, text


def test_the_published_example_in_the_page_is_what_the_code_gives():
    assert "NIST/SEMATECH e-Handbook, section 6.4.2.1" in DOC
    r = F.moving_average([9, 8, 9, 12, 9, 12, 11, 7, 13, 9, 11, 10], 3)
    shown = ", ".join(row["exact"] for row in r["output"][:-1]) + " and " + r["output"][-1]["exact"]
    assert shown in DOC


def test_the_names_in_the_page_are_the_names_in_the_code():
    for name in ("first_output_sample", "tap_sum", "symmetric", "delay_samples", "unused_samples", "error_bound", "peak_bins",
                 "unlabelled_time", "truncated", "per_minute_of_speech", "per_minute_overall"):
        assert f"`{name}`" in DOC and f'"{name}"' in SRC, name
    for kind in F.SEGMENT_KINDS + F.UNIT_KINDS:
        assert f'"{kind}"' in DOC, kind


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It does not identify speakers and does not match voices.", "It does not do mains frequency (ENF) timing yet",
                 "count syllables or words, judge emotion or say whether someone is telling the truth", "No norm is applied",
                 "It does not name a cause, a match or a person", "a float is refused because it is not exact",
                 "under these assumptions the calculation gives X"):
        assert text in DOC, text
    assert F.NOTE_WHY == "This says what the calculation gives under these assumptions. It does not say why, and it does not name a cause, a match or a person."
