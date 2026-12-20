"""Known-answer tests for core/court/signal_filters.py.

Published values: the single moving average example of the NIST/SEMATECH e-Handbook of Statistical Methods, section 6.4.2.1 (supplier
data 9, 8, 9, 12, 9, 12, 11, 7, 13, 9, 11, 10 with M = 3; the handbook prints the means to 3 decimals, 8.667 to 10.000, and leaves the
first two rows blank, as full windows do here). The impulse response of an FIR filter equals its taps by definition.
The sample sequences, sinusoids and speech segment lists built in these tests are synthetic.
"""
from fractions import Fraction

from core.court import signal_filters as F

NIST_SUPPLIERS = [9, 8, 9, 12, 9, 12, 11, 7, 13, 9, 11, 10]
NIST_MA3 = ["8.667", "9.667", "10.000", "11.000", "10.667", "10.000", "10.333", "9.667", "11.000", "10.000"]


def _exact(result):
    return [row["exact"] for row in result["output"]]


# ---------------------------------------------------------------- moving average

def test_nist_handbook_moving_average_of_3():
    r = F.moving_average(NIST_SUPPLIERS, 3)
    assert r["ok"] and r["outputs"] == 10 and r["first_output_sample"] == 2 and r["width"] == 3
    assert _exact(r) == ["26/3", "29/3", "10", "11", "32/3", "10", "31/3", "29/3", "11", "10"]
    assert [f"{Fraction(e):.3f}" for e in _exact(r)] == NIST_MA3
    assert r["tap_sum"]["exact"] == "1" and r["symmetric"] and r["delay_samples"]["exact"] == "1"
    assert r["reading"] == "Under these assumptions the calculation gives 10 moving average outputs from 12 samples, the first one at sample 2."


def test_moving_average_of_exact_fractions_and_width_1_synthetic():
    assert _exact(F.moving_average(["1/2", "1/3", "1/6"], 3)) == ["1/3"]
    assert _exact(F.moving_average(["0.1", "0.2"], 1)) == ["1/10", "1/5"]
    assert F.moving_average([1, 2, 3, 4], 2)["delay_samples"]["exact"] == "1/2"


def test_moving_average_refusals():
    assert F.moving_average([], 1)["error"] == "bad_samples"
    assert F.moving_average([1, 2.5], 1)["error"] == "bad_samples"
    assert F.moving_average([1, 2], 0)["error"] == "bad_width"
    assert F.moving_average([1, 2], "2")["error"] == "bad_width"
    assert F.moving_average([1, 2], True)["error"] == "bad_width"
    assert F.moving_average([1, 2], 3)["error"] == "too_short"
    assert F.moving_average([1] * F.MAX_FILTER_SAMPLES, F.MAX_TAPS)["error"] == "too_big"


# ---------------------------------------------------------------- FIR filter

def test_impulse_response_equals_the_taps():
    taps = ["1/8", "-3/4", "2", "0", "5/7"]
    impulse = [0] * 4 + [1] + [0] * 4
    r = F.fir_filter(impulse, taps)
    assert r["ok"] and _exact(r) == ["1/8", "-3/4", "2", "0", "5/7"] and r["outputs"] == 5
    assert r["symmetric"] is False and r["delay_samples"] is None and r["tap_sum"]["exact"] == "117/56"


def test_convolution_order_and_constant_gain_synthetic():
    assert _exact(F.fir_filter([1, 2, 3], [1, 10])) == ["12", "23"]          # taps[0] meets the newest sample: 1 * 2 + 10 * 1, 1 * 3 + 10 * 2
    r = F.fir_filter(["7"] * 6, ["1/4", "1/2", "1/4"])
    assert set(_exact(r)) == {"7"} and r["tap_sum"]["exact"] == "1"
    r = F.fir_filter([1, -1] * 4, ["1/2", "1/2"])                             # a two-tap average removes the Nyquist tone
    assert set(_exact(r)) == {"0"}


def test_fir_refusals_and_limits():
    assert F.fir_filter([1], [])["error"] == "bad_taps"
    assert F.fir_filter([1], [0.5])["error"] == "bad_taps"
    assert F.fir_filter([1], [1] * (F.MAX_TAPS + 1))["error"] == "bad_taps"
    assert F.fir_filter([1] * (F.MAX_FILTER_SAMPLES + 1), [1])["error"] == "bad_samples"
    assert F.fir_filter([1, 2], [1, 2, 3])["error"] == "too_short"
    assert F.fir_filter([f"1/{2 ** 250 + k}" for k in range(30)], [1])["error"] == "too_big"
    assert F.fir_filter([1] * F.MAX_FILTER_SAMPLES, [1] * 100)["ok"]
    assert F.fir_filter([str(2 ** 200)] * F.MAX_FILTER_SAMPLES, [1] * 100)["error"] == "too_big"   # big numbers cost more


# ---------------------------------------------------------------- spectrogram

def test_spectrogram_of_a_sampled_sine_peaks_in_bin_4_in_every_frame_synthetic():
    r = F.spectrogram(["0", "1", "0", "-1"] * 20, "16", 16, 5)             # 4 cycles per 16 samples; hop 5 is not a multiple of 4
    assert r["ok"] and r["frames"] == 13 and r["unused_samples"] == 4 and r["approximate"] is True
    assert all(row["peak_bins"] == [4] for row in r["rows"])
    assert all(row["magnitudes"] == ["0", "0", "0", "0", "8", "0", "0", "0", "0"] for row in r["rows"])   # A * N / 2 = 8
    assert [row["start_time"]["exact"] for row in r["rows"][:3]] == ["0", "5/16", "5/8"]
    assert r["bin_frequencies"][4]["exact"] == "4" and r["bin_width"]["exact"] == "1" and r["frame_duration"]["exact"] == "1"
    assert r["hop_duration"]["exact"] == "5/16" and r["nyquist"]["exact"] == "8"


def test_spectrogram_follows_a_change_of_tone_synthetic():
    low = ["1", "1/2", "-1/2", "-1", "-1/2", "1/2"] * 2                       # period 6: bin 2 of 12
    high = ["0", "1", "0", "-1"] * 3                                         # period 4: bin 3 of 12
    r = F.spectrogram(low + high, "12", 12, 12)
    assert r["frames"] == 2 and [row["peak_bins"] for row in r["rows"]] == [[2], [3]]
    assert r["rows"][0]["magnitudes"][2] == "6" and r["rows"][1]["magnitudes"][3] == "6"
    assert r["reading"] == ("Under these assumptions the calculation gives 2 frames of 12 samples every 12 samples, with bins 1 Hz wide; "
                            "2 frames have a magnitude above 0 Hz larger than the error bound.")


def test_spectrogram_frame_bounds_and_silent_frames():
    r = F.spectrogram([0] * 8 + [1, 1, 0, 0, 0, 0, 0, 0], 8, 8, 8)
    assert r["rows"][0]["peak_bins"] == [] and r["rows"][0]["error_bound"]["exact"] == "0"
    assert r["rows"][1]["magnitudes"] == ["2", "1.847759065023", "1.414213562373", "0.76536686473", "0"]   # 2 |cos(pi k / 8)|
    assert r["largest_error_bound"]["scientific"] == "4.000E-60"


def test_spectrogram_refusals_and_limits():
    assert F.spectrogram([1, 2, 3], 8, 4, 1)["error"] == "bad_samples"
    assert F.spectrogram([1] * 8, "0", 4, 1)["error"] == "bad_sample_rate"
    assert F.spectrogram([1] * 8, 8, 3, 1)["error"] == "bad_window"
    assert F.spectrogram([1] * 8, 8, F.MAX_WINDOW + 1, 1)["error"] == "bad_window"
    assert F.spectrogram([1] * 8, 8, 4, 0)["error"] == "bad_hop"
    assert F.spectrogram([1] * 8, 8, 4, 5)["error"] == "bad_hop"
    assert F.spectrogram([1] * 8, 8, 16, 1)["error"] == "too_short"
    assert F.spectrogram([1] * 2000, 8, 4, 1)["error"] == "too_big"           # more than 1000 frames
    assert F.spectrogram([1] * 20000, 8, 1024, 1024)["error"] == "too_big"    # 19 frames of 1024 samples is too much work
    assert F.spectrogram([f"1/{2 ** 250 + k}" for k in range(30)], 8, 4, 4)["error"] == "too_big"
    assert F.spectrogram([str(k % 7) for k in range(6000)], 48000, 64, 64)["ok"]


# ---------------------------------------------------------------- fuzz: odd input never raises

BAD = [None, [], {}, set(), (), 1.5, float("nan"), float("inf"), True, False, "x", "", b"x", object(), 10 ** 400, 10 ** 5000, -(10 ** 5000),
       Fraction(10 ** 5000), Fraction(1, 10 ** 5000), [[1]], [[1, 2], [3]], [1.5, 2.5], ["1", 1.5], ["1", None], ["1", ["2"]],
       ["1", 10 ** 5000], ["1", {}], ["1", "x"], ["1", float("nan")], {"ok": True}, {1: [2]}, {1: 2, "a": 3, (1,): 4}, "1" * 5000, "1/0",
       "1e99999", [{"kind": "speech", "start": "0", "end": 10 ** 5000}], [{"kind": ["speech"], "start": "0", "end": "1"}],
       [{1: 2, "kind": "speech"}], [{"kind": "pause", "start": "1", "end": "1"}], [{"kind": "speech", "start": "-1", "end": "1"}],
       [{"kind": "speech", "start": 0.0, "end": "1"}], {"count": 10 ** 5000, "unit": "words", "source": "x"},
       {"count": 1, "unit": ["words"], "source": "x"}, {"count": 1, "unit": "words", "source": " "}, {"count": True, "unit": "words", "source": "x"}]
VALID = {
    F.moving_average: (NIST_SUPPLIERS, 3),
    F.fir_filter: ([0, 0, 1, 0, 0], ["1/4", "1/2", "1/4"]),
    F.spectrogram: (["0", "1", "0", "-1"] * 4, "16", 8, 4),
}


def test_every_public_function_is_in_the_fuzz_table():
    import inspect
    public = {f for n, f in inspect.getmembers(F, inspect.isfunction) if not n.startswith("_") and f.__module__ == F.__name__}
    assert public == set(VALID)


def test_valid_arguments_pass_so_the_fuzz_checks_one_argument_at_a_time():
    for function, args in VALID.items():
        assert function(*args)["ok"] is True, function.__name__


def test_every_argument_position_refuses_every_bad_value_without_raising():
    for function, args in VALID.items():
        for position in range(len(args)):
            for bad in BAD:
                call = list(args)
                call[position] = bad
                out = function(*call)
                assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (function.__name__, position, repr(bad)[:40])
        for bad in BAD:
            out = function(*[bad] * len(args))
            assert type(out) is dict and out["ok"] is False, (function.__name__, repr(bad)[:40])


def test_results_carry_assumptions_and_no_cause_or_match_words():
    for function, args in VALID.items():
        out = function(*args)
        assert out["assumptions"] and F.NOTE_WHY in out["notes"] and out["reading"].startswith("Under these assumptions the calculation gives")
        text = str(out).lower()
        for phrase in ("the cause was", "this is a match", "the speaker is", "is lying", "deceptive", "nervous"):
            assert phrase not in text, (function.__name__, phrase)
