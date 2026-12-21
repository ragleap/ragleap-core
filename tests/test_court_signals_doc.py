"""docs/court-signals.md says what core/court/signals.py does: functions, error codes, limits, defaults and what it does not do."""
import inspect
import pathlib
import re

from core.court import signals as S

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-signals.md").read_text()
SRC = inspect.getsource(S)
PUBLIC = sorted(n for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__)
CODES = ["bad_timestamps", "bad_rate", "bad_tolerance", "too_big", "bad_sample_rate", "bad_frequencies", "bad_a", "bad_b", "bad_max_lag",
         "bad_min_overlap", "no_overlap", "bad_samples"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["align", "frame_timing", "sampling_check", "spectrum"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_statuses_are_the_ones_in_the_code():
    for status in ("below_nyquist", "at_nyquist", "above_nyquist"):
        assert f"`{status}`" in DOC and f'"{status}"' in SRC, status


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (S.MAX_FRAMES, S.MAX_FREQUENCIES, S.MAX_ALIGN, S.MAX_WORK, S.MIN_SAMPLES, S.MAX_SAMPLES, S.MAX_RATE, S.MAX_VALUE_BITS, S.MAX_BITS,
            S.MAX_ROWS, S.MAX_RANKED, S.DEFAULT_MIN_OVERLAP, S.PRECISION, S.GUARD_DIGITS, S.PLACES, S.WORD_BITS) == (
        100000, 100, 20000, 2000000, 4, 1024, 10 ** 9, 256, 4096, 100, 5, 8, 60, 20, 12, 128)
    assert ("At most 100000 timestamps, 100 frequencies, 20000 samples in each sequence for `align`, and 4 to 1024 samples for `spectrum`. "
            "`align` and `spectrum` do at most 2000000 units of work, where a product of numbers up to 128 bits is one unit and each further "
            "128 bits adds one. Rates are at most 1000000000. Each value has at most 256 bits in its numerator and "
            "denominator, and the common denominator of a list at most 4096 bits. Lists of rows show at most 100 entries.") in DOC
    for text in ('("0" unless given', "(8 unless given)", "the top 5 lags", "computed with 60 digits", "20 guard digits", "10^-60",
                 "rounded to 12 decimal places", "the first 100", "more than 256 bits", "`accumulated_drift`", "no lag is preferred"):
        assert text in DOC, text


def test_the_reference_table_named_in_the_page_exists():
    assert '"video-frame-rates", "1"' in DOC and "`29.97` is exactly 30000/1001" in DOC
    assert S.frame_timing(["0", "1001/30000"], S.reference_tables.lookup("video-frame-rates", "1", "29.97"))["ok"]


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It does not identify speakers and does not match voices.", "It does not match mains frequency (ENF) traces against a grid database",
                 "Filters, spectrograms and speech timing are in `core/court/signal_filters.py` (court-signal-filters.md).", "It does not name a cause, a match or a person",
                 "a float is refused because it is not exact", "under these assumptions the calculation gives X"):
        assert text in DOC, text
    assert S.NOTE_WHY == "This says what the calculation gives under these assumptions. It does not say why, and it does not name a cause, a match or a person."
