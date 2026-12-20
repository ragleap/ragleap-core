"""Known-answer tests for core/court/record_checks.py.

Every record here is invented. No real patient data is used. Tests marked "synthetic" use hand-made inputs with answers worked out by hand.

Published:
- Pump rates: Open Resources for Nursing (Open RN), section 5.15 "IV Infusion by Pump", Practice Problems Example 1 (200 mL over 2 hours
  gives 100 mL/hr) and Example 2 (100 mL over 30 minutes gives 200 mL/hr), as hosted in ACC Nursing Resources,
  https://pressbooks.ccconline.org/accnur/chapter/5-15-iv-infusion-by-pump/ (page modified 2024-01-17, read 2026-12-20). The page's
  example patients are textbook inventions; only the numbers are used here.
- Stature coefficients: Jeong Y, Taylor RJ, Jung Y, Woo EJ. Trotter and Gleser's (1958) equations outperform Trotter and Gleser's (1952)
  equations in stature estimation of the US White males. Forensic Sci Res 2023;8(1):16-23, doi:10.1093/fsr/owad008 (PMC10265954),
  Table 1: femur 2.38 x Fem + 61.41 (1952) and 2.32 x Fem + 65.53 (1958), White males. That table prints no standard errors, so the
  standard errors in these tests are synthetic and the bone lengths are invented.
"""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import record_checks as R


def frac(n):
    return Fraction(n["exact"])


def entry(ref, at, kind="pulse", value="80", unit="1/min", record="rec-a"):
    return {"record": record, "ref": ref, "at": at, "kind": kind, "value": value, "unit": unit}


# ---------------------------------------------------------------- record consistency (synthetic)

def test_a_clean_record_has_no_findings_synthetic():
    out = R.record_consistency([entry("e1", "2026-01-05T08:00"), entry("e2", "2026-01-05T09:00", value="82")])
    assert out["ok"] is True and out["consistent"] is True and out["entries"] == 2 and out["records"] == ["rec-a"]
    assert all(n == 0 for n in out["counts"].values()) and out["truncated"] == []
    assert out["statement"] == "Under these assumptions the calculation gives 0 findings in the record."


def test_times_out_of_order_compare_neighbours_in_the_given_order_synthetic():
    out = R.record_consistency([entry("e1", "2026-01-05T08:00"), entry("e2", "2026-01-05T07:30"), entry("e3", "2026-01-05T09:00")])
    assert out["counts"]["out_of_order"] == 1
    assert out["findings"]["out_of_order"] == [{"record": "rec-a", "ref": "e2", "at": "2026-01-05T07:30", "previous_ref": "e1",
                                                "previous_at": "2026-01-05T08:00"}]
    assert out["consistent"] is False


def test_order_is_checked_within_each_record_only_synthetic():
    out = R.record_consistency([entry("a1", "2026-01-05T08:00"), entry("b1", "2026-01-05T06:00", record="rec-b")])
    assert out["counts"]["out_of_order"] == 0 and out["records"] == ["rec-a", "rec-b"]


def test_zones_are_compared_in_utc_synthetic():
    # 09:00+02:00 is 07:00Z, which is before 08:00Z
    out = R.record_consistency([entry("e1", "2026-01-05T08:00Z"), entry("e2", "2026-01-05T09:00+02:00")])
    assert out["counts"]["out_of_order"] == 1


def test_entries_before_the_start_and_after_the_end_synthetic():
    bounds = [{"record": "rec-a", "start": "2026-01-05T08:00", "end": "2026-01-07T12:00", "label": "admission to discharge",
               "source": "invented admission sheet, page 1"}]
    out = R.record_consistency([entry("e1", "2026-01-05T07:59"), entry("e2", "2026-01-05T08:00"), entry("e3", "2026-01-07T12:00"),
                                entry("e4", "2026-01-07T12:01")], bounds=bounds)
    assert [f["ref"] for f in out["findings"]["before_start"]] == ["e1"]
    assert [f["ref"] for f in out["findings"]["after_end"]] == ["e4"]
    assert out["findings"]["before_start"][0]["label"] == "admission to discharge"
    assert out["records_without_bounds"] == []


def test_a_bound_with_only_a_start_synthetic():
    bounds = [{"record": "rec-a", "start": "2026-01-05T08:00", "label": "admission", "source": "invented"}]
    out = R.record_consistency([entry("e1", "2026-01-04T08:00"), entry("b1", "2026-01-04T08:00", record="rec-b")], bounds=bounds)
    assert out["counts"]["before_start"] == 1 and out["counts"]["after_end"] == 0 and out["records_without_bounds"] == ["rec-b"]


def test_one_kind_in_two_units_synthetic():
    out = R.record_consistency([entry("g1", "2026-01-05T08:00", "glucose", "5.5", "mmol/L"),
                                entry("g2", "2026-01-05T12:00", "glucose", "99", "mg/dL"),
                                entry("g3", "2026-01-05T16:00", "glucose", "6.1", "mmol/L")])
    assert out["findings"]["mixed_units"] == [{"record": "rec-a", "kind": "glucose", "units": ["mg/dL", "mmol/L"],
                                               "refs_by_unit": {"mg/dL": ["g2"], "mmol/L": ["g1", "g3"]}}]


def test_duplicates_and_conflicting_values_synthetic():
    out = R.record_consistency([entry("e1", "2026-01-05T08:00", value="80"), entry("e2", "2026-01-05T08:00", value="80.0"),
                                entry("e3", "2026-01-05T08:00", value="120")])
    assert out["findings"]["duplicates"] == [{"record": "rec-a", "at": "2026-01-05T08:00", "kind": "pulse", "unit": "1/min",
                                              "value": {"exact": "80", "decimal": "80"}, "refs": ["e1", "e2"]}]
    conflict = out["findings"]["conflicting_values"][0]
    assert [v["refs"] for v in conflict["values"]] == [["e1", "e2"], ["e3"]]


def test_a_change_faster_than_the_callers_limit_synthetic():
    rates = [{"kind": "temp", "unit": "Cel", "max_change": "2", "per_seconds": 3600, "source": "invented limit for this test"}]
    rows = [entry("t1", "2026-01-05T08:00", "temp", "37", "Cel"), entry("t2", "2026-01-05T08:30", "temp", "38", "Cel"),
            entry("t3", "2026-01-05T09:00", "temp", "40.5", "Cel")]
    out = R.record_consistency(rows, max_rates=rates)
    # 37 to 38 in 30 minutes is 2 per hour: at the limit, not over it. 38 to 40.5 in 30 minutes is 5 per hour.
    assert len(out["findings"]["fast_changes"]) == 1
    fast = out["findings"]["fast_changes"][0]
    assert fast["ref"] == "t3" and fast["previous_ref"] == "t2" and frac(fast["change"]) == Fraction(5, 2)
    assert frac(fast["seconds"]) == 1800 and frac(fast["change_per_period"]) == 5 and frac(fast["max_change"]) == 2
    assert fast["source"] == "invented limit for this test"


def test_rate_limits_follow_time_not_list_order_and_ignore_other_units_synthetic():
    rates = [{"kind": "temp", "unit": "Cel", "max_change": "1", "per_seconds": "3600", "source": "invented"}]
    rows = [entry("t2", "2026-01-05T10:00", "temp", "37.5", "Cel"), entry("t1", "2026-01-05T08:00", "temp", "37", "Cel"),
            entry("f1", "2026-01-05T08:01", "temp", "104", "[degF]")]
    out = R.record_consistency(rows, max_rates=rates)
    assert out["counts"]["fast_changes"] == 0 and out["counts"]["out_of_order"] == 1 and out["counts"]["mixed_units"] == 1


def test_same_time_pairs_are_not_rate_findings_synthetic():
    rates = [{"kind": "pulse", "unit": "1/min", "max_change": "1", "per_seconds": "60", "source": "invented"}]
    out = R.record_consistency([entry("e1", "2026-01-05T08:00", value="60"), entry("e2", "2026-01-05T08:00", value="140")], max_rates=rates)
    assert out["counts"]["fast_changes"] == 0 and out["counts"]["conflicting_values"] == 1


def test_findings_are_capped_synthetic():
    rows = [entry(f"e{i}", "2026-01-05T08:00" if i % 2 else "2026-01-05T09:00") for i in range(R.MAX_FINDINGS * 2 + 4)]
    out = R.record_consistency(rows)
    assert out["counts"]["out_of_order"] == R.MAX_FINDINGS + 2
    assert len(out["findings"]["out_of_order"]) == R.MAX_FINDINGS and out["truncated"] == ["out_of_order"]


@pytest.mark.parametrize("entries, bounds, rates, code", [
    ([], None, None, "no_entries"),
    ([entry("e1", "2026-01-05T08:00"), entry("e1", "2026-01-05T09:00")], None, None, "duplicate_ref"),
    ([entry("e1", "2026-01-05T08:00"), entry("e2", "2026-01-05T09:00Z")], None, None, "mixed_zones"),
    ([entry("e1", "2026-01-05T08:00")], [{"record": "rec-a", "start": "2026-01-05T08:00Z", "label": "a", "source": "s"}], None, "mixed_zones"),
    ([entry("e1", "2026-01-05T08:00")], [{"record": "rec-a", "label": "a", "source": "s"}], None, "bad_bound"),
    ([entry("e1", "2026-01-05T08:00")], [{"record": "rec-a", "start": "2026-01-06T08:00", "end": "2026-01-05T08:00", "label": "a",
                                          "source": "s"}], None, "bad_bound_time"),
    ([entry("e1", "2026-01-05T08:00")], [{"record": "rec-a", "start": "2026-01-05T08:00", "label": "a", "source": "s"}] * 2, None,
     "duplicate_bound"),
    ([entry("e1", "2026-01-05T08:00")], None, [{"kind": "pulse", "unit": "1/min", "max_change": "1", "per_seconds": "0", "source": "s"}],
     "bad_rate"),
    ([entry("e1", "2026-01-05T08:00")], None, [{"kind": "pulse", "unit": "1/min", "max_change": "1", "per_seconds": "1", "source": "s"}] * 2,
     "duplicate_rate"),
    ([entry("e1", "2026-01-05T25:00")], None, None, "bad_time"),
    ([entry("e1", "2026-01-05T08:00", unit="mg dL")], None, None, "bad_unit"),
    ([{**entry("e1", "2026-01-05T08:00"), "note": "x"}], None, None, "bad_entry"),
    ([entry("e1", "2026-01-05T08:00")] * (R.MAX_ENTRIES + 1), None, None, "too_big"),
])
def test_record_refusals(entries, bounds, rates, code):
    assert R.record_consistency(entries, bounds, rates)["error"] == code


def test_record_results_carry_assumptions_and_the_privacy_note():
    out = R.record_consistency([entry("e1", "2026-01-05T08:00")])
    assert out["assumptions"] and R.NOTE_NOT_DIAGNOSIS in out["notes"] and R.NOTE_PRIVATE in out["notes"] and R.NOTE_EXPERT in out["notes"]
    assert out == R.record_consistency([entry("e1", "2026-01-05T08:00")])



# ---------------------------------------------------------------- reference range (synthetic)

RANGE = {"low": "3.5", "high": "5.1", "unit": "mmol/L", "source": "invented laboratory sheet, version 2", "population": "invented adult group",
         "source_date": "2026-01-01"}


@pytest.mark.parametrize("value, position, gap", [
    ("3.4", "below", "1/10"), ("3.5", "at_low", "0"), ("4.2", "inside", "0"), ("5.1", "at_high", "0"), ("5.10", "at_high", "0"),
    ("6", "above", "9/10"), (7, "above", "19/10"),
])
def test_reference_range_positions_synthetic(value, position, gap):
    out = R.reference_range(value, "mmol/L", RANGE)
    assert out["ok"] is True and out["position"] == position and out["outside_by"]["exact"] == gap
    assert out["range"]["source"] == RANGE["source"] and out["range"]["population"] == RANGE["population"]


def test_a_range_of_one_value_synthetic():
    rng = {**RANGE, "low": "4", "high": "4"}
    assert R.reference_range("4", "mmol/L", rng)["position"] == "at_low"


def test_the_range_note_says_it_is_not_a_diagnosis():
    out = R.reference_range("6", "mmol/L", RANGE)
    assert R.NOTE_RANGE in out["notes"] and "not a diagnosis" in R.NOTE_RANGE
    assert out["statement"] == "Under these assumptions the calculation gives a value above the reference range."


@pytest.mark.parametrize("value, unit, rng, code", [
    ("4", "mg/dL", RANGE, "unit_mismatch"), ("4", "mmol/l", RANGE, "unit_mismatch"),
    ("4", "mmol/L", {**RANGE, "low": "6"}, "bad_range_bounds"),
    ("4", "mmol/L", {k: v for k, v in RANGE.items() if k != "population"}, "bad_range"),
    ("4", "mmol/L", {**RANGE, "population": " "}, "missing_population"),
    ("4", "mmol/L", {**RANGE, "source": ""}, "missing_range_source"),
    ("4", "mmol/L", {**RANGE, "unit": "mmol L"}, "bad_range_unit"),
    (4.0, "mmol/L", RANGE, "bad_value"), ("4", "", RANGE, "bad_unit"),
])
def test_reference_range_refusals(value, unit, rng, code):
    assert R.reference_range(value, unit, rng)["error"] == code


# ---------------------------------------------------------------- dose and rate arithmetic

def test_open_rn_example_1_200_ml_over_2_hours_is_100_ml_per_hour():
    out = R.dose_rate("200", "mL", "2", "h")
    assert out["ok"] is True and out["rates"] == [{"value": {"exact": "100", "decimal": "100"}, "unit": "mL/h"}]
    assert out["statement"] == "Under these assumptions the calculation gives 100 mL/h."


def test_open_rn_example_2_100_ml_over_30_minutes_is_200_ml_per_hour():
    out = R.dose_rate("100", "mL", "30", "min", reported={"value": "200", "unit": "mL/h", "source": "Open RN 5.15 Example 2"})
    assert out["rates"][0] == {"value": {"exact": "10/3", "decimal": "3.333333333333"}, "unit": "mL/min"}
    assert out["rates"][1] == {"value": {"exact": "200", "decimal": "200"}, "unit": "mL/h"}
    assert out["reported"]["matches"] is True and out["reported"]["difference"]["exact"] == "0"


def test_dose_per_weight_and_per_weight_per_time_synthetic():
    out = R.dose_rate("350", "mg", "2", "h", "70", "kg")
    by_unit = {r["unit"]: r["value"]["exact"] for r in out["rates"]}
    assert by_unit == {"mg/kg/h": "5/2"}
    out = R.dose_rate("350", "mg", weight="70", weight_unit="kg")
    assert out["rates"] == [{"value": {"exact": "5", "decimal": "5"}, "unit": "mg/kg"}]


def test_caller_units_and_standard_units_are_both_given_synthetic():
    out = R.dose_rate("1500", "mcg", "30", "min", "154", "lb")
    units = [r["unit"] for r in out["rates"]]
    assert units == ["mcg/lb/min", "mcg/lb/h", "mcg/kg/min", "mcg/kg/h"]
    # 154 lb is 69.85322498 kg exactly (0.45359237 kg per lb)
    kg = Fraction(154) * Fraction("0.45359237")
    assert frac(out["rates"][2]["value"]) == Fraction(1500) / kg / 30


def test_a_reported_rate_that_differs_synthetic():
    out = R.dose_rate("1000", "mL", "8", "h", reported={"value": "120", "unit": "mL/h", "source": "invented chart"})
    assert out["reported"]["matches"] is False and out["reported"]["computed"]["exact"] == "125"
    assert out["reported"]["difference"]["exact"] == "-5" and out["reported"]["ratio"]["exact"] == "24/25"


def test_a_reported_rate_in_other_units_is_changed_exactly_synthetic():
    out = R.dose_rate("2", "g", "4", "h", "50", "kg", reported={"value": "1/6", "unit": "mg/kg/min", "source": "invented"})
    assert out["reported"]["matches"] is True


def test_a_zero_amount_gives_zero_and_no_ratio_synthetic():
    out = R.dose_rate("0", "mL", "1", "h", reported={"value": "0", "unit": "mL/h", "source": "invented"})
    assert out["rates"][0]["value"]["exact"] == "0" and out["reported"]["ratio"] is None and out["reported"]["matches"] is True


def test_dose_notes_give_no_clinical_judgement():
    out = R.dose_rate("200", "mL", "2", "h")
    assert R.NOTE_DOSE in out["notes"] and "no recommended doses" in R.NOTE_DOSE


@pytest.mark.parametrize("args, kwargs, code", [
    (("-1", "mL", "1", "h"), {}, "bad_amount"), ((1.0, "mL", "1", "h"), {}, "bad_amount"), (("1", "ml", "1", "h"), {}, "bad_unit"),
    (("1", "mL"), {}, "missing_divisor"), (("1", "mL", "1"), {}, "bad_duration_unit"), (("1", "mL", None, "h"), {}, "bad_duration"),
    (("1", "mL", "0", "h"), {}, "bad_duration"), (("1", "mL", "20000", "day"), {}, "bad_duration"),
    (("1", "mL"), {"weight": "0", "weight_unit": "kg"}, "bad_weight"), (("1", "mL"), {"weight": "2000", "weight_unit": "kg"}, "bad_weight"),
    (("1", "mL"), {"weight": "70", "weight_unit": "stone"}, "bad_weight_unit"),
    (("1", "mL", "1", "h"), {"reported": {"value": "1", "unit": "mg/h", "source": "s"}}, "bad_reported_unit"),
    (("1", "mL", "1", "h"), {"reported": {"value": "1", "unit": "mL/kg", "source": "s"}}, "reported_not_computable"),
    (("1", "mL", "1", "h"), {"reported": {"value": "1", "unit": "mL/h"}}, "bad_reported"),
    (("1", "mL", "1", "h"), {"reported": {"value": "1", "unit": "mL/h/kg", "source": "s"}}, "bad_reported_unit"),
])
def test_dose_refusals(args, kwargs, code):
    assert R.dose_rate(*args, **kwargs)["error"] == code


# ---------------------------------------------------------------- stature interval

TG1952_FEMUR = {"bone": "femur", "slope": "2.38", "intercept": "61.41", "standard_error": "3", "unit": "cm",
                "population": "US White males (Trotter and Gleser 1952)",
                "source": "Jeong et al. 2023, Forensic Sci Res 8(1):16-23, Table 1; the standard error here is synthetic"}


def test_trotter_gleser_1952_femur_coefficients_as_printed_by_jeong_2023():
    out = R.stature_range("femur", "45", TG1952_FEMUR)
    # 2.38 * 45 + 61.41 = 107.1 + 61.41 = 168.51; with the synthetic standard error 3 and k = 2 the interval is 162.51 to 174.51
    assert out["ok"] is True and out["estimate_cm"]["exact"] == "16851/100"
    assert out["interval_low_cm"]["decimal"] == "162.51" and out["interval_high_cm"]["decimal"] == "174.51"
    assert out["k"]["exact"] == "2" and out["k_given"] is False and out["formula"]["checked_by_this_module"] is False
    assert out["formula"]["population"] == "US White males (Trotter and Gleser 1952)"
    assert out["statement"] == ("Under these assumptions the calculation gives a stature estimate of 168.51 cm, with an interval from 162.51 to "
                                "174.51 cm (the estimate plus or minus 2 standard errors).")


def test_trotter_gleser_1958_femur_coefficients_with_k_given():
    formula = {**TG1952_FEMUR, "slope": "2.32", "intercept": "65.53", "standard_error": "4", "population": "US White males (1958)"}
    out = R.stature_range("femur", "45.0", formula, "1")
    # 2.32 * 45 + 65.53 = 104.4 + 65.53 = 169.93, plus or minus 1 * 4 (synthetic)
    assert out["estimate_cm"]["decimal"] == "169.93" and out["interval_low_cm"]["decimal"] == "165.93" and out["k_given"] is True


def test_the_stature_notes_say_interval_not_identification():
    out = R.stature_range("femur", "45", TG1952_FEMUR)
    assert R.NOTE_STATURE in out["notes"] and R.NOTE_AGE in out["notes"] and R.NOTE_NOT_ID in out["notes"]
    assert R.NOTE_TIBIA not in out["notes"]
    assert out["guidance"]["source_date"].startswith("issue date 08/02/2012")
    tibia = R.stature_range("tibia", "38", {**TG1952_FEMUR, "bone": "tibia", "slope": "2.52", "intercept": "78.62"})
    assert R.NOTE_TIBIA in tibia["notes"] and tibia["estimate_cm"]["decimal"] == "174.38"


@pytest.mark.parametrize("bone, length, formula, k, code", [
    ("skull", "45", TG1952_FEMUR, None, "bad_bone"), ("Femur", "45", TG1952_FEMUR, None, "bad_bone"),
    ("tibia", "45", TG1952_FEMUR, None, "bone_mismatch"), ("femur", "0", TG1952_FEMUR, None, "bad_length"),
    ("femur", "201", TG1952_FEMUR, None, "bad_length"), ("femur", 45.0, TG1952_FEMUR, None, "bad_length"),
    ("femur", "45", {**TG1952_FEMUR, "unit": "mm"}, None, "bad_formula_unit"),
    ("femur", "45", {**TG1952_FEMUR, "standard_error": "0"}, None, "bad_standard_error"),
    ("femur", "45", {k: v for k, v in TG1952_FEMUR.items() if k != "standard_error"}, None, "bad_formula"),
    ("femur", "45", {**TG1952_FEMUR, "source": " "}, None, "missing_formula_source"),
    ("femur", "45", {**TG1952_FEMUR, "population": ""}, None, "missing_population"),
    ("femur", "45", {**TG1952_FEMUR, "slope": "-2"}, None, "bad_formula"),
    ("femur", "45", TG1952_FEMUR, "0", "bad_k"), ("femur", "45", TG1952_FEMUR, "5", "bad_k"),
])
def test_stature_refusals(bone, length, formula, k, code):
    assert R.stature_range(bone, length, formula, k)["error"] == code


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "\u00b2", "a\nb",
       "1" * 5000, {"record": "rec-a"}, [{"record": object()}]]
GOOD_ENTRIES = [entry("e1", "2026-01-05T08:00", "temp", "37", "Cel"), entry("e2", "2026-01-05T09:00", "temp", "38", "Cel")]
GOOD_BOUNDS = [{"record": "rec-a", "start": "2026-01-05T07:00", "end": "2026-01-06T07:00", "label": "stay", "source": "invented"}]
GOOD_RATES = [{"kind": "temp", "unit": "Cel", "max_change": "1", "per_seconds": "3600", "source": "invented"}]
VALID = {
    "record_consistency": (GOOD_ENTRIES, GOOD_BOUNDS, GOOD_RATES),
    "reference_range": ("4.2", "mmol/L", RANGE),
    "dose_rate": ("200", "mL", "2", "h", "70", "kg", {"value": "100", "unit": "mL/h", "source": "invented"}),
    "stature_range": ("femur", "45", {**TG1952_FEMUR, "source_date": "2023"}, "2"),
}
# Values in BAD that are valid in that place. Each entry is (function, path): a path is (position,) for an argument, (position, key) for a
# field of a dict argument, (position, index) for one item of a list argument and (position, index, key) for a field of one dict in a list argument.
ALLOWED = {
    ("record_consistency", (1,)): (None,), ("record_consistency", (2,)): (None,),
    ("dose_rate", (6,)): (None,), ("dose_rate", (6, "value")): (-1,),
    ("reference_range", (0,)): (-1,), ("reference_range", (2, "low")): (-1,),
    ("stature_range", (3,)): (None,), ("stature_range", (2, "intercept")): (-1,),
    ("record_consistency", (0, 0, "value")): (-1,), ("record_consistency", (0, 1, "value")): (-1,),
}
ID_FIELDS = {"record", "ref", "kind"}                       # ASCII letter or digit first, then letters, digits, - and _
TEXT_FIELDS = {"label", "source", "population", "source_date"}  # any printable text that is not blank
VALID_IDS = ("x", "nan", "inf", "1e999")
VALID_TEXTS = ("x", "nan", "inf", "1e999", "\u00b2")


def _paths(args):
    for position, arg in enumerate(args):
        yield (position,)
        if type(arg) is dict:
            yield from ((position, key) for key in arg)
        if type(arg) is list:
            yield from ((position, index) for index in range(len(arg)))
            yield from ((position, index, key) for index, item in enumerate(arg) for key in item)


def _with(args, path, bad):
    trial = list(args)
    if len(path) == 1:
        trial[path[0]] = bad
    elif len(path) == 2 and type(path[1]) is int:
        trial[path[0]] = [bad if i == path[1] else item for i, item in enumerate(args[path[0]])]
    elif len(path) == 2:
        trial[path[0]] = {**args[path[0]], path[1]: bad}
    else:
        items = [dict(item) for item in args[path[0]]]
        items[path[1]][path[2]] = bad
        trial[path[0]] = items
    return trial


def _expected_ok(name, path, bad):
    if any(bad is ok for ok in ALLOWED.get((name, path), ())):
        return True
    if name == "record_consistency" and path in ((1,), (2,)) and type(bad) is list and not bad:
        return True                                             # an empty list of bounds or limits is the same as none
    field = path[-1] if len(path) > 1 and type(path[-1]) is str else None
    if field in ID_FIELDS:
        return bad in VALID_IDS
    if field in TEXT_FIELDS:
        return bad in VALID_TEXTS
    if field == "unit" and name == "record_consistency":       # a unit as written; in the other functions a new unit is unit_mismatch
        return bad in VALID_TEXTS
    return False


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(R, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_and_field_is_a_refusal(name):
    args = VALID[name]
    for path in _paths(args):
        for bad in BAD:
            out = getattr(R, name)(*_with(args, path, bad))
            assert type(out) is dict, (name, path, bad)
            if _expected_ok(name, path, bad):
                assert out["ok"] is True, (name, path, bad)
            else:
                assert out["ok"] is False and isinstance(out["error"], str), (name, path, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_a_missing_field_is_a_refusal(name):
    args = VALID[name]
    optional = {"source_date"}                                       # the only optional field among the valid inputs above
    for path in _paths(args):
        if len(path) == 1 or type(path[-1]) is not str or path[-1] in optional:
            continue
        trial = list(args)
        if len(path) == 2:
            trial[path[0]] = {k: v for k, v in args[path[0]].items() if k != path[1]}
        else:
            trial[path[0]] = [{k: v for k, v in item.items() if not (i == path[1] and k == path[2])} for i, item in enumerate(args[path[0]])]
        out = getattr(R, name)(*trial)
        if path[:1] == (1,) and name == "record_consistency" and path[-1] in ("start", "end"):
            assert out["ok"] is True, path                           # a bound needs a start or an end, not both
        else:
            assert out["ok"] is False, (name, path)
