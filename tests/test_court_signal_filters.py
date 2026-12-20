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
