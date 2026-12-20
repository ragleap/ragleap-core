"""Known-answer tests for core/court/peak_lists.py.

Published:
- Ethanol and water electron ionization mass spectra from the NIST Chemistry WebBook (NIST Standard Reference Database 69), NIST Mass
  Spectrometry Data Center, peak tables read from the JCAMP-DX files on 2026-12-20:
  ethanol, CAS 64-17-5, NIST MS number 118507, https://webbook.nist.gov/cgi/cbook.cgi?JCAMP=C64175&Index=0&Type=Mass (23 peaks);
  water, CAS 7732-18-5, NIST MS number 7, https://webbook.nist.gov/cgi/cbook.cgi?JCAMP=C7732185&Index=0&Type=Mass (5 peaks).
  Positions are m/z, intensities are relative with the largest peak at 9999, exactly as printed.
  The tolerances used with them are synthetic (half a mass unit, labelled as such), and so are the expected counts: worked out by hand here.
Tests marked "synthetic" use hand-made peak lists with answers worked out by hand.
"""
import copy
from decimal import Decimal
from fractions import Fraction

from core.court import peak_lists as P

NIST_SOURCE = "NIST Chemistry WebBook, SRD 69, NIST Mass Spectrometry Data Center, electron ionization mass spectrum"
NIST_DATE = "JCAMP-DX file collection (C) 2014; read 2026-12-20"
ETHANOL = ((12, 20), (13, 139), (14, 145), (15, 664), (17, 70), (18, 55), (19, 279), (24, 61), (25, 246), (26, 985), (27, 2241),
           (28, 345), (29, 2985), (30, 812), (31, 9999), (33, 31), (41, 137), (42, 474), (43, 1144), (44, 71), (45, 5149), (46, 2163),
           (47, 73))
WATER = ((16, 90), (17, 2122), (18, 9999), (19, 50), (20, 30))
HALF = {"kind": "absolute", "value": "1/2", "source": "synthetic: half a mass unit, for unit-resolution m/z lists"}


def frac(n):
    return Fraction(n["exact"])


def peaks(pairs):
    return [{"position": p, "intensity": i} for p, i in pairs]


def nist(name, number, pairs):
    return {"id": f"NIST MS number {number} ({name})", "version": "NIST WebBook SRD 69, read 2026-12-20",
            "source": f"{NIST_SOURCE}, {name}", "source_date": NIST_DATE, "unit": "m/z", "peaks": peaks(pairs)}


def reported(pairs, unit="m/z"):
    return {"unit": unit, "source": "ledger item 7, page 2", "peaks": [{"position": p} for p in pairs]}


def reference(positions, unit="m/z", ref_id="ref-A"):
    return {"id": ref_id, "version": "1", "source": "synthetic list", "source_date": "2026-12-20", "unit": unit,
            "peaks": [{"position": p} for p in positions]}


def tol(value, kind="absolute"):
    return {"kind": kind, "value": value, "source": "synthetic tolerance"}


def matched_positions(r):
    return [(row["reference_position"]["exact"], row["reported_position"]["exact"]) for row in r["matched"]]


# ---------------------------------------------------------------- published tables

def test_the_nist_tables_are_the_published_ones():
    assert len(ETHANOL) == 23 and len(WATER) == 5
    assert max(i for _, i in ETHANOL) == 9999 == dict(ETHANOL)[31]
    assert max(i for _, i in WATER) == 9999 == dict(WATER)[18]


def test_water_reported_against_the_ethanol_reference():
    rep = {"unit": "m/z", "source": NIST_SOURCE + ", water", "peaks": peaks(WATER)}
    r = P.compare_peaks(rep, nist("ethanol", 118507, ETHANOL), HALF)
    assert r["ok"] is True
    assert matched_positions(r) == [("17", "17"), ("18", "18"), ("19", "19")]
    assert [row["reference_index"] for row in r["matched"]] == [4, 5, 6]
    assert r["counts"] == {"reference": 23, "reported": 5, "matched": 3, "reported_unmatched": 2, "reference_missing": 20}
    assert [u["position"]["exact"] for u in r["reported_unmatched"]] == ["16", "20"]
    assert frac(r["share_of_reference_matched"]) == Fraction(3, 23)
    assert frac(r["share_of_reported_matched"]) == Fraction(3, 5)
    assert frac(r["total_abs_difference"]) == 0 and frac(r["largest_abs_difference"]) == 0
    assert r["statement"] == ("Under these assumptions the calculation gives: the reported list agrees with reference NIST MS number 118507 "
                              "(ethanol) version NIST WebBook SRD 69, read 2026-12-20 on 3 of 23 reference peaks under an absolute "
                              "tolerance of 0.5 m/z.")


def test_a_wider_tolerance_does_not_pair_a_reference_peak_twice():
    # tolerance 1: the reported 16 and 18 are both within 1 of the ethanol 17, but 17 pairs with the reported 17 (difference 0) first.
    # The reported 16 then pairs with the ethanol 15 (difference 1); the reported 20 is within 1 of the ethanol 19 only, which is taken.
    rep = {"unit": "m/z", "source": "NIST water", "peaks": peaks(WATER)}
    r = P.compare_peaks(rep, nist("ethanol", 118507, ETHANOL), tol("1"))
    assert matched_positions(r) == [("15", "16"), ("17", "17"), ("18", "18"), ("19", "19")]
    assert r["counts"]["matched"] == 4 and [u["position"]["exact"] for u in r["reported_unmatched"]] == ["20"]
    assert frac(r["total_abs_difference"]) == 1


def test_the_ethanol_table_against_itself():
    ref = nist("ethanol", 118507, ETHANOL)
    rep = {"unit": "m/z", "source": "copy of the NIST ethanol table", "peaks": peaks(ETHANOL)}
    r = P.compare_peaks(rep, ref, HALF, {"max_ratio": "2", "source": "synthetic ratio bound"})
    assert r["counts"]["matched"] == 23 and frac(r["share_of_reference_matched"]) == 1
    assert r["intensity"]["compared"] == 23 and r["intensity"]["within"] == 23
    assert all(frac(row["ratio"]) == 1 for row in r["intensity"]["pairs"])


def test_intensity_ratios_water_against_ethanol():
    # each list is scaled to its own largest peak (9999 in both), so the ratio is reported intensity / reference intensity
    rep = {"unit": "m/z", "source": "NIST water", "peaks": peaks(WATER)}
    r = P.compare_peaks(rep, nist("ethanol", 118507, ETHANOL), HALF, {"max_ratio": "2", "source": "synthetic ratio bound"})
    ratios = [frac(row["ratio"]) for row in r["intensity"]["pairs"]]
    assert ratios == [Fraction(2122, 70), Fraction(9999, 55), Fraction(50, 279)]
    assert frac(r["intensity"]["pairs"][0]["reported_scaled"]) == Fraction(2122, 9999)
    assert frac(r["intensity"]["pairs"][0]["reference_scaled"]) == Fraction(70, 9999)
    assert (r["intensity"]["compared"], r["intensity"]["within"], r["intensity"]["outside"]) == (3, 0, 3)
    assert "not a score" in r["intensity"]["note"]


# ---------------------------------------------------------------- matching rules (synthetic)

def test_the_boundary_counts_synthetic():
    r = P.compare_peaks(reported(["100.5"]), reference(["100"]), tol("0.5"))
    assert r["counts"]["matched"] == 1 and frac(r["matched"][0]["difference"]) == Fraction(1, 2)
    r = P.compare_peaks(reported(["100.5000001"]), reference(["100"]), tol("0.5"))
    assert r["counts"]["matched"] == 0 and r["counts"]["reference_missing"] == 1


def test_relative_tolerance_is_a_fraction_of_the_reference_position_synthetic():
    r = P.compare_peaks(reported(["1001", "2000.5"]), reference(["1000", "2000"]), tol("1/1000", "relative"))
    assert r["counts"]["matched"] == 2
    assert [frac(row["allowed"]) for row in r["matched"]] == [Fraction(1), Fraction(2)]
    assert "relative tolerance of 0.001 of the reference position" in r["statement"]
    assert r["tolerance"]["unit"] == "fraction of the reference position"
    r = P.compare_peaks(reported(["1001.01"]), reference(["1000"]), tol("1/1000", "relative"))
    assert r["counts"]["matched"] == 0


def test_a_tie_goes_to_the_lower_reported_position_synthetic():
    r = P.compare_peaks(reported(["101", "99"]), reference(["100"]), tol("1"))
    assert matched_positions(r) == [("100", "99")] and r["matched"][0]["reported_index"] == 1


def test_a_tie_between_reference_peaks_goes_to_the_lower_reference_position_synthetic():
    r = P.compare_peaks(reported(["100"]), reference(["101", "99"]), tol("1"))
    assert matched_positions(r) == [("99", "100")] and r["matched"][0]["reference_index"] == 1


def test_the_nearest_reported_peak_can_be_taken_by_another_reference_peak_synthetic():
    r = P.compare_peaks(reported(["100.3"]), reference(["100", "100.4"]), tol("0.5"))
    assert matched_positions(r) == [("502/5", "1003/10")]
    assert [m["index"] for m in r["reference_missing"]] == [0]


def test_closest_first_is_not_a_maximum_matching_synthetic():
    # 10 and 11 against 10.6 and 11.7 under 0.8: 11 with 10.6 (0.4) goes first and blocks both other pairs, so one pair, not two
    r = P.compare_peaks(reported(["10.6", "11.7"]), reference(["10", "11"]), tol("0.8"))
    assert matched_positions(r) == [("11", "53/5")]
    assert any("not a maximum matching" in note for note in r["notes"])


def test_list_order_does_not_change_the_pairs_synthetic():
    rep, ref = ["10", "20.2", "29.9", "40.4", "55"], ["40", "10.1", "30", "20", "70"]
    first = P.compare_peaks(reported(rep), reference(ref), tol("0.5"))
    second = P.compare_peaks(reported(rep[::-1]), reference(ref[::-1]), tol("0.5"))
    assert sorted(matched_positions(first)) == sorted(matched_positions(second))
    assert first["counts"] == second["counts"] == {"reference": 5, "reported": 5, "matched": 4, "reported_unmatched": 1, "reference_missing": 1}
    assert frac(first["total_abs_difference"]) == Fraction("0.1") + Fraction("0.2") + Fraction("0.1") + Fraction("0.4")
    assert frac(first["largest_abs_difference"]) == Fraction("0.4")


def test_duplicate_positions_are_separate_peaks_synthetic():
    r = P.compare_peaks(reported(["50"]), reference(["50", "50"]), tol("1"))
    assert r["counts"]["matched"] == 1 and r["matched"][0]["reference_index"] == 0
    assert frac(r["share_of_reference_matched"]) == Fraction(1, 2)


def test_negative_ppm_shifts_are_allowed_and_relative_tolerance_is_refused_synthetic():
    r = P.compare_peaks(reported(["-0.02", "1.23"], "ppm"), reference(["0", "1.2"], "ppm"), tol("0.05"))
    assert r["counts"]["matched"] == 2 and r["unit"] == "ppm"
    assert P.compare_peaks(reported(["1.2"], "ppm"), reference(["1.2"], "ppm"), tol("0.01", "relative")) == {
        "ok": False, "error": "relative_tolerance_on_ppm"}


def test_infrared_and_uv_units_synthetic():
    assert P.compare_peaks(reported(["1715", "2950"], "cm^-1"), reference(["1710", "2960"], "cm^-1"), tol("8"))["counts"]["matched"] == 1
    assert P.compare_peaks(reported(["254"], "nm"), reference(["255"], "nm"), tol("2"))["counts"]["matched"] == 1


def test_intensity_missing_on_one_side_is_not_compared_synthetic():
    rep = {"unit": "m/z", "source": "s", "peaks": [{"position": "10", "intensity": "50"}, {"position": "20"}]}
    ref = reference(["10", "20"])
    ref["peaks"][0]["intensity"] = "100"
    r = P.compare_peaks(rep, ref, tol("1/2"), {"max_ratio": "3/2", "source": "synthetic"})
    rows = r["intensity"]["pairs"]
    assert rows[0]["compared"] is True and frac(rows[0]["ratio"]) == 1 and rows[0]["within"] is True
    assert rows[1] == {"reference_index": 1, "reported_index": 1, "compared": False, "reason": "no_intensity"}
    assert (r["intensity"]["compared"], r["intensity"]["not_compared"]) == (1, 1)


def test_intensity_ratio_bounds_count_synthetic():
    rep = {"unit": "m/z", "source": "s", "peaks": [{"position": "10", "intensity": "100"}, {"position": "20", "intensity": "25"}]}
    ref = {**reference(["10", "20"]), "peaks": [{"position": "10", "intensity": "100"}, {"position": "20", "intensity": "50"}]}
    r = P.compare_peaks(rep, ref, tol("1/2"), {"max_ratio": "2", "source": "synthetic"})
    assert [row["within"] for row in r["intensity"]["pairs"]] == [True, True]   # 1/2 is the lower bound and counts
    r = P.compare_peaks(rep, ref, tol("1/2"), {"max_ratio": "1.9", "source": "synthetic"})
    assert [row["within"] for row in r["intensity"]["pairs"]] == [True, False]


# ---------------------------------------------------------------- wording and refusals

def test_the_wording_never_names_a_substance_or_a_match():
    r = P.compare_peaks(reported(["31"]), reference(["31"]), tol("1/2"))
    assert "match" not in r["statement"].lower() and "identif" not in r["statement"].lower()
    assert r["statement"].startswith("Under these assumptions the calculation gives")
    assert any("not an identification" in note for note in r["notes"])
    assert any("#1996" in note for note in r["notes"])
    assert r["matching_rule"] == P.MATCHING_RULE and len(r["assumptions"]) == 4


def test_inputs_are_not_changed_and_constants_are_not_shared():
    rep, ref, t = reported(["10", "20"]), reference(["10"]), tol("1")
    before = copy.deepcopy((rep, ref, t))
    r = P.compare_peaks(rep, ref, t)
    assert (rep, ref, t) == before
    r["assumptions"].append("changed")
    assert len(P.ASSUMPTIONS) == 4


def test_echoes_the_reference_and_tolerance_sources():
    r = P.compare_peaks(reported(["10"]), reference(["10"]), {"kind": "absolute", "value": "0.3", "source": "  instrument manual, 0.3 u  "})
    assert r["reference"] == {"id": "ref-A", "version": "1", "source": "synthetic list", "source_date": "2026-12-20", "n_peaks": 1}
    assert r["tolerance"] == {"kind": "absolute", "value": {"exact": "3/10", "decimal": "0.3"}, "unit": "m/z",
                              "source": "instrument manual, 0.3 u"}
    assert r["reported"] == {"source": "ledger item 7, page 2", "n_peaks": 1}


def test_refusals_synthetic():
    ok_rep, ok_ref = reported(["10"]), reference(["10"])
    assert P.compare_peaks(ok_rep, reference(["10"], "nm"), tol("1"))["error"] == "unit_mismatch"
    assert P.compare_peaks(reported(["10"], "Hz"), ok_ref, tol("1")) == {"ok": False, "error": "unknown_unit", "argument": "reported"}
    assert P.compare_peaks(reported(["-10"]), ok_ref, tol("1")) == {"ok": False, "error": "bad_position", "argument": "reported", "index": 0}
    assert P.compare_peaks(reported(["0"]), ok_ref, tol("1"))["error"] == "bad_position"
    assert P.compare_peaks(reported([]), ok_ref, tol("1"))["error"] == "empty_peaks"
    assert P.compare_peaks(reported(["10"] * (P.MAX_PEAKS + 1)), ok_ref, tol("1")) == {"ok": False, "error": "too_big", "argument": "reported"}
    assert P.compare_peaks(reported(["10"] * P.MAX_PEAKS), ok_ref, tol("1"))["ok"] is True
    assert P.compare_peaks(ok_rep, ok_ref, tol("0"))["error"] == "bad_tolerance"
    assert P.compare_peaks(ok_rep, ok_ref, tol("1", "relative"))["error"] == "bad_tolerance"
    assert P.compare_peaks(ok_rep, ok_ref, {"kind": "absolute", "value": "1", "source": " "}) == {
        "ok": False, "error": "missing_source", "argument": "tolerance"}
    assert P.compare_peaks(ok_rep, {**ok_ref, "source_date": ""}, tol("1")) == {
        "ok": False, "error": "bad_reference_label", "argument": "reference", "field": "source_date"}
    assert P.compare_peaks(ok_rep, ok_ref, tol("1"), {"max_ratio": "1/2", "source": "s"})["error"] == "bad_intensity_check"
    assert P.compare_peaks(ok_rep, ok_ref, tol("1"), {"max_ratio": "2", "source": ""})["error"] == "missing_source"
    bad_intensity = {**ok_rep, "peaks": [{"position": "10", "intensity": "0"}]}
    assert P.compare_peaks(bad_intensity, ok_ref, tol("1"))["error"] == "bad_intensity"
    assert P.compare_peaks({**ok_rep, "extra": 1}, ok_ref, tol("1"))["error"] == "bad_peak_list"
    assert P.compare_peaks({**ok_rep, "peaks": [{"position": "10", "width": "1"}]}, ok_ref, tol("1"))["error"] == "bad_peak"
    assert P.compare_peaks({**ok_rep, "peaks": "10"}, ok_ref, tol("1"))["error"] == "bad_peaks"


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), (), {1: 2, "a": 3}, {(1, 2): [], frozenset(): {}}, 1.5, float("nan"), float("inf"),
       Decimal("NaN"), "x", "nan", "inf", "", "   ", b"x", object(), 10 ** 5000, -10 ** 5000, -1, 0, [[1, [2]]], {"low": [], "high": {}},
       Fraction(1, 3 ** 4000), "1e999", "²", "1/0", "x" * 10_000, [{"position": []}], [None], ["10"]]
TEXT_FIELDS = ("source", "id", "version", "source_date")


def valid_compare():
    rep = {"unit": "m/z", "source": "ledger item 1", "peaks": [{"position": "17", "intensity": "50"}, {"position": "18", "intensity": "100"}]}
    ref = {"id": "ref-A", "version": "1", "source": "synthetic list", "source_date": "2026-12-20", "unit": "m/z",
           "peaks": [{"position": "17", "intensity": "20"}, {"position": "19", "intensity": "100"}]}
    return [rep, ref, {"kind": "absolute", "value": "1/2", "source": "synthetic"}, {"max_ratio": "2", "source": "synthetic"}]


def _valid_text(field, bad):
    """A non-blank string short enough is a valid source, id, version or date, so it is not a bad value there."""
    return field in TEXT_FIELDS and type(bad) is str and bad.strip() and len(bad) <= P.MAX_LABEL


def _refused(name, args, label):
    out = getattr(P, name)(*args)
    assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (name, label)


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
    assert public == ["compare_peaks"]


def test_valid_arguments_work():
    assert P.compare_peaks(*valid_compare())["ok"] is True


def test_every_bad_value_in_every_argument_position_is_a_refusal():
    for position in range(4):
        for k, bad in enumerate(BAD):
            if position == 3 and bad is None:
                continue   # no intensity check is valid
            args = valid_compare()
            args[position] = bad
            _refused("compare_peaks", args, (position, k))


def test_every_bad_value_in_every_list_and_tolerance_field_is_a_refusal():
    for position in range(4):
        for field in valid_compare()[position]:
            for k, bad in enumerate(BAD):
                if _valid_text(field, bad):
                    continue
                args = valid_compare()
                args[position] = {**args[position], field: bad}
                _refused("compare_peaks", args, (position, field, k))


def test_every_bad_value_in_every_peak_field_and_peak_is_a_refusal():
    for position in (0, 1):
        for index in (0, 1):
            for field in ("position", "intensity", None):
                for k, bad in enumerate(BAD):
                    args = valid_compare()
                    peak_list = copy.deepcopy(args[position])
                    if field is None:
                        peak_list["peaks"][index] = bad
                    else:
                        peak_list["peaks"][index][field] = bad
                    args[position] = peak_list
                    _refused("compare_peaks", args, (position, index, field, k))
