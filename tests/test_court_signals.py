"""Known-answer tests for core/court/signals.py.

Published values: the exact frame rates of ITU-T H.262 Table 6-4 (30000/1001 for NTSC, through the video-frame-rates reference table), the
CD audio sample rate of 44100 Hz (IEC 60908) with its Nyquist frequency of 22050 Hz, the G.711 telephone sample rate of 8000 Hz with the
300 to 3400 Hz speech band, and the Barker code of length 13, whose autocorrelation has a peak of 13 and side lobes of 0 or 1.
The timestamp lists, sample sequences and recordings built in these tests are synthetic.
"""
from fractions import Fraction

from core.court import reference_tables
from core.court import signals as S

NTSC = reference_tables.lookup("video-frame-rates", "1", "29.97")


def _ntsc(frames):
    return [f"{1001 * i}/30000" for i in range(frames)]


# ---------------------------------------------------------------- frame timing

def test_ntsc_timestamps_are_on_the_grid_and_frame_30_lands_at_1001_over_1000():
    ts = _ntsc(301)
    assert Fraction(ts[30]) == Fraction(1001, 1000)
    r = S.frame_timing(ts, NTSC)
    assert r["ok"] and r["frames"] == 301 and r["missing_frame_periods"] == 0
    assert r["counts"] == {"out_of_order": 0, "repeated": 0, "off_grid": 0, "gaps": 0}
    assert r["observed_rate"]["exact"] == "30000/1001" and r["frame_period"]["exact"] == "1001/30000"
    assert r["reference"]["name"] == "video-frame-rates" and r["reference"]["key"] == "29.97"
    assert r["largest_on_grid_error"]["exact"] == "0" and r["reading"].startswith("Under these assumptions")


def test_ntsc_timestamps_checked_against_30_fps_drift_off_the_grid():
    r = S.frame_timing(_ntsc(301), "30", tolerance="1/1000")
    assert r["ok"] and r["observed_rate"]["exact"] == "30000/1001"
    assert r["counts"]["off_grid"] == 0                          # each interval is only 1/30000 s long
    assert r["accumulated_drift"]["exact"] == "1/100"            # 300 frames later the drift is 300/30000 s


def test_drift_keeps_growing_past_half_a_frame():
    r = S.frame_timing(_ntsc(1002), "30", tolerance="1/1000")
    assert r["counts"]["off_grid"] == 0 and r["accumulated_drift"]["exact"] == "1001/30000"   # a whole 30000/1001 frame period


def test_dropped_repeated_and_out_of_order_frames_synthetic():
    ts = _ntsc(10)
    ts = ts[:3] + ts[5:]                                         # frames 3 and 4 dropped
    ts = ts[:6] + [ts[5]] + ts[6:]                               # one timestamp repeated
    ts.append("0")                                               # one timestamp out of order
    r = S.frame_timing(ts, "30000/1001")
    assert r["ok"] and r["missing_frame_periods"] == 2
    assert r["gaps"] == [{"frame": 3, "interval": {"exact": "1001/10000", "decimal": "0.1001"}, "missing_frame_periods": 2}]
    assert [row["frame"] for row in r["repeated"]] == [6]
    assert [row["frame"] for row in r["out_of_order"]] == [len(ts) - 1]


def test_millisecond_timestamps_need_a_tolerance():
    ts = ["0", "0.033", "0.067", "0.1", "0.133", "0.167", "0.2"]     # 30 fps rounded to milliseconds (synthetic)
    strict = S.frame_timing(ts, "30")
    assert strict["counts"]["off_grid"] == 6
    assert strict["off_grid"][0]["left_over"]["exact"] == "-1/3000"
    loose = S.frame_timing(ts, "30", tolerance="0.001")
    assert loose["counts"]["off_grid"] == 0 and loose["largest_on_grid_error"]["exact"] == "1/1500"


def test_frame_timing_refusals():
    assert S.frame_timing(["0"], "30")["error"] == "bad_timestamps"
    assert S.frame_timing([0.0, 1], "30")["error"] == "bad_timestamps"
    assert S.frame_timing(["0", "1"], "0")["error"] == "bad_rate"
    assert S.frame_timing(["0", "1"], 30.0)["error"] == "bad_rate"
    assert S.frame_timing(["0", "1"], dict(NTSC, exact="30"))["error"] == "bad_rate"     # an edited reference record
    assert S.frame_timing(["0", "1"], "30", "1/60")["error"] == "bad_tolerance"          # half a period is ambiguous
    assert S.frame_timing(["0", "1"], "30", "-1")["error"] == "bad_tolerance"
    many_denominators = [f"1/{2 ** 250 + k}" for k in range(30)]        # each is allowed, their common denominator is not
    assert S.frame_timing(many_denominators, "30")["error"] == "too_big"


def test_long_lists_are_capped_but_counts_are_full():
    ts = [str(i) for i in range(S.MAX_ROWS + 10)]
    r = S.frame_timing(ts, "1", "0")
    assert r["ok"] and r["counts"]["gaps"] == 0
    r = S.frame_timing(["0"] * (S.MAX_ROWS + 10), "1")
    assert r["counts"]["repeated"] == S.MAX_ROWS + 9 and len(r["repeated"]) == S.MAX_ROWS and r["truncated"]["repeated"]


# ---------------------------------------------------------------- sampling

def test_cd_audio_nyquist_is_22050_hz():
    r = S.sampling_check("44100", ["20000", "22050", "30000"])
    assert r["ok"] and r["nyquist"]["exact"] == "22050" and not r["all_below_nyquist"]
    assert [row["status"] for row in r["frequencies"]] == ["below_nyquist", "at_nyquist", "above_nyquist"]
    assert r["frequencies"][2]["alias"]["exact"] == "14100"          # 44100 - 30000
    assert r["reading"].startswith("Under these assumptions the calculation gives 1 of 3")


def test_telephone_band_fits_8000_hz():
    r = S.sampling_check(8000, ["300", "3400"])
    assert r["all_below_nyquist"] and r["frequencies"][1]["margin_below_nyquist"]["exact"] == "600"


def test_alias_folds_exactly_synthetic():
    r = S.sampling_check("1000", ["0", "1000", "1250", "1900", "2600", "1/3"])
    assert [row["alias"]["exact"] for row in r["frequencies"]] == ["0", "0", "250", "100", "400", "1/3"]


def test_sampling_check_refusals():
    assert S.sampling_check("0", ["1"])["error"] == "bad_sample_rate"
    assert S.sampling_check(44100.0, ["1"])["error"] == "bad_sample_rate"
    assert S.sampling_check("44100", [])["error"] == "bad_frequencies"
    assert S.sampling_check("44100", ["-1"])["error"] == "bad_frequencies"
    assert S.sampling_check("44100", ["1"] * (S.MAX_FREQUENCIES + 1))["error"] == "bad_frequencies"


# ---------------------------------------------------------------- time alignment

BARKER_13 = [1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1]


def test_barker_13_autocorrelation_peak_13_side_lobes_0_or_1():
    r = S.align(BARKER_13, BARKER_13, 12, min_overlap=1)
    assert r["ok"] and r["best_lags"] == [0] and r["best_score"]["exact"] == "13" and r["runner_up_score"]["exact"] == "1"
    assert r["lags_tried"] == 25 and r["lags_skipped"] == 0
    assert all(row["score"]["exact"] in ("0", "1") for row in r["ranking"][1:])


def test_lag_sign_convention_both_ways_synthetic():
    a = [0] * 5 + BARKER_13 + [0] * 5
    later = [0] * 3 + a[:-3]                                     # the same content 3 samples later
    assert S.align(a, later, 6)["best_lags"] == [3]
    assert S.align(later, a, 6)["best_lags"] == [-3]
    assert S.align(a, later, 6)["reading"] == "Under these assumptions the calculation gives the largest sum of products at a lag of 3 samples."


def test_exact_fractions_and_different_lengths_synthetic():
    a = ["1/2", "-1/3", "0", "2"]
    b = ["0", "0", "1/2", "-1/3", "0", "2", "0"]
    r = S.align(a, b, 3, min_overlap=2)
    assert r["best_lags"] == [2] and r["best_score"]["exact"] == "157/36"   # 1/4 + 1/9 + 4


def test_periodic_and_silent_signals_tie():
    r = S.align([1, -1] * 8, [1, -1] * 8, 4)
    assert r["best_lags"] == [0] and r["runner_up_score"]["exact"] == "14"
    silent = S.align([0] * 10, [0] * 10, 2)
    assert silent["best_lags"] == [-2, -1, 0, 1, 2]
    assert silent["reading"] == "Under these assumptions the calculation gives the same sum of products at all 5 lags tried, so no lag is preferred."


def test_align_refusals():
    assert S.align([], [1], 0)["error"] == "bad_a"
    assert S.align([1], [1.0], 0)["error"] == "bad_b"
    assert S.align([1], [1], -1)["error"] == "bad_max_lag"
    assert S.align([1], [1], "1")["error"] == "bad_max_lag"
    assert S.align([1], [1], 0, min_overlap=0)["error"] == "bad_min_overlap"
    assert S.align([1, 2], [1, 2], 1)["error"] == "no_overlap"              # the default needs 8 overlapping samples
    assert S.align([1] * 20_000, [1] * 20_000, 100)["error"] == "too_big"
    assert S.align([str(2 ** 200)] * 20_000, [1] * 20_000, 49)["error"] == "too_big"           # big numbers cost more
    assert S.align([1] * 20_000, [1] * 20_000, 49)["ok"]


# ---------------------------------------------------------------- spectrum

def test_dft_of_an_exactly_sampled_quarter_rate_sine_synthetic():
    r = S.spectrum(["0", "1", "0", "-1"] * 4, "16")              # sin(2 pi 4 n / 16): 4 cycles in 16 samples
    assert r["ok"] and r["peak_bins"] == [4] and r["peak_frequencies"][0]["exact"] == "4"
    assert [b["magnitude"] for b in r["bins"]] == ["0", "0", "0", "0", "8", "0", "0", "0", "0"]   # A * N / 2 = 8
    assert r["bin_width"]["exact"] == "1" and r["nyquist"]["exact"] == "8" and r["approximate"] is True
    assert r["reading"] == ("Under these assumptions the calculation gives the largest magnitude above 0 Hz in bin 4, centred at 4 Hz, "
                            "with bins 1 Hz wide.")


def test_dft_of_an_exactly_sampled_period_6_cosine_synthetic():
    r = S.spectrum(["1", "1/2", "-1/2", "-1", "-1/2", "1/2"] * 5, "30")    # cos(2 pi n / 6): 5 cycles in 30 samples
    mags = [b["magnitude"] for b in r["bins"]]
    assert r["peak_bins"] == [5] and mags[5] == "15" and all(m == "0" for k, m in enumerate(mags) if k != 5)


def test_irrational_magnitudes_match_the_closed_form_to_12_places():
    r = S.spectrum([1, 1, 0, 0, 0, 0, 0, 0], 8)                  # |X_k| = 2 |cos(pi k / 8)|
    assert [b["magnitude"] for b in r["bins"]] == ["2", "1.847759065023", "1.414213562373", "0.76536686473", "0"]   # trailing zeros dropped
    assert r["error_bound"] == {"exact": "1/" + "25" + "0" * 58, "scientific": "4.000E-60"}     # 2 * 2 / 10^60


def test_odd_length_dft_of_a_period_3_cosine_synthetic():
    r = S.spectrum(["1", "-1/2", "-1/2"] * 3, "9")              # cos(2 pi n / 3): 3 cycles in 9 samples
    assert [b["magnitude"] for b in r["bins"]] == ["0", "0", "0", "4.5", "0"] and r["peak_bins"] == [3]


def test_an_impulse_has_a_flat_spectrum_so_every_bin_ties():
    r = S.spectrum([1, 0, 0, 0], 4)
    assert r["peak_bins"] == [1, 2] and r["bin_0_sum"]["exact"] == "1"


def test_a_constant_has_no_peak_above_0_hz():
    r = S.spectrum(["3"] * 8, "8")
    assert r["peak_bins"] == [] and r["bin_0_sum"]["exact"] == "24" and "no magnitude above 0 Hz" in r["reading"]


def test_silence_has_a_zero_error_bound_written_plainly():
    assert S.spectrum([0] * 8, 8)["error_bound"] == {"exact": "0", "scientific": "0.000E+0"}


def test_spectrum_refusals_and_limits():
    assert S.spectrum([1, 2, 3], 8)["error"] == "bad_samples"
    assert S.spectrum([1] * (S.MAX_SAMPLES + 1), 8)["error"] == "bad_samples"
    assert S.spectrum([1, 2, 3, 0.5], 8)["error"] == "bad_samples"
    assert S.spectrum([1, 2, 3, 4], "0")["error"] == "bad_sample_rate"
    assert S.spectrum([f"1/{2 ** 250 + k}" for k in range(30)], 8)["error"] == "too_big"
    assert S.spectrum([str(k % 7) for k in range(S.MAX_SAMPLES)], 48000)["ok"]
    assert S.spectrum([f"{k}/{2 ** 254 + k % 16}" for k in range(S.MAX_SAMPLES)], 48000)["error"] == "too_big"   # big numbers cost more


# ---------------------------------------------------------------- fuzz: odd input never raises

BAD = [None, [], {}, set(), (), 1.5, float("nan"), True, "x", "", b"x", object(), 10 ** 400, 10 ** 5000, -(10 ** 5000), Fraction(10 ** 5000),
       Fraction(1, 10 ** 5000), [[1]], [[1, 2], [3]], [1.5, 2.5], ["1", 1.5], ["1", None], ["1", ["2"]], ["1", 10 ** 5000], ["1", {}],
       ["1", "x"], {"ok": True}, {1: [2]}, "1" * 5000, "1/0", "1e99999",
       dict(NTSC, exact="x"), dict(NTSC, exact=[1]), dict(NTSC, unit="letters"), dict(NTSC, table={"name": []}), dict(NTSC, key=None)]
VALID = {
    S.frame_timing: (_ntsc(12), "30000/1001", "0"),
    S.sampling_check: ("44100", ["1000", "30000"]),
    S.align: (BARKER_13, BARKER_13, 4, 2),
    S.spectrum: (["0", "1", "0", "-1"] * 2, "8"),
}


def test_every_public_function_is_in_the_fuzz_table():
    import inspect
    public = {f for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__}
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
        assert out["assumptions"] and S.NOTE_WHY in out["notes"] and out["reading"].startswith("Under these assumptions the calculation gives")
        text = str(out).lower()
        assert "the cause was" not in text and "this is a match" not in text and "speaker" not in text
